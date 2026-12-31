"""The chart page: the grid, the buttons, and the sound cues."""

from collections.abc import Callable
from pathlib import Path

from spotread_logger.chart_document import READINGS_PER_PATCH
from spotread_logger.chart_patches import CHART_COLUMNS, CHART_PATCHES
from spotread_logger.dashboard import PageServer, PageState

CHART_PAGE_PATH = Path(__file__).resolve().parent / "static" / "chart.html"


def patches_payload() -> list[dict[str, object]]:
    return [
        {
            "number": patch.number,
            "name": patch.name,
            "srgb": list(patch.srgb),
            # The card is turned a quarter, so patch 1 is at the top left.
            "grid_row": CHART_COLUMNS - patch.column,
            "grid_column": patch.row + 1,
        }
        for patch in CHART_PATCHES
    ]


class ChartPageState(PageState):
    def __init__(self) -> None:
        super().__init__()
        self._state: dict[str, object] | None = None

    def publish_state(self, state: dict[str, object]) -> None:
        with self._lock:
            self._state = state
        self._submit({"type": "state", "state": state})

    def publish_sound(self, sound: str) -> None:
        self._submit({"type": "sound", "sound": sound})

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return {
                "type": "snapshot",
                "patches": patches_payload(),
                "readings_per_patch": READINGS_PER_PATCH,
                "state": self._state,
            }


def chart_page_server(
    port: int,
    state: ChartPageState,
    on_command: Callable[[str], None],
) -> PageServer:
    return PageServer(port, state, CHART_PAGE_PATH, on_command)
