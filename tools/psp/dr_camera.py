#!/usr/bin/env python3
"""Dark Resurrection's move cameras, for Tekken 3 (src/tekken3_dr_camera.c).

    python tools/psp/dr_camera.py tracks take.frames.json... --char KEY [--out dr/<key>/moveset/camera.json]
    python tools/psp/dr_camera.py pack OUT/Jin-DR-camera.txt --report report.json [--tracks ...] [--sheet ...]

`tracks` turns takes into a track per DR move, kept in tools/psp/data (numbers, about 20 KB a
character: design choice of 2026-10-25, the takes need PPSSPP and the game). `pack` writes the runtime's file for
a pack from dr_pack.py's report (its records); tools/dr_setup.py calls it after dr_pack.py.

In DR a move's extra property 0x815f (entry (0x8001 | 0x815f << 16, value), read as the move starts)
picks a camera of the engine, not a track of the moveset: 6 cuts to a close shot a few frames after
the move's hit (the Deathfist family), 82..90 and 27 turn round the fighters during a throw. The
cameras are taken from takes of DR filmed frame by frame (PPSSPP's memory, a frame per tick of the
player's counter +0x2D8): the camera 0x09B0FFB0 (eye +0x140, point looked at +0x150, view rows
+0x00 / +0x10 / +0x20 and their translation -R . eye +0x30, horizontal field of view in degrees +0x164,
55 in a fight), both players' hips (translation +0x760 / +0x768 of their
world matrix +0x730) and moves. The floor is at y 0.

A track is written in the attacker's frame at its first frame: origin on the floor under his hips,
forward towards the opponent's hips, up, and across the side the camera is on (Tekken 3 mirrors it
to the side its camera is on). Distances x 0.96 across the floor, x 0.95 up (the root's scale of
tools/psp/dr_convert.py). The target is the eye plus the view's third row, as far as the point
looked at: a hit's cut shakes the view's rotation, not its eye or that point.

The projection distance gives Tekken 3's picture DR's field of view, matched on the screen's height
(both pictures keep their proportions, so the width follows). Tekken 3 draws 368 x 480, shown 4:3,
and its view matrices scale y by 1.739 (480 x 4 / (368 x 3)): at a projection distance H it sees
184 / H across from the middle and 138 / H up. DR's field of view is across and it builds the height
for 16:9 while drawing 480 x 272: its camera's projection (+0x40, +0x54) is 240 / tan(fov / 2) across
and 16 / 9 x 272 / 480 of it up (461.06 and 464.47 at 55, read in DR's memory), so it sees
tan(fov / 2) x 9 / 16 up. Hence PROJECTION_SCALE / tan(fov / 2), 471 for DR's 55 (Tekken 3's own is
500, with a camera farther away). Measured on throws (the fighters' silhouettes cut out of DR's frames
against their polygons in Tekken 3's, overlap fitted), DR's are 1.00 times Tekken 3's at 55 and 0.99
at 38 (medians of 9 and 22 frames). The engine applies a DRCAM 3 track's projection (it keeps its
clamp's range open for it). DRCAM 1 and 2 tracks were written at 184 / tan(fov / 2), as if across
368 pixels (353 for 55), and the engine never applied them (it stayed at 500): they are kept so
(LEGACY_PROJECTION_SCALE).

A hit's track starts `delay` frames after the opponent's move changes in the attacker's move (the
first frame of the cut) and lasts as long as the field of view is not 55; a cut, no blend. Its eye
is on a circle round the point looked at, across from it or 60 degrees towards either end of the
fight's line, drawn by DR (two takes of a move gave both ends): written across, with that point
(the pivot), and Tekken 3 turns it. A throw's
starts with its record and lasts until the field of view is back to 55, blended in and out with
Tekken 3's camera. Records: each pack record whose DR move has a track; a move without one uses the
track of the move named in SHARED.

DR draws a throw's camera among several (Jin's 1+3: three in 24 takes). `tracks` sorts
a throw's takes into variants (eye turned the same way round the thrower, within VARIANT degrees all
along) and keeps each variant's middle take, weighted by its takes; Tekken 3 then draws among them as
camera_seq_load draws its own (rand() & 0xFFF against cumulative thresholds).

A throw is not symmetric (the thrower holds with one arm, the victim lands beside the line): DR keeps a
camera for either side of the line and plays the one of its camera's side, which Tekken 3 mirroring one take
does not give. A variant may then list its takes by side (camera.json: "sides", [{side, take, keys}], side 1 or
-1: the side DR's camera was on, as local() picks it): the pack writes a track per side, the same threshold, and
Tekken 3 plays the one of its camera's side (the other side's mirrored when that side has none). In the
attacker's frame DR's world is Tekken 3's mirrored across the line (the converter's reflection, dr_convert.py's
Rz(z) Ry(-y) Rx(-x)): a take filmed with DR's camera on one side plays with Tekken 3's on the other
(game_side). Measured on a throw (2026-12-10): the thrower's hips about 130 across on one side of the line in
DR, 90 to 100 on the other in the game.

Out: "DRCAM 1" ("DRCAM 2" when a record has variants, "DRCAM 3" when a variant has sides), then per track
"track <record> <hit|throw> <delay> <blend in> <blend out> <frames>" (DRCAM 2 adds the threshold, 0..4095:
a record's tracks in order, the first not below the draw plays; DRCAM 3 then the side of the line Tekken 3's
camera is on when it plays, 0 for either; "DRCAM 4", when a track has a release: then the release, the frames of the
blend into the game's key once the track is over, 0 for none; a hit then adds its pivot: across, forward) and a line per
frame: eye (across, up, forward), target, projection distance. A track's "blend_out" and "release" in the tracks'
file are optional (BLEND_OUT, no release), a variant's before its move's. A track with a release keeps DR's own return
to its fight camera (its shot's weight 1 to 0) with blend_out 0; its release is that return's length, and the engine
blends into the game's key over it at once, as a smoothstep (DR's return's curve, within 0.005). "DRCAM 5", when a
track's keys have an eighth number: every key line then ends with DR's shot's weight (0..4096) and its other six
numbers are that shot alone (DR's camera before its blend with its fight camera); the engine blends the shot with the
game's own key of the frame at that weight, so the track ends on the game's camera and its release, written 0, is
not used. "DRCAM 6", when a track has a "from": [hold, length, "linear" or "smooth"] (a variant's before its move's): the
throw goes on from another (a chain's next step, an escape), and DR's blend starts from the camera it last showed, not
from its fight camera. After the release come the three numbers (0 0 0 for the tracks without; 1 for smooth): the key
shown as the track starts is held `hold` frames, then goes to the fight camera's over `length`. Such a track's keys have
weights (DRCAM 5's) and its own blend in; one that only holds and lets go has weight 0 all along. "DRCAM 7", when a
"from" says "keep" (the third number 2): DR has a shot for the moves without a camera of their own that looks the way
the camera it shows looks, whatever that way is, at a point between the fighters. Its keys are such a take's; the
engine turns their eye round their target, so that the shot looks the way the key shown as it starts does, yaw and
pitch. The key shown is held `hold` frames where it is, the time the shot comes in. Such a track also starts with no
shot before it, and has one side, its take's: mirrored, the point it looks at would leave the fighters.
"""
import argparse, csv, json, math, struct, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / 'tools'), str(ROOT / 'tools/t5')]

