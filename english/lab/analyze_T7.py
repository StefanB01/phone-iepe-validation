"""T7 analysis: first resonance of the clamped reference, from the taps on the mount.

Usage: python analyze_T7.py <T7 run folder>

For every tap (the prompt times in meta.json), the response of the reference (QuantumX,
4800 Hz) and of the phone is cut from the peak to 0.4 s after it. The amplitude spectra
are averaged over the taps, per axis. A peak that the phone also shows (inside the phone
band) is motion of the structure; a reference peak that the phone does not show, or any
peak above the phone band, belongs to the clamp and the sensor. The rule fixed in the
protocol: first clamp resonance at 230 Hz or more -> the clamp changes the reading by
less than 5% up to 50 Hz and is accepted for this test.
Writes results_T7.json, results_T7.md and T7_spectra.png in the run folder.
"""
from __future__ import annotations

import json
import math
import sqlite3
import sys
from pathlib import Path

import numpy as np

RULE_HZ = 230.0
WIN_S = 0.4
PRE_S = 0.005


def load(cap, source):
    con = sqlite3.connect(Path(cap).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        rows = con.execute("SELECT arrival_ns, source_time_ns, ax, ay, az FROM samples WHERE source=? "
                           "ORDER BY source_time_ns", (source,)).fetchall()
    finally:
        con.close()
    a = np.array(rows, dtype=float)
    return a[:, 0], a[:, 1] * 1e-9, a[:, 2:5]


def fs_of(t):
    return 1.0 / np.median(np.diff(t))


def tap_windows(arr, t, x, prompts_ns, fs):
    """Index of the tap peak near each prompt (search 0.2 s before to 2.5 s after it, on arrival time)."""
    mag = np.linalg.norm(x - np.median(x, axis=0), axis=1)
    out = []
    for p in prompts_ns:
        sel = np.where((arr >= p - 0.2e9) & (arr <= p + 2.5e9))[0]
        if sel.size < 10:
            continue
        i = sel[np.argmax(mag[sel])]
        rest = np.median(mag[sel])
        if mag[i] < 8 * max(rest, 1e-6):
            continue                      # no clear tap
        i0, i1 = i - int(PRE_S * fs), i + int(WIN_S * fs)
        if i0 >= 0 and i1 < len(t):
            out.append((i0, i1))
    return out


def mean_spectrum(x, wins, fs):
    n = max(i1 - i0 for i0, i1 in wins)
    nfft = 1 << int(math.ceil(math.log2(n * 4)))
    acc = np.zeros((nfft // 2 + 1, 3))
    for i0, i1 in wins:
        seg = x[i0:i1] - np.mean(x[i0 - int(0.05 * fs) if i0 > int(0.05 * fs) else 0:i0 + 1], axis=0)
        acc += np.abs(np.fft.rfft(seg, n=nfft, axis=0))
    return np.fft.rfftfreq(nfft, 1 / fs), acc / len(wins)


def peaks(f, s, fmin, fmax, prom=3.0):
    """Resonance peaks: local maxima over +-2% in frequency whose height is at least prom times
    the higher of the two valleys within a factor 1.5 in frequency (topographic prominence)."""
    sel = (f >= fmin) & (f <= fmax)
    fs_, ss = f[sel], s[sel]
    out = []
    for i in range(1, len(ss) - 1):
        lo, hi = np.searchsorted(fs_, 0.98 * fs_[i]), np.searchsorted(fs_, 1.02 * fs_[i], side="right")
        if ss[i] < ss[lo:hi].max() or ss[i] <= ss[i - 1]:
            continue
        left = ss[np.searchsorted(fs_, fs_[i] / 1.5):i + 1].min()
        right = ss[i:np.searchsorted(fs_, fs_[i] * 1.5, side="right")].min()
        ratio = ss[i] / max(left, right, 1e-12)
        if ratio >= prom:
            out.append((float(fs_[i]), float(ratio)))
    return out


def main(run):
    run = Path(run)
    # results go to lab/data/<run name>, so the recorded run folder stays unchanged
    out = Path(__file__).resolve().parent / "data" / run.name
    out.mkdir(parents=True, exist_ok=True)
    meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
    prompts = [tp["prompt_ns"] for tp in meta.get("taps", []) if tp["label"].startswith("T7")]
    cap = run / "capture.sqlite3"
    qa, qt, qx = load(cap, "quantumx")
    pa, pt, px = load(cap, "phone")
    qfs, pfs = fs_of(qt), fs_of(pt)
    qw, pw = tap_windows(qa, qt, qx, prompts, qfs), tap_windows(pa, pt, px, prompts, pfs)
    print(f"Reference {qfs:.0f} Hz, {len(qw)} taps found; phone {pfs:.0f} Hz, {len(pw)} taps.")
    qf, qs = mean_spectrum(qx, qw, qfs)
    pf, ps = mean_spectrum(px, pw, pfs) if pw else (None, None)
    phone_top = 0.8 * pfs / 2
    ref_top = min(0.9 * qfs / 2, 1000.0)
    res = {"run": run.name, "fs_ref_hz": float(qfs), "fs_phone_hz": float(pfs), "taps_ref": len(qw), "taps_phone": len(pw),
           "rule_hz": RULE_HZ, "axes": {}}
    lines = [f"# T7: resonance of the clamped reference ({run.name})", "",
             f"Taps: {len(qw)} on the reference ({qfs:.0f} Hz), {len(pw)} on the phone ({pfs:.0f} Hz). "
             f"Protocol rule: the first clamp resonance at {RULE_HZ:.0f} Hz or higher.", "",
             "| Axis | Reference peaks (Hz) | Also in the phone | First clamp resonance | Error at 50 Hz | Decision |",
             "| --- | --- | --- | --- | --- | --- |"]
    for k, ax in enumerate("xyz"):
        rp = peaks(qf, qs[:, k], 5.0, ref_top)
        pp = peaks(pf, ps[:, k], 5.0, phone_top) if pw else []
        tagged = []
        for fr, h in rp:
            shared = fr <= phone_top and any(abs(fr - fp) <= max(1.0, 0.04 * fr) for fp, _ in pp)
            tagged.append({"f_hz": fr, "height": h, "phone_too": bool(shared), "in_phone_band": bool(fr <= phone_top)})
        clamp = [p["f_hz"] for p in tagged if not p["phone_too"]]
        fn = min(clamp) if clamp else None
        err50 = (1 / (1 - (50 / fn) ** 2) - 1) * 100 if fn and fn > 50 else (float("inf") if fn else None)
        ok = bool(fn is None or fn >= RULE_HZ)
        res["axes"][ax] = {"ref_peaks": tagged, "phone_peaks": pp, "first_clamp_resonance_hz": fn,
                           "error_at_50hz_pct": err50, "accepted": ok}
        ref_list = ", ".join(f"{p['f_hz']:.0f}" for p in tagged[:8]) or "none"
        shared_list = ", ".join(f"{p['f_hz']:.0f}" for p in tagged[:8] if p["phone_too"]) or "-"
        fn_txt = f"{fn:.0f} Hz" if fn else f"none up to {ref_top:.0f} Hz"
        err_txt = ("resonance below 50 Hz" if err50 == float("inf") else f"{err50:.1f}%") if err50 is not None else "below 0.1%"
        lines.append(f"| {ax.upper()} | {ref_list} | {shared_list} | {fn_txt} | {err_txt} | "
                     + ("accepted" if ok else "the secondary band is cut") + " |")
    res["accepted_all_axes"] = all(a["accepted"] for a in res["axes"].values())
    lines += ["", "Conclusion: " + ("the clamp is accepted for this test (error below 5% up to 50 Hz on all axes)."
                                   if res["accepted_all_axes"] else
                                   "on at least one axis the first resonance is below 230 Hz; the secondary band is cut"
                                   " where the error stays below 5%.")]
    (out / "results_T7.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    (out / "results_T7.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, axs = plt.subplots(3, 1, figsize=(9, 8), sharex=True)
        for k, ax in enumerate("xyz"):
            axs[k].semilogy(qf, qs[:, k], label="reference (clamp)", lw=1)
            if pw:
                scale = np.median(qs[(qf > 5) & (qf < 20), k]) / max(np.median(ps[(pf > 5) & (pf < 20), k]), 1e-12)
                axs[k].semilogy(pf, ps[:, k] * scale, label="phone (scaled at 5-20 Hz)", lw=1)
            axs[k].axvline(RULE_HZ, color="k", ls="--", lw=0.8)
            axs[k].set_ylabel(f"{ax.upper()}, amplitude")
            axs[k].set_xlim(0, ref_top)
        axs[0].legend()
        axs[-1].set_xlabel("Frequency (Hz)")
        fig.tight_layout()
        fig.savefig(out / "T7_spectra.png", dpi=150)
    except Exception as exc:  # noqa: BLE001
        print("Figure not drawn:", exc)
    print("\n".join(lines))
    return 0 if res["accepted_all_axes"] else 3


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
