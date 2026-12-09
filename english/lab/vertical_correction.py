"""Vertical correction (protocol v1.4): new gains for the phone z axis from the vertical-line runs (T3Z), with x
and y unchanged.

  vertical_correction.py [remountings_vertical_<date>.json] [--write]

Input: the progress file of VERTICAL_CALIBRATION.cmd (mountings Z1 ... Z5, each with T2 x 1 and T3Z at 0.025, 0.05
and 0.10 m/s). For every mounting, the rotation phone -> reference is fitted (Kabsch, 0.4-20 Hz) on its T2 and T3Z
runs together, so that it is defined on all three axes. For every T3Z run and band from 5 Hz up, the z gain is
RMS(rotated reference z) / RMS(phone z), kept where the reference RMS is at least 3 times its rest floor; the new
gain is the median over all mountings. Bands below 5 Hz keep the gains from the vertical sine runs (T8, z).
Check before use: leave one mounting out (gains from the other four, applied offline to the T3Z runs of the
fifth), 7 % rule on 0.4-20 Hz and 0.4-50 Hz.
Without --write nothing is written except the report. With --write: phone_correction_vertical.json (copy of
phone_correction.json with only the z gains and z taps replaced; the x and y taps are checked to be identical).
The original phone_correction.json is never changed.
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
import validation_analysis as A        # noqa: E402
import article_analysis as M         # noqa: E402
import phone_corrector as C        # noqa: E402
from fir_validation import metrics    # noqa: E402

D = np.diag(M.sens_factors()[0])    # individual sensitivities of the reference
AX = 2                              # phone z
MIN_RUNS = 5                        # fewer evaluable runs in a band: the old gain is kept


def load_runs(prog_file):
    prog = json.loads(Path(prog_file).read_text(encoding="utf-8"))
    by_mount = {}
    for rid, rec in prog["runs"].items():
        if rec.get("status") != "ok" or not rec.get("folder"):
            continue
        kind = "T3Z" if "_T3Z_" in rid else ("T2" if "_T2_" in rid else None)
        if kind:
            by_mount.setdefault(str(rec.get("mount", rid.split("_")[0])), []).append((rid, kind, A.RUNS / rec["folder"]))
    return by_mount


def prepare_mount(items):
    runs = []
    for rid, kind, folder in items:
        run = A.prepare(folder)
        runs.append((rid, kind, run, M.with_ref(run, True, M.FC_DEFAULT)))
    P, Q = [], []
    for rid, kind, run, r2 in runs:
        pr = A.paired(r2, (0.4, 20.0), A.motion_windows(run))
        P.append(pr["phone"]); Q.append(pr["ref"] @ D)
    R = A.kabsch(np.vstack(P), np.vstack(Q))
    return runs, R


def band_gains(run, r2, R):
    w = A.motion_windows(run); out = {}
    for b in M.BANDS:
        pr = A.paired(r2, b, w)
        rf = pr["ref"] @ D @ R
        cv = M.rest_cov(r2, b)["quantumx"]
        fl = np.sqrt(np.diag(R.T @ D @ cv[0] @ D @ R) / cv[1])
        rp = float(np.sqrt(np.mean(pr["phone"][:, AX] ** 2))); rq = float(np.sqrt(np.mean(rf[:, AX] ** 2)))
        out[f"{b[0]}-{b[1]}"] = {"gain": rq / rp, "evaluable": bool(rq >= 3 * fl[AX]), "ref_rms": rq, "floor": float(fl[AX])}
    return out


def new_gains(G_old, records):
    G = np.array(G_old, float).copy(); info = []
    for i, b in enumerate(M.BANDS):
        key = f"{b[0]}-{b[1]}"
        vals = [r["bands"][key]["gain"] for r in records if r["bands"][key]["evaluable"]]
        per_mount = {}
        for r in records:
            if r["bands"][key]["evaluable"]:
                per_mount.setdefault(r["mount"], []).append(r["bands"][key]["gain"])
        sd = float(np.std([np.median(v) for v in per_mount.values()], ddof=1)) if len(per_mount) > 1 else float("nan")
        use = b[0] >= 5.0 and len(vals) >= MIN_RUNS
        if use:
            G[i, AX] = float(np.median(vals))
        info.append({"band": key, "n": len(vals), "median": float(np.median(vals)) if vals else None,
                     "sd_mounts": sd, "old": float(G_old[i][AX]), "new": float(G[i, AX]), "replaced": use})
    return G, info


def corrected_ratio(run, r2, R, taps):
    tu, au = A.uniform(run["phone"].get("t_aligned", run["phone"]["t"]), run["phone"]["a"], run["phone"]["info"]["rate_hz"])
    r3 = dict(r2); r3["phone"] = {"t": tu, "t_aligned": tu, "a": C.apply(au, taps), "info": run["phone"]["info"]}
    w = A.motion_windows(run); res = {}
    for band in ((0.4, 20.0), (0.4, 50.0)):
        pr = A.paired(r3, band, w)
        res[f"{band[0]}-{band[1]}"] = metrics(pr["phone"], pr["ref"] @ D @ R)[AX]
    return res


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    prog_file = Path(args[0]) if args else Path(sorted(glob.glob(str(A.DATA / "remountings_vertical_*.json")))[-1])
    taps_old, doc = C.load(C.OUT)
    G_old = np.array(doc["gains"], float)
    mounts = load_runs(prog_file)
    print(f"Progress: {prog_file.name}; mountings: {', '.join(f'{m} ({len(v)} runs)' for m, v in sorted(mounts.items()))}")
    prepared, records = {}, []
    for m, items in sorted(mounts.items()):
        runs, R = prepare_mount(items)
        prepared[m] = (runs, R)
        for rid, kind, run, r2 in runs:
            if kind == "T3Z":
                records.append({"mount": m, "run": rid, "bands": band_gains(run, r2, R)})
        print(f"  mounting {m}: rotation fitted on {len(runs)} runs, {sum(k == 'T3Z' for _, k, _, _ in runs)} T3Z")
    G, info = new_gains(G_old, records)
    print("\nz gains (reference / phone):  band  n  median  SD between mountings  old -> new")
    for x in info:
        med = f"{x['median']:.3f}" if x["median"] is not None else "  -  "
        print(f"  {x['band']:>9} {x['n']:>3}  {med}  {x['sd_mounts']:.3f}  {x['old']:.3f} -> {x['new']:.3f}"
              + ("" if x["replaced"] else "  (kept)"))
    # leave one mounting out
    lomo = []
    for m, (runs, R) in sorted(prepared.items()):
        Gm, _ = new_gains(G_old, [r for r in records if r["mount"] != m])
        taps_m = taps_old.copy(); taps_m[AX] = C.design(C.fill_gains(Gm))[AX]
        for rid, kind, run, r2 in runs:
            if kind == "T3Z":
                res = corrected_ratio(run, r2, R, taps_m)
                lomo.append({"mount": m, "run": rid, **{k: {"ratio": v["ratio"], "ccc": v["ccc"]} for k, v in res.items()}})
    print("\nCheck (one mounting left out), axis z, corrected phone / reference:")
    for band in ("0.4-20.0", "0.4-50.0"):
        r = np.array([x[band]["ratio"] for x in lomo])
        if len(r):
            print(f"  {band} Hz: within 7 % {int(np.sum(abs(r - 1) <= 0.07))}/{len(r)}, ratio {np.median(r):.3f} [{r.min():.3f}, {r.max():.3f}]")
    stamp = time.strftime("%Y%m%d_%H%M%S")
    report = {"progress": prog_file.name, "gains_z": info, "lomo": lomo, "G_new": G.tolist()}
    (A.DATA / f"vertical_correction_{stamp}.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(f"\nReport: data/vertical_correction_{stamp}.json")
    if "--write" in sys.argv:
        taps_new = taps_old.copy(); taps_new[AX] = C.design(C.fill_gains(G))[AX]
        assert np.array_equal(taps_new[0], taps_old[0]) and np.array_equal(taps_new[1], taps_old[1])
        new = dict(doc)
        new.update({"version": time.strftime("%Y-%m-%d %H:%M") + " (z from the vertical T3Z lines, protocol v1.4)",
                    "source_z": prog_file.name, "gains": G.tolist(), "taps": taps_new.tolist(),
                    "validated": doc.get("validated", "") + "; z: new gains from T3Z, to be tested on mounting V3"})
        out = HERE / "phone_correction_vertical.json"
        if out.exists():
            out.rename(HERE / f"phone_correction_vertical_{stamp}_old.json")
        out.write_text(json.dumps(new), encoding="utf-8")
        print(f"Written {out.name}: x and y identical to phone_correction.json, new z.")
    else:
        print("Coefficients not written (add --write after you check the table above).")


if __name__ == "__main__":
    main()
