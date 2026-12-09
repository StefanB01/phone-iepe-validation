"""Pairing check: reference linearly interpolated at the phone times against the nearest reference sample."""
import json, sys
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import validation_analysis as A, article_analysis as M, phone_corrector as C
from final_test_analysis import kind_of, MOTION, corrected_series
from fir_validation import metrics
D = np.diag(M.sens_factors()[0]); taps, _ = C.load(); res = []
for anf in sys.argv[1:]:
    an = json.loads((A.DATA / anf).read_text()); R = np.array(an["rotation"]); prog = json.loads((A.DATA / an["progress"]).read_text())
    for rid, rec in prog["runs"].items():
        if rec.get("status") != "ok": continue
        k, tag = kind_of(rec["folder"])
        if k not in ("T2", "T3", "T3Y"): continue
        f = A.RUNS / rec["folder"]; run = A.prepare(f); r2 = M.with_ref(run, True, M.FC_DEFAULT)
        tc, ac = corrected_series(run, f, False, taps); tu, au = A.uniform(tc, ac, run["phone"]["info"]["rate_hz"])
        ph, qx = {"t": tu, "t_aligned": tu, "a": au, "info": run["phone"]["info"]}, r2["quantumx"]
        w = A.motion_windows(run); ax = "xyz".index(MOTION[k])
        for band in ((0.4, 20.0), (0.4, 50.0)):
            fs_p, fs_q = ph["info"]["rate_hz"], qx["info"]["rate_hz"]
            tpu, apu = A.uniform(ph["t"], ph["a"], fs_p); tqu, aqu = A.uniform(qx["t"], qx["a"], fs_q)
            fp, fq = A.filt(apu, fs_p, band), A.filt(aqu, fs_q, band)
            sel = np.zeros(len(tpu), bool)
            for ww in w: sel |= (tpu >= ww["t0"]) & (tpu <= ww["t1"]) & (tpu > tqu[0]) & (tpu < tqu[-1])
            tp = tpu[sel]; i = np.clip(np.searchsorted(tqu, tp), 1, len(tqu) - 1)
            i = np.where(np.abs(tqu[i - 1] - tp) < np.abs(tqu[i] - tp), i - 1, i)
            ref_i = np.column_stack([np.interp(tp, tqu, fq[:, c]) for c in range(3)]) @ D @ R
            ref_n = fq[i] @ D @ R
            mi, mn = metrics(fp[sel], ref_i)[ax], metrics(fp[sel], ref_n)[ax]
            res.append({"run": rec["folder"], "band": band, "ratio_i": mi["ratio"], "ratio_n": mn["ratio"], "ccc_i": mi["ccc"], "ccc_n": mn["ccc"],
                        "dt_max_ms": float(np.abs(tqu[i] - tp).max() * 1e3)})
(A.DATA / "pairing_check.json").write_text(json.dumps(res, indent=1))
for b in ((0.4, 20.0), (0.4, 50.0)):
    s = [r for r in res if tuple(r["band"]) == b]
    dr = [r["ratio_n"] - r["ratio_i"] for r in s]; dc = [r["ccc_n"] - r["ccc_i"] for r in s]
    print(b, len(s), f"dratio {min(dr):+.4f}..{max(dr):+.4f}  dccc {min(dc):+.4f}..{max(dc):+.4f}  dtmax {max(r['dt_max_ms'] for r in s):.2f} ms")
