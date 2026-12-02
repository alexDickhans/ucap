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
Lis3mdl *g_mag = nullptr;
TofBank g_tof;
uint32_t g_last_print_ms = 0;
/* Latest frame per sensor; kept across loop() calls because sensors
 * produce data at 15 Hz while the loop runs much faster. */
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
  bootloader_poll_serial();
  usb_tx_service();
  stat_led_poll_usb_host();
  stat_led_update();
  CapSample cap = cap_sense_measure();
  AdcDiagSample adc = adc_diag_read();
  MagSample mag{};
  TofFrame *frames = g_tof_frames;
  const uint32_t now = millis();
#if UCAP_SIMULATE_SENSORS
  mag = sim_mag_read(now);
  for (unsigned i = 0; i < TofBank::kMax; ++i) {
    (void)sim_tof_poll(i, now, frames[i]);
  }
  const auto tof_present = [](unsigned) { return true; };
#else
  if (g_mag) {
    mag = g_mag->read();
  }
  for (unsigned i = 0; i < TofBank::kMax; ++i) {
    (void)g_tof.poll(i, frames[i]);
  }
  const auto tof_present = [](unsigned i) { return g_tof.present(i); };
#endif

  if (now - g_last_print_ms >= 200) {
    g_last_print_ms = now;
    UsbLine line; /* queued whole or dropped; never blocks */

#if UCAP_SIMULATE_SENSORS
    /* First token marks every line carrying FAKE values. */
    line.print(F("SIM="));
    line.print(SIM_SOURCES);
    line.print(' ');
#endif
    line.print(F("C_fF="));
    if (cap.valid) {
      line.print(cap.capacitance_f * 1e15f, 1);
      line.print(F(" t_us="));
      line.print(cap.time_s * 1e6f, 3); /* ~6 ns/tick: keep ns digits */
    } else {
      line.print(F("timeout"));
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
        /* Center zone of 4x4 (index 5 or 6) as a quick range. */
        line.print(frames[i].distance_mm[5]);
        line.print(F("mm"));
      }
    }
    /* USB health: TX-queue drops and watchdog restarts since boot. */
    line.print(F(" usb_drop="));
    line.print(usb_tx_dropped());
    line.print(F(" usb_rst="));
    line.print(usb_tx_restarts());
    line.println();
    line.send();
  }
}
