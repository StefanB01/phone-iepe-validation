"""Analysis of the final validation: phone corrected BY THE APP (source phone_corr) against the reference.

  final_test_analysis.py [progress.json] [--simulated]

--simulated: no phone_corr in the files (test on older runs); the correction is applied offline with the same taps.
Reference: high-pass compensated (fc 0.34 Hz), rotated into the phone frame with the rotation of this mounting
(Kabsch from its T2 runs, raw phone, 0.4-20 Hz). Checks per run and axis: amplitude ratio, CCC, NRMSE on
0.4-20 Hz and 0.4-50 Hz; per band the ratio where the reference RMS >= 3 x its rest floor; T8: amplitude ratio and
phase at 1, 2, 3 Hz; app against offline filter (same taps) as an implementation check.
"""
from __future__ import annotations

import glob
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import validation_analysis as A  # noqa: E402
import article_analysis as M  # noqa: E402
import phone_corrector as C  # noqa: E402
from fir_validation import metrics  # noqa: E402

MOTION = {"T2": "y", "T3": "y", "T3Y": "x", "T3Z": "z", "T8-x": "y", "T8-y": "x", "T8-z": "z", "T0": None}


def kind_of(name):
    tag = name.split("_r")[0]                          # T2V, T3V-v025, T3YV-v050, T8V-x, T2, T3Y-v025 ...
    base = tag.replace("V", "").replace("S", "")
    if base.startswith("T8"):
        return "T8-" + base[-1], tag
    return base.split("-")[0], tag


