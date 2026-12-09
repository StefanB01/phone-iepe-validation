"""The whole laboratory day in one place: every calibration and every test, in order.

Started by LAB_DAY.cmd. The steps follow the validation protocol. The Kinova
login is asked once and kept only in memory, for the child processes of this window;
it is never written to a file. Progress is saved after every step in
data\\lab_day_<date>.json, so the day can stop and continue from the same step.

During the two calibrations (payload and levelling) the MX840B is recorded too, in
data\\<step>_mx840b_<time>.sqlite3 and .csv; every test run records it in its own folder.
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

DATA = HERE / "data"
PY = sys.executable
QX_BIND, QX_PEER = "169.254.38.193", "169.254.191.153"
SENS = "X 1,006  Y 0,989  Z 0,992 mV/(m/s2)  (9,87 / 9,70 / 9,73 mV/g, calibration sheet of 11.02.2026)"

PREP = f"""Preparation (once, at the start of the day):
  1. Everything on for at least 10 minutes: the arm, MX840B and CX22B, the phone, the laptop.
  2. On the CX22B, in catman, the 300 Hz project:
       - MX840B channels CH1, CH2, CH3 = X, Y, Z; IEPE mode, 4 mA;
       - the INDIVIDUAL SENSITIVITIES of the PCB 356A43 (LW450477): {SENS};
       - TEDS read once and compared with the data sheet (note any difference);
       - 300 Hz, Bessel filter 50 Hz;
       - UDP to 169.254.38.193, port 15130, 8 Byte Double, transfer every 50 ms;
       - the Job recording started (the backup copy on the CX22B).
  3. The phone: the app at 300 Hz, airplane mode, screen on, no other app, the USB cable along its path.
  4. The reference in the clamp, the screws at the marked position; the cables photographed.
  5. The emergency stop button within reach; nobody within reach of the arm during the motion."""

CATMAN_T7 = """Catman for T7 (only for the tap test):
  - save the project as a NEW project (for example T7_4800Hz), not over the 300 Hz one;
  - rate 4800 Hz, Bessel filter 1 kHz (not 50 Hz), the same individual sensitivities;
  - UDP stays active towards the laptop; start the acquisition and the Job recording."""

CATMAN_BACK = """Catman back: open the 300 Hz project (Bessel filter 50 Hz, individual sensitivities),
start the acquisition, UDP and the Job recording."""

REMOUNT = """Complete remounting (mounting {k}):
  1. take the mount off the gripper; take the phone and the reference out of the mount;
  2. clamp the reference back in its clip, screws at the marked position;
  3. put the phone back; put the mount on the gripper; cables along the path of the photo.
