"""Figures for the phone-versus-reference validation article."""
import os
import json
import pickle

import matplotlib
matplotlib.use("Agg")
import matplotlib.ticker
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec
import numpy as np

import agree as AG
from pipeline import FS, bandpass, envelope, nearest_join
from measurement_signal import fit_kabsch

SURFACE = "#fcfcfb"; INK = "#0b0b0b"; SECONDARY = "#52514e"; MUTED = "#898781"
GRID = "#e1e0d9"; AXIS = "#c3c2b7"; SHADE = "#efeee9"
AXC = {"X": "#2a78d6", "Y": "#eb6834", "Z": "#1baf7a"}
REF = SECONDARY

plt.rcParams.update({
    "font.family": "sans-serif", "font.sans-serif": ["DejaVu Sans"], "font.size": 8.5,
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "axes.edgecolor": AXIS, "axes.labelcolor": SECONDARY, "axes.linewidth": 0.8,
    "xtick.color": MUTED, "ytick.color": MUTED, "xtick.labelsize": 7.5, "ytick.labelsize": 7.5,
    "text.color": INK, "legend.frameon": False, "legend.fontsize": 7.8,
})
# Repository note: out/RESULTS.json came from the interactive alignment session and is not kept;
# this script uses only its "july" block, which RESULTS_v2.json holds unchanged.
R = json.load(open("out/RESULTS.json" if os.path.exists("out/RESULTS.json") else "out/RESULTS_v2.json"))
W = 6.7


def style(ax, grid_y=True):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    if grid_y:
        ax.grid(True, axis="y", color=GRID, lw=0.6, zorder=0)
    ax.set_axisbelow(True)


def save(fig, name):
    fig.savefig(f"fig/{name}.png", dpi=300)
    fig.savefig(f"fig/{name}.pdf")
    plt.close(fig)
    print("wrote", name)


# ---------------------------------------------------------------- shared data
tp = AG.tp; legs = AG.legs; onset, turn, end = AG.onset, AG.turn, AG.end
cf20, _ = AG.crossfit(0.4, 20)
cf50, _ = AG.crossfit(0.4, 50)
R_for_out = cf20["outbound"]["R"]; b_for_out = cf20["outbound"]["b"]   # fitted on return
R_for_ret = cf20["return"]["R"]; b_for_ret = cf20["return"]["b"]       # fitted on outbound


def rotated_series(lo, hi):
    """whole record, phone in the reference frame, each part rotated with a calibration it did not fit"""
    P = bandpass(AG.S["phone"], AG.fsp, lo, hi)
    Qb = bandpass(AG.Q, FS, lo, hi)
    idx = nearest_join(AG.tq, tp + AG.shift_at(tp))
    ref = Qb[idx]
    ph = np.where((tp < turn)[:, None], P @ R_for_out.T + b_for_out, P @ R_for_ret.T + b_for_ret)
    return ph, ref


