"""One CSV row per patch: the mean of its readings, one column per wavelength."""

import csv
import io
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal

from spotread_logger.chart_document import CaptureDocument, mean_values, wavelengths_nm

PATCH_COLUMNS = ["patch_number", "patch_id", "patch_name", "chart_row", "chart_col"]


def _fixed(value: float, digits: int) -> str:
    """Round halves up. format() rounds an exact half to the even digit instead."""
    step = Decimal(1).scaleb(-digits)
    return format(Decimal(value).quantize(step, rounding=ROUND_HALF_UP), "f")


def spectra_csv(document: CaptureDocument, on_warning: Callable[[str], None]) -> str:
    measured = []
    for capture in document.patches:
        if len(capture.measurements) == 0:
            on_warning(f"skipping #{capture.patch.number} {capture.patch.name}: no measurements")
            continue
        measured.append(capture)
    if len(measured) == 0:
        raise ValueError("no patch has measurements")

    first = measured[0].measurements[0]
    expected = (first.start_nm, first.end_nm, len(first.values))
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(PATCH_COLUMNS + [_fixed(nm, 1) for nm in wavelengths_nm(first)])
    for capture in measured:
        patch = capture.patch
        for measurement in capture.measurements:
            found = (measurement.start_nm, measurement.end_nm, len(measurement.values))
            if found != expected:
                raise ValueError(
                    f"patch #{patch.number} ({patch.id}) repeat {measurement.repeat} "
                    "has a different wavelength range or sample count"
                )
        writer.writerow(
            [patch.number, patch.id, patch.name, patch.row, patch.column]
            + [_fixed(value, 3) for value in mean_values(capture)]
        )
    return buffer.getvalue()
