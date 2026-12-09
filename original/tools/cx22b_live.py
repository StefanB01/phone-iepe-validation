"""Receiver for the native catman Remote (UDP output) measurement stream."""

from __future__ import annotations

import math
import socket
import struct
import threading
import time
from dataclasses import dataclass
from typing import Callable


HEADER = struct.Struct("<HHI")
# catman 5.6 on CX22B uses the literal two-byte marker b"#0".
PACKET_IDENTIFIERS = (0, int.from_bytes(b"#0", "little"))
COUNTER_MASK = (1 << 32) - 1


@dataclass(frozen=True, slots=True)
class CatmanSample:
    sequence: int
    arrival_ns: int
    source_time_ns: int
    values: tuple[float, ...]


class CatmanUDP:
    """One DAQ job per capture; all selected channels use one time group."""

    def __init__(self, count: int, time_channel: int, precision: int) -> None:
        if not (1 <= count <= 4096 and time_channel in (1, 2, 3) and precision in (32, 64)):
            raise ValueError("Configuratie catman UDP invalida")
        self.count = count
        self.time_index = time_channel - 1
        self.payload = struct.Struct(f"<{count + 3}{'f' if precision == 32 else 'd'}")
        self.sequence: int | None = None
        self.latest: CatmanSample | None = None
        self.received = 0
        self.missing = 0
        self.malformed = 0
        self.duplicate_or_old = 0
        self.first_invalid: str | None = None

    def _reject(self, reason: str) -> None:
        self.malformed += 1
        if self.first_invalid is None:
            self.first_invalid = reason

    def decode(self, packet: bytes, arrival_ns: int) -> CatmanSample | None:
        if len(packet) != HEADER.size + self.payload.size:
            self._reject(f"{len(packet)} octeti; astept {HEADER.size + self.payload.size}")
            return None
        identifier, count, sequence = HEADER.unpack_from(packet)
        # The payload length is checked against the exact configured schema;
        # accept a count that includes or excludes the three time channels.
        if identifier not in PACKET_IDENTIFIERS or count not in (self.count, self.count + 3):
            self._reject(f"antet: id={identifier}, canale={count}, configurate={self.count}")
            return None
        values = self.payload.unpack_from(packet, HEADER.size)
        if not all(map(math.isfinite, values)) or abs(values[self.time_index]) >= 9.22e9:
            self._reject("valoare nefinita sau timp in afara domeniului")
            return None
        source_time_ns = round(values[self.time_index] * 1e9)
        if self.sequence is not None:
            delta = (sequence - self.sequence) & COUNTER_MASK
            if delta == 0 or delta >= 1 << 31:
                self.duplicate_or_old += 1
                return None
            self.missing += delta - 1
        self.sequence = sequence
        self.received += 1
        sample = CatmanSample(sequence, arrival_ns, source_time_ns, values[3:])
        self.latest = sample
        return sample

    def stats(self) -> dict[str, int]:
        return {
            "received": self.received,
            "missing_packets": self.missing,
            "malformed_packets": self.malformed,
            "duplicates_or_old": self.duplicate_or_old,
        }

    def serve(
        self,
        listener: socket.socket,
        peer_ip: str,
        on_sample: Callable[[CatmanSample], None],
        stop: threading.Event,
    ) -> None:
        listener.settimeout(0.1)
        while not stop.is_set():
            try:
                packet, (ip, _) = listener.recvfrom(65535)
            except socket.timeout:
                continue
            arrival_ns = time.perf_counter_ns()
            if ip != peer_ip:
                continue
            sample = self.decode(packet, arrival_ns)
            if sample is not None:
                on_sample(sample)


def bind_listener(ip: str, port: int) -> socket.socket:
    listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 * 1024)
        listener.bind((ip, port))
        return listener
    except OSError:
        listener.close()
        raise
