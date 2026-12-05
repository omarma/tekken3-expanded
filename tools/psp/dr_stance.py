#!/usr/bin/env python3
"""Guard stance of Tekken: Dark Resurrection PSP (ULUS10139): one complete frame, both players, without an emulator.

Measured on 2026-10-24.
Puts together the bit-exact transcriptions (dr_pose, dr_helpers, dr_mop) and adds:
- `walk` = 0x089A8D58 / 0x089A83C4: the model's world matrices, GE output (0x089F4F3C / 4F84 -> 0x089F52C0 /
  54A0), fingers by the model's hand type (0x089A8720), copies of the face (0x089A8CCC);
- `render` = 0x089A8E80: helper bones (0x089CA440), walk, soft MOP bones (0x089A9D28);
- the per-frame guard logic: animation time (0x08923F38), animation (0x089AF994:
  quaternions, root, looping transition 0x08928B1C / 0x08928FD0 / 0x0892954C, placement
  0x089AFCC8), rest of the pose (0x089AF40C: blend 0x089AF47C, gaze, world matrices, legs), final world
  matrices (0x089AE260); end of move (0x0880ADE4 -> 0x08921C28, rule measured, see `end_of_move`);
- the skeleton loader (the model's bindings: locals = the skeleton's Euler angles, helper bones with the
  default parameters, inverse binding = inverse of the chain of locals), bit-exact.

The functions work on the game's memory (dr_pose.Mem) like the existing transcriptions.
Paths the guard stance does not take: NotImplementedError with the address.

Usage: dr_stance.py [--snaps folder]   check (render A -> D bit-exact against the RAM snapshots)
"""
import argparse, math, os, struct, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dr_pose as P

ROOT = HERE.parents[1]
SNAPS = Path(os.environ.get('DR_SNAPS', ROOT / 'workspace/dr-snaps'))
RAM0 = 0x08800000

J1, J2 = 0x08B75930, 0x08B76200
OBJ_GE = 0x09B7B6C0            # GE object: +0x80 table of 0x34 bytes per joint, +0x88 scale (1/2718)
ORIGIN = 0x08B64090           # vec4 subtracted from the translations sent to the GE
PHYSIQUE = 0x08B75700          # != 0: soft bones simulated

f32, add, sub, mul, div = P.f32, P.add, P.sub, P.mul, P.div
bits, fbits, mmul, tfm = P.bits, P.fbits, P.mmul, P.tfm


# ---------------------------------------------------------------- GE output (0x089F52C0 / 0x089F54A0)
def words_ge(G, scale):
    """12 BONEMATRIXDATA words (0x2B << 24 | float >> 8), columns 0..3, rows 0..2, translation
    multiplied by the scale (vscl.t), then RET (0x0B000000)."""
    out = []
    for c in range(4):
        for r in range(3):
            x = mul(G[c][r], scale) if c == 3 else G[c][r]
            out.append(0x2B000000 | (bits(x) >> 8))
    out.append(0x0B000000)
    return out


def floats_ge(words):
    """GE words -> 12 floats (format of dr_model.bone_matrices: columns, truncated to 24 bits)."""
    return [fbits((w & 0xFFFFFF) << 8) for w in words[:12]]


class Model:
    """Model object (0x09B46D2C for P1): +0x30 n, +0x34 nodes (0x20 bytes: +0x8 flags, +0xC local,
    +0x10 world, +0x14 parent), +0x44 inverse binding (3 rows, 0x30 bytes), +0x48 root output,
    +0x50 root, +0x90 hand type, +0x91 animated face."""
    def __init__(s, m, a):
        s.m, s.a = m, a
        s.n = m.u32(a + 0x30); s.nodes = m.u32(a + 0x34); s.ib = m.u32(a + 0x44)

    def node(s, j): return s.nodes + 0x20 * j
    def locale(s, j): return s.m.u32(s.node(j) + 0xC)
    def world(s, j): return s.m.u32(s.node(j) + 0x10)
    def parent(s, j): return s.m.u32(s.node(j) + 0x14)
    def rows_ib(s, j): return [s.m.v4(s.ib + 0x30 * j + 0x10 * r) for r in range(3)]


class Render:
    """State of the walk: register M600 (rows 0..2 = inverse binding, row 3 = last local loaded
    by lv.q C600..C630; (0, 0, 0, 1) after vidt.q R603), origin C530, GE output."""
    def __init__(s, md, ge=True):
        s.md, s.m = md, md.m
        s.org = s.m.v4(ORIGIN)
        s.ge = ge
        s.table = s.m.u32(OBJ_GE + 0x80); s.ech = s.m.f(OBJ_GE + 0x88)
        s.r603 = [0.0, 0.0, 0.0, 1.0]
        s.words = {}

    def g(s, W, j):
        """M = W . M600 (rows of M600: IB[j], r603), translation - origin."""
        ib = s.md.rows_ib(j)
        B = [[ib[0][c], ib[1][c], ib[2][c], s.r603[c]] for c in range(4)]
        G = mmul(W, B)
        G[3] = [sub(G[3][0], s.org[0]), sub(G[3][1], s.org[1]), sub(G[3][2], s.org[2]), G[3][3]]
        return G

    def output(s, j, G):
        if not s.ge: return
        w = words_ge(G, s.ech)
        s.words[j] = w
        o = s.table + 0x34 * j - RAM0
        s.m.b[o:o + 0x34] = struct.pack('<13I', *w)

    def joint(s, j):
        """Body of the loops 0x089A8620 / 0x089A82B8: world = world(parent) . local, then GE."""
        md, m = s.md, s.m
        Wp = m.mat(m.u32(md.parent(j) + 0x10))
        L = m.mat(md.locale(j))
        s.r603 = [L[0][3], L[1][3], L[2][3], L[3][3]]
        W = mmul(Wp, L)
        m.setmat(md.world(j), W)
        s.output(j, s.g(W, j))
        return W


def walk(m, mod, ge=True):
    """0x089A8D58(m, player + 0x6F0): 0x089A83C4 then hands / face. Returns the GE words written."""
    md = Model(m, mod)
    R = Render(md, ge)
    n = md.n
    # joint 0 (world already computed by 0x089AE260)
    W = m.mat(md.world(0))
    R.output(0, R.g(W, 0))
    # 1..22 (bit 0 of +0x8: world already computed)
    j = 1
    while j < 23 and j < n:
        nd = md.node(j)
        if m.u32(nd + 8) & 1:
            W = m.mat(md.world(j))
        else:
            par = md.parent(j)
            if par == mod:
                W = m.mat(md.locale(j))
            else:
                L = m.mat(md.locale(j))
                R.r603 = [L[0][3], L[1][3], L[2][3], L[3][3]]
                W = mmul(m.mat(m.u32(par + 0x10)), L)
            m.setmat(md.world(j), W)
        R.output(j, R.g(W, j))
        j += 1
    # root (+0x50): world x IB - origin, stored at *(+0x48)
    r = m.u32(mod + 0x50)
    m.setmat(m.u32(mod + 0x48), R.g(m.mat(md.world(r)), r))
    # 27, 28: rotation of 8 (12) at the position of 9 (13)
    for j, a, b in ((27, 8, 9), (28, 12, 13)):
        Wa = m.mat(md.world(a))
        t = tfm(Wa, m.mat(md.locale(b))[3])
        W = [Wa[0], Wa[1], Wa[2], t]
        m.setmat(md.world(j), W)
        R.output(j, R.g(W, j))
    # 31..54
    j = 31
    while j < 55 and j < n:
        R.joint(j); j += 1
    # hands and face
    if m.u8(mod + 0x91):
        j = 55
        while j <= 110 and j < n:
            R.joint(j); j += 1
    else:
        for j in fingers_renders(m.u8(mod + 0x90)):
            if j < n: R.joint(j)
        if 85 < n:
            j = 85
            while j < 111 and j < n:                    # 0x089A8CCC: GE of 6 copied (frozen face)
                if ge and 6 in R.words:
                    R.words[j] = list(R.words[6])
                    o = R.table + 0x34 * j - RAM0
                    m.b[o:o + 0x34] = struct.pack('<13I', *R.words[6])
                j += 1
            W = mmul(m.mat(m.u32(md.parent(85) + 0x10)), m.mat(md.locale(85)))
            m.setmat(md.world(85), W)
    return R


def fingers_renders(t):
    """0x089A8720: finger joints walked according to the model's hand type (+0x90)."""
    def groups(gs):
        out = []
        for base in (55, 70):
            for g in gs: out += [base + 3 * g, base + 3 * g + 1, base + 3 * g + 2]
        return out
    if t == 0: return []
    if t == 1: return groups((0, 2))
    if t == 2: return groups((0, 1, 2))
    if t == 3: return groups((0, 1, 2, 4))
    if t == 5: return groups((0, 2, 4))
    return list(range(55, 85))


