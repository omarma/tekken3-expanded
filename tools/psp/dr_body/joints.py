#!/usr/bin/env python3
"""The joints of a bare body, worked out in every pose: one light, and DR's own skin (last step of the model chain).

The engine draws a fighter as rigid pieces. A vertex two pieces share is halfway between its two positions, and each
piece lights it with its own matrix. On bare skin both show: the light breaks in straight lines at the neck and the
shoulders as soon as the two pieces turn apart (lit.py makes them agree in one pose, the guard), and a shoulder stands
in steps where DR's skin follows three to six bones. This step writes, beside the model, what the game needs to
work the joint out just before it draws a piece (src/tekken3_ttt1_joints.c):

  normals   a vertex of several pieces has one normal, the weighted sum of what it is in each: every piece that draws
            it lights it alike, in every pose ;
  points    the vertices of the shoulders and the upper arms follow a few pieces and three of the bones DR adds for the
            shoulder (its helper joints 35, 36, 37 and 41, 42, 43), fitted on DR's own skin over the fighter's moves.
            In the rest pose the vertices stay where the body recipe laid them ; only the motion is DR's.

    python tools/psp/dr_body/joints.py "<fighter> c<costume>" <model>.3dm

reads the body recipe's key `joints` and writes <model>.jnt ; it also sets the two-sided flag of the polygons of the
rows `two_sided` in <model>.3dm (none by default: `split` does better).
A model without the key has no file and is drawn as before.

Recipe key `joints` :
  helpers    the joints DR adds, by their number on the right side (35, 36, 37: the left side's are 41, 42, 43) ;
  poses, seed    how many poses of the moveset the fit reads, and the seed of the draw ;
  ridge      how strongly the fit holds to the vertex's own pieces ;
  radius     mm of DR's skin around a vertex that give its motion ;
  twist      [share, ...] : the twist of the shoulder is shared along the arm, `share` of the twist of the ring welded
             to the shoulder at each ring of the arm after it ;
  two_sided  rows whose quads are drawn from both sides ;
  split      pieces (shoulder, arm, forearm) whose quads are written as two triangles (tools/psp/dr_paint/part.py): each
             half of a quad the arm twists is then kept or dropped on its own, and none is drawn from both sides ;
  worn       {"lift": mm} : what an arm wears clear of its skin (an armband, its buckle: polygons that touch no vertex of the
             body) is carried by the skin under it, point for point, `lift` mm further out than the recipe laid it. Without
             the key it is fitted like skin, and its edges are taken for rings of the arm.
The defaults are DEFAULTS below.

The file, little-endian: 'JNT1', u16 helpers, points, terms, vertices, normals, normal terms ; helpers (u8 kind, chest
row, shoulder row, arm row, helper it leans on (255: none), 1 on the right, u16 0, 25 f32: frame 9, arm x 3, arm z 3, reach 3, up 3,
turn 4) ;
points (u16 first term, count) ; terms (u8 row or 0x80 + helper, u8 0, s16 weight * 4096, 3 s16 position * 16) ;
vertices (u32 offset in the .3dm, u8 row, u8 0, u16 point) ; normals (u32 offset, u8 row, u8 0, u16 first term, count,
0) ; normal terms (u8 row, u8 0, 3 s16 * 4096).
"""
from __future__ import annotations

import argparse, json, struct, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'modelbench'), str(HERE.parent / 'study'), str(HERE.parent),
                str(HERE.parents[1] / 'ttt1' / 'model')]
import simulate as SM
from fmt import row

PART_ROWS = (0, 1, 3, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19)      # the engine's part -> row table
SECOND = {1: 2, 3: 4, 19: 20}                                                      # a part's second mesh
HOST = {2: 1, 4: 3, 20: 19}
TWIN = {35: 41, 36: 42, 37: 43}
KIND = {35: 0, 41: 0, 36: 1, 42: 1, 37: 2, 43: 2}
SKIN = ('torso', 'shoulders', 'arm', 'forearm')
LIMBS = ((1, 11, 12, 13), (1, 15, 16, 17)); HEAD = 19                              # rows: chest, shoulder, arm, forearm
DEFAULTS = dict(helpers=[36, 37, 35], poses=420, seed=1, ridge=5.0, radius=25.0, twist=[0.85, 0.65], two_sided=[])
WEIGHT, UNIT = 4096, 16                                                            # the file's fixed point


