#pragma once

/*
 * Non-blocking USB CDC telemetry.
 *
 * STM32duino's Serial.write() loops until every byte is queued, and only
 * gives up when CDC_connected() goes false. A host opening the port resets
 * the core's transmit timer even while a transfer is still in flight, so if
 * a host closed the port mid-packet (e.g. a killed ROS node) and the
 * transfer never completes, CDC_connected() stays true, the queue never
 * drains, and write() spins forever: the main loop stops while USB still
 * enumerates. Seen on hardware after killing the ROS node on a Linux VM.
 *
 * UsbLine builds one line in RAM. send() appends it whole to a 2 KB pending
 * ring (or drops and counts it if it doesn't fit), which send() and
 * usb_tx_service() feed into the core's 128-byte TX ring in chunks no larger
 * than its free space, so loop() never blocks on USB. 2 KB holds several
 * 8x8 TOF lines (~450 B each) plus a telemetry line.
 * usb_tx_service() restarts the USB stack if lines keep being dropped for
 * kUsbStallMs while a host is connected; the host re-opens the port. A
 * restart clears the core's DTR flag, so it happens at most once per stall
 * and output resumes only when a host opens the port again.
 */

#include <Arduino.h>

class UsbLine : public Print {
public:
  size_t write(uint8_t c) override;
  using Print::write;
  /* Queue the buffered line (include the newline via println) or drop it.
   * Returns true if queued. Clears the buffer either way. */
  bool send();

private:
  char buf_[640];
  size_t n_ = 0;
  bool overflow_ = false;
};

void usb_tx_service();          /* call from loop(): stall watchdog */
uint32_t usb_tx_dropped();      /* lines dropped (no room in TX queue) */
uint32_t usb_tx_restarts();     /* USB stack restarts by the watchdog */
