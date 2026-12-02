/* FAKE sensor data — env:ucap_sim only. See include/sim_sensors.h. */
#if UCAP_SIMULATE_SENSORS

#include "sim_sensors.h"

#include <cmath>

namespace {
constexpr float kTwoPi = 6.2831853f;
constexpr uint32_t kTofFramePeriodMs = 1000u / 15u;
uint32_t g_last_frame_ms[TofBank::kMax] = {};
} // namespace

MagSample sim_mag_read(uint32_t now_ms) {
  const float phase = kTwoPi * static_cast<float>(now_ms % 10000u) / 10000.0f;
  MagSample s{};
  s.valid = true;
  s.x_uT = 20.0f * std::cos(phase);
  s.y_uT = 20.0f * std::sin(phase);
  s.z_uT = -40.0f;
  return s;
}

bool sim_tof_poll(unsigned idx, uint32_t now_ms, TofFrame &out) {
  if (idx >= TofBank::kMax || (now_ms - g_last_frame_ms[idx]) < kTofFramePeriodMs) {
    return false;
  }
  g_last_frame_ms[idx] = now_ms;
  const uint32_t t = (now_ms + idx * (5000u / 3u)) % 5000u;
  const int16_t mm = static_cast<int16_t>(100 + (900u * t) / 5000u);
  out = {};
  out.valid = true;
  out.resolution = 16;
  for (unsigned z = 0; z < 16; ++z) {
    out.distance_mm[z] = mm;
    out.status[z] = 5; /* VL53L5CX "range valid" */
  }
  return true;
}

#endif /* UCAP_SIMULATE_SENSORS */
