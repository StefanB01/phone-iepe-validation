"""Pick the reference pose from a search_<time> search (or from candidate_* runs).

For each grid position, the probes on X, Y and Z are analysed with analyze_T8.py.
Score = the worst amplitude ratio at 3 Hz over the three axes (all axes must
work), then the lower mean distortion. Writes reference_pose.json and
reference_choice.json.

Usage: python choose_reference.py [data/search_<time>]
"""
import json, sys, time
from pathlib import Path
import importlib.util

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("an", HERE / "analyze_T8.py")
AN = importlib.util.module_from_spec(spec); spec.loader.exec_module(AN)


def analyse(folder):
    res = folder / "results_T8.json"
    if not res.exists():
        AN.main(folder)
    r = json.loads(res.read_text(encoding="utf-8"))
    return r["segments"][0] if r["segments"] else None


def main(arg=None):
    search = Path(arg) if arg else max((HERE / "data").glob("search_*"))
    summary = json.loads((search / "search.json").read_text(encoding="utf-8"))
    rows = []
    for c in summary["candidates"]:
        axes = {}
        for axis, p in c["probes"].items():
            seg = analyse(search / p["folder"])
            if seg:
                axes[axis] = {"gain": seg["gain_pos"], "distortion": seg["pos_residual_rel"], "lag_ms": seg["lag_pos_ms"]}
        if len(axes) < 3:
            continue
        rows.append({"name": c["name"], "target": c["target"], "worst_gain": min(a["gain"] for a in axes.values()),
                     "mean_distortion": sum(a["distortion"] for a in axes.values()) / 3, "axes": axes,
                     "phone_tilt_deg": c["phone_tilt_deg"], "joints_deg": c["joints_deg"], "tool_pose": c["tool_pose"]})
    if not rows:
        print("No complete positions (X, Y, Z) found in", search); return 1
    rows.sort(key=lambda r: (-round(r["worst_gain"], 2), r["mean_distortion"]))
    best = rows[0]
    ref = {"name": best["name"], "chosen_from": search.name, "chosen_at": time.strftime("%Y-%m-%d %H:%M"),
           "criterion": "best amplitude ratio at 3 Hz on the weakest axis (X, Y, Z), then the mean distortion",
           "joints_deg": best["joints_deg"], "tool_pose": best["tool_pose"], "level_theta": summary.get("level_theta"),
           "phone_tilt_deg": best["phone_tilt_deg"], "axes_3hz": best["axes"]}
    (HERE / "reference_pose.json").write_text(json.dumps(ref, indent=2), encoding="utf-8")
    (search / "reference_choice.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    for r in rows:
        a = r["axes"]
        print(f"{r['name']:>9}: X {a['x']['gain']:.2f}  Y {a['y']['gain']:.2f}  Z {a['z']['gain']:.2f}  "
              f"weakest {r['worst_gain']:.2f}, distortion {r['mean_distortion']*100:.1f}%, phone {r['phone_tilt_deg']:.2f} deg")
    print("Chosen:", best["name"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
