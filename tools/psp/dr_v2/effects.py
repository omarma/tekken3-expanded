#!/usr/bin/env python3
"""A DR character's own strong-hit effect as an engine pack, from the ISO.

    python tools/psp/dr_v2/effects.py jin OUT_FOLDER
    python tools/psp/dr_v2/effects.py jin --sheet SHEET.png

<Radical>-DR-hiteffect64.hfx (tools/ttt1/hit_effect.py's 'HFX6'): DR's 64 x 64 images as they are, one
palette per image (flag 1: the fade is in the palettes). The runtime plays it in place of the fighter's
TTT1 effect while it is on this pack of moves (src/tekken3_hit_effects.c, moves_hfx_for), lit by the hits
DR lights and by the moves' timed properties.

Which images: the effect DR lights on a strong hit is kind 0 of the character's effects file
(tools/psp/dr_effects.py); of the entries it lights, the one with the most images (Jin: two entries
drawing the same 40 images at two sizes; one layer here). The colours as DR's GE adds them: the texel
times the entry's tint, doubled, times the texel's alpha, on 15 bits
with the bit the engine's additive blend needs, black transparent.

The engine holds 35 images of a pack with a palette each (36 cells a player, the palettes past the 32nd
in the last one): a longer effect is fitted on 35, each the nearest of the same instant, so the whole
of DR's animation plays, its end too, a little faster (Jin: 40 on 35).

Squares: DR draws its effect entry `count` times (+0x1C), each square facing the camera and turned its own
way (Devil Jin's lightning: three, filmed in his win pose D, 2026-12-19: bolts upright, across and slanting at
once around his hand). An entry of more than one: <Radical>-DR-hitlayers.hfl beside the pack (flag 4, the
engine's layers, src/tekken3_hit_effects.c read_hfl), a layer a square, each turned at random as the effect
starts (turn 0xFFFF), set a little apart from the others, SQUARE_SIDE wide.
"""
import argparse
import math
import struct
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / 'tools/psp'), str(ROOT / 'tools'), str(ROOT / 'tools/ttt1')]
import dr_effects as E
import dr_import_version
import dr_iso as D
import dr_profile
import hit_effect as H

SIDE, MOST = 64, 35
HFX_LAYERS, HFL_TURN_ANY = 4, 0xFFFF
# A square's side in the fighters' units: the engine's sprite is 754 wide (32 x 0x2E0B / 500). Devil Jin's win pose
# D in both games at the same frames (2026-12-19): DR's bolts reach some 4.8 heads across, 6.8 at 980.
SQUARE_SIDE = 700
# How far apart the squares are: their centres on a circle of this share of the side (DR's GE dump of a hit:
# squares some 6 pixels apart for 40 wide).
SQUARE_APART = 0.12


def own_entry(name, iso=None):
    """(effects set, entry number) of DR character `name`'s strong-hit effect, None without one."""
    s = E.character(D.Disc(iso or D.ISO), name)
    lit = [k for k in range(len(s.lists)) if s.kinds[0][0] >> k & 1 and s.lists[k][1]]
    return (s, max(lit, key=lambda k: len(s.lists[k][1]))) if lit else None


def own_squares(name, iso=None):
    """How many squares DR draws its strong-hit effect on (the entry's count), 1 at least."""
    found = own_entry(name, iso)
    return max(1, found[0].entries[found[1]]['count']) if found else 1


def own_effect(name, iso=None):
    """The strong-hit effect of DR character `name`: [(indices 64 x 64, colours seen 16 x 3 in 0..255)],
    None when it has none in 64 x 64 CLUT4."""
    found = own_entry(name, iso)
    if not found: return None
    s, k = found
    tint = np.array(s.entries[k]['tint'], np.float32) / 128
    out = []
    for idx, pal in s.indexed_frames(k):
        if idx.shape != (SIDE, SIDE) or len(pal) != 16: return None
        seen = np.minimum(pal[:, :3].astype(np.float32) * tint, 255) * (pal[:, 3:4].astype(np.float32) / 255)
        out.append((idx, seen))
    return out


def fit(images, most=MOST):
    """At most `most` images: each the nearest of the same instant."""
    n = len(images)
    return images if n <= most else [images[min(n - 1, int((j + 0.5) * n / most))] for j in range(most)]


def colour15(rgb):
    r, g, b = (min(31, (int(round(c)) + 4) >> 3) for c in rgb)
    v = r | g << 5 | b << 10
    return v | 0x8000 if v else 0


def hfx(images, layered=False):
    flags = H.HFX_PALETTE_FADE | (HFX_LAYERS if layered else 0)
    head = struct.pack('<4s6H', H.HFX_MAGIC, H.HFX_VERSION, len(images), SIDE, len(images), flags, 0)
    pals = b''.join(struct.pack('<16H', *(colour15(c) for c in seen)) for _, seen in images)
    return head + pals + b''.join((idx[:, 0::2] | idx[:, 1::2] << 4).astype(np.uint8).tobytes() for idx, _ in images)


def hfl(squares, images):
    """The layers of an effect drawn on `squares` squares: each plays the pack's images in turn, light 128,
    SQUARE_SIDE wide, turned at random, its centre SQUARE_APART of the side from the hit's."""
    body = b''
    for l in range(squares):
        a = 2 * math.pi * l / squares
        x, y = (int(round(SQUARE_SIDE * SQUARE_APART * f(a))) for f in (math.cos, math.sin))
        body += struct.pack('<2H', images, HFL_TURN_ANY)
        body += b''.join(struct.pack('<3hH2B', x, y, 0, SQUARE_SIDE, 128, k) for k in range(images))
    return b'HFL1' + struct.pack('<4H', 1, squares, images, 0) + body


def build(key, out, iso=None):
    """Writes <Radical>-DR-hiteffect64.hfx into out, and its -hitlayers.hfl when DR draws it on several
    squares; returns (DR's images, the pack's, squares), None without one."""
    who = dr_profile.character(key)
    src = own_effect(who['NAME'], iso)
    if not src: return None
    images = fit(src)
    squares = own_squares(who['NAME'], iso)
    path = Path(out) / f"{who['RADICAL']}-DR-hiteffect64.hfx"
    layers = Path(out) / f"{who['RADICAL']}-DR-hitlayers.hfl"
    for f in (path, layers): f.unlink(missing_ok=True)       # a roster of hard links: never write through
    path.write_bytes(hfx(images, squares > 1))
    if squares > 1: layers.write_bytes(hfl(squares, len(images)))
    return len(src), len(images), squares


def sheet(key, path, iso=None):
    """A check sheet: DR's images, then the pack's."""
    from PIL import Image
    src = own_effect(dr_profile.character(key)['NAME'], iso)
    rows = [H.hfx_preview(hfx(src), 1), H.hfx_preview(hfx(fit(src)), 1)]
    page = Image.new('RGB', (max(r.width for r in rows), sum(r.height + 8 for r in rows)))
    y = 0
    for r in rows: page.paste(r, (0, y)); y += r.height + 8
    page.save(path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('character', choices=sorted(dr_import_version.RELEASE))
    ap.add_argument('out', type=Path, nargs='?')
    ap.add_argument('--sheet', type=Path)
    ap.add_argument('--iso', type=Path, default=None)
    a = ap.parse_args()
    if a.sheet: sheet(a.character, a.sheet, a.iso)
    if a.out: print(a.character, build(a.character, a.out, a.iso))


if __name__ == '__main__':
    main()
