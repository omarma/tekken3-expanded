"""R510: DR's moves at the height a fighter has in TTT1, on a TTT1 body that is taller than DR's.

The converted clips hold DR's rotations and the height of DR's hips. On a TTT1 body with longer legs and a longer
trunk the same guard stands taller than the fighter does in either game. The new clips are brought down to TTT1's
height:

- the drop is read on the two guards, on the TTT1 body: the head's mean height over DR's guard less the one over
  TTT1's. A fighter whose body is not over TALLER times DR's is left as it is: its guard is DR's posture, not a size;
- the whole drop is taken off the hips at the guard's height and above it, less and less of it below, and none at
  TTT1's crouch: a crouch and a fighter on the floor are as low as they were, and no height is passed twice;
- a foot on the floor stays there, raised by what the longer legs had pushed into it, and its knee bends on its
  hinge. A foot in the air goes down with the hips, by degrees between FOOT's two heights: a kick keeps DR's shape,
  on a standing leg that bends. The trunk, the arms, the hands and the feet keep DR's rotations in the world;
- a fighter with both feet off the floor keeps DR's height, by degrees between AIR's two heights;
- a throw's thrower keeps DR's height while it holds its victim, whose clip is made for it, and the entrances and
  win poses keep theirs (standing straight is no guard); the drop comes and goes over EASE frames at their ends. The
  next rounds' start, the stance's animation, is the stance's;
- the clips that are the fighter's own TTT1 clips re-encoded were made for this body, and those the opponent alone
  plays are for another: both left whole.

Nothing is written in a profile: the lengths are read in DR's skeleton and in the fighter's TTT1 models of the
catalogue. No effect for a fighter drawn by a DR model. DR_PACK STATURE=False in a profile leaves the rule out.

Like the shoulders' rule it runs on the finished pack and changes poses alone, and it runs before it.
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
import shoulders as H

TALLER = 1.04               # the body over DR's, legs and trunk: at most this, no change
AIR = (150.0, 350.0)        # height of the lower ankle over its height in the guard: on the floor, in the air
FOOT = (20.0, 620.0)        # the same for one foot: held by the floor, carried by the hips; wide enough that a foot
                            # that rises never goes down
UPRIGHT = (300.0, 700.0)    # height of the hips: lying, on its legs. The feet are raised with the floor for the second
EASE = 10                   # frames
CROUCH = 862.0              # TTT1's crouch, the height of the hips: one clip for every fighter
HEAD = 19
LEGS = ((5, 6, 7), (8, 9, 10))
SCENE, THROW_PAIR = 'R80', 33


# ---------------------------------------------------------------- the bodies

def offsets(model):
    """Each row's offset from its parent in a TTT1 model (.3dm bytes)."""
    return {r: np.array(struct.unpack_from('<3i', model, 24 + 56 * r + 12), dtype=float) for r in range(1, 20)}


def body(catalogue, radical):
    """The skeleton of the TTT1 model that plays this moveset (a fighter's models share one); None with a DR body."""
    folder = Path(catalogue)
    if any(folder.glob(f'{radical}-DR-arcade-P*.3dm')): return None
    models = sorted(folder.glob(f'{radical}-Native-TTT1-arcade-P*.3dm')) or sorted(folder.glob(f'{radical}-TTT1-arcade-P*.3dm'))
    return offsets(models[0].read_bytes()) if models else None


def taller(cv, bones):
    """The TTT1 body's height over DR's: the leg's two bones and the trunk's, from the hips to the head."""
    def ours(row, top):
        j, end, total = cv.rj[row], cv.rj[top], 0.0
        while j != end and j >= 0:
            total += float(np.linalg.norm(cv.ch.rest[j][:3, 3])); j = cv.ch.parent[j]
        return total
    hip, _, foot = LEGS[0]
    theirs = sum(float(np.linalg.norm(bones[r])) for r in (*LEGS[0][1:], 1, HEAD))
    return theirs / (ours(foot, hip) + ours(HEAD, 0))


# ---------------------------------------------------------------- the clips