# ---------------------------------------------------------------- full render of a model
def render(m, mod, mop=None, ge=True, helpers_params=None, reset=False):
    """0x089A8E80(m, player): helper bones (0x089CA440), walk, then MOP (0x089A9D28) if `mop` (State of
    dr_mop) is given. Returns (Render, MOP outputs)."""
    import numpy as np, dr_helpers as AI
    md = Model(m, mod)
    if m.u8(mod + 0x90) == 0x14: raise NotImplementedError('render: path 0x089A8F6C (model 0x14)')
    # helper bones: locals of the limbs -> 27, 28, 31..54
    p5c = m.u32(mod + 0x5C)
    prm = helpers_params or (AI.Params(bytes(m.b[p5c - RAM0:p5c - RAM0 + 0x30])) if p5c else AI.Params())
    L = np.zeros((md.n, 4, 4), np.float32)
    for j in range(md.n):
        o = md.locale(j) - RAM0
        L[j] = np.frombuffer(bytes(m.b[o:o + 0x40]), '<f4').reshape(4, 4)
    L2 = AI.helpers(prm, L)
    for j in AI.HELPERS:
        o = md.locale(j) - RAM0
        m.b[o:o + 0x40] = L2[j].astype('<f4').tobytes()
    R = walk(m, mod, ge)
    outputs = None
    if mop is not None:
        import dr_mop as MOP
        mop.locales = {nd.art: np.array(m.mat(md.locale(nd.art)), np.float32) for nd in mop.nodes}
        mop.link_inverse = {nd.art: np.array(md.rows_ib(nd.art), np.float32) for nd in mop.nodes}
        worlds = {j: np.array(m.mat(md.world(j)), np.float32) for j in range(md.n)}
        _, outputs, words = MOP.step(mop, worlds, origin=np.array(m.v4(ORIGIN), np.float32),
                                    scale_ge=np.float32(m.f(OBJ_GE + 0x88)), physique=m.u32(PHYSIQUE) != 0,
                                    reset=reset)
        for a, W in outputs.items():
            m.setmat(md.world(a), [[float(x) for x in c] for c in W])
        for a, w in words.items():
            R.words[a] = list(w)
            o = R.table + 0x34 * a - RAM0
            m.b[o:o + 0x34] = struct.pack('<13I', *w)
    return R, outputs


# ---------------------------------------------------------------- guard logic (per frame)
K_TIME = 0x08AECB3C           # 1 / 4096: animation time = player + 0xB0 (fixed point) x K
K_ONE_ANIM = 0x08B3633C         # 1.0 taken off the time before reading the animation
K_ANGLE = 0x08B3635C           # pi / 32768: the player's s16 angles -> radians
K_ROOT_YAW = 0x08B36340           # pi / 32768 (yaw of +0x7A, 0x089AF994)
K_2PI = 0x08B36344             # 2 pi
K_PI = 0x08B36348              # pi
K_MPI = 0x08B3634C             # -pi
K_WEIGHTS_ONE = 0x08B36360        # 1.0: blend weight outside a transition
K_ECH_DIV = 0x08B36298         # divisor of +0x6E0 (0x089ADF60)
K_ECH_ONE = 0x08B3629C          # 1.0
QBUF = 0x09B78630              # quaternions of the frame (current player)
QTMP1, QTMP2 = 0x08C8CB30, 0x08C8C950    # quaternions of the transition (old move, new move)
OSTMP1, OSTMP2 = 0x08C8B090, 0x08C8BCF0  # work bones of the transition (0x90 bytes per bone)
CLOTH_BLEND = 0x08B782F0      # byte: transition state machine active (0x08928B1C)
CLOTH_8D04 = 0x08B782FC         # global counter (0x08928D2C)
MODE = 0x08B7519C


def s16(v): v &= 0xFFFF; return v - 0x10000 if v & 0x8000 else v
def s32(v): v &= 0xFFFFFFFF; return v - (1 << 32) if v & 0x80000000 else v
def asr12(v):
    """(v + ((v >> 31) >>> 20)) >> 12: division by 4096 truncated toward zero (the game's code)."""
    v = s32(v)
    return (v + (((v >> 31) & 0xFFFFFFFF) >> 20)) >> 12


def i2f(v): return f32(float(s32(v)))            # cvt.s.w


def move_by_id(m, p, ident):
    """0x08911934: move id (bit 15: alias, table +0xAC of the moveset header) -> move."""
    H = m.u32(p + 0x50)
    if ident & 0x8000:
        ident = m.u32(H + 0xAC + 4 * (ident & 0x7FFF))
    else:
        raise NotImplementedError('move_par_id: path 0x0891194C (direct id)')
    return (m.u32(H + 0x1E0) + 76 * ident) & 0xFFFFFFFF


def time(m, p):
    """0x08923F38 (usual path, player + 0x320 zero): advance of the animation time."""
    if m.u32(p + 0x48): raise NotImplementedError('time: path 0x08923F64 (player + 0x48)')
    if m.u32(p + 0x320): return new_move(m, p)
    t1 = m.s32(p + 0xD4)
    b4 = (m.u32(p + 0xB4) + t1) & 0xFFFFFFFF; b8 = (m.u32(p + 0xB8) + t1) & 0xFFFFFFFF
    m.b[m.o(p + 0xA0):m.o(p + 0xA0) + 2] = m.b[m.o(p + 0x9E):m.o(p + 0x9E) + 2]
    _sh(m, p + 0x9C, asr12(b4)); _sh(m, p + 0x9E, asr12(b8))
    _sh(m, p + 0xA4, m.u16(p + 0xA4) + 1)
    m.b[m.o(p + 0x1FF)] = 0; m.b[m.o(p + 0x200)] = 0
    m.set32(p + 0xB4, b4); m.set32(p + 0xB8, b8)
    if m.s16(p + 0x144) > 0: raise NotImplementedError('time: path 0x08925F30 (player + 0x144)')
    if m.s16(p + 0x146) <= 0: raise NotImplementedError('time: path 0x08926024 (player + 0x146)')
    if t1 <= 0: raise NotImplementedError('time: path 0x08926018 (zero speed)')
    b0 = (m.u32(p + 0xB0) + t1) & 0xFFFFFFFF
    m.set32(p + 0xB0, b0)
    m.setf(p + 0xA8, mul(i2f(b0), m.f(K_TIME)))
    v = asr12(b0)
    _sh(m, p + 0x96, v)
    if s16(v) <= 0: raise NotImplementedError('time: path 0x0892600C (time < 1)')
    mv = m.u32(p + 0xC4)
    a0 = m.u16(p + 0x96); duration = m.u16(mv + 0x24)
    if duration < s16(a0):
        _sh(m, p + 0x96, duration); a0 = duration
    f1 = m.f(p + 0xA8); f0 = f32(float(duration))
    if f0 < f1:
        m.setf(p + 0xA8, f0); f1 = f0
    m.setf(p + 0xAC, f1)
    m.b[m.o(p + 0x206)] = 1 if s16(m.u16(p + 0x9A)) != s16(a0) else 0
    _sh(m, p + 0xA2, a0)


def _sh(m, a, v): m.b[m.o(a):m.o(a) + 2] = struct.pack('<H', v & 0xFFFF)


def new_move(m, p):
    """0x08923F38, path with player + 0x320 non-zero (next move named by the end of move): only the
    fields the chain reads are reproduced (a guard that loops on itself: time reset to 1)."""
    nv = m.u32(p + 0x320); old = m.u32(p + 0xC4)
    if nv != old:
        raise NotImplementedError('new_move: chaining into a move other than the guard')
    if m.u32(p + 0x48) or m.u8(p + 0x31F): raise NotImplementedError('new_move: path 0x08922520 / 0x089226E4')
    # 0x08925894: the root's yaw (bone 2) goes from the old move (time + 0x304) to the new one (time 1);
    # the difference, in 1 / 65535 of a turn, is added to + 0x7A
    d = sub(root_yaw_move(m, p, old, i2f(m.u16(p + 0x304))), root_yaw_move(m, p, nv, sub(i2f(1), m.f(K_ONE_TIME))))
    if m.f(K_PI2) < d: d = sub(d, m.f(K_2PI2))
    elif d < m.f(K_MPI2): d = add(d, m.f(K_2PI2))
    _sh(m, p + 0x7A, m.u16(p + 0x7A) + s16(math.trunc(div(mul(d, m.f(K_65535)), m.f(K_2PI2)))))
    # 0x089224D8 (time 0): anchor point (+0x0, +0x8) reset onto the current root (+0x14, +0x1C)
    pos = quaternions(m, p, nv, 0.0, None)
    b0x, b0z = pos[0][0], pos[0][2]
    a = mul(i2f(s16(-m.u16(p + 0xE))), m.f(K_ANGLE2)); k = mul(a, P.TWO_PI_INV)
    sn, cs = P.vfpu_sin(k), P.vfpu_cos(k)
    f24 = add(mul(b0x, cs), mul(b0z, sn)); f26 = sub(mul(b0x, sn), mul(b0z, cs))
    p0, p8 = m.f(p + 0x0), m.f(p + 0x8)
    m.setf(p + 0x0, add(sub(p0, sub(add(p0, f24), m.f(p + 0x14))), sub(f24, 0.0)))
    m.setf(p + 0x8, add(sub(p8, sub(add(p8, f26), m.f(p + 0x1C))), sub(f26, 0.0)))
    m.set32(p + 0x320, 0); _sh(m, p + 0x314, 0); _sh(m, p + 0x310, 0)
    m.set32(p + 0xC0, nv); m.set32(p + 0xC4, nv)
    _sh(m, p + 0x98, m.u16(p + 0x96)); _sh(m, p + 0x96, 1); _sh(m, p + 0x9A, 1)
    _sh(m, p + 0x9C, 1); _sh(m, p + 0x9E, 1); _sh(m, p + 0xA0, 1); _sh(m, p + 0xA2, 1); _sh(m, p + 0xA4, 1)
    for o in (0xB0, 0xB4, 0xB8): m.set32(p + o, 0x1000)
    t = mul(i2f(0x1000), m.f(K_TIME))
    m.setf(p + 0xA8, t); m.setf(p + 0xAC, t)
    _sh(m, p + 0x30E, 0x100)


K_ONE_TIME = 0x08AECB50         # 1.0
K_PI2, K_MPI2, K_2PI2 = 0x08AECB40, 0x08AECB48, 0x08AECB44   # pi, -pi, 2 pi
K_65535 = 0x08AECB4C           # 65535.0
K_ANGLE2 = 0x08AECB10          # pi / 32768 (0x089224D8)
K_ONE_ROOT_YAW = 0x08AECB0C        # 1.0 (minimum time of 0x089223F4)


