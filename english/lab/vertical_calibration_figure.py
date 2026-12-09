"""Figure for the vertical calibration (protocol v1.4): how the z data look before and after the new gains.

  vertical_calibration_figure.py   (repeat until it says the figure is written; each call does a few mountings)

Uses the newest remountings_vertical_*.json and vertical_correction_*.json. Writes data/vertical_calibration_figure.png.
Nothing is sent to the phone and no correction file is changed.
"""
from __future__ import annotations
import glob, json, sys, time
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import validation_analysis as A                       # noqa: E402
import phone_corrector as C                       # noqa: E402
import vertical_correction as V                     # noqa: E402
from fir_validation import metrics                   # noqa: E402

CACHE = A.DATA / "vertical_calibration_figure_cache.json"
DEMO = "Z3_T3Z_v0.10"


def corrected(run, r2, taps):
    tu, au = A.uniform(run["phone"].get("t_aligned", run["phone"]["t"]), run["phone"]["a"], run["phone"]["info"]["rate_hz"])
    r3 = dict(r2); r3["phone"] = {"t": tu, "t_aligned": tu, "a": C.apply(au, taps), "info": run["phone"]["info"]}
    return r3


def compute():
    prog = sorted(glob.glob(str(A.DATA / "remountings_vertical_*.json")))[-1]
    rep = json.loads(Path(sorted(glob.glob(str(A.DATA / "vertical_correction_*.json")))[-1]).read_text(encoding="utf-8"))
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {"runs": {}}
    taps_old, _ = C.load(C.OUT)
    taps_new, _ = C.load(HERE / "phone_correction_vertical.json")
    t0 = time.time()
    for m, items in sorted(V.load_runs(Path(prog)).items()):
        if all(rid in cache["runs"] for rid, k, _ in items if k == "T3Z"):
            continue
        if time.time() - t0 > 90:
            break
        runs, R = V.prepare_mount(items)
        for rid, kind, run, r2 in runs:
            if kind != "T3Z":
                continue
            w = A.motion_windows(run); res = {}
            for name, rr in (("raw", r2), ("old", corrected(run, r2, taps_old)), ("new", corrected(run, r2, taps_new))):
                res[name] = {}
                for band in ((0.4, 20.0), (0.4, 50.0)):
                    pr = A.paired(rr, band, w)
                    res[name][f"{band[0]}-{band[1]}"] = metrics(pr["phone"], pr["ref"] @ V.D @ R)[V.AX]["ratio"]
                if rid == DEMO:
                    pr = A.paired(rr, (0.4, 50.0), w)
                    cache[f"demo_{name}"] = {"t": pr["t"].tolist(), "phone": pr["phone"][:, V.AX].tolist(),
                                             "ref": (pr["ref"] @ V.D @ R)[:, V.AX].tolist()}
            lomo = next((x for x in rep["lomo"] if x["run"] == rid), None)
            res["lomo"] = {k: lomo[k]["ratio"] for k in ("0.4-20.0", "0.4-50.0")} if lomo else None
            cache["runs"][rid] = res
        CACHE.write_text(json.dumps(cache), encoding="utf-8")
        print(f"mounting {m} done")
    n_all = sum(1 for items in V.load_runs(Path(prog)).values() for _, k, _ in items if k == "T3Z")
    return cache, rep, len(cache["runs"]) >= n_all


def plot(cache, rep):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(13, 9.5), dpi=130)
    gs = fig.add_gridspec(2, 2, height_ratios=[1, 1], hspace=0.38, wspace=0.22)
    # A: time series of one run
    ax = fig.add_subplot(gs[0, :])
    d0, d1 = cache["demo_raw"], cache["demo_new"]
    t = np.array(d0["t"]); t = t - t[0]
    seg = np.where(np.diff(t) > 0.5)[0]
    end = seg[0] + 1 if len(seg) else len(t)
    s = slice(0, end)
    ax.plot(t[s], np.array(d0["ref"])[s], color="0.15", lw=1.4, label="PCB reference (z rotated into the phone frame)")
    ax.plot(t[s], np.array(d0["phone"])[s], color="#d9822b", lw=1.0, alpha=0.85, label="raw phone")
    ax.plot(t[s], np.array(d1["phone"])[s], color="#2b6cb0", lw=1.0, alpha=0.9, label="corrected phone (new z gains)")
    ax.set_title(f"A. {DEMO}: vertical line at 0.10 m/s, mounting Z3, 0.4-50 Hz (first motion window)", loc="left", fontsize=11)
    ax.set_xlabel("time (s)"); ax.set_ylabel("z acceleration (m/s$^2$)"); ax.grid(alpha=0.3); ax.legend(fontsize=9, loc="upper right")
    # B: gains per band
    ax = fig.add_subplot(gs[1, 0])
    g = rep["gains_z"]; x = np.arange(len(g))
    ax.plot(x, [b["old"] for b in g], "s--", color="#d9822b", label="old gain (V1/V2)")
    ax.plot(x, [b["new"] for b in g], "o-", color="#2b6cb0", label="gain used now")
    for i, b in enumerate(g):
        if b["median"] is not None:
            ax.errorbar(i + 0.12, b["median"], yerr=b["sd_mounts"] if b["sd_mounts"] == b["sd_mounts"] else 0,
                        fmt="^", color="0.3", ms=5, capsize=3, label="T3Z median +- SD between mountings" if i == 2 else None)
        if not b["replaced"]:
            ax.annotate("kept", (i, b["new"]), textcoords="offset points", xytext=(0, -14), ha="center", fontsize=7, color="0.4")
    ax.set_xticks(x); ax.set_xticklabels([b["band"] for b in g], rotation=40, fontsize=8)
    ax.set_xlabel("band (Hz)"); ax.set_ylabel("z gain = reference / phone"); ax.grid(alpha=0.3)
    ax.set_title("B. z gains per band", loc="left", fontsize=11); ax.legend(fontsize=8)
    # C: ratio per run
    ax = fig.add_subplot(gs[1, 1])
    rids = sorted(cache["runs"])
    xs = np.arange(len(rids))
    for name, col, mk, lab in (("raw", "#d9822b", "s", "raw"), ("old", "0.55", "D", "V1/V2 correction"),
                               ("lomo", "#2b6cb0", "o", "new correction, mounting left out")):
        y = [(cache["runs"][r][name] or {}).get("0.4-50.0", np.nan) for r in rids]
        ax.plot(xs, y, mk, color=col, ms=6, label=lab)
    ax.axhspan(0.93, 1.07, color="#2f855a", alpha=0.12, label="+-7 %")
    ax.axhline(1, color="0.3", lw=0.8)
    ax.set_xticks(xs); ax.set_xticklabels([r.replace("_T3Z_v", " ") for r in rids], rotation=60, fontsize=7)
    ax.set_ylabel("phone RMS / reference RMS, z, 0.4-50 Hz"); ax.grid(alpha=0.3)
    ax.set_title(f"C. Each T3Z run ({len(rids)})", loc="left", fontsize=11); ax.legend(fontsize=8, loc="center right", bbox_to_anchor=(1.0, 0.44))
    out = A.DATA / "vertical_calibration_figure.png"
    fig.savefig(out, bbox_inches="tight"); print(f"Figure: {out}")


if __name__ == "__main__":
    cache, rep, done = compute()
    if done:
        plot(cache, rep)
    else:
        print("Run me once more (not all mountings are done).")
