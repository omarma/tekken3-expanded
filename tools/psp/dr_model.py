#!/usr/bin/env python3
"""Fighting model of Tekken: Dark Resurrection PSP (ULUS10139) read from the ISO, without a GE capture.

Format worked out on 2026-10-13, checked on 2026-10-24 against GE dumps of three characters (Jin and
Devil Jin among them: same draw calls, vertices, weights, faces, UVs, textures and states) and against
the game's RAM. Container +13 of a character's group (tools/psp/dr_iso.py):

- 1 `NTPP`: textures, Namco's NUT format. 16-byte header ("NTPP", u16 1, u16 count), then per
  texture: u32 total size, u32 palette size, u32 image size, u16 header size, ...,
  +0x12 u8 palette format (3 = 8888, 0 = 5650), +0x13 u8 image format
  (0x85 = CLUT8, 0x84 = CLUT4), +0x14 u16 width, height; "GIDX" in the header: identifier.
  Image swizzled as sent to the GE, then the palette. GIDX 0x0104xxxx = palettes only; 0x0011xxxx
  (Jin): variants of a customization texture, which an object points to through a GIDX missing from
  the file (0x10414007); the game shows the first one (GE dump of Jin).
- 2 `NDPP`: mesh. 0x40 header (u16 group count at +0xA). Group: 0x40 bytes (u32, u32 object
  count, u32 reference joint, 0, centre, radius, box in rest pose, in mm), then its 0x90-byte
  objects: u32 texture GIDX (0x1041xxxx, 0x1043xxxx...), u32 state list, u32 colour list,
  u32 flags (0x100: reflection, TEXMAPMODE 0x301), u32 (byte 0: pass, 0 opaque, 3 layer,
  1 transparent; byte 2: chunk count), u32 chunk (or chunk table: u32 size, u16, u8, u8 count,
  then the offsets).
  Chunk (type 0x11; type 9 draws nothing): u32 size, u16 type, u16, 8 box corners,
  **8 bytes: joints of the bone palette (0xFF = empty)**, then the GE list (VTYPE, UV, then
  VADDR / PRIM, VADDR relative to the file).
- 8 `TK5 SPLJNT`: helper bone parameters (dr_helpers.py); 4 / 18 / 21 `MIF` (OPTINFO block: physics
  nodes) and 13 `MOP`: soft bones (dr_mop.py).
- 12: skeleton. u16 50, u16 n, f32 scale, offsets: parents (s32), translations (3 f32, mm),
  rotations (3 f32, radians, R = Rz Ry Rx), two lists. The first 55 joints are shared by every
  character (spine, arms, legs, helper bones); then fingers, face, character-specific ones.

Pose: the game's own, simulated from the ISO by dr_stance.py (Practice against Paul from its start:
animation, spine, fingers, gaze, leg IK, helper bones, MOP soft bones), bone matrices as the game
sends them to the GE. The VFPU's sin / cos / asin are approximated (vfpu.py), so a few values differ
in the last bits. Only the order of the transparent draw calls differs from the dumps (the game
sorts them every frame).

Usage: dr_model.py extract <character> <folder> [--out_name n] [--costume c] [--images n] [--palettes f --variant v]
       (same output as ge_dump.py extract: <name>.json, .obj, .mtl, textures/)
"""
import argparse, math, struct, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dr_iso as DI, ge_dump as G

WORLD = 2718.0                          # character world matrix (dumps of the three reference characters)
SKELETON = 12
IMAGES = 1203                           # Practice frames simulated by default (guard has settled)
# Practice camera (GE dump of Jin, player 1), for check renders (render.py)
VIEW = [0.681992, -0.004347, -0.731323, -0.0, 0.999969, -0.005944, 0.731339, 0.004054, 0.681992, -0.0, -1100.0, 6.538696]
PROJ = [1.921082, 0.0, 0.0, 0.0, 0.0, 3.390137, 0.0, 0.0, 0.0, 0.0, -1.000031, -1.0, 0.0, 0.0, -200.003906, 0.0]


# ---------------------------------------------------------------- files
def subfiles(data):
    n = struct.unpack_from('<I', data, 0)[0]
    return [data[o:o + s] for o, s in (struct.unpack_from('<II', data, 4 + 8 * k) for k in range(n))]


def skeleton_file(sub):
    """Skeleton of the costume: first file of subfile 3 (container of 2: skeleton, then the data of
    MIF 4). Subfile 12 is the costume 0 one, the same in every group: it lacks the joints specific to
    another costume (Jin's hood in costume 1: 143 against 124). In costume 0 both are byte-identical
    for all 34 characters."""
    if len(sub) > 3 and sub[3][:4] == b'\x02\x00\x00\x00':
        sk = subfiles(sub[3])[0]
        if struct.unpack_from('<H', sk, 0)[0] == 50: return sk
    return sub[SKELETON]


