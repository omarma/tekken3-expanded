#!/usr/bin/env python3
"""Helper bones of Tekken: Dark Resurrection PSP (ULUS10139): transcription of 0x089CA440.

Worked out on 2026-10-24. The game's function computes the LOCAL matrices of joints 27, 28 and
31..54 (shoulders, elbows, wrists, hips, knees, belt...) from the locals of the limbs (7..19), with
the character's parameters. Caller: 0x089A8EE8 (params = *(m+0x5C), otherwise 0x089C93A8() =
default values; nodes = *(m+0x34), 0x20 bytes per joint, local at *(+0xC)).

Parameters (`TK5 SPLJNT`, 48 bytes): subfile 8 of the model container (+13 of the group), loaded as
is; m+0x5C = *(character+0x70) (0x08979E84). Defaults (0x089CA318 -> 0x09B7B51C): DEFAULT below.

Accuracy: float32 everywhere, same order of operations as PPSSPP 1.20.4's x86 JIT (CPUCore = 1, the
one the snapshots were taken with): vdot / vtfm / vmmul summed left to right, vrsq = 1 / sqrt (SSE),
vrcp = 1 / x; sin, cos (vrot) and vasin approximated with math (tools/psp/vfpu.py): the 26 helpers
are bit-exact when these functions are, within ~1e-6 otherwise.

Usage: dr_helpers.py                       check against the RAM snapshots in SNAPS (f<k>_A -> f<k>_B)
       dr_helpers.py params <character>    parameters read from the ISO (subfile 8 of the model)
"""
import os, struct, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SNAPS = Path(os.environ.get('DR_SNAPS', ROOT / 'workspace/dr-snaps'))
RAM0 = 0x08800000
MODEL_JIN = 0x09B46D2C
HELPERS = (27, 28) + tuple(range(31, 55))

F = np.float32
M32 = 0xFFFFFFFF
np.seterr(all='ignore')


def bits(x): return int(np.float32(x).view(np.uint32))
def fb(u): return np.uint32(u & M32).view(np.float32)


# ---------------------------------------------------------------- constants (PPSSPP, game RAM)
PI_F = F(np.pi)
CST_2_PI = F(2) / PI_F                 # vcst 2/PI  (PPSSPP's cst_constants, MIPS.cpp)
CST_1_PI = F(1) / PI_F                 # vcst 1/PI
CST_PI_2 = PI_F / F(2)                 # vcst PI/2
CST_MAX = fb(0x7F7FFFFF)               # vcst MaxFloat
DEG = fb(0x3C8EFA35)                   # 0x08B3B584 / B598 / B608 : pi / 180
RAD = fb(0x42652EE0)                   # 0x08B3B59C : 180 / pi
EPS = fb(0x3727C5AC)                   # 0x08B305E4 / 5EC : 1e-5


# ---------------------------------------------------------------- VFPU
# sin, cos, asin approximated (tools/psp/vfpu.py); the rest of the VFPU is plain float32 (PPSSPP's x86 JIT)
from vfpu import vfpu_sin, vfpu_cos, vfpu_asin    # noqa: E402


def vrsq(x):                               # x86 JIT: sqrtss then 1 / r
    return F(1) / np.sqrt(F(x))


def special(x): return bool(np.isnan(x) or np.isinf(x))     # vcmp ES


def sat1(x):
    return F(-1) if x <= F(-1) else (F(1) if x > F(1) else F(x))


# ---------------------------------------------------------------- vectors (float32 arrays of 4)
def v4(*a): return np.array(a, dtype=np.float32)


def dot(a, b, n=3):
    s = a[0] * b[0]
    for i in range(1, n): s = s + a[i] * b[i]
    return F(s)


def cross(s, t, w):
    """vcrsp.t; w = 4th component left in the destination register."""
    return v4(s[1] * t[2] - s[2] * t[1], s[2] * t[0] - s[0] * t[2], s[0] * t[1] - s[1] * t[0], w)


def norm3(v):
    """The game's pattern: vdot.t, vrsq, vzero S003, MaxFloat if inf, vscl.t -> (v / |v|, 0)."""
    r = vrsq(dot(v, v))
    if special(r): r = CST_MAX
    return v4(v[0] * r, v[1] * r, v[2] * r, 0)


