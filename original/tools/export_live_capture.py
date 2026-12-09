#!/usr/bin/env python3
"""Convert a phone+Kinova SQLite capture to the existing EE/phone CSV format.

Each source is filtered on its own native timestamps.  Output rows follow real
phone samples and contain the nearest real Kinova sample; values are never
interpolated.
"""

from __future__ import annotations

import argparse
import csv
import sqlite3
from pathlib import Path

import numpy as np

try:
    from tools.measurement_signal import zero_phase_fir_highpass
except ImportError:  # direct execution from inside the tools directory
    from measurement_signal import zero_phase_fir_highpass


def read_source(connection: sqlite3.Connection, source: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    rows = connection.execute(
        "SELECT arrival_ns, seq, ax, ay, az FROM samples "
        "WHERE source=? AND ax IS NOT NULL AND ay IS NOT NULL AND az IS NOT NULL "
        "ORDER BY arrival_ns",
        (source,),
    ).fetchall()
    if len(rows) < 10:
        raise ValueError(f"Captura contine prea putine date pentru sursa {source!r}: {len(rows)}")
    raw = np.asarray(rows, dtype=float)
    return raw[:, 0].astype(np.int64), raw[:, 1].astype(np.int64), raw[:, 2:5]


def nearest_indices(source_times: np.ndarray, target_times: np.ndarray) -> np.ndarray:
    right = np.clip(np.searchsorted(source_times, target_times), 0, source_times.size - 1)
    left = np.clip(right - 1, 0, source_times.size - 1)
    return np.where(
        np.abs(source_times[right] - target_times) < np.abs(source_times[left] - target_times),
        right,
        left,
    )


def estimated_rate(times_ns: np.ndarray) -> float:
    differences = np.diff(times_ns)
    if np.any(differences <= 0):
        raise ValueError("Timestamp-urile nu sunt strict crescatoare")
    return 1e9 / float(np.median(differences))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--output", type=Path, default=Path("captures/ee_phone_from_live.csv"))
    parser.add_argument("--highpass", type=float, default=0.4, help="cutoff Hz, identic pentru ambele surse")
    args = parser.parse_args()

    connection = sqlite3.connect(args.capture)
    try:
        phone_t, phone_seq, phone_raw = read_source(connection, "phone")
        kinova_t, kinova_seq, kinova_raw = read_source(connection, "kinova")
    finally:
        connection.close()

    start = max(int(phone_t[0]), int(kinova_t[0]))
    end = min(int(phone_t[-1]), int(kinova_t[-1]))
    phone_mask = (phone_t >= start) & (phone_t <= end)
    phone_t = phone_t[phone_mask]
    phone_seq = phone_seq[phone_mask]
    phone_raw = phone_raw[phone_mask]
    kinova_mask = (kinova_t >= start) & (kinova_t <= end)
    kinova_t = kinova_t[kinova_mask]
    kinova_seq = kinova_seq[kinova_mask]
    kinova_raw = kinova_raw[kinova_mask]

    phone_rate = estimated_rate(phone_t)
    kinova_rate = estimated_rate(kinova_t)
    phone_linear = zero_phase_fir_highpass(phone_raw, phone_rate, args.highpass)
    kinova_linear = zero_phase_fir_highpass(kinova_raw, kinova_rate, args.highpass)
    indices = nearest_indices(kinova_t, phone_t)
    kinova_on_phone = kinova_linear[indices]
    origin = int(phone_t[0])

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "Timestamp", "Elapsed_s",
            "EE_Linear_X", "EE_Linear_Y", "EE_Linear_Z",
            "Phone_Linear_X", "Phone_Linear_Y", "Phone_Linear_Z",
            "Phone_Seq", "Kinova_Seq", "Kinova_Time_Error_ms",
        ])
        for row in range(phone_t.size):
            kinova_index = indices[row]
            writer.writerow([
                int(phone_t[row]), (int(phone_t[row]) - origin) / 1e9,
                *kinova_on_phone[row], *phone_linear[row],
                int(phone_seq[row]), int(kinova_seq[kinova_index]),
                (int(kinova_t[kinova_index]) - int(phone_t[row])) / 1e6,
            ])
    print(f"Telefon: {phone_t.size} esantioane, {phone_rate:.2f} Hz")
    print(f"Kinova: {kinova_t.size} esantioane, {kinova_rate:.2f} Hz")
    print(f"CSV fara interpolare: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
