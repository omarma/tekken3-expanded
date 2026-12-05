#!/usr/bin/env python3
"""Sheets of the DR model study -> <data>/out/sheets/ (same sheets as the TTT1 study, tools/ttt1/study/sheets.py).

    python tools/psp/study/sheets.py roster            every costume, textured, in the Practice stance
    python tools/psp/study/sheets.py pieces joints     body parts, skin weights (witnesses)
    python tools/psp/study/sheets.py hands handzoom handall   hand poses
    python tools/psp/study/sheets.py heads faces facebones    heads, face animations, face joints
    python tools/psp/study/sheets.py feet atlas accessories shadow texanim wings
    python tools/psp/study/sheets.py all

Poses : the Practice stance simulated from the ISO (dr_stance) for the whole-body textured views ; the rest pose
(T-pose of the file) for the part maps ; the bone's own frame for hands, heads and feet. Textures of the ISO, no
lighting. Transparent passes are alpha-blended.
"""
from __future__ import annotations

import functools, json, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corpus as C, draw as D

OUT = C.OUT / 'sheets'
CACHE = C.OUT / 'cache'
WITNESS = ('Jin c0', 'Kazuya c0', 'Devil Jin c0', 'Xiaoyu c0', 'King c0', 'Kuma c0', 'Jack-5 c0', 'Asuka c0')
TRIO = ('Jin c0', 'Devil Jin c0', 'Kazuya c0')
PART_COLOUR = dict(zip(C.PARTS, D.PALETTE))
HAIR_WORDS = ('kami', 'hair', 'kesaki', 'maegami', 'osage', 'usirogami', 'ushirogami', 'yokogami', 'haegiwa', 'kiwa',
              'hige', 'hibe', 'masuge', 'mayu', 'fusa', 'mage', 'benpatu', 'nuke', 'fur')


@functools.lru_cache(maxsize=None)
def model(key): return C.Model(key)


def guard(M, images=40):
    """Skin matrices of the stance, cached on disk ; None when the simulation fails for this costume."""
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"stance-{M.c['key'].replace(' ', '_')}.npy"
    if f.exists():
        a = np.load(f); return a if a.size else None
    S = None
    for n in (images, 12, 2):
        try: S = M.guard(n); break
        except BaseException: S = None
    np.save(f, S if S is not None else np.zeros(0))
    return S


def blend_mode(o):
    """draw.render's blend code of an object : opaque, reflection base, layer, additive, alpha."""
    if o['passe'] == 0: return 4 if o['flags'] & 0x100 else 0
    f = o['blendf'] & 0xFF
    return 2 if f == 0x2A else 3 if f == 0xA2 else 1


