#!/usr/bin/env python3
"""A hand built to TTT1's rules from a DR fighter's combat hand, read from the ISO.

TTT1's rules for an articulated hand (measured on its 163 hands) : about 62 own vertices and 78 polygons, flat
shaded ; four separate fingers of three phalanges and a thumb of two, each phalange a prism of triangular section
(a flat face on the back of the finger, a ridge on the palm side), so a finger is four rings of three vertices ;
the first ring of each finger is on the knuckle line and shares its two back vertices with its neighbours ; the
palm and the back hold in a handful of vertices ; a ring of six own vertices at the wrist, joined by six quads to
a ring of six borrowed from the forearm. The hand does not bend by bones : the row stores one whole list of
positions per pose.

Here every position is measured on the DR mesh in its rest pose, in the frame of the hand joint (x along the
fingers) :

  finger corridors  DR's fingers are one sheet, and a combat hand with 6 or 9 finger bones has its index against
                    its middle finger, off the skeleton's index joints : the fingers are found on the mesh. Across
                    the hand, between the knuckles and the last joints, the section is thinnest between two
                    fingers : the three thinnest places, at eight stations between the first phalanx and
                    the nearest last joint, give three boundary lines (a hand whose fingers are
                    fused in one block has no such dip : half way between the skeleton's fingers)
  finger frames     each finger follows the finger bones its triangles are weighted on (its own, or its
                    neighbour's) : axis of those bones in the rest pose ; side direction = the hinge of their second
                    joint between the flattest pose of the fighter's table and its most closed one
  finger rings      at the second and third joints of those bones and near the tip : the section of the finger by
                    the plane across the axis, boxed along the back / palm and side directions ; two vertices on
                    the back corners of the box, one in the middle of its palm side
  knuckle line      back of the hand between two neighbouring first joints (ray from the back), the two edges of
                    the hand at the first joints of the index and of the little finger, the palm under each first
                    joint (ray from the palm side)
  thumb             rings on its own axis, boxed the same way ; the first one, across the ball of the thumb,
                    takes three points of the section itself
  palm, wrist       the middle of the palm (ray), its little-finger edge, six points round the section of the
                    wrist (the furthest every 60 degrees)

Each vertex takes the joint weights of the DR surface it sits on, so a pose of the table moves it as DR's own
skin does (`Hand.pose`). Topology : `template()`.

    python tools/psp/dr_hands/build.py "Devil Jin c0"       prints the measures of both hands
"""
from __future__ import annotations

import json, math, os, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parent / 'study')]
import corpus as C

# the setup's work folder (tools/psp/dr_model_install.py Chain), unless DR_MODELS names another
DATA = Path(os.environ.get('DR_MODELS') or Path(__file__).resolve().parents[3] / 'workspace/ttt1-import/dr-models/dr-models')
SIDES = ('right', 'left')
FINGERS = ('thumb', 'index', 'middle', 'ring', 'little')
RECIPES = HERE.parents[2] / 'dr'
CUFF = 0.5                # borrowed ring : this fraction of the wrist - knuckle distance up the forearm
PALM_AT = 0.45            # middle of the palm, as a fraction of the wrist - knuckle distance
EDGE_AT = 0.55            # little-finger edge of the palm, the same
FLAT = 0.94               # two triangles laid over the hand are one quad when their normals stay this close (cosine)
MAX_LIST = 110            # vertices of a row, as in dr_body/write.py
WRIST = 25.0              # mm up the arm a polygon laid over the hand may reach
THUMB_BASE = 0.5          # first thumb ring, as a fraction of its first bone


def like_side(M):
    """The side whose finger corridors both hands take: body recipe, hands.like ("right" or "left"), or None, each hand
    its own. For two hands DR made in mirror: a station lost on one side alone gives that hand a thinner finger."""
    folder = RECIPES / ''.join(ch for ch in M.iso[0].lower() if ch.isalnum()) / 'model'
    for f in (folder / f'body-c{M.costume}.json', folder / 'body.json'):
        if f.exists():
            like = json.loads(f.read_text(encoding='utf-8')).get('hands', {}).get('like')
            return SIDES.index(like) if like else None
    return None


def hands_of(M):
    folder = RECIPES / ''.join(ch for ch in M.iso[0].lower() if ch.isalnum()) / 'model'
    for f in (folder / f'body-c{M.costume}.json', folder / 'body.json'):
        if f.exists(): return json.loads(f.read_text(encoding='utf-8')).get('hands', {})
    return {}


def over_of(M):
    """What DR lays over the hand as polygons of its own (straps, studs) and the built hand carries as such: body recipe,
    hands.over, a list of {name, object: [DR's object on the right hand, on the left], lift: mm over DR's place, bias:
    steps of the drawing order it is brought forward by, a number or [everywhere, on the part of the palm where fingers
    close over it], flat: see FLAT, near: [least, most] mm a corner stands over the built hand,
    pose by pose, share: mm, a corner that near a vertex already there is that vertex: a row of the engine
    holds 110, the hand's own included, sleeve: true: a corner DR shares with the sleeve above it is held by the forearm's last
    ring, leave: [right, left], DR's triangles not taken (tucked between two fingers, where the built ones do not hide them)}. Painted, the straight edge of a strap is a flight of texels."""
    return hands_of(M).get('over', [])


def order_of(M, side):
    """{polygon: steps of the drawing order} of a hand (body recipe, hands.order: [right hand, left hand], each {"of": number of
    polygons, "<bias>": [polygons]}): the engine orders a whole polygon by the depth of two of its corners, and what is laid
    over a hand and the fingers that close on it come out right only one by one (found by trial, against the same model drawn by
    its true depths)."""
    o = hands_of(M).get('order')
    if not o: return {}
    return {k: v for k, v in [('of', o[side]['of'])] + [(int(k), int(b)) for b, ks in o[side].items() if b != 'of' for k in ks]}


def unit(v):
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else v