CAMERA = 0x815f
HIT = {6}
DR_FOV = 55.0
ACROSS, UP = 0.96, 0.95
BLEND_IN, BLEND_OUT = 8, 16
TRACKS_MAX = 2048   # src/tekken3_dr_camera.c's TRACKS_MAX: the engine reads no more tracks from a pack's file
PROJECTION_SCALE = 138 * 16 / 9      # a DRCAM 3 track's projection distance times tan(fov / 2) (see the top)
LEGACY_PROJECTION_SCALE = 184        # DRCAM 1 and 2 tracks', never applied by the engine
CURVES = 'linear', 'smooth', 'keep'  # a "from"'s third value, by the number the pack's file gives it
# Moves with no take of their own, played with another's (a just frame's late press with the just frame's),
# from the profiles (dr/<key>/moveset/profile.py, section DR_CAMERA).
SHARED = {}
import dr_profile
dr_profile.fill('dr_camera', globals())


def camera_values(name):
    """{DR move name: value of its property 0x815f}, read from the ISO."""
    import dr_iso as D
    import t5_moveset as T
    disc = D.Disc()
    mot = D.moveset_from_iso(disc, name, D.H1, D.ANIMS1, D.COMMON1)
    ram = D.fake_ram(mot, D.H1)
    m = T.Moveset(ram, 0, T.DR)
    a, _ = m.lists['move']
    out = {}
    for i, v in enumerate(m.moves):
        p = m.u32(a + i * 76 + 0x30)
        for k in range(64) if p else ():
            x, val = struct.unpack_from('<II', ram, m.off(p + 8 * k))
            if not x and not val: break
            if x >> 16 == CAMERA: out[v['name']] = val
    return out


