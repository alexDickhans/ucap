"""ToF grid (full depth image) lines from the firmware."""

from ucap_sensor.serial_parser import (
    TOF_VALID_STATUS, parse_telemetry_line, parse_tof_grid_line)
from ucap_sensor.sim_policy import Route, routes


def grid_line(idx=1, seq=7, w=8, h=8, prefix='', mm=None, st=None):
    n = w * h
    mm = mm if mm is not None else [100 + z for z in range(n)]
    st = st if st is not None else [5] * n
    return (f'{prefix}TOF{idx} seq={seq} res={w}x{h} '
            f'mm={",".join(map(str, mm))} st={",".join(map(str, st))}')


def test_parses_8x8_grid():
    g = parse_tof_grid_line(grid_line())
    assert g is not None
    assert (g.index, g.seq, g.width, g.height) == (1, 7, 8, 8)
    assert len(g.distance_mm) == 64 and len(g.status) == 64
    assert g.distance_mm[0] == 100 and g.distance_mm[63] == 163
    assert not g.is_simulated


def test_parses_4x4_grid():
    g = parse_tof_grid_line(grid_line(idx=0, w=4, h=4))
    assert g is not None and (g.width, g.height) == (4, 4)
    assert len(g.distance_mm) == 16


def test_invalid_zones_become_zero_in_depth():
    st = [5] * 64
    st[0], st[1], st[2] = 255, 9, 4      # invalid, valid (merged), invalid
    mm = [500] * 64
    mm[3] = -2                            # negative distance -> 0
    g = parse_tof_grid_line(grid_line(mm=mm, st=st))
    depth = g.depth_mm_or_zero()
    assert depth[:4] == [0, 500, 0, 0]
    assert depth[4] == 500
    assert TOF_VALID_STATUS == {5, 9}
    assert not g.valid(0) and g.valid(1)


def test_truncated_or_inconsistent_lines_rejected():
    full = grid_line()
    assert parse_tof_grid_line(full[: len(full) // 2]) is None   # cut mid-line
    assert parse_tof_grid_line(grid_line(mm=[1] * 63)) is None   # 63 of 64
    assert parse_tof_grid_line(grid_line(w=8, h=4)) is not None  # 32 zones, ok
    assert parse_tof_grid_line('TOF3 seq=1 res=4x4 mm=1 st=5') is None


def test_grid_and_telemetry_parsers_do_not_overlap():
    assert parse_telemetry_line(grid_line()) is None
    assert parse_tof_grid_line('C_fF=1.0 sense_V=1.0 vth_V=1.0 tof0=- tof1=- tof2=-') is None


def test_simulated_grid_is_flagged_and_never_real():
    g = parse_tof_grid_line(grid_line(prefix='SIM=mag,tof '))
    assert g is not None and g.simulated == frozenset({'mag', 'tof'})
    assert g.raw.startswith('SIM=')
    assert routes(g.simulated, allow_simulated=False)['tof'] is Route.DROP
    assert routes(g.simulated, allow_simulated=True)['tof'] is Route.SIMULATED
