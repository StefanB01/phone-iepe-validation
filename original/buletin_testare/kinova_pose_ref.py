"""Reference pose of the Kinova Gen3 for the T8 tests.

  candidat NUME   A, B sau C: duce unealta in pozitia candidatului (cu MOVE);
                  alt nume: doar aliniaza orientarea la (180, 0, 90) deg;
                  apoi ruleaza o proba scurta la 3 Hz
  du-te           readuce bratul, incet, in pozitia din pozitie_referinta.json
  verifica        arata abaterea fata de pozitia de referinta, fara miscare

The reference is stored as joint angles (7 DOF: the same tool pose can come
from several arm configurations) plus the tool pose. Every motion asks for a
typed confirmation; Escape stops the arm.
"""
from __future__ import annotations

import getpass
import json
import math
import os
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import kinova_sine_test as T  # noqa: E402

TARGET_THETA = (180.0, 0.0, 90.0)
# Candidate tool positions (m, base frame). All lie inside the region the
# September motion already covered (x 0.23-0.67 m, z down to 0.17 m).
CANDIDATES = {"A": (0.25, -0.01, 0.37), "B": (0.40, 0.0, 0.30), "C": (0.30, 0.0, 0.20)}
MOVE_SPEED_M_S = 0.05
ALIGN_TOL_DEG = 1.0
JOINT_SPEED_DEG_S = 10.0


def connect(ip, user, password, kortex, *, telemetry_tcp=False):
    if kortex not in sys.path:
        sys.path.insert(0, kortex)
    from kortex_api.RouterClient import RouterClient
    from kortex_api.SessionManager import SessionManager
    from kortex_api.TCPTransport import TCPTransport
    from kortex_api.UDPTransport import UDPTransport
    from kortex_api.autogen.client_stubs.BaseClientRpc import BaseClient
    from kortex_api.autogen.client_stubs.BaseCyclicClientRpc import BaseCyclicClient
    from kortex_api.autogen.messages import Session_pb2
    links = []
    endpoints = [(TCPTransport(), 10000)]
    if not telemetry_tcp:
        endpoints.append((UDPTransport(), 10001))
    for transport, port in endpoints:
        router = RouterClient(transport, RouterClient.basicErrorCallback)
        transport.connect(ip, port)
        session = SessionManager(router)
        info = Session_pb2.CreateSessionInfo()
        info.username, info.password = user, password
        info.session_inactivity_timeout = 60_000
        info.connection_inactivity_timeout = 2_000
        session.CreateSession(info)
        links.append((transport, router, session))
    base = BaseClient(links[0][1])
    cyclic = BaseCyclicClient(links[-1][1])
    unregister = T.register_stop(base.Stop)

    def close():
        unregister()
        for transport, _, session in links:
            try:
                session.CloseSession()
            except Exception:
                pass
            transport.disconnect()
    return base, cyclic, close


def state(cyclic):
    fb = cyclic.RefreshFeedback()
    b = fb.base
    pose = {"x": b.tool_pose_x, "y": b.tool_pose_y, "z": b.tool_pose_z,
            "theta_x": b.tool_pose_theta_x, "theta_y": b.tool_pose_theta_y, "theta_z": b.tool_pose_theta_z}
    return [float(a.position) for a in fb.actuators], pose


def run_action(base, action, timeout_s=120.0):
    from kortex_api.autogen.messages import Errors_pb2
    from kortex_api.autogen.messages import Base_pb2
    done = threading.Event()
    result = {}

    def on_action(n):
        if n.action_event in (Base_pb2.ACTION_END, Base_pb2.ACTION_ABORT):
            result["event"] = n.action_event
            result["abort_details"] = n.abort_details
            done.set()

    servo = Base_pb2.ServoingModeInformation()
    servo.servoing_mode = Base_pb2.SINGLE_LEVEL_SERVOING
    base.SetServoingMode(servo)
    handle = base.OnNotificationActionTopic(on_action, Base_pb2.NotificationOptions())
    try:
        if T.escape_pressed():
            raise RuntimeError("STOP apasat; miscarea nu a pornit")
        base.ExecuteAction(action)
        t_end = time.monotonic() + timeout_s
        while not done.wait(0.05):
            if T.escape_pressed():
                base.Stop()
                raise RuntimeError("STOP apasat; bratul a fost oprit")
            if time.monotonic() > t_end:
                base.Stop()
                raise TimeoutError("miscarea a depasit timpul permis; bratul a fost oprit")
        if result.get("event") != Base_pb2.ACTION_END:
            code = result.get("abort_details")
            try:
                detail = Errors_pb2.SubErrorCodes.Name(code) if code is not None else "nespecificat"
            except ValueError:
                detail = "cod necunoscut"
            raise RuntimeError(f"miscarea a fost abandonata de robot: {detail} ({code})")
    finally:
        try:
            base.Unsubscribe(handle)
        except Exception:
            pass


