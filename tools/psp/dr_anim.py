#!/usr/bin/env python3
"""Animations of Tekken: Dark Resurrection PSP (ULUS10139), read from the ISO (tools/psp/dr_iso.py).

Format read on 2026-10-13 in the game's code (disassembled with PPSSPP: the dumped RAM keeps the
JIT's markers and the decoder uses the VFPU).

Pack (sub-file 0 of a character's +9 container, or file 4996 for the common animations):
u16 0x64, u16 animation count, u16 bone count (23), 23 u16 bone types (TKMovesets: 4..7 =
s16 rotation, otherwise 3 floats), 4-byte alignment, u32 offset of each animation (bit 0 ignored).
An animation (the 0x64 format of T5 / DR PS3 without its common header):
  +0 u16 frame count, +2 u8 rotation scale (1 << b), +3 u8 position scale,
  +4 u16 3 (position bones), +6 3 floats (position steps: bones 0, 1, 6), +0x12 base pose
  (bones 0, 1, 6: 3 floats; the others: 3 s16, angle x pi / 32768), +0xAE u32 offset of each
  block of 16 frames (from +0xAE), then the blocks.
Block: for each bone, 3 channels; a channel is a bit stream (most significant bit first): 6 bits = its
length in bytes, 4 bits = class of the initial value, then up to 15 4-bit codes. Class c
-> CLASSES[c] = (bits, offset): value = s16(bits read) + offset; 0 = zero; 14 = repeat the
previous code (4 bits: count); 15 = end. The values read are accelerations: velocity +=
value, position += velocity (frame f: block (f - 1) >> 4, (f - 1) & 15 steps).
Rotation (0x0896B1F4, VFPU): angles a = base + value x scale; axis d = (cos a0 sin a1, -sin a0,
cos a0 cos a1), quaternion (d sin(a2 / 2), cos(a2 / 2)). Position: base + value x the bone's scale.
"""
import math, struct

CLASSES = [(0, 0), (2, 1), (2, -4), (4, 5), (4, -20), (6, 21), (6, -84), (8, 85), (8, -340), (10, 341),
           (10, -1364), (12, 1365), (12, -5460), (16, 0), (16, 0), (99, 0)]   # RAM 0x08B3055C
REPEAT, END = 14, 15
PI = struct.unpack('<f', struct.pack('<f', math.pi))[0]                      # 0x08B30530
STEP = 2.0 ** -15                                                            # 0x08B30534
POS_BONES = (0, 1, 6)                                                        # the game's mask ~0xFFFFFFBC
BASE, TABLE, BONES = 0x12, 0xAE, 23


def f32(x): return struct.unpack('<f', struct.pack('<f', x))[0]
def s16(v): return v - 0x10000 if v & 0x8000 else v


def pack_offsets(pack, off=0):
    """Offsets (relative to the pack) of the animations of a 0x64 pack."""
    n, bones = struct.unpack_from('<HH', pack, off + 2)
    tab = off + 6 + 2 * bones + (0 if bones & 1 else 2)
    return [struct.unpack_from('<I', pack, tab + 4 * i)[0] & ~1 for i in range(n)]


class Bits:
    def __init__(s, data, pos): s.d, s.bit = data, pos * 8
    def read(s, n):
        v = 0
        for _ in range(n):
            v = v << 1 | (s.d[s.bit >> 3] >> (7 - (s.bit & 7)) & 1); s.bit += 1
        return v


def channels(anim, frame, bones=BONES, table=TABLE):
    """Integer values of each bone's 3 channels at frame `frame` (>= 1), as 0x0896B1F4."""
    n = struct.unpack_from('<H', anim, 0)[0]
    f = (frame if frame + 1 < n else n - 1) - 1
    block, steps = f >> 4, f & 15
    p = table + struct.unpack_from('<I', anim, table + 4 * block)[0]
    out = []
    for b in range(bones):
        vals = []
        for c in range(3):
            r = Bits(anim, p)
            length = r.read(6); cls = r.read(4)
            bits, add = CLASSES[cls]
            pos, vel, code, rep = s16(r.read(bits)) + add, 0, cls, 0
            for _ in range(steps):
                if rep: rep -= 1
                else:
                    k = r.read(4)
                    if k == REPEAT: rep = r.read(4) - 1
                    else: code = k
                if code == END: break
                bits, add = CLASSES[code]
                d = s16(r.read(bits)) + add if code else 0
                vel += d; pos += vel
            vals.append(pos); p += length
        out.append(vals)
    return out


