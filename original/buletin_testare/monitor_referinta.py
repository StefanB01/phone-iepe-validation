"""Records the reference (and the phone) at rest for a few minutes, the arm does not move; per 10 s window:
mean, SD and RMS 0.4-20 Hz of CH1-CH3, to see whether a channel changes state. Usage: monitor_referinta.py [seconds]"""
import os, sys, time
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent))
import analiza_validare as A
ADB = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk", "platform-tools", "adb.exe")


def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 180
    import tools.high_rate_logger as H
    out = HERE / "date" / f"monitor_referinta_{time.strftime('%Y%m%d_%H%M%S')}"
    out.mkdir(parents=True)
    cap = out / "capture.sqlite3"
    print(f"Inregistrez {secs:.0f} s in repaus (bratul nu se misca).", flush=True)
    H.run(H.build_parser().parse_args(["--output", str(cap), "--duration", str(secs), "--quantumx",
          "--quantumx-bind", "169.254.38.193", "--quantumx-peer", "169.254.191.153", "--quantumx-axes", "x", "y", "z",
          "--launch-android", "--disable-kinova", "--adb", ADB if os.path.isfile(ADB) else "adb"]))
    q = A.load_source(cap, "quantumx")
    if q is None:
        print("NU: nu au venit date de la QuantumX (catman in achizitie?)"); return 1
    t = (q[1] - q[1][0]) / 1e9; a = q[2]
    tu, au = A.uniform(t, a, 300.0)
    lines = [" t(s)   medie CH1  CH2    CH3  |  SD CH1   CH2    CH3  |  RMS 0.4-20 CH1  CH2    CH3"]
    for s in np.arange(0, tu[-1] - 10, 10):
        m = (tu >= s) & (tu < s + 10)
        seg = au[m]
        f = A.filt(seg, 300.0, (0.4, 20.0))[300:-300]
        r = np.sqrt((f ** 2).mean(0))
        lines.append(f"{s:5.0f}  {seg[:,0].mean():8.2f} {seg[:,1].mean():6.2f} {seg[:,2].mean():6.2f} | "
                     f"{seg[:,0].std():6.3f} {seg[:,1].std():6.3f} {seg[:,2].std():6.3f} | {r[0]:8.4f} {r[1]:6.4f} {r[2]:6.4f}")
    txt = "\n".join(lines)
    print(txt); (out / "rezumat.txt").write_text(txt, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
