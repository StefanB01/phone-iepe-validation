#!/usr/bin/env python3
"""Bridge phone acceleration and optional Arduino data into catman over TCP.

The TCP protocol is deliberately small and line-oriented so catman 5.6
EasyScript can consume it through EA_Comm.TCPIP_*.  Android phones can send
DeviceMotion samples through an ADB USB reverse tunnel without a custom app.
"""

from __future__ import annotations

import argparse
import http.server
import ipaddress
import json
import math
import os
import re
import shutil
import socket
import socketserver
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Iterable, Sequence


PROTOCOL_VERSION = "catman-bridge/1"
SOURCES = ("phone", "arduino")
PAIR_FIELDS = (
    "phone_ax",
    "phone_ay",
    "phone_az",
    "phone_t_s",
    "phone_seq",
    "phone_gap_ms",
    "arduino_ax",
    "arduino_ay",
    "arduino_az",
    "arduino_t_s",
    "arduino_seq",
    "arduino_gap_ms",
)
PHONE_FIELDS = (
    "phone_ax",
    "phone_ay",
    "phone_az",
    "phone_t_s",
    "phone_seq",
    "phone_gap_ms",
)
PHONE_FULL_FIELDS = (
    "phone_ax",
    "phone_ay",
    "phone_az",
    "phone_magnitude",
    "phone_linear_ax",
    "phone_linear_ay",
    "phone_linear_az",
    "phone_linear_magnitude",
    "phone_t_s",
    "phone_seq",
    "phone_gap_ms",
)

PHONE_PAGE = r"""<!doctype html>
<html lang="ro"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Telefon → catmanEasy</title>
<style>
body{font:17px system-ui,sans-serif;max-width:42rem;margin:2rem auto;padding:0 1rem;background:#101820;color:#eef}
button{font:inherit;padding:.8rem 1.2rem;border:0;border-radius:.6rem;background:#29a36a;color:white;font-weight:700}
.card{background:#1d2a35;border-radius:.8rem;padding:1rem;margin:1rem 0}.ok{color:#63e6a5}.bad{color:#ff8f8f}
pre{font-size:1rem;white-space:pre-wrap}small{color:#b8c4ce}
</style></head><body>
<h1>Accelerometru → catmanEasy</h1>
<div class="card"><div id="state">Pregătit. Apasă Pornire.</div>
<pre id="values">X: —\nY: —\nZ: —</pre></div>
<button id="start">Pornește transmisia</button>
<p><small>Păstrează această pagină deschisă și cablul USB conectat. Datele includ gravitația și sunt trimise în m/s².</small></p>
<script>
const state=document.querySelector('#state'), values=document.querySelector('#values'), button=document.querySelector('#start');
let batch=[],seq=0,timer=null,running=false,sent=0;
function show(text,good=false){state.textContent=text;state.className=good?'ok':'bad'}
async function flush(){
  if(!batch.length)return; const payload=batch; batch=[];
  try{const r=await fetch('/samples',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    if(!r.ok)throw new Error(await r.text()); sent+=payload.length; show(`Transmisie activă: ${sent} eșantioane trimise`,true);
  }catch(e){batch=payload.concat(batch).slice(-1000);show(`Conexiune întreruptă: ${e.message}`)}
}
function motion(e){
  const a=e.accelerationIncludingGravity||e.acceleration;
  if(!a||a.x==null||a.y==null||a.z==null){show('Telefonul nu furnizează valori de accelerometru.');return}
  const sample={timestamp_ms:performance.timeOrigin+e.timeStamp,seq:seq++,ax:a.x,ay:a.y,az:a.z};
  batch.push(sample); if(batch.length>1000)batch.shift();
  values.textContent=`X: ${a.x.toFixed(4)} m/s²\nY: ${a.y.toFixed(4)} m/s²\nZ: ${a.z.toFixed(4)} m/s²`;
}
button.addEventListener('click',async()=>{
  if(running)return;
  try{
    if(typeof DeviceMotionEvent==='undefined')throw new Error('DeviceMotion nu este disponibil în acest browser');
    if(typeof DeviceMotionEvent.requestPermission==='function'){
      const permission=await DeviceMotionEvent.requestPermission(); if(permission!=='granted')throw new Error('permisiunea senzorului a fost refuzată');
    }
    window.addEventListener('devicemotion',motion); timer=setInterval(flush,10); running=true; button.disabled=true;
    if(navigator.wakeLock)navigator.wakeLock.request('screen').catch(()=>{});
    show('Senzor pornit; aștept primele valori…',true);
  }catch(e){show(`Nu pot porni senzorul: ${e.message}`)}
});
</script></body></html>"""


class ProtocolError(ValueError):
    """Raised for malformed input samples or TCP commands."""


@dataclass(frozen=True, slots=True)
class Sample:
    source: str
    source_time_s: float
    seq: int
    ax: float
    ay: float
    az: float
    arrival_ns: int
    linear_ax: float | None = None
    linear_ay: float | None = None
    linear_az: float | None = None
    linear_timestamp_ns: int | None = None
    # band-corrected values from the phone app (protocol v1.3); timestamp of the centre sample of the FIR window
    corr_ax: float | None = None
    corr_ay: float | None = None
    corr_az: float | None = None
    corr_timestamp_ns: int | None = None

    def field(self, name: str) -> float | int:
        values = {
            "ax": self.ax,
            "ay": self.ay,
            "az": self.az,
            "t_s": self.source_time_s,
            "seq": self.seq,
        }
        try:
            return values[name]
        except KeyError as exc:
            raise ProtocolError(
                f"unknown field {name!r}; use ax, ay, az, t_s, or seq"
            ) from exc


def _finite_float(value: object, name: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ProtocolError(f"{name} is not numeric") from exc
    if not math.isfinite(result):
        raise ProtocolError(f"{name} must be finite")
    return result


def _integer(value: object, name: str) -> int:
    if isinstance(value, bool):
        raise ProtocolError(f"{name} is not an integer")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isfinite(value) and value.is_integer():
            return int(value)
        raise ProtocolError(f"{name} is not an integer")
    if isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value.strip()):
        return int(value.strip(), 10)
    raise ProtocolError(f"{name} is not an integer")


