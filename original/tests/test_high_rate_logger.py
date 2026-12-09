from __future__ import annotations

import json
import sqlite3
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from bridge.catman_bridge import Sample
from tools.high_rate_logger import (
    DropOldestQueue,
    Record,
    SQLiteBatchWriter,
    load_motion_sequence,
    phone_record,
)


class QueueTests(unittest.TestCase):
    def test_full_queue_drops_oldest_and_counts_loss(self) -> None:
        records = DropOldestQueue(2)
        records.put(Record("phone", 1, seq=1))
        records.put(Record("phone", 2, seq=2))
        records.put(Record("phone", 3, seq=3))

        self.assertEqual(records.dropped, 1)
        self.assertEqual(records.accepted, 3)
        self.assertEqual(records.get(0).seq, 2)
        records.task_done()
        self.assertEqual(records.get(0).seq, 3)
        records.task_done()


class RecordTests(unittest.TestCase):
    def test_phone_conversion_keeps_raw_and_linear_values(self) -> None:
        record = phone_record(Sample(
            source="phone", source_time_s=1.25, seq=8,
            ax=1.0, ay=2.0, az=3.0, arrival_ns=99,
            linear_ax=0.1, linear_ay=0.2, linear_az=0.3,
        ))
        self.assertEqual(record.source_time_ns, 1_250_000_000)
        self.assertEqual((record.ax, record.ay, record.az), (1.0, 2.0, 3.0))
        self.assertEqual(
            (record.linear_ax, record.linear_ay, record.linear_az),
            (0.1, 0.2, 0.3),
        )

    def test_supplied_motion_sequence_has_safe_explicit_speed_limits(self) -> None:
        specification = load_motion_sequence(
            Path(__file__).resolve().parents[1] / "kinova_linear_sequence.json"
        )
        self.assertEqual(len(specification["poses"]), 3)
        self.assertGreater(float(specification["linear_speed_m_s"]), 0)
        self.assertLessEqual(float(specification["linear_speed_m_s"]), 0.10)
        self.assertLessEqual(float(specification["angular_speed_deg_s"]), 20.0)

class WriterTests(unittest.TestCase):
    def test_writer_persists_every_queued_record_and_metadata(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "capture.sqlite3"
            records = DropOldestQueue(10)
            stop = threading.Event()
            writer = SQLiteBatchWriter(path, batch_size=2, flush_s=0.01)
            thread = threading.Thread(
                target=writer.run,
                args=(records, stop, {"test": True}),
            )
            thread.start()
            for seq in range(5):
                records.put(Record("phone", seq, seq=seq, ax=float(seq)))
            deadline = time.monotonic() + 2
            while writer.written < 5 and time.monotonic() < deadline:
                time.sleep(0.01)
            stop.set()
            thread.join(2)
            self.assertFalse(thread.is_alive())

            connection = sqlite3.connect(path)
            try:
                rows = connection.execute(
                    "SELECT seq, ax FROM samples ORDER BY id"
                ).fetchall()
                metadata = dict(connection.execute(
                    "SELECT key, value_json FROM metadata"
                ).fetchall())
            finally:
                connection.close()
            self.assertEqual(rows, [(i, float(i)) for i in range(5)])
            self.assertEqual(json.loads(metadata["written_records"]), 5)
            self.assertEqual(json.loads(metadata["dropped_records"]), 0)


if __name__ == "__main__":
    unittest.main()
