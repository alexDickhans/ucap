"""Parse uCap v1 USB CDC telemetry lines exactly as firmware emits them.

Source of truth: firmware/src/main.cpp (telemetry every ~200 ms, plus one
TOF grid line per new ToF frame).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import FrozenSet, List, Optional


# Boot / status lines (ignored by parse_telemetry_line):
#   "uCap v1"
#   "pins: PA0 charge, PA1 COMP1_INP, PA4 COMP1_INM, PA5 LED"
#   "LIS3MDL ok on I2C0 (J3)" | "LIS3MDL missing on I2C0"
#   "VL53L5CX present: <N>"
#
# Telemetry line template (spaces between fields, trailing newline stripped):
#   [SIM=<src>[,<src>...]] C_fF=<float|timeout> [t_us=<float>] sense_V=<float>
#     vth_V=<float> [mag_uT=<x>,<y>,<z>] tof0=<-|wait|<int>mm> tof1=... tof2=...
#
# ToF grid line, one per new frame per sensor (60 Hz each at 4x4):
#   [SIM=...] TOF<i> seq=<n> res=<w>x<h> mm=<d0>,...,<dN-1> st=<s0>,...,<sN-1>
# Zones are in ST ULD order, row-major (index = row * w + col). st is the
# VL53L5CX target_status; 5 and 9 mean a valid range.
#
# A leading SIM= token comes only from the env:ucap_sim firmware build and
# names the sources whose values are FAKE (e.g. SIM=mag,tof). See
# sim_policy.py for how the node keeps those values off the real topics.


@dataclass
class TofReading:
    """One VL53L5CX center-zone sample from the CDC line."""

    present: bool = False
    waiting: bool = False
    distance_mm: Optional[int] = None


@dataclass
class TelemetrySample:
    """One parsed telemetry line from the firmware CDC stream."""

    raw: str
    capacitance_valid: bool = False
    capacitance_fF: Optional[float] = None
    charge_time_us: Optional[float] = None
    sense_v: Optional[float] = None
    vth_v: Optional[float] = None
    mag_valid: bool = False
    mag_uT: Optional[tuple] = None  # (x, y, z)
    tof: List[TofReading] = field(default_factory=lambda: [TofReading() for _ in range(3)])
    # Sources the firmware marked as FAKE with a leading SIM= token.
    simulated: FrozenSet[str] = frozenset()

    @property
    def is_simulated(self) -> bool:
        return bool(self.simulated)


_RE_TOF_GRID = re.compile(
    r'^TOF([0-2]) seq=(\d+) res=(\d+)x(\d+) mm=(-?\d+(?:,-?\d+)*) st=(\d+(?:,\d+)*)\s*$'
)
# ST target_status codes treated as a valid range (5 = valid, 9 = valid with
# large pulse / merged target). Matches tof_status_valid() in the firmware.
TOF_VALID_STATUS = frozenset({5, 9})

_RE_SIM = re.compile(r'^SIM=([A-Za-z0-9_,]*)\s+')
_RE_C_FF = re.compile(r'^C_fF=(timeout|[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)')
_RE_T_US = re.compile(r'\bt_us=([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)')
_RE_SENSE = re.compile(r'\bsense_V=([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)')
_RE_VTH = re.compile(r'\bvth_V=([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)')
_RE_MAG = re.compile(
    r'\bmag_uT=([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?),'
    r'([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?),'
    r'([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)'
)
# Order matters: bare "-" is "absent"; "<int>mm" is a range (must win over "-").
_RE_TOF = re.compile(r'\btof([0-2])=(wait|(-?\d+)mm|-)')


def _split_sim(line: str) -> tuple:
    """Return (simulated_sources, rest) for an optional leading SIM= token."""
    m = _RE_SIM.match(line)
    if not m:
        return frozenset(), line
    sources = frozenset(s for s in m.group(1).split(',') if s)
    # A SIM token with an empty list is malformed; treat everything as fake.
    return (sources or frozenset({'*'})), line[m.end():]


def is_telemetry_line(line: str) -> bool:
    """True for a telemetry line (optionally prefixed with SIM=...)."""
    return _split_sim(line)[1].startswith('C_fF=')


def parse_telemetry_line(line: str) -> Optional[TelemetrySample]:
    """Parse one firmware telemetry line. Returns None for non-telemetry text."""
    raw = line.strip()
    simulated, text = _split_sim(raw)
    if not text.startswith('C_fF='):
        return None

    m_c = _RE_C_FF.match(text)
    if not m_c:
        return None

    sample = TelemetrySample(raw=raw, simulated=simulated)
    c_token = m_c.group(1)
    if c_token != 'timeout':
        sample.capacitance_valid = True
        sample.capacitance_fF = float(c_token)
        m_t = _RE_T_US.search(text)
        if m_t:
            sample.charge_time_us = float(m_t.group(1))

    m_s = _RE_SENSE.search(text)
    if m_s:
        sample.sense_v = float(m_s.group(1))

    m_v = _RE_VTH.search(text)
    if m_v:
        sample.vth_v = float(m_v.group(1))

    m_mag = _RE_MAG.search(text)
    if m_mag:
        sample.mag_valid = True
        sample.mag_uT = (float(m_mag.group(1)), float(m_mag.group(2)), float(m_mag.group(3)))

    for m_tof in _RE_TOF.finditer(text):
        idx = int(m_tof.group(1))
        token = m_tof.group(2)
        reading = TofReading()
        if token == 'wait':
            reading.present = True
            reading.waiting = True
        elif token == '-':
            reading.present = False
        else:
            # token is like "320mm"; capture group 3 is the integer.
            reading.present = True
            reading.waiting = False
            reading.distance_mm = int(m_tof.group(3))
        sample.tof[idx] = reading

    return sample


@dataclass
class TofGrid:
    """One full VL53L5CX frame (all zones) from a TOF line."""

    raw: str
    index: int                 # sensor 0..2 (sockets J4..J6)
    seq: int                   # frame counter since boot, per sensor
    width: int
    height: int
    distance_mm: List[int]     # row-major, len = width * height
    status: List[int]          # VL53L5CX target_status per zone
    simulated: FrozenSet[str] = frozenset()

    @property
    def is_simulated(self) -> bool:
        return bool(self.simulated)

    def valid(self, zone: int) -> bool:
        return self.status[zone] in TOF_VALID_STATUS

    def depth_mm_or_zero(self) -> List[int]:
        """Distances with invalid zones as 0 (depth-image convention)."""
        return [d if self.status[z] in TOF_VALID_STATUS and d > 0 else 0
                for z, d in enumerate(self.distance_mm)]


def parse_tof_grid_line(line: str) -> Optional[TofGrid]:
    """Parse one TOF grid line. Returns None for anything else or a bad line."""
    raw = line.strip()
    simulated, text = _split_sim(raw)
    m = _RE_TOF_GRID.match(text)
    if not m:
        return None
    w, h = int(m.group(3)), int(m.group(4))
    mm = [int(v) for v in m.group(5).split(',')]
    st = [int(v) for v in m.group(6).split(',')]
    if w <= 0 or h <= 0 or len(mm) != w * h or len(st) != w * h:
        return None  # truncated or inconsistent line: drop it
    return TofGrid(raw=raw, index=int(m.group(1)), seq=int(m.group(2)),
                   width=w, height=h, distance_mm=mm, status=st,
                   simulated=simulated)
