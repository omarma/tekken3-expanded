"""DR's finger movements on a fighter's hands, move by move (<Radical>-DR-hands-P<n>.bin, one file per model).

DR moves 15 bones per hand: a move plays a hand animation of the character's own pack (properties 0x814E both
hands, 0x814F hand 1, 0x8150 hand 0) or takes one of the moveset's fixed poses (0x814A, 0x814B, 0x814C, 0x814D its
defaults: pose 2 for hand 0, pose 1 for hand 1), reached in the frames the property gives. A TTT1 model has no
finger bone: its hand row keeps 17 vertex lists, from the open hand to the fist, all in the converted model
(tools/ttt_hand_shapes.py model_lists). So the vertices of a list are carried by DR's fingers, and the lists made
here, offline, are played by the engine (src/tekken3_dr_hand_shapes.c) on the frames of the pack's records.

dr/<key>/moveset/hands.json names, per model of the character (its button, 1 square .. 4 circle, 5 start), the vertices of
each finger's rings, by index alone: thumb first, each ring with the bone it ends (0 the bone after the knuckle ..
2 the fingertip's), or "<model> <side>" for the rings of another hand. Its "moves" names the moves dressed beside the
entrances and win poses, or says "all": every move of the pack that asks for a hand. Its "knuckles", optional, gives per
model how far DR's knuckles are moved along the hand (x), for a model whose hand starts elsewhere than DR's. Without the
file: nothing is written.

The method, per finger (Rig):
- the bones of the model are the lines from DR's knuckle to the centres of its rings; the 17 lists give the finger's
  own poses, four steps between two lists;
- DR's pose gives each bone its direction and its hinge (in the hand's frame, the same in both games: x along the
  fingers, y to the palm, z to the thumb), the finger keeps its own length, shared out between its bones as DR's;
- the skin starts from the list whose finger is nearest DR's (folded skin stays Namco's), each vertex moved by the
  bones it follows: a ring its bone, the rest of the hand the weights that explain the 17 lists best;
- along an animation the nearest list is chosen for the whole of it at once, so that it never jumps.

A model built with DR's hands (<Radical>-DR-handlists.txt beside it, hand_poses.py) needs no hands.json: its hand was made
on DR's skeleton (tools/psp/dr_hands/build.py), so the same build under a pose of DR gives its vertices (Built). Its table
has every fixed pose its moves ask for; the hand animations, which no table can hold, are what is written here: the
moves that play one.

The file (little endian): 'JHS1', u32 version 1 (a TTT1 model's) or 2 (a model with DR's hands), u32 record count n, u32 vertices of a hand (0 and 1), u32 lists of
each hand, u32 offset of each hand's lists (3 s16 a vertex), then n u32 offsets (0: the hands stay the game's), each
at u16 events, u16 frames of the blend from the hand shown before, then per event u16 frame, u16 list of hand 0, of
hand 1.
"""
import json
import struct
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
STEPS = 4                               # steps between two of the model's lists
SHARE = {3: (.48, .29, .23), 2: (.48, .52)}   # DR's bones in a finger's length (rings: three, or two under a glove)
STIFF = 2e-4                            # rad^2 a squared step of the model's lists costs along an animation
KEEP = 1.0                              # a new list when a coordinate moved more than this since the last one
TIP = 35.0                              # length of DR's last bone, which the skeleton does not give (mm)
POSE_BOTH, POSE_1, POSE_0, DEFAULTS, ANIM_BOTH, ANIM_1, ANIM_0 = 0x814A, 0x814B, 0x814C, 0x814D, 0x814E, 0x814F, 0x8150
DEFAULT = (2, 1)                        # DR's fixed poses at rest, hand 0 and hand 1
ANIM_FADE = 2                           # frames DR takes to reach a hand animation
CUT, MOVE_FADE = 1, 6                   # blend from the hand shown before: a scene starts on a cut, a move does not
SCENE = 'R80'                           # assemble.py's rule of the entrances and win poses
MIRROR = np.diag([1., -1., 1.])


