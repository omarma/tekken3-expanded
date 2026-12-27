"""The DR side of the body builder: the combat mesh in its rest pose, cut by planes.

A ring of the new model is read off a plane cut of DR's mesh: the convex hull of the cut (one shell, whatever
layers DR stacks there), sampled in N directions around its centre, then scaled about that centre so that the
ring's own perimeter is the girth wanted at that place. The perimeter of a convex outline is pi times its mean
width over every direction it can be looked at from, so a ring with the hull's perimeter is, on average, as wide
on screen as DR, which a ring merely inscribed in the hull is not (a hexagon inscribed in a circle is 4.5 % short).
It is also the quantity the build targets are written in (study/physique.py: girth = perimeter of the hull of a cut).

World: DR's rest pose, millimetres, y up, the fighter faces +z, its right side is -x.
"""
from __future__ import annotations

import json, math, os, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / 'study'), str(HERE.parent)]
import corpus as C
import dr_skeleton as SK

# the setup's work folder (tools/psp/dr_model_install.py Chain), unless DR_MODELS names another
DATA = Path(os.environ.get('DR_MODELS') or Path(__file__).resolve().parents[3] / 'workspace/ttt1-import/dr-models/dr-models')
OWN = 111                                   # first joint a costume owns (wings, chains, flaps): not body


def unit(v):
    v = np.asarray(v, float); n = np.linalg.norm(v)
    return v / n if n > 1e-12 else v


def hull(Q):
    """Convex hull of 2D points, counter-clockwise, as an array (k, 2)."""
    pts = sorted(set(map(tuple, np.round(np.asarray(Q, float), 4))))
    if len(pts) < 3: return np.array(pts, float).reshape(-1, 2)
    def half(ps):
        h = []
        for p in ps:
            while len(h) >= 2 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0: h.pop()
            h.append(p)
        return h
    return np.array(half(pts)[:-1] + half(pts[::-1])[:-1], float)


def perimeter(P):
    """Perimeter of a closed polygon (k, d)."""
    P = np.asarray(P, float)
    return float(np.linalg.norm(P - np.roll(P, -1, 0), axis=1).sum())


def centroid(H):
    """Area centroid of a convex polygon (k, 2)."""
    x, y = H[:, 0], H[:, 1]; xn, yn = np.roll(x, -1), np.roll(y, -1)
    cr = x * yn - xn * y; a = cr.sum() / 2
    if abs(a) < 1e-9: return H.mean(0)
    return np.array([((x + xn) * cr).sum(), ((y + yn) * cr).sum()]) / (6 * a)


def on_hull(H, c, angles):
    """Points of the hull H (k, 2, counter-clockwise) seen from c in each direction of `angles` (radians)."""
    out = []
    A, B = H, np.roll(H, -1, 0)
    for t in angles:
        d = np.array([math.cos(t), math.sin(t)]); n = np.array([-d[1], d[0]])
        sa, sb = (A - c) @ n, (B - c) @ n
        k = (sa * sb <= 0) & (sa != sb)
        u = sa[k] / (sa[k] - sb[k]); along = ((A[k] + u[:, None] * (B[k] - A[k])) - c) @ d
        out.append(c + max(float(along.max()), 0.0) * d if len(along) else c)
    return np.array(out)


class Cut:
    """One plane cut of the source: the hull of what it crosses, in the plane's own axes (u, v)."""
    def __init__(s, o, u, v, pts):
        s.o, s.u, s.v = o, u, v
        s.n = len(pts)
        s.H = hull(pts) if len(pts) >= 3 else np.zeros((0, 2))
        s.ok = len(s.H) >= 3
        s.c = centroid(s.H) if s.ok else np.zeros(2)
        s.girth = perimeter(s.H) if s.ok else 0.0

    def ring(s, angles, girth=None, centre=None):
        """(N, 3) points of the world: the hull in the N directions, scaled about the centre so that the ring's
        perimeter is `girth` (default: the hull's)."""
        c = s.c if centre is None else centre
        R = on_hull(s.H, c, angles) - c
        k = (s.girth if girth is None else girth) / max(perimeter(R), 1e-9)
        R = R * k + c
        return s.o + R[:, :1] * s.u + R[:, 1:] * s.v

    def world(s, q): return s.o + q[0] * s.u + q[1] * s.v


