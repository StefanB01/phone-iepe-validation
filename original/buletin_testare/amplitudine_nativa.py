"""Amplitude ratio from each record on its own samples (no interpolation between the two clocks):
phone samples filtered as a uniform series at their mean rate; reference samples at 300 Hz. Rotation applied
to the reference as in the analysis; motion windows selected by time."""
import json, sys
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import analiza_validare as A, analiza_principala as M, corector_telefon as C
from validare_finala_analiza import kind_of, MOTION, corrected_series
D = np.diag(M.sens_factors()[0]); taps, _ = C.load(); res = []
for anf in sys.argv[1:]:
    an = json.loads((A.DATA / anf).read_text()); R = np.array(an["rotation"]); prog = json.loads((A.DATA / an["progress"]).read_text())
    for rid, rec in prog["runs"].items():
        if rec.get("status") != "ok": continue
        k, tag = kind_of(rec["folder"])
        if k not in ("T2", "T3", "T3Y"): continue
        f = A.DATA / rec["folder"]; run = A.prepare(f); r2 = M.with_ref(run, True, M.FC_DEFAULT)
        tc, ac = corrected_series(run, f, False, taps); fsp = (len(tc) - 1) / (tc[-1] - tc[0])
        qt, qa = r2["quantumx"]["t"], r2["quantumx"]["a"]; fsq = (len(qt) - 1) / (qt[-1] - qt[0])
        w = A.motion_windows(run); ax = "xyz".index(MOTION[k]); row = {"run": rec["folder"]}
        for band in ((0.4, 20.0), (0.4, 50.0)):
            fp = A.filt(ac, fsp, band); fq = A.filt(qa, fsq, band) @ D @ R
            sp = np.zeros(len(tc), bool); sq = np.zeros(len(qt), bool)
            for ww in w:
                lo, hi = max(ww["t0"], qt[0], tc[0]), min(ww["t1"], qt[-1], tc[-1])
                sp |= (tc >= lo) & (tc <= hi); sq |= (qt >= lo) & (qt <= hi)
            row[str(band[1])] = float(np.sqrt(np.mean(fp[sp, ax] ** 2)) / np.sqrt(np.mean(fq[sq, ax] ** 2)))
        rep = an["runs"].get(rec["folder"]) or {}
        row["rep20"] = rep.get("0.4-20.0", [{}] * 3)[ax].get("ratio"); row["rep50"] = rep.get("0.4-50.0", [{}] * 3)[ax].get("ratio")
        res.append(row); print(rec["folder"], f"native20 {row['20.0']:.4f} rep {row['rep20']:.4f} | native50 {row['50.0']:.4f} rep {row['rep50']:.4f}", flush=True)
(A.DATA / ("amplitudine_nativa_" + Path(sys.argv[1]).stem + ".json")).write_text(json.dumps(res, indent=1))
