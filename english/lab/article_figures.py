"""Figures 8-11 of the article (validation runs). Writes article_figures/fig8..fig11 .png (300 dpi) and .pdf."""
import glob, json, sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import validation_analysis as A
import article_analysis as M
import phone_corrector as C

SURFACE = "#fcfcfb"; INK = "#0b0b0b"; SECONDARY = "#52514e"; MUTED = "#898781"
GRID = "#e1e0d9"; AXIS = "#c3c2b7"; SHADE = "#efeee9"
AXC = {"x": "#2a78d6", "y": "#eb6834", "z": "#1baf7a"}
plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["DejaVu Sans"], "font.size": 8.5,
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "axes.edgecolor": AXIS, "axes.labelcolor": SECONDARY, "axes.linewidth": 0.8,
    "xtick.color": MUTED, "ytick.color": MUTED, "xtick.labelsize": 7.5, "ytick.labelsize": 7.5,
    "text.color": INK, "legend.frameon": False, "legend.fontsize": 7.5})
W = 6.7
OUT = HERE / "article_figures"
latest = sorted(glob.glob(str(HERE / "data" / "article_analysis_*")))[-1]
RES = json.load(open(f"{latest}/results_ref_hp_compensated.json"))
RESB = json.load(open(f"{latest}/results_ref_raw.json"))
EDGES = M.EDGES; CENT = [np.sqrt(a * b) for a, b in zip(EDGES[:-1], EDGES[1:])]


def style(ax, grid_y=True):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    if grid_y:
        ax.grid(True, axis="y", color=GRID, lw=0.6, zorder=0)
    ax.set_axisbelow(True)


def save(fig, name):
    fig.savefig(OUT / f"{name}.png", dpi=300); fig.savefig(OUT / f"{name}.pdf"); plt.close(fig); print("wrote", name)


def fig8():
    G = np.array(RES["gains_phone_frame"]["G"], float)
    pm = {k: np.array(v, float) for k, v in RES["gains_phone_frame"]["per_mount"].items()}
    fig, axs = plt.subplots(1, 3, figsize=(W, 2.5), sharey=True)
    names = {"x": "x (left–right)", "y": "y (forward–back)", "z": "z (vertical)"}
    for k, ax in enumerate(axs):
        a = "xyz"[k]
        ax.axhspan(0.93, 1.07, color=SHADE, zorder=0)
        ax.axhline(1, color=AXIS, lw=0.8)
        for m, g in pm.items():
            ax.scatter(CENT, g[:, k], s=9, color=AXC[a], alpha=0.45, lw=0, zorder=3)
        ax.plot(CENT, G[:, k], color=AXC[a], lw=1.6, marker="o", ms=3.5, zorder=4)
        ax.plot(CENT[:2], G[:2, k], ls="none", marker="s", ms=4.5, mfc=SURFACE, mec=AXC[a], zorder=5)
        ax.set_xscale("log"); ax.set_xticks([1, 2, 5, 10, 20, 50]); ax.set_xticklabels(["1", "2", "5", "10", "20", "50"])
        ax.set_title(names[a], fontsize=8.5, color=INK); ax.set_xlabel("Frequency (Hz)"); style(ax)
    axs[0].set_ylabel("Gain (reference / phone)"); axs[0].set_ylim(0.3, 1.3)
    axs[0].text(0.03, 0.04, "line: median\ndots: five mountings\nsquares: sine runs", transform=axs[0].transAxes,
                ha="left", va="bottom", fontsize=7, color=SECONDARY)
    fig.tight_layout(); save(fig, "fig8_band_gains")


