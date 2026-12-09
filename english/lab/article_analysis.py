"""Analysis for the article: band correction of the phone, calibrated on the five remountings (28 Nov 2026).

  article_analysis.py extract   [repeat until it says "complete"]  -> data/article_cache.pkl
  article_analysis.py analyse                                       -> data/article_analysis_<time>/

Everything is in the PHONE frame (x, y, z of the phone), so the coefficients can be used on another robot.
The reference is rotated into the phone frame with the rotation of its own mounting (Kabsch, 0.4-20 Hz, from the
T2 runs of that mounting; a pure rotation, no gain).

Reference chain corrections (both reported, flags in the output):
  * sensitivity: catman used the nominal 980.7 m/s^2/V (10 mV/g) on every channel; the individual values from
    the calibration sheets go in reference_sensitivities.json (factor = nominal / individual, per reference axis);
  * analog high-pass of the IEPE chain (first order, fc fitted from the T8 phase): optional inverse filter.

Calibration (coefficients): bands >= 5 Hz from the remounting runs (T2 x 15, T3Y x 8), median over runs and
mountings where the reference RMS is at least 3 x its rest floor; bands < 5 Hz from the T8 sine runs (1, 2, 3 Hz).
Validation: (a) leave one mounting out on the remounting runs; (b) the 27 Nov series (other day, other mounting,
T3 along X at 0.025-0.20 m/s, never used for calibration); (c) T8 amplitude and phase.
"""
from __future__ import annotations

import glob
import json
import math
import pickle
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import validation_analysis as A  # noqa: E402

EDGES = [0.4, 2.5, 5.0, 7.5, 10.0, 14.0, 20.0, 28.0, 40.0, 50.0]
BANDS = list(zip(EDGES[:-1], EDGES[1:]))
BROAD = (0.4, 20.0)
TARGET, SNR_MIN = 0.07, 3.0
CACHE = A.DATA / "article_cache.pkl"
SENS_FILE = HERE / "reference_sensitivities.json"
FC_DEFAULT = 0.34


# ---------------------------------------------------------------- helpers

def hp_inverse(a, fs, fc):
    """Undo a first-order analog high-pass (H = jf / (jf + fc)) on a uniform record; below 0.1 Hz untouched."""
    Y = np.fft.rfft(a - a.mean(axis=0), axis=0)
    f = np.fft.rfftfreq(len(a), 1 / fs)
    g = np.ones(len(f), complex)
    m = f >= 0.1
    g[m] = (1j * f[m] + fc) / (1j * f[m])
    return np.fft.irfft(Y * g[:, None], n=len(a), axis=0) + a.mean(axis=0)


def with_ref(run, comp, fc):
    """Copy of the run with the reference on its uniform grid, optionally high-pass compensated."""
    q = run["quantumx"]
    fs = q["info"]["rate_hz"]
    tu, au = A.uniform(q["t"], q["a"], fs)
    if comp:
        au = hp_inverse(au, fs, fc)
    r2 = dict(run)
    r2["quantumx"] = {"t": tu, "a": au, "info": q["info"]}
    return r2


def cov(p, q):
    p = np.asarray(p, float); q = np.asarray(q, float)
    return {"pp": p.T @ p, "qq": q.T @ q, "pq": p.T @ q, "n": len(p)}


def rest_cov(run, band):
    out = {}
    for src in ("phone", "quantumx"):
        tu, au = A.uniform(run[src]["t"], run[src]["a"], run[src]["info"]["rate_hz"])
        m = (tu > tu[0] + 3) & (tu < tu[0] + 15)
        x = A.filt(au, run[src]["info"]["rate_hz"], band)[m]
        out[src] = (x.T @ x, len(x))
    return out


def run_list():
    prog = json.loads(Path(sorted(glob.glob(str(A.DATA / "remountings_2*.json")))[-1]).read_text(encoding="utf-8"))
    out = []
    for rid, rec in prog["runs"].items():
        if rec.get("status") == "ok":
            kind = "T2" if "_T2_" in rid else ("T3Y-v025" if "0.025" in rid else "T3Y-v050")
            out.append({"id": rid, "group": f"M{rec['mount']}", "kind": kind, "folder": rec["folder"], "set": "remount"})
    for tag in ("T2S", "T3S-v025", "T3S-v050", "T3S-v100", "T3S-v200", "T3S-opriri"):  # "opriri" (stops) kept: it is part of the recorded run-folder names
        for n, f in A.runs_of(tag):
            out.append({"id": f"{tag}_r{n}", "group": "S", "kind": tag, "folder": f.name, "set": "series"})
    for ax in "xyz":
        for n, f in A.runs_of(f"T8S-{ax}"):
            out.append({"id": f"T8S-{ax}_r{n}", "group": "S", "kind": f"T8S-{ax}", "folder": f.name, "set": "sine"})
    return out


