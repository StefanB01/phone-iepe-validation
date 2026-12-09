"""Check of the phone app with the band correction, the arm does not move (about 40 s).

Records 30 s of phone (raw + corrected) and QuantumX with the logger, then checks:
  * the app sent corrected samples (source phone_corr) at about 300 Hz, after the 2 s filter window;
  * the corrected values equal the offline filter (corector_telefon.py) applied to the raw values;
  * gravity passes unchanged (mean of the corrected z = mean of the raw z).
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(ROOT))
import analiza_validare as A  # noqa: E402
import corector_telefon as C  # noqa: E402

ADB = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk", "platform-tools", "adb.exe")


def main():
    import tools.high_rate_logger as H
    out = HERE / "date" / f"test_aplicatie_{time.strftime('%Y%m%d_%H%M%S')}"
    out.mkdir(parents=True)
    cap = out / "capture.sqlite3"
    argv = ["--output", str(cap), "--duration", "30", "--quantumx", "--quantumx-bind", "169.254.38.193",
            "--quantumx-peer", "169.254.191.153", "--quantumx-axes", "x", "y", "z", "--launch-android",
            "--disable-kinova", "--adb", ADB if os.path.isfile(ADB) else "adb"]
    print("Inregistrez 30 s (telefon brut + corectat, QuantumX). Bratul nu se misca.", flush=True)
    rc = H.run(H.build_parser().parse_args(argv))
    raw = A.load_source(cap, "phone")
    cor = A.load_source(cap, "phone_corr")
    qx = A.load_source(cap, "quantumx")
    print("\n" + "=" * 70)
    if raw is None:
        print("NU: nu au venit date brute de la telefon."); return 1
    n_raw = len(raw[1]); span = (raw[1][-1] - raw[1][0]) / 1e9
    print(f"Telefon brut: {n_raw} esantioane, {(n_raw - 1) / span:.1f} Hz")
    print(f"QuantumX: {0 if qx is None else len(qx[1])} esantioane")
    if cor is None or len(cor[1]) == 0:
        print("NU: aplicatia nu a trimis date corectate. Pe ecranul telefonului, randul 'Correction' arata OFF?")
        return 1
    n_cor = len(cor[1]); cspan = (cor[1][-1] - cor[1][0]) / 1e9
    print(f"Telefon corectat: {n_cor} esantioane, {(n_cor - 1) / cspan:.1f} Hz")
    taps, d = C.load()
    src_r = raw[1].astype(np.int64); a_r = raw[2]
    off = C.apply(a_r, taps)                         # sample-index filter, as on the phone
    tc = cor[1].astype(np.int64)
    k = np.clip(np.searchsorted(src_r, tc), 1, n_raw - 1)
    k = np.where(np.abs(src_r[k - 1] - tc) < np.abs(src_r[k] - tc), k - 1, k)
    close = np.abs(src_r[k] - tc) < 1000                 # same sample (timestamps within 1 us)
    pairs = [(int(i), j) for j, (i, c) in enumerate(zip(k, close)) if c and taps.shape[1] < i < n_raw - taps.shape[1]]
    if not pairs:
        print("NU: marcajele de timp ale datelor corectate nu corespund cu cele brute."); return 1
    ii, jj = map(np.array, zip(*pairs))
    diff = np.abs(cor[2][jj] - off[ii]).max(0)
    print(f"Diferenta maxima aplicatie fata de filtrul offline (x, y, z): {np.round(diff, 6)} m/s^2")
    print(f"Media z bruta {a_r[:, 2].mean():.4f}, media z corectata {cor[2][:, 2].mean():.4f} m/s^2 (gravitatia)")
    ok = diff.max() < 1e-3 and abs(a_r[:, 2].mean() - cor[2][:, 2].mean()) < 0.01 and 280 < (n_cor - 1) / cspan < 320
    print("\nREZULTAT: " + ("aplicatia corecteaza corect; validarea poate porni" if ok else "ceva nu se potriveste, vezi mai sus"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
