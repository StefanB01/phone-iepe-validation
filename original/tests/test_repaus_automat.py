import json
import sqlite3
import unittest

from buletin_testare.repaus_automat import SECOND, validate_capture


class StationaryValidationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE metadata (key TEXT, value_json TEXT);
            CREATE TABLE samples (source TEXT, arrival_ns INTEGER, source_time_ns INTEGER,
                ax REAL, ay REAL, az REAL, linear_ax REAL, linear_ay REAL, linear_az REAL,
                linear_timestamp_ns INTEGER);
        """)
        self.db.executemany("INSERT INTO metadata VALUES (?,?)", [("dropped_records", "0"),
            ("quantumx_udp", json.dumps(dict(missing_packets=0, malformed_packets=0, duplicates_or_old=0)))])
        for source in ("phone", "quantumx", "kinova"):
            for i in range(6):
                n = i * SECOND // 4
                linear = (0.01, 0, 0, n) if source == "phone" else (None,) * 4
                self.db.execute("INSERT INTO samples VALUES (?,?,?,?,?,?,?,?,?,?)",
                                (source, n, n, 0.1, 0.2, 0.3, *linear))

    def test_accepts_complete_capture_and_reports_independent_linear_rate(self):
        status = validate_capture(self.db, min_common_s=1, expected_quantumx_hz=4)
        self.assertTrue(status["ok"])
        self.assertEqual(status["common_seconds"], 1.25)
        self.assertEqual(status["phone_linear_rate_hz"], 4)
        self.assertAlmostEqual(status["stationary_axes"]["phone"]["ax"]["mean_m_s2"], 0.1)

    def test_missing_source_is_reported(self):
        self.db.execute("DELETE FROM samples WHERE source='kinova'")
        self.assertEqual(validate_capture(self.db)["missing_sources"], ["kinova"])

    def test_loss_wrong_rate_and_stale_linear_are_not_valid(self):
        self.db.execute("UPDATE metadata SET value_json=? WHERE key='quantumx_udp'",
                        (json.dumps(dict(missing_packets=3, malformed_packets=0, duplicates_or_old=0)),))
        self.db.execute("UPDATE samples SET linear_timestamp_ns=1 WHERE source='phone'")
        status = validate_capture(self.db, min_common_s=1, expected_quantumx_hz=10)
        self.assertFalse(status["ok"])
        self.assertIsNone(status["phone_linear_rate_hz"])
        self.assertEqual(len(status["issues"]), 3)


if __name__ == "__main__":
    unittest.main()
