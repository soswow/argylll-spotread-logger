"""The chart, chart-csv, and chart-plot commands."""

import argparse
import math
import shutil
import sys
from pathlib import Path

from spotread_logger.chart_document import read_document
from spotread_logger.cli_arguments import DEFAULT_SERVE_PORT, parse_port
from spotread_logger.measurement_mode import with_optional_skip_calibration

CHART_SPOTREAD_ARGUMENTS = ("-H", "-s", "-v")


def _warn(message: str) -> None:
    print(message, file=sys.stderr)


def _build_parser(command: str, description: str) -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog=f"python -m spotread_logger {command}",
        description=description,
    )


def _measure(argv: list[str]) -> None:
    parser = _build_parser(
        "chart",
        "Measure a Spyder Checkr 24 (post-2018) on a page on this computer: "
        "24 patches, three readings each, saved as JSON.",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="new JSON file (default: colorchecker-capture-<timestamp>.json)",
    )
    parser.add_argument(
        "--port",
        type=parse_port,
        default=DEFAULT_SERVE_PORT,
        help=f"port for the page (default: {DEFAULT_SERVE_PORT})",
    )
    parser.add_argument("--spotread", default="spotread", help="spotread executable")
    parser.add_argument(
        "--timeout",
        type=float,
        default=120,
        help="seconds to wait for connect or calibration",
    )
    parser.add_argument(
        "--no-prompt",
        action="store_true",
        help="calibrate as soon as spotread asks, without waiting for the page's button",
    )
    parser.add_argument(
        "--no-calibration",
        action="store_true",
        help="pass -N so spotread can skip calibration when it still has one",
    )
    args = parser.parse_args(argv)
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        raise ValueError("--timeout must be a number of seconds > 0")

    try:
        from spotread_logger.chart_page import ChartPageState, chart_page_server
    except ImportError as error:
        raise RuntimeError(
            "the chart page needs aiohttp; install it with: pip install aiohttp"
        ) from error
    from spotread_logger.chart_capture import CapturePaths, ChartCapture
    from spotread_logger.chart_session import ChartSessionOptions, run_chart_session

    arguments = with_optional_skip_calibration(
        list(CHART_SPOTREAD_ARGUMENTS), args.no_calibration
    )
    page = ChartPageState()
    last_printed: list[object] = []

    def on_change(state: dict[str, object]) -> None:
        page.publish_state(state)
        shown = [state["headline"], state["error"] or state["detail"], state["output"]]
        if shown != last_printed:
            print(f"{shown[0]}: {shown[1]}", flush=True)
            if shown[2] is not None and shown[2:] != last_printed[2:]:
                print(f"writing {shown[2]}", flush=True)
            last_printed[:] = shown

    capture = ChartCapture(
        CapturePaths(args.output),
        shutil.which(args.spotread) or args.spotread,
        arguments,
        on_change,
        page.publish_sound,
    )
    options = ChartSessionOptions(
        command=args.spotread,
        arguments=arguments,
        calibrate_at_once=args.no_prompt,
        timeout_seconds=args.timeout,
        on_status=lambda message: print(message, flush=True),
    )
    server = chart_page_server(args.port, page, options.commands.put)
    try:
        server.start()
        print(f"running {args.spotread} {' '.join(arguments)}")
        print(f"open http://127.0.0.1:{server.bound_port}", flush=True)
        run_chart_session(options, capture)
    finally:
        server.close()


def _export(argv: list[str]) -> None:
    from spotread_logger.chart_export import spectra_csv

    parser = _build_parser(
        "chart-csv",
        "Export a chart capture: one row per patch, the mean of its readings, "
        "and one column per wavelength.",
    )
    parser.add_argument("capture", help="JSON file from the chart command")
    parser.add_argument("-o", "--output", help="CSV file (default: the JSON name with .csv)")
    args = parser.parse_args(argv)
    capture_path = Path(args.capture)
    output_path = Path(args.output or capture_path.with_suffix(".csv"))
    text = spectra_csv(read_document(capture_path), _warn)
    output_path.write_text(text, encoding="utf-8", newline="")
    print(f"wrote {output_path}")


def _plot(argv: list[str]) -> None:
    parser = _build_parser("chart-plot", "Plot the spectra of a chart capture as a PNG.")
    parser.add_argument("capture", help="JSON file from the chart command")
    parser.add_argument(
        "-p",
        "--patch",
        required=True,
        help='all (mean of each patch), or one patch: 1 to 24, teal, or "Olive green"',
    )
    parser.add_argument(
        "-o",
        "--output",
        help="PNG file (default: <patch>-spectrum.png or all-patches-spectrum.png, "
        "beside the JSON)",
    )
    args = parser.parse_args(argv)
    try:
        from spotread_logger.chart_plot import find_patch, plot_all_patches, plot_patch
    except ImportError as error:
        raise RuntimeError(
            "plots need matplotlib; install it with: pip install matplotlib"
        ) from error
    capture_path = Path(args.capture)
    document = read_document(capture_path)
    if args.patch.strip().lower() == "all":
        output_path = Path(args.output or capture_path.with_name("all-patches-spectrum.png"))
        plot_all_patches(document, output_path, _warn)
    else:
        patch_capture = find_patch(document, args.patch)
        default_name = f"{patch_capture.patch.id}-spectrum.png"
        output_path = Path(args.output or capture_path.with_name(default_name))
        plot_patch(patch_capture, output_path)
    print(f"wrote {output_path}")


CHART_COMMANDS = {"chart": _measure, "chart-csv": _export, "chart-plot": _plot}


def run_chart_command(argv: list[str]) -> None:
    CHART_COMMANDS[argv[0]](argv[1:])
