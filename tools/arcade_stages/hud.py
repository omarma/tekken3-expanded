"""The arcade board's finer HUD art, for the PS1 HUD's sprites (F41, 2026-11-20).

Reads from tekken3.zip the board's cells that stand for PS1 HUD sprites and
writes hud-arcade.bin for src/tekken3_arcade_hud.c. Each set (SETS) pairs a
PS1 sheet of 4-bit cells with the board's sheet of the same cells:

- font 2, the announcements (ROUND, READY?, K.O., PERFECT!, the loading
  screen's names...): PS1 24 x 40 cells (page 14, x 896, 8 a row from u 0,
  v 0), board 32 x 40 (archive 3, file 2, 8 a row); same characters in the
  same order. The board redraws V and W over that sheet (archive 5, file 0:
  64 x 40 at the V's cell), and so does this.
- the round timer's digits (text_timer_draw, also the selector's countdown):
  PS1 16 x 46 (page 14, u 16 k, v 208), board 20 x 46 (archive 1, header 2,
  file 2); 0..9, then the two halves of the infinity sign.
- font 1 (STAGE n, WINNER, CONTINUE?...): PS1 14 x 24 cells (page 13,
  6 a row from u 172, v 0), board 18 x 24 (archive 3, file 1, at VRAM
  y 128); each PS1 cell takes the board's cell of the same character from
  the board's UV table of that font (0x80178B50; '?' is the cell of every
  character the font lacks, on both).
- font 0 (the HUD's STAGE n and time, INSERT COIN, menus...): PS1 10 x 16
  cells (page 13) in four runs, '!' to '(' and ')' to '1' from u 174 on
  v 192 and 208, '2' to 'J' and 'K' to '_' from u 4 on v 224 and 240;
  board 12 x 16 (archive 3, file 0), paired by character through the
  board's UV table of that font in full height (0x80178ACC; not the 12 x 8
  one it draws in fights at 240 lines).
- the round marks (round_marks_draw): PS1 15 x 18 (page 13, u 240, v 168),
  board 20 x 18 (archive 1, header 2, file 3; file 4 is the same image);
  won and empty differ by palette only, the game's (0x7F18, 0x7F19), not
  the one the board's file carries.

- the selector's scrolling background (sel_bg_draw, the character select of
  Arcade, Time Attack, Survival, Practice and Tekken Force): ten 4-bit
  plates, PS1 48 x 64 (page x 512, y 256, u 48 k, v 0 and 64, each with its
  own CLUT on row 499), board 64 x 64 (archive 7, header 1, files 0..9, same
  order). The game draws windows of them as the background scrolls, so they
  are regions (any sprite inside), and their indices go through the board's
  palettes to the PS1's (three of them order their colours otherwise).

- the selector's banner (sel_bg_draw: PLAYER / THE KING OF IRON FIST
  TOURNAMENT 3 / SELECT, three 4-bit pieces of 110 x 32, 198 x 14 and
  112 x 30, page x 576, y 256): board 288 x 128, 8 bits (archive 7, header
  0, file 12), laid out alike at 1.35 times the width (fitted on the
  letters' bounds). Each PS1 sprite's region takes its part of the board's
  banner, in the board's colours, on one sheet (SHEETS).

- the selector's lower cabinet, striped band and edge posts
  (sel_sprite_list_draw, the one-row and two-row tables): 4-bit sprites of
  page x 512 (left half) and x 576 (right half, mirrored), one CLUT a part,
  the band and posts in two versions (unlocked roster: other texels and
  CLUTs). Board: 8-bit, archive 7, header 0: band 256 x 34 (files 4, 5),
  name bar and frame top as the screen shows them 256 x 82 (6, 7), frame
  bottom 256 x 76 (8, 9), posts 16 x 86 and 8 x 78 (0..3), right halves the
  left ones mirrored; the board's screen is the PS1's 1.39 times wider
  (256 for 184 texels), on the same lines. Each PS1 sprite takes the part
  of the board's image over the same place of the screen (INDEXED): the
  game keeps the PS1's colours, both versions' (src/tekken3_arcade_hud.c).

- the title logo (menu_screen_draw: title, mode menu, the options' blue
  background): board 512 x 480, 8 bits, one palette (archive 6, four
  128-texel bands), for the PS1's 368 x 480 in six blocks; the game remaps
  it to each block's palette (src/tekken3_arcade_hud.c).
- the loading screen's background (loading_bg_draw: the red lightning behind
  the fighters and VS): board 256 x 240, 8 bits (archive 17, file 0), for the
  PS1's 192 x 224 in 42 4-bit cells of 16 colours, drawn as a 6 x 7 grid of
  quads each showing texels 32 k .. 32 k + 31 of its cell (bg_copies). The
  game draws it with the board's colours (src/tekken3_arcade_hud.c).

    'T3AH', u16 version, u8 set count
    per set: u8 PS1 texture page, PS1 w, h, board w, h, count, flags
             (1: region, the PS1 sprites show windows of the cell;
              2: each cell carries the board's palette, for the PS1 CLUT's;
              4: the selector's alone, in VRAM on the character select only;
              8: not drawn on the character select, out of VRAM there)
    per cell: u8 PS1 u, v; with flag 2, u16 PS1 CLUT word and the board's 16
              colours (u16); board w x h palette indices (one a byte)
    'LOGO', u16 w, h, 256 x u16 palette, w x h u8 indices
    'VSBG', u16 wa, wb, h, 256 x u16 palette, h x (wa + wb) u8 indices: the
            copies for the quads of columns 1-5 and of column 6
    'VSBN', u8 count, the palette indices of the board's purple band (BAND):
            the game tints them with the PS1 band's colour of the mode
    'SELS', u8 sheet count; per sheet: u16 w, h, u8 region count; per
            region: u8 PS1 page, u, v, w, h, u16 sheet x, y, w, h; then the
            sheet's w x h 15-bit texels (0: transparent). The character
            select's own art (SHEETS), drawn by any PS1 sprite inside a region.
    'SELI', u8 sheet count; per sheet: the same, but w x h u8 board palette
            indices: the game maps each region's to the PS1 indices at the
            same places and draws it through the PS1 sprites' own CLUTs
            (INDEXED).

The cells keep their 4-bit indices and are drawn with the PS1 sprite's own
palette, whatever it is: both machines order the palettes' colours alike
(but for the sets with flag 2, which the game maps colour by colour).

    python tools/arcade_stages/hud.py --tekken3 tekken3.zip --out DIR [--board PNG --vram NPY]
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'ttt1'), str(HERE.parent)]

VERSION = 7
REGION, BOARD_PALETTE, SELECTOR, NOT_SELECTOR = 1, 2, 4, 8
# The PS1 loading background's quads (loading_bg_draw): screen x of the 6
# columns' edges (loading_bg_col_table), y of the 7 rows' (from 20, 64 apart).
BG_X = (0, 69, 137, 206, 274, 343, 411)
BG_Y = tuple(20 + 64 * j for j in range(8))
# The PS1's texture against the board's background (fitted on the two images,
# texel centres): board x = 1.4875 u, board y = v + 10.
BG_SCALE_X, BG_TOP = 1.4875, 10
FILE = 'hud-arcade.bin'
# sheet: (archive, header, file); ps1: page, cell w, h, origin u, v; board: cell w, h;
# per_row: cells a row on both sheets; count; patches: [((archive, header, file), x, y)];
# chars, table, table_v: the board's cell of each PS1 cell (chars in PS1 order) read from
# the board's UV table at `table` (u16 a character code, v from table_v on the sheet)
# instead of the same place on its grid; runs: [(u, v, chars)], the PS1 cells' places
# when they are not on one grid; tiles: [((archive, header, file), PS1 u, v, CLUT word)], one
# board image a cell (with its palette); flags: REGION, BOARD_PALETTE, SELECTOR, NOT_SELECTOR.
# The character select (state09_arcade_select) prints fonts 0 and 1 and the timer's digits
# alone: font 2 and the round marks leave it room.
SETS = [
    dict(name='font 2', sheet=(3, 0, 2), page=14, ps1=(24, 40, 0, 0), board=(32, 40), per_row=8, flags=NOT_SELECTOR,
         count=len('ABCDEFGHIJKLMNOPQRSTUVWXYZ!?.\'123456789-'), patches=[((5, 0, 0), 160, 80)]),
    dict(name='timer digits', sheet=(1, 2, 2), page=14, ps1=(16, 46, 0, 208), board=(20, 46), per_row=12,
         count=12, patches=[]),
    dict(name='font 1', sheet=(3, 0, 1), page=13, ps1=(14, 24, 172, 0), board=(18, 24), per_row=6,
         chars='123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ!?.,-:\'"<=', table=0x80178B50, table_v=128, patches=[]),
    dict(name='font 0', sheet=(3, 0, 0), page=13, ps1=(10, 16, 0, 0), board=(12, 16), per_row=1,
         runs=[(174, 192, '!"#$%&\'('), (174, 208, ')*+,-./1'), (4, 224, '23456789:;<=>?@ABCDEFGHIJ'),
               (4, 240, 'KLMNOPQRSTUVWXYZ[\\]^_')], table=0x80178ACC, table_v=0, patches=[]),
    dict(name='round marks', sheet=(1, 2, 3), page=13, ps1=(15, 18, 240, 168), board=(20, 18), per_row=1,
         count=1, patches=[], flags=NOT_SELECTOR),
    dict(name='selector background', page=8 | 16, ps1=(48, 64, 0, 0), board=(64, 64), flags=REGION | BOARD_PALETTE | SELECTOR,
         tiles=[((7, 1, k), 48 * (k % 5), 64 * (k // 5), 499 << 6 | (512 + 16 * k) // 16) for k in range(10)]),
]


# The character select's sheets: (archive, header, file) of a board 8-bit image,
# sheet w, h, and its regions: (PS1 page, u, v, w, h), (board x, y, w, h) -> sheet x, y.
# The banner's parts (board x = 1.35 PS1 x + 9.5, y = PS1 y + 18): PLAYER, SELECT,
# and THE KING OF IRON FIST TOURNAMENT 3 in the game's two sprites (u 8..128, 128..206).
# In three sheets: the 14-line ones fit the gap under the selector's HD tiles.
SHEETS = [
    dict(name='selector banner', image=(7, 0, 12), size=(152, 66), regions=[
        ((0x19, 52, 18, 110, 32), (69, 18, 148, 33), (0, 0)),
        ((0x19, 52, 80, 112, 30), (68, 78, 152, 33), (0, 33))]),
    dict(name='selector banner line 1', image=(7, 0, 12), size=(161, 14), regions=[
        ((0x19, 8, 58, 120, 14), (10, 58, 161, 14), (0, 0))]),
    dict(name='selector banner line 2', image=(7, 0, 12), size=(105, 14), regions=[
        ((0x19, 128, 58, 78, 14), (171, 58, 105, 14), (0, 0))]),
]


CAB = 256 / 184                        # the board's cabinet texels for the PS1's
# The cabinet's PS1 sprites (sel_sprites_one_row_table; the two-row table draws the
# same texels lower, but for the band at v 205 and the posts at u 224, 240):
# (PS1 page, u, v, w, h, screen x, y) and (board file, its screen x, y, scale).
_L, _R = 8, 9                          # PS1 pages x 512, x 576 (4-bit, y 0)
_TOP = dict(l=((7, 0, 6), 0, 320), r=((7, 0, 7), 184, 320))      # name bar + frame top, y 320..402
_BOT = dict(l=((7, 0, 8), 0, 404), r=((7, 0, 9), 184, 404))      # frame bottom, y 404..480
_BAND = dict(l=((7, 0, 4), 0, 322), r=((7, 0, 5), 184, 322))     # striped band, y 322..356
# (u, v, w, h, screen x, y, board image): the left half's, then the right half's (mirrored)
_CABINET = dict(
    l=[(0, 0, 144, 31, 23, 320, _TOP), (0, 31, 24, 62, 0, 340, _TOP), (24, 47, 160, 8, 24, 356, _TOP),
       (0, 95, 12, 76, 0, 404, _BOT), (12, 131, 172, 40, 12, 440, _BOT),
       (0, 171, 184, 34, 0, 322, _BAND), (0, 205, 184, 34, 0, 322, _BAND)],
    r=[(0, 0, 144, 31, 199, 320, _TOP), (160, 31, 24, 62, 344, 340, _TOP), (0, 47, 160, 8, 184, 356, _TOP),
       (172, 95, 12, 76, 356, 404, _BOT), (0, 131, 172, 40, 184, 440, _BOT),
       (0, 171, 184, 34, 184, 322, _BAND), (0, 205, 184, 34, 184, 322, _BAND)])
# the posts at the screen's edges: u 192 / 208 (one row), 224 / 240 (two rows)
_POSTS = dict(l=(((7, 0, 0), 0), ((7, 0, 2), 0)), r=(((7, 0, 1), 356), ((7, 0, 3), 362)))
INDEXED = []
for side, page in (('l', _L), ('r', _R)):
    INDEXED += [((page, u, v, w, h, x, y), img[side], CAB) for u, v, w, h, x, y, img in _CABINET[side]]
    (post, px), (low, lx) = _POSTS[side]
    for u in (192, 224):
        INDEXED += [((page, u, 0, 12, 86, px, 0), (post, px, 0), 16 / 12),
                    ((page, u + 16, 0, 6, 78, lx, 244), (low, lx, 244), 8 / 6)]
# The cursors (sel_cursors_draw), each in two 18-texel halves side by side, page x 576,
# y 256, v 128 (CLUT 0x7CA0 1P, 0x7CA1 2P, 0x7CA9 once chosen): 76 high on one row (1P
# u 0, 2P u 40), 62 on two (u 120, u 160); board 48 x 76 / 48 x 62 (files 19..22), 4-bit.
# Their 1P / 2P / CPU labels (page x 896, u 216, 236, 196) keep the PS1's letters (a design
# choice, 2026-11-21; the board's: 24 x 16, files 23, 24). (PS1 page, u, v, w, h), (board
# file, x, y, w, h).
CURSORS = []
for u, f, h in ((0, 19, 76), (40, 20, 76), (120, 21, 62), (160, 22, 62)):
    CURSORS += [((0x19, u, 128, 18, h), ((7, 0, f), 0, 0, 24, h)),
                ((0x19, u + 18, 128, 18, h), ((7, 0, f), 24, 0, 24, h))]


def _image8(arcade, where):
    import numpy as np
    import recon
    k, header, i = where
    a, n = arcade.archive(k)[header][1][i]
    d = arcade.rom(a, n)
    t = (recon.tims(d) or recon.tims(recon.ttt1.lz(d, 0)))[0]
    if t['bpp'] == 4:
        return _indices(t)
    assert t['bpp'] == 8
    x, y, w, h, data = t['image']
    return np.frombuffer(data[:w * h * 2], np.uint8).reshape(h, w * 2)


# The selector's HD tiles and portraits leave the upper half's lines 884..1023 (x 384 on)
# and 744..767 about free on that screen: the sheets keep under 136 lines, and the parts
# no higher than 24 go to sheets of 24 lines, for the narrow gap.
SHEET_MAX_H, FLAT_H = 136, 24


def indexed_sheets(arcade):
    """[(sheet u8[h, w] board indices, [(PS1 page, u, v, w, h, sheet x, y, w, h)])]: each
    cabinet sprite's part of the board's images, packed in shelves on 256-texel sheets
    at most SHEET_MAX_H high."""
    import numpy as np
    parts = []
    for (page, u, v, w, h, sx, sy), (where, ox, oy), scale in INDEXED:
        img = _image8(arcade, where)
        x0, x1 = round((sx - ox) * scale), round((sx + w - ox) * scale)
        y0 = sy - oy
        x0, x1 = max(x0, 0), min(x1, img.shape[1])
        assert 0 <= y0 and y0 + h <= img.shape[0] and x1 > x0, (where, sx, sy)
        parts.append(((page, u, v, w, h), img[y0:y0 + h, x0:x1]))
    for key, (where, bx, by, bw, bh) in CURSORS:
        img = _image8(arcade, where)
        assert by + bh <= img.shape[0] and bx + bw <= img.shape[1], where
        parts.append((key, img[by:by + bh, bx:bx + bw]))
    def pack(parts, max_h):
        out, cur, regs, shelf_y, shelf_h, x = [], [], [], 0, 0, 0
        for key, crop in sorted(parts, key=lambda p: -p[1].shape[0]):
            ch, cw = crop.shape
            if x + cw > 256:
                shelf_y += shelf_h; x = shelf_h = 0
            if shelf_y + ch > max_h:
                out.append((cur, regs)); cur, regs, shelf_y, shelf_h, x = [], [], 0, 0, 0
            cur.append((x, shelf_y, crop)); regs.append(key + (x, shelf_y, cw, ch))
            x += (cw + 3) // 4 * 4; shelf_h = max(shelf_h, ch)
        if cur: out.append((cur, regs))
        return out
    out = pack([q for q in parts if q[1].shape[0] > FLAT_H], SHEET_MAX_H) +         pack([q for q in parts if q[1].shape[0] <= FLAT_H], FLAT_H)
    sheets = []
    for cur, regs in out:
        h = max(y + c.shape[0] for x, y, c in cur)
        w = min(256, max(x + c.shape[1] for x, y, c in cur) + 3) // 4 * 4
        s = np.zeros((h, w), np.uint8)
        for x, y, c in cur: s[y:y + c.shape[0], x:x + c.shape[1]] = c
        sheets.append((s, regs))
    return sheets


def sheets(arcade):
    """[(sheet, u16[h, w] texels, [(PS1 page, u, v, w, h, sheet x, y, w, h)])]."""
    import numpy as np
    import recon
    out = []
    for s in SHEETS:
        k, header, i = s['image']
        a, n = arcade.archive(k)[header][1][i]
        d = arcade.rom(a, n)
        t = (recon.tims(d) or recon.tims(recon.ttt1.lz(d, 0)))[0]
        assert t['bpp'] == 8
        x, y, w, h, data = t['image']
        idx = np.frombuffer(data[:w * h * 2], np.uint8).reshape(h, w * 2)
        pal = np.frombuffer(t['clut'][4][:512], '<u2').copy()
        col = np.where(pal == 0, 0x8000, pal).astype(np.uint16)     # black, not transparent
        col[0] = 0                                                  # index 0: transparent
        img = col[idx]
        sw, sh = s['size']
        sheet = np.zeros((sh, sw), np.uint16)
        regs = []
        for (page, u, v, pw, ph), (bx, by, bw, bh), (sx, sy) in s['regions']:
            assert sx + bw <= sw and sy + bh <= sh and bx + bw <= img.shape[1] and by + bh <= img.shape[0]
            sheet[sy:sy + bh, sx:sx + bw] = img[by:by + bh, bx:bx + bw]
            regs.append((page, u, v, pw, ph, sx, sy, bw, bh))
        out.append((s, sheet, regs))
    return out


def _indices(t):
    import numpy as np
    x, y, w, h, data = t['image']
    b = np.frombuffer(data[:w * h * 2], np.uint8)
    pix = np.zeros(len(b) * 2, np.uint8)
    pix[0::2] = b & 15
    pix[1::2] = b >> 4
    return pix.reshape(h, w * 4)


def _tim4(arcade, where):
    import recon
    k, header, i = where
    a, n = arcade.archive(k)[header][1][i]
    d = arcade.rom(a, n)
    t = recon.tims(d) or recon.tims(recon.ttt1.lz(d, 0))
    assert t and t[0]['bpp'] == 4, f'archive {k} header {header} file {i}: no 4-bit image'
    return t[0]


def _sheet(arcade, where):
    return _indices(_tim4(arcade, where))


def cells(arcade):
    """[(set, [(PS1 u, v, board indices, (CLUT word, board palette) or None)])]."""
    import numpy as np
    import recon
    out = []
    for s in SETS:
        w, h, u0, v0 = s['ps1']
        aw, ah = s['board']
        if 'tiles' in s:
            cs = []
            for where, u, v, clut in s['tiles']:
                t = _tim4(arcade, where)
                idx = _indices(t)
                assert idx.shape == (ah, aw), (where, idx.shape)
                cs.append((u, v, idx, (clut, np.frombuffer(t['clut'][4][:32], '<u2'))))
            out.append((s, cs))
            continue
        sheet = _sheet(arcade, s['sheet']).copy()
        for where, px, py in s['patches']:
            patch = _sheet(arcade, where)
            sheet[py:py + patch.shape[0], px:px + patch.shape[1]] = patch
        if 'runs' in s:
            places = [(u + w * k, v, ch) for u, v, run in s['runs'] for k, ch in enumerate(run)]
        else:
            n = len(s['chars']) if 'chars' in s else s['count']
            places = [(u0 + w * (k % s['per_row']), v0 + h * (k // s['per_row']), s['chars'][k] if 'chars' in s else None)
                      for k in range(n)]
        cs = []
        for k, (pu, pv, ch) in enumerate(places):
            if 'table' in s:
                uv = struct.unpack_from('<H', arcade.program, s['table'] + 2 * ord(ch) - recon.BASE)[0]
                bu, bv = uv & 255, (uv >> 8) - s['table_v']
            else:
                bu, bv = aw * (k % s['per_row']), ah * (k // s['per_row'])
            cs.append((pu, pv, sheet[bv:bv + ah, bu:bu + aw], None))
        out.append((s, cs))
    return out


def image8(arcade, k, files=None):
    """(palette u16[256], indices u8[h, w]) of archive k's 8-bit image (its files side by side)."""
    import numpy as np
    import recon
    bands, pal = [], None
    for a, n in (arcade.archive(k)[0][1] if files is None else [arcade.archive(k)[0][1][i] for i in files]):
        d = arcade.rom(a, n)
        t = (recon.tims(d) or recon.tims(recon.ttt1.lz(d, 0)))[0]
        x, y, w, h, data = t['image']
        assert t['bpp'] == 8
        bands.append(np.frombuffer(data[:w * h * 2], np.uint8).reshape(h, w * 2))
        if pal is None: pal = np.frombuffer(t['clut'][4][:512], '<u2')
    return pal, np.concatenate(bands, 1)


