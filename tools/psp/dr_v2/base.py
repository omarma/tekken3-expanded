"""The common base of a DR moveset: the referent's TTT1 records, dressed in DR's animation.

The rules applied here: a record belongs to one layer; a base record keeps everything of TTT1's
but the 18 rotations of each frame, taken from the DR animation of the same role, frame for frame;
when the pairing does not hold, TTT1's record whole; a loop of another length keeps TTT1's length,
DR's animation played again from its start; the side step, one DR animation cut over TTT1's two
records; DR's height, for a character whose profile asks for it (dr_heights); and whose TTT1 base a
character takes (referent_radical, named_base).

Which records are the base: the engine's own entry points (the ALIA chunk of the referent's tables:
stance, walks, dashes, run, crouch, jumps, side steps, the floor game, the falls the engine picks
itself) and what they go on to without a button: their ends, their automatic and direction-only
entries, the reactions of the base's own hits (the rising kicks). A hit a standing or crouching base
record leads to by itself (the tackle, the charge at the end of a run) is a move, not the base.

Which DR animation dresses a base record, in this order:
  1. twin: the DR animation of the same length that is the same motion (TTT1's clip re-encoded,
     under TWIN degrees), found by comparing poses: no name, no table;
  2. role: for the records that have no twin, the DR move at the same place of the graph: both
     graphs are walked together from the stance and the crouch, an entry of TTT1's list matching
     DR's entry of the same direction and the same condition, an end matching an end; a waiting
     loop of another length played again over TTT1's length;
  3. the side step: one DR animation cut over TTT1's two records;
  4. else TTT1's record whole.
A DR animation that is TTT1's turned as a whole (the face-down floor records: every limb the same
relative to the hips, the hips turned) is not a pairing: dressing TTT1's record in it would turn
the body on TTT1's trajectory. TTT1's record whole, noted.
"""
import collections
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import dr as DR
import jmv

TWIN = 3.0            # degrees: under it, two clips are the same motion
HEIGHT_NOISE = 10     # height units: past it, a DR animation's hips are not at TTT1's height (R305; the twins': 5 at most)
ROLE = 45.0           # degrees: past it, two clips are not the same gesture
HALF_TURN = 150          # degrees: past it, a motion at the same place of the graph is TTT1's turned round
STILL = 50            # root distance travelled under which a loop is a waiting loop
NEUTRAL = 0x200       # a cancel command's neutral direction (the stick let go): no command
# The base of a character without a TTT1 pack of its own: the prefix of the character's own walk names the
# character DR gave it the base of. dr/lineage.json, {walk prefix: TTT1 radical}; without the file, every such
# character takes the general base.
LINEAGE_FILE = HERE.parents[2] / 'dr' / 'lineage.json'
LINEAGE = json.loads(LINEAGE_FILE.read_text(encoding='utf-8')) if LINEAGE_FILE.is_file() else {}
GENERAL = 'Jin'       # the general TTT1 base: Jin's table has none of TTT1's exceptions
# The movements two bases must share for a profile to name one in place of the general one (the engine's numbers):
# the walks and steps forward and back, the dash, the two back dashes, the run.
MOVEMENTS = (0x15, 0x16, 0x18, 0x1a, 0x1b, 0x1e, 0x20, 0x24)
# Round start and end, the engine's numbers: the base's until the assembler gives them DR's poses.
CEREMONIES = (0, 1, 2, 0xd67, 0xd68, 0xd69, 0xd6a, 0xd6c, 0xd6d)
# The side step, the engine's numbers: (first part, second part) per side, then turned away.
SIDE_STEPS = ((0x11b, 0x11c), (0x11d, 0x11e))
# DR's conditions on a base entry and the engine's twin: back turned, the
# opponent on a side, the distances, a high attack coming.
CONDITIONS = {(): 0, (57,): 36, (65,): 37, (66,): 38, (34,): 24, (35,): 25, (52, 34, 81): 48, (35, 169): 25,
              (151,): 0}


