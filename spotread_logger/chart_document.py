"""The chart capture file.

This is the JSON that colormunki-scripts wrote, with the same names and order,
so files from either tool can be read, exported, and plotted.
"""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from spotread_logger.chart_patches import CHART_PATCHES, ChartPatch
from spotread_logger.models import SpotReading

READINGS_PER_PATCH = 3


@dataclass
class PatchMeasurement:
    repeat: int
    captured_at: str
    start_nm: float
    end_nm: float
    step_count: float
    values: list[float]
    xyz: tuple[float, float, float]
    lab: tuple[float, float, float]
    peak_value: float | None = None
    peak_nm: float | None = None


@dataclass
class PatchCapture:
    patch: ChartPatch
    measurements: list[PatchMeasurement] = field(default_factory=list)


@dataclass
class CaptureDocument:
    # Kept as it was read, in the order it was read.
    meta: dict[str, object]
    patches: list[PatchCapture]


def new_document(
    spotread_path: str,
    spotread_arguments: list[str],
    pipeline_started_at: str,
    capture_started_at: str,
) -> CaptureDocument:
    return CaptureDocument(
        meta={
            "spotreadPath": spotread_path,
            "spotreadCommand": list(spotread_arguments),
            "pipelineStartedAt": pipeline_started_at,
            "measurementsPerPatch": READINGS_PER_PATCH,
            "captureStartedAt": capture_started_at,
        },
        patches=[PatchCapture(patch) for patch in CHART_PATCHES],
    )


def measurement_from_reading(reading: SpotReading, repeat: int) -> PatchMeasurement:
    """Raise ValueError when the reading is not a whole reflectance sample."""
    start_nm = reading.spectrum_start_nm
    end_nm = reading.spectrum_end_nm
    steps = reading.spectrum_steps
    if start_nm is None or end_nm is None or steps is None or len(reading.spectrum_values) == 0:
        raise ValueError("the reading has no spectrum")
    if len(reading.spectrum_values) != steps:
        raise ValueError(
            f"the spectrum has {len(reading.spectrum_values)} of {int(steps)} samples"
        )
    xyz = (reading.xyz_x, reading.xyz_y, reading.xyz_z)
    lab = (reading.lab_l, reading.lab_a, reading.lab_b)
    if None in xyz or None in lab:
        raise ValueError("the reading has no XYZ and Lab")
    return PatchMeasurement(
        repeat=repeat,
        captured_at=reading.timestamp,
        start_nm=start_nm,
        end_nm=end_nm,
        step_count=steps,
        values=list(reading.spectrum_values),
        xyz=xyz,  # type: ignore[arg-type]
        lab=lab,  # type: ignore[arg-type]
        peak_value=reading.peak_value,
        peak_nm=reading.peak_wavelength_nm,
    )


def wavelengths_nm(measurement: PatchMeasurement) -> list[float]:
    count = len(measurement.values)
    if count == 1:
        return [measurement.start_nm]
    span = measurement.end_nm - measurement.start_nm
    return [measurement.start_nm + index / (count - 1) * span for index in range(count)]


def mean_values(capture: PatchCapture) -> list[float]:
    """Mean of the repeats, sample by sample."""
    count = len(capture.measurements[0].values)
    for measurement in capture.measurements:
        if len(measurement.values) != count:
            raise ValueError(
                f"patch #{capture.patch.number} ({capture.patch.id}): repeat "
                f"{measurement.repeat} has {len(measurement.values)} samples, not {count}"
            )
    # Add in order. sum() compensates for rounding, which can change the last digit.
    means: list[float] = []
    for index in range(count):
        total = 0.0
        for measurement in capture.measurements:
            total += measurement.values[index]
        means.append(total / len(capture.measurements))
    return means


def _json_number(value: float) -> int | float:
    """JavaScript writes 380, not 380.0."""
    if float(value).is_integer():
        return int(value)
    return value


def _patch_json(patch: ChartPatch) -> dict[str, object]:
    return {
        "patchNumber": patch.number,
        "row": patch.row,
        "col": patch.column,
        "id": patch.id,
        "name": patch.name,
        "srgb": list(patch.srgb),
    }


def _measurement_json(measurement: PatchMeasurement) -> dict[str, object]:
    record: dict[str, object] = {
        "repeat": measurement.repeat,
        "capturedAt": measurement.captured_at,
        "wavelengthStartNm": _json_number(measurement.start_nm),
        "wavelengthEndNm": _json_number(measurement.end_nm),
        "stepCount": _json_number(measurement.step_count),
        "spectralValues": [_json_number(value) for value in measurement.values],
    }
    if measurement.peak_value is not None:
        record["peakValue"] = _json_number(measurement.peak_value)
    if measurement.peak_nm is not None:
        record["peakNmApprox"] = _json_number(measurement.peak_nm)
    record["xyz"] = dict(zip("xyz", map(_json_number, measurement.xyz), strict=True))
    record["labD50"] = dict(zip("lab", map(_json_number, measurement.lab), strict=True))
    return record


def document_text(document: CaptureDocument) -> str:
    content = {
        "meta": document.meta,
        "patches": [
            {
                "patch": _patch_json(capture.patch),
                "measurements": [_measurement_json(item) for item in capture.measurements],
            }
            for capture in document.patches
        ],
    }
    return json.dumps(content, indent=2, ensure_ascii=False) + "\n"


def write_document(file_path: str | Path, document: CaptureDocument) -> None:
    """Replace the file in one step, so a crash cannot leave half of it."""
    path = Path(file_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.partial")
    partial.write_text(document_text(document), encoding="utf-8", newline="\n")
    os.replace(partial, path)


def _read_patch(record: dict) -> ChartPatch:
    red, green, blue = record["srgb"]
    return ChartPatch(
        number=record["patchNumber"],
        row=record["row"],
        column=record["col"],
        id=record["id"],
        name=record["name"],
        srgb=(red, green, blue),
    )


def _read_measurement(record: dict) -> PatchMeasurement:
    values = [float(value) for value in record["spectralValues"]]
    if len(values) == 0:
        raise ValueError("a measurement has no spectral values")
    xyz = record["xyz"]
    lab = record["labD50"]
    return PatchMeasurement(
        repeat=record["repeat"],
        captured_at=record["capturedAt"],
        start_nm=record["wavelengthStartNm"],
        end_nm=record["wavelengthEndNm"],
        step_count=record["stepCount"],
        values=values,
        xyz=(xyz["x"], xyz["y"], xyz["z"]),
        lab=(lab["l"], lab["a"], lab["b"]),
        peak_value=record.get("peakValue"),
        peak_nm=record.get("peakNmApprox"),
    )


def read_document(file_path: str | Path) -> CaptureDocument:
    try:
        content = json.loads(Path(file_path).read_text(encoding="utf-8"))
        return CaptureDocument(
            meta=content.get("meta", {}),
            patches=[
                PatchCapture(
                    patch=_read_patch(entry["patch"]),
                    measurements=[_read_measurement(item) for item in entry["measurements"]],
                )
                for entry in content["patches"]
            ],
        )
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        reason = f"missing {error}" if isinstance(error, KeyError) else str(error)
        raise ValueError(f"{file_path} is not a chart capture: {reason}") from error
