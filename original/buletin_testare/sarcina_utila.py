"""Payload of the Kinova Gen3: mass and centre of mass of the mount with the phone.

  sarcina_utila.py citeste      reads the tool and payload configuration (no motion)
  sarcina_utila.py calibreaza   9 static wrist poses around the reference pose; from the
                                external wrench that the robot estimates at the tool, it
                                finds the mass and centre of mass that the configuration
                                misses, proposes the new payload and sets it after SETEAZA

The robot has no payload-estimation command in the API, so the estimate comes from its
own external-wrench estimate (joint torques minus its model). That estimate has a bias of
a few newtons, so give the mass weighed on a scale when you have it: the script then uses
the scale for the mass and the poses only for the centre of mass. The old configuration is
saved to date/sarcina_<time>.json before any change.
"""
from __future__ import annotations

import json
import os
import math
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import kinova_sine_test as T  # noqa: E402
import kinova_pose_ref as R  # noqa: E402
import linie_lunga as L  # noqa: E402
import autonom as AU  # noqa: E402

G = 9.81
IP = "192.168.1.10"
# (joint 6 offset, joint 7 offset) in deg from the reference joints
OFFSETS = [(0, 0), (0, 90), (0, -90), (35, 0), (35, 90), (35, -90), (-25, 0), (-25, 90), (-25, -90)]
JOINT_TIMING_DEG_S = 10.0     # nominal upper bound used to size the smooth move
MIN_MOVE_S = 2.0
SETTLE_S, AVERAGE_S = 2.5, 3.0
MASS_RANGE = (0.0, 1.5)       # kg, plausible for mount + phone
COM_MAX = 0.30                # m from the tool frame origin


# ---------------------------------------------------------------- small linear algebra

def rot(tx, ty, tz, order="xyz_ext"):
    """Tool-to-base rotation from Kinova theta (deg). Extrinsic XYZ: R = Rz Ry Rx."""
    a, b, c = (math.radians(v) for v in (tx, ty, tz))
    rx = [[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]]
    ry = [[math.cos(b), 0, math.sin(b)], [0, 1, 0], [-math.sin(b), 0, math.cos(b)]]
    rz = [[math.cos(c), -math.sin(c), 0], [math.sin(c), math.cos(c), 0], [0, 0, 1]]
    return mm(rz, mm(ry, rx)) if order == "xyz_ext" else mm(rx, mm(ry, rz))


def mm(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def mv(a, v):
    return [sum(a[i][k] * v[k] for k in range(3)) for i in range(3)]


def tr(a):
    return [[a[j][i] for j in range(3)] for i in range(3)]


def angle(u, v):
    nu, nv = math.sqrt(sum(x * x for x in u)), math.sqrt(sum(x * x for x in v))
    return math.degrees(math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(u, v)) / (nu * nv)))))


def lstsq(rows, rhs):
    """Normal equations with partial pivoting. Returns (x, rms residual, smallest pivot)."""
    n = len(rows[0])
    a = [[sum(r[i] * r[j] for r in rows) for j in range(n)] + [sum(r[i] * y for r, y in zip(rows, rhs))]
         for i in range(n)]
    piv = float("inf")
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(a[r][c]))
        a[c], a[p] = a[p], a[c]
        piv = min(piv, abs(a[c][c]))
        if abs(a[c][c]) < 1e-12:
            return None, None, 0.0
        for r in range(n):
            if r != c:
                f = a[r][c] / a[c][c]
                a[r] = [x - f * y for x, y in zip(a[r], a[c])]
    x = [a[i][n] / a[i][i] for i in range(n)]
    res = [sum(r[i] * x[i] for i in range(n)) - y for r, y in zip(rows, rhs)]
    return x, math.sqrt(sum(e * e for e in res) / len(res)), piv


# ---------------------------------------------------------------- robot

