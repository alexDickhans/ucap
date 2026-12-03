# Capacitance measurement

How uCap measures the capacitance of its sense electrode, from the circuit to
the number on the wire. Code: `firmware/src/cap_sense.cpp`,
`firmware/include/cap_sense.h`. The circuit side, resolution and noise
analysis are also covered in
[`docs/electrical/capacitance.md`](../electrical/capacitance.md).

## Circuit

Schematic sheet "RC Delay Sensing":

```
PA0 (current_insert) ──R5 1 MΩ──┬── H1 sense electrode (mounting hole "1")
                                ├── D2 SD05C TVS to GND
                                └──R6 220 Ω── PA1 (sense) = COMP1_INP

+3V3 ──R7 10k──┬──R8 10k── GND
               └── PA4 (v_th) = COMP1_INM  ≈ 1.65 V
```

The capacitance being measured is everything on the H1 node: the electrode,
the trace, the pin and TVS capacitance, and whatever the electrode couples
to (a finger, a conductive target). On one board the bare node measured about
113 pF.

## Principle

PA0 drives the node high through R5. The node voltage rises as an RC charge:

    V(t) = Vdd · (1 − e^(−t / RC))

COMP1 trips when V(t) crosses v_th. With v_th = Vdd/2:

    t = R · C · ln 2    ⇒    C = t / (R · ln 2)

The drive (PA0 high) and the threshold divider both come from the same 3.3 V
rail, so Vdd cancels: the result does not depend on the supply voltage.

At 150 MHz one TIM2 tick is 6.67 ns, which is **9.6 fF** of capacitance per
tick with R = 1 MΩ. The default 50 ms timeout allows up to about 72 nF.

| C | t (trip) | ticks @150 MHz |
| --- | --- | --- |
| 10 pF | 6.9 µs | 1 040 |
| 113 pF | 78.3 µs | 11 750 |
| 1 nF | 693 µs | 104 000 |
| 72 nF | 50 ms | 7.5 M (timeout) |

## Hardware path

| Block | Configuration |
| --- | --- |
| PA0 | GPIO push-pull output, very high speed; low = discharge, high = charge |
| PA1, PA4 | analog mode |
| COMP1 | `INPSEL` = PA1, `INMSEL` = 0b0110 (PA4), non-inverted, `HYST` = 2 (20 mV) by default |
| TIM2 | 32-bit, free-running, `PSC = 0`, `ARR = 0xFFFFFFFF`; clock read from the RCC tree at init (PCLK1, ×2 if APB1 is divided) |
| TIM2 CH1 | input capture from COMP1_OUT (`TISEL.TI1SEL = 1`), rising edge, `IC1F` = 3 by default |
| EXTI line 21 | COMP1 output, rising edge, interrupt `COMP1_2_3_IRQn` at priority 0 |

The trip time is latched into `TIM2->CCR1` by hardware, so interrupt latency
does not enter the measurement. The interrupt only stops the charge and
collects the result.

## One measurement, step by step

`cap_sense_measure(timeout_us = 50000)`:

1. **Discharge.** PA0 low for `g_discharge_us`. This is 8 × the last charge
   time (8 × 0.693 RC ≈ 5.5 τ, leaving < 0.5 % of Vdd on the node), at least
   20 µs. After a timeout it is 8 × the timeout, 400 ms by default.
2. **Arm.** Disable CH1, clear `CC1IF`/`CC1OF`, enable CH1, set the armed flag.
3. **Start.** With interrupts off: `TIM2->CNT = 0`, PA0 high. Interrupts on.
4. **Trip.** The comparator output rises; TIM2 latches CCR1. The EXTI 21
   handler sets PA0 low, disables CH1, and classifies the sample from
   `TIM2->SR`:
   - no `CC1IF` → `NoCapture`
   - `CC1OF` set → `Overcapture` (a second edge overwrote the first)
   - otherwise valid.
5. **Wait.** The caller spins until the handler has run, or until
   `timeout_us` passes → `Timeout` (PA0 low, CH1 off, long discharge next).
