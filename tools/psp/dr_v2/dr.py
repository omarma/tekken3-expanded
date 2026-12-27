"""A Dark Resurrection moveset read from the ISO: its graph, and its animations as engine clips.

Moveset: the relocated file as the game holds it (tools/psp/dr_iso.py), its tables decoded
whole: moves (76 bytes), cancel lists with their groups unfolded, requirement lists, hit lists,
reaction lists, pushbacks, timed properties, the 37 aliases (0x8000 + n).

Clips: an animation converted to the engine's 57 channels a frame by the calibrated converter
(tools/psp/dr_convert.py), pose k being DR's frame k. Converting is slow; the clips are kept in
workspace/dr-v2/cache, keyed by the animation, for the calibration they were converted under.
"""
import hashlib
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
# The playback speed of a move (read in DR's code): the step added to the move's frame, in 4096ths, at each game
# frame. A move starts at STEP, bounded by STEP_BOUNDS; property 0x8096 sets it, 0x8097 adds to it, 0x809B sets
# the lower bound. The step a property sets is the next game frame's.
SPEED_SET, SPEED_ADD, SPEED_FLOOR = 0x8096, 0x8097, 0x809B
STEP, STEP_BOUNDS = 4096, (1, 40960)
# A timed property's frame field: n, at frame n; FROM + n, at every frame from n; UNTIL + n, at every frame up to
# n; ENTRY + n, at frame n counted from the fighter's entry into the move.
FROM, UNTIL, ENTRY = 0x4000, 0x2000, 0x8000
GOES_ON = (0x400, 0x1400)             # of an entry's word & 0x3c00: the move entered goes on from the frame left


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
        self.baked = {}                   # move -> Playback, the moves read in game frames (bake_playback)
        self.unbaked = {}                 # move -> why its playback speed is not baked
        self.untrimmed = {}               # move -> (its timed properties before trim(), the frames left out)
        self._properties = {}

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
        if move in self._properties: return self._properties[move]
        a, out = self.moves[move].properties, []
        while a:
            frame, pid, value = struct.unpack_from('<HHI', self.mot, self.o(a))
            if not frame and not pid: break
            out.append((frame, pid, value)); a += 8
        return out

    def playback(self, move):
        """The move's frame (in 4096ths) at each game frame, from the first, when its timed properties change
        its playback speed; None when they leave every frame where it is. As DR runs it: the frame starts at 1,
        the step is added at each game frame, the properties of the frames passed run after it (the last passed
        first), and the move's last frame ends it. A step that is not positive: None (not read)."""
        props = [(f, p, v) for f, p, v in self.properties(move) if p in (SPEED_SET, SPEED_ADD, SPEED_FLOOR)]
        if not any(p != SPEED_FLOOR for _, p, _ in props): return None
        last = self.moves[move].frames - 1
        if last < 1: return None
        step, (low, high), at, out = STEP, STEP_BOUNDS, 4096, []

        def run(frame):
            nonlocal step, low
            for field, pid, value in props:
                if field & ENTRY: due = not field & (FROM | UNTIL) and field & 0x7fff == frame
                elif field & FROM: due = frame >= field & ~FROM
                elif field & UNTIL: due = frame <= field & ~UNTIL
                else: due = field == frame
                if not due: continue
                if pid == SPEED_FLOOR: low = value & 0xffff
                else:
                    wanted = value & 0xffff if pid == SPEED_SET else step + ((value + 0x8000 & 0xffff) - 0x8000)
                    step = max(low, min(high, wanted))
        run(1)
        while True:
            out.append(at)
            if at >> 12 >= last or len(out) > 4096: break
            if step <= 0: return None
            before, at = at >> 12, min(at + step, last << 12)
            for frame in range(at >> 12, before, -1): run(frame)
        return None if out == [4096 * (k + 1) for k in range(len(out))] else out

    def bake_playback(self, clips):
        """The moves whose timed properties change their playback speed, read as they play in game frames: the
        engine has no playback speed. Their clip is sampled at the frame each game frame shows (clips.baked),
        and every frame they give (length, active and air frames, the windows and frames of their entries, the
        frames of their timed properties) becomes the game frame that reaches it. Left as they are, with the
        reason (self.unbaked): a move that goes on into another move, or is entered so, at a frame that the
        speed has moved (the engine goes on from the frame left: the move entered would need its own shift)."""
        maps = {}
        for i in range(len(self.moves)):
            ticks = self.playback(i)
            if ticks: maps[i] = Playback(ticks)
        for s in range(len(self.moves)):
            for c in self.cancels(s):
                d = self.resolve(c.move)
                if c.word & 0x3c00 not in GOES_ON or d == s or c.command == END: continue
                if s in maps and maps[s].first(c.frame) != c.frame:
                    self.unbaked[s] = f'goes on into {self.names[d]} at frame {c.frame}'
                if d in maps and maps[d].first(c.frame + 1) != c.frame + 1:
                    self.unbaked[d] = f'entered from {self.names[s]} going on at frame {c.frame}'
        for i, play in maps.items():
            if i in self.unbaked: continue
            mv, first, last = self.moves[i], play.first, play.last
            anim, root_yaw = clips.ch.move(i)
            clips.baked[i] = clips.cv.poses(anim, root_yaw, [0.0] + [t / 4096 for t in play.ticks])
            mv.frames = len(clips.baked[i])
            if mv.active_start or mv.active_end:
                mv.active_start = first(mv.active_start); mv.active_end = max(last(mv.active_end), mv.active_start)
            if mv.air_start or mv.air_end:
                mv.air_start = first(mv.air_start); mv.air_end = max(last(mv.air_end), mv.air_start)
            if mv.hold: mv.hold = first(mv.hold)
            for c in self.cancels(i):
                c.start = first(c.start); c.end = max(last(c.end), c.start); c.frame = first(c.frame)
            self._properties[i] = [(field & 0xe000 | (last if field & UNTIL and not field & ENTRY else first)(field & 0x1fff),
                                    pid, value) for field, pid, value in self.properties(i)]
            self.baked[i] = play

    def body_turns(self, clips, path):
        """R314: the turns DR adds to a move beyond its animation, {move: (body, trunk)}, from the character's
        body_turns.json (empty without the file). While a move plays, DR may turn the whole fighter (its player's
        yaw against the animation's) and, more, the body above the legs (the trunk follows a direction of its own,
        the legs stay). Neither is in the animation: a strike whose arm DR brings round to the opponent passes
        beside him without them. The file gives, for a move by name, `body` and `trunk`: degrees, one value per
        frame, measured in the game. They go with the animation: every move that plays it turns alike."""
        import json
        out = {}
        if not path.is_file(): return out
        for name, turn in json.loads(path.read_text(encoding='utf-8')).items():
            if name.startswith('_'): continue
            move = self.by_name(name)
            if move in clips.baked: raise ValueError(f'{path}: {name} is read in game frames, its turns are not')
            wrong = [k for k in ('body', 'trunk') if len(turn[k]) != clips.frames(move)]
            if wrong: raise ValueError(f'{path}: {name}: {", ".join(wrong)} does not give {clips.frames(move)} frames')
            for i in range(len(self.moves)):
                if clips.animation(i) == clips.animation(move): out[i] = (turn['body'], turn['trunk'])
        return out

    def trim(self, move, cut, drop=()):
        """Leaves out the first `cut` frames of a move (its record keeps the frames after them): every frame it
        gives (length, active and air frames, its entries' windows and frames, its timed properties' frames) is
        counted from the first frame kept. A timed property of the frames left out runs at the first frame kept
        (a hand, a face or a line set there holds), unless its number is in `drop` (a sound of those frames)."""
        mv = self.moves[move]
        self.untrimmed[move] = self.properties(move), cut
        at = lambda f: max(f - cut, 1) if f else 0
        mv.frames -= cut
        if mv.active_start or mv.active_end: mv.active_start, mv.active_end = at(mv.active_start), at(mv.active_end)
        if mv.air_start or mv.air_end: mv.air_start, mv.air_end = at(mv.air_start), at(mv.air_end)
        if mv.hold: mv.hold = at(mv.hold)
        for c in self.cancels(move): c.start, c.end, c.frame = at(c.start), at(c.end), at(c.frame)
        self._properties[move] = [(field & 0xe000 | at(field & 0x1fff), pid, value)
                                  for field, pid, value in self.properties(move)
                                  if not (pid in drop and not field & (FROM | UNTIL) and 0 < field & 0x1fff <= cut)]


