"""Figure for the vertical calibration (protocol v1.4): how the z data look before and after the new gains.

  figura_calibrare_verticala.py   (repeat until it says the figure is written; each call does a few mountings)

Uses the newest remontari_verticala_*.json and corectie_verticala_*.json. Writes date/figura_calibrare_verticala.png.
Nothing is sent to the phone and no correction file is changed.
"""
from __future__ import annotations
import glob, json, sys, time
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import analiza_validare as A                       # noqa: E402
import corector_telefon as C                       # noqa: E402
import corectie_verticala as V                     # noqa: E402
from validare_fir import metrics                   # noqa: E402

CACHE = A.DATA / "figura_calibrare_verticala_cache.json"
DEMO = "Z3_T3Z_v0.10"


def corrected(run, r2, taps):
    tu, au = A.uniform(run["phone"].get("t_aligned", run["phone"]["t"]), run["phone"]["a"], run["phone"]["info"]["rate_hz"])
    r3 = dict(r2); r3["phone"] = {"t": tu, "t_aligned": tu, "a": C.apply(au, taps), "info": run["phone"]["info"]}
    return r3


def compute():
    prog = sorted(glob.glob(str(A.DATA / "remontari_verticala_*.json")))[-1]
    rep = json.loads(Path(sorted(glob.glob(str(A.DATA / "corectie_verticala_*.json")))[-1]).read_text(encoding="utf-8"))
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {"runs": {}}
    taps_old, _ = C.load(C.OUT)
    taps_new, _ = C.load(HERE / "corectie_telefon_verticala.json")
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
            for name, rr in (("brut", r2), ("vechi", corrected(run, r2, taps_old)), ("nou", corrected(run, r2, taps_new))):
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
        print(f"montajul {m} gata")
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
    d0, d1 = cache["demo_brut"], cache["demo_nou"]
    t = np.array(d0["t"]); t = t - t[0]
    seg = np.where(np.diff(t) > 0.5)[0]
    end = seg[0] + 1 if len(seg) else len(t)
    s = slice(0, end)
    ax.plot(t[s], np.array(d0["ref"])[s], color="0.15", lw=1.4, label="referinta PCB (z rotit in cadrul telefonului)")
    ax.plot(t[s], np.array(d0["phone"])[s], color="#d9822b", lw=1.0, alpha=0.85, label="telefon brut")
    ax.plot(t[s], np.array(d1["phone"])[s], color="#2b6cb0", lw=1.0, alpha=0.9, label="telefon corectat (castiguri z noi)")
    ax.set_title(f"A. {DEMO}: linia verticala la 0,10 m/s, montajul Z3, 0,4-50 Hz (prima fereastra de miscare)", loc="left", fontsize=11)
    ax.set_xlabel("timp (s)"); ax.set_ylabel("acceleratie z (m/s$^2$)"); ax.grid(alpha=0.3); ax.legend(fontsize=9, loc="upper right")
    # B: gains per band
    ax = fig.add_subplot(gs[1, 0])
    g = rep["gains_z"]; x = np.arange(len(g))
    ax.plot(x, [b["old"] for b in g], "s--", color="#d9822b", label="castig vechi (V1/V2)")
    ax.plot(x, [b["new"] for b in g], "o-", color="#2b6cb0", label="castig folosit acum")
    for i, b in enumerate(g):
        if b["median"] is not None:
            ax.errorbar(i + 0.12, b["median"], yerr=b["sd_mounts"] if b["sd_mounts"] == b["sd_mounts"] else 0,
                        fmt="^", color="0.3", ms=5, capsize=3, label="mediana T3Z +- SD intre montaje" if i == 2 else None)
        if not b["replaced"]:
            ax.annotate("pastrat", (i, b["new"]), textcoords="offset points", xytext=(0, -14), ha="center", fontsize=7, color="0.4")
    ax.set_xticks(x); ax.set_xticklabels([b["band"] for b in g], rotation=40, fontsize=8)
    ax.set_xlabel("banda (Hz)"); ax.set_ylabel("castig z = referinta / telefon"); ax.grid(alpha=0.3)
    ax.set_title("B. Castiguri z pe benzi", loc="left", fontsize=11); ax.legend(fontsize=8)
    # C: ratio per run
    ax = fig.add_subplot(gs[1, 1])
    rids = sorted(cache["runs"])
    xs = np.arange(len(rids))
    for name, col, mk, lab in (("brut", "#d9822b", "s", "brut"), ("vechi", "0.55", "D", "corectie V1/V2"),
                               ("lomo", "#2b6cb0", "o", "corectie noua, montaj lasat deoparte")):
        y = [(cache["runs"][r][name] or {}).get("0.4-50.0", np.nan) for r in rids]
        ax.plot(xs, y, mk, color=col, ms=6, label=lab)
    ax.axhspan(0.93, 1.07, color="#2f855a", alpha=0.12, label="+-7 %")
    ax.axhline(1, color="0.3", lw=0.8)
    ax.set_xticks(xs); ax.set_xticklabels([r.replace("_T3Z_v", " ") for r in rids], rotation=60, fontsize=7)
    ax.set_ylabel("RMS telefon / RMS referinta, z, 0,4-50 Hz"); ax.grid(alpha=0.3)
    ax.set_title(f"C. Fiecare rulare T3Z ({len(rids)})", loc="left", fontsize=11); ax.legend(fontsize=8, loc="center right", bbox_to_anchor=(1.0, 0.44))
    out = A.DATA / "figura_calibrare_verticala.png"
    fig.savefig(out, bbox_inches="tight"); print(f"Figura: {out}")


if __name__ == "__main__":
    cache, rep, done = compute()
    if done:
        plot(cache, rep)
    else:
        print("Mai rulez o data (nu am terminat toate montajele).")
