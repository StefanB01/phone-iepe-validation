"""Unattended repeat series: every motion test many times, in the same mounting, with no typing.

Started by SERIE_AUTONOMA.cmd. The Kinova login comes from the Windows Credential Manager
(saved once with salveaza_parola_kinova.cmd). Every confirmation is given automatically
(LAB_AUTO=1); before every motion there is a 5 s countdown with beeps, and the STOP
window, any key in the console and the emergency stop stop the arm at any time.
The arm makes the time marks itself (short vertical moves before and after each motion),
because nobody taps the mount. The runs are named T2S, T3S-..., T8S-..., T4S, T0S, so they
stay apart from the protocol runs with remounting. A failed run is repeated once; after
three failed runs in a row, or after STOP, the series ends. Progress:
date\\serie_autonoma_<date>.json (a new start continues from the next run).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "date"
PY = sys.executable
sys.path.insert(0, str(HERE))


def plan(rep):
    def V(*a):
        return [PY, str(HERE / "ruleaza_validare.py"), *a, "--serie"]
    runs = [("T0S_r1", V("T0", "--run", "1", "--durata", "60"))]
    for r in range(1, rep["t2"] + 1):
        runs.append((f"T2S_r{r}", V("T2", "--run", str(r))))
    for v in ("0.025", "0.05", "0.10", "0.20"):
        for r in range(1, rep["t3"] + 1):
            runs.append((f"T3S_v{v}_r{r}", V("T3", "--run", str(r), "--viteza", v)))
    for r in range(1, rep["opriri"] + 1):
        runs.append((f"T3S_opriri_r{r}", V("T3", "--run", str(r), "--opriri")))
    for ax in ("x", "y", "z"):
        for r in range(1, rep["t8"] + 1):
            runs.append((f"T8S_{ax}_r{r}", V("T8", "--run", str(r), "--axa", ax)))
    for r in range(1, rep["t4"] + 1):
        runs.append((f"T4S_r{r}", V("T4", "--run", str(r))))
    runs.append(("T0S_r2", V("T0", "--run", "2", "--durata", "300")))
    return runs


def newest_run_since(t0):
    new = [f for f in DATA.iterdir() if f.is_dir() and (f / "meta.json").exists() and f.stat().st_mtime >= t0 - 5]
    return max(new, key=lambda f: f.stat().st_mtime) if new else None


TILT_MAX_DEG = 0.2


def run_tilt(folder):
    try:
        m = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        return (m.get("phone_tilt") or {}).get("tilt_deg")
    except Exception:
        return None


def level(env):
    """Levelling of the phone in the reference pose; writes a new pozitie_referinta_vN.json."""
    print("\n" + "=" * 78 + "\nNivelarea telefonului in pozitia de referinta " + time.strftime("%H:%M:%S"))
    return subprocess.call([PY, str(HERE / "nivelare_referinta.py")], env=env, cwd=str(HERE))


def beep(f=1500, ms=150):
    try:
        import winsound
        winsound.Beep(f, ms)
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--t2", type=int, default=10, help="rulari T2 (linia din septembrie)")
    ap.add_argument("--t3", type=int, default=5, help="rulari T3 pe fiecare viteza")
    ap.add_argument("--opriri", type=int, default=3, help="rulari T3 cu opriri")
    ap.add_argument("--t8", type=int, default=3, help="rulari T8 pe fiecare axa")
    ap.add_argument("--t4", type=int, default=5, help="rulari T4")
    a = ap.parse_args()
    runs = plan(vars(a))
    DATA.mkdir(exist_ok=True)
    prog_path = DATA / f"serie_autonoma_{time.strftime('%Y%m%d')}.json"
    prog = json.loads(prog_path.read_text(encoding="utf-8")) if prog_path.exists() else {"runs": {}}

    import credentiale
    creds = credentiale.read()
    if not creds:
        print("Nu gasesc autentificarea Kinova in Windows Credential Manager.")
        print("Ruleaza o data salveaza_parola_kinova.cmd, apoi porneste din nou seria.")
        return 2
    env = dict(os.environ, KINOVA_USER=creds[0], KINOVA_PASSWORD=creds[1], LAB_AUTO="1", LAB_GUIDED_AUTO="1",
               LAB_OPERATOR=os.environ.get("LAB_OPERATOR", "SB"), LAB_TEMP=os.environ.get("LAB_TEMP", "22"),
               PYTHONIOENCODING="utf-8")
    excl_f = DATA / "excluse.json"
    excl = json.loads(excl_f.read_text(encoding="utf-8")) if excl_f.exists() else {}

    def needs_run(rid):
        rec = prog["runs"].get(rid, {})
        if rec.get("status") != "ok" or rec.get("folder") in excl:
            return True
        t = run_tilt(DATA / rec["folder"]) if rec.get("folder") else None
        return t is not None and t > TILT_MAX_DEG      # done with a tilted phone: repeat after levelling
    todo = [r for r in runs if needs_run(r[0])]
    total_min = len(todo) * 2.6
    print("=== Serie autonoma: aceleasi probe de mai multe ori, in acelasi montaj ===")
    print(f"{len(todo)} rulari de facut din {len(runs)} (circa {total_min / 60:.1f} ore). Nimic de scris.")
    print("Bratul se misca singur. Fereastra STOP, orice tasta in consola si butonul de urgenta il opresc.")
    print("Pornesc in 15 s; orice tasta acum anuleaza.")
    try:
        import msvcrt
    except ImportError:
        msvcrt = None
    for k in range(15, 0, -1):
        beep(1000 if k > 3 else 1600)
        end = time.monotonic() + 1
        while time.monotonic() < end:
            if msvcrt and msvcrt.kbhit():
                msvcrt.getwch()
                print("Anulat.")
                return 1
            time.sleep(0.05)
    if subprocess.call([PY, str(HERE / "kinova_pose_ref.py"), "pregateste"], env=env, cwd=str(HERE)) != 0:
        print("Bratul nu e gata: seria nu porneste.")
        return 1
    if level(env) != 0:
        print("Nivelarea nu a reusit: seria nu porneste. Vezi date\\nivelare_<ora>.json.")
        return 1
    levellings = 1
    fails_in_row = 0
    for rid, cmd in todo:
        for attempt in (1, 2):
            print("\n" + "=" * 78 + f"\n{rid} (incercarea {attempt}) {time.strftime('%H:%M:%S')}")
            t0 = time.time()
            rc = subprocess.call(cmd, env=env, cwd=str(HERE))
            folder = newest_run_since(t0)
            status = "?"
            if folder:
                status = json.loads((folder / "meta.json").read_text(encoding="utf-8")).get("status", "?")
            rec = {"rc": rc, "folder": folder.name if folder else None, "run_status": status, "attempt": attempt,
                   "time": time.strftime("%H:%M:%S"), "status": "ok" if rc == 0 and status == "complet" else "esuat"}
            prog["runs"][rid] = rec
            prog_path.write_text(json.dumps(prog, indent=2, ensure_ascii=False), encoding="utf-8")
            if "rata" in str(status):
                print("\nRata QuantumX sau a telefonului nu e 300 Hz: seria se opreste. Deschide in catman proiectul"
                      " de 300 Hz (filtru Bessel 50 Hz), apoi porneste din nou seria.")
                return 1
            if "STOP" in str(status) or rc == 130:
                print("\nSTOP apasat: seria se opreste aici. O pornire noua continua de la aceasta rulare.")
                return 1
            tilt = run_tilt(folder) if folder else None
            if rec["status"] == "ok" and tilt is not None and tilt > TILT_MAX_DEG:
                rec["status"] = "inclinat"
                prog_path.write_text(json.dumps(prog, indent=2, ensure_ascii=False), encoding="utf-8")
                print(f"   telefonul e inclinat {tilt:.2f} deg (limita {TILT_MAX_DEG}); nivelez si repet rularea.")
                if levellings >= 3 or level(env) != 0:
                    print("Nivelarea nu mai tine: seria se opreste. Verifica prinderea telefonului.")
                    return 1
                levellings += 1
                continue
            if rec["status"] == "ok":
                fails_in_row = 0
                if folder:
                    subprocess.call([PY, str(HERE / "analiza_validare.py"), "rulare", str(folder)], env=env, cwd=str(HERE))
                break
            print(f"   rularea a esuat ({status}); " + ("o repet o data." if attempt == 1 else "trec mai departe."))
            time.sleep(10)
        if rec["status"] != "ok":
            fails_in_row += 1
            if fails_in_row >= 3:
                print("\nTrei rulari la rand au esuat: seria se opreste. Vezi logger_console.txt din ultimele foldere.")
                return 1
    print("\nSeria e gata. Analiza seriei:")
    subprocess.call([PY, str(HERE / "analiza_validare.py"), "serie"], env=env, cwd=str(HERE))
    done = sum(1 for r in runs if prog["runs"].get(r[0], {}).get("status") == "ok")
    print(f"\nRulari reusite: {done} din {len(runs)}. Progres: {prog_path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
