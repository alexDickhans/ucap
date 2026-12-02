#pragma once

#include "board_pins.h"
#include <SparkFun_VL53L5CX_Library.h>
#include <Wire.h>
#include <cstdint>

/*
 * SparkFun Qwiic Mini ToF Imager — VL53L5CX
 * https://www.sparkfun.com/sparkfun-qwiic-mini-tof-imager-vl53l5cx.html
 *
 * Up to three units, each on its own I2C bus (I2C1/I2C2/I2C3 sockets =
 * firmware buses 1/2/3). Default 7-bit address 0x29.
 *
 * Runs 4x4 zones at 60 Hz (the VL53L5CX maximum at 4x4; 8x8 caps at 15 Hz).
 * Zones are in the ST ULD order, row-major: index = row * width + col.
 */

static constexpr uint8_t TOF_RESOLUTION = 16;     /* 4x4 (64 = 8x8) */
static constexpr uint8_t TOF_RANGING_HZ = 60;     /* max 60 at 4x4, 15 at 8x8 */

/* ST target_status values treated as a valid range: 5 = valid,
 * 9 = valid with large pulse (merged target). */
inline bool tof_status_valid(uint8_t st) { return st == 5 || st == 9; }

struct TofFrame {
  bool valid;
  uint8_t resolution; /* 16 (4x4) or 64 (8x8) */
  uint32_t seq;       /* frame counter since boot, per sensor */
  int16_t distance_mm[64];
  uint8_t status[64];
};

/* Mean of the valid zones among the four around the center (all four if
 * none is valid). Used for the single tofN= value in the telemetry line. */
int16_t tof_center_mm(const TofFrame &f);

class TofBank {
public:
  static constexpr unsigned kMax = UCAP_TOF_MAX;

  void begin(TwoWire *buses[kMax]);
  unsigned presentCount() const { return present_count_; }
  bool present(unsigned idx) const;
  /* Updates `out` only when a new frame is ready; otherwise leaves it as is. */
  bool poll(unsigned idx, TofFrame &out);

private:
  SparkFun_VL53L5CX sensors_[kMax];
  bool online_[kMax] = {};
  bool ranging_[kMax] = {};
  uint8_t resolution_[kMax] = {};
  uint32_t seq_[kMax] = {};
  unsigned present_count_ = 0;
};
