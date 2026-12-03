# Firmware reference

PlatformIO + Arduino (STM32duino core) firmware for the STM32G474CEU6 (U1).
Source lives in `firmware/`. The capacitance measurement has its own page,
[capacitance.md](capacitance.md); the wire format is in
[protocol.md](protocol.md).

## Toolchain and board definition

`platformio.ini` defines a shared `[ucap_common]` section and three
environments.

| Setting | Value | Why |
| --- | --- | --- |
| `platform` / `framework` | `ststm32` / `arduino` | STM32duino core |
| `board` | `weact_g474ceu6` | PlatformIO has no generic G474CE board; this one has the same chip and variant folder |
| `board_build.variant_h` | `variant_generic.h` | use the variant's generic clock setup (HSI16 → PLL → 150 MHz, USB from HSI48 + CRS). The WeAct setup needs an HSE crystal and hangs on uCap |
| `build_unflags` / `-D ARDUINO_GENERIC_G474CEUX` | swap the board macro | selects the generic variant code |
| `board_build.f_cpu` | `150000000L` | matches the generic clock tree |
| `board_build.usb_product` | `"uCap"` | the host may still show "WEACT_G474CE CDC"; that name is cosmetic |
| `-D PIO_FRAMEWORK_ARDUINO_ENABLE_CDC -D USBCON` | USB CDC as `Serial` | |
| `-D USBD_VID=0x0483 -D USBD_PID=0x5740` | ST's VCP IDs | |
| `-D HAL_COMP_MODULE_ENABLED` | COMP HAL | ADC and DMA HAL are already enabled by the core; defining them again only warns |
| `-D VL53L5CX_DISABLE_*` | six output types off | only distance, target status and target count are read, ~0.1 KB per 4×4 frame instead of up to ~1.4 KB |
| `upload_protocol` | `dfu` | `pio run -t upload` uses dfu-util; `tools/flash.sh` is the usual path |
| `debug_tool` | `stlink` | for a Pico `debugprobe` on J2, override with `debug_tool = cmsis-dap` |
| `monitor_speed` | `115200` | CDC ignores the baud rate; kept for tools that require one |

Do not use `genericSTM32G474RE`; it does not exist in PlatformIO.

## Build environments

| Env | Sources | Libraries | Purpose |
| --- | --- | --- | --- |
| `ucap` | everything except `cap_test_main.cpp` | SparkFun VL53L5CX ^1.0.3 | full sensor firmware |
| `ucap_sim` | as `ucap`, plus `-D UCAP_SIMULATE_SENSORS=1` | same | fake magnetometer and ToF, real capacitance |
| `cap_test` | `cap_sense`, `adc_diag`, `stat_led`, `bootloader`, `usb_line`, `cap_test_main` | none | comparator bring-up, tuning commands |

```bash
cd firmware
pio run                 # all environments
pio run -e ucap         # one environment
pio run -e ucap -t clean
```

## Pin map (`include/board_pins.h`)

| Constant | Pin | Function |
| --- | --- | --- |
| `PIN_CURRENT_INSERT` | PA0 | charge/discharge drive through R5 (1 MΩ) to H1 |
| `PIN_SENSE` | PA1 | `COMP1_INP`; also `ADC1_IN2` |
| `PIN_V_TH` | PA4 | `COMP1_INM` from the R7/R8 divider (≈ 1.65 V); also `ADC2_IN17` |
| `PIN_STAT_LED` | PA5 | D1, high = on |
| `PIN_USB_DM` / `PIN_USB_DP` | PA11 / PA12 | USB FS |
| `PIN_SWDIO` / `PIN_SWCLK` | PA13 / PA14 | SWD on J2 |
| `PIN_I2C0_SDA` / `_SCL` | PB9 / PA15 | J3, peripheral I2C1 |
| `PIN_I2C1_SDA` / `_SCL` | PF0 / PC4 | J4, peripheral I2C2 |
| `PIN_I2C2_SDA` / `_SCL` | PC11 / PA8 | J5, peripheral I2C3 |
| `PIN_I2C3_SDA` / `_SCL` | `PB7_ALT1` / PC6 | J6, peripheral I2C4 |

`PB7_ALT1` matters: PB7's first pinmap entry is I2C1 (AF4), and pairing it
with PC6 (I2C4_SCL) would leave bus 3 dead. `PB7_ALT1` selects I2C4 (AF3).

