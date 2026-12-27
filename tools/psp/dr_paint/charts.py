"""Unwraps the pieces of a built body (tools/psp/dr_body) into charts, one part of the body at a time.

The body builder gives no texture coordinates: every piece is a tube of rings across a bone. A chart is a set of
faces of one piece laid out flat: a tube cut open (across the image the angle around the bone, measured about
the centre of each ring, in the frame the rings were laid out in ; down the image the place along the bone), or
a flat view for what is not tube (a horn, a flap). Left and right pieces are built as mirror images of each
other, ring for ring, and every chart is laid out in the limb's own frame, so the two sides get the same
coordinates: an image painted for one side fits the other.

A chart only says where each corner of each face sits in the unit square ; part.py gives it a size and a place
on the page, bake.py fills it from DR.

Each part of the body has its function here (the work goes part by part, each one judged alone):

    forearms    per side: the bare arm and the bracelets it wears, or the gauntlet from its edge ring to the wrist, in two charts (the plate over the top and
                the sides, the leather underneath), the elbow (the bands either side of the joint ring), the horn,
                the tongue of the plate
"""
from __future__ import annotations

import math, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / 'dr_body')]
import rules as RU
from shape import unit


class Chart:
    """name ; piece (the drawing piece) ; faces {face number: [(s, t) per corner of B.F[k]['v']]}, s across and t
    down in 0..1 ; kind 'tube' or 'cap' ; how a point of the chart looks for DR's surface (see bake.py) :
    axis (o, a) and the centres of its rings along it for a tube, one inner point for a cap ; width, height : its
    size on the body in millimetres ; side 'D', 'G' or '' ; twin : the name of the same chart on the other side ;
    parts, reach : the parts of DR's body the chart may be painted from and how far from its centre line they
    are looked for ; only : a mask of DR's triangles instead of parts (a horn is painted from the triangles it
    was rebuilt from) ; hide : a mask of DR's triangles the chart does not read (the skin of an elbow does not
    read the plate that covers it : that plate has its own chart) ; base : the name it has without its side
    (the tile two twins may share). A cap chart with an axis reads DR as a tube does, from its centre line."""

    def __init__(s, name, piece, kind, side=''):
        s.name, s.piece, s.kind, s.side = name, piece, kind, side
        s.faces = {}; s.axis = None; s.centres = None; s.inner = None; s.width = s.height = 0.0; s.twin = None
        s.parts = None; s.reach = 1e9; s.only = None; s.hide = None; s.base = name
        s.window = None              # (a, b): its own bake.WINDOW, for a surface with other skin of DR close behind it
        s.cutout = False             # its texels are transparent where DR draws nothing (a chain, a fringe)
        s.repeat = None              # mask of DR's triangles whose image is laid as it is, side by side, on every face
        s.decal = None               # a mark laid texel for texel: dict(image, origin, box, size), see `lay_marks`
        s.direct = None              # a chart read on DR's own image, not baked: dict(image, origin, size), see `direct`
        s.frame = None               # for a tube: the two directions its angles are measured in
        s.span = None                # for a tube: (first place along the axis, last one, cut angle, angle covered)
        s.moved = np.zeros(3)        # how far the builder moved this solid from where DR has it (a horn laid on a wider gauntlet)

    def centre_at(s, t):
        """Point of the tube's centre line at the place t along its axis (array of t -> (n, 3))."""
        ts, cs = s.centres; o, a = s.axis; t = np.asarray(t, float)
        c = np.stack([np.interp(t, ts, cs[:, k]) for k in range(3)], -1)
        over = t - np.clip(t, ts[0], ts[-1])
        return c + over[..., None] * a


def _angles(B, ids, own, frame, centre_line):
    """Angle of each vertex around the tube: about the centre of its own ring when the ring belongs to the tube
    (exactly the angle it was laid out at), else about the tube's centre line at its height."""
    o, a, u, v = frame; out = {}
    for i in ids:
        p = B.V[i]['p']; rn = B.V[i]['ring']
        c = np.array(B.rings[rn]['centre']) if own(rn) else centre_line(float((p - o) @ a))
        d = p - c
        out[i] = math.atan2(float(d @ v), float(d @ u))
    return out


def tube(B, name, piece, side, faces, frame, own, cut, span=2 * math.pi, flip=False, reverse=False):
    """A tube chart of the faces `faces` (numbers in B.F). frame (o, a, u, v) : axis and the two directions angles
    are measured in ; own(ring name) : rings laid out around this axis ; cut : the angle the chart starts at ;
    span : the angle it covers ; flip : the axis runs up the image ; reverse : the angle runs from right to left."""
    o, a, u, v = frame
    rings = sorted(((float((np.array(r['centre']) - o) @ a), np.array(r['centre'])) for n, r in B.rings.items() if own(n)),
                   key=lambda x: x[0])
    ts = np.array([t for t, _ in rings]); cs = np.array([c for _, c in rings])
    ch = Chart(name, piece, 'tube', side); ch.axis = (o, a); ch.centres = (ts, cs)
    def line(t): return ch.centre_at(np.array([t]))[0]
    ids = sorted({i for k in faces for i in B.F[k]['v']})
    ang = _angles(B, ids, own, frame, line)
    tt = {i: float((B.V[i]['p'] - o) @ a) for i in ids}
    # every vertex of a ring sits on one line of the image: the ring's own place along the bone
    for i in ids:
        rn = B.V[i]['ring']
        if own(rn): tt[i] = float((np.array(B.rings[rn]['centre']) - o) @ a)
    t0, t1 = min(tt.values()), max(tt.values())
    for k in faces:
        vs = B.F[k]['v']
        ref = math.atan2(sum(math.sin(ang[i]) for i in vs), sum(math.cos(ang[i]) for i in vs))
        ref = cut + (ref - cut) % (2 * math.pi)
        uv = []
        for i in vs:
            th = ref + (ang[i] - ref + math.pi) % (2 * math.pi) - math.pi
            s_ = min(1.0, max(0.0, (th - cut) / span)); t_ = (tt[i] - t0) / max(t1 - t0, 1e-9)
            uv.append((1.0 - s_ if reverse else s_, 1.0 - t_ if flip else t_))
        ch.faces[k] = uv
    ch.span = (t0, t1, cut, span); ch.frame = (np.asarray(u, float), np.asarray(v, float))
    girths = [B.rings[n]['girth'] for n in B.rings if own(n) and any(B.V[i]['ring'] == n for i in ids)]
    ch.width = float(np.mean(girths)) * span / (2 * math.pi) if girths else 1.0
    ch.height = t1 - t0
    return ch


def cap(B, name, piece, side, faces, u, v, inner):
    """A flat chart: the faces seen along the direction u x v, laid in the box of their corners. Faces that lie
    one over the other in that view (the two sides of a horn) read the same texels."""
    ch = Chart(name, piece, 'cap', side); ch.inner = np.asarray(inner, float); ch.across, ch.down = np.asarray(u, float), np.asarray(v, float)
    ids = sorted({i for k in faces for i in B.F[k]['v']})
    q = {i: ((B.V[i]['p'] - ch.inner) @ u, (B.V[i]['p'] - ch.inner) @ v) for i in ids}
    x0 = min(x for x, _ in q.values()); x1 = max(x for x, _ in q.values())
    y0 = min(y for _, y in q.values()); y1 = max(y for _, y in q.values())
    for k in faces:
        ch.faces[k] = [((q[i][0] - x0) / max(x1 - x0, 1e-9), (q[i][1] - y0) / max(y1 - y0, 1e-9)) for i in B.F[k]['v']]
    ch.width, ch.height = x1 - x0, y1 - y0
    return ch


def corners(chart, size):
    """Integer texel coordinates of each corner inside a tile of `size` (w, h) texels : {face: [(x, y)]}. A corner
    is a texel index (0 .. w - 1, 0 .. h - 1), as the game's polygons store them."""
    w, h = size
    return {k: [(int(round(s_ * (w - 1))), int(round(t_ * (h - 1)))) for s_, t_ in uv] for k, uv in chart.faces.items()}


def drawn(B):
    """{piece: [face numbers]} : the faces each piece draws (the last piece of their vertices in the drawing order)."""
    rank = {p: RU.DRAW.index(RU.PIECES[p][0][0]) for p in RU.PIECES}; out = {}
    for k, f in enumerate(B.F): out.setdefault(B.drawer(f, rank), []).append(k)
    return out


# ------------------------------------------------------------------------------------------- parts
def forearms(B):
    """Charts of the two forearm pieces. Per side :
        forearm_*.plate      the gauntlet from its edge ring to the wrist, the two thirds of the tube centred
                             on the top of the arm (DR's plate) ;
        forearm_*.under      the third underneath (DR's leather and its bone clasps) : another material, drawn
                             by DR at another fineness, so another image and another palette ;
        forearm_*.elbow      the two bands either side of the joint ring, which the forearm draws (skin of the
                             elbow up to the edge of the gauntlet), cut along the underside of the arm ;
        forearm_*.skin, forearm_*.bracelets    when the forearm wears bracelets and no gauntlet: the arm from the
                             band over the elbow to the bracelets, and the bracelets with the step they stand on ;
        forearm_*.horn       the horn seen from above, its upper and lower sides on the same texels ;
        forearm_*.tongue     the tongue of the plate, flat."""
    L = RU.LIMBS['arm']; D = drawn(B); out = {}
    for side, sx in RU.SIDE_SUFFIX.items():
        piece = 'forearm' + sx
        if piece not in D: continue
        fr = B.limb_frames('arm', side)[1]; frame = (fr['pa'], fr['a'], fr['u'], fr['v'])
        own = (lambda n, p=f'arm{sx}.': n.startswith(p))
        cf = B.cuffs.get(piece) or {}; wn = getattr(B, 'worn', {}).get(piece)
        if wn and not cf:
            t_on = B.rings[wn['ring']]['t']; other = RU.SIDE_SUFFIX['G' if side == 'D' else 'D']
            on = [k for k in D[piece] if all(B.rings[B.V[i]['ring']].get('bone') == 1 and B.rings[B.V[i]['ring']]['t'] >= t_on for i in B.F[k]['v'])]
            for base, fs in (('skin', [k for k in D[piece] if k not in on]), ('bracelets', on)):
                ch = tube(B, f'{piece}.{base}', piece, side, fs, frame, own, cut=math.pi)
                ch.base = f'forearm.{base}'; ch.twin = f'forearm{other}.{base}'; out[ch.name] = ch
                ch.parts = tuple(L['parts']); ch.reach = L['reach'] * B.scale
                if base == 'skin': ch.hide = wn['mask']
            continue
        horn = set(cf.get('horn_faces', ())); tongue = set(cf.get('tongue_faces', ()))
        edge = cf.get('ring') or next(n for n, r in B.rings.items() if own(n) and r.get('kind') == 'post')
        t_edge = B.rings[edge]['t']
        behind, ahead = [], []
        for k in D[piece]:
            if k in horn or k in tongue: continue
            rs = [B.rings[B.V[i]['ring']] for i in B.F[k]['v']]
            (ahead if all(r.get('bone') == 1 and r['t'] >= t_edge for r in rs) else behind).append(k)
        other = RU.SIDE_SUFFIX['G' if side == 'D' else 'D']
        def add(ch, base):
            ch.base = f'forearm.{base}'; ch.twin = f'forearm{other}.{base}'; out[ch.name] = ch; return ch
        whole = tube(B, piece, piece, side, ahead, frame, own, cut=math.pi)          # where each face of the gauntlet is around the bone
        low = [k for k in ahead if abs(np.mean([s_ for s_, _ in whole.faces[k]]) - 0.5) > 1 / 3]
        top = [k for k in ahead if k not in low]; third = 2 * math.pi / 3
        for base, fs, cut, span in (('plate', top, -third, 2 * third), ('under', low, third, third), ('elbow', behind, math.pi, 2 * math.pi)):
            if not fs: continue
            ch = add(tube(B, f'{piece}.{base}', piece, side, fs, frame, own, cut=cut, span=span), base)
            ch.parts = tuple(L['parts']); ch.reach = L['reach'] * B.scale
            if base == 'elbow': ch.hide = cf.get('tongue')
            line = ch
        if horn:
            ids = sorted({i for k in horn for i in B.F[k]['v']}); X = np.array([B.V[i]['p'] for i in ids]); c = X.mean(0)
            ch = add(cap(B, f'{piece}.horn', piece, side, sorted(horn), fr['a'], fr['v'], c), 'horn')
            ch.only = cf['horn']; ch.reach = float(np.linalg.norm(X - c, axis=1).max()) * 3; ch.moved = np.asarray(cf['horn_moved'], float)
        if tongue:
            ids = sorted({i for k in tongue for i in B.F[k]['v']}); X = np.array([B.V[i]['p'] for i in ids])
            centre = np.array(B.rings[edge]['centre']); c = X.mean(0)
            inner = centre + ((c - centre) @ fr['a']) * fr['a']                 # on the bone, under the tongue
            n = unit(c - inner); w = unit(np.cross(n, fr['a']))                 # across the tongue
            if w @ fr['v'] < 0: w = -w
            ch = add(cap(B, f'{piece}.tongue', piece, side, sorted(tongue), fr['a'], w, inner), 'tongue')
            ch.only = cf['cloth']; ch.reach = L['reach'] * B.scale; ch.axis, ch.centres = line.axis, line.centres
    return out


