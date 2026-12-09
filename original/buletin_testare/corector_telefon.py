"""Band correction of the phone accelerometer (phone frame), as one linear-phase FIR filter per axis.

  corector_telefon.py build [results_json]   -> corectie_telefon.json (gains, taps, delay), from analiza_articol
  corector_telefon.py check                  -> frequency response of the taps against the band gains

The same taps are used offline (this module, zero-phase: the output is shifted back by the delay) and on the
phone (the app convolves the last N samples and stamps the result with the timestamp of the centre sample).
Outside 0.4-50 Hz the gain is 1 (gravity and the slow tilt pass unchanged; above 50 Hz nothing was validated).
"""
from __future__ import annotations

import glob
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
OUT = HERE / "corectie_telefon.json"
FS = 300.0
NTAPS = 601                      # 2.0 s at 300 Hz; delay (N-1)/2 = 300 samples = 1.0 s; resolution about 0.5 Hz
EDGES = [0.4, 2.5, 5.0, 7.5, 10.0, 14.0, 20.0, 28.0, 40.0, 50.0]


def fill_gains(G):
    G = np.array(G, float)
    for k in range(3):
        col = G[:, k]
        ok = ~np.isnan(col)
        idx = np.arange(len(col))
        col[~ok] = np.interp(idx[~ok], idx[ok], col[ok])
        G[:, k] = col
    return G


def target_curve(G, f):
    """Piecewise-constant band gains with 0.5 Hz linear transitions; 1 below 0.15 Hz and above 55 Hz."""
    centres = [0.15] + [(a + b) / 2 for a, b in zip(EDGES[:-1], EDGES[1:])] + [55.0]
    out = np.ones((len(f), 3))
    for k in range(3):
        g = np.r_[1.0, G[:, k], 1.0]
        # step function between edges, then smoothed by the window of the FIR itself
        val = np.ones(len(f))
        for i, (a, b) in enumerate(zip(EDGES[:-1], EDGES[1:])):
            val[(f >= a) & (f < b)] = G[i, k]
        lo = (f >= 0.15) & (f < EDGES[0]); val[lo] = np.interp(f[lo], [0.15, EDGES[0]], [1.0, G[0, k]])
        hi = (f >= EDGES[-1]) & (f < 55.0); val[hi] = np.interp(f[hi], [EDGES[-1], 55.0], [G[-1, k], 1.0])
        out[:, k] = val
    return out


def design(G, n=NTAPS, fs=FS):
    nfft = 1 << 15
    f = np.fft.rfftfreq(nfft, 1 / fs)
    H = target_curve(G, f)
    taps = []
    for k in range(3):
        h = np.fft.irfft(H[:, k], n=nfft)
        w = np.hanning(n + 2)[1:-1]
        h = np.roll(h, n // 2)[:n] * w
        h -= (h.sum() - 1.0) * w / w.sum()       # exact unit gain at 0 Hz: gravity passes unchanged
        taps.append(h)
    return np.array(taps)


def response(taps, f, fs=FS):
    n = taps.shape[1]
    m = np.arange(n) - (n - 1) / 2
    return np.abs(np.exp(-2j * np.pi * np.outer(f, m) / fs) @ taps.T)


def build(results=None):
    if results is None:
        results = sorted(glob.glob(str(HERE / "date" / "analiza_articol_*" / "results_ref_hp_compensat.json")))[-1]
    r = json.loads(Path(results).read_text(encoding="utf-8"))
    G = fill_gains(r["gains_phone_frame"]["G"])
    taps = design(G)
    if OUT.exists():
        (HERE / f"corectie_telefon_{time.strftime('%Y%m%d_%H%M%S')}_vechi.json").write_text(OUT.read_text(encoding="utf-8"), encoding="utf-8")
    doc = {"version": time.strftime("%Y-%m-%d %H:%M"), "source": str(Path(results).resolve().relative_to(HERE)),
           "frame": "phone axes x, y, z (Android TYPE_ACCELEROMETER)", "fs_hz": FS, "edges_hz": EDGES,
           "gains": G.tolist(), "n_taps": NTAPS, "delay_samples": (NTAPS - 1) // 2,
           "validated": "horizontal axis along the motion, 0.4-20 Hz (see the article); z and > 20 Hz not validated",
           "flags": r["flags"], "taps": taps.tolist()}
    OUT.write_text(json.dumps(doc), encoding="utf-8")
    print("scris", OUT.name, "castiguri (x y z):")
    for i, (a, b) in enumerate(zip(EDGES[:-1], EDGES[1:])):
        print(f"  {a:>4}-{b:<4} " + " ".join(f"{G[i, k]:.3f}" for k in range(3)))


def load(path=OUT):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    return np.array(d["taps"]), d


def apply(a, taps):
    """Offline, zero-phase: a (N, 3) on a uniform 300 Hz grid -> corrected (N, 3), same timing."""
    n = taps.shape[1]
    pad = n
    out = np.empty_like(a, dtype=float)
    for k in range(3):
        x = np.pad(a[:, k], pad, mode="reflect")
        out[:, k] = np.convolve(x, taps[k], mode="same")[pad:-pad]
    return out


def check():
    taps, d = load()
    G = np.array(d["gains"])
    print("raspunsul filtrului la centrul fiecarei benzi / castigul tinta (x y z):")
    for i, (a, b) in enumerate(zip(EDGES[:-1], EDGES[1:])):
        fc = np.array([(a + b) / 2, a + 0.3 * (b - a), a + 0.7 * (b - a)])
        H = response(taps, fc)
        print(f"  {a:>4}-{b:<4} " + "  ".join(f"{H[:, k].min() / G[i, k]:.3f}..{H[:, k].max() / G[i, k]:.3f}" for k in range(3)))
    print("la 0 Hz:", np.round(response(taps, np.array([0.0]))[0], 4), " la 100 Hz:", np.round(response(taps, np.array([100.0]))[0], 3))


if __name__ == "__main__":
    {"build": lambda: build(sys.argv[2] if len(sys.argv) > 2 else None), "check": check}[sys.argv[1]]()
