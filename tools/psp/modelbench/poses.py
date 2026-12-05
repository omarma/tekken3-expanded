#!/usr/bin/env python3
"""Poses of the bench: the same frame of a DR move, for the DR model (its own skin) and for a candidate in the
engine's format (18 animated rows).

    python tools/psp/modelbench/poses.py select Jin [--n 16]     picks the frames, writes shared/poses-jin.json
    python tools/psp/modelbench/poses.py frames Jin              the frames a model is built in, shared/landmarks-jin.json
    python tools/psp/modelbench/poses.py check Jin               the animation pose against the simulated stance
    python tools/psp/modelbench/poses.py check Jin --idle <Jin-DR-idle.poses>    the rows against an installed clip

DR side (`Rig.skin`): the animation's quaternions and the game's pass to local bone matrices (dr_pose.anim_pose,
pose_locales: 0x089AE50C, spine rebuilt from its fixed points), the shins on the knees the animation drives
(joints 29 / 30 -> 16 / 19), the helper joints the game computes from them (dr_helpers.helpers: shoulders, elbows,
buttocks, knees), the fingers from the fighter's hand pose table, then world matrices through the skeleton and
skin matrices (world x inverse bind). Not played: gaze towards the opponent, leg IK on the floor, soft bones
(own joints stay rigid on their parent). `check` measures what that leaves against dr_stance's stance.

Candidate side (`Rig.rows`): what the converted moveset gives the engine (dr_convert.Converter.frame): the world
rotation of each of the 18 rows is its DR joint's, in TTT1's world (basis C), times a constant per row (Q); it
is written as the 16-bit angles the runtime reads (dr_convert.ttt1_joints) and read back, so the candidate gets
the rotations the game would play, quantised. Both sides hang from the same root: DR's joint 1 is TTT1's row 0.

World of the bench: TTT1's (x right of the screen at yaw 0, y down, millimetres), i.e. C x DR's world.
"""
from __future__ import annotations

import argparse, copy, json, math, struct, sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shared as SO
import corpus as C, dr_iso as DI, dr_model as DM, dr_anim as A, dr_pose as P, dr_helpers as AI, dr_convert as DC

KNEES = DC.KNEES
ROWS, ROW_PARENT, ROW_BONE = DC.ROWS, DC.ROW_PARENT, DC.ROW_BONE