def unit(v): return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def frame(d, h):
    """Axes (columns) of a bone: its direction, the third its hinge."""
    d = unit(d); h = unit(h - (h * d).sum(-1, keepdims=True) * d)
    return np.stack([d, np.cross(h, d), h], -1)


def rigid(A, B):
    """The rotation nearest A -> B (points in rows)."""
    U, _, Vt = np.linalg.svd((A - A.mean(0)).T @ (B - B.mean(0)))
    return (U @ np.diag([1, 1, np.sign(np.linalg.det(U @ Vt))]) @ Vt).T


def axis(R): return unit(np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]]))


def nnls(A, b, rounds=200):
    """Least squares with no negative weight (Lawson and Hanson's active set)."""
    G, c = A.T @ A, A.T @ b
    x, on = np.zeros(len(c)), np.zeros(len(c), bool)
    for _ in range(rounds):
        w = c - G @ x
        if on.all() or w[~on].max() <= 1e-9 * max(1., abs(c).max()): break
        on[np.where(~on, w, -np.inf).argmax()] = True
        while True:
            s = np.zeros(len(c)); s[on] = np.linalg.lstsq(G[np.ix_(on, on)], c[on], rcond=None)[0]
            if s[on].min(initial=1) > 0: break
            low = on & (s <= 0); a = (x[low] / (x[low] - s[low])).min()
            x = x + a * (s - x); on &= x > 1e-12; x[~on] = 0
        x = s
    return x


class Fingers:
    """DR's hands of a character: its fixed poses, its hand animations, and where a pose puts the finger joints."""

    def __init__(s, name):
        for p in (ROOT / 'tools/psp', ROOT / 'tools/psp/study'):
            if str(p) not in sys.path: sys.path.append(str(p))
        import corpus, dr_iso, dr_model, dr_pose
        s.pose, s.model = dr_pose, corpus.Model(f'{name} c0')
        s.table = s.model.hand_table
        parts = dr_model.subfiles(corpus.disc().raw(s.model.group + dr_iso.GROUP['anims']))
        s.pack = bytes(parts[1]) + bytes(64)      # the last keys are read a few bytes past the pack's end
        s.count = struct.unpack_from('<H', s.pack, 2)[0] if len(parts[1]) >= 8 else 0

    def frames(s, n): return struct.unpack_from('<H', s.pack, struct.unpack_from('<I', s.pack, 8 + 4 * n)[0] & ~1)[0]

    def animation(s, n, k): return s.pose.hand_pose(s.pack, n, float(min(k, s.frames(n) - 1)))

    def blend(s, a, b, t): return [s.pose.nlerp(p, q, t) for p, q in zip(a, b)]

    def world(s, hand, quats=None):
        """Joint positions (5, 3, 3) and rotations (5, 3, 3, 3), columns the joints' axes, in the hand's frame."""
        sk = s.model.skel; L = list(sk.L)
        if quats is not None:
            for j, m in s.model.hand_locals(**{('right', 'left')[hand]: quats}).items(): L[j] = m
        W = sk.worlds(L); H = np.linalg.inv(W[(10, 14)[hand]]); first = (55, 70)[hand]
        A = np.array([[H @ W[first + 3 * f + k] for k in range(3)] for f in range(5)])
        return A[..., :3, 3], A[..., :3, :3]


