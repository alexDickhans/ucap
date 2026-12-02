#include "cap_sense.h"
#include "board_pins.h"

#include <Arduino.h>
#include <cmath>

/*
 * COMP1 + TIM2 capacitance measurement (register-level for G4).
 *
 * PA1 = COMP1_INP, PA4 = COMP1_INM (INMSEL = 0b0110 → PA4 per RM0440).
 *
 * TIM2 runs unprescaled at the full timer clock (150 MHz with the generic
 * clock setup → ~6.7 ns/tick; 170 MHz → ~5.9 ns if the PLL is raised).
 * It is 32-bit, so even the 50 ms timeout uses < 0.2% of its range and no
 * prescaling is ever needed. COMP1_OUT is routed to TIM2 TI1 (TISEL) and
 * latched into CCR1 by hardware input capture, so the count does not
 * depend on interrupt latency. The COMP1 EXTI (line 21) interrupt only
 * stops charging and collects CCR1.
 */

namespace {

volatile uint32_t g_capture_ticks = 0;
volatile bool g_capture_done = false;
volatile bool g_capture_valid = false;
volatile CapReject g_capture_reject = CapReject::None;

/*
 * Defaults from a hardware sweep (board 2079328E3147, ~113 pF): with 10 mV
 * hysteresis and no filter, ~15-50% of samples were lost to overcapture
 * (sub-13 ns comparator glitches at the slow ~14.5 mV/us crossing). 20 mV
 * hysteresis alone gave ~99% valid; any IC1 filter gave 100%. 20 mV + an
 * 8-sample fCK_INT filter (53 ns, fixed 8-tick delay, subtracted) leaves
 * margin while shifting the threshold by only a few mV.
 */
uint8_t g_hyst = 2;   /* 20 mV */
uint8_t g_ic1f = 3;   /* fCK_INT, N = 8 */
volatile bool g_capture_armed = false;

/*
 * Discharge hold before each measurement, scaled to the load. A trip at
 * Vdd/2 takes t = 0.693·R·C, so 8·t ≈ 5.5·τ, which leaves < 0.5% of Vdd
 * on the node. After a timeout the load is at least timeout-sized, so the
 * next discharge uses 8·timeout.
 */
constexpr uint32_t kDischargeMinUs = 20;
constexpr uint32_t kDischargePerChargeTime = 8;
uint32_t g_discharge_us = 500;

/* TIM2 tick rate (no prescaler), measured from the clock tree at init. */
float g_tim_hz = 170'000'000.0f;

/* TIM2 kernel clock: PCLK1, doubled when the APB1 prescaler divides. */
uint32_t tim2_clock_hz() {
  const uint32_t pclk1 = HAL_RCC_GetPCLK1Freq();
  const bool apb1_divided = (RCC->CFGR & RCC_CFGR_PPRE1_2) != 0;
  return apb1_divided ? pclk1 * 2u : pclk1;
}

void gpio_set_mode(GPIO_TypeDef *port, unsigned pin_no, uint32_t mode, uint32_t speed = 0) {
  /* mode: 0=input 1=output 2=AF 3=analog */
  port->MODER = (port->MODER & ~(3u << (pin_no * 2))) | (mode << (pin_no * 2));
  if (mode == 1) {
    port->OTYPER &= ~(1u << pin_no);
    port->OSPEEDR = (port->OSPEEDR & ~(3u << (pin_no * 2))) | (speed << (pin_no * 2));
  }
  port->PUPDR &= ~(3u << (pin_no * 2));
}

} // namespace

extern "C" void COMP1_2_3_IRQHandler(void) {
  /* COMP1 interrupt pending: EXTI PR1 bit 21 (EXTI_PR1 on G4 uses EXTI). */
  if (EXTI->PR1 & (1u << 21)) {
    EXTI->PR1 = (1u << 21); /* W1C */
    if (g_capture_armed) {
      GPIOA->BSRR = (1u << 16); /* PA0 reset — stop charging */
      TIM2->CCER &= ~TIM_CCER_CC1E; /* no further captures this cycle */
      const uint32_t sr = TIM2->SR;
      /* CCR1 holds the hardware-latched trip time. Overcapture means the
       * comparator chattered past the IC1 filter and the first edge was
       * overwritten; rare with the default hysteresis + filter. */
      if (!(sr & TIM_SR_CC1IF)) {
        g_capture_reject = CapReject::NoCapture;
      } else if (sr & TIM_SR_CC1OF) {
        g_capture_reject = CapReject::Overcapture;
      } else {
        g_capture_reject = CapReject::None;
      }
      g_capture_valid = g_capture_reject == CapReject::None;
      g_capture_ticks = TIM2->CCR1;
      g_capture_done = true;
      g_capture_armed = false;
    }
  }
}