def _source_time_from_json(data: dict[str, object], arrival_ns: int) -> float:
    timestamp_keys = (
        ("timestamp_s", 1.0),
        ("t_s", 1.0),
        ("timestamp_ms", 1e-3),
        ("t_ms", 1e-3),
        ("timestamp_us", 1e-6),
        ("t_us", 1e-6),
        ("timestamp_ns", 1e-9),
        ("t_ns", 1e-9),
        ("timestamp", 1.0),
        ("t", 1.0),
    )
    for key, scale in timestamp_keys:
        if key in data:
            return _finite_float(data[key], key) * scale
    return arrival_ns / 1e9


def parse_sample(
    payload: bytes | str,
    *,
    forced_source: str | None = None,
    arrival_ns: int | None = None,
    default_seq: int = -1,
) -> Sample:
    """Parse one JSON or CSV sample.

    JSON accepts ``ax/ay/az`` (or ``x/y/z``), an optional ``source``,
    ``seq``, and timestamp keys with ``_s``, ``_ms``, ``_us`` or ``_ns``.
    CSV is either ``source,t_s,seq,ax,ay,az`` or, for a forced source,
    ``t_s,seq,ax,ay,az``. A forced source also accepts ``ax,ay,az``.
    """

    if isinstance(payload, bytes):
        try:
            text = payload.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolError("sample is not UTF-8") from exc
    else:
        text = payload
    text = text.strip()
    if not text:
        raise ProtocolError("empty sample")

    now_ns = time.perf_counter_ns() if arrival_ns is None else int(arrival_ns)

    if text.startswith("{"):
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ProtocolError(f"invalid JSON: {exc.msg}") from exc
        if not isinstance(raw, dict):
            raise ProtocolError("JSON sample must be an object")
        data: dict[str, object] = raw
        source = forced_source or str(data.get("source", "")).lower()
        ax_value = data.get("ax", data.get("x"))
        ay_value = data.get("ay", data.get("y"))
        az_value = data.get("az", data.get("z"))
        linear_ax_value = data.get("linear_ax", data.get("lax"))
        linear_ay_value = data.get("linear_ay", data.get("lay"))
        linear_az_value = data.get("linear_az", data.get("laz"))
        linear_timestamp_ns = data.get("linear_timestamp_ns")
        if not isinstance(linear_timestamp_ns, int) or isinstance(linear_timestamp_ns, bool) or not 0 < linear_timestamp_ns < 2**63:
            linear_timestamp_ns = None
        source_time_s = _source_time_from_json(data, now_ns)
        seq = _integer(data.get("seq", default_seq), "seq")
        corr = None
        if all(key in data for key in ("cax", "cay", "caz", "c_timestamp_ns")):
            c_ts = data.get("c_timestamp_ns")
            if isinstance(c_ts, int) and not isinstance(c_ts, bool) and 0 < c_ts < 2**63:
                corr = (_finite_float(data["cax"], "cax"), _finite_float(data["cay"], "cay"),
                        _finite_float(data["caz"], "caz"), c_ts)
    else:
        parts = [part.strip() for part in text.split(",")]
        if forced_source is None:
            if len(parts) != 6:
                raise ProtocolError(
                    "CSV without a forced source must be source,t_s,seq,ax,ay,az"
                )
            source, t_value, seq_value, ax_value, ay_value, az_value = parts
            source = source.lower()
            source_time_s = _finite_float(t_value, "t_s")
            seq = _integer(seq_value, "seq")
        elif len(parts) == 5:
            source = forced_source
            t_value, seq_value, ax_value, ay_value, az_value = parts
            source_time_s = _finite_float(t_value, "t_s")
            seq = _integer(seq_value, "seq")
        elif len(parts) == 3:
            source = forced_source
            ax_value, ay_value, az_value = parts
            source_time_s = now_ns / 1e9
            seq = default_seq
        else:
            raise ProtocolError(
                "forced-source CSV must be t_s,seq,ax,ay,az or ax,ay,az"
            )
        linear_ax_value = None
        linear_ay_value = None
        linear_az_value = None
        linear_timestamp_ns = None
        corr = None

    source = str(source).lower()
    if source not in SOURCES:
        raise ProtocolError(f"source must be one of: {', '.join(SOURCES)}")

    return Sample(
        source=source,
        source_time_s=_finite_float(source_time_s, "source timestamp"),
        seq=seq,
        ax=_finite_float(ax_value, "ax"),
        ay=_finite_float(ay_value, "ay"),
        az=_finite_float(az_value, "az"),
        arrival_ns=now_ns,
        linear_ax=None
        if linear_ax_value is None
        else _finite_float(linear_ax_value, "linear_ax"),
        linear_ay=None
        if linear_ay_value is None
        else _finite_float(linear_ay_value, "linear_ay"),
        linear_az=None
        if linear_az_value is None
        else _finite_float(linear_az_value, "linear_az"),
        linear_timestamp_ns=linear_timestamp_ns,
        corr_ax=None if corr is None else corr[0],
        corr_ay=None if corr is None else corr[1],
        corr_az=None if corr is None else corr[2],
        corr_timestamp_ns=None if corr is None else corr[3],
    )


class SampleBuffer:
    def __init__(self, max_samples: int) -> None:
        if max_samples < 2:
            raise ValueError("max_samples must be at least 2")
        self._samples: deque[Sample] = deque(maxlen=max_samples)
        self._lock = threading.Lock()

    def add(self, sample: Sample) -> None:
        with self._lock:
            self._samples.append(sample)

    def snapshot(self) -> list[Sample]:
        with self._lock:
            return sorted(self._samples, key=lambda item: item.arrival_ns)

    def latest(self) -> Sample | None:
        with self._lock:
            return self._samples[-1] if self._samples else None

    def __len__(self) -> int:
        with self._lock:
            return len(self._samples)


