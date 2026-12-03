# uCap v1 software documentation

The software reference for uCap v1: the STM32G474 firmware, the USB serial
protocol it speaks, the ROS 2 host node, and the bench tools. Hardware is
covered in the top-level [`README.md`](../../README.md), the
[electrical reference](../electrical/README.md) and the
[mechanical reference](../mechanical/README.md).

| Document | What it covers |
| --- | --- |
| [getting-started.md](getting-started.md) | From a fresh checkout to live data: build, flash, check, run ROS |
| [architecture.md](architecture.md) | How the pieces fit: data flow, threads of control, timing budget, design rules |
| [firmware.md](firmware.md) | Build environments, boot sequence, main loop, every firmware module and its API |
| [capacitance.md](capacitance.md) | The COMP1 + TIM2 measurement in depth: theory, register setup, rejects, tuning, noise |
| [protocol.md](protocol.md) | The USB CDC wire format, byte for byte: boot lines, telemetry, ToF frames, `SIM=`, commands |
| [ros2.md](ros2.md) | The `ucap_sensor` node: parameters, topics, message contents, simulated-data policy, parser API |
| [tools.md](tools.md) | `flash.sh`, `ucap_check.py`, `cap_plot.py` and `make_drawings.py`: options, endpoints, files |
| [development.md](development.md) | Tests, conventions, and recipes for common changes (new field, new sensor, ToF resolution) |
| [troubleshooting.md](troubleshooting.md) | Symptoms, causes and fixes, from "no USB device" to rising `usb_rst` |

## The system in one paragraph

The board measures the capacitance of a sense electrode (mounting hole H1)
by timing an RC charge with the on-chip comparator COMP1 and the 32-bit
timer TIM2. It also reads an LIS3MDL magnetometer and up to three VL53L5CX
time-of-flight imagers, one per Qwiic/JST SH I2C socket. Everything goes to
the host as newline-terminated ASCII lines over USB CDC (a virtual serial
port): a telemetry line every 200 ms and one line per ToF frame (60 Hz per
sensor). On the host, the ROS 2 node `ucap_sensor` turns those lines into
standard `sensor_msgs`/`std_msgs` topics, and two browser-based tools
(`ucap_check.py`, `cap_plot.py`) show the same stream for bench work.
Firmware is flashed over the same USB cable through the STM32 ROM DFU
bootloader, entered by sending the byte `B`.

```mermaid
flowchart LR
  subgraph Board["uCap v1 (STM32G474)"]
    CAP["COMP1 + TIM2<br/>capacitance"] --> LOOP
    ADC["ADC1/ADC2<br/>sense / v_th"] --> LOOP
    MAG["LIS3MDL<br/>I2C0 (J3)"] --> LOOP
    TOF["VL53L5CX x3<br/>I2C1..3 (J4..J6)"] --> LOOP
    LOOP["loop()<br/>main.cpp"] --> USB["UsbLine<br/>2 KB TX ring"]
  end
  USB -- "USB CDC text lines" --> HOST
  subgraph HOST["Host (one reader at a time)"]
    ROS["ROS 2 node<br/>ucap_sensor"]
    CHK["ucap_check.py<br/>:8766"]
    PLT["cap_plot.py<br/>:8765"]
  end
  FL["flash.sh"] -- "'B' then dfu-util" --> Board
```

## Repository map (software parts)

```
firmware/
  platformio.ini          build environments: ucap, ucap_sim, cap_test
  include/                module headers (one per peripheral / sensor)
  src/main.cpp            full firmware: setup(), loop(), telemetry
  src/cap_test_main.cpp   comparator-only bring-up firmware
  src/*.cpp               module implementations
  tools/flash.sh          USB DFU flasher
  tools/ucap_check.py     multi-board check page (ToF, mag, capacitance)
  tools/cap_plot.py       live capacitance graph + CSV logger
ros2/ucap_sensor/
  ucap_sensor/serial_parser.py   line parser (shared with ucap_check.py)
  ucap_sensor/sim_policy.py      keeps fake data off the real topics
  ucap_sensor/node.py            the ROS 2 node
  launch/ucap.launch.py          launch file (namespace "ucap")
  config/ucap_sensor.yaml        parameter defaults
  test/                          pytest suite, no ROS install needed
docs/mechanical/tools/make_drawings.py   PCB -> drawings generator
```

## Source of truth

These documents describe the code at the time they were written. Where they
disagree with the code, the code wins:

- Wire format: `firmware/src/main.cpp` (emitter) and
  `ros2/ucap_sensor/ucap_sensor/serial_parser.py` (parser).
- Pin map: `firmware/include/board_pins.h`, itself taken from
  `ucap/ucap.kicad_sch`.
- Simulated-data rules: `ros2/ucap_sensor/ucap_sensor/sim_policy.py`, guarded
  by `test/test_sim_policy.py`.
