#!/usr/bin/env bash
# Flash uCap over USB DFU, with no BOOT0 jumper when firmware is running.
#
#   tools/flash.sh [firmware.bin] [serial-port]
#
# - Board already in DFU (0483:df11): flash it.
# - Board running uCap firmware: send 'B' on its CDC port so it jumps to the
#   ROM bootloader, wait for DFU, then flash.
# - Blank board or firmware without the 'B' command: hold PB8 (R10) to 3V3
#   (TP4) while plugging in, once.
set -euo pipefail

BIN="${1:-.pio/build/ucap/firmware.bin}"
PORT="${2:-}"
[ -f "$BIN" ] || { echo "no such file: $BIN (build first: pio run)" >&2; exit 1; }

# dfu-util -l can occasionally hang in libusb while a device is mid-
# enumeration; give each probe a 5 s watchdog so the script never stalls.
in_dfu() {
  local out
  out=$(
    dfu-util -l 2>/dev/null &
    pid=$!
    ( sleep 5; kill "$pid" 2>/dev/null ) >/dev/null 2>&1 &
    watchdog=$!
    wait "$pid" 2>/dev/null
    kill "$watchdog" 2>/dev/null
  )
  grep -q '0483:df11' <<<"$out"
}

if ! in_dfu; then
  if [ -z "$PORT" ]; then
    PORT=$(ls /dev/cu.usbmodem* /dev/ttyACM* 2>/dev/null | head -1 || true)
  fi
  if [ -z "$PORT" ]; then
    echo "no DFU device and no serial port; use the BOOT0 jumper once" >&2
    exit 1
  fi
  echo "asking $PORT to enter the bootloader"
  if [ "$(uname)" = Darwin ]; then stty -f "$PORT" 115200 raw -echo; else stty -F "$PORT" 115200 raw -echo; fi
  printf 'B' > "$PORT"
  for _ in $(seq 1 50); do in_dfu && break; sleep 0.2; done
  in_dfu || { echo "board did not enter DFU (old firmware? use the jumper)" >&2; exit 1; }
fi

echo "flashing $BIN"
# dfu-util reports a get_status error after :leave because the chip resets
# into the new firmware; success is the "File downloaded" line.
out=$(dfu-util -d 0483:df11 -a 0 -s 0x08000000:leave -D "$BIN" 2>&1 || true)
if grep -q 'File downloaded successfully' <<<"$out"; then
  echo "done"
else
  echo "$out" >&2
  exit 1
fi