def go_reference(base, cyclic, ref, joint_speed=JOINT_SPEED_DEG_S, line_speed=MOVE_SPEED_M_S):
    """Bring the tool to the reference pose without large joint rotations.

    Far from the reference (over 2 cm, or a joint over 20 deg away), the tool first goes in a straight line to the
    reference position and orientation (checked with the robot's inverse kinematics every 2 cm); the last step is
    a joint move of a few degrees to the exact reference joints. A direct joint move from far away can take a long
    way round on the joints without limits (joint 1 from 316 deg to 0.5 deg), which the robot refuses."""
    import math
    from kortex_api.autogen.messages import Base_pb2
    import linie_lunga as L
    q, pose = state(cyclic)
    rp = ref["tool_pose"]
    theta = ref.get("level_theta") or [rp["theta_x"], rp["theta_y"], rp["theta_z"]]
    d = math.dist((pose["x"], pose["y"], pose["z"]), (rp["x"], rp["y"], rp["z"]))
    dj = max(abs(T.angle_diff(r, j)) for r, j in zip(ref["joints_deg"], q))
    joints_only = False
    if d > 0.02 or dj > 20:
        n = max(1, math.ceil(d / 0.02))
        guess = list(q)
        line_problem = None
        for i in range(1, n + 1):
            pt = tuple(pose[k] + (rp[k] - pose[k]) * i / n for k in ("x", "y", "z"))
            th = tuple(theta)
            sol = L.solve(base, pt, th, guess)
            if sol is None:
                line_problem = f"drumul in linie dreapta spre referinta nu are solutie la {pt}"
                break
            good, why = L.ok_joints(sol, guess)
            if not good:
                line_problem = f"drumul in linie dreapta spre referinta: {why}"
                break
            guess = sol
        if line_problem:
            # Example: the Kinova Home pose (0, 15, 180, 230, 0, 55, 90): the tool points forward, the line path
            # needs a wrist flip. The long way round only happens on the joints without limits (1, 3, 5, 7); when
            # these are already close to the reference, a slow joint move is direct (the limited joints 2, 4, 6
            # cannot go round). Checked here before any motion.
            free = max(abs(T.angle_diff(ref["joints_deg"][i], q[i])) for i in (0, 2, 4, 6))
            if free > 20:
                raise RuntimeError(f"{line_problem}; articulatiile fara limite sunt la {free:.0f} deg de referinta")
            print(f"{line_problem}.")
            print(f"Merg pe articulatii (articulatiile 1, 3, 5, 7 sunt la cel mult {free:.1f} deg de referinta), "
                  f"la 5 deg/s: cea mai mare rotire {dj:.0f} deg. Telefonul se roteste odata cu unealta: "
                  "urmareste cablul si masa.")
            joints_only = True
            joint_speed = min(joint_speed, 5.0)
    if (d > 0.02 or dj > 20) and not joints_only:
        print(f"Unealta merge in linie dreapta {d * 100:.0f} cm spre pozitia de referinta, la {line_speed:g} m/s.")
        act = Base_pb2.Action()
        act.name = "spre referinta, linie dreapta"
        tp = act.reach_pose.target_pose
        tp.x, tp.y, tp.z = rp["x"], rp["y"], rp["z"]
        tp.theta_x, tp.theta_y, tp.theta_z = theta
        act.reach_pose.constraint.speed.translation = line_speed
        act.reach_pose.constraint.speed.orientation = 10.0
        run_action(base, act, timeout_s=1.5 * d / line_speed + 30)
        time.sleep(1.0)
        q, pose = state(cyclic)
        dj = max(abs(T.angle_diff(r, j)) for r, j in zip(ref["joints_deg"], q))
    if dj > 60 and not joints_only:
        raise RuntimeError(f"dupa drumul in linie dreapta, o articulatie e inca la {dj:.0f} deg de referinta")
    if dj > 20 and not joints_only:
        # same tool pose, another arm configuration (7 joints): a slow joint move with the tool almost still
        print(f"Unealta e in pozitia de referinta; bratul isi schimba configuratia cu {dj:.0f} deg pe articulatii, la 5 deg/s.")
        joint_speed = min(joint_speed, 5.0)
    if dj > T.JOINT_TOL_DEG:
        act = Base_pb2.Action()
        act.name = "pozitie de referinta"
        for i, value in enumerate(ref["joints_deg"]):
            ja = act.reach_joint_angles.joint_angles.joint_angles.add()
            ja.joint_identifier = i
            ja.value = value % 360.0
        # duration constraint: on 28 Nov 2026 the robot refused the speed constraint (METHOD_FAILED)
        act.reach_joint_angles.constraint.type = Base_pb2.JOINT_CONSTRAINT_DURATION
        act.reach_joint_angles.constraint.value = max(2.0, dj / joint_speed + 1.0)
        run_action(base, act, timeout_s=1.5 * dj / joint_speed + 20)
        time.sleep(1.0)
    return state(cyclic)


