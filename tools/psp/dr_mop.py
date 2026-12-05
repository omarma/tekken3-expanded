#!/usr/bin/env python3
"""The "MOP" physics engine of Tekken: Dark Resurrection PSP (ULUS10139): soft bones (belt flaps,
hair...) simulated by the game, transcribed without an emulator.

Worked out on 2026-10-24 from the game's code (disassembled by PPSSPP 1.20.4) and checked bit for bit
against RAM snapshots (the snapshots folder SNAPS; the oracle below runs the game's code itself on
them).

- load(mop, skeleton_rest, ...): loader 0x089AA32C (+ 0x089A9AA8 / 0x089A9610 / 0x089A7FE4 / 0x089AA160 /
  0x088E0C88): subfile 13 of the model ("MOP\\x03") + subfile 12 (skeleton, list of identifiers
  of the last joints) -> State (0x50-byte nodes and 0x150-byte collision objects, byte for byte as
  in RAM).
- step(state, worlds, ...): one frame, 0x089A9D28 and everything it calls (0x089AB448, 0x089AB620,
  0x089AB818, 0x089A9970/0x089A99C4, 0x089A9A04, 0x089A9A34, 0x089ABAAC + 0x088E0F84 + 0x08A0B978 +
  collisions 0x089AAC08 / 0x089AAE3C / 0x089AB0D8, 0x089AB9C4 (floor), 0x089ABFDC / 0x089A9C50 (links),
  GE output 0x089F53B0).

Accuracy: the game ran under PPSSPP 1.20.4's x86-64 JIT (CPUCore = 1 in ppsspp.ini, "emuhack" markers
in RAM). VFPU operations are therefore reproduced the way that JIT computes them
(Core/MIPS/x86/CompVFPU.cpp of v1.20.4): IEEE single-precision floats (round to nearest), dot
products and matrix products summed left to right, vrsq = 1 / sqrtss, vrcp = 1 / x,
vsqrt = |sqrtss|, prefixes applied as ApplyPrefixST / ApplyPrefixD; vsin / vcos / vasin through
PPSSPP's exact tables (taken from dr_helpers.py). The transcription keeps the game's VFPU registers
(class Vfpu): several functions pass values to each other in registers (C120 origin, M400, M700,
C510, C520, C530...) and some are overwritten on the way (collisions); keeping them avoids any drift.

Running this file checks the transcription against the snapshots (python tools/psp/dr_mop.py).
"""
import os, struct, sys
from pathlib import Path
import numpy as np

F32 = np.float32
RAM0 = 0x08800000

# ---------------------------------------------------------------- game constants (RAM 0x08B35DFC..)
K_ONE = F32(1.0)                 # 0x08B35DFC / 0x08B35E4C / 0x08B35E54 / 0x08B35E6C / 0x08B35E70
K_DT = F32(1.0)                 # 0x08B35E14 time step (60 frames/s)
K_DT30 = F32(1.6)               # 0x08B35E18 time step if 0x08921BA8() == 0x1E (*(s8 *)0x08B60AE4)
K_PASSED = F32(0.1)           # 0x08B35E1C velocity of a child added to the parent
Q_GRAVITY = F32(4.0)          # 0x08B35E20 -> +0x24
Q_DAMPING = F32(256.0)           # 0x08B35E24 -> +0x25, +0x30
Q_STIFFNESS = F32(16384.0)        # 0x08B35E28 -> +0x26
Q_LENGTH = F32(16.0)          # 0x08B35E2C -> +0x28
Q_ANGLE = F32(40.7436637878418)  # 0x08B35E30 = 128 / pi -> +0x20..+0x23
Q_TORSION = F32(128.0)          # 0x08B35E34 -> +0x2A, +0x2B
Q_MAX = F32(126.0)              # 0x08B35E38
Q_MIN = F32(-127.0)             # 0x08B35E3C
K_TELEPORT = F32(1e8)           # 0x08B35E40 distance^2 beyond which the node is reset
K_VMAX2 = F32(250000.0)         # 0x08B35E44 maximum velocity^2
K_VMAX = F32(500.0)             # 0x08B35E48
K_TORS = F32(-0.0078125)        # 0x08B35E50 = -1/128
K_E58 = F32(0.016)              # 0x08B35E58
K_E5C = F32(-0.05)              # 0x08B35E5C
K_E60 = F32(3.0)                # 0x08B35E60
K_E64 = F32(0.16)               # 0x08B35E64
K_E68 = F32(3000.0)             # 0x08B35E68
K_E74 = F32(-0.5)               # 0x08B35E74
K_E78 = F32(0.5)                # 0x08B35E78
K_MILLE = F32(1000.0)           # 0x08B35E80 distance of the aim point along the x axis
K_LINK = F32(9.999999747378752e-06)  # 0x08B35E84
# Default values of a node (0x089A9610) and quantization of the old format (0x089A9680)
K_256 = F32(256.0); K_16384 = F32(16384.0); K_ANG_ANC = F32(0.7111111283302307)
K_TORS_ANC = F32(1.2799999713897705); K_E10 = F32(2.559999942779541)



def f32(x):
    return F32(x)


def bits(x):
    return int(np.array(x, dtype=F32).view(np.uint32))


def from_bits(b):
    return np.array(b & 0xFFFFFFFF, dtype=np.uint32).view(F32)[()]


def truncate(x):
    """trunc.w.s (CVTTSS2SI); out of range: 0x80000000 as on x86."""
    x = float(x)
    if x != x or x >= 2147483648.0 or x < -2147483648.0:
        return -0x80000000
    return int(x)


def s8(v):
    v &= 0xFF
    return v - 0x100 if v & 0x80 else v


# ---------------------------------------------------------------- vsin / vcos / vasin of PPSSPP 1.20.4
# Taken from dr_helpers.py (PPSSPP's exact tables, assets/vfpu).
sys.path.insert(0, str(Path(__file__).resolve().parent))
from dr_helpers import vfpu_sin, vfpu_cos, vfpu_asin   # noqa: E402

M32 = 0xFFFFFFFF


# ---------------------------------------------------------------- VFPU registers (PPSSPP 1.20.4's x86 JIT)
_CONST = [0.0, 1.0, 2.0, 0.5, 3.0, 1.0 / 3.0, 0.25, 1.0 / 6.0]
_NAMES_CONST = {'0': 0, '1': 1, '2': 2, '1/2': 3, '3': 4, '1/3': 5, '1/4': 6, '1/6': 7}
_CST = {'MaxFloat': from_bits(0x7F7FFFFF), '2/PI': F32(2.0 / np.pi)}
_SIZE = {'s': 1, 'p': 2, 't': 3, 'q': 4}


def _regs(rname, n):
    """PPSSPP indices (mtx * 4 + col + row * 32) of a disassembler name: Smcl, Cmcl, Rmlc, Mmcl, Emlc."""
    t, m, a, b = rname[0], int(rname[1]), int(rname[2]), int(rname[3])
    if t == 'S':
        return [m * 4 + a + b * 32]
    if t == 'C':
        return [m * 4 + a + ((b + i) & 3) * 32 for i in range(n)]
    if t == 'R':
        return [m * 4 + ((a + i) & 3) + b * 32 for i in range(n)]
    out = [0] * 16
    for j in range(n):
        for i in range(n):
            out[j * 4 + i] = (m * 4 + ((a + j) & 3) + ((b + i) & 3) * 32 if t == 'M'
                              else m * 4 + ((a + i) & 3) + ((b + j) & 3) * 32)
    return out


def _xpose(rname):
    """vmmul: the disassembler shows Ms transposed (Xpose(vs))."""
    return ('E' if rname[0] == 'M' else 'M') + rname[1] + rname[3] + rname[2]


def _pfx_st(txt):
    if txt is None:
        return None
    out = []
    for e in txt.strip('[]').split(','):
        neg = e.startswith('-'); e = e.lstrip('-')
        if e in _NAMES_CONST:
            out.append(('c', _NAMES_CONST[e], neg))
        else:
            ab = e.startswith('|'); e = e.strip('|')
            out.append(('r', 'XYZW'.index(e.upper()), ab, neg))
    return out


def _pfx_d(txt):
    if txt is None:
        return None
    return [e for e in txt.strip('[]').split(',')]


class Vfpu:
    """VFPU registers (128 floats) and CC; the operations reproduce PPSSPP 1.20.4's x86 JIT."""

    def __init__(self, values=None):
        self.r = np.zeros(128, dtype=F32) if values is None else np.array(values, dtype=F32)
        self.cc = 0
        self._cache = {}

    # raw read / write
    def get(self, rname, n=None):
        if n is None:
            n = 1 if rname[0] == 'S' else 4
        return self.r[_regs(rname, n)].copy()

    def set(self, rname, vals, n=None):
        vals = np.asarray(vals, dtype=F32)
        if n is None:
            n = len(vals)
        self.r[_regs(rname, n)] = vals[:n]

    def s(self, rname):
        return self.r[_regs(rname, 1)[0]]

    def lv(self, rname, mem):
        """lv.q / lv.s from an array of 4 (or 1) floats."""
        n = 1 if rname[0] == 'S' else 4
        self.r[_regs(rname, n)] = np.asarray(mem, dtype=F32).reshape(-1)[:n]

    def sv(self, rname, mem):
        n = 1 if rname[0] == 'S' else 4
        mem[:n] = self.r[_regs(rname, n)]

    def lm(self, base, mat):
        """4 x lv.q Cb0j: loads a matrix (4 columns) into M<base>."""
        for c in range(4):
            self.lv('C%d%d0' % (base, c), mat[c])

    def sm(self, base, mat):
        for c in range(4):
            self.sv('C%d%d0' % (base, c), mat[c])

    # operands with prefixes
    def _src(self, rname, n, pfx):
        idx = _regs(rname, n)
        v = self.r[idx].copy()
        if pfx is None:
            return v
        out = np.zeros(n, dtype=F32)
        for i in range(n):
            p = pfx[i]
            if p[0] == 'c':
                x = F32(_CONST[p[1]])
                neg = p[2]
            else:
                reg = p[1] if p[1] < n else 0
                x = v[reg]
                if p[2]:
                    x = abs(x)
                neg = p[3]
            out[i] = -x if neg else x
        return out

    def _dst(self, rname, n, vals, pd):
        idx = _regs(rname, n)
        vals = np.asarray(vals, dtype=F32)
        for i in range(n):
            x = vals[i]
            if pd is not None:
                p = pd[i]
                if p == 'M':
                    continue
                if p == '-1:1':
                    if x <= F32(-1.0):
                        x = F32(-1.0)
                    x = F32(1.0) if F32(1.0) < x else x
                elif p == '0:1':
                    if x <= F32(0.0):
                        x = F32(0.0)
                    x = F32(1.0) if F32(1.0) < x else x
            self.r[idx[i]] = x

    def __call__(self, ins, s=None, t=None, d=None):
        """Runs a VFPU instruction written as the disassembler shows it (e.g. 'vscl.t C000,C230,S000'),
        s / t / d: vpfxs / vpfxt / vpfxd prefixes ('[-Z,Y,Z,W]', '[-1:1,M,M,M]')."""
        key = ins
        dec = self._cache.get(key)
        if dec is None:
            mn, ops = ins.split(None, 1) if ' ' in ins else (ins, '')
            op, _, suf = mn.partition('.')
            dec = (op, _SIZE.get(suf, 0), [o.strip() for o in ops.split(',')] if ops else [])
            self._cache[key] = dec
        op, n, a = dec
        ps, pt, pd = _pfx_st(s), _pfx_st(t), _pfx_d(d)
        with np.errstate(all='ignore'):
            getattr(self, '_' + op)(n, a, ps, pt, pd)

    # --- operations
    def _vadd(self, n, a, ps, pt, pd):
        self._dst(a[0], n, self._src(a[1], n, ps) + self._src(a[2], n, pt), pd)

    def _vsub(self, n, a, ps, pt, pd):
        self._dst(a[0], n, self._src(a[1], n, ps) - self._src(a[2], n, pt), pd)

    def _vmul(self, n, a, ps, pt, pd):
        self._dst(a[0], n, self._src(a[1], n, ps) * self._src(a[2], n, pt), pd)

    def _vdiv(self, n, a, ps, pt, pd):
        self._dst(a[0], n, self._src(a[1], n, ps) / self._src(a[2], n, pt), pd)

    def _vscl(self, n, a, ps, pt, pd):
        k = self._src(a[2], 1, pt)[0]
        self._dst(a[0], n, self._src(a[1], n, ps) * k, pd)

    def _vdot(self, n, a, ps, pt, pd):
        x = self._src(a[1], n, ps); y = self._src(a[2], n, pt)
        if n == 4:                  # vdot.q: DPPS 0xF1, (p0 + p1) + (p2 + p3) (as dr_pose.DOT4_PAIRS)
            acc = (x[0] * y[0] + x[1] * y[1]) + (x[2] * y[2] + x[3] * y[3])
        else:                       # MULSS / ADDSS (or DPPS) left to right: same sum up to .t
            acc = x[0] * y[0]
            for i in range(1, n):
                acc = acc + x[i] * y[i]
        self._dst(a[0], 1, [acc], pd)

    def _vmin(self, n, a, ps, pt, pd):
        x = self._src(a[1], n, ps); y = self._src(a[2], n, pt); out = np.zeros(n, dtype=F32)
        for i in range(n):
            if np.isnan(x[i]) or np.isnan(y[i]):
                sx = int(np.array(x[i], F32).view(np.int32)); ty = int(np.array(y[i], F32).view(np.int32))
                r = (sx if ty < sx else ty) if (sx < 0 and ty < 0) else (sx if ty > sx else ty)
                out[i] = from_bits(r)
            else:
                out[i] = x[i] if x[i] < y[i] else y[i]      # MINSS
        self._dst(a[0], n, out, pd)

    def _vmax(self, n, a, ps, pt, pd):
        x = self._src(a[1], n, ps); y = self._src(a[2], n, pt); out = np.zeros(n, dtype=F32)
        for i in range(n):
            if np.isnan(x[i]) or np.isnan(y[i]):
                sx = int(np.array(x[i], F32).view(np.int32)); ty = int(np.array(y[i], F32).view(np.int32))
                r = (ty if ty < sx else sx) if (sx < 0 and ty < 0) else (ty if ty > sx else sx)
                out[i] = from_bits(r)
            else:
                out[i] = x[i] if x[i] > y[i] else y[i]      # MAXSS
        self._dst(a[0], n, out, pd)

    def _vmov(self, n, a, ps, pt, pd):
        self._dst(a[0], n, self._src(a[1], n, ps), pd)

    def _vabs(self, n, a, ps, pt, pd):
        self._dst(a[0], n, np.abs(self._src(a[1], n, ps)), pd)

    def _vzero(self, n, a, ps, pt, pd):
        self._dst(a[0], n, np.zeros(n, dtype=F32), pd)

    def _vone(self, n, a, ps, pt, pd):
        self._dst(a[0], n, np.ones(n, dtype=F32), pd)

    def _vidt(self, n, a, ps, pt, pd):
        reg = _regs(a[0], n)[0]
        k = int(a[0][3]) if a[0][0] == 'R' else int(a[0][2])   # vd & 3
        self._dst(a[0], n, [F32(1.0) if i == (k & 3) else F32(0.0) for i in range(n)], pd)

    def _vrcp(self, n, a, ps, pt, pd):
        self._dst(a[0], n, F32(1.0) / self._src(a[1], n, ps), pd)

    def _vrsq(self, n, a, ps, pt, pd):
        self._dst(a[0], n, F32(1.0) / np.sqrt(self._src(a[1], n, ps)), pd)

    def _vsqrt(self, n, a, ps, pt, pd):
        self._dst(a[0], n, np.abs(np.sqrt(self._src(a[1], n, ps))), pd)

    def _vasin(self, n, a, ps, pt, pd):
        self._dst(a[0], n, [vfpu_asin(x) for x in self._src(a[1], n, ps)], pd)

    def _vi2f(self, n, a, ps, pt, pd):
        v = self._src(a[1], n, ps).view(np.int32).astype(F32)
        k = F32(1.0 / (1 << int(a[2])))
        self._dst(a[0], n, v * k if k != F32(1.0) else v, pd)

    def _vcst(self, n, a, ps, pt, pd):
        self._dst(a[0], n, [_CST[a[1]]] * n, pd)

    def _vcmp(self, n, a, ps, pt, pd):
        cond = a[0]; x = self._src(a[1], n, ps); y = self._src(a[2], n, pt)
        bits_ = 0
        for i in range(n):
            xi = x[i]
            if cond == 'ES':
                c = (bits(xi) & 0x7F800000) == 0x7F800000
            elif cond == 'EN':
                c = bool(np.isnan(xi))
            elif cond == 'EZ':
                c = bool(xi == F32(0.0))
            elif cond == 'LT':
                c = bool(xi < y[i])
            elif cond == 'LE':
                c = bool(xi <= y[i])
            elif cond == 'EQ':
                c = bool(xi == y[i])
            else:
                raise NotImplementedError(cond)
            if c:
                bits_ |= 1 << i
        full = (1 << n) - 1
        if bits_:
            bits_ |= 0x10
        if bits_ & full == full:
            bits_ |= 0x20
        self.cc = (self.cc & ~(full | 0x30)) | bits_

    def _vcmovt(self, n, a, ps, pt, pd):
        self._vcmov(n, a, ps, True, pd)

    def _vcmovf(self, n, a, ps, pt, pd):
        self._vcmov(n, a, ps, False, pd)

    def _vcmov(self, n, a, ps, tf, pd):
        src = self._src(a[1], n, ps); idx = _regs(a[0], n)
        cur = self.r[idx].copy()
        imm = a[2]
        if imm == 'CC[...]':
            for i in range(n):
                if bool(self.cc >> i & 1) == tf:
                    cur[i] = src[i]
        else:
            k = int(imm[3])
            if bool(self.cc >> k & 1) == tf:
                cur = src
        self._dst(a[0], n, cur, pd)

    def _vrot(self, n, a, ps, pt, pd):
        ang = self.s(a[1])
        sn, cs = vfpu_sin(ang), vfpu_cos(ang)
        paths = a[2:]
        paths[0] = paths[0].lstrip('['); paths[-1] = paths[-1].rstrip(']')
        out = []
        for v in paths:
            out.append({'C': cs, 'S': sn, '-S': -sn, '0': F32(0.0)}[v])
        self._dst(a[0], n, out, None)

    def _vcrsp(self, n, a, ps, pt, pd):
        x = self.get(a[1], 3); y = self.get(a[2], 3)
        self._dst(a[0], 3, [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]], None)

    def _mat(self, rname, n):
        return [self.r[i] for i in _regs(rname, n)]

    def tfm(self, ins):
        """vtfmN / vhtfmN: d[i] = sum_k S.regs[i*4+k] * t[k] (k increasing), homogeneous: + S.regs[i*4+n-1]."""
        mn, ops = ins.split(None, 1)
        op, _, suf = mn.partition('.')
        n = _SIZE[suf]; homog = op.startswith('vhtfm')
        d, sm, t = [o.strip() for o in ops.split(',')]
        S = self._mat(sm, n); tv = self.get(t, n)
        out = []
        with np.errstate(all='ignore'):
            for i in range(n):
                acc = S[i * 4] * tv[0]
                for k in range(1, n):
                    acc = acc + (S[i * 4 + k] if homog and k == n - 1 else S[i * 4 + k] * tv[k])
                out.append(acc)
        self.set(d, out, n)

    def mmul(self, ins):
        """vmmul.N Md, Ms, Mt (Ms shown transposed): D.regs[a*4+b] = sum_c S.regs[b*4+c] * T.regs[a*4+c]."""
        mn, ops = ins.split(None, 1)
        n = _SIZE[mn.partition('.')[2]]
        d, sm, tm = [o.strip() for o in ops.split(',')]
        S = self._mat(_xpose(sm), n); T = self._mat(tm, n)
        out = {}
        with np.errstate(all='ignore'):
            for ai in range(n):
                for bi in range(n):
                    acc = S[bi * 4] * T[ai * 4]
                    for c in range(1, n):
                        acc = acc + S[bi * 4 + c] * T[ai * 4 + c]
                    out[ai * 4 + bi] = acc
        D = _regs(d, n)
        for k, v in out.items():
            self.r[D[k]] = v

    def mmov(self, ins):
        mn, ops = ins.split(None, 1)
        n = _SIZE[mn.partition('.')[2]]
        d, sm = [o.strip() for o in ops.split(',')]
        S = self._mat(sm, n); D = _regs(d, n)
        for j in range(n):
            for i in range(n):
                self.r[D[j * 4 + i]] = S[j * 4 + i]

    def midt(self, base):
        for c in range(4):
            self.set('C%d%d0' % (base, c), [1.0 if r == c else 0.0 for r in range(4)])


