"""Analysis of a T8 run: how well the arm follows the commanded sine.

Usage: python analyze_T8.py <run folder> [phone CSV from high_rate_logger]
(writes results_T8.csv and results_T8.json in the run folder)
"""
import csv, json, math, sys
from pathlib import Path
import numpy as np


def load(path):
    with open(path, newline="") as fh:
        r = csv.reader(fh); head = next(r)
        data = np.array([[float(v) for v in row] for row in r])
    return head, data


def fit_sine(t, y, f):
    """Least squares y = a sin + b cos + c + d t; amplitude, phase, residual RMS."""
    w = 2 * math.pi * f
    M = np.column_stack([np.sin(w * t), np.cos(w * t), np.ones_like(t), t])
    coef, *_ = np.linalg.lstsq(M, y, rcond=None)
    resid = y - M @ coef
    amp = math.hypot(coef[0], coef[1])
    phase = math.atan2(coef[1], coef[0])
    return amp, phase, float(np.sqrt(np.mean(resid ** 2)))


def phone_fit(t_ph, acc_ph, a, b, f):
    if t_ph is None or len(t_ph) == 0:
        return {}
    m = (t_ph >= a) & (t_ph <= b)
    if m.sum() < 50:
        return {"phone_n": int(m.sum())}
    tt = t_ph[m] - a
    fits = [fit_sine(tt, acc_ph[m, k] - acc_ph[m, k].mean(), f) for k in range(3)]
    A = math.sqrt(sum(x[0] ** 2 for x in fits)); r = math.sqrt(sum(x[2] ** 2 for x in fits))
    return {"accel_phone_m_s2": A, "phone_residual_rms_m_s2": r, "phone_n": int(m.sum())}


def load_phone(path):
    """Phone rows from a high_rate_logger CSV: perf_counter arrival time (s) and ax, ay, az."""
    t, acc = [], []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            if row.get("source") == "phone" and row.get("ax"):
                t.append(int(row["arrival_ns"]) / 1e9)
                acc.append((float(row["ax"]), float(row["ay"]), float(row["az"])))
    return np.array(t), np.array(acc)


def main(run, phone_csv=None):
    run = Path(run)
    t_ph, acc_ph = load_phone(phone_csv) if phone_csv else (None, None)
    meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
    hf, fb = load(run / "feedback.csv"); hc, cmd = load(run / "commands.csv")
    axis = meta["args"]["axis"]; col = hf.index("pose_" + axis); tcol = hf.index("twist_" + axis)
    t_fb = fb[:, 0] / 1e9; t_cmd = cmd[:, 0] / 1e9
    t_motion0 = t_cmd[0] - cmd[0, 1]          # perf_counter time of motion t = 0
    dt = np.diff(t_fb); dtc = np.diff(t_cmd)
    rows = []
    for s in meta["segments"]:
        f = s["f_hz"]
        a = t_motion0 + s["t0"] + s["ramp_s"] + 1.0
        b = t_motion0 + s["t0"] + s["ramp_s"] + s["hold_s"] - 1.0
        m = (t_fb >= a) & (t_fb <= b); mc = (t_cmd >= a) & (t_cmd <= b)
        if m.sum() < 50:
            continue
        tt = t_fb[m] - a
        A_cmd, ph_cmd, _ = fit_sine(t_cmd[mc] - a, cmd[mc, 3], f)
        A_pos, ph_pos, r_pos = fit_sine(tt, fb[m, col] - fb[m, col].mean(), f)
        A_tw, ph_tw, r_tw = fit_sine(tt, fb[m, tcol], f)
        imu = fb[m][:, [hf.index("imu_ax"), hf.index("imu_ay"), hf.index("imu_az")]]
        imu_amps = [fit_sine(tt, imu[:, k] - imu[:, k].mean(), f) for k in range(3)]
        A_imu = math.sqrt(sum(x[0] ** 2 for x in imu_amps))
        r_imu = math.sqrt(sum(x[2] ** 2 for x in imu_amps))
        w = 2 * math.pi * f
        lag_ms = ((ph_cmd - ph_pos + math.pi) % (2 * math.pi) - math.pi) / w * 1000
        rows.append({
            "f_hz": f, "A_cmd_mm": A_cmd * 1e3, "A_pos_mm": A_pos * 1e3,
            "gain_pos": A_pos / A_cmd if A_cmd else float("nan"), "lag_pos_ms": lag_ms,
            "pos_residual_rel": r_pos / (A_pos / math.sqrt(2)) if A_pos else float("nan"),
            "accel_cmd_m_s2": A_cmd * w * w, "accel_from_pos_m_s2": A_pos * w * w,
            "accel_imu_m_s2": A_imu, "imu_residual_rms_m_s2": r_imu,
            "imu_snr": (A_imu / math.sqrt(2)) / r_imu if r_imu else float("nan"),
            "twist_amp_mm_s": A_tw * 1e3,
            **phone_fit(t_ph, acc_ph, a, b, f),
            "n_feedback": int(m.sum()),
        })
    rest = t_fb < t_motion0 - 1.0
    imu_rest = fb[rest][:, [hf.index("imu_ax"), hf.index("imu_ay"), hf.index("imu_az")]] if rest.sum() > 100 else None
    rest_rms = float(np.sqrt(np.sum(np.var(imu_rest, axis=0)))) if imu_rest is not None else None
    summary = {"status": meta["status"], "imu_rest_rms_m_s2": rest_rms, "feedback_rate_hz": float(1 / np.median(dt)),
               "feedback_gap_max_ms": float(dt.max() * 1e3), "command_rate_hz": float(1 / np.median(dtc)),
               "command_gap_max_ms": float(dtc.max() * 1e3), "segments": rows}
    (run / "results_T8.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    if rows:
        with open(run / "results_T8.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
