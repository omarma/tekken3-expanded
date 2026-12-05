"""A Dark Resurrection moveset read from the ISO: its graph, and its animations as engine clips.

Moveset: the relocated file as the game holds it (tools/psp/dr_iso.py), its tables decoded
whole: moves (76 bytes), cancel lists with their groups unfolded, requirement lists, hit lists,
reaction lists, pushbacks, timed properties, the 37 aliases (0x8000 + n).

Clips: an animation converted to the engine's 57 channels a frame by the calibrated converter
(tools/psp/dr_convert.py), pose k being DR's frame k. Converting is slow; the clips are kept in
workspace/dr-v2/cache, keyed by the animation.
"""
import os
import pickle
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / 'tools/psp'), str(ROOT / 'tools'), str(ROOT / 'tools/t5')]
import dr_iso as D

WORK = ROOT / 'workspace/dr-v2'
MOVE = '<IIIIII HHhh I hHHH IIII iI HH hH'
MOVE_FIELDS = ('name anim_name anim attributes level cancels rest exit_angle number push hits frames air_start air_end '
               'hold voice properties begin_properties end_properties flags limbs active_start active_end spheres dead').split()
TABLES = ['reactions', 'requirement', 'hitCondition', 'pushback', 'pushbackExtra', 'cancel', 'groupCancel', 'cancelExtra',
          'extraProp', 'beginProp', 'endProp', 'move', 'voiceclip', 'inputSequence', 'input', 't0x200', 't0x208',
          't0x210', 't0x218', 't0x220', 't0x228', 't0x230', 't0x238']
ALIASES = 37
END, GROUP, GROUP_END = 0x8000, 0x8005, 0x8006
REQUIREMENTS_END = 330
# Command word: directions in the low half (bit n = the numeric-pad direction n: 1 d/b ... 9 u/f,
# 5 neutral), buttons 1..4 in bits 16..19; at or above 0x8000 in the low half, a special command.
DIRECTIONS = {0x2: 'd/b', 0x4: 'd', 0x8: 'd/f', 0x10: 'b', 0x20: 'N', 0x40: 'f', 0x80: 'u/b', 0x100: 'u', 0x200: 'u/f'}
DASH_FORWARD, DASH_BACK, SIDE_STEP_1, SIDE_STEP_2 = 0x8001, 0x8002, 0x8003, 0x8004


class Move:
    __slots__ = ('index',) + tuple(MOVE_FIELDS)

    def __init__(self, index, fields):
        self.index = index
        for k, v in zip(MOVE_FIELDS, fields): setattr(self, k, v)


class Cancel:
    __slots__ = 'command requirements move word start end frame options'.split()

    def __init__(self, *a):
        for k, v in zip(self.__slots__, a): setattr(self, k, v)

    @property
    def buttons(self): return self.command >> 16 & 15 if self.command & 0xffff < 0x8000 else 0

    @property
    def conditions(self):
        """The tests of the entry's requirement list: (condition, parameter)."""
        return [c for c in self.requirements if c != (0, 0) and c[0] < 0x8000]

    @property
    def properties(self):
        """The properties of its requirement list (numbers at or above 0x8000), run when the entry is taken."""
        return [c for c in self.requirements if c[0] >= 0x8000]


class Moveset:
    def __init__(self, name, costume=0):
        self.name, self.H = name, D.H1
        self.disc = D.Disc(D.ISO)
        self.mot = D.moveset_from_iso(self.disc, name, D.H1, D.ANIMS1, D.COMMON1, costume=costume)
        self.t = {n: struct.unpack_from('<II', self.mot, 0x188 + 8 * i) for i, n in enumerate(TABLES)}
        self.alias = list(struct.unpack_from(f'<{ALIASES}I', self.mot, 0xAC))
        at, count = self.t['move']
        self.moves = [Move(i, struct.unpack_from(MOVE, self.mot, at - self.H + 76 * i)) for i in range(count)]
        self.names = [self.cstr(m.name) for m in self.moves]
        self.stance, self.crouch = self.alias[1], self.alias[2]
        self._lists = {}

    def o(self, a): return a - self.H

    def cstr(self, a):
        o = self.o(a)
        return self.mot[o:self.mot.index(b'\0', o)].decode('latin1')

    def u32(self, a): return struct.unpack_from('<I', self.mot, self.o(a))[0]

    def resolve(self, move):
        """A move number as written in a list: an alias (0x8000 + n) is the character's move for it."""
        return self.alias[move - 0x8000] if 0x8000 <= move < 0x8000 + ALIASES else move

    def by_name(self, name): return self.names.index(name)

    def requirements(self, a):
        out = []
        while True:
            c, p = struct.unpack_from('<HH', self.mot, self.o(a))
            if c == REQUIREMENTS_END: return out
            out.append((c, p)); a += 4

    def _raw_cancels(self, a, group=False):
        out = []
        while True:
            cmd, req, move, ext, start, end, frame, opt = struct.unpack_from('<IIIIHHHH', self.mot, self.o(a))
            out.append(Cancel(cmd, self.requirements(req), move, self.u32(ext), start, end, frame, opt))
            if cmd == (GROUP_END if group else END): return out
            a += 24

    def cancels(self, move):
        """The cancel list of a move, its groups unfolded in place; the last entry is the end (0x8000)."""
        i = move if isinstance(move, int) else move.index
        if i not in self._lists:
            out = []
            for c in self._raw_cancels(self.moves[i].cancels):
                if c.command == GROUP:
                    out += [x for x in self._raw_cancels(self.t['groupCancel'][0] + c.move * 24, group=True)
                            if x.command != GROUP_END]
                else: out.append(c)
            self._lists[i] = out
        return self._lists[i]

    def end(self, move):
        """The move a move goes on to at its end."""
        return self.resolve(self.cancels(move)[-1].move)

    def first(self, move, test):
        """The move the first entry passing `test` leads to, None without one."""
        for c in self.cancels(move):
            if test(c): return self.resolve(c.move)
        return None

    def properties(self, move):
        a, out = self.moves[move].properties, []
        while a:
            frame, pid, value = struct.unpack_from('<HHI', self.mot, self.o(a))
            if not frame and not pid: break
            out.append((frame, pid, value)); a += 8
        return out


