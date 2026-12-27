"""Glyphs of the PS1 name font (name bitmaps of the US disc), letter by letter.

The letters of a name touch: cut on the columns without dark ink (indices
1..5), then, if a name gives fewer blocks than letters, split the widest block
at its lightest column. Each name being hand-drawn, the same letter varies from
one name to another: the first one found in the order of NAMES is kept.

Indices: 1 the letter's brightest ink, 2..9 its edges (each lighter shade nearer
the outline), 10 and 11 the dark outline, 0 transparent. The outline only hugs
the ink: a glyph drawn here gets it from its ink (outlined), never as a block
the size of its cell (B254: the dark blocks behind the "-2" of JACK-2 and the
"." of P.JACK).
"""
import struct
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
NAMES = {161: 'KUMA', 129: 'XIAOYU', 73: 'PAUL', 81: 'LAW', 89: 'LEI', 97: 'KING',
         105: 'YOSHIMITSU', 113: 'NINA', 121: 'HWOARANG', 137: 'EDDY', 145: 'JIN',
         153: 'JULIA', 165: 'PANDA', 169: 'BRYAN', 177: 'HEIHACHI', 185: 'OGRE',
         193: 'MOKUJIN', 217: 'ANNA', 221: 'TIGER'}
INK, SURROUND, FADE = 1, 10, 6
# The only punctuation of the font: the period of DOCTOR B. (entry 249), on its
# columns 63..65 (the B ends on column 62).
PERIOD = (249, 63, 66)

def name_bitmap(bundle):
    off, ln = struct.unpack_from('<II', bundle, 4); sec = bundle[off:off + ln]
    fs = struct.unpack_from('<I', sec, 8)[0] + 8
    m, f, size, x, y, words, h = struct.unpack_from('<III4H', sec, fs)
    px = sec[fs + 20:fs + 8 + size]
    return Image.frombytes('L', (words * 4, h), bytes(v for c in px for v in (c & 15, c >> 4)))

def ink_components(im):
    """8-connected components of dark ink (indices 1..5), left to right."""
    W, H = im.size; px = im.load()
    ink = {(x, y) for x in range(W) for y in range(H) if 1 <= px[x, y] <= 5}
    comps = []
    while ink:
        stack = [ink.pop()]; c = set(stack)
        while stack:
            x, y = stack.pop()
            for q in ((x + i, y + j) for i in (-1, 0, 1) for j in (-1, 0, 1)):
                if q in ink: ink.discard(q); c.add(q); stack.append(q)
        comps.append(c)
    return sorted(comps, key=lambda c: min(x for x, _ in c))

def split_components(im, comps):
    """Letters that overlap in columns without touching (the foot of the A under
    the bowl of the P in PAUL): one letter per component, framed on its ink
    like a column cut; each non-empty pixel of the frame goes to the nearest
    component, those of the neighbours are erased."""
    W, H = im.size; px = im.load(); out = []
    for k, c in enumerate(comps):
        s = min(x for x, _ in c); e = max(x for x, _ in c) + 1
        g = Image.new('L', (e - s, H), SURROUND); gp = g.load()
        for x in range(s, e):
            for y in range(H):
                if px[x, y] != SURROUND and min(range(len(comps)), key=lambda j: min(
                        abs(x - a) + abs(y - b) for a, b in comps[j])) == k:
                    gp[x - s, y] = px[x, y]
        out.append((s, e, g))
    return out

