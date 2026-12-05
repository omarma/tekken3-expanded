#!/usr/bin/env python3
"""A DR character's own strong-hit effect as an engine pack, from the ISO.

    python tools/psp/dr_v2/effects.py jin OUT_FOLDER
    python tools/psp/dr_v2/effects.py jin --sheet SHEET.png

<Radical>-DR-hiteffect64.hfx (tools/ttt1/hit_effect.py's 'HFX6'): DR's 64 x 64 images as they are, one
palette per image (flag 1: the fade is in the palettes). The runtime plays it in place of the fighter's
TTT1 effect while it is on this pack of moves (src/tekken3_ttt1_combat.c, moves_hfx_for), lit by the hits
DR lights and by the moves' timed properties.

Which images: the effect DR lights on a strong hit is kind 0 of the character's effects file
(tools/psp/dr_effects.py); of the entries it lights, the one with the most images (Jin: two entries
drawing the same 40 images at two sizes; one layer here). The colours as DR's GE adds them: the texel
times the entry's tint, doubled, times the texel's alpha, on 15 bits
with the bit the engine's additive blend needs, black transparent.

The engine holds 35 images of a pack with a palette each (36 cells a player, the palettes past the 32nd
in the last one): a longer effect is fitted on 35, each the nearest of the same instant, so the whole
of DR's animation plays, its end too, a little faster (Jin: 40 on 35).
"""
import argparse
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


def own_effect(name, iso=None):
    """The strong-hit effect of DR character `name`: [(indices 64 x 64, colours seen 16 x 3 in 0..255)],
    None when it has none in 64 x 64 CLUT4."""
    s = E.character(D.Disc(iso or D.ISO), name)
    lit = [k for k in range(len(s.lists)) if s.kinds[0][0] >> k & 1 and s.lists[k][1]]
    if not lit: return None
    k = max(lit, key=lambda k: len(s.lists[k][1]))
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


def hfx(images):
    head = struct.pack('<4s6H', H.HFX_MAGIC, H.HFX_VERSION, len(images), SIDE, len(images), H.HFX_PALETTE_FADE, 0)
    pals = b''.join(struct.pack('<16H', *(colour15(c) for c in seen)) for _, seen in images)
    return head + pals + b''.join((idx[:, 0::2] | idx[:, 1::2] << 4).astype(np.uint8).tobytes() for idx, _ in images)


def build(key, out, iso=None):
    """Writes <Radical>-DR-hiteffect64.hfx into out; returns (DR's images, the pack's), None without one."""
    who = dr_profile.character(key)
    src = own_effect(who['NAME'], iso)
    if not src: return None
    images = fit(src)
    path = Path(out) / f"{who['RADICAL']}-DR-hiteffect64.hfx"
    path.unlink(missing_ok=True)                 # a roster of hard links: never write through
    path.write_bytes(hfx(images))
    return len(src), len(images)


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