class Rig:
    """A model's hand under DR's fingers. lists: its vertex lists (n, vertices, 3), open first, of either hand; rings:
    per finger, thumb first, [[bone, [vertices]] ...] (a vertex named twice counts twice); along: DR's knuckles moved so
    far along the hand."""

    def __init__(s, fingers, hand, lists, rings, along=0):
        P = lists @ MIRROR if hand else lists
        s.fingers, s.hand, s.rings = fingers, hand, rings
        n, s.m = P.shape[:2]
        at = np.linspace(0, n - 1, (n - 1) * STEPS + 1); a = np.floor(at).astype(int).clip(0, n - 2)
        t = (at - a)[:, None, None]
        s.P = P[a] * (1 - t) + P[a + 1] * t; s.N = len(at)
        s.rest = fingers.world(0)[0] + [along, 0, 0]; knuckle = s.rest[:, 0]
        r3, r4 = fingers.world(0, fingers.table[3])[1], fingers.world(0, fingers.table[4])[1]
        s.thumb_hinge = axis((r4[0, 1].T @ r4[0, 2]) @ (r3[0, 1].T @ r3[0, 2]).T)   # from DR's open hand to its fist
        s.c, s.F, s.length, s.ends = [], [], [], []
        for f, rs in enumerate(rings):
            c = np.stack([np.tile(knuckle[f], (s.N, 1))] + [s.P[:, r].mean(1) for _, r in rs], 1)
            turn = [np.array([rigid(P[0][r], s.P[l][r]) for l in range(s.N)]) for _, r in rs]
            if f: hinge = np.tile([0, 0, 1.], (len(rs), 1))
            else:
                h = axis(turn[-1][-1] @ turn[-2][-1].T); hinge = np.array([q[-1].T @ h for q in turn])
            s.c.append(c)
            s.F.append(np.stack([frame(c[:, k + 1] - c[:, k], np.einsum('nij,j->ni', turn[k], hinge[k]))
                                 for k in range(len(rs))], 1))
            own = np.linalg.norm(np.diff(c[0], axis=0), axis=1)
            s.length.append(own if not f else own.sum() * np.array(SHARE[len(rs)]))
            # the thumb's rings end no bone: how far along DR's thumb each one is, as (bone, offset)
            bones = np.linalg.norm(np.diff(s.rest[f], axis=0), axis=1); far = np.cumsum(own)
            s.ends.append([(0, x) if x <= bones[0] else (1, x - bones[0]) if x <= bones.sum() else (2, x - bones.sum())
                           for x in far])
        s._weights()

    def _place(s, f, F, c, l):
        """Per bone of finger f, the move (R, t of the bone's end, t of its start) from list l to axes F, nodes c."""
        R = np.einsum('kij,klj->kil', F, s.F[f][l])
        return R, c[1:] - np.einsum('kij,kj->ki', R, s.c[f][l][1:]), c[:-1] - np.einsum('kij,kj->ki', R, s.c[f][l][:-1])

    def _weights(s):
        """What each vertex follows: a ring's its bone; the others the hand and the two fingers nearest them, by the
        weights that explain the model's lists best. Skin that is no ring turns with the first bone about its knuckle."""
        pick = np.arange(0, s.N, STEPS); open_ = s.P[0]
        own = {}
        for f, rs in enumerate(s.rings):
            for k, (_, r) in enumerate(rs):
                for v in r: own.setdefault(v, []).append((f, k))
        s.w = [np.zeros((s.m, len(rs))) for rs in s.rings]; s.still = np.zeros((s.m, 5))
        s.free = np.array([v not in own for v in range(s.m)])
        moves = [[s._place(f, s.F[f][l], s.c[f][l], 0) for l in pick] for f in range(5)]

        def away(p, f):
            best = np.inf
            for a, b in zip(s.c[f][0], s.c[f][0][1:]):
                e = b - a; u = np.clip((p - a) @ e / (e @ e), 0, 1); best = min(best, np.linalg.norm(p - a - u * e))
            return best
        for v in range(s.m):
            if v in own:
                for f, k in own[v]: s.w[f][v, k] += 1 / len(own[v])
                continue
            d = np.array([away(open_[v], f) for f in range(5)]); near = np.argsort(d, kind='stable')[:2]
            col, tag = [np.tile(open_[v], (len(pick), 1))], [None]
            for f in near:
                for k in range(len(s.rings[f])):
                    col.append(np.array([R[k] @ open_[v] + (start if not k else end)[k] for R, end, start in moves[f]]))
                    tag.append((f, k))
            A = np.stack([c.ravel() for c in col], 1); one = 500.
            w = nnls(np.r_[A, one * np.ones((1, A.shape[1]))], np.r_[s.P[pick, v].ravel(), one]); w /= w.sum()
            for x, g in zip(w[1:], tag[1:]): s.w[g[0]][v, g[1]] = x
            q = 1 / np.maximum(d[near], 1) ** 2
            s.still[v, near] = w[0] * q / q.sum()

    def target(s, quats):
        """A pose of DR: per finger the axes of the model's bones and their nodes."""
        p, r = s.fingers.world(s.hand, quats)
        if s.hand: p = p @ MIRROR; r = MIRROR @ r @ MIRROR
        out = []
        for f in range(5):
            rest = s.rest[f]; along = [unit(rest[1] - rest[0]), unit(rest[2] - rest[1])]; along.append(along[1])
            if f:
                n = len(s.rings[f])
                d = np.array([r[f, k] @ along[k] for k in range(n)]) * s.length[f][:, None]
                h = np.array([r[f, k][:, 2] for k in range(n)])
            else:
                node = [p[0, 0]] + [p[0, b] + r[0, b] @ along[b] * x for b, x in s.ends[0]]
                d = np.diff(np.array(node), axis=0); h = np.array([r[0, b] @ s.thumb_hinge for b, _ in s.ends[0]])
            start = s.c[f][0, 0]
            out.append((frame(d, h), np.concatenate([start[None], start + np.cumsum(d, 0)])))
        return out

    def shapes(s, poses):
        """The hand's vertices (poses, vertices, 3) along a run of DR poses, whole coordinates."""
        want = [s.target(q) for q in poses]; at = np.arange(s.N); price = STIFF * (at[:, None] - at[None]) ** 2
        lists = np.zeros((len(want), 5), int)
        for f in range(5):
            turn = np.einsum('nkij,tkij->tnk', s.F[f], np.array([w[f][0] for w in want]))
            cost = (np.arccos(np.clip((turn - 1) / 2, -1, 1)) ** 2).mean(2)
            best, back = cost[0], []
            for c in cost[1:]:
                q = best[None] + price; b = q.argmin(1); back.append(b); best = q[at, b] + c
            j = int(best.argmin()); lists[-1, f] = j
            for i in range(len(back) - 1, -1, -1): j = int(back[i][j]); lists[i, f] = j
        out = np.zeros((len(want), s.m, 3))
        for i, w in enumerate(want):
            for f in range(5):
                l = lists[i, f]; B = s.P[l]; R, end, start = s._place(f, *w[f], l)
                for k in range(len(s.rings[f])):
                    X = B @ R[k].T + end[k]
                    if not k: X[s.free] += start[0] - end[0]
                    out[i] += s.w[f][:, k:k + 1] * X
                out[i] += s.still[:, f:f + 1] * B
        return np.rint(out @ MIRROR if s.hand else out).astype(int)