class Playback:
    """A move's frames in game frames: ticks[g - 1] is the move's frame (in 4096ths) at game frame g."""
    def __init__(self, ticks):
        self.ticks = ticks
        self.frames = [t >> 12 for t in ticks]

    def first(self, frame):
        """The first game frame at or past a frame of the move; past the move's end, as far past it."""
        if frame < 1: return frame
        for g, f in enumerate(self.frames, 1):
            if f >= frame: return g
        return len(self.frames) + frame - self.frames[-1]

    def last(self, frame):
        """The last game frame at or before a frame of the move; past the move's end, as far past it."""
        if frame < 1: return frame
        if frame >= self.frames[-1]: return len(self.frames) + frame - self.frames[-1]
        return max((g for g, f in enumerate(self.frames, 1) if f <= frame), default=1)


WORKERS = max(1, min(8, os.cpu_count() or 1))   # Clips.warm(): processes converting the clips
BAKED = 0x800000                      # of Clips.animation(): a clip in game frames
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
        # The fit the clips are converted under: a cache made under another fit is not read.
        self.calibration = hashlib.sha1((X.WORK / f'calibration-{key}.json').read_bytes()).hexdigest()
        saved = pickle.loads(self.path.read_bytes()) if self.path.is_file() else {}
        self.cache = saved['clips'] if saved.get('calibration') == self.calibration else {}
        self.dirty = False
        self.baked = {}                   # move -> its clip in game frames (Moveset.bake_playback), not kept

    def animation(self, move):
        """The raw animation word of a move: what tells an animation from another (a clip in game frames is
        another animation than the one it was sampled from: bit 23, which no animation word has)."""
        return D.u32(self.ch.mot, D.HDR + D.u32(self.ch.mot, 0x1E0) + 76 * move + 8) | (BAKED if move in self.baked else 0)

    def frames(self, move):
        if move in self.baked: return len(self.baked[move])
        anim, _ = self.ch.move(move)
        return self.ch.frames(anim)

    def poses(self, move):
        """The move's animation, one 57-channel pose a frame (pose k = DR's frame k)."""
        if move in self.baked: return self.baked[move]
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
            self.path.write_bytes(pickle.dumps(dict(calibration=self.calibration, clips=self.cache)))
            self.dirty = False

    def distance(self, a, b):
        """How far two clips of the same length are, in degrees: the median over the frames of the
        median angle between their 18 rows' world rotations."""
        return apart(self.X, worlds(self.X, a), worlds(self.X, b))


LEG_ROWS = (5, 6, 7, 8, 9, 10)        # thighs, shins, feet: the rows DR's trunk leaves where they are


def turned(X, clip, body, trunk):
    """R314: a clip turned about the hips' vertical, frame by frame: the legs by `body`, everything above them by
    `body` + `trunk` (degrees, DR's sense: the engine's channels turn the other way). The hips stay where the
    animation puts them, as in DR."""
    import numpy as np
    out, prev = [], None
    for pose, b, t in zip(clip, body, trunk):
        about = {}
        for part, degrees in (('legs', -b), ('rest', -b - t)):
            c, s = np.cos(np.radians(degrees)), np.sin(np.radians(degrees))
            about[part] = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
        W = {r: about['legs' if r in LEG_ROWS else 'rest'] @ w for r, w in X.ttt1_world(pose).items()}
        prev = X.ttt1_joints(W, prev)
        out.append([*pose[:3], *(int(round(v)) & 0xffff for v in prev)])
    return out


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
