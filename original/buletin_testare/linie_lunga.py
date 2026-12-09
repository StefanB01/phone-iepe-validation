"""Longest straight line the arm can follow with the levelled tool. No motion.

Asks the robot's own inverse kinematics (ComputeInverseKinematics) for points
every 2 cm along candidate lines, walking out from the line centre and using
each solution as the guess for the next point. A line ends where there is no
solution, where a joint would jump more than 10 deg between two points (a
change of arm configuration), or where joint 2, 4 or 6 comes within 5 deg of
its limit. Writes linii_lungi.json and, for the best line along X and along Y,
a motion file in the format of kinova_linear_sequence.json.

The check covers the arm only: the table, objects and cables along the path
must be checked by eye, and the first run of a new line goes slowly.
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import kinova_sine_test as T  # noqa: E402
import kinova_pose_ref as R  # noqa: E402

STEP = 0.02
JUMP_DEG = 10.0
LIMIT_MARGIN_DEG = 5.0
# Gen3 7-DOF joint limits (deg) for joints 2, 4, 6 (index 1, 3, 5); the others turn without limit.
LIMITS = {1: 128.9, 3: 147.8, 5: 120.3}
R_MIN, R_MAX = 0.20, 0.80          # horizontal distance from the base axis, m

LINES = ([("X", None, 0.0, z) for z in (0.20, 0.30)]
         + [("Y", x, None, z) for x in (0.35, 0.45, 0.55) for z in (0.20, 0.30)])


def wrap(a):
    return (a + 180.0) % 360.0 - 180.0


def solve(base, xyz, theta, guess):
    from kortex_api.autogen.messages import Base_pb2
    ik = Base_pb2.IKData()
    p = ik.cartesian_pose
    p.x, p.y, p.z = xyz
    p.theta_x, p.theta_y, p.theta_z = theta
    for i, v in enumerate(guess):
        ja = ik.guess.joint_angles.add()
        ja.joint_identifier = i
        ja.value = v
    try:
        res = base.ComputeInverseKinematics(ik)
    except Exception:
        return None
    return [float(ja.value) for ja in res.joint_angles]


def ok_joints(sol, prev):
    for i, lim in LIMITS.items():
        if abs(wrap(sol[i])) > lim - LIMIT_MARGIN_DEG:
            return False, f"articulatia {i+1} la {wrap(sol[i]):.1f} deg (limita {lim})"
    if prev is not None:
        jump = max(abs(wrap(a - b)) for a, b in zip(sol, prev))
        if jump > JUMP_DEG:
            return False, f"salt de {jump:.1f} deg intr-o articulatie"
    return True, ""


def walk(base, theta, axis, fixed_x, fixed_y, z, centre, direction, guess):
    """Walk from the centre in one direction; return the last feasible coordinate and why it stopped."""
    last, prev, why = centre, guess, "capatul domeniului testat"
    u = centre
    for _ in range(60):
        u = round(u + direction * STEP, 4)
        x, y = (u, fixed_y) if axis == "X" else (fixed_x, u)
        r = math.hypot(x, y)
        if r < R_MIN or r > R_MAX:
            why = f"distanta fata de axa bazei {r:.2f} m"
            break
        sol = solve(base, (x, y, z), theta, prev)
        if sol is None:
            why = "fara solutie de cinematica inversa"
            break
        good, why_j = ok_joints(sol, prev)
        if not good:
            why = why_j
            break
        last, prev = u, sol
    return last, why


def main():
    ref_path = T.REF_DEFAULT
    theta = tuple(json.loads(ref_path.read_text(encoding="utf-8")).get("level_theta") or R.TARGET_THETA) \
        if ref_path.exists() else R.TARGET_THETA
    creds = R.ask_creds()
    base, cyclic, close = R.connect("192.168.1.10", *creds, T.DEFAULT_KORTEX)
    results = []
    try:
        joints, _ = R.state(cyclic)
        print(f"Orientarea uneltei folosita: ({theta[0]:.2f}, {theta[1]:.2f}, {theta[2]:.2f}) deg. Bratul nu se misca.\n")
        for axis, fx, fy, z in LINES:
            centre = 0.45 if axis == "X" else 0.0
            x0, y0 = (centre, fy) if axis == "X" else (fx, centre)
            sol0 = solve(base, (x0, y0, z), theta, joints)
            label = f"{axis} (y={fy}, z={z})" if axis == "X" else f"{axis} (x={fx}, z={z})"
            if sol0 is None or not ok_joints(sol0, None)[0]:
                print(f"{label}: centrul liniei nu e accesibil")
                results.append({"line": label, "length_m": 0.0})
                continue
            lo, why_lo = walk(base, theta, axis, fx, fy, z, centre, -1, sol0)
            hi, why_hi = walk(base, theta, axis, fx, fy, z, centre, +1, sol0)
            length = hi - lo
            print(f"{label}: de la {lo:+.2f} la {hi:+.2f} m, lungime {length:.2f} m "
                  f"(capete: {why_lo}; {why_hi})")
            results.append({"line": label, "axis": axis, "fixed_x": fx, "fixed_y": fy, "z": z,
                            "from": lo, "to": hi, "length_m": length, "stop_low": why_lo, "stop_high": why_hi})
    finally:
        close()
    stamp = time.strftime("%Y%m%d_%H%M%S")
    (HERE / "date" / f"linii_lungi_{stamp}.json").write_text(json.dumps({"theta": theta, "lines": results}, indent=2),
                                                             encoding="utf-8")
    for axis in ("X", "Y"):
        cands = [r for r in results if r.get("axis") == axis and r["length_m"] > 0]
        if not cands:
            continue
        best = max(cands, key=lambda r: r["length_m"])
        margin = 0.02  # keep 2 cm inside the feasible ends
        a, b = best["from"] + margin, best["to"] - margin
        def pose(u, name):
            x, y = (u, best["fixed_y"]) if axis == "X" else (best["fixed_x"], u)
            return {"name": name, "x": x, "y": y, "z": best["z"],
                    "theta_x": theta[0], "theta_y": theta[1], "theta_z": theta[2]}
        seq = {"name": f"linie lunga {axis} {b - a:.2f} m", "linear_speed_m_s": 0.05, "angular_speed_deg_s": 10.0,
               "start_delay_s": 10.0, "timeout_s": round(2 * (b - a) / 0.05 + 30),
               "poses": [pose(a, "capat 1"), pose(b, "capat 2"), pose(a, "capat 1 retur")]}
        path = HERE / f"kinova_linie_lunga_{axis}.json"
        path.write_text(json.dumps(seq, indent=2), encoding="utf-8")
        print(f"\nCea mai lunga linie pe {axis}: {best['line']}, {b - a:.2f} m utilizabili -> {path.name}")
    print("\nVerifica din ochi traseul (masa, obiecte, cabluri) inainte de prima rulare.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