def named_base(key):
    """The TTT1 radical a character's profile names for its base (DR_PACK BASE), or None."""
    import dr_profile
    return dr_profile.profile(key, 'moveset').get('DR_PACK', {}).get('BASE')


def same_movements(a, b):
    """True when two referents move alike: the same frames and the same travel on every entry of MOVEMENTS."""
    def travel(ref, alias):
        t = ref.target(ref.alia.get(alias, 0))
        return None if t is None else (ref.frames(t), ref.clip(t)[-1][2])
    return all(travel(a, n) == travel(b, n) for n in MOVEMENTS)


def referent_radical(moveset, own=None, catalogue=None, named=None):
    """The character's own TTT1 pack when the catalogue has one (its TTT1 twin); else the lineage of the
    character's own forward walk (LINEAGE), else the base its profile names (named_base), else the general base.
    A named base stands only where the lineage says nothing, and only with the general base's movements."""
    if own:
        import ttt1 as T
        folder = Path(catalogue) if catalogue else T.default_catalogue()
        if (folder / f'{own}-TTT1-combat.jmv').is_file(): return own
    walk = moveset.first(moveset.stance, lambda c: c.command == 0x40 and not c.conditions)
    name = moveset.names[walk] if walk is not None else ''
    of_walk = LINEAGE.get(name[:3])
    if not named or named == of_walk: return of_walk or GENERAL
    if of_walk: raise SystemExit(f'base {named} named by the profile, but the walk {name} is of {of_walk}: the lineage stands')
    import ttt1 as T
    if not same_movements(T.Referent(named, catalogue), T.Referent(GENERAL, catalogue)):
        raise SystemExit(f'base {named} named by the profile: its movements are not those of the general base ({GENERAL})')
    return named


def plain(entry):
    """A cancel entry no button asks for: the end, the automatic links, a direction alone."""
    return entry[0] in (jmv.END, *jmv.AUTOMATIC) or (entry[0] < 0x8000 and not entry[0] & 0xf)


def down(ref, k):
    """True for a record of a fighter lying on the floor (the attributes' state class)."""
    return ref.words(k)[jmv.ATTRIBUTES] & 7 == 4


def closure(ref, roots):
    """The records `roots` (record -> why) go on to without a button: ends, automatic and direction-only
    entries, the reactions of their own hits."""
    p = ref.pack
    why = collections.OrderedDict(roots)
    todo = list(why)
    while todo:
        k = todo.pop()
        w = ref.words(k)
        free = not (down(ref, k) or w[jmv.ATTRIBUTES] & 0x400)                  # not down, not airborne
        out = []
        end = ref.target(w[jmv.RECOVERY] & 0xffff)
        if end is not None: out.append((end, 'end'))
        for e in p.cancels[k]:
            t = ref.target(e[3])
            if t is not None and plain(e): out.append((t, 'direction' if e[0] < 0x8000 and e[0] & ~0x1f & ~NEUTRAL else 'link'))
        if ref.hits(k):
            for row in (w[jmv.REACTION] >> 16, ref.counters[w[jmv.DISTANCE]][0]):
                if row >= 633:
                    out += [(t, 'reaction') for v in ref.rows[row][:14] if (t := ref.target(v)) is not None]
        for t, how in out:
            if t in why: continue
            if ref.hits(t) and free and how != 'reaction': continue      # a move the base leads to by itself
            # A record a standing or crouching fighter enters by a direction held and that the engine
            # has no number for is a move of the character's own (a crouch dash), not the base. The
            # stick let go is no command: the walk's stop is the base.
            if how == 'direction' and free: continue
            why[t] = f'{how} of record {k}'; todo.append(t)
    return why


