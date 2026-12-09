"""Validation analysis, as fixed in the protocol (v1.0, 27 Nov 2026).

  validation_analysis.py run <folder>   quick check of one run during the day: time base,
                                        tap alignment, agreement before correction
  validation_analysis.py correction     fits the correction on T2 runs 1 and 2 (rotation of
                                        the phone axes + one gain per axis) -> data/correction_<time>.json
  validation_analysis.py validate [correction.json]
                                        applies the correction unchanged to T2 runs 3-5 (validation),
                                        T3 and T8; metrics, intervals, criteria -> data/validation_<time>/

Processing (protocol, "Processing fixed in advance"): phone and QuantumX times mapped to the
logger clock by the lower envelope of the arrival delays; time shift from the T1 taps
(onset in both records, refined by cross-correlation of the acceleration magnitude in
+-20 ms); the same zero-phase FIR high-pass (0.4 Hz, Blackman) and FFT band limits
(0.4-20 Hz primary, 0.4-50 Hz secondary) on both; reference interpolated linearly at the
phone times. The run is the statistical unit.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
# Recorded run folders. In this repository they stay as recorded in original/buletin_testare/date (unpack_data.py
# puts them there). In the lab, new runs are written to DATA. LAB_RUNS overrides both.
_RECORDED = HERE.parent.parent / "original" / "buletin_testare" / "date"
RUNS = (Path(os.environ["LAB_RUNS"]) if os.environ.get("LAB_RUNS")
        else _RECORDED if any(_RECORDED.glob("T*_r*_*")) else DATA)
BANDS = {"primary": (0.4, 20.0), "secondary": (0.4, 50.0)}
FIR_TAPS = 2001
TAP_WIN_S = 0.020
CRIT = {"ccc_min": 0.90, "bias_max": 0.01, "ratio_lo": 0.95, "ratio_hi": 1.05, "ratio_sd_max": 0.03,
        "align_diff_max_ms": 1.0}
T975 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306}
RNG = np.random.default_rng(20261127)


# ---------------------------------------------------------------- loading and time base

def load_source(cap, source):
    con = sqlite3.connect(Path(cap).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        rows = con.execute("SELECT arrival_ns, source_time_ns, ax, ay, az FROM samples WHERE source=? "
                           "AND source_time_ns IS NOT NULL ORDER BY source_time_ns", (source,)).fetchall()
    finally:
        con.close()
    if not rows:
        return None
    arr = np.array([r[0] for r in rows], dtype=np.int64)
    src = np.array([r[1] for r in rows], dtype=np.int64)
    xyz = np.array([r[2:5] for r in rows], dtype=float)
    keep = np.concatenate(([True], np.diff(src) > 0))       # drop duplicates
    return arr[keep], src[keep], xyz[keep]


def map_time(arr, src, t0_ns, win_s=1.0):
    """Source time -> logger clock (s from t0_ns), by a line through the lower envelope of arrival - source."""
    d = arr - src
    d0 = int(np.median(d))
    s = (src - src[0]) / 1e9
    dd = (d - d0) / 1e9
    bins = np.floor(s / win_s).astype(int)
    idx = [np.where(bins == b)[0][np.argmin(dd[bins == b])] for b in np.unique(bins)]
    xs, ys = s[idx], dd[idx]
    for _ in range(3):
        b, a = np.polyfit(xs, ys, 1)
        res = ys - (a + b * xs)
        good = res < 0.002
        if good.all() or good.sum() < 5:
            break
        xs, ys = xs[good], ys[good]
    t = (src - t0_ns + d0) / 1e9 + a + b * s
    lat = (arr - t0_ns) / 1e9 - t
    return t, {"drift_ppm": float(b * 1e6), "latency_median_ms": float(np.median(lat) * 1e3),
               "latency_p95_ms": float(np.percentile(lat, 95) * 1e3), "envelope_points": int(len(xs))}


def load_run(folder):
    folder = Path(folder)
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    cap = folder / "capture.sqlite3"
    t0 = min(e["t0_ns"] for e in meta["events"]) if meta.get("events") else None
    out = {"folder": folder, "meta": meta, "t0_ns": t0}
    for name in ("phone", "quantumx"):
        loaded = load_source(cap, name)
        if loaded is None:
            raise RuntimeError(f"{folder.name}: the {name} data are missing")
        arr, src, xyz = loaded
        if t0 is None:
            t0 = int(arr[0])
            out["t0_ns"] = t0
        t, info = map_time(arr, src, t0)
        info["rate_hz"] = float((len(src) - 1) / ((src[-1] - src[0]) / 1e9))
        out[name] = {"t": t, "a": xyz, "info": info}
    return out


# ---------------------------------------------------------------- filters

def fir_highpass(fs, fc=0.4, taps=FIR_TAPS):
    n = np.arange(taps) - (taps - 1) / 2
    h = np.sinc(2 * fc / fs * n) * 2 * fc / fs * np.blackman(taps)
    h /= h.sum()
    hp = -h
    hp[(taps - 1) // 2] += 1.0
    return hp


def filt(a, fs, band):
    """Zero-phase FIR high-pass at 0.4 Hz, then FFT band limits. a: (N, 3) on a uniform grid."""
    hp = fir_highpass(fs)
    pad = len(hp)
    out = np.empty_like(a)
    for k in range(a.shape[1]):
        x = np.pad(a[:, k] - np.median(a[:, k]), pad, mode="reflect")
        y = np.convolve(x, hp, mode="same")[pad:-pad]
        Y = np.fft.rfft(y)
        f = np.fft.rfftfreq(len(y), 1 / fs)
        Y[(f < band[0]) | (f > band[1])] = 0
        out[:, k] = np.fft.irfft(Y, n=len(y))
    return out


def uniform(t, a, fs):
    """Linear resampling to a uniform grid (gaps are visible as straight lines; reported separately)."""
    tg = np.arange(t[0], t[-1], 1 / fs)
    return tg, np.column_stack([np.interp(tg, t, a[:, k]) for k in range(3)])


# ---------------------------------------------------------------- alignment

def hp_mag(a, fs, fc=5.0):
    Y = np.fft.rfft(a - a.mean(axis=0), axis=0)
    f = np.fft.rfftfreq(len(a), 1 / fs)
    Y[f < fc] = 0
    return np.linalg.norm(np.fft.irfft(Y, n=len(a), axis=0), axis=1)


def tap_lags(run):
    """Phone minus reference time at each T1 tap (s): onset in both, refined by cross-correlation."""
    meta = run["meta"]
    prompts = [(tp["prompt_ns"] - run["t0_ns"]) / 1e9 for tp in meta.get("taps", []) if tp["label"].startswith("T1")]
    fs = 2000.0                                   # fine grid for the correlation
    out = []
    for p in prompts:
        segs = []
        for name in ("quantumx", "phone"):
            t, a = run[name]["t"], run[name]["a"]
            sel = (t > p - 0.3) & (t < p + 2.5)
            if sel.sum() < 50:
                break
            tg, ag = uniform(t[sel], a[sel], fs)
            m = hp_mag(ag, fs)
            segs.append((tg, m))
        if len(segs) < 2:
            continue
        (tq, mq), (tp_, mp) = segs
        iq = np.argmax(mq)
        if mq[iq] < 8 * np.median(mq) or mp.max() < 8 * np.median(mp):
            continue
        tpk = tq[iq]
        # onset = first sample before the peak above 20 % of the peak
        def onset(tg, m, centre):
            sel = np.where((tg > centre - 0.15) & (tg <= centre + 0.15))[0]
            k = sel[np.argmax(m[sel])]
            thr = 0.2 * m[k]
            j = k
            while j > sel[0] and m[j] > thr:
                j -= 1
            return tg[j]
        oq, op = onset(tq, mq, tpk), onset(tp_, mp, tpk)
        lag0 = op - oq
        # refine: correlation of the magnitudes within +-20 ms around the coarse lag
        w = (tq > oq - 0.05) & (tq < oq + 0.25)
        ref = mq[w] / (np.linalg.norm(mq[w]) + 1e-12)
        best, bl = -1, lag0
        for lag in np.arange(lag0 - TAP_WIN_S, lag0 + TAP_WIN_S, 1 / fs):
            ph = np.interp(tq[w] + lag, tp_, mp)
            c = float(np.dot(ref, ph) / (np.linalg.norm(ph) + 1e-12))
            if c > best:
                best, bl = c, lag
        out.append({"t_s": float(oq), "lag_onset_s": float(lag0), "lag_s": float(bl), "corr": best})
    return out


def band_mag(a, fs, lo=0.5, hi=20.0):
    Y = np.fft.rfft(a - a.mean(axis=0), axis=0)
    f = np.fft.rfftfreq(len(a), 1 / fs)
    Y[(f < lo) | (f > hi)] = 0
    return np.linalg.norm(np.fft.irfft(Y, n=len(a), axis=0), axis=1)


def sync_lags(run, max_lag=0.10):
    """Phone minus reference time from the arm-made time marks ('sync' steps), one value per block.

    Cross-correlation of the acceleration magnitude (0.5-20 Hz) over the sync block only, so the
    evaluated motion is not used."""
    blocks = {}
    for e in run["meta"].get("events", []):
        if e["label"].startswith("sync "):
            w = e["label"].split()[1]
            t0, t1 = (e["t0_ns"] - run["t0_ns"]) / 1e9, (e["t1_ns"] - run["t0_ns"]) / 1e9
            lo, hi = blocks.get(w, (t0, t1))
            blocks[w] = (min(lo, t0), max(hi, t1))
    fs = 1000.0
    out = []
    for w, (t0, t1) in blocks.items():
        a0, a1 = t0 - 0.5, t1 + 0.8
        segs = []
        for name in ("quantumx", "phone"):
            t, a = run[name]["t"], run[name]["a"]
            sel = (t > a0 - 0.3) & (t < a1 + 0.3)
            if sel.sum() < 100:
                break
            tg, ag = uniform(t[sel], a[sel], fs)
            segs.append((tg, band_mag(ag, fs)))
        if len(segs) < 2:
            continue
        (tq, mq), (tp_, mp) = segs
        w_ = (tq > a0) & (tq < a1)
        ref = mq[w_] - mq[w_].mean()
        lags = np.arange(-max_lag, max_lag + 1e-9, 1 / fs)
        c = []
        for lag in lags:
            ph = np.interp(tq[w_] + lag, tp_, mp)
            ph = ph - ph.mean()
            c.append(float(np.dot(ref, ph) / (np.linalg.norm(ref) * np.linalg.norm(ph) + 1e-12)))
        c = np.array(c)
        i = int(np.argmax(c))
        off = 0.0
        if 0 < i < len(c) - 1:
            den = c[i - 1] - 2 * c[i] + c[i + 1]
            off = 0.5 * (c[i - 1] - c[i + 1]) / den if den else 0.0
        out.append({"t_s": float((t0 + t1) / 2), "lag_s": float(lags[i] + off / fs), "corr": float(c[i]),
                    "block": w, "source": "arm sync"})
    return out


def apply_alignment(run, taps):
    """Shift (and drift, when taps exist before and after) of the phone time."""
    if not taps:
        raise RuntimeError(f"{run['folder'].name}: no T1 tap found in both records")
    ts = np.array([x["t_s"] for x in taps])
    lags = np.array([x["lag_s"] for x in taps])
    mid = np.median(ts)
    before, after = lags[ts < mid], lags[ts >= mid]
    if len(before) and len(after) and ts.max() - ts.min() > 20:
        b, a = np.polyfit(ts, lags, 1)
    else:
        a, b = float(np.median(lags)), 0.0
    run["phone"]["t_aligned"] = run["phone"]["t"] - (a + b * run["phone"]["t"])
    resid = lags - (a + b * ts)
    return {"shift_ms": float((a + b * mid) * 1e3), "drift_ppm": float(b * 1e6), "taps": len(taps),
            "residual_ms_max": float(np.max(np.abs(resid)) * 1e3)}


# ---------------------------------------------------------------- pairing and metrics

def motion_windows(run):
    meta = run["meta"]
    plan = meta.get("plan", [])
    wins = []
    for e in meta.get("events", []):
        st = plan[e["step"] - 1] if 0 < e["step"] <= len(plan) else {}
        if st.get("measured"):
            wins.append({"label": e["label"], "t0": (e["t0_ns"] - run["t0_ns"]) / 1e9,
                         "t1": (e["t1_ns"] - run["t0_ns"]) / 1e9})
    return wins


def paired(run, band, windows):
    """Filtered phone (raw axes) and reference interpolated at the phone times, inside the windows."""
    ph, qx = run["phone"], run["quantumx"]
    fs_p, fs_q = ph["info"]["rate_hz"], qx["info"]["rate_hz"]
    tp = ph.get("t_aligned", ph["t"])
    tpu, apu = uniform(tp, ph["a"], fs_p)
    tqu, aqu = uniform(qx["t"], qx["a"], fs_q)
    fp, fq = filt(apu, fs_p, band), filt(aqu, fs_q, band)
    sel = np.zeros(len(tpu), bool)
    seg = np.full(len(tpu), -1)
    for i, w in enumerate(windows):
        m = (tpu >= w["t0"]) & (tpu <= w["t1"]) & (tpu > tqu[0]) & (tpu < tqu[-1])
        sel |= m
        seg[m] = i
    ref = np.column_stack([np.interp(tpu[sel], tqu, fq[:, k]) for k in range(3)])
    near = np.column_stack([fq[np.clip(np.searchsorted(tqu, tpu[sel]), 0, len(tqu) - 1), k] for k in range(3)])
    return {"t": tpu[sel], "phone": fp[sel], "ref": ref, "ref_nearest": near, "seg": seg[sel], "fs": fs_p}


def kabsch(p, q):
    """Rotation R with q ~ R p (rows are samples)."""
    h = p.T @ q
    u, _, vt = np.linalg.svd(h)
    d = np.sign(np.linalg.det(vt.T @ u.T))
    return vt.T @ np.diag([1, 1, d]) @ u.T


def rms(x):
    return float(np.sqrt(np.mean(x ** 2)))


def metrics(x, y):
    """x reference, y phone (one axis)."""
    d = y - x
    mx, my = x.mean(), y.mean()
    vx, vy = x.var(), y.var()
    cov = np.mean((x - mx) * (y - my))
    sd = d.std(ddof=1)
    return {"r": float(cov / math.sqrt(vx * vy)), "ccc": float(2 * cov / (vx + vy + (mx - my) ** 2)),
            "bias": float(d.mean()), "loa_lo": float(d.mean() - 1.96 * sd), "loa_hi": float(d.mean() + 1.96 * sd),
            "rmse": float(math.sqrt(np.mean(d ** 2))), "ratio": rms(y) / rms(x), "rms_ref": rms(x),
            "loa_rel": float(1.96 * sd / rms(x)), "nrmse": float(math.sqrt(np.mean(d ** 2)) / rms(x))}


def block_len(d, fs):
    d = d - d.mean()
    ac = np.correlate(d, d, "full")[len(d) - 1:]
    ac /= ac[0]
    k = np.argmax(ac < 1 / math.e) if np.any(ac < 1 / math.e) else len(ac) - 1
    return max(1.0, math.ceil(k / fs / 0.5) * 0.5)


def bootstrap(x, y, fs, L_s, reps=1000):
    n = len(x)
    L = max(2, int(L_s * fs))
    nb = max(1, n // L)
    cc, ra = [], []
    for _ in range(reps):
        st = RNG.integers(0, n - L, nb)
        idx = (st[:, None] + np.arange(L)).ravel()
        m = metrics(x[idx], y[idx])
        cc.append(m["ccc"])
        ra.append(m["ratio"])
    return {"block_s": L_s, "ccc_ci": [float(np.percentile(cc, 2.5)), float(np.percentile(cc, 97.5))],
            "ratio_ci": [float(np.percentile(ra, 2.5)), float(np.percentile(ra, 97.5))]}


def corr_lag(x, y, fs, max_s=0.05):
    """Residual lag (s) between y and x by cross-correlation (summed over axes), parabolic refinement."""
    lags = np.arange(-int(max_s * fs), int(max_s * fs) + 1)
    c = np.array([sum(np.dot(x[max(0, -l):len(x) - max(0, l), k], y[max(0, l):len(y) - max(0, -l), k])
                      for k in range(3)) for l in lags])
    i = int(np.argmax(c))
    if 0 < i < len(c) - 1:
        den = c[i - 1] - 2 * c[i] + c[i + 1]
        off = 0.5 * (c[i - 1] - c[i + 1]) / den if den else 0.0
    else:
        off = 0.0
    return float((lags[i] + off) / fs)


# ---------------------------------------------------------------- run lists

def excluded():
    """data/excluded.json: {folder: reason} for runs whose data are known to be incomplete."""
    f = DATA / "excluded.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def runs_of(tag, r=None, complete=True):
    out = []
    skip = excluded()
    for f in sorted(RUNS.glob(f"{tag}_r*_*")):
        if not (f / "meta.json").exists():
            continue
        meta = json.loads((f / "meta.json").read_text(encoding="utf-8"))
        if complete and meta.get("status") not in ("complet", "complete"):  # recorded runs use "complet"
            continue
        if f.name in skip:
            continue
        tilt = (meta.get("phone_tilt") or {}).get("tilt_deg")
        if "S" in tag and tilt is not None and tilt > 0.2:
            continue        # series runs made with a tilted phone are repeated after levelling; the repeat is used
        try:
            run_no = int(f.name.split("_r")[1].split("_")[0])
        except ValueError:
            continue
        if r is None or run_no == r:
            out.append((run_no, f))
    # the newest complete folder of each run number (a repeat replaces an incomplete one)
    best = {}
    for n, f in out:
        best[n] = f
    return sorted(best.items())


def prepare(folder):
    run = load_run(folder)
    taps = tap_lags(run)
    if not taps:
        taps = sync_lags(run)
    run["alignment"] = apply_alignment(run, taps)
    run["alignment"]["tap_details"] = taps
    return run


# ---------------------------------------------------------------- commands

def cmd_run(folder):
    try:
        run = prepare(folder)
    except Exception as exc:  # noqa: BLE001  (runs without taps: T0, T7)
        print(f"  {Path(folder).name}: quick check incomplete ({exc})")
        try:
            run = load_run(folder)
            for name in ("phone", "quantumx"):
                i = run[name]["info"]
                print(f"  {name:8s}: {i['rate_hz']:.2f} Hz, drift {i['drift_ppm']:+.1f} ppm")
        except Exception as exc2:  # noqa: BLE001
            print("  the data cannot be read either:", exc2)
        return 0
    print(f"{Path(folder).name}:")
    for name in ("phone", "quantumx"):
        i = run[name]["info"]
        print(f"  {name:8s}: {i['rate_hz']:.2f} Hz, drift {i['drift_ppm']:+.1f} ppm, median latency "
              f"{i['latency_median_ms']:.1f} ms (p95 {i['latency_p95_ms']:.1f})")
    al = run["alignment"]
    print(f"  alignment from {al['taps']} taps: shift {al['shift_ms']:.2f} ms, drift {al['drift_ppm']:+.1f} ppm,"
          f" max residual {al['residual_ms_max']:.2f} ms")
    wins = motion_windows(run)
    if not wins:
        print("  (no measured motion in this run)")
        return 0
    pr = paired(run, BANDS["primary"], wins)
    R = kabsch(pr["phone"], pr["ref"])
    pc = pr["phone"] @ R.T
    for k, ax in enumerate("XYZ"):
        m = metrics(pr["ref"][:, k], pc[:, k])
        print(f"  {ax}: r {m['r']:.3f}, CCC {m['ccc']:.3f}, ratio {m['ratio']:.3f}, LoA/RMS {m['loa_rel']:.2f}"
              f" (reference RMS {m['rms_ref']:.3f} m/s2)")
    print(f"  residual delay (correlation): {corr_lag(pr['ref'], pc, pr['fs']) * 1e3:+.2f} ms")
    return 0


def cmd_correction(t2="T2", prefix="correction"):
    cal = [f for n, f in runs_of(t2) if n in (1, 2)]
    if len(cal) < 2:
        print("T2 runs 1 and 2 must be complete.")
        return 2
    P, Q, per = [], [], []
    for f in cal:
        run = prepare(f)
        pr = paired(run, BANDS["primary"], motion_windows(run))
        P.append(pr["phone"])
        Q.append(pr["ref"])
        per.append({"folder": f.name, "alignment": {k: v for k, v in run["alignment"].items() if k != "tap_details"}})
    P, Q = np.vstack(P), np.vstack(Q)
    R = kabsch(P, Q)
    PR = P @ R.T
    gain = [rms(Q[:, k]) / rms(PR[:, k]) for k in range(3)]
    corr = {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "protocol": "v1.0", "fitted_on": [f.name for f in cal],
            "band_hz": BANDS["primary"], "rotation_phone_to_reference": R.tolist(), "gain_per_axis": gain,
            "rotation_angle_deg": float(math.degrees(math.acos(max(-1, min(1, (np.trace(R) - 1) / 2))))),
            "model": "a_corrected = diag(gain) @ R @ a_phone (after the same 0.4 Hz high-pass)", "runs": per}
    path = DATA / f"{prefix}_{time.strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(corr, indent=2), encoding="utf-8")
    print("Correction coefficients (from T2 runs 1-2): X %.4f  Y %.4f  Z %.4f" % tuple(gain))
    print(f"Rotation of the phone axes: {corr['rotation_angle_deg']:.2f} deg. File: {path.name}")
    return 0


def latest_correction(prefix="correction"):
    c = sorted(DATA.glob(f"{prefix}_*.json"))
    return c[-1] if c else None


def evaluate(run, corr, band):
    R, g = np.array(corr["rotation_phone_to_reference"]), np.array(corr["gain_per_axis"])
    pr = paired(run, band, motion_windows(run))
    raw = pr["phone"] @ R.T
    cor = raw * g
    res = {"axes": {}, "residual_lag_ms": corr_lag(pr["ref"], cor, pr["fs"]) * 1e3}
    for k, ax in enumerate("xyz"):
        x, y = pr["ref"][:, k], cor[:, k]
        m = metrics(x, y)
        m["ratio_before_gain"] = rms(raw[:, k]) / rms(x)
        m["nearest_pairing"] = metrics(pr["ref_nearest"][:, k], y)["ccc"]
        L = block_len(y - x, pr["fs"])
        m["bootstrap"] = bootstrap(x, y, pr["fs"], L)
        m["bootstrap_sensitivity"] = [bootstrap(x, y, pr["fs"], s, reps=300) for s in (0.5, 1, 2, 3, 4)]
        by_seg = {}
        for i in np.unique(pr["seg"]):
            sel = pr["seg"] == i
            if sel.sum() > 300:
                by_seg[str(int(i))] = metrics(x[sel], y[sel])["ccc"]
        m["ccc_by_traversal"] = by_seg
        res["axes"][ax] = m
    return res


def stats(vals):
    v = np.array(vals, float)
    n = len(v)
    if n < 2:
        return {"n": n, "mean": float(v.mean()) if n else None}
    half = T975.get(n - 1, 2.0) * v.std(ddof=1) / math.sqrt(n)
    return {"n": n, "mean": float(v.mean()), "sd": float(v.std(ddof=1)), "ci95": [float(v.mean() - half),
                                                                                    float(v.mean() + half)]}


def sine_check(run, corr):
    """T8: amplitude and phase of phone (corrected) and reference at the commanded frequency, per segment."""
    sub = sorted(run["folder"].glob("sinus_*"))
    if not sub:
        return None
    sm = json.loads((sub[-1] / "meta.json").read_text(encoding="utf-8"))
    first = open(sub[-1] / "commands.csv").readlines()[1].split(",")
    origin = (int(first[0]) - float(first[1]) * 1e9 - run["t0_ns"]) / 1e9
    axis = "xyz".index(sm["args"]["axis"])
    R, g = np.array(corr["rotation_phone_to_reference"]), np.array(corr["gain_per_axis"])
    out = []
    for s in sm["segments"]:
        w = [{"label": f"{s['f_hz']} Hz", "t0": origin + s["t0"] + s["ramp_s"], "t1": origin + s["t0"] + s["ramp_s"] + s["hold_s"]}]
        pr = paired(run, (0.4, 20.0), w)
        y = (pr["phone"] @ R.T * g)[:, axis]
        x = pr["ref"][:, axis]
        tt = pr["t"]
        wv = 2 * math.pi * s["f_hz"]
        A = np.column_stack([np.sin(wv * tt), np.cos(wv * tt), np.ones_like(tt)])
        cx, cy = np.linalg.lstsq(A, x, rcond=None)[0], np.linalg.lstsq(A, y, rcond=None)[0]
        ax_, ay_ = math.hypot(cx[0], cx[1]), math.hypot(cy[0], cy[1])
        ph = math.degrees(math.atan2(cy[1], cy[0]) - math.atan2(cx[1], cx[0]))
        out.append({"f_hz": s["f_hz"], "amp_ref": ax_, "amp_phone": ay_, "ratio": ay_ / ax_ if ax_ else None,
                    "phase_deg": (ph + 180) % 360 - 180})
    return out


def cmd_validate(corr_path=None, t2="T2", t3="T3", t8="T8", label="validation", prefix="correction"):
    corr_path = Path(corr_path) if corr_path else latest_correction(prefix)
    if not corr_path:
        print("Run first: validation_analysis.py correction")
        return 2
    corr = json.loads(corr_path.read_text(encoding="utf-8"))
    outdir = DATA / f"{label}_{time.strftime('%Y%m%d_%H%M%S')}"
    outdir.mkdir()
    results = {"correction": corr_path.name, "criteria": CRIT, "runs": {}}
    groups = {t2: runs_of(t2)}
    for tag in sorted({f.name.split("_r")[0] for f in RUNS.glob(f"{t3}-*_r*_*")}):
        groups[tag] = runs_of(tag)
    for tag in (f"{t8}-x", f"{t8}-y", f"{t8}-z"):
        groups[tag] = runs_of(tag)
    for tag, runs in groups.items():
        for n, f in runs:
            run = prepare(f)
            entry = {"folder": f.name, "run": n,
                     "alignment": {k: v for k, v in run["alignment"].items() if k != "tap_details"},
                     "rates": {s: run[s]["info"] for s in ("phone", "quantumx")}}
            if tag.startswith(t8):
                entry["sine"] = sine_check(run, corr)
            else:
                entry["bands"] = {b: evaluate(run, corr, rng) for b, rng in BANDS.items()}
            results["runs"][f"{tag}_r{n}"] = entry
            print("analysed", f.name)
    # criteria on T2 runs 3-5, primary band
    val = {k: v for k, v in results["runs"].items() if k.startswith(f"{t2}_r") and int(k.split("_r")[1]) >= 3}
    allt2 = {k: v for k, v in results["runs"].items() if k.startswith(f"{t2}_r")}
    crit = {}
    for ax in "xyz":
        ccc = [v["bands"]["primary"]["axes"][ax]["ccc"] for v in val.values()]
        bias = [abs(v["bands"]["primary"]["axes"][ax]["bias"]) for v in val.values()]
        ratio = [v["bands"]["primary"]["axes"][ax]["ratio"] for v in val.values()]
        before = [v["bands"]["primary"]["axes"][ax]["ratio_before_gain"] for v in allt2.values()]
        lag = [abs(v["bands"]["primary"]["residual_lag_ms"]) for v in val.values()]
        c = {"ccc_each_run": ccc, "ccc_ok": bool(ccc) and min(ccc) >= CRIT["ccc_min"],
             "bias_max": max(bias) if bias else None, "bias_ok": bool(bias) and max(bias) <= CRIT["bias_max"],
             "ratio_mean": stats(ratio), "ratio_ok": bool(ratio) and CRIT["ratio_lo"] <= float(np.mean(ratio)) <= CRIT["ratio_hi"],
             "ratio_before_gain_all_mountings": stats(before),
             "stability_ok": len(before) >= 2 and float(np.std(before, ddof=1)) <= CRIT["ratio_sd_max"],
             "align_diff_ms_max": max(lag) if lag else None,
             "align_ok": bool(lag) and max(lag) <= CRIT["align_diff_max_ms"]}
        c["pass"] = all(c[k] for k in ("ccc_ok", "bias_ok", "ratio_ok", "stability_ok", "align_ok"))
        crit[ax] = c
    results["acceptance"] = crit
    results["validated"] = all(c["pass"] for c in crit.values()) and len(val) >= 3
    (outdir / "results.json").write_text(json.dumps(results, indent=2, default=float), encoding="utf-8")
    lines = [f"# Validation: results ({outdir.name})", "", f"Correction: {corr_path.name}, coefficients X {corr['gain_per_axis'][0]:.4f}, "
             f"Y {corr['gain_per_axis'][1]:.4f}, Z {corr['gain_per_axis'][2]:.4f}; validation runs: {len(val)}.", "",
             "| Axis | min CCC (>= 0.90) | max bias (<= 0.01) | mean ratio (0.95-1.05) | ratio SD between mountings (<= 0.03) | alignment (<= 1 ms) | Result |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for ax, c in crit.items():
        lines.append(f"| {ax.upper()} | {min(c['ccc_each_run']) if c['ccc_each_run'] else float('nan'):.3f} | "
                     f"{c['bias_max'] if c['bias_max'] is not None else float('nan'):.4f} | "
                     f"{c['ratio_mean'].get('mean') or float('nan'):.3f} | "
                     f"{c['ratio_before_gain_all_mountings'].get('sd', float('nan')):.3f} | "
                     f"{c['align_diff_ms_max'] if c['align_diff_ms_max'] is not None else float('nan'):.2f} ms | "
                     f"{'PASS' if c['pass'] else 'FAIL'} |")
    lines += ["", "Validation: " + ("YES, all criteria on all axes." if results["validated"] else "NO (see the table).")]
    (outdir / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["run"] and len(argv) > 1:
        return cmd_run(argv[1])
    if argv[:1] == ["correction"]:
        return cmd_correction()
    if argv[:1] == ["series"]:
        # unattended series in one mounting: correction from T2S runs 1-2, applied to the rest
        if cmd_correction("T2S", "series_correction") != 0:
            return 2
        return cmd_validate(None, "T2S", "T3S", "T8S", "series_validation", "series_correction")
    if argv[:1] == ["validate"]:
        return cmd_validate(argv[1] if len(argv) > 1 else None)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