def segment(im, n):
    W, H = im.size; px = im.load()
    dark = [sum(1 for y in range(H) if 1 <= px[x, y] <= 5) for x in range(W)]
    runs = []; x = 0
    while x < W:
        if not dark[x]: x += 1; continue
        s = x
        while x < W and dark[x]: x += 1
        runs.append((s, x))
    cuts = []
    while len(runs) < n:
        i = max(range(len(runs)), key=lambda k: runs[k][1] - runs[k][0])
        s, e = runs[i]
        if e - s < 6: return None
        c = min(range(s + 2, e - 2), key=lambda x: dark[x])
        runs[i:i + 1] = [(s, c), (c + 1, e)]; cuts.append(c)
    if len(runs) != n: return None
    # A forced cut through an ink component: right if two letters touch
    # (XIAOYU, HEIHACHI), wrong if each letter is a component of its own
    # (P and A of PAUL, PANDA; Y of BRYAN).
    if cuts:
        comps = ink_components(im)
        if len(comps) == n and any(min(x for x, _ in cc) < c < max(x for x, _ in cc)
                                   for c in cuts for cc in comps):
            return split_components(im, comps)
    return runs

def data_track():
    """The disc's first track, as named in the cue the setup writes into disc/
    (a Redump set keeps its own file names, a split single-file dump others):
    tools/disc_track.py."""
    import sys; sys.path.insert(0, str(ROOT / 'tools'))
    from disc_track import data_track as track
    return track(ROOT / 'disc')

def alphabet():
    import sys; sys.path.insert(0, str(ROOT / 'tools'))
    import bns_tool
    table, _, _ = bns_tool.load_us_table(ROOT / 'disc/SLUS_004.02')
    out = {}
    with bns_tool.open_bns_source(data_track()) as arc:
        for entry, text in NAMES.items():
            im = name_bitmap(arc.read_at(table[entry].offset, table[entry].size))
            runs = segment(im, len(text))
            if not runs: continue
            for ch, r in zip(text, runs):
                s, e = r[:2]
                out.setdefault(ch, (entry, s, e, r[2] if len(r) > 2 else im.crop((s, 0, e, 16))))
        entry, s, e = PERIOD
        im = name_bitmap(arc.read_at(table[entry].offset, table[entry].size))
        out['.'] = (entry, s, e, period(im.crop((s, 0, e, 16))))
    return out

def outlined(g):
    """The glyph's ink (1..9) kept, the outline on every other pixel next to it
    (8-neighbourhood), transparent elsewhere, like the letters of the disc."""
    W, H = g.size; src = g.load(); out = Image.new('L', (W, H), 0); px = out.load()
    for y in range(H):
        for x in range(W):
            if 1 <= src[x, y] <= 9: px[x, y] = src[x, y]
            elif any(0 <= x + i < W and 0 <= y + j < H and 1 <= src[x + i, y + j] <= 9
                     for i in (-1, 0, 1) for j in (-1, 0, 1)): px[x, y] = SURROUND
    return out

def period(cut):
    """The disc's period, a soft 3 x 3 dot on rows 12..14, with a column on
    each side for its outline."""
    g = Image.new('L', (cut.width + 2, 16), 0); g.paste(cut, (1, 0))
    return outlined(g)

# Glyphs missing from the font, drawn on the metrics of the E (bars at 1-2 and
# 13-14, two-pixel stem): '#' ink, '.' background.
DRAWN = {
    'Z': ["......", "######", "######", "....##", "....##", "...##.", "...##.", "..##..",
          "..##..", ".##...", ".##...", "##....", "##....", "######", "######", "......"],
    'V': ["......", "##..##", "##..##", "##..##", "##..##", "##..##", "##..##", "##..##",
          "##..##", ".####.", ".####.", ".####.", "..##..", "..##..", "..##..", "......"],
    # 5: for the name plates of more characters
    '5': [".....", "#####", "#####", "##...", "##...", "##...", "####.", "#####",
          "...##", "...##", "...##", "...##", "##.##", "#####", ".###.", "....."],
}

