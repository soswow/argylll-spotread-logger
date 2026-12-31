"""Drive spotread through the chart. Readings are taken with the instrument's button."""

import queue
import re
import signal
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import pexpect

from spotread_logger.chart_capture import ChartCapture
from spotread_logger.models import InstrumentIdentity
from spotread_logger.parse_reading import (
    extract_reading_block,
    parse_instrument_identity,
    parse_spot_reading,
)
from spotread_logger.session import (
    CALIBRATION_PROMPT,
    MEASURE_PROMPT,
    RETRY_PROMPT,
    StopController,
    close_spotread,
    describe_instrument,
    spawn_spotread,
    utc_timestamp,
)

CALIBRATION_RETRY_PROMPT = r"(?i)hit any key to retry, or Esc or Q to abort:"
PROMPTS = [CALIBRATION_PROMPT, CALIBRATION_RETRY_PROMPT, MEASURE_PROMPT, RETRY_PROMPT]
POLL_SECONDS = 0.1
RESTART_SECONDS = 1.5
QUICK_FAILURE_LIMIT = 3
_MESSAGE_LIMIT = 300

_WRONG_POSITION = re.compile(r"sensor being in the wrong position", re.IGNORECASE)
_FAILURE_LINE = re.compile(r"^.*(?:fail|error|unable|timed out).*$", re.IGNORECASE | re.MULTILINE)


@dataclass
class ChartSessionOptions:
    command: str
    arguments: list[str]
    # True sends the calibration key without waiting for the page's button.
    calibrate_at_once: bool
    timeout_seconds: float
    on_status: Callable[[str], None]
    commands: queue.SimpleQueue[str] = field(default_factory=queue.SimpleQueue)


class _Aborted(Exception):
    """The page asked to stop spotread and start it again."""


class _Stopped(Exception):
    """Ctrl-C."""


def failure_text(text: str) -> str:
    """The line that says what failed, or the end of the output when none does."""
    lines = [" ".join(line.split()) for line in _FAILURE_LINE.findall(text)]
    message = lines[-1] if len(lines) > 0 else " ".join(text.split())
    if len(message) > _MESSAGE_LIMIT:
        return f"...{message[-_MESSAGE_LIMIT:]}"
    return message


