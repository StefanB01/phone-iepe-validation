"""T4 (joint 7 +-30 deg, rotation about the vertical tool axis): difference phone - reference in the horizontal plane
explained by the rigid-body terms alpha x r + omega x (omega x r); least-squares fit of the in-plane offset r_xy."""
import csv, glob, json, math, sys
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import validation_analysis as A, article_analysis as M
D = np.diag(M.sens_factors()[0]); BAND = (0.4, 10.0)
def rotation_from(folder):
    run = A.prepare(folder); r2 = M.with_ref(run, True, M.FC_DEFAULT)
    pr = A.paired(r2, (0.4, 20.0), A.motion_windows(run)); return A.kabsch(pr["phone"], pr["ref"] @ D)
def feedback(folder, t0):
    rows = list(csv.DictReader(open(Path(folder) / "feedback_brat.csv")))
    t = np.array([(int(r["t_ns"]) - t0) / 1e9 for r in rows]); w = np.array([[float(r[k]) for k in ("wx", "wy", "wz")] for r in rows])
    keep = np.concatenate(([True], np.diff(t) > 0)); return t[keep], np.radians(w[keep])
Rs = rotation_from(sorted(glob.glob(str(A.RUNS / "T2S_r1_*")))[-1])
out = []
for f in sorted(glob.glob(str(A.RUNS / "T4S_r*"))):
    run = A.prepare(f); r2 = M.with_ref(run, True, M.FC_DEFAULT); ev = run["meta"]["events"]
    st = [e for e in ev if "articulatia" in e["label"] or "joint" in e["label"]]  # recorded labels: "articulatia 7 ..." (joint 7)
    w = [{"label": "", "t0": (st[0]["t0_ns"] - run["t0_ns"]) / 1e9 - 0.5, "t1": (st[-1]["t1_ns"] - run["t0_ns"]) / 1e9 + 1.0}]
    pr = A.paired(r2, BAND, w); t = pr["t"]; ph = pr["phone"]; rf = pr["ref"] @ D @ Rs; d = ph - rf
    tf, wf = feedback(f, run["t0_ns"])
    # angular velocity about the vertical, phone z points down: omega_z(phone) = -wz(base)
    fs = pr["fs"]; tg = np.arange(tf[0], tf[-1], 1 / fs); wz = -np.interp(tg, tf, wf[:, 2])
    # smooth (0.1 s moving average) then differentiate
    k = int(0.1 * fs) | 1; wzs = np.convolve(wz, np.ones(k) / k, mode="same"); al = np.gradient(wzs, 1 / fs)
    # regressors for r_x, r_y: d_x = -al*r_y - w^2*r_x ; d_y = al*r_x - w^2*r_y, filtered with the same band
    zero = np.zeros_like(tg)
    def F(x): return A.filt(np.column_stack([x, zero, zero]), fs, BAND)[:, 0]
    reg_x_rx, reg_x_ry = F(-wzs ** 2), F(-al); reg_y_rx, reg_y_ry = F(al), F(-wzs ** 2)
    I = lambda y: np.interp(t, tg, y)
    X = np.vstack([np.column_stack([I(reg_x_rx), I(reg_x_ry)]), np.column_stack([I(reg_y_rx), I(reg_y_ry)])])
    y = np.concatenate([d[:, 0], d[:, 1]])
    r, *_ = np.linalg.lstsq(X, y, rcond=None); pred = X @ r
    n = len(t); ex = 1 - np.sum((y - pred) ** 2) / np.sum((y - y.mean()) ** 2)
    rec = {"run": Path(f).name, "r_x_mm": r[0] * 1e3, "r_y_mm": r[1] * 1e3, "r_xy_mm": float(np.hypot(*r) * 1e3),
           "alpha_peak": float(np.abs(al).max()), "omega_peak_dps": float(np.degrees(np.abs(wz).max())),
           "d_rms_xy": float(np.sqrt(np.mean(d[:, :2] ** 2))), "pred_rms": float(np.sqrt(np.mean(pred ** 2))),
           "ref_rms_xy": float(np.sqrt(np.mean(rf[:, :2] ** 2))), "explained": float(ex)}
    out.append(rec); print({k: (round(v, 4) if isinstance(v, float) else v) for k, v in rec.items()}, flush=True)
(A.DATA / "t4_lever_arm.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