def files(disc, name, costume=0):
    sub = subfiles(disc.raw(DI.group_of(name, costume) + DI.GROUP['model']))
    nt = next(s for s in sub if s[:4] == b'NTPP'); nd = next(s for s in sub if s[:4] == b'NDPP')
    sk = skeleton_file(sub)
    if struct.unpack_from('<H', sk, 0)[0] != 50: raise SystemExit(f'{name}: subfile {SKELETON} has no skeleton')
    return nt, nd, sk


# ---------------------------------------------------------------- skeleton
def rot(e):
    (cx, cy, cz), (sx, sy, sz) = np.cos(e), np.sin(e)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def skeleton(sk):
    n = struct.unpack_from('<H', sk, 2)[0]
    scale, o_par, o_t, o_r = struct.unpack_from('<f3I', sk, 4)
    par = struct.unpack_from(f'<{n}i', sk, o_par)
    T = np.array([struct.unpack_from('<3f', sk, o_t + 12 * i) for i in range(n)])
    E = np.array([struct.unpack_from('<3f', sk, o_r + 12 * i) for i in range(n)])
    L = []
    for i in range(n):
        m = np.eye(4); m[:3, :3] = rot(E[i]); m[:3, 3] = T[i]; L.append(m)
    B = [None] * n
    for i in range(n): B[i] = L[i] if par[i] < 0 else B[par[i]] @ L[i]
    return dict(n=n, scale=scale, par=par, T=T, E=E, L=L, B=B)


# ---------------------------------------------------------------- textures
PALETTES = {}                           # GIDX -> customization palette (dr_palettes.py, use_palettes)


def use_palettes(file, variant):
    """Palettes of variant <variant> of a dr_palettes.py file instead of the ISO ones; returns its
    costume."""
    import json
    V = json.loads(Path(file).read_text(encoding='utf-8'))[variant]
    PALETTES.clear(); PALETTES.update({int(g, 16): bytes.fromhex(h) for g, h in V['palettes'].items()})
    return V['costume']


def textures(nt):
    out = {}; o = 0x10
    while o + 0x20 <= len(nt):
        tot, pal, dat, hs = struct.unpack_from('<IIIH', nt, o)
        if not tot: break
        g = nt.find(b'GIDX', o, o + hs)
        if g >= 0 and dat:
            w, h = struct.unpack_from('<HH', nt, o + 0x14)
            out[struct.unpack_from('<I', nt, g + 8)[0]] = dict(
                off=o, w=w, h=h, fmt=4 if nt[o + 0x13] == 0x84 else 5, clutfmt=nt[o + 0x12],
                data=nt[o + hs:o + hs + dat], pal=nt[o + hs + dat:o + hs + dat + pal])
            g = struct.unpack_from('<I', nt, g + 8)[0]
            if g in PALETTES and len(PALETTES[g]) == pal: out[g]['pal'] = PALETTES[g]
        o += tot
    return out


# ---------------------------------------------------------------- mesh
def objects(nd):
    """NDPP objects in file order: (group, object, chunks)."""
    U = lambda o: struct.unpack_from('<I', nd, o)[0]
    o = 0x40; out = []
    for gi in range(struct.unpack_from('<H', nd, 10)[0]):
        n = U(o + 4)
        for r in range(n):
            ro = o + 0x40 + 0x90 * r
            tag, sa, sb, fl, f5, geo = struct.unpack_from('<6I', nd, ro)
            cnt = f5 >> 16 & 0xFF
            chunks = [U(geo + 8 + 4 * k) for k in range(cnt)] if cnt > 1 else [geo]
            out.append(dict(group=gi, off=ro, tag=tag, flags=fl, passe=f5 & 0xFF, chunks=chunks))
        o += 0x40 + 0x90 * n
    return out


def chunk_prims(nd, c):
    """Palette (joints) and PRIM calls of a chunk: [(vtype, vaddr, count, prim, uvscale)]."""
    p = c + 0x70; pal = [j for j in nd[p - 8:p] if j != 0xFF]; vt = 0; va = 0; uv = [1.0, 1.0]; out = []
    while True:
        w = struct.unpack_from('<I', nd, p)[0]; p += 4; op, d = w >> 24, w & 0xFFFFFF
        if op == 0x12: vt = d
        elif op == 0x48: uv[0] = G.f24(d)
        elif op == 0x49: uv[1] = G.f24(d)
        elif op == 0x01: va = d
        elif op == 0x04: out.append((vt, va, d & 0xFFFF, d >> 16 & 7, tuple(uv)))
        elif op == 0x0B: return pal, out
        elif op not in (0x00,): raise SystemExit(f'NDPP: unexpected GE command 0x{op:02X} at 0x{p - 4:X}')