def ask_creds():
    T.start_stop_window()
    env_user, env_pass = os.environ.get("KINOVA_USER"), os.environ.get("KINOVA_PASSWORD")
    if env_user and env_pass:   # set in memory by ziua_laborator.py for its child processes only
        print(f"Utilizator Kinova: {env_user} (din sesiunea zilei de laborator)")
        return env_user, env_pass
    user = input("Utilizator Kinova (cel de la Kinova Web App; din fabrica 'admin'): ").strip()
    return user, getpass.getpass("Parola Kinova (nu se afiseaza): ")


def show(joints, pose):
    print("Articulatii (deg): " + ", ".join(f"{j:.2f}" for j in joints))
    print("Unealta: x=%.4f y=%.4f z=%.4f m, theta=(%.2f, %.2f, %.2f) deg" % (
        pose["x"], pose["y"], pose["z"], pose["theta_x"], pose["theta_y"], pose["theta_z"]))


def cmd_candidat(name, ip, kortex):
    from kortex_api.autogen.messages import Base_pb2
    creds = ask_creds()
    base, cyclic, close = connect(ip, *creds, kortex)
    try:
        joints, pose = state(cyclic)
        show(joints, pose)
        err = max(abs(T.angle_diff(pose[k], t)) for k, t in zip(("theta_x", "theta_y", "theta_z"), TARGET_THETA))
        target = CANDIDATES.get(name.upper())
        if target is not None:
            dist = max(abs(pose[k] - v) for k, v in zip(("x", "y", "z"), target))
            if dist > 0.005 or err > ALIGN_TOL_DEG:
                print(f"Candidatul {name.upper()}: unealta merge la x={target[0]:.2f} y={target[1]:.2f} z={target[2]:.2f} m, "
                      f"orientare (180, 0, 90) deg, cu {MOVE_SPEED_M_S*100:.0f} cm/s si 10 deg/s.")
                print(f"Deplasare de pana la {dist*100:.1f} cm si rotire de pana la {err:.1f} deg. Spatiu liber, mana pe oprirea de urgenta.")
                if err > 45:
                    print("Rotirea ar fi peste 45 deg: aseaza intai unealta mai aproape de pozitia in jos.")
                    return 1
                if input("Scrie MOVE pentru deplasare, orice altceva anuleaza: ").strip() != "MOVE":
                    print("Anulat.")
                    return 1
                action = Base_pb2.Action()
                action.name = f"candidat {name.upper()}"
                tp = action.reach_pose.target_pose
                tp.x, tp.y, tp.z = target
                tp.theta_x, tp.theta_y, tp.theta_z = TARGET_THETA
                action.reach_pose.constraint.speed.translation = MOVE_SPEED_M_S
                action.reach_pose.constraint.speed.orientation = 10.0
                run_action(base, action)
                time.sleep(1.0)
                joints, pose = state(cyclic)
                show(joints, pose)
                err = 0.0
        if err > ALIGN_TOL_DEG:
            print(f"Orientarea uneltei difera cu {err:.1f} deg de (180, 0, 90). Unealta se roteste pe loc, la 10 deg/s.")
            if err > 45:
                print("Diferenta e peste 45 deg: aseaza bratul mai aproape de unealta in jos si porneste din nou.")
                return 1
            if input("Scrie ALIGN pentru rotire, orice altceva anuleaza: ").strip() != "ALIGN":
                print("Anulat.")
                return 1
            action = Base_pb2.Action()
            action.name = "aliniere orientare"
            tp = action.reach_pose.target_pose
            tp.x, tp.y, tp.z = pose["x"], pose["y"], pose["z"]
            tp.theta_x, tp.theta_y, tp.theta_z = TARGET_THETA
            action.reach_pose.constraint.speed.translation = 0.02
            action.reach_pose.constraint.speed.orientation = 10.0
            run_action(base, action)
            time.sleep(1.0)
            joints, pose = state(cyclic)
            show(joints, pose)
    finally:
        close()
    print(f"\nProba scurta la 3 Hz pentru candidatul '{name}'.")
    return T.main(["--freqs", "3", "--accel", "0.1", "--ramp", "1", "--hold", "8", "--pause", "1",
                   "--rest", "3", "--tag", f"candidat_{name}", "--fara-referinta", "--ip", ip,
                   "--kortex-site-packages", kortex], creds=creds)


