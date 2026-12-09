"""The whole laboratory day in one place: every calibration and every test, in order.

Started by ZIUA_DE_LABORATOR.cmd. The steps follow the validation protocol. The Kinova
login is asked once and kept only in memory, for the child processes of this window;
it is never written to a file. Progress is saved after every step in
date\\ziua_laborator_<date>.json, so the day can stop and continue from the same step.

During the two calibrations (payload and levelling) the MX840B is recorded too, in
date\\<step>_mx840b_<time>.sqlite3 and .csv; every test run records it in its own folder.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

DATA = HERE / "date"
PY = sys.executable
QX_BIND, QX_PEER = "169.254.38.193", "169.254.191.153"
SENS = "X 1,006  Y 0,989  Z 0,992 mV/(m/s2)  (9,87 / 9,70 / 9,73 mV/g, fisa din 11.02.2026)"

PREP = f"""Pregatire (o data, la inceputul zilei):
  1. Totul pornit de cel putin 10 minute: bratul, MX840B si CX22B, telefonul, laptopul.
  2. Pe CX22B, in catman, proiectul de 300 Hz:
       - canalele MX840B CH1, CH2, CH3 = X, Y, Z; mod IEPE, 4 mA;
       - SENSIBILITATILE INDIVIDUALE ale PCB 356A43 (LW450477): {SENS};
       - TEDS citit o data si comparat cu fisa (noteaza diferenta, daca exista);
       - 300 Hz, filtru Bessel 50 Hz;
       - UDP spre 169.254.38.193, port 15130, 8 Byte Double, transfer la 50 ms;
       - inregistrarea Job pornita (copia de rezerva pe CX22B).
  3. Telefonul: aplicatia la 300 Hz, modul avion, ecranul pornit, nicio alta aplicatie, cablul USB pe traseu.
  4. Referinta in clema, suruburile la pozitia marcata; cablurile fotografiate.
  5. Butonul de oprire de urgenta la indemana; nimeni in raza bratului in timpul miscarii."""

CATMAN_T7 = """Catman pentru T7 (doar pentru proba de lovire):
  - salveaza proiectul ca proiect NOU (de exemplu T7_4800Hz), nu peste cel de 300 Hz;
  - rata 4800 Hz, filtru Bessel 1 kHz (nu 50 Hz), aceleasi sensibilitati individuale;
  - UDP ramane activ spre laptop; porneste achizitia si inregistrarea Job."""

CATMAN_BACK = """Catman inapoi: deschide proiectul de 300 Hz (filtru Bessel 50 Hz, sensibilitatile individuale),
porneste achizitia, UDP si inregistrarea Job."""

REMOUNT = """Remontare completa (montajul {k}):
  1. scoate suportul de pe gripper; scoate telefonul si referinta din suport;
  2. prinde referinta la loc in clema, suruburile la pozitia marcata;
  3. pune telefonul la loc; pune suportul pe gripper; cablurile pe traseul din fotografie.