def records(report, sheet):
    """{DR move name: [pack records]}: a command's record (the sheet's DR move, or the report's own
    name for moves off the sheet) and the records a throw lists."""
    dr_of = {r['command']: r['DR move'] for r in csv.DictReader(open(sheet, encoding='utf-8'), delimiter='\t')}
    out = {}
    for cmd, m in report['moves'].items():
        name = dr_of.get(cmd) or cmd
        if isinstance(m.get('record'), int): out.setdefault(name, []).append(m['record'])
        for r, n in m.get('throw_records', ()):
            out.setdefault(n, []).append(r)
        # A new throw's sides (dr_pack new_throw: record, DR move, its victim's record and move, damage).
        for r, n, *_ in m.get('sides_made', ()):
            out.setdefault(n, []).append(r)
    return {k: sorted(set(v)) for k, v in out.items()}


def track(frames, move, hit):
    """(delay, frames of the track) of the take's camera in `move`, or None."""
    at = [i for i, f in enumerate(frames) if f['m1'] == move]
    if not at: return None
    wide = lambda f: abs(f['fov'] - DR_FOV) < 0.01
    if hit:
        before = frames[at[0]]['m2']
        h = next((i for i in at if frames[i]['m2'] != before), None)
        if h is None: return None
        c = next((i for i in range(h, len(frames)) if not wide(frames[i])), None)
        if c is None: return None
        e = c
        while e + 1 < len(frames) and not wide(frames[e + 1]): e += 1
        return c - h, frames[c:e + 1]
    s = at[0]
    if 'weight' in frames[s]:
        end = weight_end(frames, s)
        if end: return 0, frames[s:end]
    turned = [i for i in range(s, len(frames)) if not wide(frames[i])]
    e = turned[0] if turned else at[-1]
    while turned and e + 1 < len(frames) and not wide(frames[e + 1]): e += 1
    return 0, frames[s:max(e, at[-1]) + 1]


def weight_end(frames, s):
    """With DR's shot weight in the frames ('weight', its camera module's current shot +0x88): the index after a
    throw's track, the frame the weight is back to 0 after its last run down from 1 (DR's return to its fight
    camera: a smoothstep, then a straight line for the weight left when the move ends first), or None."""
    ws = [f['weight'] for f in frames[s:]]
    low = next((i for i, x in enumerate(ws) if x < 0.5), 0)            # past DR's own blend in
    full = [i for i in range(low, len(ws)) if ws[i] >= 0.999]
    for top in reversed(full):
        zero = next((i for i in range(top, len(ws)) if ws[i] <= 0.0005), None)
        if zero is not None and all(ws[i] < 0.999 for i in range(top + 1, zero)): return s + zero + 1
    return None


