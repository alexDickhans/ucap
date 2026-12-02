"""Simulated (FAKE) sensor data must never reach the real topics."""

import pytest

from ucap_sensor.serial_parser import is_telemetry_line, parse_telemetry_line
from ucap_sensor.sim_policy import SOURCES, Route, frame, routes, topic

SIM_LINE = (
    'SIM=mag,tof C_fF=113400.0 t_us=78.600 sense_V=0.510 vth_V=1.633 '
    'mag_uT=20.0,0.0,-40.0 tof0=400mm tof1=700mm tof2=wait'
)
REAL_LINE = (
    'C_fF=113400.0 t_us=78.600 sense_V=0.510 vth_V=1.633 '
    'mag_uT=20.0,0.0,-40.0 tof0=400mm tof1=700mm tof2=wait'
)


def test_sim_line_is_flagged_and_parsed():
    s = parse_telemetry_line(SIM_LINE)
    assert s is not None and is_telemetry_line(SIM_LINE)
    assert s.simulated == frozenset({'mag', 'tof'})
    assert s.is_simulated
    assert s.raw.startswith('SIM=')
    assert s.capacitance_fF == 113400.0
    assert s.mag_uT == (20.0, 0.0, -40.0)
    assert s.tof[0].distance_mm == 400 and s.tof[2].waiting


def test_real_line_is_not_simulated():
    s = parse_telemetry_line(REAL_LINE)
    assert s is not None and not s.is_simulated


def test_empty_sim_token_marks_everything_fake():
    s = parse_telemetry_line('SIM= C_fF=1.0 sense_V=1.0 vth_V=1.0 tof0=- tof1=- tof2=-')
    assert s is not None and s.is_simulated
    assert all(r is Route.DROP for r in routes(s.simulated, False).values())


def test_sim_boot_banner_is_not_telemetry():
    assert parse_telemetry_line('!!! SIMULATED-SENSOR FIRMWARE (env:ucap_sim) !!!') is None


@pytest.mark.parametrize('allow', [False, True])
def test_fake_sources_never_route_to_real_topics(allow):
    r = routes(frozenset({'mag', 'tof'}), allow)
    assert r['cap'] is Route.REAL          # capacitance is still measured
    for src in ('mag', 'tof'):
        assert r[src] is not Route.REAL


def test_fake_sources_dropped_by_default():
    r = routes(frozenset({'mag', 'tof'}), allow_simulated=False)
    assert r['mag'] is Route.DROP and r['tof'] is Route.DROP


def test_allowed_fake_sources_are_namespaced_and_framed():
    r = routes(frozenset({'mag'}), allow_simulated=True)
    assert topic('magnetic_field', r['mag']) == 'simulated/magnetic_field'
    assert frame('ucap_link', r['mag']) == 'ucap_link_SIMULATED'
    assert topic('magnetic_field', r['cap']) == 'magnetic_field'


def test_real_data_unchanged():
    r = routes(frozenset(), allow_simulated=True)
    assert all(r[s] is Route.REAL for s in SOURCES)
    assert topic('tof0/range', Route.REAL) == 'tof0/range'
    assert frame('ucap_link_tof0', Route.REAL) == 'ucap_link_tof0'


def test_dropped_data_has_no_topic():
    with pytest.raises(ValueError):
        topic('magnetic_field', Route.DROP)
