#pragma once

#include <cstdint>

/*
 * STAT LED (D1, PA5): off in normal running, lit only for key moments.
 *
 *   Event              Pattern
 *   PowerUp            solid while setup() runs (stat_led_boot_begin/end)
 *   SensorFound        one 120 ms blink per I2C sensor found at boot
 *   HostConnected      two quick blinks (USB host opened the port: ROS
 *                      node, cap_plot.py, a terminal — anything raising DTR)
 *   HostDisconnected   one 400 ms blink
 *   Bootloader         solid on, left lit through the jump into DFU
 *   Simulated          three slow 300 ms blinks at boot (env:ucap_sim only)
 *
 * Patterns are non-blocking: call stat_led_update() from loop().
 */

enum class LedEvent : uint8_t {
  SensorFound,
  HostConnected,
  HostDisconnected,
  Simulated,          /* three slow blinks at boot: sim firmware */
};

void stat_led_init();
void stat_led_set(bool on);

void stat_led_boot_begin();   /* LED on: power-up / init in progress */
void stat_led_boot_end();     /* LED off, then play queued boot patterns */
void stat_led_event(LedEvent e);
void stat_led_update();       /* advance patterns; call often */

/* Watch the USB CDC DTR line and raise Host(Dis)Connected on changes. */
void stat_led_poll_usb_host();