# Glyphs missing from the font, drawn with its shades (B254): '1'..'9' the ink
# as the letters of the disc shade it, '.' background. The 2 takes the top of the S
# (rows 1..3) and the bottom bar of the E (rows 12..14), the dash its middle bar. The F is
# the E as it is, its stem going on in place of the bottom bar.
SHADED = {
    'F': [".......", "3111111", "3111111", "3156777", "316....", "316....", "315888.", "311111.",
          "311111.", "315888.", "316....", "316....", "316....", "316....", "316....", "......."],
    '2': ["......", ".521138", "7111113", "3146412", "....811", "...9113", "...5117", "..9114.",
          "..5118.", ".9114..", ".5118..", "7114...", "3115777", "3111111", "3111111", "......."],
    '-': [".....", ".....", ".....", ".....", ".....", ".....", "78887", "31113",
          "31113", "78887", ".....", ".....", ".....", ".....", ".....", "....."],
}

def draw(ch):
    if ch in SHADED:
        rows = SHADED[ch]; g = Image.new('L', (max(map(len, rows)), 16), 0); p = g.load()
        for y, r in enumerate(rows):
            for x, c in enumerate(r):
                if c != '.': p[x, y] = int(c)
        return outlined(g)
    rows = DRAWN[ch]; g = Image.new('L', (len(rows[0]), 16), 0); p = g.load()
    for y, r in enumerate(rows):
        for x, c in enumerate(r):
            if c == '#': p[x, y] = INK
            elif 0 < y < 15 and rows[y - 1][x] == '#' and rows[y + 1][x] != '#': p[x, y] = FADE
    return outlined(g)

def name_image(text, max_width=76):
    """Bitmap 16 px high, width a multiple of 4. Letter spacing is reduced if
    the name exceeds max_width (76 px, the longest original name: YOSHIMITSU)."""
    abc = alphabet(); glyphs = []; prov = {}
    for ch in text:
        if ch == ' ': glyphs.append(None); continue          # space: width chosen below
        if ch in abc:
            e, s, t, g = abc[ch]; glyphs.append(g); prov[ch] = dict(bns_entry=e, columns=[s, t])
        elif ch in DRAWN or ch in SHADED:
            glyphs.append(draw(ch)); prov[ch] = 'drawn'
        else:
            raise ValueError(f'letter {ch!r} missing from the font and not drawn')
    for gap, margin, space in ((1, 1, 3), (0, 1, 3), (0, 0, 2), (0, 0, 1)):
        # Transparent space: a solid outline block stayed visible between
        # the words (DEVIL JIN plate).
        glyphs = [g if g is not None else Image.new('L', (space, 16), 0) for g in
                  [None if (c == ' ') else g for c, g in zip(text, glyphs)]]
        width = margin * 2 + sum(g.width for g in glyphs) + gap * (len(glyphs) - 1)
        width = (width + 3) // 4 * 4
        if width <= max_width: break
    else:
        raise ValueError(f'{text}: {width} px, more than {max_width}')
    # Outside the letters (margin, letter spacing, padding to 4): the outline
    # only next to a non-transparent pixel of a neighbouring letter,
    # transparent (0) elsewhere, like the original names; a solid background
    # drew a bar against the open edges (top of the L, of the J).
    img = Image.new('L', (width, 16), 0); x = margin; owner = [False] * width
    for c, g in zip(text, glyphs):
        img.paste(g, (x, 0)); owner[x:x + g.width] = [c != ' '] * g.width; x += g.width + gap
    px = img.load()
    for x in range(width):
        if owner[x]: continue
        for y in range(16):
            if any(0 <= n < width and owner[n] and px[n, y] for n in (x - 1, x + 1)): px[x, y] = SURROUND
    return img, prov

def sheet(path):
    abc = alphabet(); order = sorted(abc) + sorted(DRAWN) + sorted(SHADED)
    S = 8; W = sum(((abc[c][3] if c in abc else draw(c)).width) * S + 10 for c in order)
    out = Image.new('L', (W, 16 * S), 0); x = 0
    for c in order:
        g = abc[c][3] if c in abc else draw(c)
        out.paste(g.point(lambda p: min(255, p * 17)).resize((g.width * S, 16 * S), Image.Resampling.NEAREST), (x, 0))
        x += g.width * S + 10
    out.save(path); return ''.join(order)
