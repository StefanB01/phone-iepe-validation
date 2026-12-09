"""Re-run the whole analysis of the article from the raw records and compare every output with the
original results in expected_results/.

  python reproduce.py                      English code (english/), all steps
  python reproduce.py --version original   the code as it ran in the lab (original/, Romanian names)
  python reproduce.py --restart            forget the finished steps of this version and start again
  python reproduce.py --only S             run one group: lab, article, september, july, compare

Needs the raw records in original/buletin_testare/date (python unpack_data.py, see README, "Data").
Both versions read the same raw records. Run time: 20 to 40 minutes per version. A finished step is not
repeated when the script is started again. Files under version control are not changed: the step that
rewrites a coefficient file (phone corrector "build") works on a copy and restores the original.
Results: reproduced/<version>/REPORT.md (one line per check) and the new output files next to the scripts.

The English version writes its outputs with English file names and keys. The comparison with
expected_results/ (written by the original code) goes leaf by leaf in the same order: numbers must be
equal; text leaves that differ only because of the translation are counted and shown, not failed.
"""
from __future__ import annotations

import csv
import json
import math
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION = sys.argv[sys.argv.index("--version") + 1] if "--version" in sys.argv else "english"
if VERSION not in ("english", "original"):
    sys.exit("--version must be english or original")
RAW = ROOT / "original" / "buletin_testare" / "date"            # recorded run folders (both versions)
EXP = ROOT / "expected_results"
OUT = ROOT / "reproduced" / VERSION
STATE = OUT / "state.json"
ENV = dict(os.environ, MPLBACKEND="Agg", PYTHONIOENCODING="utf-8", PYTHONUTF8="1")

# Names of the scripts, inputs and outputs in each version. Keys: the role; the expected_results/ names are the
# original ones (Romanian), because the original code wrote them.
NAMES = {
    "original": dict(
        lab=ROOT / "original" / "buletin_testare", data="date", until="complet",
        article="analiza_articol", corrector="corector_telefon", fir="validare_fir", results="rezultate_articol",
        figures="figuri_articol", final="validare_finala_analiza", vertical="corectie_verticala",
        vfig="figura_calibrare_verticala", vfig_done="Figura:", sine="sinus_calitate", t4="t4_brat_parghie",
        t4_out="t4_parghie", t4e="t4_efect_validare", pair="imperechere", ratio="amplitudine_nativa",
        corr_file="corectie_telefon.json", corr_vertical="corectie_telefon_verticala.json", corr_env="LAB_CORECTIE",
        res_comp="results_ref_hp_compensat.json", res_raw="results_ref_brut.json", old_suffix="_vechi.json",
        progress={"V1": "validare_finala_20261202.json", "V2": "validare_finala_20261202_V2.json",
                  "V3": "validare_finala_20261204_V3.json", "vertical": "remontari_verticala_20261204.json"},
        july=("metrici_acord_validare.csv", "corelatii_pearson.csv", "coerenta_spectrala_validare.csv")),
    "english": dict(
        lab=ROOT / "english" / "lab", data="data", until="complete",
        article="article_analysis", corrector="phone_corrector", fir="fir_validation", results="article_results",
        figures="article_figures", final="final_test_analysis", vertical="vertical_correction",
        vfig="vertical_calibration_figure", vfig_done="Figure:", sine="sine_quality", t4="t4_lever_arm",
        t4_out="t4_lever_arm", t4e="t4_rotation_effect", pair="pairing_check", ratio="ratio_without_pairing",
        corr_file="phone_correction.json", corr_vertical="phone_correction_vertical.json", corr_env="LAB_CORRECTION",
        res_comp="results_ref_hp_compensated.json", res_raw="results_ref_raw.json", old_suffix="_old.json",
        progress={"V1": "final_test_20261202.json", "V2": "final_test_20261202_V2.json",
                  "V3": "final_test_20261204_V3.json", "vertical": "remountings_vertical_20261204.json"},
        july=("validation_agreement_metrics.csv", "pearson_correlations.csv", "validation_spectral_coherence.csv")),
}
N = NAMES[VERSION]
LAB = N["lab"]
DATA = LAB / N["data"]
TOOLS = ROOT / VERSION / "tools"
ORIG_FINAL = {"V1": "validare_finala_analiza_20261202_195024.json", "V2": "validare_finala_analiza_20261202_195214.json",
              "V3": "validare_finala_analiza_20261204_162606.json"}
