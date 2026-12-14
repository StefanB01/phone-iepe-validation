"""Broadband check with the same FIR filter the phone app will use (0.4-20 Hz and 0.4-50 Hz, phone frame).

  validare_fir.py run      (repeat until "complet")  -> date/validare_fir_cache.json
  validare_fir.py report                              -> summary printed and date/validare_fir_<time>.json

Remounting runs: taps built from the gains of the OTHER mountings (leave one mounting out).
27 Nov series: the final taps (corectie_telefon.json). Reference: high-pass compensated, rotated into the phone
frame with the rotation of its mounting (from analiza_principala results).
"""
from __future__ import annotations

import glob
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import analiza_validare as A  # noqa: E402
import analiza_principala as M  # noqa: E402
import corector_telefon as C  # noqa: E402

CACHE = A.DATA / "validare_fir_cache.json"
MOTION = {"T2": "y", "T2S": "y", "T3Y-v025": "x", "T3Y-v050": "x"}


def ccc(x, y):
    mx, my = x.mean(), y.mean()
    return float(2 * np.mean((x - mx) * (y - my)) / (x.var() + y.var() + (mx - my) ** 2))


def metrics(ph, rf):
    out = []
    for k in range(3):
        d = ph[:, k] - rf[:, k]; r = np.sqrt(np.mean(rf[:, k] ** 2))
        out.append({"ratio": float(np.sqrt(np.mean(ph[:, k] ** 2)) / r), "ccc": ccc(rf[:, k], ph[:, k]),
                    "nrmse": float(np.sqrt(np.mean(d ** 2)) / r), "ref_rms": float(r)})
    return out


def run():
    res_file = sorted(glob.glob(str(A.DATA / "analiza_principala_*" / "results_ref_hp_compensat.json")))[-1]
    res = json.loads(Path(res_file).read_text(encoding="utf-8"))
    final_taps, _ = C.load()
    lomo_taps = {g: C.design(C.fill_gains(G)) for g, G in res["lomo_gains"].items()}
    rot = {g: np.array(v) for g, v in res["rotations"].items()}
    D = np.diag(M.sens_factors()[0])                  # individual sensitivities of the reference (per axis)
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    t0 = time.time()
    todo = [r for r in M.run_list() if r["set"] != "sine" and r["folder"] not in cache]
    for r in todo:
        if time.time() - t0 > 135:
            print(f"pauza: mai sunt {len(todo) - todo.index(r)}; ruleaza din nou", flush=True)
            return
        run_ = A.prepare(A.DATA / r["folder"])
        w = A.motion_windows(run_)
        r2 = M.with_ref(run_, True, M.FC_DEFAULT)
        ph = run_["phone"]
        tu, au = A.uniform(ph.get("t_aligned", ph["t"]), ph["a"], ph["info"]["rate_hz"])
        taps = lomo_taps[r["group"]] if r["set"] == "remount" else final_taps
        rec = {"meta": r}
        for label, a in (("raw", au), ("fir", C.apply(au, taps))):
            r3 = dict(r2); r3["phone"] = {"t": tu, "t_aligned": tu, "a": a, "info": ph["info"]}
            for band in ((0.4, 20.0), (0.4, 50.0)):
                pr = A.paired(r3, band, w)
                rf = pr["ref"] @ D @ rot[r["group"]]      # reference (scaled) in the phone frame
                rec[f"{label}_{band[0]}-{band[1]}"] = metrics(pr["phone"], rf)
        cache[r["folder"]] = rec
        CACHE.write_text(json.dumps(cache), encoding="utf-8")
        print("  ", r["id"], f"{time.time() - t0:.0f} s", flush=True)
    print(f"complet: {len(cache)}", flush=True)


def report():
    cache = json.loads(CACHE.read_text(encoding="utf-8"))
    rows = list(cache.values())
    out = {}
    for setname in ("remount", "series"):
        for band in ("0.4-20.0", "0.4-50.0"):
            for label in ("raw", "fir"):
                sel = [r for r in rows if r["meta"]["set"] == setname]
                kinds = sorted({r["meta"]["kind"] for r in sel})
                for kind in kinds + ["toate"]:
                    s = [r for r in sel if kind == "toate" or r["meta"]["kind"] == kind]
                    vals = []
                    for r in s:
                        k = "xyz".index(MOTION.get(r["meta"]["kind"], "y"))
                        vals.append(r[f"{label}_{band}"][k])
                    ratio = np.array([v["ratio"] for v in vals]); c = np.array([v["ccc"] for v in vals])
                    nr = np.array([v["nrmse"] for v in vals])
                    key = f"{setname}|{band}|{label}|{kind}"
                    out[key] = {"n": len(vals), "in7": int(np.sum(np.abs(ratio - 1) <= 0.07)),
                                "ratio_median": float(np.median(ratio)), "ratio_min": float(ratio.min()),
                                "ratio_max": float(ratio.max()), "ccc_median": float(np.median(c)),
                                "ccc_min": float(c.min()), "nrmse_median": float(np.median(nr))}
    path = A.DATA / f"validare_fir_{time.strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    for k, v in out.items():
        if "|toate" in k or "|0.4-20.0|fir|" in k:
            print(f"{k:42s} n={v['n']:3d} in7={v['in7']:3d} raport {v['ratio_median']:.3f} [{v['ratio_min']:.3f}, {v['ratio_max']:.3f}]"
                  f"  CCC {v['ccc_median']:.3f} (min {v['ccc_min']:.3f})  NRMSE {v['nrmse_median']:.3f}")
    print(path.name)


if __name__ == "__main__":
    {"run": run, "report": report}[sys.argv[1]]()
