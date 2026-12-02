"""Keep FAKE (simulated) sensor values off the real ROS topics.

The env:ucap_sim firmware build prefixes every telemetry line with
``SIM=<sources>`` (for example ``SIM=mag,tof``). For each source in a sample
this module decides one of:

* ``REAL``      -- publish on the normal topic (``magnetic_field``, ``tof0/range``)
* ``SIMULATED`` -- publish only under ``simulated/`` with a ``_SIMULATED``
                   frame id, and only when ``allow_simulated`` is true
* ``DROP``      -- do not publish at all (simulated, and not allowed)

Simulated values never go to a real topic, whatever the parameters say.
Pure Python with no ROS imports, so it is unit-tested without a ROS install.
"""

from __future__ import annotations

from enum import Enum
from typing import Dict, FrozenSet

SOURCES = ('cap', 'mag', 'tof')
SIM_TOPIC_PREFIX = 'simulated/'
SIM_FRAME_SUFFIX = '_SIMULATED'


class Route(Enum):
    REAL = 'real'
    SIMULATED = 'simulated'
    DROP = 'drop'


def routes(simulated: FrozenSet[str], allow_simulated: bool) -> Dict[str, Route]:
    """Route each source given the set the firmware marked as simulated.

    ``'*'`` in ``simulated`` (a malformed SIM token) marks every source fake.
    """
    out = {}
    for src in SOURCES:
        fake = '*' in simulated or src in simulated
        if not fake:
            out[src] = Route.REAL
        elif allow_simulated:
            out[src] = Route.SIMULATED
        else:
            out[src] = Route.DROP
    return out


def topic(base: str, route: Route) -> str:
    """Topic name for a route (``simulated/`` prefix for fake data)."""
    if route is Route.DROP:
        raise ValueError('dropped data has no topic')
    return SIM_TOPIC_PREFIX + base if route is Route.SIMULATED else base


def frame(base: str, route: Route) -> str:
    """Frame id for a route (``_SIMULATED`` suffix for fake data)."""
    if route is Route.DROP:
        raise ValueError('dropped data has no frame')
    return base + SIM_FRAME_SUFFIX if route is Route.SIMULATED else base