The script then checks the phone tilt (at most 0.2 deg)."""

HOLDER = """T5 and T9 (optional): only if the printed holder that keeps the reference on the back of the
phone, over its accelerometer, exists (no adhesive). Mount it now."""


def V(*args):
    return [PY, str(HERE / "run_validation.py"), *args]


def build_steps():
    s = [
        ("preparation", "Preparation: catman with the individual sensitivities, phone, safety", "manual", PREP, False),
        ("payload", "Calibration: mass and centre of mass of the mount with the phone (Kinova)",
         "run", [PY, str(HERE / "payload.py"), "calibrate"], True),
        ("nivelare", "Calibration: phone levelling and the new reference pose", "run",
         [PY, str(HERE / "level_reference.py")], True),
        ("chain", "Check of the chain, no motion (T0 of 60 s, run 0)", "run",
         V("T0", "--run", "0", "--duration", "60"), False),
        ("T0", "T0: rest 5 min", "run", V("T0", "--run", "1"), False),
        ("catman_T7", "Catman at 4800 Hz for T7", "manual", CATMAN_T7, False),
        ("T7", "T7: 20 taps on the mount (clamp resonance)", "run", V("T7", "--run", "1"), False),
        ("analysis_T7", "T7 analysis: is the clamp stiff enough?", "analysis", "T7", False),
        ("catman_300", "Catman back to 300 Hz", "manual", CATMAN_BACK, False),
    ]
    for k in range(1, 6):
        s.append((f"remounting_{k}", f"Complete remounting {k}/5", "manual", REMOUNT.format(k=k), False))
        s.append((f"T2_r{k}", f"T2 run {k}/5 (the September line)", "run", V("T2", "--run", str(k)), False))
        if k == 2:
            s.append(("correction", "Correction computed from T2 runs 1-2", "analysis", "correction", False))
    for v in ("0.025", "0.05", "0.10", "0.20"):
        for r in (1, 2):
            s.append((f"T3_v{v}_r{r}", f"T3 long line at {v} m/s, run {r}", "run",
                      V("T3", "--run", str(r), "--speed", v), False))
    s.append(("T3_opriri", "T3 long line with three stops", "run", V("T3", "--run", "1", "--stops"), False))
    for ax in ("x", "y", "z"):
        s.append((f"T8_{ax}", f"T8 sine 1-3 Hz on {ax.upper()}", "run", V("T8", "--run", "1", "--axis", ax), False))
    for r in (1, 2, 3):
        s.append((f"T4_r{r}", f"T4 joint 7 +-30 deg, run {r}", "run", V("T4", "--run", str(r)), False))
    s.append(("holder_T5", "Optional: reference on the back of the phone", "manual", HOLDER, False))
    for r in (1, 2, 3):
        s.append((f"T5_r{r}", f"T5 (optional) the T2 line, run {r}", "run", V("T5", "--run", str(r)), False))
    s.append(("T9", "T9 (optional) 30 taps", "run", V("T9", "--run", "1"), False))
    s.append(("validation", "Validation: correction applied to runs 3-5, T3 and T8; the criteria", "analysis",
              "validation", False))
    return s


OPTIONAL = {"holder_T5", "T5_r1", "T5_r2", "T5_r3", "T9"}


class MX840B:
    """Background recording of the MX840B (through the CX22B UDP output) during a calibration step."""

    def __init__(self, name):
        import run_validation as RV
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
            msg = f"{n} rows" + (f", {rates['rate_hz']:.1f} Hz" if rates else ", WITHOUT QuantumX data")
        except Exception as exc:  # noqa: BLE001
            msg = f"export failed: {exc}"
        print(f"   MX840B recorded: {self.cap.name} ({msg})")
        return msg


def latest(prefix):
    found = sorted(DATA.glob(f"{prefix}_r*_*"), key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--guided-auto", action="store_true",
                        help="advance after successful steps, keeping physical and motion confirmations")
    parser.add_argument("--autonomous", action="store_true",
                        help="everything without questions: one confirmation at the start, countdown before"
                             " every motion; only the physical steps wait for a key")
    args = parser.parse_args()
    if args.autonomous:
        args.guided_auto = True
        os.environ["LAB_AUTO"] = "1"
    import autonomous as AU
    DATA.mkdir(exist_ok=True)
    day = time.strftime("%Y%m%d")
    prog_path = DATA / f"lab_day_{day}.json"
    prog = json.loads(prog_path.read_text(encoding="utf-8")) if prog_path.exists() else {"day": day, "steps": {}}
    steps = build_steps()
    print("=== Laboratory day: calibrations and validation probes ===")
    print("The emergency stop of the robot stays the main stop. Every motion asks for MOVE.")
    print("You log in to the arm only once; the password stays only in the memory of this window.\n")
    if args.guided_auto:
        operator, temp = "SB", "22"
        print(f"Session data: operator {operator}, temperature {temp} °C.")
    else:
        operator = input("Operator initials: ").strip()
        temp = input("Room temperature now (C): ").strip()
    if args.autonomous:
        print("AUTONOMOUS MODE: all confirmations (MOVE, RAPID, START, DEVIATION, SET) are given automatically.")
        print("Before every motion: 5 s countdown with beeps. The STOP window,")
        print("any key in the console and the emergency button stop the arm at any time. Someone stays near the arm,")
        print("outside its reach. Remountings and catman changes wait for a key.")
        if input("Type AUTONOMOUS to start the day in this mode: ").strip().upper() != "AUTONOMOUS":
            print("Cancelled.")
            return 1
    user = input("Kinova user (factory default 'admin'): ").strip()
    password = getpass.getpass("Kinova password (not shown, not saved): ")
    env = dict(os.environ, KINOVA_USER=user, KINOVA_PASSWORD=password, LAB_OPERATOR=operator, LAB_TEMP=temp,
               PYTHONIOENCODING="utf-8")
    env["LAB_GUIDED_AUTO"] = "1" if args.guided_auto else "0"
    env["LAB_AUTO"] = "1" if args.autonomous else "0"

    def save():
        prog_path.write_text(json.dumps(prog, indent=2, ensure_ascii=False), encoding="utf-8")

    i = next((k for k, st in enumerate(steps) if prog["steps"].get(st[0], {}).get("status") not in ("ok", "skipped")), 0)
    pause_menu = False
    while i < len(steps):
        sid, title, kind, payload, with_mx = steps[i]
        if (args.guided_auto and not pause_menu
                and prog["steps"].get(sid, {}).get("status") in ("ok", "skipped")):
            i += 1
            continue
        print("\n" + "=" * 78)
        done = sum(1 for st in steps if prog["steps"].get(st[0], {}).get("status") == "ok")
        print(f"Step {i + 1}/{len(steps)} ({done} done): {title}" + ("  [OPTIONAL]" if sid in OPTIONAL else ""))
        if args.autonomous and not pause_menu and sid in OPTIONAL:
            print("   [AUTONOMOUS] optional step, skipped (there is no holder for the reference on the phone)")
            choice = "S"
        elif args.guided_auto and not pause_menu and sid not in OPTIONAL and kind != "manual":
            choice = ""
        else:
            choice = input("Enter = do the step, S = skip, L = list, number = go to step, Q = quit: ").strip().upper()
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
            prog["steps"][sid] = {"status": "skipped", "time": time.strftime("%H:%M:%S")}
            save()
            i += 1
            pause_menu = False
            continue
        rec = {"time": time.strftime("%H:%M:%S")}
        if kind == "manual":
            ok = AU.wait_human(payload)
            rec["status"] = "ok" if ok else "neterminat"
        elif kind == "analysis" and payload in ("correction", "validation"):
            rc = subprocess.call([PY, str(HERE / "validation_analysis.py"),
                                  "correction" if payload == "correction" else "validate"], env=env, cwd=str(HERE))
            rec.update(status="ok" if rc == 0 else f"cod {rc}", rc=rc)
        elif kind == "analysis":
            run = latest(payload)
            if not run:
                print("No T7 run found.")
                rec["status"] = "error"
            else:
                try:
                    rc = subprocess.call([PY, str(HERE / "analyze_T7.py"), str(run)], env=env)
                except OSError as exc:
                    rc = 1
                    print("The analysis did not start:", exc)
                if rc not in (0, 3):
                    print("The analysis did not work on this computer (numpy missing?). Run it from the folder:", run)
                rec.update(status="ok" if rc in (0, 3) else f"cod {rc}", rc=rc, folder=run.name,
                           decision={0: "clamp accepted", 3: "the secondary band is cut"}.get(rc, "to be analysed"))
        else:
            mx = None
            if with_mx:
                try:
                    mx = MX840B(sid)
                except Exception as exc:  # noqa: BLE001
                    print("   MX840B cannot be recorded:", exc)
            t_start = time.time()
            try:
                rc = subprocess.call(payload, env=env, cwd=str(HERE))
            except KeyboardInterrupt:
                rc = 130
            if rc == 0 and payload[1].endswith("run_validation.py"):
                new = [f for f in DATA.iterdir() if f.is_dir() and (f / "meta.json").exists()
                       and f.stat().st_mtime >= t_start - 5]
                if new:
                    folder = max(new, key=lambda f: f.stat().st_mtime)
                    rec["folder"] = folder.name
                    print(f"\n   Quick check: {folder.name}")
                    subprocess.call([PY, str(HERE / "validation_analysis.py"), "run", str(folder)], env=env, cwd=str(HERE))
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
            print(f"The step did not finish ({rec['status']}). You can repeat it (Enter), skip it (S) or quit (Q).")
            if args.autonomous:
                AU.beep(700, 600)
                AU.beep(700, 600)
                print("   [AUTONOMOUS] the day waits for your decision for this step.")
    save()
    ok = [st[1] for st in steps if prog["steps"].get(st[0], {}).get("status") == "ok"]
    print(f"\nDone: {len(ok)} of {len(steps)} steps. Progress: {prog_path.name}; runs: run_log.csv.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
