import json
import re
from dataclasses import replace
from pathlib import Path

import pytest

from spotread_logger.chart_document import (
    document_text,
    mean_values,
    read_document,
    write_document,
)
from spotread_logger.chart_export import spectra_csv
from spotread_logger.chart_patches import CHART_PATCHES
from spotread_logger.cli import main

DATA = Path(__file__).resolve().parent / "data"
# Written by colormunki-scripts on 2026-05-18.
OLD_JSON = DATA / "colorchecker-capture-1779106935822.json"
OLD_CSV = DATA / "colorchecker-capture-1779106935822.csv"


def test_an_old_capture_is_read_and_written_back_unchanged(tmp_path: Path) -> None:
    document = read_document(OLD_JSON)
    assert [capture.patch for capture in document.patches] == list(CHART_PATCHES)
    assert document_text(document) == OLD_JSON.read_text(encoding="utf-8")
    write_document(tmp_path / "new" / "copy.json", document)
    assert (tmp_path / "new" / "copy.json").read_bytes() == OLD_JSON.read_bytes()
    assert [path.name for path in (tmp_path / "new").iterdir()] == ["copy.json"]


def test_the_csv_export_matches_the_old_tool(tmp_path: Path) -> None:
    output = tmp_path / "spectra.csv"
    assert main(["chart-csv", str(OLD_JSON), "--output", str(output)]) == 0
    assert output.read_bytes() == OLD_CSV.read_bytes()


def test_the_csv_is_written_beside_the_capture_by_default(tmp_path: Path) -> None:
    capture = tmp_path / "chart.json"
    capture.write_bytes(OLD_JSON.read_bytes())
    assert main(["chart-csv", str(capture)]) == 0
    assert (tmp_path / "chart.csv").read_bytes() == OLD_CSV.read_bytes()


def test_the_export_skips_empty_patches_and_refuses_mixed_ones() -> None:
    document = read_document(OLD_JSON)
    document.patches[0].measurements.clear()
    warnings: list[str] = []
    lines = spectra_csv(document, warnings.append).splitlines()
    assert len(lines) == 24
    assert lines[1].startswith("2,lavender,")
    assert warnings == ["skipping #1 Teal: no measurements"]

    mixed = document.patches[3].measurements
    mixed[1] = replace(mixed[1], values=mixed[1].values[:-1])
    with pytest.raises(ValueError, match="#4 .*repeat 2"):
        spectra_csv(document, warnings.append)
    with pytest.raises(ValueError, match="repeat 2 has 105 samples, not 106"):
        mean_values(document.patches[3])

    for capture in document.patches:
        capture.measurements.clear()
    with pytest.raises(ValueError, match="no patch has measurements"):
        spectra_csv(document, warnings.append)


@pytest.mark.parametrize("content", ["not json", "[]", "{}", '{"patches": [{"patch": {}}]}'])
def test_another_file_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], content: str
) -> None:
    path = tmp_path / "other.json"
    path.write_text(content)
    assert main(["chart-csv", str(path)]) == 1
    assert "other.json is not a chart capture" in capsys.readouterr().err


def _png_size(path: Path) -> tuple[int, int]:
    header = path.read_bytes()[:24]
    assert header.startswith(b"\x89PNG")
    return int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")


def test_plots_are_written_beside_the_capture(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pytest.importorskip("matplotlib")
    capture = tmp_path / "chart.json"
    capture.write_bytes(OLD_JSON.read_bytes())
    for selector in ("teal", "3", "very LIGHT gray", "all"):
        assert main(["chart-plot", str(capture), "--patch", selector]) == 0
    assert _png_size(tmp_path / "teal-spectrum.png") == (1000, 620)
    assert (tmp_path / "olive-green-spectrum.png").exists()
    assert (tmp_path / "very-light-gray-spectrum.png").exists()
    assert _png_size(tmp_path / "all-patches-spectrum.png") == (1100, 720)
    capsys.readouterr()
    assert main(["chart-plot", str(capture), "--patch", "25"]) == 1
    assert 'no patch matches "25"' in capsys.readouterr().err


def test_a_plot_of_an_unmeasured_patch_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pytest.importorskip("matplotlib")
    content = json.loads(OLD_JSON.read_text())
    content["patches"][0]["measurements"] = []
    capture = tmp_path / "chart.json"
    capture.write_text(json.dumps(content))
    assert main(["chart-plot", str(capture), "--patch", "teal"]) == 1
    assert re.search("Teal has no measurements", capsys.readouterr().err)
    assert main(["chart-plot", str(capture), "--patch", "all"]) == 0
