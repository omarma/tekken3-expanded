"""A character's interface images, taken from TTT1.

- large portrait of the loading screen: 152 x 256 px, 256 colours;
- thumbnail of the select grid: 64 x 32 px, 256 colours.

Both come from the ROM (tools/ttt1/rom_ram.py, thumbnail in
tools/data/ttt1_characters.json).
"""
from pathlib import Path
import numpy as np
from PIL import Image, ImageOps



def rgba(data, w, h, pal, clear_zero=True):
    """8-bit pixels (w halfwords wide) -> RGBA image; colour 0 transparent."""
    P = np.array(pal, dtype=np.uint16)[np.frombuffer(data[:w * h * 2], dtype=np.uint8)].reshape(h, w * 2)
    r, g, b = ((P & 31) << 3), (((P >> 5) & 31) << 3), (((P >> 10) & 31) << 3)
    a = np.where((P == 0) & clear_zero, 0, 255)
    return Image.fromarray(np.stack([r, g, b, a], 2).astype(np.uint8), 'RGBA')


BACKGROUND = (54, 24, 90)       # tile background, the one of the earlier guests


def head_crop(portrait, w, h, frac=0.85):
    """Grid tile: the head of the large portrait, framed w x h, 85 % of its width."""
    A = np.asarray(portrait)[:, :, 3] > 0; ys, xs = np.nonzero(A); top = ys.min()
    cw = round(portrait.width * frac); ch = round(cw * h / w)
    cols = np.nonzero(A[top:top + ch // 2].any(0))[0]; cx = (cols.min() + cols.max()) // 2
    x0 = max(0, min(portrait.width - cw, cx - cw // 2)); y0 = max(0, top - 6)
    im = portrait.crop((x0, y0, x0 + cw, y0 + ch)).resize((w, h), Image.LANCZOS)
    out = Image.new('RGBA', (w, h), BACKGROUND + (255,)); out.alpha_composite(im)
    return out


def thumb_tile(thumb, w, h):
    """Grid tile from the TTT1 thumbnail (42 x 27): T3 tiles have pixels half as
    high (44 x 58 shows as 44 x 29), so the thumbnail is scaled to w x h/2,
    cropped at the centre if the tile is taller than it, then doubled in
    height."""
    t = thumb.convert('RGBA').crop(thumb.getbbox() or (0, 0, 42, 27))
    vh = h / 2
    k = max(w / t.width, vh / t.height)
    sw, sh = max(w, round(t.width * k)), max(round(vh), round(t.height * k))
    t = t.resize((sw, sh), Image.LANCZOS)
    x0, y0 = (sw - w) // 2, (sh - round(vh)) // 2
    return t.crop((x0, y0, x0 + w, y0 + round(vh))).resize((w, h), Image.LANCZOS)


# Framings already found by thumb_search, by hash of the two images: the ROM
# is verified chip by chip, so the captures -- and the framing -- are the same
# on every machine. Numbers only, no game data.
KNOWN_BOXES = Path(__file__).resolve().parents[1] / 'data/ttt1_thumb_boxes.json'


def image_key(*images):
    import hashlib
    h = hashlib.sha256()
    for im in images: h.update(repr((im.mode, im.size)).encode()); h.update(im.tobytes())
    return h.hexdigest()


def thumb_box(portrait, thumb):
    """thumb_search, without searching again for images already seen."""
    import json
    known = json.loads(KNOWN_BOXES.read_text()) if KNOWN_BOXES.is_file() else {}
    hit = known.get(image_key(portrait, thumb))
    if hit: return hit[0], hit[1], tuple(hit[2])
    return thumb_search(portrait, thumb)


def thumb_search(portrait, thumb):
    """Framing of the TTT1 grid thumbnail in the large loading portrait.

    Same render, but mirrored and at half vertical resolution: finds the
    rectangle of the portrait (flipped or not) that, reduced to 42 x 27, looks
    most like the thumbnail (per-channel correlation, the thumbnail's grey
    edges ignored). Returns (score, mirror, (x0, y0, x1, y1)) in portrait
    pixels."""
    PAD = 100
    bg = Image.new('RGBA', (portrait.width + 2 * PAD, portrait.height + 2 * PAD), (0, 0, 0, 255))
    bg.alpha_composite(portrait, (PAD, PAD)); B = bg.convert('RGB')
    T = thumb.convert('RGB').crop(thumb.getbbox() or (0, 0, 42, 27)).resize((42, 27))
    best = (-1.0, False, None)
    for mirror in (True, False):
        t = np.asarray(ImageOps.mirror(T) if mirror else T, dtype=np.float32)[:, 4:38]
        t = (t - t.mean((0, 1))) / (t.std((0, 1)) + 1e-6)

        def score(cx, cy, bw, bh):
            box = (PAD + cx - bw / 2, PAD + cy - bh / 2, PAD + cx + bw / 2, PAD + cy + bh / 2)
            if bw < 8 or bh < 8 or box[0] < 0 or box[1] < 0 or box[2] > B.width or box[3] > B.height: return -1.0
            q = np.asarray(B.resize((42, 27), Image.BILINEAR, box=box), dtype=np.float32)[:, 4:38]
            sd = q.std((0, 1))
            if (sd < 1).any(): return -1.0
            return float(np.mean(t * (q - q.mean((0, 1))) / sd))
        c, s = None, -1.0
        for bw in range(portrait.width * 2 // 5, portrait.width + 1, 5):
            for asp in np.arange(1.0, 1.8, 0.1):
                for cx in range(0, portrait.width, 6):
                    for cy in range(0, portrait.height, 6):
                        v = score(cx, cy, bw, bw * asp)
                        if v > s: s, c = v, [cx, cy, bw, bw * asp]
        for step in (2, 1, .5):                          # local refinement
            improved = True
            while improved:
                improved = False
                for k in range(4):
                    for d in (step, -step):
                        n = list(c); n[k] += d; v = score(*n)
                        if v > s: s, c, improved = v, n, True
        if s > best[0]:
            cx, cy, bw, bh = c
            best = (s, mirror, (cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2))
    return best


def portrait_tile(portrait, box, w, h):
    """w x h tile taken from the large portrait around the thumbnail's framing:
    same centre and same width, height fitted to the tile (T3 tiles have the
    portrait's pixel density)."""
    x0, y0, x1, y1 = box; cx, cy, bw = (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0
    bh = bw * h / w
    PAD = 100
    big = Image.new('RGBA', (portrait.width + 2 * PAD, portrait.height + 2 * PAD), (0, 0, 0, 0))
    big.alpha_composite(portrait, (PAD, PAD))
    face = big.resize((w, h), Image.LANCZOS, box=(PAD + cx - bw / 2, PAD + cy - bh / 2, PAD + cx + bw / 2, PAD + cy + bh / 2))
    out = tile_background(h, character_color(portrait), w).convert('RGBA'); out.alpha_composite(face)
    return out


def character_color(portrait):
    """Flat colour of the tile, specific to each character as in T3: the
    portrait's average hue, with the saturation and value of Jun's."""
    import colorsys
    a = np.asarray(portrait.convert('RGBA'), dtype=np.float32); m = a[:, :, 3] > 0
    r, g, b = (a[:, :, :3][m].mean(0) / 255).tolist()
    hue = colorsys.rgb_to_hsv(r, g, b)[0]
    return tuple(round(v * 255) for v in colorsys.hsv_to_rgb(hue, 0.64, 0.81))


def tile_background(rows, top, cols=44):
    """Tile background: the character's colour over the whole height, darkened
    towards the bottom, as on T3's tiles (Jin, King, Paul: colour visible on
    the sides down to the bottom; the hair often covers the top)."""
    bg = Image.new('RGB', (cols, rows)); px = bg.load()
    for y in range(rows):
        k = 1 - 0.55 * y / max(1, rows - 1)
        for x in range(cols): px[x, y] = tuple(round(c * k) for c in top)
    return bg


THUMB_MATCH = 0.6     # below this, the portrait is not the thumbnail's render


def tile_maker(portrait, thumb=None, box=None):
    """(tile(w, h), comment, fine): how to make the grid tiles (see
    t3_images). fine: the tile comes from the large portrait, so it also
    exists finer than 44 x 58 (hd_tile); not when it is the enlarged TTT1
    thumbnail."""
    if box is not None:
        return (lambda w, h: portrait_tile(portrait, box, w, h)), f'declared framing {tuple(box)}', True
    if thumb is not None:
        score, _, box = thumb_box(portrait, thumb)
        if score >= THUMB_MATCH:
            return ((lambda w, h: portrait_tile(portrait, box, w, h)),
                    f'TTT1 thumbnail framing in the portrait (correlation {score:.2f})', True)
        return (lambda w, h: thumb_tile(thumb, w, h)), f'enlarged TTT1 thumbnail (different portrait, correlation {score:.2f})', False
    return (lambda w, h: head_crop(portrait, w, h)), 'head cropped from the portrait', True


HD_TILE = (64, 116)   # texels of the HD tile (src/tekken3_ttt1_catalog.c, hd_file_load)


def hd_tile(portrait, thumb=None, box=None):
    """The 'selector' grid tile with twice as many texels in each direction:
    64 x 116, drawn on the same 32 x 58 tile on screen. Same framing as the
    44 x 58 tile (88 x 116 in square pixels, squeezed to 64 wide as
    ui.ps1_tim squeezes 44 to 32). None if the tile has no source finer than
    the TTT1 thumbnail."""
    tile, how, fine = tile_maker(portrait, thumb, box)
    if not fine: return None, how
    w, h = HD_TILE
    return tile(w * 44 // 32, h).resize((w, h), Image.LANCZOS), how


def t3_images(portrait, thumb=None, box=None):
    """The five images of the Tekken 3 interface pack (sizes in ui.SPECS).
    Grid tiles: the TTT1 thumbnail if it is known; otherwise the declared
    framing (tile_box in ttt1_characters.json, in portrait pixels) for the
    characters without a thumbnail of their own (shared tile: Angel, Alex;
    hidden tile: Tetsujin); failing that, the head cropped from the large
    portrait."""
    big = Image.new('RGBA', (168, 252), (0, 0, 0, 0))
    scaled = portrait.resize((round(portrait.width * 252 / portrait.height), 252), Image.LANCZOS)
    big.alpha_composite(scaled, ((168 - scaled.width) // 2, 0))
    tile, how, _ = tile_maker(portrait, thumb, box)
    images = {'portrait': big, 'selector-tall': tile(44, 68), 'selector': tile(44, 58)}
    # loading: same tiles, pixels half as high (like the original game)
    images['loading-tall'] = images['selector-tall'].resize((44, 34), Image.LANCZOS)
    images['loading'] = images['selector'].resize((44, 29), Image.LANCZOS)
    return images, how