# ---------------------------------------------------------------- the model as the engine assembles it
class Mesh:
    """Rows, own vertices, normals and polygons of an engine model, and the logical vertex of every slot:
    {(row, own vertex): weight}, whatever rows and exports it went through."""

    def __init__(s, m):
        s.m = m; active = [r for r in range(1, 21) if row(m, r)[1] > 2]
        s.order = [r for p in PART_ROWS[1:] for r in (p, SECOND.get(p)) if r in active]
        s.lists = {r: SM.vlist(m, r, False, 0) for r in s.order}
        s.V = {r: np.array([v[:3] for v in a['verts']], float).reshape(-1, 3) for r, a in s.lists.items()}
        s.slots = s._logical(); s.N = {}; s.corners = []
        for r in s.order:
            o = row(m, r)[0]; n = struct.unpack_from('<I', m, o + 12)[0]
            s.N[r] = np.array([struct.unpack_from('<3h', m, o + 16 + 8 * k) for k in range(n)], float).reshape(-1, 3) / 4096
            s._polygons(r)

    def vertex_at(s, r, i):
        """Byte offset of row r's own vertex i."""
        a = s.lists[r]; at = row(s.m, r - 1)[12] + 4
        for g in ('g1', 'g2'): at += 4 + (len(a[g]) + 3 & ~3)
        return at + 4 + 8 * i

    def normal_at(s, r, k): return row(s.m, r)[0] + 16 + 8 * k

    def _logical(s):
        cache, scratch, out = {}, [None] * 128, {}
        mean = lambda a, b: {k: a.get(k, 0) / 2 + b.get(k, 0) / 2 for k in {**a, **b}}
        for r in s.order:
            a = s.lists[r]; L = [scratch[b // 2 - 1] for b in a['g1']] + [cache.get(b // 2) for b in a['g2']]
            k, before = len(L), dict(cache)
            L += [{(r, i): 1.0} for i in range(len(a['verts']))]
            for group, fields in enumerate(a['tails'][:5]):
                for f in fields:
                    if k >= len(L): break
                    at = (f & 0xff) // 2
                    if group in (0, 1):
                        if f >> 8 and before.get(at) is not None: L[k] = mean(L[k], before[at])
                        if group == 0: cache[at] = L[k]
                    elif group == 3: cache[at] = L[k]
                    k += 1
            scratch[:len(L)] = L; out[r] = L
        return out

    def _polygons(s, r):
        """(row, slots, normal of each corner, offset of the flags, where each normal is written) of every polygon ;
        the flat ones have no normal of a corner."""
        p = row(s.m, r)[1]
        for family in range(4):
            n = struct.unpack_from('<I', s.m, p)[0]; p += 4; size = 12 if family == 3 else 8
            for i in range(n):
                w = struct.unpack_from('<3I' if family == 3 else '<2I', s.m, p)
                slot = [((w[0] >> b) & 0x1fc) // 4 for b in (0, 7, 14, 23)][:4 if family & 1 else 3]
                f = lambda v, b: ((v >> b) & 0x1fc) // 4 - 1
                place = {2: ((1, 0), (1, 7), (1, 16)), 3: ((1, 0), (2, 0), (2, 7), (2, 16))}.get(family, ())
                s.corners.append((r, slot, [f(w[k], b) for k, b in place], p + (4 if family & 1 else 0), [(p + 4 * k, b) for k, b in place])); p += size

    def carriers(s, r, slot):
        """((bone's row, weight), ...) of the vertex in a slot of row r, or None."""
        k = s.slots[r][slot] if slot < len(s.slots[r]) else None; share = {}
        for (p, _), w in (k or {}).items(): share[HOST.get(p, p)] = share.get(HOST.get(p, p), 0) + w
        return tuple(sorted(share.items())) or None

    def own_normals(s):
        """The builder merges the normals of a row that has too many: one normal may then serve a vertex other bones
        carry and one of the row's own, or two carried apart. Each carrying gets a normal of its own ; the row's own
        vertices take the nearest that is left, and a place is made, when one is missing, by merging the two nearest of
        the row's own. Returns how many corners changed."""
        changed = 0
        for r in s.order:
            own = ((HOST.get(r, r), 1.0),); used = {}
            for c, (row_, slots, index, _, place) in enumerate(s.corners):
                if row_ != r: continue
                for j, (slot, n) in enumerate(zip(slots, index)):
                    who = s.carriers(r, slot)
                    if who and 0 <= n < len(s.N[r]): used.setdefault(n, {}).setdefault(who, []).append((c, j))
            pool = [n for n, by in used.items() if set(by) == {own}]; near = lambda n, among: max(among, key=lambda q: (s.N[r][q] @ s.N[r][n], -q))
            def point(corners, n):
                for c, j in corners:
                    at, shift = s.corners[c][4][j]; w = struct.unpack_from('<I', s.m, at)[0]
                    struct.pack_into('<I', s.m, at, w & ~(0x1fc << shift) | (n + 1) * 4 << shift); s.corners[c][2][j] = n
                return len(corners)
            for n in sorted(used):
                by = used[n]
                if len(by) < 2: continue
                keep = sorted((w for w in by if w != own), key=lambda w: (-len(by[w]), w))
                if own in by and pool: q = near(n, pool); used[q][own] += by[own]; changed += point(by.pop(own), q)
                for who in keep[1:]:
                    if len(pool) < 2: break
                    a, b = max(((x, y) for i, x in enumerate(pool) for y in pool[:i]), key=lambda t: (s.N[r][t[0]] @ s.N[r][t[1]], t))
                    used[b][own] += used[a][own]; changed += point(used.pop(a)[own], b); pool.remove(a)
                    s.N[r][a] = s.N[r][n]; s.m[s.normal_at(r, a):s.normal_at(r, a) + 6] = s.m[s.normal_at(r, n):s.normal_at(r, n) + 6]
                    changed += point(by[who], a); used[a] = {who: by.pop(who)}
        return changed


# ---------------------------------------------------------------- poses
class Poses:
    """What the fit reads: the rows' frames, DR's helper joints and DR's skin over poses of the moveset, in the bench's
    world. DR's skin is brought onto the arm row: from the chest up the two skeletons are the same but for a shift."""

    def __init__(s, rig, body, mesh, helpers, count, seed):
        s.rig, s.C = rig, rig.C; s.R0, s.p0, _ = rig.rest_frames(); m = body.m
        s.off = {r: np.array(row(mesh.m, r)[3:6], float) for r in rig.row_parent}
        keep = np.isin(body.part, SKIN) & (body.blend == 0)
        used, inverse = np.unique(body.T[keep], return_inverse=True)
        s.tri, s.part, s.rest = inverse.reshape(-1, 3), body.part[keep], rig.to_bench(m.V[used])
        s.skin = object.__new__(type(m)); s.skin.V, s.skin.J, s.skin.W = m.V[used], m.J[used], m.W[used]
        frames = []
        for i, name, number, common in rig.moves():
            if common: continue
            try: n = rig.frames(rig.anim(i)[0])
            except (struct.error, IndexError, ValueError): continue
            frames += [(i, f) for f in range(4, n, 9)]
        pick = np.random.default_rng(seed).choice(len(frames), min(count, len(frames)), replace=False)
        s.frames = [frames[k] for k in pick]
        taken = [s.pose(*f, helpers) for f in s.frames]
        s.R = {r: np.stack([t[0][r][0] for t in taken]) for r in taken[0][0]}
        s.O = {r: np.stack([t[0][r][1] for t in taken]) for r in taken[0][0]}
        s.H = {j: np.stack([t[1][j] for t in taken]) for j in helpers}; s.D = np.stack([t[2] for t in taken])

    def pose(s, move, frame, helpers=(), skin=True):
        """({row: (rotation, origin)}, {helper: rotation}, DR's skin) of a frame of a move."""
        anim, yaw = s.rig.anim(move); S, W = s.rig.skin(anim, frame, yaw); R, root = s.rig.rows(W)
        w = {0: (R[0], np.asarray(root, float))}
        for r, p in s.rig.row_parent.items(): w[r] = (R[r], w[p][1] + w[p][0] @ s.off[r])
        arm = LIMBS[0][2]; shift = w[arm][1] - s.C @ W[s.rig.rj[arm]][:3, 3]
        return w, {j: s.C @ W[j][:3, :3] for j in helpers}, s.rig.to_bench(s.skin.posed(S)) + shift if skin else None


# ---------------------------------------------------------------- the shoulder's added bones, from the rows alone
def quaternion(M):
    """Rotation (columns) -> the game's quaternion (its matrices are the transposed of the usual writing)."""
    import dr_helpers as H
    L = np.eye(4, dtype=np.float32); L[:3, :3] = M.T
    return np.array(H.mat_quat(L), float)


def helper_block(rig, R0, joint, limb, side):
    """The constants of one helper: see the file's layout. K turns a joint's frame into its row's."""
    j7 = rig.rj[limb[1]]; L = rig.sk.L
    K = {r: R0[r].T @ rig.C @ np.array(rig.sk.B[rig.rj[r]], float)[:3, :3] for r in limb[:3]}
    frame = K[limb[0]] if KIND[joint] == 0 else K[limb[1]]
    up = np.array([0, np.sin(np.pi / 2), 0.0])                # rotX(-90 degrees) . z, in the chest joint's frame
    reach = K[limb[0]] @ (np.array(L[j7])[:3, 3] - np.array(L[joint])[:3, 3])
    a = np.radians(70 if side else -70)
    Rx = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0.]]); Rz = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    return np.concatenate([frame.ravel(), K[limb[2]][:, 0], K[limb[2]][:, 2], reach, K[limb[0]] @ up, quaternion(Rz @ Rx)])


