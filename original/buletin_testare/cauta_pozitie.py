"""Automatic search for the reference pose of the T8 tests.

1. Starts the phone receiver (USB, ADB reverse) and reads gravity on the phone.
2. Moves the tool to the grid centre and levels the phone: it tilts the tool in
   small steps until gravity lies on the phone z axis (within 0.2 deg).
3. Visits a grid of tool positions with that orientation and, at each one,
   runs a short 3 Hz probe along X, then Y, then Z of the robot base.

The operator types the credentials once, MOVE before the first motion and
START before the automatic part. The STOP window (or any key in the console) stops the arm at any time.
Results go to date/cautare_<time>/; the choice is made afterwards with
alege_referinta.py (best worst-axis tracking at 3 Hz).
"""
from __future__ import annotations

import json
import math
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in (str(HERE), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)
import kinova_sine_test as T  # noqa: E402
import kinova_pose_ref as R  # noqa: E402

GRID_X = (0.30, 0.40, 0.50)
GRID_Z = (0.20, 0.30, 0.40)
GRID_Y = 0.0
CENTRE = (0.40, 0.0, 0.30)
LEVEL_TOL_DEG = 0.2
ADB_DEFAULT = str(Path.home() / "AppData" / "Local" / "Android" / "Sdk" / "platform-tools" / "adb.exe")


class Phone:
    """Phone samples from the native TCP stream of the companion app."""

    def __init__(self, adb: str, port: int = 8766):
        from bridge.catman_bridge import PhoneNativeTCPServer, SampleStore, configure_adb_reverse
        from tools.high_rate_logger import launch_android_app
        self.store = SampleStore()
        self.server = PhoneNativeTCPServer(("127.0.0.1", port), self.store)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        configure_adb_reverse(adb, port)
        launch_android_app(adb)
        self.lock = threading.Lock()
        self.buf = []
        self.store.subscribe(self._on)

    def _on(self, sample):
        if sample.source == "phone":
            with self.lock:
                self.buf.append((sample.ax, sample.ay, sample.az))

    def gravity(self, seconds=2.0):
        with self.lock:
            self.buf.clear()
        time.sleep(seconds)
        with self.lock:
            data = list(self.buf)
        if T.escape_pressed():
            raise RuntimeError("STOP apasat")
        if len(data) < 100:
            raise RuntimeError(f"prea putine esantioane de la telefon ({len(data)}); aplicatia ruleaza?")
        n = len(data)
        return tuple(sum(v[k] for v in data) / n for k in range(3)), n

    def close(self):
        self.server.shutdown()


def tilt(g):
    """Small tilt components (deg) of the phone plane from horizontal, and the total tilt."""
    n = math.sqrt(sum(v * v for v in g))
    tx, ty = math.degrees(math.asin(g[0] / n)), math.degrees(math.asin(g[1] / n))
    total = math.degrees(math.acos(min(1.0, abs(g[2]) / n)))
    return tx, ty, total


def reach(base, xyz, theta, name, speed=R.MOVE_SPEED_M_S):
    from kortex_api.autogen.messages import Base_pb2
    action = Base_pb2.Action()
    action.name = name
    tp = action.reach_pose.target_pose
    tp.x, tp.y, tp.z = xyz
    tp.theta_x, tp.theta_y, tp.theta_z = theta
    action.reach_pose.constraint.speed.translation = speed
    action.reach_pose.constraint.speed.orientation = 10.0
    R.run_action(base, action)
    time.sleep(1.5)


def level(base, cyclic, phone, log):
    """Tilt the tool until the phone is level. Returns the levelled orientation."""
    _, pose = R.state(cyclic)
    xyz = (pose["x"], pose["y"], pose["z"])
    theta = [pose["theta_x"], pose["theta_y"], pose["theta_z"]]
    for it in range(4):
        g, n = phone.gravity()
        tx, ty, tot = tilt(g)
        log.append({"step": f"masurare {it}", "theta": list(theta), "gravity": g, "tilt_deg": tot})
        print(f"  inclinarea telefonului: {tot:.2f} deg (x {tx:+.2f}, y {ty:+.2f}), {n} esantioane")
        if tot <= LEVEL_TOL_DEG:
            return theta, tot
        # numerical Jacobian of (tx, ty) for +1 deg of theta_x and of theta_y
        J = []
        for k in (0, 1):
            probe = list(theta)
            probe[k] += 1.0
            reach(base, xyz, probe, "nivelare proba")
            gk, _ = phone.gravity()
            tk = tilt(gk)
            J.append((tk[0] - tx, tk[1] - ty))
        reach(base, xyz, theta, "nivelare inapoi")
        a, c = J[0]
        b, d = J[1]
        det = a * d - b * c
        if abs(det) < 0.05:
            raise RuntimeError("nu pot estima directia de nivelare (telefonul nu raspunde la rotire?)")
        dx = (-tx * d + ty * b) / det
        dy = (-ty * a + tx * c) / det
        dx, dy = max(-5, min(5, dx)), max(-5, min(5, dy))
        theta[0] += dx
        theta[1] += dy
        print(f"  corectie: theta_x {dx:+.2f} deg, theta_y {dy:+.2f} deg")
        reach(base, xyz, theta, "nivelare corectie")
    g, _ = phone.gravity()
    tot = tilt(g)[2]
    log.append({"step": "final", "theta": list(theta), "gravity": g, "tilt_deg": tot})
    if tot > LEVEL_TOL_DEG:
        raise RuntimeError(f"telefonul a ramas inclinat cu {tot:.2f} deg dupa 4 incercari")
    return theta, tot