def split(chart, faces, name):
    """Takes `faces` out of a chart into a chart of their own (name), laid over the whole of its image: the same
    unwrapping, cropped to those faces. For a detail DR paints much finer than its surroundings (a mark on an arm):
    Namco gives such a detail an image of its own."""
    import copy
    new = copy.copy(chart); new.name = name; new.twin = None
    uv = {k: chart.faces[k] for k in faces}
    S = np.array([p for c in uv.values() for p in c]); lo = S.min(0); ext = np.maximum(S.max(0) - lo, 1e-9)
    new.faces = {k: [((s_ - lo[0]) / ext[0], (t_ - lo[1]) / ext[1]) for s_, t_ in c] for k, c in uv.items()}
    new.width, new.height = chart.width * ext[0], chart.height * ext[1]
    chart.faces = {k: c for k, c in chart.faces.items() if k not in uv}
    return new


MARK_NEAR = 60.0     # a face whose middle is farther than this from DR's mark (mm at scale 1) is not under it
# Steps of the drawing order a mark's polygons are brought forward by: they lie in the faces they cover. Measured on
# Devil Jin's left arm (six frames of the moveset, eight views): without any, 84 % of the mark's pixels show (the face
# under it is sometimes drawn after it) ; 1 step 99.7 %, 2 steps 99.9 % and the fewest pixels in the wrong order ;
# 40 steps put the mark in front of what should hide it (15 % of the arm in the worst view).
MARK_BIAS = 2


def lay_marks(B, limb='arm', bone=0):
    """Lays the marks DR paints over the upper bone of a limb (a tattoo: triangles drawn with alpha over the skin,
    that do not go round the bone) as polygons of the built body, and returns nothing: B.marks[piece] = dict(mask,
    faces, corners {face: [(x, y) texel of the tile per vertex]}, image, origin, box, size).

    A mark is drawn with strokes one or two texels wide. Baked onto another grid, even one as fine, its strokes
    merge and its edges tear ; and laid on the whole faces it touches, at its own grain, it would spend most of
    its tile on bare skin. So the mark gets polygons of its own, lying in the faces of the tube, that cover the
    part of DR's image that is drawn and nothing more: a texel of their tile is a texel of DR's image.
      - each vertex of a face under the mark takes the place DR's own mapping gives it (carried on from the
        nearest triangle of the mark when the vertex lies beside it) ;
      - in each face, the stretch that falls inside the drawn box of the image becomes one polygon, drawn after
        the face it lies in (a step forward in the drawing order) and lit as that face is.
    The mark is taken whole, whatever bone DR hangs each of its triangles on (the top of a mark on an arm is
    weighed on the shoulder: by weight, the arm would only show its lower half)."""
    import handpaint as HP
    src = B.src; L = RU.LIMBS[limb]; D = drawn(B); B.marks = getattr(B, 'marks', {})
    for side, sx in RU.SIDE_SUFFIX.items():
        piece = L['pieces'][bone] + sx
        if piece not in D or piece in B.marks: continue
        lp = B.loops.get(piece)
        laid = (src.tpart == RU.PIECES[piece][1]) & (src.tside == side) & (src.tblend == 1)
        if lp: laid &= ~lp['mask']
        if not laid.any(): continue
        marks = np.isin(src.tobj, np.unique(src.tobj[laid])) & (src.tside == side) & (src.tblend == 1)
        if lp: marks &= ~lp['mask']
        idx = np.nonzero(marks)[0]; Pm = src.P[idx]
        g = src.M.gidx(src.m.objects[int(np.bincount(src.tobj[idx]).argmax())]['tag'], 0); im = src.M.image(g); H, W = im.shape[:2]
        UV = src.m.UV[src.T[idx]] * np.array([W, H], float)
        # the box of DR's image that is drawn, in the texels the mark's triangles read (DR repeats the image)
        x0, y0 = int(np.floor(UV[..., 0].min())), int(np.floor(UV[..., 1].min())); x1, y1 = int(np.ceil(UV[..., 0].max())), int(np.ceil(UV[..., 1].max()))
        x1, y1 = min(x1, x0 + W), min(y1, y0 + H)                               # a mark is drawn once: past one image, DR's repeat of it
        ink = im[np.arange(y0, y1)[:, None] % H, np.arange(x0, x1)[None, :] % W, 3] > 8
        ys, xs = np.nonzero(ink)
        if not len(ys): continue
        box = [x0 + int(xs.min()) - 1, y0 + int(ys.min()) - 1, x0 + int(xs.max()) + 2, y0 + int(ys.max()) + 2]
        box[2] += -(box[2] - box[0]) % 4; w, h = box[2] - box[0], box[3] - box[1]
        hosts = [k for k in D[piece] if not B.F[k]['free'] and len(B.F[k]['v']) == 4]
        at = {}
        for i in sorted({i for k in hosts for i in B.F[k]['v']}):
            d, Wt = HP.closest_all(Pm, B.V[i]['p']); n = int(d.argmin())
            at[i] = HP.beyond(Pm[n], UV[n], B.V[i]['p'], Wt[n], most=3.0) - 0.5   # a texel's centre is its number
        N = B.normals(); pts = []; like = []; where = {}; quads = []; g_ = np.linspace(0, 1, 33)
        for k in hosts:
            v = B.F[k]['v']
            Q = np.array([B.V[i]['p'] for i in v]); T = np.array([at[i] for i in v])
            if HP.closest_all(Pm, Q.mean(0))[0].min() > MARK_NEAR * B.scale: continue       # not under the mark: the far side of the arm
            mix = lambda a_, b_: np.array([(1 - a_) * (1 - b_), a_ * (1 - b_), a_ * b_, (1 - a_) * b_])        # weights of v0..v3
            A_, B_ = np.meshgrid(g_, g_, indexing='ij'); Wm = np.stack([(1 - A_) * (1 - B_), A_ * (1 - B_), A_ * B_, (1 - A_) * B_], -1)
            uv = Wm @ T; inside = (uv[..., 0] >= box[0]) & (uv[..., 0] <= box[2] - 1) & (uv[..., 1] >= box[1]) & (uv[..., 1] <= box[3] - 1)
            if inside.sum() < 4: continue
            ia, ib = np.nonzero(inside); a0, a1, b0, b1 = g_[ia.min()], g_[ia.max()], g_[ib.min()], g_[ib.max()]
            # only where DR draws: a face that only reaches the empty margin of the box gets nothing
            cell = np.rint(uv[inside]).astype(int)
            if (im[cell[:, 1] % H, cell[:, 0] % W, 3] > 8).sum() < 3: continue
            ids = []; tex = []
            for a_, b_ in ((a0, b0), (a1, b0), (a1, b1), (a0, b1)):
                wgt = mix(a_, b_); q = wgt @ Q; key = tuple(np.round(q, 1))
                if key not in where: where[key] = len(pts); pts.append(q); like.append((list(v), wgt.tolist()))
                ids.append(where[key]); c = np.rint(wgt @ T).astype(int)
                tex.append((int(np.clip(c[0] - box[0], 0, w - 1)), int(np.clip(c[1] - box[1], 0, h - 1))))
            quads.append((ids, tex, Q.mean(0)))
        if not quads: continue
        fr = B.limb_frames(limb, side)[bone]
        ring = B.ring(f'mark.{piece}', pts, (piece,), kind='mark', girth=0.0, dr_girth=0.0, centre=np.mean(pts, 0).tolist())
        for i, (vs, wgt) in zip(ring, like): B.V[i]['like'] = (vs, wgt)          # lit as the face it lies in
        faces = []; corners = {}
        for ids, tex, c in quads:
            inside = fr['pa'] + ((c - fr['pa']) @ fr['a']) * fr['a']
            vs = [ring[i] for i in ids]; B.face(vs, inside, bias=MARK_BIAS); f = B.F[-1]; f['free'] = True
            corners[len(B.F) - 1] = [tex[vs.index(i)] for i in f['v']]; faces.append(len(B.F) - 1)
        B.marks[piece] = dict(mask=marks, faces=faces, corners=corners, image=g, origin=(box[0], box[1]), box=tuple(box), size=(w, h))


def arms(B):
    """Charts of the two upper arm pieces. Per side :
        arm_*.skin    the tube, cut along the underside of the arm ; it reads DR's opaque skin alone ;
        arm_*.mark    the polygons laid for a painted mark (a tattoo, see `lay_marks`) : their tile is DR's own
                      image of the mark, texel for texel, over the skin baked under it ;
        arm_*.chain   the band of a chain worn round the arm: every face reads DR's own image of a link, laid
                      side by side as many times as the tile is wide, cut out where DR's image is.
    Without the mark and the chain, the two arms are the same skin: one image may serve both."""
    L = RU.LIMBS['arm']; D = drawn(B); out = {}; src = B.src
    for side, sx in RU.SIDE_SUFFIX.items():
        piece = 'arm' + sx
        if piece not in D: continue
        fr = B.limb_frames('arm', side)[0]; frame = (fr['pa'], fr['a'], fr['u'], fr['v'])
        own = (lambda n, p=f'arm{sx}.': n.startswith(p))
        other = RU.SIDE_SUFFIX['G' if side == 'D' else 'D']
        lp = B.loops.get(piece); band = set(lp['faces']) if lp else set()
        laid = (src.tpart == RU.PIECES[piece][1]) & (src.tside == side) & (src.tblend == 1)
        own_faces = band | set(getattr(B, 'marks', {}).get(piece, {}).get('faces', ()))
        skin = tube(B, f'{piece}.skin', piece, side, [k for k in D[piece] if k not in own_faces], frame, own, cut=math.pi)
        skin.base = 'arm.skin'; skin.twin = f'arm{other}.skin'; skin.parts = tuple(L['parts']); skin.reach = L['reach'] * B.scale
        cuff = B.cuffs.get('forearm' + sx)             # the gauntlet's tongue and horn lie over the arm: not its skin
        skin.hide = laid | cuff['garment'] if cuff else laid; out[skin.name] = skin
        mk = getattr(B, 'marks', {}).get(piece)
        if mk:
            skin.hide = skin.hide | mk['mask']
            m = tube(B, f'{piece}.mark', piece, side, mk['faces'], frame, own, cut=math.pi)       # for the bake of the skin under it
            w, h = mk['size']; m.faces = {k: [(x / (w - 1), y / (h - 1)) for x, y in mk['corners'][k]] for k in mk['faces']}
            m.base = 'arm.mark'; m.twin = f'arm{other}.mark'; m.parts = skin.parts; m.reach = skin.reach; m.hide = skin.hide
            m.decal = dict(image=mk['image'], origin=mk['origin'], box=mk['box'], size=mk['size'])
            X = np.array([B.V[i]['p'] for k in mk['faces'] for i in B.F[k]['v']]) - fr['pa']; along = X @ fr['a']; rad = X - along[:, None] * fr['a']
            arc = float(np.ptp(np.unwrap(np.sort(np.arctan2(rad @ fr['v'], rad @ fr['u'])))) * np.linalg.norm(rad, axis=1).mean())
            m.width, m.height = (arc, float(np.ptp(along))) if h >= w else (float(np.ptp(along)), arc); out[m.name] = m
        if lp:
            ch = tube(B, f'{piece}.chain', piece, side, sorted(band), frame, own, cut=math.pi)
            ch.base = 'arm.chain'; ch.twin = f'arm{other}.chain'; ch.only = lp['mask']; ch.reach = L['reach'] * B.scale
            ch.width = lp['girth']; ch.cutout = True; ch.repeat = lp['mask']
            # DR draws a chain with one small image of a link, repeated: every face of the band reads the whole tile
            for k, uv in ch.faces.items():
                a = np.array(uv); lo = a[:, 0].min(); ext = max(a[:, 0].max() - lo, 1e-9)
                ch.faces[k] = [((s_ - lo) / ext, t_) for s_, t_ in uv]
            out[ch.name] = ch
    return out