@dataclass(frozen=True, slots=True)
class InterpolatedSample:
    ax: float
    ay: float
    az: float
    source_time_s: float
    seq: int
    gap_ms: float
    linear_ax: float | None = None
    linear_ay: float | None = None
    linear_az: float | None = None


def interpolate_at(samples: Sequence[Sample], target_ns: int) -> InterpolatedSample:
    """Interpolate axes and source time by laptop arrival time.

    Outside the available interval, the nearest endpoint is held. ``gap_ms``
    always reports the distance to the nearest real input sample.
    """

    if not samples:
        raise ProtocolError("source has no samples")

    if len(samples) == 1 or target_ns <= samples[0].arrival_ns:
        point = samples[0]
        return InterpolatedSample(
            point.ax,
            point.ay,
            point.az,
            point.source_time_s,
            point.seq,
            abs(target_ns - point.arrival_ns) / 1e6,
            point.linear_ax,
            point.linear_ay,
            point.linear_az,
        )
    if target_ns >= samples[-1].arrival_ns:
        point = samples[-1]
        return InterpolatedSample(
            point.ax,
            point.ay,
            point.az,
            point.source_time_s,
            point.seq,
            abs(target_ns - point.arrival_ns) / 1e6,
            point.linear_ax,
            point.linear_ay,
            point.linear_az,
        )

    low = 0
    high = len(samples) - 1
    while high - low > 1:
        mid = (low + high) // 2
        if samples[mid].arrival_ns <= target_ns:
            low = mid
        else:
            high = mid

    left = samples[low]
    right = samples[high]
    span = right.arrival_ns - left.arrival_ns
    ratio = 0.0 if span == 0 else (target_ns - left.arrival_ns) / span
    nearest = left if target_ns - left.arrival_ns <= right.arrival_ns - target_ns else right

    def lerp(a: float, b: float) -> float:
        return a + ratio * (b - a)

    def lerp_optional(a: float | None, b: float | None) -> float | None:
        if a is None or b is None:
            return None
        return lerp(a, b)

    return InterpolatedSample(
        ax=lerp(left.ax, right.ax),
        ay=lerp(left.ay, right.ay),
        az=lerp(left.az, right.az),
        source_time_s=nearest.source_time_s,
        seq=nearest.seq,
        gap_ms=abs(target_ns - nearest.arrival_ns) / 1e6,
        linear_ax=lerp_optional(left.linear_ax, right.linear_ax),
        linear_ay=lerp_optional(left.linear_ay, right.linear_ay),
        linear_az=lerp_optional(left.linear_az, right.linear_az),
    )