def sine_fits(run, comp, fc):
    r2 = with_ref(run, comp, fc)
    sub = sorted(run["folder"].glob("sinus_*"))[-1]
    sm = json.loads((sub / "meta.json").read_text(encoding="utf-8"))
    first = open(sub / "commands.csv").readlines()[1].split(",")
    origin = (int(first[0]) - float(first[1]) * 1e9 - run["t0_ns"]) / 1e9
    rows = []
    for s in sm["segments"]:
        w = [{"label": "", "t0": origin + s["t0"] + s["ramp_s"], "t1": origin + s["t0"] + s["ramp_s"] + s["hold_s"]}]
        pr = A.paired(r2, BROAD, w)
        tt = pr["t"]; wv = 2 * math.pi * s["f_hz"]
        X = np.column_stack([np.sin(wv * tt), np.cos(wv * tt), np.ones_like(tt)])
        cp = np.linalg.lstsq(X, pr["phone"], rcond=None)[0][:2]      # rows sin, cos; cols axes
        cq = np.linalg.lstsq(X, pr["ref"], rcond=None)[0][:2]
        rows.append({"f": s["f_hz"], "phone": cp, "ref": cq})
    return rows


# ---------------------------------------------------------------- step 1

def extract():
    t0 = time.time()
    cache = pickle.loads(CACHE.read_bytes()) if CACHE.exists() else {}
    todo = [r for r in run_list() if r["folder"] not in cache]
    for r in todo:
        if time.time() - t0 > 135:
            print(f"pause: {len(todo) - todo.index(r)} runs left; run extract again", flush=True)
            return
        run = A.prepare(A.RUNS / r["folder"])
        rec = {"meta": r, "fs": run["phone"]["info"]["rate_hz"]}
        if r["set"] == "sine":
            rec["sine"] = {c: sine_fits(run, c, FC_DEFAULT) for c in (False, True)}
        else:
            w = A.motion_windows(run)
            rec["cov"], rec["rest"] = {}, {}
            for c in (False, True):
                r2 = with_ref(run, c, FC_DEFAULT)
                rec["cov"][c] = {}
                for b in [BROAD] + BANDS:
                    pr = A.paired(r2, b, w)
                    rec["cov"][c][b] = cov(pr["phone"], pr["ref"])
                    if b == BROAD:
                        rec.setdefault("broad_arrays", {})[c] = (pr["phone"].astype(np.float32), pr["ref"].astype(np.float32))
                rec["rest"][c] = {b: rest_cov(r2, b) for b in BANDS}
        cache[r["folder"]] = rec
        CACHE.write_bytes(pickle.dumps(cache))
        print("  ", r["id"], f"{time.time() - t0:.0f} s", flush=True)
    print(f"complete: {len(cache)} runs in cache", flush=True)


# ---------------------------------------------------------------- step 2

def sens_factors():
    """Per reference axis (X, Y, Z): nominal / individual sensitivity; 1 until the sheets are entered."""
    if SENS_FILE.exists():
        d = json.loads(SENS_FILE.read_text(encoding="utf-8"))
        ind = d.get("individual_mV_per_ms2")
        if ind and all(v for v in ind):
            nom = d.get("nominal_mV_per_ms2", 1000.0 / 980.665)
            return np.array([nom / v for v in ind]), True
    return np.ones(3), False