def read_config(ip, creds):
    if T.DEFAULT_KORTEX not in sys.path:
        sys.path.insert(0, T.DEFAULT_KORTEX)
    from kortex_api.autogen.client_stubs.ControlConfigClientRpc import ControlConfigClient
    # This calibration averages static readings, not a fixed-rate servo loop.
    # Use the tested TCP feedback path instead of an idle second UDP session.
    base, cyclic, close = R.connect(ip, *creds, T.DEFAULT_KORTEX, telemetry_tcp=True)
    try:
        cc = ControlConfigClient(base.router)
        tool, pay = cc.GetToolConfiguration(), cc.GetPayloadInformation()
    except Exception:
        close()
        raise
    cfg = {"tool_mass": tool.tool_mass,
           "tool_mass_center": [tool.tool_mass_center.x, tool.tool_mass_center.y, tool.tool_mass_center.z],
           "tool_transform": {f: getattr(tool.tool_transform, f) for f in
                              ("x", "y", "z", "theta_x", "theta_y", "theta_z")},
           "payload_mass": pay.payload_mass,
           "payload_mass_center": [pay.payload_mass_center.x, pay.payload_mass_center.y, pay.payload_mass_center.z]}
    return base, cyclic, close, cc, cfg


def show_config(cfg):
    print(f"  unealta (gripper): masa {cfg['tool_mass']:.3f} kg, centrul de greutate "
          + "(%.4f, %.4f, %.4f) m" % tuple(cfg["tool_mass_center"]))
    tt = cfg["tool_transform"]
    print(f"  transformarea uneltei: z {tt['z']:.4f} m (x {tt['x']:.4f}, y {tt['y']:.4f})")
    print(f"  sarcina utila: masa {cfg['payload_mass']:.3f} kg, centrul de greutate "
          + "(%.4f, %.4f, %.4f) m" % tuple(cfg["payload_mass_center"]))


def average_feedback(cyclic, seconds):
    keys = ("fx", "fy", "fz", "tx", "ty", "tz", "ax", "ay", "az", "thx", "thy", "thz")
    acc = dict.fromkeys(keys, 0.0)
    n, end = 0, time.monotonic() + seconds
    while time.monotonic() < end:
        if T.escape_pressed():
            raise RuntimeError("STOP apasat")
        fb = cyclic.RefreshFeedback()
        b, ic = fb.base, fb.interconnect
        vals = (b.tool_external_wrench_force_x, b.tool_external_wrench_force_y, b.tool_external_wrench_force_z,
                b.tool_external_wrench_torque_x, b.tool_external_wrench_torque_y, b.tool_external_wrench_torque_z,
                ic.imu_acceleration_x, ic.imu_acceleration_y, ic.imu_acceleration_z,
                b.tool_pose_theta_x, b.tool_pose_theta_y, b.tool_pose_theta_z)
        for k, v in zip(keys, vals):
            acc[k] += v
        n += 1
        time.sleep(0.01)
    if not n:
        raise RuntimeError("Nu s-a primit nicio citire Kinova in aceasta pozitie")
    return {k: v / n for k, v in acc.items()}, n


def measured_error(base, target):
    actual = {j.joint_identifier: j.value for j in base.GetMeasuredJointAngles().joint_angles}
    if set(actual) != set(range(len(target))) or not all(map(math.isfinite, actual.values())):
        raise RuntimeError("Kinova nu a returnat unghiuri valide pentru toate articulatiile")
    return max(abs(T.angle_diff(value, actual[i])) for i, value in enumerate(target))


def plan_joint_move(base, target, label):
    from kortex_api.autogen.messages import Base_pb2

    if len(target) != 7 or not all(map(math.isfinite, target)):
        raise RuntimeError("Tinta trebuie sa contina cele sapte unghiuri finite")
    delta = measured_error(base, target)
    if delta <= T.JOINT_TOL_DEG:
        return None, 0.0
    # Give a rest-to-rest spline time to accelerate and decelerate. A fixed
    # speed constraint can be rejected even though both endpoints are valid.
    duration = max(MIN_MOVE_S, 2.0 * delta / JOINT_TIMING_DEG_S)
    act = Base_pb2.Action(name=label)
    trajectory = act.execute_waypoint_list
    trajectory.duration = duration
    waypoint = trajectory.waypoints.add().angular_waypoint
    waypoint.angles.extend(value % 360.0 for value in target)
    waypoint.duration = duration
    report = base.ValidateWaypointList(trajectory)
    errors = report.trajectory_error_report.trajectory_error_elements
    if errors:
        details = "; ".join(e.message or str(e).strip() for e in errors[:3])
        raise RuntimeError(f"Traiectorie respinsa inainte de miscare ({duration:.1f} s): {details}")
    return act, duration


