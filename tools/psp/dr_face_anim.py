#!/usr/bin/env python3
"""Face animations of Tekken: Dark Resurrection PSP (ULUS10139), read from the ISO.

Read on 2026-11-13 in the game's code (from a RAM dump; the first instructions of some blocks are
overwritten by PPSSPP's JIT markers: the rest was reconstructed and checked against Jin's data).

Where: subfile 2 of a character's animation container (+9). The game stores it at player + 0x82C (0x0881C2D4, from
moveset + 0x254); decoder 0x0896DAB8, channels 0x0896D7AC. It animates the face of subfile 16 of the model container
(+13: NDPP of 3 objects, bone 6 = head and 85..110 = face; skeleton in subfile 17). The fighting face (subfile
2 of the model) uses none of these bones.

Pack: u16 1, u16 animation count, u16 tracks (38 for Jin), u16 bones (26), u32 offset of each animation (bit 0
ignored), u16 type per track (8 rotation, 20 position, 4 scale; the game treats 5..8 as rotation), u16 bone per track.
Animation: u16 frames, start pose (tracks x 3 s16), end pose (same, used for the last frame), table of
16-frame blocks (u16: block start in halfwords from the animation), blocks.
Block: channels (tracks x 3) one after the other. Channel: header halfword (low 9 bits: channel length in halfwords,
header included; high 7 bits: start of the stream), stream read low bit first, halfword by halfword. 4-bit code c:
c < 8: one step of class c; c >= 8: class c - 8 for (next 4 bits + 2) steps. A step of class k reads BITS[k]
bits v: classes 1..6 = delta v + OFF[k] added to the running sum; class 7 = absolute value (12-bit signed); class 0 =
zero delta. Stream exhausted before the end of the block: zero steps. The running sum restarts at 0 on each block.
Value of frame f (1 <= f <= frames - 2; step k = (f - 1) & 15 of block (f - 1) >> 4) = start + sum after k + 1
steps, shifted by 4 bits (rotation) or 2 (position, scale); frame 0: the start pose; last frame: the end pose.
Rotation: angles x pi / 32768, axis (cos a0 sin a1, -sin a0, cos a0 cos a1), angle a2 (as in dr_anim.py); it is the
bone's complete local rotation, to apply as the TRANSPOSE of qmat(to_quat(v)) (bone 85: start (-35.5; 45.5; -120.5)
degrees = the rest rotation Rz(90) Rx(90), +120 degrees around (1, 1, 1)). Position: fifths of a millimetre,
parent frame (bone 0 at start = rest translation of joint 85 x 5).
Animation bones -> joints (Jin; the start positions land within 7 mm of the rest translations,
in left / right pairs): BONE below; 24-25 (rotation, scale) = jaw 90 / 91; 1-2 = eyeballs 100 / 109
(the only order where the start pose shows the eyes straight), 3-4 = eyelids 98 / 107. Jin's 12 animations never
fully close the eyelids (squints, side glances): no blink in this data.

Evidence (Jin, 12 animations, 18,126 channels): 17,921 channels end exactly at their length after 16 steps, 162
stop between two codes (animation ends); 94-96 % of channels are continuous (+- 1) from one block to the next; on
the next-to-last frame, positions and scales land exactly on the end pose, 89 % of rotations within
64 units (0.35 degree).

Usage: dr_face_anim.py <character> [--costume N]   (12 animations: frames, bones that move)
"""
import argparse, math, struct, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

OFF = [0, -84, -20, -4, 1, 5, 21, 4]          # RAM 0x08B30600 (class 7: absolute value, offset unused)
BITS = [0, 6, 4, 2, 2, 4, 6, 12]              # RAM 0x08B30608
ROT_TYPES = range(5, 9)
BONE = {0: 85, 1: 100, 2: 109, 3: 98, 4: 107, 5: 101, 6: 110, 7: 99, 8: 108, 9: 97, 10: 106, 11: 95, 12: 104, 13: 94,
        14: 103, 15: 93, 16: 102, 17: 92, 18: 96, 19: 105, 20: 87, 21: 89, 22: 86, 23: 88, 24: 90, 25: 91}


