#!/usr/bin/env python3
"""Dark Resurrection's hit effects read from the ISO: the common ones and each character's own, as check
sheets and a census. The second chain's packs read a character's own images through it
(tools/psp/dr_v2/effects.py, <Name>-DR-hiteffect64.hfx); its commands write sheets and a census only.

    python tools/psp/dr_effects.py census [OUT]          (a Markdown file; else printed)
    python tools/psp/dr_effects.py sheets OUT_FOLDER

Where they are (TKPDATA1.BIN, tools/psp/dr_iso.py; read on 2026-11-28):

- 4992, the common images: 16-byte header (u32 lists, u32 frames, u32 offset of a block of shapes, u32
  offset of the NTPP block), then the animation lists (u32 frames, s32 -1 or an offset into the shapes,
  then per frame u32 GIDX id, u16 x 2 a size), then an NTPP block of CLUT4 swizzled textures, each with
  its own ABGR8888 palette and followed by 'GIDX' and its id;
- 4993, the common effects: 'EFP', a date, u32 header size, u16 entry size (0x80), u16 count, then the
  entries. Effect n of the game's code (0x08965F88) is entry n;
- a character's own: file +14 of its group of 16, a container of 3 parts: 16 kinds x 16 bytes (s32
  mask of the entries a kind lights, s32 a flash or -1, s32, s32), an 'EFP' block of 16 entries, then
  the lists and textures as in 4992. Entry k of a character draws list k of its file (the game gives
  it list 97 + 16 x player + k).

An entry, as far as it is read (the tint and the list are checked against GE dumps of a hit: the vertex
colours and the textures drawn; the other fields are named from their values, not from the drawing code):
+0 u32 the shape, +4 the tint (R, G, B; 0x80 leaves the texel as it is, the GE doubles the product),
+8 u16 the list, +0xB flags, +0xC u16 x 3 a scale, +0x12 u16 an opacity, +0x16 u16 a size, +0x1C u16 a
count, +0x1E u16 a length in frames.
"""
import argparse, struct, sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dr_iso as D
import ge_dump

COMMON_IMAGES, COMMON_EFFECTS = 4992, 4993
EFFECTS = 14                                   # a character's effects file in its group of 16
ENTRY, KINDS = 0x80, 16
# What the game's code lights, by effect number of file 4993 (0x08809104 at a hit, 0x0882A7B0 for a move's
# timed properties): (sheet name, title, entries).
ROLES = (
    ('move-weak', 'weak hit (and property 0x801E): effects 0 + 1', (0, 1)),
    ('move-fort', 'strong hit: effects 0 + 1, then 5 + 6 + 7 (and the attacker\'s own effect)', (0, 1, 5, 6, 7)),
    ('guard', 'guard: effects 13 + 14 (property 0x8021: 13 alone)', (13, 14)),
    ('grab', 'a throw that takes hold (and property 0x801F): effects 15 + 16', (15, 16)),
    ('dust-os', 'property 0x8020, a bone near the floor: effect 25', (25,)),
    ('two-os', 'effect 11 or 12 at two bones, from the scheduler of the timed properties (0x0882C8D4)', (11, 12)),
    ('mist', 'property 0x8018, at the head on some stages: effect 29', (29,)),
    ('marks', 'the hit level marks of Practice: effects 17 to 24, by pairs (0x08967D38)', (17, 18, 19, 20, 21, 22, 23, 24)),
    ('others', 'the other effects of the file', (2, 3, 4, 8, 9, 10, 26, 27, 28, 30, 31, 32, 33)),
)


def parts(data):
    n = struct.unpack_from('<I', data, 0)[0]
    return [data[o:o + size] for o, size in struct.iter_unpack('<II', data[4:4 + 8 * n])]


def lists(block):
    """The animation lists of a block: [(offset or -1, [(GIDX id, w, h)])]."""
    out, o = [], 0x10
    for _ in range(struct.unpack_from('<I', block, 0)[0]):
        n, shape = struct.unpack_from('<Ii', block, o)
        out.append((shape, [struct.unpack_from('<IHH', block, o + 8 + 8 * k) for k in range(n)]))
        o += 8 + 8 * n
    return out