void cap_sense_init() {
  RCC->AHB2ENR |= RCC_AHB2ENR_GPIOAEN;
  RCC->APB1ENR1 |= RCC_APB1ENR1_TIM2EN;
  RCC->APB2ENR |= RCC_APB2ENR_SYSCFGEN;

  /* PA0 output PP (current_insert). */
  gpio_set_mode(GPIOA, 0, 1, 3);
  GPIOA->BSRR = (1u << 16); /* low — discharge */

  /* PA1, PA4 analog for COMP inputs. */
  gpio_set_mode(GPIOA, 1, 3);
  gpio_set_mode(GPIOA, 4, 3);

  /* TIM2 free-running 32-bit at the full timer clock (PSC = 0). */
  g_tim_hz = static_cast<float>(tim2_clock_hz());
  TIM2->CR1 = 0;
  TIM2->PSC = 0;
  TIM2->ARR = 0xFFFFFFFFu;
  /* CH1 input capture from COMP1_OUT: TISEL.TI1SEL = 0001 (RM0440),
   * CC1S = 01 (IC1 on TI1), IC1F = g_ic1f (glitch filter), no prescaler,
   * rising edge. */
  TIM2->TISEL = (TIM2->TISEL & ~TIM_TISEL_TI1SEL) | (1u << TIM_TISEL_TI1SEL_Pos);
  TIM2->CCMR1 = (TIM2->CCMR1 & ~(TIM_CCMR1_CC1S | TIM_CCMR1_IC1F | TIM_CCMR1_IC1PSC)) |
                TIM_CCMR1_CC1S_0 | (static_cast<uint32_t>(g_ic1f) << TIM_CCMR1_IC1F_Pos);
  TIM2->CCER &= ~(TIM_CCER_CC1E | TIM_CCER_CC1P | TIM_CCER_CC1NP);
  TIM2->EGR = TIM_EGR_UG;
  TIM2->CNT = 0;
  TIM2->CR1 = TIM_CR1_CEN;

  /*
   * COMP1 CSR:
   *  EN
   *  INMSEL = 0110 (PA4) — RM0440
   *  INPSEL = 0 (PA1)
   *  HYST = g_hyst (×10 mV)
   *  POLARITY = 0 (not inverted: out high when INP > INM)
   */
  COMP1->CSR = 0;
  COMP1->CSR = (1u << 0) | (6u << 4) | (static_cast<uint32_t>(g_hyst) << COMP_CSR_HYST_Pos);

  /* EXTI line 21 ← COMP1, rising edge interrupt. */
  EXTI->IMR1 |= (1u << 21);
  EXTI->RTSR1 |= (1u << 21);
  EXTI->FTSR1 &= ~(1u << 21);

  NVIC_SetPriority(COMP1_2_3_IRQn, 0);
  NVIC_EnableIRQ(COMP1_2_3_IRQn);
}

namespace {
/* Fixed delay (in timer ticks) a filter setting adds to the capture. Only
 * the fCK_INT settings (1–3: N = 2, 4, 8) are exact; others are sampled at
 * fDTS/k and add up to one sampling period of jitter. */
uint32_t filter_delay_ticks(uint8_t f) {
  static const uint16_t kTicks[16] = {0, 2, 4, 8, 12, 16, 24, 32, 48, 64, 80, 96, 128, 160, 192, 256};
  return kTicks[f & 15u];
}
} // namespace

void cap_sense_set_hysteresis(uint8_t level) {
  g_hyst = level & 7u;
  COMP1->CSR = (COMP1->CSR & ~COMP_CSR_HYST) | (static_cast<uint32_t>(g_hyst) << COMP_CSR_HYST_Pos);
}

uint8_t cap_sense_hysteresis() { return g_hyst; }

void cap_sense_set_filter(uint8_t ic1f) {
  g_ic1f = ic1f & 15u;
  TIM2->CCER &= ~TIM_CCER_CC1E; /* IC1F may only change with CC1 off */
  TIM2->CCMR1 = (TIM2->CCMR1 & ~TIM_CCMR1_IC1F) | (static_cast<uint32_t>(g_ic1f) << TIM_CCMR1_IC1F_Pos);
}

uint8_t cap_sense_filter() { return g_ic1f; }

CapSample cap_sense_measure(uint32_t timeout_us) {
  CapSample out{};
  out.valid = false;
  out.reject = CapReject::Timeout;

  /* Discharge through R5 for long enough to cover the last load seen. */
  GPIOA->BSRR = (1u << 16);
  if (g_discharge_us >= 1000u) {
    delay(g_discharge_us / 1000u);
    delayMicroseconds(g_discharge_us % 1000u);
  } else {
    delayMicroseconds(g_discharge_us);
  }

  g_capture_done = false;
  g_capture_valid = false;
  g_capture_reject = CapReject::None;
  g_capture_ticks = 0;
  TIM2->CCER &= ~TIM_CCER_CC1E;
  TIM2->SR = ~(TIM_SR_CC1IF | TIM_SR_CC1OF); /* rc_w0 */
  TIM2->CCER |= TIM_CCER_CC1E;
  g_capture_armed = true;

  __disable_irq();
  TIM2->CNT = 0;
  GPIOA->BSRR = (1u << 0); /* PA0 high — start charging */
  __enable_irq();

  const uint32_t t0 = micros();
  while (!g_capture_done) {
    if ((micros() - t0) > timeout_us) {
      g_capture_armed = false;
      GPIOA->BSRR = (1u << 16);
      TIM2->CCER &= ~TIM_CCER_CC1E;
      g_discharge_us = kDischargePerChargeTime * timeout_us;
      return out;
    }
  }

  if (!g_capture_valid) {
    out.reject = g_capture_reject;
    return out;
  }
  out.reject = CapReject::None;
  {
    const uint32_t d = filter_delay_ticks(g_ic1f);
    out.ticks = g_capture_ticks > d ? g_capture_ticks - d : 0;
  }
  out.time_s = static_cast<float>(out.ticks) / g_tim_hz;
  out.capacitance_f = out.time_s / (CAP_R_OHMS * 0.693147f);
  out.valid = true;

  const uint32_t charge_us = static_cast<uint32_t>(out.time_s * 1e6f) + 1u;
  g_discharge_us = charge_us * kDischargePerChargeTime;
  if (g_discharge_us < kDischargeMinUs) {
    g_discharge_us = kDischargeMinUs;
  }

  GPIOA->BSRR = (1u << 16);
  return out;
}