class Rig:
    """A DR costume ready to pose: model (study corpus), moveset, animation packs, calibration."""

    def __init__(s, costume='Jin c0'):
        s.M = M = C.Model(costume)
        s.sk = sk = M.skel
        raw = DM.skeleton_file(M.sub)
        s.scale = sk.scale
        s.rest_os, s.rest_eu = P.os_repos(raw)
        spl = next((x for x in M.sub if x[:10] == b'TK5 SPLJNT'), None)
        s.params = AI.Params(spl) if spl is not None else AI.Params()
        s.mot = M.moveset
        c = C.disc().raw(M.group + DI.GROUP['anims']); o, size = struct.unpack_from('<II', c, 4)
        s.packs = (c[o:o + size], C.disc().raw(DI.COMMON_ANIM))
        s.cal = cal = SO.calibration(M.iso[0])
        s.C = np.array(cal['C']); s.rj = {int(r): j for r, j in cal['row_joint'].items()}
        s.Q = {int(r): np.array(q) for r, q in cal['Q'].items()}
        s.fist = None

    # ---- moves
    def moves(s):
        """[(index, name, animation number, common pack?)] of the moveset."""
        mv = DI.HDR + DI.u32(s.mot, 0x1E0); out = []
        for i in range(DI.u32(s.mot, 0x1E4)):
            name = s.mot[DI.HDR + DI.u32(s.mot, mv + 76 * i):].split(b'\0')[0].decode('latin1')
            v = DI.u32(s.mot, mv + 76 * i + 8)
            out.append((i, name, v & 0x3FFF, bool(v & 0x8000)))
        return out

    def anim(s, i):
        """(animation bytes, root yaw flag) of move i (dr_convert.DRChar.move)."""
        mv = DI.HDR + DI.u32(s.mot, 0x1E0) + 76 * i
        v = DI.u32(s.mot, mv + 8)
        pack = s.packs[1] if v & 0x8000 else s.packs[0]
        return pack[A.pack_offsets(pack)[v & 0x3FFF]:], not DI.u32(s.mot, mv + 0x3C) >> 31

    def stance(s):
        """Index of the stance move: alias 1 of the moveset header (dr_stance, 0x08911934)."""
        return DI.u32(s.mot, 0xAC + 4)

    @staticmethod
    def frames(anim): return struct.unpack_from('<H', anim, 0)[0]

    # ---- DR pose
    def fist_pose(s):
        """Most closed pose of the default hand table (dr_poses.fist_index): the fist."""
        if s.fist is None:
            t = s.M.hand_table
            ang = [sum(2 * math.acos(min(1.0, abs(q[3]))) for q in pose) for pose in t]
            s.fist = t[max(range(len(ang)), key=lambda k: ang[k])] if t else False
        return s.fist or None

    def locals(s, anim, frame, root_yaw=True, hands=True):
        """Local matrix (4 x 4, column vectors) of every joint at an animation frame."""
        sk = s.sk
        q = P.anim_pose(anim, frame, root_yaw, (s.scale, s.scale, 0.0))
        os_ = P.pose_locales([list(x) for x in q], copy.deepcopy(s.rest_os), s.rest_eu)
        loc = [m.copy() for m in sk.L]
        for k, j in enumerate(P.OS_JOINT[:23]):
            if j is not None and j < sk.n: loc[j] = np.array(os_[k], dtype=float).T
        for twin, knee in KNEES.items(): loc[twin] = loc[knee].copy()
        if sk.n >= 55:
            # helper joints: the game's own pass on the locals as it stores them (columns as rows)
            Lg = AI.helpers(s.params, np.array([m.T for m in loc[:55]], dtype=np.float32))
            for j in (27, 28, *range(31, 55)): loc[j] = np.array(Lg[j], dtype=float).T
        if hands and s.fist_pose() is not None:
            for j, m in s.M.hand_locals(s.fist, s.fist).items(): loc[j] = m
        return loc

    def worlds(s, loc):
        """World matrices as the game's walk builds them (dr_stance.walk, 0x089A83C4): parent x local, except
        joints 27 / 28 (elbow helpers), which take the rotation of the upper arm (8 / 12) at the position of the
        forearm (9 / 13)."""
        n = s.sk.n; W = [None] * n
        for i in range(n):
            W[i] = loc[i] if s.sk.par[i] < 0 else W[s.sk.par[i]] @ loc[i]
            if i in (27, 28):
                a, b = ((8, 9), (12, 13))[i - 27]
                W[i] = W[a].copy(); W[i][:3, 3] = (W[a] @ loc[b])[:3, 3]
        return W

    def skin(s, anim, frame, root_yaw=True, hands=True):
        """(skin matrices (n, 4, 4) in DR's world, world matrices of the joints). In a fight the face joints
        (85..110) are not posed: the game sends them the head's matrix (0x089A8CCC)."""
        W = s.worlds(s.locals(anim, frame, root_yaw, hands))
        S = np.array([W[i] @ s.sk.IB[i] for i in range(s.sk.n)])
        if s.sk.n > 85: S[85:min(111, s.sk.n)] = S[6]
        return S, W

    # ---- candidate pose
    def rows(s, W, quantise=True):
        """({row: 3 x 3 world rotation in the bench's world}, root position) for the 18 animated rows."""
        R = {r: s.C @ W[s.rj[r]][:3, :3] @ s.Q[r] for r in ROWS}
        R = {r: DC.so3(m) for r, m in R.items()}
        if quantise:
            ch = [int(round(v)) & 0xffff for v in DC.ttt1_joints(R)]
            R = DC.ttt1_world([0, 0, 0] + ch)
        return R, s.C @ W[s.rj[0]][:3, 3]

    def to_bench(s, V):
        """Points (.., 3) of DR's world -> the bench's world."""
        return V @ s.C.T

    def rest_frames(s):
        """The frames a model of this fighter is built in to match the moveset it plays (decision of 2026-11-20:
        the calibration's frames, chest constant included): for each of the 18 rows, its rotation R0 and origin
        p0 in DR's rest pose (bench world), and its bone offset in its parent's frame. R0 = C x joint x Q ; the
        chest row pivots on the root, as in every TTT1 model. A vertex v of DR's rest pose goes into its row by
        R0^T (C v - p0). Computed by dr_skeleton.rest_frames, the one place that holds the rule (the skeleton
        sheets of C1 call it too): the shins sit on the knee twins and the feet follow, which the offsets carry."""
        import dr_skeleton as SK
        if any(s.rj[r] != SK.JOINT[SK.TTT1_ROW[r]] for r in ROWS):
            raise SystemExit(f"{s.cal['file']}: its rows are not on the joints of dr_skeleton.BONES")
        F = SK.rest_frames(s.sk, {SK.TTT1_ROW[r]: SK.so3(s.Q[r]) for r in ROWS})
        R0 = {r: DC.so3(s.C @ F[SK.TTT1_ROW[r]]['R']) for r in ROWS}
        p0 = {r: s.C @ F[SK.TTT1_ROW[r]]['origin'] for r in ROWS}
        off = {r: F[SK.TTT1_ROW[r]]['offset'] for r in ROW_PARENT}
        return R0, p0, off


