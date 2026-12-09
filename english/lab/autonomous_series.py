"""Unattended repeat series: every motion test many times, in the same mounting, with no typing.

Started by AUTONOMOUS_SERIES.cmd. The Kinova login comes from the Windows Credential Manager
(saved once with save_kinova_password.cmd). Every confirmation is given automatically
(LAB_AUTO=1); before every motion there is a 5 s countdown with beeps, and the STOP
window, any key in the console and the emergency stop stop the arm at any time.
The arm makes the time marks itself (short vertical moves before and after each motion),
because nobody taps the mount. The runs are named T2S, T3S-..., T8S-..., T4S, T0S, so they
stay apart from the protocol runs with remounting. A failed run is repeated once; after
three failed runs in a row, or after STOP, the series ends. Progress:
data\\autonomous_series_<date>.json (a new start continues from the next run).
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
DATA = HERE / "data"
PY = sys.executable
sys.path.insert(0, str(HERE))


def plan(rep):
    def V(*a):
        return [PY, str(HERE / "run_validation.py"), *a, "--series"]
    runs = [("T0S_r1", V("T0", "--run", "1", "--duration", "60"))]
    for r in range(1, rep["t2"] + 1):
        runs.append((f"T2S_r{r}", V("T2", "--run", str(r))))
    for v in ("0.025", "0.05", "0.10", "0.20"):
        for r in range(1, rep["t3"] + 1):
            runs.append((f"T3S_v{v}_r{r}", V("T3", "--run", str(r), "--speed", v)))
    for r in range(1, rep["stops"] + 1):
        runs.append((f"T3S_opriri_r{r}", V("T3", "--run", str(r), "--stops")))  # "opriri" (stops) kept: it is part of the recorded run-folder names
    for ax in ("x", "y", "z"):
        for r in range(1, rep["t8"] + 1):
            runs.append((f"T8S_{ax}_r{r}", V("T8", "--run", str(r), "--axis", ax)))
    for r in range(1, rep["t4"] + 1):
        runs.append((f"T4S_r{r}", V("T4", "--run", str(r))))
    runs.append(("T0S_r2", V("T0", "--run", "2", "--duration", "300")))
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
    """Levelling of the phone in the reference pose; writes a new reference_pose_vN.json."""
    print("\n" + "=" * 78 + "\nLevelling the phone in the reference pose " + time.strftime("%H:%M:%S"))
    return subprocess.call([PY, str(HERE / "level_reference.py")], env=env, cwd=str(HERE))


def beep(f=1500, ms=150):
    try:
        import winsound
        winsound.Beep(f, ms)
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--t2", type=int, default=10, help="T2 runs (the September line)")
    ap.add_argument("--t3", type=int, default=5, help="T3 runs at each speed")
    ap.add_argument("--stops", type=int, default=3, help="T3 runs with stops")
    ap.add_argument("--t8", type=int, default=3, help="T8 runs on each axis")
    ap.add_argument("--t4", type=int, default=5, help="T4 runs")
    a = ap.parse_args()
    runs = plan(vars(a))
    DATA.mkdir(exist_ok=True)
    prog_path = DATA / f"autonomous_series_{time.strftime('%Y%m%d')}.json"
    prog = json.loads(prog_path.read_text(encoding="utf-8")) if prog_path.exists() else {"runs": {}}

    import credentials
    creds = credentials.read()
    if not creds:
        print("Kinova login not found in the Windows Credential Manager.")
        print("Run save_kinova_password.cmd once, then start the series again.")
        return 2
    env = dict(os.environ, KINOVA_USER=creds[0], KINOVA_PASSWORD=creds[1], LAB_AUTO="1", LAB_GUIDED_AUTO="1",
               LAB_OPERATOR=os.environ.get("LAB_OPERATOR", "SB"), LAB_TEMP=os.environ.get("LAB_TEMP", "22"),
               PYTHONIOENCODING="utf-8")
    excl_f = DATA / "excluded.json"
    excl = json.loads(excl_f.read_text(encoding="utf-8")) if excl_f.exists() else {}

    def needs_run(rid):
        rec = prog["runs"].get(rid, {})
        if rec.get("status") != "ok" or rec.get("folder") in excl:
            return True
        t = run_tilt(DATA / rec["folder"]) if rec.get("folder") else None
        return t is not None and t > TILT_MAX_DEG      # done with a tilted phone: repeat after levelling
    todo = [r for r in runs if needs_run(r[0])]
    total_min = len(todo) * 2.6
    print("=== Autonomous series: the same probes several times, in the same mounting ===")
    print(f"{len(todo)} runs to do out of {len(runs)} (about {total_min / 60:.1f} h). Nothing to type.")
    print("The arm moves by itself. The STOP window, any key in the console and the emergency button stop it.")
    print("Starting in 15 s; any key now cancels.")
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
                print("Cancelled.")
                return 1
            time.sleep(0.05)
    if subprocess.call([PY, str(HERE / "kinova_pose_ref.py"), "prepare"], env=env, cwd=str(HERE)) != 0:
        print("The arm is not ready: the series does not start.")
        return 1
    if level(env) != 0:
        print("Levelling failed: the series does not start. See data\\levelling_<time>.json.")
        return 1
    levellings = 1
    fails_in_row = 0
    for rid, cmd in todo:
        for attempt in (1, 2):
            print("\n" + "=" * 78 + f"\n{rid} (attempt {attempt}) {time.strftime('%H:%M:%S')}")
            t0 = time.time()
            rc = subprocess.call(cmd, env=env, cwd=str(HERE))
            folder = newest_run_since(t0)
            status = "?"
            if folder:
                status = json.loads((folder / "meta.json").read_text(encoding="utf-8")).get("status", "?")
            rec = {"rc": rc, "folder": folder.name if folder else None, "run_status": status, "attempt": attempt,
                   "time": time.strftime("%H:%M:%S"), "status": "ok" if rc == 0 and status == "complete" else "failed"}
            prog["runs"][rid] = rec
            prog_path.write_text(json.dumps(prog, indent=2, ensure_ascii=False), encoding="utf-8")
            if "rate" in str(status):
                print("\nThe QuantumX or phone rate is not 300 Hz: the series stops. Open in catman the project"
                      " of 300 Hz (Bessel filter 50 Hz), then start the series again.")
                return 1
            if "STOP" in str(status) or rc == 130:
                print("\nSTOP pressed: the series stops here. A new start continues from this run.")
                return 1
            tilt = run_tilt(folder) if folder else None
            if rec["status"] == "ok" and tilt is not None and tilt > TILT_MAX_DEG:
                rec["status"] = "tilted"
                prog_path.write_text(json.dumps(prog, indent=2, ensure_ascii=False), encoding="utf-8")
                print(f"   the phone is tilted by {tilt:.2f} deg (limit {TILT_MAX_DEG}); levelling and repeating the run.")
                if levellings >= 3 or level(env) != 0:
                    print("The levelling does not hold any more: the series stops. Check the phone holder.")
                    return 1
                levellings += 1
                continue
            if rec["status"] == "ok":
                fails_in_row = 0
                if folder:
                    subprocess.call([PY, str(HERE / "validation_analysis.py"), "run", str(folder)], env=env, cwd=str(HERE))
                break
            print(f"   the run failed ({status}); " + ("repeating it once." if attempt == 1 else "moving on."))
            time.sleep(10)
        if rec["status"] != "ok":
            fails_in_row += 1
            if fails_in_row >= 3:
                print("\nThree runs in a row failed: the series stops. See logger_console.txt in the newest folders.")
                return 1
    print("\nThe series is done. Analysis of the series:")
    subprocess.call([PY, str(HERE / "validation_analysis.py"), "series"], env=env, cwd=str(HERE))
    done = sum(1 for r in runs if prog["runs"].get(r[0], {}).get("status") == "ok")
    print(f"\nSuccessful runs: {done} of {len(runs)}. Progress: {prog_path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