def members(ref):
    """(the base records of the referent: record -> why it is one; the engine's entries that are moves:
    record -> its engine numbers).

    The engine names some attacks by number too (the common jump attacks, 0xD06 to 0xD55: its CPU picks
    them so). An engine entry that hits is the base only when it belongs to the floor game (the rising
    kicks, the attacks out of a roll): when a fighter down gets to it before standing or crouching.
    The others are moves: the engine's number will lead to DR's move at the same place of the graph."""
    p = ref.pack
    roots = collections.OrderedDict()
    # The stance is the engine's move 3, which the pack names by its neutral record. It is the
    # character's own (layer 2) once the moves are in; the base-only pack needs one to stand on.
    roots[p.neutral] = 'the stance (engine move 3)'
    for alias, destination in sorted(ref.alia.items()):
        t = ref.target(destination)
        if t is not None and t not in roots: roots[t] = f'engine entry 0x{alias:X}'
    everything = closure(ref, roots)
    crouch = ref.target(ref.alia.get(0x28, 0))
    floor, todo = set(), [k for k in everything if down(ref, k)]
    while todo:
        k = todo.pop()
        if k in floor or k not in everything or k in (p.neutral, crouch): continue
        floor.add(k)
        end = ref.target(ref.words(k)[jmv.RECOVERY] & 0xffff)
        todo += [t for t in [end] + [ref.target(e[3]) for e in p.cancels[k]] if t is not None]
    moves = {k: list(ref.engine[k]) for k in roots if k != p.neutral and ref.hits(k) and k not in floor}
    for k in moves: del roots[k]
    return closure(ref, roots), moves


def relative(clips, a, b):
    """Median angle between two clips' limbs, each relative to its own hips: 0 for the same motion
    turned as a whole."""
    return turned_apart(clips.X, DR.worlds(clips.X, a), DR.worlds(clips.X, b))


def turned_apart(X, a, b):
    """relative() of two clips' worlds."""
    import numpy as np
    per_frame = []
    for A, B in zip(a, b):
        per_frame.append(float(np.median([X.angle((A[0].T @ A[r]).T @ (B[0].T @ B[r])) for r in X.ROWS if r])))
    return float(np.median(per_frame))


def twins(job):
    """Plan._twins() for a few base records of one length: (record, best twin (DR move, distance) or None,
    nearest turn (angle, DR move) or None) for each, each record's search whole, in its order. A process of
    the pool runs it as the one plan does: the same numbers."""
    import dr_convert as X
    records, candidates = job
    theirs = [(d, DR.worlds(X, poses)) for d, poses in candidates]
    out = []
    for k, base, turned_too in records:
        mine = DR.worlds(X, base)
        best = None
        for d, w in theirs:
            dist = DR.apart(X, w, mine)
            if best is None or dist[0] < best[1][0]: best = (d, dist)
        turned = None
        if not (best and best[1][0] < TWIN) and turned_too:
            turned = min(((turned_apart(X, w, mine), d) for d, w in theirs), default=None)
        out.append((k, best, turned))
    return out


TWIN_JOB = 8          # base records a twins() job compares (the candidates' worlds are made once a job)


def dress(base, animation):
    """TTT1's root channels, DR's rotations, frame for frame (a shorter DR loop played again)."""
    n = len(animation)
    return [list(p[:3]) + list(animation[k % n][3:]) for k, p in enumerate(base)]


def dr_heights(plan):
    """R305, for a character whose profile asks for it (DR_PACK HEIGHTS): a base record dressed in DR's rotations takes
    DR's height too, frame for frame, where the two are more than HEIGHT_NOISE apart. The heading and the distance
    travelled stay TTT1's. A character who walks lower than TTT1's fighters floats without it: the legs bent as
    DR's under hips held at TTT1's height. Returns {record: the root channels it must have}."""
    ref, clips, s16 = plan.ref, plan.clips, plan.clips.X.s16
    second = {ref.target(ref.alia.get(b, 0)): ref.target(ref.alia.get(a, 0)) for a, b in SIDE_STEPS}
    out = {}
    for k, (rule, note, poses) in list(plan.done.items()):
        d = plan.partner.get(k)
        if poses is None or d is None: continue
        animation, at = clips.poses(d), len(ref.clip(second[k])) if rule == 'R6' and k in second else 0
        height = [animation[(f + at) % len(animation)][1] for f in range(len(poses))]
        if max(abs(s16(int(round(h - p[1])) & 0xffff)) for h, p in zip(height, poses)) <= HEIGHT_NOISE: continue
        poses = [[p[0], h, *p[2:]] for h, p in zip(height, poses)]
        plan.done[k] = (rule, f"{note}, at DR's height (R305)", poses)
        out[k] = [p[:3] for p in poses]
    return out


