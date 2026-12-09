"""Tables 10 and 11 of the article: mean amplitude ratio per test set with its 95% t interval, and the
uncertainty budget of the ratio for one corrected run.

Written for this repository (the first computation of these two tables was done in an interactive session).
It reads only the analysis outputs of the lab scripts and checks itself against the published values.

  python tables_10_11.py                 -> the newest outputs of reproduce.py: REPRODUCED_DATA, else
                                            english/lab/data, else original/buletin_testare/date
  python tables_10_11.py --original      -> the original outputs in expected_results/analysis

Ratio = RMS(corrected phone) / RMS(rotated reference) on the horizontal axis along the motion
(axis y for T2 and T3, x for T3Y, z for T3Z), in the 0.4-20 Hz and 0.4-50 Hz bands.
"""
import glob, json, math, os, sys
import numpy as np
from scipy import stats

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORIG = "--original" in sys.argv
if ORIG:
    D = os.path.join(ROOT, "expected_results", "analysis")
else:
    D = os.environ.get("REPRODUCED_DATA") or next(
        (d for d in (os.path.join(ROOT, "english", "lab", "data"), os.path.join(ROOT, "original", "buletin_testare", "date"))
         if glob.glob(os.path.join(d, "final_test_analysis_*.json")) or glob.glob(os.path.join(d, "validare_finala_analiza_*.json"))),
        os.path.join(ROOT, "english", "lab", "data"))
# file names: the original code (Romanian) or the English code
EN = bool(glob.glob(os.path.join(D, "final_test_analysis_*.json")))
NAME = {"final": "final_test_analysis_*.json", "fir_cache": "fir_validation_cache.json",
        "validare_finala_20261202.json": "final_test_20261202.json",
        "validare_finala_20261202_V2.json": "final_test_20261202_V2.json",
        "validare_finala_20261204_V3.json": "final_test_20261204_V3.json"} if EN else \
       {"final": "validare_finala_analiza_*.json", "fir_cache": "validare_fir_cache.json"}
BANDS = ("0.4-20.0", "0.4-50.0")
AXIS = {"T2": "y", "T3": "y", "T3Y": "x", "T3Z": "z"}


def newest(pattern, pick=None):
    files = sorted(glob.glob(os.path.join(D, pattern)))
    if pick:
        files = [f for f in files if pick(json.load(open(f, encoding="utf-8")))]
    if not files:
        sys.exit(f"missing {pattern} in {D}; run reproduce.py first or use --original")
    return json.load(open(files[-1], encoding="utf-8"))


def final_runs(prog_name):
    """Per-run ratios of a final-test analysis (final-test analysis output) for one progress file."""
    prog_name = NAME.get(prog_name, prog_name)
    an = newest(NAME["final"], lambda d: os.path.basename(d.get("progress", "")) == prog_name)
    out = []
    for name, r in an["runs"].items():
        k = r["kind"]
        if k not in AXIS:
            continue
        i = "xyz".index(AXIS[k])
        out.append({"run": name, "kind": k, **{b: r[b][i]["ratio"] for b in BANDS}})
    return out


def offline_runs():
    """Per-run ratios of the offline FIR check (its cache file): remountings (leave one out) and series."""
    cache = json.load(open(os.path.join(D, NAME["fir_cache"]), encoding="utf-8"))
    motion = {"T2": "y", "T2S": "y", "T3Y-v025": "x", "T3Y-v050": "x"}
    rows = []
    for rec in cache.values():
        m = rec["meta"]; i = "xyz".index(motion.get(m["kind"], "y"))
        rows.append({"set": m["set"], "group": m["group"], "run": m["folder"],
                     **{b: rec[f"fir_{b}"][i]["ratio"] for b in BANDS}})
    return rows


def ci(v):
    v = np.asarray(v, float); n = len(v); m = v.mean(); h = stats.t.ppf(0.975, n - 1) * v.std(ddof=1) / math.sqrt(n)
    return n, m, m - h, m + h


def anova(groups):
    """One-way ANOVA: (s_r, s_L) from lists of values per group (ISO 5725-2)."""
    groups = [np.asarray(g, float) for g in groups if len(g)]
    N = sum(len(g) for g in groups); k = len(groups); grand = np.concatenate(groups).mean()
    msw = sum(((g - g.mean()) ** 2).sum() for g in groups) / (N - k)
    msb = sum(len(g) * (g.mean() - grand) ** 2 for g in groups) / (k - 1)
    n0 = (N - sum(len(g) ** 2 for g in groups) / N) / (k - 1)
    return math.sqrt(msw), math.sqrt(max(0.0, (msb - msw) / n0))


