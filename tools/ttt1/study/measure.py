#!/usr/bin/env python3
"""Measures of every TTT1 model, per row (piece) -> <data>/out/measures.json.

    python tools/ttt1/study/measure.py

Per costume: header (scale), then per row: parent, bone offset, polygons per family
(FT3, FT4, GT3, GT4), own vertices, borrowed ones (buffer = previous piece, cache), welds per
group and per weight (sixteenths), position variants (hands, wings), 3D area in the guard stance,
area in texels, materials (page, 4 / 8-bit mode, palette). Also per costume: the images (TIM),
page coverage per part and left / right reuse, the box of the head and hands
in their bone's frame.
"""
from __future__ import annotations

import json, struct, sys
from collections import Counter, defaultdict
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corpus as C


def tri_area(P):
    P = np.array(P, float)
    a = np.linalg.norm(np.cross(P[1] - P[0], P[2] - P[0])) / 2
    if len(P) == 4: a += np.linalg.norm(np.cross(P[2] - P[1], P[3] - P[1])) / 2
    return float(a)


def uv_area(uv):
    def t(a, b, c): return abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])) / 2
    a = t(uv[0], uv[1], uv[2])
    if len(uv) == 4: a += t(uv[1], uv[3], uv[2])
    return a


def page_key(mat):
    page = mat >> 16
    return (page & 0x1f, (page >> 7) & 3)          # (VRAM page, mode 0 = 4 bits, 1 = 8 bits)


EYES = json.loads((Path(__file__).resolve().parent / 'eyes.json').read_text(encoding='utf-8'))


def face_images(M, f):
    """(rest image, {expression number: image}) as integer RGB arrays (lines, texels, 3)."""
    w, h = f['size']
    img = lambda a: np.array(C.region(M, a[0], a[1], w, h, 1, 0).convert('RGB')).astype(int)
    return img(f['shown']), {k + 1: img(a) for k, a in enumerate(f['alt']) if a}


def eye_auto(M, f, seeds):
    """Centre of each eye, computed rather than eyeballed: the eye opening is what changes between the rest image
    and the image where the eye closes. seeds: [u, v] seeds from eyes.json; they only designate the eye.

    For each seed:
    1. colour difference (largest channel gap, 0..255) between rest and each expression;
    2. chosen expression: the one that changes most around the seed (9 x 5 texel window), that is
       the one where this eye closes; if nothing changes there (badly placed seed), the one whose change is most
       concentrated in the wide window;
    3. mask: in the wide window (19 x 13 texels, narrowed when there are two eyes), the texels whose change
       exceeds 35 % of the window's maximum; keep the connected component touching the seed, else the heaviest;
    4. centre = centroid of that component, each texel weighted by its change (to a tenth of a texel).
    Returns a list of dict(centre, box, expr, mask, window, blink), None if no expression changes the eye."""
    rest, alts = face_images(M, f)
    H, Wd = rest.shape[:2]; out = []
    for i, (su, sv) in enumerate(seeds):
        half = 9.0
        for j, (ou, ov) in enumerate(seeds):
            if j != i: half = min(half, abs(ou - su) / 2 - 0.5)
        u0, u1 = int(max(0, np.floor(su - half))), int(min(Wd, np.ceil(su + half) + 1))
        v0, v1 = int(max(0, np.floor(sv - 6))), int(min(H, np.ceil(sv + 6) + 1))
        tu0, tu1 = int(max(0, np.floor(su - 4))), int(min(Wd, np.ceil(su + 4) + 1))
        tv0, tv1 = int(max(0, np.floor(sv - 2))), int(min(H, np.ceil(sv + 2) + 1))
        diffs = {k: np.abs(im - rest).max(2) for k, im in alts.items()}
        tight = {k: float(d[tv0:tv1, tu0:tu1].mean()) for k, d in diffs.items()}
        order = sorted(diffs, key=lambda k: -tight[k])
        if not order: out.append(None); continue
        if tight[order[0]] < 12:      # nothing changes under the seed: expression with the most concentrated change
            conc = lambda k: diffs[k][v0:v1, u0:u1][diffs[k][v0:v1, u0:u1] >= 40].sum() / max(1, diffs[k][diffs[k] >= 40].sum())
            order = sorted(diffs, key=lambda k: -conc(k))
        k = order[0]; d = diffs[k]; win = d[v0:v1, u0:u1]
        if win.max() < 40: out.append(None); continue
        m = win >= max(40, 0.35 * win.max())
        lab = np.zeros(m.shape, int); comps = []
        for yy in range(m.shape[0]):
            for xx in range(m.shape[1]):
                if m[yy, xx] and not lab[yy, xx]:
                    st = [(yy, xx)]; lab[yy, xx] = len(comps) + 1; px = []
                    while st:
                        a_, b_ = st.pop(); px.append((a_, b_))
                        for da in (-1, 0, 1):
                            for db in (-1, 0, 1):
                                c_, e_ = a_ + da, b_ + db
                                if 0 <= c_ < m.shape[0] and 0 <= e_ < m.shape[1] and m[c_, e_] and not lab[c_, e_]:
                                    lab[c_, e_] = len(comps) + 1; st.append((c_, e_))
                    comps.append(px)
        mass = lambda px: sum(win[a_, b_] for a_, b_ in px)
        near = [px for px in comps if any(tu0 <= u0 + b_ < tu1 and tv0 <= v0 + a_ < tv1 for a_, b_ in px)]
        px = max(near or comps, key=mass)
        wsum = float(mass(px))
        cu = sum((u0 + b_ + 0.5) * win[a_, b_] for a_, b_ in px) / wsum
        cv = sum((v0 + a_ + 0.5) * win[a_, b_] for a_, b_ in px) / wsum
        ys = [a_ for a_, b_ in px]; xs = [b_ for a_, b_ in px]
        out.append(dict(expr=k, blink=k == f['blink'], centre=(round(cu, 1), round(cv, 1)), seeded=bool(near),
                        box=(u0 + min(xs), v0 + min(ys), u0 + max(xs) + 1, v0 + max(ys) + 1),
                        mask=[(u0 + b_, v0 + a_) for a_, b_ in px], window=(u0, v0, u1, v1)))
    return out


