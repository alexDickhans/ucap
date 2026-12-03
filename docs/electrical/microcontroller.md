# Microcontroller: STM32G474CEU6

U1 is an STM32G474CEU6 (LCSC C1235412): Arm Cortex-M4F with FPU, up to
170 MHz, 512 KB flash, 128 KB SRAM, QFN-48 7 × 7 mm with an exposed pad. The
schematic note gives the reasons for this part: built-in USB, a lot of RAM,
and on-chip comparators for the capacitance measurement.

This page covers how the board wires the chip and how the firmware sets it
up. Register names follow ST's reference manual RM0440.

## Pin map

All 48 pins plus the exposed pad. Pins marked "no connect" have no trace on
the board. The full net list, including what else is on each net, is in
[netlist.md](netlist.md).

| Pin | Name | Net | Use | Peripheral / mode |
| --- | --- | --- | --- | --- |
| 1 | VBAT | — | Not connected | |
| 2 | PC13 | — | Free | |
| 3 | PC14 | — | Free | |
| 4 | PC15 | — | Free | |
| 5 | PF0 | `sda1` | J4 "I2C 1" SDA | I2C2_SDA, AF open-drain |
| 6 | PF1 | — | Free | |
| 7 | PG10 | NRST | Reset. R11 10 kΩ to +3V3, C24 100 nF to GND | NRST (default function) |
| 8 | PA0 | `current_insert` | Capacitance charge drive through R5 1 MΩ | GPIO push-pull, very high speed |
| 9 | PA1 | `sense` | Sense node through R6 220 Ω | COMP1_INP (analog); ADC1_IN2 for diagnostics |
| 10 | PA2 | — | Free | |
| 11 | PA3 | — | Free | |
| 12 | PA4 | `v_th` | Threshold from R7/R8 | COMP1_INM (analog); ADC2_IN17 for diagnostics |
| 13 | PA5 | `stat_led` | D1 STAT anode (high = on) | GPIO push-pull |
| 14 | PA6 | — | Free | |
| 15 | PA7 | — | Free | |
| 16 | PC4 | `scl1` | J4 "I2C 1" SCL | I2C2_SCL |
| 17 | PB0 | — | Free | |
| 18 | PB1 | — | Free | |
| 19 | PB2 | — | Free | |
| 20 | VREF+ | +3V3A | ADC/DAC reference | |
| 21 | VDDA | +3V3A | Analog supply (ADC, COMP) | |
| 22 | PB10 | — | Free | |
| 23 | VDD | +3V3 | Digital supply | |
| 24 | PB11 | — | Free | |
| 25 | PB12 | — | Free | |
| 26 | PB13 | — | Free | |
| 27 | PB14 | — | Free | |
| 28 | PB15 | — | Free | |
| 29 | PC6 | `scl3` | J6 "I2C 3" SCL | I2C4_SCL |
| 30 | PA8 | `scl2` | J5 "I2C 2" SCL | I2C3_SCL |
| 31 | PA9 | — | Free | |
| 32 | PA10 | — | Free | |
| 33 | PA11 | `usb_d-` | USB D− via U2 | USB FS DM |
| 34 | PA12 | `usb_d+` | USB D+ via U2 | USB FS DP |
| 35 | VDD | +3V3 | Digital supply | |
| 36 | PA13 | `swdio` | J2 pin 3 | SWDIO (default after reset) |
| 37 | PA14 | `swclk` | J2 pin 1 | SWCLK (default after reset) |
| 38 | PA15 | `scl0` | J3 "I2C 0" SCL | I2C1_SCL |
| 39 | PC10 | — | Free | |
| 40 | PC11 | `sda2` | J5 "I2C 2" SDA | I2C3_SDA |
| 41 | PB3 | — | Free | |
| 42 | PB4 | — | Free | |
| 43 | PB5 | — | Free | |
| 44 | PB6 | — | Free | |
| 45 | PB7 | `sda3` | J6 "I2C 3" SDA | I2C4_SDA (AF3; `PB7_ALT1` in STM32duino) |
| 46 | PB8 | BOOT0 | R10 10 kΩ to GND | BOOT0 at reset, then GPIO (unused) |
| 47 | PB9 | `sda0` | J3 "I2C 0" SDA | I2C1_SDA |
| 48 | VDD | +3V3 | Digital supply | |
| 49 | EP | GND | Exposed pad, ground | VSS |