def unit(v): return v / max(np.linalg.norm(v), 1e-12)


def qmul(a, b): return np.array([*(np.cross(a[:3], b[:3]) + b[:3] * a[3] + a[:3] * b[3]), a[3] * b[3] - a[:3] @ b[:3]])


def qmat(q):
    """The game's quaternion -> rotation (columns)."""
    x, y, z, w = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)],
                     [2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w)],
                     [2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)]])


def helper_turn(kind, side, k, R, O, lean, limb):
    """The rotation of a helper in the world from the rows' frames R, O: src/tekken3_ttt1_joints.c, line for line."""
    frame, ax, az, reach, up, q0 = k[:9].reshape(3, 3), k[9:12], k[12:15], k[15:18], k[18:21], k[21:25]
    chest, shoulder, arm = limb[:3]
    if kind == 0:
        x = unit(O[arm] - O[shoulder] + R[chest] @ reach); u = R[chest] @ up; z = unit(u - x * (x @ u))
        return np.stack([x, np.cross(z, x), z], 1)
    if kind == 1:
        F = R[shoulder] @ frame; a = F.T @ (R[arm] @ ax); M = qmat(q0); d = float(np.clip(M[:, 0] @ a, -1, 1))
        axis = unit(np.cross(a, M[:, 0]))
        def about(t): return np.array([*(axis * np.sin(t / 2)), np.cos(t / 2)])
        q = qmul(q0, about(np.arccos(d)))
        if d < 0:
            b = qmul(np.array([0, 0, 1.0, 0]), qmul(q0, about(-np.arccos(-d))))
            e = float(a @ M[:, 2]); t = min((-e if side else e) * 1.8849 + 1.8849, 1.0)
            if t > 1e-5: q = b * ((1 if b @ q >= 0 else -1) * (1 - t)) + q * t
            else: q = b
            q = q / max(np.linalg.norm(q), 1e-12)
        return F @ qmat(q)
    x = R[arm] @ ax; u = R[arm] @ az + lean[:, 2]; z = unit(u - x * (x @ u))
    return np.stack([x, np.cross(z, x), z], 1)


