"""Moves the arm slowly to the reference pose (newest pozitie_referinta_vN.json), in steps of at most 30 deg.

Started by DU_TE_REFERINTA.cmd. Login from the Windows Credential Manager; 5 s countdown with beeps before the
motion; the STOP window, any key in the console and the emergency stop stop the arm.
"""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import credentiale  # noqa: E402

creds = credentiale.read()
if not creds:
    print("Nu gasesc autentificarea Kinova. Ruleaza salveaza_parola_kinova.cmd.")
    sys.exit(2)
env = dict(os.environ, KINOVA_USER=creds[0], KINOVA_PASSWORD=creds[1], LAB_AUTO="1", PYTHONIOENCODING="utf-8")
sys.exit(subprocess.call([sys.executable, str(HERE / "kinova_pose_ref.py"), "du-te"], env=env, cwd=str(HERE)))