# ================================================================ Figure: overview
def fig_overview():
    ph, ref = rotated_series(0.4, 50)
    ta = AG.S["arm_t"]; A = AG.S["arm"]
    ea = envelope(bandpass(A, AG.S["fs_arm"], 0.4, 20), AG.S["fs_arm"], 0.25)
    t0, t1 = 6.0, 28.0
    m = legs["return"]
    tt = tp[m]; e = np.convolve((ref[m] ** 2).sum(1), np.ones(300) / 300, mode="same")
    zc = tt[np.argmax(e[150:-150]) + 150]
    z0, z1 = zc - 0.5, zc + 0.5

    fig = plt.figure(figsize=(W, 6.3))
    gs = GridSpec(4, 2, figure=fig, width_ratios=[3.1, 1], height_ratios=[0.6, 1, 1, 1],
                  hspace=0.3, wspace=0.07, left=0.095, right=0.93, top=0.975, bottom=0.08)

    ax0 = fig.add_subplot(gs[0, 0]); style(ax0)
    ma = (ta >= t0) & (ta <= t1)
    ax0.plot(ta[ma], ea[ma], color=INK, lw=1.0)
    for a_, b_ in ((onset, turn), (turn, end)):
        ax0.axvspan(a_, b_, color=SHADE, lw=0, zorder=0)
    ax0.axvline(turn, color=MUTED, lw=0.8, ls=(0, (3, 2)))
    for x, lab, ha in (((t0 + onset) / 2, "rest", "center"), ((onset + turn) / 2, "outbound", "center"),
                       ((turn + end) / 2, "return", "center")):
        ax0.text(x, 0.93, lab, transform=ax0.get_xaxis_transform(), ha=ha, va="top", color=SECONDARY, fontsize=7.6)
    ax0.set_xlim(t0, t1); ax0.set_ylim(0, 0.52)
    ax0.set_ylabel("arm IMU\nRMS (m/s²)", fontsize=7.4)
    ax0.tick_params(labelbottom=False)

    leg_ax = fig.add_subplot(gs[0, 1]); leg_ax.axis("off")
    handles = [plt.Line2D([], [], color=REF, lw=1.8, label="reference")] + \
              [plt.Line2D([], [], color=AXC[a], lw=1.3, label=f"phone, {a} axis") for a in "XYZ"]
    leg_ax.legend(handles=handles, loc="center left", labelcolor=SECONDARY, handlelength=1.8, fontsize=7.6,
                  borderaxespad=0.2)

    for r, ax_name in enumerate("XYZ", start=1):
        i = "XYZ".index(ax_name)
        axL = fig.add_subplot(gs[r, 0], sharex=ax0); axR = fig.add_subplot(gs[r, 1])
        style(axL); style(axR)
        ml = (tp >= t0) & (tp <= t1)
        er = envelope(ref[:, [i]], FS, 0.25); ep = envelope(ph[:, [i]], FS, 0.25)
        axL.axvspan(z0, z1, color=SHADE, lw=0, zorder=0)
        axL.plot(tp[ml], er[ml], color=REF, lw=1.8, zorder=2)
        axL.plot(tp[ml], ep[ml], color=AXC[ax_name], lw=1.1, zorder=3)
        axL.set_ylim(0, er[ml].max() * 1.15)
        axL.set_ylabel(f"{ax_name}: RMS (m/s²)", fontsize=7.4)
        mz = (tp >= z0) & (tp <= z1)
        lim = np.abs(ref[mz, i]).max() * 1.12
        tick = {"X": 1.0, "Y": 0.4, "Z": 1.0}[ax_name]
        axR.plot(tp[mz] - z0, ref[mz, i], color=REF, lw=1.7, zorder=2)
        axR.plot(tp[mz] - z0, ph[mz, i], color=AXC[ax_name], lw=0.95, zorder=3)
        axR.set_ylim(-lim, lim); axR.set_xlim(0, 1)
        axR.set_yticks([-tick, 0, tick]); axR.set_yticklabels([f"\u2212{tick:g}", "0", f"{tick:g}"])
        axR.set_xticks([0, 0.5, 1]); axR.set_xticklabels(["0", "0.5", "1"])
        axR.yaxis.tick_right(); axR.tick_params(axis="y", labelsize=6.8)
        if r < 3:
            axL.tick_params(labelbottom=False); axR.tick_params(labelbottom=False)
        else:
            axL.set_xlabel("time on the phone clock (s)")
            axR.set_xlabel(f"time from {z0:.2f} s (s)")
        if r == 1:
            axR.set_title("waveform, 1 s (m/s²)", loc="left", fontsize=7.6, color=SECONDARY)
    save(fig, "fig3_overview")
    return z0, z1


# ================================================================ Figure: Bland-Altman
def fig_bland_altman():
    fig, axes = plt.subplots(2, 3, figsize=(W, 4.6))
    fig.subplots_adjust(left=0.09, right=0.985, top=0.94, bottom=0.105, hspace=0.45, wspace=0.3)
    box = dict(boxstyle="square,pad=0.12", fc=SURFACE, ec="none", alpha=0.85)
    slopes = {}
    for row, (band, cf) in enumerate((("0.4\u201320 Hz", cf20), ("0.4\u201350 Hz", cf50))):
        ph = np.vstack([cf["return"]["phone"], cf["outbound"]["phone"]])
        rf = np.vstack([cf["return"]["ref"], cf["outbound"]["ref"]])
        for i, a in enumerate("XYZ"):
            ax = axes[row, i]; style(ax)
            mean = (ph[:, i] + rf[:, i]) / 2; diff = ph[:, i] - rf[:, i]
            bias = diff.mean(); sd = diff.std(ddof=1); lo, hi = bias - 1.96 * sd, bias + 1.96 * sd
            ax.scatter(mean, diff, s=1.6, color=AXC[a], alpha=0.22, lw=0, rasterized=True, zorder=2)
            xl = np.percentile(np.abs(mean), 99.9) * 1.05
            ax.set_xlim(-xl, xl)
            yl = max(abs(lo), abs(hi)) * 2.1
            ax.set_ylim(-yl, yl)
            for v, ls in ((bias, "-"), (lo, (0, (4, 2.5))), (hi, (0, (4, 2.5)))):
                ax.axhline(v, color=INK, lw=0.9, ls=ls, zorder=3)
            k, c0 = np.polyfit(mean, diff, 1)
            slopes[(band, a)] = float(k)
            xx = np.array([-xl, xl]); ax.plot(xx, c0 + k * xx, color=SECONDARY, lw=0.9, ls=(0, (1, 1.5)), zorder=4)
            fmt = lambda v: f"{v:+.3f}".replace("-0.000", "0.000").replace("+0.000", "0.000").replace("-", "\u2212")
            ax.text(xl * 0.97, hi, f"+1.96 SD {fmt(hi)}", ha="right", va="bottom", fontsize=6.6, color=INK, bbox=box, zorder=5)
            ax.text(xl * 0.97, lo, f"\u22121.96 SD {fmt(lo)}", ha="right", va="top", fontsize=6.6, color=INK, bbox=box, zorder=5)
            ax.text(-xl * 0.97, bias, f"bias {fmt(bias)}", ha="left", va="bottom", fontsize=6.6, color=INK, bbox=box, zorder=5)
            ax.set_title(f"{a} axis, {band}", loc="left", fontsize=8, color=INK)
            if i == 0:
                ax.set_ylabel("phone \u2212 reference (m/s²)", fontsize=7.5)
            if row == 1:
                ax.set_xlabel("mean of the two (m/s²)", fontsize=7.5)
    save(fig, "fig4_bland_altman")
    return slopes


