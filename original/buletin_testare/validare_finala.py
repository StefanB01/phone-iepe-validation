"""Final validation with the band correction running IN THE PHONE APP (protocol v1.3, step 3).

Started by VALIDARE_FINALA.cmd. One new mounting (not used for the coefficients), then every motion type:
  T0 60 s (reference check), T2 x 3, T3 along X at 0.025, 0.05, 0.10, 0.20 m/s x 3 and with stops x 2,
  T3Y along Y at 0.025 and 0.05 m/s x 3, T8 sine on x, y, z x 2.
Steps before the runs: build and install the app, copy corectie_telefon.json to the phone and check it is there;
the operator remounts the holder (phone out of its case and back, reference out of its clip and back) and presses
a key; arm check, move to the reference pose, levelling. After every run: the reference noise at rest is checked
(stop above 0.03 m/s^2) and the phone tilt (levelling again above 0.2 deg).
At the end: validare_finala_analiza.py (phone corrected by the app against the reference, 7 % rule).
Runs are named T2V, T3V-..., T3YV-..., T8V-..., T0V. Progress: date/validare_finala_<date>.json (a new start
continues from the first run not done; the remounting is asked only once).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = HERE / "date"
PY = sys.executable
sys.path.insert(0, str(HERE))
os.environ["LAB_AUTO"] = "1"
import autonom as AU                                                     # noqa: E402
from serie_autonoma import level, run_tilt, newest_run_since, beep, TILT_MAX_DEG   # noqa: E402
from remontari import (ref_rest_noise, REF_NOISE_MAX, lost_signal, ref_fault,          # noqa: E402
                       handle_interruption)

ADB = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk", "platform-tools", "adb.exe")
PHONE_DIR = "/sdcard/Android/data/ro.catmaneasy.sensor/files"
MOUNT = os.environ.get("LAB_MONTAJ", "V1")
PLAN = os.environ.get("LAB_PLAN", "orizontal")      # "vertical": protocol v1.4, test of the vertical correction (V3)
CORR_FILE = HERE / os.environ.get("LAB_CORECTIE", "corectie_telefon.json")   # copied to the phone as corectie_telefon.json
# LAB_MONTAJ: V1, V2 (2 Dec, remontare dupa problema de pe canalul X), V3 (verticala, protocol v1.4)


def plan():
    def V(*a):
        return [PY, str(HERE / "ruleaza_validare.py"), *a, "--montaj", MOUNT, "--sync", "arm", "--eticheta", "V"]
    runs = [("T0V_r1", V("T0", "--run", "1", "--durata", "60"))]
    if PLAN == "vertical":
        # v1.4b: the final correction file (z new, x and y as in V1/V2) on all axes, in one new mounting (V3).
        # Vertical runs first (if the day ends early, the new z part is complete), then the full V2 set for x and y.
        runs += [(f"T2V_r{r}", V("T2", "--run", str(r))) for r in (1, 2, 3)]
        for v in ("0.025", "0.05", "0.10", "0.20"):
            runs += [(f"T3ZV_v{v}_r{r}", V("T3", "--run", str(r), "--viteza", v, "--linie", "z")) for r in (1, 2, 3)]
        runs += [(f"T8V_z_r{r}", V("T8", "--run", str(r), "--axa", "z")) for r in (1, 2)]
        for v in ("0.025", "0.05", "0.10", "0.20"):
            runs += [(f"T3V_v{v}_r{r}", V("T3", "--run", str(r), "--viteza", v)) for r in (1, 2, 3)]
        runs += [(f"T3V_opriri_r{r}", V("T3", "--run", str(r), "--opriri")) for r in (1, 2)]
        for v in ("0.025", "0.05"):
            runs += [(f"T3YV_v{v}_r{r}", V("T3", "--run", str(r), "--viteza", v, "--linie", "y")) for r in (1, 2, 3)]
        for ax in "xy":
            runs += [(f"T8V_{ax}_r{r}", V("T8", "--run", str(r), "--axa", ax)) for r in (1, 2)]
        return runs
    runs += [(f"T2V_r{r}", V("T2", "--run", str(r))) for r in (1, 2, 3)]
    for v in ("0.025", "0.05", "0.10", "0.20"):
        runs += [(f"T3V_v{v}_r{r}", V("T3", "--run", str(r), "--viteza", v)) for r in (1, 2, 3)]
    runs += [(f"T3V_opriri_r{r}", V("T3", "--run", str(r), "--opriri")) for r in (1, 2)]
    for v in ("0.025", "0.05"):
        runs += [(f"T3YV_v{v}_r{r}", V("T3", "--run", str(r), "--viteza", v, "--linie", "y")) for r in (1, 2, 3)]
    for ax in "xyz":
        runs += [(f"T8V_{ax}_r{r}", V("T8", "--run", str(r), "--axa", ax)) for r in (1, 2)]
    return runs


def adb(*args, check=True):
    exe = ADB if os.path.isfile(ADB) else "adb"
    r = subprocess.run([exe, *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"adb {' '.join(args)}: {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout


def install_app():
    print("\n" + "=" * 78 + "\nConstruiesc si instalez aplicatia cu corectia pe benzi " + time.strftime("%H:%M:%S"))
    android = ROOT / "android"
    if subprocess.call(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                        str(android / "build_native.ps1")], cwd=str(android)) != 0:
        raise RuntimeError("construirea aplicatiei a esuat")
    adb("start-server", check=False)
    adb("install", "-r", str(android / "build" / "manual" / "catman-accelerometer-debug.apk"))
    adb("shell", "mkdir", "-p", PHONE_DIR)
    adb("push", str(CORR_FILE), f"{PHONE_DIR}/corectie_telefon.json")
    listing = adb("shell", "ls", "-l", f"{PHONE_DIR}/corectie_telefon.json")
    size = CORR_FILE.stat().st_size
    if str(size) not in listing:
        raise RuntimeError(f"fisierul de coeficienti nu a ajuns intreg pe telefon: {listing.strip()}")
    print(f"   aplicatia e instalata; coeficientii sunt pe telefon ({size} octeti)")


def corr_samples(folder):
    """Number of band-corrected samples the app sent in this run (0 = the correction did not run)."""
    import sqlite3
    try:
        con = sqlite3.connect((folder / "capture.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)
        n = con.execute("SELECT COUNT(*) FROM samples WHERE source='phone_corr'").fetchone()[0]
        con.close()
        return n
    except Exception:
        return 0


def main():
    DATA.mkdir(exist_ok=True)
    prog_path = DATA / (f"validare_finala_{time.strftime('%Y%m%d')}"
                         + ("" if MOUNT == "V1" else f"_{MOUNT}") + ".json")
    prog = json.loads(prog_path.read_text(encoding="utf-8")) if prog_path.exists() else {"runs": {}, "steps": {}}

    def save():
        prog_path.write_text(json.dumps(prog, indent=2, ensure_ascii=False), encoding="utf-8")

    import credentiale
    creds = credentiale.read()
    if not creds:
        print("Nu gasesc autentificarea Kinova in Windows Credential Manager. Ruleaza salveaza_parola_kinova.cmd.")
        return 2
    env = dict(os.environ, KINOVA_USER=creds[0], KINOVA_PASSWORD=creds[1], LAB_AUTO="1", LAB_GUIDED_AUTO="1",
               LAB_OPERATOR=os.environ.get("LAB_OPERATOR", "SB"), LAB_TEMP=os.environ.get("LAB_TEMP", "22"),
               PYTHONIOENCODING="utf-8")
    runs = plan()
    only = [x for x in os.environ.get("LAB_DOAR", "").split(",") if x]
    todo = [r for r in runs if prog["runs"].get(r[0], {}).get("status") != "ok"
            and (not only or any(r[0].startswith(o) for o in only))]
    print("=== Validarea finala: telefonul corecteaza singur datele, comparat cu referinta ===")
    print(f"{len(todo)} rulari de facut din {len(runs)} (circa {len(todo) * 2.4:.0f} min, fara remontare).")
    print("Bratul se misca singur. Fereastra STOP, orice tasta in consola si butonul de urgenta il opresc.")

    if not prog["steps"].get("app"):
        try:
            install_app()
        except Exception as exc:
            print(f"\nAplicatia nu s-a putut pregati: {exc}\nNimic nu s-a miscat. Verifica telefonul (USB, deblocat).")
            return 1
        prog["steps"]["app"] = time.strftime("%H:%M:%S")
        save()
    if not prog["steps"].get("remount"):
        AU.wait_human("REMONTARE NOUA (montajul de validare, nefolosit la coeficienti):\n"
                      "  1. scoate suportul de pe gripper;\n"
                      "  2. scoate telefonul din husa si referinta din clema;\n"
                      "  3. pune referinta inapoi in clema, pana la capat, cu Y in sus si cablul pe aceeasi parte;\n"
                      "  4. pune telefonul inapoi in husa (ecran pornit, mod avion, cablul USB legat);\n"
                      "  5. monteaza suportul pe gripper, cablurile pe traseul din fotografie, fara sa fie intinse;\n"
                      "  6. catman pe CX22B in achizitie (300 Hz, Bessel 50 Hz, UDP spre laptop).\n"
                      "Departeaza-te de brat, apoi apasa o tasta.")
        prog["steps"]["remount"] = time.strftime("%H:%M:%S")
        save()

    print("\n" + "#" * 78 + f"\nPregatirea bratului {time.strftime('%H:%M:%S')}")
    if subprocess.call([PY, str(HERE / "kinova_pose_ref.py"), "pregateste"], env=env, cwd=str(HERE)) != 0:
        print("Bratul nu e gata: ma opresc. O pornire noua continua de aici.")
        return 1
    if subprocess.call([PY, str(HERE / "kinova_pose_ref.py"), "du-te"], env=env, cwd=str(HERE)) != 0:
        print("Bratul nu a ajuns in pozitia de referinta: ma opresc.")
        return 1
    if level(env) != 0:
        print("Nivelarea nu a reusit: ma opresc. Verifica prinderea telefonului.")
        return 1
    levellings, fails_in_row = 1, 0
    signal_losses = 0
    for rid, cmd in todo:
        for attempt in (1, 2, 3):
            print("\n" + "=" * 78 + f"\n{rid} (incercarea {attempt}) {time.strftime('%H:%M:%S')}")
            t0 = time.time()
            rc = subprocess.call(cmd, env=env, cwd=str(HERE))
            folder = newest_run_since(t0)
            status = json.loads((folder / "meta.json").read_text(encoding="utf-8")).get("status", "?") if folder else "?"
            rec = {"rc": rc, "folder": folder.name if folder else None, "run_status": status, "attempt": attempt,
                   "time": time.strftime("%H:%M:%S"), "status": "ok" if rc == 0 and status == "complet" else "esuat"}
            prog["runs"][rid] = rec
            save()
            if lost_signal(status) or ref_fault(status):
                rec["status"] = "defect_referinta" if ref_fault(status) else "semnal_pierdut"
                save()
                signal_losses += 1
                if not handle_interruption(status, env, signal_losses):
                    return 1
                print(f"   repet {rid} de la inceput.")
                continue
            if "rata" in str(status) or "STOP" in str(status) or rc == 130:
                print("\nSTOP sau rata gresita: ma opresc. O pornire noua continua de la aceasta rulare.")
                return 1
            if rec["status"] == "ok":
                noise = ref_rest_noise(folder)
                end_noise = ref_rest_noise(folder, "end")
                if noise is not None and end_noise is not None and max(end_noise) > max(noise):
                    noise = end_noise                  # a fault that started during the run shows in the final rest
                skip = [c for c in "XYZ" if c in os.environ.get("LAB_REF_SKIP", "").upper()]
                if noise is not None and skip:
                    noise = [v for v, c in zip(noise, "XYZ") if c not in skip]   # channel known faulty, logged
                if noise is not None and max(noise) > REF_NOISE_MAX:
                    rec["status"] = "zgomot_referinta"; rec["ref_rest_rms"] = noise; save()
                    print(f"\nZGOMOT PE REFERINTA in repaus: CH1 {noise[0]:.4f}, CH2 {noise[1]:.4f}, CH3 {noise[2]:.4f}"
                          f" m/s^2 (limita {REF_NOISE_MAX}).")
                    signal_losses += 1
                    if not handle_interruption("zgomot_referinta", env, signal_losses):
                        return 1
                    print(f"   repet {rid} de la inceput.")
                    continue
                n_corr = corr_samples(folder)
                rec["phone_corr_samples"] = n_corr; save()
                if n_corr == 0:
                    print("\nAplicatia nu a trimis date corectate (Correction: OFF?). Ma opresc: verifica pe ecranul"
                          " telefonului randul Correction si fisierul corectie_telefon.json.")
                    return 1
                tilt = run_tilt(folder)
                if tilt is not None and tilt > TILT_MAX_DEG:
                    rec["status"] = "inclinat"; save()
                    print(f"   telefonul e inclinat {tilt:.2f} deg; nivelez si repet.")
                    if levellings >= 3 or level(env) != 0:
                        print("Nivelarea nu mai tine: ma opresc.")
                        return 1
                    levellings += 1
                    continue
                fails_in_row = 0
                break
            print(f"   rularea a esuat ({status}); " + ("o repet." if attempt < 2 else "trec mai departe."))
            if attempt >= 2:
                break
            time.sleep(10)
        if prog["runs"][rid]["status"] != "ok":
            fails_in_row += 1
            if fails_in_row >= 2:
                print("\nDoua rulari la rand au esuat: ma opresc.")
                return 1
    done = sum(1 for r in runs if prog["runs"].get(r[0], {}).get("status") == "ok")
    print(f"\nRulari reusite: {done} din {len(runs)}. Analiza:")
    subprocess.call([PY, str(HERE / "validare_finala_analiza.py")], env=env, cwd=str(HERE))
    for _ in range(3):
        beep(1200, 200)
    return 0


if __name__ == "__main__":
    sys.exit(main())