off = offline_runs()
V1 = final_runs("validare_finala_20261202.json"); V2 = final_runs("validare_finala_20261202_V2.json")
V3 = final_runs("validare_finala_20261204_V3.json")
sets = [
    ("Remountings, leave one mounting out", "offline", [r for r in off if r["set"] == "remount"]),
    ("Series of 27 November", "offline", [r for r in off if r["set"] == "series"]),
    ("Final test, V1 and V2", "in the application", V1 + V2),
    ("Final test, V3, horizontal axes", "in the application", [r for r in V3 if r["kind"] != "T3Z"]),
    ("Final test, V3, vertical axis (T3Z)", "in the application", [r for r in V3 if r["kind"] == "T3Z"]),
]
PUBLISHED_10 = [(23, (1.003, .999, 1.007), (1.002, .993, 1.010)), (33, (1.016, 1.014, 1.019), (1.028, 1.023, 1.033)),
                (40, (1.000, .997, 1.003), (1.002, .998, 1.007)), (23, (1.012, 1.006, 1.018), (1.024, 1.019, 1.030)),
                (12, (0.999, .989, 1.008), (1.020, 1.007, 1.034))]
ok = True
print("Table 10. Mean amplitude ratio, 95% t interval (run as the unit)")
print(f"{'Test set':38s} {'Correction':20s} {'Runs':>4s}  {'0.4-20 Hz':22s} {'0.4-50 Hz':22s}")
for (name, corr, rows), pub in zip(sets, PUBLISHED_10):
    cells = []
    for j, b in enumerate(BANDS):
        n, m, lo, hi = ci([r[b] for r in rows]); cells.append(f"{m:.3f} [{lo:.3f}, {hi:.3f}]")
        ok &= n == pub[0] and all(abs(x - y) < 0.0005 + 1e-9 for x, y in zip((m, lo, hi), pub[1 + j]))
    print(f"{name:38s} {corr:20s} {len(rows):4d}  {cells[0]:22s} {cells[1]:22s}")

# Table 11. Type A terms (one-way ANOVA over the mountings):
#   s_r: within a mounting, final test, runs along axis y (T2 and T3), mountings V1 and V2;
#   s_L: between mountings, T2 runs of the five remountings (gains from the other four mountings).
rem_t2 = [r for r in off if r["set"] == "remount" and r["run"].startswith("T2_")]
typeA = {}
for b in BANDS:
    s_r, _ = anova([[r[b] for r in V if r["kind"] in ("T2", "T3")] for V in (V1, V2)])
    _, s_L = anova([[r[b] for r in rem_t2 if r["group"] == g] for g in sorted({r["group"] for r in rem_t2})])
    typeA[b] = (100 * s_r, 100 * s_L)
# Type B bounds a (percent), as derived in Section 4.8 of the article (rectangular, u = a / sqrt(3)):
#   noise floors: RMS bias from the rest floors of both instruments at the smallest reference RMS of the runs;
#   high-pass corner: 0.34 Hz compensation against the 0.40 Hz of the sine runs;
#   rotation: 0.7 deg (V1 against V2) -> sin(0.7 deg) of the cross-axis signal, 0.67 x the signal along the motion.
TYPE_B = {"0.4-20.0": {"noise": 0.51, "hp": 0.19, "rot": 0.84}, "0.4-50.0": {"noise": 2.68, "hp": 0.19, "rot": 0.84}}
PUBLISHED_11 = {"0.4-20.0": (0.76, 0.00, 0.29, 0.11, 0.49, 0.95, 1.9), "0.4-50.0": (1.24, 0.59, 1.54, 0.11, 0.49, 2.13, 4.3)}
print("\nTable 11. Uncertainty budget, one corrected run (relative standard uncertainty, %)")
for b in BANDS:
    s_r, s_L = typeA[b]; u = {k: a / math.sqrt(3) for k, a in TYPE_B[b].items()}
    uc = math.sqrt(s_r ** 2 + s_L ** 2 + u["noise"] ** 2 + u["hp"] ** 2 + u["rot"] ** 2)
    vals = (s_r, s_L, u["noise"], u["hp"], u["rot"], uc, 2 * uc)
    print(f"  {b} Hz: s_r {vals[0]:.2f}  s_L {vals[1]:.2f}  noise {vals[2]:.2f}  HP {vals[3]:.2f}  rotation {vals[4]:.2f}"
          f"  u_c {vals[5]:.2f}  U(k=2) {vals[6]:.1f}")
    ok &= all(abs(round(x, 2 if i < 6 else 1) - p) < 0.011 for i, (x, p) in enumerate(zip(vals, PUBLISHED_11[b])))
print("\nCheck against the published Tables 10 and 11:", "OK" if ok else "DIFFERENT (see above)")
sys.exit(0 if ok else 1)
