"""The skin tiles brought together along the edges they share, so that a body shows no line where two of them meet.

Each piece of skin is painted on a tile of its own: baked at its own grain, or DR's image as it is, with sixteen colours
of its own. The two texels on either side of an edge are the same point of DR's skin, but not the same colour: another
place of DR's image was read, another mean was taken. On bare skin the edge shows as a straight line. Here each side is
moved half way to the other along the edge, and the change fades over `reach` millimetres into the tile ; the drawing
inside the tile stays.

Paint recipe key `seams` :
    tiles   the tiles brought together, without their side (chest.skin, neck.skin, ...) ;
    reach   millimetres over which the change fades (default 45) ;
    passes  how many times the two sides are read again and moved (default 6).
"""
from __future__ import annotations

import numpy as np

import charts as CH

STEPS = 12                       # points read along an edge


def shared(P, tiles, names):
    """[(tile a, points of a (n, 2), tile b, points of b)] for each edge of the body two faces read apart ; and the
    millimetres of a texel of each tile, across and down."""
    B = P.B; edges = {}; size = {}
    for t in tiles:
        if t['kind'] != 'bake' or not any(P.charts[n].base in names for n in t['charts']): continue
        rows = []
        for n in t['charts']:
            if P.charts[n].base not in names: continue
            for k, uv in CH.corners(P.charts[n], (t['w'], t['h'])).items():
                v = B.F[k]['v']
                for a in range(len(v)):
                    i, j = v[a], v[(a + 1) % len(v)]; p, q = np.array(uv[a], float), np.array(uv[(a + 1) % len(v)], float)
                    rows.append((*(p - q) ** 2, float(((B.V[i]['p'] - B.V[j]['p']) ** 2).sum())))
                    if i > j: i, j, p, q = j, i, q, p
                    edges.setdefault((i, j), []).append((t['name'], p, q))
        A = np.array(rows); size[t['name']] = np.sqrt(np.clip(np.linalg.lstsq(A[:, :2], A[:, 2], rcond=None)[0], 1.0, None))
    out = []; s = np.linspace(0, 1, STEPS)[:, None]
    for key in sorted(edges):
        e = edges[key]
        for x in range(len(e)):
            for y in range(x):
                (a, p, q), (b, r, t) = e[x], e[y]
                if a == b and np.allclose(p, r) and np.allclose(q, t): continue          # one drawing goes on across the edge
                out.append((a, p + (q - p) * s, b, r + (t - r) * s))
    return out, size


def read(rgb, at):
    """Colours at texel places (n, 2), between the texels."""
    h, w = rgb.shape[:2]; x, y = np.clip(at[:, 0], 0, w - 1), np.clip(at[:, 1], 0, h - 1)
    x0, y0 = np.minimum(x.astype(int), max(w - 2, 0)), np.minimum(y.astype(int), max(h - 2, 0)); x1, y1 = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, h - 1)
    u, v = (x - x0)[:, None], (y - y0)[:, None]
    return (rgb[y0, x0] * (1 - u) + rgb[y0, x1] * u) * (1 - v) + (rgb[y1, x0] * (1 - u) + rgb[y1, x1] * u) * v


def gap(pairs, colours):
    """Mean difference of colour (0..255) between the two sides of the edges."""
    return float(np.mean([np.abs(read(colours[a], p) - read(colours[b], q)).mean() for a, p, b, q in pairs])) if pairs else 0.0


def join(P, tiles, spec):
    """Moves the tiles' colours in place. Returns dict(edges, before, after)."""
    pairs, size = shared(P, tiles, set(spec['tiles'])); by = {t['name']: t for t in tiles if t['name'] in size}
    before = gap(pairs, {n: t['rgb'] for n, t in by.items()}); reach = float(spec.get('reach', 45.0))
    for _ in range(int(spec.get('passes', 6))):
        ask = {n: ([], []) for n in by}
        for a, p, b, q in pairs:
            d = (read(by[b]['rgb'], q) - read(by[a]['rgb'], p)) / 2
            ask[a][0].append(p); ask[a][1].append(d); ask[b][0].append(q); ask[b][1].append(-d)
        for n, t in by.items():
            if not ask[n][0]: continue
            at, d = np.concatenate(ask[n][0]), np.concatenate(ask[n][1]); mm = size[n]
            y, x = np.mgrid[0:t['h'], 0:t['w']]; T = np.stack([x.ravel(), y.ravel()], 1).astype(float)
            far = np.sqrt((((T[:, None] - at[None]) * mm) ** 2).sum(-1)); least = far.min(1)
            w = 1 / (far + 0.25 * mm.min()) ** 3; move = w @ d / w.sum(1)[:, None]
            fade = np.clip(1 - least / reach, 0, 1); fade = fade * fade * (3 - 2 * fade)
            t['rgb'] = np.clip(t['rgb'] + (move * fade[:, None]).reshape(t['h'], t['w'], 3), 0, 255)
    return dict(edges=len(pairs), before=round(before, 1), after=round(gap(pairs, {n: t['rgb'] for n, t in by.items()}), 1))