UP = np.array([0.0, 1.0, 0.0]); FWD = np.array([0.0, 0.0, 1.0]); LEFT = np.array([1.0, 0.0, 0.0])
TORSO_RINGS = ('waist', 'navel', 'belly', 'under', 'chest', 'armpit', 'pec', 'shoulder', 'neck')


def direct(B, name, piece, faces, parts):
    """A chart that is not baked: its faces read DR's own image where DR's own surface reads it, so DR's texels
    come as they are (a mark drawn one texel wide stays one texel wide). For a surface DR paints with one image
    in one piece (a bare trunk: half of it unwrapped from the front middle to the back middle, read in mirror by
    the other half).
      - the image is the one of the opaque object most of the faces lie on, among DR's `parts` ;
      - DR's image is cut in islands ; on each side of the body the faces read the island most of their surface
        lies on (a face near a shoulder would otherwise jump to the island of the arm) ;
      - each vertex takes the place DR's own mapping gives it, carried on from the nearest triangle of that
        island when the vertex lies beside it (handpaint.beyond).
    chart.direct : dict(image, origin : the DR texel the tile's first texel is, size)."""
    import handpaint as HP
    src = B.src; hips = src.joint(1)
    cand = np.nonzero(np.isin(src.tpart, parts) & (src.tblend == 0))[0]
    centre = {k: np.mean([B.V[i]['p'] for i in B.F[k]['v']], 0) for k in faces}
    near = {k: int(cand[HP.closest_all(src.P[cand], c)[0].argmin()]) for k, c in centre.items()}
    obj = int(np.bincount(src.tobj[list(near.values())]).argmax())
    idx = np.nonzero((src.tobj == obj) & (src.tblend == 0))[0]; Pm = src.P[idx]
    g = src.M.gidx(src.m.objects[obj]['tag'], 0); im = src.M.image(g); H, W = im.shape[:2]
    UV = src.m.UV[src.T[idx]] * np.array([W, H], float)
    # islands of DR's image: triangles joined by a corner that is the same point of the body and, within a texel
    # and a half, the same place on the image (DR's mesh repeats its vertices from strip to strip: their numbers
    # say nothing, and two copies of a vertex differ by a fraction of a texel)
    n3 = len(Pm) * 3; parent = list(range(n3)); at = {}
    def find(a_):
        while parent[a_] != a_: parent[a_] = parent[parent[a_]]; a_ = parent[a_]
        return a_
    for k_ in range(len(Pm)):
        parent[find(3 * k_ + 1)] = find(3 * k_); parent[find(3 * k_ + 2)] = find(3 * k_)
        for c_ in range(3): at.setdefault(tuple(np.round(Pm[k_, c_] / 0.5).astype(int)), []).append(3 * k_ + c_)
    flat = UV.reshape(-1, 2)
    for same in at.values():                                   # the corners at one point of the body
        for i_ in same[1:]:
            for j_ in same:
                if j_ == i_: break
                if np.abs(flat[i_] - flat[j_]).max() < 1.5: parent[find(i_)] = find(j_)
    ids = np.arange(n3).reshape(-1, 3)
    isl = np.array([find(a_) for a_ in ids[:, 0]])
    area = lambda k: float(np.linalg.norm(np.cross(B.V[B.F[k]['v'][1]]['p'] - B.V[B.F[k]['v'][0]]['p'], B.V[B.F[k]['v'][2]]['p'] - B.V[B.F[k]['v'][0]]['p'])))
    side_of = lambda c: 'D' if c[0] < hips[0] else 'G'
    # the islands the surface is painted from: those a fair share of it lies on (a sliver of the image read by one
    # triangle near a shoulder is not one). A face reads the island its middle lies on, or the nearest of those.
    votes = {}
    own_isl = {k: int(isl[HP.closest_all(Pm, c)[0].argmin()]) for k, c in centre.items()}
    for k, i in own_isl.items(): votes[i] = votes.get(i, 0.0) + area(k)
    fair = [i for i, v in votes.items() if v >= 0.05 * sum(votes.values())]
    place = {}
    for k in faces:
        i = own_isl[k]
        if i not in fair: i = min(fair, key=lambda j: HP.closest_all(Pm[isl == j], centre[k])[0].min())
        sel = np.nonzero(isl == i)[0]; uv = []
        for v_ in B.F[k]['v']:
            d, Wt = HP.closest_all(Pm[sel], B.V[v_]['p']); n = int(d.argmin())
            uv.append(HP.beyond(Pm[sel[n]], UV[sel[n]], B.V[v_]['p'], Wt[n], most=2.0) - 0.5)
        place[k] = np.array(uv)
    best = {j: j for j in fair}
    # a vertex beside the island is read on the island's edge: the tile is never wider than the island itself
    own = np.concatenate([UV[isl == i].reshape(-1, 2) for i in set(best.values())]); lo = np.floor(own.min(0)); hi = np.ceil(own.max(0)) - 1
    for k in place: place[k] = np.clip(place[k], lo, hi)
    A = np.concatenate(list(place.values())); A[:, 0] = np.clip(A[:, 0], 0, W - 1); A[:, 1] = np.clip(A[:, 1], 0, H - 1)
    x0, y0 = int(np.floor(A[:, 0].min())), int(np.floor(A[:, 1].min())); x1, y1 = int(np.ceil(A[:, 0].max())) + 1, int(np.ceil(A[:, 1].max())) + 1
    x1 += -(x1 - x0) % 4
    if x1 > W: x0 -= x1 - W; x1 = W
    w, h = x1 - x0, y1 - y0
    ch = Chart(name, piece, 'direct'); ch.direct = dict(image=g, origin=(x0, y0), size=(w, h))
    for k, uv in place.items():
        ch.faces[k] = [(float(np.clip(np.rint(u_) - x0, 0, w - 1)) / (w - 1), float(np.clip(np.rint(v_) - y0, 0, h - 1)) / (h - 1)) for u_, v_ in uv]
    X = np.array([B.V[i]['p'] for k in faces for i in B.F[k]['v']]); ch.width = float(np.ptp(X[:, 0])); ch.height = float(np.ptp(X[:, 1]))
    return ch


def chest(B):
    """The chart of the torso: every face of the trunk above the waist ring, whichever piece draws it (the band over
    the waist is drawn by the pelvis piece, as in TTT1 ; it is skin of the torso all the same). DR paints a bare
    trunk with one image, half of it unwrapped in one piece and read in mirror: the torso reads that image as it
    is (see `direct`), one tile for the front, the back and both sides.
        chest.skin"""
    top = {f'trunk.{k}' for k in TORSO_RINGS} | {'head.collar'}        # the collar up to the ring welded to the head is skin of the torso
    faces = [k for k, f in enumerate(B.F) if not f['free'] and all(B.V[i]['ring'] in top for i in f['v'])]
    # the step between the skin and the edge of the garment of the pelvis is skin: the body goes on down inside the
    # garment. Painted as the dark inside of the waistband, it showed as a dark band 30 mm high over the belt as
    # soon as the torso leant away from it.
    # A step that goes down inside cloths wound round the waist is theirs instead (see `wraps`).
    if getattr(B, 'belt', None) and B.belt.get('lid_faces') and not lining(B): faces += B.belt['lid_faces']; B.belt['step_is_skin'] = True
    ch = direct(B, 'chest.skin', 'chest', faces, ('torso', 'pelvis', 'head')); ch.base = 'chest.skin'
    return {ch.name: ch}


