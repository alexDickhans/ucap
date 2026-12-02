#!/usr/bin/env python3
"""uCap board check: live ToF depth images and sensor status in a browser.

    python3 tools/ucap_check.py [--http 8766] [--port /dev/cu.usbmodemXXXX ...]

Opens every uCap it finds (/dev/cu.usbmodem* or /dev/ttyACM*), several at
once, and serves a page at http://localhost:8766 with, per board:

- serial number, firmware (REAL, or SIMULATED when lines carry SIM=), rates
- each ToF socket (J4/J5/J6 = tof0/1/2): detected or not, a live heat map of
  the full depth grid with mm per zone, invalid zones hatched with their
  VL53L5CX status, frame rate, dropped frames
- a per-sensor checklist (detected, streaming, valid zones, motion seen)
- capacitance (sense pad) with a 60 s trend and a touch check
- magnetometer (J3) x/y/z and |B| with a 60 s trend, plausibility and
  change checks
- USB health

It parses lines with ros2/ucap_sensor/ucap_sensor/serial_parser.py, the same
code the ROS node uses, so the page shows exactly what ROS would receive.
Standard library only. Close it before running the ROS node or cap_plot.py:
two readers on one port each get part of the stream.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import pathlib
import queue
import select
import statistics
import sys
import termios
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Share the ROS node's parser so the protocol can't drift.
_PKG = pathlib.Path(__file__).resolve().parents[2] / 'ros2' / 'ucap_sensor'
sys.path.insert(0, str(_PKG))
from ucap_sensor.serial_parser import (  # noqa: E402
    TOF_VALID_STATUS, parse_telemetry_line, parse_tof_grid_line)

SOCKETS = ['J4', 'J5', 'J6']           # tof0..2 (J3 is magnetometer-only)
MOTION_MM = 100                         # median swing that counts as "motion seen"
MIN_FPS = 10.0
MIN_VALID_FRAC = 0.75
HISTORY_S = 60.0                        # trend window for capacitance / magnetometer
TOUCH_PF = 5.0                          # rise over baseline that counts as a touch
MAG_MIN_UT, MAG_MAX_UT = 20.0, 100.0    # plausible |B| for Earth's field + local
MAG_CHANGE_UT = 10.0                    # any-axis swing that counts as "change seen"


def board_id(path: str) -> str:
    # Linux: read the USB serial number from sysfs (works for /dev/ttyACM*
    # and udev symlinks such as /dev/ucap).
    tty = os.path.basename(os.path.realpath(path))
    serial = pathlib.Path('/sys/class/tty') / tty / 'device' / '..' / 'serial'
    try:
        return serial.resolve().read_text().strip()
    except OSError:
        pass
    name = os.path.basename(path)
    if name.startswith('cu.usbmodem'):
        sid = name[len('cu.usbmodem'):]
        return sid[:-1] if sid.endswith('1') and len(sid) > 12 else sid
    return name


def open_serial(path: str) -> int:
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    a = termios.tcgetattr(fd)
    a[0] = a[1] = a[3] = 0
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    a[4] = a[5] = termios.B115200
    termios.tcsetattr(fd, termios.TCSANOW, a)
    return fd


class Sensor:
    """Live state and checklist for one ToF socket."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.grid = None            # latest TofGrid as dict
        self.present = None         # from telemetry: True / False / None (unknown)
        self.times: list[float] = []
        self.last_seq = None
        self.dropped = 0
        self.frames = 0
        self.med_min = None
        self.med_max = None

    def on_grid(self, g, now: float) -> None:
        # seq gaps while we're continuously connected are real drops. A lower
        # seq means the board rebooted; last_seq is also cleared on reconnect
        # (frames made while no host had the port open are never sent).
        if self.last_seq is not None and g.seq > self.last_seq + 1:
            self.dropped += g.seq - self.last_seq - 1
        self.last_seq = g.seq
        self.frames += 1
        self.times = [t for t in self.times if now - t < 2.0] + [now]
        valid = [d for z, d in enumerate(g.distance_mm) if g.status[z] in TOF_VALID_STATUS]
        med = statistics.median(valid) if valid else None
        if med is not None:
            self.med_min = med if self.med_min is None else min(self.med_min, med)
            self.med_max = med if self.med_max is None else max(self.med_max, med)
        self.grid = {
            'w': g.width, 'h': g.height, 'seq': g.seq, 'mm': g.distance_mm,
            'st': g.status, 'valid': len(valid), 'n': len(g.distance_mm),
            'min': min(valid) if valid else None, 'max': max(valid) if valid else None,
            'median': med, 't': now,
        }

    def snapshot(self, now: float) -> dict:
        fps = 0.0
        recent = [t for t in self.times if now - t < 2.0]
        if len(recent) >= 2:
            fps = (len(recent) - 1) / (recent[-1] - recent[0])
        g = self.grid
        stale = g is None or now - g['t'] > 1.0
        swing = (self.med_max - self.med_min) if self.med_min is not None else 0
        checks = {
            'detected': bool(self.present) or (g is not None and not stale),
            'streaming': fps >= MIN_FPS and not stale,
            'valid': g is not None and not stale and g['valid'] >= MIN_VALID_FRAC * g['n'],
            'motion': swing >= MOTION_MM,
        }
        return {'present': self.present, 'grid': g, 'stale': stale, 'fps': round(fps, 1),
                'dropped': self.dropped, 'frames': self.frames, 'swing': swing,
                'checks': checks, 'pass': all(checks.values())}


