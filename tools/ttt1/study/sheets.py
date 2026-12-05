#!/usr/bin/env python3
"""Sheets of the TTT1 model study -> <data>/out/sheets/.

    python tools/ttt1/study/sheets.py roster        every costume, from the front, by family
    python tools/ttt1/study/sheets.py pieces        piece map and wireframe (reference fighters)
    python tools/ttt1/study/sheets.py <other>       see COMMANDS at the end of the file
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corpus as C, draw as D

OUT = C.OUT / 'sheets'
WITNESS = (88, 64, 84, 46, 76, 92, 104, 66)      # Jin, Kazuya, Xiaoyu, Jun, King, Kuma, Gun Jack, Devil


def by_slot(slot):
    return next(c for c in C.costumes() if c['slot'] == slot)


def body(c, size, yaw=0, mode='tex', scale=None, wire=False):
    M = C.Model(c); polys, geo, W = M.geometry()
    s, ctr = D.fit(polys, size, yaw=yaw)
    if scale: s = min(s, scale)
    if mode == 'tex':
        return D.render(polys, size, s, ctr, yaw=yaw, pages=D.pages_of(M, polys), wire=wire)
    col = {'parts': lambda p: D.PART_COLOUR[C.BODY[p['row']][0]],
           'rows': lambda p: D.PALETTE[p['row'] % len(D.PALETTE)],
           'fam': lambda p: ((235, 235, 235), (235, 235, 235), (250, 170, 60), (250, 170, 60))[p['fam']],
           'grey': lambda p: (200, 200, 205)}[mode]
    return D.render(polys, size, s, ctr, yaw=yaw, colour=col, shade=True, wire=wire)


def roster():
    cell = (230, 340)
    groups = defaultdict(list)
    for c in C.costumes(): groups[c['kind']].append(c)
    for kind, cs in groups.items():
        cells = [(body(c, cell), f"{c['name'].title()} v{c['variant']} · {c['slot']}") for c in cs]
        D.sheet(cells, 8, cell, f'TTT1 : {kind} ({len(cs)} costumes) ; variant v, slot').save(
            OUT / f"roster-{kind.replace(' / ', '-').replace(' ', '-')}.png")
        print(kind, len(cs), flush=True)


def pieces():
    cell = (300, 440); cells = []
    for slot in WITNESS:
        c = by_slot(slot)
        for yaw, mode, lab in ((0, 'tex', 'texture'), (0, 'parts', 'parts (bones)'), (180, 'parts', 'parts, from behind'),
                               (0, 'fam', 'white = flat, orange = gradient')):
            cells.append((body(c, cell, yaw, mode, wire=mode != 'tex'), f"{c['name'].title()} {c['slot']} · {lab}"))
        print(c['name'], flush=True)
    D.sheet(cells, 4, cell, 'Pieces and polygons (witnesses)').save(OUT / 'pieces-witnesses.png')


# --- close-ups: polygons brought into a bone's frame ---------------------------------------------
# Head: x = towards the front of the face, z = up. Hand: x = along the fingers.
HEAD_FRONT = np.array([[0, 1, 0], [0, 0, -1], [-1, 0, 0]], float)
HEAD_SIDE = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float)
HAND_BACK = {16: np.array([[0, 0, -1], [-1, 0, 0], [0, 1, 0]], float), 20: np.array([[0, 0, 1], [-1, 0, 0], [0, -1, 0]], float)}
HAND_PALM = {16: HAND_BACK[20], 20: HAND_BACK[16]}
HAND_EDGE = np.array([[0, 1, 0], [-1, 0, 0], [0, 0, 1]], float)


def local(polys, W, ref, rows, B):
    R, T = W[ref]; out = []
    for p in polys:
        if p['row'] in rows and None not in p['P']:
            q = dict(p); q['P'] = [(B @ ((np.array(x) - T) @ R)).tolist() for x in p['P']]; out.append(q)
    return out


def first_costumes():
    """The first costume of each name (characters.csv order)."""
    seen, out = set(), []
    for c in C.costumes():
        if c['name'] not in seen: seen.add(c['name']); out.append(c)
    return out


def face_cells(c, cell):
    """[head from the front, displayed image, expressions 1..5] for a costume, or None without an animated face."""
    from collections import Counter
    f = C.face(c['slot'])
    if not f: return None
    M = C.Model(c); polys, geo, W = M.geometry(); pages = D.pages_of(M, polys)
    h = local(polys, W, 21, head_rows(M), HEAD_FRONT); s, ctr = D.fit(local(polys, W, 21, (21, 22, 23), HEAD_FRONT), cell)
    cells = [(D.render(h, cell, s, ctr, pages=pages, ss=2), f"{c['name'].title()} · {c['slot']}")]
    x, y = f['shown']; w, hh = f['size']
    inside = [p for p in polys if all(x <= C.vram_xy(p['mat'], u)[0] <= x + w and y <= C.vram_xy(p['mat'], u)[1] <= y + hh for u in p['uv'])]
    mat = Counter(p['mat'] for p in inside).most_common(1)[0][0]; mode = (mat >> 23) & 3
    role = lambda k: ', '.join(n for n, v in (('blink', f['blink']), ('0x800', f['flag']), ('attr. 4', f['attr'])) if v == k)
    for k, a in enumerate([f['shown']] + f['alt']):
        if a is None: cells.append((None, '')); continue
        im = C.region(M, a[0], a[1], w, hh, mode, mat & 0xffff)
        z = min(cell[0] // im.width, cell[1] // im.height)
        cells.append((im.resize((im.width * z, im.height * z), Image.NEAREST),
                      'rest (shown)' if k == 0 else f'{k} {role(k)}'.strip()))
    return cells


def faces():
    cell = (200, 200); rows = [r for r in (face_cells(c, cell) for c in first_costumes()) if r]
    for part in range(0, len(rows), 10):
        cells = [x for r in rows[part:part + 10] for x in r]
        D.sheet(cells, 7, cell, "Faces: rest image and expressions by number (blink, 0x800 and attr. 4 = moves)").save(
            OUT / f'faces-{part // 10 + 1}.png')
    print(len(rows), 'characters with an animated face')


def hand_views(c, r, variants, views, cell, zoom=0.8, wire=True):
    M = C.Model(c); cells = []
    base, _, W = M.geometry(variants={16: 0, 20: 0}); pages = D.pages_of(M, base)
    s, ctr = D.fit(local(base, W, r, (r,), HAND_BACK[r]), cell); s *= zoom
    for name, B in views:
        for k in variants:
            polys, _, W = M.geometry(variants={16: k, 20: k})
            cells.append((D.render(local(polys, W, r, (r,), B), cell, s, ctr, pages=pages, wire=wire, ss=2), f'{name} · pose {k}'))
    return cells


def _pair(a, b, cell):
    """Two views side by side in a cell twice as wide as one view."""
    im = Image.new('RGBA', cell)
    im.paste(a, (0, 0)); im.paste(b, (cell[0] // 2, 0))
    return im


def hands():
    cell = (190, 230); big = (380, 230)
    # 1. the hand closing (Jin), poses 0..16
    c = by_slot(88)
    cells = hand_views(c, 16, range(0, 17, 2), (('back', HAND_BACK[16]), ('palm', HAND_PALM[16]), ('edge', HAND_EDGE)), cell)
    D.sheet(cells, 9, cell, 'Hand of Jin (row 16): 17 stored poses, from the open hand (0) to the fist (16); every other one').save(OUT / 'hands-closing.png')
    # 2. special poses (beyond 16)
    cells = []
    for c in first_costumes():
        n = len(C.Model(c).positions(16))
        if n > 17:
            v = hand_views(c, 16, range(17, n), (('palm', HAND_PALM[16]),), cell, zoom=0.7)
            v2 = hand_views(c, 16, range(17, n), (('back', HAND_BACK[16]),), cell, zoom=0.7)
            for (a, la), (b, lb) in zip(v, v2):
                cells.append((_pair(a, b, big), f"{c['name'].title()} {la.split('· ')[1]} (palm, back)"))
    D.sheet(cells, 4, big, 'Special hand poses (number > 16), palm and back').save(OUT / 'hands-special.png')
    # 3. one hand type per character: open and closed
    cells = []
    for c in first_costumes():
        M = C.Model(c)
        for r in (16, 20):
            n = len(M.positions(r)); fam = [len(f) for f in M.polys_raw(r)]
            if not sum(fam): continue
            if n >= 17:
                v = hand_views(c, r, (0, 16), (('back', HAND_BACK[r]),), cell, zoom=0.7)
                cells.append((_pair(v[0][0], v[1][0], big), f"{c['name'].title()} {'right' if r == 16 else 'left'} · {sum(fam)} poly · {n} poses"))
            else:
                polys, _, W = M.geometry()
                h = local(polys, W, r, (r,), HAND_BACK[r])
                if not h: continue
                s, ctr = D.fit(h, big)
                cells.append((D.render(h, big, s * 0.7, ctr, pages=D.pages_of(M, polys), wire=True, ss=2),
                              f"{c['name'].title()} {'right' if r == 16 else 'left'} · {sum(fam)} poly · fixed"))
    for part in range(0, len(cells), 30):
        D.sheet(cells[part:part + 30], 5, big, 'Hands (first costume): open and closed, or fixed piece').save(OUT / f'hands-all-{part // 30 + 1}.png')


def handzoom():
    """Close-up of a bare hand (Lei): separate fingers, three phalanges, triangular section."""
    c = by_slot(74); cell = (520, 620); cells = []
    tip = np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]], float)
    for k in (0, 8):
        for name, B in (('back', HAND_BACK[16]), ('palm', HAND_PALM[16]), ('edge', HAND_EDGE), ('fingertip view', tip)):
            cells += hand_views(c, 16, (k,), ((name, B),), cell, zoom=0.95)
    D.sheet(cells, 4, cell, 'Right hand of Lei (row 16), poses 0 and 8: 4 fingers of 3 phalanges, thumb of 2, triangular section').save(OUT / 'hands-large-plan.png')


def head_rows(M):
    """Head rows (21..23) and accessory bones attached to the head, directly or through a chain."""
    part_row = lambda p: {0: 0, 1: 1, 2: 4}.get(p, p + 4 if p <= 17 else p + 6)
    def root(r, depth=0):
        if r < 24 or depth > 6: return r
        return root(part_row(M.rows[r][6] & 0xff), depth + 1)
    return (21, 22, 23) + tuple(r for r in range(24, M.n) if M.active(r) and root(r) == 21)


ZONE = dict(face=(240, 130, 180), col=(70, 200, 210), rest=(175, 175, 180), accessory=(240, 200, 70))


def head_zones(M, polys):
    """id(polygon) -> zone: face = face (reads the face image), col = collar (a vertex depends on a bone other
    than the head), accessory = accessory (accessory bone attached to the head), rest = rest (skull, hair, ears, nape)."""
    inf = M.influences(); f = C.face(M.c['slot']); out = {}
    for p in polys:
        r = p['row']
        if r >= 24: out[id(p)] = 'accessory'; continue
        if r not in (21, 22, 23): continue
        I = [inf[r][s] for s in p['slots']]
        if f:
            x, y = f['shown']; w, hh = f['size']
            if all(x <= C.vram_xy(p['mat'], u)[0] <= x + w and y <= C.vram_xy(p['mat'], u)[1] <= y + hh for u in p['uv']):
                out[id(p)] = 'face'; continue
        out[id(p)] = 'rest' if None not in I and all(set(i) == {21} for i in I) else 'col'
    return out


def heads():
    cell = (190, 215); cells = []
    rowcol = {21: (120, 130, 250), 22: (250, 150, 70), 23: (110, 210, 110)}
    for c in first_costumes():
        M = C.Model(c); polys, geo, W = M.geometry(); pages = D.pages_of(M, polys); rows = head_rows(M)
        zone = head_zones(M, polys)
        hf = local(polys, W, 21, rows, HEAD_FRONT); hs = local(polys, W, 21, rows, HEAD_SIDE)
        if not hf: continue
        # local() copies the polygons: find the zone through the original record
        zid = {(p['row'], p['rec']): zone.get(id(p), 'rest') for p in polys if p['row'] in rows}
        zc = lambda p: ZONE[zid[(p['row'], p['rec'])]]
        s, ctr = D.fit(hf, cell); s2, ctr2 = D.fit(hs, cell); s = min(s, s2)
        n = sum(1 if len(p['P']) == 3 else 2 for p in hf if p['row'] < 24)
        cells.append((D.render(hf, cell, s, ctr, pages=pages, ss=2), f"{c['name'].title()} · {n} triangles"))
        cells.append((D.render(hs, cell, s, ctr2, pages=pages, ss=2), 'profile'))
        cells.append((D.render(hf, cell, s, ctr, colour=lambda p: rowcol.get(p['row'], ZONE['accessory']), shade=True, wire=True, ss=2), 'rows 21, 22, 23'))
        cells.append((D.render(hf, cell, s, ctr, colour=zc, shade=True, wire=True, ss=2), 'zones'))
        cells.append((D.render(hs, cell, s, ctr2, colour=zc, shade=True, wire=True, ss=2), 'zones, profile'))
    for part in range(0, len(cells), 60):
        D.sheet(cells[part:part + 60], 10, cell,
                'Heads: texture; rows (blue 21, orange 22, green 23); zones (pink face, cyan neck, grey skull and hair, yellow accessory bones)').save(
            OUT / f'heads-{part // 60 + 1}.png')


def eyes():
    """Check of the eye and mouth landmarks. Per face: on the left the whole image; on the right, at the top
    the eye at rest, at the bottom the same area in the expression where it closes. Green cross = computed centre
    (centroid of what changes when the eye closes, cyan cells), red cross = old hand-placed landmark, yellow line =
    computed mouth line (darkest line near the landmark)."""
    import json, measure as ME
    picks = json.loads((Path(__file__).resolve().parent / 'eyes.json').read_text(encoding='utf-8'))
    cells = []; ZS, Z = 6, 12; CW, CH = 26, 18
    def cross(d, x, y, col, r0=5, r1=20, w=2):
        d.line([(x - r1, y), (x - r0, y)], fill=col, width=w); d.line([(x + r0, y), (x + r1, y)], fill=col, width=w)
        d.line([(x, y - r1), (x, y - r0)], fill=col, width=w); d.line([(x, y + r0), (x, y + r1)], fill=col, width=w)
    for c in first_costumes():
        f = C.face(c['slot']); pk = picks.get(str(c['slot']))
        if not f or not pk: continue
        M = C.Model(c); polys, _, W = M.geometry()
        rest, alts = ME.face_images(M, f); res = ME.eye_auto(M, f, pk['eyes'])
        mv, um = ME.mouth_auto(M, f, polys, W, pk['mouth'])
        H, Wd = rest.shape[:2]
        cell = Image.new('RGBA', (Wd * ZS + 8 + CW * Z, max(H * ZS, 2 * CH * Z + 6)), (34, 36, 40, 255))
        # whole image
        whole = Image.fromarray(rest.astype('uint8')).resize((Wd * ZS, H * ZS), Image.NEAREST).convert('RGB'); d = ImageDraw.Draw(whole)
        d.line([(0, mv * ZS), (Wd * ZS, mv * ZS)], fill=(255, 230, 0), width=2)
        for r, sd in zip(res, pk['eyes']):
            u, v = r['centre'] if r else sd
            cross(d, u * ZS, v * ZS, (0, 255, 0), 3, 10)
        cell.paste(whole, (0, 0))
        # close-ups: CW x CH texel frame around the eyes
        us = [s_[0] for s_ in pk['eyes']] + [r['centre'][0] for r in res if r]; vs = [s_[1] for s_ in pk['eyes']] + [r['centre'][1] for r in res if r]
        cu0 = int(min(max(0, (min(us) + max(us)) / 2 - CW / 2), Wd - min(CW, Wd))); cv0 = int(min(max(0, (min(vs) + max(vs)) / 2 - CH / 2), H - CH))
        cw = min(CW, Wd)
        def crop(arr):
            return Image.fromarray(arr[cv0:cv0 + CH, cu0:cu0 + cw].astype('uint8')).resize((cw * Z, CH * Z), Image.NEAREST).convert('RGB')
        P = lambda u, v: ((u - cu0) * Z, (v - cv0) * Z)
        k = next((r['expr'] for r in res if r), None)
        top = crop(rest); bot = crop(alts[k]) if k else Image.new('RGB', top.size)
        d1, d2 = ImageDraw.Draw(top), ImageDraw.Draw(bot)
        for r, (su, sv) in zip(res, pk['eyes']):
            x, y = P(su, sv)
            d1.line([(x - 7, y - 7), (x + 7, y + 7)], fill=(255, 60, 60), width=2); d1.line([(x - 7, y + 7), (x + 7, y - 7)], fill=(255, 60, 60), width=2)
            if not r: continue
            for mu_, mv_ in r['mask']:
                d2.rectangle([P(mu_, mv_), (P(mu_ + 1, mv_ + 1)[0] - 1, P(mu_ + 1, mv_ + 1)[1] - 1)], outline=(0, 200, 255))
            for dd in (d1, d2): cross(dd, *P(*r['centre']), (0, 255, 0))
        cell.paste(top, (Wd * ZS + 8, 0)); cell.paste(bot, (Wd * ZS + 8, CH * Z + 6))
        ctr = ' '.join('(%.1f, %.1f)' % r['centre'] if r else 'not found' for r in res)
        cells.append((cell, f"{c['name'].title()} {c['slot']} · eye {ctr} · expr. {k} · mouth v {mv:.1f}"))
    cw_, ch_ = max(c_[0].width for c_ in cells), max(c_[0].height for c_ in cells)
    D.sheet(cells, 4, (cw_, ch_), "Computed eyes and mouth: green cross = centre of the eye (barycentre of the cyan cells, what changes "
            "when it closes); red cross = old hand-placed landmark; yellow = mouth").save(OUT / 'eyes-landmarks.png')


FOOT_SIDE = np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1]], float)


def feet():
    """Right feet (row 9): top, side, bottom, in the bone's frame."""
    cell = (240, 200); cells = []
    views = (('profile', np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1]], float)), ('top', np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float)),
             ('front', np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]], float)))
    for slot in (70, 88, 64, 86, 60, 84, 80, 76, 104, 92):
        c = by_slot(slot); M = C.Model(c); polys, geo, W = M.geometry(); pages = D.pages_of(M, polys)
        n = sum(len(f) for f in M.polys_raw(9))
        for name, B in views:
            h = local(polys, W, 9, (9,), B)
            if not h: continue
            s, ctr = D.fit(h, cell)
            cells.append((D.render(h, cell, s * 0.9, ctr, pages=pages, wire=True, ss=2), f"{c['name'].title()} {slot} · {n} poly · {name}"))
    D.sheet(cells, 6, cell, 'Right feet (row 9), three views in the frame of the bone').save(OUT / 'feet.png')