def chest_halves(B, spec):
    """The charts of a torso that wears a garment (paint recipe, parts.chest.halves): DR paints it with an image per cloth, a
    lace, a zip and a fringe laid over them, so nothing can be read as it is and the torso is baked. A chart a quarter turn
    wide for the front and the back of each side ; the two sides are twins, laid out from the middle line outwards, and share
    one image when the garment is the same on both. The garment of the pelvis is not read: its belt stands over the edge.
        chest.front, chest.back             with `cut` ({front, back: the name of a ring of the trunk}) each is two, .low under that ring and
                                            .up over it: 16 colours for the garment and 16 for its edge and the skin ;
                                            "edge" for a ring: the edge of the garment itself (dr_body recipe, trunk.follow)
    spec: hide: numbers of DR's objects the images do not show (drawn as polygons laid over the garment) ; cut ; middle: {chart: [degrees, share]}: the first `degrees` from the middle line take that share of the image's
    width (a lace down the front is drawn finer than the cloth beside it) ; strip: {chart: degrees}: the faces within that many
    degrees of the middle line have an image of their own, <chart>.mid, with more lines than the cloth beside them."""
    top = {f'trunk.{k}' for k in TORSO_RINGS} | {'head.collar', 'trunk.edge', 'trunk.notch'}; cutting = ('trunk.edge', 'trunk.notch'); src = B.src; cuts = spec.get('cut', {})
    faces = [k for k, f in enumerate(B.F) if not f['free'] and all(B.V[i]['ring'] in top for i in f['v'])]
    # the step over the edge of the garment of the pelvis: the torso's garment goes on down inside it (see `chest`)
    if getattr(B, 'belt', None) and B.belt.get('lid_faces') and not lining(B): faces += B.belt['lid_faces']; B.belt['step_is_skin'] = True; top.add('trunk.belt')
    for r in cuts.values():
        if r == 'edge' and getattr(B, 'edge', None): continue
        if f'trunk.{r}' not in B.rings: raise SystemExit(f'paint recipe, chest.halves: no ring {r} on the trunk')
    frame = (src.joint(1), UP, FWD, LEFT); q = math.pi / 2; out = {}; where = {}
    level = {face: B.rings[f'trunk.{r}']['y'] if r != 'edge' else 'edge' for face, r in cuts.items()}
    def high(face, k, y):                                           # over the ring, or over the edge of the garment
        if level[face] != 'edge': return y > level[face]
        if B.F[k].get('half'): return B.F[k]['half'] == 'up'
        e = B.edge(np.mean([B.V[i]['p'] for i in B.F[k]['v']], axis=0)); return e is None or y > e[1]
    for k in faces:
        X = [B.V[i]['p'] - np.asarray(B.rings[B.V[i]['ring']]['centre'], float) for i in B.F[k].get('of', B.F[k]['v'])]; c = np.mean(X, axis=0)
        y = float(np.mean([B.V[i]['p'][1] for i in B.F[k]['v']]))
        face = 'front' if c @ FWD > 0 else 'back'
        half = '' if face not in level else '.up' if high(face, k, y) else '.low'
        if B.F[k].get('notch'): where.setdefault(('notch', '', 'G' if c @ LEFT > 0 else 'D'), []).append(k); continue
        if abs(math.atan2(c @ LEFT, abs(c @ FWD))) < math.radians(spec.get('strip', {}).get(f'chest.{face}{half}', 0)): half += '.mid'
        where.setdefault((face, half, 'G' if c @ LEFT > 0 else 'D'), []).append(k)
    notch = (B.recipe.get('trunk') or {}).get('notch')
    for (face, half, side), fs in sorted(where.items()):
        if face == 'notch':                                                # the opening in the flank of the garment (dr_body recipe, trunk.notch): the skin alone is read
            a0, a1 = (math.radians(f_(q_[0] for q_ in notch['path'])) for f_ in (min, max)); sx = RU.SIDE_SUFFIX[side]
            ch = tube(B, f'chest.notch{sx}', 'chest', side, fs, frame, lambda n: n == 'trunk.belly', cut=a0 if side == 'G' else -a1, span=a1 - a0, flip=True, reverse=side == 'D')
            ch.base = 'chest.notch'; ch.twin = f"chest.notch{RU.SIDE_SUFFIX['G' if side == 'D' else 'D']}"; ch.width = 2.0 * math.degrees(a1 - a0)
            ch.parts = ('torso', 'pelvis'); ch.only = np.isin(src.tobj, notch['skin']); out[ch.name] = ch; continue
        cut = {('front', 'G'): 0.0, ('front', 'D'): -q, ('back', 'G'): q, ('back', 'D'): -2 * q}[(face, side)]; sx = RU.SIDE_SUFFIX[side]
        ch = tube(B, f'chest.{face}{half}{sx}', 'chest', side, fs, frame, lambda n: n in top and n not in cutting, cut=cut, span=q, flip=True, reverse=side == 'D')
        ch.base = f'chest.{face}{half}'; ch.twin = f"chest.{face}{half}{RU.SIDE_SUFFIX['G' if side == 'D' else 'D']}"
        ch.parts = ('torso', 'pelvis', 'shoulders', 'head'); ch.hide = getattr(B, 'pelvis_garment', None)
        if spec.get('hide'): ch.hide = np.isin(src.tobj, spec['hide']) | (ch.hide if ch.hide is not None else False)
        if level.get(face) == 'edge':                                      # the garment's edge is one line of the image: the first under it, the last over it
            ch.faces = {k: [(s_, t_) if B.V[i]['ring'] != 'trunk.edge' else (s_, float(half.startswith('.up'))) for i, (s_, t_) in zip(B.F[k]['v'], uv)] for k, uv in ch.faces.items()}
        if notch:                                                          # a vertex of the opening lies between the lines of the two ends of its side
            ch.hide = np.isin(src.tobj, notch['skin']) | (ch.hide if ch.hide is not None else False)
            def line(i):
                n = B.V[i]['ring']; return float(half.startswith('.up')) if n == 'trunk.edge' else 1 - ((np.array(B.rings[n]['centre']) - frame[0]) @ UP - ch.span[0]) / (ch.span[1] - ch.span[0])
            def between(i, t_): m = B.V[i].get('mix'); return t_ if m is None else float(np.clip(line(m[0]) + m[2] * (line(m[1]) - line(m[0])), 0, 1))
            ch.faces = {k: [(s_, between(i, t_)) for i, (s_, t_) in zip(B.F[k]['v'], uv)] for k, uv in ch.faces.items()}
        if ch.base.removesuffix('.mid') in spec.get('strip', {}):         # the strip and what is left beside it fill their own images
            a = [s_ for uv in ch.faces.values() for s_, _ in uv]; lo, hi = min(a), max(a); ch.width *= hi - lo
            ch.faces = {k: [((s_ - lo) / (hi - lo), t_) for s_, t_ in uv] for k, uv in ch.faces.items()}
        if ch.base in spec.get('middle', {}):
            deg, share = spec['middle'][ch.base]; at = [0.0, deg / 90.0, 1.0]; to = [0.0, share, 1.0]
            if face == 'back': at, to = [0.0, 1 - deg / 90.0, 1.0], [0.0, 1 - share, 1.0]
            ch.faces = {k: [(float(np.interp(s_, at, to)), t_) for s_, t_ in uv] for k, uv in ch.faces.items()}
        out[ch.name] = ch
    return out


def shoulders(B):
    """Charts of the two shoulder pieces: the band between the trunk's socket and the ring at the shoulder joint
    (with its middle loop, if it has one), unwrapped as a tube round the upper arm's bone carried back into the
    trunk, cut along the armpit. It reads DR's opaque skin on that side, the trunk's included (the fold of the
    armpit is weighed on the torso). The two shoulders are the same skin: one image may serve both.
        shoulder_*.skin"""
    L = RU.LIMBS['arm']; D = drawn(B); out = {}; src = B.src
    for side, sx in RU.SIDE_SUFFIX.items():
        piece = 'shoulder' + sx
        if piece not in D: continue
        fr = B.limb_frames('arm', side)[0]; frame = (fr['pa'], fr['a'], fr['u'], fr['v'])
        own = (lambda n, p=f'arm{sx}.': n.startswith(p))
        other = RU.SIDE_SUFFIX['G' if side == 'D' else 'D']
        # not the faces of the trapezius the piece draws because a vertex of theirs is welded to it: they are skin of the torso (chest chart)
        mine = [k for k in D[piece] if not B.F[k]['free'] and not all(B.V[i]['ring'].startswith(('trunk.', 'head.')) for i in B.F[k]['v'])]
        ch = tube(B, f'{piece}.skin', piece, side, mine, frame, own, cut=math.pi)
        ch.base = 'shoulder.skin'; ch.twin = f'shoulder{other}.skin'
        ch.parts = tuple(L['parts']) + ('torso',); ch.reach = L['reach'] * B.scale
        ch.hide = src.tblend != 0                      # a mark or a chain laid over the skin has its own polygons
        # around: the outline of the piece halfway along it, not the ring at the joint alone
        X = np.array([B.V[i]['p'] for k in ch.faces for i in B.F[k]['v']]) - fr['pa']; rad = X - (X @ fr['a'])[:, None] * fr['a']
        ch.width = float(2 * math.pi * np.linalg.norm(rad, axis=1).mean())
        out[ch.name] = ch
    return out


PELVIS_RINGS = ('crotch', 'hips', 'seat', 'beltlow', 'belt')
SAME_IMAGE = 4.0     # two images of a garment are one when the texels the faces read differ by less than this (0..255)


def pelvis(B):
    """Charts of the pelvis: the garment from the crotch ring to its edge, the step between its edge and the skin,
    what the belt carries (body.garment_detail). Nothing is baked: a belt, its stitching and its studs are drawn
    one texel wide.
        pelvis.front, pelvis.back   every face reads the image of the garment's object it lies on, where DR's own
                    surface reads it (as `direct`: an island of the image per face, the mapping carried on beside
                    it). DR paints the two sides of a pair of trousers with an image each, alike down to the top
                    of the thighs: the images that are the same over the texels read make one tile. The loose
                    end of the belt keeps DR's own coordinates ; the faces of the step all read the one texel
                    DR paints the inside of the waistband with.
        pelvis.buckle               the plate DR lays over the belt, with its own image as it is, cut out where
                    that image is clear."""
    import handpaint as HP
    if getattr(B, 'wraps', None): return wraps(B)
    det = B.belt; src = B.src
    if det and not det.get('loops') and (B.recipe.get('trunk') or {}).get('worn'): return trousers(B)
    if not det or not det.get('loops'): raise SystemExit('pelvis: this garment has no recipe for its waist (dr_body recipe, trunk.waistband)')
    names = {f'trunk.{k}' for k in PELVIS_RINGS}
    mine = lambda r: r in names or r.startswith('relief.pelvis.stud')
    faces = [k for k, f in enumerate(B.F) if not f['free'] and all(mine(B.V[i]['ring']) for i in f['v'])]
    idx = np.nonzero(det['cloth'])[0]; Pm = src.P[idx]; ob = src.tobj[idx]
    img = {int(o): src.M.image(src.M.gidx(src.m.objects[int(o)]['tag'], 0)) for o in set(ob.tolist()) | {int(o) for o in src.tobj[det['lid']]}}
    wh = np.array([[img[int(o)].shape[1], img[int(o)].shape[0]] for o in ob], float); UV = src.m.UV[src.T[idx]] * wh[:, None, :]
    # islands of each image (see `direct`)
    n3 = len(Pm) * 3; parent = list(range(n3)); at = {}
    def find(a_):
        while parent[a_] != a_: parent[a_] = parent[parent[a_]]; a_ = parent[a_]
        return a_
    for k_ in range(len(Pm)):
        parent[find(3 * k_ + 1)] = find(3 * k_); parent[find(3 * k_ + 2)] = find(3 * k_)
        for c_ in range(3): at.setdefault((int(ob[k_]),) + tuple(np.round(Pm[k_, c_] / 0.5).astype(int)), []).append(3 * k_ + c_)
    flat = UV.reshape(-1, 2)
    for same in at.values():
        for i_ in same[1:]:
            for j_ in same:
                if j_ == i_: break
                if np.abs(flat[i_] - flat[j_]).max() < 1.5: parent[find(i_)] = find(j_)
    isl = np.array([find(3 * k_) for k_ in range(len(Pm))])
    place = {}; obj_of = {}
    for k in faces:
        c = np.mean([B.V[i]['p'] for i in B.F[k]['v']], 0); n = int(HP.closest_all(Pm, c)[0].argmin())
        sel = np.nonzero(isl == isl[n])[0]; uv = []
        for v_ in B.F[k]['v']:
            d, Wt = HP.closest_all(Pm[sel], B.V[v_]['p']); m = int(d.argmin())
            uv.append(HP.beyond(Pm[sel[m]], UV[sel[m]], B.V[v_]['p'], Wt[m], most=2.0) - 0.5)
        o = int(ob[n]); H, W = img[o].shape[:2]
        place[k] = np.clip(np.array(uv), 0, [W - 1, H - 1]); obj_of[k] = o
    # the loose end of the belt: DR's own triangles, DR's own coordinates
    for cp in det['copies']:
        if cp['kind'] != 'flap': continue
        for k, uv in cp['uv'].items():
            H, W = img[cp['object']].shape[:2]; place[k] = np.clip(np.array(uv) - 0.5, 0, [W - 1, H - 1]); obj_of[k] = cp['object']
    # the step under the garment's edge: the texel of the lid, unless the torso's chart took it (skin)
    lid = np.nonzero(det['lid'])[0]
    if len(lid) and det.get('lid_faces') and not det.get('step_is_skin'):
        o = int(np.bincount(src.tobj[lid]).argmax()); t = lid[src.tobj[lid] == o]; H, W = img[o].shape[:2]
        texel = np.floor(np.median((src.m.UV[src.T[t]] * np.array([W, H])).reshape(-1, 2), 0))
        for k in det['lid_faces']: place[k] = np.tile(texel, (len(B.F[k]['v']), 1)); obj_of[k] = o
    # objects whose images are the same over what is read make one tile
    objs = sorted(set(obj_of.values())); group = {}
    box = {o: (np.floor(np.concatenate([place[k] for k in place if obj_of[k] == o]).min(0)).astype(int),
               np.ceil(np.concatenate([place[k] for k in place if obj_of[k] == o]).max(0)).astype(int) + 1) for o in objs}
    for o in objs:
        for g in group.values():
            a, b = img[g[0]], img[o]
            if a.shape != b.shape: continue
            lo = np.minimum(box[g[0]][0], box[o][0]); hi = np.maximum(box[g[0]][1], box[o][1])
            if np.abs(a[lo[1]:hi[1], lo[0]:hi[0], :3].astype(float) - b[lo[1]:hi[1], lo[0]:hi[0], :3]).mean() < SAME_IMAGE: g.append(o); break
        else: group[o] = [o]
    out = {}; hips = src.joint(1)
    for g in group.values():
        fs = [k for k in place if obj_of[k] in g]
        z = np.mean([B.V[i]['p'][2] for k in fs if k in faces for i in B.F[k]['v']])
        name = f"pelvis.{'front' if z > hips[2] else 'back'}"; H, W = img[g[0]].shape[:2]
        A = np.concatenate([place[k] for k in fs]); x0, y0 = int(np.floor(A[:, 0].min())), int(np.floor(A[:, 1].min()))
        x1, y1 = int(np.ceil(A[:, 0].max())) + 1, int(np.ceil(A[:, 1].max())) + 1
        x1 += -(x1 - x0) % 4
        if x1 > W: x0 -= x1 - W; x1 = W
        w, h = x1 - x0, y1 - y0
        ch = Chart(name, 'pelvis', 'direct'); ch.direct = dict(image=src.M.gidx(src.m.objects[g[0]]['tag'], 0), origin=(x0, y0), size=(w, h), objects=g)
        for k in fs: ch.faces[k] = [(float(np.clip(np.rint(u_) - x0, 0, w - 1)) / (w - 1), float(np.clip(np.rint(v_) - y0, 0, h - 1)) / (h - 1)) for u_, v_ in place[k]]
        X = np.array([B.V[i]['p'] for k in fs for i in B.F[k]['v']]); ch.width = float(np.ptp(X[:, 0])); ch.height = float(np.ptp(X[:, 1])); out[name] = ch
    for cp in det['copies']:
        if cp['kind'] != 'over': continue
        gi = src.M.gidx(src.m.objects[cp['object']]['tag'], 0); im = src.M.image(gi); H, W = im.shape[:2]
        ch = Chart('pelvis.buckle', 'pelvis', 'direct'); ch.direct = dict(image=gi, origin=(0, 0), size=(W, H), cutout=True)
        for k, uv in cp['uv'].items():
            ch.faces[k] = [(float(np.clip(np.rint(u_ - 0.5), 0, W - 1)) / (W - 1), float(np.clip(np.rint(v_ - 0.5), 0, H - 1)) / (H - 1)) for u_, v_ in uv]
        X = np.array([B.V[i]['p'] for k in cp['faces'] for i in B.F[k]['v']]); ch.width = float(np.ptp(X[:, 0])); ch.height = float(np.ptp(X[:, 1])); out[ch.name] = ch
    return out