def root_yaw_move(m, p, mv, t):
    """0x089223F4: yaw of bone 2 of a move's animation at time t (t <= 0 -> 1), frame t - 1
    (0x0896C314, three bones); 0x0896AFF8: atan2f(-m02, m00)."""
    scale(m, p)
    if t <= 0.0: t = m.f(K_ONE_ROOT_YAW)
    q = quaternions(m, p, mv, sub(t, m.f(K_ONE_ROOT_YAW)), None)
    R = P.quat_matrix(q[2], None)
    return P.atan2f(P.neg(R[0][2]), R[0][0])


def end_of_move(m, p):
    """0x0880ADE4 -> 0x0880ABC0 -> 0x08923404 / 0x08921C28 (cancel engine, not transcribed):
    rule measured for the guard (checked against the game): when the integer time (player + 0x96)
    reaches the move's length (move + 0x24), the next move (move + 0x18) is named at + 0x320."""
    mv = m.u32(p + 0xC4)
    if m.u16(p + 0x96) >= m.u16(mv + 0x24):
        m.set32(p + 0x320, move_by_id(m, p, m.u16(mv + 0x18)))
        _sh(m, p + 0x30E, m.u16(p + 0x96))


def scale(m, p):
    """0x089ADF60: the character's scale (player + 0x6D4, + 0x6D8) from + 0x6D0, + 0x6DC, + 0x6E0."""
    v = P.stage_bit(m, 3) ^ 1
    a0 = 0
    if m.u8(p + 0x1B5): a0 = 1 if m.u8(p + 0x187) else 0
    if m.u16(p + 0x148) != 0 or a0 != 0: raise NotImplementedError('scale: path 0x089ADFB0')
    f3 = m.f(p + 0x6D0)
    f2 = div(i2f(m.u32(p + 0x6E0)), m.f(K_ECH_DIV))
    m.setf(p + 0x6D4, f3)
    m.setf(p + 0x6D8, add(mul(m.f(p + 0x6DC), f2), mul(f3, sub(m.f(K_ECH_ONE), f2))))


def anim_bytes(m, a):
    return bytes(m.b[m.o(a):m.o(a) + 0x40000])


def quaternions(m, p, mv, time_, dst):
    """0x0896C718(the move's animation, dst, player, flag +0x3C >> 31) then 0x089AE4DC (scale)."""
    t = time_
    if t != math.floor(t) or t < 0: raise NotImplementedError('quaternions: non-integer time')
    root_yaw = not (m.u32(mv + 0x3C) >> 31)
    ech = (m.f(p + 0x6D4), m.f(p + 0x6D8), m.f(p + 0x11C))
    q = P.anim_pose(anim_bytes(m, m.u32(mv + 8)), int(t), root_yaw, ech)
    if dst is not None:
        for k, v in enumerate(q):
            m.setv4(dst + 0x10 * k, v)
    return q


def animation(m, p):
    """0x089AF994: scale, quaternions of the frame, root (+0x24..+0x38, +0x68..+0x70), yaw (+0x20),
    transition state machine (0x08928B1C), placement (0x089AFCC8)."""
    scale(m, p)
    if not P.flag_da18(m):
        if m.s32(p + 0x6E0) > 0: m.set32(p + 0x6E0, m.u32(p + 0x6E0) - 1)
    mv = m.u32(p + 0xC0)
    quaternions(m, p, mv, sub(m.f(p + 0xA8), m.f(K_ONE_ANIM)), QBUF)
    f4 = m.f(QBUF); m.setf(p + 0x24, f4)
    f20 = mul(i2f(m.s16(p + 0x7A)), m.f(K_ROOT_YAW))
    f3 = m.f(QBUF + 4); m.setf(p + 0x28, f3)
    f2 = m.f(QBUF + 8); m.setf(p + 0x2C, f2)
    f0 = m.f(QBUF + 0x10); m.setf(p + 0x30, f0); f4 = add(f4, f0)
    f1 = m.f(QBUF + 0x14); m.setf(p + 0x34, f1); f3 = add(f3, f1)
    f0 = m.f(QBUF + 0x18)
    m.setf(p + 0x68, f4); f2 = add(f2, f0); m.setf(p + 0x6C, f3); m.setf(p + 0x70, f2)
    m.setf(p + 0x38, f0)
    # 0x0896AFF8: yaw of bone 2 of the buffer (atan2f(-m02, m00) of its matrix)
    R = P.quat_matrix(m.v4(QBUF + 0x20), None)
    y = P.atan2f(P.neg(R[0][2]), R[0][0])
    f12 = add(f20, y)
    f12 = f32(math.fmod(f12, m.f(K_2PI)))                       # 0x08A2F174 (fmodf, exact)
    if m.f(K_PI) < f12: f0 = sub(f12, m.f(K_2PI))
    elif f12 < m.f(K_MPI): f0 = add(f12, m.f(K_2PI))
    else: f0 = f12
    m.setf(p + 0x20, f0)
    if m.u8(p + 0x1BC): raise NotImplementedError('animation: path 0x089AFB80 (player + 0x1BC)')
    if m.u8(CLOTH_BLEND): machine(m, p)
    a0 = m.u32(p + 0x7D8)
    if a0 == 2:
        if m.u32(p + 0x7DC) == 3: m.set32(p + 0x7E0, 1)
    if m.u32(p + 0x7E0) != 0 and a0 != 2: m.set32(p + 0x7E0, 0)
    m.set32(p + 0x7DC, a0)
    placement(m, p)


def machine(m, p):
    """0x08928B1C: animation transitions (types 0 and 3 taken by the guard)."""
    if P.flag_da18(m): return
    if m.u32(CLOTH_8D04): raise NotImplementedError('machine: path 0x08928D2C')
    m.b[m.o(p + 0x20C)] = 0
    mv = m.u32(p + 0xC4)
    a2 = 0; s1 = 0
    if m.u32(mv + 0x3C) & 1: a2 = 1
    elif m.u8(p + 0x187) and m.s16(p + 0x148) == 0: a2 = 1
    w3c = m.u32(mv + 0x3C)
    if w3c & 2: s1 = 1
    else:
        if m.u8(p + 0x31C): s1 = 1
        else:
            if m.u16(mv + 0x44): raise NotImplementedError('machine: path 0x08928BA8 (move + 0x44)')
            if m.s16(p + 0x156): s1 = 1
            elif m.u8(p + 0x201) and m.u8(p + 0x187): s1 = 1
    if m.u8(p + 0x1F7): s1 = 1; a2 = 1
    v1 = m.u32(p + 0x7D8)
    if v1 == 1: raise NotImplementedError('machine: path 0x08928D20 (type 1)')
    if v1 >= 2:
        if v1 == 2: raise NotImplementedError('machine: path 0x08928D10 (type 2)')
        if v1 == 3:
            if not (m.s32(p + 0x814) < m.s32(p + 0x80C)): m.set32(p + 0x7D8, 0)
            elif (1 if m.u8(p + 0x1FF) else 0) | s1: m.set32(p + 0x7D8, 0)
    if a2 == 0:
        if f_8d44(m, p):
            return _end_machine(m, p, m.u8(p + 0x20C))
    v1 = m.u32(p + 0x7D8)
    if not (v1 == 1 or s1 or v1 == 2):
        if not f_8e30(m, p):
            if m.u32(p + 0x7D8) == 0: f_8f6c(m, p)
    _end_machine(m, p, m.u8(p + 0x20C))


def _end_machine(m, p, v0):
    if v0: transition(m, p)
    else: step_blend(m, p)
    m.set32(p + 0x7E4, m.u32(p + 0xC4))                         # 0x089289B0
    m.setf(p + 0x7C8, m.f(p + 0x38)); m.setf(p + 0x7C0, m.f(p + 0x30)); m.setf(p + 0x7C4, m.f(p + 0x34))


def f_8d44(m, p):
    """0x08928D44: change of move (not taken by the guard); returns + 0x20C."""
    if m.u32(p + 0x7E4) != m.u32(p + 0xC4) or m.u8(p + 0x191) == 3:
        raise NotImplementedError('f_8d44: path 0x08928D58 (move changed)')
    return 0


def f_8e30(m, p):
    """0x08928E30: type 2 transition (not taken); returns + 0x20C."""
    if m.u32(p + 0x320): raise NotImplementedError('f_8e30: path 0x08928E4C')
    if m.u32(p + 0xC8): raise NotImplementedError('f_8e30: path 0x08928E7C')
    return m.u8(p + 0x20C)


def f_8f6c(m, p):
    """0x08928F6C: end of animation near (less than 16 frames) -> type 3 transition."""
    mv = m.u32(p + 0xC4)
    if m.u32(p + 0x320): return
    a1 = m.s16(p + 0x96)
    v0 = m.u16(mv + 0x24) - a1
    a2 = v0 + 1
    if v0 < 0x10:
        v1 = a2 if 0 < m.s16(p + 0x146) else a1
        if v1 >= 2:
            m.set32(p + 0x7D8, 3); m.set32(p + 0x7D4, v1 << 12); m.set32(p + 0x7D0, v1)
            m.b[m.o(p + 0x20C)] = 1


