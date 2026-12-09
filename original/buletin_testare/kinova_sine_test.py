"""T8 pre-check: small sinusoidal translation of the Kinova Gen3 end effector.

Checks how faithfully the arm follows a commanded sine at a few frequencies.
Logs the arm feedback (tool pose, tool twist, end-effector IMU) at up to 1 kHz
and every command sent, on one clock (time.perf_counter_ns).

Safety: the motion is a pure translation along one base axis, around the
current pose, with an amplitude of a few millimetres. The script asks for the
credentials at run time, shows the plan and moves only after the operator
types MOVE. A large STOP window (always on top), any key in the console or
Ctrl+C stops the arm at once. Any exception stops it.
"""
from __future__ import annotations

import argparse
import csv
import getpass
import json
import os
import math
import sys
import threading
import time
from pathlib import Path

DEFAULT_KORTEX = str(Path.home() / "PycharmProjects" / "Robot" / ".venv" / "Lib" / "site-packages")


def plan_segments(freqs, accel, max_amp_m, ramp_s, hold_s, pause_s, scale):
    segs = []
    t = 0.0
    for f in freqs:
        w = 2 * math.pi * f
        amp = min(accel / (w * w), max_amp_m) * scale
        # whole cycles in the ramps and in the hold, so the position ends at zero
        ramp = math.ceil(ramp_s * f) / f
        hold = math.ceil(hold_s * f) / f
        segs.append({"f_hz": f, "amp_m": amp, "t0": t, "ramp_s": ramp, "hold_s": hold,
                     "t_end": t + 2 * ramp + hold, "peak_speed_m_s": amp * w,
                     "peak_accel_m_s2": amp * w * w})
        t += 2 * ramp + hold + pause_s
    return segs, t


def envelope(tau, ramp, hold):
    """Raised-cosine envelope E and its derivative dE/dt."""
    if tau < 0 or tau > 2 * ramp + hold:
        return 0.0, 0.0
    if tau < ramp:
        return 0.5 - 0.5 * math.cos(math.pi * tau / ramp), 0.5 * math.pi / ramp * math.sin(math.pi * tau / ramp)
    if tau <= ramp + hold:
        return 1.0, 0.0
    u = tau - ramp - hold
    return 0.5 + 0.5 * math.cos(math.pi * u / ramp), -0.5 * math.pi / ramp * math.sin(math.pi * u / ramp)


def command_at(t, segs):
    """Commanded displacement x and velocity v at time t of the motion phase."""
    for s in segs:
        tau = t - s["t0"]
        if 0 <= tau <= 2 * s["ramp_s"] + s["hold_s"]:
            w = 2 * math.pi * s["f_hz"]
            e, de = envelope(tau, s["ramp_s"], s["hold_s"])
            x = e * s["amp_m"] * math.sin(w * tau)
            v = de * s["amp_m"] * math.sin(w * tau) + e * s["amp_m"] * w * math.cos(w * tau)
            return s["f_hz"], x, v
    return 0.0, 0.0, 0.0


STOP_EVENT = threading.Event()
_STOP_CALLBACKS = []
_WINDOW_STARTED = False


def register_stop(fn):
    """fn (usually base.Stop) runs at once, from the STOP window thread, when STOP is pressed."""
    _STOP_CALLBACKS.append(fn)

    def unregister():
        if fn in _STOP_CALLBACKS:
            _STOP_CALLBACKS.remove(fn)
    return unregister


def trigger_stop():
    STOP_EVENT.set()
    for fn in list(_STOP_CALLBACKS):
        try:
            fn()
        except Exception:
            pass


def start_stop_window():
    """Large red STOP button, always on top. Click, Space, Enter or Escape in it stops the arm.

    The window cannot be closed by mistake; it disappears when the script ends.
    Once pressed, STOP stays active: the script must be started again.
    """
    global _WINDOW_STARTED
    if _WINDOW_STARTED:
        return True
    try:
        import tkinter as tk
    except Exception:
        print("Atentie: fereastra STOP nu poate fi afisata (lipseste tkinter). Opreste cu orice tasta in consola.")
        return False
    ready = threading.Event()

    def ui():
        root = tk.Tk()
        root.title("STOP brat Kinova")
        root.attributes("-topmost", True)
        root.geometry("460x300+30+30")
        button = tk.Button(root, text="STOP", font=("Arial", 72, "bold"), bg="#d00000", fg="white",
                           activebackground="#900000", activeforeground="white")

        def press(_event=None):
            trigger_stop()
            button.config(text="OPRIT", bg="#555555", activebackground="#555555")
        button.config(command=press)
        button.pack(fill="both", expand=True)
        for key in ("<space>", "<Return>", "<Escape>"):
            root.bind(key, press)
        root.protocol("WM_DELETE_WINDOW", lambda: None)
        ready.set()
        root.mainloop()

    threading.Thread(target=ui, daemon=True, name="fereastra-STOP").start()
    _WINDOW_STARTED = ready.wait(3.0)
    if _WINDOW_STARTED:
        print("Fereastra STOP e deschisa (colt stanga sus): click, Space, Enter sau Escape in ea opreste bratul.")
    return _WINDOW_STARTED


