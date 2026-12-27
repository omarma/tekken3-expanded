"""R509: DR's raised shoulders on a TTT1 body whose clavicles are longer than DR's.

The converted clips hold rotations: a bone turned by DR's angle lifts the arm by its length times the sine of the
angle. The clavicle of a DR fighter may be much shorter than the one its TTT1 model has, and the same angle then
raises the shoulder that much further: a guard held with the shoulders at the ears. So the rise is counted in the
length of DR's bone:

- the rise is the clavicle's angle above the line square to the spine, in the chest's frame. It is multiplied by
  ratio = DR's length / the body's, up to EASE[0] degrees; from there to EASE[1] the angle is given back little by
  little, and past it left whole: a shoulder that goes up with a raised arm goes as far in the TTT1 fighter's own
  clips, on the same body (measured on every frame of them), and a rising punch keeps its height;
- nothing else moves: a lowered shoulder is left as it is, the clavicle keeps its bearing around the spine (a punch
  loses no reach), the arm, the forearm and the hand keep DR's rotations in the world;
- a clip that is the fighter's own TTT1 clip re-encoded was made for this very body: left whole. DR keeps many of
  them (over half of the first two fighters' moves), and nothing lies between the two kinds: under 1 degree or over 12;
- the clips the opponent alone plays (reactions, held victims) are for another body: left whole.

Nothing is written in a profile: the lengths are read in DR's skeleton and in the fighter's TTT1 models of the
catalogue. No effect with a ratio of 1 or more, and for a fighter drawn by a DR model. DR_PACK SHOULDERS=False in a
profile leaves the rule out.

It runs on the finished pack, after every choice that compares clips (the base's pairing, the throws' turns): the same
records, lists and numbers with or without it, and the caches of converted clips hold DR's poses as they are.

R512, for a profile that asks for it (DR_PACK WIN_SHOULDERS, units): the shoulders of the win poses. A TTT1 upper arm is
rigid, where DR's skin bends: turned out or held away from the body, its top stands over the collar in a point, though
the clavicle is as low as DR's, and a win pose is filmed close. There the clavicles go down until the arm's top is
that many units under the collar, plus DR's own rise when it raises the shoulder: frame by frame, never up, MOST at
most, evened over the frames around. The arms keep DR's rotations in the world, as above; no other clip is touched.
"""
import collections
import math
import struct
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import jmv
import pack as P

EASE = (15.0, 45.0)     # degrees of rise: DR's length counted in full up to the first, not at all from the second on
SAME = 3.0              # degrees: under it on the arms' first rows, a clip is the fighter's TTT1 one
SIDES = (11, 15)        # the clavicles' rows; the upper arm is the row after
CHEST = 1
MOST = 30.0             # degrees: R512 turns a clavicle down by this at most
EVEN = 8.0              # frames: the spread of the mean that evens R512's angle
UNIT = 2 * math.pi / 65536


# ---------------------------------------------------------------- the bodies

def clavicles(model):
    """The clavicles' lengths in a TTT1 model (.3dm bytes): the offset of each upper arm's row from its parent."""
    return [float(np.linalg.norm(struct.unpack_from('<3i', model, 24 + 56 * (r + 1) + 12))) for r in SIDES]


def bodies(catalogue, radical):
    """The clavicles of each TTT1 model that plays this moveset, a native's or a guest's; none for a fighter that has a DR
    body."""
    folder = Path(catalogue)
    if any(folder.glob(f'{radical}-DR-arcade-P*.3dm')): return []
    models = sorted(folder.glob(f'{radical}-Native-TTT1-arcade-P*.3dm')) or sorted(folder.glob(f'{radical}-TTT1-arcade-P*.3dm'))
    return [clavicles(f.read_bytes()) for f in models]


def ratios(cv, models):
    """Per side, DR's clavicle over the body's, at most 1. The models of a fighter share one skeleton; should one
    differ, the shortest bone is taken, the smallest change."""
    if not models: return [1.0, 1.0]
    # The skeleton's rest translations have the fighter's scale in them already.
    ours = [float(np.linalg.norm(cv.ch.rest[cv.rj[r + 1]][:3, 3])) for r in SIDES]
    return [min(1.0, a / min(m[k] for m in models)) for k, a in enumerate(ours)]


# ---------------------------------------------------------------- the clips

