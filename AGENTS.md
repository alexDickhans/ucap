# AGENTS.md

Notes for coding agents working in this repo. The board itself is documented
in `README.md`, the firmware in `firmware/README.md`, and the ROS 2 host in
`ros2/ucap_sensor/README.md`.

## Layout

- `ucap/` — KiCad 10 project and fabrication outputs.
- `firmware/` — PlatformIO + STM32duino firmware for the STM32G474CEU6.
  - `env:ucap` — full sensor firmware (COMP1 capacitance, LIS3MDL, VL53L5CX).
  - `env:cap_test` — comparator-only bring-up; needs no I2C sensors.
  - `env:ucap_sim` — FAKE magnetometer/ToF (real capacitance) for testing
    the ROS path without sensors. See "Simulated data" below.
  - `tools/flash.sh` — USB DFU flasher. `tools/ucap_check.py` — board check
    page (ToF depth images, mag, capacitance). `tools/cap_plot.py` — live graph.
- `ros2/ucap_sensor/` — ament_python node reading the USB CDC telemetry.
- `docs/software/` — software reference (architecture, firmware modules,
  wire protocol, ROS node, tools, troubleshooting). Update it with code
  changes that affect what it describes.
- `docs/electrical/` — electrical and microcontroller reference: power,
  interfaces, STM32G474 setup, and the capacitance measurement and its
  resolution. `netlist.md` is generated from `ucap/ucap.kicad_sch` by
  `docs/electrical/tools/make_netlist.py`; rerun it after schematic changes
  and don't edit it by hand.
- `docs/mechanical/` — mechanical drawings and enclosure notes. The SVGs and
  `dimensions.md` are generated from `ucap/ucap.kicad_pcb` by
  `docs/mechanical/tools/make_drawings.py`. Rerun it after layout changes,
  and don't edit those files by hand.

## Building firmware

```bash
cd firmware
pio run -e cap_test     # or -e ucap, or plain `pio run` for both
```

- Board ID is `weact_g474ceu6` with `board_build.variant_h = variant_generic.h`
  and `-DARDUINO_GENERIC_G474CEUX`. Do not switch to the WeAct variant
  files: their clock setup needs an HSE crystal, uCap has none, and the
  firmware hangs at boot. The generic setup runs at 150 MHz from HSI16 and
  clocks USB from HSI48 + CRS.
- `genericSTM32G474RE` does not exist in PlatformIO; don't reintroduce it.
- The core already enables the ADC and DMA HAL modules; defining them again
  in `build_flags` only produces redefinition warnings.

## Flashing (USB DFU, no programmer)

The STM32G474 ROM bootloader does USB DFU over the board's USB-C port (J1).
dfu-util must be installed (`brew install dfu-util`).

### Normal case: board is running uCap firmware

```bash
cd firmware
tools/flash.sh .pio/build/cap_test/firmware.bin    # or .pio/build/ucap/firmware.bin
```

`flash.sh` sends the byte `B` on the board's USB serial port. The firmware
(`src/bootloader.cpp`) drops USB, lights the STAT LED solid, and jumps into the
ROM bootloader; the board re-enumerates as `0483:df11` and dfu-util flashes
it, then starts the new image. The round trip is about 7–8 s and needs no
human action. Every firmware image must keep calling
`bootloader_poll_serial()` from `loop()`, or later flashes need the jumper.

### First flash / blank board / old firmware: BOOT0 jumper (human step)

Neither a blank chip nor firmware without the `B` command will enter DFU on
its own, and the board has no BOOT0 button. Ask the user to:

1. Unplug USB.
2. Hold the PB8 end of R10 (the end not on ground; R10 is the BOOT0
   pull-down, on the bottom) to the 3v3 pad TP4.
3. Plug USB in while holding, keep holding about a second, then release.

If the STAT LED flashes on at power-up, the board booted its old firmware
instead and the step must be repeated. In DFU the LED stays dark.

While waiting for the user, poll in a background job rather than asking them
to report back:

```bash
until dfu-util -l 2>/dev/null | grep -q '0483:df11'; do sleep 1; done
tools/flash.sh .pio/build/cap_test/firmware.bin
```

Several boards can be flashed in a row this way; `dfu-util -l` prints each
board's serial (`serial="207B32773147"`), and `dfu-util -S <serial>` targets
one.

### Reading dfu-util output

- `File downloaded successfully` means the flash worked.
- `Error during download get_status` right after `Submitting leave request`
  is expected: the chip resets into the new firmware and stops answering.