def turns(B): return bool(B.recipe.get('leg', {}).get('turns'))          # rules.py, leg.turns


def trousers(B):
    """Charts of a pelvis in plain trousers whose belt is a thing of its own (dr_body recipe, trunk.worn): every face from the
    crotch to the edge of the garment reads, as it is, DR's image of the leg it lies on (one image a leg, from the waist to the hem).
        pelvis.0, pelvis.1, ..."""
    src = B.src; names = {f'trunk.{k}' for k in PELVIS_RINGS}; out = {}
    faces = [k for k, f in enumerate(B.F) if not f['free'] and all(B.V[i]['ring'] in names for i in f['v'])]
    idx = np.nonzero(B.belt['cloth'] & ~np.isin(src.tobj, B.recipe['trunk']['worn']))[0]; place, obj_of, img = read_images(B, idx, faces, turns=turns(B))
    for n, o in enumerate(sorted(set(obj_of.values()))):
        fs = [k for k in faces if obj_of[k] == o]; H, W = img[o].shape[:2]; A = np.concatenate([place[k] for k in fs])
        x0, y0 = int(np.floor(A[:, 0].min())), int(np.floor(A[:, 1].min())); x1, y1 = int(np.ceil(A[:, 0].max())) + 1, int(np.ceil(A[:, 1].max())) + 1
        x0 -= x0 % 4; x1 = min(x1 - (x1 - x0) % -4, W); w, h = x1 - x0, y1 - y0
        ch = Chart(f'pelvis.{n}', 'pelvis', 'direct'); ch.direct = dict(image=src.M.gidx(src.m.objects[o]['tag'], 0), origin=(x0, y0), size=(w, h), objects=[o])
        for k in fs: ch.faces[k] = [(float(np.clip(u_ - x0, 0, w - 1)) / (w - 1), float(np.clip(v_ - y0, 0, h - 1)) / (h - 1)) for u_, v_ in place[k]]
        X = np.array([B.V[i]['p'] for k in fs for i in B.F[k]['v']]); ch.width = float(np.ptp(X[:, 0])); ch.height = float(np.ptp(X[:, 1])); out[ch.name] = ch
    return out


def lining(B):
    """The faces between the skin and the edge of cloths wound round the waist, when the skin goes down behind that edge
    (dr_body recipe, trunk.rim_over under zero): the inside of the cloth. [] when they stand over the edge."""
    if not getattr(B, 'wraps', None): return []
    y = {k: np.mean([B.V[i]['p'][1] for i in B.rings[f'trunk.{k}']['v']]) for k in ('waist', 'belt')}
    return list(B.belt.get('lid_faces', ())) if y['waist'] < y['belt'] else []


def wraps(B):
    """Charts of a pelvis with cloths wound round it (body.wrap): each face reads, as it is, DR's image of what it stands
    for: the upper cloth, the lower one (its underside included), or the garment of the legs under them. One chart per image.
        pelvis.0, pelvis.1, ..."""
    import types
    W = B.wraps; src = B.src; out = {}; place = {}; obj_of = {}; img = {}
    cloths = types.SimpleNamespace(M=src.M, m=src.m, P=W['P'], T=W['T'], tobj=W['obj'])       # with the triangles DR weighs on what hangs from the cloths
    legs = np.nonzero(src.mask(RU._LOW) & np.isin(src.tobj, B.belt['objs']) & ~np.isin(src.tobj, W['objs']))[0]
    of = {'full': W['obj'] == W['upper'], 'join': W['obj'] == W['upper']}
    for (a, b), faces in [*W['faces'].items(), (('lining', 'full'), lining(B))]:
        if not faces: continue
        p, o, i = read_images(B, legs, faces) if b == 'crotch' else read_images(B, np.nonzero(of.get(b, W['obj'] != W['upper']))[0], faces, cloths)
        place.update(p); obj_of.update(o); img.update(i)
    g_of = {o: src.M.gidx(src.m.objects[o]['tag'], 0) for o in img}
    for n, g in enumerate(sorted(set(g_of[o] for o in obj_of.values()))):
        fs = [k for k in place if g_of[obj_of[k]] == g]; H, W_ = next(img[o] for o in img if g_of[o] == g).shape[:2]
        A = np.concatenate([place[k] for k in fs]); x0, y0 = int(np.floor(A[:, 0].min())), int(np.floor(A[:, 1].min()))
        x1, y1 = int(np.ceil(A[:, 0].max())) + 1, int(np.ceil(A[:, 1].max())) + 1
        x0 -= x0 % 4; x1 += -(x1 - x0) % 4; x1 = min(x1, W_); w, h = x1 - x0, y1 - y0
        ch = Chart(f'pelvis.{n}', 'pelvis', 'direct'); ch.direct = dict(image=g, origin=(x0, y0), size=(w, h), objects=sorted(o for o in g_of if g_of[o] == g))
        for k in fs: ch.faces[k] = [(float(np.clip(u_ - x0, 0, w - 1)) / (w - 1), float(np.clip(v_ - y0, 0, h - 1)) / (h - 1)) for u_, v_ in place[k]]
        X = np.array([B.V[i]['p'] for k in fs for i in B.F[k]['v']]); ch.width = float(np.ptp(X[:, 0])); ch.height = float(np.ptp(X[:, 1])); out[ch.name] = ch
    return out


def cut_image(charts, part_of, name, column, first=None):
    """The image the chart `name` reads, cut at a column: every chart that reads it as it is gives the faces left of the column
    to a chart of its own (<chart>.left), so that each half is a tile with a palette of its own. An image of DR may hold two
    materials side by side, one bright and one dark: sixteen colours for both blotch the darker one.
    first: the first column of the right half's tile (default: the cut), when faces of that half read on past the cut."""
    import copy
    g = charts[name].direct['image']
    for n, c in list(charts.items()):
        d = c.direct
        if not d or d['image'] != g: continue
        (ox, oy), (w, h) = d['origin'], d['size']; at = {k: ox + np.array([s_ for s_, _ in uv]) * (w - 1) for k, uv in c.faces.items()}
        left = {k for k, x in at.items() if x.mean() < column}
        for low in (True, False):
            fs = [k for k in c.faces if (k in left) == low]
            if not fs: continue
            x0 = int(np.floor(min(at[k].min() for k in fs))); x1 = int(np.ceil(max(at[k].max() for k in fs))) + 1
            if not low: x0 = max(x0, int(column) - 1 if first is None else int(first))
            x1 += -(x1 - x0) % 4; new = copy.copy(c); wn = x1 - x0
            new.faces = {k: [(float(np.clip(x - x0, 0, wn - 1)) / (wn - 1), t_) for x, (_, t_) in zip(at[k], c.faces[k])] for k in fs}
            new.direct = dict(d, origin=(x0, oy), size=(wn, h), half=low)
            if low and len(left) < len(c.faces): new.name = new.base = f'{n}.left'
            charts[new.name] = new; part_of[new.name] = part_of[n]


def pool(charts, order):
    """One tile for all the charts that read the same image of DR as it is, whatever their part: a cloth DR paints with one
    image from the waist to the hem costs its words once. order: the parts, the first one of a pool pays for it. charts:
    {name: (chart, part)}. The charts are changed (origin, size, faces, base) ; returns {name of the pool: [chart names]}."""
    by = {}; out = {}
    for n, (c, part) in charts.items():
        d = c.direct
        if d and not any(d.get(k) for k in ('cutout', 'mix', 'soft', 'shrink')): by.setdefault((d['image'], d.get('half')), []).append(n)
    for g, names in by.items():
        if len(names) < 2: continue
        names.sort(key=lambda n: order.index(charts[n][1])); ds = [charts[n][0].direct for n in names]
        x0 = min(d['origin'][0] for d in ds); y0 = min(d['origin'][1] for d in ds)
        x1 = max(d['origin'][0] + d['size'][0] for d in ds); y1 = max(d['origin'][1] + d['size'][1] for d in ds)
        x0 -= x0 % 4; x1 += -x1 % 4; w, h = x1 - x0, y1 - y0; name = charts[names[0]][0].base
        for n, d in zip(names, ds):
            c = charts[n][0]; (ox, oy), (cw, ch_) = d['origin'], d['size']
            for k, uv in c.faces.items(): c.faces[k] = [((ox - x0 + s_ * (cw - 1)) / (w - 1), (oy - y0 + t_ * (ch_ - 1)) / (h - 1)) for s_, t_ in uv]
            c.direct = dict(d, origin=(x0, y0), size=(w, h)); c.base = name
        out[name] = names
    return out


def read_images(B, idx, faces, src=None, wound=False, turns=False):
    """Where the faces `faces` read the images of DR's triangles `idx` (numbers in B.src.P), each face on the image
    of the object it lies on, one island of that image per face, the mapping carried on beside the island (see
    `direct`, `pelvis` ; src: what holds the triangles, B.src by default ; wound: the image goes round a limb and its two
    edges meet on a line of the body: a corner on that line is read on the edge its face lies by ;
    turns: DR's mapping runs past the edge of an image that repeats, its triangles are brought back whole turns): ({face: (n, 2) texel coordinates}, {face: object}, {object: image})."""
    import handpaint as HP
    src = src or B.src; Pm = src.P[idx]; ob = src.tobj[idx]
    img = {int(o): src.M.image(src.M.gidx(src.m.objects[int(o)]['tag'], 0)) for o in set(ob.tolist())}
    wh = np.array([[img[int(o)].shape[1], img[int(o)].shape[0]] for o in ob], float); UV = src.m.UV[src.T[idx]] * wh[:, None, :]
    if turns: UV = UV - (np.floor(UV.mean(1) / wh) * wh)[:, None, :]
    n3 = len(Pm) * 3; parent = list(range(n3)); at = {}
    def find(a_):
        while parent[a_] != a_: parent[a_] = parent[parent[a_]]; a_ = parent[a_]
        return a_
    for k_ in range(len(Pm)):
        parent[find(3 * k_ + 1)] = find(3 * k_); parent[find(3 * k_ + 2)] = find(3 * k_)
        for c_ in range(3): at.setdefault((int(ob[k_]),) + tuple(np.round(Pm[k_, c_] / 0.5).astype(int)), []).append(3 * k_ + c_)
    flat = UV.reshape(-1, 2)
    for same in at.values():
        for i_ in same[1:]:
            for j_ in same:
                if j_ == i_: break
                if np.abs(flat[i_] - flat[j_]).max() < 1.5: parent[find(i_)] = find(j_)
    isl = np.array([find(3 * k_) for k_ in range(len(Pm))]); place = {}; obj_of = {}
    for k in faces:
        c = np.mean([B.V[i]['p'] for i in B.F[k]['v']], 0); n = int(HP.closest_all(Pm, c)[0].argmin())
        sel = np.nonzero(isl == isl[n])[0]; uv = []
        if wound: sel = sel[(np.abs(UV[sel].mean(1) - UV[n].mean(0)) < 0.5 * wh[n]).all(1)]
        for v_ in B.F[k]['v']:
            d, Wt = HP.closest_all(Pm[sel], B.V[v_]['p']); m = int(d.argmin())
            uv.append(HP.beyond(Pm[sel[m]], UV[sel[m]], B.V[v_]['p'], Wt[m], most=2.0) - 0.5)
        o = int(ob[n]); H, W = img[o].shape[:2]
        place[k] = np.clip(np.array(uv), 0, [W - 1, H - 1]); obj_of[k] = o
    return place, obj_of, img