def rotations(angles):
    """dr_convert.rotation() on arrays (..., 3) of 16-bit angles."""
    a = np.asarray(angles, dtype=np.int64)
    a = ((a + 32768) % 65536 - 32768) * UNIT
    x, y, z = -a[..., 0], -a[..., 1], a[..., 2]
    cx, sx, cy, sy, cz, sz = np.cos(x), np.sin(x), np.cos(y), np.sin(y), np.cos(z), np.sin(z)
    return np.stack([np.stack([cy * cz, sx * sy * cz - cx * sz, sx * sz + cx * sy * cz], -1),
                     np.stack([cy * sz, cx * cz + sx * sy * sz, cx * sy * sz - sx * cz], -1),
                     np.stack([-sy, sx * cy, cx * cy], -1)], -2)


def lowered(rise, ratio):
    """The rise (degrees) with DR's bone length counted: ratio x rise, given back between EASE's two angles."""
    rise = np.asarray(rise, dtype=float)
    t = np.clip((rise - EASE[0]) / (EASE[1] - EASE[0]), 0, 1)
    return np.where(rise > 0, rise * (ratio + (1 - ratio) * t * t * (3 - 2 * t)), rise)


def bone(X, clip, row):
    b = 3 + 3 * X.ROW_BONE[row]
    return rotations(clip[:, b:b + 3])


def dropped(X, poses, ratio):
    """The poses with the rise of their clavicles lowered; the frames without one, and every other channel, as they are."""
    return turned(X, poses, [None if q >= 1 else lambda rise, q=q: lowered(rise, q) for q in ratio])


def turned(X, poses, wanted):
    """The poses with each clavicle at the rise its function of wanted gives for its rises (degrees; None: left as it is);
    the frames where that is its own, and every other channel, as they are."""
    clip = np.asarray(poses, dtype=np.int64)
    out = [list(p) for p in poses]
    for k, r in enumerate(SIDES):
        if wanted[k] is None: continue
        local = bone(X, clip, r)
        d = local[:, :, 0]                                       # the clavicle in the chest's frame: x runs up the spine
        rise = np.degrees(np.arcsin(np.clip(d[:, 0], -1, 1)))
        want = np.radians(wanted[k](rise))
        flat = np.linalg.norm(d[:, 1:], axis=1)
        moved = np.flatnonzero((flat > 1e-6) & (np.abs(np.degrees(want) - rise) > 1e-6))
        arm = bone(X, clip, r + 1)
        for f in moved:
            to = np.array([math.sin(want[f]), *(d[f, 1:] / flat[f] * math.cos(want[f]))])
            v = np.cross(d[f], to); C = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
            turn = np.eye(3) + C + C @ C / (1 + d[f] @ to)
            new = turn @ local[f]
            for row, M in ((r, new), (r + 1, new.T @ local[f] @ arm[f])):
                b = 3 + 3 * X.ROW_BONE[row]
                e = X.nearest(X.euler(M), np.array([X.s16(v) for v in out[f][b:b + 3]], dtype=float))
                out[f][b:b + 3] = [int(round(v)) & 0xffff for v in e]
    return out


def shape(model):
    """What R512 reads in a TTT1 model (.3dm bytes): the collar's height up the spine, and per side the clavicle's root,
    its length and the upper arm's vertices."""
    sys.path[:0] = [str(HERE.parents[1] / 'ttt1' / 'model')]
    import fmt
    def points(r):                                               # the row's vertices that its own faces draw: the others are lent to its neighbours
        a = fmt.parse_a(fmt.block(model, fmt.row(model, r - 1)[12]))
        faces = fmt.parse_b(fmt.block(model, fmt.row(model, r)[1]))
        drawn = {v - len(a['g1']) - len(a['g2']) for k, family in enumerate(faces) for f in family for v in fmt.prim_verts(k, f)}
        return np.array([v[:3] for i, v in enumerate(a['verts']) if i in drawn], dtype=float)
    root = lambda r: fmt.row(model, r)[3]
    return points(CHEST)[:, 0].max(), [(root(r), length, points(r + 1)) for r, length in zip(SIDES, clavicles(model))]


def even(values):
    """A mean over the frames around, weighted by their distance; the first and last frames go on beyond the ends."""
    reach = int(3 * EVEN)
    w = np.exp(-.5 * (np.arange(-reach, reach + 1) / EVEN) ** 2)
    return np.convolve(np.pad(values, reach, mode='edge'), w / w.sum(), 'valid')