def step_blend(m, p):
    """0x0892954C: advance of the transition weight."""
    v1 = m.u32(p + 0x7D8)
    if v1 == 1: raise NotImplementedError('pas_blend: path 0x089295E0 (type 1)')
    if v1 >= 2:
        if v1 >= 4: return
        a2 = m.s32(p + 0x814); w = m.s32(p + 0x80C)
        if a2 < w:
            d = m.s32(p + 0xD4)
            m.set32(p + 0x814, a2 + max(d, -d)); m.set32(p + 0x810, m.u32(p + 0x810) + 1)
        elif w < a2:
            m.set32(p + 0x814, w); m.set32(p + 0x810, m.u32(p + 0x808))
        return
    if v1 == 0:
        m.set32(p + 0x80C, 0); m.set32(p + 0x810, 0); m.set32(p + 0x814, 0); m.set32(p + 0x808, 0)


def transition(m, p):
    """0x08928FD0 (type 3): end pose of the old move and start pose of the new one; their difference
    (bones 0..21, *(*(player + 0x8A4) + 0x24)) is added during the blend (0x089AF47C)."""
    t2 = m.u32(p + 0x7D8)
    if t2 != 3: raise NotImplementedError('transition: type %d' % t2)
    a2 = m.u32(p + 0xC4)
    m.set32(p + 0x818, a2)
    m.set32(p + 0x820, m.u16(a2 + 0x24) if 0 < m.s16(p + 0x146) else 0)
    m.set32(p + 0x81C, move_by_id(m, p, m.u16(a2 + 0x18)))
    m.set32(p + 0x808, m.u32(p + 0x7D0)); m.set32(p + 0x80C, m.u32(p + 0x7D4))
    m.set32(p + 0x824, 0); m.set32(p + 0x810, 0); m.set32(p + 0x814, 0)
    quaternions(m, p, m.u32(p + 0x818), i2f(m.u32(p + 0x820)), QTMP1)
    quaternions(m, p, m.u32(p + 0x81C), i2f(m.u32(p + 0x824)), QTMP2)
    f20 = m.f(QTMP2 + 0x10); f21 = m.f(QTMP2 + 0x18)
    R = P.quat_matrix(m.v4(QTMP1 + 0x30), None)                 # 0x0896D0A0 (bone 3 of the old move)
    m.setf(QTMP2 + 0x10, add(mul(R[0][0], f20), mul(R[0][2], f21)))
    m.setf(QTMP2 + 0x18, add(mul(R[2][0], f20), mul(R[2][2], f21)))
    for i in range(3):
        m.setf(p + 0x7F0 + 4 * i, sub(m.f(QTMP2 + 0x10 + 4 * i), m.f(QTMP1 + 0x10 + 4 * i)))
    pose(m, p, QTMP1, OSTMP1)
    pose(m, p, QTMP2, OSTMP2)
    dst = m.u32(m.u32(p + 0x8A4) + 0x24)
    for j in range(22):
        for c in range(4):
            a = m.v4(OSTMP2 + 0x90 * j + 0x10 * c); b = m.v4(OSTMP1 + 0x90 * j + 0x10 * c)
            m.setv4(dst + 0x40 * j + 0x10 * c, [sub(a[i], b[i]) for i in range(4)])


def pose(m, p, qa, oa):
    """0x089AE50C(player, quaternions qa, bones oa) on the memory (dr_pose.pose_locales)."""
    quats = [m.v4(qa + 0x10 * k) for k in range(23)]
    os_ = [m.mat(oa + 0x90 * k) for k in range(23)]
    et = m.u32(m.u32(p + 0x8A4) + 0x18)
    eu = [[m.f(et + 12 * k + 4 * i) for i in range(3)] for k in range(23)]
    out = P.pose_locales(quats, os_, eu)
    for k in range(23): m.setmat(oa + 0x90 * k, out[k])


def rotation_xyz(a):
    """0x0896CA30: Rx(a0) . Ry(a1) . Rz(a2), columns 0..2 (vrot, sine / cosine of the VFPU)."""
    def sc(x):
        k = mul(x, P.TWO_PI_INV); return P.vfpu_sin(k), P.vfpu_cos(k)
    s, c = sc(a[2])
    Z = [[c, s, 0.0, 0.0], [P.neg(s), c, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]]
    s, c = sc(a[1])
    Y = [[c, 0.0, P.neg(s)], [0.0, 1.0, 0.0], [s, 0.0, c]]
    M = [tfm(Y, Z[j][:3], 3) + [Z[j][3]] for j in range(3)]
    s, c = sc(a[0])
    X = [[1.0, 0.0, 0.0], [0.0, c, s], [0.0, P.neg(s), c]]
    return [tfm(X, M[j][:3], 3) + [M[j][3]] for j in range(3)]


def placement(m, p):
    """0x089AFCC8: the player's matrix (+0x730), blend weight (+0x800), root (+0x7C0), position."""
    k = m.f(K_ANGLE)
    ang = [mul(i2f(m.s16(p + 0xC)), k), mul(i2f(m.s16(p + 0x7A)), k), mul(i2f(m.s16(p + 0x10)), k)]
    R = rotation_xyz(ang)
    for c in range(3): m.setv4(p + 0x730 + 0x10 * c, R[c])
    sp = [m.f(p + 0x30), m.f(p + 0x34), m.f(p + 0x38)]
    mv = m.u32(p + 0xC4)
    if m.u32(p + 0x7D8) != 0 and m.s32(p + 0x80C) > 0:
        if m.u32(p + 0x7E0) != 0:
            raise NotImplementedError('placement: path 0x089AFD6C (+0x7E0)')
        m.setf(p + 0x800, div(i2f(m.u32(p + 0x814)), i2f(m.u32(p + 0x80C))))
        if m.u32(mv + 0x3C) & 0x10000000:
            raise NotImplementedError('placement: path 0x089AFDB4')
        if m.u16(p + 0x306):
            for o in (0x7F0, 0x7F4, 0x7F8): m.set32(p + o, 0)
        w = m.f(p + 0x800)
        sp = [add(mul(m.f(p + 0x7F0), w), sp[0]), add(mul(m.f(p + 0x7F4), w), sp[1]), add(mul(m.f(p + 0x7F8), w), sp[2])]
        m.setf(p + 0x7C0, sp[0]); m.setf(p + 0x7C4, sp[1]); m.setf(p + 0x7C8, sp[2])
    else:
        m.setf(p + 0x7C0, sp[0]); m.setf(p + 0x800, m.f(K_WEIGHTS_ONE)); m.setf(p + 0x7C4, sp[1]); m.setf(p + 0x7C8, sp[2])
    if m.u32(mv + 0x3C) & 0x10000000:
        raise NotImplementedError('placement: path 0x089AFE18')
    m.setf(p + 0x760, m.f(p + 0x0)); m.setf(p + 0x764, m.f(p + 0x4)); m.setf(p + 0x768, m.f(p + 0x8))
    m.setf(p + 0x14, m.f(p + 0x0)); m.setf(p + 0x18, m.f(p + 0x4)); m.setf(p + 0x1C, m.f(p + 0x8))
    if m.u8(p + 0x19B): raise NotImplementedError('placement: path 0x089B0028 (player + 0x19B)')
    def sc(h):
        x = mul(i2f(s16(-h)), k); y = mul(x, P.TWO_PI_INV)
        return P.vfpu_cos(y), P.vfpu_sin(y)
    f11, f10 = sc(m.u16(p + 0x7A))                               # cos, sin of -(+0x7A)
    f8, f9 = sc(m.u16(p + 0xE))                                  # cos, sin of -(+0xE)
    f2, f7 = sp[0], sp[2]
    p24, p28, p2c = m.f(p + 0x24), m.f(p + 0x28), m.f(p + 0x2C)
    f0 = add(add(add(mul(f2, f11), mul(p24, f8)), mul(f7, f10)), mul(p2c, f9))
    m.setf(p + 0x760, add(m.f(p + 0x760), f0))
    m.setf(p + 0x764, add(m.f(p + 0x764), add(sp[1], p28)))
    f2b = sub(sub(add(mul(f2, f10), mul(p24, f9)), mul(f7, f11)), mul(p2c, f8))
    m.setf(p + 0x768, add(m.f(p + 0x768), f2b))
    f3 = sub(mul(p24, f9), mul(p2c, f8)); f2c = add(mul(p24, f8), mul(p2c, f9))
    m.setf(p + 0x1C, add(m.f(p + 0x1C), f3)); m.setf(p + 0x14, add(m.f(p + 0x14), f2c))
    m.setf(p + 0x18, add(m.f(p + 0x18), p28))


def hands(m, p, os_):
    """0x0896F24C: fingers (bones 51..80) from the hand pack (+0x83C), the table of default poses
    (*(+0x8A4) + 0x38, 48 poses of 15 quaternions) and the times + 0x844 / + 0x858."""
    pack_a = m.u32(p + 0x83C)
    pack = bytes(m.b[m.o(pack_a):m.o(pack_a) + 0x10000])
    ta = m.u32(m.u32(p + 0x8A4) + 0x38)
    n = min(struct.unpack_from('<H', pack, struct.unpack_from('<I', pack, 8)[0] & ~1)[0], P.HAND_TABLE)
    table = [[m.v4(ta + 0xF0 * k + 0x10 * j) for j in range(15)] for k in range(n)]
    hands = []
    for h in range(2):
        b = p + 0x83C + 20 * h
        t = m.f(b + 8); ident = m.u16(b + 0xC)
        an = m.u32(b + 4)
        anims = bytes(m.b[m.o(an):m.o(an) + 0x10000]) if an else None
        hands.append(P.hand_select(table, pack, anims, t, ident))
    return P.fingers(os_, hands[0], hands[1])