# ---------------------------------------------------------------- structures (byte for byte as in RAM)
class Node:
    """0x50-byte MOP node (RAM *(mop + 4)). Fields: see fields()."""
    __slots__ = ('raw', 'pos', 'vel', 'colls', 'entry', 'id')

    def __init__(self):
        self.raw = bytearray(0x50)
        self.pos = np.frombuffer(self.raw, dtype=F32, count=4, offset=0)
        self.vel = np.frombuffer(self.raw, dtype=F32, count=4, offset=0x10)
        self.colls = None          # None: no list (+0x44 null); otherwise a list of Coll objects
        self.entry = -1           # index in the id -> joint table (+0x40)
        self.id = -1

    def u8(self, o): return self.raw[o]
    def s8(self, o): return s8(self.raw[o])
    def u16(self, o): return struct.unpack_from('<H', self.raw, o)[0]
    def u32(self, o): return struct.unpack_from('<I', self.raw, o)[0]
    def set8(self, o, v): self.raw[o] = v & 0xFF
    def set16(self, o, v): struct.pack_into('<H', self.raw, o, v & 0xFFFF)
    def set32(self, o, v): struct.pack_into('<I', self.raw, o, v & 0xFFFFFFFF)

    flags = property(lambda s: s.u32(0x2C), lambda s, v: s.set32(0x2C, v))
    active = property(lambda s: s.raw[0x31], lambda s, v: s.set8(0x31, v))
    art = property(lambda s: s.raw[0x32], lambda s, v: s.set8(0x32, v))
    parent = property(lambda s: s.raw[0x33], lambda s, v: s.set8(0x33, v))

    def fields(self):
        r = self
        return dict(gravity=r.u8(0x24) / 4, damping=r.u8(0x25) / 256, stiffness=r.u16(0x26) / 16384,
                    length=r.u16(0x28) / 16, lim=[r.s8(0x20 + i) for i in range(4)],
                    torsion=(r.s8(0x2A), r.s8(0x2B)), b30=r.u8(0x30), flags=hex(r.flags & 0xFFFF),
                    id=r.flags >> 16, active=r.active, art=r.art, parent=r.parent)