def shot(frames):
    """DRCAM 5: the frames with DR's shot alone where it weighs ('shot_eye', 'shot_target', 'shot_fov': the current
    shot's +0x60, +0x70, +0x80, before DR blends it with its fight camera at 'weight'); where it weighs nothing, the
    camera shown (the fight camera's). local() then ends each key with the weight."""
    out = []
    for f in frames:
        if f['weight'] > 0.0001:
            d = [f['shot_target'][k] - f['shot_eye'][k] for k in range(3)]
            n = math.sqrt(sum(c * c for c in d)) or 1.0
            f = dict(f, eye=f['shot_eye'], target=f['shot_target'], view=[c / n for c in d], fov=f['shot_fov'])
        out.append(f)
    return out


def projection(fov, scale=PROJECTION_SCALE):
    """The projection distance that gives Tekken 3 DR's field of view fov (degrees, across)."""
    return round(scale / math.tan(math.radians(fov) / 2))


def local(frames, scale=LEGACY_PROJECTION_SCALE):
    """Each frame's eye, target and projection distance (at scale, see the top) in the first frame's attacker
    frame."""
    f0 = frames[0]
    ox, oz = f0['h1']
    dx, dz = f0['h2'][0] - ox, f0['h2'][1] - oz
    n = math.hypot(dx, dz) or 1.0
    fx, fz = dx / n, dz / n
    sx, sz = fz, -fx                        # across, as the runtime (side then picked by the camera)
    e0 = f0['eye']
    side = 1 if (e0[0] - ox) * sx + (e0[2] - oz) * sz >= 0 else -1
    def point(p):
        x, z = p[0] - ox, p[2] - oz
        return [round(side * (x * sx + z * sz) * ACROSS), round(p[1] * UP), round((x * fx + z * fz) * ACROSS)]
    out = []
    for f in frames:
        e, v = f['eye'], f['view']
        d = math.dist(e, f['target'])
        out.append(point(e) + point([e[k] + v[k] * d for k in range(3)]) + [projection(f['fov'], scale)]
                   + ([max(0, min(4096, round(f['weight'] * 4096)))] if 'weight' in f else []))
    return out


def to_side(keys):
    """A hit's cut turned round the point looked at (its first frame's target) so that its eye is
    straight across from it, and that point: DR draws the cut's angle, across or 60 degrees
    towards either end of the fight's line (the same move gave both ends in two takes)."""
    ps, pf = keys[0][3], keys[0][5]
    a = math.atan2(keys[0][2] - pf, keys[0][0] - ps)
    c, s = math.cos(-a), math.sin(-a)
    out = []
    for k in keys:
        row = list(k)
        for i in (0, 3):
            x, z = k[i] - ps, k[i + 2] - pf
            row[i], row[i + 2] = round(ps + x * c - z * s), round(pf + x * s + z * c)
        out.append(row)
    return out, (ps, pf), round(math.degrees(a))


VARIANT = 30.0     # degrees: two takes of a throw whose eyes turn apart more than that are two variants


def turn(keys):
    """The eye's angle round the thrower (degrees, across against forward), per frame."""
    return [math.degrees(math.atan2(k[0], k[2])) for k in keys]


def apart(a, b):
    """The largest angle between two takes' eyes over their common frames."""
    return max((abs((x - y + 180) % 360 - 180) for x, y in zip(turn(a), turn(b))), default=0.0)


def variants(takes):
    """takes: [(name, keys)] of one throw. [(middle take's name, its keys, number of takes)], most taken first."""
    groups = []
    for name, keys in takes:
        g = next((g for g in groups if apart(g[0][1], keys) <= VARIANT), None)
        if g is None: groups.append([(name, keys)])
        else: g.append((name, keys))
    out = []
    for g in groups:
        mid = min(g, key=lambda t: sum(apart(t[1], u[1]) for u in g))
        out.append((mid[0], mid[1], len(g)))
    return sorted(out, key=lambda v: -v[2])


NL = '\n'


