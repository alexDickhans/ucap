# Interfaces

Everything that connects uCap to the outside: USB-C, the four Qwiic I2C
sockets, SWD, the STAT LED, and the ESD protection on each. Where each
connector sits and which way it mates is in
[`../mechanical/connectors.md`](../mechanical/connectors.md).

## USB

### Hardware

```
J1 USB-C                         U2 USBLC6-2SC6
 A6, B6 D+ ──┬── (tied) ──── I/O2 (3) ════ I/O2 (4) ──── usb_d+ ── PA12
 A7, B7 D− ──┴── (tied) ──── I/O1 (1) ════ I/O1 (6) ──── usb_d- ── PA11
 VBUS ×4 ────────────────── VBUS (5)
 GND ×4, shield ─────────── GND  (2)
 A5 CC1 ── R1 5.1k ── GND
 B5 CC2 ── R2 5.1k ── GND
 SuperSpeed and SBU pins: open
```

| Part | Job |
| --- | --- |
| J1 | Molex 105450-0101 USB-C receptacle (24-position footprint, only USB 2.0 wired) |
| R1, R2 | 5.1 kΩ Rd on CC1 and CC2: marks the board as a sink so a USB-C source turns on VBUS. Both CC pins have one, so either plug orientation works |
| D+/D− pairs | A6 is tied to B6 and A7 to B7 at the connector, so either plug orientation reaches the same MCU pins |
| U2 | USBLC6-2SC6 ESD array. Each data line passes straight through the part (pins 1↔6, 3↔4) with steering diodes to VBUS and GND |

The G474's USB peripheral has the 1.5 kΩ D+ pull-up built in, so there is
none on the board. The firmware drops it (clears `USB_BCDR.DPPU`) to make
the host see a disconnect before jumping into DFU.

### Firmware

- Class: CDC ACM (virtual serial port), VID 0x0483, PID 0x5740, product
  string "uCap" (some hosts show "WEACT_G474CEU6 CDC" from the board
  definition; cosmetic).
- 115200 baud is configured but CDC ignores it.
- **Output never blocks.** The STM32duino core's `Serial.write()` can spin
  forever if a host abandons a transfer mid-packet. All output goes through
  `UsbLine` (`usb_line.cpp`): a line is built in RAM, appended whole to a
  2 KB pending ring (or dropped and counted if it doesn't fit), and fed into
  the core's 128-byte TX ring only as fast as it has room.
- **Only while a host listens.** Lines are queued only while DTR is set
  (a terminal, pyserial or the ROS node has the port open).
- **Stall watchdog.** If a host holds the port open but takes nothing for
  2 s, the firmware restarts its USB stack once and waits for the host to
  reopen the port.
- Every telemetry line ends with `usb_drop=<n> usb_rst=<n>`; both should
  stay 0.
- Input: the byte `B` jumps to the DFU bootloader. `cap_test` also takes
  `h0`–`h7` and `f0`–`f15` (newline-terminated).

## Qwiic I2C sockets (J3–J6)

Four JST SH 1.0 mm 4-pin vertical sockets (BM04B-SRSS-TB), Qwiic / STEMMA QT
pinout:

| Pin | Signal |
| --- | --- |
| 1 | GND |
| 2 | +3V3 (output) |
| 3 | SDA |
| 4 | SCL |

| Socket | Silk | Firmware bus | STM32 | SDA | SCL | Decoupling | Default device |
| --- | --- | --- | --- | --- | --- | --- | --- |
| J3 | I2C 0 | 0 | I2C1 | PB9 | PA15 | C16 4.7 µF, C17 100 nF | LIS3MDL (Adafruit #4022) |
| J4 | I2C 1 | 1 | I2C2 | PF0 | PC4 | C18, C19 | VL53L5CX #0 (SparkFun) |
| J5 | I2C 2 | 2 | I2C3 | PC11 | PA8 | C22, C23 | VL53L5CX #1 |
| J6 | I2C 3 | 3 | I2C4 | PB7 | PC6 | C20, C21 | VL53L5CX #2 |

Each socket has one 4.7 µF and one 100 nF capacitor beside it on the PCB
(the pairs above are by board position). All of them are on the shared
+3V3 net. The schematic draws J5 and J6 swapped relative to their board
positions; see the top-level `README.md`.

Electrical notes:

- **Separate controllers.** Each socket has its own I2C peripheral, so
  modules with the same fixed address (VL53L5CX at 0x29) work side by side,
  and one stuck bus doesn't hold up the others.
- **No pull-ups on uCap.** SDA and SCL go straight to the MCU pins. The
  attached module must provide pull-ups, which Qwiic and STEMMA QT breakouts
  do. A bare sensor without pull-ups won't work.
- **No ESD protection** on the I2C lines. The STM32's own pin protection is
  all there is; handle cables with care.
- **3.3 V modules.** Pin 2 is the board's 3.3 V output, not an input, and
  the module's pull-ups to it set the bus level at 3.3 V.
- **400 kHz** on all buses. The VL53L5CX's frame read (about 2.9 ms per 4×4
  frame) is the biggest bus load.

## SWD (J2)

JST SH 1.0 mm 3-pin vertical (BM03B-SRSS-TB), on the bottom, in the
Raspberry Pi 3-pin debug pinout:

| Pin | Signal | MCU |
| --- | --- | --- |
| 1 | SWCLK | PA14 |
| 2 | GND | |
| 3 | SWDIO | PA13 |

No 3.3 V and no reset on the connector: power the board from USB and use a
probe setting that doesn't need NRST (OpenOCD `reset_config none`). A
Raspberry Pi Pico running `debugprobe` works as a CMSIS-DAP probe. The
firmware never reassigns PA13/PA14, so SWD stays available while it runs.

## STAT LED (D1)

```
PA5 ── D1 (green 0805, anode) ── cathode ── R9 470 Ω ── GND
```

PA5 high lights it. With ~3.3 V on PA5 and a green LED's ~2 V forward
drop, the current is about (3.3 − 2.0) / 470 ≈ 3 mA. What the patterns
mean (boot, sensors found, host connect, DFU, simulated firmware) is in
`firmware/README.md` and `AGENTS.md`.

## Test pads

| Pad | Net | Use |
| --- | --- | --- |
| TP3 (silk GND) | GND | Ground reference for a meter or scope |
| TP4 (silk 3v3) | +3V3 | Rail check; also the 3.3 V source for the BOOT0 jumper |

Both are 2 mm round pads on the bottom.

## ESD protection summary

| Interface | Protection |
| --- | --- |
| USB D+/D− | U2 USBLC6-2SC6 |
| USB VBUS | U2's VBUS clamp (pin 5) |
| USB CC1/CC2 | None (5.1 kΩ to ground only) |
| Sense electrode H1 | D2 SD05C-01FTG bidirectional TVS, plus R6 220 Ω in series to PA1 and R5 1 MΩ to PA0 |
| Qwiic sockets | None |
| SWD | None |
