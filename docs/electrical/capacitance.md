# Capacitance measurement and resolution

uCap measures the capacitance on mounting hole H1 by timing how long the
node takes to charge through a resistor to half the supply. This page covers
the circuit, the on-chip measurement, and what sets the resolution, noise,
range and accuracy.

Source: schematic sheet **RC Delay Sensing**, `firmware/src/cap_sense.cpp`,
`firmware/include/cap_sense.h`, and the measurements recorded in
`firmware/README.md`.

## Circuit

```
                 +3V3
                  │
                 R7 10k
                  │
   PA4 (COMP1_INM)├──────── v_th ≈ VDD/2 ≈ 1.66 V
                  │
                 R8 10k
                  │
                 GND

   PA0 (GPIO) ──R5 1 MΩ──┬──────────────R6 220 Ω────► PA1 (COMP1_INP)
   current_insert        │              sense
                         ├── H1 (sense pad / electrode)
                         │
                        D2 SD05C-01FTG (bidirectional TVS)
                         │
                        GND
```

| Part | Value | Job |
| --- | --- | --- |
| R5 | 1 MΩ, 0402 | Charge and discharge resistor. Sets the time constant τ = R5·C |
| R6 | 220 Ω, 0402 | Series resistor into the comparator pin. Limits ESD and fault current into PA1. With a few pF of pin capacitance it adds ~1 ns, which is negligible |
| R7, R8 | 10 kΩ each | Threshold divider from +3V3: v_th = VDD × R8/(R7+R8) = VDD/2 |
| D2 | SD05C-01FTG | Bidirectional TVS from the sense node to ground. Clamps ESD from a finger or a cable on H1 |
| H1 | 2.2 mm plated hole | The electrode. Anything conductive attached to it becomes part of the electrode |
| H2 | 2.2 mm plated hole | Ground. Not part of the measurement |

There is no capacitor on the sense node. The capacitance being measured is
everything on that node: the H1 pad and its trace, D2's junction
capacitance, the PA1 pin, and whatever the electrode couples to (a hand,
nearby metal, the enclosure). With nothing attached, boards read a baseline
of about 110–120 pF, most of it fixed. A touch adds to that.

The mechanical rules for the electrode (no grounded hardware in H1, keep
metal away, mount rigidly) are in
[`../mechanical/sensors.md`](../mechanical/sensors.md).

## One measurement

```
 PA0      ────┐                ┌───────────┐                ┌────
 (drive)      │   discharge    │  charge   │   discharge    │
              └────────────────┘           └────────────────┘
                 8 × t_last                ▲
 sense                                ___--│ VDD/2
 node     \__________________  ___----     │
                             --            │
 TIM2 CNT              0 ───────────────► CCR1 latched by hardware
 COMP1 out _________________________________|‾‾‾‾  (rising edge)
 EXTI21 IRQ                                 ↑ stops the charge, reads CCR1
```

`cap_sense_measure()` does this:

1. **Discharge.** PA0 is driven low. The node discharges through R5 for
   8 × the previous charge time (about 5.5 τ, leaving < 0.5 % of VDD), with a
   20 µs minimum. After a timeout it uses 8 × the timeout. The hold adapts to
   the load so a small electrode is not slowed down by a fixed long wait.
2. **Arm.** Clear TIM2's capture flags (CC1IF, CC1OF), enable capture on
   channel 1.
3. **Start.** With interrupts off: zero TIM2's counter, then drive PA0 high.
   The node starts charging toward VDD through R5.
4. **Trip.** When the sense voltage passes v_th, COMP1's output rises. Inside
   the chip, COMP1_OUT is wired to TIM2 input 1 (TISEL), so the timer's
   input-capture unit copies the counter into CCR1 on that edge, with no CPU
   involvement. The same edge raises EXTI line 21.
5. **Stop.** The COMP1 interrupt (priority 0) drives PA0 low, disables
   further captures, checks the flags, and stores CCR1.
6. **Convert.** Subtract the input filter's fixed delay, then
   `C = ticks / f_TIM / (R5 · ln 2)`.

