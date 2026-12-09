"""Autonomous mode for the laboratory day (LAB_AUTO=1, set by lab_day.py --autonomousous).

In this mode the scripts ask nothing: every typed confirmation (MOVE, RAPID, START,
DEVIATION, SET, YES) is answered automatically and written to the console. The operator
agrees once, at the start of the day, by typing AUTONOMOUS. Before every motion there is a
5 s countdown with beeps, so that nobody stands near the arm; the STOP window and any key
in the console stop the arm at any time, also during the countdown. Physical work
(remounting, catman changes) still needs a person: the script beeps every 10 s and goes
on after one key press.
"""
from __future__ import annotations

import os
import sys
import time

AUTO = os.environ.get("LAB_AUTO") == "1"
COUNTDOWN_S = 5


def beep(freq=1500, ms=150):
    try:
        import winsound
        winsound.Beep(freq, ms)
    except Exception:
        print("\a", end="", flush=True)


def _stop_requested():
    try:
        import kinova_sine_test as T
        return T.escape_pressed()
    except Exception:
        return False


def countdown(seconds=COUNTDOWN_S, what="the motion"):
    for k in range(seconds, 0, -1):
        print(f"   [AUTONOMOUS] {what} starts in {k} s; STOP or any key stops it", flush=True)
        beep(1200 if k > 1 else 1800)
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            if _stop_requested():
                raise RuntimeError("STOP pressed during the countdown")
            time.sleep(0.05)


def gate(prompt, word, motion=False):
    """Interactive: the operator types `word`. Autonomous: answered automatically (countdown for motion)."""
    if not AUTO:
        return input(f"{prompt}: ").strip().upper() == word.upper()
    print(f"[AUTONOMOUS] {prompt} -> {word}", flush=True)
    if motion:
        countdown()
    return True


def answer(prompt, default=""):
    """Free answer with a default; autonomous mode takes the default."""
    if AUTO:
        print(f"[AUTONOMOUS] {prompt} -> {default or '(empty)'}", flush=True)
        return default
    v = input(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
    return v or default


def wait_human(text):
    """Physical step: show the instructions, beep every 10 s, go on after one key."""
    print("\n" + text + "\n")
    if not AUTO:
        return input("Type YES when ready: ").strip().upper() == "DA"
    print(">>> Physical action needed. When done, press ANY KEY in this window.", flush=True)
    try:
        import msvcrt
    except ImportError:
        input("Enter when ready: ")
        return True
    while msvcrt.kbhit():
        msvcrt.getwch()
    last = 0.0
    while True:
        if msvcrt.kbhit():
            msvcrt.getwch()
            return True
        if time.monotonic() - last > 10:
            beep(900, 300)
            last = time.monotonic()
        time.sleep(0.05)