# ------------------------------------------------------------------------------------------------ topology
def template(thumb_rings=3):
    """Vertex names and polygons of the hand. Vertices : B0..B5 the borrowed ring, W0..W5 the wrist ring (0 the
    thumb edge, 1 and 2 the back, 3 the little-finger edge, 4 and 5 the palm), K0..K4 the knuckle line (0 and 4 the
    edges of the hand), P1..P4 the palm under each finger, F<f><r><c> finger f (1 index .. 4 little), ring r (1..3),
    corner c (a back / thumb side, b back / little side, c palm), T<r><c> the thumb rings (r from 0), M1 the middle
    of the palm, M2 its little-finger edge. Polygons : tuples of 3 names, or of 4 in strip order (the two triangles
    are 0 1 2 and 1 3 2), not oriented : `orient` does that."""
    names = [f'B{i}' for i in range(6)] + [f'W{i}' for i in range(6)] + [f'K{i}' for i in range(5)]
    names += [f'P{f}' for f in range(1, 5)] + [f'F{f}{r}{c}' for f in range(1, 5) for r in range(1, 4) for c in 'abc']
    names += [f'T{r}{c}' for r in range(thumb_rings) for c in 'abc'] + ['M1', 'M2']
    P = []
    quad = lambda a, b, c, d: P.append((a, b, d, c))          # corners in turn -> strip order
    for i in range(6): quad(f'B{i}', f'B{(i + 1) % 6}', f'W{(i + 1) % 6}', f'W{i}')               # cuff
    for f in range(1, 5):
        ring = [(f'K{f - 1}', f'K{f}', f'P{f}')] + [tuple(f'F{f}{r}{c}' for c in 'abc') for r in range(1, 4)]
        for r0, r1 in zip(ring, ring[1:]):
            for i in range(3): quad(r0[i], r0[(i + 1) % 3], r1[(i + 1) % 3], r1[i])
        P.append(ring[-1])                                                                            # tip
    ring = [tuple(f'T{r}{c}' for c in 'abc') for r in range(thumb_rings)]
    for r0, r1 in zip(ring, ring[1:]):
        for i in range(3): quad(r0[i], r0[(i + 1) % 3], r1[(i + 1) % 3], r1[i])
    P.append(ring[-1])
    for f in range(1, 4): P.append((f'K{f}', f'P{f}', f'P{f + 1}'))                                # webs
    # back of the hand
    quad('W1', 'W2', 'K2', 'K1'); P.append(('W2', 'K3', 'K2')); quad('W2', 'W3', 'K4', 'K3')
    P.append(('W1', 'K1', 'K0')); quad('W0', 'W1', 'K0', 'T0a')
    # thumb side
    P.append(('T0a', 'K0', 'P1')); P.append(('W0', 'T0a', 'T0b')); P.append(('W0', 'T0b', 'W5'))
    # palm
    quad('W5', 'T0b', 'T0c', 'M1'); quad('T0a', 'P1', 'P2', 'T0c'); quad('T0c', 'P2', 'P3', 'M1')
    P.append(('W5', 'M1', 'W4')); P.append(('W4', 'M1', 'M2')); P.append(('M1', 'P3', 'M2')); P.append(('M2', 'P3', 'P4'))
    P.append(('W4', 'M2', 'W3')); P.append(('W3', 'M2', 'K4')); P.append(('K4', 'M2', 'P4'))
    return names, P


def triangles(polys):
    """(m, 3) corner indices of the triangles of polygons given as index tuples, and the polygon of each."""
    T, of = [], []
    for k, p in enumerate(polys):
        T.append(p[:3]); of.append(k)
        if len(p) == 4: T.append((p[1], p[3], p[2])); of.append(k)
    return np.array(T, int), np.array(of, int)


def flipped(p):
    return (p[1], p[0], p[2]) if len(p) == 3 else (p[1], p[0], p[3], p[2])


def recut(p):
    """The same polygon wound the same way, a quad cut along its other diagonal (in strip order a quad is cut
    between its corners 1 and 2 ; `flipped` moves that diagonal too, to the same place)."""
    return p if len(p) == 3 else (p[1], p[3], p[0], p[2])


def edges_of(p):
    """Directed boundary of a polygon (strip order for a quad : 0 1 3 2)."""
    c = p if len(p) == 3 else (p[0], p[1], p[3], p[2])
    return [(c[i], c[(i + 1) % len(c)]) for i in range(len(c))]


def orient(polys, X, open_ring):
    """Polygons turned so that the surface is one consistent sheet, normals outwards (positive volume once the
    open end is closed). Raises if an edge has more than two polygons, or one polygon outside `open_ring`."""
    use = {}
    for k, p in enumerate(polys):
        for a, b in edges_of(p): use.setdefault(frozenset((a, b)), []).append(k)
    for e, ks in use.items():
        if len(ks) > 2 or (len(ks) == 1 and not e <= set(open_ring)):
            raise ValueError(f'hand template is not a closed sheet at edge {sorted(e)} : polygons {ks}')
    out = list(polys); seen = {0}; todo = [0]
    while todo:
        k = todo.pop()
        for a, b in edges_of(out[k]):
            for j in use[frozenset((a, b))]:
                if j in seen: continue
                if (a, b) in edges_of(out[j]): out[j] = flipped(out[j])
                seen.add(j); todo.append(j)
    if len(seen) != len(polys): raise ValueError('hand template is in several pieces')
    T, _ = triangles(out)
    cap = [(open_ring[0], open_ring[i + 1], open_ring[i]) for i in range(1, len(open_ring) - 1)]
    vol = lambda t: sum(np.dot(X[a], np.cross(X[b], X[c])) for a, b, c in t)
    v = vol(T); c = vol(cap)
    # the cap closes the sheet either way round : take the turn that leaves the larger volume
    if abs(v + c) < abs(v - c): c = -c
    # One hand of a fighter is turned over here and its mirror is not, and turning a quad over moves its diagonal :
    # the two hands were cut along opposite diagonals (the right hand was not the mirror of the left), and the quad
    # from the back of the hand to the root of the thumb was folded 80 to 140 degrees on one where it is 25 to 45 on
    # the other. The engine culls a quad on three of its corners : folded, it goes whole while half of it faces the
    # eye. Both hands take the diagonals of the one that is turned over.
    return [flipped(p) for p in out] if v + c < 0 else [recut(p) for p in out]


# ------------------------------------------------------------------------------------------------ geometry
def cut(P, c, n):
    """Points where the edges of triangles P (m, 3, 3) cross the plane through c of normal n."""
    d = (P - c) @ n; out = []
    for i, j in ((0, 1), (1, 2), (2, 0)):
        m = d[:, i] * d[:, j] < 0
        t = d[m, i] / (d[m, i] - d[m, j])
        out.append(P[m, i] + t[:, None] * (P[m, j] - P[m, i]))
    return np.concatenate(out) if out else np.zeros((0, 3))


def cut_segments(P, c, n):
    """Segments (k, 2, 3) where triangles P cross the plane through c of normal n."""
    d = (P - c) @ n; out = []
    for t in np.nonzero((d.min(1) < 0) & (d.max(1) > 0))[0]:
        pts = []
        for i, j in ((0, 1), (1, 2), (2, 0)):
            if d[t, i] * d[t, j] < 0: pts.append(P[t, i] + d[t, i] / (d[t, i] - d[t, j]) * (P[t, j] - P[t, i]))
            elif d[t, i] == 0: pts.append(P[t, i])
        if len(pts) >= 2: out.append(pts[:2])
    return np.array(out).reshape(-1, 2, 3)


