"""Progress through the chart: which patch is next, what is saved, what the page says."""

import time
from collections.abc import Callable
from pathlib import Path

from spotread_logger.chart_document import (
    READINGS_PER_PATCH,
    CaptureDocument,
    measurement_from_reading,
    new_document,
    write_document,
)
from spotread_logger.chart_patches import CHART_PATCHES
from spotread_logger.models import SpotReading
from spotread_logger.session import utc_timestamp

# What the page may ask for in each phase. Other requests are ignored.
ACTIONS: dict[str, tuple[str, ...]] = {
    "connecting": ("abort",),
    "needs_calibration": ("calibrate", "abort"),
    "calibrating": ("abort",),
    "ready": ("start", "abort"),
    "measuring": ("reset", "abort"),
    "completed": ("start", "abort"),
    "restarting": (),
    "failed": ("reconnect",),
}


class CapturePaths:
    """A new file for every run, so a finished chart is never written over."""

    def __init__(self, output: str | None) -> None:
        self._output = None if output is None else Path(output).resolve()
        if self._output is not None and self._output.exists():
            raise ValueError(f"{output} already exists; choose another --output")

    def next_path(self) -> Path:
        first = self._output
        if first is None:
            first = Path.cwd() / f"colorchecker-capture-{time.time_ns() // 1_000_000}.json"
        path = first
        number = 2
        while path.exists():
            path = first.with_name(f"{first.stem}-{number}{first.suffix}")
            number += 1
        return path


class ChartCapture:
    def __init__(
        self,
        paths: CapturePaths,
        spotread_path: str,
        spotread_arguments: list[str],
        on_change: Callable[[dict[str, object]], None],
        on_sound: Callable[[str], None],
    ) -> None:
        self._paths = paths
        self._spotread_path = spotread_path
        self._spotread_arguments = spotread_arguments
        self._on_change = on_change
        self._on_sound = on_sound
        self._pipeline_started_at = ""
        self._document: CaptureDocument | None = None
        self._path: Path | None = None
        self._headline = ""
        self._detail = ""
        self._error: str | None = None
        self.phase = "connecting"

    @property
    def actions(self) -> tuple[str, ...]:
        return ACTIONS[self.phase]

    def state(self) -> dict[str, object]:
        return {
            "phase": self.phase,
            "headline": self._headline,
            "detail": self._detail,
            "error": self._error,
            "output": None if self._path is None else str(self._path),
            "counts": self._counts(),
            "active": self._active_index() if self.phase == "measuring" else None,
            "actions": list(self.actions),
        }

    def connecting(self) -> None:
        self._pipeline_started_at = utc_timestamp()
        self._document = None
        self._path = None
        self._show("connecting", "Connecting to the instrument", "Starting spotread…")

    def needs_calibration(self, error: str | None) -> None:
        detail = "Turn the dial to the calibration position, then press Calibrate."
        if self._run_is_open():
            detail += " The readings so far are kept."
        self._show("needs_calibration", "Calibration", detail, error)
        if error is not None or self._run_is_open():
            self._on_sound("error")

    def calibrating(self) -> None:
        self._show("calibrating", "Calibrating", "Keep the dial in the calibration position.")

    def calibrated(self) -> None:
        """spotread is waiting for a reading. Carry on with a run that was interrupted."""
        self._on_sound("calibration_done")
        if self._run_is_open():
            self._show_next_reading("Turn the dial back to the surface position. ")
        elif self._document is not None:
            self._show_completed()
        else:
            self._show(
                "ready",
                "Ready to measure",
                "Turn the dial to the surface position and place the instrument on "
                f"{_patch_label(0)}, top left. Then press Start capture.",
            )

    def start(self) -> None:
        self._path = self._paths.next_path()
        self._begin()

    def reset(self) -> None:
        """Clear the unfinished run and begin it again, in the same file."""
        self._begin()

    def add_reading(self, reading: SpotReading) -> None:
        if self.phase != "measuring" or self._document is None:
            self.problem("That reading was not saved. Press the start button first.", sound=False)
            return
        index = self._active_index()
        measurements = self._document.patches[index].measurements
        try:
            measurement = measurement_from_reading(reading, len(measurements) + 1)
        except ValueError as error:
            self.problem(f"That reading was not counted: {error}. Take it again.")
            return
        measurements.append(measurement)
        patch_finished = len(measurements) == READINGS_PER_PATCH
        chart_finished = patch_finished and index == len(CHART_PATCHES) - 1
        if chart_finished:
            self._document.meta["completedAt"] = utc_timestamp()
        self._save()
        if chart_finished:
            self._show_completed()
            self._on_sound("session_done")
            return
        self._show_next_reading("")
        self._on_sound("patch_done" if patch_finished else "reading_ok")

    def wrong_position(self) -> None:
        self.problem(
            "The sensor was in the wrong position. Turn the dial to the surface position, "
            "keep the instrument flat on the patch, and press its button again."
        )

    def problem(self, message: str, sound: bool = True) -> None:
        """Say what went wrong and stay on the same reading."""
        self._error = message
        self._changed()
        if sound:
            self._on_sound("error")

    def restarting(self) -> None:
        detail = "spotread was stopped and will start again in a moment."
        self._show("restarting", "Aborted", detail + self._kept())

    def failed(self, message: str) -> None:
        detail = "Check the USB cable and that no other program uses the instrument."
        self._show("failed", "spotread stopped", detail + self._kept(), message)
        self._on_sound("error")

    def _kept(self) -> str:
        if self._path is None or sum(self._counts()) == 0:
            return ""
        return f" The readings so far are in {self._path.name}."

    def _begin(self) -> None:
        self._document = new_document(
            self._spotread_path,
            self._spotread_arguments,
            self._pipeline_started_at,
            utc_timestamp(),
        )
        self._save()
        self._show_next_reading("")

    def _save(self) -> None:
        assert self._document is not None and self._path is not None
        write_document(self._path, self._document)

    def _run_is_open(self) -> bool:
        return self._document is not None and "completedAt" not in self._document.meta

    def _counts(self) -> list[int]:
        if self._document is None:
            return [0] * len(CHART_PATCHES)
        return [len(capture.measurements) for capture in self._document.patches]

    def _active_index(self) -> int:
        return next(
            index for index, count in enumerate(self._counts()) if count < READINGS_PER_PATCH
        )

    def _show_next_reading(self, before: str) -> None:
        index = self._active_index()
        self._show(
            "measuring",
            f"Patch {index + 1} of {len(CHART_PATCHES)}",
            f"{before}Place the instrument on {_patch_label(index)} and press its button. "
            f"Reading {self._counts()[index] + 1} of {READINGS_PER_PATCH}.",
        )

    def _show_completed(self) -> None:
        self._show("completed", "All patches measured", "Press Another run to measure it again.")

    def _show(self, phase: str, headline: str, detail: str, error: str | None = None) -> None:
        self.phase = phase
        self._headline = headline
        self._detail = detail
        self._error = error
        self._changed()

    def _changed(self) -> None:
        self._on_change(self.state())


def _patch_label(index: int) -> str:
    patch = CHART_PATCHES[index]
    return f"{patch.name} (#{patch.number})"