# ---------------------------------------------------------------- frame selection
def descriptor(R):
    """Pose descriptor: the rows' rotations relative to the root row, as one vector."""
    R0 = R[0]
    return np.concatenate([(R0.T @ R[r]).ravel() for r in ROWS[1:]])


def select(rig, n=16, step=4):
    """n frames of the fighter's own moves, spread over the pose space: the stance first, then each next frame
    is the one farthest (largest row rotation difference) from those already taken. Candidates: every
    `step`-th frame of every distinct animation of the fighter's own pack (the common pack holds the hit
    reactions every fighter shares). Deterministic."""
    seen, cand = {}, []
    st = rig.stance(); mv = rig.moves()
    cand.append((st, mv[st][1], 0, rig.frames(rig.anim(st)[0])))
    for i, name, an, common in mv:
        if common or an in seen: continue
        seen[an] = i
        anim, root_yaw = rig.anim(i); nf = rig.frames(anim)
        for f in range(0, nf, step): cand.append((i, name, f, nf))
    D = []
    for i, name, f, nf in cand:
        anim, root_yaw = rig.anim(i)
        W = rig.worlds(rig.locals(anim, f, root_yaw, hands=False))
        D.append(descriptor(rig.rows(W, quantise=False)[0]))
    D = np.array(D)
    picked = [0]; d = np.linalg.norm(D - D[0], axis=1)
    while len(picked) < min(n, len(cand)):
        k = int(d.argmax()); picked.append(k); d = np.minimum(d, np.linalg.norm(D - D[k], axis=1))
    return [dict(move=cand[k][0], name=cand[k][1], frame=cand[k][2], frames=cand[k][3]) for k in picked], len(cand)


def load(fighter):
    """Frames of the bench for a fighter (shared/poses-<fighter>.json), or None."""
    f = SO.SHARED / f'poses-{SO.key(fighter)}.json'
    return json.loads(f.read_text(encoding='utf-8')) if f.exists() else None


# ---------------------------------------------------------------- checks
def angle(R): return float(np.degrees(math.acos(max(-1.0, min(1.0, (np.trace(R) - 1) / 2)))))


def check(rig, images=40):
    """The stance by the animation alone against dr_stance's simulated one (gaze, leg IK, soft bones, hands of
    the game): rotation and position gap of each skin matrix, both taken relative to the hips (joint 1)."""
    anim, root_yaw = rig.anim(rig.stance()); nf = rig.frames(anim)
    G = rig.M.guard(images)
    out = []
    best = None
    for f in range(nf):
        S, W = rig.skin(anim, f, root_yaw)
        rel = lambda X: np.linalg.inv(X[1]) @ X
        a, b = rel(S), rel(G)
        e = float(np.mean([angle(a[j][:3, :3].T @ b[j][:3, :3]) for j in (3, 8, 9, 12, 13)]))
        if best is None or e < best[0]: best = (e, f, a, b)
    e, f, a, b = best
    names = {1: 'hips', 3: 'chest', 4: 'pelvis', 5: 'neck', 6: 'head', 7: 'clavicle R', 8: 'arm R', 9: 'forearm R',
             10: 'hand R', 11: 'clavicle L', 12: 'arm L', 13: 'forearm L', 14: 'hand L', 15: 'thigh R', 16: 'shin R',
             17: 'foot R', 18: 'thigh L', 19: 'shin L', 20: 'foot L', 27: 'elbow helper R', 28: 'elbow helper L',
             31: 'chest helper', 35: 'shoulder helper R', 36: 'shoulder helper R', 37: 'arm helper R',
             38: 'forearm helper R', 39: 'wrist helper R', 40: 'wrist helper R', 47: 'buttock helper R',
             48: 'knee helper R', 49: 'shin helper R', 55: 'finger R', 70: 'finger L', 90: 'jaw'}
    print(f'stance animation, {nf} frames; closest frame to the simulated image {images}: {f}')
    for j, nm in names.items():
        if j >= rig.sk.n: continue
        ang = angle(a[j][:3, :3].T @ b[j][:3, :3])
        # position gap of the joint's own origin (bind position carried by each skin matrix)
        o = np.append(rig.sk.B[j][:3, 3], 1.0)
        gap = float(np.linalg.norm((a[j] @ o)[:3] - (b[j] @ o)[:3]))
        out.append((j, nm, ang, gap)); print(f'  joint {j:3} {nm:18} {ang:6.2f} deg {gap:7.1f} mm')
    return out


