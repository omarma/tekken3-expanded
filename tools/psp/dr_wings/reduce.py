#!/usr/bin/env python3
"""Brings a wing of DR down to a budget of triangles, keeping DR's own vertices.

The reduced wing is still DR's shell: a subset of its positions, each face re-meshed between them. A kept position
keeps its place on DR's image and its weights, so the reduced wing reads DR's image as it is and is posed by DR's
own bones in every frame.

What is measured, texel by texel of DR's image and face by face (a sample = a texel centre DR's face covers, or
the middle of a triangle of DR that holds no texel centre ; each sample stands for its share of the area of its
triangle on the wing, since DR does not spend its texels evenly: the rolled leading edge has few):

  lost       the sample is no longer under any triangle of the face: a piece of the silhouette is gone ;
  deviation  the sample is still read: how far the reduced face is from DR's face there, in mm, over the frames
             given (root mean square, each frame with its weight).

A triangle of the reduced wing may span a gap between two feathers: the texels it reads there are not DR's, the
painter leaves them clear and the outline is cut by the texels, as Namco cuts the feathers of its own wings. So
covering more than DR costs nothing here, and uncovering costs LOST mm over the area uncovered.

One step removes one position: it is moved onto a neighbour (the triangles between the two vanish). A position of
the rim only moves along the rim. A step is refused when it turns a triangle over on the image. Each step taken is
the one that costs the least per triangle saved ; a triangle of the front face and one of the back face on the same
three positions count as one (drawn once, on both sides).
"""
from __future__ import annotations

import numpy as np

LOST = 100.0        # mm: what a texel of DR that is no longer covered costs, as if it were that far off
MIN_AREA = 0.02     # texels: a triangle thinner than this on the image is not allowed (it would read nothing)


def samples(shell):
    """The points each face of DR is measured at: for face f (0 front, 1 back), arrays xy (k, 2) on the image, tri
    (k,) the triangle of DR, bary (k, 3) its weights there, area (k,) the mm2 of the wing at rest the sample
    stands for, texel (k,) True for a texel centre (False: the middle of a triangle that holds none)."""
    w, h = shell.size; ys, xs = np.mgrid[0:h, 0:w]; q = np.stack([xs + 0.5, ys + 0.5], -1).reshape(-1, 2).astype(float)
    P = shell.V[shell.tri]; A3 = np.linalg.norm(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), axis=1) / 2
    out = []
    for f in (0, 1):
        hit = np.full(len(q), -1); bary = np.zeros((len(q), 3)); mine = np.nonzero(shell.front == (f == 0))[0]
        for t in mine:
            b = barycentric(q, shell.uv[shell.tri[t]]); ins = (b >= -1e-9).all(1) & (hit < 0)
            hit[ins] = t; bary[ins] = b[ins]
        k = hit >= 0; xy, tri, bar, tex = [q[k]], [hit[k]], [bary[k]], [np.ones(int(k.sum()), bool)]
        empty = [t for t in mine if not (hit == t).any() and A3[t] > 0]
        if empty:
            xy.append(shell.uv[shell.tri[empty]].mean(1)); tri.append(np.array(empty)); bar.append(np.full((len(empty), 3), 1 / 3))
            tex.append(np.zeros(len(empty), bool))
        tri = np.concatenate(tri); n = np.bincount(tri, minlength=len(shell.tri))
        out.append(dict(xy=np.concatenate(xy), tri=tri, bary=np.concatenate(bar), area=A3[tri] / n[tri], texel=np.concatenate(tex)))
    return out


def shown(shell):
    """(h, w) bool: the texels of DR's image the wing shows (a texel centre under one of DR's triangles). The
    painter leaves every other texel clear: that is what cuts the outline of a reduced wing."""
    w, h = shell.size; m = np.zeros((h, w), bool)
    for S in samples(shell):
        xy = S['xy'][S['texel']]; m[np.floor(xy[:, 1]).astype(int), np.floor(xy[:, 0]).astype(int)] = True
    return m


def barycentric(q, T):
    a, b, c = T; v0, v1 = b - a, c - a; den = v0[0] * v1[1] - v0[1] * v1[0]
    if abs(den) < 1e-12: return np.full((len(q), 3), -1.0)
    d = q - a; u = (d[:, 0] * v1[1] - d[:, 1] * v1[0]) / den; v = (v0[0] * d[:, 1] - v0[1] * d[:, 0]) / den
    return np.stack([1 - u - v, u, v], 1)


