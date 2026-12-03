# uCap v1 electrical and microcontroller reference

How the uCap v1 board is wired, what each circuit does, how the STM32G474
is set up, and how the capacitance measurement gets its resolution. The
connections come from `ucap/ucap.kicad_sch` (see [netlist.md](netlist.md)),
the part values from `ucap/production/ucap-bom.csv`, and the chip setup from
`firmware/`.

| File | What it covers |
| --- | --- |
| [capacitance.md](capacitance.md) | The sense circuit, the COMP1 + TIM2 measurement, and **how the resolution works**: LSB, noise, averaging, range, accuracy |
| [microcontroller.md](microcontroller.md) | STM32G474 pin map, clocks, every peripheral the firmware uses, interrupts, memory, boot and reset, firmware structure |
| [power.md](power.md) | USB 5 V input, TPS563208 buck, the 3.3 V and analog rails, decoupling, power budget |
| [interfaces.md](interfaces.md) | USB-C, the four Qwiic I2C buses, SWD, the STAT LED, ESD protection |
| [netlist.md](netlist.md) | Every net, every U1 pin, every part (generated) |
| [tools/make_netlist.py](tools/make_netlist.py) | Regenerates `netlist.md` from the schematic (standard library only) |

Mechanical drawings and enclosure notes are in
[`../mechanical/`](../mechanical/README.md). The firmware build and flash
steps are in [`../../firmware/README.md`](../../firmware/README.md).

## Block diagram

```
                       +5V (VBUS)                 +3V3                     +3V3A
 USB-C J1 ──VBUS──┬───────────────► U3 TPS563208 ──► L1 2.2 µH ──┬──► FB1 ferrite ──► VDDA, VREF+
   CC1,CC2 ─ 5.1k │                  buck, EN = VIN              │
   D+,D− ───► U2 USBLC6 ──► PA12, PA11 (USB FS)                  ├──► U1 VDD ×3
                                                                 ├──► J3–J6 pin 2 (Qwiic 3.3 V)
                                                                 └──► R7/R8 divider ──► PA4 v_th

            ┌───────────────────── U1 STM32G474CEU6 ─────────────────────┐
            │  USB FS device (CDC)        PA11/PA12  ◄── J1               │
            │  COMP1 + TIM2 capacitance   PA0 ──R5 1M──┬── H1 sense pad   │
            │                             PA1 ◄─R6 220─┘   D2 TVS to GND  │
            │                             PA4 ◄── v_th (VDD/2)            │
            │  I2C1  PB9/PA15  ── J3 "I2C 0" (LIS3MDL)                    │
            │  I2C2  PF0/PC4   ── J4 "I2C 1" (VL53L5CX #0)                │
            │  I2C3  PC11/PA8  ── J5 "I2C 2" (VL53L5CX #1)                │
            │  I2C4  PB7/PC6   ── J6 "I2C 3" (VL53L5CX #2)                │
            │  SWD   PA13/PA14 ── J2                                      │
            │  GPIO  PA5 ── D1 STAT LED                                   │
            │  NRST  PG10 ── R11 10k pull-up, C24 100n                    │
            │  BOOT0 PB8  ── R10 10k pull-down                            │
            └─────────────────────────────────────────────────────────────┘
```

## Key numbers

| | |
| --- | --- |
| Input | USB-C VBUS, 5 V. The only power input |
| Main rail | +3V3, 3.318 V nominal (0.768 V × (1 + 33.2k/10k)), TPS563208 buck |
| Analog rail | +3V3A = +3V3 through FB1 (600 Ω at 100 MHz). Feeds VDDA and VREF+ |
| MCU | STM32G474CEU6, Cortex-M4F, QFN-48, run at 150 MHz from the internal HSI16 oscillator. No crystal |
| USB | Full-speed device, CDC serial, 48 MHz from HSI48 trimmed by CRS |
| Capacitance input | H1 pad, charged through 1 MΩ, timed to VDD/2 by COMP1 into a 32-bit TIM2 capture |
| Capacitance LSB | 9.62 fF per 6.67 ns timer tick, at any capacitance |
| Measured noise | ~189 fF per sample, ~28 fF per 200 ms report (about 96 samples averaged) at a ~113 pF baseline |
| Range | ~0.1 pF to 72 nF (50 ms timeout) |
| I2C | Four independent buses at 400 kHz, one per socket. No pull-ups on uCap (the modules carry them) |
| Debug | SWD on J2 (no reset line), USB DFU through the ROM bootloader |

## Design choices worth knowing

- **One rail for drive and threshold.** PA0 charges the sense node to VDD,
  and R7/R8 set the threshold at VDD/2 from the same +3V3 rail. The trip time
  is then `R·C·ln 2` whatever the supply voltage is. See
  [capacitance.md](capacitance.md#why-the-supply-voltage-cancels).
- **Hardware timestamp.** COMP1's output goes straight into TIM2's
  input-capture unit inside the chip, so the count does not depend on
  interrupt latency. The interrupt only stops the charge and collects the
  count.
- **Buck, not LDO.** The schematic's power budget is 550 mA peak at 3.3 V
  (MCU plus three ToF imagers ranging plus the magnetometer). An LDO from 5 V
  would dissipate ~0.94 W; the buck dissipates ~150 mW. See
  [power.md](power.md).
- **One I2C peripheral per socket.** The four Qwiic sockets go to four
  separate STM32 I2C controllers, so identical modules at the same address
  (the VL53L5CX is fixed at 0x29) can be used without address changes or a
  mux, and a stuck bus doesn't block the others.
- **No crystal.** The clock comes from HSI16 through the PLL; USB uses HSI48
  locked to the host's start-of-frame packets by CRS. The firmware must not
  use a board definition that expects an HSE crystal (see `AGENTS.md`).

## Regenerating the netlist

After changing the schematic:

```bash
python3 docs/electrical/tools/make_netlist.py
```

This rewrites `netlist.md`. It reads the schematic directly and needs no
KiCad install. If the netlist looks wrong after a schematic edit (for
example a pin that should be connected shows as `unconnected`), check the
result against KiCad's own netlist export.
