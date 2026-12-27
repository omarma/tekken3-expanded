#!/usr/bin/env python3
"""sin, cos and asin of the PSP's VFPU to the bit, computed with math alone (no table).

    python tools/psp/vfpu_exact.py        a check of itself: the SHA-1 of every value

VFPU units: vsin / vcos / vrot take an angle in quarter turns (x * pi / 2), vasin returns
asin(x) / (pi / 2). tools/psp/dr_pose_fit.py computes DR's animations with them. tools/psp/vfpu.py
is the plain approximation (the DR model chain was fitted on it).

The unit interpolates. Found by measuring its results (B258, 2026-12-25), not from anyone's code:
- the argument, 23 bits, falls in one of 128 segments; w is its place in the segment, 16 bits;
- a segment holds three integers: the value at its start, a slope and a curvature, in units of a
  quarter of the last bit kept there (22 bits kept, counted at the segment's start);
- the curvature multiplies a square rounded coarsely: d * d / 256 rounded up, d the distance to the
  middle of the segment in 1024ths of it;
- each product is rounded down, and so is the sum, to the last bit kept.
The sine is the cosine of the complement: one set of segments for both.

The three integers follow from the function itself, rounded at the start, the middle and the end of
the segment (segment()). Two oddities are the unit's own: the arcsine's curvature is an 11-bit signed
number that wraps where the function is steep (its error near 1, about 0.02), and its first segment
is straight. No rounding of segment() falls nearer to a tie than 1e-4 unit, where math's own error is
under 1e-8: the same integers on every system.
Checked against all the values of sine and arcsine (2 x 8,388,608): none differs.
"""
import hashlib, math, struct
from functools import lru_cache

ONE = 1 << 23                       # 1.0 as the unit reads its argument
KEPT = 22                           # bits kept of a result
COS, ASIN = 'cos', 'asin'
# The bits after the point of each result: 1.0 is 1 << 28 for the cosine, 1 << 30 for the arcsine.
POINT = {COS: 28, ASIN: 30}


def _value(kind, x):
    y = math.cos(x * (math.pi / 2)) if kind == COS else math.asin(x) / (math.pi / 2)
    return y * (1 << POINT[kind])


def _dropped(kind, x):
    """How many low bits the results lose from x on."""
    return min(max(0, round(_value(kind, x)).bit_length() - KEPT), POINT[kind] - KEPT)


@lru_cache(maxsize=None)
def segment(kind, s):
    """Segment s (0..127): (middle value, slope, curvature, low bits lost). The slope is in half
    units a half segment, twice the difference of its ends."""
    at, lost = s / 128, _dropped(kind, s / 128)
    unit = 2.0 ** (lost - 2)
    start, middle = round(_value(kind, at) / unit), round(_value(kind, at + 1 / 256) / unit)
    # The end is the next segment's start, rounded in that segment's own unit.
    unit_end = 2.0 ** (_dropped(kind, at + 1 / 128) - 2)
    rise = (round(_value(kind, at + 1 / 128) / unit_end) * unit_end / unit - start) / 2
    # The curvature is even, and brings the middle to the function's value or just above it.
    if kind == COS:
        slope = math.ceil(rise)
        curve = (start + slope - middle) // 2 * 2
    else:
        slope = math.floor(rise)
        curve = (start + slope - middle - 1) // 2 * 2 if s else 0
        curve = (curve + 1024) % 2048 - 1024
    return start + slope - curve, slope, curve, lost


def _interpolate(kind, a):
    """The unit's integer for the argument a / ONE, 0 <= a < ONE."""
    middle, slope, curve, lost = segment(kind, a >> 16)
    w = a & 0xFFFF
    d = (w >> 6) - 512
    t = middle + (slope * (w - 32768) >> 15) + (curve * (d * d + 255 >> 8) >> 10)
    return t >> 2 << lost


def cos_fixed(a):
    """cos(a / ONE quarter turns) * 2^28, 0 <= a <= ONE."""
    return _interpolate(COS, a) if a < ONE else 0


def asin_fixed(a):
    """asin(a / ONE) / (pi / 2) * 2^30, 0 <= a <= ONE."""
    return _interpolate(ASIN, a) if a < ONE else 1 << 30


def _turn(x):
    """|x| on one full turn (4 quarter turns), in 1 / ONE, the bits below dropped."""
    return int(abs(x) * ONE) % (4 * ONE)


def _signed(r, negative):
    return math.copysign(r / (1 << POINT[COS]), -1.0 if negative else 1.0)


def vfpu_sin(x):
    """sin(x * pi / 2) (vsin, vrot); x a float32. NaN for an infinity or a NaN."""
    if not math.isfinite(x): return math.nan
    a = _turn(x)
    half, a = divmod(a, 2 * ONE)
    return _signed(cos_fixed(abs(ONE - a)), (math.copysign(1.0, x) < 0) != bool(half))


def vfpu_cos(x):
    """cos(x * pi / 2) (vcos, vrot); x a float32. NaN for an infinity or a NaN."""
    if not math.isfinite(x): return math.nan
    a = _turn(x)
    half, a = divmod(a, 2 * ONE)
    past = a >= ONE
    return _signed(cos_fixed(2 * ONE - a if past else a), bool(half) != past)


def vfpu_asin(x):
    """asin(x) / (pi / 2) (vasin); x a float32. NaN outside [-1, 1]."""
    if not abs(x) <= 1: return math.nan
    return math.copysign(asin_fixed(int(abs(x) * ONE)) / (1 << POINT[ASIN]), x)


# SHA-1 of the results for every argument 0..ONE, little-endian 32-bit integers.
SHA1 = {COS: '9ed082b6eaf1d25869366197e93670b9236e5ad5', ASIN: '0e0d1a68b659fa4bf2deaf8f81c2c6a006b8091f'}


def sha1(fixed, step=1):
    """SHA-1 of fixed's results for the arguments 0..ONE, one out of step."""
    h, pack = hashlib.sha1(), struct.Struct('<I').pack
    for lo in range(0, ONE + 1, 1 << 16):
        h.update(b''.join(pack(fixed(a)) for a in range(lo, min(lo + (1 << 16), ONE + 1), step)))
    return h.hexdigest()


if __name__ == '__main__':
    wrong = 0
    for name, fixed in ((COS, cos_fixed), (ASIN, asin_fixed)):
        got = sha1(fixed)
        wrong += got != SHA1[name]
        print(f'{name}: {got} {"as the unit" if got == SHA1[name] else "NOT the unit"}')
    raise SystemExit(1 if wrong else 0)
