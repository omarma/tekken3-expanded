"""Paint of the built hands (tools/psp/dr_hands): each polygon reads DR's own hand image, at DR's own place.

A built hand follows DR's hand closely (its vertices are fitted on it), so nothing is baked: a polygon takes the
piece of DR's texture its surface lies on. DR's texture is cut in islands (the back of a finger, its side, the
palm) ; a polygon reads one island only: the one most of its surface lies on, and each of its corners is then
placed on that island alone. A corner is therefore never read across a seam of DR's image.

The six vertices a hand borrows are the last ring of the built forearm: they are placed where that ring really is.
"""
from __future__ import annotations

import sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / 'study'), str(HERE.parent)]


def hand_tool():
    """tools/psp/dr_hands/build.py under a name of its own (the body tool has a build.py too)."""
    if 'dr_hands_build' not in sys.modules:
        import importlib.util
        spec = importlib.util.spec_from_file_location('dr_hands_build', HERE.parent / 'dr_hands' / 'build.py')
        mod = importlib.util.module_from_spec(spec); sys.modules['dr_hands_build'] = mod; spec.loader.exec_module(mod)
    return sys.modules['dr_hands_build']


def islands(T, obj):
    """Connected pieces of a set of triangles (m, 3 vertex numbers) that share vertices and the same object: a
    seam of the texture splits the vertices, so a piece is one island of the image. Returns a label per triangle."""
    parent = {}
    def find(a):
        while parent.setdefault(a, a) != a: parent[a] = parent[parent[a]]; a = parent[a]
        return a
    for t, o in zip(T, obj):
        k = [(int(o), int(v)) for v in t]
        for a in k[1:]: parent[find(a)] = find(k[0])
    roots = [find((int(o), int(t[0]))) for t, o in zip(T, obj)]
    names = {r: i for i, r in enumerate(dict.fromkeys(roots))}
    return np.array([names[r] for r in roots])


def closest_all(P, x):
    """Closest point of every triangle P (m, 3, 3) to x: (distances (m,), barycentric weights (m, 3))."""
    a, b, c = P[:, 0], P[:, 1], P[:, 2]
    ab, ac, ap = b - a, c - a, x - a
    d1 = (ab * ap).sum(1); d2 = (ac * ap).sum(1)
    bp = x - b; d3 = (ab * bp).sum(1); d4 = (ac * bp).sum(1)
    cp = x - c; d5 = (ab * cp).sum(1); d6 = (ac * cp).sum(1)
    va = d3 * d6 - d5 * d4; vb = d5 * d2 - d1 * d6; vc = d1 * d4 - d3 * d2
    m = len(P); W = np.zeros((m, 3)); done = np.zeros(m, bool)
    def put(mask, w):
        mask = mask & ~done; W[mask] = np.asarray(w)[mask] if np.ndim(w) == 2 else w; done[mask] = True
    put((d1 <= 0) & (d2 <= 0), np.array([1.0, 0, 0]))
    put((d3 >= 0) & (d4 <= d3), np.array([0, 1.0, 0]))
    put((d6 >= 0) & (d5 <= d6), np.array([0, 0, 1.0]))
    with np.errstate(divide='ignore', invalid='ignore'):
        v = np.nan_to_num(d1 / (d1 - d3)); put((vc <= 0) & (d1 >= 0) & (d3 <= 0), np.stack([1 - v, v, 0 * v], 1))
        w = np.nan_to_num(d2 / (d2 - d6)); put((vb <= 0) & (d2 >= 0) & (d6 <= 0), np.stack([1 - w, 0 * w, w], 1))
        w = np.nan_to_num((d4 - d3) / ((d4 - d3) + (d5 - d6)))
        put((va <= 0) & (d4 - d3 >= 0) & (d5 - d6 >= 0), np.stack([0 * w, 1 - w, w], 1))
        den = va + vb + vc; v = np.nan_to_num(vb / den); w = np.nan_to_num(vc / den)
    put(np.ones(m, bool), np.stack([1 - v - w, v, w], 1))
    Q = W[:, 0, None] * a + W[:, 1, None] * b + W[:, 2, None] * c
    return np.linalg.norm(Q - x, axis=1), W