class Built:
    """A hand made by tools/psp/dr_hands/build.py, as the model stores it. lists: {DR pose: its vertices in the model}."""
    OFF = 1.5                           # most units between the build and the model's lists (the model rounds twice)

    def __init__(s, builder, model, side, lists):
        s.hand = hand = builder.Hand(model, side); s.m = len(hand.own)
        if any(len(v) != s.m for v in lists.values()): raise ValueError("not the hand dr_hands/build.py makes")
        near = np.concatenate([hand.pose(hand.src.table[k])[hand.own] for k in lists])
        near = np.c_[near, np.ones(len(near))]; want = np.concatenate(list(lists.values()))
        s.to_model = np.linalg.lstsq(near, want, rcond=None)[0]         # the model's own frame and size
        s.off = float(abs(near @ s.to_model - want).max())
        if s.off > s.OFF: raise ValueError(f"not the hand dr_hands/build.py makes ({s.off:.1f} units off)")
        s.W = s._own_bones(builder)

    def _own_bones(s, builder):
        """The weights with each finger on its own bones. DR's combat mesh has a finger follow its neighbour's bones, and
        the fixed poses with it; its scene mesh has the 15 bones, and the hand animations move them apart."""
        W, f0 = s.hand.W.copy(), s.hand.src.f0
        number = {n: f for f, n in enumerate(builder.FINGERS)}
        drive = {number[f]: number[g] for f, g in s.hand.measures['follows'].items()}
        bones = lambda f: np.arange(f0 + 3 * f, f0 + 3 * f + 3)
        for i, name in enumerate(s.hand.names):
            kind, f = name[0], int(name[1])
            of = (f,) if kind in 'FP' and f else () if kind != 'K' else (max(f, 1), min(f + 1, 4))   # a knuckle: both sides
            if not of: continue
            held = sum(W[i, bones(g)] for g in {drive.get(f, f) for f in of})
            for g in {drive.get(f, f) for f in of}: W[i, bones(g)] = 0
            for f in of: W[i, bones(f)] += held / len(of)
        return W

    def shapes(s, poses):
        """The hand's vertices (poses, vertices, 3) along a run of DR poses, whole coordinates."""
        combat, s.hand.W = s.hand.W, s.W
        try: X = np.array([s.hand.pose(q)[s.hand.own] for q in poses])
        finally: s.hand.W = combat
        return np.rint(X @ s.to_model[:3] + s.to_model[3]).astype(int)


