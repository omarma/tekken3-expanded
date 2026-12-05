#!/usr/bin/env python3
"""sin, cos and asin of the PSP VFPU, approximated with math (no table, no third-party code).

VFPU units: vsin / vcos / vrot take an angle in quarter turns (x * pi / 2), vasin returns
asin(x) / (pi / 2). Computed in double, rounded to float32. The hardware computes these functions with a
128-segment interpolator: results differ in the last bit for sin / cos (absolute error
<= 5e-7) and more for asin near |x| = 1 (<= 1e-3 for |x| < 0.99, ~0.02 beyond:
the hardware asin is coarse on its last segment). Measured 2026-10-25.
"""
import math
import numpy as np


def vfpu_sin(x):
    """sin(x * pi / 2) (vsin, vrot)."""
    return np.float32(math.sin(float(x) * (math.pi / 2)))


def vfpu_cos(x):
    """cos(x * pi / 2) (vcos, vrot)."""
    return np.float32(math.cos(float(x) * (math.pi / 2)))


def vfpu_asin(x):
    """asin(x) / (pi / 2) (vasin); NaN outside [-1, 1] like the hardware."""
    x = float(x)
    if abs(x) > 1: return np.float32(math.copysign(math.nan, x))
    return np.float32(math.asin(x) / (math.pi / 2))