def thickness(seg, c, l, d, step=1.0):
    """Thickness along d of a section (segments) at each abscissa along l : (abscissas, thickness)."""
    u = (seg - c) @ l; v = (seg - c) @ d
    g = np.arange(np.floor(u.min()), np.ceil(u.max()) + step, step)
    top = np.full(len(g), -np.inf); bot = np.full(len(g), np.inf)
    for (u0, u1), (v0, v1) in zip(u, v):
        if u1 < u0: u0, u1, v0, v1 = u1, u0, v1, v0
        k = (g >= u0) & (g <= u1)
        if not k.any(): continue
        vv = v0 + (v1 - v0) * ((g[k] - u0) / (u1 - u0) if u1 > u0 else 0.5)
        top[k] = np.maximum(top[k], vv); bot[k] = np.minimum(bot[k], vv)
    return g, np.where(np.isfinite(top), top - bot, 0.0)


def three_cuts(g, t, width):
    """The three abscissas, at least `width` apart and from the two ends, where the summed thickness is least
    (thickness smoothed over 5 steps, so the middle of a gap wins)."""
    ts = np.convolve(np.pad(t, 2, mode='edge'), np.ones(5) / 5, mode='valid')
    n = len(g); w = max(1, int(round(width / (g[1] - g[0]))))
    if n < 4 * w + 1: return None
    big = 1e18
    best = np.full((4, n), big); arg = np.zeros((4, n), int)
    best[1, w:n - w] = ts[w:n - w]
    for c in (2, 3):
        run, ra = big, 0
        for i in range(w, n - w):
            j = i - w
            if best[c - 1, j] < run: run, ra = best[c - 1, j], j
            if run < big: best[c, i] = run + ts[i]; arg[c, i] = ra
    i3 = int(best[3].argmin())
    if best[3, i3] >= big: return None
    i2 = arg[3, i3]; i1 = arg[2, i2]
    return [float(g[i1]), float(g[i2]), float(g[i3])]


def valleys(g, t, cuts, depth=0.75):
    """True when each of the three cuts is a real dip : thinner than `depth` times the thickest place of the
    finger on each of its sides."""
    i = [int(np.searchsorted(g, c)) for c in cuts]; e = [0, *i, len(g)]
    peak = [t[e[k]:e[k + 1] + 1].max() for k in range(4)]
    return all(t[i[k]] <= depth * min(peak[k], peak[k + 1]) for k in range(3))


def ray(P, o, d):
    """First hit of the ray o + t d (t > 0) on triangles P : (t, triangle, barycentric weights) or None."""
    e1 = P[:, 1] - P[:, 0]; e2 = P[:, 2] - P[:, 0]
    h = np.cross(d, e2); a = (e1 * h).sum(1)
    ok = np.abs(a) > 1e-9; f = np.where(ok, 1.0 / np.where(ok, a, 1), 0)
    s = o - P[:, 0]; u = f * (s * h).sum(1)
    q = np.cross(s, e1); v = f * (q @ d); t = f * (e2 * q).sum(1)
    hit = ok & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9) & (t > 1e-6)
    if not hit.any(): return None
    i = int(np.where(hit, t, np.inf).argmin())
    return float(t[i]), i, np.array([1 - u[i] - v[i], u[i], v[i]])


def closest(P, x):
    """Closest point of triangles P (m, 3, 3) to x : (distance, triangle, barycentric weights)."""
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
    d = np.linalg.norm(Q - x, axis=1); i = int(d.argmin())
    return float(d[i]), i, W[i]


# ------------------------------------------------------------------------------------------------ the DR hand
class Source:
    """DR's combat hand of one side in its rest pose, in the frame of the hand joint (millimetres)."""

    def __init__(s, M, side):
        s.M = M; s.side = side; sk = s.sk = M.skel; m = s.mesh = M.mesh(2)
        s.hj = (10, 14)[side]; s.f0 = (55, 70)[side]
        s.H = sk.IB[s.hj]; s.Hi = sk.B[s.hj]
        fingers = list(range(s.f0, s.f0 + 15))
        own = [j for j in range(111, sk.n) if C.anchor(j, sk.par) in (s.hj, *fingers)]
        s.hand_joints = [s.hj, *fingers, *own]
        letter = 'DG'[side]
        s.arm_joints = s.hand_joints + [j for j in range(min(sk.n, 111))
                                        if C.PART_OF.get(j) == 'forearm' and C.side_of(j, sk.par) == letter]
        s.V = (np.c_[m.V, np.ones(len(m.V))] @ s.H.T)[:, :3]
        hand_v = np.isin(m.dom, s.hand_joints); arm_v = np.isin(m.dom, s.arm_joints)
        s.t_hand = np.nonzero(m.live & hand_v[m.T].all(1))[0]
        s.t_arm = np.nonzero(m.live & arm_v[m.T].all(1))[0]
        # dense weights over the joints of the skeleton
        s.Wd = np.zeros((len(m.V), sk.n))
        for k in range(8):
            ok = (m.J[:, k] >= 0) & (m.W[:, k] > 0)
            np.add.at(s.Wd, (np.nonzero(ok)[0], m.J[ok, k]), m.W[ok, k])
        s.finger_bones = [j for j in fingers if s.Wd[:, j].max() > 0]
        s.J = np.array([[(s.H @ sk.B[s.f0 + 3 * f + k])[:3, 3] for k in range(3)] for f in range(5)])
        s.table = M.hand_table
        s.bend = [sum(2 * math.acos(min(1.0, abs(q[3]))) for q in pose) for pose in s.table]

    @property
    def articulated(s): return bool(s.finger_bones) and len(s.table) > 0

    def skin(s, pose):
        """Skin matrices (joints, 4, 4) of a pose of the table (15 quaternions), in the frame of the hand joint."""
        L = s.M.hand_locals(right=pose) if s.side == 0 else s.M.hand_locals(left=pose)
        S = s.sk.skin(L)
        return np.einsum('ij,njk,kl->nil', s.H, S, s.Hi)

    def tris(s, idx): return s.V[s.mesh.T[idx]]

    def weights(s, tri, bary):
        return bary @ s.Wd[s.mesh.T[tri]]