def indexed(block):
    """{GIDX id: (indices h x w, palette n x 4 RGBA)} of the block's NTPP textures (CLUT4 or CLUT8, swizzled,
    ABGR8888 palette)."""
    o = block.find(b'NTPP')
    q, out = o + 0x10, {}
    for _ in range(struct.unpack_from('<H', block, o + 6)[0]):
        tot, _pal, dat, hs = struct.unpack_from('<IIIH', block, q)
        cf, fmt = block[q + 0x12], block[q + 0x13]
        w, h = struct.unpack_from('<HH', block, q + 0x14)
        assert block[q + 0x40:q + 0x44] == b'GIDX' and fmt in (0x84, 0x85) and cf == 3, (hex(q), fmt, cf)
        gid = struct.unpack_from('<I', block, q + 0x48)[0]
        pal = np.frombuffer(block[q + hs + dat:q + tot], np.uint8)
        if fmt == 0x84:
            px = np.frombuffer(ge_dump.unswizzle(block[q + hs:q + hs + dat], w // 2, h), np.uint8)
            idx = np.stack([px & 15, px >> 4], -1).reshape(h, w)
            pal = pal[:64].reshape(16, 4)
        else:
            idx = np.frombuffer(ge_dump.unswizzle(block[q + hs:q + hs + dat], w, h), np.uint8).reshape(h, w)
            pal = pal[:1024].reshape(256, 4)
        out[gid] = (idx, pal)
        q += tot
    return out


def textures(block):
    """{GIDX id: RGBA h x w x 4} of the block's textures."""
    return {gid: pal[idx] for gid, (idx, pal) in indexed(block).items()}


def entries(block):
    """The effects of an 'EFP' block, each a dict of the fields read."""
    assert block[:3] == b'EFP', block[:4]
    head, size, n = struct.unpack_from('<I2H', block, 8)
    out = []
    for k in range(n):
        b = block[head + size * k:head + size * (k + 1)]
        if len(b) < size: break
        shape, = struct.unpack_from('<I', b, 0)
        lst, = struct.unpack_from('<H', b, 8)
        scale = struct.unpack_from('<3H', b, 0xC)
        opacity, _a, size_, _b, _c, count, length = struct.unpack_from('<7H', b, 0x12)
        out.append(dict(n=k, shape=shape, tint=tuple(b[4:7]), list=lst, flags=b[0xB], scale=scale, opacity=opacity,
                        size=size_, count=count, length=length, empty=not any(b[:0x40])))
    return out


class Set:
    """A set of effects: its entries, its lists and their images."""
    def __init__(s, effects, images, kinds=None):
        s.entries, s.lists, s.indexed = entries(effects), lists(images), indexed(images)
        s.tex = {gid: pal[idx] for gid, (idx, pal) in s.indexed.items()}
        s.kinds = [struct.unpack_from('<4i', kinds, 16 * k) for k in range(KINDS)] if kinds else None

    def frames(s, lst):
        return [s.tex[g] for g, _w, _h in s.lists[lst][1]] if lst < len(s.lists) else []

    def indexed_frames(s, lst):
        """The images of a list as the file holds them: [(indices, palette n x 4 RGBA)]."""
        return [s.indexed[g] for g, _w, _h in s.lists[lst][1]]


def common(disc):
    return Set(disc.file(COMMON_EFFECTS), disc.file(COMMON_IMAGES))


def character(disc, name, costume=0):
    """A character's own effects; entry k draws list k."""
    p = parts(disc.file(D.group_of(name, costume) + EFFECTS))
    s = Set(p[1], p[2], p[0])
    for e in s.entries: e['list'] = e['n']
    return s


# ---------------------------------------------------------------- sheets
def seen(rgba, tint=None):
    """An additive sprite as DR's GE adds it to a black screen (read in GE dumps of a hit: texture
    function 0x10100, modulate with the colour doubled; blend 0xA2, source alpha and destination 1):
    min(255, texel x tint / 128) x the texel's alpha. The vertex alpha (the effect's fade) is left out."""
    c = rgba[..., :3].astype(np.float32)
    if tint is not None: c = np.minimum(c * (np.array(tint, np.float32) / 128), 255)
    return np.clip(c * (rgba[..., 3:4].astype(np.float32) / 255), 0, 255).astype(np.uint8)


def strip(frames, tint, cell=128, per_row=10):
    """The frames of a list in rows of per_row, each fitted in a cell."""
    from PIL import Image
    rows = max(1, (len(frames) + per_row - 1) // per_row)
    page = Image.new('RGB', (cell * min(per_row, max(len(frames), 1)), cell * rows))
    for k, f in enumerate(frames):
        im = Image.fromarray(seen(f, tint))
        z = max(1, cell // max(im.size))
        im = im.resize((im.width * z, im.height * z), Image.NEAREST)
        page.paste(im, (k % per_row * cell + (cell - im.width) // 2, k // per_row * cell + (cell - im.height) // 2))
    return page


def page_of(title, rows):
    """A sheet: a title, then (label, image) rows."""
    from PIL import Image, ImageDraw
    w = max([r.width for _, r in rows] + [900])
    page = Image.new('RGB', (w + 16, 28 + sum(r.height + 22 for _, r in rows)), (24, 24, 24))
    d = ImageDraw.Draw(page)
    d.text((8, 8), title, fill=(255, 255, 255))
    y = 28
    for label, r in rows:
        d.text((8, y + 4), label, fill=(200, 200, 120)); y += 20
        page.paste(r, (8, y)); y += r.height + 2
    return page


def label(e, s):
    n = len(s.lists[e['list']][1]) if e['list'] < len(s.lists) else 0
    return (f"effect {e['n']}: list {e['list']} ({n} image{'s' * (n != 1)}), tint {e['tint']}, shape {e['shape']}, "
            f"flags 0x{e['flags']:02x}, opacity {e['opacity']}, size {e['size']}, count {e['count']}, length {e['length']}")


def sheets(out, iso=None):
    disc = D.Disc(iso or D.ISO)
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    c = common(disc)
    for name, title, ids in ROLES:
        rows = [(label(c.entries[k], c), strip(c.frames(c.entries[k]['list']), c.entries[k]['tint'])) for k in ids]
        page_of(f'DR common effects, file {COMMON_EFFECTS}: {title}', rows).save(out / f'common-{name}.png')
    step = 25
    for a in range(0, len(c.lists), step):
        rows = [(f'list {k}: {len(c.lists[k][1])} image(s)', strip(c.frames(k), None, 64, 20))
                for k in range(a, min(a + step, len(c.lists))) if c.lists[k][1]]
        page_of(f'DR common images, file {COMMON_IMAGES}: lists {a} to {a + step - 1}, no tint', rows).save(
            out / f'common-lists-{a:02d}.png')
    for name in D.load_chars():
        s = character(disc, name)
        used = {k: [kind for kind, row in enumerate(s.kinds) if row[0] >> k & 1] for k in range(len(s.lists))}
        rows = [(label(s.entries[k], s) + f"; lit by kind(s) {used[k] or 'none'}",
                 strip(s.frames(k), s.entries[k]['tint'])) for k in range(len(s.lists)) if s.lists[k][1]]
        page_of(f"DR, {name}'s own effects (file {D.group_of(name) + EFFECTS}); a strong hit lights kind 0", rows).save(
            out / f"character-{name.replace(' ', '').replace('.', '')}.png")


def census(out=None, iso=None):
    disc = D.Disc(iso or D.ISO)
    c = common(disc)
    lines = ['# DR hit effects, census', '', f'## Common effects (file {COMMON_EFFECTS}), images of file {COMMON_IMAGES}', '',
             '| effect | shape | tint | list | images | image size | flags | opacity | size | count | length |',
             '|---:|---:|---|---:|---:|---|---|---:|---:|---:|---:|']
    def row(e, s):
        fr = s.frames(e['list'])
        size = 'x'.join(str(v) for v in fr[0].shape[1::-1]) if fr else ''
        return (f"| {e['n']} | {e['shape']} | {e['tint']} | {e['list']} | {len(fr)} | {size} | 0x{e['flags']:02x} | "
                f"{e['opacity']} | {e['size']} | {e['count']} | {e['length']} |")
    lines += [row(e, c) for e in c.entries if not e['empty']]
    lines += ['', "## Each character's own effects (file +14 of its group)", '',
              '| character | file | kind 0 lights | lists (images) | image sizes | tints of kind 0 | lengths | other kinds |',
              '|---|---:|---|---|---|---|---|---|']
    for name in D.load_chars():
        s = character(disc, name)
        on = [k for k in range(16) if s.kinds[0][0] >> k & 1]
        sizes = sorted({'x'.join(str(v) for v in f.shape[1::-1]) for k in range(len(s.lists)) for f in s.frames(k)})
        other = [(kind, [k for k in range(16) if r[0] >> k & 1]) for kind, r in enumerate(s.kinds) if kind and r[0]]
        lines.append(f"| {name} | {D.group_of(name) + EFFECTS} | entries {on} | {[len(l[1]) for l in s.lists]} | "
                     f"{', '.join(sizes)} | {[s.entries[k]['tint'] for k in on]} | {[s.entries[k]['length'] for k in on]} | "
                     f"{other or ''} |")
    text = '\n'.join(lines) + '\n'
    if out: Path(out).write_text(text, encoding='utf-8')
    else: print(text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--iso', type=Path, default=None)
    sp = ap.add_subparsers(dest='cmd', required=True)
    c = sp.add_parser('census'); c.add_argument('out', type=Path, nargs='?')
    c = sp.add_parser('sheets'); c.add_argument('out', type=Path)
    a = ap.parse_args()
    if a.cmd == 'census': census(a.out, a.iso)
    else: sheets(a.out, a.iso)


if __name__ == '__main__':
    main()