def fig9():
    c = json.load(open(HERE / "data" / "fir_validation_cache.json"))
    groups = [("Rem. T2", "remount", ["T2"], 1), ("Rem. T3Y\n0.025", "remount", ["T3Y-v025"], 0),
              ("Rem. T3Y\n0.05", "remount", ["T3Y-v050"], 0), ("Ser. T2", "series", ["T2S"], 1),
              ("Ser. T3\n0.025", "series", ["T3S-v025"], 1), ("Ser. T3\n0.05", "series", ["T3S-v050"], 1),
              ("Ser. T3\n0.10", "series", ["T3S-v100"], 1), ("Ser. T3\n0.20", "series", ["T3S-v200"], 1),
              ("Ser. T3\nstops", "series", ["T3S-opriri"], 1)]
    fig, axs = plt.subplots(1, 2, figsize=(W, 3.1), sharey=False)
    for ax, band, ylim in ((axs[0], "0.4-20.0", (0.9, 1.15)), (axs[1], "0.4-50.0", (0.9, 1.35))):
        ax.axhspan(0.93, 1.07, color=SHADE, zorder=0); ax.axhline(1, color=AXIS, lw=0.8)
        rng = np.random.default_rng(0)
        for i, (lab, setn, kinds, k) in enumerate(groups):
            rs = [r for r in c.values() if r["meta"]["set"] == setn and r["meta"]["kind"] in kinds]
            raw = np.array([r[f"raw_{band}"][k]["ratio"] for r in rs]); fir = np.array([r[f"fir_{band}"][k]["ratio"] for r in rs])
            j = rng.uniform(-0.12, 0.12, len(rs))
            col = AXC["xyz"[k]]
            ax.scatter(i - 0.18 + j * 0.6, np.minimum(raw, ylim[1] - 0.005), s=10, facecolor="none", edgecolor=MUTED, lw=0.7, zorder=3)
            ax.scatter(i + 0.18 + j * 0.6, fir, s=10, color=col, lw=0, zorder=4)
            if raw.max() > ylim[1]:
                ax.text(i - 0.18, ylim[1] - 0.012, f"up to\n{raw.max():.2f}", ha="center", va="top", fontsize=6, color=MUTED)
        ax.set_xticks(range(len(groups))); ax.set_xticklabels([g[0].replace("\n", " ") for g in groups], fontsize=6.3,
                                                              rotation=40, ha="right", rotation_mode="anchor")
        ax.set_ylim(*ylim); ax.set_title(f"{band.replace('.0', '')} Hz", fontsize=8.5); style(ax)
    axs[0].set_ylabel("Amplitude ratio, phone / reference")
    axs[0].scatter([], [], s=10, facecolor="none", edgecolor=MUTED, label="without correction")
    axs[0].scatter([], [], s=10, color=AXC["y"], label="corrected, y axis")
    axs[0].scatter([], [], s=10, color=AXC["x"], label="corrected, x axis")
    axs[0].legend(loc="lower left", fontsize=6.3)
    fig.tight_layout(); save(fig, "fig9_ratio_per_run")


