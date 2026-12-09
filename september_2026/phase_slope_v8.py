"""Alignment check 2 for the v8 manuscript: residual delay from the phase slope.

Implements the estimator as the article writes it (Section 3.4):
    phi(f_k) = arg G_rp(f_k),  G_rp = Welch cross-spectrum, conj(R) * P
    phi(f_k) ~ phi0 - 2 pi f_k tau                (weighted least squares, 5-40 Hz)
    w_k = gamma2(f_k) / (1 - gamma2(f_k))         (inverse variance of the phase estimate)
    tau = -(1 / (2 pi)) * sum w (f - fw)(phi - phiw) / sum w (f - fw)^2
Positive tau: the phone signal lags the reference signal.
Signals: the same held-out motion segment as Figure 3 (restnoise.py): the reference
high-passed at 0.4 Hz and paired at the mapped times, the phone rotated with the
rotation fitted on the other traversal. Welch: 512 samples, Hann, 50% overlap.
"""
import json
import numpy as np
from scipy.signal import csd, welch

import agree as AG
from pipeline import FS, bandpass, nearest_join

NPER, LO, HI = 512, 5.0, 40.0
S = AG.S; tp = AG.tp; tq = AG.tq; Q = AG.Q
cf20, _ = AG.crossfit(0.4, 20)
R_out, b_out = cf20["outbound"]["R"], cf20["outbound"]["b"]
R_ret, b_ret = cf20["return"]["R"], cf20["return"]["b"]
mm = (tp >= AG.onset) & (tp <= AG.end)
idx = nearest_join(tq, tp + AG.shift_at(tp))
ref = bandpass(Q, FS, 0.4, FS / 2)[idx][mm]
ph = np.where((tp < AG.turn)[:, None], S["phone"] @ R_out.T + b_out, S["phone"] @ R_ret.T + b_ret)[mm]

f, Grr = welch(ref, fs=FS, nperseg=NPER, noverlap=NPER // 2, axis=0)
_, Gpp = welch(ph, fs=FS, nperseg=NPER, noverlap=NPER // 2, axis=0)
_, Grp = csd(ref, ph, fs=FS, nperseg=NPER, noverlap=NPER // 2, axis=0)
g2 = np.abs(Grp) ** 2 / (Grr * Gpp)
m = (f >= LO) & (f <= HI)

out = {"band_hz": [LO, HI], "bins": int(m.sum()), "nperseg": NPER}
taus, phi0s, ses = [], [], []
for i, ax in enumerate("XYZ"):
    x = f[m]; phi = np.angle(Grp[m, i]); g = np.clip(g2[m, i], 0, 1 - 1e-9)
    w = g / (1 - g)
    xw = (w * x).sum() / w.sum(); pw = (w * phi).sum() / w.sum()
    slope = (w * (x - xw) * (phi - pw)).sum() / (w * (x - xw) ** 2).sum()
    tau = -slope / (2 * np.pi)
    phi0 = pw - slope * xw
    # standard error from the weighted residuals (scale estimated from the data)
    res = phi - (phi0 + slope * x)
    s2 = (w * res ** 2).sum() / (m.sum() - 2)
    se = np.sqrt(s2 / (w * (x - xw) ** 2).sum()) / (2 * np.pi)
    taus.append(tau * 1e3); phi0s.append(np.degrees(phi0)); ses.append(se * 1e3)
    print(f"{ax}: tau = {tau*1e3:+.3f} ms (s.e. {se*1e3:.3f} ms), phi0 = {np.degrees(phi0):+.2f} deg, "
          f"mean coherence {g.mean():.3f}")
out["tau_ms"] = [round(v, 4) for v in taus]
out["se_ms"] = [round(v, 4) for v in ses]
out["phi0_deg"] = [round(v, 3) for v in phi0s]
json.dump(out, open("out/phase_slope_v8.json", "w"), indent=1)
print(json.dumps(out))
