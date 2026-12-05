#!/usr/bin/env python3
"""The wings of a DR fighter as DR builds them, and the poses DR plays them in.

DR draws a wing as one closed shell: a front face and a back face that share the vertices of their rim, both laid
flat on the same image (a position has one place on the image, whichever face reads it). The shell is skinned on a
chain of bones of the costume's own; its root is weighted on the chest. DR moves the chain with an animation pack of
its own (opening, beat) on top of the stance.

Shell      one wing: positions, places on the image, triangles of each face, the rim, weights
frames     the skin matrices of the stance, then of every frame of the pack
in_parent  a wing's positions in each of those frames, seen from the bone that carries the wings (the chest): what
           a list of positions of the engine holds, since the engine has no bone for a wing
"""
from __future__ import annotations

import sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'dr_body'), str(HERE.parent / 'study'), str(HERE.parent)]
import corpus as C, sheets as SH

SNAP = 0.1          # mm: two vertices of DR's mesh closer than this are one position of the shell


class Shell:
    """One wing of DR.

    V (n, 3) rest positions, mm ; uv (n, 2) texels of DR's image ; tri (m, 3) positions ; front (m,) True for the
    triangles of the face whose corners turn one way on the image, False for the other face ; rim: the positions
    both faces use ; rep (n,) a vertex of DR's mesh standing at each position (to pose it) ; own (n,) the share of
    its weight carried by the bones of the wing (0 = it moves with the body) ; image (h, w, 4), key: its number."""

    def __init__(s, body, tag: str, first_own: int):
        m = body.m; groups = body.M.mif(2)['groups']
        sel = np.array([tag in groups[g]['name'] for g in body.group])
        if not sel.any(): raise SystemExit(f'no object named *{tag}* in {body.M.name}')
        T = body.T[sel]
        s.tag = tag; s.key = body.M.gidx(m.objects[int(body.obj[sel][0])]['tag'], 0); s.image = body.M.image(s.key)
        h, w = s.image.shape[:2]; s.size = (w, h)
        index: dict = {}; rep = []; tri = []
        for t in T:
            row = []
            for v in t:
                k = tuple(np.round(m.V[v] / SNAP).astype(int))
                if k not in index: index[k] = len(rep); rep.append(int(v))
                row.append(index[k])
            tri.append(row)
        s.rep = np.array(rep); s.tri = np.array(tri); s.V = m.V[s.rep]; s.uv = m.UV[s.rep] * np.array([w, h], float)
        s.front = signed_area(s.uv[s.tri]) > 0
        used = [set(s.tri[s.front].ravel().tolist()), set(s.tri[~s.front].ravel().tolist())]
        s.rim = sorted(used[0] & used[1])
        J, W = m.J[s.rep], m.W[s.rep]
        s.own = np.where(J >= first_own, W, 0.0).sum(1) / np.maximum(W.sum(1), 1e-9)
        s.mesh = m

    def posed(s, S) -> np.ndarray:
        """The positions under the skin matrices S (None: at rest)."""
        return s.mesh.posed(S)[s.rep] if S is not None else s.V.copy()

    def mirror_of(s, other, tol=1.0) -> np.ndarray:
        """For each position of this wing, the position of `other` that is its mirror image across the fighter's
        middle plane (x = 0). Raises when the two wings are not mirror images of each other."""
        M = other.V * np.array([-1.0, 1.0, 1.0])
        d = np.linalg.norm(s.V[:, None] - M[None], axis=2); to = d.argmin(1)
        if d.min(1).max() > tol or len(set(to.tolist())) != len(s.V) or len(s.V) != len(other.V):
            raise SystemExit(f'{s.tag} and {other.tag} are not mirror images (worst {d.min(1).max():.1f} mm)')
        return to


def signed_area(P: np.ndarray) -> np.ndarray:
    """Signed areas of triangles given by their corners on the image, (m, 3, 2)."""
    a, b = P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]
    return (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) / 2


def frames(model, bones) -> list:
    """Skin matrices (joints, 4, 4), mm: the Practice stance first, then each frame of the soft-bone pack laid on
    it (opening, then one beat), as DR plays them."""
    import dr_poses as DP, dr_stance as GA
    name, costume = model.iso
    stance = GA.stance(C.disc(), name, images=40, costume=costume)
    def skin(mats):
        S = np.tile(np.eye(4), (model.skel.n, 1, 1))
        for j, g in enumerate(mats):
            if g is None: continue
            S[j, :3, 0], S[j, :3, 1], S[j, :3, 2] = g[0:3], g[3:6], g[6:9]; S[j, :3, 3] = np.array(g[9:12]) * C.WORLD
        return S
    return [skin(stance)] + [skin(a) for a in DP.wings(C.disc(), name, stance, list(bones), costume=costume)]


def pack_frames(model) -> list:
    """How many of the frames `frames` returns after the stance belong to each animation of the pack it plays, in
    order (Devil Jin: 11 of the opening, 24 of the beat: the beat is a loop, its last frame is followed by its
    first)."""
    import struct
    import dr_poses as DP, dr_model as DM, dr_iso as DI, dr_anim as AN
    name, costume = model.iso
    pack = DM.subfiles(C.disc().raw(DI.group_of(name, costume) + DI.GROUP['anims']))[4]; offs = AN.pack_offsets(pack)
    return [struct.unpack_from('<H', pack, offs[a])[0] - (2 if k == 0 else 1) for k, a in enumerate(DP.WINGS_ANIMS)]


def in_parent(shell: Shell, S, parent: int) -> np.ndarray:
    """The positions of the wing under S, brought back to the rest pose of the bone that carries the wings: a
    vertex that only follows that bone stays where it rests."""
    P = shell.posed(S); inv = np.linalg.inv(S[parent])
    return P @ inv[:3, :3].T + inv[:3, 3]
