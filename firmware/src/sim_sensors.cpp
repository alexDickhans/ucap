/* FAKE sensor data — env:ucap_sim only. See include/sim_sensors.h. */
#if UCAP_SIMULATE_SENSORS

#include "sim_sensors.h"

#include <cmath>

namespace {
constexpr float kTwoPi = 6.2831853f;
uint32_t g_seq[TofBank::kMax] = {};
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
  /* Background wall: center distance sweeps 100..1000 mm (5 s sawtooth,
   * offset per sensor), tilted so the grid has a left-right gradient. */
  const uint32_t t = (now_ms + idx * (5000u / 3u)) % 5000u;
  const int32_t base = 100 + static_cast<int32_t>((900u * t) / 5000u);
  /* A closer "object" (3x3 zones, 40% of the wall distance) circling the
   * grid every 4 s, so motion is visible in the image. */
  const float a = kTwoPi * static_cast<float>(now_ms % 4000u) / 4000.0f;
  const int obj_r = 3 + static_cast<int>(2.5f * std::sin(a));
  const int obj_c = 3 + static_cast<int>(2.5f * std::cos(a));
  out = {};
  out.valid = true;
  out.resolution = TOF_RESOLUTION;
  out.seq = ++g_seq[idx];
  for (int r = 0; r < 8; ++r) {
    for (int c = 0; c < 8; ++c) {
      const unsigned z = static_cast<unsigned>(r * 8 + c);
      int32_t mm = base + (c - 4) * 12;
      if (r >= obj_r - 1 && r <= obj_r + 1 && c >= obj_c - 1 && c <= obj_c + 1) {
        mm = base * 4 / 10;
      }
      out.distance_mm[z] = static_cast<int16_t>(mm);
      out.status[z] = 5; /* VL53L5CX "range valid" */
    }
  }
  out.status[0] = 255; /* one zone flagged invalid, to exercise that path */
  return true;
}

#endif /* UCAP_SIMULATE_SENSORS */
