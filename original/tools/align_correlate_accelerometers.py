#!/usr/bin/env python3
"""Reproducible alignment and correlation analysis for EE, phone and QuantumX.

The script:
1. reads the EE/phone CSV and the tab-delimited QuantumX export;
2. determines phone axis permutation/sign relative to EE;
3. determines QuantumX time shift and axis permutation/sign automatically;
4. trims EE/phone to the common movement interval and selects the nearest real QuantumX sample;
5. writes aligned CSV, correlations CSV, a JSON audit report and an Excel workbook.

Only NumPy is required for the numerical algorithm. Excel export is produced when
``openpyxl`` is installed; CSV and JSON outputs are always produced.
"""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np

try:
    from tools.measurement_signal import agreement_metrics, fit_kabsch, magnitude_squared_coherence
except ImportError:  # direct execution from inside the tools directory
    from measurement_signal import agreement_metrics, fit_kabsch, magnitude_squared_coherence


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


AXES = ("X", "Y", "Z")
EE_COLUMNS = ("EE_Linear_X", "EE_Linear_Y", "EE_Linear_Z")
PHONE_COLUMNS = ("Phone_Linear_X", "Phone_Linear_Y", "Phone_Linear_Z")


@dataclass(frozen=True)
class AxisMapping:
    permutation: tuple[int, int, int]
    signs: tuple[int, int, int]
    correlations: tuple[float, float, float]
    score: float

    def apply(self, values: np.ndarray) -> np.ndarray:
        return values[:, self.permutation] * np.asarray(self.signs, dtype=float)

    def labels(self, source_labels: Sequence[str]) -> list[str]:
        labels = []
        for source_index, sign in zip(self.permutation, self.signs):
            prefix = "+" if sign > 0 else "-"
            labels.append(f"{prefix}{source_labels[source_index]}")
        return labels


@dataclass(frozen=True)
class ShiftResult:
    shift_seconds: float
    mapping: AxisMapping
    objective: float
    overlap_seconds: float
    overlap_rows: int


def _numeric(value: str, label: str) -> float:
    try:
        number = float(value.strip())
    except (AttributeError, ValueError) as exc:
        raise ValueError(f"Valoare nenumerică pentru {label}: {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"Valoare nefinita pentru {label}: {value!r}")
    return number


def read_ee_phone(path: Path) -> tuple[list[str], list[list[float]], np.ndarray, np.ndarray, np.ndarray]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"CSV fără antet: {path}")
        required = {"Timestamp", "Elapsed_s", *EE_COLUMNS, *PHONE_COLUMNS}
        missing = sorted(required.difference(reader.fieldnames))
        if missing:
            raise ValueError(f"Lipsesc coloane din {path.name}: {', '.join(missing)}")
        raw_rows: list[list[float]] = []
        times: list[float] = []
        ee: list[list[float]] = []
        phone: list[list[float]] = []
        for row_number, row in enumerate(reader, start=2):
            raw = [_numeric(row[name], f"{name}, rand {row_number}") for name in reader.fieldnames]
            raw_rows.append(raw)
            times.append(_numeric(row["Elapsed_s"], f"Elapsed_s, rand {row_number}"))
            ee.append([_numeric(row[name], f"{name}, rand {row_number}") for name in EE_COLUMNS])
            phone.append([_numeric(row[name], f"{name}, rand {row_number}") for name in PHONE_COLUMNS])
    return list(reader.fieldnames), raw_rows, np.asarray(times), np.asarray(ee), np.asarray(phone)


def read_quantumx(path: Path) -> tuple[list[str], list[list[float]], np.ndarray, np.ndarray]:
    with path.open("r", encoding="cp1252", newline="") as handle:
        reader = csv.reader(handle, delimiter="\t")
        try:
            headers = [value.strip() for value in next(reader)]
        except StopIteration as exc:
            raise ValueError(f"Fișier QuantumX gol: {path}") from exc
        while headers and headers[-1] == "":
            headers.pop()
        if len(headers) < 4:
            raise ValueError("Exportul QuantumX trebuie să conțină timpul și cel puțin trei canale.")
        raw_rows: list[list[float]] = []
        for row_number, row in enumerate(reader, start=2):
            if not row or not any(value.strip() for value in row):
                continue
            row = row[: len(headers)]
            if len(row) < len(headers):
                row.extend([""] * (len(headers) - len(row)))
            numeric_row = []
            for column, value in zip(headers, row):
                numeric_row.append(_numeric(value, f"{column}, rand {row_number}"))
            raw_rows.append(numeric_row)
    raw = np.asarray(raw_rows, dtype=float)
    return headers, raw_rows, raw[:, 0], raw[:, 1:4]


def validate_time(name: str, times: np.ndarray) -> None:
    if times.ndim != 1 or times.size < 10:
        raise ValueError(f"{name}: sunt necesare cel puțin 10 eșantioane.")
    differences = np.diff(times)
    if not np.all(differences > 0):
        raise ValueError(f"{name}: baza de timp nu este strict crescătoare.")


def pearson(left: np.ndarray, right: np.ndarray) -> float:
    left = np.asarray(left, dtype=float)
    right = np.asarray(right, dtype=float)
    if left.size != right.size or left.size < 3:
        return float("nan")
    left_centered = left - left.mean()
    right_centered = right - right.mean()
    denominator = math.sqrt(float(np.dot(left_centered, left_centered) * np.dot(right_centered, right_centered)))
    if denominator <= np.finfo(float).eps:
        return float("nan")
    return float(np.dot(left_centered, right_centered) / denominator)


def best_axis_mapping(reference: np.ndarray, candidate: np.ndarray) -> AxisMapping:
    if reference.shape != candidate.shape or reference.shape[1] != 3:
        raise ValueError("Matricele pentru orientare trebuie să aibă aceeași formă N×3.")
    best: AxisMapping | None = None
    for permutation in itertools.permutations(range(3)):
        raw_correlations = [pearson(reference[:, axis], candidate[:, permutation[axis]]) for axis in range(3)]
        if any(not math.isfinite(value) for value in raw_correlations):
            continue
        signs = tuple(1 if value >= 0 else -1 for value in raw_correlations)
        aligned_correlations = tuple(abs(value) for value in raw_correlations)
        score = float(np.mean(aligned_correlations))
        mapping = AxisMapping(tuple(permutation), signs, aligned_correlations, score)
        if best is None or mapping.score > best.score:
            best = mapping
    if best is None:
        raise ValueError("Nu s-a putut determina orientarea: cel puțin o axă este constantă.")
    return best


def nearest_sample_indices(source_times: np.ndarray, target_times: np.ndarray) -> np.ndarray:
    """Indices of real source samples nearest to each target time; no interpolation."""
    right = np.searchsorted(source_times, target_times, side="left")
    right = np.clip(right, 0, source_times.size - 1)
    left = np.clip(right - 1, 0, source_times.size - 1)
    choose_right = np.abs(source_times[right] - target_times) < np.abs(source_times[left] - target_times)
    return np.where(choose_right, right, left)