**PB7 needs the alternate pin name.** STM32duino's first pinmap entry for
PB7 as SDA is I2C1 (AF4). Bus 3 uses I2C4 (AF3), which is `PB7_ALT1`. With
plain `PB7` the SDA and SCL pins resolve to different peripherals and bus 3
stays dead. `firmware/include/board_pins.h` uses `PB7_ALT1`.

The free pins (PA2, PA3, PA6, PA7, PA9, PA10, PB0–PB6, PB10–PB15,
PC10, PC13–PC15, PF1) have no pads. A new feature that needs them needs a
board revision.

## Clocks

There is no crystal on the board. Everything runs from the internal RC
oscillators.

```
HSI16 (16 MHz RC) ──► PLL ──► SYSCLK 150 MHz ──► AHB 150 MHz ──► APB1, APB2
                                                     │
                                                     └──► TIM2 kernel clock 150 MHz

HSI48 (48 MHz RC) ──► USB FS     (trimmed continuously by CRS from USB SOF packets)
```

- The firmware uses PlatformIO's `weact_g474ceu6` board with the variant's
  **generic** clock files (`board_build.variant_h = variant_generic.h`,
  `-DARDUINO_GENERIC_G474CEUX`). The WeAct files configure an HSE crystal,
  which uCap doesn't have, and the firmware hangs at boot with them.
- `cap_test` prints `SystemCoreClock_Hz=150000000` and `TIM2_Hz=150000000`
  at boot, which confirms the setup on hardware.
- The G474 can run at 170 MHz. The firmware stays at the generic setup's
  150 MHz. `cap_sense.cpp` reads the TIM2 clock from RCC at start-up (PCLK1,
  doubled if the APB1 prescaler divides), so the capacitance conversion
  follows any clock change.
