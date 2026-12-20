#!/usr/bin/env python3
"""A DR character's effects read from the ISO: its strong hit (Devil Jin's lightning) and its laser, as
Tekken 3 packs.

    python tools/psp/dr_hitspark.py pack KEY FOLDER --radical RADICAL
    python tools/psp/dr_hitspark.py sheet KEY SHEET.png
    python tools/psp/dr_hitspark.py laser KEY FOLDER --radical RADICAL

What each character has: its profile, dr/<key>/moveset/profile.py (section DR_HITSPARK: EFFECT, LASER).

File +14 of a character's group (tools/psp/dr_iso.py; Devil Jin 2361, 2377 for costume 2, the same),
read on 2026-10-30: a container of 3 parts (n, then n x (offset, size)): 0x100 bytes, 'EFP' (the
effects' parameters), then (a 16-byte header) 4 animation lists (u32 count, -1, then per frame: u32 GIDX
id, u16 x 2 size on screen) and an NTPP block of the textures (each followed by 'GIDX' and its id). Devil
Jin: list 0 = the lightning, 18 swizzled 64 x 64 CLUT4 images, one ABGR8888 palette per image (the fade is
in the palettes); lists 1 and 3 = the laser's 28 32 x 32 sparks, list 2 = the laser ribbon's 8 32 x 16
images.

DR draws the lightning additively (source alpha, destination 1) with the vertex colour 0xF76F (ABGR4444:
red 1, green 0.4, blue 0.47; read in the GE of 4 and of b,1+4): colour seen = texel x tint x alpha. The
Tekken 3 packs (tools/ttt1/hit_effect.py):

- <R>-DR-hiteffect64.hfx: the 64 x 64 images as they are, one palette per image (flag 1, the fade by the
  palettes, as tools/ps2/ttt_hitspark_ps2.py's PS2 sparks);
- <R>-DR-hiteffect.tim: 32 x 32 (of each 2 x 2 block the lightest texel, which keeps the one-texel
  strokes), one shared palette of 16 colours (Tekken 3 loads only one, the first image's, the only one
  with the semi-transparency bit).

The Mishimas play 22 frames (the length comes from the pack, src/tekken3_ttt1_fight_setup.c, effect_header):
DR's 18 are stretched to 22, four frames doubled, spread (design choice, 2026-10-30). Colours 8 -> 5 bits
with the STP bit (the PS1's additive mode blends only the texels that have it), black transparent.

Laser (2026-10-30, read in the GE of 1+2): the star at the beam's start, list 1, 28 32 x 32 images, one a
frame (8 frames before the beam), vertex colour 0xF85F; the ribbon, list 2, 8 32 x 16 images turning one
a frame, no vertex colour. <R>-DR-laser.tim: 28 + 8 4-bit TIMs end to end (16 x 1 palette then the image,
null coordinates), one palette per image, colours seen as the lightning's; read by
src/tekken3_ttt1_ps2_laser.c (DR set).
"""
import argparse, struct, sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / 'tools/ttt1')]
import dr_iso as D
import ge_dump
import hit_effect as H

EFFECTS = 14                                   # its place in a character's group of 16
SIDE, FRAMES = 64, 22                          # 64 x 64 images; 22 for the Mishimas
# key -> (name in dr_iso_characters.json, the effect's animation list, RGB tint of the vertex colour)
EFFECT = {}
# key -> ((list, tint) of the star, (list, tint) of the ribbon)
LASER = {}
sys.path.insert(0, str(ROOT / 'tools'))
import dr_profile                              # each character's entries: dr/<key>/moveset/profile.py, DR_HITSPARK
dr_profile.fill('dr_hitspark', globals())
STARS, RIBBONS = 28, 8


def parts(data):
    n = struct.unpack_from('<I', data, 0)[0]
    return [data[o:o + size] for o, size in struct.iter_unpack('<II', data[4:4 + 8 * n])]


def anim_lists(data):
    """The animation lists of the 3rd part (u32 count of lists, 12 bytes, then the lists): [[GIDX id]]."""
    out, o = [], 0x10
    for _ in range(struct.unpack_from('<I', data, 0)[0]):
        n, sep = struct.unpack_from('<Ii', data, o)
        if sep != -1: break
        out.append([struct.unpack_from('<I', data, o + 8 + 8 * k)[0] for k in range(n)])
        o += 8 + 8 * n
    return out


