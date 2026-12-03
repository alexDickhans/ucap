# Power

USB VBUS (5 V) is the only power input. A buck converter makes the 3.3 V
rail for everything on the board and for the four Qwiic sockets; a ferrite
bead splits off a quieter analog rail for the MCU's ADC and comparators.

Source: schematic sheets **USB C Power+Data** and **Power Regulation
(Buck)**, and the BOM.

## Rails

| Rail | Voltage | Made by | Feeds |
| --- | --- | --- | --- |
| `+5V` | USB VBUS, nominally 5 V | J1 VBUS pins A4, A9, B4, B9 | U3 VIN and EN, U2 VBUS reference |
| `+3V3` | 3.318 V nominal | U3 TPS563208 + L1 | U1 VDD (pins 23, 35, 48), J3–J6 pin 2, R7 (threshold divider), R11 (reset pull-up), TP4, FB1 |
| `+3V3A` | same as +3V3 at DC | FB1 ferrite from +3V3 | U1 VDDA (pin 21) and VREF+ (pin 20) |
| `GND` | 0 V | | One ground net. USB shield, H2, TP3 and the U1 exposed pad are all on it |

There is no battery input, no charger, no reverse-polarity diode and no
load switch. U1 VBAT (pin 1) is not connected, so the RTC backup domain
runs from VDD.

## Buck converter (U3, TPS563208)

```
 +5V ──┬──────────────── VIN (3)          SW (2) ──┬── L1 2.2 µH ──┬── +3V3
       │                 EN  (5) ── tied to VIN    │               │
      C2 22µ  C3 10µ  C15 100n                  C7 100n        C4 22µ  C6 22µ
       │                 VBST (6) ─────────────────┘               │
      GND                GND (1)                                   R3 33.2k
                                                                   │
                         VFB (4) ──────────────────────────────────┤
                                                                   R4 10k
                                                                   │
                                                                  GND
```

| Part | Value | Job |
| --- | --- | --- |
| U3 | TPS563208DDCR, TSOT-23-6 (on a SOT-23-6 land) | 3 A synchronous buck |
| L1 | 2.2 µH, Sunlord WPN4020H2R2MT, 4 × 4 mm | Output inductor |
| C2 | 22 µF 1206 | Input bulk |
| C3 | 10 µF 0805 | Input |
| C15 | 100 nF 0402 | Input high-frequency |
| C7 | 100 nF | Bootstrap, SW to VBST (powers the high-side gate drive) |
| C4, C6 | 22 µF 0805 each | Output |
| R3, R4 | 33.2 kΩ, 10 kΩ | Feedback divider |

Output voltage: `V_OUT = V_REF × (1 + R3/R4) = 0.768 V × (1 + 33.2/10) =
3.318 V`.

EN is tied to VIN, so the converter starts whenever VBUS is present. The
schematic's power budget is why it is a buck and not an LDO:

| Load (peak, while ranging) | Current at 3.3 V |
| --- | --- |
| STM32G474 | 150 mA |
| VL53L5CX ToF imager × 3 | 130 mA each, 390 mA |
| LIS3MDL magnetometer | < 10 mA |
| **Total** | **550 mA** |

| | LDO from 5 V | Buck at ~92 % |
| --- | --- | --- |
| Dissipated | (5 − 3.3) V × 550 mA = 0.94 W | 3.3 V × 550 mA × (1/0.92 − 1) ≈ 150 mW |
| VBUS current | 550 mA | 3.3 × 0.55 / (5 × 0.92) ≈ 394 mA |

394 mA is under the 500 mA a USB 2.0 port supplies by default. These are
the schematic's design estimates, not measurements.

## Analog rail (FB1, +3V3A)

FB1 is a ferrite bead (Sunlord GZ1608D601TF, 600 Ω at 100 MHz, 0603), not a
wound inductor. It passes DC and blocks high-frequency switching noise from
the digital rail. Behind it:

| Part | Value |
| --- | --- |
| C9 | 1 µF |
| C13, C14 | 1 µF each |
| C12 | 100 nF |
| C5 | 10 nF |

VDDA powers the ADCs and the comparators; VREF+ is the ADC full-scale
reference, so ADC readings are relative to +3V3A (about 3.318 V; the
firmware assumes 3.3 V).

Note that the capacitance threshold v_th is divided from **+3V3**, not
+3V3A, on purpose: the PA0 drive also comes from +3V3 (VDD), and having the
drive and the threshold on the same rail is what makes the measurement
independent of the supply voltage. See
[capacitance.md](capacitance.md#why-the-supply-voltage-cancels).

## Decoupling

| Where | Parts |
| --- | --- |
| U1 VDD pins | C8, C10, C11 (100 nF each; the schematic note asks for one per VDD pin), C1 (4.7 µF bulk near the chip) |
| U1 VDDA / VREF+ | C5, C9, C12, C13, C14 (above) |
| Each Qwiic socket, pin 2 to GND | 4.7 µF + 100 nF: C16/C17, C18/C19, C20/C21, C22/C23 |
| Buck input / output | C2, C3, C15 / C4, C6 |
| NRST | C24 100 nF |

The schematic note asks for 10 µF bulk per connector; the board uses
4.7 µF. The per-socket capacitors are there so a ToF imager's ranging
current pulses don't brown out the board through the cable.

## Limits and cautions

- **Do not power the board from the Qwiic sockets.** Pin 2 of J3–J6 is the
  buck's output. Feeding 3.3 V into it back-drives the buck's output stage
  and the decoupling, with no protection.
- **The host must supply 5 V.** R1 and R2 (5.1 kΩ on CC1 and CC2) mark the
  board as a USB sink; a USB-C source then turns VBUS on. A USB-A port
  through an A-to-C cable supplies VBUS without looking at CC, which also
  works.
- **Load on the Qwiic sockets** comes out of the same 3.3 V rail. Three ToF
  imagers plus a magnetometer is the design case. Adding heavier modules
  can exceed the USB budget.
- **Check the rail at TP4** (3v3) against TP3 (GND): about 3.3 V. A board
  that doesn't enumerate at all and shows no 3.3 V here has a power fault,
  not a firmware fault.
