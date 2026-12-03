# Troubleshooting

Find the symptom, then work down the causes.

## USB and flashing

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| No serial port and no `0483:df11` | board not enumerating | use a cable that carries data; plug in directly rather than through a dock; check ~3.3 V on TP4 |
| Port appears, nothing is printed | output only starts when DTR is raised | open the port with a program that raises DTR (pyserial, `cat`, the tools all do) |
| Board hangs at boot, never enumerates, after changing `platformio.ini` | WeAct variant clock setup (needs an HSE crystal) | restore `board_build.variant_h = variant_generic.h` and `-D ARDUINO_GENERIC_G474CEUX`; reflash with the BOOT0 jumper |
| `flash.sh`: `board did not enter DFU` | firmware without the `B` hook, or a hung firmware | BOOT0 jumper once (see [getting-started.md](getting-started.md#3-flash)) |
| STAT LED flashes at power-up during the jumper step | BOOT0 was not high at reset; old firmware booted | repeat: hold the PB8 end of R10 to TP4 *while* plugging in, hold ~1 s |
| dfu-util: `Error during download get_status` after `Submitting leave request` | normal: the chip reset into the new firmware | none; look for `File downloaded successfully` |
| dfu-util: `Invalid DFU suffix signature` | raw `.bin` has no DFU suffix | none, harmless |
| dfu-util: `Cannot open DFU device` on Linux | permissions | udev rule for `0483:df11`, or `sudo` |
| Board reboots into DFU unexpectedly | a `B` byte was sent to the port | don't paste text into a terminal on the port; check what else opens it |

## Telemetry

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| Garbled or half lines, values jumping | two programs reading one port | close all but one (ROS node, `ucap_check.py`, `cap_plot.py`, `cat`, a serial monitor) |
| No boot lines | the host opened the port more than 2 s after power-up | expected; they are printed only once. Use `raw` or reconnect within 2 s of plugging in |
| `usb_drop` rising | host not reading fast enough, or too much output | read more often; check output volume (three ToF sensors plus telemetry come to ~20 KB/s) |
| `usb_rst` rising | a host keeps the port open without reading | find and fix that reader; output resumes when a host reopens the port |
| Output stopped after killing a reader | (older firmware) blocked `Serial.write()` | update firmware; current images never block on USB |
| Lines start with `SIM=` | `ucap_sim` firmware is running | flash `env:ucap` before using the data |
| `loop_max_us` ≈ 100 000 or more | an I2C transaction timing out | a sensor dropped off its bus; check cables. A missing sensor at boot is skipped, a failing one backs off |
| `loop_max_us` ≈ 450 000, `C_fF=timeout` | capacitance timeouts (each adds a 400 ms discharge) | see below |

## Capacitance

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `C_fF=timeout` every line | the node never reaches v_th: H1 shorted to ground, R5 open, PA0 not driving | check H1 is not touching ground (it is not a ground hole); measure R5; check `sense_V` |
| `cap_n` below `taken` | rejected samples (chatter) | run `cap_test`; read `ovr`/`nocap`/`to`; raise hysteresis (`h3`) or filter (`f3`+) |
| `vth_V` far from 1.65 V | R7/R8 wrong or damaged | check the divider |
| Baseline drifts slowly | temperature, humidity, nearby objects, cable movement | expected for a capacitive sensor; track changes, not absolute values |
| Value much higher than expected | the electrode is coupled to ground through a mount or enclosure | see [`docs/mechanical/sensors.md`](../mechanical/sensors.md) |
| `TIM2_Hz` in `cap_test` is not 150000000 | clock configuration changed | restore the generic variant; the capacitance scale depends on this rate (it is measured at init, so values stay correct, but resolution changes) |

## Magnetometer

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `LIS3MDL missing on I2C0` | not on J3, wrong address (0x1E), cable | plug into J3 (I2C 0); the firmware only probes 0x1C |
| `mag_uT` disappears from lines | the sensor stopped answering; firmware backs off to one try per 2 s | check the cable; it returns by itself |
| \|B\| far outside 20–100 µT | nearby magnets, steel, the USB cable, or no calibration | move away from metal; apply hard/soft-iron calibration on the host |

## ToF

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `VL53L5CX present: 0` | not on J4–J6, cable, sensor not powered | J3 is the magnetometer socket; ToF goes on J4, J5, J6 |
| `tofN=wait` for a long time | sensor present but no frame | power-cycle; check `loop_max_us` for I2C stalls |
| Gaps in `seq` | frames dropped on USB (`usb_drop`) or no host connected at the time | expected across reconnects; otherwise reduce output |
| Many zones status 255 | no target in range, or the target is too dark or too far | see [`docs/mechanical/sensors.md`](../mechanical/sensors.md) for windows |
| Frame rate well below 60 | loop slowed by something else | look at `loop_max_us`; a missing-but-polled sensor or a long capacitance timeout |

## ROS 2

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `Waiting for /dev/ttyACM0` | wrong port, permissions, or another program has it | check `ls /dev/ttyACM*`, `dialout` group, close other readers |
| `pyserial is not installed` | missing dependency | `sudo apt install python3-serial` or `rosdep install` |
| ERROR `Board is running SIMULATED-sensor firmware` | `ucap_sim` on the board | flash `ucap`; or `allow_simulated:=true` to see the fake data under `simulated/` |
| No `magnetic_field` or `tofN/range` | sensor absent, or lines carry `SIM=` | check `raw` and `simulated_sources` |
| Topics at `/capacitance` instead of `/ucap/capacitance` | started with `ros2 run`, which has no namespace | use the launch file or `-r __ns:=/ucap` |
| TF errors in RViz for `ucap_link_tof0` | the node publishes no TF | add static transforms |
| Several boards, wrong one opened | `/dev/ttyACM*` numbers change | use `/dev/serial/by-id/…` for `port` |