def pack(s):
    one, n, tracks, bones = struct.unpack_from('<4H', s, 0)
    offs = [x & ~1 for x in struct.unpack_from(f'<{n}I', s, 8)]
    p = 8 + 4 * n
    types = struct.unpack_from(f'<{tracks}H', s, p)
    bonemap = struct.unpack_from(f'<{tracks}H', s, p + 2 * tracks)
    return dict(n=n, tracks=tracks, bones=bones, offs=offs, types=types, bonemap=bonemap)


def channel_steps(a, p, steps=16):
    """Steps of a channel: [('d', delta) | ('abs', value)] (at most steps; zero steps after the end of the stream), length."""
    hw = struct.unpack_from('<H', a, p)[0]; L = hw & 0x1ff; total = L * 16 - 9
    stream = hw >> 9
    for k in range(1, L): stream |= struct.unpack_from('<H', a, p + 2 * k)[0] << (7 + 16 * (k - 1))
    pos = 0
    def rd(n):
        nonlocal pos
        if pos + n > total: return None
        v = (stream >> pos) & ((1 << n) - 1); pos += n; return v
    out = []
    while len(out) < steps:
        c = rd(4)
        if c is None: break
        if c >= 8:
            r = rd(4)
            if r is None: break
            rep, cls = r + 2, c - 8
        else:
            rep, cls = 1, c
        for _ in range(rep):
            if BITS[cls]:
                v = rd(BITS[cls])
                if v is None: break
                out.append(('abs', v - 4096 if v >= 2048 else v) if cls == 7 else ('d', v + OFF[cls]))
            else:
                out.append(('d', 0))
            if len(out) >= steps: break
    return out + [('d', 0)] * (steps - len(out)), L


def frame_values(s, P, i, f):
    """Integer values (tracks x 3) of frame f of animation i."""
    a = s[P['offs'][i]:]; T = P['tracks']
    nf = struct.unpack_from('<H', a, 0)[0]
    start = struct.unpack_from(f'<{3 * T}h', a, 2)
    if f <= 0: return list(start)
    if f >= nf - 1: return list(struct.unpack_from(f'<{3 * T}h', a, 2 + 6 * T))
    b, k = (f - 1) >> 4, (f - 1) & 15
    nb = (nf - 1 + 15) // 16
    p = 2 * struct.unpack_from(f'<{nb}H', a, 2 + 12 * T)[b]
    out = []
    for ch in range(3 * T):
        d, L = channel_steps(a, p); p += 2 * L
        t = 0
        for kind, v in d[:k + 1]: t = v if kind == 'abs' else t + v
        sh = 4 if P['types'][ch // 3] in ROT_TYPES else 2
        out.append(start[ch] + (t << sh))
    return out


def frames(s, P, i):
    nf = struct.unpack_from('<H', s, P['offs'][i])[0]
    return [frame_values(s, P, i, f) for f in range(nf)]


def to_quat(v):
    a = [x / 32768 * math.pi for x in v]
    d = (math.cos(a[0]) * math.sin(a[1]), -math.sin(a[0]), math.cos(a[0]) * math.cos(a[1]))
    sn, c = math.sin(a[2] / 2), math.cos(a[2] / 2)
    return (d[0] * sn, d[1] * sn, d[2] * sn, c)


def face_pack(disc, name, costume=0):
    import dr_iso as DI, dr_model as DM
    return DM.subfiles(disc.raw(DI.group_of(name, costume) + DI.GROUP['anims']))[2]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('character'); ap.add_argument('--costume', type=int, default=0)
    a = ap.parse_args()
    import dr_iso as DI
    s = face_pack(DI.Disc(), a.character, a.costume); P = pack(s)
    print(f'{P["n"]} animations, {P["tracks"]} tracks, {P["bones"]} bones')
    for i in range(P['n']):
        F = frames(s, P, i)
        moving = sorted({P['bonemap'][ch // 3] for ch in range(3 * P['tracks'])
                         if max(x[ch] for x in F) - min(x[ch] for x in F) > 64})
        print(f'  {i:2} : {len(F)} frames, bones that move {moving}')


if __name__ == '__main__':
    main()