def analyse(comp=True):
    cache = pickle.loads(CACHE.read_bytes())
    S, sens_ok = sens_factors()
    D = np.diag(S)
    recs = list(cache.values())
    lines = [r for r in recs if r["meta"]["set"] != "sine"]
    groups = sorted({r["meta"]["group"] for r in lines})
    # rotations (phone -> reference) per mounting from its T2 runs; the sensitivity scales the reference first
    R = {}
    for g in groups:
        t2 = [r for r in lines if r["meta"]["group"] == g and r["meta"]["kind"] in ("T2", "T2S")]
        P = np.vstack([r["broad_arrays"][comp][0] for r in t2]).astype(float)
        Q = np.vstack([r["broad_arrays"][comp][1] for r in t2]).astype(float) @ D
        R[g] = A.kabsch(P, Q)

    def stats(r, b):
        c = r["cov"][comp][b]; Rg = R[r["meta"]["group"]]
        n = c["n"]
        Cqq = Rg.T @ D @ c["qq"] @ D @ Rg          # reference in the phone frame: q' = q D R
        Cpq = c["pq"] @ D @ Rg
        rp = np.sqrt(np.diag(c["pp"]) / n); rq = np.sqrt(np.diag(Cqq) / n)
        corr = np.diag(Cpq) / np.sqrt(np.diag(c["pp"]) * np.diag(Cqq))
        F, nf = r["rest"][comp][b]["quantumx"]
        fl = np.sqrt(np.diag(Rg.T @ D @ F @ D @ Rg) / nf)
        return rp, rq, corr, fl

    # bands >= 5 Hz: ratio ref/phone per run, per axis, where SNR >= 3
    def gains_from(runs):
        G = np.full((len(BANDS), 3), np.nan); N = np.zeros((len(BANDS), 3), int)
        for i, b in enumerate(BANDS):
            if b[0] < 5.0:
                continue
            for k in range(3):
                vals = []
                for r in runs:
                    rp, rq, corr, fl = stats(r, b)
                    if rq[k] >= SNR_MIN * fl[k]:
                        vals.append(rq[k] / rp[k])
                if vals:
                    G[i, k] = float(np.median(vals)); N[i, k] = len(vals)
        return G, N

    # bands < 5 Hz from T8 (amplitude along the commanded direction, in the phone frame of the series mounting)
    sine = [r for r in recs if r["meta"]["set"] == "sine"]
    Rs = R["S"]
    t8 = {"rows": []}
    low = {0: [[], [], []], 1: [[], [], []]}
    for r in sine:
        for row in r["sine"][comp]:
            ph = row["phone"]; rf = row["ref"] @ D @ Rs              # 2 x 3, both in the phone frame
            a_ph = np.hypot(ph[0], ph[1]); a_rf = np.hypot(rf[0], rf[1])
            k = int(np.argmax(a_rf))
            zr = complex(rf[0, k], rf[1, k]); zp = complex(ph[0, k], ph[1, k])   # sin + j cos
            phase = math.degrees(np.angle(zp / zr))
            t8["rows"].append({"run": r["meta"]["id"], "f": row["f"], "axis": "xyz"[k], "amp_ref": float(a_rf[k]),
                               "ratio_raw": float(a_ph[k] / a_rf[k]), "phase_phone_minus_ref_deg": phase})
            bi = 0 if row["f"] < 2.5 else 1
            low[bi][k].append(float(a_rf[k] / a_ph[k]))

    def full_gains(runs):
        G, N = gains_from(runs)
        for bi in (0, 1):
            for k in range(3):
                if low[bi][k]:
                    G[bi, k] = float(np.median(low[bi][k])); N[bi, k] = len(low[bi][k])
        return G, N

    remount = [r for r in lines if r["meta"]["set"] == "remount"]
    G_all, N_all = full_gains(remount)
    mounts = sorted({r["meta"]["group"] for r in remount})
    G_m = {g: gains_from([r for r in remount if r["meta"]["group"] == g])[0] for g in mounts}

    def evaluate(runs, Gfun):
        rows = []
        for r in runs:
            G = Gfun(r)
            for i, b in enumerate(BANDS):
                rp, rq, corr, fl = stats(r, b)
                for k in range(3):
                    if rq[k] >= SNR_MIN * fl[k] and not np.isnan(G[i, k]):
                        rows.append({"run": r["meta"]["id"], "kind": r["meta"]["kind"], "group": r["meta"]["group"],
                                     "band": f"{b[0]}-{b[1]}", "axis": "xyz"[k], "ratio": float(G[i, k] * rp[k] / rq[k]),
                                     "corr": float(corr[k]), "snr": float(rq[k] / fl[k])})
        return rows

    lomo_G = {g: full_gains([x for x in remount if x["meta"]["group"] != g])[0] for g in mounts}
    lomo = evaluate(remount, lambda r: lomo_G[r["meta"]["group"]])
    series = evaluate([r for r in lines if r["meta"]["set"] == "series"], lambda r: G_all)
    # one gain per axis (0.4-20 Hz) for comparison, leave one mounting out
    def single_gain(runs):
        vals = [[], [], []]
        for r in runs:
            rp, rq, _, fl = stats(r, BROAD) if False else (None, None, None, None)
            c = r["cov"][comp][BROAD]; Rg = R[r["meta"]["group"]]
            Cqq = Rg.T @ D @ c["qq"] @ D @ Rg
            for k in range(3):
                vals[k].append(math.sqrt(Cqq[k, k] / c["pp"][k, k]))
        return np.array([np.median(v) for v in vals])
    lomo_single = []
    for r in remount:
        g1 = single_gain([x for x in remount if x["meta"]["group"] != r["meta"]["group"] and x["meta"]["kind"] == "T2"])
        for i, b in enumerate(BANDS):
            rp, rq, corr, fl = stats(r, b)
            for k in range(3):
                if rq[k] >= SNR_MIN * fl[k]:
                    lomo_single.append({"kind": r["meta"]["kind"], "band": f"{b[0]}-{b[1]}", "axis": "xyz"[k],
                                        "ratio": float(g1[k] * rp[k] / rq[k])})

    def share(rows, **flt):
        sel = [x for x in rows if all(x[k] == v for k, v in flt.items())]
        return [sum(abs(x["ratio"] - 1) <= TARGET for x in sel), len(sel)]

    def table(rows):
        out = {}
        for b in BANDS:
            bn = f"{b[0]}-{b[1]}"
            out[bn] = {}
            for ax in "xyz":
                sel = [x["ratio"] for x in rows if x["band"] == bn and x["axis"] == ax]
                if sel:
                    out[bn][ax] = {"n": len(sel), "in7": sum(abs(v - 1) <= TARGET for v in sel),
                                   "median": float(np.median(sel)), "min": float(min(sel)), "max": float(max(sel))}
        return out

    kinds_series = sorted({x["kind"] for x in series})
    res = {
        "flags": {"hp_compensated_reference": comp, "fc_hz": FC_DEFAULT, "individual_sensitivities_applied": sens_ok,
                  "sensitivity_factors_XYZ_ref": S.tolist()},
        "rotation_deg_vs_M1": {g: float(np.degrees(np.arccos(np.clip((np.trace(R[g] @ R["M1"].T) - 1) / 2, -1, 1))))
                               for g in R},
        "gains_phone_frame": {"bands": [list(b) for b in BANDS], "G": G_all.tolist(), "n": N_all.tolist(),
                              "per_mount": {g: G_m[g].tolist() for g in mounts},
                              "sd_across_mounts": np.nanstd(np.array([G_m[g] for g in mounts]), axis=0, ddof=1).tolist()},
        "lomo_gains": {g: v.tolist() for g, v in lomo_G.items()},
        "rotations": {g: v.tolist() for g, v in R.items()},
        "lomo": {"all": share(lomo), "T2": share(lomo, kind="T2"), "T3Y-v025": share(lomo, kind="T3Y-v025"),
                 "T3Y-v050": share(lomo, kind="T3Y-v050"), "table": table(lomo)},
        "lomo_single_gain": {"all": share(lomo_single), "T2": share(lomo_single, kind="T2"),
                             "T3Y-v025": share(lomo_single, kind="T3Y-v025"), "T3Y-v050": share(lomo_single, kind="T3Y-v050")},
        "series": {"all": share(series), **{k: share(series, kind=k) for k in kinds_series}, "table": table(series),
                   "table_by_kind": {k: table([x for x in series if x["kind"] == k]) for k in kinds_series}},
        "t8": t8,
    }
    # high-pass corner from the T8 phase (phone minus reference = -atan(fc/f) for the reference lead)
    if not comp:
        ph = [(x["f"], x["phase_phone_minus_ref_deg"]) for x in t8["rows"]]
        fcs = [f * math.tan(math.radians(-p)) for f, p in ph if p < 0]
        res["t8"]["fc_from_phase_hz"] = {"median": float(np.median(fcs)), "values": fcs} if fcs else None
    return res, lomo, series


