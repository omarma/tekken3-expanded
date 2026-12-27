"""The normals a body is lit with, taken in the guard instead of the rest pose.

The engine lights every vertex a row draws with that row's matrix, a vertex of the neighbouring piece included. At a
joint the two rows light the same vertex from two normals; both come from the rest pose (arms out), so as soon as the
joint bends they turn apart and the light breaks along the joint in a straight line: pale triangles on the shoulders,
a darker rectangle on the belly. Here the body is posed first, the normals are read on the posed body, and each piece
is given the one normal turned back into its own frame: in that pose all the rows light the vertex alike.

Recipe key `lit` (body.json) :
  pose     which frame of the bench's selection (shared/poses-<fighter>.json: 1 is the guard, the default) ;
  colours  the most lit colours a row may have (default: write.MAX_COLOURS ; the engine's buffer holds 90) ;
  close    {"mm", "pieces", "from"} : two vertices of these pieces joined by an edge no longer than `mm`, above the height
           `from`, read one normal, the sum of theirs. Where a narrow step runs across bare skin (the foot of a neck, the
           top of a chest) one side faces up and the other forward: the light jumps over a few pixels, a line across the
           skin. Not used without the key.
Measured on a bare chest, difference of light between two rows at the same point, 0 to 255: 17.0 -> 1.6 in the guard,
23.3 -> 19.1 over 64 frames of sixteen moves (a mean of eight poses: 17.8, but 5.0 in the guard).
"""
from __future__ import annotations

import sys
from pathlib import Path
import numpy as np
import rules as RU
import write as WR
from shape import unit

HERE = Path(__file__).resolve().parent
ENGINE_COLOURS = 90


def turns(rig, pose):
    """{piece: (its turn from the rest pose to `pose`, its shift)}, in DR's world: a point v goes to turn v + shift."""
    import poses as PS
    anim, root_yaw = rig.anim(pose['move']); _, W = rig.skin(anim, pose['frame'], root_yaw); R, T0 = rig.rows(W)
    R0, p0, off = rig.rest_frames(); C = rig.C; at = {0: np.asarray(T0, float)}
    for r, parent in PS.ROW_PARENT.items(): at[r] = at[parent] + R[parent] @ off[r]
    out = {}
    for piece, r in zip(RU.PIECES, sorted(r for r in R0 if r)):
        turn = R[r] @ R0[r].T; out[piece] = (C.T @ turn @ C, C.T @ (at[r] - turn @ p0[r]))
    return out


def light(B, src, verts, spec):
    """Gives each vertex its `lit` normals, one per piece that draws it (write.write_3dmk). Returns the most lit
    colours a row may have."""
    sys.path.insert(0, str(HERE.parent / 'modelbench'))
    import shared as SO, poses as PS
    colours = int(spec.get('colours', WR.MAX_COLOURS))
    if not 0 < colours <= ENGINE_COLOURS: raise SystemExit(f'lit: a row holds at most {ENGINE_COLOURS} lit colours')
    SO.ensure(); rig = PS.Rig(src.key); sel = PS.load(rig.M.iso[0])
    if sel is None: raise SystemExit(f'{src.key}: no frames selected for the bench (modelbench/poses.py select)')
    T = turns(rig, sel['poses'][int(spec.get('pose', 1)) - 1])
    P = np.array([np.mean([T[p][0] @ v['p'] + T[p][1] for p in v['pieces']], axis=0) for v in verts]); N = np.zeros_like(P)
    rank = {p: RU.DRAW.index(rows[0]) for p, (rows, _, _) in RU.PIECES.items()}; drawn_by = [set() for _ in verts]
    for f in B.F:
        v = f['v']; piece = B.drawer(f, rank)
        N[v] += np.cross(P[v[1]] - P[v[0]], P[v[2]] - P[v[0]]) if len(v) == 3 else np.cross(P[v[2]] - P[v[0]], P[v[3]] - P[v[1]])
        for i in v: drawn_by[i].add(piece)
    if spec.get('close'):
        up = list(range(len(verts)))
        def top(i):
            while up[i] != i: i = up[i]
            return i
        near = spec['close']; may = [set(v['pieces']) <= set(near['pieces']) and v['p'][1] >= near.get('from', -1e9) for v in verts]
        for f in B.F:
            for a, b in zip(f['v'], [*f['v'][1:], f['v'][0]]):
                if may[a] and may[b] and np.linalg.norm(verts[a]['p'] - verts[b]['p']) <= float(near['mm']): up[top(a)] = top(b)
        groups = {}
        for i in range(len(verts)): groups.setdefault(top(i), []).append(i)
        groups = [g for g in groups.values() if len(g) > 1]
        for g in groups: N[g] = sum(unit(N[i]) for i in g if np.linalg.norm(N[i]) > 1e-9)
        print(f"lit: {len(groups)} narrow steps lit as one: {sorted(tuple(int(round(x)) for x in np.mean([verts[i]['p'] for i in g], 0)) + (len(g),) for g in groups)}")
    for i, v in enumerate(verts):                        # a vertex laid in a face keeps that face's normal
        if 'like' not in B.V[i] and np.linalg.norm(N[i]) > 1e-9: v['lit'] = {p: T[p][0].T @ unit(N[i]) for p in drawn_by[i]}
    return colours