def cmd_du_te(ip, kortex, ref_path):
    ref = json.loads(Path(ref_path).read_text(encoding="utf-8"))
    creds = ask_creds()
    base, cyclic, close = connect(ip, *creds, kortex)     # connect() puts the Kortex API on sys.path
    try:
        from kortex_api.autogen.messages import Base_pb2
        joints, pose = state(cyclic)
        show(joints, pose)
        dj = [T.angle_diff(r, j) for r, j in zip(ref["joints_deg"], joints)]
        print(f"Pozitia de referinta '{ref['name']}': cea mai mare rotire necesara {max(map(abs, dj)):.1f} deg.")
        if max(map(abs, dj)) <= T.JOINT_TOL_DEG:
            print("Bratul e deja in pozitia de referinta.")
            return 0
        if max(map(abs, dj)) > 90:
            print("Atentie: o articulatie se roteste cu peste 90 deg. Urmareste traseul bratului.")
        print(f"Bratul merge in pozitia de referinta cu {JOINT_SPEED_DEG_S:.0f} deg/s. Spatiu liber, mana pe oprirea de urgenta.")
        import autonom as AU
        if not AU.gate("Scrie MOVE pentru miscare, orice altceva anuleaza", "MOVE", motion=True):
            print("Anulat.")
            return 1
        # Small steps (at most 30 deg on any joint): every step is unambiguous for the robot, and each joint turns
        # the short way (the way that stays inside the limits of joints 2, 4 and 6). A long single move from a
        # far pose (for example the Home pose) was refused by the robot with METHOD_FAILED (28 Nov 2026).
        start = list(joints)

        def move(target, label, mode):
            action = Base_pb2.Action()
            action.name = label
            for i, v in enumerate(target):
                ja = action.reach_joint_angles.joint_angles.joint_angles.add()
                ja.joint_identifier = i
                ja.value = v % 360.0
            if mode == "speed":
                action.reach_joint_angles.constraint.type = Base_pb2.JOINT_CONSTRAINT_SPEED
                action.reach_joint_angles.constraint.value = JOINT_SPEED_DEG_S
            elif mode == "duration":
                cur, _ = state(cyclic)
                big = max(abs(T.angle_diff(t, c)) for t, c in zip(target, cur))
                action.reach_joint_angles.constraint.type = Base_pb2.JOINT_CONSTRAINT_DURATION
                action.reach_joint_angles.constraint.value = max(2.0, big / JOINT_SPEED_DEG_S + 1.0)
            run_action(base, action, timeout_s=90.0)

        # Small steps (at most 30 deg on any joint), each joint the short way (inside the limits of joints 2, 4, 6).
        # On 28 Nov 2026 the robot refused the move from the Home pose with METHOD_FAILED: the first step tries the
        # speed constraint, then the duration constraint, then no constraint, and keeps the first one that works.
        n_steps = max(1, math.ceil(max(map(abs, dj)) / 30.0))
        print(f"Miscare in {n_steps} pasi de cel mult 30 deg.")
        modes = ["speed", "duration", "none"]
        for k in range(1, n_steps + 1):
            target = [j0 + d * k / n_steps for j0, d in zip(start, dj)]
            for mode in list(modes):
                try:
                    print(f"  pasul {k}/{n_steps} (constrangere: {mode})")
                    move(target, f"pozitie de referinta {k}/{n_steps}", mode)
                    modes = [mode]
                    break
                except RuntimeError as exc:
                    if "STOP" in str(exc) or len(modes) == 1 or mode == modes[-1]:
                        raise
                    print(f"    refuzat: {exc}; incerc altfel")
        time.sleep(1.0)
        joints, pose = state(cyclic)
        show(joints, pose)
        ok, msg = T.check_reference(ref_path, joints, pose)
        print(("OK, " if ok else "NU, ") + msg)
        return 0 if ok else 3
    finally:
        close()


