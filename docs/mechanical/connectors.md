# Connectors

Where each connector is, which way its plug enters, and how much room it
needs. Positions are in the [coordinate system](README.md#coordinate-system).
Pin 1 is marked with a dot in the [top](img/top.svg) and [bottom](img/bottom.svg)
views.

| Ref | Side | Centre (X, Y) | Part | Plug enters | Height |
| --- | --- | --- | --- | --- | --- |
| J1 | top | 5.88, 20.32 | USB-C receptacle, Molex 105450-0101 | from the +Y edge | ~3.2 (not modelled, verify) |
| J2 | bottom | 18.03, 20.07 | JST SH 3-pin, BM03B-SRSS-TB, vertical | from below | 4.32 |
| J3 | top | 15.49, 20.07 | JST SH 4-pin, BM04B-SRSS-TB, vertical | from above | 4.32 |
| J4 | top | 20.77, 20.07 | JST SH 4-pin, vertical | from above | 4.32 |
| J5 | top | 15.49, 12.19 | JST SH 4-pin, vertical | from above | 4.32 |
| J6 | top | 20.76, 12.19 | JST SH 4-pin, vertical | from above | 4.32 |

## J1: USB-C (power and data)

- The only power input (5 V from the host). It also carries USB serial
  telemetry and firmware updates.
- Opens through the +Y edge. The receptacle's lip reaches 0.67 mm past it.
- Either plug orientation works (CC resistors on both sides, D+/D− tied).
- Plug overmolds can be up to 12.35 × 6.5 mm. Leave that clear in front of
  the receptacle ([enclosure.md](enclosure.md#usb-c-opening)).
- Four plated slots anchor the shell. They're ground.

## J3–J6: Qwiic / STEMMA QT I2C (vertical JST SH, 1.0 mm pitch)

Each socket is its own I2C bus. The firmware assigns them:

| Socket | Silk | Bus | Firmware use |
| --- | --- | --- | --- |
| J3 | I2C 0 | I2C1 (PB9 SDA / PA15 SCL) | LIS3MDL magnetometer only |
| J4 | I2C 1 | I2C2 (PF0 / PC4) | VL53L5CX ToF 0 |
| J5 | I2C 2 | I2C3 (PC11 / PA8) | VL53L5CX ToF 1 |
| J6 | I2C 3 | I2C4 (PB7 / PC6) | VL53L5CX ToF 2 |

- **Vertical sockets:** the cable enters perpendicular to the board, from
  above. Leave room above the board for the plug and the cable's bend (an
  estimated ~10 mm in the [side view](img/side.svg); measure with your
  cables).
- J3 and J5 face the same way, and J4 and J6 face the opposite way. Pin 1 is:

  | Socket | Pin 1 (X, Y) |
  | --- | --- |
  | J3 | 14.17, 21.57 |
  | J4 | 22.10, 18.57 |
  | J5 | 14.17, 13.69 |
  | J6 | 22.08, 10.69 |

- Pinout (Qwiic order): 1 GND, 2 +3.3 V, 3 SDA, 4 SCL. Pin 2 is the board's
  3.3 V regulator output: **don't power the board through it**.
- Sensors are detected at power-up only. Plug them in before connecting USB,
  or replug USB after adding one.

## J2: SWD (vertical JST SH, bottom)

- Pin 1 SWCLK (PA14), 2 GND, 3 SWDIO (PA13). No 3.3 V and no reset pin, and
  pin 1 is at (19.03, 18.74).
- Same pinout as the Raspberry Pi 3-pin debug connector, so the Raspberry Pi
  Debug Probe cable fits.
- Plug enters from below. It's for debugging only; normal flashing is over
  USB.

## Other contact points (bottom)

| Point | Position | Use |
| --- | --- | --- |
| TP3 | 7.37, 10.41 | GND test pad (Ø2.0) |
| TP4 | 3.68, 5.84 | +3.3 V test pad (Ø2.0) |
| R10 | 1.32, 6.15 | BOOT0 pull-down. Bridge its PB8 end to TP4 while plugging in USB to start the ROM bootloader. Only needed for a blank board. |