class Reducer:
    """State of the reduction of one shell. P (frames, n, 3): the positions in each frame ; weight (frames,)."""

    def __init__(s, shell, P, weight, lost=LOST):
        s.shell = shell; s.uv = shell.uv; s.P = np.asarray(P, float); s.w = np.asarray(weight, float) / np.sum(weight)
        s.lost = lost; s.sign = (1.0, -1.0)
        s.faces = [{i: tuple(int(x) for x in shell.tri[t]) for i, t in enumerate(np.nonzero(shell.front == (f == 0))[0])} for f in (0, 1)]
        s.next = [len(s.faces[0]), len(s.faces[1])]
        s.alive = set(range(len(shell.V))); s.rim = set(shell.rim)
        S = samples(shell); s.xy = [S[0]['xy'], S[1]['xy']]; s.area = [S[0]['area'] / 100.0, S[1]['area'] / 100.0]     # cm2
        # DR's own surface at each sample, in each frame
        s.truth = []
        for f in (0, 1):
            c = shell.tri[S[f]['tri']]; s.truth.append(np.einsum('kc,fkcx->fkx', S[f]['bary'], s.P[:, c]))
        # where each sample lies now (a key of faces[f], or -1) and what it costs
        remap = [{int(t): i for i, t in enumerate(np.nonzero(shell.front == (f == 0))[0])} for f in (0, 1)]
        s.loc = [np.array([remap[f][int(t)] for t in S[f]['tri']]) for f in (0, 1)]
        s.cost = [np.zeros(len(s.xy[f])) for f in (0, 1)]
        s.steps = []

    # ---- measures
    def count(s) -> int:
        """Triangles to draw: a triangle of each face on the same three positions is one, drawn on both sides."""
        a = {frozenset(t) for t in s.faces[0].values()}; b = {frozenset(t) for t in s.faces[1].values()}
        return len(a | b)

    def used(s) -> set:
        """The positions a triangle still stands on (one whose triangles have all closed up is no longer of the wing)."""
        return {i for f in (0, 1) for t in s.faces[f].values() for i in t}

    def positions(s) -> int: return len(s.used())

    def _place(s, f, idx, tris):
        """Where the samples idx of face f fall among the triangles `tris` {key: (a, b, c)}: (key or -1, cost)."""
        q = s.xy[f][idx]; loc = np.full(len(idx), -1); cost = s.lost * s.area[f][idx]
        for key, t in tris.items():
            b = barycentric(q, s.uv[list(t)]); ins = (b >= -1e-9).all(1) & (loc < 0)
            if not ins.any(): continue
            built = np.einsum('kc,fcx->fkx', b[ins], s.P[:, list(t)])
            d2 = ((built - s.truth[f][:, idx[ins]]) ** 2).sum(2)
            loc[ins] = key; cost[ins] = np.sqrt((s.w[:, None] * d2).sum(0)) * s.area[f][idx[ins]]
        return loc, cost

    def measures(s):
        """Share of the wing's area that is lost, and deviation in mm over the rest (mean by area, 95th centile,
        worst)."""
        c = np.concatenate(s.cost); a = np.concatenate(s.area); lost = np.concatenate(s.loc) < 0
        d = c[~lost] / a[~lost]; order = np.argsort(d); cum = np.cumsum(a[~lost][order])
        p95 = float(d[order][np.searchsorted(cum, 0.95 * cum[-1])]) if len(d) else 0.0
        return dict(lost=float(a[lost].sum() / a.sum()), mean=float(c[~lost].sum() / a[~lost].sum()) if len(d) else 0.0,
                    p95=p95, worst=float(d.max()) if len(d) else 0.0)

    # ---- one step
    def _try(s, u, v):
        """The step u -> v: None when refused, else (cost delta, per face (dead keys, new triangles, idx, loc, cost))."""
        delta = 0.0; plan = []
        for f in (0, 1):
            fan = {k: t for k, t in s.faces[f].items() if u in t}
            if not fan: plan.append(None); continue
            if not any(v in t for t in fan.values()): return None            # no edge u-v on this face
            # the link of the edge on this face: the positions both ends touch are the ones facing the edge
            nu = {x for t in fan.values() for x in t} - {u, v}
            nv = {x for t in s.faces[f].values() if v in t for x in t} - {u, v}
            facing = {x for t in fan.values() if v in t for x in t} - {u, v}
            if (nu & nv) != facing: return None
            new = {}; have = {frozenset(t) for k, t in s.faces[f].items() if k not in fan}
            for k, t in fan.items():
                if v in t: continue
                t2 = tuple(v if x == u else x for x in t)
                a = s.uv[list(t2)]; area = ((a[1, 0] - a[0, 0]) * (a[2, 1] - a[0, 1]) - (a[1, 1] - a[0, 1]) * (a[2, 0] - a[0, 0])) / 2
                if area * s.sign[f] < MIN_AREA or frozenset(t2) in have: return None
                new[k] = t2; have.add(frozenset(t2))
            idx = np.nonzero(np.isin(s.loc[f], list(fan)) | (s.loc[f] < 0))[0]
            loc, cost = s._place(f, idx, new)
            delta += float(cost.sum() - s.cost[f][idx].sum())
            plan.append((list(fan), new, idx, loc, cost))
        return delta, plan

    def candidates(s):
        for f in (0, 1):
            for t in s.faces[f].values():
                for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
                    for u, v in ((a, b), (b, a)):
                        if u in s.rim and v not in s.rim: continue        # the rim only moves along the rim
                        yield u, v

    def step(s) -> bool:
        """Takes the cheapest step per triangle saved. False when no step is left."""
        best = None; seen = set(); n0 = s.count()
        for u, v in s.candidates():
            if (u, v) in seen: continue
            seen.add((u, v))
            r = s._try(u, v)
            if r is None: continue
            delta, plan = r
            saved = n0 - s._count_after(plan)
            if saved <= 0: continue
            key = (delta / saved, u, v)
            if best is None or key < best[0]: best = (key, u, v, delta, plan)
        if best is None: return False
        _, u, v, delta, plan = best
        for f, p in enumerate(plan):
            if p is None: continue
            dead, new, idx, loc, cost = p
            for k in dead: del s.faces[f][k]
            s.faces[f].update(new); s.loc[f][idx] = loc; s.cost[f][idx] = cost
        s.alive.discard(u); s.rim.discard(u)
        s.steps.append((u, v, delta))
        return True

    def _count_after(s, plan) -> int:
        sets = []
        for f, p in enumerate(plan):
            cur = dict(s.faces[f])
            if p is not None:
                for k in p[0]: del cur[k]
                cur.update(p[1])
            sets.append({frozenset(t) for t in cur.values()})
        return len(sets[0] | sets[1])

    def mesh(s):
        """The reduced wing: positions kept (indices into the shell), and its polygons as
        [(a, b, c), sides] with sides 'front', 'back' or 'both' (a, b, c in the front face's winding on the image
        for 'front' and 'both')."""
        a = {frozenset(t): t for t in s.faces[0].values()}; b = {frozenset(t): t for t in s.faces[1].values()}
        out = [(a[k], 'both' if k in b else 'front') for k in a] + [(b[k], 'back') for k in b if k not in a]
        return sorted(s.used()), out


