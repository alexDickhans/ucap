# Designing an enclosure or mount

Things to account for when building a case, bracket or mount for uCap v1.
Positions are in the [coordinate system](README.md#coordinate-system), and
exact numbers are in [dimensions.md](dimensions.md).

## Envelope

| Direction | Room the board needs |
| --- | --- |
| Footprint | 24.89 × 24.38 mm, R2.0 corners. Add clearance for your fit (0.2–0.3 mm per side is a common starting point for a 3D-printed pocket). |
| USB edge (+Y) | J1's lip sits 0.67 mm past the edge, and the plug enters here. See [USB-C opening](#usb-c-opening). |
| Above the board | 4.32 mm for the JST SH sockets, **plus the plugged-in cables** (estimated ~10 mm more: see [Cables](#cables)). |
| Board | 1.6 mm. |
| Below the board | 4.32 mm for J2 (SWD socket). Without J2, the tallest bottom part is L1 at 2.00 mm. Everything else is ≤ 1.55 mm. |

The parts alone need **10.24 mm** of height (4.32 + 1.6 + 4.32). A lid that
also covers the JST cables needs far more. Plan where the cables go first.

## Mounting

- Two Ø2.2 mm plated holes for **M2** screws, both near the −Y edge at
  (15.49, 2.79) and (22.10, 2.79), 6.60 mm apart. There are no holes on the
  USB side, so support or clamp that end another way: a ledge under the edge
  near J1, a slot, or a snap feature. Otherwise plugging in USB-C levers the
  board around the two screws.
- **H1 (the right-hand hole) is the capacitance sense electrode, not
  ground.** Its pad is copper on the sense net. A metal screw or standoff in
  H1 becomes part of the electrode and adds its capacitance to every reading,
  and grounding it shorts the measurement. Use nylon hardware in H1, or make
  the screw the intended electrode on purpose
  (see [sensors.md](sensors.md#capacitance-electrode-h1)).
- **H2 is ground.** A metal screw into a grounded chassis is fine there.
- Standoff height under the board: at least 4.32 mm to clear J2, plus room
  for the SWD cable if you'll use it. If J2 stays unused, about 2.5 mm clears
  L1 with a margin.
- Keep fasteners and ribs off the bottom-side parts. Their courtyards are in
  the [bottom view](README.md#drawings).

## USB-C opening

- J1 is a top-side receptacle, centred at X = 5.88 mm, opening through the
  +Y edge.
- Leave room for the plug's overmold, not just the receptacle mouth. USB
  Type-C plugs can be up to 12.35 × 6.5 mm around the connector (dashed zone
  in the [top view](img/top.svg)). A wall thicker than about 1 mm in front of
  the receptacle needs a pocket so the plug fully seats.
- Receptacle height isn't modelled (no KiCad model for the Molex
  105450-0101). About 3.2 mm is typical for a top-mount USB-C receptacle.
  Check Molex's drawing before cutting a tight opening.
- USB-C is the board's only power input. It must stay reachable whenever the
  board is in use.

## Cables

- **J3–J6 are vertical** JST SH sockets on the top. Qwiic / STEMMA QT cables
  plug in from **above** and leave upward, then bend. The ~10 mm zone in the
  [side view](img/side.svg) is an estimate for plug + bend. Measure it with
  the cables you'll use, since cable stiffness and length vary.
- Route cables toward the sensors' final positions, and avoid tight bends
  right at the plug.
- Add strain relief (a clip, slot or tie point) so a tug on a cable doesn't
  pull the socket.
- **J2 (SWD) is vertical on the bottom.** It's only needed for debugging,
  since normal flashing uses USB. Leave it reachable only if you plan to
  debug inside the case.

## Access openings worth considering

| Feature | Where | Why |
| --- | --- | --- |
| STAT LED D1 | Top, centred at (9.96, 12.32) | Shows power-up, USB host connect and DFU mode. A light pipe or window above it keeps that visible. |
| BOOT0 spot: R10 + TP4 | Bottom, R10 at (1.32, 6.15), TP4 (3.3 V) at (3.68, 5.84) | Only for the first flash of a blank board (bridge PB8 at R10 to TP4 while plugging in USB). Firmware updates normally go over USB with no jumper, so a sealed case is fine once a board is flashed. |
| SWD J2 | Bottom, centred at (18.03, 20.07) | Debug only. |
| Test pads TP3 (GND), TP4 (3.3 V) | Bottom | Probing during bring-up. |

## Other notes

- Heat: the board is a small buck regulator, MCU and sensors, with no
  heatsinking. Normal enclosure ventilation is enough.
- Labels: the four I2C sockets look identical. Mark which one is J3
  (magnetometer) and J4–J6 (ToF 0–2) on the case. The firmware assigns
  sensors by socket, and a ToF in J3 won't be detected.