class Hand:
    """The TTT1-style hand of one side : names, polys (index tuples, oriented), X (rest positions in the frame of
    DR's hand joint), W (joint weights), and the measures it was built from."""

    def __init__(s, M, side, thumb_rings=3, weights='combat'):
        s.src = src = Source(M, side); s.side = side; s.thumb_rings = thumb_rings
        if not src.articulated: raise ValueError(f'{M.c["key"]} {SIDES[side]} hand : no finger bone in the combat mesh (fixed hand)')
        s.names, polys = template(thumb_rings)
        s.idx = {n: i for i, n in enumerate(s.names)}
        s.measures = {}
        pos, wts = s._fit()
        s.X = np.array([pos[n] for n in s.names]); s.W = np.array([wts[n] for n in s.names])
        P = [tuple(s.idx[n] for n in p) for p in polys]
        s.polys = orient(P, s.X, [s.idx[f'B{i}'] for i in range(6)])
        s.own = [i for i, n in enumerate(s.names) if n[0] != 'B']
        s.borrowed = [s.idx[f'B{i}'] for i in range(6)]
        s.held = {}; s.outwards = None; s.over = []; s.sheet = len(s.polys)                       # polygons from `sheet` on are laid over the hand
        for spec in over_of(M): s._lay(spec)
        s.order = order_of(M, side)
        if s.order.pop('of', len(s.polys)) != len(s.polys): raise ValueError(f'{SIDES[side]} hand: hands.order was searched on another number of polygons than {len(s.polys)}: search it again')
        if len(s.names) > MAX_LIST: raise ValueError(f'{SIDES[side]} hand: {len(s.names)} vertices with what is laid over it, more than {MAX_LIST} (hands.over)')

    def _lay(s, spec):
        """DR's polygons of one object, those of the hand and those that end on the wrist, over the built hand: same corners,
        `lift` mm out, two triangles of DR one quad where they stay nearly flat in every pose of the table and read the image
        in one piece. One that goes further up the arm is left out: held by the hand, it would stand off a bent wrist."""
        src = s.src; m = src.mesh; o = spec['object'][s.side]; mine = np.isin(m.dom, src.hand_joints)
        T = [int(t) for t in src.t_arm if m.tobj[t] == o and mine[m.T[t]].any() and (mine[m.T[t]].all() or src.V[m.T[t]][:, 0].min() > -WRIST)]
        gone = spec.get('leave', [[], []])[s.side]                 # DR's polygons tucked in between two fingers: the built ones do not hide them
        if set(gone) - set(T): raise ValueError(f'{SIDES[s.side]} hand: hands.over, leave: {sorted(set(gone) - set(T))} not laid over it')
        T = [t for t in T if t not in gone]
        if not T: raise ValueError(f'{SIDES[s.side]} hand: object {o} of DR is not on it')
        at = {}; first = []
        for v in np.unique(m.T[T]):                                # DR cuts its vertices where the image starts again
            k = next((i for i, w in enumerate(first) if np.linalg.norm(src.V[w] - src.V[v]) < 0.05), None)
            if k is None: k = len(first); first.append(int(v))
            at[int(v)] = k
        tri = [tuple(at[int(v)] for v in m.T[t]) for t in T]; uv = [dict(zip(c, m.UV[m.T[t]].tolist())) for c, t in zip(tri, T)]
        P = src.V[first]; keep = [i for i, c in enumerate(tri) if len(set(c)) == 3]; tri = [tri[i] for i in keep]; uv = [uv[i] for i in keep]
        N = np.array([np.cross(P[b] - P[a], P[c] - P[a]) for a, b, c in tri])
        # outwards: as the polygon of the built hand under it
        H, of = triangles(s.polys[:s.sheet]); hn = np.cross(s.X[H[:, 1]] - s.X[H[:, 0]], s.X[H[:, 2]] - s.X[H[:, 0]]); mid = s.X[H].mean(1)
        vote = sum(np.sign(float(n @ hn[np.linalg.norm(mid - P[list(c)].mean(0), axis=1).argmin()])) * np.linalg.norm(n) for n, c in zip(N, tri))
        if vote < 0: tri = [(b, a, c) for a, b, c in tri]; N = -N
        vn = np.zeros_like(P)
        for n, c in zip(N, tri):
            for v in c: vn[v] += n
        out = np.sign(sum(float(hn[k] @ (mid[k] - mid.mean(0))) for k in range(len(mid)))) or 1.0
        X = P + out * float(spec.get('lift', 2.0)) * vn / np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-9)
        # a corner that stays within `share` mm of a vertex already there in every pose is that vertex: the bias, not a gap, brings
        # the polygon over what is under it, and a row of the engine holds MAX_LIST vertices
        n0 = len(s.X); base = {}; Wn = src.Wd[first]; X0 = s.X; W0 = s.W
        if spec.get('share'):
            s.X, s.W = np.vstack([X0, X]), np.vstack([W0, Wn]); Q = [s.pose(q) for q in (None, *src.table)]; s.X, s.W = X0, W0
            for i in range(len(X)):
                d = np.max([np.linalg.norm(q[:n0] - q[n0 + i], axis=1) for q in Q], axis=0); k = int(d.argmin())
                if d[k] < spec['share']: base[i] = k
        # a corner that is also one of the sleeve's (DR's polygons of the same object further up the arm) is the vertex of the borrowed
        # ring in that direction: the band stays tied to the sleeve however the wrist bends
        if spec.get('sleeve'):
            B = s.X[s.borrowed]; mid = B.mean(0); way = lambda p: unit(np.array([0.0, *(p - mid)[1:]]))
            edge = src.V[np.unique([m.T[t] for t in np.nonzero(m.tobj == o)[0] if t not in T and t not in gone])]
            for i, v in enumerate(first):
                if np.linalg.norm(edge - src.V[v], axis=1).min() < 0.05: base[i] = s.borrowed[int(np.argmax([way(P[i]) @ way(x) for x in B]))]
        new = [i for i in range(len(X)) if i not in base]; base.update({i: n0 + k for k, i in enumerate(new)})
        s.names += [f"O{len(s.over)}.{i}" for i in range(len(new))]; s.idx.update({n: n0 + i for i, n in enumerate(s.names[n0:])})
        s.X = np.vstack([s.X, X[new]]); s.W = np.vstack([s.W, Wn[new]]); s.own += list(range(n0, n0 + len(new)))
        if spec.get('near'): s.X = s._held(s.X, {n0 + i: spec['near'] for i in range(len(new))}); s.held.update({n0 + i: (spec['near'][0], None) for i in range(len(new))})
        # the normals of the triangles in each pose: a pair that a fist folds is no quad, the engine culls it as a whole
        bent = []; Xh = np.c_[P, np.ones(len(P))]; f0 = src.f0; fw = src.Wd[first][:, f0:f0 + 15]
        for q in src.table:
            S = src.skin(q)[f0:f0 + 15]; Y = np.einsum('vj,jkl,vl->vk', fw, S[:, :3], Xh) + (1 - fw.sum(1))[:, None] * P
            n = np.array([np.cross(Y[b] - Y[a], Y[c] - Y[a]) for a, b, c in tri]); bent.append(n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9))
        pairs = []
        for i in range(len(tri)):
            for j in range(i + 1, len(tri)):
                e = set(tri[i]) & set(tri[j])
                if len(e) != 2: continue
                far = np.array([np.array(uv[i][v]) - uv[j][v] for v in e])      # whole images apart: the same place of an image that repeats
                if np.abs(far - np.round(far[0])).max() > 0.02: continue
                c = min(float(n[i] @ n[j]) for n in bent)
                if c > float(spec.get('flat', FLAT)): pairs.append((-c, i, j))
        used = set(); polys = []; read = []
        for _, i, j in sorted(pairs):
            if i in used or j in used: continue
            c = next(v for v in tri[i] if v not in tri[j]); d = next(v for v in tri[j] if v not in tri[i]); k = tri[i].index(c); a, b = tri[i][(k + 1) % 3], tri[i][(k + 2) % 3]
            ring = [P[v] for v in (c, a, d, b)]; n = N[i] + N[j]      # convex, or the engine drops it on three of its corners
            if any(np.cross(ring[(q + 1) % 4] - ring[q], ring[(q + 2) % 4] - ring[(q + 1) % 4]) @ n <= 0 for q in range(4)): continue
            used |= {i, j}; polys.append((c, a, b, d)); read.append({**uv[i], d: (np.array(uv[j][d]) + np.round(np.array(uv[i][a]) - uv[j][a])).tolist()})
        for i in range(len(tri)):
            if i not in used: polys.append(tri[i]); read.append(uv[i])
        bias = spec.get('bias', 1); back, palm = bias if isinstance(bias, list) else (bias, bias); dh = s.frames['back_hand']
        def closed(p):                                             # the fore half of the palm, and the inside of the first phalanges
            d = float(unit(np.cross(P[p[1]] - P[p[0]], P[p[2]] - P[p[0]])) @ dh) * out; held = float(fw[list(p)].sum(1).mean())
            return P[list(p)][:, 0].mean() > 0.5 * src.J[2][0][0] and (d < -0.45 or (d < 0 and held > 0.75))
        turn = [palm if closed(p) else back for p in polys]
        whole = [i for i, p in enumerate(polys) if len({base[v] for v in p}) == len(p)]; polys, read, turn = ([q[i] for i in whole] for q in (polys, read, turn))
        ks = list(range(len(s.polys), len(s.polys) + len(polys))); s.polys += [tuple(base[v] for v in p) for p in polys]
        s.over.append(dict(name=spec['name'], object=o, tris=T, sleeve=[int(t) for t in np.nonzero(m.tobj == o)[0]] if spec.get('sleeve') else [], bias={k: int(b) for k, b in zip(ks, turn)}, polys=ks, uv={k: {base[v]: tuple(x) for v, x in r.items()} for k, r in zip(ks, read)}))

    # ---- measuring
    def _fit(s):
        src = s.src; J = src.J; me = s.measures
        flat = src.table[int(np.argmin(src.bend))]; fist = src.table[int(np.argmax(src.bend))]
        Sf, S0 = src.skin(fist), src.skin(flat)
        ex = np.array([1.0, 0, 0])
        lat = unit(J[1][0] - J[4][0])                              # little finger -> index
        sp = float(np.mean([np.linalg.norm(J[f][0] - J[f + 1][0]) for f in (1, 2, 3)]))
        me['knuckle_spacing'] = sp
        # frames of the five digits of the skeleton : axis of each bone ; side direction = the hinge of the second
        # joint (axis of its rotation against the first bone, from the flattest pose to the most closed one) ;
        # back direction = across both, away from where that rotation takes the bone
        A, D, Lt = {}, {}, {}
        for f in range(5):
            a = [unit(J[f][1] - J[f][0]), unit(J[f][2] - J[f][1])]; a.append(a[1])
            j0 = src.f0 + 3 * f; j2 = j0 + 2; tip = np.r_[J[f][2] + 30 * a[2], 1.0]
            mv = (Sf[j2] @ tip - S0[j2] @ tip)[:3]
            rel = lambda S: (np.linalg.inv(S[j0]) @ S[j0 + 1])[:3, :3]
            Q = rel(Sf) @ rel(S0).T
            h = np.array([Q[2, 1] - Q[1, 2], Q[0, 2] - Q[2, 0], Q[1, 0] - Q[0, 1]])
            if np.linalg.norm(h) < 1e-3: h = np.cross(a[1], mv)       # a joint that does not bend between the two poses
            h = unit(h - (h @ a[1]) * a[1])
            d = unit(np.cross(a[1], h))                               # the bone turns about h towards the palm : h x a
            A[f], D[f] = a, d
            Lt[f] = unit(np.cross(d, a[1]))
            if f and Lt[f] @ lat < 0: Lt[f] = -Lt[f]
        # the thumb faces the fingers : its frame (axis, back, side) turns the other way from theirs. Its side
        # direction has no little finger -> index line to be set by, and came from the hinge alone, which does not
        # mirror with the hand : on the right hand the corners a and b of its rings changed places, and the thumb
        # was wound inside out (the engine drew its far faces and left a hole at its root)
        turn = lambda f: float(np.linalg.det(np.stack([A[f][1], D[f], Lt[f]])))
        if turn(0) * sum(np.sign(turn(f)) for f in range(1, 5)) > 0: Lt[0] = -Lt[0]
        dh = unit(sum(D[f] for f in range(1, 5))); dh = unit(dh - (dh @ ex) * ex)
        lh = unit(lat - (lat @ ex) * ex - (lat @ dh) * dh)
        s.frames = dict(axis=A, back=D, side=Lt, back_hand=dh, side_hand=lh)
        # triangles of the DR hand : the thumb by its weights
        Th = src.t_hand
        tw = src.Wd[src.mesh.T[Th]][:, :, src.f0:src.f0 + 3].sum(2).mean(1)
        # (and within 1.6 knuckle spacings of its bones : a stray triangle weighted on them elsewhere is not the thumb)
        cen = src.tris(Th).mean(1); chain = [J[0][0], J[0][1], J[0][2], J[0][2] + 1.5 * sp * A[0][2]]
        def to_chain(q):
            out = np.full(len(q), np.inf)
            for p0, p1 in zip(chain, chain[1:]):
                e = p1 - p0; t = np.clip(((q - p0) @ e) / (e @ e), 0, 1)
                out = np.minimum(out, np.linalg.norm(q - p0 - t[:, None] * e, axis=1))
            return out
        near = to_chain(cen) < 1.6 * sp
        not_thumb = Th[~((tw >= 0.5) & near)]; thumb = Th[(tw >= 0.5) & near]; thumbish = Th[(tw >= 0.2) & near]
        # finger corridors : three boundary lines u = b0 + b1 x across the hand (u along lh, x along the hand)
        xk = float(np.mean([J[f][0][0] for f in range(1, 5)])); me['wrist_to_knuckles'] = xk
        L1 = float(np.mean([np.linalg.norm(J[f][1] - J[f][0]) for f in range(1, 5)]))
        L2 = float(np.mean([np.linalg.norm(J[f][2] - J[f][1]) for f in range(1, 5)]))
        Pn = src.tris(not_thumb); found = []
        for x in np.linspace(xk + 0.6 * L1, min(J[f][2][0] for f in range(1, 5)), 8):
            seg = cut_segments(Pn, np.array([x, 0, 0]), ex)
            if len(seg) < 8: continue
            g, t = thickness(seg, np.zeros(3), lh, dh)
            c = three_cuts(g, t, 0.5 * sp)
            if c and valleys(g, t, c): found.append((x, *c))
        found = np.array(found).reshape(-1, 4)

        def line(x, u):
            """Line through the stations by medians (slope of every pair, then the offset) : a station spoilt by a
            glove plate or a ring does not move it."""
            sl = [(u[j] - u[i]) / (x[j] - x[i]) for i in range(len(x)) for j in range(i + 1, len(x))]
            b1 = float(np.median(sl)); return np.array([float(np.median(u - b1 * x)), b1])
        if len(found) >= 4:
            bounds = [line(found[:, 0], found[:, 1 + b]) for b in range(3)]                # little | ring | middle | index
            res = [float(np.median(np.abs(found[:, 1 + b] - (bounds[b][0] + bounds[b][1] * found[:, 0])))) for b in range(3)]
            me['corridors'] = dict(source='mesh', stations=len(found), lines=[[float(v) for v in b] for b in bounds], residual=res)
        else:
            # fingers fused into one block (hands of 6 finger bones) : half way between the skeleton's fingers
            bounds = []
            for f in (4, 3, 2):
                m0, m1 = (J[f][0] + J[f - 1][0]) / 2, (J[f][2] + J[f - 1][2]) / 2
                b1 = float(((m1 - m0) @ lh) / (m1[0] - m0[0])); bounds.append(np.array([float(m0 @ lh - b1 * m0[0]), b1]))
            me['corridors'] = dict(source='skeleton', stations=len(found), lines=[[float(v) for v in b] for b in bounds])
        like = like_side(src.M)
        if like is not None and like != s.side:                    # the lines are written from the little finger to the index: they mirror as they are
            bounds = [np.array(b) for b in Hand(src.M, like, s.thumb_rings).bounds]
            me['corridors'] = dict(source=SIDES[like], stations=len(found), lines=[[float(v) for v in b] for b in bounds])
        s.bounds = bounds

        def finger_of(q):
            """Finger (1 index .. 4 little) of points q by the corridors."""
            u = q @ lh
            return 4 - sum((u > b[0] + b[1] * q[:, 0]).astype(int) for b in bounds)
        cn = src.tris(not_thumb).mean(1); fo = finger_of(cn)
        beyond = cn[:, 0] > xk + 0.3 * L1
        tri_of = {f: not_thumb[(fo == f) & beyond] for f in range(1, 5)}; tri_of[0] = thumb
        s.tri_of = tri_of
        # the bones each finger of the mesh follows
        drive = {}
        for f in range(1, 5):
            w = src.Wd[np.unique(src.mesh.T[tri_of[f]])][:, src.f0:src.f0 + 15].sum(0).reshape(5, 3).sum(1)
            drive[f] = int(w.argmax()) if w.max() > 0 else f
        me['follows'] = {FINGERS[f]: FINGERS[g] for f, g in drive.items()}
        pos, wts = {}, {}

        def on(name, x, idx):
            """Vertex at x with the weights of the nearest point of triangles idx."""
            d, i, b = closest(src.tris(idx), x)
            pos[name] = np.asarray(x, float); wts[name] = src.weights(idx[i], b)

        def hit(name, o, d, idx, fallback):
            h = ray(src.tris(idx), o, d)
            if h is None: on(name, fallback, idx); me.setdefault('missed_rays', []).append(name); return
            t, i, b = h
            pos[name] = o + t * d; wts[name] = src.weights(idx[i], b)

        def box(idx, c, a, l, d, radius, finger=0):
            """Box of the section of triangles idx by the plane across a at c : (u0, u1, v0, v1) along l and d
            from c. finger : only the part of the section inside that finger's corridor."""
            q = cut(src.tris(idx), c, a)
            if finger and len(q): q = q[finger_of(q) == finger]
            q = q - c
            if not finger and len(q): q = q[np.linalg.norm(q, axis=1) < radius]
            if len(q) < 3: return None
            u, v = q @ l, q @ d
            return float(u.min()), float(u.max()), float(v.min()), float(v.max())

        def ring(prefix, idx, c, a, l, d, radius, where=None, finger=0, on_surface=False):
            src_idx = not_thumb if finger else idx; at = c if where is None else where
            b = box(src_idx, at, a, l, d, radius, finger)
            for back in (4, 8, 12, 16, 24, 32):                    # a pointed or slanted tip : the section a little before
                if b is not None: break
                b = box(src_idx, at - back * a, a, l, d, radius, finger)
            if b is None: raise ValueError(f'{prefix} : empty section')
            u0, u1, v0, v1 = b
            if on_surface:
                # a wide, uneven section (the ball of the thumb) : the corners of its box are in the air. The three
                # vertices are the points of the section furthest towards each back corner and towards the palm
                q = cut(src.tris(idx), c, a)
                q = q[np.linalg.norm(q - c, axis=1) < radius]
                pa, pb = q[((q - c) @ (l + d)).argmax()], q[((q - c) @ (d - l)).argmax()]
                pc = q[((q - c) @ -d).argmax()]; near = 0.25 * max(u1 - u0, v1 - v0)
                if min(np.linalg.norm(pa - pb), np.linalg.norm(pa - pc), np.linalg.norm(pb - pc)) >= near:
                    on(prefix + 'a', pa, idx); on(prefix + 'b', pb, idx); on(prefix + 'c', pc, idx)
                    return u1 - u0, v1 - v0, (u0 + u1) / 2
                me.setdefault('boxed', []).append(prefix)          # a sliver of a section : the corners of its box
            on(prefix + 'a', c + u1 * l + v1 * d, idx); on(prefix + 'b', c + u0 * l + v1 * d, idx)
            on(prefix + 'c', c + (u0 + u1) / 2 * l + v0 * d, idx)
            return u1 - u0, v1 - v0, (u0 + u1) / 2
        # fingers : stations on the bones they follow. A finger that follows a longer neighbour's bones (the little
        # finger of a hand of 6 finger bones) ends before that neighbour's last joint : its stations then keep the
        # neighbour's proportions on its own length
        reach = {f: float(((src.V[np.unique(src.mesh.T[tri_of[f]])] - J[drive[f]][0]) @ A[drive[f]][0]).max()) for f in range(1, 5)}
        me['fingers'] = {}; mid = {}
        for f in range(1, 5):
            g = drive[f]; a, d, l = A[g], D[g], Lt[g]; idx = tri_of[f]
            if len(idx) < 6: raise ValueError(f'{FINGERS[f]} : {len(idx)} triangles of the DR hand')
            l1, l2 = float(np.linalg.norm(J[g][1] - J[g][0])), float(np.linalg.norm(J[g][2] - J[g][1]))
            k = 1.0 if g == f or l1 + l2 < 0.8 * reach[f] else reach[f] / reach[g]
            c1 = J[g][0] + k * l1 * a[0]; c2 = c1 + k * l2 * a[1]
            ext = float(((src.V[np.unique(src.mesh.T[idx])] - c2) @ a[2]).max())
            w1, h1, m1 = ring(f'F{f}1', idx, c1, a[1], l, d, sp, finger=f)
            w2, h2, _ = ring(f'F{f}2', idx, c2, a[2], l, d, sp, finger=f)
            at = max(0.5 * ext, ext - 0.5 * w2)
            w3, h3, _ = ring(f'F{f}3', idx, c2 + (ext - 0.25 * min(w2, ext)) * a[2], a[2], l, d, sp, where=c2 + at * a[2], finger=f)
            mid[f] = J[g][0] + m1 * l                              # under the finger, at the first joint it follows
            me['fingers'][FINGERS[f]] = dict(lengths=[k * l1, k * l2, ext], width=[w1, w2, w3], height=[h1, h2, h3],
                                             triangles=int(len(idx)), stations_scaled=k)
        # knuckle line : the back of the hand on each boundary, at the first joints of the bones followed
        far = 4 * sp
        for i in (1, 2, 3):
            b = bounds[3 - i]; ga, gb = drive[i], drive[i + 1]
            jm = (J[ga][0] + J[gb][0]) / 2; x = jm[0]; d = unit(D[ga] + D[gb])
            q = np.array([x, 0, 0]) + (b[0] + b[1] * x) * lh + (jm @ dh) * dh
            hit(f'K{i}', q + far * d, -d, not_thumb, q + 0.4 * sp * d)
        for name, f, sign in (('K0', 1, 1.0), ('K4', 4, -1.0)):
            g = drive[f]
            q = cut(src.tris(not_thumb), J[g][0], A[g][0]) - J[g][0]
            q = q[(np.linalg.norm(q, axis=1) < 2.5 * sp) & (sign * (q @ Lt[g]) > 0)]
            x = J[g][0] + (q[(sign * (q @ Lt[g])).argmax()] if len(q) else sign * 0.5 * sp * Lt[g])
            on(name, x, not_thumb)
        for f in range(1, 5):
            g = drive[f]
            hit(f'P{f}', mid[f] - far * D[g], D[g], not_thumb, mid[f] - 0.4 * sp * D[g])
        # thumb
        a, d, l = A[0], D[0], Lt[0]
        ext = float(((src.V[np.unique(src.mesh.T[tri_of[0]])] - J[0][2]) @ a[2]).max())
        # second ring at the second joint, on the thumb's own triangles (half of their weight or more on its
        # bones) ; first ring across the first bone, on every triangle the thumb moves : the ball of the thumb
        base = J[0][0] + THUMB_BASE * (J[0][1] - J[0][0]); far_ = 1e9
        b0 = box(thumbish, base, a[0], l, d, far_)
        wide = b0 is not None and b0[1] - b0[0] >= 0.8 * sp        # else the thumb's weights stop short of its ball
        st = [(base, a[0], thumbish if wide else Th, far_ if wide else 1.2 * sp)]
        st += [(J[0][1], unit(a[0] + a[1]), tri_of[0], far_)]
        if s.thumb_rings == 4: st += [(J[0][2], a[2], tri_of[0], far_)]
        wt = [ring(f'T{r}', idx, c, n, l, d, rad, on_surface=r == 0) for r, (c, n, idx, rad) in enumerate(st)]
        w2 = wt[-1][0]; at = max(0.5 * ext, ext - 0.5 * w2); r = len(st)
        wt.append(ring(f'T{r}', tri_of[0], J[0][2] + (ext - 0.25 * min(w2, ext)) * a[2], a[2], l, d, far_, where=J[0][2] + at * a[2]))
        me['thumb'] = dict(lengths=[float(np.linalg.norm(J[0][1] - J[0][0])), float(np.linalg.norm(J[0][2] - J[0][1])), ext],
                           width=[w[0] for w in wt], height=[w[1] for w in wt], triangles=int(len(tri_of[0])))
        # palm
        q = PALM_AT * (J[2][0] + J[3][0]) / 2
        hit('M1', q - far * dh, dh, not_thumb, q - 0.3 * sp * dh)
        arm = src.t_arm

        def around(x, angles):
            """Points of the outline of the arm's section at x, one per direction of `angles` (degrees from the
            thumb edge, turning to the back of the hand) : the point of the section furthest that way, which
            keeps the widths of the section ; where two directions end on the same corner (a square cuff), the
            last crossing of the outline in each of them, from the middle of the section."""
            seg = cut_segments(src.tris(arm), np.array([x, 0, 0]), ex)
            if len(seg) < 6: raise ValueError(f'section of the arm at x = {x:.0f} : {len(seg)} segments')
            q = seg.reshape(-1, 3); c = (q.min(0) + q.max(0)) / 2
            dirs = [np.array([math.cos(math.radians(a)), math.sin(math.radians(a))]) for a in angles]
            out = [q[((q - c) @ (r[0] * lh + r[1] * dh)).argmax()] for r in dirs]
            size = float(np.linalg.norm(q.max(0) - q.min(0)))
            p0, p1 = seg[:, 0] - c, seg[:, 1] - c
            a0 = np.stack([p0 @ lh, p0 @ dh], 1); a1 = np.stack([p1 @ lh, p1 @ dh], 1)
            for i, r in enumerate(dirs):
                if all(np.linalg.norm(out[i] - out[j]) > 0.1 * size for j in range(len(out)) if j != i): continue
                n = np.array([-r[1], r[0]]); s0, s1 = a0 @ n, a1 @ n; k = (s0 * s1 <= 0) & (s0 != s1)
                t = s0[k] / (s0[k] - s1[k]); along = (a0[k] + t[:, None] * (a1[k] - a0[k])) @ r
                if len(along) and along.max() > 0: out[i] = c + along.max() * (r[0] * lh + r[1] * dh)
            return out
        x, = around(EDGE_AT * J[4][0][0], [210]); on('M2', x, not_thumb)
        ring6 = (0, 60, 120, 180, 240, 300)
        for i, x in enumerate(around(0.0, ring6)): on(f'W{i}', x, arm)
        for k in (CUFF, 0.35, 0.2, 0.1):                           # a short glove or a bare forearm cut near the wrist
            try: ring_b = around(-k * xk, ring6); break
            except ValueError: ring_b = None
        if ring_b is None: raise ValueError('no section of the forearm above the wrist')
        for i, x in enumerate(ring_b): on(f'B{i}', x, arm)
        me['cuff'] = k * xk
        return pos, wts

    # ---- posing
    def pose(s, quats=None):
        """Positions (n, 3) in the frame of DR's hand joint under a pose of the table (None : rest pose). The weight
        each vertex keeps on joints outside the fingers stays on the hand."""
        if quats is None: return s._held(s.X.copy())
        S = s.src.skin(quats); f0 = s.src.f0
        Xh = np.c_[s.X, np.ones(len(s.X))]
        out = np.zeros((len(s.X), 3)); tot = np.zeros(len(s.X))
        for j in range(f0, f0 + 15):
            w = s.W[:, j]
            if not w.any(): continue
            out += w[:, None] * (Xh @ S[j].T)[:, :3]; tot += w
        return s._held(out + (1 - tot)[:, None] * s.X)

    def _held(s, X, held=None):
        """The corners of what is laid over the hand kept between [least, most] mm over the built hand of this pose (hands.over,
        near): its knuckles and its palm are not DR's, and a corner carried by DR's weights goes in as the fingers close. `most`
        holds at rest alone: over the knuckles of a fist DR's band stands up, and hides the roots of the fingers."""
        held = held or getattr(s, 'held', None)
        if not held: return X
        T = X[triangles(s.polys[:s.sheet])[0]]; N = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
        if s.outwards is None: mid = T.mean(1); s.outwards = float(np.sign((N * (mid - mid.mean(0))).sum()) or 1.0)
        for v, (least, most) in held.items():
            r, t, w = closest(T, X[v]); q = w @ T[t]; n = unit(N[t]) * s.outwards; h = float((X[v] - q) @ n)
            if h < least: X[v] = q + n * least
            elif most is not None and r > most: X[v] = q + (X[v] - q) * most / r
        return X

    def flips(s, X):
        """Triangles of a posed hand turned over against the rest pose : their normal goes against the rest normal
        carried by the rotation that best maps the triangle's rest corners to the posed ones."""
        T, of = triangles(s.polys); bad = []
        for k, (a, b, c) in enumerate(T):
            n0 = np.cross(s.X[b] - s.X[a], s.X[c] - s.X[a]); n1 = np.cross(X[b] - X[a], X[c] - X[a])
            if np.linalg.norm(n1) < 1e-6 * max(1.0, np.linalg.norm(n0)): bad.append(k); continue
            e0 = np.stack([s.X[b] - s.X[a], s.X[c] - s.X[a], unit(n0)], 1)
            e1 = np.stack([X[b] - X[a], X[c] - X[a], unit(n1)], 1)
            R = e1 @ np.linalg.inv(e0)
            if np.linalg.det(R) <= 0: bad.append(k)
        return bad

    def inside_out(s, X=None):
        """Digits wound against the others : the signed volume of each tube (its side faces and its tip, measured
        from the middle of its first ring) must be of one sign for the four fingers and the thumb. A digit of the
        other sign is drawn inside out : the engine culls its near faces, shows its far ones and leaves a hole at
        its root. `flips` does not see it (each of its triangles is as it is in the rest pose)."""
        X = s.X if X is None else X; T, _ = triangles(s.polys); vol = {}
        tubes = {FINGERS[f]: [n for n in s.names if n[:2] == f'F{f}'] for f in range(1, 5)}
        tubes['thumb'] = [n for n in s.names if n[0] == 'T']
        for name, members in tubes.items():
            ms = {s.idx[n] for n in members}; o = X[[s.idx[n] for n in members[:3]]].mean(0)
            vol[name] = sum(float(np.dot(X[a] - o, np.cross(X[b] - o, X[c] - o))) for a, b, c in T if {a, b, c} <= ms)
        way = np.sign(sum(np.sign(v) for v in vol.values()))
        return [name for name, v in vol.items() if np.sign(v) != way]

    def counts(s):
        T, _ = triangles(s.polys)
        return dict(vertices=len(s.own), borrowed=len(s.borrowed), polygons=len(s.polys),
                    quads=sum(len(p) == 4 for p in s.polys), triangles=int(len(T)))