def tfm(M, t, n=4):
    """vtfm<n> E(M), t: weighted sum of the columns of M, left to right."""
    r = M[0][:n] * t[0]
    for j in range(1, n): r = r + M[j][:n] * t[j]
    return r


def mmul(A, B):
    """0x0882E588 : vmmul.q M000, E300 (A), M600 (B) -> A . B (columns)."""
    return np.array([tfm(A, B[i]) for i in range(4)], dtype=np.float32)


def acos_vfpu(d):
    """vsat1, vasin, x PI/2, PI/2 - . : arc cosine in radians."""
    return CST_PI_2 - vfpu_asin(sat1(d)) * CST_PI_2


def quat_axis(axe, ang):
    """S003 = ang / PI; vrot [S,S,S,C]; (axis x sin, 1 x cos)."""
    a = ang * CST_1_PI; s, c = vfpu_sin(a), vfpu_cos(a)
    return v4(axe[0] * s, axe[1] * s, axe[2] * s, F(1) * c)


def rot_x(ang):
    """vrot.q [0,C,S,0], [0,-S,C,0] (angle in radians)."""
    a = ang * CST_2_PI; s, c = vfpu_sin(a), vfpu_cos(a)
    return np.array([v4(1, 0, 0, 0), v4(0, c, s, 0), v4(0, -s, c, 0), v4(0, 0, 0, 1)], dtype=np.float32)


def rot_z_cols(ang):
    a = ang * CST_2_PI; s, c = vfpu_sin(a), vfpu_cos(a)
    return v4(c, s, 0, 0), v4(-s, c, 0, 0), v4(0, 0, 1, 0)


# ---------------------------------------------------------------- the game's library
def atan2_game(a, b):
    """0x08A0B834(f12 = a, f13 = b): asin(a / r), folded by the sign bit of b, then of a."""
    rs = vrsq(a * a + b * b)
    x = sat1(a * rs)
    if special(rs): x = F(1)
    r = vfpu_asin(x) * CST_PI_2
    if not bits(b) >> 31: return r
    return (fb(0xC0490FDB) if bits(a) >> 31 else fb(0x40490FDB)) - r


def inverse(M):
    """0x0882E5F8 -> 0x08A0B978: affine inverse by cofactors."""
    c0, c1, c2, c3 = M
    k2 = cross(c0, c1, 0); det = dot(k2, c2)
    k0 = cross(c1, c2, 0); k1 = cross(c2, c0, 0)
    if det == 0: det = F(1)
    inv = F(1) / det
    t = v4(-c3[0], -c3[1], -c3[2], c3[3])
    R = M.copy()
    for c in range(3):
        R[c][:3] = v4(k0[c], k1[c], k2[c])[:3] * inv
    R[3][:3] = (R[0][:3] * t[0] + R[1][:3] * t[1]) + R[2][:3] * t[2]
    return R


def quat_mat(q, M):
    """0x0896D0A0: rotation of the quaternion into M (columns 0..2, M[3][3] = 1, translation kept)."""
    x, y, z, w = q
    x2, y2, z2 = x + x, y + y, z + z
    a0 = q * x2; a1 = q * y2; a2 = q * z2           # C000, C010, C020
    R = M.copy()
    R[0] = v4(F(1) - (a1[1] + a2[2]), a0[1] - a2[3], a0[2] + a1[3], 0)
    R[1] = v4(a0[1] + a2[3], F(1) - (a2[2] + a0[0]), a1[2] - a0[3], 0)
    R[2] = v4(a0[2] - a1[3], a1[2] + a0[3], F(1) - (a0[0] + a1[1]), 0)
    R[3][3] = F(1)
    return R


