#include "stat_led.h"
#include "board_pins.h"

#include <Arduino.h>

namespace {

struct Pattern {
  uint8_t count;   /* blinks */
  uint16_t on_ms;
  uint16_t off_ms;
};

constexpr unsigned kQueue = 8;
Pattern g_queue[kQueue];
unsigned g_head = 0, g_len = 0;

bool g_booting = false;
bool g_active = false;   /* a pattern is playing */
bool g_lit = false;
uint8_t g_left = 0;
uint32_t g_t = 0;
Pattern g_cur{};

bool g_host = false;

void write(bool on) { digitalWrite(PIN_STAT_LED, on ? HIGH : LOW); }

void push(Pattern p) {
  if (g_len == kQueue) {
    return; /* drop: LED feedback is best-effort */
  }
  g_queue[(g_head + g_len) % kQueue] = p;
  ++g_len;
}

Pattern pattern_for(LedEvent e) {
  switch (e) {
  case LedEvent::SensorFound:
    return {1, 120, 180};
  case LedEvent::HostConnected:
    return {2, 70, 90};
  case LedEvent::Simulated:
    return {3, 300, 300};
  case LedEvent::HostDisconnected:
  default:
    return {1, 400, 200};
  }
}

} // namespace

void stat_led_init() {
  pinMode(PIN_STAT_LED, OUTPUT);
  write(false);
}

void stat_led_set(bool on) { write(on); }

void stat_led_boot_begin() {
  g_booting = true;
  write(true);
}

void stat_led_boot_end() {
  g_booting = false;
  write(false);
  g_active = false;
  g_t = millis(); /* short dark gap before boot patterns */
}

void stat_led_event(LedEvent e) { push(pattern_for(e)); }

void stat_led_update() {
  if (g_booting) {
    return;
  }
  const uint32_t now = millis();
  if (!g_active) {
    if (g_len == 0 || (now - g_t) < 250) {
      return;
    }
    g_cur = g_queue[g_head];
    g_head = (g_head + 1) % kQueue;
    --g_len;
    g_left = g_cur.count;
    g_active = true;
    g_lit = true;
    g_t = now;
    write(true);
    return;
  }
  if (g_lit && (now - g_t) >= g_cur.on_ms) {
    g_lit = false;
    g_t = now;
    write(false);
  } else if (!g_lit && (now - g_t) >= g_cur.off_ms) {
    if (--g_left == 0) {
      g_active = false; /* g_t marks the gap before the next pattern */
      return;
    }
    g_lit = true;
    g_t = now;
    write(true);
  }
}

void stat_led_poll_usb_host() {
  const bool host = Serial.dtr();
  if (host != g_host) {
    g_host = host;
    stat_led_event(host ? LedEvent::HostConnected : LedEvent::HostDisconnected);
  }
}