class Body:
    """A mesh ready to draw : live triangles, their texture, pass, body part, side, bones."""
    def __init__(s, M, k=2, variant=0):
        s.M, s.k = M, k; m = s.m = M.mesh(k); keep = s.keep = m.live
        par = M.skeleton_of(k).par if k in (16, 19) else M.skel.par
        s.par = par
        s.images = []; idx = {}; tex = np.zeros(len(m.T), int); bl = np.zeros(len(m.T), int)
        for oi, o in enumerate(m.objects):
            g = M.gidx(o['tag'], variant)
            if g not in idx: idx[g] = len(s.images); s.images.append(M.image(g))
            sel = m.tobj == oi; tex[sel] = idx[g]; bl[sel] = blend_mode(o)
        s.tex, s.blend = tex[keep], bl[keep]; s.T = m.T[keep]; s.uv = m.UV[s.T]; s.obj = m.tobj[keep]
        s.passe = np.array([m.objects[o]['passe'] for o in s.obj])
        s.group = np.array([m.objects[o]['group'] for o in s.obj])
        # per vertex : weight per body part, number of bones ; per triangle : part, side, kind of skinning
        nparts = len(C.PARTS); vp = np.zeros((len(m.V), nparts)); own = np.zeros(len(m.V), int) - 1
        pid = {p: i for i, p in enumerate(C.PARTS)}
        for kk in range(8):
            j = m.J[:, kk]; w = m.W[:, kk]
            for jj in np.unique(j[j >= 0]):
                vp[j == jj, pid[C.part_of(int(jj), par)]] += w[j == jj]
        s.vpart = vp
        s.part = np.array([C.PARTS[i] for i in vp[s.T].sum(1).argmax(1)]) if len(s.T) else np.zeros(0, str)
        s.nb = (m.W > 0).sum(1)
        dom = m.dom[s.T]
        s.side = np.array([C.side_of(int(np.bincount(d[d >= 0]).argmax()) if (d >= 0).any() else -1, par) for d in dom])
        s.domtri = np.array([int(np.bincount(d[d >= 0]).argmax()) if (d >= 0).any() else -1 for d in dom])
        single = s.nb[s.T].max(1) <= 1
        same = (dom[:, 0] == dom[:, 1]) & (dom[:, 1] == dom[:, 2])
        s.kind = np.where(~single, 1, np.where(same, 0, 2))          # 0 rigid, 1 blended, 2 bridge
        tj = [set(m.J[t][m.W[t] > 0].tolist()) for t in s.T]
        s.tbones = np.array([len(x) for x in tj])

    def P(s, S=None): return s.m.posed(S)[s.T]

    def cell(s, size, S=None, sel=None, mode='tex', fitP=None, wire=False, colour=None, scale=None, centre=None, **kw):
        P = s.P(S); sel = np.ones(len(P), bool) if sel is None else sel
        if not sel.any(): return None
        if scale is None:
            scale, centre = D.fit(P[sel] if fitP is None else fitP, size, **kw)
        if mode == 'tex':
            return D.render(P[sel], size, scale, centre, uv=s.uv[sel], tex=s.tex[sel], images=s.images, blend=s.blend[sel], wire=wire, **kw)
        col = colour if colour is not None else np.array([PART_COLOUR[p] for p in s.part])
        return D.render(P[sel], size, scale, centre, uv=s.uv[sel], tex=s.tex[sel], images=s.images, blend=s.blend[sel],
                        colour=np.asarray(col)[sel], shade=True, wire=wire, **kw)


def save(im, name):
    OUT.mkdir(parents=True, exist_ok=True); im.save(OUT / name); print(name, im.size, flush=True)


def label(c): return f"{c['name']} c{c['costume']}"


# ---------------------------------------------------------------- whole bodies
def roster():
    fams = {}
    for c in C.costumes(): fams.setdefault(c['family'], []).append(c)
    size = (300, 470)
    for fam, cs in fams.items():
        cells = []
        for c in cs:
            M = model(c['key']); B = Body(M); S = guard(M)
            cells.append((B.cell(size, S, yaw=30 if S is not None else 0),
                          f"{label(c)} · {len(B.T)} tri{'' if S is not None else ' · rest'}"))
        save(D.sheet(cells, 8, size, f'DR : {fam} ({len(cs)} costumes), Practice stance, three quarters'),
             f"roster-{fam.replace(' ', '-')}.png")


def pieces():
    size = (600, 520); cells = []
    grey = lambda B: np.array([{0: (235, 235, 235), 3: (250, 170, 60), 1: (90, 160, 250)}[p] for p in B.passe])
    for key in WITNESS:
        M = model(key); B = Body(M); S = guard(M)
        cells.append((B.cell(size, S, yaw=30), f'{key} · texture, stance'))
        cells.append((B.cell(size, None, mode='parts', wire=True, yaw=0), f'{key} · parts, rest, from the front'))
        cells.append((B.cell(size, None, mode='parts', wire=True, yaw=180), f'{key} · parts, from behind'))
        cells.append((B.cell(size, None, mode='col', colour=grey(B), wire=True, yaw=0), f'{key} · white opaque, orange layer, blue transparent'))
    save(D.sheet(cells, 4, size, 'Pieces and triangles (witnesses): ' + ', '.join(f'{p}' for p in C.PARTS)), 'pieces-witnesses.png')
    # legend of the part colours
    leg = Image.new('RGB', (1100, 40), D.BG); d = ImageDraw.Draw(leg); x = 8
    for p in C.PARTS:
        d.rectangle([x, 10, x + 18, 28], fill=PART_COLOUR[p]); d.text((x + 24, 9), p, font=D.font(15), fill=D.INK); x += 34 + 9 * len(p)
    save(leg, 'pieces-legend.png')