def helper_shift(rig, R0, joint, limb):
    """(row, point of that row) where the helper stands: (the shoulder's origin + a vector of the chest) for the first,
    a point of the shoulder or the arm for the others."""
    L = rig.sk.L; K = lambda r: R0[r].T @ rig.C @ np.array(rig.sk.B[rig.rj[r]], float)[:3, :3]; at = lambda j: np.array(L[j], float)[:3, 3]
    chest, shoulder, arm, forearm = limb
    if KIND[joint] == 0: return chest, shoulder, K(chest) @ (at(joint) - at(rig.rj[shoulder]))
    if KIND[joint] == 1: return shoulder, shoulder, K(shoulder) @ at(joint)
    return arm, arm, K(arm) @ (at(rig.rj[forearm]) / 2)


# ---------------------------------------------------------------- the fit
def frames_of(Q):
    """The frame of a triangle (.., 3, 3): first edge, normal, their product."""
    n = lambda e: e / (np.linalg.norm(e, axis=-1, keepdims=True) + 1e-9)
    u, v = n(Q[..., 1, :] - Q[..., 0, :]), n(np.cross(Q[..., 1, :] - Q[..., 0, :], Q[..., 2, :] - Q[..., 0, :]))
    return np.stack([u, v, np.cross(u, v)], -1)