def scales(anim):
    rot = f32(f32(float(1 << anim[2])) * PI) * STEP
    k = float(1 << anim[3])
    pos = {b: f32(struct.unpack_from('<f', anim, 6 + 4 * i)[0] * k) for i, b in enumerate(POS_BONES)}
    return f32(rot), pos


def base_pose(anim, bones=BONES):
    out, p = [], BASE
    for b in range(bones):
        if b in POS_BONES: out.append(struct.unpack_from('<3f', anim, p)); p += 12
        else: out.append(tuple(v / 32768 * PI for v in struct.unpack_from('<3h', anim, p))); p += 6
    return out


def pose(anim, frame, quat=True, bones=BONES):
    """Pose at frame `frame`: per bone, (x, y, z, w). Rotations as quaternions (quat) or angles.
    Frame 0: the base pose alone (0x0896B120)."""
    rot, pos = scales(anim)
    base = base_pose(anim, bones)
    ch = channels(anim, frame, bones) if frame > 0 else [[0, 0, 0]] * bones
    out = []
    for b in range(bones):
        if b in POS_BONES:
            out.append(tuple(base[b][i] + ch[b][i] * pos[b] for i in range(3)) + (0.0,)); continue
        a = [base[b][i] + ch[b][i] * rot for i in range(3)]
        if not quat: out.append(tuple(a) + (0.0,)); continue
        d = (math.cos(a[0]) * math.sin(a[1]), -math.sin(a[0]), math.cos(a[0]) * math.cos(a[1]))
        s, c = math.sin(a[2] / 2), math.cos(a[2] / 2)
        out.append((d[0] * s, d[1] * s, d[2] * s, c))
    return out


def pack_types(pack, off=0):
    """Bone types of a 0x64 pack (u16 after the bone count): 4..7 rotation, otherwise 3 floats."""
    n, bones = struct.unpack_from('<HH', pack, off + 2)
    return struct.unpack_from(f'<{bones}H', pack, off + 6)


def pose_types(anim, frame, types):
    """Pose of an animation of a 0x64 pack with any bone types (the soft-bone pack, sub-file
    4 of the +9 container: scale (type 3) / rotation (type 7) pairs per MOP node). Header: +4 u16
    count of float bones, +6 their steps, then the base pose (3 floats or 3 s16 per bone), then the
    block table. Per bone: 3 floats (scale, position), or the rotation's quaternion (x, y, z, w).
    Frame 0 or a one-frame animation: the base pose."""
    nf, rs, ps, npos = struct.unpack_from('<HBBH', anim, 0)
    steps = struct.unpack_from(f'<{npos}f', anim, 6)
    p, base, step, k = 6 + 4 * npos, [], [], 0
    for t in types:
        if 4 <= t <= 7: base.append(tuple(v / 32768 * PI for v in struct.unpack_from('<3h', anim, p))); p += 6; step.append(None)
        else: base.append(struct.unpack_from('<3f', anim, p)); p += 12; step.append(f32(steps[k] * float(1 << ps))); k += 1
    rot = f32(f32(float(1 << rs)) * PI) * STEP
    ch = channels(anim, frame, len(types), p) if frame > 0 and nf > 1 else [[0, 0, 0]] * len(types)
    out = []
    for b, t in enumerate(types):
        if step[b] is not None: out.append(tuple(base[b][i] + ch[b][i] * step[b] for i in range(3))); continue
        a = [base[b][i] + ch[b][i] * rot for i in range(3)]
        d = (math.cos(a[0]) * math.sin(a[1]), -math.sin(a[0]), math.cos(a[0]) * math.cos(a[1]))
        s, c = math.sin(a[2] / 2), math.cos(a[2] / 2)
        out.append((d[0] * s, d[1] * s, d[2] * s, c))
    return out
