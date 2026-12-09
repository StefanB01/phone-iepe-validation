#!/usr/bin/env python3
"""Convert a phone+Kinova SQLite capture using the phone's OWN clock.

Varianta corectata a lui ``export_live_capture.py``.  Diferenta: esantioanele
telefonului nu mai sunt datate dupa momentul sosirii pachetului prin USB/ADB
(``arrival_ns``), ci dupa ceasul propriu al telefonului (``source_time_ns``),
proiectat pe ceasul gazdei printr-o regresie liniara pe infasuratoarea
inferioara a latentei de transport.

Motivul: transportul USB livreaza esantioanele in rafale, deci ``arrival_ns``
contine o latenta variabila (mediana ~2,3 ms, varf ~17 ms in captura din
2026-09-04).  La 300 Hz asta este de ordinul unui esantion si distruge acordul
pe axele cu continut de frecventa inalta.  Ceasul telefonului este uniform
(pas constant 3,333 ms), deci reprezinta momentul real al esantionarii.

Efect secundar reparat: rata telefonului estimata din ``arrival_ns`` iesea
364,5 Hz in loc de 300,0 Hz, deci filtrul trece-sus de 0,4 Hz era proiectat
pentru o rata gresita.

Fisierul original nu este modificat.  Formatul CSV de iesire este identic, cu
doua coloane suplimentare la final.
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from pathlib import Path

import numpy as np

try:
    from tools.measurement_signal import zero_phase_fir_highpass
except ImportError:  # direct execution from inside the tools directory
    from measurement_signal import zero_phase_fir_highpass


def read_source(
    connection: sqlite3.Connection, source: str
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    rows = connection.execute(
        "SELECT arrival_ns, seq, ax, ay, az, source_time_ns FROM samples "
        "WHERE source=? AND ax IS NOT NULL AND ay IS NOT NULL AND az IS NOT NULL "
        "ORDER BY arrival_ns",
        (source,),
    ).fetchall()
    if len(rows) < 10:
        raise ValueError(f"Captura contine prea putine date pentru sursa {source!r}: {len(rows)}")
    arrival = np.asarray([r[0] for r in rows], dtype=np.int64)
    seq = np.asarray([r[1] for r in rows], dtype=np.int64)
    values = np.asarray([(r[2], r[3], r[4]) for r in rows], dtype=float)
    source_time = np.asarray(
        [r[5] if r[5] is not None else -1 for r in rows], dtype=np.int64
    )
    return arrival, seq, values, source_time


def fit_lower_envelope(
    source_ns: np.ndarray, arrival_ns: np.ndarray, iterations: int = 6, keep_fraction: float = 0.20
) -> tuple[float, float, np.ndarray]:
    """Potriveste ``arrival ~= slope*source + intercept`` pe latenta minima.

    Latenta de transport este strict pozitiva: un pachet nu poate sosi inainte
    de a fi esantionat.  Prin urmare relatia reala dintre ceasuri este data de
    infasuratoarea inferioara a norului de puncte, nu de dreapta celor mai mici
    patrate, care urmareste latenta MEDIE.  Se itereaza pastrand de fiecare
    data doar punctele cu reziduu mic, apoi se ancoreaza pe minimul observat.

    Returneaza panta, taietura si latenta de transport a fiecarui esantion.
    """
    x = source_ns.astype(float)
    y = arrival_ns.astype(float)
    keep = np.ones(x.size, dtype=bool)
    slope, intercept = np.polyfit(x, y, 1)
    for _ in range(iterations):
        slope, intercept = np.polyfit(x[keep], y[keep], 1)
        residual = y - (slope * x + intercept)
        threshold = np.percentile(residual, keep_fraction * 100)
        candidate = residual <= threshold
        if candidate.sum() < 50:
            break
        keep = candidate
    residual = y - (slope * x + intercept)
    intercept += residual.min()
    latency = y - (slope * x + intercept)
    return float(slope), float(intercept), latency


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
    parser.add_argument("--output", type=Path, default=Path("captures/ee_phone_from_live_clockfix.csv"))
    parser.add_argument("--report", type=Path, default=None, help="JSON cu harta de ceas si latenta")
    parser.add_argument("--highpass", type=float, default=0.4, help="cutoff Hz, identic pentru ambele surse")
    parser.add_argument(
        "--residual-offset-ms",
        type=float,
        default=0.0,
        help=(
            "intarziere constanta ramasa pe calea telefonului, scazuta din timestamp-uri. "
            "Infasuratoarea inferioara estimeaza corect DERIVA celor doua ceasuri, dar nu si "
            "intarzierea absoluta: chiar si cel mai rapid pachet USB/ADB are o latenta "
            "ireductibila, nenula. Pentru captura din 2026-09-04 valoarea estimata prin "
            "maximizarea corelatiei cu interpolare sub-esantion este 1.9 ms."
        ),
    )
    parser.add_argument(
        "--use-arrival",
        action="store_true",
        help="dezactiveaza corectia si reproduce comportamentul original",
    )
    args = parser.parse_args()

    connection = sqlite3.connect(args.capture)
    try:
        phone_arrival, phone_seq, phone_raw, phone_source = read_source(connection, "phone")
        kinova_t, kinova_seq, kinova_raw, _ = read_source(connection, "kinova")
    finally:
        connection.close()

    report: dict[str, object] = {"clock_correction_applied": False}

    if args.use_arrival or np.any(phone_source < 0):
        if np.any(phone_source < 0):
            print("AVERTISMENT: source_time_ns lipseste; se foloseste arrival_ns")
        phone_t = phone_arrival
        latency = np.zeros(phone_arrival.size)
    else:
        slope, intercept, latency = fit_lower_envelope(phone_source, phone_arrival)
        phone_t = np.rint(slope * phone_source.astype(float) + intercept).astype(np.int64)
        order = np.argsort(phone_t, kind="stable")
        phone_t = phone_t[order]
        phone_seq = phone_seq[order]
        phone_raw = phone_raw[order]
        latency = latency[order]
        report.update(
            clock_correction_applied=True,
            clock_slope=slope,
            clock_drift_ppm=(slope - 1.0) * 1e6,
            clock_intercept_ns=intercept,
            transport_latency_ms={
                "min": float(latency.min() / 1e6),
                "median": float(np.median(latency) / 1e6),
                "p95": float(np.percentile(latency, 95) / 1e6),
                "max": float(latency.max() / 1e6),
                "std": float(latency.std() / 1e6),
            },
            phone_rate_hz_from_arrival=estimated_rate(phone_arrival),
            phone_rate_hz_from_source=estimated_rate(phone_source),
        )

    if args.residual_offset_ms:
        phone_t = phone_t - int(round(args.residual_offset_ms * 1e6))
        report["residual_offset_ms"] = args.residual_offset_ms

    start = max(int(phone_t[0]), int(kinova_t[0]))
    end = min(int(phone_t[-1]), int(kinova_t[-1]))
    phone_mask = (phone_t >= start) & (phone_t <= end)
    phone_t = phone_t[phone_mask]
    phone_seq = phone_seq[phone_mask]
    phone_raw = phone_raw[phone_mask]
    latency = latency[phone_mask]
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
            "Phone_Transport_Latency_ms",
        ])
        for row in range(phone_t.size):
            kinova_index = indices[row]
            writer.writerow([
                int(phone_t[row]), (int(phone_t[row]) - origin) / 1e9,
                *kinova_on_phone[row], *phone_linear[row],
                int(phone_seq[row]), int(kinova_seq[kinova_index]),
                (int(kinova_t[kinova_index]) - int(phone_t[row])) / 1e6,
                latency[row] / 1e6,
            ])

    report.update(
        rows=int(phone_t.size),
        phone_rate_hz_used=phone_rate,
        kinova_rate_hz_used=kinova_rate,
        highpass_hz=args.highpass,
        output=str(args.output),
    )
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"Telefon: {phone_t.size} esantioane, {phone_rate:.2f} Hz")
    print(f"Kinova: {kinova_t.size} esantioane, {kinova_rate:.2f} Hz")
    if report["clock_correction_applied"]:
        latency_report = report["transport_latency_ms"]
        print(
            "Corectie de ceas: drift {:+.1f} ppm, latenta mediana {:.3f} ms, varf {:.3f} ms".format(
                report["clock_drift_ppm"], latency_report["median"], latency_report["max"]
            )
        )
    print(f"CSV fara interpolare: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