- `Invalid DFU suffix signature` is a harmless warning for raw `.bin` files.
- No `0483:df11` device and no `/dev/cu.usbmodem*` port: the board is not
  enumerating at all. Check the cable carries data, plug in directly rather
  than through a dock, and confirm about 3.3 V on TP4.

### SWD alternative

J2 is a 3-pin JST SH with the Raspberry Pi debug pinout: 1 SWCLK, 2 GND,
3 SWDIO. It has no NRST and no 3.3 V. A Raspberry Pi Pico running the
`debugprobe` firmware works as a CMSIS-DAP probe (GP2 → SWCLK, GP3 → SWDIO,
GND → GND; power the board from its own USB). Use OpenOCD with
`target/stm32g4x.cfg` and `reset_config none`.

## Checking the board after flashing

- The app enumerates as `/dev/cu.usbmodem<serial>1` (macOS) or `/dev/ttyACM*`
  (Linux). It reports itself as "WEACT_G474CEU6 CDC" because of the board
  definition; that name is cosmetic.
- `cap_test` prints a header (`SystemCoreClock_Hz=150000000`,
  `TIM2_Hz=150000000`) and then a line every ~250 ms:
  `n=<valid>/32 ticks=… C_pF=… sd_fF=… sense_V=… vth_V=… comp=… ovr=… nocap=… to=… hyst=… filt=…`.
  `ovr`/`nocap`/`to` count rejected samples by reason (comparator chatter,
  no timer capture, timeout). Expect `n=32/32` and zeros with the defaults
  (20 mV hysteresis, `filt=3`).
- `cap_test` accepts newline-terminated commands on the serial port:
  `h0`–`h7` sets COMP1 hysteresis (×10 mV), `f0`–`f15` sets the TIM2 IC1
  glitch filter. Use these to tune on hardware without reflashing.
- Every telemetry line ends with `usb_drop=<n> usb_rst=<n>`: lines the
  firmware dropped because USB TX had no room, and USB-stack restarts by the
  stall watchdog since boot. Both should stay 0; a rising `usb_rst` means a
  host is holding the port open without reading.
- `C_fF` is the mean of every capacitance sample since the previous line
  (`cap_n=valid/taken`, `cap_sd_fF` = per-sample spread).
- Telemetry also carries `loop_max_us=`, the slowest main-loop pass since the
  previous line. It's ~4 ms with one ToF attached. Something blocking (for
  example an I2C timeout, ~100 ms each) shows up here first.
- Read the port with one program at a time. `cat` plus `cap_plot.py` (or the
  ROS node) each get part of the stream and lines come out garbled.
- `python3 tools/ucap_check.py` serves a board-check page at
  http://localhost:8766: ToF heat maps, magnetometer, capacitance, with
  pass/fail checklists, for every board on USB.
- ToF frames arrive as separate `TOF<n> seq=… res=4x4 mm=… st=…` lines
  (one per new frame, 60 Hz per sensor), between telemetry lines. Parsing
  lives in `ros2/ucap_sensor/ucap_sensor/serial_parser.py`, which the node and
  `ucap_check.py` share. Change the format there and in `firmware/src/main.cpp`
  together.
- `python3 tools/cap_plot.py` serves a live graph at http://localhost:8765
  and reconnects by itself after a reflash.

## Simulated data (keep it from being mistaken for real)

- `env:ucap_sim` is the only build that fakes sensors. Every line it
  emits starts with `SIM=<sources>`, and its boot banner says
  `SIMULATED-SENSOR FIRMWARE`.
- The ROS node drops simulated sources unless `allow_simulated:=true`. Even
  then it publishes them only under `simulated/` topics with `_SIMULATED`
  frame ids. Real topics never carry fake values. `simulated_sources`
  (latched) reports what is being faked.
- Do not add a way to emit fake values without the `SIM=` token, or to route
  simulated sources to the real topics. `test/test_sim_policy.py` guards this.
- Before recording or reporting sensor data, check that the board runs `ucap`,
  not `ucap_sim`: no `SIM=` in `raw`, and `simulated_sources` is empty.

## STAT LED meanings

Off in normal running. Solid during `setup()`; one short blink per I2C sensor
found at boot; two quick blinks when a host opens the USB port (DTR); one long
blink when it closes; solid while in DFU after `B`; three slow blinks at
boot means the `ucap_sim` (fake sensor) firmware is running.
