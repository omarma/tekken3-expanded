#!/usr/bin/env python3
"""Non-guard poses of a Dark Resurrection character, from the ISO alone.

They replace the PPSSPP dumps of ppsspp_poses.py: same output (one folder per instant,
.json model from ge_dump.write_model), read by hands.py (key "fist") and wings.py (key
"wings.poses"), which match vertices by their rest position (not by bone number).

A single Practice simulation (dr_stance.Scene, P1 = character against Paul) up to the settled
guard, then branches from that state (game memory and soft bones copied):
- stance (guard): the next frame, as is;
- fist (fist): the same frame, fingers of both hands taken from the default hand pose table
  (the moveset's hand pack, dr_pose.hand_table) at the most closed pose (sum of the angles of the
  15 phalanges);
- jump (jump): the moveset's neutral jump (move "sJUMP_00_", key "jump" otherwise) played from the guard,
  one frame per instant; the soft bones (wings, chains, hair) follow through dr_mop. The transition
  blend (0x08928B1C, not transcribed for a move change) is cut: the first
  frame of the jump starts from the guard without a fade.

- wings (wings, --wings bone,...): DR's wing beat, animated and not simulated (wings(): soft-bone pack of
  the ISO, opening then beat), posed on the guard. The simulated jump does not open them: DR plays these
  animations on top of the physics.

Usage: dr_poses.py <character> <folder> [--images n] [--jump 54] [--name n] [--wings 111,112,...]
        -> <folder>/stance/t0000, fist/t0000, jump/tNNNN (NNNN = milliseconds since the start of the jump),
           wings/tNNNN (NNNN = pose of the wing table, 1..36)
"""
import argparse, copy, math, struct, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dr_iso as DI, dr_model as DM, dr_stance as GA, dr_pose as P, ge_dump as G

JUMP = 'sJUMP_00_'                 # neutral jump (Devil Jin: move 22, 50 frames)


def _mats(sc, R):
    n = sc.m.u32(GA.MODEL_J1 + 0x30)
    return [GA.floats_ge(R.words[j]) if j in R.words else None for j in range(n)]


def _move(m, p, name):
    """Address of the move with the given name in P1's relocated moveset."""
    H = m.u32(p + 0x50); a, n = m.u32(H + 0x1E0), m.u32(H + 0x1E4)
    for i in range(n):
        o = m.o(m.u32(a + 76 * i)); e = m.b.index(0, o)
        if bytes(m.b[o:e]).decode('latin1') == name: return a + 76 * i
    raise SystemExit(f'move {name} missing from the moveset')


def fist_index(table):
    """Most closed pose of the hand table: sum of the phalanges' rotation angles."""
    ang = [sum(2 * math.acos(min(1.0, abs(q[3]))) for q in pose) for pose in table]
    return max(range(len(ang)), key=lambda k: ang[k]), ang


def simulate(disc, character, images=DM.IMAGES, jump=54, name_jump=JUMP, costume=0):
    """{'stance': mats, 'fist': mats, 'jump': [mats...]} and the chosen hand pose."""
    sc = GA.Scene(disc, character, costumes=(costume, 0)); m, p = sc.m, GA.J1
    for i in range(images - 1): GA.image(m, mop=sc.mop, reset=i < 2)
    state = (bytes(m.b), copy.deepcopy(sc.mop))
    def resume():
        m.b[:] = state[0]; sc.mop = copy.deepcopy(state[1])
    out = {'stance': _mats(sc, GA.image(m, mop=sc.mop))}
    # fist: fingers forced to the most closed pose of the default table
    resume()
    pack_a = m.u32(p + 0x83C); pack = bytes(m.b[m.o(pack_a):m.o(pack_a) + 0x10000])
    k, ang = fist_index(P.hand_table(pack))
    table = P.hand_table(pack); true = P.hand_select
    P.hand_select = lambda *a, **kw: [list(q) for q in table[k]]
    try: out['fist'] = _mats(sc, GA.image(m, mop=sc.mop))
    finally: P.hand_select = true
    # jump: move set as the next one (new_move), without transition blend
    resume()
    m.set32(p + 0x320, _move(m, p, name_jump)); m.b[m.o(GA.CLOTH_BLEND)] = 0; m.set32(p + 0x7D8, 0)
    old = GA.new_move
    def new(m_, p_):                     # guard -> jump: new_move only accepts the guard
        if p_ == p and m_.u32(p_ + 0x320) != m_.u32(p_ + 0xC4): m_.set32(p_ + 0xC4, m_.u32(p_ + 0x320))
        return old(m_, p_)
    GA.new_move = new
    try: out['jump'] = [_mats(sc, GA.image(m, mop=sc.mop)) for _ in range(jump)]
    finally: GA.new_move = old
    return out, dict(main=k, angles=[round(a, 2) for a in ang])


