#!/usr/bin/env python3
"""Screen images of the Tekken: Dark Resurrection PSP (ULUS10139) characters, read from the ISO.

A DR character goes the TTT1 guests' way: <Radical>-DR-ui.jui (5 images, tools/ttt1/ui.py),
<Radical>-DR-name.4bpp (the name plate, in Tekken 3's font: tools/ttt1/glyphs.py) and
<Radical>-DR-label.txt. No PPSSPP: the ISO is read by tools/psp/dr_iso.py (each file's SHA-1
checked). Every character of the DR page has them, released or not (a locked cell shows them).

The ISO's images (TKPDATA1, swizzled NTPP CLUT8 / CLUT4 images):
- 12..65 big full-length portraits 256 x 256 (two drawings for the characters of the arcade's grid,
  one for the others); the same groups in 5;
- 2 the selector's grid: framed 64 x 64 tiles (the head in a frame), names 128 / 256 x 32 in DR's
  font; 11 the VS screen (the same tiles); 2894 Team Battle; 4, 1258, 2841 Tekken Bowl; 2907 Tekken
  Dojo;
- 4921 results (TIME ATTACK, SURVIVAL, TEAM BATTLE RESULTS): 64 x 32 bands (face and three-letter
  code, the codes in alphabetical order, JNP last), also in 4, 2841, 2894;
- 4503..4538 the story mode's pictures (3 x 512 x 256), 2905 the Theater's thumbnails, 4983 the
  grades: no Tekken 3 screen shows them.
There is no bust: Tekken 3's big portrait (head and shoulders) is cropped from the full-length one
(design choice, 2026-10-27; DR's red glow taken out, without_halo, 2026-10-30), the tile too (the head
is ~50 px there, more than in DR's tiles). The framings: each character's UI, dr/<key>/character.py.

Commands:
  inventory                    the images of each DR character in the ISO
  write <roster> [keys...]     writes <Radical>-DR-ui.jui, -name.4bpp, -label.txt
  sheet <png> [keys...]        a sheet of every image per character (DR sources and Tekken 3 outputs)
"""
import argparse, json, struct, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parent / 'ttt1')]
import dr_iso as D

BANDS = 4921                          # the results screens' bands
PORTRAIT_HEADS = 2.3                  # the bust's height, in heads (design choice)
PORTRAIT_TOP = 0.8                    # room above the head's centre, in heads
# The big portrait (selector, loading): 168 px stored in 126 in Tekken 3's 368 x 480 mode, where a pixel is 1.74
# times wider than high; it shows 1.30 times wider than stored. The TTT1 portraits are stored squeezed as much; a
# DR portrait (square pixels) is too, or it looked flattened (2026-11-01). The source box is 1.30 times wider
# than 168 x 252.
PORTRAIT_SQUEEZE = (126 / 168) * (4 / 3) / (368 / 480)    # 1.304
TILE_HEADS = 1.1                      # the tile's width, in heads
TILE_DROP = 0.12                      # the tile's centre below the head's, in heads
HALO = (155, 26, 0)                   # the portraits' glow: a flat colour, drawn by its alpha alone
HALO_ALPHA = 160                      # its alpha never goes past 156 (measured on the 12)
HALO_RADIUS = 5                       # the glow under an edge pixel: the strongest within this radius
SHARPEN = (1.5, 170, 2)               # the enlarged portrait's sharpening (radius, %, threshold): design choice


def table():
    """{key: its screen images' entry}: each DR character's UI (dr/<key>/character.py)."""
    import dr_profile
    return {k: c['UI'] for k in dr_profile.keys() for c in [dr_profile.character(k)] if 'UI' in c}


# ---------------------------------------------------------------- NTPP
def data_of(disc, n):
    """A file's content: in an FF AC F4 31 wrapper, bare LZ (a flags byte then the NTPP as a literal:
    portraits, selector) or plain (results 4921...)."""
    raw = disc.raw(n)
    if raw[:4] == b'\xff\xac\xf4\x31' or raw[1:5] == b'NTPP': return D.unlz(raw)[0]
    return raw

