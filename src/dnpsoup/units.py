"""Multipliers to SI. DNPSOUP inputs use Hz, s, T, K, Å (coordinates) and radians (angles).

    >>> from dnpsoup.units import MHz, GHz, ns, deg
    >>> 263 * GHz, 0.85 * MHz, 1 * ns, 54.7 * deg
"""

import math

Hz = 1.0
kHz = 1e3
MHz = 1e6
GHz = 1e9

s = 1.0
ms = 1e-3
us = 1e-6
ns = 1e-9

T = 1.0

rad = 1.0
deg = math.pi / 180.0