def cmd_tracks(a):
    import dr_convert
    values = camera_values(dr_convert.fighter(a.char)[0])
    a.out = a.out or dr_profile.moveset_file(a.char, 'camera.json')
    found, takes = {}, {}
    for path in a.takes:
        frames = json.loads(path.read_text())['frames']
        for move in dict.fromkeys(f['m1'] for f in frames):
            if move not in values: continue
            hit = values[move] in HIT
            if hit and move in found: continue
            got = track(frames, move, hit)
            if not got or len(got[1]) < 2: continue
            keys, pivot, angle = local(got[1]), None, None
            if hit:
                keys, pivot, angle = to_side(keys)
                found[move] = dict(value=values[move], hit=hit, delay=got[0], pivot=pivot, take=path.name, keys=keys)
                print(f'{move}: hit {values[move]}, {len(keys)} frames, delay {got[0]}, taken at {angle} degrees ({path.name})')
            else:
                takes.setdefault(move, []).append((path.name, keys))
    for move, ts in takes.items():
        vs = variants(ts)
        found[move] = dict(value=values[move], hit=False, delay=0, pivot=None, take=vs[0][0], keys=vs[0][1])
        if len(vs) > 1:
            found[move]['variants'] = [dict(take=n, takes=c, keys=k) for n, k, c in vs]
        print(f'{move}: throw {values[move]}, {len(ts)} takes, '
              + ', '.join(f'{c} x {len(k)} frames ({n}, ends at {turn(k)[-1]:.0f} degrees)' for n, k, c in vs))
    missing = [m for m, v in sorted(values.items()) if (v in HIT or v >= 27) and m not in found and SHARED.get(m) not in found]
    if missing: print('no take: ' + ', '.join(missing))
    a.out.write_text(json.dumps(dict(_='tools/psp/dr_camera.py tracks; distances in Tekken 3 units', tracks=found),
                                separators=(',', ':')) + '\n')
    print(f'{a.out}: {len(found)} tracks')


def game_side(side):
    """The side of the line Tekken 3's camera is on for a take filmed with DR's on `side` (local()'s): the other one,
    DR's world being Tekken 3's mirrored across the line (see the top)."""
    return -side


def variants(t):
    """A track's variants (the takes it is drawn among); a single take as one, with its sides if it lists them."""
    if t.get('variants'): return t['variants']
    return [dict(takes=1, keys=t.get('keys'), **({'sides': t['sides']} if 'sides' in t else {}))]