def sample_nearest(source_times: np.ndarray, source_values: np.ndarray, target_times: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    indices = nearest_sample_indices(source_times, target_times)
    return source_values[indices], indices


def fir_lowpass_zero_phase(values: np.ndarray, sample_rate_hz: float, cutoff_hz: float, taps: int = 301) -> np.ndarray:
    """Symmetric windowed-sinc FIR; filtering is zero-phase and does not interpolate."""
    if not 0 < cutoff_hz < sample_rate_hz / 2:
        raise ValueError("Frecvența de tăiere FIR trebuie să fie sub Nyquist.")
    taps = int(taps)
    if taps < 5:
        raise ValueError("Filtrul FIR trebuie să aibă cel puțin 5 coeficienți.")
    if taps % 2 == 0:
        taps += 1
    centered = np.arange(taps, dtype=float) - (taps - 1) / 2
    kernel = 2 * cutoff_hz / sample_rate_hz * np.sinc(2 * cutoff_hz / sample_rate_hz * centered)
    kernel *= np.hamming(taps)
    kernel /= kernel.sum()
    padding = taps // 2
    padded = np.pad(np.asarray(values, dtype=float), ((padding, padding), (0, 0)), mode="reflect")
    return np.column_stack([np.convolve(padded[:, axis], kernel, mode="valid") for axis in range(values.shape[1])])


def evaluate_shift(
    shift: float,
    reference_times: np.ndarray,
    reference_values: np.ndarray,
    qx_times: np.ndarray,
    qx_values: np.ndarray,
    minimum_overlap_seconds: float,
) -> ShiftResult | None:
    qx_start = qx_times[0] + shift
    qx_end = qx_times[-1] + shift
    mask = (reference_times >= qx_start) & (reference_times <= qx_end)
    if int(mask.sum()) < 10:
        return None
    common_times = reference_times[mask]
    overlap_seconds = float(common_times[-1] - common_times[0])
    if overlap_seconds < minimum_overlap_seconds:
        return None
    qx_on_reference, _ = sample_nearest(qx_times, qx_values, common_times - shift)
    mapping = best_axis_mapping(reference_values[mask], qx_on_reference)
    duration_weight = min(1.0, overlap_seconds / minimum_overlap_seconds)
    objective = mapping.score * duration_weight
    return ShiftResult(float(shift), mapping, float(objective), overlap_seconds, int(mask.sum()))


def estimate_shift(
    reference_times: np.ndarray,
    reference_values: np.ndarray,
    qx_times: np.ndarray,
    qx_values: np.ndarray,
    minimum_overlap_fraction: float,
    coarse_step: float,
    fine_step: float,
) -> ShiftResult:
    reference_duration = float(reference_times[-1] - reference_times[0])
    qx_duration = float(qx_times[-1] - qx_times[0])
    shorter_duration = min(reference_duration, qx_duration)
    minimum_overlap_seconds = shorter_duration * minimum_overlap_fraction

    lower = float(reference_times[0] - qx_times[-1] + minimum_overlap_seconds)
    upper = float(reference_times[-1] - qx_times[0] - minimum_overlap_seconds)
    if lower > upper:
        raise ValueError("Nu există un interval temporal suficient de lung pentru aliniere.")

    def search(start: float, stop: float, step: float) -> ShiftResult | None:
        best: ShiftResult | None = None
        count = max(1, int(math.ceil((stop - start) / step)))
        for shift in np.linspace(start, stop, count + 1):
            result = evaluate_shift(
                float(shift), reference_times, reference_values, qx_times, qx_values, minimum_overlap_seconds
            )
            if result is not None and (best is None or result.objective > best.objective):
                best = result
        return best

    coarse = search(lower, upper, coarse_step)
    if coarse is None:
        raise ValueError("Nu s-a găsit niciun decalaj temporal valid.")
    fine = search(
        max(lower, coarse.shift_seconds - coarse_step),
        min(upper, coarse.shift_seconds + coarse_step),
        fine_step,
    )
    return fine or coarse


def correlations(reference: np.ndarray, phone: np.ndarray, quantumx: np.ndarray) -> list[dict[str, float | str]]:
    rows: list[dict[str, float | str]] = []
    for pair_name, left, right in (
        ("EE vs Telefon", reference, phone),
        ("EE vs QuantumX", reference, quantumx),
        ("Telefon vs QuantumX", phone, quantumx),
    ):
        values = [pearson(left[:, axis], right[:, axis]) for axis in range(3)]
        rows.append(
            {
                "Pereche": pair_name,
                "Corelatie_X": values[0],
                "Corelatie_Y": values[1],
                "Corelatie_Z": values[2],
                "Media_corelatiilor": float(np.mean(values)),
            }
        )
    return rows


def rolling_rms_envelope(values: np.ndarray, window_samples: int) -> np.ndarray:
    """Return a movement-activity envelope based on vector-magnitude RMS."""
    window_samples = max(1, int(window_samples))
    magnitude_squared = np.sum(np.asarray(values, dtype=float) ** 2, axis=1)
    kernel = np.ones(window_samples, dtype=float) / window_samples
    return np.sqrt(np.convolve(magnitude_squared, kernel, mode="valid"))


def detect_joint_activity_interval(
    times: np.ndarray,
    phone: np.ndarray,
    quantumx: np.ndarray,
    window_seconds: float = 0.50,
    threshold_mad: float = 5.0,
    padding_seconds: float = 0.25,
) -> tuple[slice, dict[str, float | int]]:
    """Detect the first/last movement jointly visible in Phone and QuantumX."""
    sample_rate_hz = float(1.0 / np.median(np.diff(times)))
    window_samples = max(3, int(round(window_seconds * sample_rate_hz)))
    half_window = window_samples // 2

    def local_variability(values: np.ndarray) -> np.ndarray:
        score = np.empty(values.shape[0], dtype=float)
        for index in range(values.shape[0]):
            local = values[max(0, index - half_window) : min(values.shape[0], index + half_window + 1)]
            score[index] = math.sqrt(float(np.sum(np.var(local, axis=0))))
        return score

    phone_score = local_variability(phone)
    qx_score = local_variability(quantumx)
    edge_count = max(window_samples, int(round(times.size * 0.15)))
    baseline_indices = np.r_[0:edge_count, times.size - edge_count : times.size]

    def threshold(score: np.ndarray) -> float:
        baseline = score[baseline_indices]
        center = float(np.median(baseline))
        robust_sigma = float(1.4826 * np.median(np.abs(baseline - center)))
        robust_sigma = max(robust_sigma, float(np.std(baseline)) * 0.10, 1e-9)
        return center + threshold_mad * robust_sigma

    phone_threshold = threshold(phone_score)
    qx_threshold = threshold(qx_score)
    active_indices = np.flatnonzero((phone_score > phone_threshold) & (qx_score > qx_threshold))
    if active_indices.size < 3:
        raise ValueError("Nu s-a detectat un interval comun de mișcare Telefon–QuantumX.")

    padding_samples = max(0, int(round(padding_seconds * sample_rate_hz)))
    start_index = max(0, int(active_indices[0]) - padding_samples)
    stop_index = min(times.size, int(active_indices[-1]) + padding_samples + 1)
    report = {
        "window_seconds": float(window_seconds),
        "window_samples": int(window_samples),
        "threshold_mad": float(threshold_mad),
        "padding_seconds": float(padding_seconds),
        "phone_activity_threshold": phone_threshold,
        "quantumx_activity_threshold": qx_threshold,
        "start_time_seconds": float(times[start_index]),
        "end_time_seconds": float(times[stop_index - 1]),
        "removed_start_rows": int(start_index),
        "removed_end_rows": int(times.size - stop_index),
    }
    return slice(start_index, stop_index), report


def activity_correlations(
    ee: np.ndarray,
    phone: np.ndarray,
    quantumx: np.ndarray,
    sample_rate_hz: float,
) -> list[dict[str, float | str | int]]:
    """Correlations of movement envelopes, used as evidence of simultaneous activity."""
    rows: list[dict[str, float | str | int]] = []
    for window_seconds in (0.25, 0.50, 0.75):
        samples = max(1, int(round(window_seconds * sample_rate_hz)))
        envelopes = {
            "EE": rolling_rms_envelope(ee, samples),
            "Telefon": rolling_rms_envelope(phone, samples),
            "QuantumX": rolling_rms_envelope(quantumx, samples),
        }
        for pair_name, left_name, right_name in (
            ("EE vs Telefon", "EE", "Telefon"),
            ("EE vs QuantumX", "EE", "QuantumX"),
            ("Telefon vs QuantumX", "Telefon", "QuantumX"),
        ):
            rows.append(
                {
                    "Fereastra_s": window_seconds,
                    "Fereastra_esantioane": samples,
                    "Pereche": pair_name,
                    "Corelatie_anvelopa_RMS": pearson(envelopes[left_name], envelopes[right_name]),
                }
            )
    return rows


def fit_phone_to_quantumx_calibration(
    phone: np.ndarray,
    quantumx: np.ndarray,
    training_fraction: float = 0.70,
) -> tuple[np.ndarray, list[dict[str, float | str | int]]]:
    """Fit QX = gain * phone + offset on the first part and validate chronologically."""
    split = min(phone.shape[0] - 3, max(3, int(phone.shape[0] * training_fraction)))
    calibrated = np.empty_like(phone, dtype=float)
    rows: list[dict[str, float | str | int]] = []
    for axis in range(3):
        x_train = phone[:split, axis]
        y_train = quantumx[:split, axis]
        variance = float(np.var(x_train))
        if variance <= np.finfo(float).eps:
            raise ValueError(f"Telefon axa {AXES[axis]} este constantă; calibrarea nu este posibilă.")
        gain = float(np.mean((x_train - x_train.mean()) * (y_train - y_train.mean())) / variance)
        offset = float(y_train.mean() - gain * x_train.mean())
        calibrated[:, axis] = gain * phone[:, axis] + offset
        for subset_name, subset in (("antrenare", slice(0, split)), ("validare", slice(split, None))):
            raw_error = phone[subset, axis] - quantumx[subset, axis]
            calibrated_error = calibrated[subset, axis] - quantumx[subset, axis]
            target_std = float(np.std(quantumx[subset, axis]))
            rows.append(
                {
                    "Axa": AXES[axis],
                    "Subset": subset_name,
                    "Randuri": int(phone[subset, axis].size),
                    "Gain": gain,
                    "Offset_m_s2": offset,
                    "Corelatie_Pearson": pearson(calibrated[subset, axis], quantumx[subset, axis]),
                    "RMSE_brut_m_s2": float(np.sqrt(np.mean(raw_error**2))),
                    "RMSE_calibrat_m_s2": float(np.sqrt(np.mean(calibrated_error**2))),
                    "NRMSE_calibrat": float(np.sqrt(np.mean(calibrated_error**2)) / target_std)
                    if target_std > np.finfo(float).eps
                    else float("nan"),
                }
            )
    return calibrated, rows


def write_csv(path: Path, headers: Sequence[str], rows: Iterable[Sequence[object]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        writer.writerows(rows)


def advanced_validation(
    phone: np.ndarray,
    quantumx: np.ndarray,
    phone_scalar_calibrated: np.ndarray,
    sample_rate_hz: float,
    training_fraction: float = 0.70,
) -> tuple[np.ndarray, list[dict[str, object]], list[list[object]], dict[str, object]]:
    """Fit SO(3)+bias on training data and evaluate only the held-out tail."""
    split = min(phone.shape[0] - 3, max(3, int(phone.shape[0] * training_fraction)))
    rigid = fit_kabsch(quantumx[:split], phone[:split])
    phone_rigid = rigid.apply(phone)
    validation = slice(split, None)
    metric_rows: list[dict[str, object]] = []
    coherence_rows: list[list[object]] = []
    variants = (
        ("Telefon aliniat brut", phone),
        ("Telefon Kabsch SO(3)+bias", phone_rigid),
        ("Telefon gain+offset pe axe", phone_scalar_calibrated),
    )
    for variant_name, values in variants:
        for axis_index, axis in enumerate(AXES):
            metrics = agreement_metrics(
                quantumx[validation, axis_index], values[validation, axis_index]
            )
            metric_rows.append({"Varianta": variant_name, "Axa": axis, **metrics})
            frequencies, coherence = magnitude_squared_coherence(
                quantumx[validation, axis_index],
                values[validation, axis_index],
                sample_rate_hz,
            )
            for frequency, value in zip(frequencies, coherence):
                coherence_rows.append([variant_name, axis, float(frequency), float(value)])
    calibration = {
        "method": "Kabsch / orthogonal Procrustes, rotation constrained to SO(3)",
        "fit_rows": int(split),
        "validation_rows": int(phone.shape[0] - split),
        "rotation": rigid.rotation.tolist(),
        "determinant": float(np.linalg.det(rigid.rotation)),
        "bias_m_s2": rigid.bias.tolist(),
    }
    return phone_rigid, metric_rows, coherence_rows, calibration


def write_excel(
    path: Path,
    report: dict,
    aligned_headers: Sequence[str],
    aligned_rows: Sequence[Sequence[object]],
    correlation_rows: Sequence[dict[str, float | str]],
    activity_rows: Sequence[dict[str, float | str | int]],
    calibration_rows: Sequence[dict[str, float | str | int]],
    band_data_headers: Sequence[str],
    band_data_rows: Sequence[Sequence[object]],
    band_comparison_rows: Sequence[dict[str, float | str]],
    calibration_6hz_rows: Sequence[dict[str, float | str | int]],
    calibration_4hz_rows: Sequence[dict[str, float | str | int]],
    ee_headers: Sequence[str],
    ee_rows: Sequence[Sequence[object]],
    qx_headers: Sequence[str],
    qx_rows: Sequence[Sequence[object]],
) -> bool:
    try:
        from openpyxl import Workbook
        from openpyxl.chart import LineChart, Reference
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.worksheet.table import Table, TableStyleInfo
    except ImportError:
        return False

    workbook = Workbook()
    summary = workbook.active
    summary.title = "Rezumat"
    aligned_sheet = workbook.create_sheet("Date aliniate")
    correlation_sheet = workbook.create_sheet("Corelatii")
    activity_sheet = workbook.create_sheet("Dovada sincronizare")
    calibration_sheet = workbook.create_sheet("Calibrare Telefon-QX")
    notes_sheet = workbook.create_sheet("Note metodologice")
    band_data_sheet = workbook.create_sheet("Date comparatie banda")
    band_comparison_sheet = workbook.create_sheet("Comparatie banda")
    calibration_6hz_sheet = workbook.create_sheet("Calibrare 6Hz")
    calibration_4hz_sheet = workbook.create_sheet("Calibrare 4Hz")
    raw_ee = workbook.create_sheet("Brut EE + Telefon")
    raw_qx = workbook.create_sheet("Brut QuantumX")
    graph_sheet = workbook.create_sheet("Grafice")
    calibration_graph_sheet = workbook.create_sheet("Grafice calibrare")
    band_graph_sheet = workbook.create_sheet("Grafice banda")

    title_fill = PatternFill("solid", fgColor="17365D")
    header_fill = PatternFill("solid", fgColor="2F75B5")
    white_bold = Font(color="FFFFFF", bold=True)

    summary_rows = [
        ("Analiză reproductibilă accelerometre", None),
        ("Fișier EE + Telefon", report["sources"]["ee_phone"]),
        ("Fișier QuantumX", report["sources"]["quantumx"]),
        ("Decalaj QuantumX [s]", report["alignment"]["quantumx_shift_seconds"]),
        ("Interval comun [s]", report["alignment"]["common_duration_seconds"]),
        ("Rânduri EE + Telefon inițiale", report["samples"]["ee_phone_raw"]),
        ("Rânduri QuantumX inițiale", report["samples"]["quantumx_raw"]),
        ("Rânduri comune înainte de tăierea repausului", report["samples"]["common_before_activity_trim"]),
        ("Rânduri aliniate", report["samples"]["aligned"]),
        ("Repaus eliminat la început [rânduri]", report["samples"]["removed_inactive_start"]),
        ("Repaus eliminat la sfârșit [rânduri]", report["samples"]["removed_inactive_end"]),
        ("Interval mișcare detectat [s]", f"{report['activity_trim']['start_time_seconds']:.6f} – {report['activity_trim']['end_time_seconds']:.6f}"),
        ("Mapare Telefon X/Y/Z", ", ".join(report["alignment"]["phone_mapping"])),
        ("Mapare QuantumX X/Y/Z", ", ".join(report["alignment"]["quantumx_mapping"])),
        ("Pereche principală", "Telefon vs QuantumX"),
        ("Metodă temporală", "maximizarea corelației Telefon–QuantumX + eșantion QuantumX real cel mai apropiat"),
    ]
    for row in summary_rows:
        summary.append(row)
    summary["A1"].fill = title_fill
    summary["A1"].font = white_bold
    summary["B1"].fill = title_fill
    summary.column_dimensions["A"].width = 34
    summary.column_dimensions["B"].width = 90
    summary.freeze_panes = "A2"

    primary_cutoff, conservative_cutoff = report["parameters"]["quantumx_bandwidth_comparisons_hz"]
    def band_metric(variant_prefix, axis, field):
        return next(
            float(row[field]) for row in band_comparison_rows
            if str(row["Varianta"]).startswith(variant_prefix) and row["Axa"] == axis
        )

    raw_corr = [band_metric("QuantumX original", axis, "Corelatie_Telefon_QX") for axis in AXES]
    primary_corr = [band_metric(f"QuantumX limitat {primary_cutoff:g}", axis, "Corelatie_Telefon_QX") for axis in AXES]
    conservative_corr = [band_metric(f"QuantumX limitat {conservative_cutoff:g}", axis, "Corelatie_Telefon_QX") for axis in AXES]
    notes_rows = [
        ("Secțiune", "Explicație"),
        ("Obiectiv", "Separăm două întrebări: (1) senzorii au observat aceeași mișcare? (2) datele telefonului pot fi transformate pentru a aproxima QuantumX?"),
        ("De ce aceeași rată", "Telefonul furnizează aproximativ 12–13 eșantioane/s, iar QuantumX aproximativ 300 eșantioane/s. Pentru comparație, QuantumX este asociat cu timpii reali ai telefonului."),
        ("Rata finală", "Rândurile comparative urmează timpii reali, ușor neregulați, ai telefonului (aproximativ 12,96 Hz). Nu este creată o grilă uniformă prin interpolare."),
        ("Nyquist", "La aproximativ 12–13 Hz, frecvența maximă teoretic observabilă este aproximativ 6–6,5 Hz. Un prag de 12 Hz nu ar preveni aliasingul."),
        (f"Varianta {primary_cutoff:g} Hz", "Filtru anti-alias apropiat de limita Nyquist a telefonului; aceasta este comparația principală de bandă."),
        (f"Varianta {conservative_cutoff:g} Hz", "Filtru mai restrictiv, folosit pentru a vedea dacă numai mișcarea lentă produce o potrivire mai bună."),
        ("Filtru FIR zero-phase", f"QuantumX este filtrat la 300 Hz cu un FIR simetric de {report['parameters']['fir_taps']} coeficienți. Simetria evită introducerea unei întârzieri de fază."),
        ("Fără interpolare", "După filtrare se alege eșantionul QuantumX real cel mai apropiat de fiecare timp al telefonului. Nu se calculează valori între două momente."),
        ("Date originale", "Foile și coloanele QuantumX original rămân neschimbate. Variantele filtrate sunt derivate și sunt păstrate separat."),
        ("Pearson", "Măsoară asemănarea formei semnalelor. Nu penalizează direct diferențele constante de scară sau offset."),
        ("RMSE", "Măsoară diferența efectivă de amplitudine în m/s². Mai mic înseamnă o potrivire mai bună."),
        ("NRMSE", "RMSE împărțit la deviația standard QuantumX. Permite compararea axelor cu amplitudini diferite; mai mic este mai bun."),
        ("Calibrare", "Modelul este QuantumX_estimat = gain × Telefon + offset, separat pe fiecare axă. Primele 70% dintre rânduri sunt folosite pentru ajustare, ultimele 30% pentru validare."),
        ("Interpretare", "Dacă filtrarea îmbunătățește validarea, diferența este legată de bandă/rata de eșantionare. Dacă rezultatul se înrăutățește, telefonul poate conține aliasing sau răspunsul senzorilor diferă structural."),
        (
            "Rezultatul acestui test",
            f"Corelații Telefon–QuantumX X/Y/Z: original {raw_corr[0]:.3f}/{raw_corr[1]:.3f}/{raw_corr[2]:.3f}; "
            f"{primary_cutoff:g} Hz {primary_corr[0]:.3f}/{primary_corr[1]:.3f}/{primary_corr[2]:.3f}; "
            f"{conservative_cutoff:g} Hz {conservative_corr[0]:.3f}/{conservative_corr[1]:.3f}/{conservative_corr[2]:.3f}. "
            "În această înregistrare, filtrarea QuantumX singură nu apropie semnalele; rezultatul sugerează aliasing în telefon, filtre interne diferite sau răspuns mecanic diferit.",
        ),
        ("Limită", "Un singur test nu este suficient pentru o calibrare generală. Coeficienții trebuie validați pe mai multe mișcări, poziții și telefoane."),
    ]
    for row in notes_rows:
        notes_sheet.append(row)
    for cell in notes_sheet[1]:
        cell.fill = title_fill
        cell.font = white_bold
    notes_sheet.column_dimensions["A"].width = 28
    notes_sheet.column_dimensions["B"].width = 120
    notes_sheet.freeze_panes = "A2"
    notes_sheet.sheet_view.showGridLines = False
    for row in range(2, notes_sheet.max_row + 1):
        notes_sheet.cell(row, 2).alignment = Alignment(wrap_text=True, vertical="top")

    def populate_table(sheet, headers, rows, table_name, style):
        sheet.append(list(headers))
        for row in rows:
            sheet.append(list(row))
        for cell in sheet[1]:
            cell.fill = header_fill
            cell.font = white_bold
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        table = Table(displayName=table_name, ref=sheet.dimensions)
        table.tableStyleInfo = TableStyleInfo(name=style, showRowStripes=True, showFirstColumn=False, showLastColumn=False)
        sheet.add_table(table)
        for column in sheet.columns:
            letter = column[0].column_letter
            maximum = min(28, max(len(str(cell.value or "")) for cell in column) + 2)
            sheet.column_dimensions[letter].width = max(12, maximum)

    populate_table(aligned_sheet, aligned_headers, aligned_rows, "AlignedData", "TableStyleMedium2")
    correlation_headers = ["Pereche", "Corelatie_X", "Corelatie_Y", "Corelatie_Z", "Media_corelatiilor"]
    populate_table(
        correlation_sheet,
        correlation_headers,
        [[row[header] for header in correlation_headers] for row in correlation_rows],
        "CorrelationResults",
        "TableStyleMedium9",
    )
    activity_headers = ["Fereastra_s", "Fereastra_esantioane", "Pereche", "Corelatie_anvelopa_RMS"]
    populate_table(
        activity_sheet,
        activity_headers,
        [[row[header] for header in activity_headers] for row in activity_rows],
        "SynchronizationEvidence",
        "TableStyleMedium5",
    )
    calibration_headers = [
        "Axa", "Subset", "Randuri", "Gain", "Offset_m_s2", "Corelatie_Pearson",
        "RMSE_brut_m_s2", "RMSE_calibrat_m_s2", "NRMSE_calibrat",
    ]
    populate_table(
        calibration_sheet,
        calibration_headers,
        [[row[header] for header in calibration_headers] for row in calibration_rows],
        "PhoneQuantumXCalibration",
        "TableStyleMedium7",
    )
    populate_table(
        band_data_sheet,
        band_data_headers,
        band_data_rows,
        "BandwidthAlignedData",
        "TableStyleMedium6",
    )
    band_comparison_headers = [
        "Varianta", "Cutoff_Hz", "Axa", "Corelatie_Telefon_QX", "STD_QuantumX_m_s2",
        "RMSE_necalibrat_m_s2", "Gain_calibrare", "Offset_calibrare_m_s2",
        "RMSE_validare_calibrat_m_s2", "NRMSE_validare_calibrat",
    ]
    populate_table(
        band_comparison_sheet,
        band_comparison_headers,
        [[row[header] for header in band_comparison_headers] for row in band_comparison_rows],
        "BandwidthComparison",
        "TableStyleMedium5",
    )
    populate_table(
        calibration_6hz_sheet,
        calibration_headers,
        [[row[header] for header in calibration_headers] for row in calibration_6hz_rows],
        "PhoneQuantumX6HzCalibration",
        "TableStyleMedium3",
    )
    populate_table(
        calibration_4hz_sheet,
        calibration_headers,
        [[row[header] for header in calibration_headers] for row in calibration_4hz_rows],
        "PhoneQuantumX4HzCalibration",
        "TableStyleMedium8",
    )
    populate_table(raw_ee, ee_headers, ee_rows, "RawEePhone", "TableStyleMedium2")
    populate_table(raw_qx, qx_headers, qx_rows, "RawQuantumX", "TableStyleMedium4")

    for axis_index, (axis, start_row) in enumerate(zip(AXES, (2, 20, 38))):
        chart = LineChart()
        chart.title = f"Axa {axis}: EE vs Telefon vs QuantumX"
        chart.y_axis.title = "Accelerație [m/s²]"
        chart.x_axis.title = "Timp comun [s]"
        columns = (3 + axis_index, 6 + axis_index, 9 + axis_index)
        for column in columns:
            data = Reference(aligned_sheet, min_col=column, min_row=1, max_row=aligned_sheet.max_row)
            chart.add_data(data, titles_from_data=True)
        categories = Reference(aligned_sheet, min_col=1, min_row=2, max_row=aligned_sheet.max_row)
        chart.set_categories(categories)
        chart.height = 8
        chart.width = 24
        graph_sheet.add_chart(chart, f"A{start_row}")

    # Direct, side-by-side comparison using identical vertical scales:
    # Phone aligned vs QuantumX before calibration, then calibrated Phone vs QuantumX.
    for axis_index, (axis, start_row) in enumerate(zip(AXES, (2, 20, 38))):
        phone_column = 6 + axis_index
        qx_column = 9 + axis_index
        calibrated_column = 12 + axis_index
        compared_values = [
            float(row[phone_column - 1]) for row in aligned_rows
        ] + [
            float(row[qx_column - 1]) for row in aligned_rows
        ] + [
            float(row[calibrated_column - 1]) for row in aligned_rows
        ]
        minimum = min(compared_values)
        maximum = max(compared_values)
        margin = max(0.05, (maximum - minimum) * 0.05)

        before = LineChart()
        before.title = f"Axa {axis} – înainte de calibrare"
        before.y_axis.title = "Accelerație [m/s²]"
        before.x_axis.title = "Timp relativ [s]"
        for column in (phone_column, qx_column):
            before.add_data(
                Reference(aligned_sheet, min_col=column, min_row=1, max_row=aligned_sheet.max_row),
                titles_from_data=True,
            )
        before.set_categories(Reference(aligned_sheet, min_col=2, min_row=2, max_row=aligned_sheet.max_row))
        before.y_axis.scaling.min = minimum - margin
        before.y_axis.scaling.max = maximum + margin
        before.height = 8
        before.width = 18
        before.legend.position = "b"
        before.series[0].graphicalProperties.line.solidFill = "ED7D31"
        before.series[1].graphicalProperties.line.solidFill = "70AD47"
        calibration_graph_sheet.add_chart(before, f"A{start_row}")

        after = LineChart()
        after.title = f"Axa {axis} – după calibrare"
        after.y_axis.title = "Accelerație [m/s²]"
        after.x_axis.title = "Timp relativ [s]"
        for column in (calibrated_column, qx_column):
            after.add_data(
                Reference(aligned_sheet, min_col=column, min_row=1, max_row=aligned_sheet.max_row),
                titles_from_data=True,
            )
        after.set_categories(Reference(aligned_sheet, min_col=2, min_row=2, max_row=aligned_sheet.max_row))
        after.y_axis.scaling.min = minimum - margin
        after.y_axis.scaling.max = maximum + margin
        after.height = 8
        after.width = 18
        after.legend.position = "b"
        after.series[0].graphicalProperties.line.solidFill = "4472C4"
        after.series[1].graphicalProperties.line.solidFill = "70AD47"
        calibration_graph_sheet.add_chart(after, f"N{start_row}")

    graph_sheet.sheet_view.showGridLines = False
    calibration_graph_sheet.sheet_view.showGridLines = False

    # Three-way bandwidth comparison per axis: original, 6 Hz and 4 Hz.
    chart_starts = ("A", "N", "AA")
    for axis_index, (axis, start_row) in enumerate(zip(AXES, (2, 20, 38))):
        phone_column = 2 + axis_index
        target_columns = (5 + axis_index, 8 + axis_index, 11 + axis_index)
        target_titles = (
            "QuantumX original",
            f"QuantumX limitat {primary_cutoff:g} Hz",
            f"QuantumX limitat {conservative_cutoff:g} Hz",
        )
        compared_values = [float(row[phone_column - 1]) for row in band_data_rows]
        for column in target_columns:
            compared_values.extend(float(row[column - 1]) for row in band_data_rows)
        minimum = min(compared_values)
        maximum = max(compared_values)
        margin = max(0.05, (maximum - minimum) * 0.05)

        for start_column, target_column, target_title in zip(chart_starts, target_columns, target_titles):
            chart = LineChart()
            chart.title = f"Axa {axis} – Telefon vs {target_title}"
            chart.y_axis.title = "Accelerație [m/s²]"
            chart.x_axis.title = "Timp relativ [s]"
            for column in (phone_column, target_column):
                chart.add_data(
                    Reference(band_data_sheet, min_col=column, min_row=1, max_row=band_data_sheet.max_row),
                    titles_from_data=True,
                )
            chart.set_categories(Reference(band_data_sheet, min_col=1, min_row=2, max_row=band_data_sheet.max_row))
            chart.y_axis.scaling.min = minimum - margin
            chart.y_axis.scaling.max = maximum + margin
            chart.height = 8
            chart.width = 17
            chart.legend.position = "b"
            chart.series[0].graphicalProperties.line.solidFill = "ED7D31"
            chart.series[1].graphicalProperties.line.solidFill = "70AD47"
            band_graph_sheet.add_chart(chart, f"{start_column}{start_row}")

    band_graph_sheet.sheet_view.showGridLines = False

    workbook.save(path)
    return True


def discover_input(input_dir: Path, pattern: str) -> Path:
    candidates = sorted(input_dir.glob(pattern), key=lambda item: item.stat().st_mtime, reverse=True)
    if not candidates:
        raise FileNotFoundError(f"Nu am găsit {pattern!r} în {input_dir}")
    return candidates[0]


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Aliniază EE, telefon și QuantumX și calculează corelațiile Pearson.")
    parser.add_argument("--input-dir", type=Path, default=Path.cwd(), help="Director folosit pentru autodetectarea fișierelor")
    parser.add_argument("--ee-phone", type=Path, help="CSV cu EE și telefon")
    parser.add_argument("--quantumx", type=Path, help="TXT exportat din QuantumX/catman")
    parser.add_argument("--output-dir", type=Path, help="Director rezultat; implicit <input-dir>/rezultate_aliniere")
    parser.add_argument("--minimum-overlap", type=float, default=0.75, help="Fracția minimă de suprapunere, 0..1")
    parser.add_argument("--coarse-step", type=float, default=0.02, help="Pas căutare grosieră a decalajului [s]")
    parser.add_argument("--fine-step", type=float, default=0.001, help="Pas căutare fină a decalajului [s]")
    parser.add_argument(
        "--sync-window", type=float, default=0.0,
        help="Primele secunde folosite exclusiv pentru impulsul de sincronizare; recomandat 2.0 pentru capturi noi; 0 păstrează compatibilitatea",
    )
    parser.add_argument("--activity-window", type=float, default=0.50, help="Fereastra detecției mișcării [s]")
    parser.add_argument("--activity-threshold-mad", type=float, default=5.0, help="Pragul robust peste zgomotul de repaus")
    parser.add_argument("--activity-padding", type=float, default=0.25, help="Margine păstrată înainte/după mișcare [s]")
    parser.add_argument("--fir-taps", type=int, default=301, help="Numărul de coeficienți ai filtrului FIR (impar)")
    parser.add_argument("--primary-cutoff", type=float, default=6.0, help="Pragul anti-alias principal pentru QuantumX [Hz]")
    parser.add_argument("--conservative-cutoff", type=float, default=4.0, help="Pragul anti-alias conservator [Hz]")
    parser.add_argument("--no-xlsx", action="store_true", help="Nu încearcă exportul Excel")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if not (0.1 <= args.minimum_overlap <= 1.0):
        raise ValueError("--minimum-overlap trebuie să fie între 0.1 și 1.0")
    if args.coarse_step <= 0 or args.fine_step <= 0:
        raise ValueError("Pașii de căutare trebuie să fie pozitivi.")

    input_dir = args.input_dir.resolve()
    ee_path = (args.ee_phone or discover_input(input_dir, "ee_imu_data_*.csv")).resolve()
    qx_path = (args.quantumx or discover_input(input_dir, "*.txt")).resolve()
    output_dir = (args.output_dir or input_dir / "rezultate_aliniere").resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    ee_headers, ee_raw_rows, ee_times, ee_values, phone_values = read_ee_phone(ee_path)
    qx_headers, qx_raw_rows, qx_times, qx_values = read_quantumx(qx_path)
    validate_time("EE + Telefon", ee_times)
    validate_time("QuantumX", qx_times)
    qx_rate_hz = float(1.0 / np.median(np.diff(qx_times)))
    qx_filtered_6hz_all = fir_lowpass_zero_phase(
        qx_values, qx_rate_hz, args.primary_cutoff, args.fir_taps
    )
    qx_filtered_4hz_all = fir_lowpass_zero_phase(
        qx_values, qx_rate_hz, args.conservative_cutoff, args.fir_taps
    )

    phone_mapping = best_axis_mapping(ee_values, phone_values)
    phone_aligned_full = phone_mapping.apply(phone_values)
    # The primary comparison is Phone–QuantumX. EE remains an independent
    # witness that the three sensors observed the same movement interval.
    if args.sync_window > 0:
        sync_mask = ee_times <= ee_times[0] + args.sync_window
        if int(sync_mask.sum()) < 10:
            raise ValueError("Fereastra de sincronizare conține sub 10 eșantioane.")
        sync_times = ee_times[sync_mask]
        sync_values = phone_aligned_full[sync_mask]
        sync_overlap = min(0.8, args.minimum_overlap)
    else:
        sync_times = ee_times
        sync_values = phone_aligned_full
        sync_overlap = args.minimum_overlap
    shift = estimate_shift(
        sync_times,
        sync_values,
        qx_times,
        qx_values,
        sync_overlap,
        args.coarse_step,
        args.fine_step,
    )

    common_mask = (ee_times >= qx_times[0] + shift.shift_seconds) & (ee_times <= qx_times[-1] + shift.shift_seconds)
    common_times = ee_times[common_mask]
    ee_aligned = ee_values[common_mask]
    phone_aligned = phone_aligned_full[common_mask]
    qx_sampled, qx_source_indices = sample_nearest(qx_times, qx_values, common_times - shift.shift_seconds)
    qx_aligned = shift.mapping.apply(qx_sampled)
    qx_6hz_aligned = shift.mapping.apply(qx_filtered_6hz_all[qx_source_indices])
    qx_4hz_aligned = shift.mapping.apply(qx_filtered_4hz_all[qx_source_indices])

    common_rows_before_activity_trim = int(common_times.size)
    activity_slice, activity_trim_report = detect_joint_activity_interval(
        common_times,
        phone_aligned,
        qx_aligned,
        window_seconds=args.activity_window,
        threshold_mad=args.activity_threshold_mad,
        padding_seconds=args.activity_padding,
    )
    common_times = common_times[activity_slice]
    ee_aligned = ee_aligned[activity_slice]
    phone_aligned = phone_aligned[activity_slice]
    qx_aligned = qx_aligned[activity_slice]
    qx_6hz_aligned = qx_6hz_aligned[activity_slice]
    qx_4hz_aligned = qx_4hz_aligned[activity_slice]
    qx_source_indices = qx_source_indices[activity_slice]
    relative_times = common_times - common_times[0]
    phone_calibrated, calibration_rows = fit_phone_to_quantumx_calibration(phone_aligned, qx_aligned)
    phone_calibrated_6hz, calibration_6hz_rows = fit_phone_to_quantumx_calibration(phone_aligned, qx_6hz_aligned)
    phone_calibrated_4hz, calibration_4hz_rows = fit_phone_to_quantumx_calibration(phone_aligned, qx_4hz_aligned)
    aligned_rate_hz = float(1.0 / np.median(np.diff(common_times)))
    activity_rows = activity_correlations(ee_aligned, phone_aligned, qx_aligned, aligned_rate_hz)
    phone_rigid, agreement_rows, coherence_rows, rigid_calibration = advanced_validation(
        phone_aligned,
        qx_aligned,
        phone_calibrated,
        aligned_rate_hz,
    )

    aligned_headers = [
        "Timp_comun_s", "Timp_relativ_s",
        "EE_X_m_s2", "EE_Y_m_s2", "EE_Z_m_s2",
        "Telefon_X_aliniat_m_s2", "Telefon_Y_aliniat_m_s2", "Telefon_Z_aliniat_m_s2",
        "QuantumX_X_aliniat_m_s2", "QuantumX_Y_aliniat_m_s2", "QuantumX_Z_aliniat_m_s2",
        "Telefon_X_calibrat_QX_m_s2", "Telefon_Y_calibrat_QX_m_s2", "Telefon_Z_calibrat_QX_m_s2",
        "Magnitudine_EE_m_s2", "Magnitudine_Telefon_m_s2", "Magnitudine_QuantumX_m_s2",
        "QuantumX_timp_brut_s", "QuantumX_rand_sursa", "QuantumX_timp_aliniat_s", "Eroare_timp_ms",
    ]
    aligned_rows: list[list[float]] = []
    for index in range(common_times.size):
        aligned_rows.append(
            [
                float(common_times[index]),
                float(relative_times[index]),
                *[float(value) for value in ee_aligned[index]],
                *[float(value) for value in phone_aligned[index]],
                *[float(value) for value in qx_aligned[index]],
                *[float(value) for value in phone_calibrated[index]],
                float(np.linalg.norm(ee_aligned[index])),
                float(np.linalg.norm(phone_aligned[index])),
                float(np.linalg.norm(qx_aligned[index])),
                float(qx_times[qx_source_indices[index]]),
                int(qx_source_indices[index] + 2),
                float(qx_times[qx_source_indices[index]] + shift.shift_seconds),
                float((qx_times[qx_source_indices[index]] + shift.shift_seconds - common_times[index]) * 1000.0),
            ]
        )

    correlation_rows = correlations(ee_aligned, phone_aligned, qx_aligned)
    band_data_headers = [
        "Timp_relativ_s",
        "Telefon_X", "Telefon_Y", "Telefon_Z",
        "QuantumX_original_X", "QuantumX_original_Y", "QuantumX_original_Z",
        f"QuantumX_{args.primary_cutoff:g}Hz_X", f"QuantumX_{args.primary_cutoff:g}Hz_Y", f"QuantumX_{args.primary_cutoff:g}Hz_Z",
        f"QuantumX_{args.conservative_cutoff:g}Hz_X", f"QuantumX_{args.conservative_cutoff:g}Hz_Y", f"QuantumX_{args.conservative_cutoff:g}Hz_Z",
        f"Telefon_calibrat_{args.primary_cutoff:g}Hz_X", f"Telefon_calibrat_{args.primary_cutoff:g}Hz_Y", f"Telefon_calibrat_{args.primary_cutoff:g}Hz_Z",
        f"Telefon_calibrat_{args.conservative_cutoff:g}Hz_X", f"Telefon_calibrat_{args.conservative_cutoff:g}Hz_Y", f"Telefon_calibrat_{args.conservative_cutoff:g}Hz_Z",
    ]
    band_data_rows = [
        [
            float(relative_times[index]),
            *[float(value) for value in phone_aligned[index]],
            *[float(value) for value in qx_aligned[index]],
            *[float(value) for value in qx_6hz_aligned[index]],
            *[float(value) for value in qx_4hz_aligned[index]],
            *[float(value) for value in phone_calibrated_6hz[index]],
            *[float(value) for value in phone_calibrated_4hz[index]],
        ]
        for index in range(common_times.size)
    ]

    def validation_metrics(rows, axis):
        return next(row for row in rows if row["Axa"] == axis and row["Subset"] == "validare")

    band_comparison_rows: list[dict[str, float | str]] = []
    variants = [
        ("QuantumX original", None, qx_aligned, calibration_rows),
        (f"QuantumX limitat {args.primary_cutoff:g} Hz", args.primary_cutoff, qx_6hz_aligned, calibration_6hz_rows),
        (f"QuantumX limitat {args.conservative_cutoff:g} Hz", args.conservative_cutoff, qx_4hz_aligned, calibration_4hz_rows),
    ]
    for variant_name, cutoff_hz, target, calibration_variant_rows in variants:
        for axis_index, axis in enumerate(AXES):
            validation = validation_metrics(calibration_variant_rows, axis)
            band_comparison_rows.append(
                {
                    "Varianta": variant_name,
                    "Cutoff_Hz": cutoff_hz if cutoff_hz is not None else "fara filtru",
                    "Axa": axis,
                    "Corelatie_Telefon_QX": pearson(phone_aligned[:, axis_index], target[:, axis_index]),
                    "STD_QuantumX_m_s2": float(np.std(target[:, axis_index])),
                    "RMSE_necalibrat_m_s2": float(
                        np.sqrt(np.mean((phone_aligned[:, axis_index] - target[:, axis_index]) ** 2))
                    ),
                    "Gain_calibrare": float(validation["Gain"]),
                    "Offset_calibrare_m_s2": float(validation["Offset_m_s2"]),
                    "RMSE_validare_calibrat_m_s2": float(validation["RMSE_calibrat_m_s2"]),
                    "NRMSE_validare_calibrat": float(validation["NRMSE_calibrat"]),
                }
            )
    phone_labels = phone_mapping.labels(["Phone_X", "Phone_Y", "Phone_Z"])
    qx_labels = shift.mapping.labels(["QuantumX_CH1", "QuantumX_CH2", "QuantumX_CH3"])
    report = {
        "algorithm_version": 2,
        "sources": {"ee_phone": str(ee_path), "quantumx": str(qx_path)},
        "parameters": {
            "minimum_overlap_fraction": args.minimum_overlap,
            "coarse_step_seconds": args.coarse_step,
            "fine_step_seconds": args.fine_step,
            "sync_window_seconds": args.sync_window,
            "sync_offset_fixed_before_evaluation": True,
            "sync_strategy": "dedicated initial impulse" if args.sync_window > 0 else "legacy full-record search",
            "correlation": "Pearson",
            "resampling": "nearest original QuantumX sample; no interpolation",
            "primary_pair": "Phone vs QuantumX",
            "calibration_training_fraction": 0.70,
            "activity_window_seconds": args.activity_window,
            "activity_threshold_mad": args.activity_threshold_mad,
            "activity_padding_seconds": args.activity_padding,
            "quantumx_bandwidth_comparisons_hz": [args.primary_cutoff, args.conservative_cutoff],
            "fir_taps": args.fir_taps,
        },
        "alignment": {
            "reference_frame": "EE axis orientation; Phone is the temporal optimization target",
            "phone_mapping": phone_labels,
            "quantumx_mapping": qx_labels,
            "quantumx_shift_seconds": shift.shift_seconds,
            "common_start_seconds": float(common_times[0]),
            "common_end_seconds": float(common_times[-1]),
            "common_duration_seconds": float(common_times[-1] - common_times[0]),
            "search_objective": shift.objective,
        },
        "activity_trim": activity_trim_report,
        "samples": {
            "ee_phone_raw": int(ee_times.size),
            "quantumx_raw": int(qx_times.size),
            "common_before_activity_trim": common_rows_before_activity_trim,
            "aligned": int(common_times.size),
            "ee_phone_removed": int(ee_times.size - common_times.size),
            "removed_outside_quantumx_interval": int(ee_times.size - common_rows_before_activity_trim),
            "removed_inactive_start": int(activity_trim_report["removed_start_rows"]),
            "removed_inactive_end": int(activity_trim_report["removed_end_rows"]),
        },
        "estimated_rates_hz": {
            "ee_phone": float(1.0 / np.median(np.diff(ee_times))),
            "quantumx": float(1.0 / np.median(np.diff(qx_times))),
        },
        "correlations": correlation_rows,
        "activity_envelope_correlations": activity_rows,
        "phone_to_quantumx_calibration": calibration_rows,
        "phone_to_quantumx_rigid_calibration": rigid_calibration,
        "agreement_metrics_validation_only": agreement_rows,
        "bandwidth_comparison": band_comparison_rows,
        "phone_to_quantumx_6hz_calibration": calibration_6hz_rows,
        "phone_to_quantumx_4hz_calibration": calibration_4hz_rows,
    }

    aligned_csv = output_dir / "date_aliniate.csv"
    correlations_csv = output_dir / "corelatii_pearson.csv"
    activity_csv = output_dir / "dovada_sincronizare.csv"
    calibration_csv = output_dir / "calibrare_telefon_quantumx.csv"
    band_data_csv = output_dir / "date_comparatie_banda.csv"
    band_comparison_csv = output_dir / "comparatie_banda.csv"
    report_json = output_dir / "raport_aliniere.json"
    agreement_csv = output_dir / "metrici_acord_validare.csv"
    coherence_csv = output_dir / "coerenta_spectrala_validare.csv"
    rigid_csv = output_dir / "date_telefon_kabsch.csv"
    workbook_path = output_dir / "analiza_accelerometre.xlsx"
    write_csv(aligned_csv, aligned_headers, aligned_rows)
    correlation_headers = ["Pereche", "Corelatie_X", "Corelatie_Y", "Corelatie_Z", "Media_corelatiilor"]
    write_csv(
        correlations_csv,
        correlation_headers,
        [[row[header] for header in correlation_headers] for row in correlation_rows],
    )
    activity_headers = ["Fereastra_s", "Fereastra_esantioane", "Pereche", "Corelatie_anvelopa_RMS"]
    write_csv(
        activity_csv,
        activity_headers,
        [[row[header] for header in activity_headers] for row in activity_rows],
    )
    calibration_headers = [
        "Axa", "Subset", "Randuri", "Gain", "Offset_m_s2", "Corelatie_Pearson",
        "RMSE_brut_m_s2", "RMSE_calibrat_m_s2", "NRMSE_calibrat",
    ]
    write_csv(
        calibration_csv,
        calibration_headers,
        [[row[header] for header in calibration_headers] for row in calibration_rows],
    )
    write_csv(band_data_csv, band_data_headers, band_data_rows)
    agreement_headers = [
        "Varianta", "Axa", "pearson_r", "lin_ccc", "rmse_m_s2", "nrmse_std",
        "bland_altman_bias_m_s2", "bland_altman_lower_95_m_s2",
        "bland_altman_upper_95_m_s2",
    ]
    write_csv(
        agreement_csv,
        agreement_headers,
        [[row[header] for header in agreement_headers] for row in agreement_rows],
    )
    write_csv(
        coherence_csv,
        ["Varianta", "Axa", "Frecventa_Hz", "Coerenta_magnitude_squared"],
        coherence_rows,
    )
    write_csv(
        rigid_csv,
        ["Timp_relativ_s", "Telefon_Kabsch_X", "Telefon_Kabsch_Y", "Telefon_Kabsch_Z",
         "QuantumX_X", "QuantumX_Y", "QuantumX_Z"],
        [
            [float(relative_times[index]), *phone_rigid[index], *qx_aligned[index]]
            for index in range(common_times.size)
        ],
    )
    band_comparison_headers = [
        "Varianta", "Cutoff_Hz", "Axa", "Corelatie_Telefon_QX", "STD_QuantumX_m_s2",
        "RMSE_necalibrat_m_s2", "Gain_calibrare", "Offset_calibrare_m_s2",
        "RMSE_validare_calibrat_m_s2", "NRMSE_validare_calibrat",
    ]
    write_csv(
        band_comparison_csv,
        band_comparison_headers,
        [[row[header] for header in band_comparison_headers] for row in band_comparison_rows],
    )
    report_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    excel_written = False
    if not args.no_xlsx:
        excel_written = write_excel(
            workbook_path,
            report,
            aligned_headers,
            aligned_rows,
            correlation_rows,
            activity_rows,
            calibration_rows,
            band_data_headers,
            band_data_rows,
            band_comparison_rows,
            calibration_6hz_rows,
            calibration_4hz_rows,
            ee_headers,
            ee_raw_rows,
            qx_headers,
            qx_raw_rows,
        )

    print(f"EE + Telefon: {ee_times.size} rânduri -> {common_times.size} rânduri comune")
    print(f"QuantumX: {qx_times.size} rânduri, decalaj găsit = {shift.shift_seconds:.6f} s")
    print(f"Mapare Telefon:  {', '.join(phone_labels)}")
    print(f"Mapare QuantumX: {', '.join(qx_labels)}")
    for row in correlation_rows:
        print(
            f"{row['Pereche']}: X={row['Corelatie_X']:.3f}, Y={row['Corelatie_Y']:.3f}, "
            f"Z={row['Corelatie_Z']:.3f}, medie={row['Media_corelatiilor']:.3f}"
        )
    primary_activity = [
        row for row in activity_rows
        if row["Pereche"] == "Telefon vs QuantumX" and row["Fereastra_s"] == 0.50
    ][0]
    print(
        f"Dovadă sincronizare Telefon–QuantumX (anvelopă RMS 0.50 s): "
        f"r={primary_activity['Corelatie_anvelopa_RMS']:.3f}"
    )
    print(f"Calibrare Telefon–QuantumX: {calibration_csv}")
    print(f"Metrici acord pe validare: {agreement_csv}")
    print(f"Coerenta spectrala pe validare: {coherence_csv}")
    print(f"Comparație bandă QuantumX: {band_comparison_csv}")
    print(f"Date aliniate: {aligned_csv}")
    print(f"Corelații: {correlations_csv}")
    print(f"Raport audit: {report_json}")
    if excel_written:
        print(f"Excel: {workbook_path}")
    elif not args.no_xlsx:
        print("Excel nu a fost creat: instalează openpyxl (python -m pip install openpyxl).", file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"EROARE: {exc}", file=sys.stderr)
        raise SystemExit(1)
