"""Predicted phone - reference difference from rotation of the end effector (alpha x r + omega x (omega x r)),
with r from the T4 fit and r_z = +-38 mm (CAD), for the final-test runs; relative to the reference RMS."""
import csv, json, sys, itertools
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import validation_analysis as A, article_analysis as M
from final_test_analysis import kind_of, MOTION
D = np.diag(M.sens_factors()[0])
t4 = json.loads((A.DATA / "t4_lever_arm.json").read_text())
rxy = np.array([[r["r_x_mm"], r["r_y_mm"]] for r in t4]).mean(0) / 1e3
res = []
for anf in sys.argv[1:]:
    an = json.loads((A.DATA / anf).read_text()); R = np.array(an["rotation"]); prog = json.loads((A.DATA / an["progress"]).read_text())
    for rid, rec in prog["runs"].items():
        if rec.get("status") != "ok": continue
        k, tag = kind_of(rec["folder"])
        if k not in ("T2", "T3", "T3Y"): continue
        f = A.RUNS / rec["folder"]; run = A.prepare(f); r2 = M.with_ref(run, True, M.FC_DEFAULT); w = A.motion_windows(run)
        rows = list(csv.DictReader(open(f / "feedback_brat.csv")))
        tf = np.array([(int(r["t_ns"]) - run["t0_ns"]) / 1e9 for r in rows]); wb = np.radians([[float(r[c]) for c in ("wx", "wy", "wz")] for r in rows])
        keep = np.concatenate(([True], np.diff(tf) > 0)); tf, wb = tf[keep], wb[keep]
        fs = 300.0; tg = np.arange(tf[0], tf[-1], 1 / fs); wg = np.column_stack([np.interp(tg, tf, wb[:, i]) for i in range(3)])
        kk = int(0.1 * fs) | 1; ws = np.column_stack([np.convolve(wg[:, i], np.ones(kk) / kk, mode="same") for i in range(3)])
        al = np.gradient(ws, 1 / fs, axis=0)
        best = None
        for sx, sy, sz, rz in itertools.product((1, -1), (1, -1), (1, -1), (0.038, -0.038)):
            Mb = np.array([[0, sx, 0], [sy, 0, 0], [0, 0, -sz]], float)      # phone = Mb @ base (x ~ Yb, y ~ Xb, z ~ -Zb)
            wp, ap = ws @ Mb.T, al @ Mb.T; r = np.array([rxy[0], rxy[1], rz])
            d = np.cross(ap, r) + np.cross(wp, np.cross(wp, r))
            df = A.filt(d, fs, (0.4, 20.0))
            sel = np.zeros(len(tg), bool)
            for ww in w: sel |= (tg >= ww["t0"]) & (tg <= ww["t1"])
            val = np.sqrt(np.mean(df[sel] ** 2, 0))
            if best is None or val.max() > best.max(): best = val
        pr = A.paired(r2, (0.4, 20.0), w); rf = pr["ref"] @ D @ R; rr = np.sqrt(np.mean(rf ** 2, 0))
        ax = "xyz".index(MOTION[k])
        res.append({"run": rec["folder"], "kind": k, "motion_axis": MOTION[k], "pred_rms": best.tolist(), "ref_rms": rr.tolist(),
                    "rel_motion": float(best[ax] / rr[ax]), "rel_z": float(best[2] / rr[2]),
                    "omega_rms_dps": float(np.degrees(np.sqrt(np.mean(np.sum(ws ** 2, 1)))))})
        print(rec["folder"], k, f"rel_motion {100*res[-1]['rel_motion']:.2f}% rel_z {100*res[-1]['rel_z']:.2f}% omega {res[-1]['omega_rms_dps']:.2f} dps", flush=True)
(A.DATA / "t4_rotation_effect.json").write_text(json.dumps({"r_xy_m": rxy.tolist(), "runs": res}, indent=1))