def beyond(tri, uv, q, w, most=1.5):
    """Texture coordinates of the point q read on a triangle of DR (tri (3, 3), uv (3, 2) in texels) whose
    closest point to q has the weights w: the triangle's own mapping carried on to q's foot in its plane, instead
    of stopping at its edge. A corner of the built hand that lies beside an island of DR's image is then read
    beside the island, at DR's own scale: stopping at the edge shrinks the polygon onto fewer texels and cuts
    the pattern (a grid of studs) between neighbours. The step past the edge is kept under `most` times what
    the distance covered would be at the triangle's mean grain (a sliver of a triangle has a wild mapping)."""
    e1, e2 = tri[1] - tri[0], tri[2] - tri[0]; n = np.cross(e1, e2); nn = float(n @ n)
    inside = w @ uv
    if nn < 1e-9: return inside
    x = q - ((q - tri[0]) @ n) / nn * n - tri[0]
    b = float(np.cross(x, e2) @ n) / nn; c = float(np.cross(e1, x) @ n) / nn
    out = np.array([1 - b - c, b, c]) @ uv
    du = uv[1] - uv[0]; dv = uv[2] - uv[0]; a2 = abs(float(du[0] * dv[1] - du[1] * dv[0])) / 2
    if a2 < 1e-9: return inside
    grain = (np.sqrt(nn) / 2 / a2) ** 0.5                       # mm a texel
    reach = float(np.linalg.norm(x + tri[0] - w @ tri)) / grain * most
    step = out - inside; ln = float(np.linalg.norm(step))
    return inside + step * min(1.0, reach / ln) if ln > 1e-9 else inside


def paint(M, side, ring=None, variant=0, extend=True):
    """Where each polygon of the built hand of one side (0 right, 1 left) reads DR's texture.
    ring: the six vertices of the built forearm's last ring, world rest pose, in the forearm's own order (None:
    the hand stays where the hand tool put its borrowed ring).
    Returns dict(polys: per polygon of Hand.polys dict(image (DR texture group), uv [(u, v) per corner, units of
    the image, not wrapped], island, distance (mean distance of its corners to DR, mm)), images {group: rgba}, order: for each borrowed slot
    of the hand, the vertex of `ring` it is)."""
    import sheets as SH
    HB = hand_tool()
    hand = HB.Hand(M, side); src = hand.src; m = src.mesh
    X = hand.X.copy()
    if ring is not None:
        Rh = (np.c_[np.asarray(ring, float), np.ones(6)] @ src.H.T)[:, :3]
        order = match_ring(X[hand.borrowed], Rh); X[hand.borrowed] = Rh[order]
    else: order = list(range(6))
    blend = np.array([SH.blend_mode(o) for o in m.objects])
    T = src.t_arm[blend[m.tobj[src.t_arm]] != 3]
    P = src.tris(T); obj = m.tobj[T]; isl = islands(m.T[T], obj); UV = m.UV[m.T[T]]
    group = {int(o): M.gidx(m.objects[int(o)]['tag'], variant) for o in np.unique(obj)}
    out = []; images = {}
    for p in hand.polys:
        Q = X[list(p)]; c = Q.mean(0)
        votes = {}
        for x in [c] + [(c + q) / 2 for q in Q]:
            d, _ = closest_all(P, x); k = int(d.argmin()); votes[isl[k]] = votes.get(isl[k], 0) + 1
        best = max(votes, key=lambda i: (votes[i], -i)); sel = np.nonzero(isl == best)[0]
        uv = []; dist = []
        g = group[int(obj[sel[0]])]
        if g not in images: images[g] = M.image(g)
        wh = np.array([images[g].shape[1], images[g].shape[0]], float)
        for q in Q:
            d, W = closest_all(P[sel], q); k = int(d.argmin())
            at = beyond(P[sel[k]], UV[sel[k]] * wh, q, W[k]) / wh if extend else W[k] @ UV[sel[k]]
            uv.append(tuple(at.tolist())); dist.append(float(d[k]))
        out.append(dict(image=g, uv=uv, island=int(best), distance=float(np.mean(dist))))
    return dict(hand=hand, polys=out, images=images, positions=X, order=order,
                dr=dict(P=P, UV=UV, group=np.array([group[int(o)] for o in obj])))


