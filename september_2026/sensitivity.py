"""Two sensitivity checks on the held-out agreement.
1. Notches of +-0.5 Hz and +-1.0 Hz at the reference rest peaks (and mains), applied to both signals.
2. An unconstrained linear map (3x3 matrix + bias) in place of the rotation, fitted on one leg, tested on the other.
"""
import json
import numpy as np
import agree as AG
from pipeline import FS, bandpass, nearest_join, pearson
from measurement_signal import fit_kabsch, agreement_metrics

tq, Q, tp = AG.tq, AG.Q, AG.tp
idx = nearest_join(tq, tp + AG.shift_at(tp))

def notch(a, fs, freqs, half):
    out = np.empty_like(a); N = a.shape[0]; ff = np.fft.rfftfreq(N, 1 / fs)
    for k in range(a.shape[1]):
        F = np.fft.rfft(a[:, k])
        for f0 in freqs:
            F[np.abs(ff - f0) <= half] = 0
        out[:, k] = np.fft.irfft(F, N)
    return out

Pfit = bandpass(AG.S["phone"], AG.fsp, 0.4, 20); Qfit = bandpass(Q, FS, 0.4, 20)[idx]
out = {}

def heldout(Pev, Qev, mapper="kabsch"):
    ph, rf = [], []
    for train, test in (("outbound", "return"), ("return", "outbound")):
        tr, te = AG.legs[train], AG.legs[test]
        if mapper == "kabsch":
            cal = fit_kabsch(Qfit[tr], Pfit[tr]); ph.append(cal.apply(Pev[te]))
        else:
            X = np.column_stack([Pfit[tr], np.ones(tr.sum())])
            M, *_ = np.linalg.lstsq(X, Qfit[tr], rcond=None)
            ph.append(np.column_stack([Pev[te], np.ones(te.sum())]) @ M)
            out.setdefault("linear_maps", []).append(np.round(M[:3], 4).tolist())
        rf.append(Qev[te])
    ph = np.vstack(ph); rf = np.vstack(rf)
    ms = [agreement_metrics(rf[:, i], ph[:, i]) for i in range(3)]
    amp = [float(ph[:, i].std() / rf[:, i].std()) for i in range(3)]
    return {a: {"r": round(m["pearson_r"], 4), "ccc": round(m["lin_ccc"], 4), "rmse": round(m["rmse_m_s2"], 4),
                "loa": round(1.96 * float(np.std(ph[:, i] - rf[:, i], ddof=1)), 4), "amp": round(amp[i], 3)}
            for i, (a, m) in enumerate(zip("XYZ", ms))}

freqs = [22.8, 27.0, 47.0, 49.95]
for band, (lo, hi) in (("0.4-20 Hz", (0.4, 20)), ("0.4-50 Hz", (0.4, 50))):
    Pev = bandpass(AG.S["phone"], AG.fsp, lo, hi); Qev = bandpass(Q, FS, lo, hi)
    out[f"{band} rotation"] = heldout(Pev, Qev[idx])
    out[f"{band} linear 3x3"] = heldout(Pev, Qev[idx], "linear")
    if hi == 50:
        for half in (0.5, 1.0):
            out[f"{band} rotation, notches +-{half} Hz"] = heldout(notch(Pev, AG.fsp, freqs, half), notch(Qev, FS, freqs, half)[idx])
for k, v in out.items():
    if k != "linear_maps":
        print(f"{k:<38}", "  ".join(f"{a}: r {d['r']:.4f} rmse {d['rmse']:.4f} loa {d['loa']:.4f} amp {d['amp']:.3f}" for a, d in v.items()))
print("linear maps (phone -> reference), per fold:")
for M in out["linear_maps"][:2]:
    print(np.array(M))
json.dump(out, open("out/sensitivity.json", "w"), indent=1)