A sample is rejected and counted by reason:

| Reason | Meaning |
| --- | --- |
| `Timeout` | No trip within 50 ms. Over 72 nF, an open or shorted node, or H1 grounded |
| `Overcapture` | A second rising edge arrived before the interrupt ran, so the first capture was overwritten. Comparator chatter near the threshold |
| `NoCapture` | The interrupt fired but TIM2 saw no edge |

Because CCR1 is latched by hardware, interrupt latency, USB interrupts and
flash wait states don't change the count. The interrupt only has to arrive
before the next rising edge, which the hysteresis and filter (below) make
sure of.

## The equation

The node charges through R toward VDD:

```
V(t) = VDD · (1 − e^(−t / RC))
```

It reaches the threshold V_th at

```
t = R · C · ln( VDD / (VDD − V_th) )
```

With V_th = VDD/2 that is `t = R·C·ln 2 ≈ 0.693·R·C`, so

```
C = t / (R · ln 2)            R = 1 MΩ
  = ticks / (150 MHz × 1 MΩ × 0.6931)
```

### Why the supply voltage cancels

V_th comes from a divider on +3V3, and PA0 drives the node to the same
+3V3. Both scale together, so `VDD / (VDD − V_th) = 1 / (1 − R8/(R7+R8))
= 2` no matter whether the rail is 3.25 V or 3.35 V. A slow change in the
supply does not move the reading. Fast ripple during a charge does not fully
cancel, because the threshold seen at the trip moment and the drive
integrated over the whole charge differ; that is one of the noise sources
below.

## How the resolution works

There are three separate limits. The one that matters in practice is the
analog noise, not the timer.

### 1. Timer quantization: 9.62 fF per tick

TIM2 runs unprescaled at the timer clock. With the firmware's 150 MHz clock
one tick is 6.67 ns. One tick of charge time is worth

```
ΔC_LSB = (1 / f_TIM) / (R · ln 2)
       = 6.667 ns / (1 MΩ × 0.6931)
       = 9.62 fF
```

Because `C` is proportional to `t`, every tick is worth the same 9.62 fF at
any capacitance. A bigger electrode just uses more ticks:

| C | Charge time t | Ticks | Relative LSB | Slope at threshold | Measure cycle (≈ 9 t) |
| --- | --- | --- | --- | --- | --- |
| 10 pF | 6.9 µs | 1 040 | 0.096 % | 165 mV/µs | 0.06 ms |
| 50 pF | 34.7 µs | 5 200 | 0.019 % | 33 mV/µs | 0.31 ms |
| **113 pF** (bare board) | 78.3 µs | 11 750 | 0.0085 % | 14.6 mV/µs | 0.70 ms |
| 200 pF | 139 µs | 20 800 | 0.0048 % | 8.3 mV/µs | 1.25 ms |
| 1 nF | 693 µs | 104 000 | 0.001 % | 1.65 mV/µs | 6.2 ms |
| 10 nF | 6.9 ms | 1 040 000 | 0.0001 % | 0.17 mV/µs | 62 ms |

The quantization error is uniform over one tick, so its RMS is
9.62 fF / √12 ≈ 2.8 fF per sample.