def draw_list(nd, nt):
    """Draw calls in the game's order: opaque pass (file order, identical to the dumps), then
    layers (pass 3), then transparent ones (pass 1; the game sorts them at run time, here in file
    order)."""
    T = textures(nt); objs = objects(nd)
    out = []
    for passe in (0, 3, 1):
        for o in (o for o in objs if o['passe'] == passe):
            t = T.get(o['tag']) or T[min(g for g in T if g >> 16 == 0x0011)]
            for c in o['chunks']:
                if struct.unpack_from('<H', nd, c + 4)[0] != 0x11: continue
                pal, prims = chunk_prims(nd, c)
                for vt, va, count, prim, uv in prims:
                    vf = G.vformat(vt)
                    out.append(dict(obj=o, tex=t, joints=pal, vt=vt, vf=vf, count=count, prim=prim, uvscale=uv,
                                    verts=nd[va:va + count * vf['stride']]))
    return out



# ---------------------------------------------------------------- skeleton
def rot(e):
    (cx, cy, cz), (sx, sy, sz) = np.cos(e), np.sin(e)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def skeleton(sk):
    n = struct.unpack_from('<H', sk, 2)[0]
    scale, o_par, o_t, o_r = struct.unpack_from('<f3I', sk, 4)
    par = struct.unpack_from(f'<{n}i', sk, o_par)
    T = np.array([struct.unpack_from('<3f', sk, o_t + 12 * i) for i in range(n)])
    E = np.array([struct.unpack_from('<3f', sk, o_r + 12 * i) for i in range(n)])
    return dict(n=n, scale=scale, par=par, T=T, E=E)


# ---------------------------------------------------------------- extraction
def pseudo_draws(disc, name, costume=0, images=IMAGES):
    """Draw calls of the model, posed with the bone matrices of the simulated guard (dr_stance)."""
    import dr_stance as GA
    M = GA.stance(disc, name, images=images, costume=costume)
    return posed_draws(disc, name, M, costume), dict(images=images, skeleton=skeleton(files(disc, name, costume)[2]))


def posed_draws(disc, name, M, costume=0):
    """Draw calls of the model posed with given bone matrices (dr_stance.stance format: 12 floats per
    joint, None for a missing joint): guard, punch, jump (dr_poses.py)."""
    nt, nd, sk = files(disc, name, costume)
    world = [WORLD, 0, 0, 0, WORLD, 0, 0, 0, WORLD, 0, 0, 0]
    out = []; missing = set()
    for i, d in enumerate(draw_list(nd, nt)):
        if any(M[j] is None for j in d['joints']):
            missing.update(j for j in d['joints'] if M[j] is None); continue
        t = d['tex']; o = d['obj']
        size = int(math.log2(t['w'])) | int(math.log2(t['h'])) << 8
        out.append(dict(i=i, prim=G.PRIMS[d['prim']], count=d['count'], vt=d['vt'], vf=d['vf'], verts=d['verts'],
                        idx=None, bones=[M[j] for j in d['joints']], joints=d['joints'], world=world,
                        view=VIEW, proj=PROJ,
                        tex_on=True, texaddr=t['off'], bufw=t['w'], texsize=size, texfmt=t['fmt'], swizzle=True,
                        clutfmt=0xFF00 | t['clutfmt'], clut=t['pal'], texmap=0x301 if o['flags'] & 0x100 else 0x100,
                        blend=o['passe'] != 0, tex=(False, t['data']), uvscale=d['uvscale'], uvoff=(0.0, 0.0)))
    if missing: print(f'{name}: joints without a matrix (calls skipped): {sorted(missing)}', file=sys.stderr)
    return out


def extract(name, out, out_name=None, costume=0, images=IMAGES, iso=DI.ISO):
    disc = DI.Disc(iso)
    sel, info = pseudo_draws(disc, name, costume, images)
    K = info['skeleton']
    extra = dict(iso=dict(character=name, costume=costume, images=images),
                 skeleton=dict(parents=list(K['par']), translations=K['T'].tolist(), rotations=K['E'].tolist(),
                               scale=K['scale']))
    return G.write_model(sel, out, out_name or name.lower().replace(' ', '_'), source=f'ISO {name}', extra=extra)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--iso', type=Path, default=DI.ISO)
    sp = ap.add_subparsers(dest='cmd', required=True)
    p = sp.add_parser('extract'); p.add_argument('character'); p.add_argument('out')
    p.add_argument('--out_name'); p.add_argument('--costume', type=int, default=0)
    p.add_argument('--images', type=int, default=IMAGES, help='Practice frames to simulate (guard taken at the last one)')
    p.add_argument('--palettes', help='dr_palettes.py file (with --variant: customization colours)')
    p.add_argument('--variant')
    a = ap.parse_args()
    if a.cmd == 'extract':
        costume = use_palettes(a.palettes, a.variant) if a.palettes else a.costume
        extract(a.character, a.out, a.out_name, costume, a.images, a.iso)


if __name__ == '__main__':
    main()
