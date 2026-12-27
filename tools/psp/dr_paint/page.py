"""Colours and page of a painted model, in TTT1's texture format.

Colours. The game's colours have 5 bits a channel ; DR's images, brought to that, hold far fewer colours than
their 256-entry palettes suggest. A palette is built for a group of tiles (one piece of the body, as Namco gives
each of its small images its own palette): the colours the group really uses, counted by texel ; when there are
more than the palette holds, they are clustered. The first centres are the most used colour, then each time the
colour farthest from the centres already taken, so a colour that makes the fighter (a trim, a stud) gets its
entry even when few texels wear it ; then the centres settle on the texels they serve. No dithering: DR's
painted gradients are kept as flat steps, as TTT1's are.

Page. A player has 128 x 128 sixteen-bit words of texture, as two pages 64 words wide and 128 lines high (an image
cannot straddle the two), and four lines of 256 palette entries. A 16-colour texel is a quarter of a word, a
256-colour one half a word.
"""
from __future__ import annotations

import sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

PAGE_W, PAGE_H, PAGES = 64, 128, 2          # words, lines, pages side by side
PAL_LINES, PAL_WIDTH = 4, 256               # the guests' palette area: lines 0..3, x < 256
METRIC = np.array([2.0, 4.0, 1.0])          # weight of red, green, blue in a colour distance


def to5(rgb): return np.clip(np.rint(np.asarray(rgb, float) * 31.0 / 255.0), 0, 31).astype(int)
def to8(c5): return np.asarray(c5) * 255.0 / 31.0


def palette(c5, n, weight=None):
    """A palette of at most n colours (5 bits a channel) for the texels c5 (m, 3): (palette (k, 3), index of each
    texel)."""
    c5 = np.asarray(c5, int).reshape(-1, 3)
    code = c5[:, 0] | c5[:, 1] << 5 | c5[:, 2] << 10
    w = np.ones(len(code)) if weight is None else np.asarray(weight, float).reshape(-1)
    codes, inv = np.unique(code, return_inverse=True); cnt = np.bincount(inv, weights=w)
    U = np.stack([codes & 31, codes >> 5 & 31, codes >> 10 & 31], 1).astype(float)
    if len(U) <= n:
        return U.astype(int), inv
    def d2(A, B): return (((A[:, None, :] - B[None]) ** 2) * METRIC).sum(-1)
    cen = [U[int(cnt.argmax())]]; near = d2(U, np.array(cen))[:, 0]
    for _ in range(n - 1):
        k = int((near * np.sqrt(cnt)).argmax()); cen.append(U[k]); near = np.minimum(near, d2(U, U[k:k + 1])[:, 0])
    cen = np.array(cen)
    for _ in range(40):
        lab = d2(U, cen).argmin(1); new = cen.copy()
        for k in range(n):
            m = lab == k
            if m.any(): new[k] = (U[m] * cnt[m, None]).sum(0) / cnt[m].sum()
        if np.allclose(new, cen): break
        cen = new
    pal = np.unique(np.rint(cen).astype(int), axis=0)
    lab = d2(U, pal.astype(float)).argmin(1)
    return pal, lab[inv]


def apart(c, C, hue):
    """How far the colours c (n, 3) are from the colours C (k, 3), both in levels of the console: (n, k)."""
    d = c[:, None] - C[None]
    return (d ** 2 * METRIC).sum(-1) + hue * ((d[..., 0] - d[..., 1]) ** 2 + (d[..., 1] - d[..., 2]) ** 2)


def palette_even(rgb, n, hue, weight=None):
    """As palette(), for skin, from the colours before they are rounded (0..255). A channel has 32 levels: rounded each on
    its own, the three of a skin that only gets lighter step at different places, and it comes out in pink and in yellow
    patches. Here a difference of hue (between two channels) counts `hue` times more, so a texel takes a colour of its
    own hue, a little lighter or darker. The n colours are taken one by one, each the one that helps the most."""
    c = np.asarray(rgb, float).reshape(-1, 3) * 31.0 / 255.0; w = np.ones(len(c)) if weight is None else np.asarray(weight, float).reshape(-1)
    U, inv = np.unique(np.rint(c * 8).astype(int), axis=0, return_inverse=True); inv = inv.reshape(-1); cnt = np.bincount(inv, weights=w); U = U / 8.0
    near = (np.floor(U)[:, None] + np.array([[r, g, b] for r in (0, 1) for g in (0, 1) for b in (0, 1)])).reshape(-1, 3)
    C = np.unique(np.clip(near, 0, 31).astype(int), axis=0); D = apart(U, C, hue)
    took = []; best = np.full(len(U), np.inf)
    for _ in range(min(n, len(C))):
        k = int((np.minimum(best[:, None], D) * cnt[:, None]).sum(0).argmin())
        if k in took: break
        took.append(k); best = np.minimum(best, D[:, k])
    took = sorted(took); return C[took], D[:, took].argmin(1)[inv]