T7_RUN = "T7_r1_20261127_161145"


# ----------------------------------------------------------------------------------------------- helpers
def load_state():
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"done": {}, "map": {}}


def save_state(st):
    OUT.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, indent=1), encoding="utf-8")
    (OUT / "input_map.json").write_text(json.dumps(st["map"], indent=1), encoding="utf-8")


def run(args, cwd, env=None, until=None, repeat=60, ok_codes=(0,)):
    """Run a script; with `until`, repeat it until that text appears (the long extraction steps stop and resume)."""
    for i in range(repeat):
        t0 = time.time()
        p = subprocess.run([sys.executable] + [str(a) for a in args], cwd=cwd, env=env or ENV,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-3:])
        print(f"      {Path(str(args[0])).name} {' '.join(map(str, args[1:]))}  ({time.time() - t0:.0f} s)")
        if p.returncode not in ok_codes:
            raise RuntimeError(f"{args[0]} failed (exit {p.returncode}):\n{p.stdout[-2000:]}\n{p.stderr[-2000:]}")
        if until is None or until in p.stdout:
            return p.stdout
        print("        " + tail.splitlines()[-1] if tail else "")
    raise RuntimeError(f"{args[0]}: '{until}' not reached after {repeat} calls")


def py(name):
    return f"{N[name]}.py"


def new_files(before, pattern):
    return sorted(set(DATA.glob(pattern)) - before, key=lambda p: p.stat().st_mtime)


def step(st, name, fn):
    if st["done"].get(name):
        print(f"[done before] {name}")
        return
    print(f"[run] {name}")
    t0 = time.time()
    fn(st)
    st["done"][name] = round(time.time() - t0, 1)
    save_state(st)


# ----------------------------------------------------------------------------------------------- lab steps
def s_extract(st):
    run([py("article"), "extract"], LAB, until=N["until"])


def s_analyse(st):
    before = set(DATA.glob(f"{N['article']}_*"))
    run([py("article"), "analyse"], LAB)
    st["map"]["analiza_articol_20261201_163340"] = str(new_files(before, f"{N['article']}_*")[-1])


def s_build(st):
    """The phone corrector "build" rewrites the coefficient file of the app: run it on a copy and keep the
    rebuilt file in reproduced/<version>/. The backup file that "build" makes next to it is moved there too."""
    orig = LAB / N["corr_file"]; keep = OUT / "coefficients.original.json"
    shutil.copy2(orig, keep)
    before = set(LAB.glob("*" + N["old_suffix"]))
    try:
        run([py("corrector"), "build", Path(st["map"]["analiza_articol_20261201_163340"]) / N["res_comp"]], LAB)
        shutil.copy2(orig, OUT / "coefficients.rebuilt.json")
    finally:
        shutil.copy2(keep, orig)
        for f in set(LAB.glob("*" + N["old_suffix"])) - before:
            shutil.move(str(f), str(OUT / f.name))


def s_fir(st):
    run([py("fir"), "run"], LAB, until=N["until"])
    before = set(DATA.glob(f"{N['fir']}_2*.json"))
    run([py("fir"), "report"], LAB)
    st["map"]["validare_fir_20261201_163433.json"] = str(new_files(before, f"{N['fir']}_2*.json")[-1])
    st["map"]["validare_fir_cache.json"] = str(DATA / f"{N['fir']}_cache.json")


def s_tables_figs(st):
    (LAB / N["figures"]).mkdir(exist_ok=True)
    run([py("results")], LAB)
    run([py("figures")], LAB)


def s_final(tag, vertical=False):
    def f(st):
        env = dict(ENV, **{N["corr_env"]: N["corr_vertical"]}) if vertical else None
        before = set(DATA.glob(f"{N['final']}_*.json"))
        run([py("final"), f"{N['data']}/{N['progress'][tag]}"], LAB, env=env)
        st["map"][ORIG_FINAL[tag]] = str(new_files(before, f"{N['final']}_*.json")[-1])
    return f


def s_vertical(st):
    before = set(DATA.glob(f"{N['vertical']}_*.json"))
    run([py("vertical"), f"{N['data']}/{N['progress']['vertical']}"], LAB)       # report only, the file is not rewritten
    st["map"]["corectie_verticala_20261204_124016.json"] = str(new_files(before, f"{N['vertical']}_*.json")[-1])


