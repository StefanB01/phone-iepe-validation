"""Noise floors at rest and the coherence they allow during the motion.

Reference, phone and arm IMU are compared before the motion starts (the arm
holds its position). The rest spectra are the noise estimates. During the
motion, if the rest content is additive and independent of the motion, the
highest coherence the two channels can reach is
    g2_max(f) = (1 - Nref/Pref) * (1 - Nph/Pph)
with N the rest PSD and P the PSD during the motion.
"""
import json
import pickle

import numpy as np
from scipy.signal import welch, csd, find_peaks

import agree as AG
from pipeline import FS, bandpass, nearest_join

NPER = 512
S = AG.S; tp = AG.tp; tq = AG.tq; Q = AG.Q
onset, end, turn = AG.onset, AG.end, AG.turn
ramp = AG.AL["onset"]                      # first departure from rest (pre-motion ramp)
R_out = None

cf20, _ = AG.crossfit(0.4, 20)
R_for_out, b_for_out = cf20["outbound"]["R"], cf20["outbound"]["b"]   # fitted on return
R_for_ret, b_for_ret = cf20["return"]["R"], cf20["return"]["b"]       # fitted on outbound
R_mean = R_for_out                          # rest data are rotated with one of the two (0.42 deg apart)


def hp(a, fs):
    return bandpass(a, fs, 0.4, fs / 2)


