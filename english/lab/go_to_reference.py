"""Moves the arm slowly to the reference pose (newest reference_pose_vN.json), in steps of at most 30 deg.

Started by GO_TO_REFERENCE.cmd. Login from the Windows Credential Manager; 5 s countdown with beeps before the
motion; the STOP window, any key in the console and the emergency stop stop the arm.
"""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import credentials  # noqa: E402

creds = credentials.read()
if not creds:
    print("Kinova login not found. Run save_kinova_password.cmd.")
    sys.exit(2)
env = dict(os.environ, KINOVA_USER=creds[0], KINOVA_PASSWORD=creds[1], LAB_AUTO="1", PYTHONIOENCODING="utf-8")
sys.exit(subprocess.call([sys.executable, str(HERE / "kinova_pose_ref.py"), "go"], env=env, cwd=str(HERE)))
