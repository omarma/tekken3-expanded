"""Builds the body of a DR fighter by TTT1's rules, from DR's combat mesh in its rest pose.

The result is a neutral description (vertices with the one or two pieces they belong to, polygons), which write.py
turns into a model file. Nothing is modelled by hand: the common rules (rules.py) say what a body is made of, the
fighter's recipe gives what is its own (how many rings, where a garment ends), DR's mesh gives the shape, the
skeleton sheet gives the frames and the girths to reach.
"""
from __future__ import annotations

import math, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
if str(HERE.parent) not in sys.path: sys.path.append(str(HERE.parent))     # tools/psp/numeric.py
import rules as RU
import shape as SP
from shape import unit


# Steps of the drawing order the parts of a cuff are brought forward by. Measured on Devil Jin (six frames of the
# moveset, eight views): 1 and 2 leave 0.44 % of the forearm's pixels drawn in the wrong order, none 0.51 %, 4 and 8
# 0.60 % with views at 20 % (a horn brought too far forward shows through the arm it lies behind).
TONGUE_BIAS, HORN_BIAS = 1, 2
LOOP_BIAS = 1
FLAP_BIAS, OVER_BIAS = 1, 2          # the loose end of a belt, a buckle laid over it


class Body:
    def __init__(s, src, recipe=None):
        s.src = src; s.recipe = recipe or {}
        s.V = []                 # dict(p, pieces, ring)
        s.F = []                 # dict(v, flat, two, bias, inside)
        s.rings = {}             # name -> dict(v=[vertex numbers], station, girth, target, ...)
        s.cuffs = {}             # piece -> what its cuff is made of (masks of DR's triangles, faces built)
        s.rim = None             # height of the pelvis garment's edge, when the trunk has its step
        s.rim_edge = None        # that height in the direction of each vertex of the ring, when the rim follows the edge
        s.loops = {}             # piece -> the band built for a layer worn round it (mask of DR's triangles, faces)
        s.worn = {}              # piece -> the bracelets it wears (mask of DR's triangles, the ring they start on)
        s.belt = None            # what the garment of the pelvis carries at its waist (garment_detail, belt_relief)
        tg = (src.sheet.get('build_target') or {}).get('girths') or {}
        s.factor = {g: tg[g]['target'] / tg[g]['dr'] for g in tg}       # girth wanted / DR's girth ; empty: DR's bulk
        s.factor.update(s.recipe.get('girth_factor', {}))
        s.scale = float(src.sk.scale)

    # ---- elements
    def ring(s, name, pts, pieces, **info):
        ids = []
        for p in pts:
            ids.append(len(s.V)); s.V.append(dict(p=np.asarray(p, float), pieces=tuple(pieces), ring=name))
        s.rings[name] = dict(v=ids, pieces=tuple(pieces), **info)
        return ids

    def face(s, v, inside, flat=False, two=False, bias=0):
        """A polygon (3 or 4 vertex numbers around it), turned so that it faces away from the point `inside`."""
        P = np.array([s.V[i]['p'] for i in v]); c = P.mean(0)
        n = np.cross(P[1] - P[0], P[2] - P[0]) if len(v) == 3 else np.cross(P[2] - P[0], P[3] - P[1])
        if n @ (c - inside) < 0: v = list(v)[::-1]
        if len(v) == 4 and s.recipe.get('hollow_quads'):
            # The engine keeps or drops a whole quad on its corners 0, 2, 3, and draws it as the triangles 0 1 3 and 1 2 3.
            # On a quad with a hollow corner one of the three can face the other way than the quad does: it was dropped
            # whole (a hole under a nostril). Such a quad starts at the first corner where the three agree.
            Q = [np.asarray(s.V[i]['p'], float) for i in v]; out = np.cross(Q[2] - Q[0], Q[3] - Q[1])
            tri = lambda r, a, b, c: np.cross(Q[(b + r) % 4] - Q[(a + r) % 4], Q[(c + r) % 4] - Q[(a + r) % 4]) @ out
            good = [r for r in range(4) if min(tri(r, 0, 2, 3), tri(r, 0, 1, 3), tri(r, 1, 2, 3)) > 0]
            if good and good[0]: v = list(v)[good[0]:] + list(v)[:good[0]]
        s.F.append(dict(v=list(v), flat=flat, two=two, bias=bias, free=False))

    def band(s, a, b, inside, flat=False, skip=()):
        """Polygons between two closed loops of vertex numbers, a and b: quads when they have the same count, else
        the strip that advances on the shorter diagonal. Loop b is turned (start, direction) to face loop a with the
        shortest edges, whatever the counts: a strip between two loops taken in opposite senses is twisted, and
        every polygon beyond it then faces inwards (the right leg of the first builds, a left arm behind a socket
        of eight vertices). `inside`: a point between the two loops, the polygons face away from it. skip: quads
        (index k of loop a) left out, which leaves a hole (a socket for a limb)."""
        A = np.array([s.V[i]['p'] for i in a]); na, nb = len(a), len(b)
        b, B, j0 = s.facing(a, b)
        if na == nb:
            b = b[j0:] + b[:j0]
            for k in range(na):
                if k not in skip: s.face([a[k], a[(k + 1) % na], b[(k + 1) % na], b[k]], inside, flat)
            return
        i = j = 0
        for adv_a in s.strip(A, B, j0)[0]:
            ai, bj = a[i % na], b[(j0 + j) % nb]
            if adv_a: s.face([ai, a[(i + 1) % na], bj], inside, flat); i += 1
            else: s.face([ai, b[(j0 + j + 1) % nb], bj], inside, flat); j += 1

    def facing(s, a, b):
        """Loop b turned (direction) to face loop a with the shortest edges: (its vertex numbers, their points, the
        place in it of the vertex that faces a[0])."""
        A = np.array([s.V[i]['p'] for i in a]); B = np.array([s.V[i]['p'] for i in b]); na, nb = len(a), len(b)
        best = None
        for rev in (False, True):
            bb = list(b[::-1]) if rev else list(b); BB = B[::-1] if rev else B
            for j0 in range(nb):
                if na == nb:
                    cost = float(np.linalg.norm(A - np.roll(BB, -j0, 0), axis=1).sum())
                else:
                    cost = s.strip(A, BB, j0)[1]
                if best is None or cost < best[0]: best = (cost, bb, BB, j0)
        return best[1:]

    @staticmethod
    def strip(A, BB, j0):
        """The strip of triangles from the loop of points A to the loop BB started at BB[j0]: (steps: True
        advances on A, False on BB ; total length of the edges drawn across the band). Two loops that turn
        opposite ways give a twisted, long strip."""
        na, nb = len(A), len(BB); i = j = 0; steps = []; cost = 0.0
        while i < na or j < nb:
            adv_a = j >= nb or (i < na and np.linalg.norm(A[(i + 1) % na] - BB[(j0 + j) % nb]) <= np.linalg.norm(A[i % na] - BB[(j0 + j + 1) % nb]))
            if adv_a: i += 1
            else: j += 1
            steps.append(adv_a); cost += float(np.linalg.norm(A[i % na] - BB[(j0 + j) % nb]))
        return steps, cost

    def boxed(s, c, angles, f=1.0):
        """(N, 3) points of the world: the outline of the cut c in the N directions, stretched so that the ring is as
        tall and as wide as the outline (its box laid on the outline's box), then scaled by f about the centre.
        A ring of six points scaled to the outline's girth has no point where the outline is widest when that is
        between two of its directions: an upper arm wider from front to back than it is tall came out 14 to 20 %
        too narrow."""
        R = SP.on_hull(c.H, c.c, angles); lo_h, hi_h = c.H.min(0), c.H.max(0); lo_r, hi_r = R.min(0), R.max(0)
        R = (lo_h + hi_h) / 2 + (R - (lo_r + hi_r) / 2) * ((hi_h - lo_h) / np.maximum(hi_r - lo_r, 1e-9))
        R = c.c + (R - c.c) * f
        return c.o + R[:, :1] * c.u + R[:, 1:] * c.v

    def skin_out(s, mask, o, d):
        """Where the ray that leaves o in the direction d first crosses the triangles `mask`: distance, or None."""
        T = s.src.P[mask]; e1, e2 = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
        h = np.cross(d, e2); det = (e1 * h).sum(1); ok = np.abs(det) > 1e-9; inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
        q0 = o - T[:, 0]; u = (q0 * h).sum(1) * inv; q = np.cross(q0, e1); v = (q @ d) * inv; t = (e2 * q).sum(1) * inv
        hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-6)
        return float(t[hit].min()) if hit.any() else None

    def root_mid(s, limb, side, a, b, inside, piece):
        """The loop in the middle of a root piece (rules.py, root_mid): one vertex halfway between each vertex of
        the trunk's socket `a` and the vertex of the root ring `b` that faces it, moved out from `inside` (a point
        within the piece) to DR's skin. Returns its vertex numbers, in the order of `a`."""
        src = s.src; L = RU.LIMBS[limb]; P = dict(RU.LIMB_DEFAULTS[limb]); P.update(s.recipe.get(limb, {}))
        n = len(a); A = np.array([s.V[i]['p'] for i in a]); hips = src.joint(1)
        # the point of the root ring each socket vertex faces: the ring's outline in the direction of the vertex
        # around the limb's bone (the socket may have more vertices than the ring)
        fr = s.limb_frames(limb, side)[0]; Rg = np.array([s.V[i]['p'] for i in b]); cr = Rg.mean(0)
        H = SP.hull(np.stack([(Rg - cr) @ fr['u'], (Rg - cr) @ fr['v']], 1)); Bp = []
        for q in A - cr:
            r = SP.on_hull(H, np.zeros(2), [math.atan2(float(q @ fr['v']), float(q @ fr['u']))])[0]
            Bp.append(cr + r[0] * fr['u'] + r[1] * fr['v'])
        Bp = np.array(Bp)
        sgn = -1.0 if side == 'D' else 1.0
        mask = src.mask(tuple(L['parts']) + ('torso',)) & (src.tblend == 0) & ((src.P.mean(1)[:, 0] - hips[0]) * sgn > 0)
        cf = s.cuffs.get(L['pieces'][1] + RU.SIDE_SUFFIX[side])
        if cf: mask &= ~cf['garment']
        # a ring of n points is brought out so that its perimeter is its outline's: the same share here
        grow = (math.pi / n) / math.sin(math.pi / n)
        pts = []; moved = []
        for k in range(n):
            m = (A[k] + Bp[k]) / 2; r = float(np.linalg.norm(m - inside)); d = (m - inside) / max(r, 1e-9)
            t = s.skin_out(mask, inside, d)
            if t is None or not 0.6 * r <= t <= P['root_mid_most'] * r: t = r             # nothing there: the straight band
            if np.linalg.norm(A[k] - Bp[k]) < 30.0 * s.scale: t = r                       # the socket meets the ring there (the floor of an armpit): no round to follow
            pts.append(inside + d * t * grow); moved.append(round(t * grow - r, 1))
        # welded half to the trunk's piece and half to the root piece, as TTT1 welds a shoulder piece to the torso:
        # when the root's bone turns, each of the two bands takes half of the turn
        trunk_piece = s.V[a[0]]['pieces'][0]
        ids = s.ring(f"{piece}.mid", pts, (trunk_piece, piece) if P['root_mid'] == 'weld' else (piece,), kind='root_mid', side=side, moved=moved, girth=0.0, dr_girth=0.0,
                     centre=np.asarray(inside, float).tolist())
        return ids

    def cap(s, ring, inside, flat=True):
        """Closes a ring of six (or four) vertices with quads."""
        if len(ring) == 6:
            s.face([ring[0], ring[1], ring[2], ring[3]], inside, flat); s.face([ring[3], ring[4], ring[5], ring[0]], inside, flat)
        elif len(ring) == 4: s.face(list(ring), inside, flat)
        else:
            for k in range(1, len(ring) - 1): s.face([ring[0], ring[k], ring[k + 1]], inside, flat)

    # ---- trunk
    def trunk(s):
        """The trunk: horizontal rings of TRUNK_SIDES vertices from the crotch to the base of the neck, around the
        centre of each cut. Pelvis below the waist, the waist ring half pelvis and half chest (TTT1's great weld),
        chest above ; the bare chest is drawn by the pelvis and the shoulders where they share its vertices, as in
        TTT1. Between the armpit ring and the shoulder-top ring, the quads on each side are left out: the six
        vertices around each hole are the socket the shoulder piece joins. The crotch ring splits into two
        half-loops, one per thigh. Returns dict(sockets={side: loop}, crotch={side: loop}, neck=loop)."""
        P = dict(RU.TRUNK_DEFAULTS); P.update(s.recipe.get('trunk', {}))
        src = s.src; n = int(P['sides']); j = src.joint
        up_ = np.array([0.0, 1.0, 0.0]); fwd_ = np.array([0.0, 0.0, 1.0]); left_ = np.array([1.0, 0.0, 0.0])
        hips = j(1); y_hip = (j(15)[1] + j(18)[1]) / 2; sh = (j(8)[1] + j(12)[1]) / 2 - hips[1]
        drop = hips[1] - y_hip
        arm_d = s.limb_cut('arm', 'D', 0, P['armpit_cut']).girth / math.pi           # diameter of the upper arm
        y_sh = (j(8)[1] + j(12)[1]) / 2; y_neck = j(5)[1]
        legs = s.limb_frames('leg', 'D'), s.limb_frames('leg', 'G')
        # the crotch ring stays where the garment is still one piece in front and behind, whatever the place the legs
        # start at (limb_start: under it, where baggy trousers part)
        y_leg = min(float((f[0]['pa'] + RU.LIMB_DEFAULTS['leg']['start'] * f[0]['length'] * f[0]['a'])[1]) for f in legs)
        y_top = y_sh + P['shoulder_top'] * arm_d
        y_belt, y_waist, y_belly = hips[1], hips[1] + P['waist'] * sh, hips[1] + P['belly'] * sh
        # the waistband: the garment of the pelvis and the height it stops at
        # (the objects that hold the pelvis and are mostly of the lower body: not the skin of a bare chest that
        # comes down under the belt)
        own = src.mask(('pelvis',)); objs, cnt = np.unique(src.tobj[own], return_counts=True)
        low = np.isin(src.tpart, ('pelvis', 'thighs', 'tibias', 'feet'))
        objs = [o for o, c in zip(objs, cnt) if c >= 0.2 * cnt.max() and low[src.tobj == o].mean() >= 0.5 and int(o) not in P['skin']]
        garment = np.isin(src.tobj, objs); s.pelvis_garment = garment
        only = {}
        if P['rim'] and garment.any():
            trunk = src.mask(RU.TRUNK_PARTS['belt'])
            girth = lambda y, m: src.cut(m, np.array([hips[0], y, hips[2]]), up_, fwd_, left_, radius=P['reach'] * s.scale).girth
            g0 = girth(y_hip, garment & trunk); y_rim = None
            for y in np.arange(y_hip, y_belly, 2.0):
                if girth(y, garment & trunk) >= 0.8 * g0: y_rim = float(y)
            if y_rim is not None and y_hip + 30 < y_rim < y_belly - 30:
                y_belt, y_waist = y_rim - P['rim_under'], y_rim + P['rim_over']
                only = {'belt': garment, 'waist': ~garment, 'navel': ~garment}
                s.rim = round(y_rim, 1)
        # what the garment carries at its waist (a belt drawn as a strip of its own, its studs, its loose end)
        det = s.garment_detail(garment, objs, hips, y_leg, P) if s.rim is not None else None
        if det:
            only['belt'] = det['base']
            for k_ in det['loops']: only[k_] = det['plain']
        s.belt = det
        worn = np.isin(src.tobj, P['worn']); only_worn = {k_: ~worn for k_ in ('crotch', 'hips', 'belt')} if len(P['worn']) else {}
        W = s.wrapped(objs) if P['wrap'] else None
        if W:                                     # the garment of the legs alone, under the cloths
            only['crotch'] = ~np.isin(src.tobj, W['objs'])
        levels = [('crotch', y_leg + P['crotch_above'], ('pelvis',)),
                  ('hips', y_hip + P['hips_up'], ('pelvis',))][:2 if P['hips_ring'] else 1]
        if det: levels += [(k_, float(np.mean([y_ for _, y_ in det['loops'][k_]])), ('pelvis',)) for k_ in ('seat', 'beltlow') if k_ in det['loops']]
        levels += [('belt', y_belt, ('pelvis',)),
                  ('waist', y_waist, ('pelvis',) if P['weld'] in ('belly', 'navel') else ('chest', 'pelvis'))]
        if P['weld'] == 'navel':        # a ring of its own for the weld, just over the garment's edge: where DR's skin leaves the pelvis for the chest
            levels.append(('navel', y_waist + P['navel_over'] - P['rim_over'], ('chest', 'pelvis')))
        levels += [('belly', y_belly, ('chest', 'pelvis') if P['weld'] == 'belly' else ('chest',)),
                  *([('under', hips[1] + P['under'] * sh, ('chest',))] if P['under'] else []),
                  ('chest', hips[1] + P['chest'] * sh, ('chest',)),
                  ('armpit', y_sh - P['armpit'] * arm_d, ('chest',))]
        if P['pec']:               # a ring between the armpit and the shoulder top: the chest stands forward up to the collarbone
            y_arm = levels[-1][1]; levels.append(('pec', y_arm + P['pec'] * (y_top - y_arm), ('chest',)))
        levels += [('shoulder', y_top, ('chest',)),
                   ('neck', max(y_neck - P['neck_drop'], y_top + P['neck_rise']), ('chest',))]
        wall = abs(j(12)[0] - hips[0]) - P['shoulder_inset'] * arm_d         # the trunk stops there from the armpit up
        s.wall = float(wall)
        def onto_wall(X):
            X = X.copy(); X[:, 0] = np.clip(X[:, 0], hips[0] - wall, hips[0] + wall); return X
        tg = (src.sheet.get('build_target') or {}).get('girths') or {}
        fy = [hips[1] - 0.5 * drop, hips[1] + 0.10 * sh, hips[1] + 0.60 * sh, hips[1] + sh]
        # girth wanted over DR's girth at the three heights the targets are written for. DR's girth is measured
        # here, on the body the rings are cut from (the sheet measured it with everything DR hangs on the trunk),
        # and a trunk already under its target is left as DR has it: the targets slim, they never fatten.
        ff = []
        for g, y in zip(('hips', 'waist', 'chest'), fy):
            now = src.cut(src.mask(RU.TRUNK_PARTS['belt']), np.array([hips[0], y, hips[2]]), up_, fwd_, left_, radius=P['reach'] * s.scale).girth
            ff.append(min(1.0, tg[g]['target'] / now) if g in tg and now > 0 and g not in s.recipe.get('girth_factor', {}) else s.factor.get(g, 1.0) if g in s.recipe.get('girth_factor', {}) else 1.0)
        ff.append(1.0); s.trunk_factor = dict(zip(('hips', 'waist', 'chest'), (round(x, 4) for x in ff)))
        ang = ang0 = [2 * math.pi * k / n for k in range(n)]              # 0 = front (+z), a quarter = the fighter's left (+x)
        up, fwd, left = up_, fwd_, left_
        # a waistband does not sit level (low under the belly, high on the back): the height of the garment's edge
        # in each direction of the ring
        edge = None
        if s.rim is not None and P['rim_edge']:
            edge = [s.edge_height(garment & src.mask(RU.TRUNK_PARTS['belt']), hips, a, y_hip, y_belly, P['reach'] * s.scale) for a in ang]
            edge = [s.rim if e is None else e for e in edge]
            s.rim_edge = [round(e, 1) for e in edge]
        # the rings of the pelvis alone may turn a vertex onto a seam of the garment's images (so that no face lies
        # across two images), and follow the garment's own vertex loops, direction by direction
        ang_p = list(ang); follow = {}
        if edge is not None:
            follow = {'belt': [e - P['rim_under'] for e in edge], 'waist': [e + P['rim_over'] for e in edge]}
            if P['weld'] == 'navel': follow['navel'] = [e + P['navel_over'] for e in edge]
        if det and edge is not None:
            for sa in det['seams']:
                # a vertex more on the seam, unless a vertex of the ring is already there: turning the nearest vertex
                # onto it cut the corner of the hip by 30 mm (Devil Jin, seam at 73 degrees)
                if min(abs((a_ - sa + math.pi) % (2 * math.pi) - math.pi) for a_ in ang_p) > math.radians(10): ang_p = sorted(ang_p + [sa])
            s.pelvis_angles = [round(math.degrees(a_), 1) for a_ in ang_p]
            ep = [s.edge_height(det['base'] & src.mask(RU.TRUNK_PARTS['belt']), hips, a_, y_hip, y_belly, P['reach'] * s.scale) for a_ in ang_p]
            follow['belt'] = [(s.rim if e is None else e) - (P['belt_under'] if det['loops'] else P['rim_under']) for e in ep]
            for k_, loop in det['loops'].items():
                la = np.array([a_ for a_, _ in loop]); ly = np.array([y_ for _, y_ in loop]); o_ = np.argsort(la); la, ly = la[o_], ly[o_]
                follow[k_] = [float(np.interp(a_, np.r_[la[-1] - 2 * math.pi, la, la[0] + 2 * math.pi], np.r_[ly[-1], ly, ly[0]])) for a_ in ang_p]
        behind = None
        if only_worn and edge is not None:
            # the garment's own edge, without the belt (nor what closes it on top) ; over it the ring keeps the garment's outline at its edge
            bare_ = (det['base'] if det else garment) & ~worn & src.mask(RU.TRUNK_PARTS['belt'])
            top_ = [max(s.edge_height(bare_, hips, a_ + q_, y_hip, y_belly, P['reach'] * s.scale) or y_hip for q_ in (-1e-3, 1e-3)) for a_ in ang_p]      # (to each side: a corner of DR's may stand in that very direction)
            behind = [round(t_ - 2.0, 1) for t_ in top_]
            follow['belt'] = [max(e_ - P['worn_under'], min(t_, w_ - 10.0)) for e_, t_, w_ in zip(edge, behind, follow['waist'])]
        if P['crotch_rise']:
            # the loop the thighs hang from is not level: low between the legs, high on the hips (the line of the groin).
            # Level, the pelvis went on under the hip joint as a stiff skirt all round, and a thigh that turned came out
            # from under it with a step (Devil Jin's guard, seen in game on 2026-11-24)
            y_c = y_leg + P['crotch_above']
            follow['crotch'] = [y_c + P['crotch_rise'] * abs(math.sin(a_)) ** P['crotch_rise_power'] for a_ in ang_p]
        if P['belly_back'] is not None:
            y_b = hips[1] + P['belly_back'] * sh; follow['belly'] = [y_belly + (y_b - y_belly) * max(0.0, -math.cos(a_)) ** P['belly_back_power'] for a_ in ang]
        rings = []
        for name, y, pieces in levels:
            parts = RU.TRUNK_PARTS[name]; mask = src.mask(parts)
            if name in only: mask &= only[name]
            if name in only_worn: mask &= only_worn[name]
            radius = P['neck_reach'] * wall if name == 'neck' else P['reach'] * s.scale
            ang = ang_p if name in ('crotch', 'hips', 'seat', 'beltlow', 'belt') else ang0
            if name in follow:
                # each vertex is cut at its own height: the garment under its edge in that direction (belt), the
                # body over it (waist). The centre, and how far a ring of n points is brought out to keep the girth
                # of its outline, are those of the whole trunk's level cut: under its edge's highest point the
                # garment does not go all the way round.
                hs = follow[name]
                whole = src.cut(mask if name in ('seat', 'beltlow') else src.mask(parts), np.array([hips[0], y, hips[2]]), up, fwd, left, radius=radius)
                if not whole.ok: raise SystemExit(f'{src.key}: no cut of the trunk at {name}')
                grow = whole.girth / max(SP.perimeter(SP.on_hull(whole.H, whole.c, ang) - whole.c), 1e-9)
                pts, theirs, cuts = [], [], {}
                for k_, (a, h) in enumerate(zip(ang, hs)):
                    h = laid = round(h, 1)
                    if name == 'belt' and behind: h = min(h, behind[k_])
                    if h not in cuts: cuts[h] = src.cut(mask, np.array([hips[0], h, hips[2]]), up, fwd, left, radius=radius)
                    c = cuts[h]
                    if not c.ok: raise SystemExit(f'{src.key}: no cut of the trunk at {name}, {h}')
                    r = (SP.on_hull(c.H, whole.c, [a])[0] - whole.c) * grow
                    theirs.append(c.world(whole.c + r)); pts.append(c.world(whole.c + r * float(np.interp(h, fy, ff))) + up * (laid - h))
                if name == 'crotch' and P['cleft']:            # as on a level ring, below
                    kb = min(range(len(ang)), key=lambda i: abs(ang[i] - math.pi)); c0 = np.array([hips[0], hs[kb], whole.world(whole.c)[2]])
                    d = s.skin_out(mask & (src.tblend == 0), c0, -fwd)
                    if d is not None and d < np.linalg.norm(pts[kb] - c0): pts[kb] = c0 - fwd * d
                around = lambda X: float(sum(np.linalg.norm(X[i] - X[(i + 1) % len(X)]) for i in range(len(X))))
                ids = s.ring(f'trunk.{name}', pts, pieces, kind=name, y=round(float(y), 1), ys=[round(h, 1) for h in hs],
                             dr_girth=round(around(theirs), 1), girth=round(around(pts), 1), centre=whole.world(whole.c).tolist())
                rings.append((name, ids, np.array(s.rings[f'trunk.{name}']['centre'])))
                continue
            c = src.cut(mask, np.array([hips[0], y, hips[2]]), up, fwd, left, radius=radius,
                        bring=onto_wall if name in ('armpit', 'pec', 'shoulder') else None)
            if not c.ok: raise SystemExit(f'{src.key}: no cut of the trunk at {name}')
            if name in ('armpit', 'pec', 'shoulder') and P['shoulder_skin']:
                # DR weighs the outer top of the chest (the upper pectoral, the collarbone) on the shoulder's bone:
                # inside the wall it is trunk all the same. Without it the trunk falls back 30 to 60 mm too early.
                c2 = src.cut(src.mask(('shoulders',)), np.array([hips[0], y, hips[2]]), up, fwd, left, radius=radius,
                             keep=lambda X: np.abs(X[:, 0] - hips[0]) <= wall)
                if c2.ok: c = SP.Cut(c.o, c.u, c.v, np.concatenate([c.H, c2.H]))
            f = float(np.interp(y, fy, ff)) if name != 'neck' else 1.0
            if name in P['bust']: ang = s.bust_angles(c, src.mask(parts) & (src.tblend == 0), P['sternum_off'], fwd, left)
            pts = c.ring(ang, c.girth * f)
            if name == 'armpit' and P['armpit_floor']:
                # the floor of the socket: under the arm the trunk goes on out to the arm's underside (the fold of
                # the armpit joins the flank to the arm). Brought onto the wall, the flank vertex left a wedge
                # 37 mm deep between the flank below it and the arm (Devil Jin): seen from the front, a notch
                # where DR's skin runs from the pectoral to the arm in one piece.
                reach = abs(j(12)[0] - hips[0])
                co = src.cut(mask, np.array([hips[0], y, hips[2]]), up, fwd, left, radius=radius,
                             bring=lambda X: np.c_[np.clip(X[:, 0], hips[0] - reach, hips[0] + reach), X[:, 1:]])
                if co.ok:
                    q4 = n // 4
                    for k_ in (q4, 3 * q4):
                        far = co.world(SP.on_hull(co.H, c.c, [ang[k_]])[0])
                        if abs(far[0] - hips[0]) > abs(pts[k_][0] - hips[0]): pts[k_] = far
            if name in P['sternum']:
                # the outline of a chest bridges the hollow between the pectorals: the front vertex goes back onto
                # DR's skin on the middle line
                c0 = c.world(c.c); body = src.mask(parts + ('shoulders',)) & (src.tblend == 0) & ~worn
                ds = [s.skin_out(body, c0 + left * x, fwd) for x in ((-P['sternum_off'], P['sternum_off']) if P['sternum_off'] else (0.0,))]
                d = None if None in ds else float(np.mean(ds))
                if d is not None and d < np.linalg.norm(pts[0] - c0): pts[0] = c0 + fwd * d * f
            if name in P['throat']:
                # the same outline bridges the hollow between the collarbones: the front vertex and the two beside it go back onto DR's skin
                body = src.mask(parts) & (src.tblend == 0) & ~worn; z0 = c.world(c.c)[2]
                for ks in ((0,), (1, n - 1)):
                    ds = [s.skin_out(body, np.array([pts[k_][0], pts[k_][1], z0]), fwd) for k_ in ks]
                    if None in ds or z0 + float(np.mean(ds)) >= np.mean([pts[k_][2] for k_ in ks]): continue
                    for k_ in ks: pts[k_] = np.array([pts[k_][0], pts[k_][1], z0 + float(np.mean(ds))])
            if name == 'crotch' and P['cleft']:
                # an outline bridges the hollow between the buttocks as it does the one between the pectorals: the
                # back vertex goes onto DR's surface on the middle line (25 mm in front of the outline on Devil Jin)
                kb = min(range(len(ang)), key=lambda i: abs(ang[i] - math.pi)); c0 = c.world(c.c)
                d = s.skin_out(mask & (src.tblend == 0), c0, -fwd)
                if d is not None and d < np.linalg.norm(pts[kb] - c0): pts[kb] = c0 - fwd * d * f
            ids = s.ring(f'trunk.{name}', pts, pieces, kind=name, y=round(float(y), 1),
                         dr_girth=round(c.girth, 1), girth=round(c.girth * f, 1), centre=c.world(c.c).tolist())
            rings.append((name, ids, np.array(s.rings[f'trunk.{name}']['centre'])))
        q = n // 4; half = n // 12                                         # sockets: the quads either side of the flank
        sock = {'G': list(range(q - half, q + half)), 'D': list(range(3 * q - half, 3 * q + half))}
        skip = [k for v in sock.values() for k in v]
        studs = {}
        if det and 'beltlow' in det['loops']:                           # a stud of the belt: the quad it stands on becomes a pyramid
            for st in det['studs']:
                a_ = math.atan2(st['p'][0] - hips[0], st['p'][2] - hips[2]) % (2 * math.pi)
                k_ = max(i for i in range(len(ang_p)) if ang_p[i] <= a_)
                studs.setdefault(k_, st)
        for (na, a, ca), (nb, b, cb) in zip(rings, rings[1:]):
            n0 = len(s.F)
            if W and nb == 'belt': s.wrap(W, a, b, hips, P); continue
            s.band(a, b, (ca + cb) / 2, skip=skip if na in ('armpit', 'pec') else tuple(studs) if na == 'beltlow' else ())
            if na == 'beltlow' and studs:
                b2, _, j0 = s.facing(a, b); b2 = b2[j0:] + b2[:j0]
                for k_, st in studs.items():
                    top = s.ring(f'relief.pelvis.stud{k_}', [st['p']], ('pelvis',), kind='relief', girth=0.0, centre=((ca + cb) / 2).tolist())[0]
                    loop4 = [a[k_], a[(k_ + 1) % len(a)], b2[(k_ + 1) % len(a)], b2[k_]]
                    for i_ in range(4): s.face([loop4[i_], loop4[(i_ + 1) % 4], top], (ca + cb) / 2)
            if P['weld_two'] and ('chest', 'pelvis') in (tuple(s.rings[f'trunk.{na}']['pieces']), tuple(s.rings[f'trunk.{nb}']['pieces'])):
                for f_ in s.F[n0:]: f_['two'] = True
            if det and na == 'belt': det['lid_faces'] = list(range(n0, len(s.F)))
            if W and na == 'belt' and 'step' in P['wrap_two']:
                for f_ in s.F[n0:]: f_['two'] = True
            if det and na == 'beltlow':
                for f_ in s.F[n0:]: f_['bias'] = int(P['belt_bias'])
        if det and det['loops']: s.belt_relief(det, hips, int(P['belt_bias']))
        if P['cups']: s.cups(P['cups'], src.mask(RU.TRUNK_PARTS['chest']) & (src.tblend == 0), fwd, left)
        k = dict((name, ids) for name, ids, _ in rings)
        sockets = {}
        for side, ks in sock.items():
            lo, hi = ks[0], ks[-1] + 1
            # with a ring between the two, the hole is two bands high: its vertices at the ends of the hole are
            # part of the loop (the one in the middle of the hole joins nothing)
            mid = [[k['pec'][hi]], [k['pec'][lo]]] if 'pec' in k else [[], []]
            sockets[side] = ([k['armpit'][i] for i in range(lo, hi + 1)] + mid[0]
                             + [k['shoulder'][i] for i in range(hi, lo - 1, -1)] + mid[1])
            if 'pec' in k: s.unused = getattr(s, 'unused', []) + [k['pec'][i] for i in range(lo + 1, hi)]
        cr = k['crotch']; b = min(range(len(ang_p)), key=lambda i: abs(ang_p[i] - math.pi)); n = len(cr)
        crotch = {'G': [cr[i] for i in range(0, b + 1)], 'D': [cr[i % n] for i in range(b, n + 1)]}
        return dict(sockets=sockets, crotch=crotch, neck=k['neck'], centre=rings[0][2])

    def cups(s, names, mask, fwd, left):
        """One more vertex on each side of the front one on the rings `names` (rules.py, trunk.cups). The polygons that
        had the edge between the two old vertices share the new one: a band between two such rings has one more quad on
        each side, a band to a ring without them one more triangle."""
        s.cup_places = {}; new = {}
        for name in names:
            r = s.rings[f'trunk.{name}']; ids = r['v']; o = np.asarray(r['centre'], float); mid = s.V[ids[0]]['p']
            of = lambda p: (float((p - o) @ left), float((p - o) @ fwd))
            x1, z1 = of((s.V[ids[1]]['p'] + s.V[ids[-1]]['p'] * np.array([-1.0, 1.0, 1.0])) / 2); xs = np.arange(4.0, x1, 2.0); front = []
            for x in xs:
                d = [s.skin_out(mask, o + left * x * k, fwd) for k in (-1.0, 1.0)]
                front.append(np.nan if None in d else float(np.mean(d)))
            front = np.array(front); ok = ~np.isnan(front); best = None
            for i in np.where(ok & (xs >= 0.12 * x1) & (xs <= 0.80 * x1))[0]:
                e = float(((np.interp(xs[ok], [0.0, xs[i], x1], [of(mid)[1], front[i], z1]) - front[ok]) ** 2).mean())
                if best is None or e < best[0] - 1e-9: best = (e, float(xs[i]), float(front[i]))
            if best is None: raise SystemExit(f'{s.src.key}: no front of the trunk at the ring {name}')
            s.cup_places[name] = tuple(round(v, 1) for v in (best[1], best[2], math.sqrt(best[0])))
            for side, other in ((1.0, ids[1]), (-1.0, ids[-1])):
                new[frozenset((ids[0], other))] = len(s.V); s.V.append(dict(s.V[ids[0]], p=o + left * side * best[1] + fwd * best[2]))
        front_ids = {s.rings[f'trunk.{n}']['v'][0] for n in names}
        for k in range(len(s.F)):
            v = s.F[k]['v']; n = len(v); cut = [i for i in range(n) if frozenset((v[i], v[(i + 1) % n])) in new]
            if not cut: continue
            if n != 4 or len(cut) > 2 or (len(cut) == 2 and cut[1] - cut[0] != 2): raise SystemExit(f'{s.src.key}: cups: a polygon that is not a quad of the trunk')
            v = v[cut[0]:] + v[:cut[0]]; a, b, c, d = v; m = new[frozenset((a, b))]
            if len(cut) == 2: q = new[frozenset((c, d))]; one, two = [a, m, q, d], [m, b, c, q]
            elif a in front_ids: one, two = [a, m, d], [m, b, c, d]                # the triangle by the middle line
            else: one, two = [m, b, c], [a, m, c, d]
            s.F.append(dict(s.F[k], v=two)); s.F[k]['v'] = one

    def edge_of(s, objects, o, angle):
        """The upper edge of a garment (DR's objects) in one direction round the trunk: the highest point of it in the half plane
        that leaves the vertical through o at that angle, or None."""
        T = s.src.P[np.isin(s.src.tobj, objects)] - np.asarray(o, float); u = np.array([math.sin(angle), 0.0, math.cos(angle)]); n = np.array([math.cos(angle), 0.0, -math.sin(angle)]); best = None
        for a, b in ((0, 1), (1, 2), (2, 0)):
            p, q = T[:, a], T[:, b]; d0, d1 = p @ n, q @ n; k = (d0 * d1 <= 0) & (d0 != d1); t = d0[k] / (d0[k] - d1[k]); X = p[k] + t[:, None] * (q[k] - p[k]); X = X[X @ u > 0]
            if len(X) and (best is None or X[:, 1].max() > best[1]): best = X[X[:, 1].argmax()]
        return None if best is None else best + np.asarray(o, float)

    def follow(s, F):
        """The faces of the trunk cut along the upper edge of a garment (rules.py, trunk.follow), from `from` degrees off the
        front to the back, the two sides alike: a vertex where the edge crosses a side of a face. No vertex moves and
        the new ones lie on the sides, so the shape stays what it was. A part keeps the corners of its face (`of`) and
        which part it is (`half`), for the charts."""
        c = np.asarray(s.rings['trunk.belly']['centre'], float); s.edge_at = c; flip = np.array([-1.0, 1.0, 1.0]); new = {}
        way = lambda p: abs(math.degrees(math.atan2(p[0] - c[0], p[2] - c[2]))); s.edge = lambda p: s.edge_of(F['objects'], c, math.atan2(p[0] - c[0], p[2] - c[2]))
        def over(p):
            e = [s.edge(q) for q in (p, p * flip)]
            if any(x is None for x in e): raise SystemExit(f'trunk.follow: no garment {way(p):.0f} degrees from the front')
            return float(p[1] - (e[0][1] + e[1][1]) / 2)
        P = lambda i: np.asarray(s.V[i]['p'], float)
        mine = [k for k, f in enumerate(s.F) if not f['free'] and all(s.V[i]['ring'].startswith('trunk.') for i in f['v'])]
        cut = [k for k in mine if all(way(P(i)) >= F['from'] for i in s.F[k]['v'])]; d = {i: over(P(i)) for k in cut for i in s.F[k]['v']}
        for k in cut:
            for a, b in zip(s.F[k]['v'], s.F[k]['v'][1:] + s.F[k]['v'][:1]):
                if (d[a] > 0) == (d[b] > 0) or frozenset((a, b)) in new: continue
                lo, hi = (a, b) if d[a] <= 0 else (b, a); u, w = 0.0, 1.0
                for _ in range(20):
                    t = (u + w) / 2; u, w = (t, w) if over(P(lo) + t * (P(hi) - P(lo))) <= 0 else (u, t)
                new[frozenset((a, b))] = len(s.V); s.V.append(dict(s.V[lo if t < 0.5 else hi], p=P(lo) + t * (P(hi) - P(lo)), ring='trunk.edge'))
        s.rings['trunk.edge'] = dict(s.rings['trunk.belly'], v=sorted(new.values()), y=float(np.mean([P(i)[1] for i in new.values()])))
        for k in mine:
            v = s.F[k]['v']; ring = []
            for a, b in zip(v, v[1:] + v[:1]): ring += [a] + ([new[frozenset((a, b))]] if frozenset((a, b)) in new else [])
            if len(ring) == len(v): continue
            parts = [(h, [i for i in ring if i not in d or (d[i] > 0) == (h == 'up')]) for h in ('low', 'up')] if k in cut else [(None, ring)]
            parts = [(h, q) for h, p in parts for q in s.at_most_four(p)]
            for n, (h, q) in enumerate(parts):
                f = dict(s.F[k], v=q, of=list(v), half=h)
                if n: s.F.append(f)
                else: first = f
            s.F[k] = first

    def at_most_four(s, v):
        """A polygon of five corners is a triangle, over its shortest diagonal (three corners in line make none), and a quad."""
        if len(v) < 5: return [v]
        P = lambda i: np.asarray(s.V[i]['p'], float)
        wide = lambda i: np.linalg.norm(np.cross(P(v[(i + 1) % 5]) - P(v[i]), P(v[(i + 2) % 5]) - P(v[i]))) > 0.05 * np.linalg.norm(P(v[(i + 2) % 5]) - P(v[i])) ** 2
        i = min(filter(wide, range(5)), key=lambda i: float(np.linalg.norm(P(v[i]) - P(v[(i + 2) % 5])))); v = v[i:] + v[:i]; return [v[:3], [v[0], v[2], v[3], v[4]]]

    def notch(s, F):
        """The faces of the trunk cut along the sides of an opening in its garment, on both flanks (rules.py, trunk.notch): a
        vertex where a side of a face goes from the opening to the garment. No vertex moves and the new ones lie on the
        sides (`mix`: the two ends, and how far from the first). The faces of the opening are marked `notch`."""
        c = np.asarray(s.rings['trunk.belly']['centre'], float); P = lambda i: np.asarray(s.V[i]['p'], float); L = [np.array(q, float) for q in F['path']]
        flat = lambda p: np.array([abs(math.degrees(math.atan2(p[0] - c[0], p[2] - c[2]))), p[1]]); mm = np.array([2.0, 1.0])      # (a degree is about 2 mm of a waist)
        def inside(q):
            n = 0
            for a, b in zip(L, L[1:] + L[:1]): n += (a[1] > q[1]) != (b[1] > q[1]) and q[0] < a[0] + (q[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            return bool(n % 2)
        def off(q): return min(float(np.linalg.norm((q - a - np.clip(((q - a) * mm) @ ((b - a) * mm) / max(((b - a) * mm) @ ((b - a) * mm), 1e-9), 0, 1) * (b - a)) * mm)) for a, b in zip(L, L[1:] + L[:1]))
        low = {f'trunk.{k}' for k in ('crotch', 'hips', 'seat', 'beltlow')}; new = {}                                              # (the garment of the legs is not cut)
        mine = [k for k, f in enumerate(s.F) if not f['free'] and all(s.V[i]['ring'].startswith('trunk.') and s.V[i]['ring'] not in low for i in f['v'])]
        at = {i: 0 if off(flat(P(i))) <= F.get('snap', 0.0) else 1 if inside(flat(P(i))) else -1 for k in mine for i in s.F[k]['v']}
        for k in mine:
            for a, b in zip(s.F[k]['v'], s.F[k]['v'][1:] + s.F[k]['v'][:1]):
                if at[a] * at[b] >= 0 or frozenset((a, b)) in new: continue
                a, b = (a, b) if at[a] > 0 else (b, a); u, w = 0.0, 1.0
                for _ in range(20):
                    t = (u + w) / 2; u, w = (t, w) if inside(flat(P(a) + t * (P(b) - P(a)))) else (u, t)
                new[frozenset((a, b))] = len(s.V); at[len(s.V)] = 0; s.V.append(dict(s.V[a if t < 0.5 else b], p=P(a) + t * (P(b) - P(a)), ring='trunk.notch', mix=(a, b, t)))
        s.rings['trunk.notch'] = dict(s.rings['trunk.belly'], v=sorted(new.values()), y=float(np.mean([P(i)[1] for i in new.values()])))
        for k in mine:
            f = s.F[k]; v = f['v']; ring = []
            for a, b in zip(v, v[1:] + v[:1]): ring += [a] + ([new[frozenset((a, b))]] if frozenset((a, b)) in new else [])
            if not any(at[i] > 0 for i in ring): continue
            parts = [(h, q) for h in (1, -1) if any(at[i] == h for i in ring) for q in s.at_most_four([i for i in ring if at[i] in (0, h)])]
            for n, (h, q) in enumerate(parts):
                g = dict(f, v=q, of=list(f.get('of', v)), notch=h > 0)
                if not n: s.F[k] = g; continue
                if k in ((getattr(s, 'belt', None) or {}).get('lid_faces') or ()): s.belt['lid_faces'].append(len(s.F))
                s.F.append(g)

    def turn_quads(s):
        """The quads of the trunk start where the diagonal the engine draws lies nearest DR's skin (rules.py, trunk.turn_quads)."""
        src = s.src; mask = src.mask(RU.TRUNK_PARTS['chest'] + RU.TRUNK_PARTS['hips'] + ('shoulders',)) & (src.tblend == 0)
        P = lambda i: np.asarray(s.V[i]['p'], float); flip = np.array([-1.0, 1.0, 1.0]); Q = {}
        for k, f in enumerate(s.F):
            v = f['v']; rs = {s.V[i]['ring'] for i in v}
            if len(v) != 4 or not all(r.startswith('trunk.') and 'centre' in s.rings[r] for r in rs): continue
            o = np.mean([s.rings[r]['centre'] for r in rs], axis=0); gap = []
            for a, b in ((1, 3), (0, 2)):
                m = (P(v[a]) + P(v[b])) / 2; r = float(np.linalg.norm(m - o)); t = s.skin_out(mask, o, (m - o) / max(r, 1e-9))
                gap.append(abs(t - r) if t is not None else 0.0)
            Q[k] = (np.mean([P(i) for i in v], axis=0), P(v[1]), P(v[3]), gap)
        s.quads_turned = 0; swap = []
        for k, (c, p1, p3, gap) in Q.items():
            j = min(Q, key=lambda j: float(np.linalg.norm(Q[j][0] * flip - c))); _, q1, q3, other = Q[j]
            same = min(np.linalg.norm(q1 * flip - p1) + np.linalg.norm(q3 * flip - p3), np.linalg.norm(q1 * flip - p3) + np.linalg.norm(q3 * flip - p1)) < 4.0
            both = np.array(gap) + np.array(other if same else other[::-1])
            if both[1] < both[0] - 1e-6: swap.append(k)
        for k in swap: s.F[k]['v'] = s.F[k]['v'][1:] + s.F[k]['v'][:1]
        s.quads_turned = len(swap)

    def bust_angles(s, c, mask, off, fwd, left):
        """The directions of a ring of twelve whose vertices 1, 2 (and their mirrors) follow DR's front best at the height of
        the cut c (rules.py, trunk.bust): whole degrees, the first between 20 and 50, the second 10 to 80."""
        o = c.world(c.c); xs = np.arange(max(off, 3.0), np.ptp(c.H[:, 1]) / 2, 3.0); front = []
        for x in xs:
            d = [s.skin_out(mask, o + left * x * k, fwd) for k in (-1.0, 1.0)]
            front.append(np.nan if None in d else float(np.mean(d)))
        front = np.array(front); ok = ~np.isnan(front); mid = front[ok][0]; best = None
        at = dict(zip(range(20, 91), SP.on_hull(c.H, c.c, [math.radians(a) for a in range(20, 91)]) - c.c))
        for a in range(20, 51):
            for b in range(a + 10, 81):
                L = np.array([[0.0, mid], at[a][::-1], at[b][::-1], at[90][::-1]])
                if (np.diff(L[:, 0]) <= 0).any(): continue
                gap = np.interp(xs[ok], L[:, 0], L[:, 1]) - front[ok]; e = float((gap * gap).mean())
                if best is None or e < best[0] - 1e-9: best = (e, a, b)
        _, a, b = best; s.busts = getattr(s, 'busts', {}); s.busts[round(float(o[1]), 1)] = (a, b, round(math.sqrt(best[0]), 1))
        return [math.radians(x) for x in (0, a, b, 90, 120, 150, 180, 210, 240, 270, 360 - b, 360 - a)]

    def wrapped(s, objs):
        """The cloths wound round the waist (rules.py, trunk.wrap): dict(objs, upper: the object that holds the highest
        edge, lower: the others, T: every live triangle of theirs as numbers of the mesh's vertices, those DR weighs on
        the bones of what hangs from them included, P: their points, obj: the object of each), or None."""
        src = s.src; m = src.m
        mine = [int(o) for o in objs if not np.isin(src.tpart[src.tobj == o], ('thighs', 'tibias', 'feet')).any()]
        if not mine: return None
        k = np.isin(m.tobj, mine) & m.live; T = m.T[k]; Pw = m.V[T]; ob = m.tobj[k]
        upper = max(mine, key=lambda o: float(Pw[ob == o][..., 1].max()))
        return dict(objs=mine, upper=upper, lower=[o for o in mine if o != upper], T=T, P=Pw, obj=ob)

    @staticmethod
    def half_plane(Tr, o, a, step=4.0):
        """Points (n, 2) (distance from the vertical through o, height), every `step` mm, of what the vertical half plane
        in the direction a cuts in the triangles Tr."""
        d = np.array([math.sin(a), 0.0, math.cos(a)]); n = np.array([math.cos(a), 0.0, -math.sin(a)]); q = (Tr - o) @ n; out = []
        for t, w in zip(Tr, q):
            e = [t[i] + w[i] / (w[i] - w[j]) * (t[j] - t[i]) for i, j in ((0, 1), (1, 2), (2, 0)) if w[i] * w[j] < 0]
            if len(e) != 2: continue
            k = max(2, int(np.linalg.norm(e[1] - e[0]) / step) + 1); X = e[0] + np.linspace(0.0, 1.0, k)[:, None] * (e[1] - e[0])
            out.append(np.stack([(X - o) @ d, X[:, 1]], 1))
        X = np.concatenate(out) if out else np.zeros((0, 2)); return X[X[:, 0] > 0]

    def wrap(s, W, crotch, belt, o, P):
        """The pelvis between the loop the thighs hang from and the edge of the cloths wound round it (rules.py,
        trunk.wrap), profile by profile. Fills W: rings (names, from the edge down), faces {ring pair: face numbers}."""
        src = s.src; n = len(belt); a0 = [math.atan2(*(s.V[i]['p'] - o)[[0, 2]]) for i in belt]; up_, dn_ = (math.radians(P[k]) for k in ('wrap_up', 'wrap_down'))
        far = lambda X, t: X[int((X @ np.array([math.cos(t), math.sin(t)])).argmax())]
        up3, fw3, lf3 = np.array([0.0, 1.0, 0.0]), np.array([0.0, 0.0, 1.0]), np.array([1.0, 0.0, 0.0])
        legs = np.isin(src.tobj, [q for q in np.unique(src.tobj[src.mask(('thighs',))])]) & ~np.isin(src.tobj, W['objs']) & src.mask(RU._LOW)
        up_tri = W['P'][W['obj'] == W['upper']]; low_tri = W['P'][W['obj'] != W['upper']]
        r_of = lambda p: float(np.hypot(p[0] - o[0], p[2] - o[2])); prof = {k: [] for k in ('full', 'join', 'rim', 'low', 'foot', 'top')}
        def off(X, *line):
            """Sum of the squared distances of the points X to the broken line."""
            best = np.full(len(X), np.inf)
            for A_, B_ in zip(line, line[1:]):
                e_ = B_ - A_; t_ = np.clip((X - A_) @ e_ / max(float(e_ @ e_), 1e-9), 0, 1); best = np.minimum(best, ((X - A_ - t_[:, None] * e_) ** 2).sum(1))
            return float(best.sum())
        tops = []; fan = [math.radians(x) for x in (-P['wrap_fan'], 0.6, P['wrap_fan'])]; grow = (math.pi / n) / math.sin(math.pi / n)
        for i, c, a in zip(belt, crotch, a0):
            lip = np.array([r_of(s.V[i]['p']), s.V[i]['p'][1]])
            # off the middle plane by a hair: a plane through a row of vertices cuts nothing there
            # a corner of DR between two directions counts for the nearest: a fan of planes
            U = s.half_plane(up_tri, o, a + 0.01); L = s.half_plane(low_tri, o, a + 0.01); Lf = np.concatenate([s.half_plane(low_tri, o, a + x) for x in fan])
            U = U[U[:, 0] >= lip[0] - 15.0 * s.scale]
            join = U[int(U[:, 1].argmin())] if len(U) else lip
            out = Lf[Lf[:, 0] >= join[0] - 5.0 * s.scale]; rim = far(out, up_); low = far(out, dn_)
            # the upper cloth goes down behind the rim of the lower one: it stops level with it. Taken to the bottom of that
            # hollow, its polygons were drawn over the rim (the engine orders whole polygons): a jagged edge all round
            if len(U) and join[1] < rim[1]:
                U = U[U[:, 1] >= rim[1]]; join = U[int(U[:, 1].argmin())] if len(U) else lip
            U = U[(U[:, 1] <= lip[1]) & (U[:, 1] >= join[1])]
            tops.append((U, lip, join)); full = join
            # where the underside meets the garment of the legs: the garment's own outline at that height
            y = low[1]
            for _ in range(4):
                g = src.cut(legs, np.array([o[0], y, o[2]]), up3, fw3, lf3, radius=P['reach'] * s.scale); r = float(np.linalg.norm(SP.on_hull(g.H, np.zeros(2), [a])[0]))
                near = L[np.abs(L[:, 0] - r) < 12.0 * s.scale]; near = near[near[:, 1] <= low[1] + 60.0 * s.scale] if len(near) else near
                if not len(near): break
                y = float(near[:, 1].min()) - 2.0
            # what hangs lower still, nearer the legs (the bag of a coat behind)
            bag = L[(L[:, 0] >= r + 8.0 * s.scale) & (L[:, 0] <= low[0])]; foot = bag[int(bag[:, 1].argmin())] if len(bag) else low
            if low[1] - foot[1] < 2 * P['wrap_merge'] * s.scale: foot = low
            for k, p in zip(('full', 'join', 'rim', 'low', 'foot', 'top'), (full, join, rim, low, foot, (r, y))): prof[k].append(np.array(p) * ((grow, 1.0) if k != 'top' else 1.0))
        # the fullest line of the upper cloth: at one share of its height all round, the one that leaves the profiles closest to
        # DR's. Chosen direction by direction, it jumped by 100 mm between two neighbours, and a face between them turned inside out
        def at(U, lip, join, q):
            y = lip[1] + q * (join[1] - lip[1]); k = np.abs(U[:, 1] - y) < 6.0 * s.scale
            return np.array([float(U[k][:, 0].max()), y]) if len(U) and k.any() else lip + q * (join - lip)
        q = min(np.arange(0.2, 0.85, 0.05), key=lambda q_: sum(off(U, l_, at(U, l_, j_, q_), j_) for U, l_, j_ in tops if len(U)))
        prof['full'] = [at(U, l_, j_, q) * (grow, 1.0) for U, l_, j_ in tops]; W['fullest'] = round(float(q), 2)
        d3 = lambda a, p: np.array([o[0] + p[0] * math.sin(a), p[1], o[2] + p[0] * math.cos(a)])
        prev = list(belt); W['rings'] = ['trunk.belt']; W['faces'] = {}; merge = P['wrap_merge'] * s.scale; name0 = 'belt'
        for name in ('full', 'join', 'rim', 'low', 'foot', 'top', 'crotch'):
            if name == 'crotch': cur = list(crotch)
            else:
                cur = []; new = []
                for j, (a, p) in enumerate(zip(a0, prof[name])):
                    q = d3(a, p); at = s.V[prev[j]]['p']
                    if name == 'top' and p[1] < s.V[crotch[j]]['p'][1] + 2 * merge: cur.append(crotch[j]); continue
                    if np.linalg.norm(q - at) < merge: cur.append(prev[j]); continue
                    cur.append(None); new.append((j, q))
                ids = s.ring(f'trunk.{name}', [q for _, q in new], ('pelvis',), kind=name, dr_girth=0.0, girth=0.0, centre=[float(o[0]), float(np.mean([q[1] for _, q in new])) if new else float(o[1]), float(o[2])])
                for (j, _), i in zip(new, ids): cur[j] = i
            n0 = len(s.F)
            for j in range(n):
                v = [prev[j], prev[(j + 1) % n], cur[(j + 1) % n], cur[j]]; v = [x for x, y_ in zip(v, v[-1:] + v[:-1]) if x != y_]
                if len(set(v)) >= 3: s.face(v, np.array([o[0], np.mean([s.V[x]['p'][1] for x in v]), o[2]]))
            W['faces'][(name0, name)] = list(range(n0, len(s.F))); W['rings'].append(f'trunk.{name}'); prev = cur; name0 = name
        for (_, low_), ks in W['faces'].items():
            if low_ in P['wrap_two']:
                for k in ks: s.F[k]['two'] = True
        s.wraps = W

    def garment_detail(s, garment, objs, o, y_low, P):
        """What the garment of the pelvis carries at its waist, read from DR's mesh and from the rows of the
        garment's images the recipe names (trunk.waistband, trunk.seat: [first row, last row] in texels: a belt is
        drawn as a strip of its own between two loops of vertices, and DR's mapping bends at each loop, so a ring
        must sit on each for the image to be read as it is). dict(
          lid     the triangles that close the garment's top inside its edge (they reach the trunk's axis) ;
          flaps   the pieces joined to nothing else that do not go round the trunk (the loose end of a belt) ;
          studs   the vertices of the strip that lie on neither of its loops (a stud that stands off the belt) ;
          plain   the garment without those, above the legs (base: with the studs ; cloth: the whole garment
                  without lid nor flaps, legs included) ; loops {name: [(direction, height)]} ; seams : the directions where
          two images of the garment meet ; over : the triangles DR lays over the garment with alpha (a buckle)."""
        src = s.src; X = src.P; r = np.hypot(X[..., 0] - o[0], X[..., 2] - o[2]); th = np.arctan2(X[..., 0] - o[0], X[..., 2] - o[2]) % (2 * math.pi)
        lid = garment & (r.min(1) < 30.0 * s.scale) & (X[..., 1].min(1) > y_low)
        idx = np.nonzero(garment)[0]; key = {}
        ids = np.array([[key.setdefault(tuple(np.round(p, 1)), len(key)) for p in tri] for tri in X[idx]])
        parent = list(range(len(key)))
        def find(a):
            while parent[a] != a: parent[a] = parent[parent[a]]; a = parent[a]
            return a
        for a, b, c in ids: parent[find(b)] = find(a); parent[find(c)] = find(a)
        lab = np.array([find(a) for a in ids[:, 0]]); flaps = []; flap = np.zeros(len(X), bool)
        for l in np.unique(lab):
            sel = idx[lab == l]
            if len(sel) > 0.2 * len(idx) or X[sel][..., 1].min() < y_low: continue
            a = np.sort(th[sel].ravel())
            if float(np.max(np.diff(np.r_[a, a[0] + 2 * math.pi]))) > math.pi:
                m = np.zeros(len(X), bool); m[sel] = True; flaps.append(m); flap |= m
        size = {int(ob): src.M.image(src.M.gidx(src.m.objects[int(ob)]['tag'], 0)).shape[:2] for ob in objs}
        V = src.m.UV[src.T][..., 1] * np.array([size[int(ob)][0] if int(ob) in size else 0 for ob in src.tobj], float)[:, None]
        base = garment & ~lid & ~flap & (X[..., 1].min(1) > y_low); loops = {}
        def loop(rows):
            m = base[:, None] & (V >= rows[0]) & (V <= rows[1])
            pts = {tuple(np.round(p, 0)): (float(t), float(p[1])) for p, t in zip(X[m], th[m])}
            return sorted(pts.values())
        for name in ('waistband', 'seat'):
            if P.get(name): loops['beltlow' if name == 'waistband' else name] = loop(P[name])
        studs = []; stud = np.zeros(len(X), bool)
        if P.get('waistband'):
            m = base[:, None] & (V > V[base].min() + 1.5) & (V < P['waistband'][0] - 0.3)
            for p in sorted({tuple(np.round(p, 1)) for p in X[m]}):
                tri = base & (np.abs(X - np.array(p)).max(2) < 0.2).any(1); stud |= tri; studs.append(dict(p=np.array(p), tris=tri))
        seams = []
        if loops:
            at = {}
            for k in np.nonzero(base)[0]:
                for c in range(3):
                    if r[k, c] > 30.0 * s.scale: at.setdefault(tuple(np.round(X[k, c], 0)), set()).add((int(src.tobj[k]), round(float(th[k, c]), 2)))
            angles = sorted(next(iter(v))[1] for v in at.values() if len({ob for ob, _ in v}) > 1)
            for a in angles:
                if sum(abs(a - b) < 0.05 for b in angles) >= 2 and not any(abs(a - b) < 0.1 for b in seams): seams.append(a)
        over = (src.tblend == 1) & (src.tpart == 'pelvis') & (X[..., 1].min(1) > y_low)
        return dict(lid=lid, flaps=flaps, studs=studs, base=base, cloth=garment & ~lid & ~flap, plain=base & ~stud, loops=loops, seams=seams, over=over, objs=[int(ob) for ob in objs])

    def belt_relief(s, det, o, more=0):
        """The rigid pieces of a belt, with the triangles DR gives them (a loose end is a box of twelve triangles, a
        buckle a bent plate of eight: they keep their outline): det['copies'] = [dict(kind, faces, uv {face: [(u, v)
        in texels of DR's image per corner]}, object)]. They are pieces of the pelvis, brought forward in the drawing
        order: they lie on the garment."""
        src = s.src; det['copies'] = []
        for kind, mask, bias in [('flap', m, FLAP_BIAS) for m in det['flaps']] + ([('over', det['over'], OVER_BIAS)] if det['over'].any() else []):
            idx = np.nonzero(mask)[0]; key = {}; pts = []
            for k in idx:
                for p in src.P[k]:
                    if tuple(np.round(p, 1)) not in key: key[tuple(np.round(p, 1))] = len(pts); pts.append(p)
            ids = s.ring(f"relief.pelvis.{kind}{len(det['copies'])}", pts, ('pelvis',), kind='relief', girth=0.0, centre=np.mean(pts, 0).tolist())
            ob = int(np.bincount(src.tobj[idx]).argmax()); im = src.M.image(src.M.gidx(src.m.objects[ob]['tag'], 0)); wh = np.array([im.shape[1], im.shape[0]], float)
            faces = []; uv = {}
            for k in idx:
                v = [ids[key[tuple(np.round(p, 1))]] for p in src.P[k]]
                if len(set(v)) < 3: continue
                c = src.P[k].mean(0); t = dict(zip(v, (src.m.UV[src.T[k]] * wh).tolist()))
                s.face(v, c - 10.0 * src.normal[k], flat=True, bias=bias + more); f = s.F[-1]; f['free'] = True
                uv[len(s.F) - 1] = [t[i] for i in f['v']]; faces.append(len(s.F) - 1)
            det['copies'].append(dict(kind=kind, faces=faces, uv=uv, object=ob))

    def edge_height(s, mask, o, a, lo, hi, reach):
        """Height of the highest point of the triangles `mask` in the direction a (radians ; 0 = front, a quarter =
        the fighter's left) about the vertical through o, between the heights lo and hi and within `reach` of the
        vertical. None when they have nothing there."""
        d = np.array([math.sin(a), 0.0, math.cos(a)]); n = np.array([math.cos(a), 0.0, -math.sin(a)])
        T = s.src.P[mask]; side = (T - o) @ n; pts = []
        for i, j in ((0, 1), (1, 2), (2, 0)):
            x = side[:, i] * side[:, j] < 0
            if x.any():
                t = (side[x, i] / (side[x, i] - side[x, j]))[:, None]; pts.append(T[x, i] + t * (T[x, j] - T[x, i]))
        if not pts: return None
        X = np.concatenate(pts); out = (X - o) @ d
        X = X[(out > 0) & (out <= reach) & (X[:, 1] >= lo) & (X[:, 1] <= hi)]
        return float(X[:, 1].max()) if len(X) else None

    # ---- feet
    def foot(s, side, top=None, above=None):
        """The foot: a block of rings across the foot, from the heel to the toes, closed at both ends ; flat
        polygons (TTT1: the toes are painted, the foot is a hard block). It stays apart from the shin when a
        trouser leg falls over it (TTT1: the foot piece carries the ankle and the hem in that case). top: the
        height of the trouser's hem ; what DR draws of the foot above it, inside the trouser leg, is left out:
        two surfaces one inside the other are what a sort without depth gets wrong. above: the last ring of the shin."""
        P = dict(RU.FOOT_DEFAULTS); P.update(s.recipe.get('foot', {}))
        src = s.src; sx = RU.SIDE_SUFFIX[side]; piece = 'foot' + sx
        a, t = (17, 21) if side == 'D' else (20, 22)
        d = src.joint(t) - src.joint(a); d[1] = 0; d = unit(d); up = np.array([0.0, 1.0, 0.0])
        v = np.cross(d, up) * (1.0 if side == 'D' else -1.0)
        if P['loops']: return s.boot(side, P, piece, sx, above)
        if P['own']: return s.own_shoe(side, P, piece, sx)
        if P['shoe']: return s.shoe(side, P, piece, sx, src.joint(a), d, up, v)
        mask = src.mask(RU.FOOT_PARTS, side) & (src.tside == side)
        X = src.P[mask].reshape(-1, 3)
        if top is not None: X = X[X[:, 1] <= top]
        along = (X - src.joint(a)) @ d
        lo, hi = float(along.min()), float(along.max())
        n = int(P['sides']); ang = [math.radians(P['phase']) + 2 * math.pi * k / n for k in range(n)]
        prev = None; rings = []
        for k, f in enumerate(P['stations']):
            o = src.joint(a) + (lo + f * (hi - lo)) * d
            keep = (lambda X: X[:, 1] <= top) if top is not None else None
            c = src.cut(mask, o, d, up, v, radius=P['reach'] * s.scale, keep=keep)
            if not c.ok: raise SystemExit(f'{src.key}: no cut of the foot {side} at {f:.2f}')
            ids = s.ring(f'foot{sx}.{k}', c.ring(ang), (piece,), kind='foot', t=f, dr_girth=round(c.girth, 1),
                         girth=round(c.girth, 1), centre=c.world(c.c).tolist())
            centre = np.array(s.rings[f'foot{sx}.{k}']['centre'])
            if prev is not None: s.band(prev[0], ids, (prev[1] + centre) / 2, flat=True)
            prev = (ids, centre); rings.append((ids, centre))
        mid = np.mean([c for _, c in rings], 0)
        s.cap(rings[0][0], mid); s.cap(rings[-1][0], mid)

    def sew(s, a, b, inside):
        """The strip of flat triangles between two closed loops of vertices whose cross edges are the shortest in all (`band`
        advances on the nearest vertex: between an ankle and a sole three times as long, it cut across the instep)."""
        best = None
        for rev in (False, True):
            q = list(b[::-1]) if rev else list(b)
            for j0 in range(len(q)):
                r = q[j0:] + q[:j0]; na, nb = len(a), len(r)
                D = np.linalg.norm(np.array([[s.V[i]['p'] - s.V[j]['p'] for j in r + r[:1]] for i in list(a) + [a[0]]]), axis=2)
                C = np.full((na + 1, nb + 1), np.inf); C[0, 0] = D[0, 0]
                for i in range(na + 1):
                    for j in range(nb + 1):
                        if i: C[i, j] = min(C[i, j], C[i - 1, j] + D[i, j])
                        if j: C[i, j] = min(C[i, j], C[i, j - 1] + D[i, j])
                if best is None or C[na, nb] < best[0]: best = (C[na, nb], r, C, D)
        _, r, C, D = best; i, j = len(a), len(r); tri = []
        while i or j:
            if i and (not j or C[i - 1, j] <= C[i, j - 1]): tri.append([a[i - 1], a[i % len(a)], r[j % len(r)]]); i -= 1
            else: tri.append([a[i % len(a)], r[j - 1], r[j % len(r)]]); j -= 1
        for t in tri[::-1]: s.face(t, inside, flat=True)

    def shoe_mask(s, side):
        """The triangles of DR's own shoe: the objects that hold the foot's part and are not the garment of the pelvis."""
        src = s.src; sgn = -1.0 if side == 'D' else 1.0
        mask = src.mask(RU.FOOT_PARTS, side) & (src.tside == side) & (src.tblend == 0)
        if s.belt: mask &= ~np.isin(src.tobj, s.belt['objs'])
        mask = np.isin(src.tobj, np.unique(src.tobj[mask])) & ((src.P.mean(1)[:, 0] - src.joint(1)[0]) * sgn > 0) & (src.tblend == 0)
        s.shoes = getattr(s, 'shoes', {}); s.shoes[side] = mask
        return mask

    def own_shoe(s, side, P, piece, sx):
        """DR's own shoe, polygon by polygon (rules.py, foot.own). It is rigid on the foot ; its open top stands inside the
        trouser leg, which the hem's lid closes. A corner DR shares between the two bones is welded half to each."""
        src = s.src; sgn = -1.0 if side == 'D' else 1.0; shin_ = 16 if side == 'D' else 19
        mask = np.isin(src.tobj, P['own']) & ((src.P.mean(1)[:, 0] - src.joint(1)[0]) * sgn > 0)
        if not mask.any(): raise SystemExit(f'{src.key}: no triangle of the objects {P["own"]} on the side {side}')
        s.shoes = getattr(s, 'shoes', {}); s.shoes[side] = mask; at = {}; pts = []; weigh = []; tris = []
        for t in np.nonzero(mask)[0]:
            v = []
            for c in range(3):
                q = tuple(np.round(src.P[t, c], 1))
                if q not in at:
                    n = src.T[t, c]; at[q] = len(pts); pts.append(src.P[t, c]); weigh.append(float(src.m.W[n][src.m.J[n] == shin_].sum()))
                v.append(at[q])
            if len(set(v)) == 3: tris.append((t, v))
        first = np.array(pts); mid = src.joint(1)[0]
        for a, b in P['tucked']:
            d_ = np.linalg.norm(first - [mid + sgn * a[0], *a[1:]], axis=1)
            if d_.min() > 15.0 * s.scale: raise SystemExit(f'{src.key}: no vertex of the shoe {side} near {a}')
            pts[int(d_.argmin())] = np.array([mid + sgn * b[0], *b[1:]], float)
        if P['tucked']:
            # two corners brought to the same place are one, and the polygon between them goes
            one = {}; new = [one.setdefault(tuple(np.round(q, 1)), len(one)) for q in pts]; kept = [new.index(i) for i in range(len(one))]
            pts = [pts[i] for i in kept]; weigh = [weigh[i] for i in kept]
            tris = [(t, w) for t, w in ((t, [new[i] for i in v]) for t, v in tris) if len(set(w)) == 3]
        ids = s.ring(f'foot{sx}.own', pts, (piece,), kind='foot', t=0.0, dr_girth=0.0, girth=0.0, centre=np.mean(pts, 0).tolist())
        for i, w_ in zip(ids, weigh):
            if 0.25 <= w_ <= 0.75: s.V[i]['pieces'] = (piece.replace('foot', 'shin'), piece)
        for t, v in tris: s.face([ids[i] for i in v], src.P[t].mean(0) - 10.0 * s.scale * src.normal[t], flat=True)

    def boot(s, side, P, piece, sx, above):
        """A boot sewn to its shaft (rules.py, foot.loops): closed loops of DR's own vertices, from the ankle down to the
        sole ; the first is joined to the shin's last ring, the last is closed by the sole. One closed surface: bent, the
        ankle stretches the collar as DR's skin does, and nothing opens between the shaft and the foot. A vertex DR shares
        between the two bones (a quarter to three quarters) is welded half to each."""
        src = s.src; sgn = -1.0 if side == 'D' else 1.0; num = np.unique(src.T[s.shoe_mask(side)]); X = src.m.V[num]; shin_ = 16 if side == 'D' else 19; up = np.array([0.0, 1.0, 0.0])
        def corner(q):
            d_ = np.linalg.norm(X - np.array([sgn * q[0], q[1], q[2]], float), axis=1)
            if d_.min() > 15.0 * s.scale: raise SystemExit(f'{src.key}: no vertex of the shoe {side} near {q}')
            return int(d_.argmin())
        prev = (s.rings[above]['v'], np.mean([s.V[i]['p'] for i in s.rings[above]['v']], 0))
        for k, loop in enumerate(P['loops']):
            at = [corner(q) for q in loop]; pts = [X[i] for i in at]
            around = float(sum(np.linalg.norm(pts[i] - pts[i - 1]) for i in range(len(pts)))); centre = np.mean(pts, 0)
            ids = s.ring(f'foot{sx}.{k}', pts, (piece,), kind='foot', t=float(k), dr_girth=round(around, 1), girth=round(around, 1), centre=centre.tolist())
            for i, v_ in zip(at, ids):
                w_ = float(src.m.W[num[i]][src.m.J[num[i]] == shin_].sum())
                if 0.25 <= w_ <= 0.75: s.V[v_]['pieces'] = (piece.replace('foot', 'shin'), piece)
            n0 = len(s.F); s.sew(prev[0], ids, (prev[1] + centre) / 2); prev = (ids, centre)
            for q in P['ridge']:
                # a corner of DR between two loops: it goes on the cross edge it lies nearest to, which it bends
                p = X[corner(q)]; best = None
                for f_ in s.F[n0:]:
                    for i in range(3):
                        a, b = f_['v'][i], f_['v'][(i + 1) % 3]; A, B = s.V[a]['p'], s.V[b]['p']
                        if s.V[a]['ring'] == s.V[b]['ring']: continue
                        t_ = float(np.clip((p - A) @ (B - A) / max(float((B - A) @ (B - A)), 1e-9), 0, 1)); d_ = float(np.linalg.norm(p - A - t_ * (B - A)))
                        if 0.1 < t_ < 0.9 and (best is None or d_ < best[0]): best = (d_, a, b)
                if best is None or best[0] > 40.0 * s.scale: continue
                _, a, b = best; new = s.ring(f'foot{sx}.ridge', [p], (piece,), kind='foot', t=float(k), dr_girth=0.0, girth=0.0, centre=p.tolist())[0]
                for f_ in [f_ for f_ in s.F[n0:] if a in f_['v'] and b in f_['v']]:
                    v_ = f_['v']; s.F.append(dict(f_, v=[new if i == a else i for i in v_])); f_['v'] = [new if i == b else i for i in v_]
        # the sole: a strip from one end to the other, on the shorter diagonal
        ids, centre = prev; a, b = 0, len(ids) - 1; dist = lambda i, j: float(np.linalg.norm(s.V[ids[i]]['p'] - s.V[ids[j]]['p']))
        while b - a > 1:
            if dist(a + 1, b) <= dist(a, b - 1): s.face([ids[a], ids[a + 1], ids[b]], centre + 40.0 * s.scale * up, flat=True); a += 1
            else: s.face([ids[a], ids[b - 1], ids[b]], centre + 40.0 * s.scale * up, flat=True); b -= 1

    def shoe(s, side, P, piece, sx, o, d, up, v):
        """A shoe, as Namco builds one in TTT1 (measured on Jin's boots and loafers, Paul and three other fighters): a box of
        flat polygons whose rings across the foot are "houses" of five vertices: two corners of a flat sole, the two
        corners where the walls end, and a ridge along the top (never a flat top nor a dome ; no vertex under the
        foot). The shoe is DR's own shoe: the objects that hold the foot's part and are not the garment of the pelvis
        (DR weighs the bottom of a trouser leg on the foot's bone), whole, whatever the trouser leg covers of it.
        Each ring is read on the outline of DR's cut at its place: the lowest corners, the highest point, and on each
        side the corner of the outline farthest from the line between them. Rings go where DR's shoe changes shape
        (recipe, foot.stations: fractions of its length from the back of the heel)."""
        src = s.src; mask = s.shoe_mask(side)
        X = src.P[mask].reshape(-1, 3); along = (X - o) @ d; lo, hi = float(along.min()), float(along.max())
        rings = []; prev = None
        for k, f in enumerate(P['stations']):
            c = src.cut(mask, o + (lo + f * (hi - lo)) * d, d, up, v, radius=P['reach'] * s.scale)
            if not c.ok: raise SystemExit(f'{src.key}: no cut of the shoe {side} at {f:.2f}')
            H = c.H; y, x = H[:, 0], H[:, 1]; b, t = float(y.min()), float(y.max())      # the cut's axes: (up, across)
            low = H[y <= b + 0.12 * (t - b) + 3.0]; sl, sr = low[low[:, 1].argmin()], low[low[:, 1].argmax()]
            # the three vertices over the sole: those of the outline that, with the two sole corners, enclose the
            # largest area (the pentagon closest to DR's outline: a ridge and two wall corners on a forefoot, the
            # corners of the box on a heel and its open upper). Chosen one by one (highest point, then the farthest
            # point of each side), a wall caved in or a corner of the heel was cut off.
            n_ = len(H); ir = int(np.argmin(np.abs(H - sr).sum(1))); il = int(np.argmin(np.abs(H - sl).sum(1)))
            way = lambda a_, b_: [(a_ + q) % n_ for q in range(1, (b_ - a_) % n_)]
            chain = max((way(ir, il), way(il, ir)[::-1]), key=lambda ch: (H[ch, 0].mean() if ch else -1e9))       # from the right corner over the top to the left one
            def area(P_):
                P_ = np.array(P_); return abs(float((P_[:, 0] * np.roll(P_[:, 1], -1) - np.roll(P_[:, 0], -1) * P_[:, 1]).sum())) / 2
            import itertools
            if len(chain) >= 3:
                a_, b_, c_ = max(itertools.combinations(chain, 3), key=lambda q: area([sr, H[q[0]], H[q[1]], H[q[2]], sl]))
                right, ridge, left = H[a_], H[b_], H[c_]
            else:
                ridge = H[y.argmax()]; right, left = (sr + ridge) / 2, (sl + ridge) / 2
            corner = lambda sole, is_left: left if is_left else right
            pts = [c.world(q) for q in (ridge, corner(sr, False), sr, sl, corner(sl, True))]
            ids = s.ring(f'foot{sx}.{k}', pts, (piece,), kind='foot', t=f, dr_girth=round(c.girth, 1), girth=round(SP.perimeter(np.array(pts)), 1),
                         centre=np.mean(pts, 0).tolist(), size=dict(width=round(float(np.ptp(x)), 1), bottom=round(b + o[1], 1), top=round(t + o[1], 1)))
            centre = np.array(s.rings[f'foot{sx}.{k}']['centre'])
            if prev is not None:
                # two triangles per side, not a quad: between two rings of different shapes (a box at the heel, a
                # house at the forefoot) a quad is twisted, the engine cuts it along a diagonal of its own and
                # throws away the half that then faces inwards (holes in the upper). The diagonal kept is the one
                # that leaves both halves facing out.
                mid_ = (prev[1] + centre) / 2
                def out_(tri):
                    P_ = [s.V[q]['p'] for q in tri]; n_ = np.cross(P_[1] - P_[0], P_[2] - P_[0]); l_ = np.linalg.norm(n_)
                    return float(n_ @ (np.mean(P_, 0) - mid_)) / l_ if l_ > 1e-6 else -1e9
                for i in range(5):
                    q = [prev[0][i], prev[0][(i + 1) % 5], ids[(i + 1) % 5], ids[i]]
                    ways = ([(q[0], q[1], q[2]), (q[0], q[2], q[3])], [(q[0], q[1], q[3]), (q[1], q[2], q[3])])
                    best = max(ways, key=lambda w: min(abs(out_(t_)) if out_(t_) > -1e8 else 0.0 for t_ in w) * (1 if (out_(w[0]) > 0) == (out_(w[1]) > 0) else -1))
                    for t_ in best: s.face(list(t_), mid_, flat=True)
            prev = (ids, centre); rings.append((ids, centre))
        mid = np.mean([c_ for _, c_ in rings], 0)
        s.cap(rings[0][0], mid); s.cap(rings[-1][0], mid)

    def whole(s):
        """The body without head and hands: trunk, shoulders, arms, legs, feet."""
        T = s.trunk()
        if (s.recipe.get('head') or {}).get('neck', {}).get('shoulder_top'): s.shoulder_top(T)
        for side in 'DG':
            s.limb('arm', side, attach=T['sockets'][side], inside=None)
            names = s.limb('leg', side, attach=T['crotch'][side])
            # the foot stops under the last ring of the shin, hem or not (a bare ankle welded to the foot, as TTT1
            # does for some fighters, is not written yet: the shin's end stays open over the foot)
            hem = s.rings[names[-1]]['v']
            s.foot(side, top=float(np.mean([s.V[i]['p'][1] for i in hem])), above=names[-1])
        s.open_ends = dict(neck=T['neck'])
        if s.recipe.get('head'): s.head(T)
        # an edge three polygons share is a band laid twice or twisted: the surface has no inside any more, and
        # turning its polygons one from the other leaves half a limb inside out
        import collections
        edges = collections.Counter(frozenset((f['v'][i], f['v'][(i + 1) % len(f['v'])])) for f in s.F if not f['free'] for i in range(len(f['v'])))
        bad = [e for e, c in edges.items() if c > 2]
        if bad: raise SystemExit(f"{s.src.key}: {len(bad)} edges shared by more than two polygons, first between " + ' and '.join(s.V[i]['ring'] for i in bad[0]))
        s.turned = s.orient()
        if (s.recipe.get('trunk') or {}).get('turn_quads'): s.turn_quads()
        if s.recipe.get('weld_fit'): s.weld_fit(s.recipe['weld_fit'])
        if (s.recipe.get('trunk') or {}).get('follow'): s.follow(s.recipe['trunk']['follow'])
        if (s.recipe.get('trunk') or {}).get('notch'): s.notch(s.recipe['trunk']['notch'])
        if s.recipe.get('inflate'): s.inflate(s.recipe['inflate'])
        if s.recipe.get('shoulder_weights'): s.shoulder_weights(s.recipe['shoulder_weights'])
        s.order(s.recipe.get('order', ()))
        return T

    def order(s, spec):
        """Steps of the drawing order given polygon by polygon (recipe key order): [piece of the head, or of the body
        (rules.py PIECES), x, y, z of the polygon's middle in the finished model, bias]. The engine orders a whole polygon by the depth of two of its
        corners: where two strips that share an edge fold over each other (the collar and the neck in the guard), no
        bias of a whole piece puts them right, and the few polygons that are drawn over their neighbours are moved
        one by one (found by trial: study tri_faces.py). A polygon is named by its middle, to the millimetre."""
        rank = {p: RU.DRAW.index(RU.PIECES[p][0][0]) for p in RU.PIECES}; body = {}
        for piece, *_ in spec:
            if piece not in s.head_pieces: body[piece] = [k for k, f in enumerate(s.F) if s.drawer(f, rank) == piece]
        for piece, x, y, z, bias in spec:
            best = min(body.get(piece) or s.head_pieces[piece], key=lambda k: float(np.linalg.norm(np.mean([s.V[i]['p'] for i in s.F[k]['v']], axis=0) - np.array([x, y, z]))))
            off = float(np.linalg.norm(np.mean([s.V[i]['p'] for i in s.F[best]['v']], axis=0) - np.array([x, y, z])))
            if off > 1.0: raise SystemExit(f'order: no polygon of the {piece} has its middle at ({x}, {y}, {z}) (the nearest is {off:.1f} mm away): the model changed, search the order again')
            s.F[best]['bias'] = int(bias)

    def laid(s):
        """The vertices' positions as the files are written: the built ones, or those moved by recipe key set_back
        (rules.py). Only here, after everything is measured and painted: the paint reads DR where the skin rests."""
        P = [np.asarray(v['p'], float) for v in s.V]; spec = s.recipe.get('set_back')
        if spec:
            move = np.asarray(spec['move'], float)
            for ring, share in spec['rings'].items():
                if ring not in s.rings: raise SystemExit(f'set_back: no ring {ring}')
                by = np.asarray(share, float) if isinstance(share, (list, tuple)) else float(share) * move
                for i in s.rings[ring]['v']: P[i] = P[i] + by * s.scale
        return P

    def shoulder_weights(s, spec):
        """The vertices of the top of the trunk follow the shoulder when DR's skin does. DR weighs the top of its trunk
        (the upper pectoral, the collarbone, the trapezius) on the bones of the shoulders: all of it over the
        shoulder, half of it nearer the middle. Rigid with the chest, that whole zone stayed behind when a stance
        raised the shoulders: the model came out a band of 2 to 3 cm smaller than DR carried by the same 18 bones,
        all round the top (Devil Jin's guard). Namco welds the collar of its heads to the shoulders for the same reason.
        spec: rings (names) ; full, half: the share of DR's weights on a shoulder's bones from which a vertex is the
        shoulder piece's own, or welded half chest and half shoulder. Read on DR's skin vertices near the built one.
        two: the polygons of the trunk from the chest ring up are drawn from both sides."""
        import corpus as C
        src = s.src; m = src.m; par = src.sk.par; full, half = float(spec.get('full', 0.75)), float(spec.get('half', 0.3))
        used = np.unique(src.T[np.isin(src.tpart, ('torso', 'shoulders', 'arm', 'head')) & (src.tblend == 0)]); Pd = m.V[used]
        arm = ('shoulders', 'arm', 'forearm', 'hands'); sh = np.zeros((len(used), 2))
        for a, i in enumerate(used):
            for k in range(8):
                j = int(m.J[i, k])
                if j >= 0 and m.W[i, k] > 0 and C.part_of(j, par) in arm:
                    sd = C.side_of(j, par)
                    if sd: sh[a, 0 if sd == 'D' else 1] += m.W[i, k]
        out = {}
        for ring in spec['rings']:
            for i in s.rings[ring]['v']:
                p = s.V[i]['p']; d = np.linalg.norm(Pd - p, axis=1); near = d <= max(25.0 * s.scale, float(d.min()) + 5.0)
                w = sh[near].mean(0); side = int(w[1] > w[0]); piece = ('shoulder_r', 'shoulder_l')[side]; x = float(w[side])
                # the two sides alike: the share read on the vertex's own side of the middle plane only
                if (p[0] > 0) != bool(side) or abs(p[0]) < 1.5: x = 0.0
                s.V[i]['pieces'] = (piece,) if x >= full else ('chest', piece) if x >= half else ('chest',)
                out.setdefault(ring, []).append(round(x, 2))
        if spec.get('two'):
            # their polygons fold over when a shoulder turns far from the chest (a twisted hold): drawn from both sides, no slit
            up = {f'trunk.{k}' for k in ('chest', 'armpit', 'pec', 'shoulder', 'neck')}
            for f in s.F:
                if not f['free'] and any(s.V[i]['ring'] in up for i in f['v']): f['two'] = True
        s.shoulder_shares = out
        return out

    def weld_fit(s, spec):
        """Lays the vertices of a welded ring where DR's skin is in a pose of the moveset, not where it rests.
        The engine's only weld is half and half: a welded vertex is the middle of where its two pieces carry it. When
        the two pieces turn away from each other that middle draws in towards the joint (by 1 - cos of half the angle:
        13 % at 60 degrees). DR's fighters are modelled standing straight and fight bent: Devil Jin's chest stands
        60 degrees from his pelvis in his guard (40 to 90 in most frames of his moveset), all of it at the one joint
        the 18 bones have there. A ring welded at the belly, right where DR's skin rests, then sat 25 mm inside DR's
        skin in the guard: the belly sunk in over the belt, as seen in game on 2026-11-24.
        spec: rings (names of welded rings) ; pose: which frame of the bench's selection (poses-<fighter>.json: 1 is
        the guard) ; share (1: all the way) ; parts: DR's parts the skin is read on ; mirror: left and right kept
        alike (the mean of the two) ; target: where the vertex should stand in that pose.
          'arc'   part of the way round the joint: where a piece turned by `turn` of the angle between the ring's
                  second piece and its first would carry it. turn 0.5: half way, what the weld loses is given back
                  and nothing else moves. Up to 1 (as the first piece carries it): a belly ring named (chest,
                  pelvis) then goes with the chest in that pose, fuller, while the waist ring under it stays the
                  pelvis's. The share of the turn is the fighter's own (how full its belly looks in its guard).
          'skin'  where DR's own skin carries it. Not for a trunk: with one bone for DR's spine the whole chest of
                  the 18 bones stands 80 to 100 mm from DR's in a guard (the skeleton's cost, the same for DR's own
                  mesh carried by them), and a ring laid on DR's skin leaves the pieces it joins.
        For each vertex: the point q of DR's rest skin nearest to it, where the target carries q in the pose (Q),
        where the weld would carry it (X) ; the vertex moves, at rest, by what brings X onto Q (the weld is a linear
        map of the rest position: solved exactly). Returns what it measured, in mm."""
        sys.path.insert(0, str(HERE.parent / 'modelbench'))
        import shared as SO, poses as PS
        import numeric as NU
        P = dict(RU.WELD_FIT_DEFAULTS); P.update(spec)
        SO.ensure(); rig = PS.Rig(s.src.key); src = s.src; m = src.m
        sel = PS.load(rig.M.iso[0])
        if sel is None: raise SystemExit(f'{src.key}: no frames selected for the bench (modelbench/poses.py select)')
        pose = sel['poses'][int(P['pose']) - 1]
        anim, root_yaw = rig.anim(pose['move']); S, W = rig.skin(anim, pose['frame'], root_yaw); R, T0 = rig.rows(W)
        R0, p0, off = rig.rest_frames(); C = rig.C
        Tw = {0: np.asarray(T0, float)}
        for r, par in PS.ROW_PARENT.items(): Tw[r] = Tw[par] + R[par] @ off[r]
        row_of = dict(zip(RU.PIECES, sorted(r for r in R0 if r)))                # piece -> animated row of the engine
        posed = rig.to_bench(m.posed(S))
        tri = src.T[np.isin(src.tpart, P['parts']) & (src.tblend == 0)]
        A, B, Cc = m.V[tri[:, 0]], m.V[tri[:, 1]], m.V[tri[:, 2]]

        def nearest(p):
            """(triangle, barycentric weights) of the point of the triangles nearest to p."""
            ab, ac, ap = B - A, Cc - A, p - A
            d1, d2 = (ab * ap).sum(1), (ac * ap).sum(1)
            bp = p - B; d3, d4 = (ab * bp).sum(1), (ac * bp).sum(1)
            cp = p - Cc; d5, d6 = (ab * cp).sum(1), (ac * cp).sum(1)
            va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2
            den = np.where(np.abs(va + vb + vc) < 1e-12, 1.0, va + vb + vc)
            v, w = vb / den, vc / den; u = 1 - v - w
            inside = (u >= 0) & (v >= 0) & (w >= 0)
            # on an edge or a corner: the nearest of the three edges' nearest points
            def seg(P0, P1):
                e = P1 - P0; t = np.clip(((p - P0) * e).sum(1) / np.maximum((e * e).sum(1), 1e-12), 0, 1); return t
            tab, tbc, tca = seg(A, B), seg(B, Cc), seg(Cc, A)
            cand = [np.stack([1 - tab, tab, np.zeros_like(tab)], 1), np.stack([np.zeros_like(tbc), 1 - tbc, tbc], 1), np.stack([tca, np.zeros_like(tca), 1 - tca], 1)]
            best = np.stack([u, v, w], 1); dist = np.where(inside, np.linalg.norm(u[:, None] * A + v[:, None] * B + w[:, None] * Cc - p, axis=1), np.inf)
            for bw in cand:
                d = np.linalg.norm(bw[:, :1] * A + bw[:, 1:2] * B + bw[:, 2:] * Cc - p, axis=1)
                take = d < dist; best = np.where(take[:, None], bw, best); dist = np.where(take, d, dist)
            k = int(dist.argmin()); return k, best[k], float(dist[k])

        moves, out = {}, {}
        for ring in P['rings']:
            for i in s.rings[ring]['v']:
                pieces = s.V[i]['pieces']
                if len(pieces) != 2: raise SystemExit(f'weld_fit: {ring} is not a welded ring')
                rows = [row_of[x] for x in pieces]; p = np.asarray(s.V[i]['p'], float)
                k, bw, gap = nearest(p); q = bw @ m.V[tri[k]]; Q = bw @ posed[tri[k]]
                M = sum(R[r] @ R0[r].T for r in rows) / 2
                X = sum(R[r] @ R0[r].T @ (C @ q - p0[r]) + Tw[r] for r in rows) / 2
                if P['target'] == 'arc':
                    # part of the way round the joint between the two pieces: the second piece turned towards the
                    # first by `turn` of the angle that separates them, about the joint (the pivot of the piece that
                    # hangs from the other ; two pieces hung from the same bone at the same place, as the chest and
                    # the pelvis, share it)
                    ra, rb = rows; child = ra if PS.ROW_PARENT.get(ra) == rb else rb
                    A_, B_ = R[ra] @ R0[ra].T, R[rb] @ R0[rb].T
                    part = NU.turn_share(A_ @ B_.T, float(P['turn'])) @ B_
                    Q = Tw[child] + part @ (C @ q - p0[child])
                moves[i] = C.T @ np.linalg.solve(M, Q - X) * float(P['share'])
        if P['mirror']:
            ids = list(moves); pos = np.array([s.V[i]['p'] for i in ids]); flip = np.array([-1.0, 1.0, 1.0]); sym = {}
            for a, i in enumerate(ids):
                d = np.linalg.norm(pos * flip - pos[a], axis=1); b = int(d.argmin())
                sym[i] = (moves[i] + moves[ids[b]] * flip) / 2 if d[b] < 1.5 else moves[i]
            moves = sym
        for ring in P['rings']:
            ds = [float(np.linalg.norm(moves[i])) for i in s.rings[ring]['v']]
            for i in s.rings[ring]['v']: s.V[i]['p'] = np.asarray(s.V[i]['p'], float) + moves[i]
            out[ring] = dict(pose=f"{pose['name']} {pose['frame']}", moved_mean=round(float(np.mean(ds)), 1), moved_most=round(max(ds), 1))
        s.weld_fitted = out
        return out

    def inflate(s, spec):
        """Brings the SURFACE of a zone to DR's skin, not its vertices. A flat face stretched between vertices laid on a
        round muscle passes under it (12 to 25 mm at the middle of the faces of Devil Jin's trapezius): in a stance
        the whole top of the body came out a band of 2 to 3 cm smaller than DR carried by the same 18 bones.
        spec: rings (prefixes of the names of the rings whose vertices may move), parts (DR's parts the skin is taken
        from), rounds, most (mm a vertex may move in all), reach (mm DR's skin is looked for from a face).
        Each round: for every face that holds a vertex of the zone, how far DR's skin is from the face's middle along
        its normal (outwards: the face is under the skin ; inwards: over it) ; each vertex of the zone moves along
        its own normal by the mean of its faces. Left and right stay mirror images. Returns what it measured."""
        src = s.src; P = dict(RU.INFLATE_DEFAULTS); P.update(spec)
        H = dict(RU.HEAD_DEFAULTS); H.update(s.recipe.get('head') or {}); s.head_masks(H)
        own = ~s.trunk_skin & np.isin(src.tpart, ('head',))
        mask = np.isin(src.tpart, P['parts']) & (src.tblend == 0) & ~s.head_leave & ~s.head_locks & ~own
        for cf in s.cuffs.values(): mask &= ~cf['garment']
        zone = [i for i, v in enumerate(s.V) if v['ring'].startswith(tuple(P['rings']))]
        zs = set(zone); faces = [k for k, f in enumerate(s.F) if not f['free'] and zs & set(f['v'])]
        X0 = {i: s.V[i]['p'].copy() for i in zone}
        # mirror pairs, by position
        pos = np.array([s.V[i]['p'] for i in zone]); pair = {}
        for a, i in enumerate(zone):
            d = np.linalg.norm(pos * np.array([-1.0, 1.0, 1.0]) - pos[a], axis=1); b = int(d.argmin())
            pair[i] = zone[b] if d[b] < 1.5 else None
        def gaps():
            out = {}
            for k in faces:
                Q = np.array([s.V[i]['p'] for i in s.F[k]['v']]); c = Q.mean(0)
                n = np.cross(Q[1] - Q[0], Q[2] - Q[0]) if len(Q) == 3 else np.cross(Q[2] - Q[0], Q[3] - Q[1])
                ln = float(np.linalg.norm(n))
                if ln < 1e-6: continue
                n = n / ln; a = s.skin_out(mask, c, n); b = s.skin_out(mask, c, -n)
                a = a if a is not None and a <= P['reach'] else None; b = b if b is not None and b <= P['reach'] else None
                out[k] = 0.0 if a is None and b is None else a if b is None or (a is not None and a <= b) else -b
            return out
        first = gaps(); log = []
        for _ in range(int(P['rounds'])):
            g = gaps(); N = s.normals(); move = {}
            for i in zone:
                ks = [k for k in faces if i in s.F[k]['v'] and k in g]
                if ks: move[i] = float(np.mean([g[k] for k in ks])) * P['step']
            for i, d in move.items():
                p = s.V[i]['p'] + N[i] * d; off = p - X0[i]; ln = float(np.linalg.norm(off))
                if ln > P['most']: p = X0[i] + off * (P['most'] / ln)
                s.V[i]['p'] = p
            for i in zone:                                # mirrored again
                j = pair[i]
                if j is None or j < i: continue
                if j == i: s.V[i]['p'][0] = 0.0 if abs(X0[i][0]) < 1.5 else s.V[i]['p'][0]; continue
                q = (s.V[i]['p'] + s.V[j]['p'] * np.array([-1.0, 1.0, 1.0])) / 2; s.V[i]['p'] = q; s.V[j]['p'] = q * np.array([-1.0, 1.0, 1.0])
        last = gaps()
        A = np.array([first[k] for k in first]); Bv = np.array([last[k] for k in last])
        moved = {}
        for i in zone: moved.setdefault(s.V[i]['ring'], []).append(float(np.linalg.norm(s.V[i]['p'] - X0[i])))
        s.inflated = dict(faces=len(faces), vertices=len(zone), before=dict(mean=round(float(A.mean()), 1), under_10=int((A > 10).sum()), worst=round(float(A.max()), 1)),
                          after=dict(mean=round(float(Bv.mean()), 1), under_10=int((Bv > 10).sum()), worst=round(float(Bv.max()), 1)),
                          moved={r: [round(float(np.mean(v)), 1), round(float(max(v)), 1)] for r, v in moved.items()})
        return s.inflated

    # ---- head
    def head_masks(s, P):
        """Masks of DR's triangles for the head: (skin: the opaque skin of the head, the neck and what DR hangs from
        them down to the shoulders ; solid: the same with the opaque cap of hair, which stands for the skull)."""
        src = s.src; names = src.M.mif(2)['groups']
        gname = np.array([names[src.m.objects[o]['group']]['name'].lower() for o in src.tobj])
        has = lambda words: np.array([any(w in g for w in words) for g in gname])
        s.head_leave = has(P['leave']); hair = has(P['shell']) & (src.tpart == 'head')
        # the cap proper: the objects of the hair's base whose image has no clear texel. The others are layers of
        # locks drawn on it with cut-out texels (their triangles reach well beyond what they show)
        shell = np.zeros(len(gname), bool)
        for o in np.unique(src.tobj[hair]):
            g = src.M.gidx(src.m.objects[int(o)]['tag'], 0)
            if g is not None and (src.M.image(g)[..., 3] < 96).mean() < 0.01: shell |= src.tobj == o
        s.head_painted = np.isin(src.tobj, P['painted'])
        s.head_locks = hair & ~shell
        skin = np.isin(src.tpart, ('head', 'torso', 'shoulders')) & (src.tblend == 0) & ~s.head_leave & ~hair
        # the skin of the trunk alone: not the head's own objects (seen from above, a jaw hangs over the throat)
        own = np.zeros(len(gname), bool)
        for o in np.unique(src.tobj[skin]):
            if (src.tpart[src.tobj == o] == 'head').mean() > 0.5: own |= src.tobj == o
        s.trunk_skin = skin & ~own
        s.head_shell = hair & (src.tblend == 0); s.head_gname = gname
        return skin, skin | (hair & (src.tblend == 0))

    def head(s, T):
        """The head, piece by piece (rules.py, HEAD_DEFAULTS), each piece built as Namco builds it in TTT1 (as
        measured in a study of TTT1's heads). The pieces the recipe lists are built ; the
        others are still to come and the head stays open where they will join."""
        P = dict(RU.HEAD_DEFAULTS); P.update(s.recipe['head'])
        skin, solid = s.head_masks(P); s.head_solid = solid; s.head_skin = skin
        n0 = len(s.F); s.head_pieces = {}
        if P.get('neck'): s.neck(T, P)
        if P.get('mask'): s.mask(P)
        if P.get('split'): s.split_bent(float(P['split']))
        if P.get('hair'): s.hair(P)
        if P.get('fringe') is not None: s.fringe(P)
        if P.get('horns') is not None: s.horns(P)
        s.head_faces = list(range(n0, len(s.F)))

    def hair(s, P):
        """The hair, as Namco builds it in TTT1 (rules H1 to H5 of the study, and Devil's hair polygon by polygon:
        hair_devil.py): a volume of large flat polygons that closes the head, its spikes whole polygons, and a few
        fins whose points are painted with clear texels. On DR's own shape:
          - the cap: rings of vertices on DR's cap of hair with its spikes smoothed away (the middle crossing of a small
            cone of rays about each direction), from the edge of DR's hair (the lowest ray that still meets it, turn by
            turn about the head) up to the top ;
          - the spikes: DR models its large spikes in its cap. Each one that stands out enough is taken as it is: its
            tip and the triangles of DR's cap about it, their feet sunk a little into the built cap ;
          - the fins: DR's ribbons of small spikes, cut along their length, read on DR's own image (charts.hair)."""
        H = dict(RU.HAIR_DEFAULTS); H.update(P['hair']); src = s.src; C = np.array(H['centre'], float); lift = float(H['lift']) * s.scale
        shell = s.head_shell & (src.tpart == 'head'); Tr = src.P[shell]
        if not len(Tr): raise SystemExit(f'{src.key}: no cap of hair (dr_body recipe, head.shell)')
        if H['thin']: return s.thin_hair(H, C)
        def caster(Tq):
            """Rays from the centre against triangles: direction -> (distance, weights u and v, crossed) per triangle."""
            e1 = Tq[:, 1] - Tq[:, 0]; e2 = Tq[:, 2] - Tq[:, 0]
            def cast(d):
                if not len(Tq): return np.zeros(0), np.zeros(0), np.zeros(0), np.zeros(0, bool)
                h = np.cross(d, e2); a = (e1 * h).sum(1); ok = np.abs(a) > 1e-9; f = 1.0 / np.where(ok, a, 1.0)
                sv = C - Tq[:, 0]; u = f * (sv * h).sum(1); q = np.cross(sv, e1); v = f * (q @ d); tt = f * (e2 * q).sum(1)
                return tt, u, v, ok & (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6) & (tt > 1e-6)
            return cast
        # DR's ribbons of small spikes stand off its cap: where their image is opaque they are part of the volume of the
        # hair (seen from any side, that is where DR's hair ends). `over`: the ribbons, their place on DR's images.
        rib = np.nonzero(np.array([any(w in g for w in H['over']) and '_rv' not in g for g in s.head_gname]) & (src.tpart == 'head'))[0]
        rimg = [src.M.image(src.M.gidx(src.m.objects[int(src.tobj[k])]['tag'], 0)) for k in rib]
        ruv = [src.m.UV[src.T[k]] * np.array([im.shape[1], im.shape[0]], float) for k, im in zip(rib, rimg)]
        cast_shell = caster(Tr); cast_skin = caster(src.P[s.head_skin & (src.tpart == 'head')]); cast_rib = caster(src.P[rib])
        def far(d):
            """The farthest crossing of DR's cap of hair on the ray from the centre, or None."""
            tt, _, _, ok = cast_shell(d); return float(tt[ok].max()) if ok.any() else None
        def far_skin(d):
            tt, _, _, ok = cast_skin(d); return float(tt[ok].max()) if ok.any() else None
        def far_ribbon(d):
            """The farthest crossing of a ribbon where its image is opaque, or None."""
            tt, u, v, ok = cast_rib(d); best = None
            for k in np.nonzero(ok)[0]:
                q = (1 - u[k] - v[k]) * ruv[k][0] + u[k] * ruv[k][1] + v[k] * ruv[k][2]; im = rimg[k]
                if im[int(np.clip(q[1], 0, im.shape[0] - 1)), int(math.floor(q[0])) % im.shape[1], 3] >= H['fade'] and (best is None or tt[k] > best): best = float(tt[k])
            return best
        def outer(d):
            """Where DR's hair ends on the ray: its cap, or a ribbon beyond it."""
            both = [x for x in (far(d), far_ribbon(d)) if x is not None]; return max(both) if both else None
        def dire(az, el):
            a, e = math.radians(az), math.radians(el); return np.array([math.sin(a) * math.cos(e), math.sin(e), math.cos(a) * math.cos(e)])
        def smooth(az, el):
            """A point of the volume of DR's hair without its spikes: the middle one of the ends of the hair on a cone
            of rays about the direction."""
            d = dire(az, el); u = np.cross(d, np.array([0.0, 1.0, 0.0]) if abs(d[1]) < 0.95 else np.array([0.0, 0.0, 1.0])); u /= np.linalg.norm(u); v = np.cross(d, u)
            k = math.tan(math.radians(H['cone'])); ts = [outer(d)]
            for j in range(12):
                x = d + k * (math.cos(j * math.pi / 6) * u + math.sin(j * math.pi / 6) * v); ts.append(outer(x / np.linalg.norm(x)))
            ts = [x for x in ts if x is not None]
            if not ts: raise SystemExit(f'hair: nothing of DR\'s cap towards {az} degrees from the front, {el} above the level')
            return C + d * (float(np.median(ts)) + lift + H['swell'] * s.scale)
        # the edge of the hair, turn by turn: the lowest ray on which the cap shows. On the forehead DR's cap goes on
        # under the skin for a while: it shows from where it stands clear of the skin (taken at its lowest crossing,
        # the edge came 20 mm down the forehead, over the marks DR shows there).
        def shows(d):
            a = far(d); b = far_skin(d); return a is not None and (b is None or a > b + H['clear'] * s.scale)
        # A turn given with a height ([degrees from the front, degrees above the level]) is a point of DR's skin the hair
        # is brought down to, where DR's own hair leaves the head bare and nothing else closes it (behind the lobe of an
        # ear: Namco's hair comes down behind the ears to the neck).
        low = []; rim_az = []; on_skin = set()
        for item in H['rim']:
            if isinstance(item, (list, tuple)): rim_az.append(item[0]); low.append(float(item[1])); on_skin.add(item[0]); continue
            els = [el for el in np.arange(-85.0, 75.0, 0.5) if shows(dire(item, el))]
            if not els: raise SystemExit(f'hair: DR has no hair {item} degrees from the front')
            rim_az.append(item); low.append(float(min(els)) + H['margin'])
        lowf = lambda az: float(np.interp(abs(az), rim_az, low)); top_el = 90.0
        rings = [[(az, lo) for az, lo in zip(rim_az, low)]]
        # the edge stands clear of the head built so far (the mask, the forehead, the sides but the ears): a flat edge
        # between two points of a round forehead passes under it
        built = []
        for name in ('mask', 'front', 'side'):
            for k in s.head_pieces.get(name, ()):
                Q = [np.array(s.V[i]['p'], float) for i in s.F[k]['v']]
                if max(abs(q[0]) for q in Q) > H['ear_from'] * s.scale: continue
                built += [(Q[0], Q[1], Q[2])] + ([(Q[0], Q[2], Q[3])] if len(Q) == 4 else [])
        cast_built = caster(np.array(built).reshape(-1, 3, 3))
        def far_built(d):
            tt, _, _, ok = cast_built(d); return float(tt[ok].max()) if ok.any() else None
        over_ = H['over_built'] * s.scale; rimp = []
        for az, el in rings[0]:
            d = dire(az, el); t = far_skin(d) if az in on_skin else far(d)
            if t is None: raise SystemExit(f'hair: nothing of DR {az} degrees from the front, {el} above the level')
            tb = far_built(d); rimp.append([d, max(t + lift, tb + over_ if tb is not None else 0.0)])
        for _ in range(3):
            for a_, b_ in zip(rimp[:-1], rimp[1:]):
                m = (a_[0] * a_[1] + b_[0] * b_[1]) / 2; lm = float(np.linalg.norm(m)); tb = far_built(m / lm)
                if tb is not None and lm < tb + over_: lack = min(tb + over_ - lm, 12.0 * s.scale); a_[1] += lack; b_[1] += lack
        for r in H['rings']:                                       # f: one share for the ring, or one per vertex
            fs = r['f'] if isinstance(r['f'], (list, tuple)) else [r['f']] * len(r['az'])
            rings.append([(az, lowf(az) + f_ * (top_el - lowf(az))) for az, f_ in zip(r['az'], fs)])
        rings.append([(az, el) for az, el in H['top']])
        # DR's ribbons of small spikes, leaf by leaf. Most ribbons are fans of leaves: each leaf a quad that shows the
        # whole width of DR's image (a comb of painted points, tips on the clear rows) ; one is a strip that lengthens
        # the spikes of the cap with tips that fade out. `hair_leaves`: every leaf, in DR's order, for the choice of
        # the fins (study: hair_choice.py) ; a leaf: its triangles, where DR reads its image, the image.
        s.hair_leaves = {}
        for name in H['ribbons']:
            m = np.array([name in g and '_rv' not in g for g in s.head_gname]) & (src.tpart == 'head'); idx = np.nonzero(m)[0]
            if not len(idx): raise SystemExit(f"hair: DR has no object named {name}")
            g_ = src.M.gidx(src.m.objects[int(src.tobj[idx[0]])]['tag'], 0); im_ = src.M.image(g_); W_, H_ = im_.shape[1], im_.shape[0]
            U = src.m.UV[src.T[idx]] * np.array([W_, H_], float); U[..., 0] -= math.floor(U[..., 0].min() / W_ + 1e-6) * W_; Pq = src.P[idx]
            fan = bool((np.minimum(np.abs(U[..., 0] - U[..., 0].min()), np.abs(U[..., 0] - U[..., 0].max())) <= 0.7).all()); leaves = []; k_ = 0
            while k_ < len(idx):
                pair = fan and k_ + 1 < len(idx) and len({tuple(np.round(p)) for p in Pq[k_]} & {tuple(np.round(p)) for p in Pq[k_ + 1]}) == 2
                leaves.append(dict(P=Pq[k_:k_ + (2 if pair else 1)].copy(), uv=U[k_:k_ + (2 if pair else 1)].copy(), image=int(g_))); k_ += 2 if pair else 1
            s.hair_leaves[name] = dict(fan=fan, image=int(g_), leaves=leaves)
        def fades(name, p, level=None):
            """Where a ribbon that leaves the point p stops being opaque: (the point, how far) along its edge that runs
            most nearly straight on from the centre through p ; None when no ribbon leaves p that way."""
            best = None
            for lf in s.hair_leaves[name]['leaves']:
                im_ = src.M.image(lf['image']); H_, W_ = im_.shape[:2]
                for tr, uv in zip(lf['P'], lf['uv']):
                    j = [i for i in range(3) if np.linalg.norm(tr[i] - p) <= 1.5]
                    if not j: continue
                    for i in range(3):
                        if i == j[0]: continue
                        d0 = tr[i] - tr[j[0]]; out_ = (p - C) / np.linalg.norm(p - C)
                        if np.linalg.norm(d0) < 15.0 * s.scale or (d0 / np.linalg.norm(d0)) @ out_ < math.cos(math.radians(H['tip_cone'])): continue
                        share = 0.0
                        for f_ in np.linspace(0.0, 1.0, 33):
                            q = uv[j[0]] + f_ * (uv[i] - uv[j[0]])
                            if im_[int(np.clip(q[1], 0, H_ - 1)), int(q[0]) % W_, 3] < (H['fade'] if level is None else level): break
                            share = float(f_)
                        cand = (tr[j[0]] + share * d0, share * float(np.linalg.norm(d0)))
                        if best is None or cand[1] > best[1]: best = cand
            return best
        # DR's own points: the vertices of its cap farther from the centre than all their neighbours, by enough ; each
        # with the place where it ends once DR's ribbon has lengthened it
        key = lambda p: tuple(np.round(p).astype(int)); nb = {}
        for tr in Tr:
            ks = [key(p) for p in tr]
            for x in ks: nb.setdefault(x, set()).update(y for y in ks if y != x)
        rad = lambda k_: float(np.linalg.norm(np.array(k_, float) - C)); points = []
        for k_, around in sorted(nb.items(), key=lambda kv: -rad(kv[0])):
            if k_[0] < 0 or not all(rad(k_) > rad(x) for x in around): continue
            out_ = rad(k_) - float(np.mean([rad(x) for x in around]))
            if out_ < H['spike_from'] * s.scale: continue
            tip = np.array(k_, float); longer = [x for x in (fades(n_, tip, H['tip_fade']) for n_ in H['lengthen']) if x is not None]; info = dict(tip=list(k_), stands_out=round(out_, 1), neighbours=len(around))
            if longer: tip = max(longer, key=lambda x: x[1])[0]; info['lengthened'] = round(max(x[1] for x in longer), 1)
            points.append((k_, tip, info))
        s.hair_tips = [x[2] for x in points]
        # Wedges (recipe key wedges): as Namco builds Devil's hair, the volume itself runs out to the points. DR's own
        # points become vertices of the cap: each one a solid wedge as wide as the polygons about it, where the same
        # point taken with DR's few triangles about it was a folded leaf on a dome. Two points side by side across the
        # middle of the head keep the hollow DR has between them (a vertex on DR's cap, in the middle plane). A leaf of
        # a ribbon that stands off the cap stays a fin: made a wedge, the leaf over each ear squared the top of the head.
        W = dict(RU.WEDGE_DEFAULTS, **H['wedges']) if H['wedges'] is not None else None; special = []
        angle = lambda a, b: math.degrees(math.acos(float(np.clip(a @ b, -1.0, 1.0))))
        MIR = np.array([-1.0, 1.0, 1.0]); where = lambda d: (round(abs(math.degrees(math.atan2(d[0], d[2]))), 1), round(math.degrees(math.asin(d[1])), 1))
        if W:
            tufts = []; hollows = []
            for k_, tip, info in points:
                d = tip - C; rr = float(np.linalg.norm(d)); d = d / rr; mid = k_[0] == 0
                if mid: d = np.array([0.0, d[1], d[2]]); d /= np.linalg.norm(d)
                tufts.append(dict(d=d, r=rr + lift, mid=mid, stands_out=info['stands_out'], az=where(d)[0], el=where(d)[1], kind='tuft'))
            # the crest: along the middle plane, where DR's hair (its opaque ribbons included) ends farther out than
            # before and after, a point in the middle of the head. A vertex there has no mirror: half the cost of a
            # pair, and it cannot square the head. Without them the two large points stood alone, like ears.
            crest = []
            if W['crest']:
                th = np.arange(-60.0, 240.0, 1.0)                    # along the plane: 0 straight back, 90 up, 180 straight ahead
                def at(t, side=0.0):
                    a = math.radians(t); d = np.array([math.sin(math.radians(side)), math.sin(a), -math.cos(a)]); return d / np.linalg.norm(d)
                rr_ = np.array([max((outer(at(t, sd)) or 0.0) for sd in (-3.0, 0.0, 3.0)) for t in th])
                for i, t in enumerate(th):
                    el = t if t <= 90 else 180.0 - t; az = 180.0 if t <= 90 else 0.0
                    if rr_[i] <= 0 or el < lowf(az) + W['above'] or el > 86.0 or rr_[i] < rr_[max(0, i - 10):i + 11].max(): continue
                    about = rr_[max(0, i - 20):i + 21]; out_ = float(rr_[i] - np.median(about[about > 0])); d = at(t)
                    if out_ < W['crest'] * s.scale or any(min(angle(d, y['d']), angle(d, y['d'] * MIR)) < W['near'] for y in tufts + crest): continue
                    crest.append(dict(d=d, r=float(rr_[i]) + lift, mid=True, kind='crest', stands_out=round(out_, 1), az=az, el=el))
            for t in tufts:
                if t['mid'] or math.degrees(math.asin(abs(t['d'][0]))) >= W['twin']: continue
                d = np.array([0.0, t['d'][1], t['d'][2]]); d /= np.linalg.norm(d)
                if any(angle(d, x['d']) < W['near'] for x in tufts + crest + hollows if x['mid']): continue
                rr = far(d) or outer(d)
                if rr: hollows.append(dict(d=d, r=rr + lift, mid=True, kind='hollow', az=where(d)[0], el=where(d)[1]))
            # the feet of DR's points: the vertices DR joins each point to, where they lie on the outside of its cap
            # (the others are the fold of the point, inside). Between two points they are the notch that parts them:
            # without them one flat polygon ran from one point to the next.
            feet = []
            for k_, tip, info in (points if W['feet'] else []):
                for x in sorted(nb[k_]):
                    p = np.array([abs(x[0]), x[1], x[2]], float); d = p - C; rr = float(np.linalg.norm(d)); d /= rr
                    if (far(d) or 0.0) > rr + W['inner'] * s.scale: continue
                    mid = math.degrees(math.asin(abs(d[0]))) < W['snap']
                    if mid: d = np.array([0.0, d[1], d[2]]); d /= np.linalg.norm(d)
                    if any(min(angle(d, y['d']), angle(d, y['d'] * MIR)) < W['near'] for y in tufts + crest + hollows + feet): continue
                    feet.append(dict(d=d, r=rr + lift, mid=mid, kind='foot', az=where(d)[0], el=where(d)[1]))
            special = tufts + crest + hollows + feet
        uvs = {}; ids = {}
        def uv_of(p):
            d = np.array(p, float) - C; az = abs(math.degrees(math.atan2(d[0], d[2]))); el = math.degrees(math.atan2(d[1], math.hypot(d[0], d[2])))
            if math.hypot(d[0], d[2]) < 1e-6: az = 90.0             # straight over the centre: the middle of the tile's top
            lo = lowf(az)
            return (az / 180.0, 1.0 - min(max((el - lo) / max(top_el - lo, 1e-6), 0.0), 1.0))
        for n_, r in enumerate(rings):
            P_ = []; keys = []
            for j_, (az, el) in enumerate(r):
                if n_ == 0: p = C + rimp[j_][0] * rimp[j_][1]
                else:
                    # a vertex of a ring gives way to a tuft or a hollow that stands next to it
                    if any(min(angle(dire(az, el), x['d']), angle(dire(az, el), x['d'] * MIR)) < W['near'] for x in special): continue
                    p = smooth(az, el)
                on = az in (0, 180); p = np.array([0.0 if on else p[0], p[1], p[2]])
                P_.append(p); keys.append((n_, az, 1))
                if not on: P_.append(p * np.array([-1.0, 1.0, 1.0])); keys.append((n_, az, -1))
            if not P_: continue
            got = s.ring('head.hair.rim' if n_ == 0 else f'head.hair.{n_}', np.array(P_), ('head',), kind='hair', girth=0.0, dr_girth=0.0, centre=C.tolist(), y=round(float(np.mean([p[1] for p in P_])), 1))
            for k, i in zip(keys, got): ids[k] = i
        get = lambda n_, az, side: ids[(n_, az, 1 if az in (0, 180) else side)]
        k0 = len(s.F)
        if W:
            # the cap with its wedges: every vertex is seen from the centre in its own direction, and the polygons are
            # those that leave no vertex inside the circle through their corners (the hull of the directions), cut at the
            # edge of the hair. Four vertices that mirror each other two by two make one flat four-sided polygon.
            import numeric as NU
            P_ = []
            for x in special: P_ += [C + x['d'] * x['r']] + ([] if x['mid'] else [C + x['d'] * MIR * x['r']])
            tip_ids = s.ring('head.hair.tuft', np.array(P_), ('head',), kind='hair', girth=0.0, dr_girth=0.0, centre=C.tolist(), y=round(float(np.mean([p[1] for p in P_])), 1)) if P_ else []
            kinds = [x['kind'] for x in special for _ in ((0,) if x['mid'] else (0, 1))]; s.hair_kind = dict(zip(tip_ids, kinds))
            vid = sorted(set(ids.values()) | set(tip_ids)); Pv = np.array([s.V[i]['p'] for i in vid], float); Dv = Pv - C; Dv /= np.linalg.norm(Dv, axis=1)[:, None]
            mirror = {}
            for a_, p in enumerate(Pv):
                b_ = int(np.linalg.norm(Pv - p * MIR, axis=1).argmin())
                if np.linalg.norm(Pv[b_] - p * MIR) > 1e-6: raise SystemExit('hair: a vertex of the cap has no mirror')
                mirror[a_] = b_
            kept = []
            for t in NU.convex_hull(Dv):
                c = Dv[t].sum(0); c /= np.linalg.norm(c)
                if math.degrees(math.asin(c[1])) > lowf(abs(math.degrees(math.atan2(c[0], c[2])))) + 0.01: kept.append(tuple(sorted(int(x) for x in t)))
            used = {}
            for t in kept:
                for e in ((t[0], t[1]), (t[1], t[2]), (t[0], t[2])): used[e] = used.get(e, 0) + 1
            rim_v = [vid.index(ids[(0, az, 1)]) for az in rim_az] + [vid.index(ids[(0, az, -1)]) for az in rim_az[::-1] if az not in (0, 180)]
            rim_e = {tuple(sorted((a_, b_))) for a_, b_ in zip(rim_v, rim_v[1:] + rim_v[:1])}
            bad = [e for e in rim_e if used.get(e, 0) != 1] + [e for e, n_ in used.items() if e not in rim_e and n_ != 2]
            if bad or len({x for t in kept for x in t}) != len(vid):
                raise SystemExit('hair: the cap does not close on its edge (edges %s)' % [[np.round(Pv[x]).tolist() for x in e] for e in bad[:4]])
            whole = {frozenset(t) for t in kept}; lone = [t for t in kept if frozenset(mirror[x] for x in t) not in whole]; polys = [list(t) for t in kept if t not in lone]
            while lone:
                t = lone.pop()
                for u_ in lone:
                    sh = set(t) & set(u_); un = set(t) | set(u_)
                    if len(sh) == 2 and {mirror[x] for x in un} == un:
                        a_, c_ = sorted(sh); polys.append([a_, (set(t) - sh).pop(), c_, (set(u_) - sh).pop()]); lone.remove(u_); break
                else: raise SystemExit('hair: the cap does not come out the same on both sides')
            for f_ in polys: n0 = len(s.F); s.face([vid[x] for x in f_], C, flat=True, bias=H['bias']); s.F[n0]['free'] = True
        for n_ in range(len(rings) - 1 if not W else 0):
            lows, highs = rings[n_], rings[n_ + 1]
            for side in (1, -1):
                i = j = 0
                while i < len(lows) - 1 or j < len(highs) - 1:
                    if j >= len(highs) - 1 or (i < len(lows) - 1 and lows[i + 1][0] <= highs[j + 1][0]): tri = [get(n_, lows[i][0], side), get(n_, lows[i + 1][0], side), get(n_ + 1, highs[j][0], side)]; i += 1
                    else: tri = [get(n_, lows[i][0], side), get(n_ + 1, highs[j + 1][0], side), get(n_ + 1, highs[j][0], side)]; j += 1
                    if len(set(tri)) == 3: n0 = len(s.F); s.face(tri, C, flat=True, bias=H['bias']); s.F[n0]['free'] = True
        cap = list(range(k0, len(s.F)))
        # the foot of a spike and the root of a fin go into the built cap: on DR's own cap they floated over its flat
        # polygons, which pass under DR's round one
        capT = []
        for k in cap: Q = [np.array(s.V[i]['p'], float) for i in s.F[k]['v']]; capT += [(Q[0], Q[1], Q[2])] + ([(Q[0], Q[2], Q[3])] if len(Q) == 4 else [])
        cast_cap = caster(np.array(capT).reshape(-1, 3, 3))
        def tuck(p):
            d = np.array(p, float) - C; ld = float(np.linalg.norm(d)); tt, _, _, ok = cast_cap(d / ld)
            return C + d / ld * (float(tt[ok].max()) - H['tuck'] * s.scale) if ok.any() and ld > float(tt[ok].max()) - H['tuck'] * s.scale else np.array(p, float)
        spikes = []
        for k_, tip0, _ in ([] if W else points):                  # with wedges, DR's points are vertices of the cap itself
            mid = k_[0] == 0
            for side in ((1,) if mid else (1, -1)):
                M = np.array([side, 1.0, 1.0]); tip = (tip0 + (tip0 - C) / np.linalg.norm(tip0 - C) * lift) * M; made = {}
                def foot(p):
                    kk = key(p)
                    if kk not in made:
                        # the foot of a spike: DR's own, sunk a little, and never over the built cap
                        q = np.array(p, float); q = tuck(q + (q - C) / np.linalg.norm(q - C) * (H['swell'] - H['sink']) * s.scale) * M
                        made[kk] = s.ring('head.hair.spike', np.array([q]), ('head',), kind='hair', girth=0.0, dr_girth=0.0, centre=C.tolist(), y=round(float(q[1]), 1))[0]
                    return made[kk]
                ti = s.ring('head.hair.spike', np.array([tip]), ('head',), kind='hair', girth=0.0, dr_girth=0.0, centre=C.tolist(), y=round(float(tip[1]), 1))[0]
                for tr in Tr:
                    ks = [key(p) for p in tr]
                    if k_ not in ks: continue
                    others = [p for p, kk in zip(tr, ks) if kk != k_]
                    if len(others) != 2: continue
                    # DR's spikes are leaves folded in two, open underneath: drawn from both sides
                    n0 = len(s.F); s.face([ti, foot(others[0]), foot(others[1])], C, flat=True, two=True, bias=H['bias']); s.F[n0]['free'] = True; spikes.append(n0)
        # the fins: the leaves of DR the recipe names (ribbon, number), each as DR draws it, from both sides, and its
        # mirror. Each vertex is one of DR's and keeps the place DR gives it on the image.
        fins = []; s.hair_fin_uv = {}; s.hair_fin_image = {}
        for name, n_ in H['fins']:
            lf = s.hair_leaves[name]['leaves'][n_]
            for side in (1, -1):
                M = np.array([side, 1.0, 1.0]); made = {}
                rooty = 0.5 * float(lf['uv'][..., 1].max())             # down DR's image a leaf goes from its tips to its root
                def corner(p, root):
                    kk = tuple(np.round(p).astype(int))
                    if kk not in made: made[kk] = s.ring('head.hair.fin', np.array([(tuck(p) if root else np.array(p, float)) * M]), ('head',), kind='hair', girth=0.0, dr_girth=0.0, centre=C.tolist(), y=round(float(p[1]), 1))[0]
                    return made[kk]
                for tr, uv in zip(lf['P'], lf['uv']):
                    v = [corner(p, u_[1] >= rooty) for p, u_ in zip(tr, uv)]; at = {i_: (float(u_[0]), float(u_[1])) for i_, u_ in zip(v, uv)}
                    n0 = len(s.F); s.face(v, C, flat=True, two=True, bias=H['bias']); s.F[n0]['free'] = True; fins.append(n0)
                    s.hair_fin_uv[n0] = [at[i_] for i_ in s.F[n0]['v']]; s.hair_fin_image[n0] = lf['image']
        s.head_pieces['hair'] = cap + spikes + fins; s.hair_fins = fins; s.hair_cap = cap; s.hair_spikes = spikes; s.hair_strands = H['strands']
        s.hair_uv = {i: uv_of(s.V[i]['p']) for k in cap + spikes for i in s.F[k]['v']}
        s.hair_info = dict(centre=C.tolist(), edge=[[az, round(lo, 1)] for az, lo in zip(rim_az, low)], cap=len(cap), spikes=len(spikes), fins=len(fins), tips=s.hair_tips,
                           wedges=[dict(kind=x['kind'], az=x['az'], el=x['el'], r=round(x['r'], 1), stands_out=x.get('stands_out')) for x in special])

    def split_bent(s, angle):
        """The quads of the face that are bent by more than `angle` degrees, made the two triangles the engine draws
        (recipe key head.split): it keeps or drops a whole quad on three of its corners, so a bent one leaves with the
        half that still faces the camera, and the face is open there when it is seen edge on (between the nose and the
        cheek). Same triangles, each kept or dropped on its own."""
        P_ = lambda i: np.asarray(s.V[i]['p'], float)
        def way(a, b, c): n = np.cross(P_(b) - P_(a), P_(c) - P_(a)); return n / max(float(np.linalg.norm(n)), 1e-9)
        s.split_faces = []
        for piece in ('mask', 'front', 'side', 'joint'):
            faces = s.head_pieces.get(piece)
            for k in list(faces or ()):
                v = s.F[k]['v']
                if len(v) != 4 or way(v[0], v[1], v[3]) @ way(v[1], v[2], v[3]) >= math.cos(math.radians(angle)): continue
                uv = getattr(s, 'mask_uv', {}).get(k)
                if uv: s.mask_uv[len(s.F)] = [uv[1], uv[2], uv[3]]; s.mask_uv[k] = [uv[0], uv[1], uv[3]]
                s.F.append(dict(s.F[k], v=[v[1], v[2], v[3]])); s.F[k]['v'] = [v[0], v[1], v[3]]; s.split_faces.append(k)
                for other in ('mask', 'front', 'side', 'joint'):
                    if k in s.head_pieces.get(other, ()): s.head_pieces[other] = list(s.head_pieces[other]) + [len(s.F) - 1]

    def thin_hair(s, H, C):
        """The hair on DR's own cap, thinned (recipe key head.hair.thin): a cap that lies flat, its locks drawn along the
        way it is combed. DR's cap loses its edges one at a time, the one that moves its surface, its outline and the
        limit between its images the least first, until so many triangles are left: every corner left is one of DR's
        and still reads DR's image where DR reads it. One half, laid again as its mirror image."""
        src = s.src; T_ = H['thin']; sc = s.scale; tob = np.asarray(src.tobj); size = {}; V = []; F = []
        def vid(p):
            for k, w in enumerate(V):
                if np.linalg.norm(w - p) < 1.0: return k
            V.append(np.array(p, float)); return len(V) - 1
        out_ = np.array(H['without'], float).reshape(-1, 3)
        for k in np.nonzero(s.head_shell & (src.tpart == 'head') & (src.P[..., 0].max(1) < 1.0))[0]:
            o = int(tob[k])
            if len(out_) and (np.linalg.norm(src.P[k][:, None] * np.array([-1.0, 1.0, 1.0]) - out_[None], axis=2) < 4.0).any(): continue
            if o not in size: size[o] = src.M.image(src.M.gidx(src.m.objects[o]['tag'], 0)).shape[1::-1]
            ids = [vid(p) for p in src.P[k]]
            if len(set(ids)) == 3: F.append((o, ids, [(src.m.UV[i] * np.array(size[o], float)) for i in src.T[k]]))
        V = np.array(V); normal = lambda I: np.cross(V[I[1]] - V[I[0]], V[I[2]] - V[I[0]]); mid = lambda i: abs(V[i][0]) < 1.0
        def edges(F):
            E = {}
            for f, (o, I, U) in enumerate(F):
                for a in range(3): E.setdefault(tuple(sorted((I[a], I[(a + 1) % 3]))), []).append(f)
            return E
        Q = np.zeros((len(V), 4, 4)); E = edges(F); rim = lambda e, f: len(f) == 1 and not (mid(e[0]) and mid(e[1]))
        for o, I, U in F:
            n = normal(I); a = np.linalg.norm(n); n = n / max(a, 1e-9); q = np.append(n, -n @ V[I[0]])
            for i in I: Q[i] += np.outer(q, q) * a / 2
        for e, f in E.items():
            if rim(e, f) or len({F[k][0] for k in f}) == 2:
                d = V[e[1]] - V[e[0]]; m = np.cross(d, normal(F[f[0]][1])); m /= max(np.linalg.norm(m), 1e-9); q = np.append(m, -m @ V[e[0]])
                for i in e: Q[i] += np.outer(q, q) * (d @ d) * (1.0 if len(f) == 1 else 0.25)
        edge = {i for e, f in E.items() if rim(e, f) for i in e}
        def drop(F, u, v, both):
            """The cap once its vertex u has gone to v, or None when that would open it, fold it or mix two images."""
            if (mid(u) and not mid(v)) or (u in edge and not (v in edge and len(both) == 1)): return None
            read = {}; G = []
            for f in both: o, I, U = F[f]; read.setdefault(o, []).append((U[I.index(u)], U[I.index(v)]))
            for o, I, U in F:
                if u in I and v in I: continue
                if u not in I: G.append((o, I, U)); continue
                a = I.index(u); at = [w for z, w in read.get(o, ()) if np.abs(z - U[a]).sum() < 1.5]
                if not at: return None
                J = list(I); J[a] = v; W = list(U); W[a] = at[0]; n0, n1 = normal(I), normal(J)
                if n0 @ n1 < 0.3 * np.linalg.norm(n0) * np.linalg.norm(n1) or np.linalg.norm(n1) < 40.0 * sc * sc: return None
                G.append((o, J, W))
            return G
        while len(F) * 2 > T_:
            E = edges(F); cost = sorted((float(np.append(V[v], 1) @ Q[u] @ np.append(V[v], 1)), u, v, tuple(f)) for e, f in E.items() for u, v in (e, e[::-1]))
            for _, u, v, both in cost:
                G = drop(F, u, v, both)
                if G is not None: break
            else: raise SystemExit(f'hair: DR\'s cap cannot be thinned under {len(F) * 2} triangles')
            Q[v] += Q[u]; F = G
        # the edge over the head built so far goes down onto it: a built forehead is flatter than DR's, an edge left on
        # DR's skin stood out from it like a visor
        built = []
        for name in ('mask', 'front', 'side'):
            for k in s.head_pieces.get(name, ()):
                q = [np.array(s.V[i]['p'], float) for i in s.F[k]['v']]
                if max(abs(p[0]) for p in q) <= H['ear_from'] * sc: built += [(q[0], q[1], q[2])] + ([(q[0], q[2], q[3])] if len(q) == 4 else [])
        built = np.array(built).reshape(-1, 3, 3); e1, e2 = built[:, 1] - built[:, 0], built[:, 2] - built[:, 0]
        def seat(p):
            d = p * np.array([-1.0, 1.0, 1.0]) - C; r = float(np.linalg.norm(d)); d = d / r; h = np.cross(d, e2); a = (e1 * h).sum(1); ok = np.abs(a) > 1e-9; f = 1.0 / np.where(ok, a, 1.0)
            sv = C - built[:, 0]; u = f * (sv * h).sum(1); q = np.cross(sv, e1); v = f * (q @ d); t = f * (e2 * q).sum(1); ok &= (u >= -0.02) & (v >= -0.02) & (u + v <= 1.02) & (t > 0)
            r = float(t[ok].max()) + H['over_built'] * sc if ok.any() else r + H['lift'] * sc
            return (C + d * r) * np.array([-1.0, 1.0, 1.0])
        edge = {i for e, f in edges(F).items() if rim(e, f) for i in e}; used = sorted({i for _, I, _ in F for i in I}); at = {}; X = []
        for i in used:
            near = [np.array(b_, float) for a_, b_ in H['at'] if np.linalg.norm(np.array(a_, float) * np.array([-1.0, 1.0, 1.0]) - V[i]) < 4.0]
            p = near[0] * np.array([-1.0, 1.0, 1.0]) if near else seat(V[i]) if i in edge and V[i][2] > H['seat_from'] * sc else C + (V[i] - C) * (1.0 + H['lift'] * sc / max(np.linalg.norm(V[i] - C), 1e-9))
            if mid(i): p[0] = 0.0
            for side in ((1,) if mid(i) else (1, -1)): at[(i, side)] = len(X); X.append(p * np.array([side, 1.0, 1.0]))
        ids = s.ring('head.hair.cap', np.array(X), ('head',), kind='hair', girth=0.0, dr_girth=0.0, centre=C.tolist(), y=round(float(np.mean([p[1] for p in X])), 1))
        num = lambda i, side: ids[at[(i, 1 if mid(i) else side)]]; cap = []; s.hair_read = {}
        for o, I, U in F:
            for side in (1, -1):
                v = [num(i, side) for i in I]; n0 = len(s.F); s.face(v, C, flat=True, bias=H['bias']); s.F[n0]['free'] = True; cap.append(n0)
                here = dict(zip(v, U)); s.hair_read[n0] = (int(src.M.gidx(src.m.objects[o]['tag'], 0)), [tuple(float(x) for x in here[i]) for i in s.F[n0]['v']])
        # the notches of the hairline (key notch: three or four points of DR's edge each, x to the left): where DR's cap leaves the
        # temple bare farther back than the built forehead goes, a polygon of skin between the corners of the cap, baked
        # from all DR shows there
        notch = []
        for tri in H['notch']:
            I = [min(used, key=lambda i: np.linalg.norm(V[i] - np.array(p, float) * np.array([-1.0, 1.0, 1.0]))) for p in tri]
            for side in (1, -1): n0 = len(s.F); s.face([num(i, side) for i in I], C, flat=True, bias=H['bias']); s.F[n0]['free'] = True; notch.append(n0)
        plain = []
        for o in H['plain']:
            # locks DR lays over its cap, taken as they are, its own triangles drawn from both sides
            tris = np.nonzero(tob == o)[0]; key = {}; g = int(src.M.gidx(src.m.objects[o]['tag'], 0)); size[o] = src.M.image(g).shape[1::-1]; X = []
            for k in tris:
                for p in src.P[k]:
                    q = tuple(np.round(p * 2).astype(int))
                    if q not in key: key[q] = len(X); X.append(C + (p - C) * (1.0 + H['lift'] * sc / max(np.linalg.norm(p - C), 1e-9)))
            pid = s.ring(f'head.hair.plain{o}', np.array(X), ('head',), kind='hair', girth=0.0, dr_girth=0.0, centre=C.tolist(), y=round(float(np.mean([p[1] for p in X])), 1))
            for k in tris:
                v = [pid[key[tuple(np.round(p * 2).astype(int))]] for p in src.P[k]]
                if len(set(v)) < 3: continue
                n0 = len(s.F); s.face(v, C, flat=True, two=True, bias=H['plain_bias']); s.F[n0]['free'] = True; plain.append(n0)
                here = dict(zip(v, [src.m.UV[i] * np.array(size[o], float) for i in src.T[k]])); s.hair_read[n0] = (g, [tuple(float(x) for x in here[i]) for i in s.F[n0]['v']])
        s.hair_cut = bool(H['cutout'])
        s.head_pieces['hair'] = cap + plain + notch; s.hair_notch = notch; s.hair_cap = cap; s.hair_fins = []; s.hair_spikes = []; s.hair_strands = None; s.hair_patch = [tuple(int(x) for x in q) for q in H['patch']]; s.hair_uv = {}; s.hair_fin_uv = {}; s.hair_fin_image = {}
        s.hair_info = dict(centre=C.tolist(), edge=[], cap=len(cap), spikes=0, fins=0, tips=[], wedges=[], corners=len(used))

    def fringe(s, P):
        """The fringe, as Namco builds Jin's in TTT1 (rules F1 to F4 of the head study): ribbons of flat
        quads that hang in front of the forehead, their thin locks painted (clear texels), welded to nothing, the root
        in the hair. On DR's own shape:
          - each ribbon of DR's fringe is walked from one end to the other by its rungs (the edges two triangles that
            follow each other share): the middle of a rung, its width, the row of DR's image it reads ;
          - the ribbon starts where it leaves the built hair (the row `from_row` of the image, or higher up if the
            built hair stands lower than DR's there) and stops at the last row of the image that still shows something ;
          - between the two, its middle line is followed by straight quads within `tolerance` mm ;
          - each quad reads DR's image where DR reads it (charts.fringe), and is drawn from both sides as DR draws its
            ribbons (an upper and an under object of the same triangles)."""
        F = dict(RU.FRINGE_DEFAULTS); F.update(P['fringe']); src = s.src; tol = float(F['tolerance']) * s.scale
        named = np.isin(np.asarray(src.tobj), list(F['objects'])) if F['objects'] else np.array([F['object'] in g for g in s.head_gname])
        idx = np.nonzero(named & (src.tpart == 'head'))[0]
        if not len(idx): raise SystemExit(f"fringe: DR has no object named {F['object']}")
        g = int(src.M.gidx(src.m.objects[int(src.tobj[idx[0]])]['tag'], 0)); im = src.M.image(g); Hh, Ww = im.shape[:2]
        last = float(np.nonzero((im[..., 3] >= F['fade']).any(1))[0].max())
        Pq = src.P[idx]; UV = src.m.UV[src.T[idx]] * np.array([Ww, Hh], float)
        key = lambda p: tuple(np.round(p * 2).astype(int)); K = [[key(p) for p in tr] for tr in Pq]; edges = {}
        for i, ks in enumerate(K):
            for a, b in ((0, 1), (1, 2), (0, 2)): edges.setdefault(frozenset((ks[a], ks[b])), []).append((i, a, b))
        nb = {i: [] for i in range(len(Pq))}
        for lst in edges.values():
            if len(lst) == 2: (i, a, b), (j, c, d) = lst; nb[i].append((j, a, b)); nb[j].append((i, c, d))
        seen = set(); ribbons = []
        for start in sorted(range(len(Pq)), key=lambda i: (len(nb[i]), i)):
            if start in seen or len(nb[start]) > 1: continue
            chain = [start]; seen.add(start); rungs = []
            while True:
                nxt = [(j, a, b) for j, a, b in nb[chain[-1]] if j not in seen]
                if not nxt: break
                j, a, b = nxt[0]; i = chain[-1]; rungs.append((Pq[i][a], Pq[i][b], UV[i][a], UV[i][b])); chain.append(j); seen.add(j)
            if F['whole']:
                rows_ = {}; chain = [start]
                for i in chain: chain += [j for j, _, _ in nb[i] if j not in chain]
                seen.update(chain)
                for i in chain:
                    for a, b in ((0, 1), (1, 2), (0, 2)):
                        if abs(UV[i][a][1] - UV[i][b][1]) < 0.6: rows_.setdefault(int(round((UV[i][a][1] + UV[i][b][1]) / 2)), []).extend([(Pq[i][a], UV[i][a]), (Pq[i][b], UV[i][b])])
                ends = [(min(q, key=lambda e: e[1][0]), max(q, key=lambda e: e[1][0])) for _, q in sorted(rows_.items())]
                rungs = [(l_[0], r_[0], l_[1], r_[1]) for l_, r_ in ends]
            if len(rungs) >= 2: ribbons.append(rungs)
        def path(rungs):
            """The ribbon by the row of the image: row -> (middle, vector across from the low columns to the high ones,
            column at each edge). A rung that lies askew on the image (the diagonal of a quad) gives a middle only."""
            row = lambda r: (r[2][1] + r[3][1]) / 2; rg = sorted(rungs, key=row); V = np.array([row(r) for r in rg]); Mi = np.array([(r[0] + r[1]) / 2 for r in rg])
            st = [r for r in rg if abs(r[2][1] - r[3][1]) < 0.6] or rg; Vs = np.array([row(r) for r in st])
            Hs = np.array([(r[1] - r[0]) * (1.0 if r[3][0] > r[2][0] else -1.0) for r in st]); Ul = np.array([min(r[2][0], r[3][0]) for r in st]); Ur = np.array([max(r[2][0], r[3][0]) for r in st])
            at = lambda v: (np.array([np.interp(v, V, Mi[:, k]) for k in range(3)]), np.array([np.interp(v, Vs, Hs[:, k]) for k in range(3)]), float(np.interp(v, Vs, Ul)), float(np.interp(v, Vs, Ur)))
            return at, float(V.min()), float(V.max())
        # inside the built hair: nearer the centre of the head than the cap, on the ray from that centre
        C = np.array(s.hair_info['centre'], float) if hasattr(s, 'hair_info') else np.array(s.rings['head.mask']['centre'], float); capT = []
        for k in getattr(s, 'hair_cap', ()):
            Q = [np.array(s.V[i]['p'], float) for i in s.F[k]['v']]; capT += [(Q[0], Q[1], Q[2])] + ([(Q[0], Q[2], Q[3])] if len(Q) == 4 else [])
        capT = np.array(capT).reshape(-1, 3, 3)
        def in_hair(p):
            if not len(capT): return True
            d = np.array(p, float) - C; ld = float(np.linalg.norm(d)); d = d / ld; e1 = capT[:, 1] - capT[:, 0]; e2 = capT[:, 2] - capT[:, 0]
            h = np.cross(d, e2); a = (e1 * h).sum(1); ok = np.abs(a) > 1e-9; f = 1.0 / np.where(ok, a, 1.0); sv = C - capT[:, 0]; u = f * (sv * h).sum(1); q = np.cross(sv, e1); v = f * (q @ d); tt = f * (e2 * q).sum(1)
            ok &= (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6) & (tt > 1e-6)
            return bool(ok.any()) and ld <= float(tt[ok].max()) - F['tuck'] * s.scale
        def straight(pts):
            """The points of a line kept so that straight segments between them stay within the tolerance of it."""
            keep = [0, len(pts) - 1]
            def rec(a, b):
                if b <= a + 1: return
                d = pts[b] - pts[a]; L = float(np.linalg.norm(d)); far = [float(np.linalg.norm(np.cross(pts[i] - pts[a], d))) / max(L, 1e-9) for i in range(a + 1, b)]; i = int(np.argmax(far))
                if far[i] > tol: keep.append(a + 1 + i); rec(a, a + 1 + i); rec(a + 1 + i, b)
            rec(0, len(pts) - 1); return sorted(keep)
        faces = []; s.fringe_uv = {}; s.fringe_image = g; info = []; plan = []
        def laid(vs, E, rows):
            """The corners of a strip of quads that bends at the given rows, and what is left between the strip and DR
            (mm2, summed over the rows). The corners are not on DR's ribbon at those rows (straight quads between points
            of a curve all pass on the inside of its bends: the painted locks, 5 to 10 mm wide, then sat beside DR's),
            but where the strip's two edges lie nearest DR's two edges, row for row (least squares)."""
            hat = np.array([[max(0.0, 1.0 - abs(v - r) / (rows[i + 1] - r if v >= r and i + 1 < len(rows) else r - rows[i - 1] if i else 1.0)) for i, r in enumerate(rows)] for v in vs])
            X = {k: np.linalg.lstsq(hat, E[k], rcond=None)[0] for k in E}; return X, float(sum(((hat @ X[k] - E[k]) ** 2).sum() for k in E))
        for n, rungs in enumerate(sorted(ribbons, key=lambda rg: (-round(float(np.mean([(r[0][2] + r[1][2]) / 2 for r in rg])), 1), round(float(np.mean([(r[0][0] + r[1][0]) / 2 for r in rg])), 1)))):
            at, v0, v1 = path(rungs); a = max(float(F['from_row']), v0); b = min(last + 1.0, v1)       # to the lower edge of the last row that shows
            # a short ribbon that ends where the others leave the hair is their common root (two thin locks of the
            # middle hang from one): built whole, or they would start in the air in front of the forehead
            root = bool(F['roots']) and v1 < float(F['from_row']) + 0.5
            if root: a = v0
            if n in F['skip'] or b - a < F['least']: info.append(dict(ribbon=n, built=False, rows=[round(v0, 1), round(v1, 1)])); continue
            both = lambda v: all(in_hair(at(v)[0] + k * at(v)[1] / 2) for k in (-1.0, 1.0))
            while a - 0.5 >= v0 and not both(a): a -= 0.5
            vs = np.append(np.arange(a, b - 0.25, 1.0), b); mid = np.array([at(v)[0] for v in vs])
            # a root is one quad: it is 2 to 3 cm long, mostly in the hair. With a count of quads asked for (`quads`), every
            # ribbon starts as one quad and the count is shared out below ; else the tolerance says where a ribbon bends
            rows = [float(vs[0]), float(vs[-1])] if root or (F['quads'] and F['share']) else [float(vs[i]) for i in straight(mid)]
            E = {k: np.array([at(v)[0] + k * at(v)[1] / 2 for v in vs]) for k in (-1.0, 1.0)}
            # a ribbon in two quads: the row where it bends is the one that leaves the least between the quads and DR
            if F['fit'] and len(rows) == 3 and len(vs) > 6: rows = min(([rows[0], float(v), rows[2]] for v in vs[2:-2]), key=lambda r: laid(vs, E, r)[1])
            plan.append(dict(n=n, at=at, vs=vs, mid=mid, E=E, rows=rows, root=root))
        # `quads`: so many quads in all. Past what the tolerance asks for, each quad more goes to the ribbon, and to
        # the row of it, that brings the strips nearest DR's ribbons.
        while F['quads'] and sum(len(p['rows']) - 1 for p in plan) < int(F['quads']):
            best = None
            for p in plan:
                if p['root']: continue
                now = laid(p['vs'], p['E'], p['rows'])[1]
                for v in p['vs'][1:-1]:
                    if min(abs(float(v) - r) for r in p['rows']) < 2.0: continue
                    rows = sorted(p['rows'] + [float(v)]); gain = now - laid(p['vs'], p['E'], rows)[1]
                    if best is None or gain > best[0]: best = (gain, p, rows)
            if best is None: break
            best[1]['rows'] = best[2]
        for p in plan:
            n, at, vs, mid, rows = p['n'], p['at'], p['vs'], p['mid'], p['rows']; P_ = []; uv = []; left = None
            if F['fit']: X, left = laid(vs, p['E'], rows); Le, Ri = X[-1.0], X[1.0]
            else: Le, Ri = (np.array([at(r)[0] + k * at(r)[1] / 2 for r in rows]) for k in (-1.0, 1.0))
            for i, v in enumerate(rows): ul, ur = at(v)[2:]; P_ += [Le[i], Ri[i]]; uv += [(ul, v), (ur, v)]
            ids = s.ring(f'head.fringe.{n}', np.array(P_), ('head',), kind='fringe', girth=0.0, dr_girth=0.0, centre=C.tolist(), y=round(float(np.mean([q[1] for q in P_])), 1)); where = dict(zip(ids, uv))
            for k in range(len(rows) - 1):
                n0 = len(s.F); s.face([ids[2 * k], ids[2 * k + 1], ids[2 * k + 3], ids[2 * k + 2]], C, flat=True, two=True, bias=F['bias']); s.F[n0]['free'] = True
                faces.append(n0); s.fringe_uv[n0] = [where[i] for i in s.F[n0]['v']]
            info.append(dict(ribbon=n, built=True, rows=[round(r, 1) for r in rows], quads=len(rows) - 1, width=[round(float(np.linalg.norm(at(v)[1])), 1) for v in rows],
                             length=round(float(sum(np.linalg.norm(mid[i + 1] - mid[i]) for i in range(len(mid) - 1))), 1), side='left' if mid[:, 0].mean() > 15 else 'right' if mid[:, 0].mean() < -15 else 'middle',
                             off=round(math.sqrt(left / (2 * len(vs))), 1) if left is not None else None))
        s.head_pieces['fringe'] = faces; s.fringe_info = dict(image=g, last_row=last, ribbons=sorted(info, key=lambda r: r['ribbon'])); s.fringe_soft = F['soft']; s.fringe_root = F['root']

    def horns(s, P):
        """The horns, as Namco builds Devil's in TTT1 (rules C1 to C3 of the head study): a closed tube of
        16 to 17 flat triangles each, its root in the hair, welded to nothing, the two reading one small image. DR's own
        horns are already that: 16 triangles on 11 vertices each, rigid with the head. They are taken as they are:
        DR's vertices (one for all the triangles that meet at a point), DR's triangles turned as DR turns them, and
        for each corner the place DR reads on its image (charts.horns)."""
        H = dict(RU.HORN_DEFAULTS); H.update(P['horns']); src = s.src
        idx = np.nonzero(np.array([H['object'] in g for g in s.head_gname]) & (src.tpart == 'head'))[0]
        if not len(idx): raise SystemExit(f"horns: DR has no object named {H['object']}")
        g = int(src.M.gidx(src.m.objects[int(src.tobj[idx[0]])]['tag'], 0)); im = src.M.image(g); Hh, Ww = im.shape[:2]
        Pq = src.P[idx]; UV = src.m.UV[src.T[idx]] * np.array([Ww, Hh], float)
        key = lambda p: tuple(np.round(p * 10).astype(int)); num = {}; pts = []
        for tr in Pq:
            for p in tr:
                if key(p) not in num: num[key(p)] = len(pts); pts.append(np.array(p, float))
        ids = s.ring('head.horns', np.array(pts), ('head',), kind='horns', girth=0.0, dr_girth=0.0, centre=np.mean(pts, 0).tolist(), y=round(float(np.mean([p[1] for p in pts])), 1))
        # which way DR turns its triangles: the volume its horns enclose, counted with its own turn (each horn is a tube
        # closed but at its root: what the root leaves open is small beside the whole)
        out_ = 1.0 if sum(float(tr[0] @ np.cross(tr[1], tr[2])) for tr in Pq - Pq.reshape(-1, 3).mean(0)) > 0 else -1.0
        # the root of a horn: the vertices of its open end (the edges only one triangle has). The triangles that touch
        # them come out of the hair ; the engine orders a whole polygon by two of its corners, and one that starts in
        # the hair and ends 10 cm off the head is put behind the hair it stands on: they have a bias of their own.
        edges = {}
        for tr in Pq:
            ks = [num[key(p)] for p in tr]
            for a_, b_ in ((0, 1), (1, 2), (0, 2)): e = frozenset((ks[a_], ks[b_])); edges[e] = edges.get(e, 0) + 1
        root = {i for e, n_ in edges.items() if n_ == 1 for i in e}
        faces = []; s.horn_uv = {}; s.horn_image = g
        for tr, uv in zip(Pq, UV):
            v = [ids[num[key(p)]] for p in tr]; n = np.cross(tr[1] - tr[0], tr[2] - tr[0]) * out_; c = tr.mean(0)
            if len(set(v)) < 3 or np.linalg.norm(n) < 1e-9: continue
            at_root = any(num[key(p)] in root for p in tr)
            n0 = len(s.F); s.face(v, c - n / np.linalg.norm(n), flat=bool(H['flat']), bias=H['root_bias'] if at_root and H['root_bias'] is not None else H['bias']); s.F[n0]['free'] = True
            where = dict(zip(v, [(float(q[0]), float(q[1])) for q in uv])); faces.append(n0); s.horn_uv[n0] = [where[i] for i in s.F[n0]['v']]
        s.head_pieces['horns'] = faces; s.horn_info = dict(image=g, vertices=len(pts), triangles=len(faces), dr_triangles=int(len(idx)))

    def shoulder_top(s, T):
        """The trunk's last ring is level, at the height of the shoulder joints ; DR's trapezius and the top of its
        shoulders stand above it (40 to 50 mm at the wall the trunk stops at, on Devil Jin). Each vertex of that ring
        goes up to DR's skin (the top of its surface over the vertex, seen from above), never down, `shoulder_top`
        mm at most. Done before the arms are built: the shoulder sockets use these vertices."""
        P = dict(RU.HEAD_DEFAULTS); P.update(s.recipe['head']); N = dict(RU.NECK_DEFAULTS); N.update(P['neck'])
        s.head_masks(P); skin = s.trunk_skin; ids = s.rings['trunk.shoulder']['v']; n = len(ids); most = float(N['shoulder_top']); lift = []
        for i in ids:
            p = s.V[i]['p']; t = s.skin_out(skin, np.array([p[0], p[1] + 400.0, p[2]]), np.array([0.0, -1.0, 0.0]))
            near = math.hypot(p[0], p[2] - N['weld'][1]) <= N['reach'] * s.scale        # under the neck itself: the neck's own skin stands over it
            lift.append(0.0 if t is None or near else float(np.clip(400.0 - t, 0.0, most)))
        for k in range(1, (n + 1) // 2): lift[k] = lift[n - k] = (lift[k] + lift[n - k]) / 2
        for i, h in zip(ids, lift): s.V[i]['p'] = s.V[i]['p'] + np.array([0.0, h, 0.0])
        s.rings['trunk.shoulder']['lifted'] = [round(h, 1) for h in lift]
        if N['crest']:
            top = [k for k in range(1, (n + 1) // 2) if lift[k] > 0]
            if top: s.on_crest(ids, max(top, key=lambda k: s.V[ids[k]]['p'][0]), float(N['crest']))

    def on_crest(s, ids, k, most):
        """Vertex k of a ring laid on DR's trapezius, and its mirror, slide forward or back to its crest, `most` mm at most: on
        the skin but on either side of the crest, two neighbours draw a line that passes under it, a hollow between neck
        and shoulder on a slender body."""
        best = None
        for m in (k, len(ids) - k):
            p = s.V[ids[m]]['p']; row = []
            for dz in np.arange(-most, most + 0.1, 2.0):
                t = s.skin_out(s.trunk_skin, np.array([p[0], p[1] + 400.0, p[2] + dz]), np.array([0.0, -1.0, 0.0])); row.append(-np.inf if t is None else p[1] + 400.0 - t)
            best = np.array(row) if best is None else (best + np.array(row)) / 2
        i = int(best.argmax()); dz = float(np.arange(-most, most + 0.1, 2.0)[i])
        if not np.isfinite(best[i]): return
        for m in (k, len(ids) - k): p = s.V[ids[m]]['p']; s.V[ids[m]]['p'] = np.array([p[0], max(p[1], float(best[i])), p[2] + dz])

    def nearest_on(s, mask, p):
        """The point of DR's triangles `mask` nearest to p."""
        Tr = s.src.P[mask]; a = Tr[:, 0]; ab = Tr[:, 1] - a; ac = Tr[:, 2] - a; ap = p - a
        d1 = (ab * ap).sum(1); d2 = (ac * ap).sum(1); d00 = (ab * ab).sum(1); d01 = (ab * ac).sum(1); d11 = (ac * ac).sum(1)
        den = np.maximum(d00 * d11 - d01 * d01, 1e-12); v = (d11 * d1 - d01 * d2) / den; w = (d00 * d2 - d01 * d1) / den
        # clamped to the triangle: the three edges, then the inside
        best = None
        def seg(o, e, ee):
            t = np.clip(((p - o) * e).sum(1) / np.maximum(ee, 1e-12), 0, 1); return o + t[:, None] * e
        cands = [seg(a, ab, d00), seg(a, ac, d11), seg(Tr[:, 1], Tr[:, 2] - Tr[:, 1], ((Tr[:, 2] - Tr[:, 1]) ** 2).sum(1))]
        inside = (v >= 0) & (w >= 0) & (v + w <= 1); q_in = a + v[:, None] * ab + w[:, None] * ac
        Q = np.stack(cands, 1); dist = np.linalg.norm(Q - p, axis=2); k = dist.argmin(1); q = Q[np.arange(len(Q)), k]
        q = np.where(inside[:, None], q_in, q); dd = np.linalg.norm(q - p, axis=1); i = int(dd.argmin())
        return q[i], float(dd[i])

    def mask(s, P):
        """The mask of the face, as Namco builds it in TTT1 (rules M1 to M12 of the head study): the grid of
        a mask of the arcade game (mask_donor.py: same polygons, same neighbours) laid on DR's face. Each vertex is
        carried by the computed landmarks (height: piecewise between the chin, the mouth, the tip of the nose, the
        eyes and the top ; across: the ratio of the eye spacings ; depth: the tips of the two noses brought
        together), then put on DR's skin at the nearest point (the two faces are the same head: the carried vertex
        is already a few millimetres from it). Left and right mirror each other."""
        import json
        Mk = dict(RU.MASK_DEFAULTS); Mk.update(P['mask']); src = s.src
        f = SP.DATA / 'donors' / f"mask-{Mk['donor']}.json"
        if not f.exists(): raise SystemExit(f'no mask grid {f}: python tools/psp/dr_body/mask_donor.py {Mk["donor"]}')
        d = json.loads(f.read_text(encoding='utf-8')); L = d['landmarks']; E = L['eyes']
        if not E: raise SystemExit(f'{f}: the donor has no computed eyes')
        # DR's face: the head's own skin, its largest object (not the eyeballs behind the lids, not the ears)
        own = s.head_skin & ~s.trunk_skin; objs, cnt = np.unique(src.tobj[own], return_counts=True)
        objs_face = objs[cnt.argmax()]; face = own & (src.tobj == objs_face); s.mask_face = face; s.mask_own = own
        Vf = src.P[face].reshape(-1, 3); mid = Vf[(np.abs(Vf[:, 0]) < 8.0) & (Vf[:, 2] > Mk['nose'][1] - 60.0)]
        chin_y = float(mid[:, 1].min())
        k_top = (Mk['eyes_y'] - Mk['nose'][0]) / (E['z'] - L['nose_tip'][2])
        # the donor's mouth: the line where its lips meet, read on its image (donor_mouth_z). The landmark its file
        # carries is the shadow under the lower lip, 5 rows of the image lower: DR's mouth was painted that much too low.
        mz = E['mouth_z'] if Mk['donor_mouth_z'] is None else Mk['donor_mouth_z']
        zs = [L['chin'][2], mz, L['nose_tip'][2], E['z'], L['top']]
        ys = [chin_y, Mk['mouth_y'], Mk['nose'][0], Mk['eyes_y'], Mk['eyes_y'] + (L['top'] - E['z']) * k_top]
        if Mk['under_nose']:                                   # (donor height, DR height) of the underside of the nose
            zs.insert(2, Mk['under_nose'][0]); ys.insert(2, Mk['under_nose'][1])
        def height(z):
            if z <= zs[0]: return ys[0] + (z - zs[0]) * (ys[1] - ys[0]) / (zs[1] - zs[0])
            if z >= zs[-1]: return ys[-1] + (z - zs[-1]) * k_top
            return float(np.interp(z, zs, ys))
        kx = Mk['eye_spacing'] / E['spacing']; dz = Mk['nose'][1] - L['nose_tip'][0]
        skin = s.head_skin
        # resize: DR's features brought to the size the donor's image gives them (a mouth as thick, an eye as large).
        # Each entry [u, v, du, dv] says: the texel (u, v) of the donor's image shows what the texel (u + du, v + dv)
        # would show without it. Between the entries the shift fades (3 texels) ; a vertex takes the shift of its texel.
        tex_of = {}
        for p in d['polygons']:
            for i, t in zip(p['v'], p['uv']): tex_of.setdefault(i, t)
        W = np.array(Mk['resize'], float).reshape(-1, 4); mm_u, mm_v = Mk['resize_mm']
        def shift(i):
            if i not in tex_of: return 0.0, 0.0
            r2 = ((W[:, :2] - np.array(tex_of[i], float)) ** 2).sum(1); w = np.exp(-r2 / (2 * 3.0 ** 2)); k = w.sum() + 0.12 if len(W) else 1.0
            su, sv = float((w * W[:, 2]).sum() / k), float((w * W[:, 3]).sum() / k)
            # magnify [u, v, across, down, sigma]: what is around the texel (u, v) shown that many times larger, the
            # effect fading over sigma texels (an eye of 3 rows made the 4.5 rows the donor's eye has)
            for u0, v0, mu, mv, sg in Mk['magnify']:
                du, dv = tex_of[i][0] - u0, tex_of[i][1] - v0; f = math.exp(-(du * du + dv * dv) / (2 * sg * sg))
                su -= (1 - 1 / mu) * du * f; sv -= (1 - 1 / mv) * dv * f
            return su, sv
        pts = []; off = []
        FD = d.get('front') if Mk['front'] else None; nm = len(d['vertices'])
        for n_, (x, y, z) in enumerate(list(d['vertices']) + (list(FD['vertices']) if FD else [])):
            g = np.array([y * kx, height(z), x + dz])
            su, sv = shift(n_) if n_ < nm else (0.0, 0.0)       # across the image u grows towards the middle plane, v goes down
            if abs(g[0]) > 1e-6: g[0] = math.copysign(max(abs(g[0]) - su * mm_u, 0.0), g[0])
            g[1] -= sv * mm_v
            under = z < L['chin'][2] + 12.0 and x < L['nose_tip'][0] - 30.0          # under the jaw: the skin there may be the trunk's
            q, dist = s.nearest_on(skin if under else face, g)
            straight = False
            if not under:
                # straight back onto the skin where the face looks forward: the height and the distance from the middle
                # plane the landmarks gave stay exact. The nearest point slid along the skin (the mouth read its paint
                # 1.9 texel from where the arcade image has its mouth, the eye 1.1).
                # (the head's own objects, the eyes with the skin: behind an eye the skin is the bottom of its socket)
                Tr = src.P[own]; a = Tr[:, 0]; e1 = Tr[:, 1] - a; e2 = Tr[:, 2] - a
                den = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]; ok = np.abs(den) > 1e-9; dn = np.where(ok, den, 1.0)
                w1 = ((g[0] - a[:, 0]) * e2[:, 1] - (g[1] - a[:, 1]) * e2[:, 0]) / dn; w2 = (e1[:, 0] * (g[1] - a[:, 1]) - e1[:, 1] * (g[0] - a[:, 0])) / dn
                hit = ok & (w1 >= -1e-9) & (w2 >= -1e-9) & (w1 + w2 <= 1 + 1e-9)
                if hit.any():
                    zz = (a[:, 2] + w1 * e1[:, 2] + w2 * e2[:, 2])[hit]; zf = float(zz.max())
                    if abs(zf - q[2]) <= 25.0 * s.scale: q = np.array([g[0], g[1], zf]); dist = abs(zf - g[2]); straight = True
            # a vertex of the forehead with no skin straight behind it (the top of the panel, under the hair) goes onto
            # DR's head itself, its scalp under the hair: left on the nearest skin, or kept at the donor's width, the top
            # corners of the forehead stood up to 21 mm off DR's head
            # ... and under it: DR's solid there is the outside of its cap of hair. Left on it, the top of the forehead
            # stood as far out as the hair itself and showed through the built hair as a band of bare skin.
            if n_ >= nm and not straight:
                q, dist = s.nearest_on(s.head_solid, g); hc = np.array([0.0, Mk['eyes_y'] + 15.0, 10.0])
                q = q + (hc - q) / np.linalg.norm(hc - q) * Mk['under_hair'] * s.scale
            pts.append(q); off.append(dist)
        allpts = np.array(pts); pts = allpts[:nm].copy(); D = np.array(d['vertices'])
        for i in range(len(pts)):                               # mirrored: each vertex and its twin of the grid
            j = int(np.linalg.norm(D * np.array([1.0, -1.0, 1.0]) - D[i], axis=1).argmin())
            if j == i: pts[i][0] = 0.0
            elif j > i:
                q = (pts[i] + pts[j] * np.array([-1.0, 1.0, 1.0])) / 2; pts[i] = q; pts[j] = q * np.array([-1.0, 1.0, 1.0])
        # shape 'donor': the mask keeps the shape Namco gave it, whole: its eyes, its nose, its mouth and its chin where
        # the arcade model has them (one size for the three axes, the ratio of the eye spacings ; the eyes at DR's
        # height, the tip of the nose at DR's depth). The points found above on DR's skin are then only where each
        # vertex reads its paint (`mask_read`): DR's features are resized onto the arcade face, not the reverse.
        read = None
        if Mk['shape'] == 'donor':
            read = pts.copy()
            pts = np.array([[y * kx, Mk['eyes_y'] + (z - E['z']) * kx, Mk['nose'][1] + (x - L['nose_tip'][0]) * kx] for x, y, z in d['vertices']])
            for i in range(len(pts)):
                j = int(np.linalg.norm(D * np.array([1.0, -1.0, 1.0]) - D[i], axis=1).argmin())
                if j == i: pts[i][0] = 0.0
        centre = np.array([0.0, Mk['eyes_y'] - 15.0, 20.0])
        # under the chin the grid runs back to the throat on the middle line: that vertex IS the front vertex of the
        # neck's top ring (Namco's mask tucks under the jaw into the neck). Left where the nearest skin was, it hung
        # as a spike behind the chin
        throat = None; top = s.rings.get('head.necktop')
        if top is not None:
            mids = [i for i in range(len(pts)) if abs(D[i][1]) <= 1.0 and D[i][2] < L['chin'][2] + 12.0 and D[i][0] < L['nose_tip'][0] - 60.0]
            if mids:
                # the neck's ring comes up to the mask, on DR's skin under the jaw: brought down to the ring instead, the
                # grid's vertex made the underside of the chin fall to a point (9 mm under DR's)
                throat = min(mids, key=lambda i: D[i][0]); pts[throat][0] = 0.0; s.V[top['v'][0]]['p'] = pts[throat].copy()
        ids = s.ring('head.mask', pts, ('head',), kind='mask', girth=0.0, dr_girth=0.0, centre=centre.tolist(), y=round(float(Mk['eyes_y']), 1))
        if Mk['sew_neck'] and throat is not None:
            # the underside of the jaw runs from the throat out to the vertex behind the jaw's angle, along the neck's top
            # ring: that vertex and the ring's nearest one become one on each side, and no slit is left between them
            ids = list(ids)
            for side in (1, -1):
                near = {i for p in d['polygons'] if throat in p['v'] for i in p['v'] if pts[i][0] * side > 1.0}
                if not near: continue
                j = min(near, key=lambda i: pts[i][2]); r = min((i for i in top['v'] if s.V[i]['p'][0] * side > 1.0), key=lambda i: float(np.linalg.norm(s.V[i]['p'] - pts[j])))
                s.V[r]['p'] = pts[j].copy(); ids[j] = r
        k0 = len(s.F); s.mask_uv = {}
        s.mask_read = {} if read is None else {(top['v'][0] if i == throat else ids[i]): read[i] for i in range(len(ids))}
        for p in d['polygons']:
            v = p['v'] if len(p['v']) == 3 else [p['v'][0], p['v'][1], p['v'][3], p['v'][2]]          # stored as a strip: turned into a loop
            uv = p['uv'] if len(p['uv']) == 3 else [p['uv'][0], p['uv'][1], p['uv'][3], p['uv'][2]]
            n0 = len(s.F); s.face([(top['v'][0] if i == throat else ids[i]) for i in v], centre, flat=bool(p['flat']) and not Mk['smooth'])
            f_ = s.F[n0]; f_['free'] = True
            # s.face may have turned the polygon round: the texels follow their vertices
            at = {(top['v'][0] if i == throat else ids[i]): t for i, t in zip(v, uv)}; s.mask_uv[n0] = [at[i] for i in f_['v']]
        s.head_pieces['mask'] = list(range(k0, len(s.F)))
        if FD and FD['polygons']:
            # The forehead, as Namco builds it (rules F1 to F5): the donor's panel, its vertices of the mask's top edge
            # being the mask's own, the others carried as the mask's are.
            FVd = np.array(FD['vertices'], float); fid = {}; new = []; used = {i for p in FD['polygons'] for i in p['v']}
            for j, q in enumerate(FVd):
                if j not in used: continue
                dd = np.linalg.norm(D - q, axis=1); i = int(dd.argmin())
                if dd[i] <= 1.5: fid[j] = ids[i]
                else: new.append(j)
            rd = allpts[nm:]
            geo = np.array([[y * kx, Mk['eyes_y'] + (z - E['z']) * kx, Mk['nose'][1] + (x - L['nose_tip'][0]) * kx] for x, y, z in FVd]) if Mk['shape'] == 'donor' else rd.copy()
            for j in new:
                if abs(FVd[j][1]) <= 1.0: geo[j][0] = 0.0; rd[j][0] = 0.0
            nid = s.ring('head.front', geo[new], ('head',), kind='front', girth=0.0, dr_girth=0.0, centre=centre.tolist(), y=round(float(geo[new][:, 1].mean()), 1)) if new else []
            for j, i in zip(new, nid):
                fid[j] = i
                if read is not None: s.mask_read[i] = rd[j]
            k1 = len(s.F)
            for p in FD['polygons']:
                v = p['v'] if len(p['v']) == 3 else [p['v'][0], p['v'][1], p['v'][3], p['v'][2]]
                n0 = len(s.F); s.face([fid[i] for i in v], centre, flat=False); s.F[n0]['free'] = True
            s.head_pieces['front'] = list(range(k1, len(s.F)))
        SD = d.get('side') if Mk['side'] else None
        if SD and SD['polygons']:
            # The side of the face, as Namco builds it (rules T1 to T4): the donor's cheek and jaw behind the mask, the
            # point of its temple and its ear, on the vertices the mask and the forehead already have. A vertex reads DR
            # at the nearest point of the head's own skin and ears (these faces look sideways: nothing stands straight
            # behind them from the front).
            SVd = np.array(SD['vertices'], float); sid = {}; new = []; used = {i for p in SD['polygons'] for i in p['v']}
            have = [(D, lambda i: ids[i])] + ([(FVd, lambda i: fid.get(i))] if FD and FD['polygons'] else [])
            for j, q in enumerate(SVd):
                if j not in used: continue
                for A, get in have:
                    dd = np.linalg.norm(A - q, axis=1); i = int(dd.argmin())
                    if dd[i] <= 1.5 and get(i) is not None: sid[j] = get(i); break
                else: new.append(j)
            geo = np.array([[y * kx, Mk['eyes_y'] + (z - E['z']) * kx, Mk['nose'][1] + (x - L['nose_tip'][0]) * kx] for x, y, z in SVd])
            rd = np.array([s.nearest_on(own, np.array([y * kx, height(z), x + dz]))[0] for x, y, z in SVd])
            if Mk['shape'] != 'donor': geo = rd.copy()
            if Mk['ear'] == 'dr':
                # the free vertices of the ear (those that stand out past the mask's side) go onto DR's own ear: the
                # donor's stood 6 mm taller, 3 degrees further out, and its lobe lay against the head
                objs = [o for o in np.unique(src.tobj[own]) if o != objs_face]; reach = {o: float(np.abs(src.P[own & (src.tobj == o)][:, :, 0]).max()) for o in objs}
                earm = own & (src.tobj == max(reach, key=reach.get)); out_ = float(np.abs(D[:, 1]).max()) + 5.0
                for j in new:
                    if abs(SVd[j][1]) > out_:
                        q = s.nearest_on(earm & ((src.P[:, :, 0].mean(1) > 0) == (SVd[j][1] > 0)), np.array([SVd[j][1] * kx, height(SVd[j][2]), SVd[j][0] + dz]))[0]; geo[j] = q; rd[j] = q
                # the root of the ear (the vertices its polygons share with the head): where DR's own ear leaves the head,
                # the foremost point of DR's ear at that height. On the nearest skin they stood 5 to 7 mm further in and
                # 8 mm further back: seen from the front the ear stood 20 mm past the head, DR's 15 to 18
                tips = {j for j in new if abs(SVd[j][1]) > out_}; root = {i for p in SD['polygons'] if tips & set(p['v']) for i in p['v']} - tips
                for j in new:
                    if j not in root: continue
                    half_ = earm & ((src.P[:, :, 0].mean(1) > 0) == (SVd[j][1] > 0)); Te = src.P[half_]; y_ = float(np.clip(geo[j][1], Te[:, :, 1].min() + 1.0, Te[:, :, 1].max() - 1.0)); best = None
                    for tr in Te:
                        for a_, b_ in ((0, 1), (1, 2), (2, 0)):
                            p_, q_ = tr[a_], tr[b_]
                            if (p_[1] - y_) * (q_[1] - y_) < 0:
                                c_ = p_ + (y_ - p_[1]) / (q_[1] - p_[1]) * (q_ - p_)
                                if best is None or c_[2] > best[2]: best = c_
                    if best is not None and np.linalg.norm(best - geo[j]) <= 25.0 * s.scale: geo[j] = np.array([best[0], geo[j][1], best[2]]); rd[j] = geo[j]
                for j in new:                                       # the two ears mirror each other
                    m = int(np.linalg.norm(SVd * np.array([1.0, -1.0, 1.0]) - SVd[j], axis=1).argmin())
                    if m in new and m > j and (j in tips or j in root): g_ = (geo[j] + geo[m] * np.array([-1.0, 1.0, 1.0])) / 2; geo[j] = g_; geo[m] = g_ * np.array([-1.0, 1.0, 1.0]); rd[j] = geo[j]; rd[m] = geo[m]
            nid = s.ring('head.side', geo[new], ('head',), kind='side', girth=0.0, dr_girth=0.0, centre=centre.tolist(), y=round(float(geo[new][:, 1].mean()), 1)) if new else []
            for j, i in zip(new, nid):
                sid[j] = i
                if read is not None: s.mask_read[i] = rd[j]
            k2 = len(s.F); seen = set(); wide = float(np.abs(D[:, 1]).max()) + 5.0
            for p in SD['polygons']:
                v = p['v'] if len(p['v']) == 3 else [p['v'][0], p['v'][1], p['v'][3], p['v'][2]]
                key_ = tuple(sorted(sid[i] for i in v))
                if key_ in seen: continue                           # the back of an ear: the same polygon, drawn from both sides
                seen.add(key_); ear = max(abs(SVd[i][1]) for i in v) > wide
                n0 = len(s.F); s.face([sid[i] for i in v], centre, flat=False, two=ear); s.F[n0]['free'] = True
            s.head_pieces['side'] = list(range(k2, len(s.F)))
            # The joint of the jaw and the neck. Namco's side of the face ends at the jaw and behind the lobe ; the neck's
            # top ring stands inside it, lower: between them the head was open under the ear (seen from the side and from
            # behind). Closed with skin on the vertices that are there: under the angle of the jaw, under the lobe, and
            # behind it down to the neck (the hair comes down to there: body.hair).
            top = s.rings.get('head.necktop'); k3 = len(s.F)
            if top is not None and Mk['joint']:
                for side in (1, -1):
                    P_ = lambda i: np.array(s.V[i]['p'], float)
                    here = [k for k in s.head_pieces['side'] if np.mean([P_(i)[0] for i in s.F[k]['v']]) * side > 0]
                    ring = [i for i in top['v'] if P_(i)[0] * side > 1.0]
                    ears = [k for k in here if s.F[k]['two'] and any(abs(P_(i)[0]) > Mk['ear_from'] * s.scale for i in s.F[k]['v'])]
                    if len(ring) < 3 or not ears: continue
                    front_, mid_, back_ = sorted(ring, key=lambda i: -P_(i)[2])[:3]                       # the neck's ring on that side, from the throat backwards
                    under = min(ears, key=lambda k: np.mean([P_(i)[1] for i in s.F[k]['v']]))             # the underside of the lobe
                    on_head = [i for i in s.F[under]['v'] if abs(P_(i)[0]) <= Mk['ear_from'] * s.scale]
                    of_ear = {i for k in ears for i in s.F[k]['v']}; mine = {i for k in here for i in s.F[k]['v']}
                    plate = min((i for i in mine - of_ear if s.V[i]['ring'] == 'head.side'), key=lambda i: P_(i)[1], default=None)   # the back of the jaw's plate
                    jaw = min((i for i in mine if s.V[i]['ring'] == 'head.mask'), key=lambda i: P_(i)[1], default=None)              # the mask's vertex under it
                    if len(on_head) < 2 or None in (plate, jaw): continue
                    behind = min(on_head, key=lambda i: P_(i)[2]); lobe = max((i for i in on_head if i != behind), key=lambda i: P_(i)[1])
                    # sewn to the neck, the first of them is too warped for a quad (the engine dropped it): two triangles
                    first = ([jaw, front_, plate], [front_, mid_, plate]) if Mk['sew_neck'] else ([jaw, front_, mid_, plate],)
                    for v in (*first, [plate, lobe, behind, mid_], [behind, mid_, back_]):
                        n0 = len(s.F); s.face(v, centre, flat=False); s.F[n0]['free'] = True
                s.head_pieces['joint'] = list(range(k3, len(s.F))); s.head_pieces['side'] += s.head_pieces['joint']
        if Mk['cheek']:
            # The side of the face written in the recipe, for a donor whose mask has none (its hair hides it): polygons
            # between the mask, the neck's top ring and points laid on DR's skin. Given on the fighter's left, mirrored.
            G = Mk['cheek']; top = s.rings.get('head.necktop'); have = {}; k4 = len(s.F)
            twin = lambda i: int(np.linalg.norm(D * np.array([1.0, -1.0, 1.0]) - D[i], axis=1).argmin())
            left = {n: s.nearest_on(skin, np.array(p, float))[0] for n, p in G.get('points', {}).items()}
            for sx in (1.0, -1.0):
                pid = s.ring('head.side' + ('' if sx > 0 else '.r'), [q * np.array([sx, 1.0, 1.0]) for q in left.values()], ('head',), kind='side', girth=0.0, dr_girth=0.0, centre=centre.tolist(), y=round(float(np.mean([q[1] for q in left.values()])), 1)) if left else []
                have = dict(zip(left, pid))
                def at_(n):
                    if n in have: return have[n]
                    i = int(n[1:])
                    if n[0] == 'm': return ids[i if sx > 0 else twin(i)]
                    if n[0] == 'n' and top is not None: return top['v'][i if sx > 0 else -i % len(top['v'])]
                    raise SystemExit(f'head.mask.cheek: no vertex {n}')
                for v, two in [(v, False) for v in G.get('polygons', ())] + [(v, True) for v in G.get('ear', ())]:
                    n0 = len(s.F); s.face([at_(n) for n in v], centre, flat=False, two=two, bias=int(G.get('ear_bias', 0)) if two else 0); s.F[n0]['free'] = True
            s.head_pieces['side'] = s.head_pieces.get('side', []) + list(range(k4, len(s.F)))
        s.mask_info = dict(donor=d['name'], slot=d['slot'], image=d['image'], triangles=d['triangles'], vertices=len(pts), chin_y=round(chin_y, 1),
                           heights=dict(zip(('chin', 'mouth', 'nose', 'eyes', 'top'), (round(float(y), 1) for y in (ys[:2] + ys[-3:])))),
                           carried_to_skin=dict(mean=round(float(np.mean(off)), 1), worst=round(float(np.max(off)), 1)))
        if Mk['plate']: s.plate(Mk['plate'], face, centre)

    def plate(s, G, face, centre):
        """A small plate laid over the built face, that shows a few texels of DR's image of the face as they are (the
        gem of a forehead). G: columns [first, last] and rows [first, last] of DR's image, levels (the rows of the image
        where the plate has vertices: DR does not lay its image evenly, its rows are not all as tall), lift (mm in
        front of the built surface), middle (the place across the image of the middle plane).
        Each vertex stands where DR's own mapping puts that corner of a texel on its face, brought onto the built
        surface. The middle plane runs through the middle of DR's first column: each half of the plate starts half a
        texel across it (the two halves overlap there, on the same texel)."""
        src = s.src; idx = np.nonzero(face)[0]; idx = idx[src.P[idx][:, :, 0].mean(1) >= 0]; Pm = src.P[idx]
        obj = int(src.tobj[idx[0]]); g = src.M.gidx(src.m.objects[obj]['tag'], 0); im = src.M.image(g); H, W = im.shape[:2]
        UV = src.m.UV[src.T[idx]] * np.array([W, H], float)
        def where(u, v):
            a, b, c = UV[:, 0], UV[:, 1], UV[:, 2]; den = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
            ok = np.abs(den) > 1e-9; dn = np.where(ok, den, 1.0)
            w1 = ((u - a[:, 0]) * (c[:, 1] - a[:, 1]) - (v - a[:, 1]) * (c[:, 0] - a[:, 0])) / dn; w2 = ((b[:, 0] - a[:, 0]) * (v - a[:, 1]) - (b[:, 1] - a[:, 1]) * (u - a[:, 0])) / dn
            k = np.nonzero(ok & (w1 >= -1e-6) & (w2 >= -1e-6) & (w1 + w2 <= 1 + 1e-6))[0]
            if not len(k): raise SystemExit(f'plate: DR reads nothing at the texel corner ({u}, {v})')
            k = k[0]; return (1 - w1[k] - w2[k]) * Pm[k, 0] + w1[k] * Pm[k, 1] + w2[k] * Pm[k, 2]
        built = []
        for name in ('front', 'mask'):
            for k in s.head_pieces.get(name, ()):
                v = s.F[k]['v']; Q = [np.array(s.V[i]['p'], float) for i in v]
                built += [(Q[0], Q[1], Q[2])] + ([(Q[0], Q[2], Q[3])] if len(v) == 4 else [])
        def onto(x, y):                                           # the built surface straight behind (x, y), from the front
            best = None
            for a, b, c in built:
                e1, e2 = b - a, c - a; den = e1[0] * e2[1] - e1[1] * e2[0]
                if abs(den) < 1e-9: continue
                w1 = ((x - a[0]) * e2[1] - (y - a[1]) * e2[0]) / den; w2 = (e1[0] * (y - a[1]) - e1[1] * (x - a[0])) / den
                if w1 >= -1e-6 and w2 >= -1e-6 and w1 + w2 <= 1 + 1e-6: best = max(best or -1e9, a[2] + w1 * e1[2] + w2 * e2[2])
            if best is None: raise SystemExit(f'plate: no built surface behind ({x:.1f}, {y:.1f})')
            return best
        c0, c1 = G['columns']; r0, r1 = G['rows']; levels = list(G['levels']); mid = float(G.get('middle', 0.5)); lift = float(G.get('lift', 1.0))
        pts = []; s.plate_uv = {}; s.plate_info = dict(image=int(g), origin=[int(c0), int(r0)], size=[int(c1 - c0 + 1), int(r1 - r0 + 1)], levels=levels)
        for v in levels:
            edge = where(float(c1), float(v)); one = where(c0 + 2 * mid, float(v))          # the far edge ; the corner as far beyond the middle plane as the first corner is before it
            for side in (1.0, -1.0):
                for x, y in ((-one[0], one[1]), (edge[0], edge[1])):
                    pts.append([side * x, y, onto(side * x, y) + lift])
        ids = s.ring('head.plate', np.array(pts), ('head',), kind='plate', girth=0.0, dr_girth=0.0, centre=list(centre), y=round(float(np.mean([p[1] for p in pts])), 1))
        k0 = len(s.F); far = np.array([0.0, float(np.mean([p[1] for p in pts])), -400.0])
        for j in range(len(levels) - 1):
            for h in (0, 1):                                      # the fighter's left half, then the right one
                a, b, c, d = ids[4 * j + 2 * h], ids[4 * j + 2 * h + 1], ids[4 * (j + 1) + 2 * h + 1], ids[4 * (j + 1) + 2 * h]
                n0 = len(s.F); s.face([a, b, c, d], far, flat=False); s.F[n0]['free'] = True
                at = {a: (c0, levels[j]), b: (c1, levels[j]), c: (c1, levels[j + 1]), d: (c0, levels[j + 1])}
                s.plate_uv[n0] = [at[i] for i in s.F[n0]['v']]
        s.head_pieces['plate'] = list(range(k0, len(s.F)))

    def tilted_cut(s, mask, y, z, tilt, radius):
        """Cut of DR by a plane through (0, y, z) that leans: `tilt` degrees, its back higher than its front. In the
        cut's axes, u points forward in the plane and v to the fighter's left."""
        t = math.radians(tilt); o = np.array([0.0, y, z])
        return s.src.cut(mask, o, np.array([0.0, math.cos(t), math.sin(t)]), np.array([0.0, -math.sin(t), math.cos(t)]), np.array([1.0, 0.0, 0.0]), radius=radius)

    def neck(s, T, P):
        """The neck and the collar, as Namco builds Jin's and Devil's: a short tube rigid with the head, whose top
        ring leans (low under the chin, high on the nape, under the hair) ; under it a ring welded half chest and
        half head at the height of the head's joint ; from that ring the collar spreads out to the trunk's last
        ring, on the trapezius. The welded ring is the trunk's own neck ring, put where the neck is."""
        N = dict(RU.NECK_DEFAULTS); N.update(P['neck']); src = s.src; skin = s.head_skin; solid = s.head_solid
        rad = N['reach'] * s.scale
        around = lambda X: float(sum(np.linalg.norm(X[i] - X[(i + 1) % len(X)]) for i in range(len(X))))
        def ring_at(spec, n, mask):
            y, z, tilt = spec[:3]; rise = float(spec[3]) if len(spec) > 3 else 0.0
            c = s.tilted_cut(mask, y, z, tilt, rad)
            if not c.ok: raise SystemExit(f'{src.key}: no cut of the neck at {spec}')
            ang = [2 * math.pi * k / n for k in range(n)]                    # 0 = front, a quarter = the fighter's left
            R = SP.on_hull(c.H, np.zeros(2), ang)
            if rise:
                # a saddle: the ring climbs by `rise` on the sides (the trapezius joins the neck higher than the
                # throat's pit and the nape do). The sides of a neck stand upright: each vertex keeps its place in
                # the plan and goes up (cut at its own height, it ran out onto the trapezius: a tent, not a neck)
                lift = [rise * abs(math.sin(a)) for a in ang]
            else: lift = [0.0] * n
            # left and right mirror each other ; the front and back vertices on the middle plane
            for k in range(n):
                m = (n - k) % n; u_ = (R[k][0] + R[m][0]) / 2; v_ = (R[k][1] - R[m][1]) / 2
                R[k] = (u_, v_ if m != k else 0.0)
            for k in range(n): R[(n - k) % n] = (R[k][0], -R[k][1]) if k <= n // 2 else R[(n - k) % n]
            up = np.cross(c.u, c.v); up = up if up[1] > 0 else -up
            pts = np.array([c.world(q) + up * h for q, h in zip(R, lift)])
            for k in range(n):
                if lift[k] <= 0.5: continue
                # a lifted vertex goes back onto DR's skin, along the level ray from the middle line at its height
                o = np.array([0.0, pts[k][1], c.o[2]]); d = pts[k] - o; r = float(np.linalg.norm(d)); t = s.skin_out(mask, o, d / max(r, 1e-9))
                if t is not None and 0.8 * r <= t <= 1.25 * r: pts[k] = o + d / r * t
            for k in range(1, (n + 1) // 2):                     # mirrored again
                m = n - k; p = (pts[k] + pts[m] * np.array([-1.0, 1.0, 1.0])) / 2; pts[k] = p; pts[m] = p * np.array([-1.0, 1.0, 1.0])
            return c, pts
        ids = T['neck']; n = len(ids)
        c, pts = ring_at(N['weld'], n, skin)
        if N['foot_on_skin']:
            # the foot of a neck is not a level cut: behind it and on its sides the trapezius fills the angle up to
            # the nape. Each vertex of the welded ring keeps its place in the plan and goes up to the top of the
            # trunk's skin there (seen from above), never down: without it the ring ran 30 to 45 mm inside the
            # trapezius behind the neck, and the collar made a trench round a thin neck
            for k in range(n):
                if not n / 4 < k < 3 * n / 4: continue                 # behind the neck only: in front and on the sides the neck is a wall, its top is not its foot
                p = pts[k]; t = s.skin_out(s.trunk_skin, np.array([p[0], p[1] + 400.0, p[2]]), np.array([0.0, -1.0, 0.0]))
                if t is not None: pts[k] = np.array([p[0], max(p[1], min(p[1] + 400.0 - t, p[1] + float(N['foot_on_skin']))), p[2]])
            for k in range(1, (n + 1) // 2):
                m = n - k; q = (pts[k] + pts[m] * np.array([-1.0, 1.0, 1.0])) / 2; pts[k] = q; pts[m] = q * np.array([-1.0, 1.0, 1.0])
        wid = s.ring('head.collar', pts, ('chest', 'head'), kind='collar', y=round(float(N['weld'][0]), 1), girth=round(around(pts), 1), dr_girth=round(c.girth, 1),
                     centre=c.o.tolist(), tilt=N['weld'][2])
        # the trapezius: the trunk's own neck ring, rigid with the chest, goes on the ridge between the trunk's last
        # ring and the welded ring. Each vertex halfway between the two in the plan, at the height of DR's skin
        # there (the top of its surface, seen from above). A collar drawn straight from the level top of the trunk
        # to the neck passed 42 to 51 mm under DR's trapezius (Devil Jin).
        sh = s.rings['trunk.shoulder']['v']; mid = []; lifted = []
        for k in range(n):
            a, b = s.V[sh[k]]['p'], pts[k]; m = N['ridge'] * b + (1 - N['ridge']) * a
            t = s.skin_out(s.trunk_skin, np.array([m[0], m[1] + 400.0, m[2]]), np.array([0.0, -1.0, 0.0]))
            y = m[1] + 400.0 - t if t is not None else m[1]
            lifted.append(round(float(y - m[1]), 1)); mid.append(np.array([m[0], y, m[2]]))
        mid = np.array(mid)
        for k in range(1, (n + 1) // 2):                         # left and right mirror each other
            j = n - k; p = (mid[k] + mid[j] * np.array([-1.0, 1.0, 1.0])) / 2; mid[k] = p; mid[j] = p * np.array([-1.0, 1.0, 1.0])
        for i, p in zip(ids, mid): s.V[i]['p'] = p
        if N['crest']: s.on_crest(ids, max(range(1, (n + 1) // 2), key=lambda k: mid[k][0]), float(N['crest']))
        if N['ridge_weld']:
            # the trapezius runs from the neck to the shoulder: Namco welds the vertices of its collar that lie over
            # the shoulders half to the torso and half to the shoulder's bone (Jin: 0.5 / 0.5, 0.25 / 0.75 at the
            # far end). Rigid with the chest, the ridge stayed where it was when the shoulder dropped or rose: flat
            # shoulders and a stump of a neck in every pose but the rest
            for k in range(n):
                a = 360.0 * k / n
                if 45.0 < a < 135.0: s.V[ids[k]]['pieces'] = ('chest', 'shoulder_l')
                elif 225.0 < a < 315.0: s.V[ids[k]]['pieces'] = ('chest', 'shoulder_r')
        cm = mid.mean(0)
        s.rings['trunk.neck'].update(y=round(float(cm[1]), 1), ys=[round(float(p[1]), 1) for p in mid], girth=round(around(mid), 1), dr_girth=round(around(mid), 1),
                                     centre=[0.0, float(cm[1]), float(c.o[2])], lifted=lifted, kind='trapezius')
        c2, top = ring_at(N['top'], int(N['sides']), skin if N['top_on_skin'] else solid)
        tid = s.ring('head.necktop', top, ('head',), kind='necktop', y=round(float(N['top'][0]), 1), girth=round(around(top), 1), dr_girth=round(c2.girth, 1),
                     centre=c2.o.tolist(), tilt=N['top'][2])
        k0 = len(s.F); s.band(ids, wid, (cm + c.o) / 2); s.head_pieces['collar'] = list(range(k0, len(s.F)))
        # the collar is drawn from both sides: when the head leans forward its front faces turn over and the engine drops them (a hole at the throat in Devil Jin's guard)
        for f in s.F[k0:]: f['two'] = True
        k0 = len(s.F); s.band(wid, tid, (c.o + c2.o) / 2); s.head_pieces['neck'] = list(range(k0, len(s.F)))
        s.open_ends = dict(necktop=tid)

    # ---- limbs
    def limb_start(s, limb, frames):
        """Where the first ring of a limb goes, as a fraction of its upper bone: the recipe's number, or, for
        'parted' (the legs of a pair of trousers), a few millimetres under the lowest height where the garment of
        the pelvis still bridges the middle of the body: baggy trousers part well under the hip joints, and a leg
        started at the usual place leaves the crotch 40 mm too high."""
        P = dict(RU.LIMB_DEFAULTS[limb]); P.update(s.recipe.get(limb, {}))
        if P['start'] != 'parted': return float(P['start'])
        if getattr(s, '_parted', None) is None:
            src = s.src; hips = src.joint(1); own = src.mask(('pelvis',)); objs, cnt = np.unique(src.tobj[own], return_counts=True)
            low = np.isin(src.tpart, ('pelvis', 'thighs', 'tibias', 'feet'))
            cloth = np.isin(src.tobj, [o for o, c in zip(objs, cnt) if c >= 0.2 * cnt.max() and low[src.tobj == o].mean() >= 0.5])
            # the lowest vertex of the garment on the middle plane of the body: the seam between its two halves ends
            # there (the inner sides of two wide legs lie close to that plane, and even cross it, far lower)
            T = src.P[cloth]; d = T[..., 0] - hips[0]; ys = T[..., 1][np.abs(d) < 1.0]
            ys = ys[ys > hips[1] - 400.0 * s.scale]
            s._parted = float(ys.min()) if len(ys) else None
        f = frames[0]
        if s._parted is None: return float(RU.LIMB_DEFAULTS[limb]['start'])
        return float(np.clip((f['pa'][1] - (s._parted - 6.0 * s.scale)) / max(-f['a'][1] * f['length'], 1e-9), RU.LIMB_DEFAULTS[limb]['start'], 0.45))

    def limb_seams(s, limb, side, frames):
        """Where the seams between the images of the limb's garment run (a trouser leg is painted with an image for
        its front and one for its back): {bone: [(places along the bone in mm, angles around it in degrees)]}, one
        entry per seam. A seam is the line of the points two objects of the garment share ; with seams: 'image', the
        points one object reads at two places of its image too (an image wound round the leg)."""
        wound = {**RU.LIMB_DEFAULTS[limb], **s.recipe.get(limb, {})}['seams'] == 'image'
        src = s.src; L = RU.LIMBS[limb]; own = src.mask(L['hem'], side) & (src.tside == side)
        objs, cnt = np.unique(src.tobj[own], return_counts=True); objs = objs[cnt >= 0.2 * cnt.max()]
        x0 = src.joint(1)[0]; sgn = -1.0 if side == 'D' else 1.0; at = {}
        leg = np.isin(src.tobj, objs) & ((src.P.mean(1)[:, 0] - x0) * sgn > 0); shaft = getattr(s, 'shafts', {}).get(side)
        if shaft is not None: leg |= shaft; objs = np.unique(src.tobj[leg])
        for o in objs:
            k_ = np.nonzero((src.tobj == o) & leg)[0]
            for p in src.P[k_].reshape(-1, 3): at.setdefault(tuple(np.round(p, 0)), set()).add(int(o))
            if wound:
                H, W = src.M.image(src.M.gidx(src.m.objects[int(o)]['tag'], 0)).shape[:2]; seen = {}
                for p, q in zip(src.P[k_].reshape(-1, 3), (src.m.UV[src.T[k_]] * np.array([W, H])).reshape(-1, 2)): seen.setdefault(tuple(np.round(p, 0)), []).append(q)
                for p, q in seen.items():
                    if (np.ptp(np.array(q), 0) > 0.5 * np.array([W, H])).any(): at[p].add(-1 - int(o))
        X = np.array([p for p, os_ in at.items() if len(os_) > 1]); out = {}
        for bone, f in enumerate(frames):
            if not len(X): out[bone] = []; continue
            Y = X - f['pa']; t = Y @ f['a']; rad = Y - t[:, None] * f['a']; a = np.degrees(np.arctan2(rad @ f['v'], rad @ f['u'])) % 360
            keep = (t > -0.15 * f['length']) & (t < 1.15 * f['length']); out[bone] = []
            for half in (a < 180, a >= 180):
                m = keep & half
                if m.sum() >= 2: o_ = np.argsort(t[m]); out[bone].append((t[m][o_], a[m][o_]))
        return out

    def limb_frames(s, limb, side):
        """Per bone of the limb (upper, lower): start point, axis, length, and the two directions a ring is laid
        out in (first vertex towards the limb's reference direction ; the turn mirrors from one side to the other)."""
        L = RU.LIMBS[limb]; rows = L['rows'][side]; fr = s.src.frame; out = []
        for k in (0, 1):
            pa, pb = fr[rows[k]]['pivot'], fr[rows[k + 1]]['pivot']
            a = unit(pb - pa); ref = np.array(L['reference'])
            u = unit(ref - (ref @ a) * a); v = np.cross(a, u) * (1.0 if side == 'D' else -1.0)
            out.append(dict(pa=pa, a=a, length=float(np.linalg.norm(pb - pa)), u=u, v=v))
        return out

    def limb_cut(s, limb, side, bone, t, frames=None, parts=None, mask=None):
        L = RU.LIMBS[limb]; f = (frames or s.limb_frames(limb, side))[bone]
        o = f['pa'] + t * f['length'] * f['a']
        if mask is None: mask = s.src.mask(parts or L['parts'], side)
        return s.src.cut(mask, o, f['a'], f['u'], f['v'], radius=L['reach'] * s.scale)

    def hem(s, limb, side, frames):
        """The garment of the lower bone and where it ends: (fraction of the bone, mask of its triangles on that
        side). The garment is the DR objects (materials) that hold the lower bone's own part (a trouser leg) ; its
        lower edge may be skinned to the foot, so it is found by object, not by weight. A trouser leg that falls on a
        foot does not end at one height: it rests on the instep and trails behind the heel. The tube ends at the
        lowest place where the cloth still goes all the way round the bone (the bone well inside the outline of
        the cut) ; each vertex of the last ring then goes down to where the cloth ends on its side (limb)."""
        L = RU.LIMBS[limb]; f = frames[1]; src = s.src
        own = src.mask(L['hem'], side) & (src.tside == side)
        objs, cnt = np.unique(src.tobj[own], return_counts=True)
        objs = objs[cnt >= 0.2 * cnt.max()]
        x0 = src.joint(1)[0]; sgn = -1.0 if side == 'D' else 1.0
        mask = np.isin(src.tobj, objs) & ((src.P.mean(1)[:, 0] - x0) * sgn > 0)
        P = src.P[mask].reshape(-1, 3)
        low = float(np.percentile((P - f['pa']) @ f['a'], 99) / f['length']); end = None
        ang = [2 * math.pi * k / 12 for k in range(12)]
        for t in np.linspace(0.5, low, 60):
            c = s.limb_cut(limb, side, 1, float(t), frames, mask=mask)
            if not c.ok: continue
            r = np.linalg.norm(SP.on_hull(c.H, np.zeros(2), ang), axis=1)
            if r.min() >= 0.35 * r.mean(): end = float(t)
        return (low if end is None else end), mask

    def tuck(s, limb, side, frames):
        """A trouser leg gathered over a boot (rules.py, leg.tuck): dict(hem, top: fractions of the lower bone, the edge
        of the cloth and the top of the shaft ; edge: angle -> (distance from the bone, distance along it) of the
        fold on that side ; ends: the loops of DR's vertices at the two ends of the shaft ; shaft: mask of the triangles of DR's shaft)."""
        src = s.src; f = frames[1]; L = RU.LIMBS[limb]; sgn = -1.0 if side == 'D' else 1.0; step = 2.0 * s.scale
        ts = np.arange(0.4 * f['length'], 0.95 * f['length'], step); g = []
        for t in ts:
            c = s.limb_cut(limb, side, 1, float(t / f['length']), frames); g.append(c.girth if c.ok else 0.0)
        g = np.array(g); k = 5; fall = g[:-k] - g[k:]; i = int(fall.argmax()); low = i + k
        while low + 1 < len(g) and g[low] - g[low + 1] > 0.01 * g[low]: low += 1
        top = float(ts[low]); mid = src.P.mean(1); own = src.mask(L['parts'], side) & (src.tside == side)
        along = (src.P - f['pa']) @ f['a']; boots = np.unique(src.tobj[src.mask(('feet',), side)])
        shaft = src.mask(L['hem'], side) & (src.tside == side) & (along.mean(1) > top + 10.0 * s.scale) & ~np.isin(src.tobj, boots)
        near = src.P[own & ~shaft & (along.max(1) > top - 150.0 * s.scale) & (along.min(1) < top + step)]
        def edge(a):
            U = s.half_plane(near, f['pa'], sgn * a + 0.01); U = U[U[:, 1] >= f['pa'][1] - top - step]
            q = U[int((0.6 * U[:, 0] - 0.8 * U[:, 1]).argmax())]; return float(q[0]), float(f['pa'][1] - q[1])
        # the two ends of the shaft: the loops of its free edges, DR's own corners
        key = lambda q: tuple(np.round(q / (0.5 * s.scale)).astype(int)); at = {}; count = {}
        for T in src.P[shaft]:
            k_ = [key(q) for q in T]; at.update(zip(k_, T))
            for a, b in ((0, 1), (1, 2), (2, 0)): e = frozenset((k_[a], k_[b])); count[e] = count.get(e, 0) + 1
        near_ = {}
        for e in count:
            if count[e] == 1 and len(e) == 2:
                a, b = e; near_.setdefault(a, []).append(b); near_.setdefault(b, []).append(a)
        loops = []
        while near_:
            a = next(iter(near_)); loop = [a]
            while True:
                nxt = [b for b in near_.pop(loop[-1]) if b in near_]
                if not nxt: break
                loop.append(nxt[0])
            loops.append(np.array([at[k_] for k_ in loop]))
        if len(loops) != 2 or min(map(len, loops)) < 3: raise SystemExit(f'{src.key}: the shaft under the {limb} {side} has {len(loops)} open ends, not two')
        loops.sort(key=lambda q: float(((q - f['pa']) @ f['a']).mean()))
        return dict(hem=float(ts[i]) / f['length'], top=top / f['length'], shaft=shaft, edge=edge, ends=dict(zip(('tuck', 'end'), loops)))

    def bracelets(s, limb, side, frames, P, lower):
        """The bracelets of the lower bone (rules.py, bracelets): dict(mask: DR's triangles ; before, first, last: where
        the three rings of the tube go, as fractions of the bone), or None when it wears none."""
        src = s.src; f = frames[1]
        mask = (src.tblend == 4) & (src.tpart == RU.PIECES[lower][1]) & (src.tside == side)
        if not mask.any(): return None
        t = ((src.P[mask] - f['pa']) @ f['a']) / f['length']; ang = [2 * math.pi * k / 12 for k in range(12)]
        def round_it(x):
            c = s.limb_cut(limb, side, 1, x, frames, mask=mask)
            if not c.ok: return False
            r = np.linalg.norm(SP.on_hull(c.H, np.zeros(2), ang), axis=1); return bool(r.min() >= 0.6 * r.mean())
        xs = np.linspace(float(t.min()), float(t.max()), 241); full = [float(x) for x in xs if round_it(float(x))]
        if not full: return None
        mm = s.scale / f['length']
        # the last bracelet's end is a slanted cut too: the ring sits where the outline is still the whole one
        girth = lambda x: s.limb_cut(limb, side, 1, x, frames, mask=mask).girth
        first = next(x for x in full if girth(x) >= 0.98 * girth(min(x + 6 * mm, full[-1])))
        last = next(x for x in full[::-1] if girth(x) >= 0.98 * girth(max(x - 6 * mm, full[0])))
        return dict(mask=mask, before=float(t.min()) - P['bracelet_out'] * mm, first=first + P['bracelet_in'] * mm, last=last - P['bracelet_in'] * mm)

    def cuff(s, limb, side, frames, P, lower):
        """The garment the lower bone wears on its own (rules.py, cuff) : dict(garment, ornament, cloth, horn :
        masks of DR's triangles ; horns : the triangles of each horn ; tongue : mask or None ; edge : where the
        garment starts to go all the way round, as a fraction of the lower bone ; post : where its first ring
        goes), or None when the bone wears none."""
        src = s.src; L = RU.LIMBS[limb]; f = frames[1]
        low = RU.PIECES[lower][1]; above = L['parts'][:L['parts'].index(low)]
        mine = src.tside == side
        own = (src.tpart == low) & mine; up = np.isin(src.tpart, above) & mine
        objs = [int(o) for o in np.unique(src.tobj[own]) if (up & (src.tobj == o)).sum() <= 0.05 * (own & (src.tobj == o)).sum()]
        garment = np.isin(src.tobj, objs) & mine & np.isin(src.tpart, L['parts'][L['parts'].index(low):])
        if not garment.any(): return None
        t = ((src.P - f['pa']) @ f['a']) / f['length']                       # (triangles, 3)
        rad = src.P - f['pa'] - (t * f['length'])[..., None] * f['a']
        th = np.arctan2(rad @ f['v'], rad @ f['u'])
        # pieces of the garment joined by their corners, object by object: a horn is one of them
        horn = np.zeros(len(src.P), bool); ornament = np.zeros(len(src.P), bool); found = []
        for o in objs:
            idx = np.nonzero(garment & (src.tobj == o))[0]
            key = {}; ids = np.array([[key.setdefault(tuple(np.round(p, 1)), len(key)) for p in tri] for tri in src.P[idx]])
            parent = list(range(len(key)))
            def find(a):
                while parent[a] != a: parent[a] = parent[parent[a]]; a = parent[a]
                return a
            for a, b, c in ids: parent[find(b)] = find(a); parent[find(c)] = find(a)
            lab = np.array([find(a) for a in ids[:, 0]])
            for l in np.unique(lab):
                sel = idx[lab == l]
                # does it go round the bone ? the widest gap between the directions of its points, seen from the bone
                a = np.sort(th[sel].ravel()); gap = float(np.max(np.diff(np.r_[a, a[0] + 2 * math.pi])))
                if t[sel].min() < -P['cuff_reach'] and gap > math.pi:
                    horn[sel] = True; ornament |= garment & (src.tobj == o); found.append(sel)
        cloth = garment & ~ornament
        ang = [2 * math.pi * k / 12 for k in range(12)]; edge = None
        for x in np.linspace(-0.3, 0.6, 91):
            c = s.limb_cut(limb, side, 1, float(x), frames, mask=cloth)
            r = np.linalg.norm(SP.on_hull(c.H, np.zeros(2), ang), axis=1) if c.ok else np.zeros(12)
            if r.min() >= 0.5 * max(r.mean(), 1e-9):
                edge = float(x); break
        if edge is None: return None
        post = edge + P['cuff_in'] * s.scale / f['length']
        behind = cloth & (t.min(1) < post)                                   # every triangle with a corner behind the edge ring
        tongue = behind if behind.any() and t[behind].min() < -P['cuff_reach'] else None
        return dict(garment=garment, ornament=ornament, cloth=cloth, horns=found, horn=horn, tongue=tongue, edge=edge, post=post)

    def cuff_relief(s, limb, side, frames, cf, lower, post_ids, post_centre, grow):
        """The rigid parts of a cuff, once the edge ring is laid : each horn with DR's own outline (the convex
        outline of its points : a horn of six triangles keeps its shape), moved out from the bone by what the
        ring under it grew by, so that it lies on the gauntlet as it does in DR ; the tongue as a fan of four
        triangles from three vertices of the edge ring to its tip, through the two points where DR's tongue is
        widest behind the joint (two triangles when it has none : a plain point). Their polygons are brought
        forward in the drawing order : they lie on
        the piece they grow from. Returns dict(horn_faces, tongue_faces, horn_moved : how far the horns were moved)."""
        import numeric as NU
        src = s.src; f = frames[1]; out = dict(horn_faces=[], tongue_faces=[], horn_moved=np.zeros(3))
        ring = np.array([s.V[i]['p'] for i in post_ids])
        radial = lambda p: (p - post_centre) - ((p - post_centre) @ f['a']) * f['a']
        r_ring = float(np.mean([np.linalg.norm(radial(p)) for p in ring]))
        for k, sel in enumerate(cf['horns']):
            U = np.unique(np.round(src.P[sel].reshape(-1, 3), 1), axis=0); c = U.mean(0)
            out['horn_moved'] = (grow - 1.0) * r_ring * unit(radial(c))
            U = U + out['horn_moved']; c = U.mean(0)
            ids = s.ring(f'relief.{lower}.horn{k}', U, (lower,), kind='relief', girth=0.0, centre=c.tolist())
            n0 = len(s.F)
            for tri in NU.convex_hull(U): s.face([ids[int(i)] for i in tri], c, flat=True, bias=HORN_BIAS)
            for x in s.F[n0:]: x['free'] = True
            out['horn_faces'] += list(range(n0, len(s.F)))
        if cf['tongue'] is not None:
            X = np.unique(np.round(src.P[cf['tongue']].reshape(-1, 3), 1), axis=0)
            along = (X - f['pa']) @ f['a']; tip = X[int(along.argmin())]
            angle = lambda p: math.atan2(float(radial(p) @ f['v']), float(radial(p) @ f['u']))
            turn = lambda a, b: (a - b + math.pi) % (2 * math.pi) - math.pi
            a_tip = angle(tip); a_ring = [angle(p) for p in ring]
            n = len(post_ids); k0 = min(range(n), key=lambda k: abs(turn(a_ring[k], a_tip)))
            # the two points where the tongue is widest behind the joint, one on each side of its tip
            back = [p for p, x in zip(X, along) if x < 0 and np.linalg.norm(p - tip) > 1.0]
            d = [turn(angle(p), a_tip) for p in back]
            wide = [back[int(np.argmin(d))], back[int(np.argmax(d))]] if back and min(d) < -0.3 and max(d) > 0.3 else []
            pts = [p + (grow - 1.0) * radial(p) for p in [tip] + wide]
            ids = s.ring(f'relief.{lower}.tongue', pts, (lower,), kind='relief', girth=0.0, centre=pts[0].tolist())
            it = ids[0]; inside = post_centre + ((tip - post_centre) @ f['a']) * f['a'] / 2
            before, mid, after = post_ids[(k0 - 1) % n], post_ids[k0], post_ids[(k0 + 1) % n]
            if turn(a_ring[(k0 + 1) % n], a_ring[k0]) < 0: before, after = after, before      # `after` : the side angles grow on
            n0 = len(s.F); kw = dict(flat=True, two=True, bias=TONGUE_BIAS)
            if wide:
                s.face([before, mid, ids[1]], inside, **kw); s.face([mid, it, ids[1]], inside, **kw)
                s.face([mid, after, ids[2]], inside, **kw); s.face([mid, ids[2], it], inside, **kw)
            else:
                s.face([before, mid, it], inside, **kw); s.face([mid, after, it], inside, **kw)
            for x in s.F[n0:]: x['free'] = True
            out['tongue_faces'] = list(range(n0, len(s.F)))
        return out

    def limb_factor(s, limb, bone, t, ends=(1.0, 1.0)):
        """Girth wanted over DR's girth at a place of a limb: the bone's own factor at mid-bone, the mean of the
        two bones' at the joint between them, `ends` at the two ends of the limb (what the neighbours keep)."""
        g = RU.LIMBS[limb]['girths']; fu, fl = s.factor.get(g[0], 1.0), s.factor.get(g[1], 1.0)
        mid = (fu + fl) / 2
        xs, ys = ((0.0, 0.5, 1.0), (ends[0], fu, mid)) if bone == 0 else ((0.0, 0.5, 1.0), (mid, fl, ends[1]))
        return float(np.interp(t, xs, ys))

    def limb(s, limb, side, ends=(1.0, 1.0), attach=None, inside=None):
        """The two tubes of a limb. attach: the loop of trunk vertices the limb joins (a shoulder socket, a crotch
        half-loop) ; then the first ring is half the limb's root piece (pelvis, or the shoulder piece, which gets a
        ring of its own at the shoulder joint) and half the upper bone. Returns the names of its rings, in order."""
        L = RU.LIMBS[limb]; P = dict(RU.LIMB_DEFAULTS[limb]); P.update(s.recipe.get(limb, {}))
        P.update(s.recipe.get(f'{limb}{RU.SIDE_SUFFIX[side]}', {}))
        sx = RU.SIDE_SUFFIX[side]; upper, lower = (p + sx for p in L['pieces'])
        fr = s.limb_frames(limb, side); n = int(P['sides'])
        ang = [math.radians(P['phase']) + 2 * math.pi * k / n for k in range(n)]
        flat = set(s.recipe.get('flat', []))

        P['start'] = s.limb_start(limb, fr)
        hem = P['end'] == 'hem'; hem_mask = None
        if hem:
            P['end'], hem_mask = s.hem(limb, side, fr)
            P['end'] -= 6.0 / fr[1]['length']                                         # a few millimetres inside the garment
        hem_from = P['end'] - 0.12
        cf = s.cuff(limb, side, fr, P, lower) if P['cuff'] else None
        if cf:
            P['post'] = cf['post']; whole = s.src.mask(L['parts'], side)
            cf['masks'] = (whole & ~cf['garment'], cf['cloth'], whole & ~cf['ornament'])     # upper bone and joint, edge ring, beyond

        worn = s.bracelets(limb, side, fr, P, lower) if P['bracelets'] and not hem else None
        if worn:
            P['end'] = worn['last']; st = list(P.get('stations') or [None, None]); st[1] = [*(st[1] or []), worn['before'], worn['first']]; P['stations'] = st

        tuck = s.tuck(limb, side, fr) if P['tuck'] else None
        if tuck: s.shafts = getattr(s, 'shafts', {}); s.shafts[side] = tuck['shaft']
        seams = s.limb_seams(limb, side, fr) if P['seams'] else None
        ang0 = ang

        def ring_at(bone, t, kind=None):
            ang = list(ang0)
            if seams:                                  # the vertex nearest to a seam of the garment's images sits on it
                for ts_, as_ in seams[bone]:
                    sa = math.radians(float(np.interp(t * fr[bone]['length'], ts_, as_)))
                    d_ = [abs((a_ - sa + math.pi) % (2 * math.pi) - math.pi) for a_ in ang]; k_ = int(np.argmin(d_))
                    if d_[k_] <= math.radians(25): ang[k_] = sa
            # near the hem, the garment alone: the foot inside it is another piece
            mask = hem_mask if hem and bone == 1 and t > hem_from else None
            if cf: mask = cf['masks'][0 if bone == 0 else 1 if kind == 'post' else 2]
            if worn: mask = worn['mask'] if bone == 1 and t >= worn['first'] else s.src.mask(L['parts'], side) & ~worn['mask']
            if P['opaque'] and not (worn and mask is worn['mask']): mask = (s.src.mask(L['parts'], side) if mask is None else mask) & (s.src.tblend == 0)
            if kind == 'start' and P['start_tilt']:
                f0 = fr[0]; q_ = math.radians(P['start_tilt']); a_, v_ = f0['a'] * math.cos(q_) + f0['v'] * math.sin(q_), f0['v'] * math.cos(q_) - f0['a'] * math.sin(q_)
                own = s.src.mask(L['hem'], side) & (s.src.tside == side); os_, cnt = np.unique(s.src.tobj[own], return_counts=True)
                sgn = -1.0 if side == 'D' else 1.0
                mask = np.isin(s.src.tobj, os_[cnt >= 0.2 * cnt.max()]) & ((s.src.P.mean(1)[:, 0] - s.src.joint(1)[0]) * sgn > 0)
                c = s.src.cut(mask, f0['pa'] + t * f0['length'] * f0['a'], a_, f0['u'], v_, radius=L['reach'] * s.scale)
            else: c = s.limb_cut(limb, side, bone, t, fr, mask=mask)
            if not c.ok: raise SystemExit(f'{s.src.key}: no cut of the {limb} {side} at bone {bone}, {t:.2f}')
            # bracelets are rigid: they take the wrist's factor all along, the muscle's would swell them
            want = c.girth * s.limb_factor(limb, bone, worn['last'] if worn and mask is worn['mask'] else t, ends)
            if (P['outline'] == 'box' and bone == 0 and kind != 'joint') or P['outline'] == 'boxall': return s.boxed(c, ang, want / c.girth), c, want
            return c.ring(ang, want), c, want

        # the middle rings. pick 'bend' : one after the other, where DR's ring is farthest from the straight tube
        # drawn between the rings already chosen ; 'fit' : the one that leaves the whole tube closest to DR (a lip
        # at the edge of a gauntlet is the farthest place, and a ring spent on it leaves the rest a plain cone)
        def mids(bone, lo, hi, k):
            if 'stations' in P and P['stations'][bone] is not None: return sorted(P['stations'][bone])
            # the two sides of the body get the same rings: the places chosen on the first side built serve the other
            # (DR's two legs are not quite alike, and a search on each put the rings 30 mm apart from one to the other)
            if not P['same_sides']: return _mids(bone, lo, hi, k)
            memo = s.__dict__.setdefault('_stations', {})
            if (limb, bone) in memo: return memo[(limb, bone)]
            memo[(limb, bone)] = out = _mids(bone, lo, hi, k); return out

        def _mids(bone, lo, hi, k):
            ts = np.linspace(lo, hi, 25); R = np.array([ring_at(bone, t, 'post' if j == 0 and bone == 1 else None)[0] for j, t in enumerate(ts)])
            chosen = [0, len(ts) - 1]

            def gap(i, ch):
                lo_i = max(c for c in ch if c <= i); hi_i = min(c for c in ch if c >= i)
                if lo_i == hi_i: return 0.0
                w = (ts[i] - ts[lo_i]) / (ts[hi_i] - ts[lo_i])
                return float(np.linalg.norm(R[i] - ((1 - w) * R[lo_i] + w * R[hi_i]), axis=1).mean())
            if P['pick'] == 'fit' and 0 < k <= 3:
                # the k stations together that leave the whole tube closest to DR: one after the other, the first
                # goes to the steepest place (under the shoulder) and the second beside it, and the round of a
                # biceps farther down is left to a straight cone
                import itertools
                best = min(itertools.combinations(range(1, len(ts) - 1), k),
                           key=lambda ch: sum(gap(j, [0, len(ts) - 1, *ch]) ** 2 for j in range(len(ts))))
                return sorted(float(ts[i]) for i in best)
            for _ in range(k):
                best = None
                for i in range(1, len(ts) - 1):
                    if i in chosen: continue
                    if P['pick'] == 'fit':
                        # the station that leaves the tube closest to DR all along it
                        e = -sum(gap(j, chosen + [i]) ** 2 for j in range(len(ts)))
                    else:
                        lo_i = max(c for c in chosen if c < i); hi_i = min(c for c in chosen if c > i)
                        w = (ts[i] - ts[lo_i]) / (ts[hi_i] - ts[lo_i])
                        e = float(np.linalg.norm(R[i] - ((1 - w) * R[lo_i] + w * R[hi_i]), axis=1).max())
                    if best is None or e > best[0]: best = (e, i)
                if best is None: break
                chosen.append(best[1])
            return sorted(float(ts[i]) for i in chosen[2:])

        root = L['root'].replace('*', sx) if attach is not None else None
        plan = []
        if root and L.get('root_ring') is not None: plan.append((0, L['root_ring'], (root,), 'root'))
        plan += [(0, P['start'], (root, upper) if root and P['start_weld'] else (upper,), 'start')]
        plan += [(0, t, (upper,), 'mid') for t in mids(0, P['start'], P['pre'], P['mids'][0])]
        plan += [(0, P['pre'], (upper,), 'pre'), (0, P['joint'], (upper, lower), 'joint'), (1, P['post'], (lower,), 'post')]
        plan += [(1, t, (lower,), 'mid') for t in mids(1, P['post'], tuck['hem'] if tuck else P['end'], P['mids'][1])]
        if tuck: plan += [(1, tuck['hem'], (lower,), 'hem'), (1, tuck['top'], (lower,), 'tuck')]
        plan += [(1, P['end'], (lower,), 'end')]
        if hem and P['hem_foot']:
            # the bottom of a trouser leg goes with the foot, as in DR (its cloth under 180 mm is weighed on the
            # foot's bone alone, half and half up to 260) and as Namco does (the foot row of Jin's uniform carries
            # the bottom of the trousers): the hem ring is the foot's, the ring above it half shin, half foot.
            # Rigid on the shin, the hem stood away from the shoe as soon as the ankle bent.
            beyond = L['pieces'][1].replace('shin', 'foot') + sx if limb == 'leg' else None
            if beyond:
                plan[-1] = (1, P['end'], (beyond,), 'end')
                if plan[-2][3] == 'mid': plan[-2] = (1, plan[-2][1], (lower, beyond), 'mid')
        names = []; prev = None
        if attach is not None:
            prev = (None, list(attach), np.mean([s.V[i]['p'] for i in attach], 0))
        for k, (bone, t, pieces, kind) in enumerate(plan):
            pts, c, want = ring_at(bone, t, kind)
            if tuck and kind in tuck['ends']: pts = tuck['ends'][kind]
            if kind == 'hem':
                f1 = fr[1]; grow = (math.pi / n) / math.sin(math.pi / n); out_ = []
                for q in pts:
                    a0 = math.atan2(float((q - f1['pa']) @ f1['v']), float((q - f1['pa']) @ f1['u'])); r_, d_ = tuck['edge'](a0)
                    out_.append(f1['pa'] + d_ * f1['a'] + r_ * grow * (math.cos(a0) * f1['u'] + math.sin(a0) * f1['v']))
                pts = np.array(out_)
            if hem and kind == 'end' and P['hem_loop']:
                if len(P['hem_loop']) != n: raise SystemExit(f'{s.src.key}: leg.hem_loop has {len(P["hem_loop"])} corners for a limb of {n} sides')
                f1 = fr[1]; G = s.src.P[hem_mask].reshape(-1, 3); x0 = s.src.joint(1)[0]; sgn = -1.0 if side == 'D' else 1.0
                pts = np.array([G[int(np.linalg.norm(G - np.array([x0 + sgn * x_, y_, z_]), axis=1).argmin())] for x_, y_, z_ in P['hem_loop']])
                if max(np.linalg.norm(q - [x0 + sgn * w_[0], *w_[1:]]) for q, w_ in zip(pts, P['hem_loop'])) > 15.0 * s.scale: raise SystemExit(f'{s.src.key}: a corner of leg.hem_loop is far from the garment {side}')
                r_ = pts - pts.mean(0); pts = pts[np.argsort(np.arctan2(r_ @ f1['v'], r_ @ f1['u']))]
            elif hem and kind == 'end':
                # a hem does not hang level: each vertex of the last ring goes down the bone to where the cloth
                # ends on its side (behind a heel a trouser leg trails lower than on the instep)
                f1 = fr[1]; G = s.src.P[hem_mask].reshape(-1, 3); c0 = c.world(c.c)
                tg = (G - f1['pa']) @ f1['a']; th = np.arctan2((G - c0) @ f1['v'], (G - c0) @ f1['u'])
                t0 = t * f1['length']; out_ = []
                for q in pts:
                    a0 = math.atan2(float((q - c0) @ f1['v']), float((q - c0) @ f1['u']))
                    near = (np.abs((th - a0 + math.pi) % (2 * math.pi) - math.pi) <= math.pi / n) & (tg >= t0 - 0.05 * f1['length'])
                    low_ = float(np.percentile(tg[near], 95)) if near.any() else t0
                    out_.append(q + max(0.0, low_ - t0) * f1['a'])
                pts = np.array(out_)
            name = f'{limb}{sx}.{k}'
            around = float(sum(np.linalg.norm(pts[i] - pts[(i + 1) % len(pts)]) for i in range(len(pts))))
            ids = s.ring(name, pts, pieces, limb=limb, side=side, bone=bone, t=round(float(t), 4), kind=kind,
                         dr_girth=round(c.girth, 1), girth=round(around, 1), centre=c.world(c.c).tolist())
            centre = np.array(s.rings[name]['centre'])
            if prev is not None:
                before = s.rings[prev[0]]['pieces'] if prev[0] else ()
                drawer = lower if (lower in pieces or lower in before) else upper if upper in pieces else root
                n0 = len(s.F); between = (prev[2] + centre) / 2; is_flat = drawer.rsplit('_', 1)[0] in flat
                mid = s.root_mid(limb, side, prev[1], ids, between, root) if kind == 'root' and P['root_mid'] else None
                if mid:
                    s.band(prev[1], mid, between, flat=is_flat); s.band(mid, ids, between, flat=is_flat)
                else: s.band(prev[1], ids, between, flat=is_flat)
                # the bands that hold a vertex of the root piece (from the trunk's socket to the ring after the one
                # welded to the limb) turn inside out when the root's bone and the limb turn far (a guard with the
                # shoulder brought forward): drawn from both sides, they leave no hole
                if P['root_two'] and root and (root in pieces or root in before or kind == 'root'):
                    for f in s.F[n0:]: f['two'] = True
                # the same for the two bands either side of the joint between the bones: bent far, its inside folds
                if P['joint_two'] and (kind == 'joint' or s.rings.get(prev[0], {}).get('kind') == 'joint'):
                    for f in s.F[n0:]: f['two'] = True
                if kind == 'tuck':                         # the underside of the cloth lies almost flat, and folds over the shaft on one side
                    for f in s.F[n0:]: f['two'] = True
                if hem and kind == 'end':                  # the last band of a trouser leg is cloth seen from inside too
                    for f in s.F[n0:]: f['two'] = True
                    if P['hem_lid']:
                        # the leg is closed under its hem (DR closes its trousers inside their waist the same way):
                        # open, a kick seen from below showed the other leg through the tube
                        n1 = len(s.F); up_ = centre - fr[1]['a'] * 40.0
                        if P['hem_lid'] is True:
                            for i_ in range(1, len(ids) - 1): s.face([ids[0], ids[i_], ids[i_ + 1]], up_, flat=True)
                        else:
                            q_ = np.array([s.src.joint(1)[0] + (-1.0 if side == 'D' else 1.0) * P['hem_lid'][0], *P['hem_lid'][1:]], float)
                            top_ = s.ring(name + '.lid', [q_], (beyond if P['hem_foot'] and beyond else lower,), kind='lid', centre=q_.tolist())[0]
                            for i_ in range(len(ids)): s.face([top_, ids[i_], ids[(i_ + 1) % len(ids)]], q_ - fr[1]['a'] * 40.0, flat=True)
                        s.hem_lids = getattr(s, 'hem_lids', {}); s.hem_lids[side] = list(range(n1, len(s.F)))
            if cf and kind == 'post':
                cf.update(s.cuff_relief(limb, side, fr, cf, lower, ids, centre, want / c.girth)); cf['ring'] = name
                s.cuffs[lower] = cf
            if worn and bone == 1 and t == worn['before']: worn['ring'] = name; s.worn[lower] = worn
            prev = (name, ids, centre); names.append(name)
        if P['loops']: s.loop(limb, side, fr, upper, ang)
        return names

    def loop(s, limb, side, frames, piece, ang, bone=0):
        """The band of a layer worn round a bone (rules.py, loops), if DR has one there."""
        src = s.src; f = frames[bone]; part = RU.PIECES[piece][1]
        sel = (src.tpart == part) & (src.tside == side) & (src.tblend == 1)
        if not sel.any(): return
        X = src.P[sel].reshape(-1, 3) - f['pa']; t = X @ f['a']; rad = X - t[:, None] * f['a']
        th = np.sort(np.arctan2(rad @ f['v'], rad @ f['u']))
        if float(np.max(np.diff(np.r_[th, th[0] + 2 * math.pi]))) > 2 * math.pi / 3: return        # a mark on one side: paint
        H = SP.hull(np.stack([rad @ f['u'], rad @ f['v']], 1)); c = SP.centroid(H)
        R = SP.on_hull(H, c, ang) - c; R = R * SP.perimeter(H) / max(SP.perimeter(R), 1e-9) + c
        ends = [float(np.percentile(t, 5)), float(np.percentile(t, 95))]; ids = []; centres = []
        for k, x in enumerate(ends):
            o = f['pa'] + x * f['a']; centre = o + c[0] * f['u'] + c[1] * f['v']
            ids.append(s.ring(f'loop.{piece}.{k}', o + R[:, :1] * f['u'] + R[:, 1:] * f['v'], (piece,), kind='loop',
                              girth=round(SP.perimeter(H), 1), dr_girth=round(SP.perimeter(H), 1), centre=centre.tolist()))
            centres.append(centre)
        n0 = len(s.F); s.band(ids[0], ids[1], (centres[0] + centres[1]) / 2, flat=True)
        for x in s.F[n0:]: x['two'] = True; x['free'] = True; x['bias'] = LOOP_BIAS
        s.loops[piece] = dict(mask=sel, faces=list(range(n0, len(s.F))), ends=ends, girth=SP.perimeter(H))

    def orient(s):
        """Makes every polygon of a connected surface turn the same way as its neighbours (a shared edge is run
        through in opposite directions by the two polygons), starting from the polygon of each surface that is
        surest to face out (the one farthest from the surface's centre, turned away from it) ; then each surface
        as a whole faces out (positive volume). The point given to `face` is only a first guess: on a twisted band
        (a shoulder, the crotch) it is wrong. Returns the number of polygons turned."""
        import collections
        F = s.F; edges = collections.defaultdict(list)
        for k, f in enumerate(F):
            if f['free']: continue                 # the solids and flaps of a cuff are turned when they are built
            v = f['v']
            for i in range(len(v)): edges[frozenset((v[i], v[(i + 1) % len(v)]))].append(k)
        def directed(f): return {(f['v'][i], f['v'][(i + 1) % len(f['v'])]) for i in range(len(f['v']))}
        seen = [f['free'] for f in F]; turned = 0
        for start in range(len(F)):
            if seen[start]: continue
            comp = []; queue = collections.deque([start]); seen[start] = True
            while queue:
                k = queue.popleft(); comp.append(k); dk = directed(F[k])
                for i in range(len(F[k]['v'])):
                    a, b = F[k]['v'][i], F[k]['v'][(i + 1) % len(F[k]['v'])]
                    for j in edges[frozenset((a, b))]:
                        if seen[j]: continue
                        if (a, b) in directed(F[j]): F[j]['v'] = F[j]['v'][::-1]; turned += 1
                        seen[j] = True; queue.append(j)
            # the surface as a whole: positive signed volume about its centre
            P = lambda i: s.V[i]['p']
            c = np.mean([P(i) for k in comp for i in F[k]['v']], 0); vol = 0.0
            for k in comp:
                v = F[k]['v']
                for t in range(1, len(v) - 1): vol += np.dot(P(v[0]) - c, np.cross(P(v[t]) - c, P(v[t + 1]) - c))
            if vol < 0:
                for k in comp: F[k]['v'] = F[k]['v'][::-1]
                turned += len(comp)
        return turned

    # ---- result
    def normals(s):
        """Vertex normals of the rest pose: area-weighted mean of the faces around each vertex."""
        N = np.zeros((len(s.V), 3))
        for f in s.F:
            P = [s.V[i]['p'] for i in f['v']]
            n = np.cross(P[1] - P[0], P[2] - P[0]) if len(P) == 3 else np.cross(P[2] - P[0], P[3] - P[1])
            for i in f['v']: N[i] += n
        N = SP.unit_rows(N)
        for i, v in enumerate(s.V):                      # a vertex laid in a face (a painted mark) is lit as that face is
            if 'like' in v: N[i] = unit(np.array(v['like'][1]) @ N[v['like'][0]])
        return N

    def triangles(s):
        """(triangles (m, 3, 3) of the rest pose, face number of each)."""
        T, of = [], []
        for k, f in enumerate(s.F):
            P = [s.V[i]['p'] for i in f['v']]
            for a, b, c in ([(0, 1, 2)] if len(P) == 3 else [(0, 1, 2), (0, 2, 3)]): T.append([P[a], P[b], P[c]]); of.append(k)
        return np.array(T, float).reshape(-1, 3, 3), np.array(of, int)

    def drawer(s, f, rank):
        return max({k for i in f['v'] for k in s.V[i]['pieces']}, key=lambda k: rank[k])
