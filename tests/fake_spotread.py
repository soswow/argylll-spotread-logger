#!/usr/bin/env python3
"""Stands in for spotread, so the sessions can be tested without an instrument.

It prints what spotread prints, on a real pseudo-terminal, with the readings of
tests/data. Each line added to the file named by FAKE_SPOTREAD_EVENTS is
something that happens at the instrument, such as a press of its button. Keys
it receives are added to the same name with .keys.
"""

import json
import os
import select
import sys
import termios
import time
import tty
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data" / "colorchecker-capture-1779106935822.json"
BANNER = """Connecting to the instrument ..
Instrument Type:   ColorMunki
Serial Number:     1000001
Firmware version:  288
"""
CALIBRATION = """
Set instrument sensor to calibration position,
 and then hit any key to continue,
 or hit Esc or Q to abort: """
MEASURE = """
Place instrument on spot to be measured,
and hit [A-Z] to read white and setup FWA compensation (keyed to letter)
[a-z] to read and make FWA compensated reading from keyed reference
'r' to set reference, 's' to save spectrum,
'h' to toggle high res., 'k' to do a calibration
Hit ESC or Q to exit, instrument switch or any other key to take a reading: """
CALIBRATION_FAILURE = """
Calibration failed with 'White calibration failed' (Sensor is saturated)
Hit any key to retry, or Esc or Q to abort:"""
RETRY = "Hit Esc or Q to give up, any other key to retry:"

COMMUNICATION_FAILURE = f"\n\nSpot read failed due to communication problem.\n{RETRY}"

EVENTS = Path(os.environ["FAKE_SPOTREAD_EVENTS"])
KEYS = Path(f"{EVENTS}.keys")
# Counts readings across restarts, as the user moves along the chart.
POSITION = Path(f"{EVENTS}.position")


def say(text: str) -> None:
    sys.stdout.write(text)
    sys.stdout.flush()


def recorded_reading(samples: int | None = None) -> str:
    position = int(POSITION.read_text()) if POSITION.exists() else 0
    POSITION.write_text(str(position + 1))
    patches = json.loads(DATA.read_text())["patches"]
    readings = [reading for patch in patches for reading in patch["measurements"]]
    reading = readings[position % len(readings)]
    values = reading["spectralValues"][:samples]
    xyz = " ".join(f"{reading['xyz'][name]:.6f}" for name in "xyz")
    lab = " ".join(f"{reading['labD50'][name]:.6f}" for name in "lab")
    return (
        f"\n\nSpectrum from {reading['wavelengthStartNm']:.6f} to "
        f"{reading['wavelengthEndNm']:.6f} nm in {reading['stepCount']} steps\n"
        f"{', '.join(f'{value:g}' for value in values)}\n"
        f"Peak value {reading['peakValue']:.6f} at (aprox.) {reading['peakNmApprox']:.1f} nm\n"
        f"\n Result is XYZ: {xyz}, D50 Lab: {lab}\n"
    )


def main() -> int:
    tty.setcbreak(sys.stdin.fileno(), termios.TCSANOW)
    consumed = len(EVENTS.read_text().splitlines()) if EVENTS.exists() else 0
    state = "calibrate"
    next_calibration_fails = False
    disconnected = False
    say(BANNER)
    if "-N" in sys.argv:
        state = "measure"
        say(MEASURE)
    else:
        say(CALIBRATION)
    while True:
        ready, _, _ = select.select([sys.stdin], [], [], 0.01)
        if ready:
            key = os.read(sys.stdin.fileno(), 1).decode()
            with KEYS.open("a") as handle:
                handle.write(f"{state} {key!r}\n")
            if key in {"q", "Q", "\x1b", ""}:
                return 0
            if disconnected:
                say(COMMUNICATION_FAILURE)
                continue
            if state == "calibrate" and next_calibration_fails:
                next_calibration_fails = False
                say(CALIBRATION_FAILURE)
                continue
            if state == "calibrate":
                time.sleep(0.02)
                say("\nCalibration complete\n")
            elif state == "measure":
                say(recorded_reading())
            state = "measure"
            say(MEASURE)
        lines = EVENTS.read_text().splitlines() if EVENTS.exists() else []
        if len(lines) == consumed:
            continue
        event = lines[consumed]
        consumed += 1
        if event == "button":
            say(recorded_reading() + MEASURE)
        elif event == "button-then-calibration":
            state = "calibrate"
            say(f"{recorded_reading()}\nSpot read needs a calibration before continuing\n")
            say(CALIBRATION)
        elif event == "short-spectrum":
            say(recorded_reading(samples=40) + MEASURE)
        elif event == "wrong-position":
            say(
                "\n\nSpot read failed due to the sensor being in the wrong position\n"
                "(Sensor should be in surface position)\n" + MEASURE
            )
        elif event == "misread":
            state = "retry"
            say(f"\n\nSpot read failed due to misread (Not enough light)\n{RETRY}")
        elif event == "calibration-failure":
            next_calibration_fails = True
        elif event == "disconnected":
            state = "retry"
            disconnected = True
            say(COMMUNICATION_FAILURE)
        elif event == "closed":
            say("\n\nCommunications failure\n")
            return 1


if __name__ == "__main__":
    sys.exit(main())
