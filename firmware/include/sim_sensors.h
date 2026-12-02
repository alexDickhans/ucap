#pragma once

/*
 * FAKE magnetometer and ToF data for testing the USB/ROS path without the
 * sensors attached. Built ONLY in env:ucap_sim (UCAP_SIMULATE_SENSORS=1).
 *
 * Every telemetry line from that build starts with "SIM=mag,tof ". The ROS
 * node drops those values unless allow_simulated is true, and even then
 * publishes them only under simulated/ topics with *_SIMULATED frame ids.
 * A host without SIM support does not recognize the line at all.
 *
 * The values are synthetic patterns, not measurements:
 *   mag  — a vector rotating in XY (|B| = 20 uT, 10 s period), z = -40 uT
 *   tofN — grid at TOF_RESOLUTION / TOF_RANGING_HZ (4x4 @ 60 Hz): a wall
 *          whose center sweeps 100..1000 mm (5 s sawtooth, each sensor offset
 *          by a third of the period), tilted left-right, with a closer
 *          "object" circling every 4 s; zone 0 is flagged invalid (255)
 */

#include "lis3mdl.h"
#include "tof_vl53l5cx.h"

#include <cstdint>

#ifndef UCAP_SIMULATE_SENSORS
#error "sim_sensors is only for env:ucap_sim (UCAP_SIMULATE_SENSORS=1)"
#endif

/* Sources this build fakes, as printed after "SIM=". */
static constexpr const char *SIM_SOURCES = "mag,tof";

MagSample sim_mag_read(uint32_t now_ms);
/* Fills `out` with a new fake frame at 15 Hz; returns false between frames. */
bool sim_tof_poll(unsigned idx, uint32_t now_ms, TofFrame &out);