def pack(out, report, tracks, sheet, log=print):
    """<Name>-DR-camera.txt for a pack: the tracks on the records of dr_pack.py's report (a dict).
    Returns the number of tracks written; refuses (ValueError) more than the engine reads (TRACKS_MAX)."""
    found = json.loads(Path(tracks).read_text())['tracks']
    recs = records(report, sheet)
    used = [found[m if m in found else SHARED.get(m)] for m in recs if (m if m in found else SHARED.get(m)) in found]
    drawn = any('variants' in t for t in used)
    sided = any('sides' in v for t in used for v in variants(t))
    weighted = any(len(k) == 8 for t in used for v in variants(t) for sd in v.get('sides') or [v] for k in sd['keys'][:1])
    origin = lambda t, v: v.get('from', t.get('from'))
    chained = any(origin(t, v) for t in used for v in variants(t))
    kept = any(origin(t, v) and origin(t, v)[2] == 'keep' for t in used for v in variants(t))
    for t in used:
        for v in variants(t):
            if not origin(t, v): continue
            hold, length, curve = origin(t, v)
            short = min(len(sd['keys']) for sd in v.get('sides') or [v])
            if t['hit'] or curve not in CURVES or hold < 0 or length < 1 or hold + length > short \
                    or any(len(k) != 8 for sd in v.get('sides') or [v] for k in sd['keys']):
                raise ValueError(f'{tracks}: "from" {origin(t, v)} needs a throw\'s weighted keys, as long as it at least')
            if curve == 'keep' and len(v.get('sides') or []) != 1:
                raise ValueError(f'{tracks}: "keep" needs its take\'s side, that one alone')
    held = weighted or any(v.get('release', t.get('release')) for t in used for v in variants(t))
    lines = ['DRCAM 7' if kept else 'DRCAM 6' if chained else 'DRCAM 5' if weighted else 'DRCAM 4' if held else 'DRCAM 3' if sided else 'DRCAM 2' if drawn else 'DRCAM 1']
    sided = sided or held
    # DRCAM 3 and up apply every key's projection: a hit's cut written by cmd_tracks (local()'s legacy scale, unless
    # it says 'scale') goes over to PROJECTION_SCALE; DRCAM 1 and 2 files keep it as written (never applied)
    applied = lines[0] >= 'DRCAM 3'
    for move, recs_of in sorted(recs.items()):
        src = move if move in found else SHARED.get(move)
        if src not in found: continue
        t = found[src]
        vs = variants(t)
        total, seen = sum(v['takes'] for v in vs), 0
        for r in recs_of:
            seen = 0
            for v in vs:
                seen += v['takes']
                # camera_seq_load's cumulative threshold: rand() & 0xFFF not above it plays this one
                thr = f' {4095 if seen == total else round(seen * 4096 / total) - 1}' if drawn or sided else ''
                for sd in v.get('sides') or [dict(side=0, keys=v['keys'])]:
                    lines.append(f"track {r} {'hit' if t['hit'] else 'throw'} {t['delay']} {0 if t['hit'] or origin(t, v) else BLEND_IN} "
                                 f"{0 if t['hit'] else v.get('blend_out', t.get('blend_out', BLEND_OUT))} {len(sd['keys'])}{thr}"
                                 + (f" {game_side(sd['side'])}" if sided else '') + (f" {0 if weighted else v.get('release', t.get('release', 0))}" if held else '')
                                 + (' %d %d %d' % ((*origin(t, v)[:2], CURVES.index(origin(t, v)[2])) if origin(t, v) else (0, 0, 0)) if chained else '')
                                 + (' %d %d' % tuple(t['pivot']) if t['hit'] else ''))
                    # DRCAM 5: every key with its weight (a key without one: 4096, the shot alone)
                    rescale = applied and t['hit'] and t.get('scale', LEGACY_PROJECTION_SCALE) == LEGACY_PROJECTION_SCALE
                    lines += [' '.join(map(str, list(k[:6]) + [round(k[6] * PROJECTION_SCALE / LEGACY_PROJECTION_SCALE) if rescale else k[6]]
                                       + ([k[7] if len(k) == 8 else 4096] if weighted else []))) for k in sd['keys']]
        log(f'{move}: records {recs_of}' + (f' (track of {src})' if src != move else '')
            + (f", {len(vs)} variants ({' / '.join(str(v['takes']) for v in vs)} takes)" if len(vs) > 1 else '')
            + (", Tekken 3's camera sides " + ' / '.join(','.join('%+d' % game_side(x['side']) for x in v['sides']) if 'sides' in v
                                                    else 'either' for v in vs)
               if sided else ''))
    unused = sorted(m for m in found if m not in recs)
    if unused: log('no pack record plays: ' + ', '.join(unused))
    n = sum(l.startswith('track') for l in lines)
    if n > TRACKS_MAX:
        raise ValueError(f'{out}: {n} camera tracks, more than the engine reads ({TRACKS_MAX}, src/tekken3_dr_camera.c)')
    out = Path(out); out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(NL.join(lines) + NL)
    log(f'{out}: {n} tracks')
    return n


def cmd_pack(a):
    pack(a.out, json.loads(a.report.read_text(encoding='utf-8', errors='replace')), a.tracks, a.sheet)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    t = sub.add_parser('tracks')
    t.add_argument('takes', type=Path, nargs='+')
    t.add_argument('--char', required=True)
    t.add_argument('--out', type=Path, help='default dr/<char>/moveset/camera.json')
    p = sub.add_parser('pack')
    p.add_argument('out', type=Path)
    p.add_argument('--report', type=Path, required=True)
    p.add_argument('--tracks', type=Path, required=True)
    p.add_argument('--sheet', type=Path, required=True)
    a = ap.parse_args()
    {'tracks': cmd_tracks, 'pack': cmd_pack}[a.cmd](a)


if __name__ == '__main__':
    main()
