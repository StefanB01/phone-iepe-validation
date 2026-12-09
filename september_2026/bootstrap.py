"""Held-out agreement on the full paired series, with block-bootstrap confidence intervals.

Each traversal is rotated with the calibration fitted on the other traversal (0.4-20 Hz fit).
Blocks: consecutive 1 s blocks inside each traversal; the last, shorter block of each traversal
is kept. Blocks are resampled with replacement (2000 resamples, fixed seed); 95 % percentile
intervals.
"""
import json
import numpy as np
import agree as AG
from measurement_signal import agreement_metrics

rng = np.random.default_rng(20260904)
B = 2000
out = {}
for band, (lo, hi) in (("0.4-20 Hz", (0.4, 20)), ("0.4-50 Hz", (0.4, 50))):
    cf, perr = AG.crossfit(lo, hi)
    parts_p, parts_r, blocks = [], [], []
    start = 0
    for leg in ("outbound", "return"):
        ph = cf[leg]["phone"]; rf = cf[leg]["ref"]; t = AG.tp[cf[leg]["mask"]]
        parts_p.append(ph); parts_r.append(rf)
        k = np.floor((t - t[0]) / 1.0).astype(int)
        for b in np.unique(k):
            blocks.append(start + np.where(k == b)[0])
        start += len(ph)
    P = np.vstack(parts_p); Rf = np.vstack(parts_r)

    def metrics(idx):
        res = {}
        for i, a in enumerate("XYZ"):
            m = agreement_metrics(Rf[idx, i], P[idx, i])
            res[a] = [m["pearson_r"], m["lin_ccc"], m["rmse_m_s2"], m["bland_altman_bias_m_s2"],
                      m["bland_altman_lower_95_m_s2"], m["bland_altman_upper_95_m_s2"],
                      float(P[idx, i].std() / Rf[idx, i].std())]
        return res

    full = metrics(np.arange(len(P)))
    boot = {a: [] for a in "XYZ"}
    for _ in range(B):
        pick = rng.integers(0, len(blocks), len(blocks))
        idx = np.concatenate([blocks[j] for j in pick])
        m = metrics(idx)
        for a in "XYZ":
            boot[a].append(m[a])
    names = ["r", "CCC", "RMSE", "bias", "LoA_low", "LoA_up", "amp_ratio"]
    band_out = {"n": int(len(P)), "blocks": len(blocks),
                "block_sizes": [int(len(b)) for b in blocks]}
    for a in "XYZ":
        arr = np.array(boot[a])
        band_out[a] = {nm: {"est": float(full[a][j]), "lo": float(np.percentile(arr[:, j], 2.5)),
                            "hi": float(np.percentile(arr[:, j], 97.5))} for j, nm in enumerate(names)}
    band_out["overall_amp_ratio"] = float(np.sqrt(P.var(0).sum() / Rf.var(0).sum()))
    band_out["pairing_error_ms"] = {"median": float(np.median(perr) * 1e3), "max": float(perr.max() * 1e3)}
    out[band] = band_out
    print(f"{band}: n {len(P)}, blocks {len(blocks)} (sizes {sorted(set(len(b) for b in blocks))})")
    for a in "XYZ":
        print("  ", a, "  ".join(f"{nm} {band_out[a][nm]['est']:.4f} [{band_out[a][nm]['lo']:.4f}, {band_out[a][nm]['hi']:.4f}]"
                              for nm in names))
    print("   overall amplitude ratio", round(band_out["overall_amp_ratio"], 4))
json.dump(out, open("out/agreement_v2.json", "w"), indent=1)