def error(rgb, pal, idx):
    """Colour error of a quantised image against its source rgb (m, 3) 0..255: (mean |difference| per channel,
    99th percentile of the largest channel difference)."""
    d = np.abs(np.asarray(rgb, float).reshape(-1, 3) - to8(pal)[idx])
    return float(d.mean()), float(np.percentile(d.max(1), 99))


TRANSPARENT = (-1, -1, -1)       # a palette entry no texel shows: the game's value zero


def word15(c):
    """A palette entry of the game: 5 bits a channel ; plain black is written with its top bit set, because the
    value zero is the transparent colour."""
    v = int(c[0]) | int(c[1]) << 5 | int(c[2]) << 10
    return v or 0x8000


# ---------------------------------------------------------------------------------------------- page
def words_of(tile):
    """Size of a tile in words and lines."""
    return tile['w'] // (2 if tile['deep'] else 4), tile['h']


def pack(tiles):
    """Places tiles (dicts with w, h in texels and deep) on the two pages: sets x (words from the left of page 0)
    and y. Shelves, tallest first ; when the shelves leave too much room unused, free rectangles (pack_free).
    Returns False when they do not fit."""
    return pack_shelves(tiles) or pack_free(tiles)


def pack_free(tiles):
    """The tiles placed in the free rectangles of the pages (maxrects, the best short side first): a tall shelf no
    longer wastes the room above its short tiles. Used only when the shelves fail, so a page that fitted on shelves
    keeps its places. Tries the tiles by area, then by height, then by width ; returns False when none fits."""
    for key in (lambda t: (-words_of(t)[0] * words_of(t)[1], t['name']),
                lambda t: (-t['h'], -words_of(t)[0], t['name']),
                lambda t: (-words_of(t)[0], -t['h'], t['name'])):
        free = [(p * PAGE_W, 0, PAGE_W, PAGE_H) for p in range(PAGES)]   # x, y, w, h ; a rectangle never straddles two pages
        at = {}
        for t in sorted(tiles, key=key):
            w, h = words_of(t)
            fits = [(min(fw - w, fh - h), max(fw - w, fh - h), fy, fx) for fx, fy, fw, fh in free if fw >= w and fh >= h]
            if not fits: break
            _, _, y, x = min(fits); at[t['name']] = (x, y)
            placed = (x, y, w, h); nxt = []
            for f in free:
                fx, fy, fw, fh = f
                if x >= fx + fw or x + w <= fx or y >= fy + fh or y + h <= fy: nxt.append(f); continue
                if x > fx: nxt.append((fx, fy, x - fx, fh))
                if x + w < fx + fw: nxt.append((x + w, fy, fx + fw - x - w, fh))
                if y > fy: nxt.append((fx, fy, fw, y - fy))
                if y + h < fy + fh: nxt.append((fx, y + h, fw, fy + fh - y - h))
            free = [a for a in nxt if not any(b != a and b[0] <= a[0] and b[1] <= a[1] and b[0] + b[2] >= a[0] + a[2]
                                              and b[1] + b[3] >= a[1] + a[3] for b in nxt)]
            free = list(dict.fromkeys(free))
        else:
            for t in tiles: t['x'], t['y'] = at[t['name']]
            return True
    return False


def pack_shelves(tiles):
    order = sorted(tiles, key=lambda t: (-t['h'], -words_of(t)[0], t['name']))
    shelves = []                                   # [page, y, height, x used]
    top = [0] * PAGES
    for t in order:
        w, h = words_of(t)
        if w > PAGE_W or h > PAGE_H: return False
        s = next((s for s in shelves if s[2] >= h and s[3] + w <= PAGE_W), None)
        if s is None:
            p = next((p for p in range(PAGES) if top[p] + h <= PAGE_H), None)
            if p is None: return False
            s = [p, top[p], h, 0]; shelves.append(s); top[p] += h
        t['x'] = s[0] * PAGE_W + s[3]; t['y'] = s[1]; s[3] += w
    return True


def used_words(tiles): return sum(words_of(t)[0] * words_of(t)[1] for t in tiles)


