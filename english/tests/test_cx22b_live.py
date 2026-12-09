from __future__ import annotations

import json
import socket
import sqlite3
import struct
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools.cx22b_live import CatmanUDP, bind_listener
from tools.high_rate_logger import main, quantumx_record
from tools.sqlite_capture_to_csv import export_capture


class CatmanUDPTests(unittest.TestCase):
    def test_accepts_literal_catman_56_marker(self) -> None:
        receiver = CatmanUDP(3, time_channel=1, precision=64)
        packet = struct.pack("<2sHI6d", b"#0", 6, 42, 0.5, 0, 0, 1, 2, 3)
        sample = receiver.decode(packet, 123)
        self.assertIsNotNone(sample)
        self.assertEqual((sample.sequence, sample.source_time_ns, sample.values),
                         (42, 500_000_000, (1, 2, 3)))

    def test_preserves_fractional_time_axis_order_and_values(self) -> None:
        receiver = CatmanUDP(4, time_channel=2, precision=64)
        sample = receiver.decode(struct.pack("<HHI7d", 0, 7, 15, 0, 0.125, 0, 99, 3, -1, 2), 700)
        self.assertIsNotNone(sample)
        record = quantumx_record(sample, ["skip", "z", "x", "y"])
        self.assertEqual((record.source, record.arrival_ns, record.source_time_ns, record.seq),
                         ("quantumx", 700, 125_000_000, 15))
        self.assertEqual((record.ax, record.ay, record.az), (-1, 2, 3))

    def test_counts_losses_wraparound_and_invalid_packets(self) -> None:
        receiver = CatmanUDP(1, time_channel=1, precision=32)

        def packet(seq: int, identifier: int = 0) -> bytes:
            return struct.pack("<HHI4f", identifier, 1, seq, 0.25, 0, 0, -1)

        self.assertIsNotNone(receiver.decode(packet(0xffffffff), 100))
        self.assertIsNotNone(receiver.decode(packet(0), 101))
        self.assertIsNone(receiver.decode(packet(3, identifier=1), 102))
        self.assertIsNone(receiver.decode(packet(1)[:-1], 103))
        self.assertIsNotNone(receiver.decode(packet(3), 104))
        self.assertIsNone(receiver.decode(packet(3), 105))
        self.assertIsNone(receiver.decode(packet(2), 106))
        self.assertEqual(receiver.stats(), {
            "received": 3, "missing_packets": 2, "malformed_packets": 2, "duplicates_or_old": 2,
        })

    def test_udp_through_logger_and_csv(self) -> None:
        with TemporaryDirectory() as tmp, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            capture = Path(tmp) / "udp-only-test.sqlite3"
            with bind_listener("127.0.0.1", 0) as reserved:
                port = reserved.getsockname()[1]
                ready = threading.Event()

                def real_bound_socket(_ip: str, _port: int) -> socket.socket:
                    ready.set()
                    return reserved

                def send_example_packets() -> None:
                    if ready.wait(2):
                        for seq in (10, 12, 13):
                            sender.sendto(struct.pack("<HHI6d", 0, 6, seq, seq / 100, 0, 0, -1, 2, 3),
                                          ("127.0.0.1", port))
                            time.sleep(0.02)

                thread = threading.Thread(target=send_example_packets)
                thread.start()
                try:
                    with patch("tools.high_rate_logger.bind_listener", side_effect=real_bound_socket):
                        result = main(["--disable-phone", "--disable-kinova", "--quantumx",
                                       "--quantumx-bind", "127.0.0.1", "--quantumx-peer", "127.0.0.1",
                                       "--quantumx-port", str(port), "--duration", "0.4", "--output", str(capture)])
                finally:
                    thread.join(3)

            self.assertEqual(result, 0)
            with closing(sqlite3.connect(capture)) as database:
                rows = database.execute("SELECT source,seq,source_time_ns,ax,ay,az FROM samples ORDER BY id").fetchall()
                stats = json.loads(database.execute("SELECT value_json FROM metadata WHERE key='quantumx_udp'").fetchone()[0])
            self.assertEqual(rows, [("quantumx", seq, seq * 10_000_000, -1, 2, 3) for seq in (10, 12, 13)])
            self.assertEqual(stats["missing_packets"], 1)
            self.assertEqual(export_capture(capture, capture.with_suffix(".csv")), 3)


if __name__ == "__main__":
    unittest.main()