def mat_quat(M):
    """0x0896D298: quaternion of a rotation (vdot.q with prefixes, sums left to right)."""
    m00, m11, m22 = M[0][0], M[1][1], M[2][2]
    q4 = F(0.25)
    sx = ((m00 * q4 + (-m11) * q4) + (-m22) * q4) + F(1) * q4
    sy = (((-m00) * q4 + m11 * q4) + (-m22) * q4) + F(1) * q4
    sz = (((-m00) * q4 + (-m11) * q4) + m22 * q4) + F(1) * q4
    sw = (((-sx) * F(1) + (-sy) * F(1)) + (-sz) * F(1)) + F(1) * F(1)
    x, y, z, w = (abs(np.sqrt(max(v, F(0)))) for v in (sx, sy, sz, sw))
    f4, f5, f2, f3, f0, f1 = M[0][1], M[0][2], M[1][0], M[1][2], M[2][1], M[2][0]
    f15, f13, f12 = f2 - f4, f0 - f3, f5 - f1
    s4, s3, s1 = f4 + f2, f3 + f0, f1 + f5
    if sy < sx and sz < sx:                       # x largest
        if s4 < 0: y = -y
        if s1 < 0: z = -z
        if f13 < 0: w = -w
    elif not (sy < sx) and sz < sy:               # y largest
        if s3 < 0: z = -z
        if s4 < 0: x = -x
        if f12 < 0: w = -w
    else:                                         # z largest
        if s1 < 0: x = -x
        if s3 < 0: y = -y
        if f15 < 0: w = -w
    return v4(x, y, z, w)


def qmul(a, b):
    """0x0896D1FC : (a.xyz ^ b.xyz + b.xyz a.w + a.xyz b.w, a.w b.w - a.b)."""
    r = cross(a, b, a[3])
    r = r + b * a[3]
    r = r + a * b[3]
    r[3] = a[3] * b[3] - dot(a, b)
    return r


def qlerp(q1, q2, t):
    """0x0896D1CC: 0x0896D0FC (blend, sign of x made positive) then 0x0896D418 (normalize)."""
    if EPS < t:
        sg = F(1) if dot(q1, q2, 4) >= 0 else F(-1)
        k = sg * (F(1) - t)
        q = q1 * k + q2 * t
        q = q * (F(1) if q[0] >= 0 else F(-1))
    else:
        q = q1.copy()
    n = np.sqrt(((q[0] * q[0] + q[1] * q[1]) + q[2] * q[2]) + q[3] * q[3])
    if not EPS < n: return v4(0, 0, 0, 0)
    return q * (F(1) / n)


# ---------------------------------------------------------------- functions of 0x089CA440
def landmark(x, ref):
    """0x089C9500: columns 0..2 = (normalized x, z ^ x, z = ref made orthogonal to x)."""
    c0 = norm3(x)
    c2 = norm3(ref - c0 * dot(ref, c0))
    return c0, cross(c2, c0, c2[3]), c2


def aim(M, target, ang):
    """0x089C93C0: M aims at `target` (x axis), up = rotX(ang degrees) . z; translation kept."""
    top = tfm(rot_x(ang * DEG), v4(0, 0, 1, 0))
    M = M.copy()
    c0 = norm3(target - M[3])
    c2 = norm3(top - c0 * dot(top, c0))
    M[0], M[2] = c0, c2
    M[1] = cross(c2, c0, c2[3])
    return M


def f_9764(L, out, a, b, ang):
    L[out] = aim(L[out], tfm(L[a], L[b][3]), ang)


def f_95a4(M, B, C, amax, amin, flag):
    """0x089C95A4: arm target. Azimuth of M.x around x clamped, then (M' . B).t + (M' . B).x x Cx x 4/15."""
    v = M[0].copy()
    ang = atan2_game(v[1], -v[2] if flag else v[2])
    bound = None
    if amax < ang: bound = amax
    if ang < amin: bound = amin
    if bound is not None:
        i = int(np.trunc(bound * fb(0x4622F983)))           # x 32768 / pi, trunc.w.s
        i = ((i & 0xFFFF) ^ 0x8000) - 0x8000                # seh
        a = F(i) * F(1.0 / 16384)                           # vi2f.s 14
        s, c = vfpu_sin(a), vfpu_cos(a)
        r = np.sqrt(v[1] * v[1] + v[2] * v[2])
        v[1] = s * r
        v[2] = (-c) * r if flag else c * r
        S = M.copy(); S[0], S[1], S[2] = landmark(v, M[2])
    else:
        S = M.copy()
    R = mmul(S, B)
    k = C[3][0] * fb(0x3E888889)
    o = R[0].copy(); o[:3] = R[0][:3] * k
    return R[3] + o