def textures(data):
    """{GIDX id: (indices h x w, palette n x 4 RGBA)} of the NTPP block's CLUT4 textures."""
    o = data.find(b'NTPP')
    count = struct.unpack_from('<H', data, o + 6)[0]
    q, out = o + 0x10, {}
    for _ in range(count):
        tot, _pal, dat, hs = struct.unpack_from('<IIIH', data, q)
        fmt, cf = data[q + 0x13], data[q + 0x12]
        w, h = struct.unpack_from('<HH', data, q + 0x14)
        assert data[q + 0x40:q + 0x44] == b'GIDX' and fmt == 0x84 and cf == 3, (hex(q), fmt, cf)
        gid = struct.unpack_from('<I', data, q + 0x48)[0]
        px = np.frombuffer(ge_dump.unswizzle(data[q + hs:q + hs + dat], w // 2, h), np.uint8)
        idx = np.stack([px & 15, px >> 4], -1).reshape(h, w)
        pal = np.frombuffer(data[q + hs + dat:q + tot], np.uint8)[:64].reshape(16, 4)
        out[gid] = (idx, pal)
        q += tot
    return out


def series(name, lst, tint, iso=None):
    """The images of animation list `lst` of the effects file of `name` in the ISO:
    [(indices h x w, colours seen 16 x 3 in 0..255)]."""
    disc = D.Disc(iso or D.ISO)                 # each file checked against the table's SHA-1
    data = D.plain(disc.raw(D.group_of(name) + EFFECTS))
    p = parts(data)
    tex = textures(p[2])
    out = []
    for gid in anim_lists(p[2])[lst]:
        idx, pal = tex[gid]
        seen = pal[:, :3].astype(np.float32) * (np.array(tint, np.float32) / 15) * (pal[:, 3:4] / 255.0)
        out.append((idx, seen))
    return out


def frames(key, iso=None):
    """The images of the strong-hit effect of `key`: [(indices 64 x 64, colours seen)]."""
    name, lst, tint = EFFECT[key]
    out = series(name, lst, tint, iso)
    assert all(idx.shape == (SIDE, SIDE) for idx, _ in out)
    return out


def tim4(idx, seen):
    """A 4-bit TIM: 16 x 1 palette (STP bit, black transparent) then the image, null coordinates."""
    h, w = idx.shape
    data = (idx[:, 0::2] | idx[:, 1::2] << 4).astype(np.uint8).tobytes()
    clut = struct.pack('<I4H', 12 + 32, 0, 0, 16, 1) + struct.pack('<16H', *(colour15(c) for c in seen))
    return struct.pack('<2I', 0x10, 8) + clut + struct.pack('<I4H', 12 + len(data), 0, 0, w // 4, h) + data


def laser_pack(key, iso=None):
    """<R>-DR-laser.tim: the 28 32 x 32 stars then the 8 32 x 16 ribbons."""
    name = EFFECT[key][0]
    (sl, st), (rl, rt) = LASER[key]
    stars, ribbons = series(name, sl, st, iso), series(name, rl, rt, iso)
    assert len(stars) == STARS and all(i.shape == (32, 32) for i, _ in stars), [i.shape for i, _ in stars]
    assert len(ribbons) == RIBBONS and all(i.shape == (16, 32) for i, _ in ribbons), [i.shape for i, _ in ribbons]
    return b''.join(tim4(idx, seen) for idx, seen in stars + ribbons)


def build_laser(key, radical, out, iso=None):
    path = Path(out) / f'{radical}-DR-laser.tim'
    path.unlink(missing_ok=True)                 # a roster of hard links: never write through
    path.write_bytes(laser_pack(key, iso))


def stretch(images, count=FRAMES):
    """count images from len(images): each the nearest of the same instant, the doubles spread."""
    n = len(images)
    return [images[min(n - 1, int((j + 0.5) * n / count))] for j in range(count)]


def colour15(rgb):
    r, g, b = (min(31, (int(round(c)) + 4) >> 3) for c in rgb)
    v = r | g << 5 | b << 10
    return v | 0x8000 if v else 0


def hfx(images):
    head = struct.pack('<4s6H', H.HFX_MAGIC, H.HFX_VERSION, len(images), SIDE, len(images), H.HFX_PALETTE_FADE, 0)
    pals = b''.join(struct.pack('<16H', *(colour15(c) for c in seen)) for _, seen in images)
    return head + pals + b''.join((idx[:, 0::2] | idx[:, 1::2] << 4).astype(np.uint8).tobytes() for idx, _ in images)


def half(idx, seen):
    """64 x 64 -> 32 x 32 colours seen: of each 2 x 2 block, the lightest texel."""
    luma = seen @ np.array([0.299, 0.587, 0.114], np.float32)
    blocks = idx.reshape(32, 2, 32, 2).transpose(0, 2, 1, 3).reshape(32, 32, 4)
    best = np.take_along_axis(blocks, luma[blocks].argmax(-1)[..., None], -1)[..., 0]
    return seen[best]


def shared_palette(colours, n=15, rounds=30):
    """n colours (k-means, deterministic: started on luma quantiles) for the lit texels."""
    lit = colours[colours.max(-1) >= 8]
    luma = lit @ np.array([0.299, 0.587, 0.114], np.float32)
    centres = lit[np.argsort(luma)[np.linspace(0, len(lit) - 1, n).astype(int)]]
    for _ in range(rounds):
        near = ((lit[:, None] - centres[None]) ** 2).sum(-1).argmin(1)
        centres = np.array([lit[near == k].mean(0) if (near == k).any() else centres[k] for k in range(n)])
    return centres[np.argsort(centres @ np.array([0.299, 0.587, 0.114]))]


def tim_pack(images):
    small = [half(idx, seen) for idx, seen in images]
    centres = shared_palette(np.concatenate([s.reshape(-1, 3) for s in small]))
    pal = np.array([0] + [colour15(c) for c in centres], np.uint16)
    colours = np.concatenate([[[0, 0, 0]], centres])
    rest = pal & 0x7fff
    out = b''
    for k, s in enumerate(small):
        ix = ((s.reshape(-1, 1, 3) - colours[None]) ** 2).sum(-1).argmin(1).reshape(32, 32)
        ix[s.max(-1) < 8] = 0
        out += H.tim(ix, pal if k == 0 else rest)
    return out


def build(key, radical, out, iso=None):
    """Writes <radical>-DR-hiteffect64.hfx and <radical>-DR-hiteffect.tim into out (the installed roster)."""
    images = stretch(frames(key, iso))
    out = Path(out)
    for name, data in ((f'{radical}-DR-hiteffect64.hfx', hfx(images)), (f'{radical}-DR-hiteffect.tim', tim_pack(images))):
        path = out / name
        path.unlink(missing_ok=True)             # a roster of hard links: never write through
        path.write_bytes(data)


def sheet(key, path, iso=None):
    """A check sheet: DR's images, then the .hfx and the .tim of 22 frames (x2)."""
    from PIL import Image
    src = frames(key, iso)
    images = stretch(src)
    rows = [H.hfx_preview(hfx(src), 2), H.hfx_preview(hfx(images), 2), H.preview(tim_pack(images), 4)]
    page = Image.new('RGB', (max(r.width for r in rows), sum(r.height + 8 for r in rows)))
    y = 0
    for r in rows: page.paste(r, (0, y)); y += r.height + 8
    page.save(path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--iso', type=Path, default=D.ISO)
    sp = ap.add_subparsers(dest='cmd', required=True)
    c = sp.add_parser('pack'); c.add_argument('key'); c.add_argument('out', type=Path)
    c.add_argument('--radical', required=True)
    c = sp.add_parser('sheet'); c.add_argument('key'); c.add_argument('out', type=Path)
    c = sp.add_parser('laser'); c.add_argument('key'); c.add_argument('out', type=Path)
    c.add_argument('--radical', required=True)
    a = ap.parse_args()
    if a.cmd == 'pack': build(a.key, a.radical, a.out, a.iso)
    elif a.cmd == 'laser': build_laser(a.key, a.radical, a.out, a.iso)
    else: sheet(a.key, a.out, a.iso)


if __name__ == '__main__':
    main()