def settled(X, poses, body, under):
    """R512: the poses with their clavicles down until the upper arms' tops are `under` units below the collar."""
    clip = np.asarray(poses, dtype=np.int64)
    collar, sides = body
    def side(r, root, length, points):
        top = (bone(X, clip, r) @ bone(X, clip, r + 1) @ points.T)[:, 0].max(1)      # over the shoulder, up the spine
        def wanted(rise):
            up = length * np.sin(np.radians(rise))
            aim = np.degrees(np.arcsin(np.clip((collar - under + np.maximum(up, 0) - root - top) / length, -1, 1)))
            return rise - even(np.clip(rise - aim, 0, MOST))
        return wanted
    return turned(X, poses, [side(r, *s) for r, s in zip(SIDES, sides)])


def arms(X, poses):
    """The world rotations of the clavicles and upper arms, frame by frame: what tells a TTT1 clip from a new one."""
    clip = np.asarray(poses, dtype=np.int64)
    root = bone(X, clip, 0); root[:, 1:, :] *= -1
    chest = root @ bone(X, clip, CHEST)
    out = []
    for r in SIDES:
        w = chest @ bone(X, clip, r); out += [w, w @ bone(X, clip, r + 1)]
    return np.stack(out, 1)


def apart(a, b):
    """How far two arms() are: the 95th percentile over the frames of the worst row, in degrees."""
    trace = np.einsum('fkij,fkij->fk', a, b)
    return float(np.percentile(np.degrees(np.arccos(np.clip((trace - 1) / 2, -1, 1))).max(1), 95))


# ---------------------------------------------------------------- the pack

def played(pk):
    """The records the fighter plays: all that its stance and the engine's numbers lead to by the cancel lists and
    the ends. A reaction row's moves and a throw's victim are reached through the rows alone: the opponent's."""
    todo = [r for r in [pk.neutral, *pk.alia.values()] if isinstance(r, P.Rec)]
    seen = set(todo)
    while todo:
        r = todo.pop()
        for t in [r.end, *(c[3] for c in r.cancels)]:
            if isinstance(t, P.Rec) and t not in seen: seen.add(t); todo.append(t)
    return [r for r in pk.recs if r in seen]


def apply(a, catalogue, on=True):
    """The rule on an assembled pack, before it is written. Returns (ratio per side, records changed, records that are
    the fighter's own TTT1 clips), or None when it has nothing to do."""
    if not on: return None
    ratio = ratios(a.clips.cv, bodies(catalogue, a.who['RADICAL']))
    if min(ratio) >= 1: return None
    X = a.clips.X
    theirs = collections.defaultdict(list)
    for i in range(a.ref.count):
        clip = a.ref.clip(i)
        theirs[len(clip)].append(arms(X, clip))
    changed = kept = 0
    done = {}                                                    # the copies of a record share its clip
    for rec in played(a.pk):
        key = tuple(map(tuple, rec.poses))
        if key not in done:
            mine = arms(X, rec.poses)
            own = any(apart(mine, t) < SAME for t in theirs.get(len(rec.poses), ()))
            done[key] = None if own else dropped(X, rec.poses, ratio)
        if done[key] is None: kept += 1
        else: rec.poses = done[key]; changed += 1
    return ratio, changed, kept


def settle(a, catalogue, under=None):
    """R512 on an assembled pack, after apply(). Returns the win poses changed, or None when it has nothing to do."""
    if under is None or not bodies(catalogue, a.who['RADICAL']): return None
    folder, radical = Path(catalogue), a.who['RADICAL']
    models = sorted(folder.glob(f'{radical}-Native-TTT1-arcade-P*.3dm')) or sorted(folder.glob(f'{radical}-TTT1-arcade-P*.3dm'))
    body = shape(models[0].read_bytes())
    import win_cameras
    done = 0
    for number in win_cameras.WINS:
        rec = a.pk.alia.get(number)
        if not isinstance(rec, P.Rec) or rec.layer != 2: continue     # DR's own poses alone
        chain = [rec] + [r for r in a.pk.recs if r is not rec and r.source == rec.source
                         and r.note.startswith(f'{rec.note}, from frame ')]
        poses = settled(a.clips.X, [p for r in chain for p in r.poses], body, under)
        for r in chain: r.poses, poses = poses[:len(r.poses)], poses[len(r.poses):]
        done += 1
    return done