class Coll:
    """0x150-byte collision object (allocated after the node list, mop + 0x14)."""
    __slots__ = ('raw', 'v', 'num')

    def __init__(self, num):
        self.raw = bytearray(0x150)
        self.v = np.frombuffer(self.raw, dtype=F32)     # float view (index = offset / 4)
        self.num = num

    def m(self, off):
        return self.v[off // 4: off // 4 + 16].reshape(4, 4)

    def q(self, off):
        return self.v[off // 4: off // 4 + 4]

    type = property(lambda s: struct.unpack_from('<i', s.raw, 0x118)[0])
    param = property(lambda s: struct.unpack_from('<i', s.raw, 0x11C)[0])


class State:
    """MOP state of a character (object mop + 0x64 of the model, RAM 0x09B46D90 for Jin P1)."""

    def __init__(self):
        self.nodes = []           # mop+4
        self.table = []            # mop+8: (id, joint)
        self.flags = 0          # mop+0xC (bit 0: reset; bit 7: 0x089A99C4 instead of 0x089A9970)
        self.colls = []            # mop+0x14
        self.version = 0
        self.n_art = 0
        self.parents = []
        self.vfpu = Vfpu()
        self.locales = {}          # M3C[art] of the MOP joints (binding local, static)
        self.link_inverse = {}  # IB[art]: 3 rows of 4 floats


# ---------------------------------------------------------------- loader (0x089AA32C and callers)
def skeleton_rest(sk):
    """Subfile 12: joint count, parents, list of identifiers of the last n joints."""
    n = struct.unpack_from('<H', sk, 2)[0]
    o_par = struct.unpack_from('<I', sk, 8)[0]
    o_ids = struct.unpack_from("<I", sk, 0x14)[0]
    par = list(struct.unpack_from(f'<{n}i', sk, o_par))
    cnt = struct.unpack_from('<I', sk, o_ids)[0]
    ids = list(struct.unpack_from(f'<{cnt}I', sk, o_ids + 4))
    return n, par, ids


def _sub_file(data, k):
    if struct.unpack_from('<I', data, 0)[0] == 3:
        o = struct.unpack_from('<I', data, 4 + 8 * k)[0]
        return data[o:]
    return data


def defaults(nd):
    """0x089A9610: default values of a node."""
    nd.raw[0:0x40] = bytes(0x40)
    nd.flags = 6
    nd.set8(0x24, 0x14); nd.set8(0x25, -4); nd.set16(0x26, 0x210); nd.set16(0x28, 0x640)
    nd.set8(0x30, 0x4C); nd.set8(0x32, 0xFF); nd.set8(0x33, 0xFF)


def _q8(x, k):
    return truncate(F32(x) * k)


def _bride(v):
    return 0x7F if v >= 0x7F else max(v, -0x80)


def table_optinfo(mif):
    """The game's id -> joint table (mop+0x8): "OPTINFO" block of a MIF of the model (subfiles 4,
    18, 21, identical). 0x10-byte header (u32 n, u32 size of the allocation area that follows, 0, 0),
    then n 0x10-byte entries (i32 id, i32 joint, 0, 0)."""
    i = mif.find(b'OPTINFO\x00')
    if i < 0:
        raise ValueError('MIF without OPTINFO')
    t = i + 0x10
    n = struct.unpack_from('<I', mif, t)[0]
    return [struct.unpack_from('<ii', mif, t + 0x10 + 0x10 * k) for k in range(n)]


def load(mop, skel, joints_mesh=None, sub_file=0, flags=0, mif=None):
    """Loader: returns the initial State (nodes as in RAM after the character has loaded).
    mif: MIF subfile of the model (4); its OPTINFO table gives the nodes (id, joint). Without it,
    falls back on the skeleton's identifier list (last n joints): right for Jin and Devil Jin, wrong
    for other characters (one has 25 ids in the skeleton, 21 nodes in the game).
    joints_mesh: joints referenced by the mesh (joints_mesh(ndpp));
    0x089AA160 derives +0x31 from it (bit 0: node drawn, bit 4: a descendant is). None: all."""
    E = State()
    n, par, ids = skeleton_rest(skel)
    E.n_art = n; E.parents = par; E.flags = flags
    if mif is not None:
        E.table = table_optinfo(mif)
    else:
        base = n - len(ids)
        E.table = [(ids[i], base + i) for i in range(len(ids))]
    # 0x089A9AA8 + 0x089A7FE4: default nodes, joint and parent
    for i, (ident, art) in enumerate(E.table):
        nd = Node(); defaults(nd); nd.entry = i; nd.id = ident
        nd.art = art
        p = par[art]
        nd.parent = 0xFF if p < 0 else p
        E.nodes.append(nd)
    _charge_mop(E, _sub_file(mop, sub_file))
    _active(E, joints_mesh)
    return E


def _by_id(E, ident):
    for nd in E.nodes:
        if nd.entry >= 0 and E.table[nd.entry][0] == ident:
            return nd
    return None


def _charge_mop(E, m):
    """0x089AA32C: quantizes the MOP records into the nodes, creates the collision objects."""
    if m[:3] != b'MOP':
        raise ValueError('not a MOP')
    E.version = ver = m[3]
    p = 4
    t2 = 4
    # collision records: u32 0, u32 type, u32 param, 12 floats (0x3C bytes)
    recs = []
    while struct.unpack_from('<I', m, p)[0] == 0:
        recs.append(p + 4); p += 0x3C
    p += 4                                   # 0xFFFFFFFF
    order = []                               # identifiers of the node records
    s3 = 0
    while True:
        a1 = struct.unpack_from('<i', m, p)[0]; p += 4
        if a1 != 0:
            break
        p += 0x30
        order.append(struct.unpack_from('<H', m, p - 2)[0] if ver >= 2 else s3)
        s3 += 1
        c = struct.unpack_from('<I', m, p)[0]; p += 4 + 4 * c
    if a1 != -2:
        return
    # phase 2: collision lists (header word, then slots up to a 0)
    for nd in E.nodes:
        nd.colls = None
    places = {}
    for i, ident in enumerate(order):
        nd = _by_id(E, ident) if ver >= 2 else (_by_id(E, ident))
        p += 4
        k = 0
        while struct.unpack_from('<I', m, p)[0] != 0:
            k += 1; p += 4
        p += 4
        if nd is not None:
            nd.colls = []; places[id(nd)] = k
    # phase 3
    q = t2
    while struct.unpack_from('<I', m, q)[0] == 0:
        q += 0x3C
    q += 4
    E.colls = [None] * len(recs)
    s1 = 0
    while True:
        v1 = struct.unpack_from('<I', m, q)[0]; q += 4
        if v1 != 0:
            break
        if ver >= 2:
            nd = _by_id(E, struct.unpack_from('<H', m, q + 0x2E)[0])
        else:
            nd = E.nodes[s1] if s1 < len(E.nodes) else None
        if nd is not None:
            d = struct.unpack_from('<11f', m, q); fl = struct.unpack_from('<I', m, q + 0x2C)[0]
            d = [F32(x) for x in d]
            nd.set8(0x24, _q8(d[0], Q_GRAVITY))
            nd.set8(0x25, _q8(d[1], Q_DAMPING))
            nd.set16(0x26, _q8(d[2], Q_STIFFNESS))
            nd.set16(0x28, _q8(d[3], Q_LENGTH))
            nd.set8(0x21, _q8(d[5], Q_ANGLE))
            nd.set8(0x23, _q8(d[7], Q_ANGLE))
            nd.set8(0x2A, _bride(_q8(d[8], Q_TORSION)))
            nd.set8(0x2B, _bride(_q8(-d[9], Q_TORSION)))
            nd.set8(0x30, _q8(d[10], Q_DAMPING))
            fl |= 6
            nd.flags = fl
            if fl & 1:
                # elliptical limit: inverse of the radii (128 / pi) / a
                for o_lim, o_soi, x in ((0x20, 0x21, d[4]), (0x22, 0x23, d[6])):
                    with np.errstate(all='ignore'):
                        f = Q_ANGLE / x
                    if bits(f) & 0x7FFFFFFF == 0x7F800001:
                        nd.flags = nd.flags & ~1
                        nd.set8(o_lim, nd.raw[o_soi])
                    elif Q_MAX < f:
                        nd.set8(o_lim, 0x7F)
                    elif f < Q_MIN:
                        nd.set8(o_lim, -0x80)
                    else:
                        nd.set8(o_lim, truncate(f))
            else:
                nd.set8(0x20, _q8(d[4], Q_ANGLE))
                nd.set8(0x22, _q8(d[6], Q_ANGLE))
        q += 0x30
        c = struct.unpack_from('<I', m, q)[0]; q += 4
        for k in range(c):
            a = struct.unpack_from('<i', m, q)[0]; q += 4
            if nd is None or not (0 <= a < len(recs)):
                continue
            r = recs[a]
            typ = struct.unpack_from('<i', m, r)[0]
            co = E.colls[a]
            if co is None:
                co = E.colls[a] = Coll(a)
            struct.pack_into('<i', co.raw, 0x118, typ)
            if typ == 5:
                if ver < 3:
                    other = struct.unpack_from('<i', m, r + 4)[0]
                else:
                    target = _by_id(E, struct.unpack_from('<i', m, r + 4)[0])
                    other = E.nodes.index(target) if target is not None else 0
                struct.pack_into('<i', co.raw, 0x11C, other)
                nd.flags = nd.flags & ~4
            else:
                struct.pack_into('<i', co.raw, 0x11C, struct.unpack_from('<i', m, r + 4)[0])
                if typ != 3:
                    nd.flags = nd.flags & ~2
            co.raw[0x120:0x150] = m[r + 8:r + 8 + 0x30]
            _init_coll(co)
            if nd.colls is not None:
                nd.colls.append(co)
        s1 += 1
    E.colls = [c for c in E.colls if c is not None]     # objects never referenced: not created


def _init_coll(co):
    """Static part of 0x088E0C88: +0xD0 local matrix (rotations x, y, z, then zero translation),
    +0x100 translation (+= +0x130), +0 inverse of the radii (vrcp.t, MaxFloat if infinite), +0xC = +0x14C."""
    v = Vfpu()
    v.lv('S000', co.v[0x120 // 4]); v('vcst.s S001,2/PI'); v('vmul.s S000,S000,S001')
    v('vmov.q C600,C600', s='[1,0,0,0]')
    v('vrot.q C610,S000,[0,C,S,0]'); v('vrot.q C620,S000,[0,-S,C,0]')
    v.lv('S003', co.v[0x124 // 4]); v('vcst.s S013,2/PI'); v('vmul.s S003,S003,S013')
    v('vmov.t C010,C010', s='[0,1,0,W]')
    v('vrot.t C000,S003,[C,0,-S]'); v('vrot.t C020,S003,[S,0,C]')
    v.tfm('vtfm3.t C030,E000,C600'); v.tfm('vtfm3.t C110,E000,C610'); v.tfm('vtfm3.t C120,E000,C620')
    v('vmov.t C600,C030'); v('vmov.t C610,C110'); v('vmov.t C620,C120')
    v.lv('S003', co.v[0x128 // 4]); v('vcst.s S013,2/PI'); v('vmul.s S003,S003,S013')
    v('vmov.t C020,C020', s='[0,0,1,W]')
    v('vrot.t C000,S003,[C,S,0]'); v('vrot.t C010,S003,[-S,C,0]')
    v.tfm('vtfm3.t C030,E000,C600'); v.tfm('vtfm3.t C110,E000,C610'); v.tfm('vtfm3.t C120,E000,C620')
    v('vmov.t C600,C030'); v('vmov.t C610,C110'); v('vmov.t C620,C120')
    D0 = co.m(0xD0)
    v.sv('C600', D0[0]); v.sv('C610', D0[1]); v.sv('C620', D0[2])
    v('vmov.q C030,C000', s='[0,0,0,1]'); v.sv('C030', D0[3])
    co.v[0x100 // 4: 0x10C // 4] = co.v[0x100 // 4: 0x10C // 4] + co.v[0x130 // 4: 0x13C // 4]
    co.v[0x10C // 4] = F32(1.0)       # seen in RAM (not written by 0x088E0C88, unused)
    v.lv('C000', co.q(0x140)); v('vrcp.t C000,C000'); v('vcst.t C010,MaxFloat')
    v('vcmp.t ES,C000,C000'); v('vcmovt.t C000,C010,CC[...]')
    v.sv('C000', co.q(0))


def _active(E, arts):
    """0x089AA160: +0x31 (bit 0: mesh joint; bit 4: a descendant is;
    bits 1/5 and 2/6: propagation through type 5 links and through collisions attached to a node)."""
    for nd in E.nodes:
        nd.active = 0
    if arts is None:
        arts = [nd.art for nd in E.nodes]
    arts = set(arts)
    for nd in E.nodes:
        if nd.art in arts:
            _propagate(E, nd, 1, 0x10)
    for nd in E.nodes:
        if nd.active and nd.colls:
            for co in nd.colls:
                t = co.type
                if not (0 < t < 6):
                    continue
                if t == 5:
                    target = E.nodes[co.param] if 0 <= co.param < len(E.nodes) else None
                    if target is not None:
                        _propagate(E, target, 2, 0x20)
                else:
                    target = next((x for x in E.nodes if x.art == co.param), None)
                    if target is not None:
                        _propagate(E, target, 4, 0x40)


def _propagate(E, nd, a2, a3):
    """0x089AA068."""
    t3 = nd.parent
    if t3 == 0xFF:
        return
    nd.active = nd.active | a2
    while True:
        t1 = next((x for x in E.nodes if x.art == t3), None)
        if t1 is None:
            return
        if t1.active & a3:
            return
        if t1.parent == 0xFF:
            nd.active = 0
            t3 = nd.parent
            if t3 == 0xFF:
                return
            while True:          # 0x089AA100: clears the chain (case without a root)
                t1 = next((x for x in E.nodes if x.art == t3), None)
                nd.active = 0
                if t1 is None or t1.parent == 0xFF:
                    return
                t3 = t1.parent
        t1.active = t1.active | a3
        t3 = t1.parent


def joints_mesh(ndpp):
    """Joints named by the bone palettes of the mesh chunks (NDPP): approximation of
    0x089A33B4 (marking done by the game from its mesh structure in RAM)."""
    sys.path.insert(0, str(Path(__file__).parent))
    import dr_model
    out = set()
    for o in dr_model.objects(ndpp):
        for c in o['chunks']:
            out.update(j for j in ndpp[c + 0x68:c + 0x70] if j != 0xFF)
    return out


# ---------------------------------------------------------------- per-frame step (0x089A9D28)
class Work:
    """0x80-byte work area (0x0896153C) passed to the step's functions."""
    def __init__(self):
        self.num = 0; self.b2 = 0; self.b3 = 0
        self.w4 = None; self.w8 = None; self.wC = None; self.w10 = None
        self.w14 = -1; self.w18 = None; self.dt = F32(1.0)
        self.save = np.zeros(24, dtype=F32)     # +0x20..+0x7F : C510, C530, M400


class Pas:
    """Context of one frame: inputs (worlds, locals, bindings) and outputs (GE)."""
    def __init__(self, E, worlds, origin, scale_ge):
        self.E = E; self.v = E.vfpu; self.worlds = worlds
        self.origin = np.asarray(origin, dtype=F32)
        self.scale_ge = F32(scale_ge)
        self.ge = {}

    def world(self, art):
        return self.worlds[art]


def step(E, worlds, dt=None, origin=(0, 0, 0, 0), scale_ge=F32(0.00036791758611798286),
         physique=True, reset=False, mode_30=False):
    """One frame of 0x089A9D28.

    Per-frame inputs:
    - worlds: dict joint -> float32 (4, 4) world matrix (worlds[a][c] = column c, as in RAM).
      Must hold the parents of the chain roots (Jin: 4) and the joints of the collision objects
      (Jin: 4, 47, 51) up to date for the frame, plus the MOP joints (worlds of the previous
      frame: the game's M40), updated in place.
    - E.locales[art] (M3C, binding local) and E.link_inverse[art] (IB, 3 rows): static.
    - origin: vec4 0x08B64090 (subtracted from the translations sent to the GE); scale_ge: *(0x09B7B748).
    - dt: time step (None: 1.0, or 1.6 if mode_30, i.e. *(0x08B7CBD8) & 1 and 0x08921BA8() == 0x1E).
    - physique: *(0x08B75700) != 0; reset: forces bit 0 of mop+0xC (the game sets it when the counter
      0x08B640A0[player & 1] is non-zero, two frames after loading).
    Outputs: (E, {art: 4x4 world}, {art: 13 GE words}). E.nodes and E.colls are modified in place."""
    P = Pas(E, worlds, origin, scale_ge)
    v = E.vfpu
    if not physique:
        v.lv('C120', P.origin); v('vidt.q R303')
        for nd in E.nodes:
            if nd.active:
                a = nd.art
                v.lm(0, worlds[a])
                _charge_ib(v, E.link_inverse[a])
                v.mmul('vmmul.q M600,M000,M300'); v('vsub.t C630,C630,C120')
                _ge(P, a)
        return E, {}, P.ge
    w = Work()
    save_m700 = [v.get('C7%d0' % c) for c in range(4)]      # 0x08A0B908 (matrix stack)
    if reset:
        E.flags |= 1
    v.lv('C120', P.origin)
    w.w14 = -1
    w.dt = F32(dt) if dt is not None else (K_DT30 if mode_30 else K_DT)
    w.w18 = None
    w.b3 = (E.flags >> 7) & 1
    for i, nd in enumerate(E.nodes):
        if not nd.active:
            continue
        w.num = i
        if nd.parent == 0xFF:
            continue
        w.w4 = nd.parent           # *(jointnode[parent] + 0x10): world of the parent
        w.w8 = nd.art              # M3C[art]
        w.wC = nd.art              # M40[art]
        w.w10 = nd.art             # IB[art]
        _ab448(P, nd, w, E.flags)
        if w.w14 == w.w4:
            # the parent is the previous node: it receives 0.1 x the child's velocity
            prec = w.w18
            v.lv('C500', prec.vel)
            v.set('S100', [K_PASSED])
            v.lv('C130', nd.vel)
            v('vscl.t C000,C130,S100'); v('vadd.t C500,C500,C000')
            v.sv('C500', prec.vel)
        w.w18 = nd
        w.w14 = w.wC
    for c in range(4):                       # 0x08A0B940
        v.set('C7%d0' % c, save_m700[c])
    E.flags &= ~1
    return E, {nd.art: worlds[nd.art] for nd in E.nodes if nd.active and nd.parent != 0xFF}, P.ge


def _charge_ib(v, ib):
    v.lv('R300', ib[0]); v.lv('R301', ib[1]); v.lv('R302', ib[2])


def _ge(P, art):
    """0x089F4F60 -> 0x089F53B0: 12 BONEMATRIXDATA words (0x2B << 24 | float >> 8) + RET."""
    v = P.v
    v.set('S633', [P.scale_ge])
    v('vscl.t C630,C630,S633')
    words = []
    for c in range(4):
        for r in range(3):
            words.append(0x2B000000 | (bits(v.s('S6%d%d' % (c, r))) >> 8))
    words.append(0x0B000000)
    P.ge[art] = words


def _ab448(P, nd, w, flags):
    """0x089AB448: one node."""
    v = P.v; E = P.E
    if w.w4 != w.w14:
        if w.w4 is None:
            return
        v.lm(7, P.world(w.w4))                   # M700 = world of the parent
    L = E.locales[w.w8]
    v.lv('C000', L[3]); v.lv('C200', L[0]); v.lv('C210', L[1]); v.lv('C220', L[2])
    v('vmov.q C230,C730', s='[0,0,0,1]')
    v.tfm('vtfm4.q C530,E700,C000')              # world position of the joint
    v.mmul('vmmul.q M400,M700,M200')             # rest frame = parent x local
    if flags & 1:
        # reset (0x089AB4C8)
        M40 = P.world(w.wC)
        v.sv('C400', M40[0]); v.sv('C410', M40[1]); v.sv('C420', M40[2]); v.sv('C530', M40[3])
        v.set('S022', [_i2f(nd.u16(0x28), 4)])
        v.lv('C100', L[0]); v.lv('C500', L[3])
        v('vscl.q C000,C100,S022'); v('vadd.q C000,C500,C000')
        v.tfm('vtfm4.q C520,E700,C000')
        v.set('S000', [F32(nd.u8(0x24)) * F32(0.25)])
        v('vmov.q C510,C530'); v('vsub.s S511,S511,S000')
        v.set('S023', [K_MILLE]); v.set('S020', [F32(nd.u16(0x26)) * F32(2.0 ** -14)])
        v('vscl.q C000,C100,S023'); v('vadd.q C000,C500,C000')
        v.tfm('vtfm4.q C230,E700,C000')
        v('vsub.s S021,S020,S020', s='[1,Y,Z,W]')
        v('vscl.q C230,C230,S020'); v('vscl.q C510,C510,S021')
        v('vadd.q C510,C510,C230')
        _a9960(v)
        M40 = P.world(w.wC)
        v.lv('C000', M40[0]); v.lv('C010', M40[3])
        v('vscl.q C000,C000,S022'); v('vadd.q C000,C010,C000')
        v.sv('C000', nd.pos)
        _ab818(P, nd, w)
    else:
        s0 = _ab620(P, nd, w)
        _ab818(P, nd, w)
        if s0:
            _abaac(P, nd, w, flags)
            _ab9c4(P, nd, w)
            _abfdc(P, nd, w, flags)
    if nd.active & 1:
        _charge_ib(v, E.link_inverse[nd.art]); v('vidt.q R303')
        v.mmul('vmmul.q M600,M700,M300')
        v('vsub.t C630,C630,C120')
        _ge(P, nd.art)


def _i2f(x, k):
    """mtv + vi2f.s: integer (unsigned here) x 2^-k."""
    return F32(np.int32(x)) * F32(1.0 / (1 << k))


def _a9960(v):
    """0x089A9960: C230 = M400^T (C510 - C530, 1) (direction in the rest frame)."""
    v('vone.s S003'); v('vsub.t C000,C510,C530'); v.tfm('vtfm4.q C230,M400,C000')


def _a9970(v, quadrant=True):
    """0x089A9970 (quadrant=True) / 0x089A99C4: angles (S110, S111) of the direction C230, in quarter turns."""
    v('vdot.t S000,C230,C230'); v('vrsq.s S000,S000'); v('vone.s S003')
    v('vscl.t C000,C230,S000', s='[-Z,Y,Z,W]', d='[-1:1,-1:1,-1:1,M]')
    v('vdot.p S002,C002,C002', t='[-X,Y,Z,W]')
    v('vrsq.s S002,S002')
    v('vmul.s S001,S001,S002', d='[-1:1,M,M,M]')
    v('vcmp.p EN,C000,C000')
    v('vcmovt.p C000,C002,CC[...]', s='[0,0,Z,W]')
    v('vasin.p C110,C000')
    if quadrant:
        v('vcmp.s LT,S230,S000', t='[0,Y,Z,W]')
        v('vsub.s S000,S000,S111', s='[2,Y,Z,W]')
        v('vcmovt.s S111,S000,CC[0]')


def _a9a04(v):
    """0x089A9A04: M700 = M400 x Ry(S110) Rz(S111); column 3 = C530."""
    v('vrot.q C700,S111,[C,S,0,0]'); v('vrot.q C710,S111,[-S,C,0,0]')
    v('vmov.q C720,C720', s='[0,0,1,0]')
    v('vrot.q C730,S110,[C,0,-S,0]'); v('vrot.q C030,S110,[S,0,C,0]')
    v('vmov.q C010,C710')
    v.tfm('vtfm3.t C000,E700,C730'); v.tfm('vtfm3.t C020,E700,C030')
    v('vmov.q C730,C530')
    v.mmul('vmmul.t M700,M400,M000')


def _a9a34(P, art, length):
    """0x089A9A34: writes M40[art] = M700; C510 = tip of the bone (length / 16 along x)."""
    v = P.v; M40 = P.world(art)
    v.set('S000', [_i2f(length, 4)])
    v.sv('C700', M40[0]); v.sv('C710', M40[1]); v.sv('C720', M40[2]); v.sv('C730', M40[3])
    v('vscl.q C000,C700,S000'); v('vadd.q C510,C730,C000')


def _ab620(P, nd, w):
    """0x089AB620: integration of the aim point (returns 0 if the node was reset)."""
    v = P.v; E = P.E
    M40 = P.world(w.wC)                          # world of the previous frame
    a2 = nd.u16(0x28)
    v.set('S020', [_i2f(a2, 4)])
    v.lv('C100', M40[0]); v.lv('C500', M40[3])
    v('vscl.q C000,C100,S020'); v('vadd.q C520,C500,C000')       # old tip
    v.set('S000', [K_MILLE])
    v.lv('C010', nd.pos)
    v('vscl.q C000,C100,S000'); v('vadd.q C510,C500,C000')       # old aim point (1000)
    v('vsub.q C230,C510,C010')
    v('vdot.t S000,C230,C230')
    d2 = v.s('S000')
    if (bits(d2) & 0x7F800000) == 0x7F800000 or K_TELEPORT < d2:
        # 0x089AB6A4: reset to rest
        L = E.locales[w.w8]
        v.set('S022', [_i2f(a2, 4)])
        v.lv('C100', L[0]); v.lv('C500', L[3])
        v('vscl.q C000,C100,S022'); v('vadd.q C000,C500,C000')
        v.tfm('vtfm4.q C520,E700,C000')
        v.set('S000', [_i2f(nd.u8(0x24), 2)])
        v('vmov.q C510,C530'); v('vsub.s S511,S511,S000')
        v.set('S023', [K_MILLE]); v.set('S020', [_i2f(nd.u16(0x26), 14)])
        v('vscl.q C000,C100,S023'); v('vadd.q C000,C500,C000')
        v.tfm('vtfm4.q C230,E700,C000')
        v('vsub.s S021,S020,S020', s='[1,Y,Z,W]')
        v('vscl.q C230,C230,S020'); v('vscl.q C510,C510,S021')
        v('vadd.q C510,C510,C230')
        _a9960(v)
        v.lv('C000', M40[0]); v.lv('C010', M40[3])
        v('vscl.q C000,C000,S022'); v('vadd.q C000,C010,C000')
        v.sv('C000', nd.pos)
        return 0
    # 0x089AB740
    v.set('S000', [_i2f(nd.u8(0x25), 8)])
    v.sv('C510', nd.pos)                         # stores the aim point
    v('vscl.q C030,C230,S000')                   # damped inertia
    v.set('S000', [_i2f(nd.u8(0x24), 2)])
    v('vzero.q C010'); v('vsub.s S011,S011,S000')                # gravity
    v.lv('C500', nd.vel)
    v('vdot.t S000,C500,C500')
    vit2 = v.s('S000')
    v('vrsq.s S000,S000')
    if K_VMAX2 < vit2:
        v.set('S001', [K_VMAX])
        v('vcmp.s ES,S000,S000')
        v('vcmovt.s S000,S000,CC[0]', s='[0,Y,Z,W]')
        v('vmul.s S000,S000,S001')
        v('vscl.t C500,C500,S000')
    v('vadd.t C010,C010,C500')
    v('vzero.q C000'); v.sv('C000', nd.vel)
    L = E.locales[w.w8]
    v.lv('C100', L[0]); v.set('S020', [K_MILLE]); v.lv('C500', L[3])
    v('vscl.q C000,C100,S020'); v('vadd.q C000,C500,C000')
    v.tfm('vtfm4.q C230,E700,C000')              # aim point at rest
    v.set('S020', [_i2f(nd.u16(0x26), 14)])
    v.set('S021', [w.dt])
    v('vadd.t C510,C510,C030')
    v('vscl.t C010,C010,S021')
    v('vsub.s S021,S020,S020', s='[1,Y,Z,W]')
    v('vadd.t C510,C510,C010')
    v('vscl.q C000,C230,S020')
    v('vscl.q C510,C510,S021')
    v('vadd.q C510,C510,C000')                   # pull back towards rest
    _a9960(v)
    return 1


def _ab818(P, nd, w):
    """0x089AB818: angles, limits, rotation, twist, world write."""
    v = P.v
    _a9970(v, quadrant=(w.b3 == 0))
    a2 = nd.flags
    if a2 & 1:
        v.set('S010', [nd.s8(0x21)]); v.set('S011', [nd.s8(0x23)])
        v.set('S012', [nd.s8(0x20)]); v.set('S013', [nd.s8(0x22)])
        _vi2f_real(v, 'C010', 4, 6)
        v('vrcp.p C012,C012')
        v('vsub.p C002,C110,C010')
        v('vmul.p C012,C002,C012')
        v('vdot.p S012,C012,C012')
        r2 = v.s('S012')
        v('vrsq.s S013,S012')
        if K_ONE < r2:
            v('vscl.p C110,C002,S013'); v('vadd.p C110,C110,C010')
    elif a2 & 0x60:
        v.set('S010', [nd.s8(0x21)]); v.set('S011', [nd.s8(0x23)])
        v.set('S012', [nd.s8(0x20)]); v.set('S013', [nd.s8(0x22)])
        _vi2f_real(v, 'C010', 4, 6)
        v('vmin.p C000,C110,C012')
        v('vmax.p C000,C000,C010')
        if a2 & 0x20:
            v('vmov.s S110,S000')
        if a2 & 0x40:
            v('vmov.s S111,S001')
    _a9a04(v)
    v.lm(6, P.world(w.w4))
    if nd.flags & 0x80:
        s701 = v.s('S701')
        v.mmul('vmmul.t M300,M200,M000')
        k = nd.s8(0x2A) if F32(0.0) < s701 else nd.s8(0x2B)
        if k != 0:
            f1 = F32(k) * s701 * K_TORS + K_ONE
            v.set('S700', [f1])
            v('vscl.t C300,C300,S700')
            v.mmul('vmmul.t M700,M600,M300')
    _a9a34(P, w.wC, nd.u16(0x28))


def _vi2f_real(v, rname, n, k):
    """mtv of integers already stored as floats + vi2f: converts the integer values to float / 2^k."""
    idx = _regs(rname, n)
    v.r[idx] = (v.r[idx].astype(np.int64).astype(np.int32).astype(F32)) * F32(1.0 / (1 << k))


def _abaac(P, nd, w, flags):
    """0x089ABAAC: collisions with the objects of the node's list."""
    v = P.v
    w.b2 = 0
    if nd.flags & 2:
        return
    touche = 0
    pile0 = np.zeros(4, dtype=F32)             # sp+0: old tip (C520)
    if nd.colls:
        for co in nd.colls:
            t = co.type
            if not (0 < t < 5) or co.param == 0:
                continue
            if w.b2 == 0:
                w.b2 = 1
                v.sv('C510', w.save[0:4]); v.sv('C530', w.save[4:8])
                for c in range(4):
                    v.sv('C4%d0' % c, w.save[8 + 4 * c: 12 + 4 * c])
                v.sv('C520', pile0)
            _e0f84(P, co)
            _maj_coll(P, co)
            t = co.type
            if t == 2:
                r = _ab0d8(v, w.save, pile0, K_E68, K_E5C, K_E64)
            elif t in (1, 4):
                if t == 4:
                    r = _aae3c(v, w.save, pile0, K_E60, K_E5C, K_E58)
                else:
                    r = _aac08(v, w.save, pile0, K_E60, K_E5C, K_E58)
            else:
                continue
            touche |= r
    if w.b2:
        v.lv('C120', P.origin)
    if touche:
        v.lv('C510', w.save[0:4]); v.lv('C530', w.save[4:8])
        for c in range(4):
            v.lv('C4%d0' % c, w.save[8 + 4 * c: 12 + 4 * c])
        w.b2 = 0
        _a9960(v)
        _a9970(v)
        _a9a04(v)
        _a9a34(P, w.wC, nd.u16(0x28))
        v.sv('C510', nd.pos)


def _maj_coll(P, co):
    """0x089ABC10..0x089ABEE0: matrix of the object (rotations, translation), inverse, radii."""
    v = P.v
    if co.type == 0:
        _coll_regs(P, co); return
    v.lv('C000', co.q(0x100)); pile10 = v.get('C000').copy()
    v.midt(6); s1 = np.zeros((4, 4), dtype=F32); v.sm(6, s1)
    for o, axe in ((0x120, 'x'), (0x124, 'y'), (0x128, 'z')):
        v.lm(6, s1)
        v.set('S003', [co.v[o // 4]]); v('vcst.s S013,2/PI'); v('vmul.s S003,S003,S013')
        if axe == 'x':
            v('vmov.t C000,C000', s='[1,0,0,W]')
            v('vrot.t C010,S003,[0,C,S]'); v('vrot.t C020,S003,[0,-S,C]')
        elif axe == 'y':
            v('vmov.t C010,C010', s='[0,1,0,W]')
            v('vrot.t C000,S003,[C,0,-S]'); v('vrot.t C020,S003,[S,0,C]')
        else:
            v('vmov.t C020,C020', s='[0,0,1,W]')
            v('vrot.t C000,S003,[C,S,0]'); v('vrot.t C010,S003,[-S,C,0]')
        v.tfm('vtfm3.t C030,E000,C600'); v.tfm('vtfm3.t C110,E000,C610')
        v.tfm('vtfm3.t C120,E000,C620'); v.tfm('vtfm3.t R003,E000,C630')
        v('vmov.t C600,C030'); v('vmov.t C610,C110'); v('vmov.t C620,C120'); v('vmov.t C630,R003')
        v.sm(6, s1)
    v.lv('C500', pile10); v.lm(6, s1)
    v('vadd.t C630,C630,C500')
    v.sm(6, s1)
    v.lm(0, s1); v.sm(0, co.m(0xD0))
    with np.errstate(all='ignore'):
        co.v[0] = K_ONE / co.v[0x140 // 4]; co.v[1] = K_ONE / co.v[0x144 // 4]; co.v[2] = K_ONE / co.v[0x148 // 4]
    v.lm(3, P.world(co.param)); v.lm(6, co.m(0xD0))
    v.mmul('vmmul.q M000,M300,M600')
    v.sm(0, co.m(0x10))
    v.lm(0, co.m(0x50)); v.sm(0, co.m(0x90))
    # 0x089ABF94: inverse
    v.mmov('vmmov.q M300,M700')
    v.lm(7, co.m(0x10))
    _inverse(v)
    v.sm(7, co.m(0x50))
    v.mmov('vmmov.q M700,M300')
    _coll_regs(P, co)


def _coll_regs(P, co):
    """0x089ABE64: M600 = inverse / radii, M300 = old inverse / radii, M200 = world x radii."""
    v = P.v
    v.lv('C500', co.q(0))
    v.lm(6, co.m(0x50))
    for c in range(4):
        v('vmul.t C6%d0,C6%d0,C500' % (c, c))
    v.lm(3, co.m(0x90))
    for c in range(4):
        v('vmul.t C3%d0,C3%d0,C500' % (c, c))
    v.lv('C500', co.q(0x140))
    v.lm(2, co.m(0x10))
    v('vscl.t C200,C200,S500'); v('vscl.t C210,C210,S501'); v('vscl.t C220,C220,S502')
    v('vadd.s S102,S500,S502'); v('vmov.s S103,S501')
    v('vmul.s S102,S102,S102', t='[1/2,Y,Z,W]')
    v('vrcp.p C000,C102')
    v('vmul.p C102,C102,C000', t='[Y,X,Z,W]')


def _inverse(v):
    """0x08A0B978: affine inverse of M700 (adjugate / determinant)."""
    v('vcrsp.t C620,C700,C710')
    v('vdot.t S000,C620,C720')
    v('vcrsp.t C600,C710,C720')
    v('vcrsp.t C610,C720,C700')
    v('vcmp.s EZ,S000,S000')
    v('vcmovt.s S000,S000,CC[0]', s='[1,Y,Z,W]')
    v('vrcp.s S000,S000')
    v('vmov.t C630,C730', s='[-X,-Y,-Z,W]')
    v.mmov('vmmov.t M700,E600')
    v('vscl.t C700,C700,S000'); v('vscl.t C710,C710,S000'); v('vscl.t C720,C720,S000')
    v.tfm('vtfm3.t C730,E700,C630')


def _e0f84(P, co):
    """0x088E0F84: +0x90 = +0x50; P = world x +0xD0; +0x10 = P x diag; +0x50 = inverse(P) / radii.
    (The diag read here is diag(0, 0, 0, 1); +0x10 is recomputed by 0x089ABE0C anyway.)"""
    v = P.v
    v.lm(3, P.world(co.param)); v.lm(6, co.m(0xD0))
    v.mmul('vmmul.q M000,M300,M600')
    pile = np.zeros((4, 4), dtype=F32); v.sm(0, pile)
    co.m(0x90)[:] = co.m(0x50)
    v.midt(6); diag = np.zeros((4, 4), dtype=F32); v.sm(6, diag)
    # 0x088E1014.. (instructions hidden by the JIT, restored: lwc1 f0,64/84/104(sp)): the branch
    # delay slot writes 0 on the diagonal; a negative radius gives -0. Type 2, y axis: r1 x 0.5
    # (0x08AE43DC) if negative, otherwise 0.
    for k, o in enumerate((0x140, 0x144, 0x148)):
        r = co.v[o // 4]
        if co.type == 2 and k == 1:
            f1 = r * F32(0.5)
            diag[k][k] = diag[k][k] * f1 if f1 < F32(0.0) else F32(0.0)
            continue
        diag[k][k] = F32(0.0) * r if r < F32(0.0) else F32(0.0)
    v.lm(3, pile); v.lm(6, diag)
    v.mmul('vmmul.q M000,M300,M600')
    v.sm(0, co.m(0x10))
    v.mmov('vmmov.q M300,M700')
    v.lm(7, pile)
    _inverse(v)
    v.sm(7, co.m(0x50))
    v.mmov('vmmov.q M700,M300')
    v.lv('C500', co.q(0))
    v.lm(6, co.m(0x50))
    for c in range(4):
        v('vmul.t C6%d0,C6%d0,C500' % (c, c))
    v.sm(6, co.m(0x50))


def _nan_xyz(m4):
    return any((bits(x) & 0x7F800000) == 0x7F800000 for x in m4[:3])


def _end_coll(v, a0):
    """Shared ending: writes C530 (unit frame), then brings it back to the world through M200 (radii)."""
    v.sv('C530', a0)
    if _nan_xyz(a0):
        raise FloatingPointError('collision: NaN (the game writes at 0x7B)')
    v('vmov.q C000,C530', s='[X,Y,Z,1]')
    v.tfm('vtfm4.q C530,E200,C000')
    v.sv('C530', a0)
    return 1


def _aac08(v, a0, a1, f12, f13, f14):
    """0x089AAC08: ellipsoid (type 1). a0 = current point (work area +0x20), a1 = old tip."""
    v.lv('C010', a0[0:4]); v.lv('C020', a1)
    v.tfm('vtfm4.q C500,E600,C010')
    v.tfm('vtfm4.q C510,E300,C020')
    v('vsub.t C400,C510,C500')
    v('vdot.t S000,C400,C400')
    v('vcst.s S002,MaxFloat')
    d2 = v.s('S000')
    v('vrsq.s S001,S000')
    f12 = f12 * f12
    if d2 < f12:
        v('vdot.t S000,C500,C500'); v('vcst.s S002,MaxFloat')
        r2 = v.s('S000')
        v('vrsq.s S001,S000')
        if K_ONE <= r2:
            return 0
        return _output_surface(v, a0, f13)
    # 0x089AAD00: segment old -> current
    v('vcmp.s ES,S001,S001')
    v('vdot.t S000,C500,C400')
    v('vcmovt.s S001,S002,CC[0]')
    v('vscl.t C400,C400,S001')
    v('vmul.s S000,S000,S001', t='[-X,Y,Z,W]')
    v('vscl.t C410,C400,S000')
    v('vadd.t C410,C410,C500')
    v('vdot.t S000,C410,C410')
    f1 = K_ONE; h2 = v.s('S000')
    if f1 <= h2:
        return 0
    v('vdot.t S002,C500,C500')
    v('vsub.t C530,C510,C410')
    v('vsub.t C430,C500,C410')
    r2 = v.s('S002')
    v('vdot.t S003,C530,C430')
    s3 = v.s('S003')
    if f1 <= r2 and F32(0.0) < s3:
        return 0
    return _output_segment(v, a0, f13, f14)


def _output_surface(v, a0, f13):
    v('vcmp.s ES,S001,S001')
    v('vcmovt.s S001,S002,CC[0]')
    v('vscl.t C430,C500,S001')
    v('vscl.t C530,C500,S001')
    v('vsub.t C420,C500,C530')
    v.set('S001', [f13])
    v('vdot.t S000,C420,C430')
    v('vmul.s S002,S000,S001', t='[-X,Y,Z,W]')
    v('vscl.t C000,C430,S002')
    v('vadd.t C530,C530,C000')
    return _end_coll(v, a0)


def _output_segment(v, a0, f13, f14):
    v('vsub.s S000,S000,S000', s='[1,Y,Z,W]')
    v('vsqrt.s S000,S000')
    v('vscl.t C530,C400,S000')
    v('vadd.t C430,C530,C410')
    v('vadd.t C530,C530,C410')
    return _segment_end(v, a0, f13, f14)


def _segment_end(v, a0, f13, f14):
    v.set('S000', [f13]); v.set('S001', [f14])
    v('vsub.t C420,C500,C530')
    v('vsub.p C002,C000,C000', s='[0,1,Z,W]')
    v('vdot.t S001,C420,C430')
    v('vmul.s S002,S002,S001')
    v('vscl.t C010,C430,S002')
    v('vscl.t C020,C430,S001')
    v('vadd.t C530,C530,C010')
    v('vsub.t C420,C420,C020')
    v('vscl.t C420,C420,S003')
    v('vadd.t C530,C530,C420')
    return _end_coll(v, a0)


def _aae3c(v, a0, a1, f12, f13, f14):
    """0x089AAE3C: half-ellipsoid (type 4, y >= 0 only)."""
    v.lv('C010', a0[0:4]); v.lv('C020', a1)
    v.tfm('vtfm4.q C500,E600,C010')
    v.tfm('vtfm4.q C510,E300,C020')
    y0 = v.s('S501'); y1 = v.s('S511')
    if y0 < F32(0.0) and y1 < F32(0.0):
        return 0
    v('vsub.t C400,C510,C500')
    v('vdot.t S000,C400,C400')
    v('vcst.s S002,MaxFloat')
    d2 = v.s('S000')
    v('vrsq.s S001,S000')
    if y1 < f12 * f12:
        if d2 < F32(0.0):
            return 0
        v('vdot.t S000,C500,C500'); v('vcst.s S002,MaxFloat')
        r2 = v.s('S000')
        v('vrsq.s S001,S000')
        if K_ONE <= r2:
            return 0
        return _output_surface(v, a0, f13)
    v('vcmp.s ES,S001,S001')
    v('vdot.t S000,C500,C400')
    v('vcmovt.s S001,S002,CC[0]')
    v('vscl.t C400,C400,S001')
    v('vmul.s S000,S000,S001', t='[-X,Y,Z,W]')
    v('vscl.t C410,C400,S000')
    v('vadd.t C410,C410,C500')
    v('vdot.t S000,C410,C410')
    h2 = v.s('S000')
    if K_ONE <= h2:
        return 0
    v('vdot.t S002,C500,C500')
    v('vsub.t C530,C510,C410')
    v('vsub.t C430,C500,C410')
    r2 = v.s('S002')
    v('vdot.t S003,C530,C430')
    s3 = v.s('S003')
    if K_ONE <= r2 and F32(0.0) < s3:
        return 0
    v('vsub.s S000,S000,S000', s='[1,Y,Z,W]')
    v('vsqrt.s S000,S000')
    v('vone.s S533')
    v('vscl.t C530,C400,S000')
    v('vadd.t C430,C530,C410')
    y = v.s('S431')
    v('vadd.t C530,C530,C410')                  # 0x089AB028: executed before the test
    if y < F32(0.0):
        return 0
    return _segment_end(v, a0, f13, f14)


def _ab0d8(v, a0, a1, f12, f13, f14):
    """0x089AB0D8: elliptical cylinder (type 2), y axis between -0.5 and 0.5 (unit frame)."""
    v.lv('C010', a0[0:4]); v.lv('C020', a1)
    v.tfm('vtfm4.q C500,E600,C010')
    v.tfm('vtfm4.q C510,E300,C020')
    y0 = v.s('S501'); y1 = v.s('S511')
    v('vsub.t C400,C510,C500', s='[X,0,Z,W]', t='[X,0,Z,W]')
    if y0 <= K_E74 and y1 <= K_E74:
        return 0
    if K_E78 <= y0 and K_E78 <= y1:
        return 0
    v('vdot.t S000,C400,C400')
    v('vcst.s S002,MaxFloat')
    v('vabs.s S003,S501')
    d2 = v.s('S000')
    v('vrsq.s S001,S000')
    if d2 < f12 * f12:
        if K_E78 <= v.s('S003'):
            return 0
        v('vdot.t S000,C500,C500', t='[X,0,Z,W]')
        v('vcst.s S002,MaxFloat')
        r2 = v.s('S000')
        v('vrsq.s S001,S000')
        if K_ONE <= r2:
            return 0
        v('vcmp.s ES,S001,S001')
        v('vcmovt.s S001,S002,CC[0]')
        v('vmul.t C530,C500,C000', t='[Y,1,Y,W]')
        v('vmul.t C430,C500,C000', t='[Y,0,Y,W]')
        v('vsub.t C420,C500,C530')
        v.set('S001', [f13])
        v('vdot.t S000,C420,C430')
        v('vmul.s S002,S000,S001', t='[-X,Y,Z,W]')
        v('vscl.t C000,C430,S002')
        v('vadd.t C530,C530,C000')
        return _end_coll(v, a0)
    v('vcmp.s ES,S001,S001')
    v('vdot.t S000,C500,C400')
    v('vcmovt.s S001,S002,CC[0]')
    v('vscl.t C400,C400,S001')
    v('vmul.s S000,S000,S001', t='[-X,Y,Z,W]')
    v('vscl.t C410,C400,S000')
    v('vadd.t C410,C410,C500', t='[X,0,Z,W]')
    v('vdot.t S000,C410,C410')
    if K_ONE <= v.s('S000'):
        return 0
    v('vdot.t S002,C500,C500', t='[X,0,Z,W]')
    v('vsub.t C530,C510,C410', s='[X,0,Z,W]')
    v('vsub.t C430,C500,C410', s='[X,0,Z,W]')
    r2 = v.s('S002')
    v('vdot.t S003,C530,C430')
    if K_ONE <= r2 and F32(0.0) < v.s('S003'):
        return 0
    v('vsub.s S000,S000,S000', s='[1,Y,Z,W]')
    v('vsqrt.s S000,S000')
    v('vone.s S533')
    v('vscl.t C530,C400,S000')
    v('vadd.t C530,C530,C410')
    v('vsub.t C400,C500,C510')
    v('vrcp.s S001,S400')
    v('vsub.s S000,S530,S510')
    v('vmul.s S000,S000,S001')
    v('vscl.t C530,C400,S000')
    v('vadd.t C530,C530,C510')
    y = v.s('S531')
    if K_E78 <= y or y <= K_E74:
        v('vabs.s S002,S531')
        v('vrcp.s S001,S401')
        v('vsub.s S000,S002,S511')
        v('vmul.s S000,S000,S001')
        v('vscl.t C530,C400,S000')
        v('vadd.t C530,C530,C510')
        v('vadd.t C430,C000,C000', s='[0,Z,0,W]', t='[0,Z,0,W]')
        v('vdot.t S000,C530,C530', t='[X,0,Z,W]')
        if K_ONE <= v.s('S000'):
            return 0
    else:
        v('vmov.t C430,C530', s='[X,0,Z,W]')
    return _segment_end(v, a0, f13, f14)


def _ab9c4(P, nd, w):
    """0x089AB9C4: floor (world y = 0)."""
    v = P.v
    if nd.flags & 8:
        return
    b2 = w.b2
    if b2:
        v.lv('C510', w.save[0:4])
    if F32(0.0) <= v.s('S511'):
        return
    if b2:
        v.lv('C530', w.save[4:8])
        for c in range(4):
            v.lv('C4%d0' % c, w.save[8 + 4 * c: 12 + 4 * c])
        w.b2 = 0
    v.set('S010', [_i2f(nd.u16(0x28), 4)])
    v('vsub.q C230,C510,C530')
    v('vmov.s S011,S531')
    v('vdot.t S000,C230,C230', t='[X,0,Z,W]')
    v('vdot.p S012,C010,C010', t='[X,-Y,Z,W]')
    v('vzero.s S013')
    v('vrsq.s S000,S000')
    v('vmax.s S012,S012,S013')
    v('vscl.t C230,C230,S000')
    v('vsqrt.s S012,S012')
    v('vone.s S003')
    v('vscl.t C000,C230,S012')
    v('vsub.s S001,S013,S531')
    v.tfm('vtfm4.q C230,M400,C000')
    _a9970(v)
    _a9a04(v)
    _a9a34(P, w.wC, nd.u16(0x28))
    v.sv('C510', nd.pos)


def _abfdc(P, nd, w, flags):
    """0x089ABFDC: links between nodes (type 5 objects)."""
    if nd.flags & 4 or not nd.colls:
        return
    for co in nd.colls:
        if co.type == 5 and co.param != 0:
            _a9c50(P, nd, w, co)


def _a9c50(P, nd, w, co):
    """0x089A9C50: spring between the tips of two nodes (velocities +0x10)."""
    v = P.v; E = P.E
    j = co.param
    other = E.nodes[j]
    art_other = w.wC + (j - w.num)
    M = P.world(art_other)
    v.set('S020', [nd.u16(0x28)]); v.set('S021', [other.u16(0x28)])
    idx = _regs('C020', 2); v.r[idx] = np.array([nd.u16(0x28), other.u16(0x28)], dtype=np.int32).astype(F32) * F32(1 / 16)
    v.lv('C600', M[0]); v.lv('C630', M[3])
    v('vscl.t C000,C700,S020'); v('vscl.t C010,C600,S021')
    v.lv('C020', co.q(0x140))
    v('vadd.t C000,C000,C730'); v('vadd.t C010,C010,C630')
    v('vmov.s S003,S020')
    v.set('S023', [K_LINK])
    v('vsub.t C000,C010,C000')
    v('vmul.s S023,S023,S021')
    v('vdot.q S021,C000,C000', t='[X,Y,Z,-W]')
    v('vdot.t S020,C000,C000')
    e = v.s('S021')
    v('vsqrt.s S020,S020')
    if e <= F32(0.0):
        return
    v('vsub.s S020,S020,S003'); v('vone.s S021'); v('vmul.s S020,S020,S023'); v('vmin.s S020,S020,S021')
    v.lv('C010', nd.vel)
    v('vmul.s S020,S020,S020')
    v.lv('C030', other.vel)
    v('vscl.t C000,C000,S020'); v('vadd.t C010,C010,C000'); v('vsub.t C030,C030,C000')
    v.sv('C010', nd.vel); v.sv('C030', other.vel)


# ---------------------------------------------------------------- oracle: the game's code, interpreted
# Used to check the branches the snapshots do not exercise (collisions, floor, limits, twist,
# links...): 0x089A9D28 is run instruction by instruction from PPSSPP's listings (CODE,
# code_*.asm), with the same VFPU operations as the transcription, and the results are compared.
CODE = Path(os.environ.get('DR_CODE', Path(__file__).resolve().parents[2] / 'workspace/dr-code'))

# 0x088E0F84 is outside the listings: read back from RAM; the first instructions of JIT blocks
# ("emuhack") are restored from context (0x088E0C88 has the same code without a marker).
LIST_E0F84 = """088e0f84 addiu sp,sp,-144;088e0f88 sw s0,128(sp);088e0f8c addu s0,a0,zero;088e0f90 addiu v1,s0,208
088e0f94 sw ra,136(sp);088e0f98 sw s1,132(sp);088e0f9c lw v0,272(a0);088e0fa0 lv.q C300,0(v0)
088e0fa4 lv.q C310,16(v0);088e0fa8 lv.q C320,32(v0);088e0fac lv.q C330,48(v0);088e0fb0 lv.q C600,0(v1)
088e0fb4 lv.q C610,16(v1);088e0fb8 lv.q C620,32(v1);088e0fbc lv.q C630,48(v1);088e0fc0 vmmul.q M000,M300,M600
088e0fc4 sv.q C000,0(sp);088e0fc8 sv.q C010,16(sp);088e0fcc sv.q C020,32(sp);088e0fd0 sv.q C030,48(sp)
088e0fd4 addiu s1,s0,80;088e0fd8 addiu v1,s0,144;088e0fdc lv.q C000,0(s1);088e0fe0 lv.q C010,16(s1)
088e0fe4 lv.q C020,32(s1);088e0fe8 lv.q C030,48(s1);088e0fec sv.q C000,0(v1);088e0ff0 sv.q C010,16(v1)
088e0ff4 sv.q C020,32(v1);088e0ff8 sv.q C030,48(v1);088e0ffc addiu a0,sp,64;088e1000 vmidt.q M600
088e1004 sv.q C600,0(a0);088e1008 sv.q C610,16(a0);088e100c sv.q C620,32(a0);088e1010 sv.q C630,48(a0)
088e1014 mtc1 zero,f0;088e1018 lwc1 f1,320(s0);088e101c c.lt f1,f0;088e1020 nop;088e1024 bc1f 0x088e1038
088e1028 swc1 f0,64(sp);088e102c lwc1 f0,64(sp);088e1030 mul.s f0,f0,f1;088e1034 swc1 f0,64(sp)
088e1038 addiu v0,zero,2;088e103c lw v1,280(s0);088e1040 beql v1,v0,0x088e1140;088e1044 lui v0,0x8ae
088e1048 lwc1 f1,324(s0);088e104c mtc1 zero,f0;088e1050 c.lt f1,f0;088e1054 nop;088e1058 bc1f 0x088e106c
088e105c swc1 f0,84(sp);088e1060 lwc1 f0,84(sp);088e1064 mul.s f0,f0,f1;088e1068 swc1 f0,84(sp)
088e106c lwc1 f1,328(s0);088e1070 mtc1 zero,f0;088e1074 c.lt f1,f0;088e1078 nop;088e107c bc1f 0x088e108c
088e1080 addu v1,a0,zero;088e1084 lwc1 f0,104(sp);088e1088 mul.s f0,f0,f1;088e108c swc1 f0,104(sp)
088e1090 addiu a0,s0,16;088e1094 lv.q C300,0(sp);088e1098 lv.q C310,16(sp);088e109c lv.q C320,32(sp)
088e10a0 lv.q C330,48(sp);088e10a4 lv.q C600,0(v1);088e10a8 lv.q C610,16(v1);088e10ac lv.q C620,32(v1)
088e10b0 lv.q C630,48(v1);088e10b4 vmmul.q M000,M300,M600;088e10b8 sv.q C000,0(a0);088e10bc sv.q C010,16(a0)
088e10c0 sv.q C020,32(a0);088e10c4 sv.q C030,48(a0);088e10c8 vmmov.q M300,M700;088e10cc lv.q C700,0(sp)
088e10d0 lv.q C710,16(sp);088e10d4 lv.q C720,32(sp);088e10d8 lv.q C730,48(sp);088e10dc jal 0x08a0b978
088e10e0 nop;088e10e4 sv.q C700,0(s1);088e10e8 sv.q C710,16(s1);088e10ec sv.q C720,32(s1)
088e10f0 sv.q C730,48(s1);088e10f4 vmmov.q M700,M300;088e10f8 lv.q C500,0(s0);088e10fc lv.q C600,0(s1)
088e1100 lv.q C610,16(s1);088e1104 lv.q C620,32(s1);088e1108 lv.q C630,48(s1);088e110c vmul.t C600,C600,C500
088e1110 vmul.t C610,C610,C500;088e1114 vmul.t C620,C620,C500;088e1118 vmul.t C630,C630,C500
088e111c sv.q C600,0(s1);088e1120 sv.q C610,16(s1);088e1124 sv.q C620,32(s1);088e1128 sv.q C630,48(s1)
088e112c lw ra,136(sp);088e1130 lw s1,132(sp);088e1134 lw s0,128(sp);088e1138 jr ra;088e113c addiu sp,sp,144
088e1140 lwc1 f0,324(s0);088e1144 lwc1 f1,17372(v0);088e1148 mtc1 zero,f2;088e114c mul.s f1,f0,f1
088e1150 c.lt f1,f2;088e1154 nop;088e1158 bc1t 0x088e1064;088e115c lwc1 f0,84(sp);088e1160 j 0x088e106c
088e1164 swc1 f2,84(sp)"""

_GPR = 'zero at v0 v1 a0 a1 a2 a3 t0 t1 t2 t3 t4 t5 t6 t7 s0 s1 s2 s3 s4 s5 s6 s7 t8 t9 k0 k1 gp sp fp ra'.split()
_GI = {n: i for i, n in enumerate(_GPR)}
_LISTS = None


def _lists():
    """Instructions of the PPSSPP listings that are needed (address -> (mnemonic, operands))."""
    global _LISTS
    if _LISTS is not None:
        return _LISTS
    ins = {}
    ranges = [(0x08900000, 0x08960000, 'code_8900000.asm'), (0x08960000, 0x089B0000, 'code_8960000.asm'), (0x089B0000, 0x089D0000, 'code_89b0000.asm'),
              (0x089D0000, 0x08A30000, 'code_89d0000.asm')]
    for lo, hi, rname in ranges:
        for row in (CODE / rname).read_text().splitlines():
            if '<' in row:
                row = row[:row.index('<')]
            p = row.split(None, 2)
            if len(p) < 2:
                continue
            a = int(p[0], 16)
            if a not in ins:
                ins[a] = (p[1], p[2].strip() if len(p) > 2 else '')
    for e in LIST_E0F84.replace('\n', ';').split(';'):
        p = e.split(None, 2)
        ins[int(p[0], 16)] = (p[1], p[2] if len(p) > 2 else '')
    _LISTS = ins
    return ins


class Oracle:
    """Minimal MIPS / VFPU interpreter (the subset used by 0x089A9D28)."""

    def __init__(self, ram, regs_json, vfpu):
        self.ram = ram                                  # bytearray of user RAM (0x08800000)
        self.pad = bytearray(0x4000)                    # scratchpad 0x00010000 (work area)
        self.g = [0] * 32
        for n, x in regs_json['GPR'].items():
            if n in _GI:
                self.g[_GI[n]] = x & M32
        self.f = np.zeros(32, dtype=np.uint32)
        self.fcc = False; self.lo = 0; self.hi = 0
        self.v = vfpu
        self.ins = _lists()
        self.pfx = {}
        self.n = 0

    # memory
    def _loc(self, a, n):
        a &= 0x3FFFFFFF
        if 0x08800000 <= a and a + n <= 0x0A000000:
            return self.ram, a - RAM0
        if 0x00010000 <= a and a + n <= 0x00014000:
            return self.pad, a - 0x00010000
        raise MemoryError(hex(a))

    def read(self, a, fmt):
        b, o = self._loc(a, struct.calcsize(fmt))
        return struct.unpack_from(fmt, b, o)[0]

    def write(self, a, fmt, x):
        b, o = self._loc(a, struct.calcsize(fmt))
        struct.pack_into(fmt, b, o, x)

    def fl(self, a, n):
        b, o = self._loc(a, 4 * n)
        return np.frombuffer(b, dtype=F32, count=n, offset=o)

    # registers
    def R(self, n):
        return self.g[_GI[n]]

    def W(self, n, x):
        if n != 'zero':
            self.g[_GI[n]] = x & M32

    def Rs(self, n):
        x = self.R(n)
        return x - (1 << 32) if x & 0x80000000 else x

    def F(self, n):
        return self.f[int(n[1:])].view(F32)

    def WF(self, n, x):
        self.f[int(n[1:])] = np.array(x, dtype=F32).view(np.uint32)

    @staticmethod
    def _mem(op):
        off, base = op[:-1].split('(')
        return int(off, 0), base

    def call(self, pc, **args):
        for k, x in args.items():
            self.W(k, x)
        FIN = 0x0FFFFFF0
        self.W('ra', FIN)
        while pc != FIN:
            pc = self.pas(pc)
        return self.R('v0')

    def _next(self, pc):
        return pc + 4 if (pc + 4) in self.ins else pc + 8

    def pas(self, pc):
        mn, ops = self.ins[pc]
        self.n += 1
        if self.n > 2000000:
            raise RuntimeError('loop')
        a = [o.strip() for o in ops.split(',')] if ops else []
        br = self._branch(mn, a, pc)
        if br is None:
            self.exe(mn, a, pc)
            return self._next(pc)
        taken, target, likely, link = br
        if likely and not taken:
            return pc + 8
        if link:
            self.W('ra', pc + 8)
        if isinstance(target, str):              # replaced function (stub)
            m2, o2 = self.ins[pc + 4]
            self.exe(m2, [o.strip() for o in o2.split(',')] if o2 else [], pc + 4)
            self._stub(target)
            return pc + 8
        m2, o2 = self.ins[pc + 4]
        self.exe(m2, [o.strip() for o in o2.split(',')] if o2 else [], pc + 4)
        return target if taken else pc + 8

    def _stub(self, rname):
        if rname == 'memset':
            a0, a1, a2 = self.R('a0'), self.R('a1'), self.R('a2')
            for i in range(a2):
                self.write(a0 + i, '<B', a1 & 0xFF)
            self.W('v0', a0)
        elif 'Dcache' in rname:
            self.W('v0', 0)
        else:
            raise NotImplementedError(rname)

    def _target(self, t):
        if t.startswith('0x'):
            return int(t, 16)
        if t.startswith('z_un_'):
            return int(t[5:], 16)
        return t

    def _branch(self, mn, a, pc):
        R, Rs = self.R, self.Rs
        if mn in ('beq', 'beql', 'bne', 'bnel'):
            eq = R(a[0]) == R(a[1])
            return (eq if mn.startswith('beq') else not eq), int(a[2], 16), mn.endswith('l'), False
        if mn in ('blez', 'bgtz', 'bltz', 'bgez', 'bgtzl', 'blezl'):
            x = Rs(a[0])
            c = {'blez': x <= 0, 'bgtz': x > 0, 'bltz': x < 0, 'bgez': x >= 0, 'bgtzl': x > 0, 'blezl': x <= 0}[mn]
            return c, int(a[1], 16), mn.endswith('l'), False
        if mn in ('bc1t', 'bc1f', 'bc1tl', 'bc1fl'):
            c = self.fcc if mn.startswith('bc1t') else not self.fcc
            return c, int(a[0], 16), mn.endswith('l'), False
        if mn == 'j':
            return True, self._target(a[0]), False, False
        if mn == 'jal':
            return True, self._target(a[0]), False, True
        if mn == 'jr':
            return True, R(a[0]), False, False
        return None

    def exe(self, mn, a, pc):
        R, Rs, W = self.R, self.Rs, self.W
        v = self.v
        if mn == 'nop':
            return
        if mn in ('addiu', 'addi'):
            W(a[0], R(a[1]) + int(a[2], 0)); return
        if mn == 'li':
            W(a[0], int(a[1], 0)); return
        if mn == 'lui':
            W(a[0], int(a[1], 0) << 16); return
        if mn == 'move':
            W(a[0], R(a[1])); return
        if mn in ('addu', 'add'):
            W(a[0], R(a[1]) + R(a[2])); return
        if mn in ('subu', 'sub'):
            W(a[0], R(a[1]) - R(a[2])); return
        if mn == 'and':
            W(a[0], R(a[1]) & R(a[2])); return
        if mn == 'or':
            W(a[0], R(a[1]) | R(a[2])); return
        if mn == 'xor':
            W(a[0], R(a[1]) ^ R(a[2])); return
        if mn == 'nor':
            W(a[0], ~(R(a[1]) | R(a[2]))); return
        if mn == 'andi':
            W(a[0], R(a[1]) & int(a[2], 0)); return
        if mn == 'ori':
            W(a[0], R(a[1]) | int(a[2], 0)); return
        if mn == 'xori':
            W(a[0], R(a[1]) ^ int(a[2], 0)); return
        if mn == 'sll':
            W(a[0], R(a[1]) << int(a[2], 0)); return
        if mn == 'srl':
            W(a[0], R(a[1]) >> int(a[2], 0)); return
        if mn == 'sra':
            W(a[0], Rs(a[1]) >> int(a[2], 0)); return
        if mn == 'slt':
            W(a[0], int(Rs(a[1]) < Rs(a[2]))); return
        if mn == 'sltu':
            W(a[0], int(R(a[1]) < R(a[2]))); return
        if mn == 'slti':
            W(a[0], int(Rs(a[1]) < int(a[2], 0))); return
        if mn == 'sltiu':
            W(a[0], int(R(a[1]) < (int(a[2], 0) & M32))); return
        if mn == 'movz':
            if R(a[2]) == 0:
                W(a[0], R(a[1]))
            return
        if mn == 'movn':
            if R(a[2]) != 0:
                W(a[0], R(a[1]))
            return
        if mn == 'max':
            W(a[0], max(Rs(a[1]), Rs(a[2]))); return
        if mn == 'min':
            W(a[0], min(Rs(a[1]), Rs(a[2]))); return
        if mn == 'seb':
            W(a[0], s8(R(a[1]))); return
        if mn == 'seh':
            x = R(a[1]) & 0xFFFF; W(a[0], x - 0x10000 if x & 0x8000 else x); return
        if mn == 'ext':
            pos, size = int(a[2], 0), int(a[3], 0)
            W(a[0], (R(a[1]) >> pos) & ((1 << size) - 1)); return
        if mn == 'ins':
            pos, size = int(a[2], 0), int(a[3], 0)
            m = ((1 << size) - 1) << pos
            W(a[0], (R(a[0]) & ~m) | ((R(a[1]) << pos) & m)); return
        if mn == 'mult':
            p = Rs(a[0]) * Rs(a[1]); self.lo = p & M32; self.hi = (p >> 32) & M32; return
        if mn == 'mflo':
            W(a[0], self.lo); return
        if mn in ('lw', 'lh', 'lhu', 'lb', 'lbu'):
            off, b = self._mem(a[1]); ad = R(b) + off
            fmt = {'lw': '<I', 'lh': '<h', 'lhu': '<H', 'lb': '<b', 'lbu': '<B'}[mn]
            W(a[0], self.read(ad, fmt)); return
        if mn in ('sw', 'sh', 'sb'):
            off, b = self._mem(a[1]); ad = R(b) + off
            if (ad & 0x3FFFFFFF) < 0x100:
                raise FloatingPointError('write at 0x%x (the game\'s NaN trap)' % ad)
            fmt, m = {'sw': ('<I', M32), 'sh': ('<H', 0xFFFF), 'sb': ('<B', 0xFF)}[mn]
            self.write(ad, fmt, R(a[0]) & m); return
        if mn == 'lwc1':
            off, b = self._mem(a[1]); self.f[int(a[0][1:])] = self.read(R(b) + off, '<I'); return
        if mn == 'swc1':
            off, b = self._mem(a[1]); self.write(R(b) + off, '<I', int(self.f[int(a[0][1:])])); return
        if mn == 'mtc1':
            self.f[int(a[1][1:])] = R(a[0]); return
        if mn == 'mfc1':
            W(a[0], int(self.f[int(a[1][1:])])); return
        with np.errstate(all='ignore'):
            if mn in ('add.s', 'sub.s', 'mul.s', 'div.s'):
                x, y = self.F(a[1]), self.F(a[2])
                self.WF(a[0], {'add.s': x + y, 'sub.s': x - y, 'mul.s': x * y, 'div.s': x / y}[mn]); return
            if mn == 'neg.s':
                self.WF(a[0], -self.F(a[1])); return
            if mn == 'mov.s':
                self.f[int(a[0][1:])] = self.f[int(a[1][1:])]; return
            if mn == 'cvt.s.w':
                self.WF(a[0], F32(np.uint32(self.f[int(a[1][1:])]).astype(np.int32))); return
            if mn == 'trunc.w.s':
                self.f[int(a[0][1:])] = truncate(self.F(a[1])) & M32; return
            if mn in ('c.lt', 'c.le', 'c.eq', 'c.lt.s', 'c.le.s'):
                x, y = self.F(a[0]), self.F(a[1])
                self.fcc = bool({'c.lt': x < y, 'c.le': x <= y, 'c.eq': x == y}[mn[:4]]); return
        # VFPU
        if mn in ('vpfxs', 'vpfxt', 'vpfxd'):
            self.pfx[mn[4]] = ops_raw(a); return
        if mn in ('lv.q', 'lv.s'):
            off, b = self._mem(a[1]); v.lv(a[0], self.fl(R(b) + off, 4 if mn == 'lv.q' else 1)); return
        if mn in ('sv.q', 'sv.s'):
            off, b = self._mem(a[1]); n = 4 if mn == 'sv.q' else 1
            out = np.zeros(n, dtype=F32); v.sv(a[0], out)
            bb, o = self._loc(R(b) + off, 4 * n); bb[o:o + 4 * n] = out.tobytes(); return
        if mn == 'mtv':
            v.r[_regs(a[1], 1)[0]] = from_bits(R(a[0])); return
        if mn == 'mfv':
            W(a[0], bits(v.r[_regs(a[1], 1)[0]])); return
        txt = mn + ' ' + ','.join(a)
        p = self.pfx; self.pfx = {}
        if mn.startswith('vtfm') or mn.startswith('vhtfm'):
            v.tfm(txt); return
        if mn.startswith('vmmul'):
            v.mmul(txt); return
        if mn.startswith('vmmov'):
            v.mmov(txt); return
        if mn.startswith('vmidt'):
            v.midt(int(a[0][1])); return
        if mn.startswith('v'):
            v(txt, s=p.get('s'), t=p.get('t'), d=p.get('d')); return
        raise NotImplementedError(f'{pc:08x} {mn} {a}')


def ops_raw(a):
    return ','.join(a)


# ---------------------------------------------------------------- check against the snapshots
SNAPS = Path(os.environ.get('DR_SNAPS', Path(__file__).resolve().parents[2] / 'workspace/dr-snaps'))
ISO = Path(__file__).resolve().parents[2] / 'workspace/dr-iso'
MOP_JIN = 0x09B46D90
MODEL_JIN = 0x09B46D2C
OBJ_GE = 0x09B7B6C0


class Ram:
    def __init__(self, path):
        self.b = bytearray(Path(path).read_bytes())

    def u32(self, a): return struct.unpack_from('<I', self.b, a - RAM0)[0]
    def raw(self, a, n): return bytes(self.b[a - RAM0:a - RAM0 + n])
    def f(self, a, n): return np.frombuffer(self.b, dtype=F32, count=n, offset=a - RAM0).copy()
    def mat(self, a): return self.f(a, 16).reshape(4, 4)


def _vfpu_json(path):
    import json
    j = json.loads(Path(path).read_text())['VFPU']
    v = np.zeros(128, dtype=np.uint32)
    for rname, x in j.items():
        m, c, r = int(rname[1]), int(rname[2]), int(rname[3])
        v[m * 4 + c + r * 32] = x
    return v.view(F32)


def state_since_ram(r, E):
    """Copies the RAM state into E (nodes, collision objects except the +0x110 pointer, flags)."""
    nodes = r.u32(MOP_JIN + 4)
    for i, nd in enumerate(E.nodes):
        nd.raw[0:0x40] = r.raw(nodes + 0x50 * i, 0x40)
    base = r.u32(MOP_JIN + 0x14)
    for co in E.colls:
        co.raw[0:0x110] = r.raw(base + 0x150 * co.num, 0x110)
        co.raw[0x114:0x150] = r.raw(base + 0x150 * co.num + 0x114, 0x3C)
    E.flags = r.u32(MOP_JIN + 0xC)


def worlds_since_ram(r, arts):
    jn = r.u32(MODEL_JIN + 0x34)
    return {a: r.mat(r.u32(jn + 0x20 * a + 0x10)) for a in arts}


CHARACTER = None                    # the character folder under workspace/dr-iso (--character)


def _jin():
    """State of the current character (CHARACTER) loaded from workspace/dr-iso/<character>/ as the game does."""
    d = ISO / CHARACTER
    return load((d / 'model_13_bin.bin').read_bytes(), (d / 'model_12_bin.bin').read_bytes(),
                joints_mesh=joints_mesh((d / 'model_02_NDPP.bin').read_bytes()),
                mif=(d / 'model_04_MIF.bin').read_bytes())


def _static(E, r):
    m = MODEL_JIN
    E.locales = {nd.art: r.mat(r.u32(m + 0x3C) + 0x40 * nd.art) for nd in E.nodes}
    E.link_inverse = {nd.art: r.f(r.u32(m + 0x44) + 0x30 * nd.art, 12).reshape(3, 4) for nd in E.nodes}


def _step_since_ram(E, r, vfpu):
    """Runs step() from a RAM image (snapshot C), as the game does at 0x089A8F34."""
    state_since_ram(r, E)
    E.vfpu = Vfpu(vfpu)
    _static(E, r)
    worlds = worlds_since_ram(r, range(E.n_art))
    dt = K_DT30 if (r.u32(0x08B7CBD8) & 1 and s8(r.b[0x08B60AE4 - RAM0]) == 0x1E) else K_DT
    _, outputs, ge = step(E, worlds, dt=dt, origin=r.f(0x08B64090, 4), scale_ge=r.f(OBJ_GE + 0x88, 1)[0],
                          physique=r.u32(0x08B75700) != 0)
    return outputs, ge


def _compare(rD, E, outputs, ge, vfpu=None):
    """Compares the transcribed state with a RAM after 0x089A9D28: (summary in numbers, details, number of differences)."""
    nodes = rD.u32(MOP_JIN + 4); jn = rD.u32(MODEL_JIN + 0x34)
    det = []
    nb = dn = 0; en = 0.0
    for i, nd in enumerate(E.nodes):
        ram = rD.raw(nodes + 0x50 * i, 0x40)
        for o in range(0, 0x40, 4):
            nb += 1
            if ram[o:o + 4] != bytes(nd.raw[o:o + 4]):
                dn += 1; det.append(f'node {i} +0x{o:02x}')
                if o < 0x20:
                    en = max(en, abs(struct.unpack_from('<f', ram, o)[0] - struct.unpack_from('<f', nd.raw, o)[0]))
    arts = [nd.art for nd in E.nodes]
    nm = dm = 0; em = 0.0
    for a in arts:
        M = outputs.get(a)
        if M is None:
            continue
        ram = rD.mat(rD.u32(jn + 0x20 * a + 0x10))
        nm += 16; d = int(np.sum(ram.view(np.uint32) != M.view(np.uint32))); dm += d
        if d:
            em = max(em, float(np.nanmax(np.abs(ram.astype(np.float64) - M)))); det.append(f'world {a}: {d} words')
    table = rD.u32(OBJ_GE + 0x80)
    ng = dg = 0
    for a in arts:
        if a not in ge:
            continue
        ram = struct.unpack_from('<13I', rD.b, table + 0x34 * a - RAM0)
        ng += 13; d = sum(x != y for x, y in zip(ram, ge[a])); dg += d
        if d:
            det.append(f'GE {a}: {d} words')
    cb = rD.u32(MOP_JIN + 0x14); nc = dc = 0
    for co in E.colls:
        ram = rD.raw(cb + 0x150 * co.num, 0x150)
        for o in range(0, 0x150, 4):
            if 0x110 <= o < 0x114:
                continue
            nc += 1
            if ram[o:o + 4] != bytes(co.raw[o:o + 4]):
                dc += 1; det.append(f'collision {co.num} +0x{o:03x}')
    txt = (f'nodes {nb - dn}/{nb} (max diff {en:.3g}), worlds {nm - dm}/{nm} (max diff {em:.3g}), '
           f'GE {ng - dg}/{ng}, collisions {nc - dc}/{nc}')
    dv = 0
    if vfpu is not None:
        diff = np.nonzero(vfpu.view(np.uint32) != E.vfpu.r.view(np.uint32))[0]
        dv = len(diff)
        txt += f', VFPU registers {128 - dv}/128'
        if dv:
            det.append('VFPU: ' + ' '.join('S%d%d%d' % ((i >> 2) & 7, i & 3, i >> 5) for i in diff))
    return txt, det, dn + dm + dg + dc + dv


def check(verbose=True):
    """Loader and step against snapshots f0, f1, f2 (RAM just before (C) and just after (D) 0x089A9D28)."""
    report = []
    E = _jin()
    r0 = Ram(SNAPS / 'f0_C.bin')
    nodes = r0.u32(MOP_JIN + 4); tab = r0.u32(MOP_JIN + 8); base = r0.u32(MOP_JIN + 0x14)
    gaps = 0
    for i, nd in enumerate(E.nodes):
        ram = r0.raw(nodes + 0x50 * i, 0x50)
        for o in range(0x20, 0x34):
            if ram[o] != nd.raw[o]:
                gaps += 1; report.append(f'  node {i} +0x{o:02x}: loaded {nd.raw[o]:#04x}, RAM {ram[o]:#04x}')
        e = struct.unpack_from('<ii', r0.raw(tab + 0x10 + 0x10 * i, 8))
        if e != E.table[i]:
            gaps += 1; report.append(f'  table {i}: {E.table[i]} != RAM {e}')
        lst = r0.u32(nodes + 0x50 * i + 0x44); ptrs = []
        if lst:
            p = r0.u32(lst)
            while r0.u32(p):
                ptrs.append((r0.u32(p) - base) // 0x150); p += 4
        if ptrs != [c.num for c in (nd.colls or [])]:
            gaps += 1; report.append(f'  node {i}: collisions differ from the RAM {ptrs}')
    for co in E.colls:
        ram = r0.raw(base + 0x150 * co.num, 0x150)
        for lo, hi in ((0x0, 0x10), (0xD0, 0x110), (0x114, 0x150)):
            if ram[lo:hi] != bytes(co.raw[lo:hi]):
                gaps += 1; report.append(f'  collision {co.num} +0x{lo:x}..0x{hi:x} differs')
    report.insert(0, f'loader ({CHARACTER}): {len(E.nodes)} nodes, {len(E.colls)} collision objects, {gaps} difference(s) '
                      'in the static fields (nodes +0x20..+0x33, id -> joint table, collision '
                      'lists; objects +0..+0xF, +0xD0..+0x10F, +0x114..+0x14F)')
    for k in range(3):
        rC = Ram(SNAPS / f'f{k}_C.bin'); rD = Ram(SNAPS / f'f{k}_D.bin')
        outputs, ge = _step_since_ram(E, rC, _vfpu_json(SNAPS / f'f{k}_C.json'))
        txt, det, _ = _compare(rD, E, outputs, ge, _vfpu_json(SNAPS / f'f{k}_D.json'))
        report.append(f'f{k} C -> D: {txt}')
        report += ['  ' + d for d in det[:30]]
        if k < 2:
            rN = Ram(SNAPS / f'f{k + 1}_C.bin')
            jn = rD.u32(MODEL_JIN + 0x34); n0 = rD.u32(MOP_JIN + 4)
            ch = [i for i in range(len(E.nodes)) if rN.raw(n0 + 0x50 * i, 0x50) != rD.raw(n0 + 0x50 * i, 0x50)]
            mo = [a for a in (nd.art for nd in E.nodes)
                  if rN.raw(rN.u32(jn + 0x20 * a + 0x10), 0x40) != rD.raw(rD.u32(jn + 0x20 * a + 0x10), 0x40)]
            co = [c.num for c in E.colls if rN.raw(rN.u32(MOP_JIN + 0x14) + 0x150 * c.num, 0x150)
                  != rD.raw(rD.u32(MOP_JIN + 0x14) + 0x150 * c.num, 0x150)]
            report.append(f'  between f{k}_D and f{k + 1}_C: nodes changed {ch or "none"}, MOP worlds '
                           f'changed {mo or "none"}, collision objects changed {co or "none"}')
    # cold start: VFPU registers at zero, frames chained on the transcribed state
    E = _jin(); prec = None; tot = 0
    for k in range(3):
        rC = Ram(SNAPS / f'f{k}_C.bin'); rD = Ram(SNAPS / f'f{k}_D.bin')
        if prec is None:
            state_since_ram(rC, E)
        _static(E, rC)
        worlds = worlds_since_ram(rC, range(E.n_art))
        if prec is not None:
            worlds.update({a: prec[a] for a in (nd.art for nd in E.nodes)})
        _, outputs, ge = step(E, worlds, origin=rC.f(0x08B64090, 4), scale_ge=rC.f(OBJ_GE + 0x88, 1)[0])
        prec = worlds
        txt, det, n = _compare(rD, E, outputs, ge); tot += n
    report.append(f"cold start (VFPU at zero, f0 -> f1 -> f2 on the transcribed state): {tot} word(s) differ")
    if verbose:
        print('\n'.join(report))
    return report


# ---------------------------------------------------------------- scenarios (oracle against transcription)
def _wf(b, a, x):
    struct.pack_into('<f', b, a - RAM0, x)


def _rf(b, a):
    return struct.unpack_from('<f', b, a - RAM0)[0]


def _node(b, i):
    return struct.unpack_from('<I', b, MOP_JIN + 4 - RAM0)[0] + 0x50 * i


def _coll(b, k):
    return struct.unpack_from('<I', b, MOP_JIN + 0x14 - RAM0)[0] + 0x150 * k


def _world(b, a):
    jn = struct.unpack_from('<I', b, MODEL_JIN + 0x34 - RAM0)[0]
    return struct.unpack_from('<I', b, jn + 0x20 * a + 0x10 - RAM0)[0]


def _cloth(b, i, set_bits=0, keep=0xFFFFFFFF):
    a = _node(b, i) + 0x2C - RAM0
    x = struct.unpack_from('<I', b, a)[0]
    struct.pack_into('<I', b, a, (x & keep & M32) | set_bits)


def _bytes(b, i, **kw):
    for k, x in kw.items():
        b[_node(b, i) + int(k[1:], 16) - RAM0] = x & 0xFF


def _descend(b, dy):
    for a in range(struct.unpack_from('<I', b, MODEL_JIN + 0x30 - RAM0)[0]):
        p = _world(b, a) + 0x34
        _wf(b, p, _rf(b, p) - dy)
    for i in range(13):
        p = _node(b, i) + 4
        _wf(b, p, _rf(b, p) - dy)


def _radii(b, k, f):
    for o in (0x140, 0x144, 0x148):
        _wf(b, _coll(b, k) + o, _rf(b, _coll(b, k) + o) * f)


def _shift(b, k, dx, dy, dz):
    for o, d in ((0x100, dx), (0x104, dy), (0x108, dz)):
        _wf(b, _coll(b, k) + o, _rf(b, _coll(b, k) + o) + d)


def _type(b, k, t, param=None):
    struct.pack_into('<i', b, _coll(b, k) + 0x118 - RAM0, t)
    if param is not None:
        struct.pack_into('<i', b, _coll(b, k) + 0x11C - RAM0, param)


SCENARIOS = {
    'base': lambda b: None,
    'sol (bit 3 erase, world descended de 900)': lambda b: ([_cloth(b, i, keep=~8) for i in range(6)], _descend(b, 900)),
    'sol (descended de 1000)': lambda b: ([_cloth(b, i, keep=~8) for i in range(6)], _descend(b, 1000)),
    'ellipse (bit 0, centre 0, inverse 100)': lambda b: [(_cloth(b, i, set_bits=1), _bytes(b, i, x20=100, x21=0, x22=100, x23=0))
                                                          for i in range(6)],
    'ellipse off_centre': lambda b: [(_cloth(b, i, set_bits=1), _bytes(b, i, x20=30, x21=-40, x22=60, x23=20)) for i in range(6)],
    'bounds tight': lambda b: [_bytes(b, i, x20=1, x21=-1, x22=1, x23=-1) for i in range(6)],
    'bounds x alone (0x20)': lambda b: [(_cloth(b, i, keep=~0x40), _bytes(b, i, x20=-20, x21=-30)) for i in range(6)],
    'bounds y alone (0x40)': lambda b: [(_cloth(b, i, keep=~0x20), _bytes(b, i, x22=-20, x23=-30)) for i in range(6)],
    'torsion (0x80, 60 / -60)': lambda b: [(_cloth(b, i, set_bits=0x80), _bytes(b, i, x2a=60, x2b=-60)) for i in range(6)],
    'teleportation (node 1 +1e5)': lambda b: _wf(b, _node(b, 1), _rf(b, _node(b, 1)) + 1e5),
    'speeds (clamp 500, transmission)': lambda b: [[_wf(b, _node(b, i) + 0x10 + 4 * c, x) for c, x in
                                                        enumerate((700.0, -200.0, 300.0, 0.0))] for i in (0, 1, 2, 4)],
    'reset in place (mop+0xC bit 0)': lambda b: struct.pack_into('<I', b, MOP_JIN + 0xC - RAM0, 1),
    'variant 0x089A99C4 (bit 7)': lambda b: struct.pack_into('<I', b, MOP_JIN + 0xC - RAM0, 0x80),
    'collisions (radii x1.6)': lambda b: [_radii(b, k, 1.6) for k in range(3)],
    'collisions (radii x2.5)': lambda b: [_radii(b, k, 2.5) for k in range(3)],
    'collisions (radii x4)': lambda b: [_radii(b, k, 4.0) for k in range(3)],
    'collisions (objects moved)': lambda b: [(_radii(b, k, 0.5), _shift(b, k, 900, 40, -60)) for k in range(3)],
    'collisions (objects moved 2)': lambda b: [(_radii(b, k, 0.7), _shift(b, k, 700, 200, 100)) for k in range(3)],
    'type 2 (radii x2)': lambda b: [(_type(b, k, 2), _radii(b, k, 2.0)) for k in range(3)],
    'type 2 (radii x4)': lambda b: [(_type(b, k, 2), _radii(b, k, 4.0)) for k in range(3)],
    'type 2 (moved)': lambda b: [(_type(b, k, 2), _radii(b, k, 0.7), _shift(b, k, 800, 100, 0)) for k in range(3)],
    'type 3 (ignore)': lambda b: [_type(b, k, 3) for k in range(3)],
    'type 4 (radii x2.5)': lambda b: [(_type(b, k, 4), _radii(b, k, 2.5)) for k in range(3)],
    'type 4 (moved)': lambda b: [(_type(b, k, 4), _radii(b, k, 0.7), _shift(b, k, 800, 100, 0)) for k in range(3)],
    'link type 5': lambda b: ([_cloth(b, i, keep=~4) for i in range(6)], _type(b, 0, 5, 2),
                              _wf(b, _coll(b, 0) + 0x140, 10.0), _wf(b, _coll(b, 0) + 0x144, 3000.0)),
    'without physics (0x08B75700 = 0)': lambda b: struct.pack_into('<I', b, 0x08B75700 - RAM0, 0),
    'pas 1.6 (0x08B60AE4 = 30)': lambda b: b.__setitem__(0x08B60AE4 - RAM0, 30),
    'node 2 inactive': lambda b: b.__setitem__(_node(b, 2) + 0x31 - RAM0, 0),
}


def check_branches(images=(0, 1, 2), verbose=True, coverage=True):
    """For each scenario: the RAM of a snapshot C is modified, 0x089A9D28 is run by the oracle
    (the game's code, interpreted) and by the transcription, and the results are compared word by word
    (nodes, worlds, GE, collision objects, 128 VFPU registers)."""
    import json, ast
    rows = set()
    me = __file__

    def trace(frame, event, arg):
        if frame.f_code.co_filename == me:
            rows.add(frame.f_lineno)
            return trace
        return None
    report = []
    tot = 0
    for rname, change in SCENARIOS.items():
        for k in images:
            b = bytearray((SNAPS / f'f{k}_C.bin').read_bytes())
            change(b)
            j = json.loads((SNAPS / f'f{k}_C.json').read_text())
            vf = _vfpu_json(SNAPS / f'f{k}_C.json')
            ro = bytearray(b)
            O = Oracle(ro, j, Vfpu(vf))
            try:
                O.call(0x089A9D28, a0=MOP_JIN); err_o = None
            except Exception as e:      # noqa
                err_o = f'{type(e).__name__}: {e}'
            E = _jin()
            r = Ram.__new__(Ram); r.b = bytearray(b)
            if coverage:
                sys.settrace(trace)
            try:
                outputs, ge = _step_since_ram(E, r, vf); err_t = None
            except Exception as e:      # noqa
                err_t = f'{type(e).__name__}: {e}'
            finally:
                sys.settrace(None)
            if err_o or err_t:
                report.append(f'{rname} f{k}: oracle {err_o or "ok"}, transcription {err_t or "ok"}')
                tot += bool(err_o) != bool(err_t)
                continue
            rD = Ram.__new__(Ram); rD.b = ro
            txt, det, n = _compare(rD, E, outputs, ge, O.v.r)
            tot += n
            report.append(f'{rname} f{k}: {txt}')
            report += ['  ' + d for d in det[:12]]
    report.append(f'total oracle / transcription differences: {tot}')
    if coverage:
        tree = ast.parse(Path(__file__).read_text(encoding='utf-8'))
        first = next(f.lineno for f in tree.body if isinstance(f, ast.FunctionDef) and f.name == 'step')
        last = next(f.lineno for f in tree.body if isinstance(f, ast.Assign)
                   and any(getattr(t, 'id', '') == 'CODE' for t in f.targets))
        step_seen = []
        for f in tree.body:
            if isinstance(f, ast.FunctionDef) and first <= f.lineno < last:
                body = {n.lineno for n in ast.walk(f) if isinstance(n, ast.stmt) and n is not f and not
                         (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))}
                missing = sorted(l for l in body if l not in rows)
                if missing:
                    step_seen.append(f'  {f.name}: lines {missing}')
        report.append('step lines never run in the scenarios:' if step_seen else
                       'coverage: every instruction of the step was run')
        report += step_seen
    if verbose:
        print('\n'.join(report))
    return report


def check_collisions(n=3000, seed=1, verbose=True):
    """0x089AAC08 / 0x089AAE3C / 0x089AB0D8 alone: random VFPU registers and points, oracle against
    transcription (written point, returned value, 128 registers). Covers the "segment" paths that the
    Jin scene does not reach."""
    import json
    rng = np.random.default_rng(seed)
    ram = bytearray((SNAPS / 'f0_C.bin').read_bytes())
    j = json.loads((SNAPS / 'f0_C.json').read_text())
    functions = {0x089AAC08: (_aac08, K_E60, K_E5C, K_E58), 0x089AAE3C: (_aae3c, K_E60, K_E5C, K_E58),
                 0x089AB0D8: (_ab0d8, K_E68, K_E5C, K_E64)}
    report = []
    for adr, (fn, f12, f13, f14) in functions.items():
        gaps = 0; issues = {}
        for trial in range(n):
            vf = rng.uniform(-2, 2, 128).astype(F32)
            ech = F32(rng.choice([0.3, 1.0, 3.0]))
            for base in (6, 3, 2):                     # M600, M300, M200: rotations x scales + translations
                q, _ = np.linalg.qr(rng.normal(size=(3, 3)))
                for c in range(3):
                    for r in range(4):
                        vf[base * 4 + c + r * 32] = F32(q[r, c] * ech) if r < 3 else F32(0)
                for r in range(3):
                    vf[base * 4 + 3 + r * 32] = F32(rng.uniform(-1, 1))
                vf[base * 4 + 3 + 96] = F32(1)
            a0 = rng.uniform(-2.5, 2.5, 4).astype(F32); a1 = rng.uniform(-2.5, 2.5, 4).astype(F32)
            if adr == 0x089AB0D8 and trial % 2:
                a0[1] = F32(rng.uniform(-0.6, 0.6)); a1[1] = F32(rng.uniform(-0.6, 0.6))
            if trial % 3 == 2:                         # distant old point: "segment" paths
                a1[:3] *= F32(4000.0 if adr == 0x089AB0D8 else 12.0)
                if adr == 0x089AB0D8:
                    a1[1] = F32(rng.uniform(-0.6, 0.6)); a1[3] = F32(1)
            O = Oracle(bytearray(ram), j, Vfpu(vf))
            O.pad[0:16] = a0.tobytes(); O.pad[16:32] = a1.tobytes()
            for k, x in ((12, f12), (13, f13), (14, f14)):
                O.f[k] = bits(x)
            try:
                r_o = O.call(adr, a0=0x00010000, a1=0x00010010); e_o = None
            except Exception as e:      # noqa
                r_o = None; e_o = type(e).__name__
            v = Vfpu(vf); m0 = a0.copy(); m1 = a1.copy()
            try:
                r_t = fn(v, m0, m1, f12, f13, f14); e_t = None
            except Exception as e:      # noqa
                r_t = None; e_t = type(e).__name__
            issues[(r_t, e_t)] = issues.get((r_t, e_t), 0) + 1
            if e_o or e_t:
                gaps += (e_o is None) != (e_t is None)
                continue
            p0 = np.frombuffer(bytes(O.pad[0:16]), dtype=F32)
            if r_o != r_t or p0.tobytes() != m0.tobytes() or O.v.r.tobytes() != v.r.tobytes():
                gaps += 1
        report.append(f'0x{adr:08X}: {n} draws, {gaps} difference(s); outcomes {issues}')
    if verbose:
        print('\n'.join(report))
    return report


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='check of the MOP transcription against snapshots')
    ap.add_argument('--snaps', help='folder of the f<k>_C/D snapshots (default: SNAPS)')
    ap.add_argument('--character', required=True, help='folder under workspace/dr-iso (jin, devil_jin, ...)')
    ap.add_argument('--branches', action='store_true', help='oracle / transcription scenarios (Jin only)')
    ap.add_argument('--fast', action='store_true')
    arg = ap.parse_args()
    CHARACTER = arg.character
    if arg.snaps:
        SNAPS = Path(arg.snaps)
    check()
    if '--branches' in sys.argv:
        print()
        check_branches(images=(0,) if '--fast' in sys.argv else (0, 1, 2))
        print()
        check_collisions()
