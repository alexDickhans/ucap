/*
 * uCap comparator bring-up (env:cap_test).
 *
 * Exercises only COMP1 + TIM2 capacitance, the ADC diagnostic, and the
 * STAT LED (lit only at power-up, USB host connect/disconnect, and DFU entry). Every ~250 ms it takes a batch of measurements and prints:
 *
 *   n=<valid>/<batch> ticks=<mean>±<sd> [<min>..<max>] t_us=<mean>
 *   C_pF=<mean> sd_fF=<sd> sense_V=<v> vth_V=<v> comp=<0|1>
 *   ovr=<n> nocap=<n> to=<n> hyst=<0-7> filt=<0-15>
 *
 * Serial commands (newline-terminated): h<0-7> sets COMP1 hysteresis
 * (×10 mV), f<0-15> sets the TIM2 IC1 filter; 'B' enters the DFU loader.
 *
 * Touching or approaching the sense pad (H1) should raise C_pF.
 */
#include "adc_diag.h"
#include "bootloader.h"
#include "board_pins.h"
#include "cap_sense.h"
#include "stat_led.h"

#include <Arduino.h>
#include <cmath>

namespace {
constexpr unsigned kBatch = 32;

char g_cmd[8];
unsigned g_cmd_len = 0;

void run_command() {
  g_cmd[g_cmd_len] = '\0';
  if (g_cmd_len >= 2 && (g_cmd[0] == 'h' || g_cmd[0] == 'f')) {
    const int v = atoi(g_cmd + 1);
    if (g_cmd[0] == 'h' && v >= 0 && v <= 7) {
      cap_sense_set_hysteresis(static_cast<uint8_t>(v));
    } else if (g_cmd[0] == 'f' && v >= 0 && v <= 15) {
      cap_sense_set_filter(static_cast<uint8_t>(v));
    }
    Serial.print(F("set hyst="));
    Serial.print(cap_sense_hysteresis());
    Serial.print(F(" filt="));
    Serial.println(cap_sense_filter());
  }
  g_cmd_len = 0;
}

void poll_serial() {
  while (Serial.available() > 0) {
    const int c = Serial.read();
    bootloader_check_byte(c);
    if (c == '\n' || c == '\r') {
      if (g_cmd_len) run_command();
    } else if (g_cmd_len < sizeof(g_cmd) - 1) {
      g_cmd[g_cmd_len++] = static_cast<char>(c);
    }
  }
}

bool comp1_output() { return (COMP1->CSR & COMP_CSR_VALUE) != 0; }
} // namespace

void setup() {
  stat_led_init();
  stat_led_boot_begin(); /* solid while powering up */
  Serial.begin(115200);
  const uint32_t t0 = millis();
  while (!Serial && (millis() - t0) < 3000) {
  }

  cap_sense_init();
  adc_diag_init();

  Serial.println(F("uCap cap_test"));
  Serial.print(F("SystemCoreClock_Hz="));
  Serial.println(SystemCoreClock);

  /* Report the TIM2 rate cap_sense derived, via one sample's ticks/time. */
  const CapSample s = cap_sense_measure();
  if (s.valid && s.time_s > 0.0f) {
    Serial.print(F("TIM2_Hz="));
    Serial.println(static_cast<uint32_t>(s.ticks / s.time_s + 0.5f));
  } else {
    Serial.println(F("TIM2_Hz=? (first sample invalid)"));
  }
  stat_led_boot_end();
}

void loop() {
  poll_serial();
  stat_led_poll_usb_host();
  stat_led_update();
  unsigned valid = 0;
  double sum = 0.0, sum_sq = 0.0;
  uint32_t tmin = UINT32_MAX, tmax = 0;
  float tick_s = 0.0f;
  unsigned ovr = 0, nocap = 0, to = 0;

  for (unsigned i = 0; i < kBatch; ++i) {
    const CapSample s = cap_sense_measure();
    if (!s.valid) {
      if (s.reject == CapReject::Overcapture) ++ovr;
      else if (s.reject == CapReject::NoCapture) ++nocap;
      else ++to;
      continue;
    }
    ++valid;
    sum += s.ticks;
    sum_sq += static_cast<double>(s.ticks) * s.ticks;
    if (s.ticks < tmin) tmin = s.ticks;
    if (s.ticks > tmax) tmax = s.ticks;
    if (s.ticks) tick_s = s.time_s / s.ticks;
  }

  const AdcDiagSample adc = adc_diag_read();

  Serial.print(F("n="));
  Serial.print(valid);
  Serial.print('/');
  Serial.print(kBatch);

  if (valid) {
    const double mean = sum / valid;
    const double var = valid > 1 ? (sum_sq - sum * mean) / (valid - 1) : 0.0;
    const double sd = var > 0.0 ? std::sqrt(var) : 0.0;
    const double t_s = mean * tick_s;
    const double farads_per_tick = tick_s / (CAP_R_OHMS * 0.693147);

    Serial.print(F(" ticks="));
    Serial.print(mean, 1);
    Serial.print(F("+-"));
    Serial.print(sd, 1);
    Serial.print(F(" ["));
    Serial.print(tmin);
    Serial.print(F(".."));
    Serial.print(tmax);
    Serial.print(F("] t_us="));
    Serial.print(t_s * 1e6, 3);
    Serial.print(F(" C_pF="));
    Serial.print(mean * farads_per_tick * 1e12, 3);
    Serial.print(F(" sd_fF="));
    Serial.print(sd * farads_per_tick * 1e15, 1);
  } else {
    Serial.print(F(" timeout"));
  }

  Serial.print(F(" sense_V="));
  Serial.print(adc.sense_v, 3);
  Serial.print(F(" vth_V="));
  Serial.print(adc.vth_v, 3);
  Serial.print(F(" comp="));
  Serial.print(comp1_output() ? 1 : 0);
  Serial.print(F(" ovr="));
  Serial.print(ovr);
  Serial.print(F(" nocap="));
  Serial.print(nocap);
  Serial.print(F(" to="));
  Serial.print(to);
  Serial.print(F(" hyst="));
  Serial.print(cap_sense_hysteresis());
  Serial.print(F(" filt="));
  Serial.println(cap_sense_filter());

  /* ~200 ms between batches, keeping the LED and 'B' command responsive. */
  const uint32_t t_wait = millis();
  while (millis() - t_wait < 200) {
    poll_serial();
    stat_led_poll_usb_host();
    stat_led_update();
  }
}