- HSI16 is factory-trimmed to about ±1 %. Its error is a direct gain error
  on the capacitance (see [capacitance.md](capacitance.md#absolute-accuracy-versus-resolution)).
- USB needs 48 MHz within ±0.25 %. HSI48 alone is not that accurate, so the
  Clock Recovery System (CRS) trims it against the 1 kHz start-of-frame
  packets from the host.

## Peripherals used

| Peripheral | Pins | Configured by | Settings | Purpose |
| --- | --- | --- | --- | --- |
| COMP1 | PA1 (INP), PA4 (INM) | `cap_sense.cpp`, registers | INPSEL = PA1, INMSEL = 0110 (PA4), HYST = 20 mV, non-inverted | Detects the sense node crossing v_th |
| TIM2 (32-bit) | internal | `cap_sense.cpp`, registers | PSC = 0, ARR = 0xFFFFFFFF, CH1 input capture, TISEL TI1 = COMP1_OUT, IC1F = 3, rising edge | Hardware timestamp of the trip |
| EXTI line 21 | internal | `cap_sense.cpp` | Rising edge, unmasked | COMP1 output interrupt |
| GPIOA PA0 | PA0 | `cap_sense.cpp` | Output push-pull, very high speed, no pull | Charge/discharge drive |
| ADC1, ADC2 | PA1, PA4 | `adc_diag.cpp`, Arduino `analogRead` | 12-bit | Diagnostic reads of sense and v_th |
| I2C1–I2C4 | see pin map | `bus_i2c.cpp`, STM32duino `TwoWire` | 400 kHz, one per socket | Qwiic sensors |
| USB FS device | PA11, PA12 | STM32duino USB CDC | VID 0x0483, PID 0x5740, product "uCap" | Telemetry and commands |
| DMA1 channel 1 | — | `dma_copy.cpp`, registers | Memory to memory, 32-bit | Copies ToF frame buffers; falls back to `memcpy` |
| GPIOA PA5 | PA5 | `stat_led.cpp` | Output push-pull | STAT LED |
| SysTick | — | Arduino core | 1 ms | `millis()`, `micros()`, `delay()` |
| SYSCFG | — | `bootloader.cpp` | Memory remap to system flash | Jump into the ROM DFU bootloader |

The capacitance blocks are set up with direct register writes, not HAL
calls, so the exact bit settings are visible in one file. The rest goes
through the STM32duino core.

### COMP1 and TIM2 detail

```
PA1 ──► COMP1 INP ┐
                  ├─ COMP1_OUT ──► TIM2 TI1 (TISEL=1) ──► IC1 filter (8 × f_TIM) ──► CCR1 capture
PA4 ──► COMP1 INM ┘       │
                          └──────► EXTI 21 (rising) ──► COMP1_2_3_IRQHandler
```

| Register | Field | Value | Meaning |
| --- | --- | --- | --- |
| COMP1_CSR | EN | 1 | Enabled |
| | INMSEL | 0110 | Inverting input = PA4 |
| | INPSEL | 0 | Non-inverting input = PA1 |
| | HYST | 2 | 20 mV (0–7 = 0–70 mV) |
| | POLARITY | 0 | Output high when PA1 > PA4 |
| TIM2_PSC | | 0 | Count at the full timer clock |
| TIM2_ARR | | 0xFFFFFFFF | Full 32-bit range |
| TIM2_TISEL | TI1SEL | 0001 | TI1 = COMP1_OUT |
| TIM2_CCMR1 | CC1S | 01 | CH1 is input capture from TI1 |
| | IC1F | 0011 | Filter: 8 samples at f_CK_INT |
| | IC1PSC | 00 | Capture every edge |
| TIM2_CCER | CC1P/CC1NP | 0/0 | Rising edge |
| | CC1E | toggled | Enabled only while a measurement is armed |
| EXTI | IMR1/RTSR1 bit 21 | 1 | COMP1 rising-edge interrupt |
| NVIC | COMP1_2_3_IRQn | priority 0 | Highest, above USB and SysTick |

How these produce a capacitance value, and what limits its resolution, is
in [capacitance.md](capacitance.md).

### I2C buses

| Firmware bus | Socket | STM32 peripheral | SDA | SCL | Default device |
| --- | --- | --- | --- | --- | --- |
| 0 | J3 "I2C 0" | I2C1 | PB9 | PA15 | LIS3MDL magnetometer, 0x1C |
| 1 | J4 "I2C 1" | I2C2 | PF0 | PC4 | VL53L5CX #0, 0x29 |
| 2 | J5 "I2C 2" | I2C3 | PC11 | PA8 | VL53L5CX #1, 0x29 |
| 3 | J6 "I2C 3" | I2C4 | PB7 | PC6 | VL53L5CX #2, 0x29 |

All four run at 400 kHz. The sockets are identical; which device goes where
is firmware policy (`BUS_*` in `firmware/include/board_pins.h`). The board
has no I2C pull-ups, so each bus relies on the pull-ups on the attached
module (the Adafruit and SparkFun Qwiic boards have them). An empty socket
has floating lines, and a transaction on it waits out the core's ~100 ms
timeout, which is why the firmware never polls a sensor that wasn't found at
boot.

### USB

Full-speed device on PA11/PA12, CDC ACM class through the STM32duino core.
The G474 has the D+ pull-up built in (`USB_BCDR.DPPU`), so the board needs
no external resistor. It enumerates as `/dev/ttyACM*` (Linux) or
`/dev/cu.usbmodem*` (macOS). The baud rate is ignored. The firmware's
non-blocking transmit path (`usb_line.cpp`) is described in
[interfaces.md](interfaces.md#usb).

## Interrupts

| Source | Priority | Handler | Work done |
| --- | --- | --- | --- |
| COMP1 (EXTI 21) | 0 | `COMP1_2_3_IRQHandler` in `cap_sense.cpp` | Stop charging, disable CC1, read CCR1 and status flags |
| USB FS | core default | STM32duino | CDC transfers |
| I2C1–I2C4 | core default | STM32duino | Wire transfers |
| SysTick | core default | Arduino core | Millisecond tick |

The COMP1 handler is short and runs at the highest priority, but the timing
itself never depends on it: CCR1 is latched by hardware before the handler
runs.

## Memory map

| Region | Address | Notes |
| --- | --- | --- |
| Flash | 0x0800 0000, 512 KB | Application, flashed by DFU at this address |
| SRAM | 0x2000 0000, 128 KB total (including CCM SRAM) | |
| System memory | 0x1FFF 0000 | ST ROM bootloader (USB DFU, also USART/I2C/SPI/FDCAN) |

## Reset and boot

- **NRST (PG10, pin 7).** R11 (10 kΩ) pulls it up and C24 (100 nF) holds it
  low briefly at power-up. There is no reset button and J2 has no reset
  pin, so a debugger can only reset the chip through software (SYSRESETREQ).
- **BOOT0 (PB8, pin 46).** R10 (10 kΩ) holds it low, so the chip boots from
  flash. Pulled high at reset, the chip starts the ROM bootloader, which
  enumerates as USB DFU device `0483:df11`. With the factory option bytes
  (nSWBOOT0 = 1) the pin is honoured.
- **Software entry to DFU.** The firmware jumps to the ROM bootloader when it
  receives the byte `B` on the USB serial port (`bootloader.cpp`): it drops
  the D+ pull-up so the host sees a disconnect, stops SysTick and every NVIC
  line, resets the clocks to HSI16 (`HAL_RCC_DeInit`), lights the STAT LED,
  remaps system memory to address 0, loads the ROM's stack pointer and
  jumps to its reset vector. `tools/flash.sh` uses this, so normal reflashing
  needs no jumper. Every firmware image must keep calling
  `bootloader_poll_serial()` from `loop()`.
- **First flash** of a blank chip needs BOOT0 held high by hand: with USB
  unplugged, bridge the PB8 end of R10 to the 3v3 pad TP4, plug in, release.
  Steps and troubleshooting are in `AGENTS.md`.

## Firmware structure

The firmware is a single Arduino superloop with one interrupt doing real
work (COMP1). Three PlatformIO environments share the drivers:

| Env | Sources | What it does |
| --- | --- | --- |
| `ucap` | everything except `cap_test_main.cpp` | Full sensor firmware: capacitance, ADC diagnostics, LIS3MDL, up to three VL53L5CX |
| `cap_test` | `cap_sense`, `adc_diag`, `stat_led`, `bootloader`, `usb_line`, `cap_test_main` | Comparator bring-up, 32-sample batches, live hysteresis/filter commands |
| `ucap_sim` | as `ucap`, plus `sim_sensors` | Fake magnetometer and ToF, real capacitance. Every line starts `SIM=` |

| File | Job |
| --- | --- |
| `include/board_pins.h` | Every pin, R5's value, bus-to-sensor mapping |
| `src/cap_sense.cpp` | COMP1 + TIM2 measurement (register level) |
| `src/adc_diag.cpp` | ADC reads of sense and v_th |
| `src/bus_i2c.cpp` | The four `TwoWire` instances |
| `src/lis3mdl.cpp` | Magnetometer driver: ±16 gauss, 80 Hz, ultra-high-performance mode |
| `src/tof_vl53l5cx.cpp` | VL53L5CX bank: 4×4 zones at 60 Hz via the SparkFun library |
| `src/dma_copy.cpp` | DMA1 memory-to-memory copy |
| `src/usb_line.cpp` | Non-blocking line output over USB CDC, stall watchdog |
| `src/stat_led.cpp` | Non-blocking LED patterns |
| `src/bootloader.cpp` | `B` command and jump to the ROM DFU loader |
| `src/main.cpp` | `setup()` and `loop()` for `ucap` / `ucap_sim` |

### Boot sequence (`ucap`)

1. STAT LED on (solid while `setup()` runs).
2. Start USB CDC; wait up to 2 s for the host to enumerate it.
3. Print the banner and pin summary.
4. `cap_sense_init()`: PA0 low, PA1/PA4 analog, TIM2, COMP1, EXTI, NVIC.
5. `adc_diag_init()`, `dma_copy_init()`.
6. Start the four I2C buses at 400 kHz. Probe the LIS3MDL (WHO_AM_I = 0x3D)
   and up to three VL53L5CX; queue one LED blink per sensor found.
7. STAT LED off, then play the queued blinks.

### Main loop (`ucap`)

Each pass:

1. Check for the `B` byte (DFU), service the USB transmit queue, watch DTR
   for host connect/disconnect, advance the LED pattern.
2. Take one capacitance sample and add it to the running mean.
3. Read the ADC diagnostics.
4. Read the magnetometer (with back-off if it stops answering).
5. Poll each VL53L5CX; for each new frame send a `TOF<n>` line.
6. Every 200 ms send a telemetry line with the capacitance mean, counts and
   spread, ADC voltages, magnetometer, ToF centre distances, USB counters,
   and `loop_max_us`, the slowest pass since the last line.

The slowest pass is about 4 ms with one ToF sensor attached; the ToF frame
read (~2.9 ms per 4×4 frame at 400 kHz) blocks the loop, and with three sensors
at 60 Hz about half of each 16.7 ms frame period goes to I2C. `loop_max_us`
shows anything blocking, such as an I2C timeout (~100 ms).

The line formats are documented in `ros2/ucap_sensor/README.md` and parsed
by `ros2/ucap_sensor/ucap_sensor/serial_parser.py`.
