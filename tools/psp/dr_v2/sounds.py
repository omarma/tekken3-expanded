"""The sounds of the records made from DR moves, as DR plays them.

From the character's measured table (dr/<key>/moveset/sounds.json, tools/psp/dr_move_sounds.py), the
same rules as the first chain's:

- the cry: the one the move's sound list names (0x20nn: attack cry n; 0x23E7: none, R506), else on an
  attack DR's own draw of an attack cry;
- the impact of a hit: DR's sound for the move (measured), else the table's rule by hitting limb
  (punch, kick) and damage: a marked sound of the pack's .jus;
- the timed sounds of a move (property 0x815A at a frame: throws, follow-ups): an event script of the
  record's own, the cry on it at frame 1;
- the swing: DR's, a marked sound, last (the runtime plays it in place of the engine's whoosh);
- the timed sounds of the other fighter (property 0x815B: a throw's victim): a sample goes on the
  record's own script (who plays a sample does not matter); a cry goes on the script of the record
  the victim plays, at the same frame, so that it is said in the victim's voice; a K.O. cry asked of
  the other fighter as well (R197);
- a sound DR plays at a frame of the move and names nowhere in its file, measured (R508: `at` of the
  table's `moves`, [[frame, sound]]; a take-off, the grab of a tackle);
- a voice line (property 0x815E at a frame, 0xccnn: line nn of the container of DR character cc, the
  character's own number: Jin 0x09nn, Paul 0x00nn; 0x80DD beside it is the same line's number in
  the game): the pack's sound LINE + nn started there and stopped on the pose's last frame (not at
  DR's 0x80DE); the high byte is the container's (the character's), and a 0x815E DR does not fire
  at its frame (0x8000 | n) is said at the frame of 0x80DD. R311 (DR_PACK ENTRY_FRAMES): 0x8000 | n is n
  frames after the entry into the move, and the line is said there. R409 (DR_PACK LINES_SAID_WHOLE, moves by name): no stop.

A move of more than 255 frames is cut into records (R28): each timed sound, voice line and cry of the
other fighter goes on the record that holds its frame, counted from that record's start, in an event
script of its own (R198, as R190 does for entries and timed properties).

A record's list holds three entries at most (the engine reads three). Without a table for the
character, the records keep no sound and the coverage says so.
"""
import collections
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / 'tools/psp')]
import dr_move_sounds as MS

TIMED = 0x815A
OTHER = 0x815B                       # the same for the other fighter
PAIR = 0x8159                        # the same once for the two (the answer to a parry), only for a code of the table's `timed`
LINE, LINE_STOP, LINE_NUMBER = 0x815E, 0x80DE, 0x80DD
# A line's loudness in the pack (dBFS of its active part). The engine mixes a pack's sounds at twice their
# level and the cries at a quarter: -21 here is -15 at the output, 6 to 7 dB over the cries and
# about the announcer's name. The first level, the cries' own (the first chain's gains, 0.2 and half that
# for an entrance), was judged too low (2026-11-29).
LINE_LEVEL = -21.0
SCRIPT = 0x8000                      # a sound-list entry that names an event script
KICK_BONES = 12                      # the engine's bones from 12 on are the legs'


def voiceclip(m, move):
    """The sound list of a DR move (+0x2C): halfwords ended by 0xFFFF."""
    at, out = m.moves[move].voice, []
    while at and len(out) < 16:
        v = struct.unpack_from('<H', m.mot, m.o(at))[0]; at += 2
        if v == 0xffff: break
        out.append(v)
    return out


def victim(a, move):
    """The move the other fighter plays while `move` holds it (a throw: every cell of its reaction lists
    that has a record names the same move), else None."""
    found = set()
    for _, _, rx in a.hit_entries(move):
        for d in a.cells(rx)[1:]:
            d = a.m.resolve(d)
            if d in a.rec_of: found.add(d)           # not the cells left empty (the stance, DR's "no reaction")
    return found.pop() if len(found) == 1 else None


def next_steps(a, held):
    """R231: {move: the victim's} for the second step of a paired throw, which no reaction list names. Both sides go
    on by themselves at the same frame, the thrower by an entry with no input and no condition, his victim by the
    end of the move: the two moves they go on to are played together."""
    m, out = a.m, {}
    for move, v in held.items():
        if v is None: continue
        on = next((c for c in m.cancels(move) if c.command == 0 and not c.conditions and c.start == c.end), None)
        if on is None or on.start != m.moves[v].frames: continue
        mine, theirs = m.resolve(on.move), m.end(v)
        if theirs != m.stance and theirs in a.rec_of and mine in held and held[mine] is None: out[mine] = theirs
    return out