def mouth_auto(M, f, polys, W, seed_v):
    """Mouth line, computed: the darkest texel line of the rest image, at most 4 lines from
    the seed, over the 10 columns nearest the face's midline (where the lips meet).
    Returns (v, u of the midline), v at the centre of the texel line."""
    rest, _ = face_images(M, f)
    H, Wd = rest.shape[:2]; x, y = f['shown']
    lum = rest @ np.array([0.299, 0.587, 0.114])
    best = None
    for u in range(1, Wd - 1):                       # column whose 3D points are nearest y = 0
        pts = locate(polys, W, x, y, (u + 0.5, seed_v))
        if pts:
            d = min(abs(q[1]) for q in pts)
            if best is None or d < best[0]: best = (d, u)
    um = best[1] if best else Wd // 2
    c0, c1 = max(0, um - 10), min(Wd, um + 11)
    r0, r1 = int(max(0, np.floor(seed_v - 4))), int(min(H, np.ceil(seed_v + 4) + 1))
    rows = lum[r0:r1, c0:c1].mean(1)
    return float(r0 + int(rows.argmin()) + 0.5), um


def locate(polys, W, x, y, pt):
    """3D points (head bone frame) of the head polygons that read texel pt (u, v) of the face image
    placed at (x, y) in the player's VRAM: one per face half when the image is mirrored."""
    R, T = W[21]; out = []
    for p in polys:
        if p['row'] not in (21, 22, 23): continue
        pg = p['mat'] >> 16; per = 4 if (pg >> 7) & 3 == 0 else 2
        uv = [np.array([((pg & 15) * 64 + u / per - x) * per, v - y + (256 if pg & 16 else 0)], float) for u, v in p['uv']]
        P = [(np.array(q) - T) @ R for q in p['P']]
        for tri in ([(0, 1, 2)] if len(P) == 3 else [(0, 1, 2), (1, 3, 2)]):
            a, b, c = (uv[i] for i in tri); v0, v1, v2 = b - a, c - a, np.array(pt, float) - a
            den = v0[0] * v1[1] - v1[0] * v0[1]
            if abs(den) < 1e-9: continue
            s = (v2[0] * v1[1] - v1[0] * v2[1]) / den; t = (v0[0] * v2[1] - v2[0] * v0[1]) / den
            if s >= -1e-6 and t >= -1e-6 and s + t <= 1 + 1e-6:
                out.append((1 - s - t) * P[tri[0]] + s * P[tri[1]] + t * P[tri[2]])
    return out