class Board:
    def __init__(self, path: str) -> None:
        self.path = path
        self.id = board_id(path)
        self.connected = False
        self.error = ''
        self.sensors = [Sensor() for _ in SOCKETS]
        self.tele = None
        self.tele_times: list[float] = []
        self.simulated: set[str] = set()
        self.boot: list[str] = []
        self.last_rx = 0.0
        self.lock = threading.Lock()
        self.emit = lambda msg: None        # set by Registry: push to browsers
        self.cap_hist: deque = deque()      # (t, pF)
        self.mag_hist: deque = deque()      # (t, x, y, z) uT
        self._reset_checks_unlocked()

    def _reset_checks_unlocked(self) -> None:
        self.cap_base = None                # baseline pF (median of first samples)
        self.cap_base_samples: list[float] = []
        self.cap_peak_rise = 0.0
        self.mag_lo = None                  # per-axis min / max since reset
        self.mag_hi = None

    def on_connect(self) -> None:
        with self.lock:
            for s in self.sensors:
                s.last_seq = None

    def reset_tests(self) -> None:
        with self.lock:
            self._reset_checks_unlocked()
            for s in self.sensors:
                s.med_min = s.med_max = None
                s.dropped = 0
                s.frames = 0

    def on_line(self, line: str) -> None:
        now = time.time()
        with self.lock:
            self.last_rx = now
            g = parse_tof_grid_line(line)
            if g is not None:
                if 0 <= g.index < len(self.sensors):
                    self.sensors[g.index].on_grid(g, now)
                    # Push every frame to the page as it arrives (full rate).
                    self.emit({'t': 'tof', 'id': self.id, 'i': g.index, 'seq': g.seq,
                               'w': g.width, 'h': g.height,
                               'mm': g.distance_mm, 'st': g.status})
                if g.simulated:
                    self.simulated |= set(g.simulated)
                return
            t = parse_telemetry_line(line)
            if t is not None:
                self.simulated = set(t.simulated)
                self.tele_times = [x for x in self.tele_times if now - x < 3.0] + [now]
                for i, r in enumerate(t.tof[:len(self.sensors)]):
                    self.sensors[i].present = r.present
                self._on_cap_mag(t, now)
                self.tele = {
                    'c_pf': None if t.capacitance_fF is None else t.capacitance_fF / 1000.0,
                    'cap_valid': t.capacitance_valid, 'mag': t.mag_uT,
                    'sense_v': t.sense_v, 'vth_v': t.vth_v,
                    'usb_drop': _field(line, 'usb_drop'), 'usb_rst': _field(line, 'usb_rst'),
                    'cap_n': _field(line, 'cap_n'), 'cap_sd_ff': _field(line, 'cap_sd_fF'),
                    'loop_max_us': _field(line, 'loop_max_us'),
                }
                return
            if line.strip():
                self.boot = (self.boot + [line.strip()])[-8:]

    def _on_cap_mag(self, t, now: float) -> None:
        while self.cap_hist and now - self.cap_hist[0][0] > HISTORY_S:
            self.cap_hist.popleft()
        while self.mag_hist and now - self.mag_hist[0][0] > HISTORY_S:
            self.mag_hist.popleft()
        if t.capacitance_valid and t.capacitance_fF is not None:
            pf = t.capacitance_fF / 1000.0
            self.cap_hist.append((now, pf))
            if self.cap_base is None:
                self.cap_base_samples.append(pf)
                if len(self.cap_base_samples) >= 10:      # ~2 s at 5 Hz
                    self.cap_base = statistics.median(self.cap_base_samples)
            else:
                recent = [v for _, v in list(self.cap_hist)[-3:]]
                rise = statistics.median(recent) - self.cap_base
                self.cap_peak_rise = max(self.cap_peak_rise, rise)
        if t.mag_valid and t.mag_uT is not None:
            x, y, z = t.mag_uT
            self.mag_hist.append((now, x, y, z))
            self.mag_lo = list(t.mag_uT) if self.mag_lo is None else [min(a, b) for a, b in zip(self.mag_lo, t.mag_uT)]
            self.mag_hi = list(t.mag_uT) if self.mag_hi is None else [max(a, b) for a, b in zip(self.mag_hi, t.mag_uT)]

    def _cap_mag_snapshot(self, now: float) -> tuple:
        cap_recent = [v for ts, v in self.cap_hist if now - ts < 2.0]
        cap = {
            'hist': [[round(ts - now, 2), round(v, 3)] for ts, v in self.cap_hist],
            'base': self.cap_base, 'peak_rise': round(self.cap_peak_rise, 2),
            'checks': {'streaming': len(cap_recent) >= 3,
                       'touch': self.cap_peak_rise >= TOUCH_PF},
        }
        cap['pass'] = all(cap['checks'].values())
        mag_recent = [m for m in self.mag_hist if now - m[0] < 2.0]
        last = self.mag_hist[-1] if self.mag_hist else None
        bmag = (sum(v * v for v in last[1:]) ** 0.5) if last else None
        swing = max(h - l for h, l in zip(self.mag_hi, self.mag_lo)) if self.mag_lo else 0.0
        mag = {
            'hist': [[round(m[0] - now, 2), m[1], m[2], m[3]] for m in self.mag_hist],
            'b': None if bmag is None else round(bmag, 1), 'swing': round(swing, 1),
            'checks': {'detected': bool(mag_recent),
                       'plausible': bmag is not None and bool(mag_recent) and MAG_MIN_UT <= bmag <= MAG_MAX_UT,
                       'change': swing >= MAG_CHANGE_UT},
        }
        mag['pass'] = all(mag['checks'].values())
        return cap, mag

    def snapshot(self) -> dict:
        now = time.time()
        with self.lock:
            cap, mag = self._cap_mag_snapshot(now)
            rate = 0.0
            tt = [x for x in self.tele_times if now - x < 3.0]
            if len(tt) >= 2:
                rate = (len(tt) - 1) / (tt[-1] - tt[0])
            return {
                'id': self.id, 'path': self.path, 'connected': self.connected,
                'error': self.error, 'stale': now - self.last_rx > 2.0,
                'simulated': sorted(self.simulated), 'tele': self.tele,
                'tele_rate': round(rate, 1), 'boot': self.boot,
                'cap': cap, 'mag': mag,
                'sensors': [s.snapshot(now) for s in self.sensors],
            }


