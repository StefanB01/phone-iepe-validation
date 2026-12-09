#!/usr/bin/env python3
"""Concurrent, loss-visible logger for phone, Kinova and optional catman samples.

The acquisition threads never write to disk.  They timestamp records with the
same monotonic clock and place them in a bounded queue.  One writer thread
persists batches to SQLite/WAL.  A full queue drops the oldest record and makes
that loss visible in the session metadata and console status.

Kinova access is read-only: BaseCyclicClient.RefreshFeedback() over UDP 10001.
No cyclic command is ever sent by this program.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import queue
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bridge.catman_bridge import (  # noqa: E402
    PhoneNativeTCPServer,
    Sample,
    SampleStore,
    configure_adb_reverse,
)
from tools.cx22b_live import CatmanSample, CatmanUDP, bind_listener  # noqa: E402


@dataclass(frozen=True, slots=True)
class Record:
    source: str
    arrival_ns: int
    source_time_ns: int | None = None
    seq: int | None = None
    ax: float | None = None
    ay: float | None = None
    az: float | None = None
    linear_ax: float | None = None
    linear_ay: float | None = None
    linear_az: float | None = None
    roll_deg: float | None = None
    pitch_deg: float | None = None
    yaw_deg: float | None = None
    base_ax: float | None = None
    base_ay: float | None = None
    base_az: float | None = None
    linear_timestamp_ns: int | None = None


class DropOldestQueue:
    """Bounded non-blocking queue whose overload is measurable."""

    def __init__(self, maxsize: int) -> None:
        if maxsize < 1:
            raise ValueError("queue size must be positive")
        self._queue: queue.Queue[Record] = queue.Queue(maxsize=maxsize)
        self._lock = threading.Lock()
        self.dropped = 0
        self.accepted = 0
        self._by_source: dict[str, int] = {}

    def put(self, item: Record) -> None:
        with self._lock:
            if self._queue.full():
                try:
                    self._queue.get_nowait()
                    self._queue.task_done()
                    self.dropped += 1
                except queue.Empty:
                    pass
            self._queue.put_nowait(item)
            self.accepted += 1
            self._by_source[item.source] = self._by_source.get(item.source, 0) + 1

    def counts(self) -> dict[str, int]:
        with self._lock:
            return self._by_source.copy()

    def get(self, timeout: float) -> Record:
        return self._queue.get(timeout=timeout)

    def task_done(self) -> None:
        self._queue.task_done()

    def empty(self) -> bool:
        return self._queue.empty()

    def qsize(self) -> int:
        return self._queue.qsize()


RECORD_COLUMNS = (
    "source", "arrival_ns", "source_time_ns", "seq", "ax", "ay", "az",
    "linear_ax", "linear_ay", "linear_az", "roll_deg", "pitch_deg",
    "yaw_deg", "base_ax", "base_ay", "base_az", "linear_timestamp_ns",
)


class SQLiteBatchWriter:
    def __init__(self, path: Path, batch_size: int = 512, flush_s: float = 0.25) -> None:
        self.path = path
        self.batch_size = batch_size
        self.flush_s = flush_s
        self.written = 0

    def run(
        self,
        records: DropOldestQueue,
        stop: threading.Event,
        metadata: dict[str, object],
        final_metadata: dict[str, object] | None = None,
    ) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS samples ("
                "id INTEGER PRIMARY KEY, source TEXT NOT NULL, arrival_ns INTEGER NOT NULL, "
                "source_time_ns INTEGER, seq INTEGER, ax REAL, ay REAL, az REAL, "
                "linear_ax REAL, linear_ay REAL, linear_az REAL, roll_deg REAL, "
                "pitch_deg REAL, yaw_deg REAL, base_ax REAL, base_ay REAL, base_az REAL, "
                "linear_timestamp_ns INTEGER)"
            )
            if not any(column[1] == "linear_timestamp_ns" for column in connection.execute("PRAGMA table_info(samples)")):
                connection.execute("ALTER TABLE samples ADD COLUMN linear_timestamp_ns INTEGER")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS samples_source_time "
                "ON samples(source, arrival_ns)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS metadata "
                "(key TEXT PRIMARY KEY, value_json TEXT NOT NULL)"
            )
            connection.executemany(
                "INSERT OR REPLACE INTO metadata(key, value_json) VALUES (?, ?)",
                [(key, json.dumps(value, ensure_ascii=False)) for key, value in metadata.items()],
            )
            connection.commit()

            sql = (
                f"INSERT INTO samples({','.join(RECORD_COLUMNS)}) VALUES "
                f"({','.join('?' for _ in RECORD_COLUMNS)})"
            )
            batch: list[tuple[object, ...]] = []
            last_flush = time.monotonic()
            while not stop.is_set() or not records.empty():
                try:
                    record = records.get(timeout=0.05)
                    values = asdict(record)
                    batch.append(tuple(values[name] for name in RECORD_COLUMNS))
                    records.task_done()
                except queue.Empty:
                    pass
                now = time.monotonic()
                if batch and (len(batch) >= self.batch_size or now - last_flush >= self.flush_s):
                    connection.executemany(sql, batch)
                    connection.commit()
                    self.written += len(batch)
                    batch.clear()
                    last_flush = now
            if batch:
                connection.executemany(sql, batch)
                connection.commit()
                self.written += len(batch)
            connection.executemany(
                "INSERT OR REPLACE INTO metadata(key, value_json) VALUES (?, ?)",
                [
                    ("ended_utc", json.dumps(datetime.now(timezone.utc).isoformat())),
                    ("accepted_records", json.dumps(records.accepted)),
                    ("dropped_records", json.dumps(records.dropped)),
                    ("written_records", json.dumps(self.written)),
                    ("accepted_by_source", json.dumps(records.counts())),
                    *((k, json.dumps(v)) for k, v in (final_metadata or {}).items()),
                ],
            )
            connection.commit()


def phone_record(sample: Sample) -> Record:
    return Record(
        source="phone",
        arrival_ns=sample.arrival_ns,
        source_time_ns=round(sample.source_time_s * 1e9),
        seq=sample.seq,
        ax=sample.ax,
        ay=sample.ay,
        az=sample.az,
        linear_ax=sample.linear_ax,
        linear_ay=sample.linear_ay,
        linear_az=sample.linear_az,
        linear_timestamp_ns=sample.linear_timestamp_ns,
    )


def phone_corr_record(sample: Sample) -> Record | None:
    """Band-corrected phone sample sent by the app (source 'phone_corr'); None when the app sends raw only."""
    if sample.corr_ax is None:
        return None
    return Record(
        source="phone_corr",
        arrival_ns=sample.arrival_ns,
        source_time_ns=sample.corr_timestamp_ns,
        seq=sample.seq,
        ax=sample.corr_ax,
        ay=sample.corr_ay,
        az=sample.corr_az,
    )


def put_phone(output, sample: Sample) -> None:
    output.put(phone_record(sample))
    corr = phone_corr_record(sample)
    if corr is not None:
        output.put(corr)


def quantumx_record(sample: CatmanSample, axes: list[str]) -> Record:
    return Record(
        source="quantumx", arrival_ns=sample.arrival_ns,
        source_time_ns=sample.source_time_ns, seq=sample.sequence,
        **{f"a{axis}": value for axis, value in zip(axes, sample.values, strict=True) if axis != "skip"},
    )


def _kortex_site_default() -> str:
    return str(Path.home() / "PycharmProjects" / "Robot" / ".venv" / "Lib" / "site-packages")


def kinova_worker(
    output: DropOldestQueue,
    stop: threading.Event,
    ip: str,
    username: str,
    password: str,
    rate_hz: float,
    kortex_site: str,
) -> None:
    if kortex_site and kortex_site not in sys.path:
        sys.path.insert(0, kortex_site)
    try:
        from kortex_api.RouterClient import RouterClient
        from kortex_api.SessionManager import SessionManager
        from kortex_api.TCPTransport import TCPTransport
        from kortex_api.UDPTransport import UDPTransport
        from kortex_api.autogen.client_stubs.BaseCyclicClientRpc import BaseCyclicClient
        from kortex_api.autogen.messages import Session_pb2
    except ImportError as exc:
        raise RuntimeError(
            "Kortex SDK indisponibil; foloseste --kortex-site-packages catre mediul Robot"
        ) from exc

    transport = UDPTransport()
    router = RouterClient(transport, RouterClient.basicErrorCallback)
    session = SessionManager(router)
    transport.connect(ip, 10001)
    info = Session_pb2.CreateSessionInfo()
    info.username = username
    info.password = password
    info.session_inactivity_timeout = 60_000
    info.connection_inactivity_timeout = 2_000
    session.CreateSession(info)
    cyclic = BaseCyclicClient(router)
    period = 1.0 / rate_hz
    deadline = time.perf_counter()
    seq = 0
    try:
        while not stop.is_set():
            feedback = cyclic.RefreshFeedback()
            arrival_ns = time.perf_counter_ns()
            interconnect = feedback.interconnect
            base = feedback.base
            output.put(Record(
                source="kinova", arrival_ns=arrival_ns, seq=seq,
                ax=float(interconnect.imu_acceleration_x),
                ay=float(interconnect.imu_acceleration_y),
                az=float(interconnect.imu_acceleration_z),
                roll_deg=float(base.tool_pose_theta_x),
                pitch_deg=float(base.tool_pose_theta_y),
                yaw_deg=float(base.tool_pose_theta_z),
                base_ax=float(base.imu_acceleration_x),
                base_ay=float(base.imu_acceleration_y),
                base_az=float(base.imu_acceleration_z),
            ))
            seq += 1
            deadline += period
            delay = deadline - time.perf_counter()
            if delay > 0:
                stop.wait(delay)
            elif delay < -period:
                deadline = time.perf_counter()
    finally:
        try:
            session.CloseSession()
        finally:
            router.SetActivationStatus(False)
            transport.disconnect()


def load_motion_sequence(path: Path) -> dict[str, object]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("poses"), list):
        raise ValueError("Fisierul de miscare trebuie sa contina lista 'poses'")
    poses = raw["poses"]
    if len(poses) < 1:
        raise ValueError("Secventa de miscare nu contine pozitii")
    required = ("x", "y", "z", "theta_x", "theta_y", "theta_z")
    for index, pose in enumerate(poses):
        if not isinstance(pose, dict):
            raise ValueError(f"Pozitia {index + 1} nu este un obiect JSON")
        for field in required:
            value = float(pose[field])
            if not math.isfinite(value):
                raise ValueError(f"Pozitia {index + 1}: {field} nu este finit")
        # Broad sanity checks, not a collision/workspace guarantee.
        if not (-1.5 <= float(pose["x"]) <= 1.5 and -1.5 <= float(pose["y"]) <= 1.5):
            raise ValueError(f"Pozitia {index + 1}: X/Y in afara limitei software de 1.5 m")
        if not (-0.1 <= float(pose["z"]) <= 1.5):
            raise ValueError(f"Pozitia {index + 1}: Z in afara limitei software")
    linear_speed = float(raw.get("linear_speed_m_s", 0.05))
    angular_speed = float(raw.get("angular_speed_deg_s", 10.0))
    if not 0 < linear_speed <= 0.10:
        raise ValueError("linear_speed_m_s trebuie sa fie in intervalul (0, 0.10]")
    if not 0 < angular_speed <= 20.0:
        raise ValueError("angular_speed_deg_s trebuie sa fie in intervalul (0, 20]")
    return raw


def kinova_motion_worker(
    stop: threading.Event,
    ip: str,
    username: str,
    password: str,
    kortex_site: str,
    sequence_path: Path,
    stop_after_motion: bool,
) -> None:
    """Execute a guarded high-level Cartesian sequence over TCP."""
    if kortex_site and kortex_site not in sys.path:
        sys.path.insert(0, kortex_site)
    from kortex_api.RouterClient import RouterClient
    from kortex_api.SessionManager import SessionManager
    from kortex_api.TCPTransport import TCPTransport
    from kortex_api.autogen.client_stubs.BaseClientRpc import BaseClient
    from kortex_api.autogen.messages import Base_pb2, Session_pb2

    specification = load_motion_sequence(sequence_path)
    start_delay = float(specification.get("start_delay_s", 2.0))
    timeout_s = float(specification.get("timeout_s", 45.0))
    if stop.wait(max(0.0, start_delay)):
        return

    transport = TCPTransport()
    router = RouterClient(transport, RouterClient.basicErrorCallback)
    session = SessionManager(router)
    transport.connect(ip, 10000)
    info = Session_pb2.CreateSessionInfo()
    info.username = username
    info.password = password
    info.session_inactivity_timeout = 60_000
    info.connection_inactivity_timeout = 2_000
    session.CreateSession(info)
    base = BaseClient(router)
    notification_handle = None
    sequence_handle = None
    completed = threading.Event()
    aborted: list[str] = []

    def on_sequence(notification: object) -> None:
        event = notification.event_identifier  # type: ignore[attr-defined]
        if event == Base_pb2.SEQUENCE_ABORTED:
            aborted.append(str(notification.abort_details))  # type: ignore[attr-defined]
            completed.set()
        elif event == Base_pb2.SEQUENCE_COMPLETED:
            completed.set()

    try:
        servo_mode = Base_pb2.ServoingModeInformation()
        servo_mode.servoing_mode = Base_pb2.SINGLE_LEVEL_SERVOING
        base.SetServoingMode(servo_mode)

        sequence = Base_pb2.Sequence()
        sequence.name = str(specification.get("name", "phone-kinova measurement"))
        linear_speed = float(specification["linear_speed_m_s"])
        angular_speed = float(specification["angular_speed_deg_s"])
        for index, pose in enumerate(specification["poses"]):
            task = sequence.tasks.add()
            task.group_identifier = index
            task.action.name = str(pose.get("name", f"pose {index + 1}"))
            target = task.action.reach_pose.target_pose
            target.x = float(pose["x"])
            target.y = float(pose["y"])
            target.z = float(pose["z"])
            target.theta_x = float(pose["theta_x"])
            target.theta_y = float(pose["theta_y"])
            target.theta_z = float(pose["theta_z"])
            task.action.reach_pose.constraint.speed.translation = linear_speed
            task.action.reach_pose.constraint.speed.orientation = angular_speed

        notification_handle = base.OnNotificationSequenceInfoTopic(
            on_sequence, Base_pb2.NotificationOptions()
        )
        sequence_handle = base.CreateSequence(sequence)
        print(
            f"Miscare Kinova: {len(specification['poses'])} pozitii, "
            f"{linear_speed:g} m/s, {angular_speed:g} deg/s",
            flush=True,
        )
        base.PlaySequence(sequence_handle)
        deadline = time.monotonic() + timeout_s
        while not completed.wait(0.05):
            if stop.is_set():
                base.StopSequence()
                print("Miscarea Kinova a fost oprita de utilizator.", flush=True)
                return
            if time.monotonic() >= deadline:
                base.StopSequence()
                raise TimeoutError(f"Secventa Kinova a depasit {timeout_s:g} s")
        if aborted:
            raise RuntimeError(f"Secventa Kinova a fost abandonata: {aborted[-1]}")
        if stop_after_motion:
            print("Secventa Kinova terminata; opresc automat captura.", flush=True)
            stop.set()
        else:
            print("Secventa Kinova terminata; captura continua pana la Escape.", flush=True)
    finally:
        if notification_handle is not None:
            try:
                base.Unsubscribe(notification_handle)
            except Exception:
                pass
        if sequence_handle is not None:
            try:
                base.DeleteSequence(sequence_handle)
            except Exception:
                pass
        try:
            session.CloseSession()
        finally:
            router.SetActivationStatus(False)
            transport.disconnect()


def simulator_worker(output: DropOldestQueue, stop: threading.Event, rate_hz: float) -> None:
    period = 1.0 / rate_hz
    started = time.perf_counter()
    deadline = started
    seq = 0
    while not stop.is_set():
        now = time.perf_counter()
        t = now - started
        phase = 2 * math.pi * 1.7 * t
        output.put(Record(
            source="simulator", arrival_ns=time.perf_counter_ns(),
            source_time_ns=round(t * 1e9), seq=seq,
            ax=2 * math.sin(phase), ay=1.2 * math.cos(phase),
            az=9.80665 + 0.35 * math.sin(phase * 1.3),
        ))
        seq += 1
        deadline += period
        stop.wait(max(0.0, deadline - time.perf_counter()))


def _start_thread(
    target: object,
    *args: object,
    name: str,
    stop_on_error: threading.Event,
    failures: queue.SimpleQueue[tuple[str, BaseException]],
) -> threading.Thread:
    def guarded() -> None:
        try:
            target(*args)  # type: ignore[operator]
        except BaseException as exc:
            failures.put((name, exc))
            stop_on_error.set()

    thread = threading.Thread(target=guarded, name=name, daemon=True)
    thread.start()
    return thread


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "captures" / "capture.sqlite3")
    parser.add_argument("--duration", type=float, default=0, help="secunde; 0 = pana la Ctrl+C")
    parser.add_argument("--wait-live", type=float, default=0,
                        help="asteapta cel mult N secunde toate sursele reale inaintea cronometrarii")
    parser.add_argument("--queue-size", type=int, default=100_000)
    parser.add_argument("--batch-size", type=int, default=512)
    parser.add_argument("--flush-ms", type=float, default=250)
    parser.add_argument("--phone-port", type=int, default=8766)
    parser.add_argument("--disable-phone", action="store_true")
    parser.add_argument("--no-adb-reverse", action="store_true")
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--launch-android", action="store_true")
    parser.add_argument("--disable-kinova", action="store_true")
    parser.add_argument("--quantumx", action="store_true", help="preia catman Remote UDP de la CX22B")
    parser.add_argument("--quantumx-bind", default="192.168.1.102")
    parser.add_argument("--quantumx-peer", default="192.168.1.50")
    parser.add_argument("--quantumx-port", type=int, default=15130)
    parser.add_argument("--quantumx-precision", type=int, choices=(32, 64), default=64)
    parser.add_argument("--quantumx-time-channel", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--quantumx-axes", choices=("x", "y", "z", "skip"), nargs="+", default=["x", "y", "z"],
                        help="toate canalele din pachet, in ordine; foloseste skip pentru canale auxiliare")
    parser.add_argument("--quantumx-unit", default="m/s^2", help="unitatea din catman; valorile nu sunt convertite")
    parser.add_argument("--kinova-ip", default="192.168.1.10")
    parser.add_argument("--kinova-user", default="admin")
    parser.add_argument("--kinova-password", default="admin")
    parser.add_argument("--kinova-rate", type=float, default=1000.0)
    parser.add_argument("--kortex-site-packages", default=_kortex_site_default())
    parser.add_argument("--enable-motion", action="store_true", help="activeaza explicit miscarea Kinova")
    parser.add_argument("--motion-confirm", default="", help="trebuie sa fie exact MOVE")
    parser.add_argument("--motion-sequence", type=Path, default=ROOT / "kinova_linear_sequence.json")
    parser.add_argument("--stop-after-motion", action="store_true")
    parser.add_argument("--simulate", action="store_true", help="sursa locala pentru verificare")
    parser.add_argument("--simulate-rate", type=float, default=1000.0)
    return parser


def escape_pressed() -> bool:
    """Return True once Escape is pressed in an interactive Windows console."""
    if os.name != "nt" or not sys.stdin.isatty():
        return False
    try:
        import msvcrt

        while msvcrt.kbhit():
            if msvcrt.getwch() == "\x1b":
                return True
    except (ImportError, OSError):
        return False
    return False


def launch_android_app(adb: str) -> None:
    """Force a fresh Activity lifecycle after the phone server is listening."""
    executable = adb
    if not os.path.isfile(executable):
        from shutil import which

        executable = which(adb) or adb
    package = "ro.catmaneasy.sensor"
    try:
        subprocess.run(
            [executable, "shell", "am", "force-stop", package],
            capture_output=True, text=True, timeout=10, check=True,
        )
        subprocess.run(
            [executable, "shell", "am", "start", "-n", f"{package}/.MainActivity"],
            capture_output=True, text=True, timeout=10, check=True,
        )
    except PermissionError:
        # Sandboxed launchers may forbid creating adb.exe while allowing the
        # already-running local ADB server. The wire protocol keeps the same
        # operation local and does not alter acquisition behavior.
        _adb_server_shell(f"am force-stop {package}")
        _adb_server_shell(f"am start -n {package}/.MainActivity")


def _adb_request(connection: socket.socket, command: str) -> None:
    payload = command.encode("utf-8")
    connection.sendall(f"{len(payload):04x}".encode("ascii") + payload)
    status = connection.recv(4)
    if status == b"OKAY":
        return
    if status == b"FAIL":
        length = int(connection.recv(4), 16)
        raise RuntimeError(connection.recv(length).decode("utf-8", "replace"))
    raise RuntimeError(f"Raspuns ADB neasteptat: {status!r}")


def _adb_server_shell(command: str) -> bytes:
    with socket.create_connection(("127.0.0.1", 5037), timeout=5) as connection:
        _adb_request(connection, "host:transport-any")
        _adb_request(connection, f"shell:{command}")
        chunks: list[bytes] = []
        while True:
            chunk = connection.recv(4096)
            if not chunk:
                return b"".join(chunks)
            chunks.append(chunk)


def run(args: argparse.Namespace) -> int:
    if args.output.exists():
        raise SystemExit(f"Refuz sa suprascriu captura existenta: {args.output}")
    if args.kinova_rate <= 0 or args.simulate_rate <= 0:
        raise SystemExit("Ratele trebuie sa fie pozitive")
    if not math.isfinite(args.wait_live) or args.wait_live < 0:
        raise SystemExit("--wait-live trebuie sa fie finit si nenegativ")
    if args.wait_live and (args.enable_motion or args.simulate or not math.isfinite(args.duration) or args.duration <= 0):
        raise SystemExit("--wait-live necesita o durata pozitiva si logare reala, fara miscare")
    required = {name for name, enabled in (("phone", not args.disable_phone),
                ("kinova", not args.disable_kinova), ("quantumx", args.quantumx)) if enabled}
    if args.wait_live and not required:
        raise SystemExit("--wait-live necesita cel putin o sursa")
    if args.enable_motion and args.motion_confirm != "MOVE":
        raise SystemExit("Miscarea necesita --motion-confirm MOVE")
    if args.enable_motion and args.disable_kinova:
        raise SystemExit("Miscarea Kinova nu poate fi combinata cu --disable-kinova")
    if args.stop_after_motion and not args.enable_motion:
        raise SystemExit("--stop-after-motion necesita --enable-motion")
    mapped_axes = [axis for axis in args.quantumx_axes if axis != "skip"]
    if args.quantumx and (not mapped_axes or len(set(mapped_axes)) != len(mapped_axes)
                         or len(args.quantumx_axes) > 4096 or not 1 <= args.quantumx_port <= 65535):
        raise SystemExit("QuantumX: specifica un port valid si fiecare axa cel mult o data")
    if args.enable_motion:
        load_motion_sequence(args.motion_sequence)

    stop = threading.Event()
    writer_stop = threading.Event()
    failures: queue.SimpleQueue[tuple[str, BaseException]] = queue.SimpleQueue()
    output = DropOldestQueue(args.queue_size)
    writer = SQLiteBatchWriter(args.output, args.batch_size, args.flush_ms / 1000)
    metadata = {
        "format_version": 1,
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "monotonic_clock": "time.perf_counter_ns",
        "monotonic_origin_ns": time.perf_counter_ns(),
        "arguments": vars(args),
    }
    # pathlib is not JSON serializable.
    metadata["arguments"] = {
        key: "<redacted>" if key == "kinova_password" else str(value) if isinstance(value, Path) else value
        for key, value in vars(args).items()
    }
    final_metadata: dict[str, object] = {}
    writer_thread = _start_thread(
        writer.run, output, writer_stop, metadata, final_metadata,
        name="sqlite-writer", stop_on_error=stop, failures=failures,
    )
    workers = []
    servers: list[object] = []
    quantumx = None
    quantumx_socket = None
    unsubscribe = None
    missing_at_start = set()

    try:
        if args.quantumx:
            quantumx = CatmanUDP(len(args.quantumx_axes), args.quantumx_time_channel, args.quantumx_precision)
            quantumx_socket = bind_listener(args.quantumx_bind, args.quantumx_port)
            workers.append(_start_thread(
                quantumx.serve, quantumx_socket, args.quantumx_peer,
                lambda sample: output.put(quantumx_record(sample, args.quantumx_axes)), stop,
                name="quantumx-udp-readonly", stop_on_error=stop, failures=failures,
            ))
            print(f"QuantumX: ascult {args.quantumx_bind}:{args.quantumx_port} UDP de la {args.quantumx_peer}",
                  flush=True)

        if not args.disable_phone:
            store = SampleStore(max_samples=20_000)
            unsubscribe = store.subscribe(lambda sample: put_phone(output, sample))
            native = PhoneNativeTCPServer(("127.0.0.1", args.phone_port), store)
            servers.append(native)
            workers.append(_start_thread(
                native.serve_forever,
                name="phone-native", stop_on_error=stop, failures=failures,
            ))
            if not args.no_adb_reverse:
                configure_adb_reverse(args.adb, args.phone_port)
            if args.launch_android:
                launch_android_app(args.adb)
            print(f"Telefon Android: 127.0.0.1:{args.phone_port} (fiecare pachet)")

        if not args.disable_kinova:
            workers.append(_start_thread(
                kinova_worker, output, stop, args.kinova_ip, args.kinova_user,
                args.kinova_password, args.kinova_rate, args.kortex_site_packages,
                name="kinova-udp-readonly", stop_on_error=stop, failures=failures,
            ))
            print(f"Kinova UDP read-only: {args.kinova_ip}:10001, tinta {args.kinova_rate:g} Hz")

        if args.enable_motion:
            workers.append(_start_thread(
                kinova_motion_worker, stop, args.kinova_ip, args.kinova_user,
                args.kinova_password, args.kortex_site_packages, args.motion_sequence,
                args.stop_after_motion,
                name="kinova-motion", stop_on_error=stop, failures=failures,
            ))

        if args.simulate:
            workers.append(_start_thread(
                simulator_worker, output, stop, args.simulate_rate,
                name="simulator", stop_on_error=stop, failures=failures,
            ))
            print(f"Simulator: {args.simulate_rate:g} Hz")

        print(f"Captura: {args.output}")
        print("Oprire: Escape sau Ctrl+C")
        started = time.monotonic()
        next_status = started + 1.0
        live_started = None if args.wait_live else started
        while not stop.wait(0.05):
            now = time.monotonic()
            elapsed = now - started
            if escape_pressed():
                print("Escape detectat; finalizez captura...", flush=True)
                break
            if live_started is None:
                missing = required - output.counts().keys()
                if not missing:
                    live_started = now
                    print("Toate sursele transmit; pornesc cronometrul.", flush=True)
                elif elapsed >= args.wait_live:
                    missing_at_start = missing
                    final_metadata["missing_at_start"] = sorted(missing)
                    print(f"EROARE: nu transmit: {', '.join(sorted(missing))}", file=sys.stderr, flush=True)
                    break
            if now >= next_status:
                by_source = " ".join(f"{k}={v}" for k, v in sorted(output.counts().items()))
                print(
                    f"t={elapsed:7.1f}s primite={output.accepted} scrise={writer.written} "
                    f"coada={output.qsize()} pierdute={output.dropped} {by_source}",
                    flush=True,
                )
                if quantumx is not None:
                    latest = quantumx.latest
                    if latest is None:
                        detail = f"; primul respins: {quantumx.first_invalid}" if quantumx.first_invalid else ""
                        print(f"  QuantumX: astept date (pachete respinse: {quantumx.malformed}{detail})", flush=True)
                    else:
                        values = " ".join(f"{axis}={value:.6g}" for axis, value in zip(args.quantumx_axes, latest.values)
                                          if axis != "skip")
                        age = (time.perf_counter_ns() - latest.arrival_ns) / 1e9
                        state = f"ultimul esantion acum {age:.1f}s" if age >= 1.0 else "live"
                        print(f"  QuantumX {state}: t={latest.source_time_ns / 1e9:.6f}s {values} "
                              f"{args.quantumx_unit}, pachete lipsa={quantumx.missing}", flush=True)
                next_status += 1.0
            if live_started is not None and args.duration and now - live_started >= args.duration:
                break
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        if unsubscribe is not None:
            unsubscribe()
        for server in servers:
            server.shutdown()  # type: ignore[attr-defined]
            server.server_close()  # type: ignore[attr-defined]
        for worker in workers:
            worker.join(timeout=5)
        if quantumx_socket is not None:
            quantumx_socket.close()
        if quantumx is not None:
            final_metadata["quantumx_udp"] = quantumx.stats()
        writer_stop.set()
        writer_thread.join(timeout=5)

    errors: list[tuple[str, BaseException]] = []
    while not failures.empty():
        errors.append(failures.get())
    print(f"Final: scrise={writer.written}, pierdute={output.dropped}, fisier={args.output}")
    for worker_name, error in errors:
        print(f"EROARE [{worker_name}]: {type(error).__name__}: {error}", file=sys.stderr)
    if args.quantumx and (quantumx is None or quantumx.received == 0):
        print("EROARE: nu a sosit niciun esantion valid QuantumX. Verifica achizitia si formatul catman UDP.",
              file=sys.stderr)
        return 1
    return 1 if errors or missing_at_start or writer_thread.is_alive() else 0


def main(argv: Iterable[str] | None = None) -> int:
    return run(build_parser().parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
