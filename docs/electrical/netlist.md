# uCap v1 netlist

Generated from `ucap/ucap.kicad_sch` by [`tools/make_netlist.py`](tools/make_netlist.py). Don't edit by hand; rerun the script after schematic changes.

Pins are written `Ref.pin (pin name)`. Unnamed nets are named here after their first two pins.

## Named nets

| Net | Pins |
| --- | --- |
| `GND` | C1.1, C2.1, C3.2, C4.1, C5.2, C6.1, C8.1, C9.1, C10.1, C11.1, C12.2, C13.2, C14.2, C15.1, C16.1, C17.1, C18.1, C19.1, C20.1, C21.1, C22.1, C23.1, C24.2, D2.2 (A2), H2.1, J1.A1 (GND), J1.A12 (GND), J1.B1 (GND), J1.B12 (GND), J1.SH (SHIELD), J2.2 (Pin_2), J3.1 (Pin_1), J4.1 (Pin_1), J5.1 (Pin_1), J6.1 (Pin_1), R1.2, R2.2, R4.1, R8.2, R9.2, R10.1, TP3.1, U1.49 (VSS), U2.2 (GND), U3.1 (GND) |
| `+3V3` | C1.2, C4.2, C6.2, C8.2, C10.2, C11.2, C16.2, C17.2, C18.2, C19.2, C20.2, C21.2, C22.2, C23.2, FB1.1, J3.2 (Pin_2), J4.2 (Pin_2), J5.2 (Pin_2), J6.2 (Pin_2), L1.2, R3.1, R7.1, R11.2, TP4.1, U1.23 (VDD), U1.35 (VDD), U1.48 (VDD) |
| `+3V3A` | C5.1, C9.2, C12.1, C13.1, C14.1, FB1.2, U1.20 (VREF+), U1.21 (VDDA) |
| `+5V` | C2.2, C3.1, C15.2, J1.A4 (VBUS), J1.A9 (VBUS), J1.B4 (VBUS), J1.B9 (VBUS), U2.5 (VBUS), U3.3 (VIN), U3.5 (EN) |
| `current_insert` | R5.1, U1.8 (PA0) |
| `scl0` | J3.4 (Pin_4), U1.38 (PA15) |
| `scl1` | J4.4 (Pin_4), U1.16 (PC4) |
| `scl2` | J5.4 (Pin_4), U1.30 (PA8) |
| `scl3` | J6.4 (Pin_4), U1.29 (PC6) |
| `sda0` | J3.3 (Pin_3), U1.47 (PB9) |
| `sda1` | J4.3 (Pin_3), U1.5 (PF0) |
| `sda2` | J5.3 (Pin_3), U1.40 (PC11) |
| `sda3` | J6.3 (Pin_3), U1.45 (PB7) |
| `sense` | R6.2, U1.9 (PA1) |
| `stat_led` | D1.2 (A), U1.13 (PA5) |
| `swclk` | J2.1 (Pin_1), U1.37 (PA14) |
| `swdio` | J2.3 (Pin_3), U1.36 (PA13) |
| `usb_d+` | U1.34 (PA12), U2.4 (I/O2) |
| `usb_d-` | U1.33 (PA11), U2.6 (I/O1) |
| `v_th` | R7.2, R8.1, U1.12 (PA4) |

## Unnamed nets

| Net | Pins |
| --- | --- |
| (C24.1–R11.1) | C24.1, R11.1, U1.7 (PG10) |
| (C7.1–L1.1) | C7.1, L1.1, U3.2 (SW) |
| (C7.2–U3.6) | C7.2, U3.6 (VBST) |
| (D1.1–R9.1) | D1.1 (K), R9.1 |
| (D2.1–H1.1) | D2.1 (A1), H1.1, R5.2, R6.1 |
| (J1.A5–R1.1) | J1.A5 (CC1), R1.1 |
| (J1.A6–J1.B6) | J1.A6 (D+), J1.B6 (D+), U2.3 (I/O2) |
| (J1.A7–J1.B7) | J1.A7 (D-), J1.B7 (D-), U2.1 (I/O1) |
| (J1.B5–R2.1) | J1.B5 (CC2), R2.1 |
| (R10.2–U1.46) | R10.2, U1.46 (PB8) |
| (R3.2–R4.2) | R3.2, R4.2, U3.4 (VFB) |

## U1 STM32G474CEU6 (QFN-48) pins