The 32-bit counter wraps after 2³² / 150 MHz = 28.6 s, far beyond the 50 ms
timeout, so the timer is never prescaled and the tick size never grows. (A
16-bit timer at full speed would wrap after 437 µs, about 630 pF; that is
why the capture uses TIM2, one of the G474's two 32-bit timers.)

Raising the CPU clock to 170 MHz (the G474's maximum) would make the LSB
8.49 fF. The firmware reads the timer clock from the clock tree at start-up,
so the conversion stays right if the clock changes.

### 2. Analog noise: the real floor

Measured on hardware with the full `ucap` firmware at a ~113 pF baseline:
**about 189 fF RMS per single sample**. That is about 20 times the tick size,
so the timer is not what limits a single reading.

Noise enters as voltage noise at the moment of the trip. A voltage error σ_V
at the threshold moves the trip time by σ_V divided by the slope there,
and the slope is `(VDD − V_th) / RC`. In capacitance that is

```
σ_C / C = σ_V / ((VDD − V_th) · ln 2) = σ_V / 1.15 V
```

So voltage noise gives a fixed *relative* error: double the electrode and
the noise in fF doubles too. 189 fF out of 113 pF is 0.17 %, equal to about
1.9 mV RMS at the threshold. Likely contributors:

- **Pickup on the electrode.** The sense node is high-impedance (1 MΩ) and
  H1 is an antenna. Mains hum (50/60 Hz) from a nearby hand or cable, and
  switching noise from nearby equipment, couple straight in. This usually
  dominates when someone is near the electrode.
- **Supply ripple.** The buck's output ripple reaches both the R7/R8
  threshold and the PA0 drive. Slow changes cancel (see above); ripple at the
  switching frequency does not fully.
- **Comparator noise and threshold jitter**, including the hysteresis
  switching.
- **Thermal noise of the 1 MΩ resistor** is negligible: the kT/C voltage on
  113 pF is about 6 µV RMS.

The ToF reads and USB traffic don't add noise through the timer path,
because the capture is in hardware. They do change how often samples are
taken.

### 3. Averaging: from 189 fF to ~28 fF

The `ucap` main loop takes a sample on every pass, and every 200 ms
telemetry line reports the mean of all valid samples since the previous line
(`C_fF`), the count (`cap_n=valid/taken`), and the per-sample spread
(`cap_sd_fF`). Averaging N independent samples divides random noise by √N:

| Samples averaged | Expected noise (189 fF / √N) | Measured |
| --- | --- | --- |
| 1 | 189 fF | 189 fF |
| 32 | 33 fF | |
| 96 (one 200 ms line, two ToF sensors at 60 Hz) | 19 fF | **28 fF** line to line |

The measured value is above the ideal because slow drift (temperature,
something moving near the electrode) does not average away. The 200 ms
window also spans about 10 mains cycles at 50 Hz and 12 at 60 Hz, so hum
largely cancels in each mean.

Because the noise is far larger than one tick, it acts as dither: the
averaged result is not stuck on 9.62 fF steps, and means resolve finer than
one LSB. This is why `C_fF` is printed to 0.1 fF and `t_us` to 1 ns. The
last digits are averaging results, not single-sample precision.

How many samples go into each mean depends on how long each loop pass
takes. A measurement costs about 9 × t (discharge 8 t plus charge t), 0.7 ms
at 113 pF, plus the ADC reads, and the main loop also spends time on the I2C
sensors. Watch `cap_n` to see the real count. A larger electrode takes
longer per sample, so fewer samples fit in each 200 ms window.

> The `cap_test` sweep in `firmware/README.md` quotes about 0.85 pF per
> sample and about 30 fF for a 32-sample mean. Those two figures don't agree
> with each other (0.85 pF / √32 ≈ 150 fF), while 30 fF does agree with the
> 189 fF single-sample figure above. Treat the 0.85 pF number as unverified
> until it is re-measured.

### Summary

| Limit | Size at 113 pF | Depends on |
| --- | --- | --- |
| Timer tick (LSB) | 9.62 fF | f_TIM and R only, not C |
| Quantization RMS | 2.8 fF | same |
| Single-sample noise (measured) | ~189 fF | environment, supply; scales with C |
| 200 ms reported mean (measured) | ~28 fF | samples per window, drift |

For detecting a touch or an approaching object, the useful resolution is
the reported-mean noise, about 28 fF on a bench. A fingertip on H1 changes
the reading by picofarads, so it stands out by two orders of magnitude.

## Hysteresis and the input filter

Near the threshold the node moves slowly (14.6 mV/µs at 113 pF), and
COMP1's output can glitch for a few nanoseconds as noise crosses back and
forth. A second rising edge before the interrupt runs overwrites the
capture. Two settings stop this:

- **COMP1 hysteresis** (`HYST[2:0]` in COMP1_CSR, 0–70 mV in 10 mV steps).
  Default 20 mV.
- **TIM2 IC1 digital filter** (`IC1F[3:0]` in TIM2_CCMR1). Default 3: the
  input must be stable for 8 samples at the timer clock (53 ns) before the
  edge counts. This delays every capture by exactly 8 ticks, and the
  firmware subtracts it. Settings 1–3 (2, 4, 8 samples at the timer clock)
  are exact; higher settings sample at a divided clock and add up to one
  sample period of jitter, so the defaults stay at 3 or below.

Measured on a ~113 pF board:

| Hysteresis | IC1 filter | Valid samples |
| --- | --- | --- |
| 0 mV | off | 24 % |
| 10 mV | off | 85 % |
| 20–70 mV | off | 98–99.6 % |
| 10–30 mV | 1–5 | 100 % |
| 20 mV (default) | 3 (default) | 2560 / 2560 |

Neither setting changed the noise. In `cap_test`, send `h0`–`h7` or
`f0`–`f15` (newline-terminated) on the serial port to change them live.

## Range

| | Value | Why |
| --- | --- | --- |
| Maximum | ~72 nF | 50 ms timeout: 50 ms / (1 MΩ × ln 2). Pass a longer `timeout_us` to `cap_sense_measure()` for more; the 32-bit timer allows up to ~41 µF |
| Minimum | ~0.1 pF scale | Fixed delays (comparator propagation, the few cycles between zeroing CNT and setting PA0, the 8-tick filter) amount to a handful of ticks. They are constant and fall out of a baseline subtraction, but they set how small an absolute value means anything. In practice the board's own ~110 pF baseline is the floor |
| Sample time | ≈ 9 × t | Discharge 8 t + charge t. The firmware's loop adds its other work on top |

## Absolute accuracy versus resolution

Resolution (the smallest change you can see) is much finer than absolute
accuracy (how close `C_fF` is to the true capacitance). Each of these is a
fixed gain or offset error, the same on every reading of a given board:

| Source | Effect |
| --- | --- |
| R5 tolerance | Gain error equal to the tolerance (±1 % for a 1 % part) |
| R7/R8 mismatch | Moves V_th. With 1 % parts, worst case ±1.5 % gain |
| Comparator offset and hysteresis | The rising trip happens a few mV off v_th. 10 mV is about 0.9 % gain |
| Fixed delays | A constant offset of a few ticks (tens of fF) |
| D2 and PA1 leakage | Leakage through 1 MΩ shifts the node slightly; changes with temperature |
| Timer clock | HSI16 is factory-trimmed to about ±1 % and drifts with temperature; it is a direct gain error |

So expect a few percent absolute error. Use the readings as changes from a
baseline (touch / no touch, near / far), or calibrate each board against a
known capacitor if absolute values matter. For long recordings, track the
baseline: HSI16 and the resistor values drift with temperature, and a slow
baseline drift is expected.

## Improving it

In order of payoff:

1. **Average longer.** Noise falls as √N until drift takes over. A host can
   average consecutive `C_fF` lines.
2. **Keep the electrode environment still.** Rigid mounting and clamped
   cables near H1 (see `../mechanical/sensors.md`).
3. **Reduce supply ripple at the threshold.** A filter capacitor on v_th
   (PA4 to ground) would smooth the divider; the board has none.
4. **Faster timer clock.** 170 MHz gives 8.49 fF per tick. Small gain,
   because the tick is not the limit.
5. **Larger R5.** More ticks per pF, but slower samples and a more sensitive
   (higher impedance) antenna, so not obviously better.

## ADC cross-check

`sense_V` and `vth_V` in the telemetry are 12-bit ADC reads of PA1 (ADC1_IN2)
and PA4 (ADC2_IN17), taken once per loop pass right after a capacitance
measurement. `vth_V` should read about 1.65 V. `sense_V` is a snapshot of
the node as it discharges after the trip, so it varies and is not a
capacitance reading. The firmware scales both with 3.3 V full scale, while
VREF+ is really +3V3A, about 3.318 V, so the printed voltages read about
0.5 % low.
