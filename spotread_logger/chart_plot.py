"""PNG plots of the measured spectra. Needs matplotlib."""

from collections.abc import Callable
from pathlib import Path

from matplotlib import patheffects
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from spotread_logger.chart_document import (
    CaptureDocument,
    PatchCapture,
    mean_values,
    wavelengths_nm,
)

DPI = 100
REPEAT_COLORS = ("#2563eb", "#dc2626", "#16a34a", "#ca8a04", "#7c3aed")
# The lines are drawn in the patch colors, and white has to show.
ALL_PATCHES_BACKGROUND = "#dcdedf"
TEXT_COLOR = "#33393b"


def find_patch(document: CaptureDocument, selector: str) -> PatchCapture:
    """Look up a patch by number, id, or name."""
    wanted = selector.strip().lower()
    for capture in document.patches:
        patch = capture.patch
        if wanted in {str(patch.number), patch.id.lower(), patch.name.lower()}:
            return capture
    raise ValueError(
        f'no patch matches "{selector}"; use all, a number from 1 to 24, '
        'an id such as teal, or a name such as "Olive green"'
    )


def _new_plot(width: int, height: int, title: str):
    figure = Figure(figsize=(width / DPI, height / DPI), dpi=DPI, layout="constrained")
    FigureCanvasAgg(figure)
    axes = figure.add_subplot()
    axes.set_title(title, fontsize=13, fontweight="bold", color=TEXT_COLOR)
    axes.set_xlabel("Wavelength (nm)", color=TEXT_COLOR)
    axes.set_ylabel("Reflectance (%)", color=TEXT_COLOR)
    axes.tick_params(colors=TEXT_COLOR, length=0)
    axes.set_axisbelow(True)
    for spine in axes.spines.values():
        spine.set_visible(False)
    return figure, axes


def _finish(figure: Figure, axes, output_path: str | Path) -> None:
    axes.set_ylim(bottom=min(0, axes.get_ylim()[0]))
    axes.margins(x=0.01)
    figure.savefig(output_path, dpi=DPI, format="png")


def plot_patch(capture: PatchCapture, output_path: str | Path) -> None:
    """One line per repeat."""
    patch = capture.patch
    if len(capture.measurements) == 0:
        raise ValueError(f"{patch.name} has no measurements to plot")
    figure, axes = _new_plot(1000, 620, f"{patch.name} (#{patch.number} · {patch.id})")
    axes.grid(color="#e3e6e7", linewidth=0.8)
    for index, measurement in enumerate(capture.measurements):
        axes.plot(
            wavelengths_nm(measurement),
            measurement.values,
            color=REPEAT_COLORS[index % len(REPEAT_COLORS)],
            linewidth=1,
            label=f"Repeat {measurement.repeat}",
        )
    axes.legend(loc="best", frameon=False, labelcolor=TEXT_COLOR)
    _finish(figure, axes, output_path)


def plot_all_patches(
    document: CaptureDocument,
    output_path: str | Path,
    on_warning: Callable[[str], None],
) -> None:
    """One line per patch: the mean of its repeats, in the patch color."""
    figure, axes = _new_plot(1100, 720, "All patches (mean of repeats per patch)")
    axes.set_facecolor(ALL_PATCHES_BACKGROUND)
    axes.grid(color="#cdd0d1", linewidth=0.8)
    plotted = 0
    for capture in document.patches:
        patch = capture.patch
        if len(capture.measurements) == 0:
            on_warning(f"skipping #{patch.number} {patch.name}: no measurements")
            continue
        axes.plot(
            wavelengths_nm(capture.measurements[0]),
            mean_values(capture),
            color=tuple(channel / 255 for channel in patch.srgb),
            linewidth=1.6,
            label=f"#{patch.number} {patch.name}",
            # A thin dark edge keeps the grays apart from the background.
            path_effects=[
                patheffects.Stroke(linewidth=2.4, foreground="#5b6163"),
                patheffects.Normal(),
            ],
        )
        plotted += 1
    if plotted == 0:
        raise ValueError("no patch has measurements")
    figure.legend(
        loc="outside right center",
        fontsize=9,
        frameon=False,
        labelcolor=TEXT_COLOR,
    )
    _finish(figure, axes, output_path)
