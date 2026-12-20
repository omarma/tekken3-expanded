#!/usr/bin/env python3
"""Hand shapes for the cinematic engine: forms a model's pose table does not have.

A TTT1 hand row keeps 17 vertex lists from the relaxed hand to the fist (the
import keeps them all in the converted model, its table names four). A
cinematic's hand can do something else: spread fingers, one finger out
(Yoshimitsu's rock-paper-scissors in Roger's and Alex's endings). The PS2
capture keeps every finger node's rotation at every frame
(tools/ps2/ttt_to_cine.py, fingers), and the PS2 hand node has the frame and
the size of the TTT1 hand row (x along the fingers, knuckles near x = 100).
So the PS2 fingers move the model's own vertices:

- tools/data/ttt_hand_rings.json says which vertices of the row are each
  finger's rings (the thumb's two, the other fingers' three each, knuckle to
  tip), by index, per model file;
- a finger's hinge (axis and joint) is measured on the model: the rigid move
  of its first ring from the most open list to the fist;
- at a frame, each ring is carried as a rigid piece by the PS2 node of its
  segment: its centre at the model's own segment length along the PS2 bone,
  turned as the bone is from the ring's own bone in the open list;
- the vertices that are no ring (knuckles, palm) come from the model's own
  lists: for each finger, the list whose first ring is nearest the one just
  placed; a vertex blends its two nearest fingers' lists.

Nothing is stored in the repository but indices: the lists come from the
player's TTT1 import, the shapes are written into the .cine
(tools/ttt_cinematics.py, `hand-shapes`).

    python tools/ttt_hand_shapes.py <model.3dm> <data.json.gz> <actor> <hand>     # measures only
"""
import gzip, json, struct, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RINGS = ROOT / 'tools/data/ttt_hand_rings.json'
ROWS = (13, 17)                  # the hand rows of a model (hand 0, hand 1)
WRISTS = ('38', '63')            # the PS2 wrists of the capture's data
KEEP = 1.0                       # a new shape when a coordinate moved more than this since the last one


def position_list(d, at):
    """(vertices [[x, y, z]], size) of a position list: head, two borrow groups, the vertices, five
    groups of 9-bit fields three to a word and one of 2-bit fields sixteen to a word."""
    word = lambda o: struct.unpack_from('<I', d, o)[0]
    q = at + 4
    for _ in range(2):
        n = word(q)
        if n > 255: raise ValueError('not a position list')
        q += 4 + ((n + 3) & ~3)
    n = word(q)
    if not 0 < n <= 120: raise ValueError('not a position list')
    v = [list(struct.unpack_from('<3h', d, q + 4 + 8 * i)) for i in range(n)]
    q += 4 + 8 * n
    for g in range(6):
        c = word(q)
        if c > 255: raise ValueError('not a position list')
        q += 4 + 4 * ((c + 2) // 3 if g < 5 else (c + 15) // 16)
    return v, q - at


def model_lists(path, hand):
    """The vertex lists of a converted model's hand row, most open first: every list the file keeps
    between the table's first four entries when they are evenly laid (the 17 of the cabinet), else
    those four. None without a pose table."""
    import numpy as np
    d = Path(path).read_bytes()
    word = lambda o: struct.unpack_from('<I', d, o)[0]
    table = word(24 + 56 * ROWS[hand] + 52)
    if not table or table + 16 > len(d): return None
    entries = [word(table + 4 * i) for i in range(4)]
    try:
        _, size = position_list(d, entries[0])
        lo, hi = min(entries), max(entries)
        if all((e - lo) % size == 0 for e in entries) and (hi - lo) // size <= 40:
            at = [lo + k * size for k in range((hi - lo) // size + 1)]
        else: at = entries
        P = np.array([position_list(d, a)[0] for a in at], float)
    except (ValueError, struct.error): return None
    if np.linalg.norm(P[0], axis=1).mean() < np.linalg.norm(P[-1], axis=1).mean(): P = P[::-1]
    return P


def ring_map(stem):
    return json.loads(RINGS.read_text(encoding='utf-8'))['hands'].get(stem)


def node_frames(offsets, rotations):
    """The 15 finger nodes of one frame in the wrist's frame: (positions, rotations), row vectors
    (a node's rows are its axes: x along its bone, z its hinge)."""
    import numpy as np
    pos, rot = [], []
    for n in range(15):
        w, x, y, z = (v / 10000 for v in rotations[4 * n:4 * n + 4])
        local = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y)],
                          [2 * (x * y - w * z), 1 - 2 * (x * x + z * z), 2 * (y * z + w * x)],
                          [2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)]])
        R, p = (np.eye(3), np.zeros(3)) if n % 3 == 0 else (rot[-1], pos[-1])
        pos.append(np.array(offsets[n], float) @ R + p); rot.append(local @ R)
    return np.array(pos), np.array(rot)