class SampleStore:
    def __init__(self, max_samples: int = 10_000) -> None:
        self.buffers = {source: SampleBuffer(max_samples) for source in SOURCES}
        self._rejected = {source: 0 for source in SOURCES}
        self._rejected_lock = threading.Lock()
        self._listeners: list[Callable[[Sample], None]] = []
        self._listeners_lock = threading.Lock()

    def add(self, sample: Sample) -> None:
        self.buffers[sample.source].add(sample)
        with self._listeners_lock:
            listeners = tuple(self._listeners)
        for listener in listeners:
            try:
                listener(sample)
            except Exception as exc:
                # A logging/monitoring consumer must never interrupt acquisition.
                print(f"[bridge] sample listener failed: {exc}", file=sys.stderr)

    def subscribe(self, listener: Callable[[Sample], None]) -> Callable[[], None]:
        """Receive every accepted real sample without polling ``latest()``.

        The callback runs after the ring buffer accepts the sample.  Callbacks
        should be non-blocking (normally ``queue.put_nowait``).  The returned
        function unregisters the listener and is safe to call repeatedly.
        """

        with self._listeners_lock:
            self._listeners.append(listener)
        removed = False

        def unsubscribe() -> None:
            nonlocal removed
            with self._listeners_lock:
                if not removed:
                    removed = True
                    try:
                        self._listeners.remove(listener)
                    except ValueError:
                        pass

        return unsubscribe

    def reject(self, source: str) -> None:
        with self._rejected_lock:
            self._rejected[source] += 1

    def latest(self, source: str) -> Sample:
        if source not in self.buffers:
            raise ProtocolError(f"unknown source {source!r}")
        sample = self.buffers[source].latest()
        if sample is None:
            raise ProtocolError(f"{source} has no samples")
        return sample

    def block(
        self,
        source: str,
        count: int,
        dt_ms: float,
        first_target_ns: int | None = None,
    ) -> tuple[list[tuple[float | int, ...]], int]:
        """Return one resampled block for a single source.

        Unlike ``pair``, this is usable when only the phone is connected.  A
        per-client cursor prevents catman from replaying an old block while it
        waits for new sensor samples.
        """

        if source not in self.buffers:
            raise ProtocolError(f"unknown source {source!r}")
        if count < 1 or count > 4096:
            raise ProtocolError("block count must be between 1 and 4096")
        dt_ms = _finite_float(dt_ms, "dt_ms")
        if dt_ms <= 0 or dt_ms > 60_000:
            raise ProtocolError("dt_ms must be greater than 0 and at most 60000")

        samples = self.buffers[source].snapshot()
        if not samples:
            raise ProtocolError(f"{source} has no samples")
        dt_ns = max(1, round(dt_ms * 1e6))
        first_ns = (
            samples[-1].arrival_ns - (count - 1) * dt_ns
            if first_target_ns is None or first_target_ns < samples[0].arrival_ns
            else first_target_ns
        )
        last_ns = first_ns + (count - 1) * dt_ns
        if first_ns < samples[0].arrival_ns:
            raise ProtocolError(f"not enough {source} history for requested block")
        if last_ns > samples[-1].arrival_ns + dt_ns:
            raise ProtocolError(f"not enough new {source} samples for requested block")

        rows: list[tuple[float | int, ...]] = []
        for index in range(count):
            point = interpolate_at(samples, first_ns + index * dt_ns)
            rows.append(
                (
                    point.ax,
                    point.ay,
                    point.az,
                    point.source_time_s,
                    point.seq,
                    point.gap_ms,
                )
            )
        return rows, first_ns + count * dt_ns

    def phone_full(
        self,
        count: int,
        dt_ms: float,
        first_target_ns: int | None = None,
    ) -> tuple[list[tuple[float | int, ...]], int]:
        """Return raw and linear phone acceleration on the same time grid."""

        _raw_rows, next_ns = self.block("phone", count, dt_ms, first_target_ns)
        dt_ns = max(1, round(_finite_float(dt_ms, "dt_ms") * 1e6))
        first_ns = next_ns - count * dt_ns
        samples = self.buffers["phone"].snapshot()
        rows: list[tuple[float | int, ...]] = []
        for index in range(count):
            point = interpolate_at(samples, first_ns + index * dt_ns)
            if (
                point.linear_ax is None
                or point.linear_ay is None
                or point.linear_az is None
            ):
                raise ProtocolError("phone linear acceleration is not available")
            magnitude = math.sqrt(point.ax**2 + point.ay**2 + point.az**2)
            linear_magnitude = math.sqrt(
                point.linear_ax**2 + point.linear_ay**2 + point.linear_az**2
            )
            rows.append(
                (
                    point.ax,
                    point.ay,
                    point.az,
                    magnitude,
                    point.linear_ax,
                    point.linear_ay,
                    point.linear_az,
                    linear_magnitude,
                    point.source_time_s,
                    point.seq,
                    point.gap_ms,
                )
            )
        return rows, next_ns

    def pair(
        self,
        count: int,
        dt_ms: float,
        first_target_ns: int | None = None,
    ) -> tuple[list[tuple[float | int, ...]], int]:
        if count < 1 or count > 4096:
            raise ProtocolError("PAIR count must be between 1 and 4096")
        dt_ms = _finite_float(dt_ms, "dt_ms")
        if dt_ms <= 0 or dt_ms > 60_000:
            raise ProtocolError("PAIR dt_ms must be greater than 0 and at most 60000")

        phone = self.buffers["phone"].snapshot()
        arduino = self.buffers["arduino"].snapshot()
        if not phone:
            raise ProtocolError("phone has no samples")
        if not arduino:
            raise ProtocolError("arduino has no samples")

        common_end_ns = min(phone[-1].arrival_ns, arduino[-1].arrival_ns)
        dt_ns = max(1, round(dt_ms * 1e6))
        earliest_common_ns = max(phone[0].arrival_ns, arduino[0].arrival_ns)
        if earliest_common_ns > common_end_ns:
            raise ProtocolError("phone and Arduino histories do not overlap")
        if first_target_ns is None or first_target_ns < earliest_common_ns:
            first_ns = common_end_ns - (count - 1) * dt_ns
        else:
            first_ns = first_target_ns
        last_ns = first_ns + (count - 1) * dt_ns
        if first_ns < earliest_common_ns:
            raise ProtocolError("not enough overlapping history for requested PAIR block")
        if last_ns > common_end_ns + dt_ns:
            raise ProtocolError("not enough new overlapping samples for requested PAIR block")

        rows: list[tuple[float | int, ...]] = []
        for index in range(count):
            target_ns = first_ns + index * dt_ns
            p = interpolate_at(phone, target_ns)
            a = interpolate_at(arduino, target_ns)
            rows.append(
                (
                    p.ax,
                    p.ay,
                    p.az,
                    p.source_time_s,
                    p.seq,
                    p.gap_ms,
                    a.ax,
                    a.ay,
                    a.az,
                    a.source_time_s,
                    a.seq,
                    a.gap_ms,
                )
            )
        return rows, first_ns + count * dt_ns

    def status(self) -> dict[str, object]:
        now_ns = time.perf_counter_ns()
        result: dict[str, object] = {"protocol": PROTOCOL_VERSION}
        with self._rejected_lock:
            rejected = dict(self._rejected)
        for source in SOURCES:
            latest = self.buffers[source].latest()
            result[source] = {
                "samples": len(self.buffers[source]),
                "last_seq": None if latest is None else latest.seq,
                "age_ms": None
                if latest is None
                else max(0.0, (now_ns - latest.arrival_ns) / 1e6),
                "rejected": rejected[source],
            }
        return result


def _number_text(value: float | int) -> str:
    if isinstance(value, int):
        return str(value)
    if not math.isfinite(value):
        raise ProtocolError("bridge attempted to emit a non-finite value")
    return format(value, ".17g")


class CatmanRequestHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        self._next_pair_ns: int | None = None
        self._pair_dt_ns: int | None = None
        self._next_block_ns: dict[str, int | None] = {source: None for source in SOURCES}
        self._block_dt_ns: dict[str, int | None] = {source: None for source in SOURCES}
        self._next_phone_full_ns: int | None = None
        self._phone_full_dt_ns: int | None = None
        try:
            while True:
                raw = self.rfile.readline(4097)
                if not raw:
                    return
                if len(raw) > 4096:
                    self._error("command is too long")
                    return
                try:
                    command = raw.decode("ascii").strip()
                except UnicodeDecodeError:
                    self._error("command must be ASCII")
                    continue
                if not command:
                    continue
                try:
                    self._dispatch(command)
                except (ProtocolError, ValueError) as exc:
                    self._error(str(exc))
                except Exception as exc:  # keep the server alive on a bad client request
                    self._error(f"internal error: {type(exc).__name__}")
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
            # catman can close a TCP port while a response is pending.  This is
            # a normal client disconnect, not a reason to log a traceback.
            return

    @property
    def store(self) -> SampleStore:
        return self.server.store  # type: ignore[attr-defined, no-any-return]

    def _line(self, value: str) -> None:
        self.wfile.write(value.encode("ascii", "strict") + b"\n")
        self.wfile.flush()

    def _error(self, message: str) -> None:
        safe = " ".join(message.replace("\r", " ").replace("\n", " ").split())
        self._line(f"ERR {safe}")

    def _dispatch(self, command: str) -> None:
        parts = command.split()
        verb = parts[0].upper()
        if verb == "PING" and len(parts) == 1:
            self._line(f"OK {PROTOCOL_VERSION}")
            return
        if verb == "STATUS" and len(parts) == 1:
            payload = json.dumps(self.store.status(), separators=(",", ":"))
            self._line(f"OK {payload}")
            return
        if verb == "LATEST" and len(parts) == 3:
            source = parts[1].lower()
            field = parts[2].lower()
            value = self.store.latest(source).field(field)
            self._line(f"OK {_number_text(value)}")
            return
        if verb == "LATESTFULL" and len(parts) == 1:
            sample = self.store.latest("phone")
            if (
                sample.linear_ax is None
                or sample.linear_ay is None
                or sample.linear_az is None
            ):
                raise ProtocolError("phone linear acceleration is not available")
            magnitude = math.sqrt(sample.ax**2 + sample.ay**2 + sample.az**2)
            linear_magnitude = math.sqrt(
                sample.linear_ax**2 + sample.linear_ay**2 + sample.linear_az**2
            )
            age_ms = max(
                0.0,
                (time.perf_counter_ns() - sample.arrival_ns) / 1e6,
            )
            values = (
                sample.ax,
                sample.ay,
                sample.az,
                magnitude,
                sample.linear_ax,
                sample.linear_ay,
                sample.linear_az,
                linear_magnitude,
                sample.source_time_s,
                sample.seq,
                age_ms,
            )
            self._line("OK " + ",".join(_number_text(value) for value in values))
            return
        if verb == "PAIR" and len(parts) == 3:
            count = _integer(parts[1], "count")
            dt_ms = _finite_float(parts[2], "dt_ms")
            dt_ns = max(1, round(dt_ms * 1e6))
            if self._pair_dt_ns != dt_ns:
                self._next_pair_ns = None
                self._pair_dt_ns = dt_ns
            rows, self._next_pair_ns = self.store.pair(
                count,
                dt_ms,
                self._next_pair_ns,
            )
            self._line(f"OK {len(rows)}")
            for row in rows:
                self._line(",".join(_number_text(value) for value in row))
            return
        if verb in ("PHONE", "BLOCK"):
            if verb == "PHONE" and len(parts) == 3:
                source, count_text, dt_text = "phone", parts[1], parts[2]
            elif verb == "BLOCK" and len(parts) == 4:
                source, count_text, dt_text = parts[1].lower(), parts[2], parts[3]
            else:
                raise ProtocolError("use PHONE <count> <dt_ms> or BLOCK <source> <count> <dt_ms>")
            count = _integer(count_text, "count")
            dt_ms = _finite_float(dt_text, "dt_ms")
            dt_ns = max(1, round(dt_ms * 1e6))
            if source not in self._next_block_ns:
                raise ProtocolError(f"unknown source {source!r}")
            if self._block_dt_ns[source] != dt_ns:
                self._next_block_ns[source] = None
                self._block_dt_ns[source] = dt_ns
            rows, self._next_block_ns[source] = self.store.block(
                source, count, dt_ms, self._next_block_ns[source]
            )
            self._line(f"OK {len(rows)}")
            for row in rows:
                self._line(",".join(_number_text(value) for value in row))
            return
        if verb == "PHONEFULL" and len(parts) == 3:
            count = _integer(parts[1], "count")
            dt_ms = _finite_float(parts[2], "dt_ms")
            dt_ns = max(1, round(dt_ms * 1e6))
            if self._phone_full_dt_ns != dt_ns:
                self._next_phone_full_ns = None
                self._phone_full_dt_ns = dt_ns
            rows, self._next_phone_full_ns = self.store.phone_full(
                count, dt_ms, self._next_phone_full_ns
            )
            self._line(f"OK {len(rows)}")
            for row in rows:
                self._line(",".join(_number_text(value) for value in row))
            return
        raise ProtocolError(
            "use PING, STATUS, LATEST, LATESTFULL, PHONE, PHONEFULL, BLOCK, or PAIR"
        )


class CatmanTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True

    def __init__(self, address: tuple[str, int], store: SampleStore) -> None:
        self.store = store
        super().__init__(address, CatmanRequestHandler)

    def server_bind(self) -> None:
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def bind_phone_udp_socket(host: str, port: int) -> socket.socket:
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        udp.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        udp.bind((host, port))
    except BaseException:
        udp.close()
        raise
    return udp


def parse_phone_batch(payload: bytes, received_ns: int | None = None) -> list[Sample]:
    """Parse a browser batch and reconstruct sample spacing at laptop arrival.

    HTTP/ADB delivers several sensor events in one request.  Anchoring the
    newest event at request arrival and using phone timestamp deltas avoids
    assigning the exact same arrival time to the whole batch.
    """

    try:
        raw = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError("sample batch must be valid UTF-8 JSON") from exc
    items = raw if isinstance(raw, list) else [raw]
    if not items or len(items) > 1000 or not all(isinstance(item, dict) for item in items):
        raise ProtocolError("sample batch must contain 1 to 1000 JSON objects")
    now_ns = time.perf_counter_ns() if received_ns is None else received_ns
    parsed = [
        parse_sample(json.dumps(item), forced_source="phone", arrival_ns=now_ns)
        for item in items
    ]
    newest_source_s = max(sample.source_time_s for sample in parsed)
    result: list[Sample] = []
    for sample in parsed:
        relative_s = newest_source_s - sample.source_time_s
        if relative_s < 0 or relative_s > 60:
            raise ProtocolError("sample batch timestamp span must be between 0 and 60 seconds")
        result.append(
            Sample(
                source="phone",
                source_time_s=sample.source_time_s,
                seq=sample.seq,
                ax=sample.ax,
                ay=sample.ay,
                az=sample.az,
                arrival_ns=now_ns - round(relative_s * 1e9),
                linear_ax=sample.linear_ax,
                linear_ay=sample.linear_ay,
                linear_az=sample.linear_az,
            )
        )
    return result