def timeline(fingers, properties, frames, cut=0):
    """DR's pose of each hand (15 quaternions) at each frame 0 .. frames - 1 of a move: its requests at their frames,
    reached in the frames they give; the defaults before the first. cut: the move's first frames, left out."""
    ask = {0: [], 1: []}
    for at, kind, value in properties:
        if at & 0x6000: continue                    # on a run of frames: no hand is asked for so
        at = max(at & 0x1fff, 1)                    # 0x8000: counted from the fighter's entry into the move
        if kind in (POSE_BOTH, POSE_1, POSE_0):
            for h in {POSE_BOTH: (0, 1), POSE_1: (1,), POSE_0: (0,)}[kind]: ask[h].append((at, 'pose', value >> 8, value & 0xff))
        elif kind == DEFAULTS:
            for h in (0, 1): ask[h].append((at, 'pose', DEFAULT[h], value & 0xff))
        elif kind in (ANIM_BOTH, ANIM_1, ANIM_0) and value & 0x4000:
            for h in {ANIM_BOTH: (0, 1), ANIM_1: (1,), ANIM_0: (0,)}[kind]: ask[h].append((at, 'anim', value & 0x3fff, ANIM_FADE))
    out = []
    for h in (0, 1):
        todo = sorted(ask[h], key=lambda q: q[0]); now = fingers.table[DEFAULT[h]]; row = []
        start, kind, number, fade, held = 0, 'pose', DEFAULT[h], 1, now
        for k in range(cut + frames):
            while todo and todo[0][0] <= max(k, 1):
                start, kind, number, fade = todo.pop(0); held = now
                if start == 1: start, fade = k, 1               # asked for as the move starts: there at once
            goal = fingers.table[number] if kind == 'pose' else fingers.animation(number, k - start)
            now = goal if k - start + 1 >= fade else fingers.blend(held, goal, (k - start + 1) / fade)
            row.append(now)
        out.append(row[cut:])
    return out


def kept(shapes):
    """(lists kept, the list shown at each frame): a new one when a coordinate moved more than KEEP."""
    lists, shown = [], []
    for s in shapes:
        if not lists or abs(s - lists[-1]).max() > KEEP: lists.append(s)
        shown.append(len(lists) - 1)
    return lists, shown


