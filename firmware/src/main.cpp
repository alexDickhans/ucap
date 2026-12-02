#include "adc_diag.h"
#include "bootloader.h"
#include "board_pins.h"
#include "bus_i2c.h"
#include "cap_sense.h"
#include "dma_copy.h"
#include "lis3mdl.h"
#include "stat_led.h"
#include "tof_vl53l5cx.h"
#include "usb_line.h"
#if UCAP_SIMULATE_SENSORS
#include "sim_sensors.h"
#endif

#include <Arduino.h>

/*
 * uCap v1 firmware
 *
 * On-chip blocks exercised (only where the PCB ties pins in):
 *   COMP1 + TIM2  — capacitance (PA1/PA4/PA0)
 *   ADC1/ADC2     — diagnostic samples of sense / v_th
 *   I2C1..I2C4    — four Qwiic sockets
 *   USB FS CDC    — telemetry (PA11/PA12)
 *   GPIO          — STAT LED (PA5)
 *
 * External modules:
 *   LIS3MDL on I2C0 (J3)
 *   VL53L5CX × up to 3 on I2C1..I2C3 (J4..J6)
 */

namespace {
/*
 * One line per new ToF frame (TOF_RANGING_HZ per sensor, 60 Hz at 4x4):
 *   [SIM=...] TOF<i> seq=<n> res=<w>x<h> mm=<d0>,...,<dN-1> st=<s0>,...,<sN-1>
 * Zones in ST ULD order, row-major (index = row * w + col). mm is the
 * distance as reported; st is the VL53L5CX target_status (5 and 9 = valid).
 */
void send_tof_grid(unsigned idx, const TofFrame &f) {
  const unsigned n = (f.resolution == 64) ? 64u : 16u;
  const unsigned w = (n == 64) ? 8u : 4u;
  UsbLine line;
#if UCAP_SIMULATE_SENSORS
  line.print(F("SIM="));
  line.print(SIM_SOURCES);
  line.print(' ');
#endif
  line.print(F("TOF"));
  line.print(idx);
  line.print(F(" seq="));
  line.print(f.seq);
  line.print(F(" res="));
  line.print(w);
  line.print('x');
  line.print(w);
  line.print(F(" mm="));
  for (unsigned z = 0; z < n; ++z) {
    if (z) line.print(',');
    line.print(f.distance_mm[z]);
  }
  line.print(F(" st="));
  for (unsigned z = 0; z < n; ++z) {
    if (z) line.print(',');
    line.print(f.status[z]);
  }
  line.println();
  line.send();
}

Lis3mdl *g_mag = nullptr;
/*
 * A magnetometer that isn't there costs the core's full I2C timeout
 * (~100 ms) on every read, which throttled the whole loop to ~9 Hz and the
 * ToF to ~9 fps. So: never poll one that wasn't found at boot, and if one
 * stops answering, back off to one retry every kMagRetryMs.
 */
constexpr uint8_t kMagMaxFails = 3;
constexpr uint32_t kMagRetryMs = 2000;
uint8_t g_mag_fails = 0;
uint32_t g_mag_retry_at = 0;
uint32_t g_loop_max_us = 0; /* slowest loop() since the last telemetry line */

/*
 * Capacitance: the loop measures every pass (hundreds of times a second),
 * but telemetry goes out every 200 ms. Accumulate every valid sample in
 * between and report the mean (C_fF, t_us), the count (cap_n=valid/taken)
 * and the per-sample spread (cap_sd_fF). Averaging N samples cuts the
 * reported noise by about sqrt(N).
 */
struct CapAccum {
  double sum_c = 0, sum_c2 = 0, sum_t = 0;
  uint32_t n = 0, taken = 0;
  void add(const CapSample &s) {
    ++taken;
    if (!s.valid) return;
    sum_c += s.capacitance_f;
    sum_c2 += static_cast<double>(s.capacitance_f) * s.capacitance_f;
    sum_t += s.time_s;
    ++n;
  }
};
CapAccum g_cap;

MagSample read_mag(uint32_t now) {
  if (!g_mag) {
    return MagSample{};
  }
  if (g_mag_fails >= kMagMaxFails && static_cast<int32_t>(now - g_mag_retry_at) < 0) {
    return MagSample{}; /* backing off */
  }
  MagSample m = g_mag->read();
  if (m.valid) {
    g_mag_fails = 0;
  } else if (g_mag_fails < kMagMaxFails) {
    ++g_mag_fails;
  }
  if (g_mag_fails >= kMagMaxFails) {
    g_mag_retry_at = now + kMagRetryMs;
  }
  return m;
}
TofBank g_tof;
uint32_t g_last_print_ms = 0;
/* Latest frame per sensor; kept across loop() calls because sensors
 * produce data at TOF_RANGING_HZ while the loop runs much faster. */
TofFrame g_tof_frames[TofBank::kMax] = {};
} // namespace