def area2(c):
    """Area of a polygon given by its corners in order around it."""
    c = np.asarray(c, float)
    return abs(float(sum(c[i][0] * c[(i + 1) % len(c)][1] - c[(i + 1) % len(c)][0] * c[i][1] for i in range(len(c))))) / 2


def around(c):
    """Corners of a polygon in order around it (a quad is stored in strip order : 0 1 3 2)."""
    return list(c) if len(c) == 3 else [c[0], c[1], c[3], c[2]]


def patch_colours(hp, poly, size):
    """A small image (h, w, 3) for one polygon of the built hand, read from DR: each texel takes the colour of
    DR's hand at the point of DR's surface closest to its place on the polygon. Corner 0 of the polygon is the
    texel (0, 0), corner 1 the end of the first line, corner 2 the start of the last line."""
    w, h = size; X = hp['positions']; dr = hp['dr']; q = [X[i] for i in poly]
    p0, p1, p2 = q[0], q[1], q[2]; p3 = q[3] if len(q) == 4 else p1 + p2 - p0
    out = np.zeros((h, w, 3)); own = np.nonzero(np.isin(dr['group'], list(hp['images'])))[0]      # the hand's images, not the forearm's
    for j in range(h):
        for i in range(w):
            u = i / max(w - 1, 1); v = j / max(h - 1, 1)
            x = (1 - u) * (1 - v) * p0 + u * (1 - v) * p1 + (1 - u) * v * p2 + u * v * p3
            d, W = closest_all(dr['P'][own], x); n = int(d.argmin()); k = int(own[n]); im = hp['images'][int(dr['group'][k])]
            uv = W[n] @ dr['UV'][k]
            out[j, i] = im[int(np.floor((uv[1] % 1.0) * im.shape[0])) % im.shape[0], int(np.floor((uv[0] % 1.0) * im.shape[1])) % im.shape[1], :3]
    return out


