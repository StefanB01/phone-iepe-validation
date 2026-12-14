"""Quality of the T8 sine excitation (reference, phone frame): transverse motion and harmonic distortion per segment."""
import json, math, sys
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import analiza_validare as A, analiza_principala as M
from validare_finala_analiza import kind_of, MOTION, corrected_series
import corector_telefon as C
an = json.loads((A.DATA / sys.argv[1]).read_text(encoding="utf-8"))
prog = json.loads((A.DATA / an["progress"]).read_text(encoding="utf-8"))
R = np.array(an["rotation"]); D = np.diag(M.sens_factors()[0]); taps, coef = C.load()
rows = []
for rid, rec in prog["runs"].items():
    if rec.get("status") != "ok" or not rid.startswith("T8"): continue
    f = A.DATA / rec["folder"]; run = A.prepare(f); k, tag = kind_of(f.name); ax = "xyz".index(MOTION[k])
    r2 = M.with_ref(run, True, M.FC_DEFAULT)
    tc, ac = corrected_series(run, f, False, taps); tu, au = A.uniform(tc, ac, run["phone"]["info"]["rate_hz"])
    r3 = dict(r2); r3["phone"] = {"t": tu, "t_aligned": tu, "a": au, "info": run["phone"]["info"]}
    sub = sorted(f.glob("sinus_*"))[-1]; sm = json.loads((sub / "meta.json").read_text(encoding="utf-8"))
    first = open(sub / "commands.csv").readlines()[1].split(",")
    origin = (int(first[0]) - float(first[1]) * 1e9 - run["t0_ns"]) / 1e9
    for s in sm["segments"]:
        w = [{"label": "", "t0": origin + s["t0"] + s["ramp_s"], "t1": origin + s["t0"] + s["ramp_s"] + s["hold_s"]}]
        pr = A.paired(r3, (0.4, 20.0), w); t = pr["t"]; q = pr["ref"] @ D @ R; p = pr["phone"]
        def amps(x, fr):
            cols = [np.ones_like(t)]
            for h in range(1, 6):
                cols += [np.sin(2 * math.pi * h * fr * t), np.cos(2 * math.pi * h * fr * t)]
            c = np.linalg.lstsq(np.column_stack(cols), x, rcond=None)[0]
            return [float(np.hypot(c[2 * h - 1], c[2 * h])) for h in range(1, 6)], x - np.column_stack(cols) @ c
        fr = s["f_hz"]; A1 = {}
        main, res_main = amps(q[:, ax], fr)
        cross = [amps(q[:, j], fr)[0][0] for j in range(3) if j != ax]
        cross_rms = float(np.sqrt(sum(np.mean((q[:, j] - q[:, j].mean()) ** 2) for j in range(3) if j != ax)))
        pm, _ = amps(p[:, ax], fr)
        rows.append({"run": rid, "f": fr, "axis": "xyz"[ax], "amp": main[0], "thd": math.sqrt(sum(a * a for a in main[1:])) / main[0],
                     "h2": main[1] / main[0], "h3": main[2] / main[0], "transverse_f": math.hypot(*cross) / main[0],
                     "transverse_rms": cross_rms / (main[0] / math.sqrt(2)), "resid_rms": float(np.sqrt(np.mean(res_main ** 2))) / (main[0] / math.sqrt(2)),
                     "phone_thd": math.sqrt(sum(a * a for a in pm[1:])) / pm[0]})
out = A.DATA / "sinus_calitate_V2.json"; out.write_text(json.dumps(rows, indent=1), encoding="utf-8")
for r in rows:
    print(f"{r['run']:10s} {r['f']:.0f} Hz {r['axis']} amp {r['amp']:.3f} THD {100*r['thd']:5.1f}% h2 {100*r['h2']:4.1f} h3 {100*r['h3']:4.1f} transv@f {100*r['transverse_f']:5.1f}% transvRMS {100*r['transverse_rms']:5.1f}% resid {100*r['resid_rms']:5.1f}% phoneTHD {100*r['phone_thd']:5.1f}%")