def asks(properties):
    """Whether a move asks for a hand, by a pose or an animation (timeline)."""
    return any(not at & 0x6000 and (kind in (POSE_BOTH, POSE_1, POSE_0, DEFAULTS)
                                    or kind in (ANIM_BOTH, ANIM_1, ANIM_0) and value & 0x4000) for at, kind, value in properties)


def animated(properties):
    """Whether a move plays a hand animation of the character's pack (timeline)."""
    return any(not at & 0x6000 and kind in (ANIM_BOTH, ANIM_1, ANIM_0) and value & 0x4000 for at, kind, value in properties)


def scenes(a, more=()):
    """{DR move: [records]} of the moves dressed with DR's hands: the character's entrances and win poses, and the
    moves named (`more`, or 'all': every move that asks for a hand). A move of more than 255 frames goes on in
    records of its own."""
    out = {}
    for d, rec in a.rec_of.items():
        name = a.m.names[d]
        scene = rec.rule == SCENE
        if scene or (asks(a.m.properties(d)) if more == 'all' else name in more):
            chain = [rec] + [r for r in a.pk.recs if r is not rec and getattr(r, 'source', None) == rec.source
                             and r.note.startswith(f'{rec.note}, from frame ')]
            out[d] = (scene, chain)
    return out


def data(records, moves, rigs, version=1):
    """The file of one model. moves: [(scene, [(record, frames)], [poses of hand 0, of hand 1])]."""
    lists, events = ([], []), {}
    for scene, chain, poses in moves:
        shown = []
        for h in (0, 1):
            new, order = kept(rigs[h].shapes(poses[h]))
            shown.append([len(lists[h]) + k for k in order]); lists[h].extend(new)
        at = 0
        for part, (record, frames) in enumerate(chain):
            run, last = [], None
            for k in range(frames):
                now = tuple(shown[h][min(at + k, len(shown[h]) - 1)] for h in (0, 1))
                if now != last: run.append((k, *now)); last = now
            events[record] = (CUT if scene or part else MOVE_FADE, run); at += frames
    head = 40 + 4 * records; body = bytearray(); table = [0] * records
    for record, (enter, run) in sorted(events.items()):
        table[record] = head + len(body)
        body += struct.pack('<2H', len(run), enter) + b''.join(struct.pack('<3H', *e) for e in run)
        body += bytes(-len(body) % 4)
    packed = [np.array(l, '<i2').tobytes() for l in lists]
    first = head + len(body); second = first + len(packed[0]) + -len(packed[0]) % 4
    fixed = struct.pack('<4s2I2I2I2I', b'JHS1', version, records, rigs[0].m, rigs[1].m, len(lists[0]), len(lists[1]), first, second)
    return b''.join((fixed + bytes(40 - len(fixed)), struct.pack(f'<{records}I', *table), bytes(body), packed[0],
                     bytes(second - first - len(packed[0])), packed[1]))


def models(key):
    """{model number: {'right': rings, 'left': rings}} and the moves beside the scenes (names, or 'all'), from hands.json."""
    f = ROOT / 'dr' / key / 'moveset' / 'hands.json'
    if not f.is_file(): return {}, ()
    d = json.loads(f.read_text(encoding='utf-8'))
    def rings(r):
        while isinstance(r, str): n, side = r.split(); r = d['models'][n][side]
        return r
    return {n: {side: rings(r) for side, r in m.items()} for n, m in d['models'].items()}, d.get('moves', ())


def knuckles(key):
    """{model number: how far DR's knuckles are moved along that model's hand}, from hands.json."""
    f = ROOT / 'dr' / key / 'moveset' / 'hands.json'
    return json.loads(f.read_text(encoding='utf-8')).get('knuckles', {}) if f.is_file() else {}