# The board's VS background carries its own band behind STAGE n (rows 18..35, x 0..121,
# purple with a fade): the PS1 draws its band over it in the mode's colour (purple in
# Arcade, red in VS, orange-red in Team Battle...; loading_panel_color_table).
BAND_ROWS = (0, 45)


def band_indices(pal, bg):
    """The palette indices of the board's band: purple, in its rows and nowhere else."""
    import numpy as np
    c = pal.astype(np.int32)
    r, g, b = c & 31, c >> 5 & 31, c >> 10 & 31
    purple = (b > g + 3) & (r > g)
    rows = bg[BAND_ROWS[0]:BAND_ROWS[1]]
    inside = set(rows[purple[rows]].tolist())
    outside = set(np.concatenate([bg[:BAND_ROWS[0]].ravel(), bg[BAND_ROWS[1]:].ravel()]).tolist())
    return sorted(i for i in inside if i not in outside)


def bg_copies(pal, bg):
    """The two copies of the board's background the PS1's quads draw from:
    for columns 1-5 (u 0..160) and column 6 (u 160..192), v 0..224. A quad
    shows texels 32 k .. 32 k + 31 of its cell: each copy texel takes the
    board's texel the screen shows there, so the cells join without the
    texel the PS1 drops at each seam; at about one board texel a copy texel.
    Returns (wa, wb, h, indices)."""
    import numpy as np
    xc = [(BG_X[k] + BG_X[k + 1]) / 2 for k in range(6)]
    a, b = np.polyfit(xc, [BG_SCALE_X * (32 * k + 15.5) for k in range(6)], 1)
    yc = [(BG_Y[j] + BG_Y[j + 1]) / 2 for j in range(7)]
    c, d = np.polyfit(yc, [32 * j + 15.5 + BG_TOP for j in range(7)], 1)
    wa = round(a * (BG_X[5] - BG_X[0]) * 32 / 31)
    wb = round(a * (BG_X[6] - BG_X[5]) * 32 / 31)
    h = round(c * (BG_Y[7] - BG_Y[0]) * 32 / 31)

    def column(i, cells, k0, w):
        u = (i + 0.5) * 32 * cells / w
        k = min(int(u // 32), cells - 1)
        t = min((u - 32 * k) / 31, 1.0)
        x = BG_X[k0 + k] + t * (BG_X[k0 + k + 1] - BG_X[k0 + k])
        return min(max(int(a * x + b), 0), bg.shape[1] - 1)

    def row(r):
        v = (r + 0.5) * 224 / h
        j = min(int(v // 32), 6)
        t = min((v - 32 * j) / 31, 1.0)
        return min(max(int(c * (BG_Y[j] + t * 64) + d), 0), bg.shape[0] - 1)

    cols = [column(i, 5, 0, wa) for i in range(wa)] + [column(i, 1, 5, wb) for i in range(wb)]
    rows = [row(r) for r in range(h)]
    return wa, wb, h, bg[np.ix_(rows, cols)]


def write(arcade, out: Path, say=print):
    sets = cells(arcade)
    b = bytearray(b'T3AH' + struct.pack('<HB', VERSION, len(sets)))
    for s, cs in sets:
        w, h = s['ps1'][:2]
        aw, ah = s['board']
        flags = s.get('flags', 0)
        b += struct.pack('<7B', s['page'], w, h, aw, ah, len(cs), flags)
        for u, v, idx, pal in cs:
            assert idx.shape == (ah, aw)
            b += struct.pack('<BB', u, v)
            if flags & BOARD_PALETTE:
                b += struct.pack('<H', pal[0]) + pal[1].astype('<u2').tobytes()
            b += idx.astype('u1').tobytes()
    pal, img = image8(arcade, 6)
    b += b'LOGO' + struct.pack('<HH', img.shape[1], img.shape[0]) + pal.astype('<u2').tobytes() + img.tobytes()
    bpal, bg = image8(arcade, 17, [0])
    wa, wb, bh, copies = bg_copies(bpal, bg)
    b += b'VSBG' + struct.pack('<HHH', wa, wb, bh) + bpal.astype('<u2').tobytes() + copies.astype('u1').tobytes()
    band = band_indices(bpal, bg)
    b += b'VSBN' + struct.pack('<B', len(band)) + bytes(band)
    sh = sheets(arcade)
    b += b'SELS' + struct.pack('<B', len(sh))
    for s, sheet, regs in sh:
        b += struct.pack('<HHB', sheet.shape[1], sheet.shape[0], len(regs))
        for r in regs:
            b += struct.pack('<5B4H', *r)
        b += sheet.astype('<u2').tobytes()
    ix = indexed_sheets(arcade)
    b += b'SELI' + struct.pack('<B', len(ix))
    for sheet, regs in ix:
        b += struct.pack('<HHB', sheet.shape[1], sheet.shape[0], len(regs))
        for r in regs:
            b += struct.pack('<5B4H', *r)
        b += sheet.astype('u1').tobytes()
    (out / FILE).write_bytes(bytes(b))
    say(f'selector cabinet: {sum(len(r) for _, r in ix)} regions on {len(ix)} sheets ' +
        ', '.join(f'{s.shape[1]} x {s.shape[0]}' for s, _ in ix))
    say('arcade HUD: ' + ', '.join(f"{s['name']} ({len(cs)} cells)" for s, cs in sets) +
        f', title logo {img.shape[1]} x {img.shape[0]}, loading background {bg.shape[1]} x {bg.shape[0]}, ' +
        ', '.join(f"{s['name']} ({len(r)} regions)" for s, _, r in sh))


def board(arcade, vram, path: Path, clut=(256 + 16, 506)):
    """Check: each PS1 cell beside the board's at the same screen size, through the CLUT at (x, y)."""
    import numpy as np
    from PIL import Image
    V = np.load(vram)
    rgb = lambda c: np.stack([(c & 31) << 3, (c >> 5 & 31) << 3, (c >> 10 & 31) << 3], -1).astype(np.uint8)
    pal = V[clut[1], clut[0]:clut[0] + 16].astype(np.uint32)
    z, rows = 3, []
    for s, cs in cells(arcade):
        if 'tiles' in s: continue             # their own palettes
        w, h = s['ps1'][:2]
        px, py = (s['page'] & 15) * 64, (s['page'] >> 4 & 1) * 256
        blk = V[py:py + 256, px:px + 64].astype(np.uint32)
        ps1 = np.zeros((256, 256), np.uint8)
        for k in range(4): ps1[:, k::4] = (blk >> (4 * k)) & 15
        for u, v, idx, _ in cs:
            a = Image.fromarray(rgb(pal[ps1[v:v + h, u:u + w]])).resize((w * z, h * z), Image.NEAREST)
            g = Image.fromarray(rgb(pal[idx])).resize((w * z, h * z), Image.NEAREST)
            rows.append((a, g))
    cw = max(a.width for a, _ in rows); ch = max(a.height for a, _ in rows)
    img = Image.new('RGB', (8 * (2 * cw + 3 * z), ((len(rows) + 7) // 8) * (ch + z)), (40, 40, 48))
    for n, (a, g) in enumerate(rows):
        x, y = (n % 8) * (2 * cw + 3 * z), (n // 8) * (ch + z)
        img.paste(a, (x, y)); img.paste(g, (x + cw, y))
    img.save(path)


def main(argv=None):
    import recon
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--tekken3', type=Path, required=True)
    ap.add_argument('--out', type=Path)
    ap.add_argument('--board', type=Path)
    ap.add_argument('--vram', type=Path, help='a fight VRAM (.npy, 512 x 1024) for --board')
    a = ap.parse_args(argv)
    arcade = recon.Arcade(a.tekken3)
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        write(arcade, a.out)
    if a.board:
        board(arcade, a.vram, a.board)
    return 0


if __name__ == '__main__':
    sys.exit(main())