def s_vertical_figure(st):
    run([py("vfig")], LAB, until=N["vfig_done"])
    st["map"]["figura_calibrare_verticala_cache.json"] = str(DATA / f"{N['vfig']}_cache.json")


def s_checks(st):
    v1 = Path(st["map"][ORIG_FINAL["V1"]]).name; v2 = Path(st["map"][ORIG_FINAL["V2"]]).name
    run([py("sine"), v2], LAB)
    st["map"]["sinus_calitate_V2.json"] = str(DATA / f"{N['sine']}_V2.json")
    run([py("t4")], LAB)
    st["map"]["t4_parghie.json"] = str(DATA / f"{N['t4_out']}.json")
    for tag, f in (("V1", v1), ("V2", v2)):
        run([py("t4e"), f], LAB)
        shutil.copy2(DATA / f"{N['t4e']}.json", DATA / f"{N['t4e']}_{tag}.json")
        st["map"][f"t4_efect_validare_{tag}.json"] = str(DATA / f"{N['t4e']}_{tag}.json")
    run([py("pair"), v2], LAB)
    st["map"]["imperechere.json"] = str(DATA / f"{N['pair']}.json")
    for tag, f in (("V1", v1), ("V2", v2)):
        run([py("ratio"), f], LAB)
        st["map"][f"amplitudine_nativa_{Path(ORIG_FINAL[tag]).stem}.json"] = str(DATA / f"{N['ratio']}_{Path(f).stem}.json")
    run(["analyze_T7.py", RAW / T7_RUN], LAB, ok_codes=(0, 3))   # exit 3: its first-resonance rule is not met on all axes (reported in the article)
    t7 = (RAW if VERSION == "original" else DATA) / T7_RUN      # the English version writes to lab/data/<run>
    st["map"][f"{T7_RUN}/results_T7.json"] = str(t7 / "results_T7.json")


# ----------------------------------------------------------------------------------------------- other groups
def s_article(st):
    env = dict(ENV, REPRODUCED_MAP=str(OUT / "input_map.json"), REPRODUCED_DATA=str(DATA))
    for s in ("tables_10_11.py", "fig11_final_V1V2.py", "fig12_fig13.py", "fig14_fig15.py"):
        out = run([ROOT / "article" / s], ROOT, env=env)
        if s == "tables_10_11.py":
            (OUT / "tables_10_11.txt").write_text(out, encoding="utf-8")


def s_september(st):
    d = ROOT / "september_2026"
    (d / "out").mkdir(exist_ok=True); (d / "fig").mkdir(exist_ok=True)
    for s in ("make_data_pkl.py", "agree.py", "restnoise.py", "notch_check.py", "sensitivity.py", "bootstrap.py",
              "phase_slope_v8.py", "numbers_v8.py", "figures.py"):
        run([s], d)


def s_july(st):
    o = OUT / "july_2026"; o.mkdir(parents=True, exist_ok=True)
    run([TOOLS / "align_correlate_accelerometers.py", "--input-dir", ROOT / "july_2026" / "data", "--output-dir", o], ROOT)


# ----------------------------------------------------------------------------------------------- comparison
# Text and provenance fields. "summary" is the printed text of the final-test analysis: the version used for the
# article adds one line (the check of the application output against the offline filter) that V1 and V2 did not have.
IGNORE = {"created", "time", "generated", "version", "source", "progress", "coefficients", "sources", "summary"}


def cmp_json(a, b, rtol=1e-9, atol=1e-12):
    """Compare two JSON trees leaf by leaf. Returns (leaves, differences, text leaves that differ).
    Same keys: matched by name (keys only in b are allowed). Other keys (the English outputs): matched by position,
    so the number of keys must be the same. Numbers and booleans must be equal; in the English version a text leaf
    may differ (translated words), in the original version it may not."""
    diffs, text, n = [], [], [0]

    def w(x, y, p):
        if isinstance(x, dict):
            if not isinstance(y, dict):
                diffs.append(p); return
            if set(x) <= set(y):
                pairs = [(k, k) for k in x]
            elif len(x) == len(y):
                pairs = list(zip(x, y))
            else:
                diffs.append(p + f" (keys: {len(x)} -> {len(y)})"); return
            for k, k2 in pairs:
                if k in IGNORE or k2 in IGNORE:
                    continue
                w(x[k], y[k2], p + "/" + k)
        elif isinstance(x, list):
            if not isinstance(y, list) or len(x) != len(y):
                diffs.append(p + " (length)"); return
            for i, (u, v) in enumerate(zip(x, y)):
                w(u, v, f"{p}[{i}]")
        elif isinstance(x, (int, float)) and not isinstance(x, bool) and isinstance(y, (int, float)) and not isinstance(y, bool):
            n[0] += 1
            if not (math.isnan(x) and math.isnan(y)) and abs(x - y) > atol + rtol * abs(x):
                diffs.append(f"{p}: {x} -> {y}")
        else:
            n[0] += 1
            if x != y:
                if isinstance(x, str) and isinstance(y, str) and VERSION == "english":
                    text.append(f"{p}: {x[:30]} -> {y[:30]}")
                else:
                    diffs.append(f"{p}: {str(x)[:40]} -> {str(y)[:40]}")
    w(a, b, "")
    return n[0], diffs, text