class _ChartSession:
    def __init__(self, options: ChartSessionOptions, capture: ChartCapture) -> None:
        self._options = options
        self._capture = capture
        self._controller = StopController(options.on_status)
        self._calibrate_pressed = False
        self._reconnect_pressed = False

    def run(self) -> None:
        previous_sigint = signal.getsignal(signal.SIGINT)
        previous_sigterm = signal.getsignal(signal.SIGTERM)
        signal.signal(signal.SIGINT, self._controller.request)
        signal.signal(signal.SIGTERM, self._controller.request)
        try:
            while True:
                self._run_spotread_once()
        except _Stopped:
            pass
        finally:
            signal.signal(signal.SIGINT, previous_sigint)
            signal.signal(signal.SIGTERM, previous_sigterm)

    def _run_spotread_once(self) -> None:
        """Return when spotread should be started again."""
        self._check_page()
        options = self._options
        self._capture.connecting()
        child = spawn_spotread(options.command, options.arguments, options.timeout_seconds)
        self._controller.child = child
        failure: str | None = None
        try:
            self._follow_prompts(child)
        except _Aborted:
            pass
        except (RuntimeError, TimeoutError) as error:
            if self._controller.requested:
                raise _Stopped from error
            failure = str(error)
        except _Stopped:
            # q is already sent. Give spotread a moment to release the instrument.
            try:
                child.expect(pexpect.EOF, timeout=2)
            except pexpect.TIMEOUT:
                pass
            raise
        finally:
            self._controller.child = None
            close_spotread(child, quit_already_sent=self._controller.requested)
        if failure is None:
            self._capture.restarting()
            self._wait(lambda: False, RESTART_SECONDS)
            return
        self._capture.failed(failure)
        self._reconnect_pressed = False
        self._wait(lambda: self._reconnect_pressed)

    def _follow_prompts(self, child: pexpect.spawn) -> None:
        instrument: InstrumentIdentity | None = None
        calibration_key_sent = False
        quick_failures = 0
        retried_at = 0.0
        timeout: float | None = self._options.timeout_seconds
        while True:
            index, text = self._next_prompt(child, timeout)
            if instrument is None:
                instrument = parse_instrument_identity(text)
                self._options.on_status(describe_instrument(instrument))
            prompt = PROMPTS[index]
            if self._capture.phase not in {"connecting", "calibrating"}:
                # spotread can go from a reading straight to a calibration prompt,
                # so look for the reading whichever prompt came next.
                self._take_reading(text, instrument, prompt)

            if prompt in {CALIBRATION_PROMPT, CALIBRATION_RETRY_PROMPT}:
                error = None
                if calibration_key_sent:
                    error = "Calibration did not finish. Check the dial and try again."
                    if prompt == CALIBRATION_RETRY_PROMPT:
                        error = f"{failure_text(text)}. Check the dial and try again."
                self._capture.needs_calibration(error)
                if calibration_key_sent or not self._options.calibrate_at_once:
                    self._calibrate_pressed = False
                    self._wait(lambda: self._calibrate_pressed or not child.isalive())
                if not child.isalive():
                    raise RuntimeError("spotread closed while waiting to calibrate")
                self._capture.calibrating()
                child.send("\r")
                calibration_key_sent = True
                timeout = self._options.timeout_seconds
                continue

            timeout = None
            if prompt == RETRY_PROMPT:
                # An unplugged instrument fails again at once, without a button press.
                now = time.monotonic()
                quick_failures = quick_failures + 1 if now - retried_at < 1 else 0
                if quick_failures == QUICK_FAILURE_LIMIT:
                    raise RuntimeError(failure_text(text))
                retried_at = now
                # One key returns to the measuring prompt. It does not take a reading.
                child.send(" ")
                continue
            calibration_key_sent = False
            if self._capture.phase in {"connecting", "calibrating"}:
                self._capture.calibrated()

    def _take_reading(self, text: str, instrument: InstrumentIdentity, prompt: str) -> None:
        block = extract_reading_block(text)
        if "Spectrum from" in block:
            reading = parse_spot_reading(block, utc_timestamp(), instrument, "reflectance")
            self._capture.add_reading(reading)
            return
        if _WRONG_POSITION.search(block) is not None:
            self._capture.wrong_position()
            return
        if prompt in {MEASURE_PROMPT, RETRY_PROMPT} and block != "":
            self._capture.problem(f"No reading: {failure_text(block)}. Take it again.")

    def _next_prompt(self, child: pexpect.spawn, timeout: float | None) -> tuple[int, str]:
        """Wait for spotread while still answering the page. None waits for the user."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            self._check_page()
            try:
                index = child.expect(PROMPTS, timeout=POLL_SECONDS)
            except pexpect.TIMEOUT:
                if deadline is not None and time.monotonic() > deadline:
                    raise TimeoutError(
                        f"timed out after {timeout:g}s waiting for spotread"
                    ) from None
                continue
            except pexpect.EOF as error:
                said = failure_text(str(child.before or "").replace("\r", ""))
                message = "spotread closed" if said == "" else f"spotread closed: {said}"
                raise RuntimeError(message) from error
            return index, str(child.before or "").replace("\r", "")

    def _wait(self, done: Callable[[], bool], seconds: float | None = None) -> None:
        deadline = None if seconds is None else time.monotonic() + seconds
        while True:
            self._check_page()
            if done() or (deadline is not None and time.monotonic() > deadline):
                return
            time.sleep(POLL_SECONDS / 2)

    def _check_page(self) -> None:
        if self._controller.requested:
            raise _Stopped
        while True:
            try:
                command = self._options.commands.get_nowait()
            except queue.Empty:
                return
            if command not in self._capture.actions:
                continue
            if command == "abort":
                raise _Aborted
            if command == "calibrate":
                self._calibrate_pressed = True
            elif command == "reconnect":
                self._reconnect_pressed = True
            elif command == "start":
                self._capture.start()
            elif command == "reset":
                self._capture.reset()


def run_chart_session(options: ChartSessionOptions, capture: ChartCapture) -> None:
    """Measure charts until Ctrl-C."""
    _ChartSession(options, capture).run()