def atlas_image(M, polys=None, z=3, overlay=None):
    """The costume's texture band as in VRAM (4 px per halfword: 8-bit images are
    stretched x 2), each image with its own palette; cyan frame = 4 bits, orange = 8 bits.
    overlay: function polygon -> colour, to draw the polygons over their texels."""
    import texpack
    from tex import rgba
    tims = texpack.read_tims(M.tex)
    Wd = max(t['x'] + t['w'] for t in tims); Hd = max(t['y'] + t['h'] for t in tims)
    im = Image.new('RGB', (Wd * 4 * z, Hd * z), (20, 20, 24)); d = ImageDraw.Draw(im)
    for t in tims:
        per = 4 if t['bpp'] == 0 else 2
        pal = t['pal'][4] if t['pal'] else None
        tile = Image.new('RGB', (t['w'] * per, t['h'])); px = tile.load()
        for j in range(t['h']):
            for i in range(t['w'] * per):
                hw = t['pix'][j * t['w'] + i // per]
                k = (hw >> (4 * (i % 4))) & 15 if per == 4 else (hw >> (8 * (i % 2))) & 255
                col = rgba(pal[k]) if pal else (0, 0, 0, 0)
                px[i, j] = col[:3] if col[3] else (60, 20, 70)       # transparent texel: dark purple
        im.paste(tile.resize((t['w'] * 4 * z, t['h'] * z), Image.NEAREST), (t['x'] * 4 * z, t['y'] * z))
    for t in tims:
        d.rectangle([t['x'] * 4 * z, t['y'] * z, (t['x'] + t['w']) * 4 * z - 1, (t['y'] + t['h']) * z - 1],
                    outline=(70, 220, 230) if t['bpp'] == 0 else (250, 160, 60))
    if overlay:
        for p in polys:
            col = overlay(p)
            if col is None: continue
            pts = [C.vram_xy(p['mat'], u) for u in p['uv']]
            if len(pts) == 4: pts = [pts[0], pts[1], pts[3], pts[2]]
            d.polygon([(x * 4 * z, y * z) for x, y in pts], outline=col)
    return im


def atlas():
    for slot in (88, 64, 84, 46, 76, 104, 92, 78):
        c = by_slot(slot); M = C.Model(c); polys, _, _ = M.geometry()
        a = atlas_image(M, z=3)
        b = atlas_image(M, polys, z=3, overlay=lambda p: D.PART_COLOUR[C.BODY[p['row']][0]])
        out = Image.new('RGB', (max(a.width + 20, 1500), a.height * 2 + 130), D.BG); d = ImageDraw.Draw(out)
        d.text((10, 8), f"{C.label(c)} : textures as in VRAM (cyan = 4 bits, orange = 8 bits, violet = transparent)", font=D.font(20), fill=D.INK)
        out.paste(a, (10, 40)); out.paste(b, (10, 60 + a.height))
        x = 10
        for part in C.PARTS:
            d.rectangle([x, out.height - 50, x + 18, out.height - 32], fill=D.PART_COLOUR[part])
            d.text((x + 24, out.height - 54), part, font=D.font(16), fill=D.INK); x += 40 + 10 * len(part)
        out.save(OUT / f"atlas-{c['name'].lower().replace(' ', '')}-{slot}.png"); print(c['name'], flush=True)


def joints():
    """Welds: grey = rigid polygon (one bone), orange = blended vertices, blue = bridge between bones."""
    cell = (330, 470); cells = []
    for slot in (88, 84, 76, 92):
        c = by_slot(slot); M = C.Model(c); polys, geo, W = M.geometry(); inf = M.influences()
        def kind(p):
            I = [inf[p['row']][s] for s in p['slots']]
            if None in I: return (255, 0, 255)
            bones = {b for i in I for b in i}
            if len(bones) == 1: return (190, 190, 195)
            return (250, 150, 60) if any(len(i) > 1 for i in I) else (90, 150, 250)
        def nb(p):
            I = [inf[p['row']][s] for s in p['slots']]
            if None in I: return (255, 0, 255)
            return [(190, 190, 195), (250, 210, 90), (250, 130, 60), (230, 60, 60)][min(3, len({b for i in I for b in i}) - 1)]
        for yaw in (0, 180):
            s, ctr = D.fit(polys, cell, yaw=yaw)
            cells.append((D.render(polys, cell, s, ctr, yaw=yaw, colour=kind, shade=True, wire=True), f"{c['name'].title()} · rigid / blend / bridge"))
            cells.append((D.render(polys, cell, s, ctr, yaw=yaw, colour=nb, shade=True, wire=True), 'bones per polygon: 1 grey, 2 yellow, 3 orange, 4 red'))
    D.sheet(cells, 4, cell, 'Welds between pieces').save(OUT / 'welds.png')


def accessories():
    cell = (250, 360); cells = []
    acc = [(250, 80, 70), (80, 170, 250), (110, 220, 110), (250, 200, 60), (200, 120, 240), (70, 220, 210)]
    best = {}
    for c in C.costumes():
        M = C.Model(c); n = sum(1 for r in range(24, 30) if M.active(r) and sum(len(f) for f in M.polys_raw(r)))
        if n > best.get(c['name'], (0, None))[0]: best[c['name']] = (n, c)
    for name, (n, c) in best.items():
        M = C.Model(c); polys, geo, W = M.geometry()
        col = lambda p: acc[p['row'] - 24] if p['row'] >= 24 else (150, 150, 155)
        s, ctr = D.fit(polys, cell, yaw=150)
        cells.append((D.render(polys, cell, s, ctr, yaw=150, colour=col, shade=True, ss=2), f"{name.title()} {c['slot']} · {n} bones, from behind"))
        s, ctr = D.fit(polys, cell, yaw=30)
        cells.append((D.render(polys, cell, s, ctr, yaw=30, colour=col, shade=True, ss=2), 'front (30 degrees)'))
    for part in range(0, len(cells), 32):
        D.sheet(cells[part:part + 32], 8, cell, "Accessory bones (rows 24 to 29): one colour per bone, all on springs").save(OUT / f'accessories-{part // 32 + 1}.png')


COMMANDS = dict(roster=roster, pieces=pieces, faces=faces, eyes=eyes, feet=feet, hands=hands, handzoom=handzoom, heads=heads, atlas=atlas, joints=joints,
                accessories=accessories)

if __name__ == '__main__':
    OUT.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[1:] or ['roster']:
        COMMANDS[name]()