def measure(c):
    import texpack
    M = C.Model(c)
    polys, geo, W = M.geometry()
    out = dict(index=c['index'], variant=c['variant'], name=c['name'], slot=c['slot'], kind=c['kind'],
               scale=M.scale, size=len(M.m), tex_size=len(M.tex), rows=[])
    by_row = defaultdict(list)
    for p in polys: by_row[p['row']].append(p)
    masks = defaultdict(lambda: Image.new('L', (256, 256), 0))   # (page, part, side) -> texels read
    for r in range(M.n):
        w = M.rows[r]
        d = dict(row=r, part=C.BODY[r][0], side=C.BODY[r][1], active=bool(w[10]), parent=w[6],
                 ofs=list(w[3:6]), rot=list(w[7:10]))
        fam = [len(f) for f in M.polys_raw(r)]
        d['fam'] = fam; d['polys'] = sum(fam); d['tris'] = fam[0] + fam[2] + 2 * (fam[1] + fam[3])
        pos = M.positions(r)
        d['variants'] = len(pos)
        if pos:
            a = pos[0]
            d['own'] = len(a['verts']); d['g1'] = len(a['g1']); d['g2'] = len(a['g2'])
            d['welds'] = [len(t) for t in a['tails']]
            d['weights'] = [dict(Counter((f >> 8) & 0x1f for f in t)) for t in a['tails'][:5]]
        ps = by_row.get(r, [])
        d['area'] = sum(tri_area(p['P']) for p in ps)
        d['texels'] = sum(uv_area(p['uv']) for p in ps if p['uv'] and None not in p['uv'])
        d['mats'] = dict(Counter('%x' % p['mat'] for p in ps))
        d['texels_8bit'] = sum(uv_area(p['uv']) for p in ps if page_key(p['mat'])[1] == 1)
        used = set()
        for p in ps:
            used.update(p['slots'])
            key = (*page_key(p['mat']), d['part'], d['side'])
            uv = p['uv'] if len(p['uv']) == 3 else [p['uv'][0], p['uv'][1], p['uv'][3], p['uv'][2]]
            ImageDraw.Draw(masks[key]).polygon([tuple(q) for q in uv], fill=255, outline=255)
        d['slots_used'] = len(used)
        out['rows'].append(d)
    # vertex origin: bone per own vertex, rigid / blended / bridge polygons
    inf = M.influences()
    for d in out['rows']:
        r = d['row']; pos = M.positions(r)
        if r not in inf or not pos: continue
        a = pos[0]; s0 = len(a['g1']) + len(a['g2']); cells = inf[r][s0:s0 + len(a['verts'])]
        d['blend'] = dict(Counter(min(3, len(i)) if i else 0 for i in cells))
        own = C.BONE_OF.get(r, r)
        d['partners'] = dict(Counter(C.BODY[b][0] + C.BODY[b][1] for i in cells if i for b in i if b != own))
        d['own_share'] = dict(Counter(round(16 * i.get(own, 0)) for i in cells if i and len(i) > 1))
        kinds = Counter()
        for p in by_row.get(r, []):
            I = [inf[r][s] for s in p['slots']]
            if None in I: kinds['unknown'] += 1; continue
            bones = {b for i in I for b in i}
            kinds['rigid' if len(bones) == 1 else 'blend' if any(len(i) > 1 for i in I) else 'bridge'] += 1
        d['poly_kind'] = dict(kinds)
    # hands: variants, displacement, fingerprint of pose 0
    import hashlib
    out['hands'] = {}
    for r in (16, 20):
        pos = M.positions(r)
        if not pos: continue
        V = [np.array([v[:3] for v in a['verts']], float) for a in pos]
        h = dict(variants=len(V), own=len(V[0]), polys=sum(len(f) for f in M.polys_raw(r)),
                 sha=hashlib.sha1(V[0].tobytes()).hexdigest()[:8] if len(V[0]) else '',
                 topo=hashlib.sha1(b''.join(rec[:4] for fl in M.polys_raw(r) for rec in fl)).hexdigest()[:8])
        if len(V) >= 17 and all(len(v) == len(V[0]) for v in V[:17]):
            mv = np.linalg.norm(V[16] - V[0], axis=1)
            h['movers'] = int((mv > 1).sum()); h['max_move'] = float(mv.max())
            h['arc'] = float(max(np.linalg.norm(V[k] - (V[0] + (V[16] - V[0]) * k / 16), axis=1).max() for k in range(17)))
        out['hands'][str(r)] = h
    out['variants_other'] = {str(d['row']): d['variants'] for d in out['rows'] if d['variants'] > 1 and d['row'] not in (16, 20)}
    out['springs'] = {str(b): v for b, v in M.springs.items()}
    out['hand_tables'] = C.hand_tables(c['slot'])
    f = C.face(c['slot'])
    if f:
        x, y = f['shown']; w, hh = f['size']
        ins = [p for p in polys if p['row'] in (21, 22, 23) and all(x <= C.vram_xy(p['mat'], u)[0] <= x + w and y <= C.vram_xy(p['mat'], u)[1] <= y + hh for u in p['uv'])]
        f = dict(f, polys=len(ins), tris=sum(1 if len(p['P']) == 3 else 2 for p in ins),
                 bpp=8 if ins and page_key(Counter(p['mat'] for p in ins).most_common(1)[0][0])[1] else 4)
        if ins and 21 in W:
            R, T = W[21]; L = (np.array([q for p in ins for q in p['P']], float) - T) @ R
            f['box'] = [L.min(0).round(1).tolist(), L.max(0).round(1).tolist()]
    out['face'] = f
    # head: face (reads the face image), collar (a vertex depends on another bone), rest (skull, hair, nape);
    # box of the skull alone (rigid polygons) in the bone's frame: x forwards, y lateral, z up
    tri = lambda p: 1 if len(p['P']) == 3 else 2
    face_ids = {id(p) for p in ins} if f else set()
    hd = dict(face=0, collar=0, rest=0); rigid_pts = []
    for p in polys:
        if p['row'] not in (21, 22, 23): continue
        I = [inf[p['row']][s] for s in p['slots']]
        solid = None not in I and all(set(i) == {21} for i in I)
        if id(p) in face_ids: hd['face'] += tri(p)
        elif not solid: hd['collar'] += tri(p)
        else: hd['rest'] += tri(p)
        if solid: rigid_pts += p['P']
    if rigid_pts and 21 in W:
        R, T = W[21]; L = (np.array(rigid_pts, float) - T) @ R
        hd['skull'] = [L.min(0).round(1).tolist(), L.max(0).round(1).tolist()]
    out['head'] = hd
    # eyes and mouth: seeds from eyes.json, centres computed by eye_auto / mouth_auto, carried into 3D
    pick = EYES.get(str(c['slot']))
    if pick and f:
        x, y = f['shown']
        auto = eye_auto(M, f, pick['eyes'])
        centres = [a['centre'] if a else tuple(sd) for a, sd in zip(auto, pick['eyes'])]
        if pick.get('exact'): centres = [tuple(e) for e in pick['exact']]      # manual correction (design choice)
        E = [q for uv in centres for q in locate(polys, W, x, y, uv)]
        mv, mu = mouth_auto(M, f, polys, W, pick['mouth'])
        Mo = [q for u in np.arange(1, w * 2 - 1, 1.0) for q in locate(polys, W, x, y, (u, mv))]
        Mo = sorted(Mo, key=lambda q: abs(q[1]))[:4]
        if len(E) >= 2 and Mo:
            ys = [e[1] for e in E]
            seedE = [q for uv in pick['eyes'] for q in locate(polys, W, x, y, uv)]
            out['eyes'] = dict(spacing=round(max(ys) - min(ys), 1),
                               eye_mouth=round(float(np.mean([e[2] for e in E]) - np.mean([m[2] for m in Mo])), 1),
                               eye_z=round(float(np.mean([e[2] for e in E])), 1), eye_x=round(float(np.mean([e[0] for e in E])), 1),
                               centres=[list(map(float, ctr)) for ctr in centres], seeds=pick['eyes'], mouth_v=mv, mouth_seed=pick['mouth'],
                               expr=[a['expr'] if a else None for a in auto], auto=[bool(a) for a in auto],
                               seed_spacing=round(max(q[1] for q in seedE) - min(q[1] for q in seedE), 1) if len(seedE) >= 2 else None)
    # double-sided polygons (bit 24) and depth bias (signed bits 25-31): word 0 of a triangle, word 1 of a quad
    for d in out['rows']:
        dbl = 0; bias = Counter()
        for k, fl in enumerate(M.polys_raw(d['row'])):
            for rec in fl:
                wv = struct.unpack_from('<I', rec, 0 if k in (0, 2) else 4)[0]
                dbl += (wv >> 24) & 1; b = wv >> 25; bias[b - 128 if b >= 64 else b] += 1
        d['double'] = dbl; d['bias'] = dict(bias)
    # page coverage and reuse
    cover = {}
    pages = defaultdict(dict)
    for (pg, mode, part, side), im in masks.items():
        pages[(pg, mode)][(part, side)] = np.array(im) > 0
    tot_union = 0; mirror = {}
    for (pg, mode), d in pages.items():
        u = np.zeros((256, 256), bool)
        for a in d.values(): u |= a
        tot_union += int(u.sum()) * (1 if mode == 0 else 1)
    for part in C.PARTS:
        A = B = 0; inter = 0
        for (pg, mode), d in pages.items():
            a, b = d.get((part, 'A')), d.get((part, 'B'))
            if a is not None: A += int(a.sum())
            if b is not None: B += int(b.sum())
            if a is not None and b is not None: inter += int((a & b).sum())
        if A or B: mirror[part] = dict(A=A, B=B, shared=inter)
    out['texels_union'] = tot_union
    out['mirror'] = mirror
    # images
    tims = texpack.read_tims(M.tex)
    def transparent(t):
        if not t['pal']: return 0.0
        per = 4 if t['bpp'] == 0 else 2; pal = t['pal'][4]; n = z = 0
        for hw in t['pix']:
            for k in range(per):
                i = (hw >> (4 * k)) & 15 if per == 4 else (hw >> (8 * k)) & 255
                n += 1; z += pal[i] == 0
        return z / n
    out['transparent'] = [round(transparent(t), 3) for t in tims]
    out['cluts'] = sorted({'%x' % (p['mat'] & 0xffff) + ('/8' if page_key(p['mat'])[1] else '/4') for p in polys})
    out['tims'] = [dict(bpp=(4, 8, 16)[t['bpp']] if t['bpp'] < 3 else 24, x=t['x'], y=t['y'], w=t['w'], h=t['h'],
                        px=t['w'] * (4 if t['bpp'] == 0 else 2 if t['bpp'] == 1 else 1) * t['h'],
                        pal=(t['pal'][0], t['pal'][1], t['pal'][2], t['pal'][3]) if t['pal'] else None)
                   for t in tims]
    # boxes in the bone's frame: head (21..23), hands (16, 20), feet (9, 12)
    def box(rows, ref):
        Q = [q for p in polys if p['row'] in rows for q in p['P'] if q is not None]
        if not Q or ref not in W: return None
        R, T = W[ref]
        L = (np.array(Q, float) - T) @ R            # R^T (P - T)
        return [L.min(0).round(1).tolist(), L.max(0).round(1).tolist()]
    out['box'] = dict(head=box((21, 22, 23), 21), handA=box((16,), 16), handB=box((20,), 20),
                      footA=box((9,), 9), footB=box((12,), 12))
    Q = np.array([q for p in polys for q in p['P'] if q is not None], float)
    out['height_idle'] = float(np.ptp(Q[:, 1]))
    return out


def main():
    res = []
    for c in C.costumes():
        try:
            res.append(measure(c))
        except Exception as e:
            print('FAILURE', C.label(c), repr(e), flush=True); raise
        print(C.label(c), sum(r['tris'] for r in res[-1]['rows']), 'triangles', flush=True)
    C.OUT.mkdir(parents=True, exist_ok=True)
    (C.OUT / 'measures.json').write_text(json.dumps(res), encoding='utf-8')
    print('->', C.OUT / 'measures.json')


if __name__ == '__main__':
    main()