def after(m, p):
    """0x089AF40C: +0x770 <- +0x730, pose (0x089AE50C), fingers, transition blend (0x089AF47C),
    copy of the locals (*(+0x8A4) + 0x20), gaze (0x08926EF0), world matrices / floor / legs (0x089B10B4)."""
    m.setmat(p + 0x770, m.mat(p + 0x730))
    oa = m.u32(m.u32(p + 0x8A4) + 0x10)
    pose(m, p, QBUF, oa)
    if P.face_active(m, p): raise NotImplementedError('after: face (0x0896E898)')
    os_ = hands(m, p, [m.mat(oa + 0x90 * j) for j in range(81)])
    for j in range(51, 81): m.setmat(oa + 0x90 * j, os_[j])
    if m.u32(p + 0x7D8):
        w = m.f(p + 0x800)
        dif = m.u32(m.u32(p + 0x8A4) + 0x24)
        for j in range(1, 22):
            a = oa + 0x90 * j
            D = [m.v4(dif + 0x40 * j + 0x10 * c) for c in range(3)]
            C = [m.v4(a + 0x10 * c) for c in range(3)]
            c0, c1, c2 = [[add(mul(D[c][i], w), C[c][i]) for i in range(3)] + [C[c][3]] for c in range(3)]
            s101 = P.rsq(P.dot3(c0, c0))
            s102 = P.dot3(c1, c0)
            c3 = P.scl(c0, s102, 3)
            c0 = P.scl(c0, s101, 3)
            c3 = P.scl(c3, s101, 3)
            c1 = P.vsub(c1, c3, 3)
            s103 = P.rsq(P.dot3(c1, c1))
            c1 = P.scl(c1, s103, 3)
            c2 = P.cross(c0, c1, c2[3])
            for c, v in enumerate((c0, c1, c2)): m.setv4(a + 0x10 * c, v)
    if not P.flag_da18(m):
        dst = m.u32(m.u32(p + 0x8A4) + 0x20)
        for j in range(22): m.setmat(dst + 0x40 * j, m.mat(oa + 0x90 * j))
    if m.u32(p + 0x7D8) == 3: m.setf(p + 0x804, m.f(p + 0x800))
    if m.u32(MODE) not in (9, 0x28): P.gaze(m, p)
    if m.u32(0x08B7CBD4) & 1: raise NotImplementedError('after : 0x089BAEE4')
    P.world_ik(m, p, 0, oa)


def maj(m, p):
    """0x089AF660(player): animation then rest of the pose (0x089AF40C) outside pause."""
    if m.u32(MODE) == 0x28: raise NotImplementedError('maj: mode 0x28 (0x088EDBE0)')
    animation(m, p)
    if P.flag_da18(m): raise NotImplementedError('maj: pause (0x0880DA18)')
    after(m, p)


def image(m, mop=None, models=(None, None), reset=False, origin=None):
    """One frame of the guard (both players), in the game's order: time (0x0880B0A0 -> 0x08923F38),
    pose (0x08805EF4: 0x089AF660 P1, P2, then 0x089AE260 P1, P2), end of move (0x0880ADE4), render
    (0x089ACE34: P1 with GE and MOP, P2: helper bones and walk, whose world matrices P1 reads on the next
    frame). Returns P1's Render (GE words)."""
    for p in (J1, J2): time(m, p)
    for p in (J1, J2): maj(m, p)
    for p in (J1, J2): P.world_ik_final(m, p)
    for p in (J1, J2): end_of_move(m, p)
    if origin is not None: m.setv4(ORIGIN, origin)
    R, _ = render(m, models[0] or MODEL_J1, mop=mop, reset=reset)
    if models[1] is not False: render(m, models[1] or MODEL_J2, ge=False)
    return R


MODEL_J1, MODEL_J2 = 0x09B46D2C, 0x09B4A62C     # model objects (0x089ACE34: object + 0x5C) of both players


def model_of(m, p):
    """A player's model object in a game memory: the one whose joint 0 has the player's bone 0 as its local
    (searched; the game passes the object to 0x089ACE34)."""
    os0 = m.u32(m.u32(p + 0x8A4) + 0x10)
    b = bytes(m.b); target = struct.pack('<I', os0)
    i = b.find(target)
    while i >= 0:
        if i % 4 == 0:
            nodes = RAM0 + i - 0xC
            j = b.find(struct.pack('<I', nodes))
            while j >= 0:
                a = RAM0 + j - 0x34
                n = m.u32(a + 0x30) if j >= 0x34 else 0
                if j % 4 == 0 and 55 < n < 400 and all(m.u32(nodes + 0x20 * k + 4) == k for k in range(n)):
                    return a
                j = b.find(struct.pack('<I', nodes), j + 1)
        i = b.find(target, i + 1)
    raise ValueError('model not found')


# ---------------------------------------------------------------- the Practice scene from the ISO
# Constants of the executable (encrypted EBOOT) read by the chain: bytes identical in the 27 snapshots
# (three matches, three frames, three steps). Address -> bytes (hexadecimal).
EXE = {
    0x08AD8820: '2488ad0831304b49',
    0x08AECB0C: '0000803fdb0fc938',
    0x08AECB3C: '00008039db0f4940db0fc940db0f49c000ff7f470000803f',
    0x08AEE150: 'abaa2a3edb0fc93f',
    0x08AEE15C: 'abaa2a3e',
    0x08AEE180: 'db0fc940db0f4940db0f49c0f304353f',
    0x08AEE198: '0000803f000080bfdb0fc940db0f4940db0f49c0db0fc93f0000803d',
    0x08AEE1B8: 'c2b832c0c2b832400000003e0000803fc2b832c0c2b83240',
    0x08AEE1E0: 'c2b8323fc2b832bfc2b8b23d1e3611bf920a863e0000003e0000803fc2b832c0c2b83240c2b8323fc2b832bfc2b8b23d1e3611bf920a863e0000803f',
    0x08AEE230: '00010203040d0e0f10121314ff000000',
    0x08AEE250: '00000000000000000000fa440000803f',
    0x08B36298: '000020410000803f',
    0x08B3633C: '0000803fdb0fc938db0fc940db0f4940db0f49c0',
    0x08B3635C: 'db0fc9380000803f',
    0x08B365E8: '9a9999be0000c842000020410000e041cdcccc3e0000803f0000c842000048426666663f',
    0x08B36620: '83f92246acc52737000080bf0000803f',
    0x08B36634: 'cdcc4c3ecdcc4c3fffff7fff00000c43f304353f',
}
HANDS_DEFAULT = (0x08AC7ECC, 0x08AC7EC8)   # 2.0, 1.0: hand times of property 0x814D (0x0882B018)
K_HANDS = {0x08AC7EC8: 1.0, 0x08AC7ECC: 2.0}

# The game's bones: parent of each bone (*(bone + 0x80)); bone 0: the player's matrix (+0x730, world read at +0x770).
# Measured in RAM, identical for Jin, Devil Jin, Paul and one more fighter.
OS_PARENT = [-1, 0, 1, 2, 3, 2, 5, 6, 7, 2, 9, 10, 11, 0, 13, 14, 15, 16, 13, 18, 19, 20, 4, 16, 17, 20, 21, 2, 2,
             2, 2, 2, 5, 5, 6, 6, 7, 2, 9, 9, 10, 10, 11, 13, 13, 13, 15, 13, 13, 13, 19, 8, 51, 52, 8, 54, 55, 8,
             57, 58, 8, 60, 61, 8, 63, 64, 12, 66, 67, 12, 69, 70, 12, 72, 73, 12, 75, 76, 12, 78, 79, 4, 81, 81,
             81, 81, 81, 86, 4] + [4] * 18
# Nodes 0..110 of the model: local (o k: bone k; L j: binding local j), world (o k: bone k + 0x40; W j),
# parent (-1: the model object), flags. Measured in RAM, identical for the four models. Nodes >= 111:
# L j / W j, the skeleton's parent, flag 1 if the joint is a MOP node (OPTINFO table of the MIF).
NODES = ('o0/o0/-1/0 L1/W1/0/0 o1/o1/1/0 o2/o2/2/0 o13/o13/1/0 o3/o3/3/0 o4/o4/5/0 o5/o5/3/0 o6/o6/7/0 o7/o7/8/0 '
          'o8/o8/9/0 o9/o9/3/0 o10/o10/11/0 o11/o11/12/0 o12/o12/13/0 o14/o14/4/0 o15/o15/15/0 o16/o16/16/0 '
          'o18/o18/4/0 o19/o19/18/0 o20/o20/19/0 o17/o17/17/0 o21/o21/20/0 L23/o3/3/0 L24/o4/5/0 L25/o4/5/0 '
          'L26/o4/5/0 L27/W27/7/0 L28/W28/11/0 L29/o15/15/0 L30/o19/18/0 L31/W31/3/0 L32/W32/3/0 L33/W33/3/0 '
          'L34/W34/3/0 L35/W35/3/0 L36/W36/7/0 L37/W37/7/0 L38/W38/8/0 L39/W39/8/0 L40/W40/9/0 L41/W41/3/0 '
          'L42/W42/11/0 L43/W43/11/0 L44/W44/12/0 L45/W45/12/0 L46/W46/13/0 L47/W47/4/0 L48/W48/4/0 '
          'L49/W49/16/0 L50/W50/4/0 L51/W51/4/0 L52/W52/4/0 L53/W53/19/0 L54/W54/4/0 ' +
          ' '.join(f'o{j - 4}/W{j}/{p}/0' for j, p in zip(range(55, 111), [10, 55, 56, 10, 58, 59, 10, 61, 62, 10, 64, 65,
                   10, 67, 68, 14, 70, 71, 14, 73, 74, 14, 76, 77, 14, 79, 80, 14, 82, 83, 6, 85, 85, 85, 85, 85, 90]
                   + [6] * 19)))