def thighs(B, bone=0, word='thigh'):
    """Charts of the two thigh pieces (a trouser leg): per side, the faces the piece draws, each reading the image
    of the object of DR's garment it lies on, as it is (a front and a back image per leg ; DR paints the two legs
    apart: flames on one, plain cloth on the other). Nothing is baked.
        thigh_*.front, thigh_*.back ; shin_*.boot: the shaft of the boot under a gathered leg
    chart.direct['shrink'] : (across, down), whole numbers the recipe gives (tiles: {chart: [across, down]}): the
    tile is DR's image with that many texels made one. The page does not hold four images at DR's size."""
    det = B.belt; src = B.src; hips = src.joint(1); D = drawn(B); out = {}
    if not det: raise SystemExit(f'{word}s: no garment found for the legs')
    for side, sx in RU.SIDE_SUFFIX.items():
        piece = word + sx
        if piece not in D: continue
        sgn = -1.0 if side == 'D' else 1.0; fr = B.limb_frames('leg', side)[bone]
        idx = np.nonzero(det['cloth'] & ((src.P.mean(1)[:, 0] - hips[0]) * sgn > 0))[0]
        own = idx[src.mask(('thighs', 'tibias'), side)[idx]]             # the leg's own objects: the other leg may reach over the middle
        os_, cnt = np.unique(src.tobj[own], return_counts=True)
        idx = idx[np.isin(src.tobj[idx], os_[cnt >= 0.2 * cnt.max()])]
        faces = [k for k in D[piece] if not B.F[k]['free']]
        # the bottom of a trouser leg may be drawn by the foot's piece (body: hem_foot): it is cloth of the leg all the same
        lids = set(getattr(B, 'hem_lids', {}).get(side, ()))
        if bone == 1: faces += [k for k in D.get('foot' + sx, ()) if not B.F[k]['free'] and all(B.V[i]['ring'].startswith(f'leg{sx}.') for i in B.F[k]['v'])]
        # the shaft of a boot under a gathered trouser leg (body: tuck) reads DR's shaft and nothing else
        wound = B.recipe.get('leg', {}).get('seams') == 'image'; shaft = getattr(B, 'shafts', {}).get(side); boot = []
        if shaft is not None and bone == 1:
            boot = [k for k in faces if {B.rings[B.V[i]['ring']]['kind'] for i in B.F[k]['v']} == {'tuck', 'end'}]; idx = idx[~shaft[idx]]
        place, obj_of, img = read_images(B, idx, [k for k in faces if k not in lids and k not in boot], wound=wound, turns=turns(B))
        if lids & set(faces):
            # the lid under the hem: the darkest texel the leg reads on its back image (the inside of a trouser leg), or the
            # one nearest to the colour the recipe gives (leg.hem_shade)
            o_ = max(set(obj_of.values()), key=lambda q: sum(1 for k in obj_of if obj_of[k] == q and np.mean([(B.V[i]['p'] - fr['pa']) @ fr['u'] for i in B.F[k]['v']]) < 0))
            A_ = np.rint(np.concatenate([place[k] for k in place if obj_of[k] == o_])).astype(int); x0_, y0_, x1_, y1_ = A_[:, 0].min(), A_[:, 1].min(), A_[:, 0].max(), A_[:, 1].max()
            crop = img[o_][y0_:y1_ + 1, x0_:x1_ + 1, :3].astype(float); shade = B.recipe['leg'].get('hem_shade')
            crop = np.abs(crop - np.array(shade, float)).sum(-1) if shade else crop.sum(-1); yy, xx = np.unravel_index(int(crop.argmin()), crop.shape)
            for k in lids & set(faces): place[k] = np.tile(np.array([x0_ + xx, y0_ + yy], float), (len(B.F[k]['v']), 1)); obj_of[k] = o_
        groups = [([k for k in faces if k not in boot and obj_of[k] == o], o, None) for o in sorted(set(obj_of.values()))]
        if boot:
            p2, o2, i2 = read_images(B, np.nonzero(shaft)[0], boot, wound=wound); place.update(p2); obj_of.update(o2); img.update(i2)
            groups += [([k for k in boot if o2[k] == o], o, 'boot') for o in sorted(set(o2.values()))]
        for fs, o, word_ in groups:
            fwd = np.mean([(B.V[i]['p'] - fr['pa']) @ fr['u'] for k in fs for i in B.F[k]['v']])
            name = f"{piece}.{word_ or ('front' if fwd > 0 else 'back')}"; H, W = img[o].shape[:2]
            A = np.concatenate([place[k] for k in fs]); x0, y0 = int(np.floor(A[:, 0].min())), int(np.floor(A[:, 1].min()))
            x1, y1 = int(np.ceil(A[:, 0].max())) + 1, int(np.ceil(A[:, 1].max())) + 1
            x0 -= x0 % 8; x1 += -(x1 - x0) % 8; x1 = min(x1, W); y0 -= y0 % 2; y1 += (y1 - y0) % 2
            w, h = x1 - x0, y1 - y0
            ch = Chart(name, piece, 'direct', side); ch.base = name
            ch.direct = dict(image=src.M.gidx(src.m.objects[o]['tag'], 0), origin=(x0, y0), size=(w, h), objects=[o])
            for k in fs: ch.faces[k] = [(float(np.clip(u_ - x0, 0, w - 1)) / (w - 1), float(np.clip(v_ - y0, 0, h - 1)) / (h - 1)) for u_, v_ in place[k]]
            X = np.array([B.V[i]['p'] for k in fs for i in B.F[k]['v']]) - fr['pa']
            ch.width = float(np.ptp(X @ fr['v'])); ch.height = float(np.ptp(X @ fr['a'])); out[name] = ch
    return out


def feet(B):
    """Charts of the two feet when they are shoes (body.shoe): every face reads the image of the object of DR's shoe it
    lies on, as it is (`read_images`). Nothing is baked: the studs of a sole are one texel wide. Per side, one chart
    per image ; two shoes painted alike share their tiles (part.py compares nothing here: the recipe says so with
    tiles: {chart: ...} names without their side when `share` is set).
        foot_*.0, foot_*.1, ..."""
    src = B.src; D = drawn(B); out = {}
    if not getattr(B, 'shoes', None): raise SystemExit('feet: the feet of this body are not shoes (dr_body recipe, foot.shoe, foot.loops or foot.own)')
    boot = bool(B.recipe.get('foot', {}).get('loops'))
    for side, sx in RU.SIDE_SUFFIX.items():
        piece = 'foot' + sx
        if piece not in D: continue
        idx = np.nonzero(B.shoes[side])[0]
        faces = [k for k in D[piece] if not B.F[k]['free'] and not all(B.V[i]['ring'].startswith(f'leg{sx}.') for i in B.F[k]['v'])]      # not the bottom of the trouser leg
        # the faces that look down read the object of DR's sole (the one whose triangles look down), the others the
        # upper: by the nearest triangle alone, a wall over the arch, where DR's sole lifts, read the sole
        os_ = np.unique(src.tobj[idx]); down = {int(o): float(src.normal[idx][src.tobj[idx] == o][:, 1].mean()) for o in os_}
        sole_obj = min(down, key=down.get) if len(down) > 1 and min(down.values()) < -0.3 else None
        def looks_down(k):
            X = [B.V[i]['p'] for i in B.F[k]['v']]; n_ = np.cross(X[1] - X[0], X[2] - X[0]); return n_[1] / max(np.linalg.norm(n_), 1e-9) < -0.7
        under = [k for k in faces if sole_obj is not None and looks_down(k)]; rest = [k for k in faces if k not in under]
        place, obj_of, img = read_images(B, idx[src.tobj[idx] != sole_obj] if sole_obj is not None else idx, rest, wound=boot, turns=boot)
        if under:
            p2, o2, i2 = read_images(B, idx[src.tobj[idx] == sole_obj], under); place.update(p2); obj_of.update(o2); img.update(i2)
        if boot:
            # the band of the ankle ends on a line one texel high: its lower edge reads to the far side of that texel (the
            # engine drops the fraction: an edge laid on the texel's near side never shows it)
            for k in rest:
                low = [i for i, v_ in enumerate(B.F[k]['v']) if not B.V[v_]['ring'].startswith(f'leg{sx}.')]
                if len(low) < len(B.F[k]['v']): place[k][low, 1] = np.ceil(place[k][low, 1])
        for n, o in enumerate(sorted(set(obj_of.values()))):
            fs = [k for k in faces if obj_of[k] == o]; name = f'{piece}.{n}'; H, W = img[o].shape[:2]
            A = np.concatenate([place[k] for k in fs]); x0, y0 = int(np.floor(A[:, 0].min())), int(np.floor(A[:, 1].min()))
            x1, y1 = int(np.ceil(A[:, 0].max())) + 1, int(np.ceil(A[:, 1].max())) + 1
            x0 -= x0 % 4; x1 += -(x1 - x0) % 4; x1 = min(x1, W); w, h = x1 - x0, y1 - y0
            ch = Chart(name, piece, 'direct', side); ch.base = name
            ch.direct = dict(image=src.M.gidx(src.m.objects[o]['tag'], 0), origin=(x0, y0), size=(w, h), objects=[o])
            for k in fs: ch.faces[k] = [(float(np.clip(u_ - x0, 0, w - 1)) / (w - 1), float(np.clip(v_ - y0, 0, h - 1)) / (h - 1)) for u_, v_ in place[k]]
            X = np.array([B.V[i]['p'] for k in fs for i in B.F[k]['v']]); ch.width = float(np.ptp(X[:, 2])); ch.height = float(np.ptp(X[:, 0])) + float(np.ptp(X[:, 1])); out[name] = ch
    return out


def head_hidden(B, seen=None):
    """The triangles of DR a chart of the head does not read: what the recipe leaves out, every layer DR blends over the
    skin (locks, veils) and, when `seen` is given, all but that. The layers the recipe names (head.painted) are read:
    they come into the paint of the skin under them."""
    src = B.src; none = np.zeros(len(src.tblend), bool)
    hide = B.head_leave | (src.tblend != 0) | getattr(B, 'head_locks', none)
    if seen is not None: hide = hide | ~seen
    return hide & ~getattr(B, 'head_painted', none)


def under_hair(B):
    """The hair DR lays over the front and the side of the face, when they are to be painted with it (recipe head.under_hair)."""
    return B.head_shell if B.recipe['head'].get('under_hair') else np.zeros(len(B.src.tblend), bool)