Other constants:

| Constant | Value | Meaning |
| --- | --- | --- |
| `CAP_R_OHMS` | 1 000 000 | R5, used in the capacitance formula |
| `UCAP_I2C_BUS_COUNT` | 4 | |
| `UCAP_TOF_MAX` | 3 | |
| `BUS_MAG` | 0 | LIS3MDL on J3 |
| `BUS_TOF0` / `BUS_TOF1` / `BUS_TOF2` | 1 / 2 / 3 | VL53L5CX on J4 / J5 / J6 |

The sockets are identical on the PCB; which sensor goes where is firmware
policy. Change `BUS_*` to plug differently.

## Boot sequence (`env:ucap`, `setup()`)

1. STAT LED on (solid) — `stat_led_boot_begin()`.
2. `Serial.begin(115200)`, then wait up to 2 s for a host to open the port.
   With no host, boot continues after 2 s and the boot lines are lost.
3. Print `uCap v1` and the `pins:` line.
4. `cap_sense_init()`, `adc_diag_init()`, `dma_copy_init()`.
5. Sensors:
   - `ucap`: start the four I2C buses at 400 kHz. Probe the LIS3MDL on bus 0
     (WHO_AM_I) and print `LIS3MDL ok on I2C0 (J3)` or
     `LIS3MDL missing on I2C0`. Start each VL53L5CX; `begin()` uploads the
     sensor's firmware over I2C, so boot is slower with sensors attached.
     Print `VL53L5CX present: <n>`. Queue one short blink per sensor found.
   - `ucap_sim`: print the two `!!! SIMULATED-SENSOR FIRMWARE` lines, queue
     three slow blinks, and never touch I2C.
6. STAT LED off; queued blink patterns play.

## Main loop (`env:ucap`, `loop()`)

