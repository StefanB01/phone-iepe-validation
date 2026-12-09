"""Remounting series (protocol v1.3): N mountings of the phone holder, the same short test set on each.

Started by REMONTARI.cmd. Mounting 1 is the mounting already on the gripper when the script starts.
For every mounting: arm check (faults cleared), levelling of the phone in the reference pose,
T2 x 3 (September line along X, 0.05 m/s) and T3Y at 0.025 and 0.05 m/s (line along base Y, so the
lateral axis gets its own motion). The arm makes the time marks (sync moves). Between two mountings
the script waits for one key: the operator remounts the holder, then presses any key.
Every confirmation is automatic (LAB_AUTO=1); there is a 5 s countdown with beeps before every motion,
and the STOP window, any key in the console and the emergency stop stop the arm at any time.
Progress: date\\remontari_<date>.json; a new start continues from the first run not done.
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
os.environ["LAB_AUTO"] = "1"
import autonom as AU                                    # noqa: E402
from serie_autonoma import level, run_tilt, newest_run_since, beep, TILT_MAX_DEG   # noqa: E402


REF_NOISE_MAX = 0.03     # m/s^2 RMS, 0.4-20 Hz, reference at rest in the first rest of a run (normal: about 0.009)


def ref_rest_noise(folder, where="start"):
    """Reference noise at rest per channel: 3-15 s after the start (before any motion) or, with where="end", in the
    last 15 s (final rest); RMS of the quietest 5 s window there; None if not readable."""
    try:
        import numpy as np
        import analiza_validare as A
        run = A.load_run(folder)
        t, a = run["quantumx"]["t"], run["quantumx"]["a"]
        tu, au = A.uniform(t, a, 300.0)
        # filter ONLY the first 20 s (rest), so a later event in the run cannot leak into the rest window
        seg = tu < tu[0] + 20 if where == "start" else tu > tu[-1] - 20
        tu, au = tu[seg], au[seg]
        m = (tu > tu[0] + 3) & (tu < tu[0] + 15) if where == "start" else (tu > tu[0] + 3) & (tu < tu[-1] - 1)
        fa = A.filt(au, 300.0, (0.4, 20.0))
        # quietest 5 s window inside the rest segment: a sync tap or the arm settling (T8 ends with a sync only
        # ~8 s before the end) is motion, not noise; a real channel fault raises every window, so it still shows
        idx = np.flatnonzero(m)
        win, step = 1500, 300
        if len(idx) <= win:
            rms = [float(v) for v in np.sqrt((fa[m] ** 2).mean(0))]
        else:
            cand = [np.sqrt((fa[idx[i:i + win]] ** 2).mean(0)) for i in range(0, len(idx) - win + 1, step)]
            rms = [float(v) for v in np.min(np.array(cand), axis=0)]
        # a raw mean far from the IEPE bias (healthy: within +-1.5 m/s^2) is a cable or sensor fault even when quiet
        return [r if abs(mu) <= 10.0 else 99.0 for r, mu in zip(rms, au[m].mean(0))]
    except Exception as exc:
        print(f"   (nu am putut verifica zgomotul referintei: {exc})")
        return None


SIGNAL_WAIT_S = 600      # after a lost signal: wait at most 10 min for the phone and the QuantumX to come back
SIGNAL_RETRIES = 3       # lost signals in one series before the series ends


def lost_signal(status):
    return "semnal pierdut" in str(status) or "surse lipsa" in str(status)


def wait_for_signal(env):
    """No motion. Checks the arm state, the QuantumX stream and the phone (verifica_conexiuni.py) every 20 s until
    all three are back or SIGNAL_WAIT_S passes. True when the signal is back."""
    print("\nSemnal pierdut: bratul e oprit. Verifica catman (achizitie pornita), telefonul pe USB si aplicatia.")
    print(f"Verific legaturile la fiecare 20 s, cel mult {SIGNAL_WAIT_S // 60} min; bratul nu se misca.")
    end = time.monotonic() + SIGNAL_WAIT_S
    while time.monotonic() < end:
        for _ in range(3):
            beep(900, 300)
        if subprocess.call([PY, str(HERE / "verifica_conexiuni.py")], env=env, cwd=str(HERE)) == 0:
            print("Semnalul a revenit.")
            return True
        print("Semnalul nu a revenit; verific din nou in 20 s.")
        time.sleep(20)
    return False


REF_WAIT_S = 1200        # after a fault of the reference: wait at most 20 min for a fix (connector, QuantumX restart)


def ref_fault(status):
    return "defect referinta" in str(status) or "zgomot_referinta" in str(status)


def wait_for_reference(env):
    """No motion. A reference channel had a fault (offset jump, spikes or noise at rest). Checks every 20 s
    (verifica_conexiuni.py: QuantumX means within +-10 m/s^2 and raw SD below 0.15 m/s^2 at rest, arm and phone
    ready); two good checks in a row are needed. True when the reference is healthy again."""
    print("\nDEFECT PE REFERINTA: bratul e oprit. Strange piulita mufei senzorului, verifica traseul cablului pe firul X;")
    print("daca valorile raman deplasate (de exemplu +180 m/s^2) sau zgomotoase, reporneste QuantumX din catman.")
    print(f"Verific referinta la fiecare 20 s, cel mult {REF_WAIT_S // 60} min; bratul nu se misca.")
    end, good = time.monotonic() + REF_WAIT_S, 0
    while time.monotonic() < end:
        for _ in range(2):
            beep(700, 400)
        if subprocess.call([PY, str(HERE / "verifica_conexiuni.py")], env=env, cwd=str(HERE)) == 0:
            good += 1
            if good >= 2:
                print("Referinta e din nou in regula (doua verificari la rand).")
                return True
            print("Prima verificare buna; o repet peste 20 s.")
        else:
            good = 0
            print("Referinta inca nu e in regula; verific din nou in 20 s.")
        time.sleep(20)
    return False


def handle_interruption(status, env, losses):
    """Lost stream or reference fault: wait for the fix, bring the arm back, level. Returns True to repeat the run."""
    if losses > SIGNAL_RETRIES:
        print(f"\nAu fost {losses} intreruperi (semnal sau referinta): ma opresc. O pornire noua continua de aici.")
        return False
    ok = wait_for_reference(env) if ref_fault(status) else wait_for_signal(env)
    if not ok or not recover_after_signal(env):
        print("\nProblema nu s-a rezolvat sau bratul nu a ajuns in pozitia de referinta: ma opresc. "
              "O pornire noua continua de la aceasta rulare.")
        return False
    return True


def recover_after_signal(env):
    """The arm stopped somewhere on the line: faults cleared, slow joint move to the reference pose, levelling."""
    print("\nBratul revine in pozitia de referinta (miscare lenta pe articulatii); departeaza-te de brat.")
    if subprocess.call([PY, str(HERE / "kinova_pose_ref.py"), "pregateste"], env=env, cwd=str(HERE)) != 0:
        return False
    if subprocess.call([PY, str(HERE / "kinova_pose_ref.py"), "du-te"], env=env, cwd=str(HERE)) != 0:
        return False
    return level(env) == 0


def mount_runs(m, n_t2):
    def V(*a):
        return [PY, str(HERE / "ruleaza_validare.py"), *a, "--montaj", str(m), "--sync", "arm"]
    runs = []
    for k in range(1, n_t2 + 1):
        r = (m - 1) * n_t2 + k
        runs.append((f"M{m}_T2_r{r}", V("T2", "--run", str(r))))
    for v in ("0.025", "0.05"):
        runs.append((f"M{m}_T3Y_v{v}", V("T3", "--run", str(m), "--viteza", v, "--linie", "y")))
    return runs


def mount_runs_vertical(m):
    """Protocol v1.4: calibration of the vertical axis. T2 once (gives the rotation of this mounting, with motion
    along X) and the vertical line T3Z at 0.025, 0.05 and 0.10 m/s. Mountings are labelled Z1 ... Z5."""
    def V(*a):
        return [PY, str(HERE / "ruleaza_validare.py"), *a, "--montaj", f"Z{m}", "--sync", "arm"]
    runs = [(f"Z{m}_T2_r{m}", V("T2", "--run", str(m)))]
    # Z6 ... Z8 (amendment v1.4a): supplement for the 20-28 Hz band, which had too little signal at the low speeds
    for v in (("0.025", "0.05", "0.10") if m <= 5 else ("0.10", "0.20")):
        runs.append((f"Z{m}_T3Z_v{v}", V("T3", "--run", str(m), "--viteza", v, "--linie", "z")))
    return runs


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--montaje", type=int, default=5)
    ap.add_argument("--t2", type=int, default=3, help="rulari T2 pe fiecare montaj")
    ap.add_argument("--plan", choices=("orizontal", "vertical"), default="orizontal",
                    help="orizontal: T2 x 3 si T3Y (v1.3); vertical: T2 x 1 si linia verticala T3Z (v1.4)")
    a = ap.parse_args()
    DATA.mkdir(exist_ok=True)
    vertical = a.plan == "vertical"
    prog_path = DATA / (f"remontari_verticala_{time.strftime('%Y%m%d')}.json" if vertical
                        else f"remontari_{time.strftime('%Y%m%d')}.json")
    prog = json.loads(prog_path.read_text(encoding="utf-8")) if prog_path.exists() else {"runs": {}, "mounts": {}}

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
    plan = {m: (mount_runs_vertical(m) if vertical else mount_runs(m, a.t2)) for m in range(1, a.montaje + 1)}
    done_states = ("ok", "pierdut")      # "pierdut": the mounting no longer exists, the run cannot be redone in it
    todo = {m: [r for r in runs if prog["runs"].get(r[0], {}).get("status") not in done_states]
            for m, runs in plan.items()}
    n_todo = sum(len(v) for v in todo.values())
    print("=== Remontari: acelasi set scurt de probe pe fiecare montaj ===")
    what = ("T2 x 1 si linia verticala T3Z la 0,025, 0,05 si 0,10 m/s (Z6-Z8: 0,10 si 0,20 m/s)" if vertical
            else f"T2 x {a.t2}, T3Y la 0,025 si 0,05 m/s")
    print(f"{a.montaje} montaje, pe fiecare: nivelare, {what}. "
          f"De facut: {n_todo} rulari (circa {n_todo * 1.9 + 2 * a.montaje:.0f} min, fara timpul de remontare).")
    print("Montajul 1 este cel de acum. Intre montaje astept o tasta. Nimic de scris.")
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

    first_pending = True
    for m in range(1, a.montaje + 1):
        if not todo[m]:
            continue
        started = any(prog["runs"].get(r[0], {}).get("status") in done_states for r in plan[m])
        if not first_pending or (m > 1 and not started and not prog["mounts"].get(str(m))):
            AU.wait_human(f"MONTAJUL {m} din {a.montaje}: scoate suportul telefonului de pe gripper si monteaza-l\n"
                          "din nou dupa procedura (aceleasi suruburi, pozitia marcata). Nu atinge senzorul de\n"
                          "referinta. Cablurile pe traseul din fotografie. Departeaza-te de brat, apoi apasa o tasta.")
        first_pending = False
        prog["mounts"][str(m)] = {"confirmed": time.strftime("%H:%M:%S")}
        save()
        print("\n" + "#" * 78 + f"\nMONTAJUL {m} {time.strftime('%H:%M:%S')}")
        if subprocess.call([PY, str(HERE / "kinova_pose_ref.py"), "pregateste"], env=env, cwd=str(HERE)) != 0:
            print("Bratul nu e gata: ma opresc. O pornire noua continua de aici.")
            return 1
        # The arm may have been left in another pose for the remounting: a slow joint move to the reference
        # pose first (no-op when it is already there); the levelling then makes only the small correction.
        print("\nBratul merge in pozitia de referinta (miscare lenta pe articulatii, daca e nevoie).")
        if subprocess.call([PY, str(HERE / "kinova_pose_ref.py"), "du-te"], env=env, cwd=str(HERE)) != 0:
            print("Bratul nu a ajuns in pozitia de referinta: ma opresc. O pornire noua continua de aici.")
            return 1
        if level(env) != 0:
            print("Nivelarea nu a reusit: ma opresc. Verifica prinderea telefonului; o pornire noua continua de aici.")
            return 1
        levellings, fails_in_row = 1, 0
        signal_losses = 0
        for rid, cmd in todo[m]:
            for attempt in (1, 2, 3):
                print("\n" + "=" * 78 + f"\n{rid} (incercarea {attempt}) {time.strftime('%H:%M:%S')}")
                t0 = time.time()
                rc = subprocess.call(cmd, env=env, cwd=str(HERE))
                folder = newest_run_since(t0)
                status = json.loads((folder / "meta.json").read_text(encoding="utf-8")).get("status", "?") if folder else "?"
                rec = {"rc": rc, "folder": folder.name if folder else None, "run_status": status, "attempt": attempt,
                       "mount": m, "time": time.strftime("%H:%M:%S"),
                       "status": "ok" if rc == 0 and status == "complet" else "esuat"}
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
                if "rata" in str(status):
                    print("\nRata QuantumX sau a telefonului nu e 300 Hz: ma opresc. Verifica proiectul catman de 300 Hz.")
                    return 1
                if "STOP" in str(status) or rc == 130:
                    print("\nSTOP apasat: ma opresc. O pornire noua continua de la aceasta rulare.")
                    return 1
                tilt = run_tilt(folder) if folder else None
                if rec["status"] == "ok" and tilt is not None and tilt > TILT_MAX_DEG:
                    rec["status"] = "inclinat"
                    save()
                    print(f"   telefonul e inclinat {tilt:.2f} deg (limita {TILT_MAX_DEG}); nivelez si repet.")
                    if levellings >= 3 or level(env) != 0:
                        print("Nivelarea nu mai tine: ma opresc. Verifica prinderea telefonului.")
                        return 1
                    levellings += 1
                    continue
                noise = ref_rest_noise(folder) if rec["status"] == "ok" else None
                end_noise = ref_rest_noise(folder, "end") if rec["status"] == "ok" else None
                if noise is not None and end_noise is not None and max(end_noise) > max(noise):
                    noise = end_noise                  # a fault that started during the run shows in the final rest
                if noise is not None and max(noise) > REF_NOISE_MAX:
                    rec["status"] = "zgomot_referinta"
                    rec["ref_rest_rms"] = noise
                    save()
                    print(f"\nZGOMOT PE REFERINTA in repaus (0,4-20 Hz): CH1 {noise[0]:.4f}, CH2 {noise[1]:.4f}, "
                          f"CH3 {noise[2]:.4f} m/s^2 (normal circa 0,009, limita {REF_NOISE_MAX}).")
                    signal_losses += 1
                    if not handle_interruption("zgomot_referinta", env, signal_losses):
                        return 1
                    print(f"   repet {rid} de la inceput.")
                    continue
                if rec["status"] == "ok":
                    fails_in_row = 0
                    subprocess.call([PY, str(HERE / "analiza_validare.py"), "rulare", str(folder)], env=env, cwd=str(HERE))
                    break
                print(f"   rularea a esuat ({status}); " + ("o repet." if attempt < 2 else "trec mai departe."))
                if attempt >= 2:
                    break
                time.sleep(10)
            if rec["status"] != "ok":
                fails_in_row += 1
                if fails_in_row >= 2:
                    print("\nDoua rulari la rand au esuat: ma opresc. Vezi logger_console.txt din ultimele foldere.")
                    return 1
        print(f"\nMontajul {m} e gata.")
        for f in range(3):
            beep(1200, 200)
    done = sum(1 for runs in plan.values() for r in runs if prog["runs"].get(r[0], {}).get("status") == "ok")
    total = sum(len(r) for r in plan.values())
    print(f"\nRemontarile sunt gata: {done} din {total} rulari reusite. Progres: {prog_path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
