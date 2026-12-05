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
