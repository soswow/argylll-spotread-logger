"""Spyder Checkr 24 (post-2018) patches, in the order they are measured.

The card has 6 rows and 4 columns. On the page it is turned a quarter, so the
column Teal to Brown is the top row and capture order reads left to right, then
top to bottom. row and column are the 0-based cell on the physical card.
"""

from dataclasses import dataclass

CHART_ROWS = 6
CHART_COLUMNS = 4


@dataclass(frozen=True)
class ChartPatch:
    number: int
    row: int
    column: int
    id: str
    name: str
    # Approximate color for the page and the plots. The measured spectrum is the reference.
    srgb: tuple[int, int, int]


CHART_PATCHES: tuple[ChartPatch, ...] = (
    ChartPatch(1, 0, 3, "teal", "Teal", (95, 175, 165)),
    ChartPatch(2, 1, 3, "lavender", "Lavender", (195, 185, 225)),
    ChartPatch(3, 2, 3, "olive-green", "Olive green", (85, 95, 55)),
    ChartPatch(4, 3, 3, "sky-blue", "Sky blue", (95, 165, 220)),
    ChartPatch(5, 4, 3, "peach", "Peach", (235, 195, 175)),
    ChartPatch(6, 5, 3, "brown", "Brown", (105, 70, 50)),
    ChartPatch(7, 0, 2, "orange", "Orange", (235, 125, 45)),
    ChartPatch(8, 1, 2, "blue", "Blue", (55, 95, 175)),
    ChartPatch(9, 2, 2, "coral", "Coral", (225, 105, 110)),
    ChartPatch(10, 3, 2, "violet", "Violet", (110, 65, 145)),
    ChartPatch(11, 4, 2, "chartreuse", "Chartreuse", (175, 205, 75)),
    ChartPatch(12, 5, 2, "gold", "Gold", (210, 165, 55)),
    ChartPatch(13, 0, 1, "cyan", "Cyan", (140, 215, 235)),
    ChartPatch(14, 1, 1, "magenta", "Magenta", (215, 75, 140)),
    ChartPatch(15, 2, 1, "yellow", "Yellow", (250, 225, 55)),
    ChartPatch(16, 3, 1, "red", "Red", (200, 55, 65)),
    ChartPatch(17, 4, 1, "green", "Green", (75, 165, 85)),
    ChartPatch(18, 5, 1, "navy", "Navy", (30, 55, 115)),
    ChartPatch(19, 0, 0, "white", "White", (250, 250, 248)),
    ChartPatch(20, 1, 0, "very-light-gray", "Very light gray", (240, 240, 240)),
    ChartPatch(21, 2, 0, "light-gray", "Light gray", (195, 195, 196)),
    ChartPatch(22, 3, 0, "medium-gray", "Medium gray", (140, 140, 140)),
    ChartPatch(23, 4, 0, "dark-gray", "Dark gray", (90, 90, 90)),
    ChartPatch(24, 5, 0, "black", "Black", (28, 28, 30)),
)
