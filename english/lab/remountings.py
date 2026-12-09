"""Remounting series (protocol v1.3): N mountings of the phone holder, the same short test set on each.

Started by REMONTARI.cmd. Mounting 1 is the mounting already on the gripper when the script starts.
For every mounting: arm check (faults cleared), levelling of the phone in the reference pose,
T2 x 3 (September line along X, 0.05 m/s) and T3Y at 0.025 and 0.05 m/s (line along base Y, so the
lateral axis gets its own motion). The arm makes the time marks (sync moves). Between two mountings
the script waits for one key: the operator remounts the holder, then presses any key.
Every confirmation is automatic (LAB_AUTO=1); there is a 5 s countdown with beeps before every motion,
and the STOP window, any key in the console and the emergency stop stop the arm at any time.
Progress: data\\remountings_<date>.json; a new start continues from the first run not done.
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
os.environ["LAB_AUTO"] = "1"
import autonomous as AU                                    # noqa: E402
from autonomous_series import level, run_tilt, newest_run_since, beep, TILT_MAX_DEG   # noqa: E402


REF_NOISE_MAX = 0.03     # m/s^2 RMS, 0.4-20 Hz, reference at rest in the first rest of a run (normal: about 0.009)


def ref_rest_noise(folder, where="start"):
    """Reference noise at rest per channel: 3-15 s after the start (before any motion) or, with where="end", in the
    last 15 s (final rest); RMS of the quietest 5 s window there; None if not readable."""
    try:
        import numpy as np
        import validation_analysis as A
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
        print(f"   (could not check the reference noise: {exc})")
        return None


SIGNAL_WAIT_S = 600      # after a lost signal: wait at most 10 min for the phone and the QuantumX to come back
SIGNAL_RETRIES = 3       # lost signals in one series before the series ends


def lost_signal(status):
    return "signal lost" in str(status) or "missing sources" in str(status)


def wait_for_signal(env):
    """No motion. Checks the arm state, the QuantumX stream and the phone (check_connections.py) every 20 s until
    all three are back or SIGNAL_WAIT_S passes. True when the signal is back."""
    print("\nSignal lost: the arm is stopped. Check catman (acquisition running), the phone on USB and the app.")
    print(f"Checking the links every 20 s, at most {SIGNAL_WAIT_S // 60} min; the arm does not move.")
    end = time.monotonic() + SIGNAL_WAIT_S
    while time.monotonic() < end:
        for _ in range(3):
            beep(900, 300)
        if subprocess.call([PY, str(HERE / "check_connections.py")], env=env, cwd=str(HERE)) == 0:
            print("The signal came back.")
            return True
        print("The signal did not come back; checking again in 20 s.")
        time.sleep(20)
    return False


REF_WAIT_S = 1200        # after a fault of the reference: wait at most 20 min for a fix (connector, QuantumX restart)


def ref_fault(status):
    return "reference fault" in str(status) or "reference_noise" in str(status)


def wait_for_reference(env):
    """No motion. A reference channel had a fault (offset jump, spikes or noise at rest). Checks every 20 s
    (check_connections.py: QuantumX means within +-10 m/s^2 and raw SD below 0.15 m/s^2 at rest, arm and phone
    ready); two good checks in a row are needed. True when the reference is healthy again."""
    print("\nFAULT ON THE REFERENCE: the arm is stopped. Tighten the nut of the sensor connector, check the cable path of the X lead;")
    print("if the values stay shifted (for example +180 m/s^2) or noisy, restart QuantumX from catman.")
    print(f"Checking the reference every 20 s, at most {REF_WAIT_S // 60} min; the arm does not move.")
    end, good = time.monotonic() + REF_WAIT_S, 0
    while time.monotonic() < end:
        for _ in range(2):
            beep(700, 400)
        if subprocess.call([PY, str(HERE / "check_connections.py")], env=env, cwd=str(HERE)) == 0:
            good += 1
            if good >= 2:
                print("The reference is fine again (two checks in a row).")
                return True
            print("First good check; repeating it in 20 s.")
        else:
            good = 0
            print("The reference is not fine yet; checking again in 20 s.")
        time.sleep(20)
    return False


def handle_interruption(status, env, losses):
    """Lost stream or reference fault: wait for the fix, bring the arm back, level. Returns True to repeat the run."""
    if losses > SIGNAL_RETRIES:
        print(f"\nThere were {losses} interruptions (signal or reference): stopping. A new start continues from here.")
        return False
    ok = wait_for_reference(env) if ref_fault(status) else wait_for_signal(env)
    if not ok or not recover_after_signal(env):
        print("\nThe problem was not solved or the arm did not reach the reference pose: stopping. "
              "A new start continues from this run.")
        return False
    return True


def recover_after_signal(env):
    """The arm stopped somewhere on the line: faults cleared, slow joint move to the reference pose, levelling."""
    print("\nThe arm goes back to the reference pose (slow joint motion); stay away from the arm.")
    if subprocess.call([PY, str(HERE / "kinova_pose_ref.py"), "prepare"], env=env, cwd=str(HERE)) != 0:
        return False
    if subprocess.call([PY, str(HERE / "kinova_pose_ref.py"), "go"], env=env, cwd=str(HERE)) != 0:
        return False
    return level(env) == 0


def mount_runs(m, n_t2):
    def V(*a):
        return [PY, str(HERE / "run_validation.py"), *a, "--mounting", str(m), "--sync", "arm"]
    runs = []
    for k in range(1, n_t2 + 1):
        r = (m - 1) * n_t2 + k
        runs.append((f"M{m}_T2_r{r}", V("T2", "--run", str(r))))
    for v in ("0.025", "0.05"):
        runs.append((f"M{m}_T3Y_v{v}", V("T3", "--run", str(m), "--speed", v, "--line", "y")))
    return runs


def mount_runs_vertical(m):
    """Protocol v1.4: calibration of the vertical axis. T2 once (gives the rotation of this mounting, with motion
    along X) and the vertical line T3Z at 0.025, 0.05 and 0.10 m/s. Mountings are labelled Z1 ... Z5."""
    def V(*a):
        return [PY, str(HERE / "run_validation.py"), *a, "--mounting", f"Z{m}", "--sync", "arm"]
    runs = [(f"Z{m}_T2_r{m}", V("T2", "--run", str(m)))]
    # Z6 ... Z8 (amendment v1.4a): supplement for the 20-28 Hz band, which had too little signal at the low speeds
    for v in (("0.025", "0.05", "0.10") if m <= 5 else ("0.10", "0.20")):
        runs.append((f"Z{m}_T3Z_v{v}", V("T3", "--run", str(m), "--speed", v, "--line", "z")))
    return runs


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mountings", type=int, default=5)
    ap.add_argument("--t2", type=int, default=3, help="T2 runs on each mounting")
    ap.add_argument("--plan", choices=("horizontal", "vertical"), default="horizontal",
                    help="horizontal: T2 x 3 and T3Y (v1.3); vertical: T2 x 1 and the vertical line T3Z (v1.4)")
    a = ap.parse_args()
    DATA.mkdir(exist_ok=True)
    vertical = a.plan == "vertical"
    prog_path = DATA / (f"remountings_vertical_{time.strftime('%Y%m%d')}.json" if vertical
                        else f"remountings_{time.strftime('%Y%m%d')}.json")
    prog = json.loads(prog_path.read_text(encoding="utf-8")) if prog_path.exists() else {"runs": {}, "mounts": {}}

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
    plan = {m: (mount_runs_vertical(m) if vertical else mount_runs(m, a.t2)) for m in range(1, a.mountings + 1)}
    done_states = ("ok", "lost")      # "lost": the mounting no longer exists, the run cannot be redone in it
    todo = {m: [r for r in runs if prog["runs"].get(r[0], {}).get("status") not in done_states]
            for m, runs in plan.items()}
    n_todo = sum(len(v) for v in todo.values())
    print("=== Remountings: the same short set of probes on each mounting ===")
    what = ("T2 x 1 and the vertical line T3Z at 0.025, 0.05 and 0.10 m/s (Z6-Z8: 0.10 and 0.20 m/s)" if vertical
            else f"T2 x {a.t2}, T3Y la 0,025 si 0,05 m/s")
    print(f"{a.mountings} mountings, on each: levelling, {what}. "
          f"To do: {n_todo} runs (about {n_todo * 1.9 + 2 * a.mountings:.0f} min, without the remounting time).")
    print("Mounting 1 is the current one. Between mountings I wait for a key. Nothing to type.")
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

    first_pending = True
    for m in range(1, a.mountings + 1):
        if not todo[m]:
            continue
        started = any(prog["runs"].get(r[0], {}).get("status") in done_states for r in plan[m])
        if not first_pending or (m > 1 and not started and not prog["mounts"].get(str(m))):
            AU.wait_human(f"MOUNTING {m} of {a.mountings}: take the phone holder off the gripper and mount it\n"
                          "again following the procedure (same screws, marked position). Do not touch the reference\n"
                          "sensor. Cables along the path of the photo. Stay away from the arm, then press a key.")
        first_pending = False
        prog["mounts"][str(m)] = {"confirmed": time.strftime("%H:%M:%S")}
        save()
        print("\n" + "#" * 78 + f"\nMOUNTING {m} {time.strftime('%H:%M:%S')}")
        if subprocess.call([PY, str(HERE / "kinova_pose_ref.py"), "prepare"], env=env, cwd=str(HERE)) != 0:
            print("The arm is not ready: stopping. A new start continues from here.")
            return 1
        # The arm may have been left in another pose for the remounting: a slow joint move to the reference
        # pose first (no-op when it is already there); the levelling then makes only the small correction.
        print("\nThe arm goes to the reference pose (slow joint motion, if needed).")
        if subprocess.call([PY, str(HERE / "kinova_pose_ref.py"), "go"], env=env, cwd=str(HERE)) != 0:
            print("The arm did not reach the reference pose: stopping. A new start continues from here.")
            return 1
        if level(env) != 0:
            print("Levelling failed: stopping. Check the phone holder; a new start continues from here.")
            return 1
        levellings, fails_in_row = 1, 0
        signal_losses = 0
        for rid, cmd in todo[m]:
            for attempt in (1, 2, 3):
                print("\n" + "=" * 78 + f"\n{rid} (attempt {attempt}) {time.strftime('%H:%M:%S')}")
                t0 = time.time()
                rc = subprocess.call(cmd, env=env, cwd=str(HERE))
                folder = newest_run_since(t0)
                status = json.loads((folder / "meta.json").read_text(encoding="utf-8")).get("status", "?") if folder else "?"
                rec = {"rc": rc, "folder": folder.name if folder else None, "run_status": status, "attempt": attempt,
                       "mount": m, "time": time.strftime("%H:%M:%S"),
                       "status": "ok" if rc == 0 and status == "complete" else "failed"}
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
                if "rate" in str(status):
                    print("\nThe QuantumX or phone rate is not 300 Hz: stopping. Check the 300 Hz catman project.")
                    return 1
                if "STOP" in str(status) or rc == 130:
                    print("\nSTOP pressed: stopping. A new start continues from this run.")
                    return 1
                tilt = run_tilt(folder) if folder else None
                if rec["status"] == "ok" and tilt is not None and tilt > TILT_MAX_DEG:
                    rec["status"] = "tilted"
                    save()
                    print(f"   the phone is tilted by {tilt:.2f} deg (limit {TILT_MAX_DEG}); levelling and repeating.")
                    if levellings >= 3 or level(env) != 0:
                        print("The levelling does not hold any more: stopping. Check the phone holder.")
                        return 1
                    levellings += 1
                    continue
                noise = ref_rest_noise(folder) if rec["status"] == "ok" else None
                end_noise = ref_rest_noise(folder, "end") if rec["status"] == "ok" else None
                if noise is not None and end_noise is not None and max(end_noise) > max(noise):
                    noise = end_noise                  # a fault that started during the run shows in the final rest
                if noise is not None and max(noise) > REF_NOISE_MAX:
                    rec["status"] = "reference_noise"
                    rec["ref_rest_rms"] = noise
                    save()
                    print(f"\nNOISE ON THE REFERENCE at rest (0.4-20 Hz): CH1 {noise[0]:.4f}, CH2 {noise[1]:.4f}, "
                          f"CH3 {noise[2]:.4f} m/s^2 (normal about 0.009, limit {REF_NOISE_MAX}).")
                    signal_losses += 1
                    if not handle_interruption("reference_noise", env, signal_losses):
                        return 1
                    print(f"   repeating {rid} from the start.")
                    continue
                if rec["status"] == "ok":
                    fails_in_row = 0
                    subprocess.call([PY, str(HERE / "validation_analysis.py"), "run", str(folder)], env=env, cwd=str(HERE))
                    break
                print(f"   the run failed ({status}); " + ("repeating it." if attempt < 2 else "moving on."))
                if attempt >= 2:
                    break
                time.sleep(10)
            if rec["status"] != "ok":
                fails_in_row += 1
                if fails_in_row >= 2:
                    print("\nTwo runs in a row failed: stopping. See logger_console.txt in the newest folders.")
                    return 1
        print(f"\nMounting {m} is done.")
        for f in range(3):
            beep(1200, 200)
    done = sum(1 for runs in plan.values() for r in runs if prog["runs"].get(r[0], {}).get("status") == "ok")
    total = sum(len(r) for r in plan.values())
    print(f"\nThe remountings are done: {done} of {total} runs successful. Progress: {prog_path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