def escape_pressed() -> bool:
    """True after STOP in the window, or after any key in the console."""
    if STOP_EVENT.is_set():
        return True
    try:
        import msvcrt
    except ImportError:
        return False
    if msvcrt.kbhit():
        while msvcrt.kbhit():
            msvcrt.getch()
        trigger_stop()
        return True
    return False


def _latest_ref():
    """Newest reference pose: pozitie_referinta_vN.json with the highest N, else pozitie_referinta.json."""
    here = Path(__file__).resolve().parent
    found = []
    for f in here.glob("pozitie_referinta_v*.json"):
        tail = f.stem.rsplit("_v", 1)[1]
        if tail.isdigit():
            found.append((int(tail), f))
    return max(found)[1] if found else here / "pozitie_referinta.json"


REF_DEFAULT = _latest_ref()
JOINT_TOL_DEG = 0.5
POSE_TOL_M = 0.001


def angle_diff(a, b):
    return (a - b + 180.0) % 360.0 - 180.0


def check_reference(ref_path, joints, pose):
    """Return (ok, message) for the current joints and tool pose against the reference file."""
    ref = json.loads(Path(ref_path).read_text(encoding="utf-8"))
    dj = [abs(angle_diff(j, r)) for j, r in zip(joints, ref["joints_deg"])]
    dp = max(abs(pose[k] - ref["tool_pose"][k]) for k in ("x", "y", "z"))
    ok = len(joints) == len(ref["joints_deg"]) and max(dj) <= JOINT_TOL_DEG and dp <= POSE_TOL_M
    msg = (f"abatere fata de pozitia de referinta '{ref.get('name', '?')}': "
           f"articulatii max {max(dj):.2f} deg (limita {JOINT_TOL_DEG}), unealta {dp*1000:.2f} mm (limita {POSE_TOL_M*1000:.0f})")
    return ok, msg