def textures(data):
    """The textures of every NTPP block: dict(w, h, fmt, cf, data, pal)."""
    o = data.find(b'NTPP')
    while o >= 0:
        q = o + 0x10
        while q + 0x20 <= len(data):
            tot, pal, dat, hs = struct.unpack_from('<IIIH', data, q)
            if not tot or q + tot > len(data): break
            w, h = struct.unpack_from('<HH', data, q + 0x14)
            if dat: yield dict(w=w, h=h, fmt=data[q + 0x13], cf=data[q + 0x12],
                               data=data[q + hs:q + hs + dat], pal=data[q + hs + dat:q + hs + dat + pal])
            q += tot
        o = data.find(b'NTPP', o + 4)

def colour(c, f):
    if f == 3: return (c & 255, (c >> 8) & 255, (c >> 16) & 255, (c >> 24) & 255)
    if f == 0: return ((c & 31) * 255 // 31, ((c >> 5) & 63) * 255 // 63, ((c >> 11) & 31) * 255 // 31, 255)
    if f == 1: return ((c & 31) * 255 // 31, ((c >> 5) & 31) * 255 // 31, ((c >> 10) & 31) * 255 // 31, 255 if c >> 15 else 0)
    return ((c & 15) * 17, ((c >> 4) & 15) * 17, ((c >> 8) & 15) * 17, ((c >> 12) & 15) * 17)

def image(t):
    """The RGBA image of a swizzled CLUT8 / CLUT4 texture (blocks of 16 bytes x 8 lines); None otherwise."""
    import numpy as np
    from PIL import Image
    bpp = {0x85: 8, 0x84: 4}.get(t['fmt'])
    if not bpp: return None
    rb, h = t['w'] * bpp // 8, t['h']
    px = bytearray(rb * h); o = 0
    for by in range(0, h, 8):
        for bx in range(rb // 16):
            for r in range(8):
                if by + r < h and o + 16 <= len(t['data']):
                    px[(by + r) * rb + bx * 16:(by + r) * rb + bx * 16 + 16] = t['data'][o:o + 16]
                o += 16
    px = np.frombuffer(bytes(px), np.uint8).reshape(h, rb)
    if bpp == 4: px = np.stack([px & 15, px >> 4], 2).reshape(h, t['w'])
    cs = 4 if t['cf'] == 3 else 2
    pal = [colour(struct.unpack_from('<I' if cs == 4 else '<H', t['pal'], i * cs)[0], t['cf'])
           for i in range(len(t['pal']) // cs)]
    pal = np.array(pal + [(255, 0, 255, 255)] * (256 - len(pal)), np.uint8)
    return Image.fromarray(pal[px], 'RGBA')

def portrait(disc, n):
    return image(next(textures(data_of(disc, n))))

def band(disc, i):
    return image(list(textures(data_of(disc, BANDS)))[i])


def without_halo(src):
    """The portrait without its red glow. The glow is a flat HALO under the whole character, of alpha
    HALO_ALPHA at most: the Tekken 3 pack keeps any pixel of alpha >= 128 with its colour, hence opaque red
    pieces. An edge pixel is the character (alpha f, colour F) over the glow (alpha h):
    alpha = f + h (1 - f), alpha x colour = f F + (alpha - f) HALO. h is the strongest glow within
    HALO_RADIUS (pixels of pure glow); f and F follow."""
    import numpy as np
    from PIL import Image
    a = np.asarray(src.convert('RGBA')).astype(float); al = a[..., 3] / 255; rgb = a[..., :3]; halo = np.array(HALO, float)
    pure = (np.abs(rgb - halo).max(-1) <= 8) & (a[..., 3] <= HALO_ALPHA)
    glow = np.where(pure, al, 0); h = glow.copy()
    for dy in range(-HALO_RADIUS, HALO_RADIUS + 1):
        for dx in range(-HALO_RADIUS, HALO_RADIUS + 1):
            h = np.maximum(h, np.roll(np.roll(glow, dy, 0), dx, 1))
    f = np.clip((al - h) / np.maximum(1 - h, 1e-3), 0, 1); f[pure] = 0
    colour = (al[..., None] * rgb - (al - f)[..., None] * halo) / np.maximum(f, 1e-3)[..., None]
    out = np.dstack([np.clip(colour, 0, 255), f * 255]); out[f <= 0] = 0
    return Image.fromarray(out.round().astype(np.uint8), 'RGBA')


def sharpen(im):
    """The bust is enlarged ~2.2 times from the 256 x 256 portrait: blurred beside the natives and the guests.
    Unsharp mask SHARPEN on the colours, the alpha kept; under the transparent, the character's colours are
    first spread by 4 px, or the sharpening drew a dark line along the edge."""
    import numpy as np
    from PIL import Image, ImageFilter
    a = np.asarray(im).astype(float); seen = (a[..., 3] > 0).astype(float); rgb = a[..., :3] * seen[..., None]
    near = lambda x: sum(np.roll(np.roll(x, dy, 0), dx, 1) for dy in (-1, 0, 1) for dx in (-1, 0, 1))
    for _ in range(4):
        total, count = near(rgb), near(seen); new = (seen == 0) & (count > 0)
        rgb[new] = total[new] / count[new, None]; seen[new] = 1
    out = Image.fromarray(rgb.clip(0, 255).astype(np.uint8), 'RGB').filter(ImageFilter.UnsharpMask(*SHARPEN)).convert('RGBA')
    out.putalpha(im.getchannel('A'))
    return out


# ---------------------------------------------------------------- framing
def crop(im, cx, cy, w, h, size):
    """A box (centre, size) of im, past its edges included (transparent), resized to size. Premultiplied
    alpha: the transparent (black) pixels do not bleed into the edge as it is enlarged."""
    from PIL import Image
    pad = 256
    big = Image.new('RGBA', (im.width + 2 * pad, im.height + 2 * pad), (0, 0, 0, 0))
    big.alpha_composite(im, (pad, pad))
    return big.convert('RGBa').resize(size, Image.LANCZOS, box=(pad + cx - w / 2, pad + cy - h / 2, pad + cx + w / 2, pad + cy + h / 2)).convert('RGBA')

def t3_images(src, head, tile_head=None):
    """The interface pack's five images (tools/ttt1/ui.py SPECS) from the DR full-length portrait.
    Portrait: a bust PORTRAIT_HEADS heads high, in the 168 x 252 proportion. Tiles: the head (tile_head
    when given, else head), TILE_HEADS wide, on the guests' tile background (ui_art.tile_background, the
    character's colour); loading: the same tiles, pixels half as high, as ui_art.t3_images."""
    import ui_art
    cx, cy, s = head
    h = PORTRAIT_HEADS * s; w = h * 168 / 252 * PORTRAIT_SQUEEZE
    images = {'portrait': sharpen(crop(src, cx, cy - PORTRAIT_TOP * s + h / 2, w, h, (168, 252)))}
    # the tiles' colour: the character's without the red glow (semi-transparent), or all came out red
    import numpy as np
    from PIL import Image
    a = np.asarray(src).copy(); a[:, :, 3] = np.where(a[:, :, 3] >= 250, 255, 0)
    tint = ui_art.character_color(Image.fromarray(a))
    cx, cy, s = tile_head or head
    for name, rows in (('selector-tall', 68), ('selector', 58)):
        w = TILE_HEADS * s; h = w * rows / 44
        face = crop(src, cx, cy + TILE_DROP * s, w, h, (44, rows))
        tile = ui_art.tile_background(rows, tint).convert('RGBA'); tile.alpha_composite(face)
        images[name] = tile
    images['loading-tall'] = images['selector-tall'].resize((44, 34), 1)
    images['loading'] = images['selector'].resize((44, 29), 1)
    return images


# ---------------------------------------------------------------- outputs
def label(key):
    """The name plate's text: the character's LABEL when its name is too wide, else its name."""
    import dr_profile
    c = dr_profile.character(key)
    return c.get('LABEL') or c['NAME'].upper()

def name_plate(text):
    """The 4-bit name plate (Tekken 3's name font, as the guests': ttt1_import.name_bitmap)."""
    import glyphs
    img, _ = glyphs.name_image(text)
    px = img.tobytes()
    return img, bytes(px[i] | px[i + 1] << 4 for i in range(0, len(px), 2))

def build(disc, key, entry):
    """{suffix: bytes} of a character's interface files, and the images (for the sheet)."""
    import ui
    src = without_halo(portrait(disc, entry['portrait'][0]))
    images = t3_images(src, entry['head'], entry.get('tile'))
    pack, _ = ui.pack(images)
    plate, bits = name_plate(label(key))
    files = {'ui.jui': pack, 'name.4bpp': bits, 'label.txt': (label(key) + '\n').encode()}
    return files, dict(images, source=src, plate=plate)

def write(roster, keys=None, disc=None):
    """The interface files <Radical>-DR-* of the DR characters (all, or keys) in roster; a character that
    fails leaves out only itself. Returns the keys written. The catalogue (tools/dr_catalog.py) lists a
    character not released as locked with these files alone, a released one once its pack is complete."""
    import dr_catalog as C
    roster, disc, tab = Path(roster), disc or D.Disc(D.ISO), table()
    radical = {k: r for k, r, *_ in C.CHARACTERS}
    done = []
    for key in keys or C.KEYS:
        try:
            files, _ = build(disc, key, tab[key])
            for suffix, data in files.items():
                target = roster / f'{radical[key]}-DR-{suffix}'
                target.unlink(missing_ok=True)       # a bench roster of hard links: never write through
                target.write_bytes(data)
            done.append(key)
        except Exception as error:
            print(f'{key}: screen images left out: {error!r}', flush=True)
    return done


# ---------------------------------------------------------------- commands
def inventory(disc):
    import dr_catalog as C
    tab = table()
    print('key       portraits (TKPDATA1)  band 4921  head (x, y, size)  name')
    for key in C.KEYS:
        e = tab[key]
        print(f'{key:9s} {", ".join(map(str, e["portrait"])):20s}  {e["band"]:3d} {e["code"]}       '
              f'{str(tuple(e["head"])):19s}  {label(key)}')
    print('framed 64 x 64 tiles: 2 (selector), 11 (VS), 2894 (Team Battle), 1258 / 2907 (tournaments);')
    print('names in DR font: 2, 2905; story mode pictures: 4503..4538; Theater: 2905')

def sheet(disc, path, keys):
    """A sheet: per character, DR's whole portrait, DR's band, then the Tekken 3 images and the name plate."""
    from PIL import Image, ImageDraw
    tab = table(); rowh = 300
    out = Image.new('RGB', (1080, rowh * len(keys)), (24, 24, 32)); d = ImageDraw.Draw(out)
    for r, key in enumerate(keys):
        _, im = build(disc, key, tab[key]); y = r * rowh
        d.text((4, y + 2), f'{key}: portrait {tab[key]["portrait"][0]}, band {tab[key]["band"]}, head {tab[key]["head"]}', fill=(255, 220, 0))
        x = 4
        for name, scale in (('source', 1), ('portrait', 1), ('selector', 2), ('selector-tall', 2),
                            ('loading', 2), ('loading-tall', 2)):
            i = im[name]; i = i.resize((i.width * scale, i.height * scale), Image.NEAREST)
            bg = Image.new('RGB', i.size, (64, 64, 80)); bg.paste(i, (0, 0), i)
            out.paste(bg, (x, y + 18)); d.text((x, y + 20 + i.height), name, fill=(200, 200, 200)); x += i.width + 8
        b = band(disc, tab[key]['band']).resize((128, 64), Image.NEAREST)
        out.paste(b, (x, y + 18), b); d.text((x, y + 84), 'DR band', fill=(200, 200, 200))
        p = im['plate'].point(lambda v: min(255, v * 17)).resize((im['plate'].width * 3, 48), Image.NEAREST)
        out.paste(p, (x, y + 110)); d.text((x, y + 160), 'T3 plate', fill=(200, 200, 200))
    out.save(path)

def main():
    import dr_catalog as C
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--iso', type=Path, default=D.ISO)
    sp = ap.add_subparsers(dest='cmd', required=True)
    sp.add_parser('inventory')
    c = sp.add_parser('write'); c.add_argument('roster', type=Path); c.add_argument('keys', nargs='*')
    c = sp.add_parser('sheet'); c.add_argument('png', type=Path); c.add_argument('keys', nargs='*')
    a = ap.parse_args()
    disc = D.Disc(a.iso)
    if a.cmd == 'inventory': inventory(disc)
    elif a.cmd == 'write': print('written:', ', '.join(write(a.roster, a.keys or None, disc)))
    elif a.cmd == 'sheet': sheet(disc, a.png, a.keys or list(C.KEYS))

if __name__ == '__main__':
    main()
