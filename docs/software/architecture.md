# Architecture

How the firmware, the wire protocol and the host software fit together, and
the rules that keep them working.

## Layers

| Layer | Where | Language | Runs on |
| --- | --- | --- | --- |
| Hardware access (registers, HAL, Arduino core) | `firmware/src/*.cpp` | C++17 | STM32G474 at 150 MHz |
| Application (`setup()`/`loop()`, telemetry) | `firmware/src/main.cpp`, `cap_test_main.cpp` | C++17 | STM32G474 |
| Transport | USB 2.0 Full Speed CDC-ACM, ASCII lines | — | cable |
| Parsing | `ros2/ucap_sensor/ucap_sensor/serial_parser.py` | Python 3 | host |
| Policy (real vs simulated) | `ros2/ucap_sensor/ucap_sensor/sim_policy.py` | Python 3 | host |
| Consumers | `node.py` (ROS 2), `ucap_check.py`, `cap_plot.py` | Python 3 | host |

The parser and the policy have no ROS imports, so the tests and
`ucap_check.py` use them without a ROS installation.

## Firmware: one cooperative loop

There is no RTOS. The firmware is a single Arduino `loop()` that runs as
fast as its slowest step allows. The only interrupt the application owns is
the COMP1 EXTI handler, which ends a capacitance charge. USB, `millis()` and
I2C use the Arduino STM32 core's own interrupts.

Every `loop()` pass in `env:ucap`:

1. `bootloader_poll_serial()` — read host bytes; `B` jumps to DFU.
2. `usb_tx_service()` — move queued telemetry into the USB stack; stall watchdog.
3. `stat_led_poll_usb_host()`, `stat_led_update()` — LED patterns.
4. `cap_sense_measure()` — one capacitance sample, added to the running mean.
5. `adc_diag_read()` — ADC snapshot of `sense` and `v_th`.
6. Magnetometer read (with back-off if it stops answering).
7. ToF poll on each of three buses; each new frame is sent at once as a `TOF<n>` line.
8. Every 200 ms: build and queue one telemetry line, reset the accumulators.
9. Record the pass duration for `loop_max_us`.

Nothing in the loop may block for long. That rule drives most of the design:

- USB writes never wait (see [USB output never blocks](#usb-output-never-blocks)).
- Absent sensors are never polled; failing ones are polled rarely, because
  each failed I2C transaction costs the core's ~100 ms timeout.
- The ToF read is the one deliberate blocking step: about 2.9 ms per 4×4
  frame at 400 kHz.

## Timing budget

| Item | Rate | Cost per occurrence |
| --- | --- | --- |
| Capacitance sample (~113 pF electrode) | every pass | discharge 8 × t + charge t ≈ 0.7 ms (t ≈ 79 µs) |
| ADC snapshot | every pass | two `analogRead()` calls, tens of µs |
| LIS3MDL read | every pass | one 6-byte I2C read, ~0.2 ms at 400 kHz |
| ToF frame read (4×4) | 60 Hz per sensor | ~2.9 ms, blocking |
| ToF line out | 60 Hz per sensor | ~110 B into the TX ring |
| Telemetry line out | 5 Hz | ~170–200 B |

With one ToF sensor attached, `loop_max_us` sits near 4.3 ms, and each 200 ms
telemetry line averages roughly 100 capacitance samples. Three sensors at
60 Hz spend about half of each 16.7 ms frame period reading I2C.

USB bandwidth is not a limit: three 4×4 sensors plus telemetry come to about
21 KB/s, against roughly 1 MB/s for USB Full Speed bulk.

## USB output never blocks

STM32duino's `Serial.write()` loops until every byte is queued, and its TX
ring holds only 128 bytes. If a host closes the port in the middle of a
transfer (a killed ROS node, for example), that transfer may never complete,
and `write()` would spin forever: the board still enumerates but stops
measuring. This was seen on hardware.

So all firmware output goes through `UsbLine` (`src/usb_line.cpp`):

```
UsbLine (640 B line buffer, per line)
   │ send(): whole line or nothing
   ▼
pending ring (2 KB, static)  ── full? drop line, usb_drop++
   │ pump(): chunks <= Serial.availableForWrite()
   ▼
core CDC TX ring (128 B) ──► USB endpoint
```

- A line is queued whole or dropped whole, so the host never sees a torn
  line from this path.
- Without a host (DTR low), lines are discarded and the ring is cleared; this
  is not counted as a drop.
- If a host holds the port open but takes no bytes for 2 s, the watchdog
  restarts the USB device (`usb_rst++`). Output resumes when a host opens the
  port again.

Details: [firmware.md](firmware.md#usb_line--non-blocking-telemetry).

## Two kinds of host-bound lines

| Line | Rate | Purpose |
| --- | --- | --- |
| Telemetry (`C_fF=…`) | 5 Hz | capacitance mean, ADC, magnetometer, a ToF summary per socket, health counters |
| ToF frame (`TOF<n> …`) | 60 Hz per sensor | the full zone grid with per-zone status |

Both share one stream and are told apart by their first token. The exact
grammar is in [protocol.md](protocol.md).

## Simulated data is quarantined

`env:ucap_sim` replaces the magnetometer and ToF data with synthetic
patterns so the host side can be tested without sensors. Fake data must
never be mistaken for real data, so the system marks it at every layer:

| Layer | Marking |
| --- | --- |
| Build | Only `env:ucap_sim` defines `UCAP_SIMULATE_SENSORS`; `sim_sensors.h` fails to compile without it, and the `ucap` image has none of that code |
| Board | Boot banner `!!! SIMULATED-SENSOR FIRMWARE (env:ucap_sim) !!!`; three slow STAT blinks; the real I2C devices are never touched |
| Wire | Every line starts with `SIM=<sources>` (`SIM=mag,tof`) |
| ROS | Fake sources are dropped unless `allow_simulated:=true`; even then they go only to `simulated/…` topics with `_SIMULATED` frame ids. `simulated_sources` (latched) names them |
| Tools | `ucap_check.py` labels the board SIMULATED |
| Tests | `test/test_sim_policy.py` checks that fake sources can never route to real topics |

Do not add a way around any of these. Capacitance is always measured for
real, even in `ucap_sim`.

## Flashing path

```
host                                   board
flash.sh ──'B'──► CDC ──► bootloader_poll_serial()
                           └─ drop D+ pull-up, de-init clocks & IRQs,
                              STAT on, jump to ROM at 0x1FFF0000
          ◄── re-enumerates as 0483:df11 (ROM DFU)
dfu-util -s 0x08000000:leave -D firmware.bin
          ◄── chip resets into the new image
```

Every firmware image must keep calling `bootloader_poll_serial()` (or
`bootloader_check_byte()`) from its loop. An image without it can only be
replaced with the BOOT0 jumper or SWD.

## Design rules

These come from `AGENTS.md` and from problems already met on hardware:

1. Keep `board = weact_g474ceu6` with `variant_generic.h` and
   `-DARDUINO_GENERIC_G474CEUX`. The WeAct clock setup needs an HSE crystal,
   which uCap lacks; with it the firmware hangs at boot.
2. Never call `Serial.write()`, `Serial.print()` or `Serial.flush()` on the
   hot path; use `UsbLine`. (`setup()` prints its banner directly, before
   any host can have stalled a transfer.)
3. Never poll an I2C device that was not found at boot, and back off from
   one that stops answering.
4. Change the wire format in `main.cpp` and `serial_parser.py` together,
   with tests.
5. Fake values always carry `SIM=` and never reach real topics.
6. Read the port with one program at a time.
