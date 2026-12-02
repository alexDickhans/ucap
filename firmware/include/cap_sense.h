#pragma once

#include <cstdint>

/*
 * Precise capacitance via on-chip COMP1 + TIM2.
 *
 * Hardware path (schematic "RC Delay Sensing"):
 *   PA0 (current_insert) --R5 1MΩ--> H1 sense node --R6 220Ω--> PA1 (sense)
 *   R7/R8 10k/10k divide +3V3 → PA4 (v_th) ≈ 1.65 V
 *
 * MCU blocks (from pin AF list in ucap.kicad_sch):
 *   PA1 = COMP1_INP
 *   PA4 = COMP1_INM
 *   TIM2 free-running at the full timer clock (no prescaler, ~6.7 ns/tick at 150 MHz);
 *   COMP1_OUT → TIM2 CH1 hardware input capture on rising (sense crosses v_th)
 *
 * At Vth = 0.5·Vdd: t = R·C·ln(2)  ⇒  C = t / (R·ln(2))
 */

/* Why a sample was rejected (CapSample::reject). */
enum class CapReject : uint8_t {
  None = 0,
  Timeout,      /* never crossed v_th within timeout_us */
  Overcapture,  /* >1 rising edge before the ISR ran: comparator chatter */
  NoCapture,    /* EXTI fired but TIM2 CH1 saw no edge */
};

struct CapSample {
  bool valid;
  CapReject reject;
  uint32_t ticks;     /* TIM2 counts from charge start to COMP trip */
  float time_s;       /* seconds */
  float capacitance_f; /* farads */
};

void cap_sense_init();
CapSample cap_sense_measure(uint32_t timeout_us = 50'000);

/* COMP1 hysteresis, RM0440 HYST[2:0]: 0 = none, n = n·10 mV (7 = 70 mV). */
void cap_sense_set_hysteresis(uint8_t level);
uint8_t cap_sense_hysteresis();

/* TIM2 IC1 digital filter, RM0440 IC1F[3:0] (0 = off). Filters with
 * N samples at fCK_INT add a fixed N-tick delay, removed from the result. */
void cap_sense_set_filter(uint8_t ic1f);
uint8_t cap_sense_filter();