def f_979c(L, out, a, b, c, ang, amax, flag):
    target = f_95a4(L[a], L[b], L[c], amax, fb(0xFF7FFFFF), flag)
    L[out] = aim(L[out], target, ang)


def f_97f0(L, out, a, b, c, ang, amin, p20, p18, p1c, p24, p28, flag):
    target = f_95a4(L[a], L[b], L[c], fb(0x7F7FFFFF), amin, flag)
    if F(0) < target[1]: target[1] = target[1] * p20
    if target[0] < p1c: target[0] = (target[0] - p1c) * p18 + p1c
    M = aim(L[out], target, ang)
    u = M[0]
    e = atan2_game(-u[2], u[0]) if flag else atan2_game(u[2], u[0])
    f3 = F(p28)
    sc = v4(1, 1, 1, 1)
    if f3 * DEG < e:
        sc[0] = F(1) - ((e * RAD - f3) / F(0x5A - p28)) * p24
    S = np.eye(4, dtype=np.float32)                         # 0x0882E6BC (assumed identity)
    for i in range(4): S[i][:3] = S[i][:3] * sc[:3]
    L[out] = mmul(M, S)


def f_99c4(L, out, a, flag):
    """0x089C99C4: clavicle. Fixed rotation Rz(+-70 deg) Ry(0) Rx(-90 deg), then x brought onto a.x."""
    a0, a1, a2 = fb(0xBFC90FDB), F(0), (fb(0x3F9C61AA) if flag else fb(0xBF9C61AA))
    M = rot_x(a0)
    t = a1 * CST_2_PI; s, c = vfpu_sin(t), vfpu_cos(t)
    Ry = [v4(c, 0, -s, 0), v4(0, 1, 0, 0), v4(s, 0, c, 0)]
    for k in range(3): M[k][:3] = (Ry[0][:3] * M[k][0] + Ry[1][:3] * M[k][1]) + Ry[2][:3] * M[k][2]
    t = a2 * CST_2_PI; s, c = vfpu_sin(t), vfpu_cos(t)
    Rz = [v4(c, s, 0, 0), v4(-s, c, 0, 0), v4(0, 0, 1, 0)]
    for k in range(3): M[k][:3] = (Rz[0][:3] * M[k][0] + Rz[1][:3] * M[k][1]) + Rz[2][:3] * M[k][2]
    M[3] = v4(0, 0, 0, 1)
    qR = mat_quat(M)
    A = L[a]
    axe = norm3(cross(A[0], M[0], A[0][3]))
    d = dot(M[0], A[0])
    q = qmul(qR, quat_axis(axe, acos_vfpu(d)))
    if d < 0:
        qb = qmul(qR, quat_axis(axe, -acos_vfpu(-d)))
        qb = qmul(v4(0, 0, 1, 0), qb)
        e = dot(A[0], M[2])
        f12 = -e if flag else e
        k = fb(0x3FF144D5)
        f12 = f12 * k + k
        if F(1) < f12: f12 = F(1)
        q = qlerp(qb, q, f12)
    L[out] = quat_mat(q, L[out])


def f_9cf0(L, out, a, b, c, half):
    """0x089C9CF0 / 0x089CA16C: x = a.x, z = a.z + b.z, translation = a . (c.t / 2)."""
    A = L[a]
    M = L[out].copy()
    M[0], M[1], M[2] = landmark(A[0], A[2] + L[b][2])
    t = L[c][3].copy(); t[:3] = t[:3] * half
    M[3] = tfm(A, t)
    L[out] = M


def f_9d80(L, out, a, b):
    L[out] = L[out].copy(); L[out][3] = tfm(L[a], L[b][3])


def f_9da4(L, out, a, k):
    """0x089C9DA4 / 0x089CA204: Rz(-atan2(a.x.y, a.x.x) / 2), translation kept."""
    ang = atan2_game(L[a][0][1], L[a][0][0]) * k
    M = L[out].copy(); M[0], M[1], M[2] = rot_z_cols(ang)
    L[out] = M


def f_9e08(L, out, a, b):
    """0x089C9E08: R = rotX(pi/2) brought onto b.x, then a . (R^-1 . b)."""
    B = L[b]
    R = rot_x(fb(0x3FC90FDB))
    qR = mat_quat(R)
    d = dot(R[0], B[0])
    axe = norm3(cross(B[0], R[0], B[0][3]))
    q = qmul(qR, quat_axis(axe, acos_vfpu(d)))
    R = quat_mat(q, R)
    R = mmul(inverse(R), B)
    R[3] = B[3]
    L[out] = mmul(L[a], R)