def unfold(hp):
    """The built hand laid flat for images of its own (paint recipe, parts.hands.charts) instead of DR's: per polygon of
    Hand.polys (chart, {vertex: (u, v)}), u and v from 0 to 1 over the chart, and {chart: (width, height) in mm}.
      back, palm   from the forearm to the knuckles, the two sides of a glove opened along its two edges: across, the
                   length along the section, from the thumb's edge to the little finger's ; down, the distance along the hand
      finger       the four fingers on one chart: across, the tube opened in the middle of its palm side ; down, from the
                   knuckle to the tip ; the tip itself reads the end of the back (the nail)
      thumb        the same for the thumb
    Taken from the vertices' names, so both hands get the same chart."""
    hand = hp['hand']; X = hp['positions']; N = hand.names; ix = hand.idx; lh = hand.frames['side_hand']
    P = lambda n: X[ix[n]]; out = []; size = {}
    lines = dict(back=[['B0', 'B1', 'B2', 'B3'], ['W0', 'W1', 'W2', 'W3'], ['K0', 'K1', 'K2', 'K3', 'K4']],
                 palm=[['B0', 'B5', 'B4', 'B3'], ['W0', 'W5', 'W4', 'W3'], ['K0', 'P1', 'P2', 'P3', 'P4', 'K4']])
    x0 = float(np.mean([P(f'B{i}')[0] for i in range(6)])); x1 = max(P(f'K{i}')[0] for i in range(5)); flat = {}
    for c, rows in lines.items():
        f = flat[c] = {}; long = []; across = []
        for r in rows:
            q = np.r_[0, np.cumsum([np.linalg.norm(P(b) - P(a)) for a, b in zip(r, r[1:])])]; long.append(q[-1]); q = q / q[-1]
            across.append((np.array([P(n) @ lh for n in r]), q))
            for n, u in zip(r, q): f[n] = (float(u), float(np.clip((P(n)[0] - x0) / (x1 - x0), 0, 1)))
        for n in N:                                     # inside the palm: between the wrist's line and the knuckles'
            if n in ('M1', 'M2', 'T0b', 'T0c') and c == 'palm':
                v = float(np.clip((P(n)[0] - x0) / (x1 - x0), 0, 1)); w = f['W5'][1]; k = min(max((v - w) / (1 - w), 0), 1); u = []
                for l, q in across[1:]: o = np.argsort(l); u.append(float(np.interp(P(n) @ lh, l[o], q[o])))
                f[n] = ((1 - k) * u[0] + k * u[1], v)
        if c == 'palm':
            for i in (1, 2, 3): f[f'K{i}'] = ((f[f'P{i}'][0] + f[f'P{i + 1}'][0]) / 2, 1.0)       # the web between two fingers
        f['T0a'] = (0.0, float(np.clip((P('T0a')[0] - x0) / (x1 - x0), 0, 1))); size[c] = (float(np.mean(long)), float(x1 - x0))

    def tube(rings, tip=0.85):
        w = [np.linalg.norm(P(rings[0][2]) - P(rings[0][0])), np.linalg.norm(P(rings[0][1]) - P(rings[0][0])), np.linalg.norm(P(rings[0][2]) - P(rings[0][1]))]
        a, b = w[0] / sum(w), (w[0] + w[1]) / sum(w); mid = [np.mean([P(n) for n in r], 0) for r in rings]
        q = np.r_[0, np.cumsum([np.linalg.norm(m1 - m0) for m0, m1 in zip(mid, mid[1:])])]; return a, b, q / q[-1], float(sum(w)), float(q[-1]), tip
    fingers = {f: [(f'K{f - 1}', f'K{f}', f'P{f}')] + [tuple(f'F{f}{r}{c}' for c in 'abc') for r in (1, 2, 3)] for f in range(1, 5)}
    thumb = [tuple(f'T{r}{c}' for c in 'abc') for r in range(hand.thumb_rings)]
    tubes = [(fingers[f], 'finger', tube(fingers[2])) for f in range(1, 5)] + [(thumb, 'thumb', tube(thumb))]
    for _, c, t in tubes: size[c] = t[3:5]
    laid_over = {k: (o['name'], uv) for o in getattr(hand, 'over', []) for k, uv in o['uv'].items()}
    for number, poly in enumerate(hand.polys):
        if number in laid_over: out.append(laid_over[number]); continue       # DR's own coordinates, on DR's own image (over_tile)
        n = {N[i] for i in poly}; got = None
        for rings, c, (a, b, q, _, _, tip) in tubes:
            if n == set(rings[-1]): r = rings[-1]; got = (c, {r[0]: (a, 1.0), r[1]: (b, 1.0), r[2]: ((a + b) / 2, tip)})
            for i, (r0, r1) in enumerate(zip(rings, rings[1:])):
                for (p, s), (u0, u1) in (((0, 1), (a, b)), ((1, 2), (b, 1.0)), ((2, 0), (0.0, a))):
                    if n == {r0[p], r0[s], r1[p], r1[s]}: got = (c, {r0[p]: (u0, q[i]), r0[s]: (u1, q[i]), r1[p]: (u0, q[i + 1]), r1[s]: (u1, q[i + 1])})
        if got is None:
            c = 'back' if n <= set(flat['back']) else 'palm'; got = (c, {m: flat[c][m] for m in n})
        out.append((got[0], {ix[m]: uv for m, uv in got[1].items()}))
    return out, size


def webs(hand, laid):
    """The skin between two fingers, read on the root of a finger (paint recipe, parts.hands.webs): a band laid over the knuckles
    covers it on an open hand, and a fist opens it between the fingers, where a palm painted with the band would come out black."""
    ix = hand.idx; out = {}; root = next(uv for (c, uv), p in zip(laid, hand.polys) if c == 'finger' and set(p) == {ix[n] for n in ('P2', 'K2', 'F21c', 'F21b')})
    p, k, c = root[ix['P2']], root[ix['K2']], root[ix['F21c']]
    for i in (1, 2, 3):
        a, m, b = ix[f'P{i}'], ix[f'K{i}'], ix[f'P{i + 1}']
        for q, poly in enumerate(hand.polys[:hand.sheet]):
            if set(poly) == {a, m, b}: out[q] = ('finger', {a: p, m: k, b: ((p[0] + c[0]) / 2, (p[1] + c[1]) / 2)})
    return out