class PhoneHTTPHandler(http.server.BaseHTTPRequestHandler):
    server_version = "catman-phone-usb/1"

    @property
    def store(self) -> SampleStore:
        return self.server.store  # type: ignore[attr-defined, no-any-return]

    def _reply(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        if self.path in ("/", "/index.html"):
            self._reply(200, PHONE_PAGE.encode("utf-8"), "text/html; charset=utf-8")
        elif self.path == "/status":
            body = json.dumps(self.store.status(), separators=(",", ":")).encode("utf-8")
            self._reply(200, body, "application/json")
        else:
            self._reply(404, b"not found", "text/plain")

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        if self.path != "/samples":
            self._reply(404, b"not found", "text/plain")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > 1_000_000:
                raise ProtocolError("request body must be between 1 byte and 1 MB")
            samples = parse_phone_batch(self.rfile.read(length))
            for sample in samples:
                self.store.add(sample)
            body = json.dumps({"accepted": len(samples)}).encode("ascii")
            self._reply(200, body, "application/json")
        except (ProtocolError, ValueError) as exc:
            self.store.reject("phone")
            self._reply(400, str(exc).encode("utf-8"), "text/plain; charset=utf-8")

    def log_message(self, format: str, *args: object) -> None:
        return


class PhoneHTTPServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], store: SampleStore) -> None:
        self.store = store
        super().__init__(address, PhoneHTTPHandler)


class PhoneNativeRequestHandler(socketserver.StreamRequestHandler):
    """Receive newline-delimited samples from the native Android app."""

    @property
    def store(self) -> SampleStore:
        return self.server.store  # type: ignore[attr-defined, no-any-return]

    def handle(self) -> None:
        sequence = 0
        print("Native Android accelerometer connected.", flush=True)
        while True:
            line = self.rfile.readline(65_536)
            if not line:
                return
            try:
                sample = parse_sample(
                    line,
                    forced_source="phone",
                    default_seq=sequence,
                )
                sequence = max(sequence + 1, sample.seq + 1)
                self.store.add(sample)
            except ProtocolError as exc:
                _report_rejected(self.store, "phone", exc)


class PhoneNativeTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True

    def __init__(self, address: tuple[str, int], store: SampleStore) -> None:
        self.store = store
        super().__init__(address, PhoneNativeRequestHandler)

    def server_bind(self) -> None:
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def configure_adb_reverse(adb: str, port: int) -> str:
    executable = shutil.which(adb)
    if executable is None and adb == "adb":
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        standard = os.path.join(local_app_data, "Android", "Sdk", "platform-tools", "adb.exe")
        if os.path.isfile(standard):
            executable = standard
    if executable is None:
        raise RuntimeError(
            f"ADB was not found ({adb!r}). Install Android SDK Platform-Tools, "
            "add adb.exe to PATH, or pass --adb C:\\path\\to\\adb.exe."
        )
    devices = subprocess.run(
        [executable, "devices"], capture_output=True, text=True, timeout=10, check=True
    ).stdout.splitlines()[1:]
    ready = [line.split()[0] for line in devices if line.strip().endswith("\tdevice")]
    if len(ready) != 1:
        states = ", ".join(line.strip() for line in devices if line.strip()) or "none"
        raise RuntimeError(
            "Exactly one authorized Android device is required; adb devices returned: "
            + states
        )
    subprocess.run(
        [executable, "-s", ready[0], "reverse", f"tcp:{port}", f"tcp:{port}"],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    return executable


def remove_adb_reverse(adb: str, port: int) -> None:
    subprocess.run(
        [adb, "reverse", "--remove", f"tcp:{port}"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )


def _report_rejected(store: SampleStore, source: str, exc: Exception) -> None:
    store.reject(source)
    print(f"[{source}] rejected sample: {exc}", file=sys.stderr)


def _free_port(port: int) -> None:
    """Kill whichever local process is listening on *port* so we can bind it.

    Works on Windows (netstat -ano) and Linux/macOS (ss / lsof fallback).
    Silently does nothing if the port is already free.
    """
    import signal

    pids: list[int] = []

    if sys.platform == "win32":
        try:
            out = subprocess.check_output(
                ["netstat", "-ano", "-p", "TCP"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
            for line in out.splitlines():
                parts = line.split()
                # format: Proto  Local  Foreign  State  PID
                if len(parts) < 5:
                    continue
                local = parts[1]
                state = parts[3].upper()
                pid_str = parts[4]
                if state == "LISTENING" and local.endswith(f":{port}"):
                    try:
                        pids.append(int(pid_str))
                    except ValueError:
                        pass
        except Exception:
            pass
        for pid in pids:
            try:
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(pid)],
                    capture_output=True,
                    timeout=5,
                )
                print(f"[bridge] freed port {port}: killed PID {pid}", flush=True)
            except Exception:
                pass
    else:
        # Try ss first, fall back to lsof
        for cmd, parse in [
            (
                ["ss", "-tlnp", f"sport = :{port}"],
                lambda out: [
                    int(m.group(1))
                    for line in out.splitlines()
                    for m in [__import__("re").search(r"pid=(\d+)", line)]
                    if m
                ],
            ),
            (
                ["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"],
                lambda out: [
                    int(p) for p in out.split() if p.strip().isdigit()
                ],
            ),
        ]:
            try:
                out = subprocess.check_output(
                    cmd, text=True, stderr=subprocess.DEVNULL, timeout=5
                )
                pids = parse(out)
                break
            except Exception:
                continue
        for pid in pids:
            try:
                os.kill(pid, signal.SIGTERM)
                print(f"[bridge] freed port {port}: sent SIGTERM to PID {pid}", flush=True)
            except Exception:
                pass

    if pids:
        time.sleep(0.3)  # give the OS a moment to release the socket


def phone_udp_worker(
    store: SampleStore,
    stop: threading.Event,
    udp: socket.socket,
) -> None:
    sequence = 0
    with udp:
        udp.settimeout(0.5)
        while not stop.is_set():
            try:
                datagram, _sender = udp.recvfrom(65_535)
            except socket.timeout:
                continue
            except OSError:
                if stop.is_set():
                    return
                raise
            for line in datagram.splitlines() or [datagram]:
                try:
                    sample = parse_sample(
                        line,
                        forced_source="phone",
                        default_seq=sequence,
                    )
                    sequence = max(sequence + 1, sample.seq + 1)
                    store.add(sample)
                except ProtocolError as exc:
                    _report_rejected(store, "phone", exc)


def arduino_serial_worker(
    store: SampleStore,
    stop: threading.Event,
    port: str,
    baud: int,
) -> None:
    try:
        import serial  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "pyserial is required for --arduino-com; install it with "
            "'py -3 -m pip install pyserial'"
        ) from exc

    sequence = 0
    while not stop.is_set():
        try:
            with serial.Serial(port, baudrate=baud, timeout=0.25) as device:
                print(f"Arduino serial input: {port} at {baud} baud")
                while not stop.is_set():
                    line = device.readline()
                    if not line:
                        continue
                    try:
                        sample = parse_sample(
                            line,
                            forced_source="arduino",
                            default_seq=sequence,
                        )
                        sequence = max(sequence + 1, sample.seq + 1)
                        store.add(sample)
                    except ProtocolError as exc:
                        _report_rejected(store, "arduino", exc)
        except Exception as exc:
            if stop.is_set():
                return
            print(f"[arduino] serial connection failed: {exc}; retrying", file=sys.stderr)
            stop.wait(2.0)


def simulator_worker(store: SampleStore, stop: threading.Event, rate_hz: float) -> None:
    if not math.isfinite(rate_hz) or rate_hz <= 0:
        raise ValueError("simulation rate must be greater than zero")
    period_s = 1.0 / rate_hz
    started = time.perf_counter()
    deadline = started
    sequence = 0
    while not stop.is_set():
        now = time.perf_counter()
        elapsed = now - started
        base = 2.0 * math.pi * 1.7 * elapsed
        arrival_ns = time.perf_counter_ns()
        store.add(
            Sample(
                "phone",
                elapsed,
                sequence,
                2.0 * math.sin(base),
                1.2 * math.cos(base * 0.7),
                9.80665 + 0.35 * math.sin(base * 1.3),
                arrival_ns,
                linear_ax=2.0 * math.sin(base),
                linear_ay=1.2 * math.cos(base * 0.7),
                linear_az=0.35 * math.sin(base * 1.3),
            )
        )
        store.add(
            Sample(
                "arduino",
                elapsed,
                sequence,
                1.98 * math.sin(base - 0.04),
                1.19 * math.cos(base * 0.7 - 0.04),
                9.80665 + 0.34 * math.sin(base * 1.3 - 0.04),
                arrival_ns,
            )
        )
        sequence += 1
        deadline += period_s
        stop.wait(max(0.0, deadline - time.perf_counter()))


def phone_console_worker(store: SampleStore, stop: threading.Event) -> None:
    """Print the newest phone sample at a readable rate for bench testing."""

    last_seq: int | None = None
    while not stop.wait(0.2):
        sample = store.buffers["phone"].latest()
        if sample is None or sample.seq == last_seq:
            continue
        last_seq = sample.seq
        age_ms = max(0.0, (time.perf_counter_ns() - sample.arrival_ns) / 1e6)
        print(
            f"[phone] seq={sample.seq:7d}  "
            f"X={sample.ax:9.4f}  Y={sample.ay:9.4f}  Z={sample.az:9.4f} m/s^2  "
            + (
                f"LIN=({sample.linear_ax:8.4f}, {sample.linear_ay:8.4f}, "
                f"{sample.linear_az:8.4f}) m/s^2  "
                if sample.linear_ax is not None
                and sample.linear_ay is not None
                and sample.linear_az is not None
                else "LIN=(unavailable)  "
            )
            + f"age={age_ms:6.1f} ms",
            flush=True,
        )


def _thread(target: object, *args: object, name: str) -> threading.Thread:
    thread = threading.Thread(target=target, args=args, name=name, daemon=True)  # type: ignore[arg-type]
    thread.start()
    return thread


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Feed Android phone acceleration to catman EasyScript over USB/ADB."
    )
    parser.add_argument("--tcp-host", default="127.0.0.1")
    parser.add_argument("--tcp-port", type=int, default=15_000)
    parser.add_argument("--phone-udp-host", default="0.0.0.0")
    parser.add_argument("--phone-udp-port", type=int, default=9_000)
    parser.add_argument(
        "--phone-input",
        choices=("usb", "udp"),
        default="usb",
        help="phone transport (default: usb via Android ADB reverse tunnel)",
    )
    parser.add_argument("--phone-http-port", type=int, default=8_765)
    parser.add_argument("--phone-native-port", type=int, default=8_766)
    parser.add_argument("--adb", default="adb", help="adb executable or full path")
    parser.add_argument(
        "--no-adb-reverse",
        action="store_true",
        help="serve the phone page locally without configuring ADB (for tests)",
    )
    parser.add_argument("--arduino-com", help="Arduino virtual COM port, e.g. COM3")
    parser.add_argument("--arduino-baud", type=int, default=115_200)
    parser.add_argument("--buffer-size", type=int, default=10_000)
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="generate both sources locally instead of opening UDP/serial inputs",
    )
    parser.add_argument("--simulate-rate", type=float, default=100.0)
    parser.add_argument(
        "--print-phone",
        action="store_true",
        help="print live phone X/Y/Z samples in the console",
    )
    return parser