def f_9f84(L, out, a, b, c):
    """0x089C9F84: x = b.x, z = a.z + b.z, translation = b . (c.t / 2)."""
    B = L[b]
    M = L[out].copy()
    M[0], M[1], M[2] = landmark(B[0], L[a][2] + B[2])
    t = L[c][3].copy(); t[:3] = t[:3] * F(0.5)
    M[3] = tfm(B, t)
    L[out] = M


def f_ca020(L, out1, out2, a):
    """0x089CA020: rotation bringing x onto a.x (out1), then half of it (out2)."""
    V = L[a][0]
    ex = v4(1, 0, 0, 0)
    axe = norm3(cross(V, ex, V[3]))
    L[out1] = quat_mat(quat_axis(axe, acos_vfpu(dot(ex, V))), L[out1])
    L[out2] = quat_mat(quat_axis(axe, acos_vfpu(dot(ex, V)) * F(0.5)), L[out2])


# ---------------------------------------------------------------- parameters
DEFAULT = bytes.fromhex('544b3520 53504c4a 4e540000 cdcccc3d 0000a041 0000a0c1 0000803f 00005c43'
                       ' 0000803f 00000000 1e000000 00000000'.replace(' ', ''))


class Params:
    """`TK5 SPLJNT`: +0 name, +0xC (not read here), +0x10 / +0x14 limits (degrees), +0x18, +0x1C, +0x20,
    +0x24 floats, +0x28 integer (degrees)."""
    def __init__(s, raw=DEFAULT):
        if raw[:10] != b'TK5 SPLJNT': raise ValueError('not a TK5 SPLJNT')
        s.raw = bytes(raw[:0x30])
        s.f = {o: F(struct.unpack_from('<f', raw, o)[0]) for o in range(0xC, 0x28, 4)}
        s.i28 = struct.unpack_from('<i', raw, 0x28)[0]

    def __repr__(s):
        return 'Params(' + ', '.join(f'+{o:#x}={float(v):.7g}' for o, v in s.f.items()) + f', +0x28={s.i28})'


def params_iso(character, costume=0, iso=None):
    """Subfile 8 of the character's model container (+13), read from the ISO."""
    import dr_iso as DI, dr_model as DM
    d = DI.Disc(iso) if iso else DI.Disc()
    names = {k.lower().replace('_', ' '): k for k in DI.load_chars()}
    character = names.get(character.lower().replace('_', ' '), character)              # "devil_jin" -> "Devil Jin"
    sub = DM.subfiles(d.raw(DI.group_of(character, costume) + DI.GROUP['model']))
    return Params(next(x for x in sub if x[:10] == b'TK5 SPLJNT'))


def params_ram(ram, model=MODEL_JIN):
    p = struct.unpack_from('<I', ram, model + 0x5C - RAM0)[0]
    return Params(ram[p - RAM0:p - RAM0 + 0x30] if p else DEFAULT)


# ---------------------------------------------------------------- 0x089CA440
def helpers(params, locales):
    """Locals (n, 4, 4) float32, column by column as in RAM -> copy with 27, 28, 31..54."""
    L = np.array(locales, dtype=np.float32, copy=True)
    P = params.f
    m90, p90 = fb(0xC2B40000), fb(0x42B40000)
    f21 = P[0x10] * DEG; f22 = P[0x14] * DEG
    for (j35, j32, j31, j36, j37, j27, j40, j39, j38, a, b, c, d10, dr) in (
            (35, 32, 31, 36, 37, 27, 40, 39, 38, 7, 8, 9, 10, 1),        # first limb (flag 1)
            (41, 34, 33, 42, 43, 28, 46, 45, 44, 11, 12, 13, 14, 0)):    # second (flag 0)
        f_9764(L, j35, a, b, m90)
        g = p90 if dr else m90
        f_979c(L, j32, a, b, c, g, f21, dr)
        f_97f0(L, j31, a, b, c, g, f22, P[0x20], P[0x18], P[0x1C], P[0x24], params.i28, dr)
        f_99c4(L, j36, b, dr)
        f_9cf0(L, j37, b, j36, c, F(0.5))
        f_9d80(L, j27, b, c)
        f_9da4(L, j40, c, fb(0xBF000000))
        f_9e08(L, j39, c, d10)
        f_9f84(L, j38, j39, c, d10)
    for (o1, o2, o3, o4, a, b) in ((47, 50, 48, 49, 15, 16), (51, 54, 52, 53, 18, 19)):
        f_ca020(L, o1, o2, a)
        f_9cf0(L, o3, a, o1, b, F(0.5))
        f_9da4(L, o4, b, fb(0xBF000000))
    return L