void setup() {
  stat_led_init();
  stat_led_boot_begin(); /* solid while powering up */
  Serial.begin(115200);
  const uint32_t t0 = millis();
  while (!Serial && (millis() - t0) < 2000) {
    /* USB CDC enumerate */
  }

  Serial.println(F("uCap v1"));
  Serial.println(F("pins: PA0 charge, PA1 COMP1_INP, PA4 COMP1_INM, PA5 LED"));

  cap_sense_init();
  adc_diag_init();
  dma_copy_init();

#if UCAP_SIMULATE_SENSORS
  /* FAKE sensors: never touch the real I2C devices in this build, so real
   * and simulated data can't mix. */
  Serial.println(F("!!! SIMULATED-SENSOR FIRMWARE (env:ucap_sim) !!!"));
  Serial.println(F("!!! mag and ToF values are FAKE; lines start with SIM=mag,tof !!!"));
  stat_led_event(LedEvent::Simulated);
#else
  ucap_i2c_init();

  static Lis3mdl mag(ucap_bus(BUS_MAG));
  g_mag = &mag;
  if (g_mag->begin()) {
    Serial.println(F("LIS3MDL ok on I2C0 (J3)"));
    stat_led_event(LedEvent::SensorFound);
  } else {
    Serial.println(F("LIS3MDL missing on I2C0"));
    g_mag = nullptr; /* don't pay an I2C timeout per loop for it */
  }

  TwoWire *tof_buses[TofBank::kMax] = {
      &ucap_bus(BUS_TOF0),
      &ucap_bus(BUS_TOF1),
      &ucap_bus(BUS_TOF2),
  };
  g_tof.begin(tof_buses);
  Serial.print(F("VL53L5CX present: "));
  Serial.println(g_tof.presentCount());
  for (unsigned i = 0; i < g_tof.presentCount(); ++i) {
    stat_led_event(LedEvent::SensorFound);
  }
#endif

  stat_led_boot_end();
}

void loop() {
  const uint32_t loop_t0 = micros();
  bootloader_poll_serial();
  usb_tx_service();
  stat_led_poll_usb_host();
  stat_led_update();
  g_cap.add(cap_sense_measure());
  AdcDiagSample adc = adc_diag_read();
  MagSample mag{};
  TofFrame *frames = g_tof_frames;
  const uint32_t now = millis();
#if UCAP_SIMULATE_SENSORS
  mag = sim_mag_read(now);
  bool new_frame[TofBank::kMax];
  for (unsigned i = 0; i < TofBank::kMax; ++i) {
    new_frame[i] = sim_tof_poll(i, now, frames[i]);
  }
  const auto tof_present = [](unsigned) { return true; };
#else
  mag = read_mag(now);
  bool new_frame[TofBank::kMax];
  for (unsigned i = 0; i < TofBank::kMax; ++i) {
    new_frame[i] = g_tof.poll(i, frames[i]);
  }
  const auto tof_present = [](unsigned i) { return g_tof.present(i); };
#endif

  /* Full depth image: one line per sensor per new frame. */
  for (unsigned i = 0; i < TofBank::kMax; ++i) {
    if (new_frame[i]) {
      send_tof_grid(i, frames[i]);
    }
  }

  if (now - g_last_print_ms >= 200) {
    g_last_print_ms = now;
    UsbLine line; /* queued whole or dropped; never blocks */

#if UCAP_SIMULATE_SENSORS
    /* First token marks every line carrying FAKE values. */
    line.print(F("SIM="));
    line.print(SIM_SOURCES);
    line.print(' ');
#endif
    /* Mean of every capacitance sample since the previous line. */
    const CapAccum acc = g_cap;
    g_cap = CapAccum{};
    line.print(F("C_fF="));
    if (acc.n > 0) {
      const double mean_c = acc.sum_c / acc.n;
      line.print(mean_c * 1e15, 1);
      line.print(F(" t_us="));
      line.print(acc.sum_t / acc.n * 1e6, 3); /* ~6 ns/tick: keep ns digits */
    } else {
      line.print(F("timeout"));
    }
    line.print(F(" cap_n="));
    line.print(acc.n);
    line.print('/');
    line.print(acc.taken);
    if (acc.n > 1) {
      const double mean_c = acc.sum_c / acc.n;
      double var = (acc.sum_c2 - acc.n * mean_c * mean_c) / (acc.n - 1);
      if (var < 0) var = 0;
      line.print(F(" cap_sd_fF="));
      line.print(sqrt(var) * 1e15, 0);
    }

    line.print(F(" sense_V="));
    line.print(adc.sense_v, 3);
    line.print(F(" vth_V="));
    line.print(adc.vth_v, 3);

    if (mag.valid) {
      line.print(F(" mag_uT="));
      line.print(mag.x_uT, 1);
      line.print(',');
      line.print(mag.y_uT, 1);
      line.print(',');
      line.print(mag.z_uT, 1);
    }

    for (unsigned i = 0; i < TofBank::kMax; ++i) {
      line.print(F(" tof"));
      line.print(i);
      line.print('=');
      if (!tof_present(i)) {
        line.print(F("-"));
      } else if (!frames[i].valid) {
        line.print(F("wait"));
      } else {
        /* Mean of the valid center zones; the full grid is in TOF lines. */
        line.print(tof_center_mm(frames[i]));
        line.print(F("mm"));
      }
    }
    /* USB health: TX-queue drops and watchdog restarts since boot. */
    line.print(F(" usb_drop="));
    line.print(usb_tx_dropped());
    line.print(F(" usb_rst="));
    line.print(usb_tx_restarts());
    /* Slowest loop() since the last line, in us: a stalled bus shows here. */
    line.print(F(" loop_max_us="));
    line.print(g_loop_max_us);
    g_loop_max_us = 0;
    line.println();
    line.send();
  }
  const uint32_t loop_us = micros() - loop_t0;
  if (loop_us > g_loop_max_us) {
    g_loop_max_us = loop_us;
  }
}