WINGS_ANIMS = (1, 2)               # soft-bone pack: 1 = opening (13 frames), 2 = beat (25)


def wings(disc, character, stance, os_wings, anims=WINGS_ANIMS, costume=0):
    """DR's wing beat, from the ISO: the soft-bone animation pack (subfile 4 of the
    +9 container; Devil Jin: 5 animations of 6 scale / rotation pairs, one per wing bone) gives the
    local matrix of each bone (rotation, transposed like quat_matrix, and the bone's scale, children included)
    on the skeleton's translation. Animations: 0 rest (equal to the skeleton), 1 opening, 2 and 3
    looping beat, 4 closing. Returns a list of matrices per frame: opening then one beat
    (36 frames for Devil Jin, poses 1..36 of TTT1's wing table), on the guard (parent).
    Bone of pair k: the k-th wing bone (order of the MOP nodes)."""
    import numpy as np, dr_anim as AN
    nt, nd, sk = DM.files(disc, character, costume)
    K = DM.skeleton(sk); n = K['n']
    L = []
    for j in range(n):
        m = np.eye(4); m[:3, :3] = DM.rot(K['E'][j]); m[:3, 3] = K['T'][j]; L.append(m)
    B = [None] * n
    for j in range(n): B[j] = L[j] if K['par'][j] < 0 else B[K['par'][j]] @ L[j]
    ech = 1 / DM.WORLD
    def ge_to_mm(g):
        m = np.eye(4); m[:3, :3] = np.array(g[:9]).reshape(3, 3).T; m[:3, 3] = np.array(g[9:12]) / ech; return m
    def mm_to_ge(m):
        return [float(x) for x in m[:3, :3].T.reshape(-1)] + [float(x) * ech for x in m[:3, 3]]
    pack = DM.subfiles(disc.raw(DI.group_of(character, costume) + DI.GROUP['anims']))[4]
    types = AN.pack_types(pack); offs = AN.pack_offsets(pack)
    os_wings = sorted(os_wings)
    if len(types) != 2 * len(os_wings): raise SystemExit(f'{character}: {len(types)} bones in the soft-bone pack, '
                                                         f'{len(os_wings)} wing bones')
    frames = []
    for a in anims:
        an = pack[offs[a]:]; nf = struct.unpack_from('<H', an, 0)[0]
        frames += [AN.pose_types(an, f, types) for f in range(2 if a == anims[0] else 1, nf)]
    out = []
    for pose in frames:
        W = {}; M = list(stance)
        for k, j in enumerate(os_wings):
            sc, q = pose[2 * k], pose[2 * k + 1]
            R = np.array(P.quat_matrix(q, None))[:3, :3].T         # skeleton local (checked: animation 0)
            loc = np.eye(4); loc[:3, :3] = R @ np.diag(sc); loc[:3, 3] = K['T'][j]
            p = K['par'][j]
            Wp = W[p] if p in W else ge_to_mm(stance[p]) @ B[p]
            W[j] = Wp @ loc
            M[j] = mm_to_ge(W[j] @ np.linalg.inv(B[j]))
        out.append(M)
    return out


def write(disc, character, mats, out, name, costume=0):
    sel = DM.posed_draws(disc, character, mats, costume)
    return G.write_model(sel, out, name, source=f'ISO {character} (dr_poses)')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('character'); ap.add_argument('out', type=Path)
    ap.add_argument('--images', type=int, default=DM.IMAGES); ap.add_argument('--jump', type=int, default=54)
    ap.add_argument('--move-jump', default=JUMP); ap.add_argument('--name'); ap.add_argument('--costume', type=int, default=0)
    ap.add_argument('--iso', type=Path, default=DI.ISO)
    ap.add_argument('--wings', help='wing bones (ISO joints): DR animated wing beat')
    a = ap.parse_args()
    disc = DI.Disc(a.iso); name = a.name or a.character.lower().replace(' ', '_')
    res, info = simulate(disc, a.character, a.images, a.jump, a.move_jump, a.costume)
    print(f'{a.character}: fist = pose {info["main"]} of the hand table (angles {info["angles"]})')
    write(disc, a.character, res['stance'], a.out / 'stance' / 't0000', name, a.costume)
    write(disc, a.character, res['fist'], a.out / 'fist' / 't0000', name, a.costume)
    for i, M in enumerate(res['jump']):
        write(disc, a.character, M, a.out / 'jump' / f't{round(1000 * (i + 1) / 60):04d}', name, a.costume)
    if a.wings:
        A = wings(disc, a.character, res['stance'], [int(x) for x in a.wings.split(',')], costume=a.costume)
        for i, M in enumerate(A): write(disc, a.character, M, a.out / 'wings' / f't{i + 1:04d}', name, a.costume)
        print(f'wings: {len(A)} poses (opening, beat)')
    print(f'-> {a.out} (guard, fist, jump x {len(res["jump"])})')


if __name__ == '__main__':
    main()