def cmp_csv(a, b, tol=1e-9):
    ra = list(csv.reader(open(a, encoding="utf-8-sig"))); rb = list(csv.reader(open(b, encoding="utf-8-sig")))
    if len(ra) != len(rb):
        return 0, ["row count"], []
    n, d, text = 0, [], []
    for i, (x, y) in enumerate(zip(ra, rb)):
        if len(x) != len(y):
            d.append(f"row {i}: column count"); continue
        for u, v in zip(x, y):
            n += 1
            try:
                if abs(float(u) - float(v)) > tol * max(1.0, abs(float(u))):
                    d.append(f"row {i}: {u} -> {v}")
            except ValueError:
                if u != v:
                    (text if VERSION == "english" else d).append(f"row {i}: {u} -> {v}")
    return n, d, text


def s_compare(st):
    m = st["map"]; lines = ["# Reproduction report", "",
                            f"Version: {VERSION}. Python {sys.version.split()[0]}, {time.strftime('%Y-%m-%d %H:%M')}", "",
                            "| Check | Original file | Leaves | Result |", "|---|---|---|---|"]
    ok_all = True

    def add(label, orig, new, kind="json"):
        nonlocal ok_all
        if not new or not Path(new).exists():
            lines.append(f"| {label} | {orig} | - | MISSING |"); ok_all = False; return
        if kind == "json":
            n, d, t = cmp_json(json.load(open(EXP / orig, encoding="utf-8")), json.load(open(new, encoding="utf-8")))
        else:
            n, d, t = cmp_csv(EXP / orig, new)
        ok_all &= not d
        res = "same" if not d else "DIFFERENT: " + "; ".join(d[:3])
        if t and not d:
            res += f" (numbers same; {len(t)} translated text leaves)"
        lines.append(f"| {label} | {orig} | {n} | {res} |")

    a = "analysis/"
    for t, new in (("ref_hp_compensat", N["res_comp"]), ("ref_brut", N["res_raw"])):
        add(f"Band gains and offline checks ({t}), Tables 7-8", a + f"analiza_articol_20261201_163340/results_{t}.json",
            Path(m["analiza_articol_20261201_163340"]) / new if "analiza_articol_20261201_163340" in m else None)
    # coefficient file: taps of the rebuilt file against the file loaded in the phone
    reb = json.load(open(OUT / "coefficients.rebuilt.json")); org = json.load(open(LAB / N["corr_file"]))
    same = reb["taps"] == org["taps"] and reb["gains"] == org["gains"]
    ok_all &= same
    rel = (LAB / N["corr_file"]).relative_to(ROOT).as_posix()
    lines.append(f"| FIR taps of the correction (phone app file) | {rel} | {len(org['taps']) * len(org['taps'][0])} | {'same' if same else 'DIFFERENT'} |")
    add("Offline FIR check, remountings and series", a + "validare_fir_20261201_163433.json", m.get("validare_fir_20261201_163433.json"))
    for tag, label in (("V1", "Final test V1, Tables 9-10"), ("V2", "Final test V2, Tables 9-10, 12"), ("V3", "Final test V3, Table 14")):
        add(label, a + ORIG_FINAL[tag], m.get(ORIG_FINAL[tag]))
    add("Vertical calibration, Table 13", a + "corectie_verticala_20261204_124016.json", m.get("corectie_verticala_20261204_124016.json"))
    # z taps rebuilt from the new vertical gains
    sys.path.insert(0, str(LAB))
    import importlib
    import numpy as np
    C = importlib.import_module(N["corrector"])
    vrep = json.load(open(m["corectie_verticala_20261204_124016.json"]))
    G = np.array(vrep.get("G_new", vrep.get("G_nou")), float)
    vert = json.load(open(LAB / N["corr_vertical"]))
    same = bool(np.array_equal(C.design(C.fill_gains(G))[2], np.array(vert["taps"])[2]))
    ok_all &= same
    rel = (LAB / N["corr_vertical"]).relative_to(ROOT).as_posix()
    lines.append(f"| FIR taps, axis z, after the vertical calibration | {rel} | {len(vert['taps'][2])} | {'same' if same else 'DIFFERENT'} |")
    add("Figure 14 data (vertical calibration)", a + "figura_calibrare_verticala_cache.json", m.get("figura_calibrare_verticala_cache.json"))
    add("Sine quality, Table 12", a + "sinus_calitate_V2.json", m.get("sinus_calitate_V2.json"))
    add("Lever arm phone-reference (T4)", a + "t4_parghie.json", m.get("t4_parghie.json"))
    add("Rotation effect V1", a + "t4_efect_validare_V1.json", m.get("t4_efect_validare_V1.json"))
    add("Rotation effect V2", a + "t4_efect_validare_V2.json", m.get("t4_efect_validare_V2.json"))
    add("Pairing check", a + "imperechere.json", m.get("imperechere.json"))
    for tag in ("V1", "V2"):
        k = f"amplitudine_nativa_{Path(ORIG_FINAL[tag]).stem}.json"
        add(f"Ratio without pairing, {tag}", a + k, m.get(k))
    add("Clamp resonance (T7)", a + f"{T7_RUN}/results_T7.json", m.get(f"{T7_RUN}/results_T7.json"))
    t = (OUT / "tables_10_11.txt").read_text(encoding="utf-8") if (OUT / "tables_10_11.txt").exists() else ""
    ok = "Check against the published Tables 10 and 11: OK" in t; ok_all &= ok
    lines.append(f"| Tables 10 and 11 (article/tables_10_11.py) | published values | - | {'same' if ok else 'DIFFERENT'} |")
    s = ROOT / "september_2026" / "out"; e = "september_2026/"
    for f, label in (("agreement_v2.json", "Development session, Table 5"), ("restnoise.json", "Noise floors and coherence, Table 4"),
                     ("notch_check.json", "Notch check"), ("sensitivity.json", "General linear map check"),
                     ("phase_slope_v8.json", "Phase-slope delay, Table 3"), ("numbers_v8.json", "C_b, FIR gain, stiffness")):
        add(label, e + f, s / f)
    for f, g in zip(NAMES["original"]["july"], N["july"]):
        add(f"First trial (15 July), Table 6: {g}", "july_2026/" + f, OUT / "july_2026" / g, kind="csv")
    figs = f"{LAB.relative_to(ROOT).as_posix()}/{N['figures']}"
    lines += ["", "Result: " + ("ALL CHECKS PASSED" if ok_all else "SOME CHECKS DIFFER (see the table)"), "",
              f"Figures: {figs} (Figures 7-10), article/out (Figures 11-15),",
              "september_2026/fig (Figures 2-5). Compare them with expected_results/figures."]
    (OUT / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return ok_all


GROUPS = {
    "lab": [("extract", s_extract), ("analyse", s_analyse), ("build", s_build), ("fir", s_fir),
            ("tables_figs", s_tables_figs), ("final_V1", s_final("V1")), ("final_V2", s_final("V2")),
            ("final_V3", s_final("V3", vertical=True)), ("vertical", s_vertical), ("vertical_figure", s_vertical_figure),
            ("checks", s_checks)],
    "article": [("article", s_article)],
    "september": [("september", s_september)],
    "july": [("july", s_july)],
}


def main():
    if "--restart" in sys.argv and STATE.exists():
        STATE.unlink()
    runs = [p for p in RAW.iterdir() if p.is_dir()] if RAW.exists() else []
    if len(runs) < 190:
        sys.exit(f"Only {len(runs)} run folders in {RAW}. Unpack the data archives first: python unpack_data.py")
    OUT.mkdir(parents=True, exist_ok=True)
    print(f"Version: {VERSION} ({LAB.relative_to(ROOT).as_posix()})")
    st = load_state()
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    for g, steps in GROUPS.items():
        if only and only != g:
            continue
        for name, fn in steps:
            step(st, name, fn)
    if only in (None, "compare"):
        sys.exit(0 if s_compare(st) else 1)


if __name__ == "__main__":
    main()