def stand(X, bones, clip):
    """(world rotations, places from the hips) of every row a clip moves, over its frames; y runs down."""
    root = H.bone(X, clip, 0); root[:, 1:, :] *= -1
    turn, place = {0: root}, {0: np.zeros((len(clip), 3))}
    for r, q in X.ROW_PARENT.items():
        turn[r] = turn[q] @ H.bone(X, clip, r)
        place[r] = place[q] + turn[q] @ bones[r]
    return turn, place


def hips(clip):
    h = np.asarray([p[1] for p in clip], dtype=np.int64)
    return ((h + 32768) % 65536 - 32768).astype(float)


def step(x, lo, hi):
    t = np.clip((np.asarray(x, dtype=float) - lo) / (hi - lo), 0, 1)
    return t * t * (3 - 2 * t)


class Stature:
    """What the rule needs of one fighter: the drop, the feet's rise, and the heights it goes by."""
    def __init__(self, X, bones, guard, own, crouch):
        self.X, self.bones = X, bones
        def heights(poses):
            clip = np.asarray(poses, dtype=np.int64); h = hips(clip); place = stand(X, bones, clip)[1]
            ankles = np.stack([h - place[leg[2]][:, 1] for leg in LEGS], 1)
            return h.mean(), (h - place[HEAD][:, 1]).mean(), ankles.min(1).mean()
        self.guard, head, self.ankle = heights(guard)
        _, theirs, ankle = heights(own)
        self.drop, self.rise = max(0.0, head - theirs), max(0.0, ankle - self.ankle)
        self.crouch = min(crouch, self.guard - 1.5 * self.drop)            # the hips never pass a height twice

    def down(self, height):
        """How much lower the hips go at a height: all at the guard's and over, none at the crouch's."""
        return self.drop * np.clip((np.asarray(height, dtype=float) - self.crouch) / (self.guard - self.crouch), 0, 1)

    def lower(self, poses, weight):
        """The clip with its hips lowered, `weight` (per frame) of the rule."""
        X = self.X
        clip = np.asarray(poses, dtype=np.int64)
        h = hips(clip); turn, place = stand(X, self.bones, clip)
        above = np.stack([h - place[leg[2]][:, 1] - self.ankle for leg in LEGS], 1)
        floor = np.asarray(weight, dtype=float) * (1 - step(above.min(1), *AIR))
        rise = self.rise * floor * step(h, *UPRIGHT)
        down = np.rint(self.down(h) * floor)
        out = [list(p) for p in poses]
        for f in np.flatnonzero(floor > 0):
            up = [(down[f] + rise[f]) * (1 - float(step(above[f, k], *FOOT))) for k in range(2)]
            out[f][1] = int(h[f] - down[f]) & 0xffff
            for k, (hip, knee, foot) in enumerate(LEGS):
                if up[k] < .5: continue
                self._leg(out[f], {r: turn[r][f] for r in (X.ROW_PARENT[hip], hip, knee, foot)},
                          [place[r][f] for r in (hip, knee, foot)], up[k], (hip, knee, foot))
        return out

    def _leg(self, pose, turn, place, up, rows):
        """One leg, its ankle `up` nearer to the hips' height: the thigh and shin turned, the foot's way kept."""
        X = self.X
        (H0, K0, A0), (hip, knee, foot) = place, rows
        l1, l2 = np.linalg.norm(K0 - H0), np.linalg.norm(A0 - K0)
        to = A0 - np.array([0.0, up, 0.0]) - H0
        far = np.linalg.norm(to); u = to / max(far, 1e-9)
        far = min(max(far, abs(l1 - l2) + 1), l1 + l2 - .01)
        axis = turn[knee][:, 2]                                 # the knee is a hinge on z, in every clip of both games
        side = np.cross(u, axis); n = np.linalg.norm(side)
        if n < 1e-6: return
        along = (l1 * l1 - l2 * l2 + far * far) / (2 * far)
        thigh = along * u + math.sqrt(max(0.0, l1 * l1 - along * along)) * side / n
        plane = np.cross(side / n, u)                           # the hinge, square to the new leg
        new = {hip: frame(thigh, plane) @ frame(K0 - H0, axis).T @ turn[hip],
               knee: frame(far * u - thigh, plane) @ frame(A0 - K0, axis).T @ turn[knee]}
        new[foot] = turn[foot]
        for r, above in ((hip, turn[X.ROW_PARENT[hip]]), (knee, new[hip]), (foot, new[knee])):
            b = 3 + 3 * X.ROW_BONE[r]
            e = X.nearest(X.euler(above.T @ new[r]), np.array([X.s16(v) for v in pose[b:b + 3]], dtype=float))
            pose[b:b + 3] = [int(round(v)) & 0xffff for v in e]


