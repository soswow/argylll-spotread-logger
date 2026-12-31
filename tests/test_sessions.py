"""Whole runs of the program against tests/fake_spotread.py."""

import asyncio
import csv
import json
import os
import signal
import socket
import subprocess
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

import aiohttp
import pytest

from spotread_logger.cli import main

TESTS = Path(__file__).resolve().parent
FAKE_SPOTREAD = str(TESTS / "fake_spotread.py")
OLD_JSON = TESTS / "data" / "colorchecker-capture-1779106935822.json"
OLD_CSV = TESTS / "data" / "colorchecker-capture-1779106935822.csv"


def _free_port() -> int:
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", 0))
        return int(holder.getsockname()[1])


class ChartRun:
    """The chart command, its page, and the hand on the instrument."""

    def __init__(self, folder: Path, page: aiohttp.ClientWebSocketResponse) -> None:
        self.folder = folder
        self.page = page
        self.state: dict = {}
        self.sounds: list[str] = []

    def at_instrument(self, event: str) -> None:
        with (self.folder / "events").open("a") as handle:
            handle.write(f"{event}\n")

    async def press(self, action: str) -> None:
        await self.page.send_json({"type": action})

    async def until(self, done: Callable[[dict], bool]) -> dict:
        async def follow() -> dict:
            while not (self.state and done(self.state)):
                message = await self.page.receive_json()
                if message["type"] == "sound":
                    self.sounds.append(message["sound"])
                else:
                    self.state = message["state"] or {}
            return self.state

        return await asyncio.wait_for(follow(), timeout=15)

    async def phase(self, name: str) -> dict:
        return await self.until(lambda state: state["phase"] == name)

    async def readings(self, count: int) -> dict:
        """Press the instrument's button until this many readings are saved."""
        while sum(self.state["counts"]) < count:
            before = sum(self.state["counts"])
            self.at_instrument("button")
            await self.until(lambda state, before=before: sum(state["counts"]) > before)
        return self.state

    async def start_measuring(self) -> None:
        await self.phase("needs_calibration")
        await self.press("calibrate")
        await self.phase("ready")
        await self.press("start")
        await self.phase("measuring")

    def captures(self) -> list[Path]:
        return sorted(self.folder.glob("*.json"))


