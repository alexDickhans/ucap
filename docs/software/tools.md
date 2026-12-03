# Host tools

Four scripts ship with the repository. The three in `firmware/tools/` need
only the Python standard library (and dfu-util for flashing); they run on
macOS and Linux.

| Tool | Purpose |
| --- | --- |
| [`firmware/tools/flash.sh`](#flashsh) | flash a firmware image over USB DFU |
| [`firmware/tools/ucap_check.py`](#ucap_checkpy) | board check page: ToF heat maps, magnetometer, capacitance, pass/fail |
| [`firmware/tools/cap_plot.py`](#cap_plotpy) | live capacitance graph and CSV logger |
| [`docs/mechanical/tools/make_drawings.py`](#make_drawingspy) | regenerate the mechanical drawings from the PCB |

Only one program may read a board's serial port at a time. Close the others
(including the ROS node and any `cat`) first.

## `flash.sh`

```bash
cd firmware
tools/flash.sh [firmware.bin] [serial-port]
```

| Argument | Default |
| --- | --- |
| `firmware.bin` | `.pio/build/ucap/firmware.bin` |
| `serial-port` | first of `/dev/cu.usbmodem*`, `/dev/ttyACM*` |

What it does:

1. If a DFU device (`0483:df11`) is already present, skip to step 4.
2. Otherwise set the serial port raw and send `B`.
3. Wait up to 10 s for the board to re-enumerate as `0483:df11`.
4. Run `dfu-util -d 0483:df11 -a 0 -s 0x08000000:leave -D <bin>`.
5. Print `done` if dfu-util says `File downloaded successfully`; otherwise
   print its output and exit 1.

Each `dfu-util -l` probe has a 5 s watchdog, because libusb can hang while a
device is mid-enumeration.

Exit with an error:

| Message | Meaning |
| --- | --- |
| `no such file: …` | build first (`pio run -e …`) |
| `no DFU device and no serial port; use the BOOT0 jumper once` | no board found at all |
| `board did not enter DFU (old firmware? use the jumper)` | the firmware ignored `B` |

Expected dfu-util noise: `Invalid DFU suffix signature` (raw `.bin`, harmless)
and `Error during download get_status` after `Submitting leave request` (the
chip has already reset into the new firmware).

With several boards attached, `flash.sh` talks to the first serial port and
the first DFU device. To target one, put that board in DFU and use dfu-util
directly with its serial number from `dfu-util -l`:

```bash
dfu-util -S 207B32773147 -d 0483:df11 -a 0 -s 0x08000000:leave -D .pio/build/ucap/firmware.bin
```

For a blank board, enter DFU with the BOOT0 jumper (see
[getting-started.md](getting-started.md#3-flash)) and wait for it in the
background:

```bash
until dfu-util -l 2>/dev/null | grep -q '0483:df11'; do sleep 1; done; tools/flash.sh
```

## `ucap_check.py`

```bash
python3 firmware/tools/ucap_check.py [--http 8766] [--port DEVICE ...]
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--http` | 8766 | local HTTP port (binds 127.0.0.1 only) |
| `--port` | auto | serial device; repeat for several. Without it, every `/dev/cu.usbmodem*` and `/dev/ttyACM*` is opened, rescanned every second |

Open http://localhost:8766. Each board gets a card keyed by its USB serial
number (from sysfs on Linux, from the device name on macOS), showing:

- firmware REAL or SIMULATED (from `SIM=`), telemetry rate, USB counters,
  `cap_n`, `cap_sd_fF`, `loop_max_us`, the last boot lines;
- per ToF socket (J4/J5/J6): a live heat map of every zone with its distance,
  invalid zones hatched with their status code, frame rate, dropped frames
  (gaps in `seq`);
- capacitance with a 60 s trend;
- magnetometer x/y/z and |B| with a 60 s trend.

Checklists (all must pass for a green card):

| Section | Check | Passes when |
| --- | --- | --- |
| ToF | detected | `tofN` is not `-`, or frames are arriving |
| ToF | streaming | ≥ 10 frames/s and a frame in the last second |
| ToF | valid | ≥ 75 % of zones valid in the latest frame |
| ToF | motion | the median distance has swung ≥ 100 mm since reset |
| Capacitance | streaming | ≥ 3 valid lines in the last 2 s |
| Capacitance | touch | ≥ 5 pF above the baseline (median of the first 10 lines) |
| Magnetometer | detected | a reading in the last 2 s |
| Magnetometer | plausible | 20 µT ≤ \|B\| ≤ 100 µT |
| Magnetometer | change | any axis has swung ≥ 10 µT since reset |

The thresholds are constants at the top of the script (`MOTION_MM`,
`MIN_FPS`, `MIN_VALID_FRAC`, `TOUCH_PF`, `MAG_MIN_UT`, `MAG_MAX_UT`,
`MAG_CHANGE_UT`, `HISTORY_S`).

It parses with the ROS node's `serial_parser.py` (imported from
`ros2/ucap_sensor/`), so the page shows exactly what ROS would receive. It
reconnects after unplugging or reflashing, and hides a card 10 s after its
board disappears.

HTTP endpoints, for scripting:

| Method and path | Returns |
| --- | --- |
| `GET /` | the page |
| `GET /state` | JSON array, one snapshot object per board (checks, stats, trends, latest grids) |
| `GET /events` | Server-Sent Events: `{"t":"snap","b":[…]}` ten times a second, and `{"t":"tof","id":…,"i":…,"seq":…,"w":…,"h":…,"mm":[…],"st":[…]}` for every frame |
| `POST /reset` | clears the motion, touch, change baselines and frame counters on every board; 204 |

```bash
curl -s localhost:8766/state | python3 -m json.tool | less
```

## `cap_plot.py`

```bash
python3 firmware/tools/cap_plot.py [--port DEVICE] [--http 8765] [--csv FILE]
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--port` | first of `/dev/cu.usbmodem*`, `/dev/ttyACM*` | serial device |
| `--http` | 8765 | local HTTP port (binds 127.0.0.1) |
| `--csv` | none | append every sample to this file |

Open http://localhost:8765 for a live chart of capacitance against time,
with:

- the per-sample spread as a band (from `cap_test`'s `sd_fF`),
- a strip of the valid-sample fraction per line (from `cap_test`'s `n=`),
- current value, Δ from a zero point, spread, valid count, v_th,
- 15 s / 1 min / 5 min / all windows, Zero Δ, Pause, Download CSV,
- the last non-sample lines (boot text, replies) in a log box.

It reads both formats: `cap_test` (`C_pF=`) and `ucap` (`C_fF=`, converted
to pF; the spread and valid strip are empty for `ucap`). It reopens the port
after a reset or reflash, and keeps the last 20 000 samples for new browser
tabs.

CSV columns (header written when the file is new):

```
t_s,c_pf,sd_ff,valid,batch,sense_v,vth_v
```

`t_s` is seconds since the script started; empty cells mean the field was
not in the line (or `c_pf` empty for a timeout).

## `make_drawings.py`

```bash
python3 docs/mechanical/tools/make_drawings.py
```

Reads `ucap/ucap.kicad_pcb` and rewrites `docs/mechanical/img/top.svg`,
`bottom.svg`, `side.svg` and `docs/mechanical/dimensions.md`. Standard
library only. Run it after any layout change and never edit those outputs by
hand. Part heights are a table at the top of the script. See
[`docs/mechanical/README.md`](../mechanical/README.md#regenerating).