def move_joints(base, target, label):
    try:
        if T.escape_pressed():
            raise RuntimeError("STOP apasat")
        action, duration = plan_joint_move(base, target, label)
        if action is None:
            print(f"  {label}: bratul este deja la tinta.", flush=True)
            return
        print(f"  {label}: traiectorie validata, {duration:.1f} s.", flush=True)
        R.run_action(base, action, timeout_s=duration + 20.0)
        error = measured_error(base, target)
        if error > T.JOINT_TOL_DEG:
            raise RuntimeError(f"Pozitia nu a fost atinsa (abatere maxima {error:.2f} deg)")
    except Exception as exc:
        raise RuntimeError(f"{label}: {exc}") from exc


# ---------------------------------------------------------------- estimate

def estimate(samples, cfg, scale_mass=None):
    """Return the estimate for the frame hypothesis that fits best, plus all hypotheses."""
    out = []
    for order in ("xyz_ext", "xyz_int"):
        rots = [rot(s["thx"], s["thy"], s["thz"], order) for s in samples]
        # check of the Euler convention with the end-effector IMU: angles between poses must agree
        pred = [mv(tr(r), [0, 0, G]) for r in rots]
        imu = [[s["ax"], s["ay"], s["az"]] for s in samples]
        diffs = [angle(pred[i], pred[j]) - angle(imu[i], imu[j])
                 for i in range(len(samples)) for j in range(i + 1, len(samples))]
        euler_rms = math.sqrt(sum(d * d for d in diffs) / len(diffs))
        for frame in ("tool", "base"):
            f_base, tau_tool = [], []
            for s, r in zip(samples, rots):
                f, t = [s["fx"], s["fy"], s["fz"]], [s["tx"], s["ty"], s["tz"]]
                f_base.append(mv(r, f) if frame == "tool" else f)
                tau_tool.append(t if frame == "tool" else mv(tr(r), t))
            # gravity of the missing mass is constant in the base frame
            spread = math.sqrt(sum(sum((fb[k] - sum(x[k] for x in f_base) / len(f_base)) ** 2 for k in range(3))
                                   for fb in f_base) / len(f_base))
            fz = sum(fb[2] for fb in f_base) / len(f_base)
            fxy = math.hypot(sum(fb[0] for fb in f_base) / len(f_base), sum(fb[1] for fb in f_base) / len(f_base))
            a_fit = -fz / G             # F = a g, with g pointing down
            if frame == "tool":         # a bias fixed in the tool frame can be separated: F_tool = a g_tool + f0
                frows, frhs = [], []
                for s, r in zip(samples, rots):
                    g = mv(tr(r), [0, 0, -G])
                    for k in range(3):
                        frows.append([g[k]] + [1 if k == i else 0 for i in range(3)])
                        frhs.append([s["fx"], s["fy"], s["fz"]][k])
                xf, _, _ = lstsq(frows, frhs)
                if xf:
                    a_fit = xf[0]
            # torque in the tool frame: tau = p x g_tool + tau0  ->  6 unknowns
            rows, rhs = [], []
            for r, t in zip(rots, tau_tool):
                g = mv(tr(r), [0, 0, -G])
                cross = [[0, g[2], -g[1]], [-g[2], 0, g[0]], [g[1], -g[0], 0]]   # p x g = -[g]x p
                for k in range(3):
                    rows.append(cross[k] + [1 if k == i else 0 for i in range(3)])
                    rhs.append(t[k])
            x, rms, piv = lstsq(rows, rhs)
            out.append({"euler": order, "euler_check_rms_deg": euler_rms, "frame": frame, "force_spread_N": spread,
                        "fz_mean_N": fz, "fxy_mean_N": fxy, "a_fit_kg": a_fit, "p_fit": x[:3] if x else None,
                        "tau0": x[3:] if x else None, "torque_rms_Nm": rms, "min_pivot": piv})
    best = min(out, key=lambda h: (h["euler_check_rms_deg"] > 2.0, h["force_spread_N"]
                                   + (10 * h["torque_rms_Nm"] if h["torque_rms_Nm"] is not None else 99)))
    m0, c0 = cfg["payload_mass"], cfg["payload_mass_center"]
    results = []
    for sign, meaning in ((+1, "forta aplicata asupra robotului"), (-1, "forta aplicata de robot")):
        dm = sign * best["a_fit_kg"]
        m = scale_mass if scale_mass is not None else m0 + dm
        p_true = [m0 * c + sign * pf for c, pf in zip(c0, best["p_fit"])] if best["p_fit"] else None
        com = [v / m for v in p_true] if (p_true and m > 1e-3) else None
        results.append({"sign": sign, "convention": meaning, "delta_mass_kg": dm, "mass_kg": m, "com_m": com})
    return best, out, results


