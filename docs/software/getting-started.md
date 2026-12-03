# Getting started

From a fresh checkout to live sensor data. Each step links to the detailed
reference.

## 1. Install the tools

| Tool | Used for | Install |
| --- | --- | --- |
| PlatformIO Core (`pio`) | building firmware | `pip install platformio` or the VS Code extension |
| dfu-util | flashing over USB | `brew install dfu-util` (macOS), `apt install dfu-util` (Debian/Ubuntu) |
| Python 3.9+ | `ucap_check.py`, `cap_plot.py`, tests | standard library only for the tools; `pytest` for tests |
| ROS 2 + `python3-serial` | the ROS node (optional) | your ROS 2 distribution; `rosdep` pulls pyserial |

PlatformIO downloads the STM32 platform, the Arduino STM32 core and the
SparkFun VL53L5CX library on the first build.

On Linux, your user needs access to `/dev/ttyACM*` (usually the `dialout`
group) and to the DFU device (a udev rule for `0483:df11`, or run dfu-util
with sudo).

## 2. Build

```bash
cd firmware
pio run -e ucap
```

Images land in `.pio/build/<env>/firmware.bin`. The three environments are:

| Environment | Use it for |
| --- | --- |
| `ucap` | normal use: capacitance, magnetometer, ToF |
| `cap_test` | first bring-up of a new board; needs no I2C sensors |
| `ucap_sim` | testing the host side without sensors. Its magnetometer and ToF data are **fake** |

Plain `pio run` builds every environment. Details: [firmware.md](firmware.md#build-environments).

## 3. Flash

If the board already runs uCap firmware:

```bash
tools/flash.sh .pio/build/ucap/firmware.bin
```

The script asks the firmware to jump into the ROM bootloader and flashes it
with dfu-util. It needs no button or jumper and takes about 8 s.

A blank board, or one running firmware without the `B` command, needs the
BOOT0 jumper once: with USB unplugged, hold the PB8 end of R10 (the end not
on ground) to the 3v3 pad TP4, plug USB in, hold for about a second, release.
The STAT LED stays dark in DFU. Then run `flash.sh`. Details:
[tools.md](tools.md#flashsh).

## 4. Check the board

```bash
python3 tools/ucap_check.py
```

Open http://localhost:8766. Each board on USB gets a card with ToF heat
maps, magnetometer and capacitance readings, and a pass/fail checklist. Touch
the sense hole (H1) and wave a hand over the ToF sensors to tick the
"touch" and "motion" checks. Details: [tools.md](tools.md#ucap_checkpy).

Or look at the raw stream (close any other reader first):

```bash
cat /dev/ttyACM0            # Linux; on macOS: cat /dev/cu.usbmodem*1
```

A healthy `ucap` board prints a line like this every 200 ms:

```
C_fF=113412.6 t_us=78.611 cap_n=96/96 cap_sd_fF=190 sense_V=0.512 vth_V=1.633 mag_uT=21.4,-3.2,-38.9 tof0=412mm tof1=- tof2=- usb_drop=0 usb_rst=0 loop_max_us=4310
```

Field meanings are in [protocol.md](protocol.md#telemetry-line).

## 5. Run the ROS 2 node

```bash
cd ~/ros2_ws/src && ln -s /path/to/ucap/ros2/ucap_sensor .
cd ~/ros2_ws && rosdep install --from-paths src -y --ignore-src
colcon build --packages-select ucap_sensor && source install/setup.bash
ros2 launch ucap_sensor ucap.launch.py port:=/dev/ttyACM0
ros2 topic echo /ucap/capacitance_fF
```

Close `ucap_check.py` first: two programs on one port each get part of the
stream. Details: [ros2.md](ros2.md).

## 6. Before you trust the data

Make sure the board runs `ucap`, not `ucap_sim`:

- No line starts with `SIM=` (`ros2 topic echo /ucap/raw`).
- `/ucap/simulated_sources` is empty.
- The STAT LED did not blink three slow times at boot.

See [architecture.md](architecture.md#simulated-data-is-quarantined).