LENGTHS = (29, 17, 9, 10, 5)    # block + 0x444: x of the translations (thigh, leg, arm, forearm, collarbone)
# Placement at the start of Practice (stage 0x11): anchor point (+0x0, +0x8) and facing (+0xE, +0x7A).
# Measured: Paul (P2) keeps these values in all three matches; Jin (P1) too (his anchor does not drift).
DEPART = {0: (0xC42A7FE5, 0xC436D6A3, 0x1E92), 1: (0x442A7FE5, 0x4436D6A5, 0x9E93)}
DEPART_F = (fbits(0xC42A7FE5), fbits(0xC436D6A3))
# Load addresses of Practice (the same for every character): moveset, animation container
H_J = {0: 0x09571B80, 1: 0x095ED480}
ANIMS_J = {0: 0x09657000, 1: 0x09961440}
COMMON = 0x08CC1700
CONTAINER_J = {0: 0x0924AE10, 1: 0x093A5290}
HEAP = 0x09C00000                  # free area for the tables (bones, model, GE...)


class Heap:
    def __init__(s, a): s.a = a
    def __call__(s, n, align=0x40):
        s.a = (s.a + align - 1) & ~(align - 1); a = s.a; s.a += n; return a


def files_character(disc, name, costume=0):
    """A character's files in the ISO: moveset (decompressed), animations, subfiles of the model."""
    import dr_iso as DI, dr_model as DM
    g = DI.group_of(name, costume)
    mot = disc.lz(g + DI.GROUP['moveset'])
    sub = DM.subfiles(disc.raw(g + DI.GROUP['model']))
    nd = next(x for x in sub if x[:4] == b'NDPP')
    prm = next(x for x in sub if x[:10] == b'TK5 SPLJNT')
    return dict(name=name, mot=mot, anims=disc.raw(g + DI.GROUP['anims']), sk=DM.skeleton_file(sub), mop=sub[13], mif=sub[4],
                nd=nd, params=prm)