def band(hand, name, faces):
    """Faces of the band between the forearm and the wrist painted as what is laid over the hand (paint recipe, parts.hands.band):
    18 bones take the whole twist of a forearm at the wrist, which opens the bare corner between a sleeve and the band tied to it."""
    ix = hand.idx; out = {}
    for i in faces:
        if not isinstance(i, int):                                  # a polygon of the hand itself, by its corners' names
            q = next(q for q, p in enumerate(hand.polys[:hand.sheet]) if set(p) == {ix[n] for n in i})
            out[q] = (name, {v: ((k % 2) * 0.25, (k // 2) * 0.3) for k, v in enumerate(hand.polys[q])}); continue
        a, b, c, d = (ix[n] for n in (f'B{i}', f'B{(i + 1) % 6}', f'W{i}', f'W{(i + 1) % 6}'))
        out[next(q for q, p in enumerate(hand.polys[:hand.sheet]) if set(p) == {a, b, c, d})] = (name, {a: (0.0, 0.0), b: (0.25, 0.0), c: (0.0, 0.3), d: (0.25, 0.3)})
    return out


def over_tile(hand, name, M, size):
    """(rgb, ok, {polygon: {vertex: (u, v) from 0 to 1}}) of a thing laid over the hand (build.Hand.over). An image read
    once over is brought down to `size` as it is ; one DR repeats along the thing (a row of studs) is drawn out, a band of
    the tile per polygon: the console's image does not repeat."""
    o = next(x for x in hand.over if x['name'] == name); w, h = size; m = hand.src.mesh
    im = M.image(M.gidx(m.objects[o['object']]['tag'], 0)).astype(float); ih, iw = im.shape[:2]; at = {}; n = 4
    span = max(np.ptp(np.array(list(uv.values())), axis=0).max() for uv in o['uv'].values())
    def mean(u, v):
        px = im[np.floor((v % 1.0) * ih).astype(int) % ih, np.floor((u % 1.0) * iw).astype(int) % iw]; a = px[..., 3:] / 255.0
        s = a.sum(-2); return (px[..., :3] * a).sum(-2) / np.maximum(s, 1e-9), s[..., 0] / px.shape[-2]
    g = (np.arange(n) + 0.5) / n
    if span <= 1.3:
        X, Y, a, b = np.meshgrid(np.arange(w), np.arange(h), g, g, indexing='xy'); X, Y, a, b = [q.transpose(0, 1, 2, 3).reshape(h, w, -1) for q in (X, Y, a, b)]
        rgb, cover = mean((X + a) / w, (Y + b) / h)
        for k, uv in o['uv'].items():
            c = np.array(list(uv.values())); c = np.clip(c - np.floor(c.mean(0)), 0, 1); at[k] = dict(zip(uv, map(tuple, c.tolist())))
        return rgb, cover >= 0.5, at
    if h % len(o['polys']): raise SystemExit(f'hands.over {name}: {h} lines for {len(o["polys"])} polygons')
    rows = h // len(o['polys']); rgb = np.zeros((h, w, 3)); ok = np.zeros((h, w), bool)
    for i, k in enumerate(o['polys']):
        uv = o['uv'][k]; q = around([v for v in hand.polys[k]])
        if len(q) != 4: raise SystemExit(f'hands.over {name}: a polygon that repeats its image is a quad')
        c = [np.array(uv[v]) for v in q]                            # turned so that the image repeats down the band
        if abs(c[1][1] - c[0][1]) > abs(c[3][1] - c[0][1]): q = q[1:] + q[:1]; c = c[1:] + c[:1]
        X, Y, a, b = [z.reshape(rows, w, -1) for z in np.meshgrid(np.arange(w), np.arange(rows), g, g, indexing='xy')]
        x = ((X + a) / w)[..., None]; y = ((Y + b) / rows)[..., None]; p = (1 - y) * ((1 - x) * c[0] + x * c[1]) + y * ((1 - x) * c[3] + x * c[2])
        r, cover = mean(p[..., 0], p[..., 1]); rgb[i * rows:(i + 1) * rows] = r; ok[i * rows:(i + 1) * rows] = cover >= 0.5
        y0, y1 = i * rows / (h - 1), ((i + 1) * rows - 1) / (h - 1); at[k] = dict(zip(q, ((0.0, y0), (1.0, y0), (1.0, y1), (0.0, y1))))
    return rgb, ok, at


def under(rgb, bare, share):
    """The hand under what is laid over it: painted with it only where the texel and those around it are wholly covered
    (where the sorting lets the hand pass in front, the same colour shows), bare elsewhere: no texel stands out along its
    edge, the built hand being up to a few millimetres off DR's."""
    full = share > 0.99; p = np.pad(full, 1, mode='edge'); h, w = full.shape
    inner = np.all([p[1 + dy:1 + dy + h, 1 + dx:1 + dx + w] for dy in (-1, 0, 1) for dx in (-1, 0, 1)], axis=0)
    return np.where(inner[..., None], rgb, bare)


def bake_chart(hp, dr, chart, laid, size, n=4, start=14.0, deep=40.0, without=None, smooth=False):
    """One chart of `unfold` painted from DR (bake.py Dr) in a tile of `size` (w, h) texels: the points of a texel look at DR
    from `start` mm outside the built hand, straight in, and see what DR lays outermost (a stud over its strap). A texel
    takes the mean of the points that fell on the object most of them fell on: the edge of a strap stays sharp. A finger or
    a thumb sees DR's own fingers or thumb alone. without: a mask of DR's triangles left out ;
    smooth: DR's image read as the console shows it, its texels mixed. Returns dict(rgb, cover, gap: mm from the built hand to DR, at: DR's triangle seen by each point, tex: its texel)."""
    import bake as BK
    hand = hp['hand']; src = hand.src; X = hp['positions']; HB = hand_tool(); w, h = size
    Xw = (np.c_[X, np.ones(len(X))] @ src.Hi.T)[:, :3]; T = []; UV = []; done = False
    for poly, (c, uv) in zip(hand.polys, laid):
        if c != chart or (chart == 'finger' and not {hand.names[i] for i in poly} <= {'K1', 'K2', 'P2', *(f'F2{r}{k}' for r in (1, 2, 3) for k in 'abc')}): continue
        if chart in ('finger', 'thumb') and len(poly) == 3: continue       # the tip reads the end of the back
        for t in ([poly] if len(poly) == 3 else [(poly[0], poly[1], poly[2]), (poly[1], poly[3], poly[2])]): T.append(t); UV.append([uv[i] for i in t])
    T = np.array(T); UV = np.array(UV) * [w - 1, h - 1]
    fn = np.cross(Xw[T[:, 1]] - Xw[T[:, 0]], Xw[T[:, 2]] - Xw[T[:, 0]]); vn = np.zeros_like(Xw)
    for k in range(3): np.add.at(vn, T[:, k], fn)
    g = (np.arange(n) + 0.5) / n - 0.5; gx, gy = np.meshgrid((np.arange(w)[:, None] + g).ravel(), (np.arange(h)[:, None] + g).ravel()); q = np.stack([gx.ravel(), gy.ravel()], 1)
    e1, e2 = UV[:, 1] - UV[:, 0], UV[:, 2] - UV[:, 0]; det = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]; ok = np.abs(det) > 1e-9; det = np.where(ok, det, 1.0)
    d = q[:, None] - UV[None, :, 0]; b = (d[..., 0] * e2[None, :, 1] - d[..., 1] * e2[None, :, 0]) / det; c = (e1[None, :, 0] * d[..., 1] - e1[None, :, 1] * d[..., 0]) / det
    low = np.where(ok, np.minimum(np.minimum(b, c), 1 - b - c), -np.inf); k = low.argmax(1); r = np.arange(len(q)); inside = low[r, k] > -0.35
    W = np.stack([1 - b[r, k] - c[r, k], b[r, k], c[r, k]], 1); W = np.maximum(W, 0); W /= W.sum(1, keepdims=True)
    pt = (W[:, :, None] * Xw[T[k]]).sum(1); nn = (W[:, :, None] * vn[T[k]]).sum(1); nn /= np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-9)
    keep = dr.keep.copy(); rows = lambda idx: {tuple(t) for t in np.sort(src.mesh.T[idx], 1).tolist()}; own = [tuple(t) for t in np.sort(dr.T, 1).tolist()]
    if chart == 'finger': f = rows(hand.tri_of[2]); keep &= np.array([t in f for t in own])
    elif chart == 'thumb': f = rows(np.concatenate([hand.tri_of[i] for i in range(1, 5)])); keep &= np.array([t not in f for t in own])
    if without is not None: keep &= ~without
    keep &= (dr.hi >= Xw.min(0) - 30).all(1) & (dr.lo <= Xw.max(0) + 30).all(1); near = np.nonzero(keep)[0]
    # cast() keeps the furthest crossings first: the rays go out from `deep` mm inside, so the outermost layer comes first
    tri, bary, dist = BK.cast(pt - nn * deep, nn, dr.P[near], np.full(len(pt), deep + start)); gap = np.where(tri[:, 0] >= 0, dist[:, 0] - deep, np.nan)
    lost = np.nonzero(inside & ((tri[:, 0] < 0) | (np.abs(np.nan_to_num(gap, nan=99.0)) > 0.75 * deep)))[0]
    for i in lost:                                        # nothing straight in: the nearest of DR's surface
        dd, ww = closest_all(dr.P[near], pt[i]); j = int(dd.argmin()); tri[i] = -1; tri[i, 0] = j; bary[i, 0] = ww[j]; gap[i] = dd[j]
    rgb = np.zeros((len(q), 3)); left = np.ones(len(q)); top = np.zeros(len(q), int) - 1
    for l in range(tri.shape[1]):
        m = (tri[:, l] >= 0) & (left > 1e-3)
        if not m.any(): break
        col, al = dr.colour(near[tri[m, l]], bary[m, l], smooth); al = np.where(dr.blend[near[tri[m, l]]] == 1, al, 1.0); rgb[m] += (left[m] * al)[:, None] * col
        seen = left[m] * al > 0.5; at = np.nonzero(m)[0]; top[at[seen]] = dr.img[near[tri[m, l]]][seen]; left[m] *= 1 - al
    good = inside & (left < 0.5); tex = (np.rint(q[:, 1] - 1e-9) * w + np.rint(q[:, 0] - 1e-9)).astype(int); out = np.zeros((w * h, 3)); cover = np.zeros(w * h)
    for t in np.unique(tex[good]):
        m = np.nonzero(good & (tex == t))[0]; o, cnt = np.unique(top[m], return_counts=True); m2 = m[top[m] == o[cnt.argmax()]]
        out[t] = (rgb[m2] / (1 - left[m2])[:, None]).mean(0); cover[t] = len(m) / n ** 2
    return dict(rgb=out.reshape(h, w, 3), cover=cover.reshape(h, w), gap=float(np.nanmean(np.abs(gap[inside]))), tex=tex[good], at=near[tri[good, 0]])


def match_ring(hand_ring, body_ring):
    """Order of the body's ring vertices (indices into body_ring) that faces the hand's borrowed ring: the turn
    and the start that bring the two rings closest (both are rings around the same forearm)."""
    A = np.asarray(hand_ring, float); Bq = np.asarray(body_ring, float); n = len(A)
    A = A - A.mean(0); Bc = Bq - Bq.mean(0)
    A = A / np.linalg.norm(A, axis=1, keepdims=True); Bc = Bc / np.linalg.norm(Bc, axis=1, keepdims=True)
    best = None
    for rev in (False, True):
        idx = list(range(n))[::-1] if rev else list(range(n))
        for j in range(n):
            order = idx[j:] + idx[:j]; cost = float(np.linalg.norm(A - Bc[order], axis=1).sum())
            if best is None or cost < best[0]: best = (cost, order)
    return best[1]