def _rigid(A, B):
    """R, t with B ~ A R + t (row vectors)."""
    import numpy as np
    ca, cb = A.mean(0), B.mean(0)
    U, _, Vt = np.linalg.svd((A - ca).T @ (B - cb))
    R = U @ np.diag([1, 1, np.sign(np.linalg.det(U @ Vt))]) @ Vt
    return R, cb - ca @ R


def _axis(R):
    """The axis a rotation (row vectors) turns about, by the right-hand rule."""
    import numpy as np
    a = np.array([R[1, 2] - R[2, 1], R[2, 0] - R[0, 2], R[0, 1] - R[1, 0]])
    return a / np.linalg.norm(a)


def _frame(x, z):
    import numpy as np
    x = x / np.linalg.norm(x); z = z - (z @ x) * x; z = z / np.linalg.norm(z)
    return np.array([x, np.cross(z, x), z])


class Hand:
    """A model's hand row and its fingers' rings, ready to be shaped."""

    def __init__(s, P, fingers):
        import numpy as np
        s.P, s.fingers = P, fingers
        s.open, s.fist = P[0], P[-1]
        ringed = {v for f in fingers for r in f for v in r}
        if max(ringed) >= P.shape[1] or len(ringed) != sum(len(r) for f in fingers for r in f):
            raise ValueError('the ring map is not this hand\'s')
        s.free = [v for v in range(P.shape[1]) if v not in ringed]
        s.axis, s.joint, s.centres, s.bases = [], [], [], []
        for f in fingers:
            R, t = _rigid(s.open[f[0]], s.fist[f[0]])
            axis = _axis(R)
            c = s.open[f[0]].mean(0)
            # the point of the axis nearest the ring: fixed by x -> x R + t, in the plane across the axis through c
            joint = np.linalg.lstsq(np.vstack([np.eye(3) - R.T, axis[None]]), np.append(t, axis @ c), rcond=None)[0]
            s.axis.append(axis); s.joint.append(joint)
            s.centres.append([joint] + [s.open[r].mean(0) for r in f])
        # a free vertex follows its two nearest fingers (by their joints), the nearer the more
        d = np.array([[np.linalg.norm(s.open[v] - j) for j in s.joint] for v in s.free])
        s.near = np.argsort(d, axis=1)[:, :2]
        w = 1 / np.maximum(np.take_along_axis(d, s.near, 1), 1e-3) ** 2
        s.weight = w / w.sum(1, keepdims=True)

    def finger(s, k, pos, rot, sign):
        """Finger k's rings under the PS2 nodes of one frame: {vertex: position}. The thumb's two rings
        go with its last two nodes."""
        import numpy as np
        f, c = s.fingers[k], s.centres[k]
        first = 3 * k + (3 - len(f))
        at, out = c[0], {}
        for j, ring in enumerate(f):
            G = _frame(c[j + 1] - c[j], s.axis[k])
            F = _frame(rot[first + j][0], sign * rot[first + j][2])
            at = at + np.linalg.norm(c[j + 1] - c[j]) * F[0]
            for v in ring: out[v] = (s.open[v] - c[j + 1]) @ G.T @ F + at
        return out

    def nearest(s, k, placed):
        """The model's own list whose first ring of finger k is nearest the one placed: (index, distance)."""
        import numpy as np
        ring = s.fingers[k][0]
        target = np.array([placed[v] for v in ring])
        d = np.linalg.norm(s.P[:, ring] - target, axis=2).mean(1)
        return int(np.argmin(d)), float(d.min())

    def signs(s, spread, closed):
        """Which way each finger's PS2 hinge (its node's z) is the model's: the model's axis is the one
        its first ring closes about, the PS2 node's the one it turns about from the capture's most open
        hand to its most closed one."""
        out = []
        for k, f in enumerate(s.fingers):
            n = 3 * k + (3 - len(f))
            out.append(1 if _axis(spread[1][n].T @ closed[1][n]) @ closed[1][n][2] >= 0 else -1)
        return out

    def shape(s, pos, rot, signs):
        import numpy as np
        V = s.open.copy(); own = []
        for k in range(len(s.fingers)):
            placed = s.finger(k, pos, rot, signs[k])
            for v, p in placed.items(): V[v] = p
            own.append(s.nearest(k, placed)[0])
        for n, v in enumerate(s.free):
            V[v] = sum(s.weight[n][i] * s.P[own[s.near[n][i]]][v] for i in range(2))
        return np.round(V).astype(int)


