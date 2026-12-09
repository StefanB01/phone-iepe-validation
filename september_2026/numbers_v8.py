"""Numbers that the v8 text adds next to the new equations (written to out/numbers_v8.json).

1. Lin's bias correction factor C_b = 2 / (v + 1/v + u^2) on the held-out data (Table 4), and r * C_b.
2. Bland-Altman regression slope expected from a pure scale factor alpha: 2 (alpha - 1) / (alpha + 1).
3. Gain of the 0.4 Hz FIR high-pass at a few frequencies, and the share of the reference variance
   below 1.2 Hz inside the primary band during the motion.
4. Support stiffness k_s = m_s (2 pi f_n)^2 for the 4.2 g sensor at the rest-peak frequencies.
"""
import json
import pickle

import numpy as np

import agree as AG
from measurement_signal import agreement_metrics

out = {}
A = json.load(open("out/agreement_v2.json"))
R2 = json.load(open("out/RESULTS_v2.json"))

# ---------------- 1 and 2: from the pooled held-out series (same as bootstrap.py, 0.4-20 Hz)
for band, (lo, hi) in (("0.4-20 Hz", (0.4, 20)), ("0.4-50 Hz", (0.4, 50))):
    cf, _ = AG.crossfit(lo, hi)
    P = np.vstack([cf["outbound"]["phone"], cf["return"]["phone"]])
    X = np.vstack([cf["outbound"]["ref"], cf["return"]["ref"]])
    rows = {}
    for i, a in enumerate("XYZ"):
        x, y = X[:, i], P[:, i]
        sx, sy = x.std(), y.std()                      # divisor n, as in Lin (1989)
        u = (y.mean() - x.mean()) / np.sqrt(sx * sy)
        v = sy / sx
        cb = 2 / (v + 1 / v + u ** 2)
        m = agreement_metrics(x, y)
        d = y - x; mm = (x + y) / 2
        slope = np.polyfit(mm, d, 1)[0]
        rows[a] = {"alpha": round(float(v), 4), "u": float(u), "C_b": round(float(cb), 4),
                   "r": round(m["pearson_r"], 4), "r_times_Cb": round(float(m["pearson_r"] * cb), 4),
                   "ccc": round(m["lin_ccc"], 4), "ba_slope": round(float(slope), 4),
                   "ba_slope_pure_scale": round(float(2 * (v - 1) / (v + 1)), 4),
                   "table4_amp_ratio": round(A[band][a]["amp_ratio"]["est"], 4)}
    out[band] = rows
    print(band, json.dumps(rows))

# ---------------- 3: FIR gain and variance share
fs, fc = AG.fsp, 0.4
taps = int(round(fs * 4)); taps += taps % 2 == 0
c = np.arange(taps) - (taps - 1) / 2
lp = 2 * fc / fs * np.sinc(2 * fc / fs * c) * np.blackman(taps); lp /= lp.sum()
hp = -lp; hp[taps // 2] += 1
gain = {str(f): round(float(abs(np.sum(hp * np.exp(-2j * np.pi * f / fs * np.arange(taps))))), 4)
        for f in (0.2, 0.4, 0.6, 0.8, 1.0, 1.2)}
SP = pickle.load(open("out/spectral2.pkl", "rb")); f = SP["f"]; Pxx = SP["Pxx"]
prim = (f >= 0.4) & (f <= 20); low = (f >= 0.4) & (f < 1.2)
share = (Pxx[low].sum(0) / Pxx[prim].sum(0) * 100).round(2).tolist()
out["fir"] = {"taps_at_fs_phone": int(taps), "taps_at_300": int(round(300 * 4)) + 1, "gain": gain,
              "ref_share_below_1p2Hz_of_primary_band_pct": share}
print("FIR", out["fir"])

# ---------------- 4: stiffness
m_s = 4.2e-3
out["stiffness_N_per_m"] = {str(fn): round(m_s * (2 * np.pi * fn) ** 2, 1) for fn in (23, 27, 47)}
print("stiffness", out["stiffness_N_per_m"])
json.dump(out, open("out/numbers_v8.json", "w"), indent=1)