def _field(line: str, key: str):
    for tok in line.split():
        if tok.startswith(key + '='):
            v = tok.split('=', 1)[1]
            return int(v) if v.isdigit() else v
    return None


class Registry:
    def __init__(self, fixed: list[str]) -> None:
        self.fixed = fixed
        self.boards: dict[str, Board] = {}
        self.lock = threading.Lock()
        self.subs: list[queue.Queue] = []
        self.subs_lock = threading.Lock()

    def publish(self, msg: dict) -> None:
        with self.subs_lock:
            subs = list(self.subs)
        for q in subs:
            try:
                q.put_nowait(msg)
            except queue.Full:
                pass  # slow browser: drop this frame rather than lag

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=600)
        with self.subs_lock:
            self.subs.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self.subs_lock:
            if q in self.subs:
                self.subs.remove(q)

    def discover(self) -> None:
        paths = self.fixed or sorted(glob.glob('/dev/cu.usbmodem*') + glob.glob('/dev/ttyACM*'))
        for p in paths:
            with self.lock:
                known = p in self.boards
                if not known:
                    self.boards[p] = Board(p)
                    self.boards[p].emit = self.publish
            if not known:
                threading.Thread(target=reader, args=(self.boards[p],), daemon=True).start()

    def snapshot(self) -> list[dict]:
        with self.lock:
            boards = list(self.boards.values())
        now = time.time()
        # Hide boards unplugged for >10 s so cards don't pile up while swapping
        # boards; the reader keeps watching and the card returns on replug.
        live = [b for b in boards if b.connected or now - b.last_rx < 10.0]
        return sorted((b.snapshot() for b in live), key=lambda s: s['id'])

    def find(self, bid: str):
        with self.lock:
            return next((b for b in self.boards.values() if b.id == bid), None)