def place_palettes(groups):
    """Gives each palette group its place in the palette area: {name: (x, line)}. 256-colour palettes take whole
    lines from line 0 ; 16-colour ones fill lines 2 and 3, then what is left of the others."""
    out = {}; used = set()
    deep = [g for g in groups if g['deep']]; flat = [g for g in groups if not g['deep']]
    for k, g in enumerate(deep):
        if k >= PAL_LINES: raise SystemExit('more 256-colour palettes than palette lines')
        out[g['name']] = (0, k); used.update((k, s) for s in range(16))
    free = [(l, s) for l in (2, 3, 1, 0) for s in range(PAL_WIDTH // 16) if (l, s) not in used]
    if len(flat) > len(free): raise SystemExit(f'{len(flat)} palettes of 16 colours, {len(free)} places left in the palette area')
    for g, (l, s) in zip(flat, free): out[g['name']] = (16 * s, l)
    return out


def material(tile, pal_at):
    """The material word of the polygons that read a tile: texture page (bit 7: 256 colours) and palette."""
    x, line = pal_at
    return ((0x80 if tile['deep'] else 0) | (tile['x'] // PAGE_W)) << 16 | (line << 6) | (x >> 4)


def corner(tile, x, y):
    """Texture coordinates (u, v) of the texel (x, y) of a tile, as a polygon stores them."""
    per = 2 if tile['deep'] else 4
    return (tile['x'] % PAGE_W) * per + int(x), tile['y'] + int(y)


OPAQUE_BLACK = 0x0421            # in a palette that has semi-transparent entries, opaque black: the darkest grey, its top bit clear


def tim_stream(tiles, pal_at, palettes, stp=None):
    """The textures as the import chain reads them: one TIM per tile (its indices, its palette).
    stp: {group: palette entries that are semi-transparent}. The console mixes a texel with what is behind it when
    its palette entry has the top bit set and its polygon is drawn semi-transparent (the game's mod draws so the
    polygons of the palettes listed in the model's .semi file). In such a palette an opaque entry never has that
    bit: plain black, which is otherwise written 0x8000, is written as the darkest grey."""
    sys.path.insert(0, str(ROOT / 'tools/ttt1/model'))
    import texpack as TP
    out = b''
    for t in sorted(tiles, key=lambda t: (t['x'], t['y'])):
        x, line = pal_at[t['group']]; pal = palettes[t['group']]; n = 256 if t['deep'] else 16
        soft = set((stp or {}).get(t['group'], ()))
        if soft:
            entries = [0 if int(c[0]) < 0 else (word15(c) | 0x8000) if i in soft else ((int(c[0]) | int(c[1]) << 5 | int(c[2]) << 10) or OPAQUE_BLACK) for i, c in enumerate(pal)] + [0] * (n - len(pal))
        else: entries = [0 if int(c[0]) < 0 else word15(c) for c in pal] + [0x8000] * (n - len(pal))
        rows = [[int(v) for v in r] for r in t['index']]
        w, h = words_of(t)
        out += TP.write_tim(1 if t['deep'] else 0, t['x'], t['y'], w, h, TP.pack_px(rows, 1 if t['deep'] else 0), (x, line, n, 1, entries))
    return out


def picture(tiles, palettes, zoom=4, polygons=None):
    """The two pages as an image (what the game's texture memory holds for the model), each tile at its place ;
    polygons: {tile name: [corner lists in texels of the tile]} traced over a second copy below."""
    from PIL import Image, ImageDraw
    W = PAGE_W * PAGES * 4; H = PAGE_H
    im = Image.new('RGB', (W * zoom, H * zoom * (2 if polygons else 1)), (60, 20, 60)); d = ImageDraw.Draw(im)
    for t in tiles:
        rgb = np.clip(to8(palettes[t['group']])[t['index']], 0, 255).astype(np.uint8); per = 2 if t['deep'] else 4
        rgb[np.asarray(palettes[t['group']])[t['index']][..., 0] < 0] = (60, 20, 60)
        sx = 4 // per                                           # a 256-colour texel is two 16-colour texels wide
        a = Image.fromarray(rgb).resize((t['w'] * sx * zoom, t['h'] * zoom), Image.NEAREST)
        for row in range(2 if polygons else 1):
            x0, y0 = t['x'] * 4 * zoom, (t['y'] + row * H) * zoom
            im.paste(a, (x0, y0))
            if row:
                for c in polygons.get(t['name'], []):
                    d.polygon([(x0 + (x + 0.5) * sx * zoom, y0 + (y + 0.5) * zoom) for x, y in c], outline=(0, 255, 0))
    d.line([(PAGE_W * 4 * zoom, 0), (PAGE_W * 4 * zoom, im.height)], fill=(255, 255, 0))
    return im