def chirality(s, frames):
    """sy, sz: the PS2 hand's side against the model row's (a PS2 hand whose thumb is on the other
    side, or whose fingers close the other way round, is the row's mirror image), and the capture's
    most open and most closed frames. The thumb's side: its joint against the other fingers'. The
    way round: the axis the four fingers close about, the model's (its first rings from the open list
    to the fist) against the PS2's (its first nodes from the most open frame to the most closed)."""
    import numpy as np
    tips = [3 * k + 2 for k in range(1, 5)]
    closed = min(frames, key=lambda f: np.linalg.norm(f[0][tips], axis=1).mean())
    spread = max(frames, key=lambda f: np.linalg.norm(f[0][tips], axis=1).mean())
    ps2_z = spread[0][0, 2] - spread[0][[3, 6, 9, 12], 2].mean()
    own_z = s.joint[0][2] - np.mean([j[2] for j in s.joint[1:]])
    sz = 1.0 if ps2_z * own_z >= 0 else -1.0
    S = np.diag([1.0, 1.0, sz])
    ps2 = np.mean([_axis((spread[1][3 * k] @ S).T @ (closed[1][3 * k] @ S)) for k in range(1, 5)], axis=0)
    own = np.mean(s.axis[1:], axis=0)
    sy = 1.0 if ps2 @ own >= (ps2 * [-1, 1, -1]) @ own else -1.0      # an axis mirrored in y: -x, y, -z
    return sy, sz, spread, closed


def shapes(model, hand, fingers, first):
    """(vertex lists, steps [[frame, list index]]) of a model's hand under a PS2 wrist's fingers
    ({offsets, rotations per frame from `first`}), a new list each time a vertex moved more than KEEP;
    None when the model has no pose table or no ring map for this hand, or when the PS2 hand never moves."""
    import numpy as np
    entry = ring_map(Path(model).stem)
    if not entry or str(hand) not in entry: return None
    P = model_lists(model, hand)
    if P is None or P.shape[1] != entry[str(hand)]['vertices']: return None
    if all(q == fingers['rotations'][0] for q in fingers['rotations']): return None
    s = Hand(P, entry[str(hand)]['fingers'])
    frames = [node_frames(fingers['offsets'], q) for q in fingers['rotations']]
    sy, sz, spread, closed = chirality(s, frames)
    S = np.diag([1.0, sy, sz])
    frames = [(p @ S, r @ S) for p, r in frames]
    signs = s.signs(*((p @ S, r @ S) for p, r in (spread, closed)))
    lists, steps, last, cache = [], [], None, {}
    for n, (pos, rot) in enumerate(frames):
        key = tuple(fingers['rotations'][n])
        if key not in cache: cache[key] = s.shape(pos, rot, signs)
        V = cache[key]
        if last is None or abs(V - last).max() > KEEP:
            lists.append(V); steps.append([first + n, len(lists) - 1]); last = V
    return lists, steps


def main():
    import numpy as np
    model, data, actor, hand = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
    d = json.loads(gzip.decompress(Path(data).read_bytes()))
    a = d['actors'][actor]
    wrist = WRISTS[hand] if a.get('side', 0) == 0 else WRISTS[1 - hand]
    out = shapes(model, hand, a['fingers'][wrist], d['first'])
    if out is None: sys.exit('no shapes: no pose table, no ring map for this model, or a hand that never moves')
    lists, steps = out
    P = model_lists(model, hand)
    fist = min(lists, key=lambda V: np.linalg.norm(V, axis=1).mean())
    print(f'{len(lists)} shapes over {len(a["fingers"][wrist]["rotations"])} frames, {len(lists[0])} vertices')
    print(f'the most closed shape against the model\'s own fist: {np.linalg.norm(fist - P[-1], axis=1).mean():.1f} units a vertex '
          f'(worst {np.linalg.norm(fist - P[-1], axis=1).max():.1f})')


if __name__ == '__main__':
    main()
