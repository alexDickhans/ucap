# Development guide

Tests, conventions, and step-by-step recipes for the changes people make
most often.

## Tests

```bash
cd ros2/ucap_sensor
python3 -m pytest -q
```

The suite needs only `pytest`; `pytest.ini` puts the package on the path.

| File | Covers |
| --- | --- |
| `test/test_serial_parser.py` | telemetry lines: full, timeout, missing magnetometer, ToF tokens, boot lines ignored |
| `test/test_tof_grid.py` | ToF frame lines: 4×4 and 8×8, invalid zones → 0 in depth, truncated and inconsistent lines rejected, `SIM=` on grids |
| `test/test_sim_policy.py` | `SIM=` parsing and routing: fake sources can never reach a real topic |

There are no automated firmware tests. Check firmware changes on hardware:

1. `pio run` builds all three environments without new warnings.
2. Flash, then run `ucap_check.py` and confirm every check passes, `usb_drop`
   and `usb_rst` stay 0, and `loop_max_us` has not grown.
3. For capacitance changes, use `cap_test` and confirm `n=32/32` with
   `ovr=0 nocap=0 to=0`.
4. Kill a reader in the middle of the stream (for example `kill -9` the ROS
   node) and reopen the port: output must resume.

## Conventions

### Firmware

- C++17 on the Arduino STM32 core. Registers are used directly where timing
  matters (`cap_sense`, `bootloader`, `dma_copy`); the core and HAL elsewhere.
- One module per peripheral or sensor: `include/<name>.h` with the API and a
  comment block explaining the hardware, `src/<name>.cpp` with the code.
- File-local state lives in an anonymous namespace with a `g_` prefix;
  constants use a `k` prefix.
- Pins only come from `board_pins.h`, and every pin there is on the PCB.
- Nothing on the main-loop path may block for long. All output goes through
  `UsbLine`. Strings use `F("…")`.
- Comments say why, especially when a choice came from a hardware
  measurement.

### Python

- Standard library only in `firmware/tools/`. The ROS package depends on
  `rclpy`, message packages and pyserial; its parser and policy stay free of
  ROS imports.
- `from __future__ import annotations`, type hints, dataclasses.

### Documentation

- `README.md` (board), `firmware/README.md`, `ros2/ucap_sensor/README.md`
  and this folder describe the same system. Update all that a change
  touches.
- `AGENTS.md` has the short operational notes for coding agents.
- Never hand-edit the generated files in `docs/mechanical/`.

## Recipes

### Add a telemetry field

1. In `firmware/src/main.cpp`, print ` key=value` in the telemetry block,
   **after** the existing fields (before the `println()`). Keep the line
   under 640 bytes.
2. If hosts should use it, add a regex and a `TelemetrySample` field in
   `serial_parser.py`, and a test in `test/test_serial_parser.py`.
3. If ROS should publish it, add the publish in `node.py`
   `_handle_line()`, routed through `route[...]` with `_send()` so the
   simulated-data policy applies.
4. Document it in [protocol.md](protocol.md#telemetry-line) and
   [ros2.md](ros2.md#topics), and in `ros2/ucap_sensor/README.md`.

Hosts that do not know the field ignore it, so old hosts keep working.

### Change the ToF resolution or rate

1. In `include/tof_vl53l5cx.h` set `TOF_RESOLUTION` (16 or 64) and
   `TOF_RANGING_HZ` (≤ 60 at 4×4, ≤ 15 at 8×8).
2. Rebuild and flash. The frame lines say `res=8x8` and the ROS images
   become 8×8 automatically; the parser already accepts both.
3. Check `loop_max_us` and `usb_drop`: an 8×8 frame is larger to read over
   I2C and about 450 bytes on the wire.

To read more VL53L5CX outputs (ambient, sigma, reflectance…), remove the
matching `-D VL53L5CX_DISABLE_*` flag in `platformio.ini`, copy the data in
`TofBank::poll()`, and extend the line format. Each output adds I2C time per
frame.

### Move a sensor to another socket

Edit `BUS_MAG` and `BUS_TOF0..2` in `include/board_pins.h`. Each bus index
can hold one sensor role. The ToF index on the wire (`TOF<n>`, `tof<n>`)
follows the `BUS_TOF<n>` constant, not the socket.

### Add a new I2C sensor

1. Write a driver module (`include/foo.h`, `src/foo.cpp`) taking a
   `TwoWire &` from `ucap_bus(n)`. Model it on `lis3mdl`: a `begin()` that
   checks an ID register, and a `read()` that returns a struct with `valid`.
2. In `setup()`, probe it once, print an `ok`/`missing` line, and queue
   `LedEvent::SensorFound` if found.
3. In `loop()`, never read it if it was missing at boot, and back off after
   repeated failures as `read_mag()` does. A failed I2C transaction costs
   ~100 ms.
4. Add its values to the telemetry line ([recipe above](#add-a-telemetry-field)).
5. If `ucap_sim` should fake it, add a generator in `sim_sensors.cpp`, add
   its source name to `SIM_SOURCES` and to `SOURCES` in `sim_policy.py`, and
   route its topics through `routes()`. Extend `test_sim_policy.py`.

### Add a host command

Commands arrive through `bootloader_poll_serial()`, which today only acts on
`B`. To add commands to `env:ucap`, do as `cap_test_main.cpp` does: read
bytes yourself, call `bootloader_check_byte(c)` on each, and run a
line-based parser. Use lowercase command letters; uppercase `B` always
enters DFU. Reply through `UsbLine`.

### Add a firmware environment

Add an `[env:name]` that extends `ucap_common` (or `env:ucap`) and set
`build_src_filter` so exactly one source defines `setup()`/`loop()`. The new
main must call `bootloader_poll_serial()` and `usb_tx_service()` every pass.

## Debugging

- **Serial first.** `loop_max_us`, `usb_drop`, `usb_rst` and `cap_n` locate
  most problems without a debugger.
- **SWD.** J2 carries SWCLK (pin 1), GND (pin 2), SWDIO (pin 3), with the
  Raspberry Pi debug pinout; no reset and no 3.3 V. A Raspberry Pi Pico with
  the `debugprobe` firmware works as a CMSIS-DAP probe (GP2 → SWCLK, GP3 →
  SWDIO, GND → GND; power the board from USB). OpenOCD:

  ```bash
  openocd -f interface/cmsis-dap.cfg -f target/stm32g4x.cfg -c "reset_config none"
  ```

  For `pio debug`, set `debug_tool = cmsis-dap` (the file defaults to
  `stlink`). Without NRST, attach to the running core rather than resetting
  under reset.
- **Timing.** `micros()` around a block and a temporary telemetry field is
  the quickest profiler.
