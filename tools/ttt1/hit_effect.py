"""Strong-hit effect of a TTT1 character -> effect pack in the Tekken 3 format.

TTT1 (read from VRAM, tools/ttt1_hit_effect_capture.lua): two 256 x 256 4-bit
pages side by side, 16 images of 64 x 64 each, 4 per row, pages (512, 256)
then (576, 256) for player 1, 16-colour palette at (512, 64). The effect plays
the images of the first page then those of the second, one per frame: 30 in
all for most (Lee, Jack-2), the last 10 faded out by the vertex colour
(0x80 -> 0x21); empty images included (0 for the Mishimas' lightning, 3 for
Roger's / Alex's sparks). Logged by tools/ttt1_hit_effect_order.lua (issue
#14: only the first page was read, so the effect lost its end, the Jacks'
central explosion for instance).

Tekken 3: in each character's file, a run of 4-bit TIMs, one per image:
16 x 1 palette then 32 x 32 image (8 x 32 halfwords), coordinates at zero
(the loader places them: columns 368/376 for player 1, 496/504 for player 2,
image k at column k % 2 and row k // 2; palette at (16 * player, 503)).
Only the first image's palette keeps the semi-transparency bit, as in the
original packs. T3 plays the whole pack, one image per frame, and fades the
last 10 out itself like TTT1; its length comes from a per-character table
(22 or 30, src/tekken3_ttt1_fight_setup.c, tekken3_roster_effect_headers): the pack has the
length of the TTT1 effect, image for image.
"""
import struct
import numpy as np
from PIL import Image

T3_FRAMES = 30                                   # default length; the Mishimas 22 (hit_frames)
SHEET_X, SHEET_Y, CLUT_X, CLUT_Y = 512, 256, 512, 64
SHEET_X2, CLUT_X2 = 640, 528                     # player 2: sheet and palette further right


def sheet(vram_bytes, player=0):
    """(256 x 512 indices: the two pages, 16-colour palette) of the effect of
    player 1 (player 0) or player 2 (player 1, the CPU: Unknown in the final
    fight) in TTT1's VRAM."""
    V = np.frombuffer(vram_bytes, np.uint16).reshape(1024, 1024)
    sx, cx = (SHEET_X2, CLUT_X2) if player else (SHEET_X, CLUT_X)
    blk = V[SHEET_Y:SHEET_Y + 256, sx:sx + 128]
    idx = np.stack([(blk >> (4 * k)) & 15 for k in range(4)], -1).reshape(256, 512)
    pal = V[CLUT_Y, cx:cx + 16].copy()
    if not idx.any() or not pal.any(): raise ValueError('empty effect sheet')
    return idx.astype(np.uint8), pal


def rgb(pal):
    p = pal.astype(np.int32)
    return np.stack([(p & 31) << 3, ((p >> 5) & 31) << 3, ((p >> 10) & 31) << 3], -1).astype(np.float32)


def shrink(idx64, pal):
    """Indexed 64 x 64 image -> 32 x 32 in the same palette: colours averaged
    by 2 x 2 blocks, then the nearest colour. Empty pixels (colour 0x0000, not
    drawn) stay empty if most of the block is."""
    col = rgb(pal)
    empty = pal == 0
    c = col[idx64].reshape(32, 2, 32, 2, 3)
    e = empty[idx64].reshape(32, 2, 32, 2)
    n = (~e).sum((1, 3))
    avg = (c * (~e)[..., None]).sum((1, 3)) / np.maximum(n, 1)[..., None]
    usable = np.nonzero(~empty)[0]
    d = ((avg[:, :, None, :] - col[usable][None, None]) ** 2).sum(-1)
    out = usable[d.argmin(-1)].astype(np.uint8)
    if empty.any(): out[n < 2] = np.nonzero(empty)[0][0]
    return out