def ladder(shell, P, weight, budgets, lost=LOST, log=None):
    """Reduces the shell step by step and returns {budget: (kept positions, polygons, measures)} for each budget of
    triangles, the first state that holds in it."""
    R = Reducer(shell, P, weight, lost); out = {}; todo = sorted(budgets, reverse=True)
    while todo:
        n = R.count()
        while todo and n <= todo[0]:
            kept, polys = R.mesh(); out[todo.pop(0)] = (kept, polys, dict(R.measures(), triangles=n, positions=len(kept)))
        if not todo: break
        if not R.step():
            for b in todo: out[b] = None
            break
        if log: log(f'{R.count():4d} triangles, {R.positions():3d} positions, last step {R.steps[-1][0]} -> {R.steps[-1][1]} ({R.steps[-1][2]:+.0f})')
    return out


def fit(shell, kept, polys, P, P0=None, hold=0.02, uv=None, outward=1.0, turn=1.0, rounds=6):
    """The kept positions moved so that the reduced surface, not its vertices, lies on DR's.

    A flat polygon strung between vertices of a rounded surface passes under it: a wing reduced on DR's own vertices
    is smaller than DR's all round (measured on Devil Jin at 64 triangles a wing, guard, eight views: 10.8 % of the
    outline missing, 1.0 % standing out). Here each kept position is free: the positions are those that bring the
    reduced faces nearest to DR's surface, by least squares over the samples (each with the area it stands for). A
    position stays where it reads the image.

    outward: how many times more a sample costs when the reduced face passes under DR's surface there than over it
    (counted along DR's normal). At 1 the faces lie as much under as over DR's surface, and the wing is still
    smaller on screen: an outline is made of the points that stand out most. Measured on Devil Jin at 64 triangles a
    wing (guard, the engine's picture, eight views ; outline missing / standing out): 8.2 % / 1.5 % at 1, 6.5 % /
    2.9 % at 4, 5.2 % / 5.0 % at 10, where the corners of the polygons stand out as points.

    P (n, 3): every position of DR's wing in one pose ; kept, polys: the reduced wing (Reducer.mesh) ; P0 (len(kept),
    3): where the kept positions are held to, weakly (default: DR's own, P[kept]) ; hold: the weight of that hold,
    as a share of the mean weight of a sample ; uv (n, 2): the places of the positions on the image when they are no
    longer DR's own (cover) ; turn: +1 when DR's triangles are counter-clockwise seen from outside, -1 otherwise.
    Returns the positions (len(kept), 3), the root mean square distance of the samples to the reduced faces before
    and after (mm), and the mean height of the reduced faces over DR's surface after (mm, negative: under)."""
    kept = list(kept); col = {v: i for i, v in enumerate(kept)}; P = np.asarray(P, float); n = len(kept)
    P0 = P[kept] if P0 is None else np.asarray(P0, float); uv = shell.uv if uv is None else uv
    S = samples(shell); rows = []; truth = []; wts = []; nor = []
    DN = np.cross(P[shell.tri[:, 1]] - P[shell.tri[:, 0]], P[shell.tri[:, 2]] - P[shell.tri[:, 0]]) * turn
    DN = DN / np.maximum(np.linalg.norm(DN, axis=1, keepdims=True), 1e-12)
    for f in (0, 1):
        tris = [t for t, side in polys if side == 'both' or (side == 'front') == (f == 0)]
        q = S[f]['xy']; done = np.zeros(len(q), bool); c = shell.tri[S[f]['tri']]
        T = np.einsum('kc,kcx->kx', S[f]['bary'], P[c])
        for t in tris:
            b = barycentric(q, uv[list(t)]); ins = (b >= -1e-9).all(1) & ~done
            if not ins.any(): continue
            done |= ins
            A = np.zeros((int(ins.sum()), n)); A[:, [col[int(x)] for x in t]] = b[ins]
            rows.append(A); truth.append(T[ins]); wts.append(S[f]['area'][ins]); nor.append(DN[S[f]['tri'][ins]])
    A = np.concatenate(rows); T = np.concatenate(truth); w = np.concatenate(wts); w = w / w.mean(); N = np.concatenate(nor)
    sw = np.sqrt(w)[:, None]; lam = np.sqrt(hold * len(w) / n)
    X = np.linalg.lstsq(np.concatenate([A * sw, lam * np.eye(n)]), np.concatenate([T * sw, lam * P0]), rcond=None)[0]
    if outward > 1.0:
        # the same with the samples the faces pass under counted `outward` times along DR's normal: the unknowns are
        # then tied across x, y and z, and which samples those are is found by rounds
        m = len(w); base = np.zeros((3 * m + 3 * n, 3 * n)); rhs = np.zeros(3 * m + 3 * n)
        for c in range(3):
            base[c * m:(c + 1) * m, c::3] = A * sw; rhs[c * m:(c + 1) * m] = T[:, c] * sw[:, 0]
            base[3 * m + c * n:3 * m + (c + 1) * n, c::3] = lam * np.eye(n); rhs[3 * m + c * n:3 * m + (c + 1) * n] = lam * P0[:, c]
        E = (A[:, :, None] * N[:, None, :]).reshape(m, 3 * n); e = (T * N).sum(1); k = np.sqrt((outward - 1.0) * w)
        for _ in range(rounds):
            under = ((A @ X - T) * N).sum(1) < 0
            X = np.linalg.lstsq(np.concatenate([base, E[under] * k[under, None]]), np.concatenate([rhs, e[under] * k[under]]), rcond=None)[0].reshape(n, 3)
    rms = lambda Y: float(np.sqrt((w * ((A @ Y - T) ** 2).sum(1)).sum() / w.sum()))
    return X, rms(P0), rms(X), float((w * ((A @ X - T) * N).sum(1)).sum() / w.sum())


