# Figure 11 of the article: amplitude ratio phone / reference in the final test on mountings V1 and V2, with the
# correction applied by the phone application. (a) horizontal axis along the motion, (b) vertical axis z.
# Redrawn for this repository from the analysis files (the first plotting script of this figure was not kept);
# the plotted values are the per-run ratios of the final-test analysis (validare_finala_analiza.py, English final_test_analysis.py).
import json, os
import numpy as np
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# the input map of reproduce.py (REPRODUCED_MAP, else the English run, else the original run)
_MAP = os.environ.get("REPRODUCED_MAP") or next((p for p in (os.path.join(ROOT, "reproduced", v, "input_map.json")
                                                for v in ("english", "original")) if os.path.exists(p)), "")
OUT = os.path.join(ROOT, "article", "out"); os.makedirs(OUT, exist_ok=True)
def F(name):
    if os.path.exists(_MAP):
        m = json.load(open(_MAP, encoding="utf-8"))
        if name in m:
            return m[name]
    return os.path.join(ROOT, "expected_results", "analysis", name)

BG = "#fcfcfb"; GR = "#86857f"; AXC = "#bdbcb6"; BAND = "#efeeea"; TXT = "#55544f"
COL = {"y": "#ee6a33", "x": "#2b77d6", "z": "#7a4fc2"}
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.facecolor": BG, "figure.facecolor": BG,
                     "axes.edgecolor": AXC, "axes.labelcolor": TXT, "xtick.color": TXT, "ytick.color": TXT,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "axes.grid.axis": "y",
                     "grid.color": "#e4e3df", "grid.linewidth": 0.8})
MOTION = {"T2": "y", "T3": "y", "T3Y": "x"}
SPEED = {"v025": "0.025", "v050": "0.05", "v100": "0.10", "v200": "0.20", "opriri": "stops"}
ORDER = ["T2", "T3 0.025", "T3 0.05", "T3 0.10", "T3 0.20", "T3 stops", "T3Y 0.025", "T3Y 0.05"]


def label(r):
    k = r["kind"]; tag = r["tag"]
    if k == "T2":
        return "T2"
    return f"{k} {SPEED[tag.split('-')[1]]}"


groups = []                                     # (x label, [(axis, raw, corrected) per run] per band)
for mount, fname in (("V1", "validare_finala_analiza_20261202_195024.json"),
                     ("V2", "validare_finala_analiza_20261202_195214.json")):
    runs = json.load(open(F(fname), encoding="utf-8"))["runs"]
    by = {}
    for name, r in sorted(runs.items()):
        if r["kind"] not in MOTION:
            continue
        by.setdefault(label(r), []).append(r)
    for lab in ORDER:
        if lab in by:
            groups.append((mount, f"{mount} {lab}", by[lab]))

BANDS = ("0.4-20.0", "0.4-50.0")
fig, axs = plt.subplots(2, 2, figsize=(6.7, 5.1), dpi=300, sharex=True)
LIM = {(0, 0): (0.90, 1.12), (0, 1): (0.90, 1.25), (1, 0): (0.82, 1.12), (1, 1): (0.82, 1.66)}
xs = np.arange(len(groups))
for j, band in enumerate(BANDS):
    for i in range(2):
        ax = axs[i, j]; lo, hi = LIM[(i, j)]
        ax.axhspan(0.93, 1.07, color=BAND, zorder=0); ax.axhline(1, color=AXC, lw=1, zorder=1)
        off_scale = []
        for x, (mount, lab, rows) in zip(xs, groups):
            for n, r in enumerate(rows):
                axis = MOTION[r["kind"]] if i == 0 else "z"; k = "xyz".index(axis)
                raw = r["raw_" + band][k]["ratio"]; cor = r[band][k]["ratio"]
                d = 0.04 * (n - (len(rows) - 1) / 2)
                if raw > hi:
                    off_scale.append(raw); raw = hi - 0.002 * (hi - lo) / 0.35
                ax.plot(x - 0.12 + d, raw, "o", mfc="none", mec=GR, ms=3.6, mew=1.0, zorder=3, clip_on=False)
                ax.plot(x + 0.10 + d, cor, "o", color=COL[axis], ms=3.6, zorder=4)
        if off_scale:
            ax.text(0.99, 0.97, f"off scale, without correction:\nT3Y runs, {min(off_scale):.2f} to {max(off_scale):.2f}",
                    transform=ax.transAxes, ha="right", va="top", fontsize=7, color=GR)
        ax.set_ylim(lo, hi)
        sep = [x for x, g in zip(xs, groups) if g[0] == "V2"][0] - 0.5
        ax.axvline(sep, color=AXC, ls=":", lw=1)
        if i == 0:
            ax.set_title(band.replace("-", "–").replace(".0", "") + " Hz")
        if j == 0:
            ax.set_ylabel("(a) horizontal axis along the motion\nratio, phone / reference" if i == 0
                          else "(b) vertical axis\nratio, phone / reference")
for ax in axs[1]:
    ax.set_xticks(xs); ax.set_xticklabels([g[1] for g in groups], rotation=40, ha="right", fontsize=7)
hand = [Line2D([], [], ls="", marker="o", mfc="none", mec=GR, mew=1.0, ms=4, label="without correction")] + \
       [Line2D([], [], ls="", marker="o", color=COL[a], ms=4, label=f"corrected in the app, {a} axis") for a in "yxz"]
fig.legend(handles=hand, loc="lower center", ncol=4, frameon=False, fontsize=6.8, columnspacing=1.2, handletextpad=0.3)
fig.subplots_adjust(left=0.125, right=0.985, top=0.95, bottom=0.2, hspace=0.12, wspace=0.14)
fig.savefig(os.path.join(OUT, "fig11_final_V1V2.png"), dpi=300); plt.close(fig)
print("wrote", os.path.join(OUT, "fig11_final_V1V2.png"))
