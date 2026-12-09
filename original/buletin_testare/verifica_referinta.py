"""Quick check of the reference chain at rest (60 s, the arm does not move): noise per channel.

Started by VERIFICA_REFERINTA.cmd after touching the sensor, its cable or the MX840B connector.
Runs T0 for 60 s (logger: phone + QuantumX), then prints the RMS at rest per channel in 0.4-20 Hz and 20-50 Hz.
Normal (27-28 Nov 2026): about 0.009 m/s^2 in 0.4-20 Hz and 0.04-0.06 m/s^2 in 20-50 Hz on every channel.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "date"
sys.path.insert(0, str(HERE))
LIMIT = 0.03
DC_MAX = 10.0       # m/s^2: the raw mean of a healthy channel stays within about +-1.5 (IEPE bias); -180 = fault


def main():
    import credentiale
    creds = credentiale.read()
    if not creds:
        print("Nu gasesc autentificarea Kinova. Ruleaza salveaza_parola_kinova.cmd.")
        return 2
    env = dict(os.environ, KINOVA_USER=creds[0], KINOVA_PASSWORD=creds[1], LAB_AUTO="1", LAB_GUIDED_AUTO="1",
               PYTHONIOENCODING="utf-8")
    run_no = 900 + len(list(DATA.glob("T0_r9*")))
    t0 = time.time()
    rc = subprocess.call([sys.executable, str(HERE / "ruleaza_validare.py"), "T0", "--run", str(run_no),
                          "--durata", "60", "--montaj", "verificare_referinta"], env=env, cwd=str(HERE))
    new = [f for f in DATA.glob("T0_r*") if f.is_dir() and f.stat().st_mtime >= t0 - 5]
    if not new:
        print("Nu s-a creat nicio inregistrare.")
        return 1
    folder = max(new, key=lambda f: f.stat().st_mtime)
    if rc != 0 or not (folder / "capture.sqlite3").exists():
        print("\nRularea nu a inregistrat date (vezi Status mai sus), deci nu am ce analiza. Rezolva cauza si porneste din nou.")
        return 1
    import numpy as np
    import analiza_validare as A
    run = A.load_run(folder)
    t, a = run["quantumx"]["t"], run["quantumx"]["a"]
    tu, au = A.uniform(t, a, 300.0)
    m = (tu > tu[0] + 5) & (tu < tu[-1] - 5)
    low = np.sqrt((A.filt(au, 300.0, (0.4, 20.0))[m] ** 2).mean(0))
    high = np.sqrt((A.filt(au, 300.0, (20.0, 50.0))[m] ** 2).mean(0))
    mean = au[m].mean(0)
    print("\n" + "=" * 70)
    print(f"Referinta in repaus ({folder.name}), RMS m/s^2:")
    for i, ch in enumerate(("CH1 (X)", "CH2 (Y)", "CH3 (Z)")):
        verdict = "OK" if low[i] <= LIMIT and abs(mean[i]) <= DC_MAX else "DEFECT"
        print(f"  {ch}: 0,4-20 Hz {low[i]:.4f}   20-50 Hz {high[i]:.4f}   medie {mean[i]:8.3f}   {verdict}")
    ok = bool((low <= LIMIT).all() and (abs(mean) <= DC_MAX).all())
    print("\nREZULTAT: " + ("referinta e in regula, poti porni seria (azi: CALIBRARE_VERTICALA.cmd)" if ok else
                           "un canal e zgomotos: verifica din nou mufa si conectorul"))
    (folder / "verificare_referinta.json").write_text(json.dumps(
        {"rms_0p4_20": low.tolist(), "rms_20_50": high.tolist(), "mean": mean.tolist(), "ok": ok}, indent=2), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