WORKERS = max(1, min(8, os.cpu_count() or 1))   # Clips.warm(): processes converting the clips
_warm = None


def _warm_load(key, name, work):
    """A warm() process: the character's animations and the calibrated converter, as Clips holds them."""
    global _warm
    import dr_convert as X
    X.WORK = Path(work)
    ch = X.DRChar(name)
    _warm = (ch, X.Converter(key, ch=ch))


def _warm_one(move):
    ch, cv = _warm
    try:
        anim, root_yaw = ch.move(move)
        return cv.poses(anim, root_yaw, list(range(ch.frames(anim))))
    except Exception:
        return None


class Clips:
    """A character's animations as engine clips."""
    def __init__(self, key, name, calibration_dir=None):
        import dr_convert as X
        if calibration_dir: X.WORK = Path(calibration_dir)
        self.X, self.key, self.name = X, key, name
        self.ch = X.DRChar(name)
        self.cv = X.Converter(key, ch=self.ch)
        self.path = WORK / 'cache' / f'{key}-clips.pkl'
        self.cache = pickle.loads(self.path.read_bytes()) if self.path.is_file() else {}
        self.dirty = False

    def animation(self, move):
        """The raw animation word of a move: what tells an animation from another."""
        return D.u32(self.ch.mot, D.HDR + D.u32(self.ch.mot, 0x1E0) + 76 * move + 8)

    def frames(self, move):
        anim, _ = self.ch.move(move)
        return self.ch.frames(anim)

    def poses(self, move):
        """The move's animation, one 57-channel pose a frame (pose k = DR's frame k)."""
        anim, root_yaw = self.ch.move(move)
        key = (self.animation(move), root_yaw)
        if key not in self.cache:
            n = self.ch.frames(anim)
            self.cache[key] = self.cv.poses(anim, root_yaw, list(range(n)))
            self.dirty = True
        return self.cache[key]

    def warm(self, moves, workers=None):
        """The clips of `moves` not kept yet, converted ahead by `workers` processes (default WORKERS). Each clip
        is converted whole by one process, as poses() does: the same poses as one by one, on fewer seconds. A move
        whose conversion fails is left to poses(), which fails the same way when it is asked for."""
        workers = workers or WORKERS
        todo = {}
        for mv in moves:
            try:
                anim, root_yaw = self.ch.move(mv)
                key = (self.animation(mv), root_yaw)
                if key not in self.cache and key not in todo: todo[key] = (self.ch.frames(anim), mv)
            except Exception:
                continue
        if workers < 2 or len(todo) < 2 * workers: return 0
        # The longest clips first, one at a time: the processes end together.
        order = sorted(todo, key=lambda k: -todo[k][0])
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(min(workers, len(order)), initializer=_warm_load,
                                 initargs=(self.key, self.name, str(self.X.WORK))) as pool:
            for key, poses in zip(order, pool.map(_warm_one, [todo[k][1] for k in order])):
                if poses is not None: self.cache[key] = poses
        self.dirty = True
        return len(order)

    def bone(self, point):
        """The engine's bone for one of DR's hit points (its game bones): the bone of the row the
        point's joint is converted to, 0 for a point off the skeleton."""
        X, P = self.X, self.ch.P
        rows = {j: r for r, j in self.cv.rj.items()}
        rows.update({knee: rows[twin] for twin, knee in X.KNEES.items() if twin in rows})
        joint = P.OS_JOINT[point] if point < len(P.OS_JOINT) else None
        return X.ROW_BONE[rows[joint]] if point and joint in rows else 0

    def save(self):
        if self.dirty:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_bytes(pickle.dumps(self.cache))
            self.dirty = False

    def distance(self, a, b):
        """How far two clips of the same length are, in degrees: the median over the frames of the
        median angle between their 18 rows' world rotations."""
        return apart(self.X, worlds(self.X, a), worlds(self.X, b))


def worlds(X, clip):
    """The rows' world rotations of each pose of a clip (dr_convert.ttt1_world)."""
    return [X.ttt1_world(p) for p in clip]


def apart(X, a, b):
    """Clips.distance() of two clips' worlds: a clip's worlds made once serve every comparison."""
    import numpy as np
    per_frame = []
    for A, B in zip(a, b):
        per_frame.append(float(np.median([X.angle(A[r].T @ B[r]) for r in X.ROWS])))
    return float(np.median(per_frame)), max(per_frame)