def psd(a, fs, nper=NPER):
    f, p = welch(a, fs=fs, nperseg=nper, noverlap=nper // 2, axis=0, detrend="constant")
    return f, p


def band_rms(f, p, lo, hi):
    m = (f >= lo) & (f < hi)
    df = f[1] - f[0]
    return np.sqrt(p[m].sum(0) * df)


# ---------------------------------------------------------------- segments
# phone, whole record high-passed at 0.4 Hz already; rotate into reference axes
P_ref_axes = S["phone"] @ R_mean.T
ph_rest = P_ref_axes[(tp >= 1.0) & (tp < ramp - 0.1)]
shift0 = AG.shift_at(0.0)
q_hp = hp(Q, FS)
ref_rest_long = q_hp[(tq >= 1.0) & (tq < ramp + shift0 - 0.1)]             # reference only, before and during phone rest
ref_rest_ovl = q_hp[(tq >= 1.0 + AG.shift_at(1.0)) & (tq < ramp - 0.1 + AG.shift_at(ramp))]
# motion: paired samples (phone on its own clock, reference at the mapped times)
mm = (tp >= onset) & (tp <= end)
idx = nearest_join(tq, tp + AG.shift_at(tp))
ph_mot = np.where((tp < turn)[:, None], S["phone"] @ R_for_out.T + b_for_out, S["phone"] @ R_for_ret.T + b_for_ret)[mm]
ref_mot = q_hp[idx][mm]

# arm IMU: irregular host arrival times, linear interpolation onto a 500 Hz grid
ta = S["arm_t"]; A = S["arm"]
fa = 500.0
tg = np.arange(ta[0], ta[-1], 1 / fa)
Ag = np.column_stack([np.interp(tg, ta, A[:, i]) for i in range(3)])
arm_rest = Ag[(tg >= 1.0) & (tg < ramp - 0.1)]
arm_mot = Ag[(tg >= onset) & (tg <= end)]

out = {"windows_s": {"ramp_phone_time": float(ramp),
                     "phone_rest": [1.0, float(ramp - 0.1)],
                     "ref_rest_long_ref_time": [1.0, float(ramp + shift0 - 0.1)],
                     "motion_phone_time": [float(onset), float(end)]}}

bands = [(0.4, 5), (5, 20), (20, 45), (45, 55), (55, 150)]
res = {}
for name, arr, fs in (("ref_rest_long", ref_rest_long, FS), ("ref_rest_overlap", ref_rest_ovl, FS),
                      ("ref_motion", ref_mot, FS), ("phone_rest", ph_rest, AG.fsp),
                      ("phone_motion", ph_mot, AG.fsp), ("arm_rest", arm_rest, fa), ("arm_motion", arm_mot, fa)):
    f, p = psd(arr, fs, NPER if fs < 400 else 1024)
    d = {"n": int(len(arr)), "seconds": float(len(arr) / fs)}
    for lo, hi in bands + [(0.4, 20), (0.4, 50), (20, 50)]:
        if hi <= fs / 2:
            d[f"{lo}-{hi}"] = [round(float(v), 5) for v in band_rms(f, p, lo, hi)]
    res[name] = d
    res[name]["_f"] = f; res[name]["_p"] = p
    print(f"{name:<17} {d['seconds']:5.1f} s  " + "  ".join(f"{k}: {v}" for k, v in d.items() if "-" in k))

# ---------------------------------------------------------------- peaks in the reference rest spectrum
f, p = res["ref_rest_long"]["_f"], res["ref_rest_long"]["_p"]
fh, ph_ = psd(ref_rest_long, FS, 2048)                                   # 0.15 Hz bins for line location
peaks = {}
for i, a in enumerate("XYZ"):
    m = (fh >= 15) & (fh <= 70)
    pk, pr = find_peaks(10 * np.log10(ph_[m, i]), prominence=6)
    order = np.argsort(ph_[m, i][pk])[::-1][:6]
    peaks[a] = [(round(float(fh[m][pk][j]), 2), float(ph_[m, i][pk][j])) for j in order]
    print(a, "rest peaks (Hz, PSD):", [(fr, f"{v:.2e}") for fr, v in peaks[a]])
out["ref_rest_peaks"] = {a: [fr for fr, _ in v] for a, v in peaks.items()}

# stationarity of the reference rest floor: first and second halves of the long window
h = len(ref_rest_long) // 2
for part, arr in (("first half", ref_rest_long[:h]), ("second half", ref_rest_long[h:])):
    f2, p2 = psd(arr, FS)
    print(f"reference rest {part}: 20-45 Hz RMS", np.round(band_rms(f2, p2, 20, 45), 4),
          " 45-55 Hz", np.round(band_rms(f2, p2, 45, 55), 4))

# ---------------------------------------------------------------- measured and noise-limited coherence
fc, Pxx = welch(ref_mot, fs=FS, nperseg=NPER, noverlap=NPER // 2, axis=0)
_, Pyy = welch(ph_mot, fs=FS, nperseg=NPER, noverlap=NPER // 2, axis=0)
_, Pxy = csd(ref_mot, ph_mot, fs=FS, nperseg=NPER, noverlap=NPER // 2, axis=0)
coh = np.abs(Pxy) ** 2 / (Pxx * Pyy)
gain = np.abs(Pxy) / Pxx
nseg = (len(ref_mot) - NPER) // (NPER // 2) + 1
Nr = res["ref_rest_long"]["_p"]; Np = res["phone_rest"]["_p"]
# phone rest PSD is on the phone's own rate (300.02 Hz) with the same nper: bins differ by 0.008 %, map by index
bound = np.clip(1 - Nr / Pxx, 0, 1) * np.clip(1 - Np / Pyy, 0, 1)
bound_ref_only = np.clip(1 - Nr / Pxx, 0, 1)
for lo, hi in ((5, 20), (20, 50), (20, 45)):
    m = (fc >= lo) & (fc < hi)
    print(f"{lo}-{hi} Hz  measured coherence {np.round(coh[m].mean(0), 3)}  noise-limited bound {np.round(bound[m].mean(0), 3)}"
          f"  (reference noise only {np.round(bound_ref_only[m].mean(0), 3)})  SNR ref (P/N) {np.round((Pxx[m] / Nr[m]).mean(0), 1)}"
          f"  SNR phone {np.round((Pyy[m] / Np[m]).mean(0), 1)}")
    out[f"coh_{lo}-{hi}"] = {"measured": np.round(coh[m].mean(0), 3).tolist(), "bound": np.round(bound[m].mean(0), 3).tolist(),
                             "bound_ref_only": np.round(bound_ref_only[m].mean(0), 3).tolist(),
                             "snr_ref": np.round((Pxx[m] / Nr[m]).mean(0), 1).tolist(),
                             "snr_phone": np.round((Pyy[m] / Np[m]).mean(0), 1).tolist()}
out["nseg_motion"] = int(nseg)
out["bands"] = {k: {kk: vv for kk, vv in v.items() if not kk.startswith("_")} for k, v in res.items()}
json.dump(out, open("out/restnoise.json", "w"), indent=1)
pickle.dump({"f": fc, "coh": coh, "gain": gain, "bound": bound, "bound_ref_only": bound_ref_only,
             "Pxx": Pxx, "Pyy": Pyy, "Nr": Nr, "Np": Np, "nseg": nseg,
             "f_arm": res["arm_rest"]["_f"], "arm_rest": res["arm_rest"]["_p"], "arm_motion": res["arm_motion"]["_p"]},
            open("out/spectral2.pkl", "wb"))
print("segments during motion:", nseg)