# ---------------------------------------------------------------- check
def locales_ram(ram, model=MODEL_JIN):
    u = lambda a: struct.unpack_from('<I', ram, a - RAM0)[0]
    n, nodes = u(model + 0x30), u(model + 0x34)
    out = np.zeros((n, 4, 4), np.float32)
    for j in range(n):
        p = u(nodes + 0x20 * j + 0xC)
        out[j] = np.frombuffer(ram, '<f4', 16, p - RAM0).reshape(4, 4)
    return out


def gap(a, b):
    """(degrees, mm) between two locals."""
    R1, R2 = a[:3, :3].astype(np.float64), b[:3, :3].astype(np.float64)
    c = (np.trace(R1 @ R2.T) - 1) / 2
    return float(np.degrees(np.arccos(np.clip(c, -1, 1)))), float(np.linalg.norm(a[3, :3].astype(np.float64) - b[3, :3]))


def check(snaps=SNAPS):
    tot = 0
    for k in range(3):
        A = (Path(snaps) / f'f{k}_A.bin').read_bytes(); B = (Path(snaps) / f'f{k}_B.bin').read_bytes()
        P = params_ram(A)
        LA, LB = locales_ram(A), locales_ram(B)
        LC = helpers(P, LA)
        wrong = []
        for j in range(len(LA)):
            if LC[j].tobytes() != LB[j].tobytes():
                diff = int(np.count_nonzero(LC[j].view(np.uint32) != LB[j].view(np.uint32)))
                ulp = int(np.max(np.abs(LC[j].view(np.int32).astype(np.int64) - LB[j].view(np.int32))))
                dg, mm = gap(LC[j], LB[j])
                wrong.append(j)
                print(f'  f{k} art {j:3d} : {diff:2d} words differ, {ulp} ulp max, {dg:.2e} deg, {mm:.2e} mm')
        others = [j for j in range(len(LA)) if j not in HELPERS and LA[j].tobytes() != LB[j].tobytes()]
        print(f'f{k} : {P} ; {len(HELPERS) - len([j for j in wrong if j in HELPERS])}/{len(HELPERS)} helpers bit-exact'
              f'{"" if not others else f", other locals changed by the game: {others}"}')
        tot += len(wrong)
    print('EXACT' if tot == 0 else f'{tot} locals differ')
    return tot


PAUL = 0x09B4A62C                          # P2 model (Paul, 141 joints) in the same RAM snapshots


def coherence(snaps=SNAPS):
    """Independent check: a RAM snapshot where a model's helpers are up to date (Jin in B / C / D / P0,
    Paul in P0 / P1, previous frame) must reproduce itself."""
    tot = 0
    for name, m, steps in (('Jin', MODEL_JIN, ('B', 'C', 'D', 'P0')), ('Paul', PAUL, ('P0', 'P1'))):
        for k in range(3):
            for e in steps:
                r = (Path(snaps) / f'f{k}_{e}.bin').read_bytes()
                L = locales_ram(r, m); C = helpers(params_ram(r, m), L)
                bad = [j for j in HELPERS if C[j].tobytes() != L[j].tobytes()]
                tot += len(bad)
                if bad: print(f'  {name} f{k}_{e}: helpers differ {bad}')
    print('consistency Jin + Paul:', 'EXACT' if tot == 0 else f'{tot} locals differ')
    return tot


def main():
    if len(sys.argv) > 2 and sys.argv[1] == 'params':
        print(params_iso(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 0))
    else:
        sys.exit(1 if check() + coherence() else 0)


if __name__ == '__main__':
    main()