def check_idle(rig, path):
    """The candidate's row rotations against an installed stance clip (<Radical>-DR-idle.poses of a DR moveset
    pack: 57 unsigned 16-bit channels a frame, what the game plays): pose k of the clip is DR's frame k."""
    P = np.frombuffer(Path(path).read_bytes(), '<u2').reshape(-1, 57)
    anim, root_yaw = rig.anim(rig.stance()); n = min(len(P), rig.frames(anim))
    errs = []
    for k in range(0, n, 4):
        Wt = DC.ttt1_world(P[k].tolist())
        R, _ = rig.rows(rig.skin(anim, k, root_yaw)[1])
        errs.append([angle(Wt[r].T @ R[r]) for r in ROWS])
    e = np.array(errs)
    print(f'{path}: {len(P)} poses, stance animation {rig.frames(anim)} frames ; {len(e)} frames compared, 18 rows: '
          f'mean gap {e.mean():.3f} deg, largest {e.max():.3f} deg (row {ROWS[int(e.max(0).argmax())]})')
    return float(e.max())


def write_frames(rig):
    """shared/landmarks-<fighter>.json: Rig.rest_frames, with what each row's frame owes to the calibration."""
    R0, p0, off = rig.rest_frames()
    rows = {}
    for r in ROWS:
        plain = DC.so3(rig.C @ rig.sk.B[rig.rj[r]][:3, :3] @ np.round(rig.Q[r]))       # the same without the fitted part of Q
        rows[str(r)] = dict(joint=rig.rj[r], parent=ROW_PARENT.get(r), rotation=np.round(R0[r], 6).tolist(),
                            position=np.round(p0[r], 3).tolist(),
                            offset=np.round(off[r], 3).tolist() if r in off else [0.0, 0.0, 0.0],
                            calibration_deg=round(angle(plain.T @ R0[r]), 3))
    d = dict(fighter=rig.M.iso[0], costume=rig.M.iso[1], calibration=rig.cal['file'], scale=rig.scale,
             world='bench world = C x DR world (x, y down, millimetres) ; vertex of the rest pose -> row: rotation^T (C v - position)',
             C=np.round(rig.C, 6).tolist(), rows=rows)
    f = SO.SHARED / f'landmarks-{SO.key(rig.M.iso[0])}.json'
    f.write_text(json.dumps(d, indent=1) + '\n', encoding='utf-8', newline='\n')
    for r in ROWS:
        w = rows[str(r)]
        print(f"  row {r:2} joint {w['joint']:2} offset {np.array(w['offset']).round(1).tolist()} calibration {w['calibration_deg']:.2f} deg")
    print('->', f, '; the skeleton sheet of the fighter carries the same frames: rerun tools/psp/dr_skeleton.py after a new calibration')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('cmd', choices=('select', 'check', 'moves', 'frames'))
    ap.add_argument('fighter'); ap.add_argument('--costume', type=int, default=0)
    ap.add_argument('--n', type=int, default=16); ap.add_argument('--step', type=int, default=4)
    ap.add_argument('--idle', help='check: an installed <Radical>-DR-idle.poses to compare the rows with')
    a = ap.parse_args(argv)
    rig = Rig(f'{a.fighter} c{a.costume}')
    if a.cmd == 'moves':
        for i, name, an, common in rig.moves():
            anim, _ = rig.anim(i); print(i, name, an, 'common' if common else 'own', rig.frames(anim))
    elif a.cmd == 'frames':
        SO.ensure(); write_frames(rig)
    elif a.cmd == 'check':
        if a.idle: check_idle(rig, a.idle)
        else: check(rig)
    else:
        SO.ensure()
        sel, total = select(rig, a.n, a.step)
        f = SO.SHARED / f'poses-{SO.key(a.fighter)}.json'
        f.write_text(json.dumps(dict(fighter=a.fighter, costume=a.costume, step=a.step, candidates=total, poses=sel),
                                indent=1) + '\n', encoding='utf-8', newline='\n')
        for p in sel: print(f"  move {p['move']:4} {p['name']:24} frame {p['frame']:3} / {p['frames']}")
        print(f'{len(sel)} frames out of {total} candidates -> {f}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