def main_analyse():
    out = A.DATA / f"article_analysis_{time.strftime('%Y%m%d_%H%M%S')}"
    out.mkdir()
    summary = {}
    for comp in (False, True):
        res, lomo, series = analyse(comp)
        tag = "ref_hp_compensated" if comp else "ref_raw"
        (out / f"results_{tag}.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
        (out / f"rows_{tag}.json").write_text(json.dumps({"lomo": lomo, "series": series}), encoding="utf-8")
        summary[tag] = res
        print(f"\n===== {tag} =====")
        print("rotation relative to M1 (degrees):", {k: round(v, 2) for k, v in res["rotation_deg_vs_M1"].items()})
        G = np.array(res["gains_phone_frame"]["G"]); sd = np.array(res["gains_phone_frame"]["sd_across_mounts"])
        print("gains (phone frame x y z) +- SD between mountings:")
        for i, b in enumerate(BANDS):
            print(f"  {b[0]:>4}-{b[1]:<4}: " + "  ".join(f"{G[i, k]:.3f}+-{sd[i, k]:.3f}" for k in range(3)))
        print("LOMO in 7%:", {k: v for k, v in res["lomo"].items() if k != "table"},
              "| single gain:", res["lomo_single_gain"])
        print("series 27 Nov within 7%:", {k: v for k, v in res["series"].items() if not k.startswith("table")})
        if res["t8"].get("fc_from_phase_hz"):
            print("fc from the T8 phase:", round(res["t8"]["fc_from_phase_hz"]["median"], 3))
    print("\nresults:", out.name)


if __name__ == "__main__":
    {"extract": extract, "analyse": main_analyse}[sys.argv[1]]()