class Source:
    """A DR costume as the builder reads it: the live, opaque triangles of the combat mesh that belong to the body
    (not to a bone the costume owns, nor to an accessory by their image), their body part and side, the skeleton
    sheet of the fighter."""

    def __init__(s, costume, accessory_images=True, leave=()):
        import sheets as SH
        s.M = M = C.Model(costume); s.sk = sk = M.skel; s.m = m = M.mesh(2)
        s.key = costume; s.name = M.name
        f = SK.OUT / f"{SK.key(M.name)}{'-c%d' % M.costume if M.costume else ''}.json"
        if not f.exists(): f = SK.OUT / f'{SK.key(M.name)}.json'
        if not f.exists(): raise SystemExit(f'no skeleton sheet {f}: python tools/psp/dr_skeleton.py "{M.name}"')
        s.sheet = S = json.loads(f.read_text(encoding='utf-8')); s.sheet_file = f
        s.frame = {b['row']: dict(R=np.array(b['rest_rotation']), origin=np.array(b['rest_origin']),
                                  pivot=np.array(b['rest_pivot']), offset=b['offset'], parent_part=b['parent_part'])
                   for b in S['bones']}
        s.B = np.array(sk.B)
        # triangles: live, not additive (glows), with what they hang from
        blend = np.array([SH.blend_mode(o) for o in m.objects])
        keep = m.live & (blend[m.tobj] != 3)
        own = np.zeros(len(m.V)); part = np.zeros((len(m.V), len(C.PARTS))); side = np.zeros((len(m.V), 2))
        pid = {p: i for i, p in enumerate(C.PARTS)}
        for k in range(8):
            j = m.J[:, k]; w = m.W[:, k]
            for jj in np.unique(j[(j >= 0) & (w > 0)]):
                sel = (j == jj) & (w > 0)
                if jj >= OWN: own[sel] += w[sel]; continue
                part[sel, pid[C.PART_OF.get(int(jj), 'torso')]] += w[sel]
                sd = C.side_of(int(jj), sk.par)
                if sd: side[sel, 0 if sd == 'D' else 1] += w[sel]
        T = m.T[keep]
        body = own[T].mean(1) < 0.5
        # an opaque object painted with the image of what hangs from the costume's own bones is part of that
        # accessory, whatever bone carries it (the roots of a pair of wings laid on the back, weighted on the
        # chest): a ring cut around it would stand off the body by the thickness of the accessory
        s.with_accessory = 0
        if accessory_images:
            img = np.array([M.gidx(o['tag'], 0) if M.gidx(o['tag'], 0) is not None else -1 - k for k, o in enumerate(m.objects)])
            tobj = m.tobj[keep]; theirs = set(img[tobj[~body]].tolist())
            more = body & np.isin(img[tobj], sorted(theirs)) & (blend[tobj] == 0)
            s.with_accessory = int(more.sum()); body &= ~more
        # what the recipe leaves out (rules.py, leave)
        if len(leave): body &= ~np.isin(m.tobj[keep], list(leave))
        s.T = T[body]; s.P = m.V[s.T]; s.tobj = m.tobj[keep][body]
        s.tblend = blend[s.tobj]                    # 0 opaque ; 1 laid over the surface with alpha (a mark, a chain)
        s.tpart = np.array(C.PARTS)[part[s.T].sum(1).argmax(1)]
        sd = side[s.T].sum(1)
        s.tside = np.where(sd.sum(1) < 0.75, '', np.where(sd[:, 0] >= sd[:, 1], 'D', 'G'))
        s.left_out = int((~body).sum())
        s.normal = unit_rows(np.cross(s.P[:, 1] - s.P[:, 0], s.P[:, 2] - s.P[:, 0]))

    def joint(s, j): return s.B[j][:3, 3].copy()

    def mask(s, parts, side=None):
        k = np.isin(s.tpart, parts)
        if side: k &= (s.tside == side) | (s.tside == '')
        return k

    def cut(s, mask, o, n, u, v, radius=None, keep=None, bring=None):
        """Cut of the triangles `mask` by the plane through o of normal n, in the axes (u, v) of the plane.
        radius: only what lies within that distance of o ; keep(points (k, 3)) -> bool mask, a further filter ;
        bring(points (k, 3)) -> points: moves the cut's points before the outline is taken (a wall the outline
        must not pass: what lies beyond is brought onto it)."""
        P = s.P[mask]; d = (P - o) @ n; pts = []
        for a, b in ((0, 1), (1, 2), (2, 0)):
            da, db = d[:, a], d[:, b]; x = da * db < 0
            if x.any():
                t = (da[x] / (da[x] - db[x]))[:, None]; pts.append(P[x, a] + t * (P[x, b] - P[x, a]))
        X = np.concatenate(pts) if pts else np.zeros((0, 3))
        if len(X) and radius is not None: X = X[np.linalg.norm(X - o, axis=1) <= radius]
        if len(X) and keep is not None: X = X[keep(X)]
        if len(X) and bring is not None: X = bring(X)
        return Cut(o, u, v, np.stack([(X - o) @ u, (X - o) @ v], 1) if len(X) else np.zeros((0, 2)))


def unit_rows(A):
    n = np.linalg.norm(A, axis=1, keepdims=True)
    return A / np.maximum(n, 1e-12)