NO_CRY = 999                         # R506: the attack cry 0x23E7 says nothing in DR, and stops its draw of a cry
CRIES = (2, 3, 4)                    # attack, hurt and K.O. cries: said in the voice of who plays the record


def pieces_of(rec):
    """The last frame a timed sound may take on each record a move is cut into (R28): the first record's
    poses, then 255 frames a record."""
    more = getattr(rec, 'more', None) or []
    return [max(len(rec.poses) - 1, 1)] + [max(len(more[i:i + 255]) - 1, 1) for i in range(0, len(more), 255)]


def apply(assembly, first_script):
    """Gives every record made from a DR move its sounds; returns the event scripts made ({id: entries})
    and the timed codes the table has no sound for."""
    a, m = assembly, assembly.m
    table = MS.table(a.key)
    if not table:
        a.cover.add('sounds', 'to do', '3.2 sounds', a.key, 'no measured table for this character')
        return {}, {}
    index, rules = MS.sounds(table), table['rules']
    mark = lambda category, name: category << 12 | MS.MARK | index[name]
    scripts, left = {}, collections.Counter()
    a.lines = {}                                 # voice line -> its loudness (files())
    theirs = collections.defaultdict(list)       # move -> (frame, cry) the move the other fighter plays asks of it
    held = {move: victim(a, move) for move in a.rec_of}
    held.update(next_steps(a, held))
    holder = {v: move for move, v in held.items() if v is not None}
    for move in a.rec_of:
        for frame, pid, value in m.properties(move):
            if pid != OTHER or frame & 0x8000 or value >> 12 not in CRIES: continue
            v = held[move] if held[move] is not None else holder.get(move)       # the victim's move, or the thrower's
            if v is None: a.cover.add('sounds', 'to do', 'R82', m.names[move], f"the other's cry {value:#06x}: no record the other fighter plays")
            else: theirs[v].append((frame, value))
    for move, rec in sorted(a.rec_of.items()):
        mv, name = m.moves[move], m.names[move]
        own, attack = table['moves'].get(name, {}), mv.active_start > 0
        damage = rec.words[5] & 0xffff
        kick = attack and (rec.words[10] & 0xff) >= KICK_BONES
        new, cry = [], None
        forced = [v for v in voiceclip(m, move) if v >> 12 == 2]
        if forced and forced[0] & 0xfff == NO_CRY: a.cover.add('sounds', 'converted', 'R506', name, 'no cry, as its list asks')
        elif forced: cry = forced[0]
        elif attack: cry = MS.DR_DRAW
        if attack and damage < 16384:
            impact = own.get('impact')
            if impact is None:
                impact = next(n for top, n in rules['impact']['kick' if kick else 'punch'] if damage <= top)
            if impact: new.append(mark(7, impact))
        raw = []                                 # (frame in the whole move, entry without its frame)
        props, last = m.properties(move), max(len(rec.poses) - 1, 1)
        for frame, pid, value in props:
            if pid == LINE and frame & 0x8000 and a.entry_frames: frame &= 0x1fff       # R311
            if pid == LINE and frame & 0x8000:
                # A line DR does not fire at its own frame (0x8000 | n: the move's start, not read) is
                # said at the frame of the line's number in the game (0x80DD) in the same move.
                said = [f for f, p, _ in props if p == LINE_NUMBER and not f & 0x8000]
                if not said: continue
                frame = said[0]
            if frame & 0x8000: continue
            if pid == LINE:
                # The high byte is the character's line container (Jin 9, Devil Jin 0x1D, Paul 0); it is
                # the DR character's number for Jin and Paul, not for Devil Jin (26): not tested.
                # The line is said whole, stopped at the pose's last frame only. DR's 0x80DE (LINE_STOP)
                # falls past the line's end in every pose but Devil Jin's win B, where it cut a line of 4.8 s
                # after 1.1 s (frame 166 of 404). A pose longer than a record (its first 255 frames here,
                # the rest on records of their own) gets no stop: on the first record's last frame it cut the
                # same line after 2.6 s; the line ends before the pose does.
                n = value & 0xff
                line = MS.MARK | (MS.SND.LINE + n)
                raw.append((frame, 1 << 12 | (1 << 12 | line) << 16))
                # R409 (DR_PACK LINES_SAID_WHOLE): the pose named gets none either: its line, longer than the frames
                # shown of an entrance (R220, R308), ends in the fight's first moments.
                if name in a.lines_said_whole: a.cover.add('sounds', 'converted', 'R409', name, 'its line said to its end, past the pose')
                elif not getattr(rec, 'more', None): raw.append((last, 1 << 12 | line << 16))
                a.lines[n] = LINE_LEVEL
                continue
            if pid == PAIR and f'{value:#06x}' in table['timed']: pid = TIMED
            if pid not in (TIMED, OTHER) or (pid == OTHER and (not value or value >> 12 in CRIES)): continue
            code = value >> 12
            timed = table['timed'].get(f'{value:#06x}') or (f'c{value & 0xfff}' if code in (1, 6, 7) else None)
            if code in (2, 3): raw.append((frame, 1 << 12 | value << 16))
            elif timed in index: raw.append((frame, 1 << 12 | mark(7, timed) << 16))
            else: left[f'{value:#06x}'] += 1
        raw += [(f, 1 << 12 | v << 16) for f, v in theirs.get(move, ())]
        raw += [(f, 1 << 12 | mark(7, n) << 16) for f, n in own.get('at', ())]
        pieces = pieces_of(rec)
        events, later = [], collections.defaultdict(list)
        for frame, entry in raw:
            k = min(max(frame - 1, 0) // 255, len(pieces) - 1)
            at = min(max(1, frame - 255 * k), pieces[k])
            # R222: the engine starts a win pose's script on the pose's second frame (its script clock is set
            # to the frame it is read at, less one): an entry at frame 1 was never said (a line, 2026-12-21).
            if not k and at == 1 and rec in getattr(a, 'win_poses', ()):
                at = min(2, pieces[0])
                a.cover.add('sounds', 'converted', 'R222', name, 'an entry at frame 1 of a win pose, said at frame 2')
            (later[k] if k else events).append(at | entry)
        rec.later_sounds = {}
        if not attack and not events and not later and cry is None: continue
        if events:
            if cry is not None: events.append(1 | 1 << 12 | cry << 16)
            sid = first_script + len(scripts)
            scripts[sid] = sorted(events, key=lambda x: x & 0xfff) + [0]
            new.append(SCRIPT | sid)
        elif cry is not None: new.insert(0, cry)
        for k, entries in sorted(later.items()):
            sid = first_script + len(scripts)
            scripts[sid] = sorted(entries, key=lambda x: x & 0xfff) + [0]
            rec.later_sounds[k] = [SCRIPT | sid]
            a.cover.add('sounds', 'converted', 'R198', m.names[move], f'{len(entries)} timed sounds on its record {k + 1}')
        if attack:
            new.append(mark(6, own.get('swing') or rules['swing']['kick' if kick else 'punch']))
        rec.sounds = new[:3]
        a.cover.add('sounds', 'converted', '3.2 sounds')
    for code, n in left.items(): a.cover.add('sounds', 'dropped', 'A10', '', f'timed sound {code} (x{n}): not in the measured table')
    return scripts, left


def files(key, out, base_sfx, lines=None):
    """<Name>-DR-voices.juv and <Name>-DR-sfx.jus (the referent's .jus with DR's sounds, and the voice
    lines the pack plays: {n: loudness}) into `out`.

    A character with a voice table of its own (dr/<key>/moveset/voices.json: a DR character that is
    not a native, Devil Jin) brings what the first chain put in its .jus beside the moves' sounds: its
    laser's sound (1024), its name said by the announcer (1025), DR's common sounds its poses play (1100 +
    n), from the same functions (tools/psp/dr_sounds.py). Its lines are the ones the pack plays."""
    if (ROOT / 'dr' / key / 'moveset' / 'voices.json').is_file():
        import dr_iso as D
        import dr_sounds as DS
        t, disc = DS.table(key), D.Disc(D.ISO)
        base = DS.jus(Path(base_sfx).read_bytes(), DS.laser(disc, t), DS.announcer(disc, t), extra=DS.common(disc, t))
        staged = Path(out) / 'referent-sfx.jus.tmp'
        staged.write_bytes(base)
        try: return MS.build(key, out, staged, lines=lines)
        finally: staged.unlink(missing_ok=True)
    return MS.build(key, out, base_sfx, lines=lines)
