"""Line widths and phase stability of the reference rest tones, and a notch sensitivity check."""
import numpy as np, json
import agree as AG
from pipeline import FS, bandpass, nearest_join, pearson
from measurement_signal import fit_kabsch, agreement_metrics

tq, Q = AG.tq, AG.Q
ramp = AG.AL["onset"]; shift0 = AG.shift_at(0.0)
q = bandpass(Q, FS, 0.4, 150)
rest = (tq >= 1.0) & (tq < ramp + shift0 - 0.1)
x = q[rest]; t = tq[rest]
lines = {"X": 26.95, "Y": 46.73, "Z": 23.14}
# zero-padded periodogram for precise frequency and -3 dB width (Hann window)
n = len(x); w = np.hanning(n); nfft = 1 << 20
f = np.fft.rfftfreq(nfft, 1 / FS)
for i, a in enumerate("XYZ"):
    F = np.abs(np.fft.rfft((x[:, i] - x[:, i].mean()) * w, nfft)) ** 2
    m = (f > lines[a] - 1.5) & (f < lines[a] + 1.5)
    k = np.argmax(F[m]); f0 = f[m][k]; half = F[m] >= F[m][k] / 2
    # contiguous -3 dB region around the peak
    idx = np.where(m)[0]; j = idx[k]; lo = j; hi = j
    while F[lo - 1] >= F[j] / 2: lo -= 1
    while F[hi + 1] >= F[j] / 2: hi += 1
    width = f[hi] - f[lo]
    # phase and amplitude in 4 consecutive windows (least-squares sinusoid at f0)
    segs = np.array_split(np.arange(n), 4); amps = []; phs = []
    for s in segs:
        tt = t[s]; A = np.column_stack([np.cos(2 * np.pi * f0 * tt), np.sin(2 * np.pi * f0 * tt), np.ones_like(tt)])
        c, *_ = np.linalg.lstsq(A, x[s, i], rcond=None)
        amps.append(np.hypot(c[0], c[1])); phs.append(np.degrees(np.arctan2(-c[1], c[0])))
    # Hann main-lobe -3 dB width for a pure tone of this length: 1.44 / T
    print(f"{a}: line {f0:.3f} Hz, -3 dB width {width:.3f} Hz (pure-tone limit {1.44 / (n / FS):.3f} Hz), "
          f"amplitude per quarter {np.round(amps, 4)} m/s2 (RMS {np.mean(amps) / np.sqrt(2):.4f}), phase per quarter {np.round(phs, 0)} deg")
# is the X line present on Y/Z and vice versa (cross-axis leakage)?
for i, a in enumerate("XYZ"):
    for b, f0 in lines.items():
        tt = t; A = np.column_stack([np.cos(2*np.pi*f0*tt), np.sin(2*np.pi*f0*tt), np.ones_like(tt)])
        c, *_ = np.linalg.lstsq(A, x[:, i], rcond=None)
        print(f"   channel {a}, tone of {b} ({f0} Hz): amplitude {np.hypot(c[0], c[1]):.4f}")

# post-motion rest in the reference (about 1.4 s after the arm stops)
post = tq >= AG.end + AG.shift_at(AG.end) + 0.3
xp = q[post]; tp_ = tq[post]
for i, a in enumerate("XYZ"):
    f0 = lines[a]; A = np.column_stack([np.cos(2*np.pi*f0*tp_), np.sin(2*np.pi*f0*tp_), np.ones_like(tp_)])
    c, *_ = np.linalg.lstsq(A, xp[:, i], rcond=None)
    print(f"post-motion rest ({post.sum()/FS:.2f} s) {a}: amplitude at {f0} Hz {np.hypot(c[0], c[1]):.4f} m/s2")

# ---------------------------------------------------------------- notch sensitivity on the held-out agreement
def notch(a, fs, freqs, half=0.5):
    a = np.asarray(a, float); out = np.empty_like(a); N = a.shape[0]; ff = np.fft.rfftfreq(N, 1 / fs)
    for k in range(a.shape[1]):
        F = np.fft.rfft(a[:, k]); 
        for f0 in freqs: F[np.abs(ff - f0) <= half] = 0
        out[:, k] = np.fft.irfft(F, N)
    return out
freqs = [26.95, 46.73, 23.14, 49.95]
res = {}
for label, use in (("0.4-50 Hz", False), ("0.4-50 Hz, four notches", True)):
    Pf = bandpass(AG.S["phone"], AG.fsp, 0.4, 50); Qf = bandpass(Q, FS, 0.4, 50)
    if use:
        Pf = notch(Pf, AG.fsp, freqs); Qf = notch(Qf, FS, freqs)
    idx = nearest_join(tq, AG.tp + AG.shift_at(AG.tp)); Qp = Qf[idx]
    Pfit = bandpass(AG.S["phone"], AG.fsp, 0.4, 20); Qfit = bandpass(Q, FS, 0.4, 20)[idx]
    ph, rf = [], []
    for train, test in (("outbound", "return"), ("return", "outbound")):
        cal = fit_kabsch(Qfit[AG.legs[train]], Pfit[AG.legs[train]])
        ph.append(cal.apply(Pf[AG.legs[test]])); rf.append(Qp[AG.legs[test]])
    ph = np.vstack(ph); rf = np.vstack(rf)
    ms = [agreement_metrics(rf[:, i], ph[:, i]) for i in range(3)]
    res[label] = {a: {"r": round(m["pearson_r"], 4), "rmse": round(m["rmse_m_s2"], 4),
                      "loa": [round(m["bland_altman_lower_95_m_s2"], 4), round(m["bland_altman_upper_95_m_s2"], 4)]}
                  for a, m in zip("XYZ", ms)}
    print(label, res[label])
json.dump({"lines_hz": lines, "mains_hz": 49.95, "notch_half_width_hz": 0.5, "agreement": res},
          open("out/notch_check.json", "w"), indent=1)
