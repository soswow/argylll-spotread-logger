# spotread-logger

Polls a spectrometer or colorimeter through ArgyllCMS `spotread` and appends every reading to a CSV file, with a timestamp. With `--serve`, the same readings are also shown on a page on this computer. The [`chart` command](#color-chart) guides you through a Spyder Checkr 24 color chart with the same instrument. The logger has been used with an X-Rite ColorMunki. The parser reads `spotread`'s text, so another instrument that prints the same report can be logged the same way.

![Latest reflectance reading: wavelength-colored spectrum, L*, and the value cards](docs/dashboard.jpg)

`spotread` is interactive: it may wait for a calibration key, then waits for a measurement key. This tool drives those prompts on a pseudo-terminal, asks you to set the instrument, then takes a reading on a timer. With `--no-calibration` it passes `-N`. When `spotread` still has a valid calibration it goes straight to measuring; when it asks anyway, the logger waits for the calibration step.

Each row stores the mode, instrument, spectrum, XYZ, and D50 Lab, plus whatever else that mode printed, such as lux, CCT, CRI, TM-30, or density. `nan` and a missing Planckian temperature become empty cells, and the original `spotread` text is left out. The spectrum is one JSON array from the reported start wavelength to the end. Reflectance samples are percents and reflectance XYZ is 0–100. The light modes store absolute spectral power, with XYZ in cd/m². Units are listed in the [spotread manual](https://www.argyllcms.com/doc/spotread.html).

## Install

Requires Python 3.11 or newer and ArgyllCMS `spotread` on your `PATH`.

ArgyllCMS builds and per-platform install notes, including the macOS USB setup, are at [argyllcms.com](https://www.argyllcms.com/). macOS binaries are on the [macOS download page](https://www.argyllcms.com/downloadmac.html). On macOS, Homebrew works too:

```bash
brew install argyll-cms
```

That formula provides `spotread`. This project was developed against ArgyllCMS 3.5.0 installed that way.

Run it from this directory. Python picks up the `spotread_logger` package on the path, so the project itself does not need to be installed. `pexpect` drives `spotread`. `aiohttp` serves the dashboard and the chart page. `matplotlib` is only needed for `chart-plot`.

```bash
cd spotread-logger
python3 -m venv .venv
source .venv/bin/activate
pip install pexpect aiohttp
pip install matplotlib  # optional, for chart-plot
```

## Use

Put the instrument in the calibration position when asked. On a ColorMunki that is the calibration dial position. Press Enter, set it for the mode you chose, then press Enter again. Readings are appended after that until you press Ctrl-C.

| Mode | Default `spotread` arguments | Where the sensor goes |
| --- | --- | --- |
| `ambient` | `-a -H -s -v` | Ambient diffuser. Illuminance, CCT, CRI, TM-30. |
| `reflectance` | `-H -s -v -d` | Aperture down on the sample, so the instrument lamp lights it. Adds density. |
| `emissive` | `-e -H -s -v -T` | Open aperture aimed at a display or lamp. `-T` adds CCT, CRI, and TM-30. |
| `telephoto` | `-p -H -s -v -T` | Narrow aperture aimed at the source. On a ColorMunki this is the projector position. Same report shape as emissive. |

```bash
python -m spotread_logger --interval 30 --output readings.csv
python -m spotread_logger --mode reflectance --output paper.csv
python -m spotread_logger --mode emissive --output lamp.csv
python -m spotread_logger --mode telephoto --no-calibration --output spot.csv
```

| Option | Default | Meaning |
| --- | --- | --- |
| `-i, --interval <seconds>` | `30` | Wait between readings. `min` (or `0`) reads again as soon as the previous one is logged. |
| `-o, --output <file>` | `readings.csv` | CSV to append. The header is written only when the file is empty. Use a new file after this column set changed: older files keep their old header. |
| `--mode <name>` | `ambient` | `ambient`, `reflectance`, `emissive`, or `telephoto`. Sets the default `spotread` arguments, the setup prompt, and the `measurement_mode` column. |
| `--spotread <command>` | `spotread` | Executable name or path. |
| `--timeout <seconds>` | `120` | How long to wait for connect, calibration, or a single reading. |
| `--no-prompt` | off | Send the calibration key and start measuring without waiting for Enter. |
| `--no-calibration` | off | Pass `-N`. `spotread` skips calibration when a previous one is still valid. |
| `--serve` | off | Also open a page of the latest reading on this computer. The CSV is still written. |
| `--port <port>` | `8080` | Port for `--serve`. |
| `[spotread-args...]` | from `--mode` | Replaces the mode's arguments. `--no-calibration` still appends `-N` when it is missing. |

```bash
python -m spotread_logger --interval 10 --output ~/light.csv -- -a -H -s -v
```

Ctrl-C sends `q` to `spotread` so the instrument is released. When `--serve` is on, that also closes the page and frees the port, so the logger can be started again straight away.

## Dashboard

`--serve` opens a page for the latest reading and still appends every reading to the CSV. The program prints the address when the page is ready. Nothing is accepted from the network: the page is only on this computer. If the port is already in use, the program stops before it measures.

```bash
python -m spotread_logger --serve
python -m spotread_logger --interval min --serve --port 8765 --output live.csv
```

Open the printed address, for example http://127.0.0.1:8080/. The spectrum fills the page. It is a smooth curve through the samples, and the area under it is colored by wavelength, violet through red. That color is a screen approximation of the wavelength, not another measurement. Under the chart are the values the reading actually contains: XYZ, Lab, the instrument, and the illuminant, CRI, TM-30, and density figures. A swatch shows an approximate color from XYZ. Reflectance keeps its lightness. A light reading is brightened so the hue stays visible.

The time of the latest reading is a clock time and an age, and the age keeps moving while the page is open. New readings arrive over a WebSocket. The page keeps only the latest one. If spotread aborts a sample, or comes back with no spectrum or color values, the page leaves the previous reading up and keeps counting toward the next one. Refreshing, or opening the address again, shows that same reading. If the connection drops, the page tries again.

## Color chart

`chart` measures a **Spyder Checkr 24 (post-2018)** in reflectance: 24 patches, three readings each, saved as JSON. It opens a page on this computer with the chart as a grid, and you take the readings with the instrument's own button. It is written for the ColorMunki: the page names its dial positions. Other charts have different patches and would need their own table in `spotread_logger/chart_patches.py`.

![Chart page with the third patch active](docs/chart.jpg)

```bash
python -m spotread_logger chart
python -m spotread_logger chart --output charts/spyder.json --port 8765
```

1. Open the printed address. Turn the dial to the calibration position and press **Calibrate**.
2. Turn the dial to the surface position, place the instrument on patch 1 (Teal) and press **Start capture**. The grid is the card turned a quarter, so Teal to Brown is the top row.
3. Press the instrument's button three times on each patch. The outlined patch is the current one, and the dots count its readings.
4. After patch 24, press **Another run** to measure again without calibrating. Ctrl-C in the terminal ends the program and releases the instrument.

**Reset** clears the current run and begins it again at patch 1, without calibrating. **Abort** stops `spotread` and starts it again, with a new calibration. If `spotread` closes by itself, for example because the cable came out, **Reconnect** starts it again.

Two short notes mean a reading was saved, and a rising chime means the patch is done. A low tone means a reading was not counted, for example because the sensor was in the wrong position, and the page says why. Browsers keep a page silent until it is clicked, so click it once after a reload. If `spotread` wants a new calibration in the middle of a chart, the run carries on afterwards.

| Option | Default | Meaning |
| --- | --- | --- |
| `-o, --output <file>` | `colorchecker-capture-<timestamp>.json` | File for the first run. It must not exist yet. Later runs add `-2`, `-3`, and so on. |
| `--port <port>` | `8080` | Port for the page. |
| `--no-prompt` | off | Calibrate as soon as `spotread` asks, without waiting for **Calibrate**. |
| `--no-calibration` | off | Pass `-N`, as above. |
| `--spotread`, `--timeout` | as above | The timeout covers connecting and calibrating. A reading can take as long as you like. |

Every run has its own file, written after each reading, so a run you abort keeps what it had. `meta` holds the `spotread` command and the start and end times. Each entry in `patches` has the patch (number, name, cell on the card, approximate sRGB) and its `measurements`: `spectralValues` in percent from `wavelengthStartNm` to `wavelengthEndNm`, `xyz`, `labD50`, and the peak. This is the format of the earlier `colormunki-scripts`, and its files work with the commands below.

### Export and plot

```bash
python -m spotread_logger chart-csv capture.json
python -m spotread_logger chart-plot capture.json --patch teal
python -m spotread_logger chart-plot capture.json --patch all
```

`chart-csv` writes one row per patch: `patch_number`, `patch_id`, `patch_name`, `chart_row`, `chart_col`, then the mean of its readings with one column per wavelength. Patches without readings are skipped. The default file is the JSON name with `.csv`.

`chart-plot` writes a PNG. For one patch, given by number, id, or name, it has a line per reading. For `all` it has a line per patch, the mean of its readings, in the patch color. The default file is `<patch>-spectrum.png` or `all-patches-spectrum.png`, beside the JSON. Both commands take `--output`.

## License

Copyright 2026 Aleksandr Motsjonov. Licensed under [GPL-3.0](LICENSE).

## Develop

```bash
pip install pexpect aiohttp matplotlib pytest ruff
pytest
ruff check spotread_logger tests
```

No instrument is needed. `tests/fake_spotread.py` stands in for `spotread` and prints the readings of a real chart from `tests/data`.