def run(args: argparse.Namespace) -> int:
    if not 1 <= args.tcp_port <= 65_535:
        raise SystemExit("--tcp-port must be between 1 and 65535")
    if not 1 <= args.phone_udp_port <= 65_535:
        raise SystemExit("--phone-udp-port must be between 1 and 65535")
    if not 1 <= args.phone_http_port <= 65_535:
        raise SystemExit("--phone-http-port must be between 1 and 65535")
    if not 1 <= args.phone_native_port <= 65_535:
        raise SystemExit("--phone-native-port must be between 1 and 65535")
    if args.buffer_size < 2:
        raise SystemExit("--buffer-size must be at least 2")
    try:
        tcp_address = socket.gethostbyname(args.tcp_host)
    except socket.gaierror as exc:
        raise SystemExit(f"--tcp-host cannot be resolved: {args.tcp_host}") from exc
    if not ipaddress.ip_address(tcp_address).is_loopback:
        raise SystemExit("--tcp-host must resolve to a loopback address")
    args.tcp_host = tcp_address
    if args.simulate and (not math.isfinite(args.simulate_rate) or args.simulate_rate <= 0):
        raise SystemExit("--simulate-rate must be greater than zero")
    if not args.simulate and args.arduino_com:
        try:
            __import__("serial")
        except ImportError as exc:
            raise SystemExit(
                "pyserial is required for --arduino-com; install it with "
                "'py -3 -m pip install pyserial'"
            ) from exc

    # Free any ports still held by a previous bridge instance.
    _free_port(args.tcp_port)
    _free_port(args.phone_http_port)
    _free_port(args.phone_native_port)

    store = SampleStore(args.buffer_size)
    stop = threading.Event()
    workers: list[threading.Thread] = []
    phone_socket: socket.socket | None = None
    phone_http: PhoneHTTPServer | None = None
    phone_native: PhoneNativeTCPServer | None = None
    adb_executable: str | None = None

    if not args.simulate:
        if args.phone_input == "udp":
            try:
                phone_socket = bind_phone_udp_socket(
                    args.phone_udp_host,
                    args.phone_udp_port,
                )
            except OSError as exc:
                raise SystemExit(
                    "cannot bind phone UDP input "
                    f"{args.phone_udp_host}:{args.phone_udp_port}: {exc}"
                ) from exc
        else:
            try:
                phone_http = PhoneHTTPServer(("127.0.0.1", args.phone_http_port), store)
                phone_native = PhoneNativeTCPServer(
                    ("127.0.0.1", args.phone_native_port), store
                )
            except OSError as exc:
                if phone_http is not None:
                    phone_http.server_close()
                raise SystemExit(
                    "cannot bind phone USB input on localhost ports "
                    f"{args.phone_http_port}/{args.phone_native_port}: {exc}"
                ) from exc

    try:
        server = CatmanTCPServer((args.tcp_host, args.tcp_port), store)
    except OSError as exc:
        if phone_socket is not None:
            phone_socket.close()
        if phone_http is not None:
            phone_http.server_close()
        if phone_native is not None:
            phone_native.server_close()
        raise SystemExit(
            f"cannot bind Catman TCP endpoint {args.tcp_host}:{args.tcp_port}: {exc}"
        ) from exc

    if phone_http is not None and not args.no_adb_reverse:
        try:
            adb_executable = configure_adb_reverse(args.adb, args.phone_http_port)
            configure_adb_reverse(args.adb, args.phone_native_port)
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            phone_http.server_close()
            if phone_native is not None:
                phone_native.server_close()
            server.server_close()
            raise SystemExit(f"cannot configure Android USB connection: {exc}") from exc

    if args.simulate:
        workers.append(
            _thread(
                simulator_worker,
                store,
                stop,
                args.simulate_rate,
                name="simulator",
            )
        )
        print(f"Simulation input: phone + Arduino at {args.simulate_rate:g} Hz")
    else:
        if args.phone_input == "udp":
            assert phone_socket is not None
            workers.append(
                _thread(
                    phone_udp_worker,
                    store,
                    stop,
                    phone_socket,
                    name="phone-udp",
                )
            )
            print(f"Phone UDP input: {args.phone_udp_host}:{args.phone_udp_port}")
        else:
            assert phone_http is not None
            workers.append(_thread(phone_http.serve_forever, name="phone-usb-http"))
            assert phone_native is not None
            workers.append(_thread(phone_native.serve_forever, name="phone-native-tcp"))
            print(f"Phone USB page: http://127.0.0.1:{args.phone_http_port}")
            print(f"Native Android input: 127.0.0.1:{args.phone_native_port}")
            if args.no_adb_reverse:
                print("ADB reverse disabled; page is available only on this laptop.")
            else:
                print("On the Android phone, open the URL above in Chrome and tap Start.")
        if args.arduino_com:
            workers.append(
                _thread(
                    arduino_serial_worker,
                    store,
                    stop,
                    args.arduino_com,
                    args.arduino_baud,
                    name="arduino-serial",
                )
            )
        else:
            print("Arduino input disabled (pass --arduino-com COMx to enable it)")

    if args.print_phone:
        workers.append(_thread(phone_console_worker, store, stop, name="phone-console"))
        print("Console monitor enabled: waiting for phone accelerometer samples...")

    print(f"Catman TCP endpoint: {args.tcp_host}:{server.server_address[1]}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever(poll_interval=0.001)  # 1 ms keeps up with 300 Hz
    except KeyboardInterrupt:
        print("Stopping bridge...")
    finally:
        stop.set()
        server.shutdown()
        server.server_close()
        if phone_http is not None:
            phone_http.shutdown()
            phone_http.server_close()
        if phone_native is not None:
            phone_native.shutdown()
            phone_native.server_close()
        if adb_executable is not None:
            remove_adb_reverse(adb_executable, args.phone_http_port)
            remove_adb_reverse(adb_executable, args.phone_native_port)
        for worker in workers:
            worker.join(timeout=2.5)
    return 0


def main(argv: Iterable[str] | None = None) -> int:
    return run(build_parser().parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
