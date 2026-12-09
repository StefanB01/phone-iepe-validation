"""Connection check, the arm does not move: Kinova arm, QuantumX/CX22B stream, phone over USB.

Started by VERIFICA_CONEXIUNI.cmd. Reads only: arm state, joint angles and tool pose (no fault clearing, no motion);
listens 5 s for the catman UDP stream (catman must be in acquisition); lists the phone with adb.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(ROOT))
QX_BIND, QX_PEER, QX_PORT = "169.254.38.193", "169.254.191.153", 15130
ADB = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk", "platform-tools", "adb.exe")


def check_arm():
    import credentiale
    import kinova_pose_ref as R
    import kinova_sine_test as T
    creds = credentiale.read()
    if not creds:
        return False, "nu gasesc autentificarea Kinova in Windows Credential Manager"
    base, cyclic, close = R.connect("192.168.1.10", creds[0], creds[1], T.DEFAULT_KORTEX)
    try:
        from kortex_api.autogen.messages import Common_pb2
        st = Common_pb2.ArmState.Name(base.GetArmState().active_state)
        joints, pose = R.state(cyclic)
        ok_ref, msg = T.check_reference(T.REF_DEFAULT, joints, pose)
        txt = (f"stare {st}; articulatii {[round(j, 1) for j in joints]}; "
               f"{'in pozitia de referinta' if ok_ref else 'NU e in pozitia de referinta'} ({msg})")
        return st in ("ARMSTATE_SERVOING_READY",), txt
    finally:
        close()


def check_quantumx(seconds=5.0):
    from tools.cx22b_live import CatmanUDP, bind_listener
    q = CatmanUDP(3, 1, 64)
    samples = []
    stop = threading.Event()
    try:
        sock = bind_listener(QX_BIND, QX_PORT)
    except OSError as exc:
        return False, f"nu pot asculta pe {QX_BIND}:{QX_PORT} ({exc}); laptopul are adresa 169.254.38.193? alt program asculta deja?"
    th = threading.Thread(target=q.serve, args=(sock, QX_PEER, samples.append, stop), daemon=True)
    th.start(); time.sleep(seconds); stop.set(); th.join(1); sock.close()
    if not samples:
        return False, (f"niciun esantion in {seconds:.0f} s (pachete invalide: {q.malformed}"
                       f"{', ' + q.first_invalid if q.first_invalid else ''}); catman e in achizitie, cu UDP activ?")
    span = (samples[-1].source_time_ns - samples[0].source_time_ns) / 1e9
    rate = (len(samples) - 1) / span if span > 0 else 0
    import statistics
    means = [statistics.fmean(s.values[k] for s in samples) for k in range(3)]
    sds = [statistics.pstdev(s.values[k] for s in samples) for k in range(3)]
    # at rest: healthy raw SD 0.04-0.07 m/s^2; the faulty X lead gave 0.8-2.9 (28 Nov, 2 Dec)
    ok = 285 <= rate <= 315 and all(abs(m) < 10 for m in means) and all(sd < 0.15 for sd in sds)
    if max(sds) < 0.005:   # healthy m/s^2 SD is 0.04-0.07; this small means catman sends volts (sensor scaling lost)
        return False, (f"abateri {[f'{s:.6f}' for s in sds]}: valorile par in V, nu in m/s^2. In catman, canalele "
                       "MX840B_CH1-3 trebuie sa aiba senzorul 356A43 cu sensibilitatile 1,006 / 0,989 / 0,992 mV/(m/s^2).")
    return ok, (f"{len(samples)} esantioane, {rate:.1f} Hz, pachete lipsa {q.missing}; medii CH1-3 "
                f"{[round(m, 3) for m in means]} m/s^2, abateri {[round(s, 4) for s in sds]}")


def check_phone():
    exe = ADB if os.path.isfile(ADB) else "adb"
    try:
        out = subprocess.run([exe, "devices"], capture_output=True, text=True, timeout=15).stdout
    except Exception as exc:
        return False, f"adb nu ruleaza: {exc}"
    devs = [l for l in out.splitlines()[1:] if l.strip()]
    ok = any(l.endswith("\tdevice") for l in devs)
    return ok, ("telefon conectat: " + ", ".join(devs)) if devs else "niciun telefon pe USB (cablu, deblocare, USB debugging)"


def main():
    results = []
    for name, fn in (("Brat Kinova", check_arm), ("QuantumX / CX22B", check_quantumx), ("Telefon (adb)", check_phone)):
        try:
            ok, txt = fn()
        except Exception as exc:
            ok, txt = False, f"{type(exc).__name__}: {exc}"
        results.append((name, ok, txt))
        print(f"{'OK  ' if ok else 'NU  '} {name}: {txt}", flush=True)
    (HERE / "date" / f"verificare_conexiuni_{time.strftime('%Y%m%d_%H%M%S')}.txt").write_text(
        "\n".join(f"{'OK' if ok else 'NU'} {n}: {t}" for n, ok, t in results), encoding="utf-8")
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
