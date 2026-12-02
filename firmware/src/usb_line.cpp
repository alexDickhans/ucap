#include "usb_line.h"

#include <usbd_if.h>

#include <cstring>

/* The core's CDC "host has the port open" flag (usbd_cdc_if.c). It is only
 * updated by SET_CONTROL_LINE_STATE and is NOT cleared when the USB stack is
 * restarted, so a restart would otherwise leave it stale-true. */
extern "C" volatile bool dtrState;

namespace {
constexpr uint32_t kUsbStallMs = 2000;

/*
 * The core's TX ring is only 128 bytes (2 x 64-byte packets), so
 * availableForWrite() never exceeds 127 and a telemetry line (~170 bytes)
 * can never be queued in one piece. One line is held here and fed into the
 * ring in chunks no larger than the free space, so Serial.write() always
 * returns at once.
 */
char g_pend[320];
size_t g_pend_len = 0;
size_t g_pend_off = 0;
uint32_t g_last_progress = 0;

uint32_t g_dropped = 0;
uint32_t g_restarts = 0;

void clear_pending() { g_pend_len = g_pend_off = 0; }

void pump() {
  while (g_pend_off < g_pend_len) {
    const int room = Serial.availableForWrite();
    if (room <= 0) {
      return;
    }
    size_t chunk = g_pend_len - g_pend_off;
    if (chunk > static_cast<size_t>(room)) {
      chunk = static_cast<size_t>(room);
    }
    /* chunk <= free space: the core enqueues it in one pass and returns. */
    Serial.write(reinterpret_cast<const uint8_t *>(g_pend + g_pend_off), chunk);
    g_pend_off += chunk;
    g_last_progress = millis();
  }
  clear_pending();
}

void restart_usb() {
  ++g_restarts;
  clear_pending();
  Serial.end();
  USBD_reenumerate();
  Serial.begin(115200);
  /* After re-enumeration no host has the port open yet. Without this, the
   * stale flag makes send() queue lines nobody reads, the queue fills, and
   * the watchdog restarts again every kUsbStallMs: a restart loop. With it
   * cleared, nothing is sent until a host opens the port again. */
  dtrState = false;
}
} // namespace

size_t UsbLine::write(uint8_t c) {
  if (n_ < sizeof(buf_)) {
    buf_[n_++] = static_cast<char>(c);
  } else {
    overflow_ = true;
  }
  return 1;
}

bool UsbLine::send() {
  const size_t n = n_;
  const bool overflow = overflow_;
  n_ = 0;
  overflow_ = false;
  if (n == 0 || overflow || !Serial.dtr()) {
    if (!Serial.dtr()) {
      clear_pending(); /* no host: nothing to deliver, and not a stall */
    }
    return false;
  }
  pump(); /* finish the previous line first if there is room */
  if (g_pend_off < g_pend_len) {
    ++g_dropped; /* previous line still draining: drop this one */
    return false;
  }
  memcpy(g_pend, buf_, n);
  g_pend_len = n;
  g_pend_off = 0;
  g_last_progress = millis();
  pump();
  return true;
}

void usb_tx_service() {
  if (!Serial.dtr()) {
    clear_pending();
    return;
  }
  pump();
  if (g_pend_off < g_pend_len && millis() - g_last_progress >= kUsbStallMs) {
    /* A host is connected but TX has taken nothing for kUsbStallMs: restart
     * the USB device, which re-initializes the CDC queues and TxState. */
    restart_usb();
  }
}

uint32_t usb_tx_dropped() { return g_dropped; }
uint32_t usb_tx_restarts() { return g_restarts; }