def joints():
    size = (600, 520); cells = []
    KIND = {0: (200, 200, 205), 1: (250, 150, 60), 2: (80, 150, 250)}
    NB = {1: (200, 200, 205), 2: (250, 210, 80), 3: (250, 120, 60), 4: (220, 60, 160)}
    for key in WITNESS[:4]:
        M = model(key); B = Body(M)
        k = np.array([KIND[x] for x in B.kind]); n = np.array([NB[min(x, 4)] for x in B.tbones])
        cells.append((B.cell(size, None, mode='col', colour=k, wire=True, yaw=0), f'{key} · grey rigid, orange blend, blue bridge'))
        cells.append((B.cell(size, None, mode='col', colour=k, wire=True, yaw=180), f'{key} · from behind'))
        cells.append((B.cell(size, None, mode='col', colour=n, wire=True, yaw=0), f'{key} · bones per triangle: grey 1, yellow 2, orange 3, pink 4+'))
        cells.append((B.cell(size, None, mode='col', colour=n, wire=True, yaw=180), f'{key} · from behind'))
    save(D.sheet(cells, 4, size, 'Skin: rigid triangles, blends, bridges; bones per triangle (rest)'), 'welds.png')


# ---------------------------------------------------------------- hands
# Views in the frame of the wrist joint (x along the hand) : rows of `basis` = view x, view y (up), towards the eye.
HAND_VIEWS = {'back': np.array([[0, 0, -1], [1, 0, 0], [0, -1, 0]]), 'palm': np.array([[0, 0, 1], [1, 0, 0], [0, 1, 0]]),
              'slice': np.array([[0, 1, 0], [1, 0, 0], [0, 0, -1]]), 'fingertips': np.array([[0, 0, 1], [0, -1, 0], [1, 0, 0]])}
FINGER_COLOUR = [(80, 170, 240), (250, 150, 70), (110, 210, 110), (230, 80, 70), (190, 120, 230)]