def neck(B):
    """Charts of the neck (body.neck): the tube between the ring welded to the chest and the ring rigid with the head,
    unwrapped about the upright line through its two rings, one half each, the right half laid as the mirror image
    of the left one so that one image serves both. The collar under it (from the trunk's last ring to the welded
    ring) is skin of the torso: the chest's chart paints it with DR's own torso image.
        neck_*.skin"""
    src = B.src; P = dict(RU.HEAD_DEFAULTS); P.update(B.recipe['head']); N = dict(RU.NECK_DEFAULTS); N.update(P['neck']); out = {}
    faces = getattr(B, 'head_pieces', {}).get('neck')
    if not faces: raise SystemExit('neck: this body has no neck (dr_body recipe, head.neck)')
    frame = (np.zeros(3), UP, FWD, LEFT); own = lambda n: n in ('head.collar', 'head.necktop')
    hide = head_hidden(B)
    for side in 'GD':
        fs = [k for k in faces if (float(np.mean([B.V[i]['p'][0] for i in B.F[k]['v']])) >= 0) == (side == 'G')]
        sx = RU.SIDE_SUFFIX[side]; other = RU.SIDE_SUFFIX['G' if side == 'D' else 'D']
        ch = tube(B, f'neck{sx}.skin', 'head', side, fs, frame, own, cut=0.0 if side == 'G' else -math.pi, span=math.pi, flip=True, reverse=side == 'D')
        ch.base = 'neck.skin'; ch.twin = f'neck{other}.skin'; ch.parts = ('head', 'torso', 'shoulders'); ch.reach = N['reach'] * B.scale * 1.4; ch.hide = hide
        ch.side = ''; ch.mirror = side                # the neck has no side: a half reads what is in front of it
        out[ch.name] = ch
    return out


def mask(B):
    """The chart of the mask of the face (body.mask): its polygons read the image where the donor mask of TTT1 reads
    its own (half a face, the two halves on the same texels: rules M11 and M12), and the image is baked from DR
    along rays that leave a point inside the head: the skin, and the eyes DR models behind the lids.
        mask.skin"""
    src = B.src; faces = getattr(B, 'head_pieces', {}).get('mask')
    if not faces: raise SystemExit('mask: this body has no mask (dr_body recipe, head.mask)')
    w, h = B.mask_info['image']; ch = Chart('mask.skin', 'head', 'cap', '')
    ch.inner = np.array(B.rings['head.mask']['centre'], float); ch.across, ch.down = LEFT, -UP
    low = B.mask_info['heights']['mouth'] - 15.0; under = []; texels = {}
    for k in faces:
        Q = np.array([B.V[i]['p'] for i in B.F[k]['v']])
        n = np.cross(Q[1] - Q[0], Q[2] - Q[0]) if len(Q) == 3 else np.cross(Q[2] - Q[0], Q[3] - Q[1])
        # under the jaw only: the faces under the brow look down too
        if n[1] / max(np.linalg.norm(n), 1e-9) < -0.6 and Q[:, 1].mean() < low: under.append(k)
        else: texels[k] = list(B.mask_uv[k])
    # The faces under the jaw. In Namco's image they read the rows the front of the chin reads too (it is plain skin
    # there) ; DR paints the skin under its jaw as a shadow that darkens from the chin to the throat, and baked into
    # those rows it came out as a ragged dark band across the chin. A block of the mask's image left free (7 x 7
    # texels) cannot hold a gradient either: it came out hatched. They are a chart of their own, with its own small
    # image: laid as seen from below (across: the distance from the middle plane, the two halves on the same texels ;
    # down: from the chin back to the throat), baked as a mean so the shadow keeps its gradient.
    for k in faces:
        if k in texels: ch.faces[k] = [(min(max(u / (w - 1), 0.0), 1.0), min(max(v / (h - 1), 0.0), 1.0)) for u, v in texels[k]]
    out = {ch.name: ch}
    if under:
        cu = Chart('mask.under', 'head', 'cap', ''); cu.inner = ch.inner; cu.across, cu.down = LEFT, -FWD; cu.base = 'mask.under'
        Xu = np.array([B.V[i]['p'] for k in under for i in B.F[k]['v']]); ax = np.abs(Xu[:, 0]); z = Xu[:, 2]
        for k in under:
            cu.faces[k] = [(float(abs(B.V[i]['p'][0]) - ax.min()) / max(float(ax.max() - ax.min()), 1e-9),
                            float(z.max() - B.V[i]['p'][2]) / max(float(z.max() - z.min()), 1e-9)) for i in B.F[k]['v']]
        cu.width = float(ax.max() - ax.min()); cu.height = float(z.max() - z.min()); out[cu.name] = cu
    faces = [k for k in faces if k in texels]
    X = np.array([B.V[i]['p'] for k in faces for i in B.F[k]['v']])
    ch.width = float(np.ptp(X[:, 0])) / 2; ch.height = float(np.ptp(X[:, 1])); ch.base = 'mask.skin'
    ch.parts = ('head',); ch.reach = 260.0 * B.scale
    ch.hide = head_hidden(B, B.mask_own | B.trunk_skin)
    for c in out.values(): c.parts, c.reach, c.hide = ch.parts, ch.reach, ch.hide
    # where each vertex reads DR's paint, when the mask keeps the arcade model's shape (body.mask, shape 'donor')
    for c in out.values(): c.read = getattr(B, 'mask_read', {})
    if 'mask.under' in out: out['mask.under'].parts = ('head', 'torso', 'shoulders')        # towards the throat the skin is the trunk's
    return out


FRONT_MIDDLE = 45.0          # mm from the middle plane: the faces of the forehead wholly inside are its middle chart


def front(B):
    """The charts of the forehead (body.mask, the donor's panel): images of its own (rule F1), the two halves on the
    same texels (F5), laid as seen from the front: across, the distance from the middle plane ; down, the height.
        front.skin   the middle of the forehead, between the first vertices beside the middle plane
        front.side   the rest, out to the temples
    Two images because of the gem DR wears on the middle line: DR paints it on texels 1.2 mm wide (white heart 2.1 mm
    from the middle plane, red out to 3.5). The middle chart is laid 1.4 mm a texel across: the middle plane runs
    through the centre of its last column, so its columns end 0.7, 2.1 and 3.5 mm from it, where DR's colours end."""
    src = B.src; faces = getattr(B, 'head_pieces', {}).get('front')
    if not faces: raise SystemExit('front: this body has no forehead (dr_body recipe, head.mask.front)')
    Xa = np.array([B.V[i]['p'] for k in faces for i in B.F[k]['v']]); y = Xa[:, 1]
    mid = [k for k in faces if max(abs(B.V[i]['p'][0]) for i in B.F[k]['v']) <= FRONT_MIDDLE * B.scale]; out = {}
    for name, fs in (('front.skin', mid), ('front.side', [k for k in faces if k not in mid])):
        if not fs: continue
        ch = Chart(name, 'head', 'cap', ''); ch.inner = np.array(B.rings['head.mask']['centre'], float); ch.across, ch.down = LEFT, -UP; ch.base = name
        X = np.array([B.V[i]['p'] for k in fs for i in B.F[k]['v']]); ax = np.abs(X[:, 0])
        for k in fs:
            ch.faces[k] = [(1.0 - float(abs(B.V[i]['p'][0]) - ax.min()) / max(float(ax.max() - ax.min()), 1e-9),
                            float(y.max() - B.V[i]['p'][1]) / max(float(y.max() - y.min()), 1e-9)) for i in B.F[k]['v']]
        ch.width = float(ax.max() - ax.min()); ch.height = float(y.max() - y.min())
        ch.parts = ('head',); ch.reach = 260.0 * B.scale; ch.read = getattr(B, 'mask_read', {})
        ch.hide = head_hidden(B, B.mask_own | B.trunk_skin | under_hair(B))
        out[name] = ch
    return out


FIN_CUTOUT = 56              # DR fades its ribbons of spikes out over a few texels: the opacity from which a texel of a fin is kept


def hair_strands(B, faces):
    """The hair painted as DR paints its own (recipe head.hair.strands): one chart, DR's image of locks read as it is.
    DR's cap and its ribbons all read one small image: fine lines along the hair, a band of sheen across them, a ragged
    clear end where a lock stops, its root at the other end. Baked and averaged on a tile of the cap it gave a flat black.
    Each polygon of the built cap is laid on that image as one lock:
      - along the way the hair is combed (from the front over the top to the nape, about the axis through the ears) it
        goes from the root row to the last row that is wholly opaque: the cap never shows a clear texel ;
      - a polygon that holds a point of the hair (a wedge) goes the same way from the root, at its other vertices, to
        the point. It stops at the last opaque row too: taken on to the clear end of the image (the ragged teeth DR's
        locks end in), every point was open at its tip, and the point in the middle of the back showed the inside of
        the head from behind ;
      - across, so many texels a millimetre, about the middle of the image.
    The fins read the same image where DR reads it."""
    src = B.src; S = B.hair_strands; g = int(B.hair_leaves[S['ribbon']]['image']); im = src.M.image(g); H, W = im.shape[:2]
    if any(x != g for x in B.hair_fin_image.values()): raise SystemExit('hair: a fin reads another image than the locks (paint it apart)')
    C = np.array(B.hair_info['centre'], float); whole = np.nonzero((im[..., 3] >= FIN_CUTOUT).all(1))[0]
    if not len(whole): raise SystemExit('hair: DR\'s image of locks has no row that is wholly opaque')
    r_end, r_root = (int(whole.min()), int(whole.max())) if S.get('tip', 'top') == 'top' else (int(whole.max()), int(whole.min())); r_tip = r_end
    kind = getattr(B, 'hair_kind', {}); per = float(S.get('texels_per_mm', 0.4)); laid = {}; widest = 0.0
    for k in faces:
        if k in B.hair_fins: continue
        ids = B.F[k]['v']; P = np.array([B.V[i]['p'] for i in ids], float); c = P.mean(0)
        n = np.cross(P[1] - P[0], P[2] - P[0]) if len(ids) == 3 else np.cross(P[2] - P[0], P[3] - P[1]); n /= np.linalg.norm(n)
        tip = np.array([kind.get(i) in ('tuft', 'crest') for i in ids])
        if tip.any() and not tip.all(): along = P[tip].mean(0) - P[~tip].mean(0)
        else: along = np.cross(np.array([-1.0, 0.0, 0.0]), c - C); tip[:] = False
        along = along - (along @ n) * n
        if np.linalg.norm(along) < 1e-6: along = P[1] - P[0]
        along /= np.linalg.norm(along); across = np.cross(n, along); a = (P - c) @ across; d = (P - c) @ along
        widest = max(widest, float(np.ptp(a))); laid[k] = (a, d, tip)
    per = min(per, (W - 2) / max(widest, 1e-6))
    cs = Chart('hair.strands', 'head', 'direct', ''); cs.direct = dict(image=g, origin=(0, 0), size=(W, H), cutout=FIN_CUTOUT); cs.base = cs.name; cs.cutout = True
    at = lambda u, v: (float(np.clip(np.rint(u), 0, W - 1)) / (W - 1), float(np.clip(np.rint(v), 0, H - 1)) / (H - 1))
    for k, (a, d, tip) in laid.items():
        u = W / 2 + (a - (a.max() + a.min()) / 2) * per
        v = np.where(tip, float(r_tip), float(r_root)) if tip.any() else r_root + (d - d.min()) / max(float(np.ptp(d)), 1e-6) * (r_end - r_root)
        cs.faces[k] = [at(x, y) for x, y in zip(u, v)]
    for k in B.hair_fins: cs.faces[k] = [at(u, v) for u, v in B.hair_fin_uv[k]]
    X = np.array([B.V[i]['p'] for k in cs.faces for i in B.F[k]['v']]); cs.width = float(np.ptp(X[:, 0])); cs.height = float(np.ptp(X[:, 1]))
    cs.info = dict(image=g, rows=dict(tip=r_tip, end=r_end, root=r_root), texels_per_mm=round(per, 3), widest=round(widest, 1))
    return {cs.name: cs}