def _faces(polys):
    """The triangles of each face of the reduced shell (a polygon seen from both sides is of both)."""
    return [[tuple(int(x) for x in t) for t, side in polys if side == 'both' or (side == 'front') == (f == 0)] for f in (0, 1)]


def uncovered(shell, polys, uv):
    """Per face, the samples of DR's wing no triangle of the reduced face covers on the image: (indices, share of the
    wing's area they stand for)."""
    S = samples(shell); out = []; lost = 0.0; whole = 0.0
    for f, tris in enumerate(_faces(polys)):
        q = S[f]['xy']; done = np.zeros(len(q), bool)
        for t in tris: done |= (barycentric(q, uv[list(t)]) >= -1e-9).all(1)
        out.append(np.nonzero(~done)[0]); lost += float(S[f]['area'][~done].sum()); whole += float(S[f]['area'].sum())
    return out, lost / whole


def cover(shell, polys, uv, size, margin=0.5, most=6.0, rounds=6):
    """The rim of the reduced wing moved outward on the image until the reduced faces cover what DR's wing shows.

    The rim of a wing reduced on DR's own vertices is a polygon inscribed in DR's rim: each of its sides is a chord
    that cuts off what DR's outline holds beyond it, and nothing can be shown where no polygon is. The other way
    round costs nothing: a polygon that passes DR's outline reads there texels DR's wing does not show, which are
    left clear. So each side of the reduced rim is pushed out, on the image, as far as the farthest sample of DR it
    leaves uncovered (plus `margin` texels), and each vertex of the rim goes where its two sides then meet, `most`
    texels away at most, on a whole texel (a corner of a polygon names a texel). The positions that go with the new
    places are fit afterwards (fit): the faces are laid on DR's surface with the places they now have.

    uv (n, 2): the places of the shell's positions, the kept ones already on whole texels ; size: (w, h) of the image.
    Returns the new places and the share of the wing's area left uncovered before and after."""
    uv = np.array(uv, float); S = samples(shell); w, h = size; F = _faces(polys); first = None
    for _ in range(rounds):
        lost, share = uncovered(shell, polys, uv)
        if first is None: first = share
        if not sum(len(x) for x in lost): break
        need = {}; normal = {}
        for f in (0, 1):
            count = {}
            for t in F[f]:
                for a, b, c in ((t[0], t[1], t[2]), (t[1], t[2], t[0]), (t[2], t[0], t[1])): count.setdefault(frozenset((a, b)), []).append(c)
            edges = [(tuple(e), c[0]) for e, c in count.items() if len(c) == 1]
            if not edges or not len(lost[f]): continue
            A = np.array([uv[e[0]] for e, _ in edges]); B = np.array([uv[e[1]] for e, _ in edges]); C = np.array([uv[c] for _, c in edges])
            d = B - A; L = np.maximum(np.linalg.norm(d, axis=1), 1e-9); n = np.stack([d[:, 1], -d[:, 0]], 1) / L[:, None]
            n *= np.where(((C - A) * n).sum(1) > 0, -1.0, 1.0)[:, None]                 # away from the triangle the side belongs to
            q = S[f]['xy'][lost[f]]
            t_ = np.clip(((q[:, None] - A[None]) * d[None]).sum(2) / (L ** 2)[None], 0, 1)
            near = np.linalg.norm(q[:, None] - (A[None] + t_[..., None] * d[None]), axis=2).argmin(1)
            off = ((q - A[near]) * n[near]).sum(1)
            for k, (e, _) in enumerate(edges):
                sel = near == k
                if sel.any() and off[sel].max() > 0:
                    key = frozenset(e); need[key] = max(need.get(key, 0.0), float(off[sel].max()) + margin); normal[key] = n[k]
        if not need: break
        moved = False
        for v in {x for e in need for x in e}:
            mine = [e for e in need if v in e]; N = np.array([normal[e] for e in mine]); D = np.array([need[e] for e in mine])
            if len(mine) >= 2 and abs(np.linalg.det(N[:2])) > 0.2: delta = np.linalg.solve(N[:2], D[:2])
            else: delta = N[int(D.argmax())] * D.max()
            r = np.linalg.norm(delta)
            if r > most: delta *= most / r
            new = np.clip(np.rint(uv[v] + delta), 0, [w - 1, h - 1])
            if (new == uv[v]).all(): continue
            old = uv[v].copy(); uv[v] = new; ok = True
            for f in (0, 1):
                for t in F[f]:
                    if v not in t: continue
                    a = uv[list(t)]; area = ((a[1, 0] - a[0, 0]) * (a[2, 1] - a[0, 1]) - (a[1, 1] - a[0, 1]) * (a[2, 0] - a[0, 0])) / 2
                    if area * (1.0, -1.0)[f] < MIN_AREA: ok = False
            if ok: moved = True
            else: uv[v] = old
        if not moved: break
    return uv, first, uncovered(shell, polys, uv)[1]
