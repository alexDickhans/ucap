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
 * availableForWrite() never exceeds 127, while a telemetry line is ~170 B
 * and an 8x8 TOF line ~450 B. Whole lines are appended to this pending ring
 * and fed into the core's ring in chunks no larger than its free space, so
 * Serial.write() always returns at once.
 */
constexpr size_t kPend = 2048;
char g_pend[kPend];
size_t g_head = 0; /* next byte to send */
size_t g_used = 0; /* bytes pending */
uint32_t g_last_progress = 0;

uint32_t g_dropped = 0;
uint32_t g_restarts = 0;

void clear_pending() { g_head = g_used = 0; }

void pump() {
  while (g_used > 0) {
    const int room = Serial.availableForWrite();
    if (room <= 0) {
      return;
    }
    size_t chunk = g_used;
    if (chunk > kPend - g_head) {
      chunk = kPend - g_head; /* contiguous run up to the ring's end */
    }
    if (chunk > static_cast<size_t>(room)) {
      chunk = static_cast<size_t>(room);
    }
    /* chunk <= free space: the core enqueues it in one pass and returns. */
    Serial.write(reinterpret_cast<const uint8_t *>(g_pend + g_head), chunk);
    g_head = (g_head + chunk) % kPend;
    g_used -= chunk;
    g_last_progress = millis();
  }
  g_head = 0; /* empty: restart at the front to keep runs contiguous */
}

bool enqueue(const char *data, size_t n) {
  if (n > kPend - g_used) {
    return false;
  }
  if (g_used == 0) {
    g_last_progress = millis(); /* stall timer starts with fresh data */
  }
  size_t tail = (g_head + g_used) % kPend;
  for (size_t k = 0; k < n; ++k) {
    g_pend[tail] = data[k];
    tail = (tail + 1) % kPend;
  }
  g_used += n;
  return true;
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
  if (!Serial.dtr()) {
    clear_pending(); /* no host: nothing to deliver, and not a stall */
    return false;
  }
  if (n == 0 || overflow) {
    return false;
  }
  if (!enqueue(buf_, n)) {
    ++g_dropped; /* pending ring full: drop this whole line */
    pump();
    return false;
  }
  pump();
  return true;
}

void usb_tx_service() {
  if (!Serial.dtr()) {
    clear_pending();
    return;
  }
  pump();
  if (g_used > 0 && millis() - g_last_progress >= kUsbStallMs) {
    /* A host is connected but TX has taken nothing for kUsbStallMs: restart
     * the USB device, which re-initializes the CDC queues and TxState. */
    restart_usb();
  }
}

uint32_t usb_tx_dropped() { return g_dropped; }
uint32_t usb_tx_restarts() { return g_restarts; }