def frame(along, square):
    """The rotation whose axes are a bone's direction and the hinge square to it."""
    x = along / np.linalg.norm(along)
    z = square - (square @ x) * x; z = z / np.linalg.norm(z)
    return np.stack([x, np.cross(z, x), z], 1)


# ---------------------------------------------------------------- the pack

def holds(pk):
    """The records in which the fighter holds a victim: each is the whole of a throw, or of one step of a chain."""
    return {c[3] for r in pk.recs for c in r.cancels if c[4] & 0x3f == THROW_PAIR and isinstance(c[3], P.Rec)}


def share(n, start, end):
    """The rule's share, frame by frame, of a throw or a round's pose: none, but at the ends that meet lowered clips."""
    ramp = 1 - step(np.arange(n), 0, min(EASE, max(1, n // 2)))
    return np.maximum(ramp * start, ramp[::-1] * end)


def apply(a, catalogue, on=True):
    """The rule on an assembled pack, before it is written. Returns (the body over DR's, the drop, records changed), or
    None when it has nothing to do."""
    if not on: return None
    bones = body(catalogue, a.who['RADICAL'])
    if bones is None: return None
    over = taller(a.clips.cv, bones)
    if over <= TALLER: return None
    X, pk = a.clips.X, a.pk
    clips = [a.ref.clip(i) for i in range(a.ref.count)]
    s = Stature(X, bones, pk.neutral.poses, clips[a.ref.pack.neutral], CROUCH)
    if s.drop < 1: return None
    theirs = collections.defaultdict(list)
    for c in clips: theirs[len(c)].append(H.arms(X, c))
    own = {}
    def new(rec):                                                # the copies of a record share its clip
        key = tuple(map(tuple, rec.poses))
        if key not in own:
            mine = H.arms(X, rec.poses)
            own[key] = any(H.apart(mine, t) < H.SAME for t in theirs.get(len(rec.poses), ()))
        return not own[key]
    todo = [r for r in H.played(pk) if new(r)]
    whole = holds(pk) | {r for r in pk.recs if r.rule == SCENE}
    low = set(todo) - whole
    # The next rounds' start is the stance's animation on TTT1's own hips: it takes the lowered stance, height and all.
    guard = pk.neutral.poses
    def stance(rec): return rec is not pk.neutral and all(p[3:] == guard[f % len(guard)][3:] for f, p in enumerate(rec.poses))
    again = {r for r in todo if stance(r)}
    # Copies of a throw share one clip: they get one share of the rule.
    clip = lambda r: tuple(map(tuple, r.poses))
    entered = {clip(c[3]) for r in low for c in r.cancels if c[3] in whole}
    left = {clip(r) for r in whole if (r.end if isinstance(r.end, P.Rec) else pk.neutral) in low}
    lowered = s.lower(guard, np.ones(len(guard)))
    made = []
    for rec in todo:
        n = len(rec.poses)
        if rec in again:
            made.append([[p[0], q[1], p[2], *q[3:]] for f, p in enumerate(rec.poses) for q in (lowered[f % len(guard)],)])
            continue
        made.append(s.lower(rec.poses, np.ones(n) if rec in low else share(n, clip(rec) in entered, clip(rec) in left)))
    for rec, poses in zip(todo, made): rec.poses = poses
    return over, s.drop, len(todo)