def image(idx, k):
    """Image k of the effect (0..31): page k // 16, row (k % 16) // 4, column k % 4."""
    x, y = (k // 16) * 256 + (k % 4) * 64, (k % 16) // 4 * 64
    return idx[y:y + 64, x:x + 64]


def frames(idx, pal, count=T3_FRAMES):
    return [shrink(image(idx, k), pal) for k in range(count)]


def tim(img32, pal):
    data = bytearray()
    for row in img32:
        for x in range(0, 32, 2): data.append(int(row[x]) | int(row[x + 1]) << 4)
    clut = struct.pack('<I4H', 12 + 32, 0, 0, 16, 1) + struct.pack('<16H', *(int(v) for v in pal))
    image = struct.pack('<I4H', 12 + len(data), 0, 0, 8, 32) + bytes(data)
    return struct.pack('<2I', 0x10, 8) + clut + image


def t3_pack(vram_bytes, player=0, count=T3_FRAMES):
    """T3 effect pack (TIMs in a row, count images) from the TTT1 VRAM of
    player 1 or 2."""
    idx, pal = sheet(vram_bytes, player)
    first = pal.copy()
    rest = pal & 0x7fff
    return b''.join(tim(f, first if k == 0 else rest) for k, f in enumerate(frames(idx, pal, count)))


HFX_MAGIC, HFX_VERSION, HFX_SIZE = b'HFX6', 1, 64
HFX_PALETTE_FADE = 1                             # flag: fade through the palettes, not the vertex colour


def hfx_pack(vram_bytes, player=0, count=T3_FRAMES, order=None, palette=None):
    """64 x 64 pack (F12): the TTT1 images as they are, which the runtime
    puts in upper VRAM (src/tekken3_hit_effects.c, hit_effect_64) instead of
    the 32 x 32 of the T3 pack, which stays the fallback. Little-endian:

      char[4] 'HFX6', u16 version 1, u16 images n, u16 side (64),
      u16 palettes p (1: shared; n: one per image), u16 flags
      (bit 0: fade through the palettes, the vertex colour stays at 0x80),
      u16 0; then p palettes of 16 colours; then n 4-bit images, 32 bytes
      per row (left pixel in the low nibble), 64 rows.

    TTT1: one palette, the last 10 faded by the vertex colour like T3. The
    sparks of TTT PS2 (F13) have one palette per image.
    order: the sheet's images in this order (TTT1's mist, taken from the
    smoke sheet); palette: 16 colours in place of the sheet's."""
    idx, pal = sheet(vram_bytes, player)
    if palette is not None: pal = np.frombuffer(palette, '<u2')
    order = list(range(count)) if order is None else order
    head = struct.pack('<4s6H', HFX_MAGIC, HFX_VERSION, len(order), HFX_SIZE, 1, 0, 0)
    images = b''.join((im[:, 0::2] | im[:, 1::2] << 4).astype(np.uint8).tobytes()
                      for im in (image(idx, k) for k in order))
    return head + pal.astype('<u2').tobytes() + images


def hfx_preview(pack, scale=2):
    """Contact sheet of a 64 x 64 pack (black background)."""
    magic, _, n, size, p, _, _ = struct.unpack_from('<4s6H', pack)
    pals = np.frombuffer(pack, '<u2', 16 * p, 16).reshape(p, 16)
    o = 16 + 32 * p
    out = Image.new('RGB', (n * (size + 2), size))
    for k in range(n):
        raw = np.frombuffer(pack, np.uint8, size * size // 2, o + k * size * size // 2)
        ix = np.stack([raw & 15, raw >> 4], -1).reshape(size, size)
        out.paste(Image.fromarray(rgb(pals[k if p > 1 else 0])[ix].astype(np.uint8)), (k * (size + 2), 0))
    return out.resize((out.width * scale, size * scale), Image.NEAREST)


def preview(pack, scale=4):
    """Contact sheet of the pack's images (black background, additive blend)."""
    out, o = [], 0
    while o < len(pack):
        pal = np.array(struct.unpack_from('<16H', pack, o + 20), np.uint16)
        raw = np.frombuffer(pack[o + 64:o + 64 + 512], np.uint8)
        ix = np.stack([raw & 15, raw >> 4], -1).reshape(32, 32)
        out.append(Image.fromarray(rgb(pal | 0)[ix].astype(np.uint8)))
        o += 64 + 512
    sheet_im = Image.new('RGB', (len(out) * 34, 32))
    for k, im in enumerate(out): sheet_im.paste(im, (k * 34, 0))
    return sheet_im.resize((sheet_im.width * scale, 32 * scale), Image.NEAREST)