def type_hands(nd):
    """Hand type of the model (+0x90, 0x089A8720) from the fingers the mesh uses (groups of
    3 joints from 55 and 70): {0, 2} -> 1, {0, 1, 2} -> 2, {0, 1, 2, 4} -> 3, {0, 2, 4} -> 5.
    Inferred: mapping checked on the models of Jin, Devil Jin (5), Paul (1) and one more fighter."""
    import dr_mop as MOP
    g = tuple(sorted({(a - 55) % 15 // 3 for a in MOP.joints_mesh(nd) if 55 <= a < 85}))
    return {(): 0, (0, 2): 1, (0, 1, 2): 2, (0, 1, 2, 4): 3, (0, 2, 4): 5}.get(g, 4)


class Scene:
    """The game's memory at the start of Practice, built from the ISO: P1 = the character, P2 = the opponent.

    Sources: ISO (moveset relocated by dr_iso.Relocator, animations, skeleton, helper bones, MOP, mesh);
    constants of the executable (EXE, measured); structure of the bones and the model (OS_PARENT, NODES, measured,
    identical for every character); starting state inferred: placement DEPART, guard
    at time 1 for both players, transition and gaze zero, bones at rest, MOP at rest."""

    def __init__(s, disc, character, opponent='Paul', costumes=(0, 0), advance=(0, 0)):
        import numpy as np, dr_iso as DI, dr_mop as MOP, dr_helpers as AI
        s.m = m = P.Mem(bytes(24 << 20))
        for a, h in EXE.items():
            b = bytes.fromhex(h); m.b[m.o(a):m.o(a) + len(b)] = b
        s.heap = Heap(HEAP)
        m.set32(MODE, 0x0D); m.set32(0x08B786D4, 0x11)                 # Practice, stage 0x11
        m.set32(PHYSIQUE, 1); m.b[m.o(CLOTH_BLEND)] = 1
        m.set32(0x08B75730, J1); m.set32(0x08B75734, J2)
        m.set32(0x09BA5484, 0x09B294B0); m.set32(0x09BA548C, 0x3F)     # matrix stack (counters only)
        com = disc.raw(DI.COMMON_ANIM)
        m.b[m.o(COMMON):m.o(COMMON) + len(com)] = com
        s.character = [files_character(disc, character, costumes[0]), files_character(disc, opponent, costumes[1])]
        ge = s.heap(0x34 * 200)
        m.set32(OBJ_GE + 0x80, ge); m.setf(OBJ_GE + 0x88, fbits(0x39C0E510))
        s.mop = None
        for pid, (p, mod) in enumerate(((J1, MODEL_J1), (J2, MODEL_J2))):
            E = s._player(pid, p, mod, s.character[pid], com)
            if pid == 0: s.mop = E
            # guard advance (frames): the animation time is 1 + advance on the first frame
            for o in (0xB0, 0xB4, 0xB8): m.set32(p + o, 0x1000 * advance[pid])
        # work bones of the transition: copy of P2's bones (0x089289D4, reset of both players,
        # P2 last); the second buffer stays zero (BSS)
        o2 = m.u32(m.u32(J2 + 0x8A4) + 0x10)
        for k in range(22):                                              # 0x0882E67C: matrix only
            m.setmat(OSTMP1 + 0x90 * k, m.mat(o2 + 0x90 * k))

    def _player(s, pid, p, mod, F, com):
        import numpy as np, dr_iso as DI, dr_mop as MOP, dr_helpers as AI
        m, heap = s.m, s.heap
        H, an = H_J[pid], ANIMS_J[pid]
        mot = DI.Relocator(F['mot'], H, F['anims'], an, com, COMMON, DI.PRACTICE).run()
        m.b[m.o(H):m.o(H) + len(mot)] = mot
        m.b[m.o(an):m.o(an) + len(F['anims'])] = F['anims']
        mv = (m.u32(H + 0x1E0) + 76 * m.u32(H + 0xAC + 4)) & 0xFFFFFFFF      # guard: alias 1 (0x08911934)
        # the game's bones (rest), tables of Euler angles and translations
        rep, eu = P.os_repos(F['sk'])
        T, Eul = P.skeleton_rest(F['sk'])
        ct = CONTAINER_J[pid]
        oa = heap(107 * 0x90); et = heap(107 * 12); tt = heap(107 * 12)
        cp = heap(22 * 0x40); df = heap(22 * 0x40)
        ech = f32(struct.unpack_from('<f', F['sk'], 4)[0])                # scale of the skeleton (+4)
        o_q = struct.unpack_from('<I', F['sk'], 0x18)[0]                  # tail: bones 22..26
        queue = struct.unpack_from('<5f', F['sk'], o_q)
        for k, (i, v) in zip(range(22, 27), ((2, queue[0]), (0, queue[1]), (1, queue[3]), (0, queue[2]), (1, queue[4]))):
            t = [0.0, 0.0, 0.0, 1.0]; t[i] = mul(f32(v), ech)
            rep[k] = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], t]
        for k in range(107):
            m.setmat(oa + 0x90 * k, rep[k])
            m.set32(oa + 0x90 * k + 0x80, (p + 0x730) if k == 0 else oa + 0x90 * OS_PARENT[k])
            for i in range(3):
                m.setf(et + 12 * k + 4 * i, eu[k][i]); m.setf(tt + 12 * k + 4 * i, rep[k][3][i])
        hands = F['mot'][DI.HDR + DI.u32(F['mot'], 0x248):]
        table = P.hand_table(hands)
        ht = heap(48 * 0xF0)
        for k, pose_ in enumerate(table):
            for j, q in enumerate(pose_): m.setv4(ht + 0xF0 * k + 0x10 * j, q)
        for o, v in ((0x10, oa), (0x18, et), (0x1C, tt), (0x20, cp), (0x24, df), (0x38, ht)): m.set32(ct + o, v)
        # player
        bx, bz, ang = DEPART[pid]
        m.set32(p + 0x0, bx); m.set32(p + 0x8, bz)
        _sh(m, p + 0xE, ang); _sh(m, p + 0x7A, ang); _sh(m, p + 0x78, ang); _sh(m, p + 0x12, pid)
        _sh(m, p + 0x3C, pid)
        m.set32(p + 0x50, H)
        # time 0: the first frame (advance of 0x1000) puts the guard at time 1, like the start of a move
        m.set32(p + 0xC0, mv); m.set32(p + 0xC4, mv); m.set32(p + 0xD4, 0x1000)
        # start of move (0x089241D4): + 0xCC = move + 0xC, bits 3..4 cleared if bit 8 is set and the
        # player is not controlled (+ 0x1C5: 1 for P1, 0 for the P2 dummy, measured)
        m.b[m.o(p + 0x1C5)] = 1 if pid == 0 else 0
        c = m.u32(mv + 0xC)
        if c & 0x100 and not m.u8(p + 0x1C5): c &= ~0x18
        m.set32(p + 0xCC, c); _sh(m, p + 0x152, c & 0x18); m.b[m.o(p + 0x184)] = (m.u16(mv + 0x10) >> 8) & 0xFF
        _sh(m, p + 0x144, 0xFFFF); _sh(m, p + 0x146, 1)
        m.b[m.o(p + 0x185)] = (m.u32(mv + 0xC) >> 11) & 0x1F; m.b[m.o(p + 0x191)] = 4; m.b[m.o(p + 0x1BF)] = 1
        _sh(m, p + 0x6AE, 0x91)
        m.setf(p + 0x6D0, ech); m.setf(p + 0x6DC, ech)
        m.setf(p + 0x76C, 1.0)
        m.set32(p + 0x7E4, mv)
        m.set32(p + 0x83C, H + DI.HDR + DI.u32(F['mot'], 0x248))
        m.set32(p + 0x840, m.u32(H + 0x24C)); m.set32(p + 0x854, m.u32(H + 0x24C))
        _properties_hands(m, p, mv)
        m.set32(p + 0x8A4, ct)
        # gaze state (0x08C8AFE4 + 0x54 x player): parameters constant in every snapshot (limits
        # 10, 30, -30, 40 degrees, counter saturated at 6...); the rest (smoothing) starts at zero and converges
        st = P.ST + 0x54 * pid
        for o, v in ((0x0C, 6), (0x18, 1), (0x1C, 0x3F32B8C2), (0x24, 1), (0x28, 0x3E32B8C2), (0x2C, 2 * pid),
                     (0x38, 1), (0x3C, 0x3F060A92), (0x40, 0xBF060A92)):
            m.set32(st + o, v)
        # block 0x09B78850: limb lengths (+0x444)
        sc = scr(m, 0, pid)
        for i, j in enumerate(LENGTHS): m.setf(sc + 0x444 + 4 * i, T[j][0])
        # model: bindings (loader), nodes, helper bones, GE
        n = struct.unpack_from('<H', F['sk'], 2)[0]
        par = list(struct.unpack_from(f'<{n}i', F['sk'], struct.unpack_from('<I', F['sk'], 8)[0]))
        L = [P.euler_matrix(Eul[j], [None, None, None, list(T[j]) + [1.0]]) for j in range(n)]
        La = AI.helpers(AI.Params(), np.array(L, np.float32))
        Lb = [[[float(x) for x in c] for c in La[j]] for j in range(n)]
        W, Wa = [None] * n, [None] * n
        for j in range(n):
            W[j] = L[j] if par[j] < 0 else mmul(W[par[j]], L[j])
            Wa[j] = Lb[j] if par[j] < 0 else mmul(Wa[par[j]], Lb[j])
        nn = heap(0x20 * n); l3 = heap(0x40 * n); w4 = heap(0x40 * n); ib = heap(0x30 * n); rac = heap(0x40)
        prm = heap(0x30); m.b[m.o(prm):m.o(prm) + 0x30] = F['params'][:0x30]
        E = MOP.load(F['mop'], F['sk'], joints_mesh=MOP.joints_mesh(F['nd']), mif=F['mif'])
        arts_mop = {nd_.art for nd_ in E.nodes}
        for j in range(n):
            m.setmat(l3 + 0x40 * j, L[j]); m.setmat(w4 + 0x40 * j, W[j])
            I = P.inverse(Wa[j])
            for r in range(3): m.setv4(ib + 0x30 * j + 0x10 * r, [I[c][r] for c in range(4)])
        rules = NODES.split()
        for j in range(n):
            b = nn + 0x20 * j
            if j < len(rules):
                lo, wo, pa, fl = rules[j].split('/')
                lo = oa + 0x90 * int(lo[1:]) if lo[0] == 'o' else l3 + 0x40 * int(lo[1:])
                wo = oa + 0x90 * int(wo[1:]) + 0x40 if wo[0] == 'o' else w4 + 0x40 * int(wo[1:])
                pa, fl = int(pa), int(fl)
            else:
                lo, wo, pa, fl = l3 + 0x40 * j, w4 + 0x40 * j, par[j], 1 if j in arts_mop else 0
            m.set32(b + 4, j); m.set32(b + 8, fl); m.set32(b + 0xC, lo); m.set32(b + 0x10, wo)
            m.set32(b + 0x14, mod if pa < 0 else nn + 0x20 * pa)
        m.set32(mod + 0x30, n); m.set32(mod + 0x34, nn); m.set32(mod + 0x3C, l3); m.set32(mod + 0x40, w4)
        m.set32(mod + 0x44, ib); m.set32(mod + 0x48, rac); m.set32(mod + 0x50, 2); m.set32(mod + 0x5C, prm)
        m.b[m.o(mod + 0x90)] = type_hands(F['nd']); m.b[m.o(mod + 0x91)] = 0
        return E


def _properties_hands(m, p, mv):
    """Properties 0x814A..0x814D of the move's list (move + 0x30, 0x0882AF9C...): hand times."""
    a = m.u32(mv + 0x30)
    while a:
        ident, v = m.u32(a), m.u32(a + 4)
        if ident == 0 and v == 0: break
        k = ident >> 16
        t = f32(float(v >> 8))
        if k == 0x814A: m.setf(p + 0x844, t); m.setf(p + 0x858, t)
        elif k == 0x814B: m.setf(p + 0x858, t)
        elif k == 0x814C: m.setf(p + 0x844, t)
        elif k == 0x814D: m.setf(p + 0x844, K_HANDS[HANDS_DEFAULT[0]]); m.setf(p + 0x858, K_HANDS[HANDS_DEFAULT[1]])
        a += 8


def scr(m, idx, pid): return P.scr(m, idx, pid)


# ---------------------------------------------------------------- check of the scene
def compare_scene(sc, S, pid_j1=True):
    """Static fields of the scene built from the ISO against a game RAM (snapshot): returns a
    list of (name, number of differing words)."""
    m = sc.m; out = []
    def cmp(name, a_s, a_r, n):
        d = sum(1 for o in range(0, n, 4) if m.b[m.o(a_s) + o:m.o(a_s) + o + 4] != S.ram[a_r - RAM0 + o:a_r - RAM0 + o + 4])
        out.append((name, d, n // 4))
    for pid, (p, mod) in enumerate(((J1, MODEL_J1), (J2, MODEL_J2))):
        J = f'J{pid + 1}'
        for o in (0xC, 0x3C, 0x50, 0xC0, 0xC4, 0xCC, 0xD4, 0x144, 0x184, 0x190, 0x1BC, 0x6AC, 0x6D0, 0x6DC, 0x76C,
                  0x7E4, 0x83C, 0x840, 0x844, 0x848, 0x854, 0x858, 0x85C, 0x8A4):
            if o == 0x3C: continue
            cmp(f'{J} +{o:#x}', p + o, p + o, 4)
        if pid == 1: cmp(f'{J} anchor', p, p, 0xC)
        cmp(f'{J} move (guard)', m.u32(p + 0xC4), S.u32(p + 0xC4), 76)
        H = m.u32(p + 0x50); cmp(f'{J} moveset header', H, S.u32(p + 0x50), 0x274)
        cmp(f'{J} hand pack (0x800 bytes)', m.u32(p + 0x83C), S.u32(p + 0x83C), 0x800)
        an = m.u32(m.u32(p + 0xC4) + 8); cmp(f'{J} guard animation (0x400 bytes)', an, S.u32(S.u32(p + 0xC4) + 8), 0x400)
        ct, ctr = m.u32(p + 0x8A4), S.u32(p + 0x8A4)
        oa, oar = m.u32(ct + 0x10), S.u32(ctr + 0x10)
        cmp(f'{J} Euler table', m.u32(ct + 0x18), S.u32(ctr + 0x18), 107 * 12)
        cmp(f'{J} translation table', m.u32(ct + 0x1C), S.u32(ctr + 0x1C), 107 * 12)
        cmp(f'{J} hand table', m.u32(ct + 0x38), S.u32(ctr + 0x38), 48 * 0xF0)
        bad = [k for k in range(107) if (m.u32(oa + 0x90 * k + 0x80) - oa) // 0x90 != (S.u32(oar + 0x90 * k + 0x80) - oar) // 0x90 and k]
        out.append((f'{J} bone parents', len(bad), 106))
        # locals of the bones never animated (outside 0..22, helper bones 27..50, fingers 51..80)
        stat = [k for k in range(81, 107)]
        d = sum(1 for k in stat if m.b[m.o(oa + 0x90 * k):m.o(oa + 0x90 * k) + 0x40] != S.ram[oar + 0x90 * k - RAM0:oar + 0x90 * k - RAM0 + 0x40])
        out.append((f'{J} bones 81..106 (locals at rest)', d, len(stat)))
        sc_ = scr(m, 0, pid); cmp(f'{J} lengths (+0x444)', sc_ + 0x444, sc_ + 0x444, 20)
        md, mr = Model(m, mod), Model(_MemS(S), mod)
        out.append((f'{J} model n / type', int(md.n != mr.n) + int(m.u8(mod + 0x90) != S.ram[mod + 0x90 - RAM0]), 2))
        cmp(f'{J} helper bone parameters', m.u32(mod + 0x5C), S.u32(mod + 0x5C), 0x30)
        cmp(f'{J} inverse bindings', md.ib, mr.ib, 0x30 * md.n)
        L3, L3r = m.u32(mod + 0x3C), S.u32(mod + 0x3C)
        from dr_helpers import HELPERS
        js = [j for j in range(md.n) if j not in HELPERS]
        d = sum(1 for j in js if m.b[m.o(L3 + 0x40 * j):m.o(L3 + 0x40 * j) + 0x40] != S.ram[L3r + 0x40 * j - RAM0:L3r + 0x40 * j - RAM0 + 0x40])
        out.append((f'{J} binding locals (helper bones aside)', d, len(js)))
        ns, nr = md.nodes, mr.nodes
        def norm(mm, nb, j, base_os, l3, w4):
            v = [mm.u32(nb + 0x20 * j + o) for o in (4, 8, 0xC, 0x10)]
            par = mm.u32(nb + 0x20 * j + 0x14)
            def w(a):
                for nm_, b, st in (('o', base_os, 0x90), ('L', l3, 0x40), ('W', w4, 0x40)):
                    if b <= a < b + st * 141: return (nm_, (a - b) // st, (a - b) % st)
                return a
            return (v[0], v[1], w(v[2]), w(v[3]), (par - nb) // 0x20 if nb <= par < nb + 0x20 * md.n else par == mod)
        d = sum(1 for j in range(md.n) if norm(m, ns, j, oa, L3, m.u32(mod + 0x40)) != norm(_MemS(S), nr, j, oar, L3r, S.u32(mod + 0x40)))
        out.append((f'{J} model nodes', d, md.n))
    t1 = [k for k in range(2, 22) if m.v4(OSTMP1 + 0x90 * k + 0x30) != S.f(OSTMP1 + 0x90 * k + 0x30, 4)]
    out.append(('work bones (translations)', len(t1), 20))
    return out


class _MemS(P.Mem):
    def __init__(s, S): s.b = S.ram


# ---------------------------------------------------------------- API
def stance(disc, character, opponent='Paul', images=1, costume=0, advance_j2=0, origin=None, every=False):
    """Practice simulated from its start (Scene): returns P1's GE matrices at frame `images` - 1 (the
    first frame has animation time 1), in the format of dr_model.bone_matrices (12 floats per
    joint, columns, truncated to 24 bits; None for a joint the game does not send on that
    frame). origin: vec4 subtracted from the translations (the game's camera, 0x08B64090, not transcribed; default:
    0, the stage's frame). advance_j2: offset of P2's animation (frames). every: a list per frame."""
    sc = Scene(disc, character, opponent, (costume, 0), advance=(0, advance_j2))
    out = []
    n = 0
    for i in range(images):
        R = image(sc.m, mop=sc.mop, reset=i < 2, origin=origin)
        n = sc.m.u32(MODEL_J1 + 0x30)
        mats = [floats_ge(R.words[j]) if j in R.words else None for j in range(n)]
        if every: out.append(mats)
    return out if every else mats


# ---------------------------------------------------------------- checks
def _snap(snaps, name):
    return P.Snap(Path(snaps) / name)


def mat_ge(words):
    """GE words -> 4 x 4 matrix (columns), translation in mm (x 2718)."""
    f = floats_ge(words)
    return [f[0:3] + [0.0], f[3:6] + [0.0], f[6:9] + [0.0], [x * 2718.0 for x in f[9:12]] + [1.0]]


def summary_ge(name, words, ref):
    """Summary (bit-exact, degrees, mm) of GE words {joint: 13 words} against {joint: 13 words}."""
    b = P.Summary(name)
    for j, w in sorted(words.items()):
        r = ref[j]
        if tuple(w) == tuple(r): b.n += 1; b.bit += 1; continue
        b.n += 1
        d, t = P.gap_mat(mat_ge(w), mat_ge(r))
        if (d, t) > (b.deg, b.mm): b.worst = f'joint {j}'
        b.deg, b.mm = max(b.deg, d), max(b.mm, t)
    return b


def check_render(snaps=SNAPS):
    """Render of P1 (helper bones, walk, MOP) A -> D on the snapshots: world matrices, GE words, MOP nodes."""
    import numpy as np, dr_mop as MOP, dr_iso as DI
    out = []
    S0 = _snap(snaps, 'f0_A')
    name = P.character_of_ram(S0)
    F = files_character(DI.Disc(), name, _costume(S0, name))
    E = MOP.load(F['mop'], F['sk'], joints_mesh=MOP.joints_mesh(F['nd']), mif=F['mif'])
    for k in range(3):
        A, D = _snap(snaps, f'f{k}_A'), _snap(snaps, f'f{k}_D')
        m = P.Mem(A.ram)
        r = MOP.Ram(Path(snaps) / f'f{k}_A.bin')
        MOP.state_since_ram(r, E)
        E.vfpu = MOP.Vfpu(MOP._vfpu_json(Path(snaps) / f'f{k}_A.json'))
        R, _ = render(m, MODEL_J1, mop=E)
        md = Model(m, MODEL_J1)
        bw = P.Summary(f'frame {k} ({name}): render A -> D, world matrices')
        for j in range(md.n): bw.added(m.b[m.o(md.world(j)):m.o(md.world(j)) + 0x40], D.raw(md.world(j), 0x40), f'joint {j}')
        ref = {j: struct.unpack_from('<13I', D.ram, R.table + 0x34 * j - RAM0) for j in R.words}
        bg = summary_ge('GE', R.words, ref)
        nodes = D.u32(MODEL_J1 + 0x64 + 4)
        bm = sum(1 for i, nd in enumerate(E.nodes) if bytes(nd.raw[:0x40]) != D.raw(nodes + 0x50 * i, 0x40))
        print(f'{bw}; {bg}; MOP nodes {len(E.nodes) - bm}/{len(E.nodes)} bit-exact')
        out += [bw, bg]
    return out


def _costume(S, name):
    import dr_iso as DI
    disc = DI.Disc()
    for c in range(len(DI.load_chars()[name]['groups'])):
        F = P.files_iso(name, c, disc=disc)
        if F['hands'][:0x800] == S.raw(S.u32(J1 + 0x83C), 0x800): return c
    return 0


def check_since_start(snaps=SNAPS, max_images=6000, gaze_inject=False):
    """Practice simulated from the inferred start up to the snapshots f0..f2: frame of f0 found by
    P1's time and anchor point (which drifts at each loop for Devil Jin and another fighter), advance of
    P2 inferred from its time; P1's GE words compared (camera origin of the snapshot). gaze_inject:
    gaze state (0x08C8AFE0, 0xAC bytes) taken from f0_P0 before f0 (isolates the history part of the gaze)."""
    import dr_iso as DI
    disc = DI.Disc()
    S = [_snap(snaps, f'f{k}_D') for k in range(3)]
    name = P.character_of_ram(S[0]); cos = _costume(S[0], name)
    t1, t2 = S[0].f(J1 + 0xA8)[0], S[0].f(J2 + 0xA8)[0]
    anc = S[0].raw(J1, 0xC)
    sc = Scene(disc, name, costumes=(cos, 0))                   # 1st pass: frame of f0 (only P1 counts)
    # frame of f0: P1's time equal and anchor nearest to the snapshot's (bit-exact with the exact sines
    # of the VFPU; within a few 1e-4 mm with vfpu.py). Anchor that does not drift (Jin): f0 is only known
    # up to one guard length; take the first possible frame after 1000 (MOP and smoothing settled).
    n1 = None; m = sc.m; ax, az = S[0].f(J1)[0], S[0].f(J1 + 8)[0]; best = None; derive = False
    for n in range(max_images):
        image(m, mop=None, models=(None, False))
        d = math.hypot(m.f(J1) - ax, m.f(J1 + 8) - az)
        if m.f(J1 + 0xA8) == t1 and (best is None or d < best - 1e-6):
            n1, best = n, d
        derive = derive or abs(m.f(J1) - DEPART_F[0]) > 0.01
        if n1 is not None and ((not derive and n1 >= 1000) or (derive and d > best + 1.0)): break
    if n1 is None:
        print(f'{name}: frame of f0 not found'); return False
    av2 = int(t2 - 1 - n1) % m.u16(m.u32(J2 + 0xC4) + 0x24)
    sc = Scene(disc, name, costumes=(cos, 0), advance=(0, av2)); m = sc.m
    res = []
    for n in range(n1 + 3):
        k = n - n1
        if gaze_inject and k == 0:
            P0 = _snap(snaps, 'f0_P0'); m.b[m.o(P.GEL):m.o(P.GEL) + 0xAC] = P0.raw(P.GEL, 0xAC)
        R = image(m, mop=sc.mop, reset=n < 2, origin=S[max(k, 0)].f(ORIGIN, 4))
        if k < 0: continue
        tab = S[k].u32(OBJ_GE + 0x80)
        dif = []
        for j, w in sorted(R.words.items()):
            ref = struct.unpack_from('<13I', S[k].ram, tab + 0x34 * j - RAM0)
            if tuple(w) != ref: dif.append((j,) + P.gap_mat(mat_ge(w), mat_ge(ref)))
        res.append((k, len(R.words), dif))
    print(f'{name}: f0 = frame {n1} from the start (P1 time {t1:g}, anchor at {best:.4f} mm), P2 advance {av2}'
          + (' ; gaze taken from f0_P0' if gaze_inject else ''))
    for k, n, dif in res:
        large = [d for d in dif if d[1] >= 0.01 or d[2] >= 0.1]
        small = [d for d in dif if d not in large]
        txt = ', '.join(f'{j}: {a:.3f} deg / {t:.2f} mm' for j, a, t in large if not 85 <= j <= 110)
        if small: txt += (' ; ' if txt else '') + (f'{len(small)} others <= {max(d[1] for d in small):.4f} deg / '
                                                  f'{max(d[2] for d in small):.3f} mm')
        print(f'  f{k}: {n - len(dif)}/{n} GE joints bit-exact; differences ' + (txt or 'none')
              + (f' (+ face copies 85..110 = 6)' if any(85 <= d[0] <= 110 for d in dif) else ''))
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--snaps', type=Path, default=SNAPS)
    ap.add_argument('--from-start', action='store_true', help='simulation from the start of Practice (about 1 min)')
    a = ap.parse_args()
    import dr_iso as DI
    res = check_render(a.snaps)
    S0 = _snap(a.snaps, 'f0_D'); name = P.character_of_ram(S0)
    sc = Scene(DI.Disc(), name, costumes=(_costume(S0, name), 0))
    rs = compare_scene(sc, S0)
    gaps = [f'{n} {t - d}/{t}' for n, d, t in rs if d]
    print(f'scene from the ISO ({name} / Paul) against f0_D: {len(rs) - len(gaps)}/{len(rs)} fields identical'
          + (' ; different: ' + '; '.join(gaps) if gaps else ''))
    if a.from_start:
        check_since_start(a.snaps); check_since_start(a.snaps, gaze_inject=True)
    print(f'SUMMARY of the render: {sum(b.bit for b in res)}/{sum(b.n for b in res)} bit-exact, max difference '
          f'{max(b.deg for b in res):.4f} deg / {max(b.mm for b in res):.4f} mm')


if __name__ == '__main__':
    main()
