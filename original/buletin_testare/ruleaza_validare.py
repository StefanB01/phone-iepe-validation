"""Validation runs (protocol draft v1). One call runs one block once.

  ruleaza_validare.py BLOC --run N [--montaj M] [--viteza V | --opriri] [--axa A] [--plan]

  T0  rest, no motion, 5 min (the 10 min warm-up comes before, with everything on)
  T7  20 taps on the mount, arm still
  T2  the September line: 0.433 m along X at 0.05 m/s, out and back, levelled tool
  T3  the long line along Y: 1.12 m at --viteza 0.025|0.05|0.10|0.20,
      or --opriri (0.05 m/s, three 2 s stops on the way out)
  T8  sine of 0.2 m/s^2 at 1, 2 and 3 Hz along --axa x|y|z
  T4  joint 7 by +30 and -30 deg at 20 deg/s
  T5  the T2 line with the reference glued on the back of the phone
  T9  30 taps, arm still (reference on the phone)

Each run: red STOP window; operator data; Kinova login (never saved);
reference-pose check, with a slow return to it if needed (MOVE); inverse-
kinematics check of the whole path before any motion; logger with phone,
Kinova and QuantumX on one clock; check of the three sources and their rates;
three T1 taps before and after the motion; phone tilt check; CSV export;
meta.json; one line in date\\run_log.csv. Nothing is overwritten.

--plan prints the plan and stops. Nothing is connected and the arm does not move.
Without arguments the script asks for the block and the run.
"""
from __future__ import annotations

import argparse
import csv
import getpass
import hashlib
import json
import math
import os
import platform
import sqlite3
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import kinova_sine_test as T  # noqa: E402
import kinova_pose_ref as R  # noqa: E402
import linie_lunga as L  # noqa: E402
import autonom as AU  # noqa: E402

PROTOCOL = "Validation protocol: phone accelerometer vs IEPE reference (draft v1), 27 Nov 2026"
REF_PATH = T.REF_DEFAULT
DATA = HERE / "date"
RUN_LOG = DATA / "run_log.csv"
IP = "192.168.1.10"
QX_BIND, QX_PEER = "169.254.38.193", "169.254.191.153"
ADB = str(Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
          / "Android" / "Sdk" / "platform-tools" / "adb.exe")

RATE_NOMINAL_HZ = 300.0        # phone and QuantumX
RATE_TOL = 0.05                # 5 %
QX_RATE_T7_HZ = 4800.0         # T7 only: reference at 4800 Hz, 1 kHz low-pass, to see the clamp resonance
KINOVA_MIN_HZ = 200.0
TILT_MAX_DEG = 0.2
Z_MIN_M = 0.15                 # lowest tool height allowed in a plan
IK_STEP_M = 0.02
TRANSFER_SPEED = 0.05          # m/s, reference pose <-> line ends
REF_JOINT_SPEED = 10.0         # deg/s, return to the reference pose
FAST_SPEED = 0.10              # above this, a second confirmation (RAPID)
SYNC_STEP_M, SYNC_SPEED = 0.02, 0.10   # arm-made time mark (unattended series)

T2_LINE = ((0.2327, 0.0387, 0.1742), (0.6658, 0.0387, 0.1742))   # September line, x 0.433 m
# T3 along X (0.42 m at z 0.20 m): a rack of PLCs on the table limits the motion along +Y (stop at y = +0.30 m,
# 27 Nov 2026). The earlier 1.12 m line along Y is no longer used.
T3_LINE = ((0.23, 0.0, 0.20), (0.65, 0.0, 0.20))
# T3Y along base Y (protocol v1.3, 28 Nov 2026): the lateral axis gets its own motion. Same x as the old Y line
# (x 0.35 m), +Y ends 7.6 cm before the point where the arm was stopped near the PLC rack (y = +0.296 m).
T3Y_LINE = ((0.35, -0.09, 0.20), (0.35, 0.22, 0.20))   # ends 1 cm inside the box (float margin)
# T3Z along base Z (protocol v1.4): vertical line of 0.20 m at x 0.35 m, y 0; same lowest height as T3 (z 0.20 m)
# and below the top of the box (z 0.45 m).
T3Z_LINE = ((0.35, 0.0, 0.20), (0.35, 0.0, 0.40))
# Allowed box for the tool (m), checked at every 2 cm of every planned line. It holds all the motions of the
# protocol and of the series (reference pose, sync moves, T2 and T3 lines) with a small margin; +Y stops 5 cm
# before the point where the arm was stopped near the PLC rack.
WORKSPACE = {"x": (0.20, 0.68), "y": (-0.10, 0.25), "z": (0.15, 0.45)}
WORKSPACE_Y_MAX = WORKSPACE["y"][1]
T3_SPEEDS = (0.025, 0.05, 0.10, 0.20)
T8_ARGS = dict(freqs=(1.0, 2.0, 3.0), accel=0.2, max_amp_mm=5.0, ramp=2.0, hold=10.0, pause=3.0, rest=20.0)
T4_DELTA_DEG, T4_SPEED = 30.0, 20.0
BLOCKS = ("T0", "T7", "T2", "T3", "T8", "T4", "T5", "T9")

# Logger threads whose console lines go to logger_console.txt instead of the screen.
QUIET_THREADS = {"logger", "sqlite-writer", "quantumx-udp-readonly", "phone-native", "kinova-udp-readonly"}
LOGGER_DONE = threading.Event()


class Stopped(RuntimeError):
    pass


SIGNAL_GAP_S = 1.5        # a measurement source silent for this long (two checks in a row) stops the arm
REF_MEAN_MAX = 10.0       # m/s^2: raw mean of a reference channel over the last 0.5 s (healthy within +-1.5; the
                          # fault of the X lead on 28 Nov and 2 Dec moved it to about +180)