def requests(a, fingers, dressed):
    """data()'s moves: [(scene, [(record, frames)], [poses of hand 0, of hand 1])] of scenes()' records."""
    return [(scene, [(r.number, len(r.poses)) for r in chain],
             timeline(fingers, *a.m.untrimmed.get(d, (a.m.properties(d), 0))[:1], sum(len(r.poses) for r in chain),
                      a.m.untrimmed.get(d, (None, 0))[1]))
            for d, (scene, chain) in sorted(dressed.items())]


def hand_builder():
    """tools/psp/dr_hands/build.py under a name of its own (this chain has a build.py too)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('dr_hands_build', ROOT / 'tools/psp/dr_hands/build.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def stored(model, table):
    """[{DR pose: vertices}] of hand 0 and hand 1 of a converted model whose long table is `table` (hand_poses.lists)."""
    import ttt_hand_shapes as T
    d = Path(model).read_bytes(); word = lambda o: struct.unpack_from('<I', d, o)[0]
    return [{pose: np.array(T.position_list(d, word(word(24 + 56 * T.ROWS[h] + 52) + 4 * entry))[0], float)
             for pose, entry in table[h].items()} for h in (0, 1)]


def write_built(a, catalogue, out):
    """write() for the models built with DR's hands: the moves that play a hand animation."""
    import dr_profile, hand_poses
    radical = a.who['RADICAL']
    table = hand_poses.lists(catalogue, radical)
    if table is None or not dr_profile.profile(a.key, 'model').get('DR_PACK', {}).get('HANDS'): return []
    more = [a.m.names[d] for d in a.rec_of if animated(a.m.properties(d))]
    dressed = {d: (True, chain) for d, (_, chain) in scenes(a, more).items() if a.m.names[d] in more}
    if not dressed: return []
    fingers = Fingers(a.who['NAME'])                                # it opens the way to the study's modules
    import corpus
    builder = hand_builder()
    moves, made = requests(a, fingers, dressed), []
    for f in sorted(Path(catalogue).glob(f'{radical}-DR-arcade-P*.3dm')):
        n = int(f.stem.rsplit('-P', 1)[1]); model = corpus.Model(f"{a.who['NAME']} c{n - 1}")
        rigs = [Built(builder, model, h, lists) for h, lists in enumerate(stored(f, table))]
        body = data(len(a.pk.recs), moves, rigs, version=2)
        name = f'{radical}-DR-hands-P{n}.bin'
        (Path(out) / name).write_bytes(body); made.append((name, len(body)))
    return made


def write(a, key, catalogue, out):
    """The files of the character's models into `out`; [(file name, lists)]. A model the catalogue has not: skipped."""
    radical = a.who['RADICAL']
    for f in Path(out).glob(f'{radical}-DR-hands-P*.bin'): f.unlink()
    rings, more = models(key)
    if str(ROOT / 'tools') not in sys.path: sys.path.append(str(ROOT / 'tools'))
    if not rings: return write_built(a, catalogue, out)
    import ttt_hand_shapes
    fingers, moves, made, same, moved = None, None, [], {}, knuckles(key)
    for n, sides in sorted(rings.items()):
        model = Path(catalogue) / f'{radical}-Native-TTT1-arcade-P{n}.3dm'
        if not model.is_file(): continue
        lists = [ttt_hand_shapes.model_lists(model, h) for h in (0, 1)]
        if any(l is None or len(l) != 17 for l in lists): continue
        if moves is None:
            fingers = Fingers(a.who['NAME'])
            moves = requests(a, fingers, scenes(a, more))
        print_ = b''.join(l.tobytes() for l in lists) + json.dumps([sides, moved.get(n, 0)]).encode()
        if print_ not in same:
            rigs = [Rig(fingers, h, lists[h], sides[('right', 'left')[h]], moved.get(n, 0)) for h in (0, 1)]
            same[print_] = data(len(a.pk.recs), moves, rigs)
        name = f'{radical}-DR-hands-P{n}.bin'
        (Path(out) / name).write_bytes(same[print_]); made.append((name, len(same[print_])))
    return made
