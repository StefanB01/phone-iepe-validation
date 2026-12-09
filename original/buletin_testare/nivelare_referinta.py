"""Level the phone again in the reference position and save a new reference version.

Use it after the phone or the mount was moved. The tool goes to the reference joints
(10 deg/s, after MOVE), then the levelling of cauta_pozitie.py tilts the tool in small
steps until gravity lies on the phone z axis (0.2 deg or less). The tool position stays
the same (x, y, z of the current reference). The result goes to a new file
pozitie_referinta_vN.json; the older files stay as they are, and all scripts use the
newest version.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in (str(HERE), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)
import kinova_sine_test as T  # noqa: E402
import kinova_pose_ref as R  # noqa: E402
import cauta_pozitie as C  # noqa: E402
import autonom as AU  # noqa: E402

IP = "192.168.1.10"


def next_version():
    nums = [int(f.stem.rsplit("_v", 1)[1]) for f in HERE.glob("pozitie_referinta_v*.json")
            if f.stem.rsplit("_v", 1)[1].isdigit()]
    return max(nums, default=1) + 1


def main():
    old_path = T.REF_DEFAULT
    old = json.loads(old_path.read_text(encoding="utf-8"))
    p = old["tool_pose"]
    xyz = (p["x"], p["y"], p["z"])
    creds = R.ask_creds()
    stamp = time.strftime("%Y%m%d_%H%M%S")
    log = {"stamp": stamp, "from": old_path.name, "levelling": [], "status": "pornit"}
    out_log = HERE / "date" / f"nivelare_{stamp}.json"
    print("Pornesc receptorul telefonului...")
    phone = C.Phone(C.ADB_DEFAULT)
    base, cyclic, close = R.connect(IP, *creds, T.DEFAULT_KORTEX)
    from kortex_api.autogen.messages import Base_pb2
    try:
        joints, pose = R.state(cyclic)
        R.show(joints, pose)
        g, n = phone.gravity()
        print(f"Inclinarea telefonului acum: {C.tilt(g)[2]:.2f} deg ({n} esantioane).")
        print(f"Bratul merge in pozitia de referinta '{old['name']}' ({old_path.name}) la 10 deg/s,"
              " apoi roteste unealta putin, pe loc, pana cand telefonul e plan.")
        if not AU.gate("Scrie MOVE pentru a porni, orice altceva anuleaza", "MOVE", motion=True):
            log["status"] = "anulat"
            return 1
        R.go_reference(base, cyclic, old)
        time.sleep(1.5)
        theta, tot = C.level(base, cyclic, phone, log["levelling"])
        C.reach(base, xyz, theta, "pozitia nivelata")
        joints, pose = R.state(cyclic)
        g, n = phone.gravity(3.0)
        tot = C.tilt(g)[2]
        version = next_version()
        ref = {"name": f"{old['name']}_v{version}", "chosen_from": old_path.name, "chosen_at": time.strftime("%Y-%m-%d %H:%M"),
               "criterion": "aceeasi pozitie a uneltei ca versiunea anterioara, telefonul nivelat din nou dupa mutare",
               "joints_deg": joints, "tool_pose": pose, "level_theta": theta, "phone_tilt_deg": tot,
               "gravity_phone": g, "axes_3hz_from_previous": old.get("axes_3hz")}
        path = HERE / f"pozitie_referinta_v{version}.json"
        path.write_text(json.dumps(ref, indent=2), encoding="utf-8")
        log.update({"status": "complet", "new_reference": path.name, "tilt_deg": tot, "level_theta": theta})
        R.show(joints, pose)
        print(f"\nTelefonul e plan: {tot:.2f} deg. Pozitia noua de referinta: {path.name}"
              f" (orientarea uneltei {theta[0]:.2f}, {theta[1]:.2f}, {theta[2]:.2f} deg).")
        return 0
    except Exception as exc:  # noqa: BLE001
        try:
            base.Stop()
        except Exception:
            pass
        log["status"] = f"oprit: {exc}"
        print("OPRIRE:", exc)
        return 1
    finally:
        out_log.write_text(json.dumps(log, indent=2), encoding="utf-8")
        close()
        phone.close()


if __name__ == "__main__":
    sys.exit(main())