def psd(x, fs=300.0, n=1024):
    w = np.hanning(n); segs = [x[i:i + n] * w for i in range(0, len(x) - n, n // 2)]
    P = np.mean([np.abs(np.fft.rfft(s)) ** 2 for s in segs], 0) / (fs * (w ** 2).sum()) * 2
    return np.fft.rfftfreq(n, 1 / fs), P


def fig10():
    taps, _ = C.load()
    D = np.diag(M.sens_factors()[0]); Rs = np.array(RES["rotations"]["S"])
    n, f = A.runs_of("T3S-v025")[0]
    run = A.prepare(f); w = A.motion_windows(run)
    r2 = M.with_ref(run, True, M.FC_DEFAULT)
    ph = run["phone"]; fs = ph["info"]["rate_hz"]
    tu, au = A.uniform(ph.get("t_aligned", ph["t"]), ph["a"], fs)
    out = {}
    for lab, a in (("raw", au), ("fir", C.apply(au, taps))):
        r3 = dict(r2); r3["phone"] = {"t": tu, "t_aligned": tu, "a": a, "info": ph["info"]}
        pr = A.paired(r3, (0.4, 50.0), w)
        out[lab] = pr["phone"][:, 1]; out["ref"] = (pr["ref"] @ D @ Rs)[:, 1]; out["t"] = pr["t"]
    fig = plt.figure(figsize=(W, 2.7)); gs = fig.add_gridspec(1, 2, width_ratios=[1.6, 1])
    ax = fig.add_subplot(gs[0]); t = out["t"]
    seg = (t > t[0] + 6) & (t < t[0] + 8)
    ax.plot(t[seg] - t[seg][0], out["ref"][seg], color=INK, lw=0.9, label="reference")
    ax.plot(t[seg] - t[seg][0], out["raw"][seg], color=MUTED, lw=0.7, label="phone, without correction")
    ax.plot(t[seg] - t[seg][0], out["fir"][seg], color=AXC["y"], lw=0.8, ls="--", label="phone, corrected")
    ax.set_xlabel("Time (s)"); ax.set_ylabel("Acceleration, y (m/s²)"); style(ax)
    ax.set_title("(a) T3 at 0.025 m/s, 0.4–50 Hz", fontsize=8.5)
    ax2 = fig.add_subplot(gs[1])
    for lab, col, lw, ls in (("ref", INK, 0.9, "-"), ("raw", MUTED, 0.8, "-"), ("fir", AXC["y"], 0.9, "--")):
        fq, P = psd(out[lab]); m = (fq >= 0.4) & (fq <= 50)
        ax2.semilogy(fq[m], P[m], color=col, lw=lw, ls=ls)
    ax2.set_xlabel("Frequency (Hz)"); ax2.set_ylabel("PSD ((m/s²)²/Hz)"); style(ax2)
    ax2.set_title("(b) power spectral density", fontsize=8.5)
    ax2.plot([], [], color=INK, lw=0.9, label="reference"); ax2.plot([], [], color=MUTED, lw=0.8, label="phone, not corrected")
    ax2.plot([], [], color=AXC["y"], lw=0.9, ls="--", label="phone, corrected"); ax2.legend(loc="lower right", fontsize=6.2)
    fig.tight_layout(); save(fig, "fig10_time_and_psd")


def fig11():
    fig, axs = plt.subplots(1, 2, figsize=(W, 2.4))
    for res, mk, fill, lab in ((RESB, "o", False, "reference not compensated"), (RES, "o", True, "reference compensated")):
        rows = res["t8"]["rows"]
        for a in "xyz":
            fr = sorted({r["f"] for r in rows if r["axis"] == a})
            amp = [np.mean([r["ratio_raw"] for r in rows if r["axis"] == a and r["f"] == f_]) for f_ in fr]
            phs = [np.mean([r["phase_phone_minus_ref_deg"] for r in rows if r["axis"] == a and r["f"] == f_]) for f_ in fr]
            off = {"x": -0.06, "y": 0, "z": 0.06}[a]
            kw = dict(color=AXC[a], marker=mk, ms=4.5, lw=0.9, ls="-" if fill else ":", mfc=AXC[a] if fill else SURFACE)
            axs[0].plot(np.array(fr) + off, amp, **kw); axs[1].plot(np.array(fr) + off, phs, **kw)
    axs[0].axhspan(0.93, 1.07, color=SHADE, zorder=0); axs[0].axhline(1, color=AXIS, lw=0.8)
    axs[1].axhline(0, color=AXIS, lw=0.8)
    axs[0].set_ylabel("Amplitude ratio, phone / reference"); axs[1].set_ylabel("Phase, phone − reference (°)")
    for ax in axs:
        ax.set_xticks([1, 2, 3]); ax.set_xlabel("Frequency (Hz)"); style(ax)
    axs[0].set_title("(a) amplitude, before the band correction", fontsize=8.5); axs[1].set_title("(b) phase", fontsize=8.5)
    for a in "xyz":
        axs[1].plot([], [], color=AXC[a], lw=1, label=f"axis {a}")
    axs[1].plot([], [], color=MUTED, ls=":", marker="o", mfc=SURFACE, label="not compensated")
    axs[1].plot([], [], color=MUTED, ls="-", marker="o", label="compensated (0.34 Hz)")
    axs[1].legend(loc="lower right", fontsize=6.3, ncol=2)
    fig.tight_layout(); save(fig, "fig11_sine")


if __name__ == "__main__":
    for f in (fig8, fig9, fig10, fig11):
        f()