class Hand:
    """One hand of a costume, in the wrist's frame : combat mesh (2) or fully rigged hands (19)."""
    def __init__(s, M, k=2, left=False):
        s.M, s.k, s.left = M, k, left; s.B = B = Body(M, k); s.sk = M.skeleton_of(k) if k == 19 else M.skel
        s.wrist = 14 if left else 10
        s.sel = (B.part == 'hands') & (B.side == ('G' if left else 'D'))
        s.IB = s.sk.IB[s.wrist]
        s.rest = s.local(None)

    def local(s, pose):
        """Triangles of the hand under a hand pose (15 quaternions or None), in the wrist's frame."""
        S = None if pose is None else s.sk.skin(s.M.hand_locals(right=None if s.left else pose, left=pose if s.left else None, sk=s.sk))
        P = s.B.P(S)[s.sel]
        P = P @ s.IB[:3, :3].T + s.IB[:3, 3]
        if s.left: P = P * np.array([1, -1, 1])       # mirror, so that left and right hands show alike
        return P

    def fingers(s):
        """Finger joints the hand's vertices are weighted on."""
        m = s.B.m; v = np.unique(s.B.T[s.sel]); js = set(m.J[v][m.W[v] > 0].tolist())
        lo = 70 if s.left else 55
        return sorted(j for j in js if lo <= j < lo + 15)

    def cell(s, pose, view, size, scale=None, centre=None, wire=True, colour=None):
        P = s.local(pose); B = s.B
        if scale is None: scale, centre = D.fit(s.rest, size, basis=HAND_VIEWS[view])
        kw = dict(uv=B.uv[s.sel], tex=B.tex[s.sel], images=B.images, blend=B.blend[s.sel], wire=wire, basis=HAND_VIEWS[view])
        if colour is not None: kw.update(colour=colour, shade=True)
        return D.render(P, size, scale, centre, **kw)

    def pair(s, pose, cell, views=('back', 'palm'), scale=None, **kw):
        half = (cell[0] // len(views), cell[1]); out = Image.new('RGBA', cell, (0, 0, 0, 0))
        if scale is None: scale = min(D.fit(s.rest, half, basis=HAND_VIEWS[v])[0] for v in views) * 0.9
        for i, v in enumerate(views):
            c = D.fit(s.rest, half, basis=HAND_VIEWS[v])[1]
            out.alpha_composite(s.cell(pose, v, half, scale, c, **kw), (i * half[0], 0))
        return out

    def bone_colours(s):
        """One colour per finger, darker towards the tip ; grey for the palm and wrist."""
        lo = 70 if s.left else 55; out = []
        for j in s.B.domtri[s.sel]:
            if lo <= j < lo + 15:
                f, ph = divmod(j - lo, 3); c = np.array(FINGER_COLOUR[f]) * (1.0, 0.75, 0.55)[ph]
            else: c = np.array((190, 190, 195))
            out.append(c)
        return np.array(out)


def hand_requests(name):
    """{pose: number of hands the move properties ask it for} (0x814A..0x814C), and the number of 0x814D."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import collections
    try: import dr_model_props as MP              # the census of the moves' properties: a private tool
    except ImportError: return {}
    n = collections.Counter(); d = 0
    for r in MP.census(C.disc(), name):
        if r['prop'] in (0x814A, 0x814B, 0x814C): n[r['value'] >> 8] += 2 if r['prop'] == 0x814A else 1
        elif r['prop'] == 0x814D: d += 1
    return n, d


def hands():
    cell = (380, 260)
    for key in TRIO:
        M = model(key); k = 19 if M.has(19) else 2; H = Hand(M, k); req, dflt = hand_requests(M.name)
        tab = M.hand_table; cells = []
        for i, pose in enumerate(tab):
            lab = f'pose {i}' + (f' · {req[i]} requested' if req.get(i) else '') + (f' · default ({dflt})' if i in (1, 2) else '')
            cells.append((H.pair(pose, cell), lab))
        mesh = 'hands jointed (19)' if k == 19 else 'combat hand (2)'
        save(D.sheet(cells, 6, cell, f'{M.name}: the {len(tab)} poses of the hand table, right hand (back, palm), {mesh}'),
             f"hands-poses-{M.name.lower().replace(' ', '')}.png")
    # the poses the moves ask for, on the combat hand of Jin and Devil Jin (3 fingers rigged) : what a fight shows
    for key in TRIO:
        M = model(key); H = Hand(M, 2); req, _ = hand_requests(M.name); tab = M.hand_table
        used = sorted(set(req) | {1, 2}); cells = [(H.pair(tab[i], cell), f'pose {i} · ' + (f'{req[i]} requested' if req.get(i) else 'default pose')) for i in used if i < len(tab)]
        save(D.sheet(cells, 6, cell, f'{M.name}: the poses its moves ask for, on the combat hand ({len(H.fingers())} finger bones)'),
             f"hands-served-{M.name.lower().replace(' ', '')}.png")


def handzoom():
    size = (330, 400); cells = []
    M = model('Jin c0'); tab = M.hand_table
    for k, name in ((2, 'combat (9 finger bones)'), (19, 'jointed (15 bones)')):
        H = Hand(M, k)
        for pi, pn in ((3, 'open, pose 3'), (4, 'fist, pose 4')):
            for v in HAND_VIEWS:
                cells.append((H.cell(tab[pi], v, size), f'{v} · {pn} · {name}'))
    save(D.sheet(cells, 4, size, 'Right hand of Jin: combat mesh (2) and jointed hands (19), open and fist'), 'hands-large-plan.png')
    cells = []
    for key in TRIO:
        M = model(key)
        for k in (2, 19):
            if not M.has(k): cells += [(None, f'{key} · no mesh 19')] * 4; continue
            H = Hand(M, k); col = H.bone_colours()
            for v in ('back', 'palm'):
                for pi in (3, 4):
                    kind = 'combat' if k == 2 else 'jointed'
                    cells.append((H.cell(M.hand_table[pi], v, size, colour=col), f'{key} · {kind} · {v} · pose {pi} · {len(H.fingers())} os'))
    save(D.sheet(cells, 4, size, 'Finger bones: thumb blue, index orange, middle green, ring red, little violet, darker towards the tip; grey = palm'),
         'hands-os.png')


def handall():
    cell = (300, 210); cells = []
    for c in C.costumes():
        if c['costume'] != 0: continue
        M = model(c['key']); H = Hand(M, 2); tab = M.hand_table
        if not H.sel.any(): cells.append((None, f"{c['name']} · no hand")); continue
        nf = len(H.fingers()); tri = int(H.sel.sum())
        if nf and len(tab) > 4:
            half = (cell[0] // 2, cell[1]); out = Image.new('RGBA', cell, (0, 0, 0, 0))
            sc = min(D.fit(H.rest, half, basis=HAND_VIEWS[v])[0] for v in ('back', 'palm')) * 0.9
            out.alpha_composite(H.cell(tab[3], 'palm', half, sc, D.fit(H.rest, half, basis=HAND_VIEWS['palm'])[1]), (0, 0))
            out.alpha_composite(H.cell(tab[4], 'back', half, sc, D.fit(H.rest, half, basis=HAND_VIEWS['back'])[1]), (half[0], 0))
        else: out = H.pair(None, cell)
        cells.append((out, f"{c['name']} · {tri} tri · {nf} os · {len(tab)} poses" + (' · +19' if M.has(19) else '')))
    for i in range(0, len(cells), 18):
        save(D.sheet(cells[i:i + 18], 6, cell, 'Right combat hand of each fighter (costume 0): open (pose 3, palm) and fist (pose 4, back); bones = finger bones; +19 = also has jointed hands'),
             f'hands-all-{i // 18 + 1}.png')


# ---------------------------------------------------------------- heads and faces
ZONE_COLOUR = {'face': (240, 130, 180), 'col': (70, 210, 200), 'hair': (120, 130, 250), 'accessory': (240, 190, 60),
               'rest': (170, 170, 175)}


def head_select(B):
    """Triangles of the head : the head part, and the own bones that hang from it."""
    par = B.par; acc = np.array([j >= 111 and C.part_of(C.anchor(int(j), par), par) == 'head' for j in B.domtri])
    return (B.part == 'head') | acc


def head_zones(M, B, sel):
    """Zone of each head triangle : face = within 6 mm of the intro face mesh (16), the zone that mesh replaces ;
    col = a vertex follows the neck or the torso ; hair = a blended pass or a hair name ; accessory = an own bone."""
    m = B.m; P = B.P(None); cen = P.mean(1); out = np.array(['rest'] * len(P), dtype=object)
    names = M.mif(2)['groups']
    hair = np.array([any(w in names[g]['name'].lower() for w in HAIR_WORDS) for g in B.group]) | (B.passe == 1)
    out[hair] = 'hair'
    if M.has(16):
        F = M.mesh(16).V
        d = np.array([np.sqrt(((F - c) ** 2).sum(1).min()) if s else 1e9 for c, s in zip(cen, sel)])
        out[(d < 6) & ~hair] = 'face'
    neck = np.array([bool(set(m.J[t][m.W[t] > 0].tolist()) - set(range(85, 111)) - {6, 24, 25, 26} - set(range(111, 999))) for t in B.T])
    out[neck & (out == 'rest')] = 'col'
    out[B.domtri >= 111] = 'accessory'
    return out


def heads():
    size = (230, 250); cells = []
    for c in C.costumes():
        if c['costume'] != 0: continue
        M = model(c['key']); B = Body(M); sel = head_select(B)
        if not sel.any(): continue
        Z = head_zones(M, B, sel); col = np.array([ZONE_COLOUR[z] for z in Z])
        # framed on the head itself : a long pony tail would shrink it to nothing
        core = sel & (B.part == 'head') & (B.kind == 0) & (B.passe == 0)
        P = B.P(None)[core if core.sum() > 50 else sel]
        s, ctr = D.fit(P, size, yaw=0, margin=0.6); s2, ctr2 = D.fit(P, size, yaw=90, margin=0.6); sc = min(s, s2)
        n = {z: int(((Z == z) & sel).sum()) for z in ZONE_COLOUR}
        cells.append((B.cell(size, None, sel=sel, scale=sc, centre=ctr, yaw=0), f"{c['name']} · {int(sel.sum())} tri"))
        cells.append((B.cell(size, None, sel=sel, scale=sc, centre=ctr2, yaw=90), 'profile'))
        cells.append((B.cell(size, None, sel=sel, mode='col', colour=col, wire=True, scale=sc, centre=ctr, yaw=0), f"face {n['face']} neck {n['col']}"))
        cells.append((B.cell(size, None, sel=sel, mode='col', colour=col, wire=True, scale=sc, centre=ctr2, yaw=90), f"hair {n['hair']} rest {n['rest']} acc. {n['accessory']}"))
        if M.has(16):
            F = Body(M, 16); cells.append((F.cell(size, None, scale=sc, centre=ctr, wire=True, yaw=0), f'intro face (16) · {len(F.T)} tri'))
        else: cells.append((None, 'no intro face'))
    for i in range(0, len(cells), 60):
        save(D.sheet(cells[i:i + 60], 10, size, 'Heads (combat, rest): texture; zones (pink face, cyan neck, blue hair, grey skull, yellow own bones); animated face of the intros'),
             f'heads-{i // 60 + 1}.png')


def face_moves(name):
    """{face animation number: move that asks for it} (property 0x8158, bit 14 = the pack of the intro / win animations)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    try: import dr_model_props as MP              # the census of the moves' properties: a private tool
    except ImportError: return {}
    return {r['value'] & 0x3FFF: r['name'] for r in MP.census(C.disc(), name) if r['prop'] == 0x8158}


def face_change(M, sk, a, n, step=4):
    """Frames of a face animation ranked by how far the face joints are from the first frame."""
    def pos(f):
        W = sk.worlds([M.face_locals(a, f, sk).get(j, sk.L[j]) for j in range(sk.n)])
        return np.array([W[j][:3, :] for j in range(85, min(111, sk.n))])
    p0 = pos(0); out = []
    for f in range(0, n, step):
        p = pos(f); out.append((np.abs(p[:, :, 3] - p0[:, :, 3]).sum() + 40 * np.abs(p[:, :, :3] - p0[:, :, :3]).sum(), f))
    # a frame far from both its neighbours is a hiccup of the decoder (dr_face_anim : a few channels end between two
    # codes), not an expression : each score is replaced by the median of three
    sc = [x for x, _ in out]
    return [(sorted(sc[max(0, i - 1):i + 2])[len(sc[max(0, i - 1):i + 2]) // 2], f) for i, (_, f) in enumerate(out)]


def faces():
    size = (230, 260)
    for key in TRIO:
        M = model(key)
        if not M.has(16) or not M.face_pack: continue
        B = Body(M, 16); sk = M.skeleton_of(16); b, P = M.face_pack; moves = face_moves(M.name)
        rest = B.P(None); s, ctr = D.fit(rest, size, yaw=0)
        cells = []
        for a in range(P['n']):
            n = P['lengths'][a]; ch = face_change(M, sk, a, n)
            # the frame the face is furthest from its start, and 5 frames spread over the animation
            top = max(ch)[1]; fr = sorted({0, n // 6, n // 3, n // 2, 2 * n // 3, 5 * n // 6, top})
            fr = (fr + [n - 1] * 7)[:7]
            for i, f in enumerate(fr):
                S = sk.skin(M.face_locals(a, f, sk))
                lab = (f"anim {a} · {moves.get(a, '?')} · {n} img" if i == 0 else f'image {f}') + (' (max)' if f == top and i else '')
                cells.append((B.cell(size, S, scale=s, centre=ctr, yaw=0), lab))
        save(D.sheet(cells, 7, size, f'{M.name}: animated face (mesh 16), one row per face animation, called by the intro or win move (property 0x8158)'),
             f"faces-{M.name.lower().replace(' ', '')}.png")


def facebones():
    size = (420, 460); cells = []
    import dr_face_anim as FA
    for key in TRIO:
        M = model(key)
        if not M.has(16): continue
        B = Body(M, 16); sk = M.skeleton_of(16); rest = B.P(None)
        js = [j for j in range(85, min(111, sk.n))]; pts = np.array([sk.B[j][:3, 3] for j in js])
        for yaw in (0, 60):
            s, ctr = D.fit(rest, size, yaw=yaw)
            im = B.cell(size, None, mode='col', colour=np.full((len(B.T), 3), 205), wire=True, scale=s, centre=ctr, yaw=yaw)
            cells.append((D.points(im, pts, s, ctr, size, labels=js, yaw=yaw), f"{key} · bones of the face 85..110, {'face' if yaw == 0 else 'three quarters'}"))
        H = Body(M); sel = head_select(H); s, ctr = D.fit(rest, size, yaw=0)
        both = H.cell(size, None, sel=sel, scale=s, centre=ctr, yaw=0)
        cells.append((both, f'{key} · combat head, same framing'))
        cells.append((B.cell(size, None, scale=s, centre=ctr, yaw=0), f'{key} · intro face (16), rest'))
    save(D.sheet(cells, 4, size, 'Face bones (mesh 16): 90 / 91 jaw, 100 / 109 eyeballs, 98 / 107 eyelids; on the right the combat head and the animated mask'),
         'face-os.png')


# ---------------------------------------------------------------- feet, textures, own bones, shadow, wings
def feet():
    size = (300, 260); cells = []
    views = (('profile', dict(yaw=90)), ('top', dict(pitch=90)), ('front', dict(yaw=0)))
    for key in WITNESS + ('Christie c0', 'Paul c0'):
        M = model(key); B = Body(M); sel = (B.part == 'feet') & (B.side == 'D')
        if not sel.any(): continue
        P = B.P(None)[sel]; sc = min(D.fit(P, size, **kw)[0] for _, kw in views)
        for name, kw in views:
            cells.append((B.cell(size, None, sel=sel, wire=True, scale=sc, centre=D.fit(P, size, **kw)[1], **kw),
                          f'{key} · foot right, {name} · {int(sel.sum())} tri'))
    save(D.sheet(cells, 6, size, 'Feet (rest): profile, top, front'), 'feet.png')


def atlas_image(M, B, z=1, overlay=False, cols=12):
    """Every NTPP image of the costume in file order ; frame cyan = 16 colours, orange = 256, grey = no polygon of the
    combat mesh reads it. overlay : the triangles traced on their texels, one colour per body part."""
    gids = [g for g in M.tex if M.tex[g]['data']]
    used = {}
    for oi, o in enumerate(B.m.objects): used.setdefault(M.gidx(o['tag']), []).append(oi)
    gids.sort(key=lambda g: (g not in used, g))
    cell = 132 * z; W = cols * (cell + 6) + 6; rows = (len(gids) + cols - 1) // cols
    im = Image.new('RGB', (W, rows * (cell + 22) + 6), D.BG); d = ImageDraw.Draw(im); f = D.font(11)
    for i, g in enumerate(gids):
        t = M.tex[g]; a = M.image(g); x = 6 + (i % cols) * (cell + 6); y = 6 + (i // cols) * (cell + 22)
        k = min(cell // t['w'], cell // t['h']) or 1
        rgb = a[..., :3].astype(float); al = a[..., 3:4] / 255.0
        bg = np.array((120, 60, 160.0)); pic = Image.fromarray((rgb * al + bg * (1 - al)).astype(np.uint8)).resize((t['w'] * k, t['h'] * k), Image.NEAREST)
        im.paste(pic, (x, y))
        if overlay and g in used:
            for oi in used[g]:
                sel = B.obj == oi
                for uv, part in zip(B.uv[sel], B.part[sel]):
                    pts = [(x + (u % 1.0001) * t['w'] * k, y + (v % 1.0001) * t['h'] * k) for u, v in uv]
                    d.polygon(pts, outline=PART_COLOUR[part])
        col = (130, 130, 130) if g not in used else (70, 210, 200) if t['fmt'] == 4 else (250, 150, 70)
        d.rectangle([x - 1, y - 1, x + t['w'] * k, y + t['h'] * k], outline=col)
        d.text((x, y + cell + 2), f"{g & 0xFFFFFF:06x} {t['w']}x{t['h']} {'4b' if t['fmt'] == 4 else '8b'}", font=f, fill=D.GOLD)
    return im


def atlas():
    for key in WITNESS:
        M = model(key); B = Body(M)
        a, b = atlas_image(M, B), atlas_image(M, B, overlay=True)
        im = Image.new('RGB', (a.width, a.height + b.height + 50), D.BG); d = ImageDraw.Draw(im)
        d.text((8, 8), f'{key}: the costume images (cyan frame 16 colours, orange 256, grey not read by the combat body, violet = transparent); below, the triangles per body part',
               font=D.font(18), fill=D.INK)
        im.paste(a, (0, 44)); im.paste(b, (0, 50 + a.height))
        save(im, f"atlas-{key.lower().replace(' ', '-')}.png")


def accessories():
    size = (330, 430); cells = []
    best = {}
    for c in C.costumes():
        M = model(c['key']); n = M.skel.n - 111
        if n > best.get(c['name'], (0, None))[0]: best[c['name']] = (n, c['key'])
    for name, (n, key) in best.items():
        M = model(key); B = Body(M); S = guard(M); par = M.skel.par
        roots = sorted({j for j in range(111, M.skel.n) if par[j] < 111})
        def root(j):
            while j >= 111 and par[j] >= 111: j = par[j]
            return j
        col = np.array([D.PALETTE[roots.index(root(int(j))) % len(D.PALETTE)] if j >= 111 else (150, 150, 155) for j in B.domtri])
        drawn = sorted({root(int(j)) for j in B.domtri if j >= 111})
        for yaw, v in ((150, 'back'), (30, 'face')):
            cells.append((B.cell(size, S, mode='col', colour=col, wire=True, yaw=yaw),
                          f'{key} · {n} bones, {len(drawn)} chains · {v}'))
    for i in range(0, len(cells), 24):
        save(D.sheet(cells[i:i + 24], 6, size, 'Own bones (>= 111): one colour per chain, body grey; stance, from the back and the front (the costume that has the most)'),
             f'accessories-{i // 24 + 1}.png')


def shadow():
    size = (520, 470); cells = []
    for key in TRIO:
        M = model(key); B = Body(M); Sh = Body(M, 5)
        cells.append((B.cell(size, None, wire=False, yaw=0), f'{key} · combat body · {len(B.T)} tri'))
        cells.append((Sh.cell(size, None, mode='parts', wire=True, yaw=0), f'{key} · shadow mesh (5) · {len(Sh.T)} tri, per part'))
        S = guard(M)
        cells.append((Sh.cell(size, S, mode='col', colour=np.full((len(Sh.T), 3), 60), wire=False, yaw=30), f'{key} · the shadow in the stance (before the projection on the ground)'))
    save(D.sheet(cells, 3, size, 'Shadow: a separate mesh (subfile 5), posed by the same bones, flattened on the ground by the game'), 'shadow.png')


def texanim():
    cell = (268, 150); cells = []
    for c in C.costumes():
        M = model(c['key']); uses, slots = M.texanim(); names = M.mif(2)['groups']
        for si, sl in enumerate(slots):
            who = sorted({names[uses[u][0]]['name'].split('_O_')[0] for u in sl['uses']})
            tile = Image.new('RGBA', cell, (0, 0, 0, 0)); x = 2
            for g in sl['sources']:
                a = M.image(g); k = max(1, min(120 // a.shape[1], 140 // a.shape[0]))
                pic = Image.fromarray(a[..., :3]).resize((a.shape[1] * k, a.shape[0] * k), Image.NEAREST)
                if x + pic.width > cell[0]: break
                tile.paste(pic, (x, (cell[1] - pic.height) // 2)); x += pic.width + 3
            cells.append((tile, f"{label(c)} · {len(sl['sources'])} var. · {','.join(who)[:18]}"))
    for i in range(0, len(cells), 42):
        save(D.sheet(cells[i:i + 42], 6, cell, 'Texture variants (TEXANIM block of the MIF): the images that can take the place of a costume texture'),
             f'variants-{i // 42 + 1}.png')


def wings():
    """Devil Jin's wings : the soft-bone animation pack (opening, beat), posed by dr_poses.wings on the stance."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import dr_poses as DP, dr_stance as GA
    M = model('Devil Jin c0'); B = Body(M); size = (360, 400)
    stance = GA.stance(C.disc(), 'Devil Jin', images=40)
    A = DP.wings(C.disc(), 'Devil Jin', stance, [111, 112, 113, 114, 115, 116])
    sel = np.array([j in range(111, 117) or p == 'torso' for j, p in zip(B.domtri, B.part)])
    cells = []
    def skin(mats):
        S = np.tile(np.eye(4), (M.skel.n, 1, 1))
        for j, m in enumerate(mats):
            if m is None: continue
            S[j, :3, 0], S[j, :3, 1], S[j, :3, 2] = m[0:3], m[3:6], m[6:9]; S[j, :3, 3] = np.array(m[9:12]) * C.WORLD
        return S
    ref = B.P(skin(A[len(A) // 2])); s, ctr = D.fit(ref, size, yaw=180)
    for i in list(range(0, len(A), 3)):
        cells.append((B.cell(size, skin(A[i]), scale=s * 0.8, centre=ctr, yaw=180), f"pose {i + 1} / {len(A)} · {'opening' if i < 13 else 'beat'}"))
    save(D.sheet(cells, 6, size, 'Devil Jin: the wings played by the soft-bone packet (opening 13 frames, beat 25), from the back'), 'wings-deviljin.png')


COMMANDS = dict(roster=roster, pieces=pieces, joints=joints, hands=hands, handzoom=handzoom, handall=handall,
                heads=heads, faces=faces, facebones=facebones, feet=feet, atlas=atlas, accessories=accessories,
                shadow=shadow, texanim=texanim, wings=wings)


def main():
    todo = sys.argv[1:] or ['all']
    if todo == ['all']: todo = list(COMMANDS)
    for t in todo: COMMANDS[t]()


if __name__ == '__main__':
    main()