def main():
    creds = R.ask_creds()
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out = HERE / "date" / f"cautare_{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    summary = {"stamp": stamp, "grid_x": GRID_X, "grid_z": GRID_Z, "y": GRID_Y, "levelling": [], "candidates": []}
    print("Pornesc receptorul telefonului...")
    phone = Phone(ADB_DEFAULT)
    base, cyclic, close = R.connect("192.168.1.10", *creds, T.DEFAULT_KORTEX)
    status = "complet"
    try:
        joints, pose = R.state(cyclic)
        R.show(joints, pose)
        dist = max(abs(pose[k] - v) for k, v in zip(("x", "y", "z"), CENTRE))
        print(f"\nPasul 1: unealta merge in centrul grilei (x 0.40, y 0, z 0.30 m), unealta in jos, cu 5 cm/s"
              f" (deplasare de pana la {dist*100:.0f} cm), apoi telefonul se niveleaza prin rotiri mici.")
        print("Spatiu liber, cablurile cu bucla libera, mana pe oprirea de urgenta.")
        if input("Scrie MOVE pentru pasul 1: ").strip() != "MOVE":
            print("Anulat.")
            return 1
        reach(base, CENTRE, R.TARGET_THETA, "centrul grilei")
        theta, tot = level(base, cyclic, phone, summary["levelling"])
        summary["level_theta"] = theta
        print(f"Telefonul e nivelat: {tot:.2f} deg. Orientarea uneltei: ({theta[0]:.2f}, {theta[1]:.2f}, {theta[2]:.2f}) deg.")
        n = len(GRID_X) * len(GRID_Z)
        print(f"\nPasul 2: {n} pozitii (x {GRID_X} m, z {GRID_Z} m), la fiecare cate o proba de 3 Hz pe X, Y si Z."
              f" Dureaza aproximativ {n * 1.2:.0f} minute. STOP in fereastra sau orice tasta opreste.")
        if input("Scrie START pentru cautarea automata: ").strip() != "START":
            print("Oprit dupa nivelare.")
            return 0
        for z in GRID_Z:
            for x in GRID_X:
                name = f"x{int(round(x*100))}z{int(round(z*100))}"
                if T.escape_pressed():
                    raise RuntimeError("Escape apasat")
                print(f"\n== {name}")
                reach(base, (x, GRID_Y, z), theta, name)
                joints, pose = R.state(cyclic)
                g, _ = phone.gravity(1.0)
                cand = {"name": name, "target": [x, GRID_Y, z], "joints_deg": joints, "tool_pose": pose,
                        "phone_tilt_deg": tilt(g)[2], "probes": {}}
                close()  # the probe opens its own sessions
                try:
                    for axis in ("x", "y", "z"):
                        tag = f"{name}_{axis}"
                        rc = T.main(["--axis", axis, "--freqs", "3", "--accel", "0.1", "--ramp", "1", "--hold", "6",
                                     "--pause", "1", "--rest", "2", "--tag", tag, "--fara-referinta",
                                     "--out", str(out)], creds=creds, confirmed=True)
                        cand["probes"][axis] = {"rc": rc, "folder": max(out.glob(f"{tag}_*")).name}
                        if rc != 0:
                            raise RuntimeError(f"proba {tag} s-a oprit")
                finally:
                    base, cyclic, close = R.connect("192.168.1.10", *creds, T.DEFAULT_KORTEX)
                summary["candidates"].append(cand)
                (out / "cautare.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    except BaseException as exc:
        status = f"oprit: {exc}"
        print("OPRIRE:", exc)
        try:
            base.Stop()
        except Exception:
            pass
    finally:
        summary["status"] = status
        (out / "cautare.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        close()
        phone.close()
    print(f"\nStare: {status}. Rezultate in {out}")
    return 0 if status == "complet" else 1


if __name__ == "__main__":
    sys.exit(main())