# ================================================================ Figure: coherence and gain
def smooth_log(f, v, frac=0.12):
    out = np.empty_like(v)
    for i, fi in enumerate(f):
        m = (f >= fi * (1 - frac)) & (f <= fi * (1 + frac))
        out[i] = v[m].mean()
    return out


PEAK = {"X": 27.0, "Y": 47.0, "Z": 23.0}


def fig_spectra():
    SP = pickle.load(open("out/spectral2.pkl", "rb"))
    f = SP["f"]; m = (f >= 0.5) & (f <= 60)
    fig, axes = plt.subplots(3, 3, figsize=(W, 5.6), sharex=True)
    fig.subplots_adjust(left=0.1, right=0.985, top=0.885, bottom=0.085, hspace=0.14, wspace=0.12)
    for j, a in enumerate("XYZ"):
        a1, a2, a3 = axes[:, j]
        for ax in (a1, a2, a3):
            style(ax); ax.axvspan(0.4, 20, color=SHADE, lw=0, zorder=0)
            ax.axvline(PEAK[a], color=MUTED, lw=0.8, ls=(0, (1, 1.6)), zorder=1)
        a1.semilogy(f[m], SP["Pxx"][m, j], color=MUTED, lw=0.8, zorder=2)
        a1.semilogy(f[m], SP["Nr"][m, j], color=REF, lw=1.4, zorder=3)
        a1.semilogy(f[m], SP["Np"][m, j], color=AXC[a], lw=1.2, zorder=4)
        a1.set_ylim(1e-7, 3e-2)
        a1.text(PEAK[a] + (1.2 if a != "Y" else -1.2), 1.5e-2, f"{PEAK[a]:.0f} Hz", fontsize=6.8, color=SECONDARY,
                ha="left" if a != "Y" else "right", va="top")
        a2.plot(f[m], SP["bound"][m, j], color=INK, lw=0.8, ls=(0, (3, 2)), zorder=2)
        a2.plot(f[m], SP["coh"][m, j], color=AXC[a], lw=1.3, zorder=3)
        a2.set_ylim(0, 1.04)
        a3.semilogy(f[m], SP["gain"][m, j], color=AXC[a], lw=1.3, zorder=3)
        a3.axhline(1.0, color=MUTED, lw=0.8, ls=(0, (4, 3)))
        a3.set_ylim(0.1, 2.5); a3.set_yticks([0.1, 0.25, 0.5, 1, 2])
        a3.set_yticklabels(["0.1", "0.25", "0.5", "1", "2"] if j == 0 else [])
        a3.yaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
        a3.set_xlim(0, 60); a3.set_xticks([0, 10, 20, 30, 40, 50, 60])
        a3.set_xlabel("frequency (Hz)")
        a1.set_title(f"{a} axis", loc="left", fontsize=8.5, color=INK)
        if j > 0:
            a1.tick_params(labelleft=False); a2.tick_params(labelleft=False)
    axes[0, 0].set_ylabel("PSD ((m/s²)²/Hz)")
    axes[1, 0].set_ylabel("coherence")
    axes[2, 0].set_ylabel("gain, phone / ref.")
    h = [plt.Line2D([], [], color=REF, lw=1.4, label="reference, rest"),
         plt.Line2D([], [], color=AXC["X"], lw=1.2, label="phone, rest"),
         plt.Line2D([], [], color=MUTED, lw=0.8, label="reference, motion"),
         plt.Line2D([], [], color=AXC["X"], lw=1.3, label="coherence and gain, motion"),
         plt.Line2D([], [], color=INK, lw=0.8, ls=(0, (3, 2)), label="coherence limit from the rest floors")]
    fig.legend(handles=h, loc="upper left", bbox_to_anchor=(0.095, 0.998), ncol=3, labelcolor=SECONDARY,
               handlelength=1.8, columnspacing=1.2, fontsize=7.0)
    save(fig, "fig5_spectra")