class Fit:
    def __init__(s, P, mesh, spec, back):
        s.P, s.mesh, s.spec, s.back = P, mesh, spec, back
        g = np.linspace(0, 1, 7); s.grid = np.array([[1 - a - b, a, b] for a in g for b in g if a + b <= 1.0001])
        A = P.rest[P.tri]; s.samples = np.einsum('bk,tkx->tbx', s.grid, A).reshape(-1, 3); s.centre = A.mean(1)
        n = np.cross(A[:, 1] - A[:, 0], A[:, 2] - A[:, 0]); s.area = np.linalg.norm(n, axis=1); s.normal = n / (s.area[:, None] + 1e-9)
        whole = {r for limb in LIMBS for r in limb} | {HEAD}; outer = {limb[3] for limb in LIMBS}
        keys = {}
        for r, slots in mesh.slots.items():
            for k in slots:
                if k: keys[tuple(sorted(k.items()))] = 1
        s.keys = [k for k in keys if {q[0] for q, _ in k} <= whole and not {q[0] for q, _ in k} <= {HEAD} and not {q[0] for q, _ in k} <= outer]
        apart = s.apart() if spec.get('worn') else (); worn = [k for k in s.keys if k in apart]
        if worn: s.keys = [k for k in s.keys if k not in worn]
        s.target = {k: s.follow(k) for k in s.keys}
        for limb in LIMBS: s.share_twist(limb)
        s.points = [s.solve(k) for k in s.keys]
        if worn: by = {o['key']: o for o in s.points}; s.points += [s.carried(k, by) for k in worn]

    def apart(s):
        """The vertices of the polygons that touch none of the body's (its largest group of polygons that share vertices)."""
        up = {}
        def top(k):
            while up.setdefault(k, k) != k: k = up[k]
            return k
        for r, slots, *_ in s.mesh.corners:
            ks = [tuple(sorted(s.mesh.slots[r][x].items())) for x in slots if x < len(s.mesh.slots[r]) and s.mesh.slots[r][x]]
            for k in ks[1:]: up[top(k)] = top(ks[0])
        groups = {}
        for k in list(up): groups.setdefault(top(k), set()).add(k)
        body = max(groups.values(), key=len); return set(up) - body

    def carried(s, k, by):
        """A point worn on an arm: on the ray from the middle of the arm through the skin, between the two rings on either
        side of it. Middle and skin are sums of points already solved, so it keeps its place on the skin in every pose."""
        ((arm, i), _), = k; p = s.mesh.V[arm][i]; shoulder = next(limb[1] for limb in LIMBS if limb[2] == arm)
        at = lambda q: s.mesh.V[arm][next(j for (r, j), _ in q if r == arm)]; own = s.rings(shoulder, arm)[1]
        x = [np.mean([at(q)[0] for q in ring]) for ring in own]; a = int(np.clip(np.searchsorted(x, p[0]) - 1, 0, len(own) - 2)); t = float(np.clip((p[0] - x[a]) / (x[a + 1] - x[a]), 0, 1))
        def turn(ring): c = np.mean([at(q) for q in ring], 0); return sorted(ring, key=lambda q: np.arctan2(at(q)[2] - c[2], at(q)[1] - c[1]))
        A, B = turn(own[a]), turn(own[a + 1]); n = len(A)
        if len(B) != n: raise SystemExit(f'joints: worn: the rings {a} and {a + 1} of row {arm} have not as many points')
        B = min((B[j:] + B[:j] for j in range(n)), key=lambda B: sum(((at(q) - at(w))[1:] ** 2).sum() for q, w in zip(A, B)))
        ring = np.array([(1 - t) * at(q) + t * at(w) for q, w in zip(A, B)]); c = ring.mean(0); d = (p - c)[1:]; best = None
        for j in range(n):                                             # the side of the ring the ray leaves by
            e, f = (ring[j] - c)[1:], (ring[(j + 1) % n] - c)[1:]; M = np.array([e - f, d]).T
            if abs(np.linalg.det(M)) < 1e-9: continue
            u, v = np.linalg.solve(M, e)
            if v > 0 and -1e-6 <= u <= 1 + 1e-6: best = (j, float(np.clip(u, 0, 1)), v)
        if best is None: raise SystemExit(f'joints: worn: a point of row {arm} has no skin under it')
        j, u, v = best; out = float((np.linalg.norm(d) + s.spec['worn'].get('lift', 0.0)) / (np.linalg.norm(d) * v)); share = np.full(n, (1 - out) / n); share[j] += out * (1 - u); share[(j + 1) % n] += out * u
        terms = {}
        for q, w in [(q, w * (1 - t)) for q, w in zip(A, share)] + [(q, w * t) for q, w in zip(B, share)]:
            for r, weight, point in by[q]['terms']: o = terms.setdefault(r, [0.0, np.zeros(3)]); o[0] += w * weight; o[1] = o[1] + w * np.asarray(point)
        return dict(key=k, terms=[(r, *o) for r, o in terms.items()])

    def follow(s, k):
        """(path of the vertex on DR's skin, its height over the skin at rest, its place at rest): the vertex is laid on
        the nearest point of DR's rest skin (once the recipe's set_back is undone) and carried by the triangles round it."""
        P = s.P; x = sum(w * (P.R0[r] @ s.mesh.V[r][i] + P.p0[r]) for (r, i), w in k); best = None
        for share in (0, .5, 1.):
            q = x - share * s.back; e = np.linalg.norm(s.samples - q, axis=1); j = int(e.argmin())
            if best is None or e[j] < best[0] - 1.5: best = (e[j], j, q)
        _, j, q = best; t = j // len(s.grid); at = s.samples[j]; radius = s.spec['radius']; d = np.linalg.norm(s.centre - at, axis=1)
        near = np.nonzero((d < 1.5 * radius) & (s.normal @ s.normal[t] > .2))[0]
        if t not in near: near = np.append(near, t)
        w = np.exp(-.5 * (d[near] / radius * 1.5) ** 2) * s.area[near] + 1e-6; w /= w.sum(); Y = 0
        for n, share in zip(near, w):
            Q, rest = P.D[:, P.tri[n]], P.rest[P.tri[n]]
            Y = Y + share * (Q.mean(1) + np.einsum('fij,j->fi', frames_of(Q), frames_of(rest).T @ (q - rest.mean(0))))
        return Y, float((q - at) @ s.normal[t]), q

    def twist(s, ring, arm):
        """Per pose, how far the ring is turned about the arm's axis from its place at rest ; its points in the arm's
        frame about their mean, and that mean."""
        P = s.P; Y = np.stack([np.einsum('fji,fj->fi', P.R[arm], s.target[k][0] - P.O[arm]) for k in ring], 1)
        Z = np.stack([P.R0[arm].T @ (s.target[k][2] - P.p0[arm]) for k in ring]); c = Y.mean(1); Y = Y - c[:, None]; Z = Z - Z.mean(0)
        across = (Z[None, :, 1] * Y[..., 2] - Z[None, :, 2] * Y[..., 1]).sum(1)
        return np.arctan2(across, (Z[None, :, 1:] * Y[..., 1:]).sum((1, 2))), Y, c

    def rings(s, shoulder, arm):
        """The ring welded to the shoulder, then the arm's own rings in order from it."""
        root = [k for k in s.keys if {q[0] for q, _ in k} == {shoulder, arm}]
        if not root: return None, []
        x = lambda k: s.mesh.V[arm][next(i for (r, i), _ in k if r == arm)][0]
        own = sorted((k for k in s.keys if {q[0] for q, _ in k} == {arm}), key=lambda k: (abs(x(k) - x(root[0])), k)); out = []
        for k in own:
            if out and abs(x(k) - x(out[-1][-1])) < 8: out[-1].append(k)
            else: out.append([k])
        return root, out

    def share_twist(s, limb):
        """DR's skin takes the turn of the shoulder on a short length ; six corners a ring cannot, and the quads between
        two rings crossed. The rings after the welded one are turned by a share of its twist, their points sliding on
        DR's skin."""
        P = s.P; _, shoulder, arm, _ = limb; root, own = s.rings(shoulder, arm)
        if not s.spec['twist'] or not root: return
        first = s.twist(root, arm)[0]; near = np.isin(P.part, ('arm', 'shoulders', 'torso')); tri = P.tri[near]; along = np.linspace(-30, 30, 25)
        for share, ring in zip(s.spec['twist'], own):
            t, Y, c = s.twist(ring, arm); turn = share * first - t; co, si = np.cos(turn)[:, None], np.sin(turn)[:, None]
            Y = np.stack([Y[..., 0], co * Y[..., 1] - si * Y[..., 2], si * Y[..., 1] + co * Y[..., 2]], -1)
            Y = np.einsum('fij,fkj->fki', P.R[arm], Y + c[:, None]) + P.O[arm][:, None]; middle = np.einsum('fij,fj->fi', P.R[arm], c) + P.O[arm]
            height = np.array([max(s.target[k][1], 0) for k in ring])
            for f in range(len(Y)):
                axis = P.R[arm][f][:, 0]; out = Y[f] - middle[f]; out = out - np.outer(out @ axis, axis); out /= np.linalg.norm(out, axis=1, keepdims=True)
                skin = P.D[f][tri]; skin = skin[np.linalg.norm(skin.mean(1) - middle[f], axis=1) < 220]
                skin = np.einsum('bk,tkx->tbx', s.grid, skin).reshape(-1, 3); line = (Y[f][:, None] + along[None, :, None] * out[:, None]).reshape(-1, 3)
                d = np.sqrt(np.maximum((line ** 2).sum(1)[:, None] + (skin ** 2).sum(1) - 2 * line @ skin.T, 0).min(1)).reshape(len(ring), -1)
                Y[f] += (along[(d + .15 * abs(along)).argmin(1)] + height)[:, None] * out
            for i, k in enumerate(ring): s.target[k] = (Y[:, i], *s.target[k][1:])

    def frame(s, name):
        """(rotations, origins) of a row, or of a helper (its origin is folded into the rows: solve)."""
        if name < 200: return s.P.R[name], s.P.O[name]
        j = name - 200; limb = LIMBS[0 if j in TWIN else 1]; turned, base, at = helper_shift(s.P.rig, s.P.R0, j, limb)
        return s.P.H[j], s.P.O[base] + s.P.R[turned] @ at

    def solve(s, k):
        """dict(key, terms [(row or 200 + helper, weight, point)], before, after): the least squares of the vertex's
        path, held to the pieces it was drawn with."""
        P, H = s.P, s.spec['helpers']; Y, _, q = s.target[k]; far = {r for (r, i), _ in k}
        X = sum(w * (np.einsum('fij,j->fi', P.R[r], s.mesh.V[r][i]) + P.O[r]) for (r, i), w in k)
        side = 0 if far & set(LIMBS[0][1:]) else 1 if far & set(LIMBS[1][1:]) else int(np.linalg.norm(q - P.p0[LIMBS[0][2]]) >= np.linalg.norm(q - P.p0[LIMBS[1][2]]))
        chest, shoulder, arm, forearm = limb = LIMBS[side]
        if HEAD in far: rows = [chest, LIMBS[0][1], LIMBS[1][1], HEAD] + [200 + x for j in H for x in (j, TWIN[j])]
        else: rows = [chest, shoulder, arm] + ([forearm] if far & {arm, forearm} else []) + [200 + (TWIN[j] if side else j) for j in H]
        F = [s.frame(r) for r in rows]; base = F[0][1]
        A = np.concatenate([R for R, _ in F] + [(O - base)[:, :, None] for _, O in F[1:]], axis=2); n = len(rows)
        z = np.zeros(4 * n - 1)
        for (r, i), w in k:
            if r in rows:
                a = rows.index(r); z[3 * a:3 * a + 3] += w * s.mesh.V[r][i]
                if a: z[3 * n + a - 1] += w
        hold = np.r_[np.ones(3 * n), np.full(n - 1, 300.)]; M = A.reshape(-1, A.shape[2]); e = Y - base - np.einsum('fij,j->fi', A, z)
        z = z + np.linalg.solve(M.T @ M + s.spec['ridge'] * np.diag(hold ** 2), M.T @ e.reshape(-1))
        before, after = np.linalg.norm(X - Y, axis=1), np.linalg.norm(base + np.einsum('fij,j->fi', A, z) - Y, axis=1)
        w = np.r_[1 - z[3 * n:].sum(), z[3 * n:]]; terms = {r: [0.0, np.zeros(3)] for r in rows}
        for a, r in enumerate(rows):
            terms[r][1] = terms[r][1] + z[3 * a:3 * a + 3]
            if r < 200: terms[r][0] += w[a]; continue
            turned, stands, at = helper_shift(P.rig, P.R0, r - 200, LIMBS[0 if r - 200 in TWIN else 1])
            for x in (turned, stands): terms.setdefault(x, [0.0, np.zeros(3)])
            terms[turned][1] = terms[turned][1] + w[a] * at; terms[stands][0] += w[a]
        return dict(key=k, terms=[(r, *t) for r, t in terms.items()], before=float(before.mean()), after=float(after.mean()))


