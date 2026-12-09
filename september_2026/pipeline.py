"""Phone-versus-reference validation pipeline for the 2026-09-04 session.

The phone is the device under test. The reference is a PCB 356A43 IEPE
accelerometer read by an HBM QuantumX MX840B at 300 Hz with a 50 Hz analog
low-pass. The Kinova arm is only the motion source: its feedback documents
and segments the motion, and it gives an independent check of the alignment.
It is not evaluated as a sensor.
"""
from __future__ import annotations

import math
import os
import sqlite3

import numpy as np

from measurement_signal import zero_phase_fir_highpass

SQLITE = os.environ.get("SEPT_SQLITE", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "phone_kinova_quantumx_20260904.sqlite3"))
QX_TXT = os.environ.get("SEPT_QX_TXT", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "quantumx_20260904.txt"))
FS = 300.0


# ---------------------------------------------------------------- loading
def _read(con, source):
    rows = con.execute(
        "SELECT arrival_ns, source_time_ns, seq, ax, ay, az FROM samples "
        "WHERE source=? AND ax IS NOT NULL ORDER BY arrival_ns", (source,)).fetchall()
    arrival = np.array([r[0] for r in rows], dtype=np.int64)
    src = np.array([r[1] if r[1] is not None else -1 for r in rows], dtype=np.int64)
    seq = np.array([r[2] for r in rows], dtype=np.int64)
    raw = np.array([(r[3], r[4], r[5]) for r in rows], dtype=float)
    return arrival, src, seq, raw


def lower_envelope_map(source_ns, arrival_ns, iterations=6, keep=0.20):
    """arrival ~= slope*source + intercept, anchored on the fastest packets."""
    x = source_ns.astype(float)
    y = arrival_ns.astype(float)
    mask = np.ones(x.size, bool)
    slope, icpt = np.polyfit(x, y, 1)
    for _ in range(iterations):
        slope, icpt = np.polyfit(x[mask], y[mask], 1)
        res = y - (slope * x + icpt)
        cand = res <= np.percentile(res, keep * 100)
        if cand.sum() < 50:
            break
        mask = cand
    res = y - (slope * x + icpt)
    icpt += res.min()
    latency = y - (slope * x + icpt)
    return slope, icpt, latency


def rate(t_ns):
    return 1e9 / float(np.median(np.diff(t_ns)))


def load_session():
    con = sqlite3.connect(SQLITE)
    ph_arr, ph_src, ph_seq, ph_raw = _read(con, "phone")
    km_arr, _, km_seq, km_raw = _read(con, "kinova")
    con.close()

    slope, icpt, latency = lower_envelope_map(ph_src, ph_arr)
    ph_host = np.rint(slope * ph_src.astype(float) + icpt).astype(np.int64)

    fs_own = rate(ph_host)
    fs_arr = rate(ph_arr)
    fs_km = rate(km_arr)
    # same 0.4 Hz zero-phase high-pass, each variant with the rate of its own time base
    ph_own = zero_phase_fir_highpass(ph_raw, fs_own, 0.4)
    ph_arrv = zero_phase_fir_highpass(ph_raw, fs_arr, 0.4)
    km = zero_phase_fir_highpass(km_raw, fs_km, 0.4)

    origin = int(ph_host[0])
    return dict(
        phone_t=(ph_host - origin) / 1e9, phone=ph_own,
        phone_t_arrival=(ph_arr - origin) / 1e9, phone_arrival=ph_arrv,
        arm_t=(km_arr - origin) / 1e9, arm=km,
        latency_ms=latency / 1e6, drift_ppm=(slope - 1) * 1e6,
        fs_phone_own=fs_own, fs_phone_arrival=fs_arr, fs_arm=fs_km,
        phone_seq=ph_seq, n_phone=len(ph_host), n_arm=len(km_arr),
    )


def load_reference():
    t, x, y, z = [], [], [], []
    with open(QX_TXT, encoding="latin-1") as f:
        next(f)
        for line in f:
            p = line.strip().split("\t")
            if len(p) < 4:
                continue
            t.append(float(p[0])); x.append(float(p[1])); y.append(float(p[2])); z.append(float(p[3]))
    return np.array(t), np.column_stack([x, y, z])


# ---------------------------------------------------------------- signal tools
def bandpass(a, fs, lo, hi):
    """Zero-phase FFT band limit; a is N or N x k."""
    a = np.asarray(a, float)
    one = a.ndim == 1
    a2 = a[:, None] if one else a
    out = np.empty_like(a2)
    n = a2.shape[0]
    f = np.fft.rfftfreq(n, 1 / fs)
    for i in range(a2.shape[1]):
        F = np.fft.rfft(a2[:, i] - a2[:, i].mean())
        F[(f < lo) | (f > hi)] = 0
        out[:, i] = np.fft.irfft(F, n)
    return out[:, 0] if one else out


def envelope(a, fs, win_s=0.25):
    m = np.sqrt((np.asarray(a) ** 2).sum(1))
    w = max(1, int(round(win_s * fs)))
    return np.sqrt(np.convolve(m ** 2, np.ones(w) / w, mode="same"))


def pearson(a, b):
    a = np.asarray(a, float) - np.mean(a)
    b = np.asarray(b, float) - np.mean(b)
    d = math.sqrt(float(a @ a) * float(b @ b))
    return float(a @ b / d) if d else float("nan")


def nearest_join(t_src, t_target):
    right = np.clip(np.searchsorted(t_src, t_target), 0, t_src.size - 1)
    left = np.clip(right - 1, 0, t_src.size - 1)
    return np.where(np.abs(t_src[right] - t_target) < np.abs(t_src[left] - t_target), right, left)