def main(argv=None, creds=None, confirmed=False) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ip", default="192.168.1.10")
    p.add_argument("--axis", choices=("x", "y", "z"), default="x", help="axa bazei robotului")
    p.add_argument("--freqs", type=float, nargs="+", default=[1, 2, 3, 5])
    p.add_argument("--accel", type=float, default=0.2, help="acceleratia de varf tinta, m/s^2")
    p.add_argument("--max-amp-mm", type=float, default=5.0)
    p.add_argument("--scale", type=float, default=1.0, help="<1 pentru o proba redusa")
    p.add_argument("--ramp", type=float, default=2.0)
    p.add_argument("--hold", type=float, default=10.0)
    p.add_argument("--pause", type=float, default=3.0)
    p.add_argument("--rest", type=float, default=20.0, help="repaus inregistrat la inceput si la final, s")
    p.add_argument("--cmd-rate", type=float, default=100.0)
    p.add_argument("--feedback-rate", type=float, default=1000.0)
    p.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "date")
    p.add_argument("--kortex-site-packages", default=DEFAULT_KORTEX)
    p.add_argument("--tag", default="T8_sinus", help="prefixul folderului de date")
    p.add_argument("--ref", type=Path, default=REF_DEFAULT, help="fisierul pozitiei de referinta")
    p.add_argument("--fara-referinta", action="store_true", help="nu verifica pozitia de referinta")
    a = p.parse_args(argv)

    if not (0 < a.scale <= 1) or a.max_amp_mm > 8 or a.accel > 0.5 or a.cmd_rate > 200:
        print("Parametri in afara limitelor de siguranta ale scriptului (amplitudine <= 8 mm, acceleratie <= 0.5 m/s^2).")
        return 2

    start_stop_window()
    if STOP_EVENT.is_set():
        print("STOP a fost apasat mai devreme; porneste scriptul din nou.")
        return 4
    segs, motion_s = plan_segments(a.freqs, a.accel, a.max_amp_mm / 1000, a.ramp, a.hold, a.pause, a.scale)
    print("\nPlan T8 (translatie pura pe axa %s a bazei, in jurul pozitiei actuale):" % a.axis.upper())
    for s in segs:
        print(f"  {s['f_hz']:4.1f} Hz: amplitudine {s['amp_m']*1000:5.2f} mm, viteza max {s['peak_speed_m_s']*1000:5.1f} mm/s, "
              f"acceleratie max {s['peak_accel_m_s2']:.3f} m/s^2, {2*s['ramp_s']+s['hold_s']:.1f} s")
    print(f"  Repaus {a.rest:.0f} s la inceput si la final; durata totala ~{motion_s + 2*a.rest:.0f} s.\n")

    if a.kortex_site_packages and a.kortex_site_packages not in sys.path:
        sys.path.insert(0, a.kortex_site_packages)
    from kortex_api.RouterClient import RouterClient
    from kortex_api.SessionManager import SessionManager
    from kortex_api.TCPTransport import TCPTransport
    from kortex_api.UDPTransport import UDPTransport
    from kortex_api.autogen.client_stubs.BaseClientRpc import BaseClient
    from kortex_api.autogen.client_stubs.BaseCyclicClientRpc import BaseCyclicClient
    from kortex_api.autogen.messages import Base_pb2, Common_pb2, Session_pb2

    if creds:
        user, password = creds
    elif os.environ.get("KINOVA_USER") and os.environ.get("KINOVA_PASSWORD"):
        user, password = os.environ["KINOVA_USER"], os.environ["KINOVA_PASSWORD"]
    else:
        user = input("Utilizator Kinova (cel de la Kinova Web App; din fabrica 'admin'): ").strip()
        password = getpass.getpass("Parola Kinova (nu se afiseaza): ")

    stamp = time.strftime("%Y%m%d_%H%M%S")
    out = a.out / f"{a.tag}_{stamp}"
    out.mkdir(parents=True, exist_ok=True)

    def open_session(transport, port):
        router = RouterClient(transport, RouterClient.basicErrorCallback)
        transport.connect(a.ip, port)
        session = SessionManager(router)
        info = Session_pb2.CreateSessionInfo()
        info.username, info.password = user, password
        info.session_inactivity_timeout = 60_000
        info.connection_inactivity_timeout = 2_000
        session.CreateSession(info)
        return router, session

    tcp, udp = TCPTransport(), UDPTransport()
    try:
        r_tcp, s_tcp = open_session(tcp, 10000)
        r_udp, s_udp = open_session(udp, 10001)
    except Exception as exc:
        print(f"\nConectarea la robot a esuat: {exc}")
        print("Bratul nu s-a miscat. Verifica utilizatorul si parola si porneste din nou.")
        for t_ in (tcp, udp):
            try:
                t_.disconnect()
            except Exception:
                pass
        return 1
    base, cyclic = BaseClient(r_tcp), BaseCyclicClient(r_udp)
    unregister_stop = register_stop(base.Stop)

    fbf = cyclic.RefreshFeedback()
    fb0 = fbf.base
    joints = [float(act.position) for act in fbf.actuators]
    start = {"x": fb0.tool_pose_x, "y": fb0.tool_pose_y, "z": fb0.tool_pose_z,
             "theta_x": fb0.tool_pose_theta_x, "theta_y": fb0.tool_pose_theta_y, "theta_z": fb0.tool_pose_theta_z}
    print("Pozitia actuala a uneltei: x=%.4f y=%.4f z=%.4f m" % (start["x"], start["y"], start["z"]))
    print("Articulatii (deg): " + ", ".join(f"{j:.2f}" for j in joints))
    ref_status = "neverificata"
    if not a.fara_referinta:
        if Path(a.ref).exists():
            ok, msg = check_reference(a.ref, joints, start)
            ref_status = msg
            print(("OK, " if ok else "NU, ") + msg)
            if not ok:
                print("Bratul nu e in pozitia de referinta. Ruleaza intai run_pozitie_referinta.cmd. Proba nu porneste.")
                s_tcp.CloseSession(); s_udp.CloseSession(); tcp.disconnect(); udp.disconnect()
                return 3
        else:
            ref_status = "lipseste fisierul de referinta"
            print("Atentie: nu exista inca pozitie de referinta; proba porneste din pozitia actuala.")
    print("Verifica: spatiu liber, nimeni in raza bratului, mana pe oprirea de urgenta.")
    if not confirmed and input("Scrie MOVE pentru a porni, orice altceva anuleaza: ").strip() != "MOVE":
        print("Anulat. Bratul nu s-a miscat.")
        s_tcp.CloseSession(); s_udp.CloseSession(); tcp.disconnect(); udp.disconnect()
        return 1

    stop = threading.Event()
    fb_rows = []
    limit_m = a.max_amp_mm / 1000 + 0.005
    abort_reason = []

    def feedback_loop():
        period = 1.0 / a.feedback_rate
        nxt = time.perf_counter()
        while not stop.is_set():
            fb = cyclic.RefreshFeedback()
            t_ns = time.perf_counter_ns()
            b, ic = fb.base, fb.interconnect
            fb_rows.append((t_ns, b.tool_pose_x, b.tool_pose_y, b.tool_pose_z,
                            b.tool_pose_theta_x, b.tool_pose_theta_y, b.tool_pose_theta_z,
                            b.tool_twist_linear_x, b.tool_twist_linear_y, b.tool_twist_linear_z,
                            ic.imu_acceleration_x, ic.imu_acceleration_y, ic.imu_acceleration_z))
            dev = max(abs(b.tool_pose_x - start["x"]), abs(b.tool_pose_y - start["y"]), abs(b.tool_pose_z - start["z"]))
            if dev > limit_m:
                abort_reason.append(f"deviatie {dev*1000:.1f} mm peste limita {limit_m*1000:.1f} mm")
                stop.set()
            nxt += period
            d = nxt - time.perf_counter()
            if d > 0:
                time.sleep(d)
            elif d < -0.01:
                nxt = time.perf_counter()

    cmd_rows = []
    servo = Base_pb2.ServoingModeInformation()
    servo.servoing_mode = Base_pb2.SINGLE_LEVEL_SERVOING
    base.SetServoingMode(servo)
    th = threading.Thread(target=feedback_loop, daemon=True)
    th.start()
    t_origin = time.perf_counter_ns()
    status = "complet"
    try:
        print(f"Repaus {a.rest:.0f} s...")
        t_rest = time.monotonic() + a.rest
        while time.monotonic() < t_rest:
            if stop.wait(0.05) or escape_pressed():
                raise RuntimeError(abort_reason[-1] if abort_reason else "STOP apasat")
        print("Miscare sinusoidala. STOP in fereastra sau orice tasta opreste.")
        t_motion = time.perf_counter()
        period = 1.0 / a.cmd_rate
        nxt = t_motion
        cmd = Base_pb2.TwistCommand()
        cmd.reference_frame = Common_pb2.CARTESIAN_REFERENCE_FRAME_BASE
        cmd.duration = 0
        while True:
            now = time.perf_counter()
            t = now - t_motion
            if t > motion_s or stop.is_set():
                break
            if escape_pressed():
                abort_reason.append("STOP apasat")
                stop.set()
                break
            f, x, v = command_at(t, segs)
            tw = cmd.twist
            tw.linear_x = v if a.axis == "x" else 0.0
            tw.linear_y = v if a.axis == "y" else 0.0
            tw.linear_z = v if a.axis == "z" else 0.0
            tw.angular_x = tw.angular_y = tw.angular_z = 0.0
            base.SendTwistCommand(cmd)
            cmd_rows.append((time.perf_counter_ns(), t, f, x, v))
            nxt += period
            d = nxt - time.perf_counter()
            if d > 0:
                time.sleep(d)
        base.Stop()
        if abort_reason:
            raise RuntimeError(abort_reason[-1])
        print(f"Repaus final {a.rest:.0f} s...")
        stop.wait(a.rest)
    except BaseException as exc:  # includes KeyboardInterrupt
        status = f"oprit: {exc}"
        print("OPRIRE:", exc)
    finally:
        try:
            base.Stop()
        except Exception:
            pass
        stop.set()
        unregister_stop()
        th.join(timeout=2)
        for s, t_ in ((s_tcp, tcp), (s_udp, udp)):
            try:
                s.CloseSession()
            except Exception:
                pass
            t_.disconnect()

    with open(out / "feedback.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["t_ns", "pose_x", "pose_y", "pose_z", "theta_x", "theta_y", "theta_z",
                    "twist_x", "twist_y", "twist_z", "imu_ax", "imu_ay", "imu_az"])
        w.writerows(fb_rows)
    with open(out / "commands.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["t_ns", "t_motion_s", "f_hz", "x_cmd_m", "v_cmd_m_s"])
        w.writerows(cmd_rows)
    meta = {"status": status, "args": {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(a).items()},
            "start_pose": start, "start_joints_deg": joints, "reference_check": ref_status, "segments": segs, "t_origin_ns": t_origin,
            "clock": "time.perf_counter_ns", "feedback_rows": len(fb_rows), "command_rows": len(cmd_rows)}
    (out / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"\nStare: {status}. Fisiere in {out}")
    return 0 if status == "complet" else 1


if __name__ == "__main__":
    sys.exit(main())