def _run_chart(
    folder: Path,
    script: Callable[[ChartRun], Awaitable[None]],
    *arguments: str,
) -> str:
    """Run the command, follow the script on its page, and stop it with Ctrl-C."""

    async def drive() -> str:
        port = _free_port()
        process = subprocess.Popen(
            [sys.executable, "-m", "spotread_logger", "chart", "--spotread", FAKE_SPOTREAD]
            + ["--port", str(port), *arguments],
            cwd=folder,
            env={
                **os.environ,
                "PYTHONPATH": str(TESTS.parent),
                "FAKE_SPOTREAD_EVENTS": str(folder / "events"),
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            async with aiohttp.ClientSession() as client:
                for _attempt in range(100):
                    try:
                        page = await client.ws_connect(f"http://127.0.0.1:{port}/ws")
                        break
                    except aiohttp.ClientError:
                        await asyncio.sleep(0.05)
                else:
                    raise AssertionError("the page did not open")
                await script(ChartRun(folder, page))
                process.send_signal(signal.SIGINT)
                output, _ = await asyncio.to_thread(process.communicate, timeout=10)
            assert process.returncode == 0, output
            assert "Traceback" not in output
            return output
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()

    return asyncio.run(drive())


def test_a_whole_chart_gives_the_same_csv_as_the_old_tool(tmp_path: Path) -> None:
    async def script(run: ChartRun) -> None:
        await run.start_measuring()
        assert run.state["headline"] == "Patch 1 of 24"
        assert run.state["active"] == 0
        await run.readings(3)
        await run.until(lambda state: state["active"] == 1)
        await run.readings(72)
        state = await run.phase("completed")
        assert state["counts"] == [3] * 24
        await run.press("start")
        state = await run.phase("measuring")
        assert state["counts"] == [0] * 24
        await run.readings(1)

    output = _run_chart(tmp_path, script, "--output", "chart.json")
    assert "connected: ColorMunki" in output

    saved = json.loads((tmp_path / "chart.json").read_text())
    old = json.loads(OLD_JSON.read_text())
    assert saved["meta"]["spotreadCommand"] == ["-H", "-s", "-v"]
    assert list(saved["meta"]) == list(old["meta"])
    for patch, old_patch in zip(saved["patches"], old["patches"], strict=True):
        for reading, old_reading in zip(
            patch["measurements"], old_patch["measurements"], strict=True
        ):
            assert list(reading) == list(old_reading)
            assert {**reading, "capturedAt": ""} == {**old_reading, "capturedAt": ""}

    # Another run has its own file, and the finished one is still whole.
    second = json.loads((tmp_path / "chart-2.json").read_text())
    assert len(second["patches"][0]["measurements"]) == 1
    assert main(["chart-csv", str(tmp_path / "chart.json")]) == 0
    assert (tmp_path / "chart.csv").read_bytes() == OLD_CSV.read_bytes()

    # Only the instrument's button took readings.
    assert (tmp_path / "events.keys").read_text().splitlines() == [
        "calibrate '\\n'",
        "measure 'q'",
    ]


def test_the_sounds_follow_the_readings(tmp_path: Path) -> None:
    async def script(run: ChartRun) -> None:
        await run.start_measuring()
        await run.readings(4)
        run.at_instrument("wrong-position")
        await run.until(lambda state: state["error"] is not None)
        await run.readings(5)
        assert run.sounds == [
            "calibration_done",
            "reading_ok",
            "reading_ok",
            "patch_done",
            "reading_ok",
            "error",
        ]

    _run_chart(tmp_path, script)


def test_failed_readings_are_explained_and_not_counted(tmp_path: Path) -> None:
    async def script(run: ChartRun) -> None:
        await run.phase("needs_calibration")
        await run.press("start")
        await run.press("calibrate")
        await run.phase("ready")
        run.at_instrument("button")
        state = await run.until(lambda state: state["error"] is not None)
        assert "not saved" in state["error"]
        assert run.captures() == []

        await run.press("start")
        await run.phase("measuring")
        await run.readings(1)
        for event, expected in (
            ("wrong-position", "wrong position"),
            ("misread", "misread (Not enough light)"),
            ("short-spectrum", "40 of 106 samples"),
        ):
            run.at_instrument(event)
            state = await run.until(lambda state: state["error"] is not None)
            assert expected in state["error"]
            assert state["phase"] == "measuring"
            before = sum(state["counts"])
            state = await run.readings(before + 1)
            assert state["error"] is None
        assert sum(run.state["counts"]) == 4

    _run_chart(tmp_path, script)


def test_reset_clears_the_run_in_the_same_file(tmp_path: Path) -> None:
    async def script(run: ChartRun) -> None:
        await run.start_measuring()
        await run.readings(5)
        await run.press("reset")
        state = await run.until(lambda state: sum(state["counts"]) == 0)
        assert state["phase"] == "measuring"
        assert len(run.captures()) == 1
        await run.readings(2)

    _run_chart(tmp_path, script)
    (capture,) = tmp_path.glob("colorchecker-capture-*.json")
    patches = json.loads(capture.read_text())["patches"]
    assert [len(patch["measurements"]) for patch in patches] == [2] + [0] * 23
    keys = (tmp_path / "events.keys").read_text().splitlines()
    assert keys == ["calibrate '\\n'", "measure 'q'"]


def test_abort_keeps_the_readings_and_calibrates_again(tmp_path: Path) -> None:
    async def script(run: ChartRun) -> None:
        await run.start_measuring()
        await run.readings(4)
        await run.press("abort")
        state = await run.phase("restarting")
        assert "chart.json" in state["detail"]
        await run.start_measuring()
        assert run.state["counts"] == [0] * 24
        await run.readings(1)

    _run_chart(tmp_path, script, "--output", "chart.json")
    first = json.loads((tmp_path / "chart.json").read_text())
    second = json.loads((tmp_path / "chart-2.json").read_text())
    assert [len(patch["measurements"]) for patch in first["patches"][:3]] == [3, 1, 0]
    assert len(second["patches"][0]["measurements"]) == 1


def test_a_calibration_in_the_middle_keeps_the_run_and_its_last_reading(tmp_path: Path) -> None:
    async def script(run: ChartRun) -> None:
        await run.start_measuring()
        await run.readings(4)
        run.at_instrument("button-then-calibration")
        state = await run.phase("needs_calibration")
        assert sum(state["counts"]) == 5
        run.at_instrument("calibration-failure")
        await asyncio.sleep(0.1)
        await run.press("calibrate")
        await run.phase("calibrating")
        state = await run.phase("needs_calibration")
        assert "Sensor is saturated" in state["error"]
        await run.press("calibrate")
        state = await run.phase("measuring")
        assert sum(state["counts"]) == 5
        assert state["active"] == 1
        await run.readings(6)

    _run_chart(tmp_path, script)


def test_a_lost_instrument_can_be_reconnected(tmp_path: Path) -> None:
    async def script(run: ChartRun) -> None:
        await run.start_measuring()
        await run.readings(1)
        run.at_instrument("closed")
        state = await run.phase("failed")
        assert "Communications failure" in state["error"]
        assert state["actions"] == ["reconnect"]
        await run.press("reconnect")
        await run.phase("needs_calibration")
        await run.press("abort")
        await run.phase("restarting")

    _run_chart(tmp_path, script)


def test_ctrl_c_works_while_no_spotread_is_running(tmp_path: Path) -> None:
    async def script(run: ChartRun) -> None:
        await run.phase("needs_calibration")
        run.at_instrument("closed")
        await run.phase("failed")

    _run_chart(tmp_path, script)


def test_an_unplugged_instrument_does_not_fail_forever(tmp_path: Path) -> None:
    async def script(run: ChartRun) -> None:
        await run.start_measuring()
        run.at_instrument("disconnected")
        state = await run.phase("failed")
        assert "communication problem" in state["error"]

    _run_chart(tmp_path, script)


def test_no_prompt_calibrates_at_once_and_no_calibration_skips_it(tmp_path: Path) -> None:
    async def script(run: ChartRun) -> None:
        await run.phase("ready")

    _run_chart(tmp_path, script, "--no-prompt")
    _run_chart(tmp_path, script, "--no-calibration")


def test_an_existing_output_is_not_written_over(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    existing = tmp_path / "chart.json"
    existing.write_text("keep")
    assert main(["chart", "--output", str(existing), "--spotread", FAKE_SPOTREAD]) == 1
    assert "already exists" in capsys.readouterr().err
    assert existing.read_text() == "keep"


def test_the_page_takes_commands_only_from_this_computer(tmp_path: Path) -> None:
    async def script(run: ChartRun) -> None:
        port = run.page.get_extra_info("peername")[1]
        async with aiohttp.ClientSession() as client:
            page = await client.get(f"http://127.0.0.1:{port}/")
            assert "Spyder Checkr 24" in await page.text()
            for headers in (
                {"Origin": "https://example.org"},
                {"Host": f"example.org:{port}", "Origin": f"http://example.org:{port}"},
            ):
                denied = await client.get(f"http://127.0.0.1:{port}/ws", headers=headers)
                assert denied.status == 403
        await run.page.send_str("not json")
        await run.page.send_str("[1]")
        await run.press("unknown")
        await run.start_measuring()

    _run_chart(tmp_path, script)


def test_logging_still_takes_readings_on_a_timer(tmp_path: Path) -> None:
    output = tmp_path / "readings.csv"
    process = subprocess.Popen(
        [sys.executable, "-m", "spotread_logger", "--mode", "reflectance", "--interval", "min"]
        + ["--no-prompt", "--output", str(output), "--spotread", FAKE_SPOTREAD],
        cwd=tmp_path,
        env={
            **os.environ,
            "PYTHONPATH": str(TESTS.parent),
            "PYTHONUNBUFFERED": "1",
            "FAKE_SPOTREAD_EVENTS": str(tmp_path / "events"),
        },
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout is not None
        for _line in process.stdout:
            if output.exists() and len(output.read_text().splitlines()) > 3:
                break
        process.send_signal(signal.SIGINT)
        process.communicate(timeout=10)
    finally:
        if process.poll() is None:
            process.kill()
    assert process.returncode == 0
    rows = list(csv.DictReader(output.open()))
    old = json.loads(OLD_JSON.read_text())["patches"][0]["measurements"]
    for row, reading in zip(rows, old, strict=False):
        assert row["measurement_mode"] == "reflectance"
        assert json.loads(row["spectrum_values"]) == reading["spectralValues"]
        assert float(row["lab_l"]) == reading["labD50"]["l"]