def reader(board: Board) -> None:
    while True:
        if not os.path.exists(board.path):
            board.connected = False
            board.error = 'unplugged'
            time.sleep(0.5)
            continue
        try:
            fd = open_serial(board.path)
        except OSError as exc:
            board.connected = False
            board.error = f'cannot open: {exc}'
            time.sleep(1.0)
            continue
        board.connected, board.error = True, ''
        board.on_connect()
        buf = b''
        try:
            while True:
                r, _, _ = select.select([fd], [], [], 1.0)
                if not r:
                    if not os.path.exists(board.path):
                        raise OSError('device gone')
                    continue
                chunk = os.read(fd, 8192)
                if not chunk:
                    raise OSError('device closed')
                buf += chunk
                while b'\n' in buf:
                    raw, buf = buf.split(b'\n', 1)
                    board.on_line(raw.decode('utf-8', 'replace').strip())
                if len(buf) > 8192:
                    buf = b''  # garbage without newlines: resync
        except OSError as exc:
            board.connected = False
            board.error = str(exc)
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
        time.sleep(0.5)


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>uCap Board Check</title>
<style>
:root{
  --surface:#fcfcfb;--page:#f4f4f2;--card:#ffffff;--border:#e3e2dd;
  --text:#0b0b0b;--text2:#52514e;--muted:#898781;
  --good:#008300;--bad:#c62a2a;--warn:#b26b00;--sim:#c62a2a;
  --neutral:#f0efec;--hatch:#bdbbb4;
  --s1:#2a78d6;--s2:#eb6834;--s3:#1baf7a;--gridline:#ebeae5;
}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){
  --surface:#1a1a19;--page:#121211;--card:#1e1e1c;--border:#34342f;
  --text:#f0efec;--text2:#c3c2b7;--muted:#898781;
  --good:#0ca30c;--bad:#ff6b6b;--warn:#e0a030;--sim:#ff6b6b;
  --neutral:#383835;--hatch:#5d5c56;
  --s1:#3987e5;--s2:#d95926;--s3:#199e70;--gridline:#2c2c29;}}
:root[data-theme="dark"]{
  --surface:#1a1a19;--page:#121211;--card:#1e1e1c;--border:#34342f;
  --text:#f0efec;--text2:#c3c2b7;--muted:#898781;
  --good:#0ca30c;--bad:#ff6b6b;--warn:#e0a030;--sim:#ff6b6b;
  --neutral:#383835;--hatch:#5d5c56;
  --s1:#3987e5;--s2:#d95926;--s3:#199e70;--gridline:#2c2c29;}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--text);font:14px/1.4 -apple-system,system-ui,sans-serif}
header{display:flex;flex-wrap:wrap;gap:8px 20px;align-items:center;padding:14px 16px}
h1{font-size:17px;margin:0;font-weight:600}
.sub{color:var(--text2);font-size:12px}
.controls{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-left:auto}
button,select{font:inherit;font-size:13px;border:1px solid var(--border);background:var(--card);color:var(--text);border-radius:6px;padding:4px 10px;cursor:pointer}
.legend{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--text2)}
.bar{width:140px;height:10px;border-radius:3px}
.sw{width:14px;height:14px;border-radius:3px;display:inline-block;vertical-align:middle}
main{padding:0 16px 24px;display:grid;gap:16px}
.empty{color:var(--text2);padding:40px 0;text-align:center}
.card{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px}
.top{display:flex;flex-wrap:wrap;gap:6px 18px;align-items:baseline}
.top h2{margin:0;font-size:16px;font-weight:600;font-variant-numeric:tabular-nums}
.chip{font-size:12px;border-radius:999px;padding:1px 9px;border:1px solid var(--border);color:var(--text2)}
.chip.ok{color:var(--good);border-color:currentColor}
.chip.bad{color:var(--bad);border-color:currentColor}
.chip.sim{color:#fff;background:var(--sim);border-color:var(--sim);font-weight:600}
.facts{display:flex;flex-wrap:wrap;gap:4px 22px;margin:8px 0 2px;color:var(--text2);font-size:13px}
.facts b{color:var(--text);font-weight:600;font-variant-numeric:tabular-nums}
.simbar{margin:10px 0 0;padding:8px 10px;border-radius:6px;border:1px solid var(--sim);color:var(--sim);font-weight:600}
.sensors{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px;margin-top:12px}
.big{font-size:22px;font-weight:600;font-variant-numeric:tabular-nums}
.big small{font-size:13px;font-weight:400;color:var(--text2)}
svg.trend{width:100%;height:96px;display:block;margin:6px 0 2px;overflow:visible}
svg.trend .gl{stroke:var(--gridline);stroke-width:1}
svg.trend text{fill:var(--muted);font-size:9px}
svg.trend path.ln{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
svg.trend .base{stroke:var(--muted);stroke-dasharray:3 3;stroke-width:1}
.keys{display:flex;gap:12px;font-size:12px;color:var(--text2)}
.keys i{display:inline-block;width:12px;height:2px;vertical-align:middle;margin-right:4px}
.tofs{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:14px;margin-top:12px}
.tof{border:1px solid var(--border);border-radius:8px;padding:10px;background:var(--surface)}
.tof h3{margin:0 0 6px;font-size:14px;font-weight:600;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.grid{display:grid;gap:2px;width:100%;max-width:340px;aspect-ratio:1;margin:6px 0}
.cell{border-radius:3px;display:flex;align-items:center;justify-content:center;font-size:10px;font-variant-numeric:tabular-nums;position:relative;min-width:0;overflow:hidden}
.cell.inv{background:repeating-linear-gradient(45deg,var(--neutral) 0 4px,var(--hatch) 4px 5px)!important;color:var(--text2)!important}
.note{font-size:12px;color:var(--text2);margin:4px 0}
.stats{display:flex;flex-wrap:wrap;gap:2px 14px;font-size:12px;color:var(--text2)}
.stats b{color:var(--text);font-variant-numeric:tabular-nums;font-weight:600}
ul.checks{list-style:none;padding:0;margin:8px 0 0;font-size:12px;display:grid;gap:2px}
ul.checks li::before{display:inline-block;width:16px;font-weight:700}
ul.checks li.y::before{content:"✓";color:var(--good)}
ul.checks li.n::before{content:"·";color:var(--muted)}
.verdict{font-size:12px;font-weight:700;border-radius:4px;padding:1px 7px}
.verdict.pass{color:#fff;background:var(--good)}
.verdict.wait{color:var(--text2);border:1px solid var(--border)}
#tip{position:fixed;pointer-events:none;background:var(--card);border:1px solid var(--border);border-radius:6px;padding:6px 8px;font-size:12px;box-shadow:0 2px 10px rgba(0,0,0,.15);display:none;z-index:9}
footer{color:var(--muted);font-size:12px;padding:0 16px 16px}
</style></head><body>
<header>
 <div><h1>uCap Board Check</h1><div class="sub" id="status">connecting…</div></div>
 <div class="controls">
  <span class="legend">near <span class="bar" id="bar"></span> far
   <span><span class="sw" style="background:repeating-linear-gradient(45deg,var(--neutral) 0 4px,var(--hatch) 4px 5px)"></span> invalid</span></span>
  <label class="legend">range <select id="range">
   <option value="1000">0–1 m</option><option value="2000" selected>0–2 m</option>
   <option value="4000">0–4 m</option><option value="0">auto</option></select></label>
  <button id="reset">Reset checks</button>
 </div>
</header>
<main id="boards"><div class="empty">Looking for uCap boards on USB…</div></main>
<footer>ToF on J4/J5/J6 only (J3 is the magnetometer socket). Sensors are detected at power-up: if one stays "not detected", replug the board's USB.
Zones in ST order, row-major, as published on ROS tof&lt;N&gt;/depth.</footer>
<div id="tip"></div>
<script>
const RAMP=['#cde2fb','#b7d3f6','#9ec5f4','#86b6ef','#6da7ec','#5598e7','#3987e5','#2a78d6','#256abf','#1c5cab','#184f95','#104281','#0d366b'];
const STATUS={0:'not updated',1:'signal too low (SNR)',2:'target phase',3:'sigma too high',4:'target consistency failed',5:'valid',6:'wrap-around not performed',7:'rate consistency failed',8:'signal rate too low',9:'valid (large pulse)',10:'valid, no target before',11:'measurement consistency failed',12:'blurred by other target',13:'inconsistent secondary data',255:'no target detected'};
const VALID=new Set([5,9]);
const $=s=>document.querySelector(s);
const dark=()=>matchMedia('(prefers-color-scheme: dark)').matches&&document.documentElement.dataset.theme!=='light'||document.documentElement.dataset.theme==='dark';
function hex2rgb(h){return [1,3,5].map(i=>parseInt(h.slice(i,i+2),16))}
function mix(a,b,t){return a.map((v,i)=>Math.round(v+(b[i]-v)*t))}
// proximity p in [0,1]: 1 = nearest. Light: near=dark end; dark: reversed so far recedes.
function color(p){const r=dark()?[...RAMP].reverse():RAMP;const x=Math.max(0,Math.min(1,p))*(r.length-1);const i=Math.min(r.length-2,Math.floor(x));return mix(hex2rgb(r[i]),hex2rgb(r[i+1]),x-i)}
function ink(rgb){const l=(0.2126*rgb[0]+0.7152*rgb[1]+0.0722*rgb[2])/255;return l>0.55?'#0b0b0b':'#f0efec'}
function drawBar(){const r=dark()?[...RAMP].reverse():RAMP;$('#bar').style.background=`linear-gradient(90deg,${[...r].reverse().join(',')})`}
const cards={};
function el(tag,cls,html){const e=document.createElement(tag);if(cls)e.className=cls;if(html!==undefined)e.innerHTML=html;return e}
function makeCard(b){
  const c=el('section','card');c.innerHTML=`<div class="top"><h2></h2><span class="chip fw"></span><span class="chip conn"></span><span class="sub path"></span></div>
  <div class="facts"></div><div class="simbar" hidden></div>
  <div class="sensors">
   <div class="tof cap"><h3>Capacitance · sense pad H1 <span class="verdict"></span></h3>
    <div class="big"></div><svg class="trend" viewBox="0 0 300 96" preserveAspectRatio="none"></svg>
    <div class="stats"></div><ul class="checks"></ul></div>
   <div class="tof mag"><h3>Magnetometer · J3 (LIS3MDL) <span class="chip st"></span><span class="verdict"></span></h3>
    <div class="big"></div><div class="keys"><span><i style="background:var(--s1)"></i>x</span><span><i style="background:var(--s2)"></i>y</span><span><i style="background:var(--s3)"></i>z</span></div>
    <svg class="trend" viewBox="0 0 300 96" preserveAspectRatio="none"></svg>
    <div class="stats"></div><ul class="checks"></ul></div>
  </div><div class="tofs"></div>`;
  const tofs=c.querySelector('.tofs');const panels=[];
  for(let i=0;i<3;i++){const p=el('div','tof');p.innerHTML=`<h3>${['J4','J5','J6'][i]} · ToF ${i} <span class="chip st"></span><span class="verdict"></span></h3>
    <div class="note"></div><div class="grid"></div><div class="stats"></div><ul class="checks"></ul>`;tofs.appendChild(p);panels.push({root:p,cells:[],w:0})}
  return {root:c,panels}
}
function ensureCells(pn,w,h){if(pn.w===w&&pn.cells.length===w*h)return;const g=pn.root.querySelector('.grid');g.innerHTML='';g.style.gridTemplateColumns=`repeat(${w},1fr)`;pn.cells=[];
  for(let z=0;z<w*h;z++){const c=el('div','cell');c.dataset.z=z;g.appendChild(c);pn.cells.push(c)}pn.w=w}
function fmt(v,d=0){return v===null||v===undefined?'–':Number(v).toFixed(d)}
function render(boards){
  const main=$('#boards');
  if(!boards.length){main.innerHTML='<div class="empty">No uCap boards found. Plug one into USB.</div>';for(const k in cards)delete cards[k];return}
  if(main.querySelector('.empty'))main.innerHTML='';
  const seen=new Set();
  for(const b of boards){seen.add(b.id);let cd=cards[b.id];if(!cd){cd=cards[b.id]=makeCard(b);main.appendChild(cd.root)}
    const r=cd.root;r.querySelector('h2').textContent=`Board ${b.id}`;r.querySelector('.path').textContent=b.path;
    const fw=r.querySelector('.fw');const sim=b.simulated.length>0;fw.textContent=sim?'SIMULATED':(b.tele?'real firmware':'no data yet');fw.className='chip fw'+(sim?' sim':'');
    const cn=r.querySelector('.conn');cn.textContent=!b.connected?(b.error||'disconnected'):(b.stale?'no data':`${fmt(b.tele_rate,1)} lines/s`);cn.className='chip conn '+(b.connected&&!b.stale?'ok':'bad');
    const sb=r.querySelector('.simbar');sb.hidden=!sim;sb.textContent=`Firmware is SIMULATING ${b.simulated.join(', ')}: those values are FAKE (env:ucap_sim). Flash env:ucap for real sensors.`;
    const t=b.tele||{};
    r.querySelector('.facts').innerHTML=`<span>slowest loop <b>${t.loop_max_us!=null?(t.loop_max_us/1000).toFixed(1)+' ms':'–'}</b></span><span>v_th <b>${fmt(t.vth_v,3)} V</b></span><span>sense <b>${fmt(t.sense_v,3)} V</b></span><span>USB drops <b>${t.usb_drop??'–'}</b> · restarts <b>${t.usb_rst??'–'}</b></span>`;
    renderCap(r.querySelector('.cap'),b);renderMag(r.querySelector('.mag'),b);
    b.sensors.forEach((s,i)=>renderSensor(cd.panels[i],s,i))}
  for(const id in cards)if(!seen.has(id)){cards[id].root.remove();delete cards[id]}
  const n=boards.length,pass=boards.reduce((a,b)=>a+b.sensors.filter(s=>s.pass).length,0);
  const capP=boards.filter(b=>b.cap.pass).length,magP=boards.filter(b=>b.mag.pass).length;
  $('#status').textContent=`${n} board${n>1?'s':''} · passed: ToF ${pass} · capacitance ${capP}/${n} · magnetometer ${magP}/${n}`;
}
// Line chart: x = seconds ago (-60..0), shared y scale, 2px lines, recessive grid.
function drawTrend(svg,series,opt={}){
  const W=300,H=96,L=30,R=4,T=6,B=14;let lo=Infinity,hi=-Infinity;
  for(const s of series)for(const p of s.pts){lo=Math.min(lo,p[1]);hi=Math.max(hi,p[1])}
  if(opt.base!=null){lo=Math.min(lo,opt.base);hi=Math.max(hi,opt.base)}
  if(!isFinite(lo)){svg.innerHTML=`<text x="${L}" y="${H/2}">no data</text>`;svg._meta=null;return}
  const span=Math.max(hi-lo,opt.minSpan||1),pad=span*0.12;lo-=pad;hi+=pad;if(hi-lo<span)hi=lo+span;
  const X=t=>L+(t+60)/60*(W-L-R),Y=v=>T+(hi-v)/(hi-lo)*(H-T-B);
  const step=(()=>{const r=(hi-lo)/3,m=10**Math.floor(Math.log10(r)),e=r/m;return (e>=5?5:e>=2?2:1)*m})();
  let g='';for(let v=Math.ceil(lo/step)*step;v<=hi;v+=step){const y=Y(v).toFixed(1);g+=`<line class="gl" x1="${L}" x2="${W-R}" y1="${y}" y2="${y}"/><text x="${L-3}" y="${+y+3}" text-anchor="end">${+v.toFixed(2)}</text>`}
  for(const t of [-60,-30,0])g+=`<text x="${X(t)}" y="${H-2}" text-anchor="${t===0?'end':t===-60?'start':'middle'}">${t?t+' s':'now'}</text>`;
  if(opt.base!=null)g+=`<line class="base" x1="${L}" x2="${W-R}" y1="${Y(opt.base)}" y2="${Y(opt.base)}"/>`;
  for(const s of series){if(!s.pts.length)continue;g+=`<path class="ln" stroke="${s.color}" d="${s.pts.map((p,k)=>(k?'L':'M')+X(p[0]).toFixed(1)+','+Y(p[1]).toFixed(1)).join('')}"/>`}
  svg.innerHTML=g;svg._meta={series,X,unit:opt.unit||''};
}
function renderCap(el,b){
  const c=b.cap,t=b.tele||{},last=c.hist.length?c.hist[c.hist.length-1][1]:null;
  const d=(c.base!=null&&last!=null)?last-c.base:null;
  el.querySelector('.big').innerHTML=t.cap_valid?`${fmt(last,2)} pF <small>${d==null?'measuring baseline…':(d>=0?'+':'')+fmt(d,2)+' pF vs baseline'}</small>`:(b.tele?'timeout':'–');
  drawTrend(el.querySelector('svg'),[{name:'C',color:'var(--s1)',pts:c.hist}],{base:c.base,minSpan:2,unit:'pF'});
  const nn=t.cap_n?String(t.cap_n).split('/'):null;
  el.querySelector('.stats').innerHTML=(nn?`<span>each reading = mean of <b>${nn[0]}</b> samples${nn[1]!==nn[0]?` (of ${nn[1]} taken)`:''}</span>`:'')+(t.cap_sd_ff!=null?`<span>sample spread <b>${t.cap_sd_ff}</b> fF</span>`:'')+`<span>baseline <b>${fmt(c.base,2)}</b> pF</span><span>largest rise <b>${fmt(c.peak_rise,2)}</b> pF</span>`;
  el.querySelector('.checks').innerHTML=[['streaming','Readings streaming'],['touch',`Touch seen (rise ≥ 5 pF) — touch or approach the sense pad`]].map(([k,x])=>`<li class="${c.checks[k]?'y':'n'}">${x}</li>`).join('');
  const v=el.querySelector('.verdict');v.textContent=c.pass?'PASS':'';v.className='verdict '+(c.pass?'pass':'');
}
function renderMag(el,b){
  const m=b.mag,last=m.hist.length?m.hist[m.hist.length-1]:null,st=el.querySelector('.st');
  if(m.checks.detected){st.textContent='detected';st.className='chip st ok'}else if(b.tele){st.textContent='not detected';st.className='chip st bad'}else{st.textContent='';st.className='chip st'}
  el.querySelector('.big').innerHTML=last&&m.checks.detected?`|B| ${fmt(m.b,1)} µT <small>x ${fmt(last[1],1)} · y ${fmt(last[2],1)} · z ${fmt(last[3],1)}</small>`:'<small>No LIS3MDL on J3 at power-up. Plugged in later? Replug the board’s USB.</small>';
  drawTrend(el.querySelector('svg'),[1,2,3].map((k,i)=>({name:'xyz'[i],color:`var(--s${i+1})`,pts:m.hist.map(p=>[p[0],p[k]])})),{minSpan:10,unit:'µT'});
  el.querySelector('.stats').innerHTML=`<span>largest axis swing <b>${fmt(m.swing,1)}</b> µT</span>`;
  el.querySelector('.checks').innerHTML=[['detected','Detected at power-up'],['plausible','|B| between 20 and 100 µT (Earth’s field + local)'],['change',`Change seen (an axis moved ≥ 10 µT) — bring a magnet close or rotate the board`]].map(([k,x])=>`<li class="${m.checks[k]?'y':'n'}">${x}</li>`).join('');
  const v=el.querySelector('.verdict');v.textContent=m.pass?'PASS':'';v.className='verdict '+(m.pass?'pass':'');
}
// Draw one frame into a panel's heat map. Frames arrive as 'tof' events at the
// sensor rate and are drawn on the next animation frame (up to the display rate).
function drawGrid(pn,f){
  ensureCells(pn,f.w,f.h);
  let mx=0;for(let z=0;z<f.mm.length;z++)if(VALID.has(f.st[z])&&f.mm[z]>mx)mx=f.mm[z];
  const sel=+$('#range').value;const range=sel||Math.max(300,(mx||1000)*1.1);
  for(let z=0;z<f.mm.length;z++){const c=pn.cells[z],d=f.mm[z],code=f.st[z];c.dataset.mm=d;c.dataset.st=code;
    if(VALID.has(code)&&d>0){const rgb=color(1-d/range);c.classList.remove('inv');c.style.background=`rgb(${rgb})`;c.style.color=ink(rgb);c.textContent=d}
    else{c.classList.add('inv');c.style.background='';c.style.color='';c.textContent=code===255?'×':String(code)}}
  pn.seq=f.seq;pn.drawn=(pn.drawn||0)+1;
}
function renderSensor(pn,s,i){
  const st=pn.root.querySelector('.st'),note=pn.root.querySelector('.note'),v=pn.root.querySelector('.verdict');
  const g=s.grid;
  if(s.present===false&&(!g||s.stale)){st.textContent='not detected';st.className='chip st bad';note.textContent='Nothing on this socket at power-up. Plugged in later? Replug the board’s USB.';}
  else if(!g){st.textContent='waiting for frames';st.className='chip st';note.textContent='';}
  else if(s.stale){st.textContent='frames stopped';st.className='chip st bad';note.textContent='No new frame for over 1 s.';}
  else{st.textContent=`${fmt(s.fps,1)} fps · ${g.w}×${g.h}`;st.className='chip st ok';note.textContent='';}
  v.textContent=s.pass?'PASS':'';v.className='verdict '+(s.pass?'pass':'');
  const grid=pn.root.querySelector('.grid');grid.style.display=g?'':'none';grid.style.opacity=s.stale?0.35:1;
  // Frames normally come from 'tof' events; the snapshot only fills in when
  // none arrived recently (page just opened, or frames stopped).
  if(g&&(!pn.evt||performance.now()-pn.evt>300))drawGrid(pn,g);
  pn.root.querySelector('.stats').innerHTML=g?`<span>valid <b>${g.valid}/${g.n}</b></span><span>min <b>${fmt(g.min)}</b></span><span>median <b>${fmt(g.median)}</b></span><span>max <b>${fmt(g.max)}</b> mm</span><span>dropped <b>${s.dropped}</b></span>`:'';
  const c=s.checks;pn.root.querySelector('.checks').innerHTML=[
    ['detected','Detected at power-up'],['streaming',`Streaming ≥ 10 fps`],['valid','≥ 75% of zones valid'],['motion',`Motion seen (median moved ${fmt(s.swing)} / 100 mm) — wave a hand over it`]]
    .map(([k,txt])=>`<li class="${c[k]?'y':'n'}">${txt}</li>`).join('');
}
const tip=$('#tip');
document.addEventListener('mousemove',e=>{
  const sv=e.target.closest&&e.target.closest('svg.trend');
  if(sv&&sv._meta){const r=sv.getBoundingClientRect(),x=(e.clientX-r.left)/r.width*300,M=sv._meta;
    const lines=M.series.filter(s=>s.pts.length).map(s=>{let best=s.pts[0];for(const p of s.pts)if(Math.abs(M.X(p[0])-x)<Math.abs(M.X(best[0])-x))best=p;return [s,best]});
    if(lines.length){tip.innerHTML=`${fmt(-lines[0][1][0],1)} s ago<br>`+lines.map(([s,p])=>`<i style="display:inline-block;width:10px;height:2px;background:${s.color};vertical-align:middle;margin-right:4px"></i>${s.name} <b>${fmt(p[1],2)}</b> ${M.unit}`).join('<br>');
      tip.style.display='block';tip.style.left=Math.min(innerWidth-170,e.clientX+12)+'px';tip.style.top=(e.clientY+12)+'px';return}}
  const c=e.target.closest&&e.target.closest('.cell');if(!c){tip.style.display='none';return}
  const z=+c.dataset.z,w=Math.round(Math.sqrt(c.parentNode.children.length)),code=+c.dataset.st;
  tip.innerHTML=`zone ${z} (row ${Math.floor(z/w)}, col ${z%w})<br><b>${c.dataset.mm} mm</b><br>status ${code}: ${STATUS[code]||'unknown'}`;
  tip.style.display='block';tip.style.left=Math.min(innerWidth-190,e.clientX+12)+'px';tip.style.top=(e.clientY+12)+'px'});
$('#reset').onclick=()=>fetch('/reset',{method:'POST'});
matchMedia('(prefers-color-scheme: dark)').addEventListener('change',drawBar);drawBar();
let last=[];$('#range').onchange=()=>{render(last);for(const k in latest){const [id,i]=k.split('/');const cd=cards[id];if(cd)drawGrid(cd.panels[+i],latest[k])}};
const pending={},latest={};let raf=0,drawCount=0,drawT0=performance.now(),drawRate=0;
function flush(){raf=0;for(const k in pending){const f=pending[k];delete pending[k];const cd=cards[f.id];if(!cd)continue;
  const pn=cd.panels[f.i];if(!pn)continue;pn.evt=performance.now();drawGrid(pn,f);drawCount++}
  const now=performance.now();if(now-drawT0>=1000){drawRate=drawCount*1000/(now-drawT0);drawCount=0;drawT0=now}}
const es=new EventSource('/events');
es.onmessage=e=>{const m=JSON.parse(e.data);
  if(m.t==='tof'){const k=m.id+'/'+m.i;pending[k]=m;latest[k]=m;if(!raf)raf=requestAnimationFrame(flush);return}
  last=m.b;render(last);$('#status').textContent+=` · page drawing ${drawRate.toFixed(0)} frames/s`};
es.onerror=()=>{$('#status').textContent='lost connection to ucap_check.py'};
</script></body></html>
"""


def make_handler(reg: Registry):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            if self.path == '/reset':
                with reg.lock:
                    boards = list(reg.boards.values())
                for b in boards:
                    b.reset_tests()
                self.send_response(204)
                self.end_headers()
            else:
                self.send_error(404)

        def do_GET(self):
            if self.path == '/':
                body = PAGE.encode()
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == '/state':
                body = json.dumps(reg.snapshot()).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == '/events':
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Cache-Control', 'no-cache')
                self.end_headers()
                q = reg.subscribe()
                try:
                    next_snap = 0.0
                    while True:
                        now = time.time()
                        if now >= next_snap:
                            # Checks, stats, trends: 10 times a second is plenty.
                            snap = json.dumps({'t': 'snap', 'b': reg.snapshot()})
                            self.wfile.write(f'data: {snap}\n\n'.encode())
                            next_snap = now + 0.1
                        try:
                            msg = q.get(timeout=max(0.0, next_snap - time.time()))
                        except queue.Empty:
                            self.wfile.flush()
                            continue
                        # ToF frames: forward as they arrive, batched per flush.
                        out = [msg]
                        while True:
                            try:
                                out.append(q.get_nowait())
                            except queue.Empty:
                                break
                        self.wfile.write(''.join(f'data: {json.dumps(m)}\n\n' for m in out).encode())
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass
                finally:
                    reg.unsubscribe(q)
            else:
                self.send_error(404)

    return Handler


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--http', type=int, default=8766, help='local HTTP port (default 8766)')
    ap.add_argument('--port', action='append', default=[], help='serial device (repeatable); default: auto-detect')
    args = ap.parse_args()
    reg = Registry(args.port)

    def discover_loop():
        while True:
            reg.discover()
            time.sleep(1.0)

    threading.Thread(target=discover_loop, daemon=True).start()
    server = ThreadingHTTPServer(('127.0.0.1', args.http), make_handler(reg))
    server.daemon_threads = True
    print(f'uCap board check: http://localhost:{args.http}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