# ================================================================ Figure: acquisition chain
def fig_chain():
    LG = json.load(open("out/lagcurve.json")); AB = json.load(open("out/ablation.json"))
    off = np.array(LG["offset_ms"]); r = np.array(LG["r"])
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(W, 2.9), gridspec_kw={"width_ratios": [1.05, 1]})
    fig.subplots_adjust(left=0.085, right=0.98, top=0.87, bottom=0.17, wspace=0.3)
    style(a1); style(a2)
    tol = np.array(LG["tolerance_0p1"]); t_lo, t_hi = tol[:, 0].max(), tol[:, 1].min()
    a1.axvspan(t_lo, t_hi, color=SHADE, lw=0, zorder=0)
    for x in (-38.5, 38.5):
        a1.axvline(x, color=SECONDARY, lw=0.9, ls=(0, (4, 2.5)), zorder=1)
    for i, a in enumerate("XYZ"):
        a1.plot(off, r[:, i], color=AXC[a], lw=1.3, zorder=3, label=f"{a} axis")
    a1.axhline(0, color=AXIS, lw=0.8)
    a1.set_xlim(-45, 45); a1.set_ylim(-0.45, 1.02)
    a1.set_xticks([-40, -20, 0, 20, 40])
    a1.set_xlabel("added time offset (ms)"); a1.set_ylabel("held-out r, 0.4\u201350 Hz")
    a1.text(-37, 0.99, "first-trial\nlogger", ha="left", va="top", fontsize=6.8, color=SECONDARY)
    a1.set_title("(a)", loc="left", fontsize=8.5, color=INK)
    a1.legend(loc="lower center", ncol=3, labelcolor=SECONDARY, handlelength=1.3, fontsize=6.8,
              columnspacing=0.9, bbox_to_anchor=(0.5, -0.02))

    rate = np.array([d["rate"] for d in AB])
    nai = np.array([np.mean(d["naive"]) for d in AB]); aa = np.array([np.mean(d["antialiased"]) for d in AB])
    a2.plot(rate, aa, color=INK, lw=1.4, marker="o", ms=3.8, zorder=3)
    a2.plot(rate, nai, color=MUTED, lw=1.4, ls=(0, (4, 2.5)), marker="o", ms=3.8, mfc=SURFACE, zorder=3)
    jr = R["july"]["pearson_mean"]
    a2.plot([R["july"]["rate"]], [jr], marker="D", ms=5.5, color=SECONDARY, mfc=SURFACE, mew=1.3, zorder=4)
    a2.set_xscale("log"); a2.set_xlim(11, 340); a2.set_ylim(0.6, 1.0)
    a2.set_xticks([13, 20, 30, 50, 100, 300]); a2.set_xticklabels(["13", "20", "30", "50", "100", "300"])
    a2.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
    a2.set_xlabel("sample rate after decimation (Hz)"); a2.set_ylabel("mean held-out r")
    a2.text(24, 0.978, "low-pass, then decimate", color=INK, fontsize=7, ha="left", va="bottom")
    a2.text(24, 0.772, "decimate only", color=SECONDARY, fontsize=7, ha="left", va="top")
    a2.annotate("first trial,\nmeasured", xy=(R["july"]["rate"], jr), xytext=(17, 0.66), fontsize=7,
                color=SECONDARY, va="center", arrowprops=dict(arrowstyle="-", color=MUTED, lw=0.7))
    a2.set_title("(b)", loc="left", fontsize=8.5, color=INK)
    save(fig, "fig6_chain")


if __name__ == "__main__":
    import matplotlib.ticker
    z = fig_overview()
    print("zoom window", z)
    sl = fig_bland_altman()
    print("Bland-Altman regression slopes", {f"{k[0]} {k[1]}": round(v, 4) for k, v in sl.items()})
    fig_spectra()
    fig_chain()
