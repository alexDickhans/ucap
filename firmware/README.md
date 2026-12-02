# uCap v1 firmware

PlatformIO + Arduino (STM32 core) firmware for the STM32G474CEUx on uCap v1.

Pin map and nets come from `ucap/ucap.kicad_sch`, the BOM, and the board README — not invented.

## Build

```bash
cd firmware
pio run                 # env:ucap (full sensor firmware) and env:cap_test
pio run -e cap_test     # comparator-only bring-up, no I2C sensors needed
pio run -e ucap_sim     # FAKE mag + ToF, real capacitance (testing only)
```

`env:ucap_sim` exists to exercise the USB/ROS path before the sensors
arrive. It never touches the real I2C devices. It prints a
`!!! SIMULATED-SENSOR FIRMWARE !!!` banner at boot and blinks STAT three
times slowly. Every telemetry line starts with `SIM=mag,tof`. The ROS node
drops those values unless `allow_simulated:=true`, and even then publishes
them only under `simulated/` topics (see `ros2/ucap_sensor/README.md`). The
`ucap` image contains none of this code (`UCAP_SIMULATE_SENSORS` is
unset). Reflash `ucap` before using real sensors.

PlatformIO has no generic G474CE board, so `platformio.ini` uses the
`weact_g474ceu6` definition (same chip and variant folder) with the variant's
*generic* files. The WeAct clock setup needs an HSE crystal, which uCap does
not have; the generic one runs from HSI16 (PLL → 150 MHz) and clocks USB from
HSI48 + CRS.

## Flash over USB (DFU)

The STM32G474 ROM bootloader does USB DFU through J1, so no programmer is
needed.

```bash
tools/flash.sh .pio/build/ucap/firmware.bin       # or .pio/build/cap_test/firmware.bin
```

- **Board running uCap firmware:** `flash.sh` sends `B` on the USB serial
  port, the firmware jumps into the ROM bootloader (STAT LED goes solid), and
  dfu-util flashes it. About 7–8 s round trip, no jumper.
- **Blank board, or firmware without the `B` command:** hold BOOT0 high once.
  There is no button: with USB unplugged, short the PB8 end of R10 (the end
  not on ground) to the 3v3 pad TP4, plug in USB, then release. The board
  shows up as `0483:df11`; run `flash.sh`.

dfu-util prints `Error during download get_status` after the leave request.
That is the chip resetting into the new firmware; success is the
`File downloaded successfully` line.

SWD is also available on J2 (SWCLK, GND, SWDIO; the Raspberry Pi 3-pin debug
pinout, no NRST). A Pico running Raspberry Pi's `debugprobe` firmware works
as a CMSIS-DAP probe (`debug_tool = cmsis-dap`).

## Telemetry and tools

USB CDC enumerates as a serial port (115200, though CDC ignores the rate).

```bash
python3 tools/ucap_check.py         # board check: ToF depth images, mag, capacitance at http://localhost:8766
python3 tools/cap_plot.py           # live capacitance graph at http://localhost:8765
python3 tools/cap_plot.py --csv log.csv
```

Output never blocks the firmware. The core's USB transmit ring is only
128 bytes, and `Serial.write()`/`flush()` can wait forever if a host
abandons a transfer. Telemetry goes through `UsbLine` (`src/usb_line.cpp`),
which feeds one pending line into the ring in pieces as space frees up and
drops a line if the previous one is still draining. If a host keeps the
port open but takes nothing for 2 s, the firmware restarts its USB stack
once. Each line ends with `usb_drop=` and `usb_rst=` counters for this.

`ucap_check.py` finds every uCap on USB and shows, per board, a live heat map
of each ToF sensor's full depth grid (4×4 at 60 Hz) (mm per zone, invalid zones hatched
with their status), the magnetometer (x/y/z, |B|, 60 s trend) and the
capacitance (60 s trend, touch check), with a pass/fail checklist for each.
It parses lines with the ROS node's own `serial_parser.py`, so it shows
exactly what ROS receives.

`cap_plot.py` uses only the Python standard library. It plots C over time with
the per-batch spread and the valid-sample rate, reconnects after resets and
reflashes, and reads both the `cap_test` and `ucap` line formats. Only one
program should read the port at a time; two readers split the lines between
them.

## STAT LED

D1 (PA5) is off during normal running and lights only at key moments:

| When | LED |
| --- | --- |
| Power-up / init | solid while `setup()` runs |
| I2C sensor found at boot (`ucap`) | one short blink per sensor |
| Host opens the USB port (ROS node, `cap_plot.py`, a terminal) | two quick blinks |
| Host closes the port | one long blink |
| Entering DFU via `B` | solid, stays on in the bootloader |
| `ucap_sim` firmware booted | three slow blinks |

Host connection is the CDC DTR line, which pyserial and terminals raise on open.

## Capacitance (COMP1 + TIM2)

Schematic sheet **RC Delay Sensing**:

| Net | Pin | Role |
| --- | --- | --- |
| `current_insert` | PA0 | GPIO charge/discharge through R5 (1 MΩ) into H1 |
| `sense` | PA1 | `COMP1_INP` (also `ADC1_IN2`) |
| `v_th` | PA4 | `COMP1_INM` from R7/R8 = Vdd/2 (also `ADC2_IN17`) |

Measurement: discharge → arm TIM2 CH1 capture (COMP1_OUT via TISEL) → reset TIM2 → drive PA0 high → hardware latches TIM2 on threshold; the COMP1 EXTI interrupt stops charging. TIM2 runs unprescaled at the timer clock (150 MHz with the generic clock setup, ~6.7 ns/tick; the rate is read from the clock tree at init); its 32-bit range covers the full timeout, so resolution is never reduced.  
With Vth = 0.5·Vdd: `C = t / (R · ln(2))`, R = 1 MΩ.

The node crosses v_th slowly (~14.5 mV/µs at ~113 pF), and the comparator
produces sub-13 ns glitches there. A second edge before the interrupt runs
overwrites the capture (overcapture), and the sample is rejected. A sweep
on hardware:

| COMP1 hysteresis | TIM2 IC1 filter | Valid samples |
| --- | --- | --- |
| 0 mV | off | 24% |
| 10 mV | off | 85% |
| 20–70 mV | off | 98–99.6% |
| 10–30 mV | 1–5 | 100% |

Defaults are 20 mV hysteresis and filter 3 (8 samples at the timer clock,
53 ns, a fixed 8-tick delay that is subtracted). That gave 2560/2560 valid
samples. Neither setting changes the noise: about 0.85 pF sd per sample, or
about 30 fF for a 32-sample batch mean. In `cap_test`, `h<0-7>` and
`f<0-15>` (newline-terminated) change them live, and each line reports
rejects as `ovr`, `nocap` and `to`.

## I2C buses (Qwiic J3–J6)

| Firmware bus | Silk | Conn | SDA | SCL | STM32 I2C | Default device |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | I2C 0 | J3 | PB9 | PA15 | I2C1 | Adafruit #4022 LIS3MDL |
| 1 | I2C 1 | J4 | PF0 | PC4 | I2C2 | VL53L5CX #0 |
| 2 | I2C 2 | J5 | PC11 | PA8 | I2C3 | VL53L5CX #1 |
| 3 | I2C 3 | J6 | PB7 | PC6 | I2C4 | VL53L5CX #2 |

Socket-to-sensor mapping is firmware policy (PCB sockets are identical). Change `BUS_*` in `include/board_pins.h` if you plug differently.

## Capacitance averaging

The main loop measures capacitance on every pass, a few hundred times per
second, and each 200 ms telemetry line reports the mean of every valid
sample since the previous line (`C_fF`, `t_us`), with `cap_n=valid/taken`
and the per-sample spread `cap_sd_fF`. Measured with two ToF sensors at
60 Hz: about 96 samples per line, line-to-line noise 28 fF (189 fF with
single samples). Slow drift doesn't average away, so the floor is above the
ideal spread / sqrt(n).

## ToF depth images

Each VL53L5CX runs 4×4 zones at 60 Hz, the sensor's maximum at 4×4 (8×8
caps at 15 Hz; set `TOF_RESOLUTION` and `TOF_RANGING_HZ` in
`include/tof_vl53l5cx.h`). Every new frame is sent as one
`TOF<n> seq=… res=4x4 mm=… st=…` line (format in
`ros2/ucap_sensor/README.md`), and the ROS node publishes it as a depth
image. The library is built with the `VL53L5CX_DISABLE_*` flags in
`platformio.ini`, so only distance, target status and target count are read
over I2C. A 4×4 frame then takes about 2.9 ms to read at 400 kHz. The read
blocks the main loop, so three sensors at 60 Hz spend roughly half of each
16.7 ms frame period on I2C. The `tofN=` field in the telemetry line is the
mean of the valid center zones.

Measured on hardware with one VL53L5CX: 61 frames/s with no gaps in `seq`,
telemetry at 5.0 lines/s, and `loop_max_us` about 4.3 ms.

A sensor that is missing, or stops answering, must not be polled every
loop: each failed I2C transaction waits out the core's ~100 ms timeout. A
LIS3MDL that isn't found at boot is never read, and one that fails three
reads in a row is retried only every 2 s. (Polling an empty J3 socket used
to cap the whole loop near 9 Hz.)

## External sensors

- **Magnetometer**: Adafruit #4022 = ST LIS3MDL on I2C0.
- **ToF**: SparkFun Qwiic Mini ToF Imager **VL53L5CX** (up to 3), each on its own bus (I2C1–I2C3). Uses the SparkFun Arduino library (ST ULD under the hood).

## Other MCU features wired on the board

- **STAT LED** D1 on PA5.
- **USB FS** PA11/PA12 — CDC console.
- **ADC** diagnostic reads of `sense` / `v_th` (same pads as COMP).
- **SWD** PA13/PA14 on J2 (no reset line on that connector).

## Power note (from schematic)

Peak ranging budget in the schematic text assumes 3× ToF imagers + mag; the board uses a buck (TPS563208), not an LDO, for that load.