def corrected_series(run, folder, simulated, taps):
    ph = run["phone"]
    t_ph = ph.get("t_aligned", ph["t"])
    if simulated:
        tu, au = A.uniform(t_ph, ph["a"], ph["info"]["rate_hz"])
        return tu, C.apply(au, taps)
    cap = folder / "capture.sqlite3"
    raw = A.load_source(cap, "phone")
    cor = A.load_source(cap, "phone_corr")
    if cor is None:
        raise RuntimeError(f"{folder.name}: the phone_corr data are missing")
    t_c = np.interp(cor[1].astype(float), raw[1].astype(float), t_ph)
    return t_c, cor[2]


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    simulated = "--simulated" in sys.argv
    prog_file = Path(args[0]) if args else Path(sorted(glob.glob(str(A.DATA / "final_test_2*.json")))[-1])
    prog = json.loads(prog_file.read_text(encoding="utf-8"))
    folders = [A.RUNS / r["folder"] for r in prog["runs"].values() if r.get("status") == "ok" and r.get("folder")]
    if "--only" in " ".join(sys.argv):
        pass
    import os
    taps, coef = C.load(HERE / os.environ.get("LAB_CORRECTION", "phone_correction.json"))   # same file as on the phone
    D = np.diag(M.sens_factors()[0])                  # individual sensitivities of the reference (per axis)
    runs = {}
    for f in folders:
        k, tag = kind_of(f.name)
        if k == "T0":
            continue                                  # rest only, no motion: nothing to align or compare
        run = A.prepare(f)
        runs[f.name] = (run, k, tag)
    # rotation of this mounting: raw phone against the compensated reference, T2 runs
    from remountings import ref_rest_noise
    badx = {name for name, (run, k, tag) in runs.items()
            if max((ref_rest_noise(run["folder"]) or [0])[0], (ref_rest_noise(run["folder"], "end") or [0])[0]) > 0.03}
    if badx:
        print("faulty X channel (excluded from the rotation; X ignored in the comparison):", sorted(badx))
    P, Q = [], []
    for name, (run, k, tag) in runs.items():
        if k == "T2" and name not in badx:
            pr = A.paired(M.with_ref(run, True, M.FC_DEFAULT), (0.4, 20.0), A.motion_windows(run))
            P.append(pr["phone"]); Q.append(pr["ref"] @ D)
    R = A.kabsch(np.vstack(P), np.vstack(Q))
    out = {"progress": prog_file.name, "simulated": simulated, "coefficients": coef.get("version"),
           "sensitivity_factors_XYZ_ref": np.diag(D).tolist(),
           "rotation": R.tolist(), "runs": {}}
    for name, (run, k, tag) in runs.items():
        folder = run["folder"]
        r2 = M.with_ref(run, True, M.FC_DEFAULT)
        tc, ac = corrected_series(run, folder, simulated, taps)
        fs = run["phone"]["info"]["rate_hz"]
        tu, au = A.uniform(tc, ac, fs)
        r3 = dict(r2); r3["phone"] = {"t": tu, "t_aligned": tu, "a": au, "info": run["phone"]["info"]}
        rec = {"kind": k, "tag": tag, "motion_axis": MOTION.get(k), "x_faulty": name in badx}
        Dr = D.copy()
        if name in badx:
            Dr[0, 0] = 0.0                     # faulty X channel: its share in the rotated reference is dropped
        if k.startswith("T8"):
            sub = sorted(folder.glob("sinus_*"))[-1]
            sm = json.loads((sub / "meta.json").read_text(encoding="utf-8"))
            first = open(sub / "commands.csv").readlines()[1].split(",")
            origin = (int(first[0]) - float(first[1]) * 1e9 - run["t0_ns"]) / 1e9
            rows = []
            for s in sm["segments"]:
                w = [{"label": "", "t0": origin + s["t0"] + s["ramp_s"], "t1": origin + s["t0"] + s["ramp_s"] + s["hold_s"]}]
                pr = A.paired(r3, (0.4, 20.0), w)
                tt = pr["t"]; wv = 2 * math.pi * s["f_hz"]
                X = np.column_stack([np.sin(wv * tt), np.cos(wv * tt), np.ones_like(tt)])
                cp = np.linalg.lstsq(X, pr["phone"], rcond=None)[0][:2]
                cq = np.linalg.lstsq(X, pr["ref"] @ Dr @ R, rcond=None)[0][:2]
                ax = "xyz".index(MOTION[k])
                zp, zq = complex(cp[0, ax], cp[1, ax]), complex(cq[0, ax], cq[1, ax])
                rows.append({"f": s["f_hz"], "ratio": abs(zp) / abs(zq), "phase_deg": math.degrees(np.angle(zp / zq)),
                             "amp_ref": abs(zq)})
            rec["sine"] = rows
        else:
            w = A.motion_windows(run)
            for band in ((0.4, 20.0), (0.4, 50.0)):
                pr = A.paired(r3, band, w)
                rec[f"{band[0]}-{band[1]}"] = metrics(pr["phone"], pr["ref"] @ Dr @ R)
                pr0 = A.paired(r2, band, w)                        # same run, raw phone (no correction)
                rec[f"raw_{band[0]}-{band[1]}"] = metrics(pr0["phone"], pr0["ref"] @ Dr @ R)
                # Bland-Altman per axis (phone - reference, m/s^2), corrected and raw; decimated pairs, motion axis
                rf = pr["ref"] @ Dr @ R; d = pr["phone"] - rf; d0 = pr0["phone"] - pr0["ref"] @ Dr @ R
                rec[f"ba_{band[0]}-{band[1]}"] = {"bias": d.mean(0).tolist(), "sd": d.std(0, ddof=1).tolist(),
                                                  "bias_raw": d0.mean(0).tolist(), "sd_raw": d0.std(0, ddof=1).tolist(),
                                                  "n": int(len(d))}
                if MOTION.get(k):
                    ax = "xyz".index(MOTION[k])
                    rec[f"pairs_{band[0]}-{band[1]}"] = {"ref": np.round(rf[::10, ax], 5).tolist(),
                                                         "phone": np.round(pr["phone"][::10, ax], 5).tolist()}
            bands = {}
            for b in M.BANDS:
                pr = A.paired(r3, b, w)
                rf = pr["ref"] @ Dr @ R
                cv = M.rest_cov(r2, b)["quantumx"]
                fl = np.sqrt(np.diag(R.T @ Dr @ cv[0] @ Dr @ R) / cv[1])
                rp = np.sqrt(np.mean(pr["phone"] ** 2, 0)); rq = np.sqrt(np.mean(rf ** 2, 0))
                pr0 = A.paired(r2, b, w)
                rp0 = np.sqrt(np.mean(pr0["phone"] ** 2, 0)); rq0 = np.sqrt(np.mean((pr0["ref"] @ Dr @ R) ** 2, 0))
                bands[f"{b[0]}-{b[1]}"] = {"ratio": (rp / rq).tolist(), "ratio_raw": (rp0 / rq0).tolist(),
                                           "ref_rms": rq.tolist(), "floor": fl.tolist(),
                                           "evaluable": (rq >= 3 * fl).tolist()}
            rec["bands"] = bands
        if not simulated and "--no-app-check" not in sys.argv:
            # implementation check, sample by sample (as on the phone): app output against the offline filter
            # applied to the raw samples in their order; the corrected sample carries the raw centre timestamp
            cap = folder / "capture.sqlite3"
            raw = A.load_source(cap, "phone"); cor = A.load_source(cap, "phone_corr")
            src = raw[1]; nr = len(src); off = C.apply(raw[2], taps); tcs = cor[1]
            k = np.clip(np.searchsorted(src, tcs), 1, nr - 1)
            k = np.where(np.abs(src[k - 1] - tcs) < np.abs(src[k] - tcs), k - 1, k)
            m = (np.abs(src[k] - tcs) < 1000) & (k > taps.shape[1]) & (k < nr - taps.shape[1])
            rec["app_vs_offline_max"] = np.abs(cor[2][m] - off[k[m]]).max(0).tolist()
            rec["app_vs_offline_n"] = int(m.sum())
        out["runs"][name] = rec
        print("  ", name, "ok", flush=True)
    # summary
    lines = []
    for k in sorted({v["kind"] for v in out["runs"].values()}):
        sel = [v for v in out["runs"].values() if v["kind"] == k]
        if k.startswith("T8"):
            for f in (1.0, 2.0, 3.0):
                rr = [x for v in sel for x in v["sine"] if x["f"] == f]
                if rr:
                    lines.append(f"{k} {f:.0f} Hz: ratio {np.mean([x['ratio'] for x in rr]):.3f}, phase "
                                 f"{np.mean([x['phase_deg'] for x in rr]):+.1f} deg (n={len(rr)})")
            continue
        ax = "xyz".index(sel[0]["motion_axis"])
        for band in ("0.4-20.0", "0.4-50.0"):
            ra = np.array([v[band][ax]["ratio"] for v in sel]); cc = np.array([v[band][ax]["ccc"] for v in sel])
            lines.append(f"{k} {band} axis {'xyz'[ax]}: within 7% {int(np.sum(abs(ra - 1) <= 0.07))}/{len(ra)}, ratio "
                         f"{np.median(ra):.3f} [{ra.min():.3f}, {ra.max():.3f}], CCC {np.median(cc):.3f} (min {cc.min():.3f})")
        ev = [(v["bands"][b]["ratio"][ax]) for v in sel for b in v["bands"] if v["bands"][b]["evaluable"][ax]
              and float(b.split("-")[1]) <= 20]
        lines.append(f"{k} bands 0.4-20 Hz, axis {'xyz'[ax]}: within 7% {sum(abs(x - 1) <= 0.07 for x in ev)}/{len(ev)}")
    if not simulated:
        d = np.array([v["app_vs_offline_max"] for v in out["runs"].values() if "app_vs_offline_max" in v])
        if len(d):
            lines.append(f"app against the offline filter, sample by sample: largest difference {d.max():.6f} m/s^2")
    out["summary"] = lines
    path = A.DATA / f"final_test_analysis_{time.strftime('%Y%m%d_%H%M%S')}{'_simulated' if simulated else ''}.json"
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print("\n".join(lines))
    print(path.name)


if __name__ == "__main__":
    main()