# ---------------------------------------------------------------- one light
def normals(mesh, guard):
    """[(row, index, [(row, turned normal)])] : a normal of a vertex that other bones than its row's carry, as the
    weighted sum of what it is on each in the pose the model was lit in. Where the vertex's own piece draws it too, every
    piece takes the normal that one has (the builder merges some): the light of the two meets."""
    G = {r: guard[HOST.get(r, r)][0] for r in mesh.order}; slot_of = {}
    for r, slots, index, _, _ in mesh.corners:
        for slot, n in zip(slots, index):
            k = mesh.slots[r][slot] if slot < len(mesh.slots[r]) else None
            if k and 0 <= n < len(mesh.N[r]): slot_of.setdefault((r, n), slot)
    out = []; point = lambda r, n: frozenset(mesh.slots[r][slot_of[r, n]].items()); home = {}
    alone = lambda r, n: set(dict(mesh.carriers(r, slot_of[r, n]))) == {HOST.get(r, r)}
    for r, n in sorted(slot_of):
        if alone(r, n): home.setdefault(point(r, n), G[r] @ mesh.N[r][n])
    for r, n in sorted(slot_of):
        share = dict(mesh.carriers(r, slot_of[r, n]))
        if alone(r, n): continue                                         # its own row's vertex: the engine lights it right
        world = home.get(point(r, n), G[r] @ mesh.N[r][n])
        out.append((r, n, [(p, w * (G[p].T @ world)) for p, w in sorted(share.items())]))
    return out


