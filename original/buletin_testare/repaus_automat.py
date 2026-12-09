"""Capture and validate an unattended stationary run. Never commands motion."""

import argparse
import json
import math
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
SOURCES = ("phone", "kinova", "quantumx")
SECOND = 10**9
QUANTUMX_PROFILES_HZ = (300.0, 4800.0)


def validate_capture(db, min_common_s=60.0, expected_quantumx_hz=None):
    streams = {
        source: [r[0] for r in db.execute(
            "SELECT arrival_ns FROM samples WHERE source=? ORDER BY arrival_ns", (source,)
        )] for source in SOURCES
    }
    meta = {k: json.loads(v) for k, v in db.execute("SELECT key,value_json FROM metadata")}
    if not all(streams.values()):
        return {"ok": False, "missing_sources": [s for s in SOURCES if not streams[s]],
                "samples": {s: len(xs) for s, xs in streams.items()}}
    start = max(xs[0] for xs in streams.values())
    end = min(xs[-1] for xs in streams.values())
    # Small guard against occasional arrival jitter; retain the entire raw capture.
    gap_limit_ns = 500_000_000
    gaps = {s: max((b - a for a, b in zip(xs, xs[1:]) if a < end and b > start), default=0)
            for s, xs in streams.items()}
    udp = meta.get("quantumx_udp", {})
    rates = {}
    for name, count, first, last in db.execute(
            "SELECT source, COUNT(*), MIN(COALESCE(source_time_ns,arrival_ns)), "
            "MAX(COALESCE(source_time_ns,arrival_ns)) FROM samples "
            "WHERE arrival_ns BETWEEN ? AND ? GROUP BY source", (start, end)):
        if last > first:
            rates[name] = round((count - 1) * SECOND / (last - first), 3)
    cols = ("ax", "ay", "az")
    stationary = {}
    def stats_row(names, values):
        return {k: {"mean_m_s2": avg, "std_m_s2": math.sqrt(max(0.0, avg2 - avg * avg)), "n": n}
                for k, (avg, avg2, n) in zip(names, zip(values[::3], values[1::3], values[2::3])) if n}

    def moments(names):
        return ",".join(f"AVG({k}), AVG({k}*{k}), COUNT({k})" for k in names)

    for name, *values in db.execute(f"SELECT source,{moments(cols)} FROM samples "
                                    "WHERE arrival_ns BETWEEN ? AND ? GROUP BY source", (start, end)):
        stationary[name] = stats_row(cols, values)
    linear_cols = ("linear_ax", "linear_ay", "linear_az")
    # Raw phone packets can repeat the last linear reading. Count each native
    # linear timestamp once when estimating both its rate and baseline noise.
    linear_n, linear_first, linear_last, *linear_stats = db.execute(
        f"SELECT COUNT(*), MIN(linear_timestamp_ns), MAX(linear_timestamp_ns), {moments(linear_cols)} "
        "FROM (SELECT linear_timestamp_ns, AVG(linear_ax) AS linear_ax, AVG(linear_ay) AS linear_ay, "
        "AVG(linear_az) AS linear_az FROM samples WHERE source='phone' AND arrival_ns BETWEEN ? AND ? "
        "AND linear_timestamp_ns IS NOT NULL AND linear_ax IS NOT NULL AND linear_ay IS NOT NULL "
        "AND linear_az IS NOT NULL GROUP BY linear_timestamp_ns)", (start, end)).fetchone()
    stationary.setdefault("phone", {}).update(stats_row(linear_cols, linear_stats))
    linear_hz = ((linear_n - 1) * SECOND / (linear_last - linear_first)
                 if linear_n > 1 and linear_last > linear_first else None)
    issues = []
    if end - start < min_common_s * SECOND:
        issues.append("durata comuna prea scurta")
    if max(gaps.values()) > gap_limit_ns:
        issues.append("pauza de sosire peste 500 ms")
    if meta.get("dropped_records") != 0:
        issues.append("coada loggerului a pierdut inregistrari sau nu a finalizat")
    if any(udp.get(k) != 0 for k in ("missing_packets", "malformed_packets", "duplicates_or_old")):
        issues.append("fluxul UDP QuantumX nu este continuu")
    profiles = QUANTUMX_PROFILES_HZ if expected_quantumx_hz is None else (expected_quantumx_hz,)
    qx_rate = rates.get("quantumx", 0)
    qx_profile = next((hz for hz in profiles if abs(qx_rate - hz) <= 0.05 * hz), None)
    if qx_profile is None:
        rate_options = " sau ".join(f"{hz:g}" for hz in profiles)
        issues.append(f"rata QuantumX nu corespunde: se asteapta {rate_options} Hz (+/-5%)")
    if linear_hz is None:
        issues.append("acceleratia liniara a telefonului lipseste sau nu se actualizeaza")
    phone = stationary["phone"]
    tilt = None
    if all(k in phone for k in cols):
        x, y, z = (phone[k]["mean_m_s2"] for k in cols)
        if math.hypot(x, y, z) > 1e-6:
            tilt = round(math.degrees(math.atan2(math.hypot(x, y), abs(z))), 3)
    return {
        "ok": not issues,
        "issues": issues,
        "common_seconds": round(max(0, end - start) / SECOND, 3),
        "samples": {s: len(xs) for s, xs in streams.items()},
        "rate_hz": rates,
        "quantumx_profile_hz": qx_profile,
        "phone_linear_rate_hz": round(linear_hz, 3) if linear_hz is not None else None,
        "phone_rest_tilt_deg": tilt,
        "stationary_axes": stationary,
        "max_gap_ms": {s: round(ns / 1e6, 2) for s, ns in gaps.items()},
        "logger_drops": meta.get("dropped_records"),
        "quantumx_udp": udp,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=float, default=75.0, help="secunde cu toate sursele active")
    parser.add_argument("--quantumx-hz", type=float, help="impune rata in Hz; implicit detecteaza profilul de 300/4800 Hz")
    parser.add_argument("--startup-timeout", type=float, default=20.0)
    parser.add_argument("--kinova-target-hz", type=float, default=300.0,
                        help="tinta pentru citirea feedbackului, nu rata masurata")
    args = parser.parse_args()
    if (not all(math.isfinite(v) and v > 0 for v in (args.duration, args.startup_timeout, args.kinova_target_hz)) or args.duration < 3
            or (args.quantumx_hz is not None and (not math.isfinite(args.quantumx_hz) or args.quantumx_hz <= 0))):
        parser.error("durata trebuie sa fie de minimum 3 s; rata si timpul de conectare trebuie sa fie pozitive")
    out = ROOT / "buletin_testare" / "date" / time.strftime("repaus_automat_%Y%m%d_%H%M%S")
    out.mkdir(parents=True, exist_ok=False)
    capture = out / "capture.sqlite3"
    adb_path = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "Android/Sdk/platform-tools/adb.exe"
    adb = os.environ.get("ADB", str(adb_path) if adb_path.exists() else "adb")
    min_overlap = args.duration - 1.0
    profile = f"{args.quantumx_hz:g}" if args.quantumx_hz is not None else "300/4800"
    print(f"SB, 22 C | {args.duration:g} s in repaus | astept catman UDP la {profile} Hz.", flush=True)
    print("Fara comenzi de miscare si fara confirmari interactive.", flush=True)
    result = subprocess.run([
        sys.executable, str(ROOT / "tools/high_rate_logger.py"),
        "--launch-android", "--adb", adb, "--duration", str(args.duration), "--wait-live", str(args.startup_timeout),
        "--quantumx", "--quantumx-bind", "169.254.38.193",
        "--quantumx-peer", "169.254.191.153", "--quantumx-axes", "x", "y", "z",
        "--kinova-rate", str(args.kinova_target_hz), "--output", str(capture),
    ], cwd=ROOT)
    verdict = {"ok": False, "logger_exit": result.returncode, "operator": "SB", "temperature_c": 22,
               "experiment": "stationary_read_only", "motion_commands": False,
               "duration_requested_s": args.duration, "expected_quantumx_hz": args.quantumx_hz,
               "interpretation": "Date brute fara interpolare. Timpul de sosire nu sincronizeaza fizic sursele."}
    if capture.exists():
        try:
            with sqlite3.connect(capture) as db:
                verdict.update(validate_capture(db, min_overlap, args.quantumx_hz))
            verdict["ok"] = verdict["ok"] and result.returncode == 0
            result_csv = subprocess.run([sys.executable, str(ROOT / "tools/sqlite_capture_to_csv.py"),
                                         str(capture)], cwd=ROOT)
            verdict["csv_exit"] = result_csv.returncode
            verdict["ok"] = verdict["ok"] and result_csv.returncode == 0
        except sqlite3.Error as exc:
            verdict.update(ok=False, error=str(exc))
    (out / "verdict.json").write_text(json.dumps(verdict, indent=2), encoding="utf-8")
    print(f"{'VALIDAT' if verdict['ok'] else 'INCOMPLET'}: {out}", flush=True)
    return 0 if verdict["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
