#include "tof_vl53l5cx.h"
#include "dma_copy.h"

void TofBank::begin(TwoWire *buses[kMax]) {
  present_count_ = 0;
  for (unsigned i = 0; i < kMax; ++i) {
    online_[i] = false;
    ranging_[i] = false;
    if (!buses[i]) {
      continue;
    }
    /* SparkFun default 7-bit address is (DEFAULT_I2C_ADDR >> 1) == 0x29. */
    if (!sensors_[i].begin(0x29, *buses[i])) {
      continue;
    }
    if (!sensors_[i].isConnected()) {
      continue;
    }
    /* Depth image at TOF_RESOLUTION / TOF_RANGING_HZ. Resolution must be set
     * before the frequency (the allowed maximum depends on it). */
    if (!sensors_[i].setResolution(TOF_RESOLUTION)) {
      continue;
    }
    resolution_[i] = TOF_RESOLUTION;
    sensors_[i].setRangingFrequency(TOF_RANGING_HZ);
    if (!sensors_[i].startRanging()) {
      continue;
    }
    online_[i] = true;
    ranging_[i] = true;
    ++present_count_;
  }
}

bool TofBank::present(unsigned idx) const {
  return idx < kMax && online_[idx];
}

bool TofBank::poll(unsigned idx, TofFrame &out) {
  if (!present(idx) || !ranging_[idx]) {
    out = {};
    return false;
  }
  if (!sensors_[idx].isDataReady()) {
    return false;
  }
  VL53L5CX_ResultsData data{};
  if (!sensors_[idx].getRangingData(&data)) {
    return false;
  }
  /* Resolution was set once in begin(); avoid an I2C read per frame. */
  const uint8_t res = resolution_[idx];
  out.resolution = res;
  const unsigned n = (res == 64) ? 64u : 16u;
  dma_copy(out.distance_mm, data.distance_mm, n * sizeof(int16_t));
  dma_copy(out.status, data.target_status, n * sizeof(uint8_t));
  out.seq = ++seq_[idx];
  out.valid = true;
  return true;
}

int16_t tof_center_mm(const TofFrame &f) {
  const unsigned w = (f.resolution == 64) ? 8u : 4u;
  const unsigned r0 = w / 2 - 1, c0 = w / 2 - 1;
  const unsigned idx[4] = {r0 * w + c0, r0 * w + c0 + 1, (r0 + 1) * w + c0, (r0 + 1) * w + c0 + 1};
  int32_t sum = 0, sum_all = 0;
  unsigned n = 0;
  for (unsigned k = 0; k < 4; ++k) {
    sum_all += f.distance_mm[idx[k]];
    if (tof_status_valid(f.status[idx[k]])) {
      sum += f.distance_mm[idx[k]];
      ++n;
    }
  }
  return static_cast<int16_t>(n ? sum / static_cast<int32_t>(n) : sum_all / 4);
}
