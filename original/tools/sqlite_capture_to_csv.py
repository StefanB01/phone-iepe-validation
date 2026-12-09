#!/usr/bin/env python3
"""Export every stored capture row from SQLite to a lossless long-form CSV."""

from __future__ import annotations

import argparse
import csv
import sqlite3
from pathlib import Path


def export_capture(database: Path, output: Path) -> int:
    connection = sqlite3.connect(database)
    try:
        cursor = connection.execute("SELECT * FROM samples ORDER BY arrival_ns, id")
        headers = [description[0] for description in cursor.description]
        output.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        with output.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(headers)
            while True:
                rows = cursor.fetchmany(4096)
                if not rows:
                    break
                writer.writerows(rows)
                count += len(rows)
        return count
    finally:
        connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = args.output or args.capture.with_suffix(".csv")
    count = export_capture(args.capture, output)
    print(f"CSV brut creat: {output} ({count} randuri)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