| Pin | Name | Net | Connects to |
| --- | --- | --- | --- |
| 1 | VBAT | no connect |  |
| 2 | PC13 | no connect |  |
| 3 | PC14 | no connect |  |
| 4 | PC15 | no connect |  |
| 5 | PF0 | sda1 | J4.3 |
| 6 | PF1 | no connect |  |
| 7 | PG10 | (C24.1–R11.1) | C24.1, R11.1 |
| 8 | PA0 | current_insert | R5.1 |
| 9 | PA1 | sense | R6.2 |
| 10 | PA2 | no connect |  |
| 11 | PA3 | no connect |  |
| 12 | PA4 | v_th | R7.2, R8.1 |
| 13 | PA5 | stat_led | D1.2 |
| 14 | PA6 | no connect |  |
| 15 | PA7 | no connect |  |
| 16 | PC4 | scl1 | J4.4 |
| 17 | PB0 | no connect |  |
| 18 | PB1 | no connect |  |
| 19 | PB2 | no connect |  |
| 20 | VREF+ | +3V3A | C5.1, C9.2, C12.1, C13.1, C14.1, FB1.2 |
| 21 | VDDA | +3V3A | C5.1, C9.2, C12.1, C13.1, C14.1, FB1.2 |
| 22 | PB10 | no connect |  |
| 23 | VDD | +3V3 | 24 pins (see net above) |
| 24 | PB11 | no connect |  |
| 25 | PB12 | no connect |  |
| 26 | PB13 | no connect |  |
| 27 | PB14 | no connect |  |
| 28 | PB15 | no connect |  |
| 29 | PC6 | scl3 | J6.4 |
| 30 | PA8 | scl2 | J5.4 |
| 31 | PA9 | no connect |  |
| 32 | PA10 | no connect |  |
| 33 | PA11 | usb_d- | U2.6 |
| 34 | PA12 | usb_d+ | U2.4 |
| 35 | VDD | +3V3 | 24 pins (see net above) |
| 36 | PA13 | swdio | J2.3 |
| 37 | PA14 | swclk | J2.1 |
| 38 | PA15 | scl0 | J3.4 |
| 39 | PC10 | no connect |  |
| 40 | PC11 | sda2 | J5.3 |
| 41 | PB3 | no connect |  |
| 42 | PB4 | no connect |  |
| 43 | PB5 | no connect |  |
| 44 | PB6 | no connect |  |
| 45 | PB7 | sda3 | J6.3 |
| 46 | PB8 | (R10.2–U1.46) | R10.2 |
| 47 | PB9 | sda0 | J3.3 |
| 48 | VDD | +3V3 | 24 pins (see net above) |
| 49 | VSS | GND | 44 pins (see net above) |

## Parts

| Ref | Value |
| --- | --- |
| C1 | 4u7 |
| C2 | 22u |
| C3 | 10u |
| C4 | 22u |
| C5 | 10n |
| C6 | 22u |
| C7 | 100n |
| C8 | 100n |
| C9 | 1u |
| C10 | 100n |
| C11 | 100n |
| C12 | 100n |
| C13 | 1u |
| C14 | 1u |
| C15 | 100n |
| C16 | 4u7 |
| C17 | 100n |
| C18 | 4u7 |
| C19 | 100n |
| C20 | 4u7 |
| C21 | 100n |
| C22 | 4u7 |
| C23 | 100n |
| C24 | 100n |
| D1 | STAT |
| D2 | SD05C-01FTG |
| FB1 | 600 @ 100MHz |
| H1 | MountingHole_Pad |
| H2 | MountingHole_Pad |
| J1 | USB_C_Receptacle_USB2.0_14P |
| J2 | Conn_01x03_Pin |
| J3 | Conn_01x04_Socket |
| J4 | Conn_01x04_Socket |
| J5 | Conn_01x04_Socket |
| J6 | Conn_01x04_Socket |
| L1 | 2u2 |
| R1 | 5k1 |
| R2 | 5k1 |
| R3 | 33.2k |
| R4 | 10k |
| R5 | 1M |
| R6 | 220 |
| R7 | 10k |
| R8 | 10k |
| R9 | 470 |
| R10 | 10k |
| R11 | 10k |
| TP3 | GND |
| TP4 | 3v3 |
| U1 | STM32G474CEUx |
| U2 | USBLC6-2SC6 |
| U3 | TPS563208 |