6. **Convert.** Subtract the input filter's fixed delay from the ticks, then
   `time_s = ticks / f_TIM2` and `C = time_s / (R5 · ln 2)`.

A call takes roughly 9 × the charge time, about 0.7 ms at 113 pF.

## Rejected samples

| Reject | Cause | Remedy |
| --- | --- | --- |
| `Timeout` | node never reached v_th in 50 ms: electrode shorted to ground, PA0 not driving, huge load | check the hardware; note the next sample waits a 400 ms discharge |
| `Overcapture` | comparator chatter: more than one rising edge before the ISR | more hysteresis or more filtering (defaults already give 100 %) |
| `NoCapture` | EXTI fired but CH1 saw no edge | rare; would point to a filter so long the pulse was swallowed |

In `env:ucap` rejects only show as `cap_n=valid/taken` below 1. In
`env:cap_test` each line counts them as `ovr`, `nocap` and `to`.

## Why hysteresis and filtering

The node crosses v_th slowly, about 14.5 mV/µs at 113 pF (Vdd / 2RC). Near the
crossing, noise makes the comparator produce glitches shorter than 13 ns. If
a second rising edge arrives before the interrupt runs, CCR1 is overwritten
and the sample is rejected as overcapture.

A sweep on hardware (board 2079328E3147, ~113 pF):

| COMP1 hysteresis | TIM2 IC1 filter | Valid samples |
| --- | --- | --- |
| 0 mV | off | 24 % |
| 10 mV | off | 85 % |
| 20–70 mV | off | 98–99.6 % |
| 10–30 mV | 1–5 | 100 % |

The defaults, 20 mV hysteresis and `IC1F = 3` (8 samples at f_CK_INT, 53 ns),
gave 2560 of 2560 valid. Neither setting changed the noise.

### Filter delay correction

A digital input filter of N samples delays the capture by N ticks. The firmware
subtracts this fixed delay:

| IC1F | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 | 13 | 14 | 15 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| delay (ticks) | 0 | 2 | 4 | 8 | 12 | 16 | 24 | 32 | 48 | 64 | 80 | 96 | 128 | 160 | 192 | 256 |

Only settings 1–3 (f_CK_INT sampling) are exact. Higher settings sample at
f_DTS/k and add up to one sampling period of jitter.

## Tuning at run time (`cap_test`)

Send newline-terminated commands to a board running `env:cap_test`:

```bash
printf 'h3\n' > /dev/ttyACM0     # 30 mV hysteresis
printf 'f0\n' > /dev/ttyACM0     # filter off
```

The board answers `set hyst=3 filt=0`. Settings last until reset. To change
the defaults permanently, edit `g_hyst` and `g_ic1f` in `cap_sense.cpp`.

## Noise and averaging

Figures recorded during development:

| Quantity | Measured |
| --- | --- |
| `ucap`, line-to-line noise with one sample per line | ≈ 189 fF |
| `ucap`, line-to-line noise averaging every sample (~96 per 200 ms line, two ToF at 60 Hz) | ≈ 28 fF |
| `cap_test`, 32-sample batch mean | ≈ 30 fF |

Each line also reports the spread of the individual samples it averaged
(`cap_sd_fF` in `ucap`, `sd_fF` in `cap_test`), so you can check the noise
on your own board and electrode.

`env:ucap` averages every sample taken between two telemetry lines.
Averaging N samples ideally cuts noise by √N, but slow drift does not
average away, so the floor stays above the ideal.

## Accuracy

The result is precise (repeatable) far beyond its absolute accuracy. Error
terms that shift the absolute value:

- R5 tolerance: a direct gain error.
- R7/R8 mismatch: v_th ≠ Vdd/2 changes ln 2 to ln(1/(1−k)); 1 % resistors
  give about ±1.4 %.
- Comparator hysteresis and offset move the trip point by a few mV.
- The TIM2 clock comes from HSI16, which has a percent-level tolerance.

All of these are fixed gains or offsets for a given board, so changes in
capacitance (a touch, an approaching target) are measured well. For absolute
values, calibrate against a known capacitor.