REF_PEAK_MAX = 50.0       # m/s^2: any raw sample beyond this is a saturation spike (motion of the protocol < 3)
LOST = {}                 # filled by the watchdog: which source went silent and for how long


class SignalWatchdog(threading.Thread):
    """Stops the arm when the phone or the QuantumX stops sending during a run.

    Every 0.25 s it reads the arrival time of the newest rows of each source in the capture (the logger writes
    every 0.25 s). A source silent for more than SIGNAL_GAP_S at two checks in a row triggers the same stop as the
    STOP window (base.Stop at once); the run is then marked "semnal pierdut" so that the series script can wait for
    the signal and repeat the run instead of ending the series."""

    def __init__(self, cap, sources=("phone", "quantumx"), ref_check=True):
        super().__init__(name="semnal-watchdog", daemon=True)
        self.cap, self.sources, self.ref_check, self.done = cap, sources, ref_check, threading.Event()

    def ref_fault(self, con):
        """Fault of a reference channel while the stream still runs: offset jump or saturation spike."""
        rows = con.execute("SELECT ax, ay, az FROM samples WHERE source='quantumx' ORDER BY rowid DESC LIMIT 150").fetchall()
        if len(rows) < 100:
            return None
        for k, ch in enumerate(("CH1", "CH2", "CH3")):
            vals = [r[k] for r in rows if r[k] is not None]
            if not vals:
                continue
            mean = sum(vals) / len(vals)
            peak = max(abs(v) for v in vals)
            if abs(mean) > REF_MEAN_MAX or peak > REF_PEAK_MAX:
                return f"{ch} (medie {mean:+.1f} m/s^2, varf {peak:.1f} m/s^2)"
        return None

    def run(self):
        strikes = 0
        try:
            con = sqlite3.connect(Path(self.cap).resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
        except sqlite3.Error:
            return
        try:
            while not self.done.wait(0.25):
                try:
                    rows = con.execute("SELECT source, MAX(arrival_ns) FROM (SELECT source, arrival_ns FROM samples "
                                       "ORDER BY rowid DESC LIMIT 4000) GROUP BY source").fetchall()
                except sqlite3.Error:
                    continue
                last = dict(rows)
                now = time.perf_counter_ns()
                silent = [(src, (now - last[src]) / 1e9 if src in last else float("inf")) for src in self.sources]
                silent = [(src, g) for src, g in silent if g > SIGNAL_GAP_S]
                fault = None
                if not silent and self.ref_check:
                    try:
                        fault = self.ref_fault(con)
                    except sqlite3.Error:
                        fault = None
                ref_strikes = getattr(self, "ref_strikes", 0)
                self.ref_strikes = ref_strikes + 1 if fault else 0
                if self.ref_strikes >= 2:
                    LOST.update(source="referinta", fault=fault)
                    print(f"\n!!! DEFECT PE REFERINTA: {fault}. Opresc bratul.")
                    T.trigger_stop()
                    return
                strikes = strikes + 1 if silent else 0
                if strikes >= 2:
                    src, gap = silent[0]
                    LOST.update(source=src, gap_s=round(gap, 2) if gap != float("inf") else None)
                    print(f"\n!!! SEMNAL PIERDUT: {src} nu mai trimite date de {gap:.1f} s. Opresc bratul.")
                    T.trigger_stop()
                    return
        finally:
            con.close()

    def stop(self):
        self.done.set()


# ---------------------------------------------------------------- plan

def load_ref():
    ref = json.loads(REF_PATH.read_text(encoding="utf-8"))
    theta = tuple(ref.get("level_theta") or R.TARGET_THETA)
    p = ref["tool_pose"]
    return ref, theta, (p["x"], p["y"], p["z"])


def dist(a, b):
    return math.sqrt(sum((u - v) ** 2 for u, v in zip(a, b)))


def build_plan(a, ref, home):
    steps, cur = [], [home]

    serie = getattr(a, "serie", False)

    def rest(s, label):
        if serie:
            # unattended series: nobody has to step away, and 10 s are enough for the tilt and the baseline
            if label == "departare de brat":
                return
            if label.startswith("repaus initial") or label == "repaus final":
                s = min(s, 10)
        steps.append({"kind": "rest", "s": float(s), "label": label})

    def taps(n, every, label):
        steps.append({"kind": "taps", "n": n, "every": float(every), "label": label})

    def cart(xyz, v, label, measured=False):
        steps.append({"kind": "cart", "xyz": list(xyz), "from": list(cur[0]), "v": v, "label": label,
                      "dist_m": dist(cur[0], xyz), "measured": measured})
        cur[0] = tuple(xyz)

    def joints(target, speed, label):
        steps.append({"kind": "joint", "joints": list(target), "speed": speed, "label": label})

    def back_home(label="corectie in pozitia de referinta"):
        steps.append({"kind": "joint_ref", "joints": list(ref["joints_deg"]), "speed": REF_JOINT_SPEED,
                      "label": label})

    def t1(when):
        if getattr(a, "sync", "taps") == "arm":
            # common time mark made by the arm: three short vertical moves with unequal pauses
            up = (cur[0][0], cur[0][1], cur[0][2] + SYNC_STEP_M)
            base_xyz = cur[0]
            for k, (target, pause) in enumerate(((up, 0.5), (base_xyz, 1.3), (up, 0.8), (base_xyz, 1.0)), 1):
                cart(target, SYNC_SPEED, f"sync {when} {k}")
                steps[-1]["sync"] = when
                rest(pause, f"sync {when} pauza")
                steps[-1]["sync"] = when
        else:
            taps(3, 2.0, f"T1 {when}")

    b = a.bloc
    if b == "T0":
        rest(20, "repaus initial (inclinarea telefonului)")
        rest(a.durata - 20, "repaus T0")
    elif b in ("T7", "T9"):
        n = 20 if b == "T7" else 30
        rest(20, "repaus initial (inclinarea telefonului)")
        taps(n, 3.0, f"{b}: {n} lovituri")
        rest(20, "repaus final")
    elif b in ("T2", "T5", "T3"):
        (p0, p1), v = ({"y": T3Y_LINE, "z": T3Z_LINE}.get(a.linie, T3_LINE), a.viteza) if b == "T3" else (T2_LINE, 0.05)
        rest(20, "repaus initial (inclinarea telefonului)")
        t1("inainte")
        rest(5, "departare de brat")
        cart(p0, TRANSFER_SPEED, "spre capatul 1")
        rest(3, "repaus la capatul 1")
        if b == "T3" and a.opriri:
            for k in range(1, 5):
                q = tuple(p0[i] + (p1[i] - p0[i]) * k / 4 for i in range(3))
                cart(q, v, f"dus, segment {k}/4", measured=True)
                if k < 4:
                    rest(2, f"oprire {k}/3")
        else:
            cart(p1, v, "dus", measured=True)
        rest(3, "repaus la capatul 2")
        cart(p0, v, "intors", measured=True)
        rest(3, "repaus la capatul 1")
        cart(home, TRANSFER_SPEED, "spre pozitia de referinta")
        back_home()
        rest(5, "repaus")
        t1("dupa")
        rest(20, "repaus final")
    elif b == "T8":
        rest(10, "repaus initial (inclinarea telefonului)")
        t1("inainte")
        rest(5, "departare de brat")
        steps.append({"kind": "sine", "axis": a.axa, "label": f"sinus 1, 2, 3 Hz pe {a.axa.upper()}"})
        back_home()
        rest(5, "repaus")
        t1("dupa")
        rest(10, "repaus final")
    elif b == "T4":
        j = list(ref["joints_deg"])
        jp, jm = list(j), list(j)
        jp[6] += T4_DELTA_DEG
        jm[6] -= T4_DELTA_DEG
        rest(20, "repaus initial (inclinarea telefonului)")
        t1("inainte")
        rest(5, "departare de brat")
        joints(jp, T4_SPEED, "articulatia 7 +30 deg")
        rest(2, "repaus")
        joints(jm, T4_SPEED, "articulatia 7 -30 deg")
        rest(2, "repaus")
        joints(j, T4_SPEED, "articulatia 7 inapoi")
        rest(5, "repaus")
        t1("dupa")
        rest(20, "repaus final")
    return steps


def step_seconds(st, ref):
    k = st["kind"]
    if k == "rest":
        return st["s"]
    if k == "taps":
        return 3 + st["n"] * st["every"]
    if k == "cart":
        return st["dist_m"] / st["v"] + 2.0
    if k == "joint":
        return 2 * T4_DELTA_DEG / st["speed"] + 2.0
    if k == "joint_ref":
        return 1.0
    if k == "sine":
        g = T8_ARGS
        _, motion = T.plan_segments(g["freqs"], g["accel"], g["max_amp_mm"] / 1000, g["ramp"], g["hold"],
                                    g["pause"], 1.0)
        return motion + 2 * g["rest"] + 5
    return 0.0


def has_motion(steps):
    return any(s["kind"] in ("cart", "joint", "sine") for s in steps)


def print_plan(a, steps, ref):
    print(f"\nPlan {a.tag}, rularea {a.run}, montajul {a.montaj}:")
    total = 0.0
    for i, st in enumerate(steps, 1):
        s = step_seconds(st, ref)
        total += s
        k = st["kind"]
        if k == "cart":
            x, y, z = st["xyz"]
            info = f"linie dreapta {st['dist_m']:.3f} m la {st['v']:g} m/s spre ({x:.3f}, {y:.3f}, {z:.3f}) m"
        elif k == "joint":
            info = f"articulatii la {st['speed']:g} deg/s, articulatia 7 la {st['joints'][6]:.1f} deg"
        elif k == "joint_ref":
            info = "numai daca abaterea depaseste 0,5 deg"
        elif k == "taps":
            info = f"{st['n']} lovituri, la {st['every']:g} s"
        elif k == "sine":
            info = f"{T8_ARGS['accel']:g} m/s^2, kinova_sine_test.py"
        else:
            info = f"{st['s']:g} s"
        print(f"  {i:2d}. {st['label']}: {info}")
    print(f"  Durata estimata: {total / 60:.1f} min.\n")
    return total


# ---------------------------------------------------------------- checks

def check_path(base, steps, theta, joints0):
    """IK at every 2 cm of each straight line. Returns (ok, message)."""
    guess = list(joints0)
    for st in steps:
        if st["kind"] == "cart":
            p0, p1 = st["from"], st["xyz"]
            n = max(1, math.ceil(st["dist_m"] / IK_STEP_M))
            for i in range(1, n + 1):
                pt = tuple(p0[k] + (p1[k] - p0[k]) * i / n for k in range(3))
                if pt[2] < Z_MIN_M:
                    return False, f"{st['label']}: unealta sub {Z_MIN_M} m"
                for k, ax in enumerate("xyz"):
                    lo, hi = WORKSPACE[ax]
                    if not lo <= pt[k] <= hi:
                        return False, (f"{st['label']}: unealta iese din zona permisa pe {ax.upper()} "
                                       f"({pt[k]:.3f} m, zona {lo}...{hi} m)")
                sol = L.solve(base, pt, theta, guess)
                if sol is None:
                    return False, f"{st['label']}: fara solutie de cinematica inversa la {pt}"
                good, why = L.ok_joints(sol, guess)
                if not good:
                    return False, f"{st['label']}: {why} la ({pt[0]:.3f}, {pt[1]:.3f}, {pt[2]:.3f})"
                guess = sol
        elif st["kind"] in ("joint", "joint_ref"):
            good, why = L.ok_joints(st["joints"], None)
            if not good:
                return False, f"{st['label']}: {why}"
            guess = list(st["joints"])
    return True, "traseul verificat: solutie continua, fara salturi, departe de limite"


def read_db(cap, sql, params=()):
    con = sqlite3.connect(Path(cap).resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def source_rates(cap, t_from_ns, t_to_ns=None):
    t_to_ns = t_to_ns or time.perf_counter_ns()
    rows = read_db(cap, "SELECT source, COUNT(*), MIN(COALESCE(source_time_ns, arrival_ns)), "
                        "MAX(COALESCE(source_time_ns, arrival_ns)) FROM samples "
                        "WHERE arrival_ns BETWEEN ? AND ? GROUP BY source", (t_from_ns, t_to_ns))
    out = {}
    for src, n, t0, t1 in rows:
        span = (t1 - t0) / 1e9 if t1 and t0 else 0.0
        out[src] = {"n": n, "span_s": span, "rate_hz": (n - 1) / span if span > 0 else 0.0}
    return out


def phone_tilt(cap, t0_ns, t1_ns):
    rows = read_db(cap, "SELECT AVG(ax), AVG(ay), AVG(az), COUNT(*) FROM samples "
                        "WHERE source='phone' AND arrival_ns BETWEEN ? AND ?", (t0_ns, t1_ns))
    gx, gy, gz, n = rows[0]
    if not n:
        return None
    norm = math.sqrt(gx * gx + gy * gy + gz * gz)
    return {"gravity": [gx, gy, gz], "n": n,
            "tilt_deg": math.degrees(math.acos(min(1.0, abs(gz) / norm)))}


def sha(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]
    except OSError:
        return None


def versions():
    v = {"python": platform.python_version(), "os": platform.platform()}
    try:
        import importlib.metadata as im
        v["kortex_api"] = im.version("kortex_api")
    except Exception:
        try:
            import kortex_api
            v["kortex_api"] = getattr(kortex_api, "__version__", None)
        except Exception:
            v["kortex_api"] = None
    files = [Path(__file__), ROOT / "tools" / "high_rate_logger.py", ROOT / "tools" / "cx22b_live.py",
             ROOT / "bridge" / "catman_bridge.py", HERE / "kinova_sine_test.py", HERE / "kinova_pose_ref.py",
             HERE / "linie_lunga.py", REF_PATH]
    v["sha256_16"] = {f.name: sha(f) for f in files}
    return v


# ---------------------------------------------------------------- console

class Console:
    """Logger lines go to a file; the operator sees only the prompts of this script."""

    def __init__(self, real, sink):
        self.real, self.sink = real, sink

    def write(self, s):
        quiet = threading.current_thread().name in QUIET_THREADS
        return (self.sink if quiet else self.real).write(s)

    def flush(self):
        self.real.flush()
        self.sink.flush()

    def __getattr__(self, name):
        return getattr(self.real, name)


def beep():
    try:
        import winsound
        threading.Thread(target=winsound.Beep, args=(1500, 120), daemon=True).start()
    except Exception:
        print("\a", end="")


def wait_s(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if T.escape_pressed():
            raise Stopped("STOP apasat")
        time.sleep(0.05)


# ---------------------------------------------------------------- arm

class ArmRecorder(threading.Thread):
    """Tool pose, twist, joints and IMU at about 250 Hz to feedback_brat.csv (logger clock)."""

    def __init__(self, cyclic, path, rate_hz=250.0):
        super().__init__(daemon=True, name="arm-recorder")
        self.cyclic, self.path, self.period = cyclic, path, 1.0 / rate_hz
        self.halt = threading.Event()
        self.latest = None
        self.rows = 0
        self.errors = 0

    def run(self):
        head = (["t_ns", "x", "y", "z", "theta_x", "theta_y", "theta_z", "vx", "vy", "vz", "wx", "wy", "wz"]
                + [f"q{i}" for i in range(1, 8)] + ["imu_ax", "imu_ay", "imu_az"])
        with open(self.path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(head)
            nxt = time.perf_counter()
            while not self.halt.is_set():
                try:
                    fb = self.cyclic.RefreshFeedback()
                except Exception:
                    self.errors += 1
                    if self.errors > 200:
                        return
                    time.sleep(0.01)
                    continue
                t = time.perf_counter_ns()
                b, ic = fb.base, fb.interconnect
                q = [float(x.position) for x in fb.actuators]
                pose = {"x": b.tool_pose_x, "y": b.tool_pose_y, "z": b.tool_pose_z, "theta_x": b.tool_pose_theta_x,
                        "theta_y": b.tool_pose_theta_y, "theta_z": b.tool_pose_theta_z}
                w.writerow([t, *pose.values(), b.tool_twist_linear_x, b.tool_twist_linear_y, b.tool_twist_linear_z,
                            b.tool_twist_angular_x, b.tool_twist_angular_y, b.tool_twist_angular_z, *q,
                            ic.imu_acceleration_x, ic.imu_acceleration_y, ic.imu_acceleration_z])
                self.latest = (q, pose)
                self.rows += 1
                nxt += self.period
                d = nxt - time.perf_counter()
                if d > 0:
                    time.sleep(d)
                elif d < -0.05:
                    nxt = time.perf_counter()


class Arm:
    def __init__(self, creds):
        self.creds = creds
        self.base = self.cyclic = self._close = None
        self.recorder = None

    def open(self):
        # the robot can still be closing the sessions of the previous run: try again a few seconds later
        for attempt in range(1, 4):
            try:
                self.base, self.cyclic, self._close = R.connect(IP, *self.creds, T.DEFAULT_KORTEX)
                R.state(self.cyclic)
                return
            except Exception as exc:  # noqa: BLE001
                if attempt == 3:
                    raise
                print(f"   conectarea la brat a esuat ({type(exc).__name__}); reincerc in 5 s")
                time.sleep(5.0)

    def close(self):
        self.stop_recorder()
        if self._close:
            self._close()
            self._close = None

    def start_recorder(self, path):
        self.recorder = ArmRecorder(self.cyclic, path)
        self.recorder.start()

    def stop_recorder(self):
        if self.recorder:
            self.recorder.halt.set()
            self.recorder.join(3)
            self.recorder = None

    def state(self):
        if self.recorder and self.recorder.is_alive():
            time.sleep(0.1)
            if self.recorder.latest:
                return self.recorder.latest
        return R.state(self.cyclic)

    def cart(self, st, theta):
        from kortex_api.autogen.messages import Base_pb2
        act = Base_pb2.Action()
        act.name = st["label"]
        tp = act.reach_pose.target_pose
        tp.x, tp.y, tp.z = st["xyz"]
        tp.theta_x, tp.theta_y, tp.theta_z = theta
        act.reach_pose.constraint.speed.translation = st["v"]
        act.reach_pose.constraint.speed.orientation = 10.0
        R.run_action(self.base, act, timeout_s=1.5 * st["dist_m"] / st["v"] + 20)

    def joints(self, target, speed, label):
        from kortex_api.autogen.messages import Base_pb2
        q, _ = self.state()
        delta = max(abs(T.angle_diff(t, c)) for t, c in zip(target, q))
        if delta > 90:
            raise RuntimeError(f"{label}: o articulatie ar trebui sa se roteasca {delta:.0f} deg; refuz miscarea pe articulatii")
        act = Base_pb2.Action()
        act.name = label
        for i, value in enumerate(target):
            ja = act.reach_joint_angles.joint_angles.joint_angles.add()
            ja.joint_identifier = i
            ja.value = value % 360.0
        # duration constraint: on 28 Nov 2026 the robot refused the speed constraint (METHOD_FAILED)
        act.reach_joint_angles.constraint.type = Base_pb2.JOINT_CONSTRAINT_DURATION
        act.reach_joint_angles.constraint.value = max(2.0, delta / speed + 1.0)
        R.run_action(self.base, act, timeout_s=1.5 * delta / speed + 20)


# ---------------------------------------------------------------- logger

def start_logger(cap, creds):
    import tools.high_rate_logger as H
    H.escape_pressed = lambda: LOGGER_DONE.is_set()
    argv = ["--output", str(cap), "--quantumx", "--quantumx-bind", QX_BIND, "--quantumx-peer", QX_PEER,
            "--quantumx-axes", "x", "y", "z", "--launch-android", "--disable-kinova",
            "--adb", ADB if os.path.isfile(ADB) else "adb", "--kortex-site-packages", T.DEFAULT_KORTEX]
    args = H.build_parser().parse_args(argv)
    args.kinova_user, args.kinova_password = creds
    result = {}

    def target():
        try:
            result["rc"] = H.run(args)
        except BaseException as exc:  # noqa: BLE001
            result["error"] = f"{type(exc).__name__}: {exc}"

    th = threading.Thread(target=target, name="logger", daemon=True)
    th.start()
    return th, result, argv


def wait_sources(cap, t_start_ns, need_s=5.0, timeout_s=30.0):
    end = time.monotonic() + timeout_s
    rates = {}
    while time.monotonic() < end:
        wait_s(1.0)
        if not cap.exists():
            continue
        try:
            rates = source_rates(cap, t_start_ns + 3_000_000_000)
        except sqlite3.Error:
            continue
        if all(rates.get(s, {}).get("span_s", 0) >= need_s for s in ("phone", "quantumx")):
            return rates
    return rates


# ---------------------------------------------------------------- run

def ask(prompt, default=""):
    if AU.AUTO:
        return AU.answer(prompt, default)
    v = input(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
    return v or default


def parse(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("bloc", nargs="?", choices=BLOCKS)
    p.add_argument("--run", type=int)
    p.add_argument("--montaj", default=None, help="numarul montajului (implicit: T2 = rularea, T3/T8/T4 = 5)")
    p.add_argument("--viteza", type=float, default=None, help="T3: 0.025, 0.05, 0.10 sau 0.20 m/s")
    p.add_argument("--opriri", action="store_true", help="T3: 0,05 m/s cu trei opriri de 2 s")
    p.add_argument("--axa", choices=("x", "y", "z"), default=None, help="T8")
    p.add_argument("--linie", choices=("x", "y", "z"), default="x", help="T3: linia pe X (implicit), pe Y (T3Y) sau pe Z (T3Z, verticala)")
    p.add_argument("--durata", type=float, default=300.0, help="T0, secunde")
    p.add_argument("--plan", action="store_true", help="arata planul si iese; bratul nu se misca")
    p.add_argument("--serie", action="store_true",
                   help="seria autonoma: acelasi montaj, marcaj de timp facut de brat in locul loviturilor")
    p.add_argument("--sync", choices=("taps", "arm"), default=None)
    p.add_argument("--eticheta", default="", help="sufix pentru numele rularii (V = validarea cu aplicatia corectata)")
    a = p.parse_args(argv)
    if a.bloc is None:
        a.bloc = ask("Bloc (" + ", ".join(BLOCKS) + ")").upper()
        if a.bloc not in BLOCKS:
            p.error("bloc necunoscut")
    if a.run is None:
        a.run = int(ask("Numarul rularii", "1"))
    if a.bloc == "T3":
        if a.opriri:
            a.viteza = 0.05
        elif a.viteza is None:
            v = ask("Viteza (0.025, 0.05, 0.10, 0.20) sau O pentru opriri", "0.05")
            a.opriri = v.upper() == "O"
            a.viteza = 0.05 if a.opriri else float(v)
        if not any(abs(a.viteza - s) < 1e-9 for s in T3_SPEEDS):
            p.error("viteza T3 trebuie sa fie una din 0.025, 0.05, 0.10, 0.20")
    if a.bloc == "T8" and a.axa is None:
        a.axa = ask("Axa (x, y, z)", "x").lower()
        if a.axa not in ("x", "y", "z"):
            p.error("axa necunoscuta")
    if a.bloc == "T0" and a.durata < 60:
        p.error("T0 dureaza cel putin 60 s")
    if a.montaj is None and not a.serie:
        a.montaj = {"T2": str(a.run), "T3": "5", "T8": "5", "T4": "5", "T5": "T5", "T9": "T5"}.get(a.bloc, "0")
    if a.sync is None:
        a.sync = "arm" if a.serie else "taps"
    if a.serie:
        a.montaj = "serie"
    a.tag = a.bloc + ("S" if a.serie else "") + a.eticheta
    if a.bloc == "T3":
        a.tag += "-opriri" if a.opriri else f"-v{round(a.viteza * 1000):03d}"
        if a.linie in ("y", "z"):
            a.tag = a.tag.replace("T3", "T3" + a.linie.upper(), 1)
    if a.bloc == "T8":
        a.tag += f"-{a.axa}"
    return a


def append_run_log(row):
    head = ["folder", "bloc", "rulare", "montaj", "start", "temperatura_C", "operator", "status", "abateri"]
    new = not RUN_LOG.exists()
    with open(RUN_LOG, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if new:
            w.writerow(head)
        w.writerow([row.get(k, "") for k in head])


def main(argv=None):
    a = parse(sys.argv[1:] if argv is None else argv)
    ref, theta, home = load_ref()
    steps = build_plan(a, ref, home)
    if a.plan:
        print_plan(a, steps, ref)
        return 0

    if a.serie and (DATA / "OPRESTE_SERIA").exists():
        # clean end of an unattended series between two runs, without stopping the arm in motion
        stop_dir = DATA / f"{a.tag}_r{a.run}_{time.strftime('%Y%m%d_%H%M%S')}_oprit"
        stop_dir.mkdir()
        (stop_dir / "meta.json").write_text(json.dumps({"status": "oprit: STOP cerut prin fisierul OPRESTE_SERIA",
                                                        "block": a.bloc, "run": a.run}), encoding="utf-8")
        print("Seria se opreste: exista date\\OPRESTE_SERIA.")
        return 1
    T.start_stop_window()
    DATA.mkdir(exist_ok=True)
    print(f"\n=== {a.tag}, rularea {a.run} ===")
    earlier = sorted(DATA.glob(f"{a.tag}_r{a.run}_*"))
    repeat = ""
    if earlier:
        print(f"Exista deja {len(earlier)} folder(e) pentru {a.tag} rularea {a.run}: {earlier[-1].name}")
        if not AU.gate("Este o repetare (se noteaza ca abatere)? Scrie DA pentru a continua", "DA"):
            return 1
        repeat = f"repetare a rularii {a.run} (exista {earlier[-1].name})"
    print("Inainte: telefon in modul avion, ecran pornit, nicio alta aplicatie; catman pe CX22B in achizitie,")
    print("UDP activ spre laptop si inregistrarea Job pornita; cablurile pe traseul din fotografie.")
    guided_auto = os.environ.get("LAB_GUIDED_AUTO") == "1" or AU.AUTO
    if guided_auto:
        info = {"operator": os.environ.get("LAB_OPERATOR", ""),
                "temperatura_C": os.environ.get("LAB_TEMP", ""),
                "montaj": a.montaj, "note": ""}
    else:
        info = {"operator": ask("Initialele operatorului", os.environ.get("LAB_OPERATOR", "")),
                "temperatura_C": ask("Temperatura camerei (C)", os.environ.get("LAB_TEMP", "")),
                "montaj": ask("Numarul montajului", a.montaj), "note": ask("Note (Enter = niciuna)")}
    if a.bloc in ("T2", "T5") and not a.serie:
        info["remontare_completa"] = ask("Montajul a fost refacut complet, dupa procedura? (DA/NU)", "DA").upper()
    creds = R.ask_creds()

    stamp = time.strftime("%Y%m%d_%H%M%S")
    run_dir = DATA / f"{a.tag}_r{a.run}_{stamp}"
    run_dir.mkdir()
    cap = run_dir / "capture.sqlite3"
    sink = open(run_dir / "logger_console.txt", "w", encoding="utf-8")
    real_out, real_err = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = Console(real_out, sink), Console(real_err, sink)

    meta = {"protocol": PROTOCOL, "block": a.bloc, "tag": a.tag, "run": a.run, "started_local": stamp,
            "operator_data": info, "repeat": repeat, "plan": steps, "theta_deg": theta, "reference": str(REF_PATH),
            "events": [], "taps": [], "status": "pornit", "deviations": []}
    if a.bloc == "T3":
        meta["speed_m_s"], meta["stops"], meta["line_axis"] = a.viteza, a.opriri, a.linie
    if a.bloc == "T8":
        meta["sine"] = {"axis": a.axa, **T8_ARGS}
    ev = meta["events"]
    arm = Arm(creds)
    logger = None
    try:
        try:
            arm.open()
        except Exception as exc:
            meta["status"] = f"conectare esuata: {exc}"
            print(f"Conectarea la robot a esuat: {exc}. Bratul nu s-a miscat.")
            return 1
        meta["versions"] = versions()
        q, pose = arm.state()
        ok, msg = T.check_reference(REF_PATH, q, pose)
        meta["reference_check_start"] = msg
        print(("OK, " if ok else "NU, ") + msg)
        if not ok:
            delta = max(abs(T.angle_diff(r, j)) for r, j in zip(ref["joints_deg"], q))
            print(f"Bratul merge in pozitia de referinta la {REF_JOINT_SPEED:g} deg/s (cea mai mare rotire {delta:.1f} deg).")
            if delta > 90:
                print("Atentie: o articulatie se roteste cu peste 90 deg. Urmareste traseul bratului.")
            if not AU.gate("Scrie MOVE pentru miscare, orice altceva anuleaza", "MOVE", motion=True):
                meta["status"] = "anulat inainte de pozitia de referinta"
                return 1
            q, pose = R.go_reference(arm.base, arm.cyclic, ref)
            q, pose = arm.state()
            ok, msg = T.check_reference(REF_PATH, q, pose)
            meta["reference_check_start"] = msg
            print(("OK, " if ok else "NU, ") + msg)
            if not ok:
                meta["status"] = "nu a ajuns in pozitia de referinta"
                return 3
        meta["start_joints_deg"], meta["start_pose"] = q, pose

        if has_motion(steps):
            print("Verific traseul cu cinematica inversa a robotului (bratul nu se misca)...")
            ok, msg = check_path(arm.base, steps, theta, q)
            meta["path_check"] = msg
            print(("OK, " if ok else "NU, ") + msg)
            if not ok:
                meta["status"] = "traseu respins"
                return 3

        print("Pornesc loggerul (telefon, Kinova, QuantumX); mesajele lui merg in logger_console.txt...")
        t_log = time.perf_counter_ns()
        logger, logres, logargv = start_logger(cap, creds)
        meta["logger_argv"] = logargv
        rates = wait_sources(cap, t_log)
        meta["source_rates_start"] = rates
        for src in ("phone", "quantumx"):
            r = rates.get(src)
            print(f"  {src:9s}: " + (f"{r['rate_hz']:.1f} Hz" if r else "LIPSESTE"))
        missing = [s for s in ("phone", "quantumx") if s not in rates or rates[s]["span_s"] < 5.0]
        if missing:
            meta["status"] = "surse lipsa: " + ", ".join(missing)
            print("Lipsesc date de la: " + ", ".join(missing) + ". Proba nu porneste. Vezi logger_console.txt.")
            if logres:
                print("  logger: " + str(logres))
            return 4
        nominal = {"phone": RATE_NOMINAL_HZ, "quantumx": QX_RATE_T7_HZ if a.bloc == "T7" else RATE_NOMINAL_HZ}
        meta["nominal_rates_hz"] = nominal
        off = [s for s in ("phone", "quantumx") if abs(rates[s]["rate_hz"] - nominal[s]) > RATE_TOL * nominal[s]]
        if off and a.serie:
            meta["status"] = "anulat: rata (" + ", ".join(f"{x} {rates[x]['rate_hz']:.0f} Hz" for x in off) + ")"
            print("Rata in afara protocolului in seria autonoma: " + meta["status"]
                  + ". Verifica proiectul catman (300 Hz) si aplicatia telefonului.")
            return 4
        if off:
            print("Rata in afara protocolului (telefon 300 Hz, QuantumX %g Hz, +-5 %%; Kinova peste 200 Hz): "
                  % nominal["quantumx"] + ", ".join(off))
            if not AU.gate("Scrie ABATERE pentru a continua (se noteaza), orice altceva anuleaza", "ABATERE"):
                meta["status"] = "anulat: rata"
                return 4
            meta["deviations"].append("rata in afara protocolului: " + ", ".join(
                f"{s} {rates[s]['rate_hz']:.1f} Hz" for s in off))

        print_plan(a, steps, ref)
        if has_motion(steps):
            print("Spatiu liber in jurul traseului, nimeni in raza bratului in timpul miscarii,")
            print("mana pe oprirea de urgenta. Fereastra STOP sau orice tasta in consola opreste bratul.")
            if not AU.gate("Scrie MOVE pentru a porni, orice altceva anuleaza", "MOVE", motion=True):
                meta["status"] = "anulat de operator"
                return 1
            if any(s["kind"] == "cart" and s["v"] > FAST_SPEED + 1e-9 for s in steps):
                if not AU.gate(f"Viteza peste {FAST_SPEED:g} m/s. Scrie RAPID pentru a confirma", "RAPID"):
                    meta["status"] = "anulat de operator (viteza)"
                    return 1
        elif not (guided_auto and a.bloc == "T0"):
            if not AU.gate("Bratul nu se misca. Scrie START pentru a porni", "START"):
                meta["status"] = "anulat de operator"
                return 1
        arm.start_recorder(run_dir / "feedback_brat.csv")
        watchdog = SignalWatchdog(cap, ref_check=a.bloc not in ("T7", "T9") and not any(
            st["kind"] == "taps" for st in steps))       # hammer taps would look like spikes
        watchdog.start()

        tilt_done = False
        for i, st in enumerate(steps, 1):
            t0 = time.perf_counter_ns()
            k = st["kind"]
            print(f"[{i}/{len(steps)}] {st['label']}")
            info_ev = {}
            if k == "rest":
                wait_s(st["s"])
            elif k == "taps":
                print(f"   {st['n']} lovituri scurte pe suport, cate una la fiecare semnal. Primul semnal in 3 s.")
                wait_s(3.0)
                for n in range(1, st["n"] + 1):
                    meta["taps"].append({"label": st["label"], "k": n, "prompt_ns": time.perf_counter_ns()})
                    beep()
                    print(f"   >>> LOVESTE ACUM  {n}/{st['n']}")
                    wait_s(st["every"])
            elif k == "cart":
                arm.cart(st, theta)
            elif k == "joint":
                arm.joints(st["joints"], st["speed"], st["label"])
            elif k == "joint_ref":
                time.sleep(0.5)
                q, pose = arm.state()
                okr, msg = T.check_reference(REF_PATH, q, pose)
                info_ev["reference_check"] = msg
                if not okr:
                    print("   " + msg + "; corectez")
                    arm.joints(ref["joints_deg"], REF_JOINT_SPEED, st["label"])
            elif k == "sine":
                arm.close()                       # the sine script opens its own link
                g = T8_ARGS
                rc = T.main(["--axis", st["axis"], "--freqs", *[str(f) for f in g["freqs"]],
                             "--accel", str(g["accel"]), "--max-amp-mm", str(g["max_amp_mm"]),
                             "--ramp", str(g["ramp"]), "--hold", str(g["hold"]), "--pause", str(g["pause"]),
                             "--rest", str(10.0 if a.serie else g["rest"]), "--out", str(run_dir), "--tag", "sinus",
                             "--ref", str(REF_PATH)], creds=creds, confirmed=True)
                info_ev["rc"] = rc
                arm.open()
                arm.start_recorder(run_dir / "feedback_brat_dupa_sinus.csv")
                if T.STOP_EVENT.is_set():
                    raise Stopped("STOP apasat")
                if rc != 0:
                    raise RuntimeError(f"proba sinus s-a oprit (cod {rc}); vezi meta.json din folderul sinus_*")
            ev.append({"step": i, "kind": k, "label": st["label"], "t0_ns": t0, "t1_ns": time.perf_counter_ns(),
                       **info_ev})
            if not tilt_done and k == "rest" and st["label"].startswith("repaus initial"):
                tilt = phone_tilt(cap, t0 + 2_000_000_000, time.perf_counter_ns())
                tilt_done = True
                meta["phone_tilt"] = tilt
                if tilt:
                    print(f"   inclinarea telefonului: {tilt['tilt_deg']:.2f} deg (limita {TILT_MAX_DEG})")
                    if tilt["tilt_deg"] > TILT_MAX_DEG:
                        if not AU.gate("   Peste limita. Scrie ABATERE pentru a continua, orice altceva opreste", "ABATERE"):
                            raise Stopped("inclinarea telefonului peste limita; refa montajul")
                        meta["deviations"].append(f"inclinarea telefonului {tilt['tilt_deg']:.2f} deg")
        meta["status"] = "complet"
    except Stopped as exc:
        if LOST:
            meta["status"] = (f"defect referinta: {LOST['fault']}" if LOST["source"] == "referinta"
                              else f"semnal pierdut: {LOST['source']}")
            meta["signal_lost"] = dict(LOST)
            print(f"\nOPRIT: semnal pierdut de la {LOST['source']}; bratul a fost oprit.")
        else:
            meta["status"] = f"oprit: {exc}"
            print(f"\nOPRIT: {exc}")
    except KeyboardInterrupt:
        T.trigger_stop()
        meta["status"] = "oprit: Ctrl+C"
        print("\nOPRIT: Ctrl+C")
    except Exception as exc:  # noqa: BLE001
        try:
            if arm.base:
                arm.base.Stop()
        except Exception:
            pass
        if LOST:                                  # the stop of the watchdog can surface as an aborted action
            meta["status"] = (f"defect referinta: {LOST['fault']}" if LOST["source"] == "referinta"
                              else f"semnal pierdut: {LOST['source']}")
            meta["signal_lost"] = dict(LOST)
            print(f"\nOPRIT: semnal pierdut de la {LOST['source']}; bratul a fost oprit.")
        else:
            meta["status"] = f"eroare: {type(exc).__name__}: {exc}"
            print(f"\nEROARE: {exc}")
    finally:
        try:
            if arm.base and arm._close:
                q, pose = arm.state()
                meta["end_joints_deg"], meta["end_pose"] = q, pose
                meta["reference_check_end"] = T.check_reference(REF_PATH, q, pose)[1]
        except Exception as exc:  # noqa: BLE001
            meta["reference_check_end"] = f"necitit: {exc}"
        try:
            watchdog.stop()
        except NameError:
            pass
        if arm.recorder:
            meta["arm_recorder"] = {"rows": arm.recorder.rows, "errors": arm.recorder.errors}
        arm.close()
        if logger is not None:
            LOGGER_DONE.set()
            logger.join(30)
            meta["logger_result"] = dict(logres)
            try:
                from tools.sqlite_capture_to_csv import export_capture
                meta["csv_rows"] = export_capture(cap, cap.with_suffix(".csv"))
                meta["source_rates_run"] = source_rates(cap, 0, 2 ** 62)
                md = dict(read_db(cap, "SELECT key, value_json FROM metadata"))
                meta["logger_meta"] = {k: json.loads(md[k]) for k in
                                       ("dropped_records", "accepted_by_source", "quantumx_udp") if k in md}
            except Exception as exc:  # noqa: BLE001
                meta["export_error"] = str(exc)
        sys.stdout, sys.stderr = real_out, real_err
        sink.close()
        if repeat:
            meta["deviations"].append(repeat)
        if meta["status"] != "complet":
            meta["deviations"].append(f"rulare incompleta: {meta['status']}")
        extra = ask("\nAlte abateri de notat (Enter = niciuna)") if (
            meta["status"] != "pornit" and (not guided_auto or meta["status"] != "complet")
        ) else ""
        if extra:
            meta["deviations"].append(extra)
        (run_dir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        append_run_log({"folder": run_dir.name, "bloc": a.tag, "rulare": a.run, "montaj": info.get("montaj"),
                        "start": stamp, "temperatura_C": info.get("temperatura_C"), "operator": info.get("operator"),
                        "status": meta["status"], "abateri": "; ".join(meta["deviations"])})
        print(f"\nStatus: {meta['status']}")
        for src, r in (meta.get("source_rates_run") or {}).items():
            print(f"  {src:9s}: {r['n']} esantioane, {r['rate_hz']:.1f} Hz")
        lm = meta.get("logger_meta", {})
        if lm:
            print(f"  pierdute in logger: {lm.get('dropped_records')}; QuantumX: "
                  f"{(lm.get('quantumx_udp') or {}).get('missing_packets', '?')} pachete lipsa")
        print(f"Date: {run_dir}")
    return 0 if meta["status"] == "complet" else 1


if __name__ == "__main__":
    sys.exit(main())