def row_frame(M, side):
    """(R0, p0, C, source) : a vertex v of DR's rest pose (world, millimetres) goes into the hand's row by
    R0^T (C v - p0). The frames file of the fighter (bench data) when there is one, else the plain frame of the
    joint in TTT1's world, C = diag(1, -1, -1)."""
    key = ''.join(ch for ch in M.iso[0].lower() if ch.isalnum())
    f = DATA / 'shared' / f'landmarks-{key}.json'
    hj = (10, 14)[side]
    if f.exists():
        d = json.loads(f.read_text(encoding='utf-8'))
        r = next(v for v in d['rows'].values() if v['joint'] == hj)
        return np.array(r['rotation']), np.array(r['position']), np.array(d['C']), f.name
    Cm = np.diag([1.0, -1.0, -1.0]); B = M.skel.B[hj]
    return Cm @ B[:3, :3], Cm @ B[:3, 3], Cm, 'plain joint frame'


def to_row(M, side, Xh):
    """Positions in the frame of DR's hand joint -> the hand's row (TTT1 units)."""
    R0, p0, Cm, _ = row_frame(M, side)
    B = M.skel.B[(10, 14)[side]]
    Xw = Xh @ B[:3, :3].T + B[:3, 3]
    return (Xw @ Cm.T - p0) @ R0


def main():
    np.set_printoptions(precision=1, suppress=True)
    for key in sys.argv[1:]:
        M = C.Model(key)
        for side in (0, 1):
            h = Hand(M, side)
            print(f'== {key} {SIDES[side]} hand : {h.counts()} ; DR hand {len(h.src.t_hand)} triangles, '
                  f'{len(h.src.finger_bones)} finger bones, table of {len(h.src.table)} poses')
            print(json.dumps(h.measures, indent=1, default=lambda v: round(float(v), 1)))


if __name__ == '__main__':
    main()