def cmd_verifica(ip, kortex, ref_path):
    creds = ask_creds()
    base, cyclic, close = connect(ip, *creds, kortex)
    try:
        joints, pose = state(cyclic)
        show(joints, pose)
        ok, msg = T.check_reference(ref_path, joints, pose)
        print(("OK, " if ok else "NU, ") + msg)
        return 0 if ok else 3
    finally:
        close()


def cmd_pregateste(ip, kortex):
    """Arm state before an unattended series: clears a fault left by an earlier manual or emergency stop.

    Runs only when the operator starts the series, never in the middle of it."""
    creds = ask_creds()
    base, cyclic, close = connect(ip, *creds, kortex)
    try:
        from kortex_api.autogen.messages import Common_pb2
        state = Common_pb2.ArmState.Name(base.GetArmState().active_state)
        print(f"Starea bratului: {state}")
        if state == "ARMSTATE_IN_FAULT":
            print("Bratul are o eroare activa (de la oprirea de mai devreme). O sterg.")
            base.ClearFaults()
            time.sleep(2.0)
            state = Common_pb2.ArmState.Name(base.GetArmState().active_state)
            print(f"Starea bratului dupa stergere: {state}")
        if state not in ("ARMSTATE_SERVOING_READY", "ARMSTATE_SERVOING_LOW_LEVEL"):
            print("Bratul nu e gata de miscare. Verifica butonul de urgenta si Kinova Web App.")
            return 3
        return 0
    finally:
        close()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    ip, kortex, ref = "192.168.1.10", T.DEFAULT_KORTEX, T.REF_DEFAULT
    if argv[:1] == ["pregateste"]:
        try:
            return cmd_pregateste(ip, kortex)
        except Exception as exc:
            print("OPRIRE:", exc)
            return 1
    if not argv or argv[0] not in ("candidat", "du-te", "verifica") or (argv[0] == "candidat" and len(argv) < 2):
        print(__doc__)
        return 2
    try:
        if argv[0] == "candidat":
            return cmd_candidat(argv[1], ip, kortex)
        if argv[0] == "du-te":
            return cmd_du_te(ip, kortex, ref)
        return cmd_verifica(ip, kortex, ref)
    except FileNotFoundError:
        print("Nu exista inca pozitie_referinta.json; ea se alege dupa probele candidat.")
        return 2
    except Exception as exc:
        print("OPRIRE:", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