def plan_for(ref, moveset, clips):
    """The plan of a character's base, kept between runs (comparing every clip takes a minute): made
    again when the referent's pack, the DR moveset, the animations' fit or this module changed."""
    import hashlib, pickle
    h = hashlib.sha1(ref.data + bytes(moveset.mot) + clips.calibration.encode() + repr(sorted(moveset.baked)).encode()
                     + Path(__file__).read_bytes()).hexdigest()
    path = DR.WORK / 'cache' / f'{clips.key}-plan.pkl'
    if path.is_file():
        saved = pickle.loads(path.read_bytes())
        if saved.get('key') == h:
            plan = Plan.__new__(Plan)
            plan.__dict__.update(saved['plan'], ref=ref, m=moveset, clips=clips)
            return plan
    plan = Plan(ref, moveset, clips)
    keep = {k: v for k, v in plan.__dict__.items() if k not in ('ref', 'm', 'clips')}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pickle.dumps(dict(key=h, plan=keep)))
    return plan


class Plan:
    """What each base record becomes."""
    def __init__(self, ref, moveset, clips):
        self.ref, self.m, self.clips = ref, moveset, clips
        self.why, self.engine_moves = members(ref)
        self.done = {}                     # record -> (rule, note, poses or None)
        self.partner = {}                  # record -> DR move (role or twin), for the walk and the report
        self.left = {}                     # record -> why a DR move at its place does not dress it
        self.turned = {}                   # record -> the DR move that is its motion turned as a whole
        self.walked = set()
        for a in CEREMONIES:
            k = ref.target(ref.alia.get(a, 0))
            if k is not None: self.done[k] = ('R3', "round start or end: the base's where DR has no pose for the engine's moment (R80)", None)
        # The role first: DR's move at the same place of the graph is the animation DR plays for the
        # gesture (DR also keeps TTT1's old clips under other names: a twin is not always the role).
        seeds = [(ref.pack.neutral, moveset.stance)]
        crouch = ref.target(ref.alia.get(0x28, 0))
        if crouch is not None: seeds.append((crouch, moveset.crouch))
        for k, d in seeds:
            if k not in self.done and (fit := self._fit(k, d)) is not None: self.partner[k], self.done[k] = d, fit
        self._roles(seeds)
        self._twins()
        self._roles([(k, d) for k, d in self.partner.items()])
        self._near()
        self._side_steps()
        for k in self.why:
            if k not in self.done:
                self.done[k] = ('R3', self.left.get(k, 'no DR animation of this role and length'), None)
        clips.save()

    def _by_length(self):
        seen, by = set(), collections.defaultdict(list)
        for mv in self.m.moves:
            a = self.clips.animation(mv.index)
            if a in seen: continue
            seen.add(a)
            try: by[self.clips.frames(mv.index)].append(mv.index)
            except Exception: pass                      # a move without an animation of its own
        return by

    def _twins(self):
        """The records the walk left: the DR animation of the same length that is the same motion. The
        comparisons go to processes (DR.WORKERS), a few records of one length a job; their answers are
        taken in the records' order, as one loop takes them."""
        by = self._by_length()
        left = [(k, self.ref.clip(k)) for k in self.why if k not in self.done]
        groups = collections.defaultdict(list)
        for k, base in left: groups[len(base)].append((k, base, k not in self.left))
        jobs = []
        for n, records in sorted(groups.items()):
            candidates = [(d, self.clips.poses(d)) for d in by.get(n, ())]
            jobs += [(records[i:i + TWIN_JOB], candidates) for i in range(0, len(records), TWIN_JOB)]
        if DR.WORKERS > 1 and len(jobs) > 1:
            from concurrent.futures import ProcessPoolExecutor
            # the longest jobs first, so that the processes end together
            order = sorted(range(len(jobs)), key=lambda i: -len(jobs[i][0]) * len(jobs[i][1]) * len(jobs[i][0][0][1]))
            with ProcessPoolExecutor(min(DR.WORKERS, len(jobs))) as pool:
                answers = dict(zip(order, pool.map(twins, [jobs[i] for i in order])))
            found = {k: (best, turned) for i in range(len(jobs)) for k, best, turned in answers[i]}
        else:
            found = {k: (best, turned) for job in jobs for k, best, turned in twins(job)}
        for k, base in left:
            best, turned = found[k]
            if best and best[1][0] < TWIN:
                d, (median, worst) = best
                self.partner[k] = d
                self.done[k] = ('R2', f'twin {self.m.names[d]} ({median:.1f} deg median, {worst:.1f} at worst)',
                                dress(base, self.clips.poses(d)))
            elif k not in self.left:
                if turned and turned[0] < TWIN:
                    self.turned[k] = turned[1]
                    self.left[k] = f"{self.m.names[turned[1]]} is TTT1's motion turned as a whole: TTT1's kept"

    def _key(self, command, conditions):
        """What a DR entry asks, in the engine's terms: (command, condition), None when it has no twin here."""
        if command >> 16: return None
        low = command & 0xffff
        cond = CONDITIONS.get(tuple(c for c, _ in conditions))
        if cond is None: return None
        if low == DR.END: return (jmv.END, 0)
        if low in (DR.DASH_FORWARD, DR.DASH_BACK): return (0xc000 + (low & 3), cond)
        if low >= 0x8000: return None
        return (low << 4 | 0x10, cond)

    def _roles(self, seeds):
        """Both graphs walked together, breadth first, from pairs already known. A base record takes
        the DR move its entry leads to in DR's list (same direction, same condition; an end for an
        end) when that move can dress it: the same length, or two waiting loops of other lengths
        (DR's played again), and a motion within ROLE degrees of TTT1's (past it, the two are not the same gesture,
        whatever the lists say)."""
        ref, m = self.ref, self.m
        queue = collections.deque(seeds)
        while queue:
            k, d = queue.popleft()
            if (k, d) in self.walked: continue
            self.walked.add((k, d))
            theirs = {}
            for c in m.cancels(d):
                key = self._key(c.command, c.conditions)
                if key is not None: theirs.setdefault(key, m.resolve(c.move))
            for e in ref.pack.cancels[k]:
                t, key = ref.target(e[3]), (e[0], e[1] >> 8)
                if not plain(e) or t is None or t not in self.why or key not in theirs: continue
                dd = theirs[key]
                if dd >= len(m.moves): continue
                if t in self.done:
                    if self.partner.get(t) == dd: queue.append((t, dd))     # the walk goes on through it
                    continue
                fit = self._fit(t, dd)
                if fit is None:
                    if self.turned.get(t) == dd: queue.append((t, dd))      # TTT1's kept, standing for dd: the walk goes on
                    continue
                self.partner[t], self.done[t] = dd, fit
                self.left.pop(t, None)
                queue.append((t, dd))

    def _fit(self, k, d):
        """(rule, note, poses) when DR move d can dress base record k, else None with the reason kept."""
        ref, m = self.ref, self.m
        base = ref.clip(k)
        try: animation = self.clips.poses(d)
        except Exception: return None
        travel = max(p[2] for p in base) - min(p[2] for p in base)
        # R196. A waiting loop is also two base records that end on each other: Paul's crouch (70 frames) ends on
        # the stretch it starts at frame 60, which ends on the crouch. Left out, DR's crouch (60 frames) became a
        # second record without the engine's number for the crouch: an opponent hit crouching stayed on Paul's
        # crouch, stretch included, and Paul back from the stretch stood on the base's list, without DR's moves.
        end = ref.target(ref.words(k)[jmv.RECOVERY] & 0xffff)
        back = end is not None and end != k and ref.target(ref.words(end)[jmv.RECOVERY] & 0xffff) == k
        loop = (end == k or back) and m.end(d) == d and travel < STILL
        if len(animation) == len(base): rule, how = 'R2', 'same place in the graph'
        elif not loop and len(animation) == len(base) + 1:
            # R407. The same movement one frame longer (a rise from the crouch of the character's own, 11 frames for the
            # common one's 10): its last pose, the one before the next move's first, is left out. Without it the record
            # stood for no DR move and had TTT1's list alone: every attack DR gives on the way up was lost.
            rule, how, animation = 'R407', f"same place in the graph, one frame longer than TTT1's {len(base)}", animation[:len(base)]
        elif loop: rule, how = 'R5', f"same place in the graph, a waiting loop: DR's {len(animation)} frames over TTT1's {len(base)}"
        else:
            self.left.setdefault(k, f"{m.names[d]} at the same place in the graph is {len(animation)} frames, TTT1's {len(base)}")
            return None
        dressed = dress(base, animation)
        median = self.clips.distance(dressed, base)[0]
        if median > ROLE:
            # The same place in the graph and the body about a half turn away is TTT1's lying
            # motion the other way round too (the face-down states: 177 degrees), whatever the limbs do.
            turned = relative(self.clips, dressed, base) < TWIN or median >= HALF_TURN
            if turned: self.turned.setdefault(k, d)
            self.left.setdefault(k, f"{m.names[d]} at the same place in the graph is "
                                 + ("TTT1's motion turned as a whole" if turned else f'{median:.0f} deg from TTT1: another gesture')
                                 + ": TTT1's kept")
            return None
        return (rule, f'{m.names[d]}, {how} ({median:.1f} deg from TTT1)', dressed)

    def _near(self):
        """The records still without DR's motion that TTT1's stance enters below its entry "at a distance or further",
        with no condition: DR writes both ("at P or further", "at P or nearer"), so its near entry is that one. The
        record takes its move, and what goes on from it by the walk (a back dash of the character's own)."""
        ref, m = self.ref, self.m
        far, near, seeds = set(), {}, []
        for c in m.cancels(m.stance):
            key = self._key(c.command, c.conditions)
            if key is None: continue
            if key[1] == CONDITIONS[(35,)]: far.add((key[0], c.conditions[0][1]))
            elif key[1] == CONDITIONS[(34,)] and (key[0], c.conditions[0][1]) in far: near.setdefault(key[0], m.resolve(c.move))
        for e in ref.pack.cancels[ref.pack.neutral]:
            t = ref.target(e[3])
            if e[1] or e[0] not in near or t not in self.why or t in self.done: continue
            fit = self._fit(t, near[e[0]])
            if fit is None: continue
            self.partner[t], self.done[t] = near[e[0]], fit
            self.left.pop(t, None)
            seeds.append((t, near[e[0]]))
        self._roles(seeds)

    def _side_steps(self):
        """DR's side step animations (its two side-step commands' moves from the stance) cut over
        TTT1's two records, each side taking the DR animation nearest to its own motion."""
        ref, m = self.ref, self.m
        steps = []
        for c in m.cancels(m.stance):
            d = m.resolve(c.move)
            if c.command in (DR.SIDE_STEP_1, DR.SIDE_STEP_2) and d not in steps and d < len(m.moves): steps.append(d)
        for first, second in SIDE_STEPS:
            a, b = (ref.target(ref.alia.get(x, 0)) for x in (first, second))
            if a is None or b is None or a in self.done and self.done[a][0] != 'R3': continue
            base = ref.clip(a) + ref.clip(b)
            fits = [(self.clips.distance(self.clips.poses(d), base)[0], d) for d in steps if self.clips.frames(d) == len(base)]
            if not fits:
                self.left[a] = self.left[b] = 'no DR side step of the two records\' length'; continue
            median, d = min(fits)
            animation, n = self.clips.poses(d), len(ref.clip(a))
            self.partner[a] = self.partner[b] = d
            self.done[a] = ('R6', f'{m.names[d]} frames 0..{n - 1} ({median:.1f} deg from TTT1)', dress(ref.clip(a), animation[:n]))
            self.done[b] = ('R6', f'{m.names[d]} frames {n}..{len(base) - 1}', dress(ref.clip(b), animation[n:]))