def guard_of(P, name):
    import poses as PS
    pose = PS.load(name)['poses'][0]
    return P.pose(pose['move'], pose['frame'], skin=False)[0]


# ---------------------------------------------------------------- the file
def pack(rig, R0, mesh, fit, lights, helpers):
    order = sorted(helpers, key=lambda j: (KIND[j], j)); number = {j: i for i, j in enumerate(order)}; h = bytearray()
    for j in order:
        side = int(j in TWIN); limb = LIMBS[1 - side]; lean = number.get(j - 1, 255) if KIND[j] == 2 else 255
        if KIND[j] == 2 and lean == 255: raise SystemExit(f'joints: helper {j} leans on {j - 1}, which the recipe does not name')
        h += struct.pack('<6BH25f', KIND[j], *limb[:3], lean, side, 0, *helper_block(rig, R0, j, limb, side))
    points, terms, vertices, table, parts = bytearray(), [], bytearray(), bytearray(), []
    small = lambda v, unit: [int(np.clip(round(float(x) * unit), -32768, 32767)) for x in v]
    for n, o in enumerate(fit.points):
        points += struct.pack('<2H', len(terms), len(o['terms']))
        for r, w, x in o['terms']:
            if np.abs(x).max() * UNIT > 32767: raise SystemExit(f"joints: a point of {o['key']} is out of the file's range")
            terms.append(struct.pack('<2B4h', r if r < 200 else 0x80 + number[r - 200], 0, *small([w], WEIGHT), *small(x, UNIT)))
        for (r, i), _ in o['key']: vertices += struct.pack('<I2BH', mesh.vertex_at(r, i), r, 0, n)
    for r, i, share in lights:
        table += struct.pack('<I2B2HH', mesh.normal_at(r, i), r, 0, len(parts), len(share), 0)
        parts += [struct.pack('<2B3h', p, 0, *small(v, 4096)) for p, v in share]
    head = struct.pack('<4s6H', b'JNT1', len(order), len(fit.points), len(terms), len(vertices) // 8, len(lights), len(parts))
    return bytes(head + h + points + b''.join(terms) + vertices + table + b''.join(parts))


def two_sided(m, mesh, rows):
    """The quads of these rows drawn from both sides ; returns how many changed."""
    n = 0
    for r, slots, _, at, _ in mesh.corners:
        w = struct.unpack_from('<I', m, at)[0]
        if r in rows and len(slots) == 4 and not w & 1 << 24: struct.pack_into('<I', m, at, w | 1 << 24); n += 1
    return n


def make(costume, path):
    import poses as PS, sheets as SH, shared as SO
    path = Path(path); key = ''.join(c for c in costume.rsplit(' c', 1)[0].lower() if c.isalnum())
    recipe = json.loads((HERE.parents[2] / 'dr' / key / 'model' / 'body.json').read_text(encoding='utf-8')); out = path.with_suffix('.jnt')
    out.unlink(missing_ok=True)
    if not recipe.get('joints'): return None
    spec = {**DEFAULTS, **recipe['joints']}; SO.ensure(); rig = PS.Rig(costume); rig.row_parent = PS.ROW_PARENT
    m = bytearray(path.read_bytes()); mesh = Mesh(m); moved = mesh.own_normals(); helpers = [x for j in spec['helpers'] for x in (j, TWIN[j])]
    P = Poses(rig, SH.Body(rig.M, 2, 0), mesh, helpers, int(spec['poses']), int(spec['seed']))
    back = rig.to_bench(np.array(recipe.get('set_back', {}).get('move', [0, 0, 0]), float))
    fit = Fit(P, mesh, spec, back); lights = normals(mesh, guard_of(P, rig.M.iso[0])); n = two_sided(m, mesh, spec['two_sided'])
    data = pack(rig, P.R0, mesh, fit, lights, helpers); path.write_bytes(m); out.write_bytes(data)
    print(f"joints: {len(fit.points)} points ({np.mean([o['before'] for o in fit.points if 'before' in o]):.1f} mm from DR's skin -> {np.mean([o['after'] for o in fit.points if 'after' in o]):.1f} over {len(P.frames)} poses), "
          f"{len(lights)} normals ({moved} corners given another), {n} quads two-sided, {len(data)} bytes")
    return dict(P=P, fit=fit, mesh=mesh, lights=lights, data=data, helpers=helpers, rig=rig)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0]); ap.add_argument('costume'); ap.add_argument('model')
    a = ap.parse_args(argv); make(a.costume, a.model)


if __name__ == '__main__': main()