Scriptul verifica apoi inclinarea telefonului (cel mult 0,2 deg)."""

HOLDER = """T5 si T9 (optionale): doar daca exista suportul printat care tine referinta pe spatele
telefonului, peste accelerometrul lui (fara adeziv). Monteaz-o acum."""


def V(*args):
    return [PY, str(HERE / "ruleaza_validare.py"), *args]


def build_steps():
    s = [
        ("pregatire", "Pregatire: catman cu sensibilitatile individuale, telefon, siguranta", "manual", PREP, False),
        ("sarcina", "Calibrare: masa si centrul de greutate ale suportului cu telefonul (Kinova)",
         "run", [PY, str(HERE / "sarcina_utila.py"), "calibreaza"], True),
        ("nivelare", "Calibrare: nivelarea telefonului si pozitia de referinta noua", "run",
         [PY, str(HERE / "nivelare_referinta.py")], True),
        ("lant", "Verificarea lantului, fara miscare (T0 de 60 s, rularea 0)", "run",
         V("T0", "--run", "0", "--durata", "60"), False),
        ("T0", "T0: repaus 5 min", "run", V("T0", "--run", "1"), False),
        ("catman_T7", "Catman la 4800 Hz pentru T7", "manual", CATMAN_T7, False),
        ("T7", "T7: 20 de lovituri pe suport (rezonanta clemei)", "run", V("T7", "--run", "1"), False),
        ("analiza_T7", "Analiza T7: e clema suficient de rigida?", "analysis", "T7", False),
        ("catman_300", "Catman inapoi la 300 Hz", "manual", CATMAN_BACK, False),
    ]
    for k in range(1, 6):
        s.append((f"remontare_{k}", f"Remontare completa {k}/5", "manual", REMOUNT.format(k=k), False))
        s.append((f"T2_r{k}", f"T2 rularea {k}/5 (linia din septembrie)", "run", V("T2", "--run", str(k)), False))
        if k == 2:
            s.append(("corectie", "Calculul corectiei din T2 rularile 1-2", "analysis", "corectie", False))
    for v in ("0.025", "0.05", "0.10", "0.20"):
        for r in (1, 2):
            s.append((f"T3_v{v}_r{r}", f"T3 linia lunga la {v} m/s, rularea {r}", "run",
                      V("T3", "--run", str(r), "--viteza", v), False))
    s.append(("T3_opriri", "T3 linia lunga cu trei opriri", "run", V("T3", "--run", "1", "--opriri"), False))
    for ax in ("x", "y", "z"):
        s.append((f"T8_{ax}", f"T8 sinus 1-3 Hz pe {ax.upper()}", "run", V("T8", "--run", "1", "--axa", ax), False))
    for r in (1, 2, 3):
        s.append((f"T4_r{r}", f"T4 articulatia 7 +-30 deg, rularea {r}", "run", V("T4", "--run", str(r)), False))
    s.append(("suport_T5", "Optional: referinta pe spatele telefonului", "manual", HOLDER, False))
    for r in (1, 2, 3):
        s.append((f"T5_r{r}", f"T5 (optional) linia T2, rularea {r}", "run", V("T5", "--run", str(r)), False))
    s.append(("T9", "T9 (optional) 30 de lovituri", "run", V("T9", "--run", "1"), False))
    s.append(("validare", "Validarea: corectia aplicata pe rularile 3-5, T3 si T8; criteriile", "analysis",
              "validare", False))
    return s


OPTIONAL = {"suport_T5", "T5_r1", "T5_r2", "T5_r3", "T9"}


class MX840B:
    """Background recording of the MX840B (through the CX22B UDP output) during a calibration step."""

    def __init__(self, name):
        import ruleaza_validare as RV
        import tools.high_rate_logger as H
        self.H, self.RV = H, RV
        self.done = threading.Event()
        stamp = time.strftime("%Y%m%d_%H%M%S")
        self.cap = DATA / f"{name}_mx840b_{stamp}.sqlite3"
        self.sink = open(DATA / f"{name}_mx840b_{stamp}_console.txt", "w", encoding="utf-8")
        args = H.build_parser().parse_args(["--output", str(self.cap), "--disable-phone", "--disable-kinova",
                                            "--quantumx", "--quantumx-bind", QX_BIND, "--quantumx-peer", QX_PEER,
                                            "--quantumx-axes", "x", "y", "z"])
        H.escape_pressed = lambda: self.done.is_set()
        self.real_out, self.real_err = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = RV.Console(self.real_out, self.sink), RV.Console(self.real_err, self.sink)
        self.result = {}
        self.th = threading.Thread(target=lambda: self.result.setdefault("rc", H.run(args)), name="logger",
                                   daemon=True)
        self.th.start()

    def stop(self):
        self.done.set()
        self.th.join(20)
        sys.stdout, sys.stderr = self.real_out, self.real_err
        self.sink.close()
        try:
            from tools.sqlite_capture_to_csv import export_capture
            n = export_capture(self.cap, self.cap.with_suffix(".csv"))
            rates = self.RV.source_rates(self.cap, 0, 2 ** 62).get("quantumx")
            msg = f"{n} randuri" + (f", {rates['rate_hz']:.1f} Hz" if rates else ", FARA date QuantumX")
        except Exception as exc:  # noqa: BLE001
            msg = f"export esuat: {exc}"
        print(f"   MX840B inregistrat: {self.cap.name} ({msg})")
        return msg


def latest(prefix):
    found = sorted(DATA.glob(f"{prefix}_r*_*"), key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--guided-auto", action="store_true",
                        help="advance after successful steps, keeping physical and motion confirmations")
    parser.add_argument("--autonom", action="store_true",
                        help="totul fara intrebari: o singura confirmare la inceput, numaratoare inversa inainte"
                             " de fiecare miscare; doar pasii fizici asteapta o tasta")
    args = parser.parse_args()
    if args.autonom:
        args.guided_auto = True
        os.environ["LAB_AUTO"] = "1"
    import autonom as AU
    DATA.mkdir(exist_ok=True)
    day = time.strftime("%Y%m%d")
    prog_path = DATA / f"ziua_laborator_{day}.json"
    prog = json.loads(prog_path.read_text(encoding="utf-8")) if prog_path.exists() else {"day": day, "steps": {}}
    steps = build_steps()
    print("=== Ziua de laborator: calibrari si probe de validare ===")
    print("Oprirea de urgenta a robotului ramane oprirea principala. Fiecare miscare cere MOVE.")
    print("Te autentifici la brat o singura data; parola ramane doar in memoria acestei ferestre.\n")
    if args.guided_auto:
        operator, temp = "SB", "22"
        print(f"Datele sesiunii: operator {operator}, temperatura {temp} °C.")
    else:
        operator = input("Initialele operatorului: ").strip()
        temp = input("Temperatura camerei acum (C): ").strip()
    if args.autonom:
        print("MOD AUTONOM: toate confirmarile (MOVE, RAPID, START, ABATERE, SETEAZA) se dau automat.")
        print("Inainte de fiecare miscare: 5 s de numaratoare inversa cu semnal sonor. Fereastra STOP,")
        print("orice tasta in consola si butonul de urgenta opresc bratul oricand. Cineva sta langa brat,")
        print("in afara razei lui. Remontarile si schimbarile din catman asteapta o tasta.")
        if input("Scrie AUTONOM pentru a porni ziua in acest mod: ").strip().upper() != "AUTONOM":
            print("Anulat.")
            return 1
    user = input("Utilizator Kinova (din fabrica 'admin'): ").strip()
    password = getpass.getpass("Parola Kinova (nu se afiseaza, nu se salveaza): ")
    env = dict(os.environ, KINOVA_USER=user, KINOVA_PASSWORD=password, LAB_OPERATOR=operator, LAB_TEMP=temp,
               PYTHONIOENCODING="utf-8")
    env["LAB_GUIDED_AUTO"] = "1" if args.guided_auto else "0"
    env["LAB_AUTO"] = "1" if args.autonom else "0"

    def save():
        prog_path.write_text(json.dumps(prog, indent=2, ensure_ascii=False), encoding="utf-8")

    i = next((k for k, st in enumerate(steps) if prog["steps"].get(st[0], {}).get("status") not in ("ok", "sarit")), 0)
    pause_menu = False
    while i < len(steps):
        sid, title, kind, payload, with_mx = steps[i]
        if (args.guided_auto and not pause_menu
                and prog["steps"].get(sid, {}).get("status") in ("ok", "sarit")):
            i += 1
            continue
        print("\n" + "=" * 78)
        done = sum(1 for st in steps if prog["steps"].get(st[0], {}).get("status") == "ok")
        print(f"Pasul {i + 1}/{len(steps)} ({done} facuti): {title}" + ("  [OPTIONAL]" if sid in OPTIONAL else ""))
        if args.autonom and not pause_menu and sid in OPTIONAL:
            print("   [AUTONOM] pas optional, sarit (nu exista suportul pentru referinta pe telefon)")
            choice = "S"
        elif args.guided_auto and not pause_menu and sid not in OPTIONAL and kind != "manual":
            choice = ""
        else:
            choice = input("Enter = fa pasul, S = sari, L = lista, numar = mergi la pasul, Q = iesi: ").strip().upper()
        if choice == "Q":
            break
        if choice == "L":
            for k, st in enumerate(steps, 1):
                print(f"  {k:2d}. [{prog['steps'].get(st[0], {}).get('status', '  ')}] {st[1]}")
            continue
        if choice.isdigit() and 1 <= int(choice) <= len(steps):
            i = int(choice) - 1
            continue
        if choice == "S":
            prog["steps"][sid] = {"status": "sarit", "time": time.strftime("%H:%M:%S")}
            save()
            i += 1
            pause_menu = False
            continue
        rec = {"time": time.strftime("%H:%M:%S")}
        if kind == "manual":
            ok = AU.wait_human(payload)
            rec["status"] = "ok" if ok else "neterminat"
        elif kind == "analysis" and payload in ("corectie", "validare"):
            rc = subprocess.call([PY, str(HERE / "analiza_validare.py"),
                                  "corectie" if payload == "corectie" else "valideaza"], env=env, cwd=str(HERE))
            rec.update(status="ok" if rc == 0 else f"cod {rc}", rc=rc)
        elif kind == "analysis":
            run = latest(payload)
            if not run:
                print("Nu gasesc nicio rulare T7.")
                rec["status"] = "eroare"
            else:
                try:
                    rc = subprocess.call([PY, str(HERE / "analyze_T7.py"), str(run)], env=env)
                except OSError as exc:
                    rc = 1
                    print("Analiza nu a pornit:", exc)
                if rc not in (0, 3):
                    print("Analiza nu a mers pe acest calculator (lipseste numpy?). Rulati-o din folderul:", run)
                rec.update(status="ok" if rc in (0, 3) else f"cod {rc}", rc=rc, folder=run.name,
                           decision={0: "clema acceptata", 3: "banda secundara se taie"}.get(rc, "de analizat"))
        else:
            mx = None
            if with_mx:
                try:
                    mx = MX840B(sid)
                except Exception as exc:  # noqa: BLE001
                    print("   MX840B nu poate fi inregistrat:", exc)
            t_start = time.time()
            try:
                rc = subprocess.call(payload, env=env, cwd=str(HERE))
            except KeyboardInterrupt:
                rc = 130
            if rc == 0 and payload[1].endswith("ruleaza_validare.py"):
                new = [f for f in DATA.iterdir() if f.is_dir() and (f / "meta.json").exists()
                       and f.stat().st_mtime >= t_start - 5]
                if new:
                    folder = max(new, key=lambda f: f.stat().st_mtime)
                    rec["folder"] = folder.name
                    print(f"\n   Verificare rapida: {folder.name}")
                    subprocess.call([PY, str(HERE / "analiza_validare.py"), "rulare", str(folder)], env=env, cwd=str(HERE))
            if mx:
                rec["mx840b"] = mx.stop()
                rec["mx840b_file"] = mx.cap.name
            rec.update(status="ok" if rc == 0 else f"cod {rc}", rc=rc)
        prog["steps"][sid] = rec
        save()
        if rec["status"] == "ok":
            i += 1
            pause_menu = False
        else:
            pause_menu = True
            print(f"Pasul nu s-a terminat ({rec['status']}). Il poti repeta (Enter), sari (S) sau iesi (Q).")
            if args.autonom:
                AU.beep(700, 600)
                AU.beep(700, 600)
                print("   [AUTONOM] ziua asteapta decizia ta pentru acest pas.")
    save()
    ok = [st[1] for st in steps if prog["steps"].get(st[0], {}).get("status") == "ok"]
    print(f"\nFacute: {len(ok)} din {len(steps)} pasi. Progresul: {prog_path.name}; rularile: run_log.csv.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