See [architecture.md](architecture.md#firmware-one-cooperative-loop) for
the step list and the timing budget. State kept across passes (all in an
anonymous namespace in `main.cpp`):

| Variable | Role |
| --- | --- |
| `g_cap` (`CapAccum`) | sum, sum of squares and count of capacitance samples since the last telemetry line |
| `g_tof_frames[3]` | latest frame per ToF sensor (sensors produce 60 Hz, the loop runs faster) |
| `g_mag`, `g_mag_fails`, `g_mag_retry_at` | magnetometer handle and back-off state |
| `g_last_print_ms` | 200 ms telemetry timer |
| `g_loop_max_us` | slowest pass since the last line |

### Capacitance averaging

Every pass adds one sample to `g_cap`. Every 200 ms the telemetry line
reports the mean capacitance (`C_fF`) and charge time (`t_us`), the counts
(`cap_n=valid/taken`) and the sample standard deviation (`cap_sd_fF`, only
when at least two samples are valid), then resets the accumulator. If no
sample was valid, it prints `C_fF=timeout`.

### Magnetometer back-off

A LIS3MDL not found at boot is never read. One that fails three reads in a
row (`kMagMaxFails`) is then tried only every 2 s (`kMagRetryMs`) until a
read succeeds. Before this rule, polling an empty J3 socket held the whole
loop near 9 Hz.

## Modules

Each module is a header in `include/` and a source file in `src/`.

### `cap_sense` — capacitance

```cpp
void      cap_sense_init();
CapSample cap_sense_measure(uint32_t timeout_us = 50'000);
void      cap_sense_set_hysteresis(uint8_t level);  // 0..7, ×10 mV
uint8_t   cap_sense_hysteresis();
void      cap_sense_set_filter(uint8_t ic1f);       // 0..15, TIM2 IC1F
uint8_t   cap_sense_filter();
```

`CapSample` holds `valid`, `reject` (`None`, `Timeout`, `Overcapture`,
`NoCapture`), `ticks`, `time_s` and `capacitance_f`. `cap_sense_measure()`
blocks for one discharge plus one charge. Full description:
[capacitance.md](capacitance.md).

### `adc_diag` — diagnostic ADC

```cpp
void          adc_diag_init();
AdcDiagSample adc_diag_read();   // sense_raw, vth_raw (12-bit), sense_v, vth_v
```

Two `analogRead()` calls on PA1 and PA4 at 12 bits, scaled with a nominal
3.3 V reference. These are diagnostics, not part of the measurement. `vth_V`
should sit near 1.65 V. `sense_V` is a snapshot taken just after a
measurement, while the node is discharging, so its value varies; it helps
spot a node stuck at 0 V or 3.3 V.

### `bus_i2c` — the four I2C buses

```cpp
TwoWire      &ucap_bus(unsigned index);  // 0..3
void          ucap_i2c_init();           // begin all four at 400 kHz
UcapI2cBuses &ucap_i2c();
```

`UcapI2cBuses` holds four `TwoWire` objects bound to the pins above. An
index above 3 returns bus 3.

### `lis3mdl` — magnetometer

```cpp
Lis3mdl mag(ucap_bus(BUS_MAG));          // address 0x1C by default
bool      begin();                       // WHO_AM_I == 0x3D, then configure
bool      whoAmI(uint8_t *out = nullptr);
MagSample read();                        // valid, x_uT, y_uT, z_uT
```

Configuration written by `begin()`:

| Register | Value | Meaning |
| --- | --- | --- |
| CTRL2 | 0x60 | ±16 gauss full scale, 1711 LSB/gauss |
| CTRL1 | 0xFC | temperature sensor on, X/Y ultra-high-performance, 80 Hz |
| CTRL4 | 0x0C | Z ultra-high-performance |
| CTRL5 | 0x40 | block data update |
| CTRL3 | 0x00 | continuous conversion |

`read()` reads OUT_X_L..OUT_Z_H in one auto-increment transaction and scales
by 100 / 1711 µT per LSB. Axes are the sensor's own; the firmware applies no
rotation or calibration. Only address 0x1C is used; a board strapped to 0x1E
is reported missing.

### `tof_vl53l5cx` — ToF imagers

```cpp
constexpr uint8_t TOF_RESOLUTION = 16;   // 4x4 (64 = 8x8)
constexpr uint8_t TOF_RANGING_HZ = 60;   // max 60 at 4x4, 15 at 8x8
bool    tof_status_valid(uint8_t st);    // st == 5 || st == 9
int16_t tof_center_mm(const TofFrame &f);

class TofBank {
  void     begin(TwoWire *buses[3]);
  unsigned presentCount() const;
  bool     present(unsigned idx) const;
  bool     poll(unsigned idx, TofFrame &out);  // true when a new frame was read
};
```

`TofFrame` holds `valid`, `resolution` (16 or 64), `seq` (per-sensor frame
counter since boot), `distance_mm[64]` and `status[64]`, row-major in ST ULD
zone order.

`begin()` uses the SparkFun library at address 0x29 on each bus, sets the
resolution, then the ranging frequency (in that order: the allowed maximum
depends on resolution), and starts ranging. A sensor that fails any step is
left offline and never polled.

`poll()` checks `isDataReady()`; if a frame is ready it reads it, copies
distance and status with `dma_copy()`, and increments `seq`. It leaves `out`
untouched between frames.

`tof_center_mm()` averages the valid zones among the four around the grid
centre (all four if none is valid). It feeds the `tofN=` telemetry field.

### `usb_line` — non-blocking telemetry

```cpp
class UsbLine : public Print {    // build a line with print()/println()
  bool send();                    // queue whole line, or drop it
};
void     usb_tx_service();        // call every loop pass
uint32_t usb_tx_dropped();        // lines dropped, ring full
uint32_t usb_tx_restarts();       // USB restarts by the stall watchdog
```

- The line buffer is 640 bytes. A line longer than that is discarded by
  `send()` and is not counted in `usb_drop`. The longest line today, an 8×8
  ToF frame, is about 450 bytes.
- `send()` with DTR low (no host) clears the pending ring and returns false.
- The pending ring is 2048 bytes. A line that does not fit is dropped and
  counted.
- `pump()` writes contiguous chunks no larger than
  `Serial.availableForWrite()`, so the core's `write()` returns at once.
- `usb_tx_service()` pumps, and if bytes have been pending for 2 s
  (`kUsbStallMs`) with no progress while a host is connected, calls
  `restart_usb()`: clear the ring, `Serial.end()`, `USBD_reenumerate()`,
  `Serial.begin()`, and clear the core's `dtrState` flag. That flag is not
  reset by re-enumeration; leaving it set would cause a restart loop.

### `bootloader` — DFU entry

```cpp
void bootloader_poll_serial();    // read all host bytes; 'B' -> jump
void bootloader_check_byte(int c);
void bootloader_jump();
```

On `B`: queue `entering DFU bootloader`, wait 30 ms, then:

1. Clear the USB D+ pull-up and power down the USB macro so the host sees a
   disconnect; wait 50 ms.
2. Disable interrupts, stop SysTick, disable and clear every NVIC line.
3. `HAL_RCC_DeInit()` and `HAL_DeInit()` (back to HSI16).
4. Re-enable GPIOA and light STAT, so DFU mode is visible.
5. Remap system memory to 0x0, load the ROM's stack pointer and reset
   vector from 0x1FFF0000, re-enable interrupts and jump.

`Serial.flush()` is never called on this path, because it can spin forever
when USB TX is stuck.

In `env:ucap` every received byte goes through `bootloader_poll_serial()`
and anything other than `B` is discarded. Any `B` byte sent to the port,
even inside other text, reboots the board into DFU.

### `stat_led` — status LED

```cpp
void stat_led_init();
void stat_led_set(bool on);
void stat_led_boot_begin();          // solid on
void stat_led_boot_end();            // off; queued patterns may play
void stat_led_event(LedEvent e);     // queue a pattern
void stat_led_update();              // advance; call every pass
void stat_led_poll_usb_host();       // DTR edge -> HostConnected / HostDisconnected
```

| Event | Pattern |
| --- | --- |
| power-up | solid while `setup()` runs |
| `SensorFound` | one 120 ms blink (180 ms off) per sensor found at boot |
| `HostConnected` | two 70 ms blinks (DTR raised: ROS node, a tool, a terminal) |
| `HostDisconnected` | one 400 ms blink |
| `Simulated` | three 300 ms blinks at boot, `ucap_sim` only |
| DFU entry | solid, left on through the jump |

Patterns are queued (eight deep; extra ones are dropped) and played one
after another with a 250 ms gap. They never block.

### `dma_copy` — DMA memory copy

```cpp
void dma_copy_init();                                // enable DMA1 clock
void dma_copy(void *dst, const void *src, size_t n);
```

Uses DMA1 channel 1 in memory-to-memory mode with 32-bit transfers when
`dst`, `src` and `n` are all word-aligned, and polls for completion. It falls
back to `memcpy()` when they are not, or if the transfer takes longer than
5 ms.

### `sim_sensors` — fake data (`ucap_sim` only)

```cpp
static constexpr const char *SIM_SOURCES = "mag,tof";
MagSample sim_mag_read(uint32_t now_ms);
bool      sim_tof_poll(unsigned idx, uint32_t now_ms, TofFrame &out);
```

Compiling this header without `UCAP_SIMULATE_SENSORS` is an `#error`.

| Source | Pattern |
| --- | --- |
| magnetometer | (20 cos φ, 20 sin φ, −40) µT, φ turning once every 10 s |
| ToF | a wall sweeping 100 → 1000 mm on a 5 s sawtooth (each sensor a third of a period later), tilted left to right, with a closer object (40 % of the wall distance) circling every 4 s; zone 0 has status 255 (invalid), all others 5 |

Frames are produced every `1000 / TOF_RANGING_HZ` ms (integer, 16 ms ≈
62 Hz) for all three sensors, so `tofN=` is never `-` in this build.

## `env:cap_test` — comparator bring-up

`src/cap_test_main.cpp` runs only the capacitance path, the ADC diagnostic,
the LED, the USB line and the bootloader hook.

Boot prints `uCap cap_test`, `SystemCoreClock_Hz=…` and `TIM2_Hz=…` (derived
from the first sample's ticks and time). Expect 150000000 for both.

Each pass takes a batch of 32 samples, prints one line (format in
[protocol.md](protocol.md#cap_test-line)), then services serial, USB and the
LED for 200 ms. Lines arrive about every 250 ms.

It accepts newline-terminated commands: `h0`–`h7` sets COMP1 hysteresis,
`f0`–`f15` sets the TIM2 input filter. Each is answered with
`set hyst=<h> filt=<f>`. Settings are not saved; a reset returns to
`h2`/`f3`. `B` enters DFU as in `ucap`.

## Adding a firmware image

Any new `main` must:

1. Call `bootloader_poll_serial()` (or `bootloader_check_byte()` from its
   own parser) every pass, or later flashes need the jumper.
2. Call `usb_tx_service()` every pass and send all output through `UsbLine`.
3. Add a `[env:…]` with a `build_src_filter` that includes exactly one file
   defining `setup()`/`loop()`.
