# USB serial protocol

uCap enumerates as a USB CDC-ACM device (VID 0483, PID 5740) and speaks
plain ASCII lines. This page is the complete reference. The emitter is
`firmware/src/main.cpp` (and `cap_test_main.cpp`); the reference parser is
`ros2/ucap_sensor/ucap_sensor/serial_parser.py`.

## Transport

| Property | Value |
| --- | --- |
| Device node | `/dev/ttyACM<n>` (Linux), `/dev/cu.usbmodem<serial>1` (macOS) |
| Baud rate | ignored by CDC; tools use 115200 |
| Encoding | ASCII |
| Line ending | `\r\n` (Arduino `println`); parsers strip both |
| Flow control | none. Output starts only when the host raises DTR (opens the port) |
| Readers | one at a time. Two readers split the stream and lines come out garbled |

The firmware sends nothing while no host has the port open, and drops lines
(counted in `usb_drop`) if the host stops reading. A line is never split by
a drop: it arrives whole or not at all.

## Line types

| First token | Line | Firmware | Rate |
| --- | --- | --- | --- |
| `C_fF=` | telemetry | `ucap`, `ucap_sim` | every 200 ms |
| `TOF0`..`TOF2` | ToF frame | `ucap`, `ucap_sim` | each new frame, 60 Hz per sensor |
| `SIM=` | prefix on every telemetry and ToF line | `ucap_sim` only | — |
| `n=` | batch line | `cap_test` | about every 250 ms |
| anything else | boot / status text | all | at boot, and in reply to commands |

Parsers should ignore lines they do not recognise.

## Boot lines

`ucap`:

```
uCap v1
pins: PA0 charge, PA1 COMP1_INP, PA4 COMP1_INM, PA5 LED
LIS3MDL ok on I2C0 (J3)                 # or: LIS3MDL missing on I2C0
VL53L5CX present: <0..3>
```

`ucap_sim` prints the first two lines, then:

```
!!! SIMULATED-SENSOR FIRMWARE (env:ucap_sim) !!!
!!! mag and ToF values are FAKE; lines start with SIM=mag,tof !!!
```

`cap_test`:

```
uCap cap_test
SystemCoreClock_Hz=150000000
TIM2_Hz=150000000                       # or: TIM2_Hz=? (first sample invalid)
```

At power-up the firmware waits up to 2 s (3 s in `cap_test`) for a host to
open the port, then prints the boot lines. A host that opens the port later
misses them; `setup()` writes them directly, so they are not queued.

## Telemetry line

One line every 200 ms. Fields are `key=value`, separated by single spaces,
in this order:

```
[SIM=<src>,...] C_fF=<v> [t_us=<v>] cap_n=<valid>/<taken> [cap_sd_fF=<v>]
  sense_V=<v> vth_V=<v> [mag_uT=<x>,<y>,<z>] tof0=<t> tof1=<t> tof2=<t>
  usb_drop=<n> usb_rst=<n> loop_max_us=<n>
```

(One line on the wire; wrapped here.)

| Field | Format | Unit | Present | Meaning |
| --- | --- | --- | --- | --- |
| `SIM` | comma list, e.g. `mag,tof` | — | `ucap_sim` only | sources whose values on this line are fake |
| `C_fF` | float, 1 decimal, or `timeout` | fF | always | mean of every valid capacitance sample since the previous line; `timeout` if none was valid |
| `t_us` | float, 3 decimals | µs | when `C_fF` is a number | mean charge time to the threshold |
| `cap_n` | `<int>/<int>` | — | always | valid samples / samples taken since the previous line |
| `cap_sd_fF` | integer | fF | when ≥ 2 valid samples | sample standard deviation of those samples |
| `sense_V` | float, 3 decimals | V | always | ADC snapshot of the sense node (diagnostic) |
| `vth_V` | float, 3 decimals | V | always | ADC reading of the threshold divider, ≈ 1.65 |
| `mag_uT` | three floats, 1 decimal | µT | when this pass's magnetometer read succeeded | X, Y, Z in the LIS3MDL's own axes |
| `tof0`..`tof2` | `-`, `wait` or `<int>mm` | mm | always | `-`: no sensor on that socket; `wait`: sensor present, no frame yet; `<n>mm`: mean of the valid centre zones of the latest frame |
| `usb_drop` | integer | lines | always | lines dropped since boot because the TX queue was full |
| `usb_rst` | integer | — | always | USB stack restarts by the stall watchdog since boot |
| `loop_max_us` | integer | µs | always | slowest main-loop pass since the previous line |

Sockets: `tof0` = J4, `tof1` = J5, `tof2` = J6. The magnetometer is on J3.

Examples:

```
C_fF=113412.6 t_us=78.611 cap_n=96/96 cap_sd_fF=190 sense_V=0.512 vth_V=1.633 mag_uT=21.4,-3.2,-38.9 tof0=412mm tof1=- tof2=- usb_drop=0 usb_rst=0 loop_max_us=4310
C_fF=timeout cap_n=0/1 sense_V=0.004 vth_V=1.650 tof0=- tof1=- tof2=- usb_drop=0 usb_rst=0 loop_max_us=450120
SIM=mag,tof C_fF=110298.9 t_us=76.453 cap_n=101/101 cap_sd_fF=201 sense_V=0.524 vth_V=1.632 mag_uT=14.3,14.0,-40.0 tof0=320mm tof1=620mm tof2=920mm usb_drop=0 usb_rst=0 loop_max_us=1450
```

Fields a parser does not know should be ignored, so new fields can be added
at the end without breaking hosts. The reference parser finds each known
field by name with a regex, not by position, except that `C_fF` must come
first (after any `SIM=` token).

## ToF frame line

One line for each new frame from each sensor:

```
[SIM=<src>,...] TOF<i> seq=<n> res=<w>x<h> mm=<d0>,<d1>,...,<dN-1> st=<s0>,<s1>,...,<sN-1>
```

| Field | Meaning |
| --- | --- |
| `i` | sensor index 0..2 (sockets J4..J6) |
| `seq` | frame counter since boot, per sensor, starting at 1. A gap means frames were dropped (or made while no host was connected); a lower value means the board rebooted |
| `res` | `4x4` (default) or `8x8` |
| `mm` | N = w × h signed integers, distance in mm as reported by the sensor |
| `st` | N unsigned integers, VL53L5CX `target_status` per zone |

Zones are in ST ULD order, row-major: `index = row × w + col`. The firmware
does not re-orient the grid; see the VL53L5CX datasheet for how zones map to
the field of view.

Status codes: **5** (range valid) and **9** (valid, large pulse / merged
target) are valid. Everything else, including **255** (no target detected),
is not. A distance whose status is invalid should not be used.

Example (4×4, 16 zones):

```
TOF1 seq=4127 res=4x4 mm=412,410,405,401,415,411,404,399,418,414,406,400,420,416,408,398 st=5,5,5,5,5,5,5,5,5,5,5,5,5,5,5,255
```

A 4×4 line is about 110 bytes, an 8×8 line about 450. The parser rejects a
line whose value counts do not equal w × h (for example a truncated line).

## The `SIM=` prefix

Only `env:ucap_sim` emits it, on every telemetry and ToF line. The value
names the fake sources: `mag`, `tof` (and, in principle, `cap`). Rules for
hosts:

- A source named in `SIM=` must never be presented as real data.
- An empty list (`SIM= `) is malformed and means "treat everything as fake".
- A host that does not understand `SIM=` sees a line that starts with
  neither `C_fF=` nor `TOF`, and so publishes nothing from it.

See [ros2.md](ros2.md#simulated-data) for how the node applies this.

## `cap_test` line

About every 250 ms, from a batch of 32 samples:

```
n=<valid>/32 ticks=<mean>+-<sd> [<min>..<max>] t_us=<v> C_pF=<v> sd_fF=<v>
  sense_V=<v> vth_V=<v> comp=<0|1> ovr=<n> nocap=<n> to=<n> hyst=<0-7> filt=<0-15>
  usb_drop=<n> usb_rst=<n>
```

If no sample in the batch was valid, everything from `ticks=` to `sd_fF=` is
replaced by the word `timeout`.

| Field | Meaning |
| --- | --- |
| `n` | valid samples / batch size |
| `ticks` | mean ± standard deviation of TIM2 ticks, filter delay removed |
| `[min..max]` | tick range in the batch |
| `t_us` | mean charge time |
| `C_pF` | mean capacitance in **pF** (note: `ucap` reports fF) |
| `sd_fF` | per-sample standard deviation in fF |
| `comp` | COMP1 output level when the line was built |
| `ovr`, `nocap`, `to` | rejected samples: overcapture, no capture, timeout |
| `hyst`, `filt` | current COMP1 hysteresis (×10 mV) and TIM2 IC1 filter setting |

## Host-to-device commands

| Bytes | Firmware | Effect |
| --- | --- | --- |
| `B` | all | reply `entering DFU bootloader`, disconnect, jump to the ROM DFU bootloader. Acts on the single byte, with no newline, anywhere in the input |
| `h<0-7>\n` | `cap_test` | set COMP1 hysteresis to n × 10 mV; reply `set hyst=<h> filt=<f>` |
| `f<0-15>\n` | `cap_test` | set the TIM2 IC1 filter; same reply |

`ucap` reads and discards every other byte. Because `B` acts anywhere, do
not send arbitrary text (a terminal's paste, a modem probe) to the port.

## Versioning and compatibility

The protocol has no version field. Compatibility comes from these rules:

- New telemetry fields go at the end of the line; hosts ignore unknown keys.
- New line types start with a new, distinct first token.
- The meaning or unit of an existing field does not change. Use a new key
  instead.
- `main.cpp` and `serial_parser.py` change in the same commit, with a test.