def hair_thin(B):
    """The hair on DR's own cap thinned (body.thin_hair): its corners read DR's images where DR reads them, so the locks
    are drawn as DR draws them. An image that repeats is read in its first turn.
        hair.locks<n>  DR's images, one chart each
        hair.notch     the bare skin of the temples between the corners of the cap, baked from all DR shows there"""
    src = B.src; out = {}
    for n, g in enumerate(sorted({g for g, _ in B.hair_read.values()})):
        H, W = src.M.image(g).shape[:2]; cs = Chart(f'hair.locks{n}', 'head', 'direct', ''); cs.direct = dict(image=g, origin=(0, 0), size=(W, H), cutout=FIN_CUTOUT if B.hair_cut else False, patch=[q[1:] for q in B.hair_patch if q[0] == n]); cs.base = cs.name; cs.cutout = B.hair_cut
        for k, (g_, uv) in B.hair_read.items():
            if g_ != g: continue
            A = np.array(uv) - 0.5; A -= np.floor((A.min(0) + 1.0) / [W, H]) * [W, H]
            cs.faces[k] = [(float(np.clip(u, 0, W - 1)) / (W - 1), float(np.clip(v, 0, H - 1)) / (H - 1)) for u, v in A]
        X = np.array([B.V[i]['p'] for k in cs.faces for i in B.F[k]['v']]); cs.width = float(np.ptp(X[:, 0])); cs.height = float(np.ptp(X[:, 1])); out[cs.name] = cs
    if B.hair_notch:
        ch = Chart('hair.notch', 'head', 'cap', ''); ch.inner = np.array(B.hair_info['centre'], float); ch.across, ch.down = -FWD, -UP; ch.base = 'hair.notch'
        X = np.array([B.V[i]['p'] for k in B.hair_notch for i in B.F[k]['v']], float); lo, hi = X.min(0), X.max(0); d = np.maximum(hi - lo, 1e-9)
        for k in B.hair_notch: ch.faces[k] = [(float((hi[2] - B.V[i]['p'][2]) / d[2]), float((hi[1] - B.V[i]['p'][1]) / d[1])) for i in B.F[k]['v']]
        ch.width, ch.height = float(d[2]), float(d[1]); ch.parts = ('head',); ch.reach = 320.0 * B.scale; ch.hide = head_hidden(B); out[ch.name] = ch
    return out


def hair(B):
    """The charts of the hair (body.hair).
        hair.cap     the cap and its spikes unrolled about the centre (across: the angle from the front, the two halves
                     on the same texels ; down: from the top to the edge of the hair), baked from DR's cap of hair
        hair.fins<n> DR's own images of its ribbons of small spikes, read as they are and cut out by their clear texels
                     (rule H4: the points are painted, not modelled): one chart per image"""
    src = B.src; faces = getattr(B, 'head_pieces', {}).get('hair')
    if not faces: raise SystemExit('hair: this body has no hair (dr_body recipe, head.hair)')
    if getattr(B, 'hair_strands', None): return hair_strands(B, faces)
    if getattr(B, 'hair_read', None): return hair_thin(B)
    ch = Chart('hair.cap', 'head', 'cap', ''); ch.inner = np.array(B.hair_info['centre'], float); ch.across, ch.down = LEFT, -UP; ch.base = 'hair.cap'
    for k in faces:
        if k not in B.hair_fins: ch.faces[k] = [B.hair_uv[i] for i in B.F[k]['v']]
    X = np.array([B.V[i]['p'] for k in ch.faces for i in B.F[k]['v']]); ch.width = float(np.ptp(X[:, 0])) * 1.5; ch.height = float(np.ptp(X[:, 1])) * 1.5
    ch.parts = ('head',); ch.reach = 320.0 * B.scale; ch.hide = ~B.head_shell | (src.tblend != 0)
    out = {ch.name: ch}
    for n, g in enumerate(sorted(set(B.hair_fin_image.values()))):
        fs = [k for k in B.hair_fins if B.hair_fin_image[k] == g]; im = src.M.image(g); H, W = im.shape[:2]
        A = np.array([q for k in fs for q in B.hair_fin_uv[k]]); x0, y0 = int(np.floor(A[:, 0].min())), int(np.floor(A[:, 1].min())); x1, y1 = min(int(np.ceil(A[:, 0].max())), W), min(int(np.ceil(A[:, 1].max())) + 1, H)
        x0 = max(x0 - x0 % 4, 0); y0 = max(y0, 0); x1 = min(x1 + (-(x1 - x0) % 4), W); x0 = max(x1 - (x1 - x0 + 3) // 4 * 4, 0); w, h = x1 - x0, y1 - y0
        cs = Chart(f'hair.fins{n}', 'head', 'direct', ''); cs.direct = dict(image=g, origin=(x0, y0), size=(w, h), cutout=FIN_CUTOUT); cs.base = cs.name; cs.cutout = True
        for k in fs: cs.faces[k] = [(float(np.clip(np.rint(u) - x0, 0, w - 1)) / (w - 1), float(np.clip(np.rint(v) - y0, 0, h - 1)) / (h - 1)) for u, v in B.hair_fin_uv[k]]
        Xs = np.array([B.V[i]['p'] for k in fs for i in B.F[k]['v']]); cs.width = float(np.ptp(Xs[:, 0])); cs.height = float(np.ptp(Xs[:, 1])); out[cs.name] = cs
    return out


def fringe(B):
    """The chart of the fringe (body.fringe): DR's own image of its fringe, read where DR reads it and cut out by its
    clear texels (rule F2: the thin locks are painted, not modelled). The rows of the image above the highest one read
    and below the last one that shows something are not stored.
        fringe.locks"""
    src = B.src; faces = getattr(B, 'head_pieces', {}).get('fringe')
    if not faces: raise SystemExit('fringe: this body has no fringe (dr_body recipe, head.fringe)')
    g = B.fringe_image; im = src.M.image(g); H, W = im.shape[:2]; A = np.array([q for k in faces for q in B.fringe_uv[k]])
    y0 = max(int(np.floor(A[:, 1].min())), 0); y1 = min(int(np.ceil(A[:, 1].max())) + 1, H); h = y1 - y0
    if W % 4: raise SystemExit(f'fringe: DR\'s image is {W} texels wide, not a multiple of 4')
    cs = Chart('fringe.locks', 'head', 'direct', ''); cs.direct = dict(image=g, origin=(0, y0), size=(W, h), cutout=FIN_CUTOUT, soft=getattr(B, 'fringe_soft', None)); cs.base = cs.name; cs.cutout = True
    R = getattr(B, 'fringe_root', None)                    # the roots in the hair's own lines (recipe head.fringe.root), where the hair reads DR's image of locks
    if R and getattr(B, 'hair_strands', None): cs.direct['mix'] = dict(image=int(B.hair_leaves[B.hair_strands['ribbon']]['image']), full=float(R['full']), until=float(R['until']), row=int(R['row']))
    for k in faces: cs.faces[k] = [(float(np.clip(np.rint(u), 0, W - 1)) / (W - 1), float(np.clip(np.rint(v) - y0, 0, h - 1)) / (h - 1)) for u, v in B.fringe_uv[k]]
    X = np.array([B.V[i]['p'] for k in faces for i in B.F[k]['v']]); cs.width = float(np.ptp(X[:, 0])); cs.height = float(np.ptp(X[:, 1]))
    return {cs.name: cs}


def horns(B):
    """The chart of the horns (body.horns): the corner of DR's own image its horns read, as it is (rule C3: the two
    horns read one small image). Opaque: DR's horns have no clear texel.
        horns.bone"""
    src = B.src; faces = getattr(B, 'head_pieces', {}).get('horns')
    if not faces: raise SystemExit('horns: this body has no horns (dr_body recipe, head.horns)')
    g = B.horn_image; im = src.M.image(g); H, W = im.shape[:2]; A = np.array([q for k in faces for q in B.horn_uv[k]])
    x0 = max(int(np.floor(A[:, 0].min())), 0); x0 -= x0 % 4; x1 = min(int(np.ceil(A[:, 0].max())) + 1, W); x1 = min(x1 + (-(x1 - x0) % 4), W); x0 = max(x1 - (x1 - x0 + 3) // 4 * 4, 0)
    y0 = max(int(np.floor(A[:, 1].min())), 0); y1 = min(int(np.ceil(A[:, 1].max())) + 1, H); w, h = x1 - x0, y1 - y0
    cs = Chart('horns.bone', 'head', 'direct', ''); cs.direct = dict(image=g, origin=(x0, y0), size=(w, h), cutout=False); cs.base = cs.name
    for k in faces: cs.faces[k] = [(float(np.clip(np.rint(u) - x0, 0, w - 1)) / (w - 1), float(np.clip(np.rint(v) - y0, 0, h - 1)) / (h - 1)) for u, v in B.horn_uv[k]]
    X = np.array([B.V[i]['p'] for k in faces for i in B.F[k]['v']]); cs.width = float(np.ptp(X[:, 0])); cs.height = float(np.ptp(X[:, 1]))
    return {cs.name: cs}


def side(B):
    """The chart of the side of the face (body.mask: the donor's cheek, temple and ear): an image of its own, the two
    sides of the head on the same texels, laid as seen from the side: across, from the back to the front ; down, the
    height. The two faces of an ear are one polygon drawn from both sides: one place on the image.
        side.skin"""
    src = B.src; faces = getattr(B, 'head_pieces', {}).get('side')
    if not faces: raise SystemExit('side: this body has no side of the face (dr_body recipe, head.mask.side)')
    ch = Chart('side.skin', 'head', 'cap', ''); ch.inner = np.array(B.rings['head.mask']['centre'], float); ch.across, ch.down = FWD, -UP; ch.base = 'side.skin'
    # the faces of the joint of the jaw and the neck (body.mask) read the same image, in the room it has under the jaw:
    # the image keeps the size the side of the face gave it, a vertex of the joint that stands past it reads its edge
    joint = set(B.head_pieces.get('joint', ()))
    X = np.array([B.V[i]['p'] for k in faces if k not in joint for i in B.F[k]['v']]); z = X[:, 2]; y = X[:, 1]
    for k in faces:
        ch.faces[k] = [(min(max(float(B.V[i]['p'][2] - z.min()) / max(float(z.max() - z.min()), 1e-9), 0.0), 1.0),
                        min(max(float(y.max() - B.V[i]['p'][1]) / max(float(y.max() - y.min()), 1e-9), 0.0), 1.0)) for i in B.F[k]['v']]
    ch.width = float(z.max() - z.min()); ch.height = float(y.max() - y.min()); ch.parts = ('head',); ch.reach = 260.0 * B.scale; ch.read = getattr(B, 'mask_read', {})
    ch.hide = head_hidden(B, B.mask_own | B.trunk_skin | under_hair(B))
    return {ch.name: ch}


def plate(B):
    """The chart of the plate (body.plate): DR's own image, the texels the recipe names, each corner on a corner of a
    texel.
        plate.gem"""
    faces = getattr(B, 'head_pieces', {}).get('plate')
    if not faces: raise SystemExit('plate: this body has no plate (dr_body recipe, head.mask.plate)')
    I = B.plate_info; (x0, y0), (w, h) = I['origin'], I['size']
    ch = Chart('plate.gem', 'head', 'direct', ''); ch.direct = dict(image=I['image'], origin=(x0, y0), size=(w, h)); ch.base = 'plate.gem'
    for k in faces: ch.faces[k] = [((u - x0) / (w - 1), (v - y0) / (h - 1)) for u, v in B.plate_uv[k]]
    X = np.array([B.V[i]['p'] for k in faces for i in B.F[k]['v']]); ch.width = float(np.ptp(X[:, 0])) / 2; ch.height = float(np.ptp(X[:, 1]))
    return {ch.name: ch}


PARTS = {'neck': neck, 'mask': mask, 'front': front, 'plate': plate, 'side': side, 'hair': hair, 'fringe': fringe, 'horns': horns, 'forearms': forearms, 'arms': arms, 'chest': chest, 'shoulders': shoulders, 'pelvis': pelvis, 'thighs': thighs,
         'shins': lambda B: thighs(B, 1, 'shin'), 'feet': feet}
