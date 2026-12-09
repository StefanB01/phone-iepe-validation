"""Final validation with the band correction running IN THE PHONE APP (protocol v1.3, step 3).

Started by FINAL_TEST.cmd. One new mounting (not used for the coefficients), then every motion type:
  T0 60 s (reference check), T2 x 3, T3 along X at 0.025, 0.05, 0.10, 0.20 m/s x 3 and with stops x 2,
  T3Y along Y at 0.025 and 0.05 m/s x 3, T8 sine on x, y, z x 2.
Steps before the runs: build and install the app, copy phone_correction.json to the phone and check it is there;
the operator remounts the holder (phone out of its case and back, reference out of its clip and back) and presses
a key; arm check, move to the reference pose, levelling. After every run: the reference noise at rest is checked
(stop above 0.03 m/s^2) and the phone tilt (levelling again above 0.2 deg).
At the end: final_test_analysis.py (phone corrected by the app against the reference, 7 % rule).
Runs are named T2V, T3V-..., T3YV-..., T8V-..., T0V. Progress: data/final_test_<date>.json (a new start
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
DATA = HERE / "data"
PY = sys.executable
sys.path.insert(0, str(HERE))
os.environ["LAB_AUTO"] = "1"
import autonomous as AU                                                     # noqa: E402
from autonomous_series import level, run_tilt, newest_run_since, beep, TILT_MAX_DEG   # noqa: E402
from remountings import (ref_rest_noise, REF_NOISE_MAX, lost_signal, ref_fault,          # noqa: E402
                       handle_interruption)

ADB = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk", "platform-tools", "adb.exe")
PHONE_DIR = "/sdcard/Android/data/ro.catmaneasy.sensor/files"
MOUNT = os.environ.get("LAB_MOUNTING", "V1")
PLAN = os.environ.get("LAB_PLAN", "horizontal")      # "vertical": protocol v1.4, test of the vertical correction (V3)
CORR_FILE = HERE / os.environ.get("LAB_CORRECTION", "phone_correction.json")   # copied to the phone as phone_correction.json
# LAB_MOUNTING: V1, V2 (2 Dec, remounting after the fault on the X channel), V3 (vertical, protocol v1.4)


def plan():
    def V(*a):
        return [PY, str(HERE / "run_validation.py"), *a, "--mounting", MOUNT, "--sync", "arm", "--tag-suffix", "V"]
    runs = [("T0V_r1", V("T0", "--run", "1", "--duration", "60"))]
    if PLAN == "vertical":
        # v1.4b: the final correction file (z new, x and y as in V1/V2) on all axes, in one new mounting (V3).
        # Vertical runs first (if the day ends early, the new z part is complete), then the full V2 set for x and y.
        runs += [(f"T2V_r{r}", V("T2", "--run", str(r))) for r in (1, 2, 3)]
        for v in ("0.025", "0.05", "0.10", "0.20"):
            runs += [(f"T3ZV_v{v}_r{r}", V("T3", "--run", str(r), "--speed", v, "--line", "z")) for r in (1, 2, 3)]
        runs += [(f"T8V_z_r{r}", V("T8", "--run", str(r), "--axis", "z")) for r in (1, 2)]
        for v in ("0.025", "0.05", "0.10", "0.20"):
            runs += [(f"T3V_v{v}_r{r}", V("T3", "--run", str(r), "--speed", v)) for r in (1, 2, 3)]
        runs += [(f"T3V_opriri_r{r}", V("T3", "--run", str(r), "--stops")) for r in (1, 2)]  # "opriri" (stops) kept: it is part of the recorded run-folder names
        for v in ("0.025", "0.05"):
            runs += [(f"T3YV_v{v}_r{r}", V("T3", "--run", str(r), "--speed", v, "--line", "y")) for r in (1, 2, 3)]
        for ax in "xy":
            runs += [(f"T8V_{ax}_r{r}", V("T8", "--run", str(r), "--axis", ax)) for r in (1, 2)]
        return runs
    runs += [(f"T2V_r{r}", V("T2", "--run", str(r))) for r in (1, 2, 3)]
    for v in ("0.025", "0.05", "0.10", "0.20"):
        runs += [(f"T3V_v{v}_r{r}", V("T3", "--run", str(r), "--speed", v)) for r in (1, 2, 3)]
    runs += [(f"T3V_opriri_r{r}", V("T3", "--run", str(r), "--stops")) for r in (1, 2)]
    for v in ("0.025", "0.05"):
        runs += [(f"T3YV_v{v}_r{r}", V("T3", "--run", str(r), "--speed", v, "--line", "y")) for r in (1, 2, 3)]
    for ax in "xyz":
        runs += [(f"T8V_{ax}_r{r}", V("T8", "--run", str(r), "--axis", ax)) for r in (1, 2)]
    return runs


def adb(*args, check=True):
    exe = ADB if os.path.isfile(ADB) else "adb"
    r = subprocess.run([exe, *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"adb {' '.join(args)}: {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout


def install_app():
    print("\n" + "=" * 78 + "\nBuilding and installing the app with the band correction " + time.strftime("%H:%M:%S"))
    android = ROOT / "android"
    if subprocess.call(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                        str(android / "build_native.ps1")], cwd=str(android)) != 0:
        raise RuntimeError("the app build failed")
    adb("start-server", check=False)
    adb("install", "-r", str(android / "build" / "manual" / "catman-accelerometer-debug.apk"))
    adb("shell", "mkdir", "-p", PHONE_DIR)
    adb("push", str(CORR_FILE), f"{PHONE_DIR}/phone_correction.json")
    listing = adb("shell", "ls", "-l", f"{PHONE_DIR}/phone_correction.json")
    size = CORR_FILE.stat().st_size
    if str(size) not in listing:
        raise RuntimeError(f"the coefficient file did not reach the phone complete: {listing.strip()}")
    print(f"   the app is installed; the coefficients are on the phone ({size} bytes)")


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
    prog_path = DATA / (f"final_test_{time.strftime('%Y%m%d')}"
                         + ("" if MOUNT == "V1" else f"_{MOUNT}") + ".json")
    prog = json.loads(prog_path.read_text(encoding="utf-8")) if prog_path.exists() else {"runs": {}, "steps": {}}

    def save():
        prog_path.write_text(json.dumps(prog, indent=2, ensure_ascii=False), encoding="utf-8")

    import credentials
    creds = credentials.read()
    if not creds:
        print("Kinova login not found in the Windows Credential Manager. Run save_kinova_password.cmd.")
        return 2
    env = dict(os.environ, KINOVA_USER=creds[0], KINOVA_PASSWORD=creds[1], LAB_AUTO="1", LAB_GUIDED_AUTO="1",
               LAB_OPERATOR=os.environ.get("LAB_OPERATOR", "SB"), LAB_TEMP=os.environ.get("LAB_TEMP", "22"),
               PYTHONIOENCODING="utf-8")
    runs = plan()
    only = [x for x in os.environ.get("LAB_ONLY", "").split(",") if x]
    todo = [r for r in runs if prog["runs"].get(r[0], {}).get("status") != "ok"
            and (not only or any(r[0].startswith(o) for o in only))]
    print("=== Final validation: the phone corrects its data by itself, compared with the reference ===")
    print(f"{len(todo)} runs to do out of {len(runs)} (about {len(todo) * 2.4:.0f} min, without remounting).")
    print("The arm moves by itself. The STOP window, any key in the console and the emergency button stop it.")

    if not prog["steps"].get("app"):
        try:
            install_app()
        except Exception as exc:
            print(f"\nThe app could not be prepared: {exc}\nNothing moved. Check the phone (USB, unlocked).")
            return 1
        prog["steps"]["app"] = time.strftime("%H:%M:%S")
        save()
    if not prog["steps"].get("remount"):
        AU.wait_human("NEW REMOUNTING (the validation mounting, not used for the coefficients):\n"
                      "  1. take the mount off the gripper;\n"
                      "  2. take the phone out of its case and the reference out of its clip;\n"
                      "  3. put the reference back in the clip, all the way, with Y up and the cable on the same side;\n"
                      "  4. put the phone back in its case (screen on, airplane mode, USB cable connected);\n"
                      "  5. mount the holder on the gripper, cables along the path of the photo, not stretched;\n"
                      "  6. catman on CX22B acquiring (300 Hz, Bessel 50 Hz, UDP to the laptop).\n"
                      "Stay away from the arm, then press a key.")
        prog["steps"]["remount"] = time.strftime("%H:%M:%S")
        save()

    print("\n" + "#" * 78 + f"\nArm preparation {time.strftime('%H:%M:%S')}")
    if subprocess.call([PY, str(HERE / "kinova_pose_ref.py"), "prepare"], env=env, cwd=str(HERE)) != 0:
        print("The arm is not ready: stopping. A new start continues from here.")
        return 1
    if subprocess.call([PY, str(HERE / "kinova_pose_ref.py"), "go"], env=env, cwd=str(HERE)) != 0:
        print("The arm did not reach the reference pose: stopping.")
        return 1
    if level(env) != 0:
        print("Levelling failed: stopping. Check the phone holder.")
        return 1
    levellings, fails_in_row = 1, 0
    signal_losses = 0
    for rid, cmd in todo:
        for attempt in (1, 2, 3):
            print("\n" + "=" * 78 + f"\n{rid} (attempt {attempt}) {time.strftime('%H:%M:%S')}")
            t0 = time.time()
            rc = subprocess.call(cmd, env=env, cwd=str(HERE))
            folder = newest_run_since(t0)
            status = json.loads((folder / "meta.json").read_text(encoding="utf-8")).get("status", "?") if folder else "?"
            rec = {"rc": rc, "folder": folder.name if folder else None, "run_status": status, "attempt": attempt,
                   "time": time.strftime("%H:%M:%S"), "status": "ok" if rc == 0 and status == "complete" else "failed"}
            prog["runs"][rid] = rec
            save()
            if lost_signal(status) or ref_fault(status):
                rec["status"] = "reference_fault" if ref_fault(status) else "signal_lost"
                save()
                signal_losses += 1
                if not handle_interruption(status, env, signal_losses):
                    return 1
                print(f"   repeating {rid} from the start.")
                continue
            if "rate" in str(status) or "STOP" in str(status) or rc == 130:
                print("\nSTOP or wrong rate: stopping. A new start continues from this run.")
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
                    rec["status"] = "reference_noise"; rec["ref_rest_rms"] = noise; save()
                    print(f"\nNOISE ON THE REFERENCE at rest: CH1 {noise[0]:.4f}, CH2 {noise[1]:.4f}, CH3 {noise[2]:.4f}"
                          f" m/s^2 (limit {REF_NOISE_MAX}).")
                    signal_losses += 1
                    if not handle_interruption("reference_noise", env, signal_losses):
                        return 1
                    print(f"   repeating {rid} from the start.")
                    continue
                n_corr = corr_samples(folder)
                rec["phone_corr_samples"] = n_corr; save()
                if n_corr == 0:
                    print("\nThe app did not send corrected data (Correction: OFF?). Stopping: check on the phone"
                          " screen the Correction row and the file phone_correction.json.")
                    return 1
                tilt = run_tilt(folder)
                if tilt is not None and tilt > TILT_MAX_DEG:
                    rec["status"] = "tilted"; save()
                    print(f"   the phone is tilted by {tilt:.2f} deg; levelling and repeating.")
                    if levellings >= 3 or level(env) != 0:
                        print("The levelling does not hold any more: stopping.")
                        return 1
                    levellings += 1
                    continue
                fails_in_row = 0
                break
            print(f"   the run failed ({status}); " + ("repeating it." if attempt < 2 else "moving on."))
            if attempt >= 2:
                break
            time.sleep(10)
        if prog["runs"][rid]["status"] != "ok":
            fails_in_row += 1
            if fails_in_row >= 2:
                print("\nTwo runs in a row failed: stopping.")
                return 1
    done = sum(1 for r in runs if prog["runs"].get(r[0], {}).get("status") == "ok")
    print(f"\nSuccessful runs: {done} of {len(runs)}. Analysis:")
    subprocess.call([PY, str(HERE / "final_test_analysis.py")], env=env, cwd=str(HERE))
    for _ in range(3):
        beep(1200, 200)
    return 0


if __name__ == "__main__":
    sys.exit(main())