def plausible(r):
    return (r["com_m"] is not None and MASS_RANGE[0] < r["mass_kg"] <= MASS_RANGE[1]
            and max(abs(v) for v in r["com_m"]) <= COM_MAX)


def cmd_citeste():
    creds = R.ask_creds()
    base, cyclic, close, cc, cfg = read_config(IP, creds)
    try:
        show_config(cfg)
        fbk, n = average_feedback(cyclic, 2.0)
        print("  forta externa estimata acum: (%.2f, %.2f, %.2f) N, cuplu (%.3f, %.3f, %.3f) N m" % tuple(
            fbk[k] for k in ("fx", "fy", "fz", "tx", "ty", "tz")))
    finally:
        close()
    return 0


def cmd_calibreaza():
    ref = json.loads(T.REF_DEFAULT.read_text(encoding="utf-8"))
    creds = R.ask_creds()
    s = AU.answer("Masa cantarita a suportului cu telefonul, in kg (Enter daca nu ai cantarit)", os.environ.get("LAB_MASA_KG", "")).strip().replace(",", ".")
    scale_mass = float(s) if s else None
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out = HERE / "date" / f"sarcina_{stamp}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    base = close = None
    log = {"stamp": stamp, "scale_mass_kg": scale_mass, "reference": str(T.REF_DEFAULT),
           "samples": [], "status": "pornit"}
    try:
        targets = []
        for d6, d7 in OFFSETS:
            q = list(ref["joints_deg"])
            q[5] += d6
            q[6] += d7
            ok, why = L.ok_joints(q, None)
            if not ok:
                raise RuntimeError(f"pozitia ({d6:+d}, {d7:+d}) deg: {why}")
            targets.append((d6, d7, q))
        print(f"\nBratul trece prin {len(targets)} pozitii statice din pozitia de referinta: articulatia 6 cu"
              f" 0/+35/-25 deg si articulatia 7 cu 0/+90/-90 deg, cu deplasari lente, validate de Kinova, si cate"
              f" {SETTLE_S + AVERAGE_S:.1f} s de repaus in fiecare. Cablurile trebuie sa aiba bucla libera"
              " pentru rotirea cu 90 deg a articulatiei 7.")
        if not AU.gate("Scrie MOVE pentru a porni, orice altceva anuleaza", "MOVE", motion=True):
            log["status"] = "anulat"
            return 1
        base, cyclic, close, cc, cfg = read_config(IP, creds)
        log["config_before"] = cfg
        out.write_text(json.dumps(log, indent=2), encoding="utf-8")   # old configuration saved first
        print("Configuratia actuala:")
        show_config(cfg)
        for i, (d6, d7, q) in enumerate(targets, 1):
            log["stage"] = f"pozitia {i}/{len(targets)} (j6 {d6:+d}, j7 {d7:+d})"
            move_joints(base, q, log["stage"])
            time.sleep(SETTLE_S)
            fbk, n = average_feedback(cyclic, AVERAGE_S)
            fbk.update({"j6_offset": d6, "j7_offset": d7, "n": n})
            log["samples"].append(fbk)
            print(f"  {i}/{len(targets)} (j6 {d6:+d}, j7 {d7:+d}): forta (%.2f, %.2f, %.2f) N" % (
                fbk["fx"], fbk["fy"], fbk["fz"]))
        log["stage"] = "inapoi in pozitia de referinta"
        move_joints(base, ref["joints_deg"], log["stage"])
        log["stage"] = "estimare"
        best, hyps, results = estimate(log["samples"], cfg, scale_mass)
        log.update({"best_hypothesis": best, "hypotheses": hyps, "results": results})
        print(f"\nCadrul fortei: {best['frame']}, conventia Euler {best['euler']} (verificare cu IMU: "
              f"{best['euler_check_rms_deg']:.2f} deg); abaterea fortei intre pozitii {best['force_spread_N']:.2f} N,"
              f" componenta orizontala medie {best['fxy_mean_N']:.2f} N (indica deplasarea estimarii);"
              f" eroarea cuplului {best['torque_rms_Nm']:.3f} N m.")
        for r in results:
            com = "(%.4f, %.4f, %.4f) m" % tuple(r["com_m"]) if r["com_m"] else "necunoscut"
            print(f"  daca semnul e '{r['convention']}': masa {r['mass_kg']:.3f} kg, centrul de greutate {com}"
                  + ("" if plausible(r) else "  -> NEPLAUZIBIL"))
        good = [r for r in results if plausible(r)]
        if len(good) != 1:
            print("\nNu pot alege o singura valoare plauzibila. Configuratia nu se schimba;"
                  " introdu valorile din cantar si CAD cu: sarcina_utila.py calibreaza (cu masa cantarita).")
            log["status"] = "estimare neconcludenta"
            return 3
        r = good[0]
        print(f"\nPropunere: sarcina utila {r['mass_kg']:.3f} kg, centrul de greutate"
              " (%.4f, %.4f, %.4f) m in cadrul uneltei." % tuple(r["com_m"]))
        if not AU.gate("Scrie SETEAZA pentru a o scrie in configuratia robotului (bratul sta pe loc)", "SETEAZA"):
            log["status"] = "estimat, nesetat"
            return 0
        from kortex_api.autogen.messages import ControlConfig_pb2
        pi = ControlConfig_pb2.PayloadInformation()
        pi.payload_mass = r["mass_kg"]
        pi.payload_mass_center.x, pi.payload_mass_center.y, pi.payload_mass_center.z = r["com_m"]
        cc.SetPayloadInformation(pi)
        time.sleep(1.0)
        after = cc.GetPayloadInformation()
        log["config_after"] = {"payload_mass": after.payload_mass, "payload_mass_center":
                               [after.payload_mass_center.x, after.payload_mass_center.y, after.payload_mass_center.z]}
        fbk, _ = average_feedback(cyclic, 2.0)
        log["check_after"] = fbk
        print(f"Setat: {after.payload_mass:.3f} kg. Forta externa estimata acum in pozitia de referinta:"
              " (%.2f, %.2f, %.2f) N" % (fbk["fx"], fbk["fy"], fbk["fz"]))
        log["status"] = "setat"
        return 0
    except Exception as exc:  # noqa: BLE001
        try:
            if base is not None:
                base.Stop()
        except Exception:
            pass
        log["status"] = f"oprit: {exc}"
        print("OPRIRE:", exc)
        return 1
    finally:
        try:
            out.write_text(json.dumps(log, indent=2), encoding="utf-8")
        finally:
            if close is not None:
                close()
        print(f"Jurnal: {out}")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["citeste"]:
        return cmd_citeste()
    if argv[:1] == ["calibreaza"]:
        return cmd_calibreaza()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
