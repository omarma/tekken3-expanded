#!/usr/bin/env python3
"""Practice COMBO TRAINING for the TTT1 guests.

Tekken 3 keeps the training combos in the Practice overlay: a per-character
table at 0x800B25F8 (8 bytes: first combo, count; 20 characters, indexed by
the moves key, actor +0x16), combos of 12 bytes (inputs, expected list,
number of inputs, size of the list). An input = 4 bytes: buttons (1 = button
2, 2 = button 4, 4 = button 3, 8 = button 1), directions (1 up, 2 forward,
4 down, 8 back; the game swaps forward / back by side), duration in frames.
The demonstration (PLAY = SELECT) replays these inputs; the training compares
the moves played (move number, actor +0xA0, logged at each attack) with the
expected list: one halfword = number of moves, then the numbers.

TTT1 has no such mode. The combos come from the Tekken wiki ("10 hit combo" /
"String Hits" sections and strings of the move list, pages fetched by
movelist.py); the delays and the expected moves are measured in game:

  python3 tools/ttt1/combos.py probe <key> [...]   # in game (build-opt-dbg)
  python3 tools/ttt1/combos.py build [<key> ...]   # <Name>-TTT1-combos.bin packs
  python3 tools/ttt1/combos.py list <key>          # candidates read from the wiki

probe writes tools/data/combos/<key>.json (tracked by git); build, without a
key, writes the pack of each probed guest and copies those of Tetsujin's and
Unknown's donors (tools/ttt1_setup.py calls it). Pack (little-endian):
u16 number of combos, then per combo u16 inputs, u16 moves, inputs
(4 bytes each), moves (u16: index in the guest's graph; the runtime adds the
player's base, 8192 or 8192 + 4096).
"""
import json, re, struct, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / 'workspace/ttt1-import'
SRC = ROOT / 'tools/data/wiki'                 # text of the wiki pages, in the repository
# Measured results (tracked by git, nothing from the ROM: wiki notations and
# names, delays, move indices); the in-game trials stay under workspace/.
OUT = ROOT / 'tools/data/combos'
RUN = WORK / 'combos/run'
sys.path.insert(0, str(Path(__file__).resolve().parent))
from movelist import PAGES, rows, MOTIONS
import jmv

MAX_COMBOS = 9                      # one digit of COMBO TYPE (COMBO_MAX in tekken3_ttt1_practice.c)
FILL = 7                            # strings complete the 10 hit combos up to there (the natives have 2 to 7)
MAX_INPUTS = 50                     # overlay buffer (0x800B8C10)
MAX_MOVES = 48                      # 50 halfwords, count included, log right after
BASE_ID = jmv.BASE_ID
IDLE = 3                            # move number of the idle guard
MAX_TRIALS = 30                     # fallback search (combo outside the graph)
PRESS, GAP = 4, 12                  # frames per press, initial delay between two presses
RUN_FRAMES = 24                     # neutral after a dash, for a move that only starts later in it

# Pages whose moves the guest shares in TTT1 (movelist.PAGES); Devil also
# has Kazuya's strings. Tetsujin copies a random character.
BORROW = {'devil': ['kazuya'], 'angel': ['kazuya']}
# Natives that Unknown never takes (tools/ttt1_import.py, natives section):
# their own pack in natives/<key>, probed on Unknown carrying it, as the
# other natives' moves were (unknown@paul...).
NATIVES = ('kuma', 'ogre', 'gunjack', 'trueogre')

DIRS = {'u': 1, 'f': 2, 'd': 4, 'b': 8, 'u/f': 3, 'd/f': 6, 'd/b': 12, 'u/b': 9}
BUTTON = {1: 8, 2: 1, 3: 4, 4: 2}   # Tekken button -> bit of the game's input


def parse(command):
    """Sequence of steps (directions, buttons, prefix) of a wiki command, or
    None. Prefix: 'tap' (direction alone), 'N', 'WS' (while rising)."""
    c = re.sub(r'\([^)]*\)', ' ', command).replace('~', ',').strip().rstrip(',')
    for k, v in MOTIONS.items(): c = re.sub(rf'\b{k}\b', v, c, flags=re.I)
    steps = []
    for part in re.split(r'\s*,\s*', c):
        part = part.strip()
        if not part: return None
        kind = None
        m = re.match(r'^(WS|FC)\s*\+?\s*', part)
        if m: kind, part = m.group(1), part[m.end():]
        if part == 'N': steps.append((0, 0, 'N')); continue
        m = re.fullmatch(r'(?:([udbfUDBF](?:/[bfBF])?)(?:\+|$))?((?:[1-4]\+)*[1-4])?', part)
        if not m or not (m.group(1) or m.group(2)): return None
        d = DIRS.get(m.group(1).lower()) if m.group(1) else 0
        if m.group(1) and d is None: return None
        b = 0
        for x in (m.group(2) or '').split('+'):
            if x: b |= BUTTON[int(x)]
        steps.append((d, b, kind or ('tap' if not b else None)))
    return steps


# DR movesets (tools/dr_setup.py): key 'dr-<name>' (dr-jin), wiki page dr/<name>/moveset/movelist.wiki,
# measured combos dr/<name>/moveset/combos.json,
# <Radical>-DR-* pack of the TEKKEN3_DR_ROSTER catalogue (else the import's). A native plays its DR
# moves (TEKKEN3_NATIVE_MOVES=dr); a DR character with no native takes Jin's place
# (TEKKEN3_FORCE_FIGHTERS).
def dr_key(key): return key.startswith('dr-')


def dr_file(key, name):
    sys.path.insert(0, str(ROOT / 'tools'))
    import dr_profile
    return dr_profile.moveset_file(key[3:], name)


def wiki_file(page):
    """The wiki text of a page: tools/data/wiki/<page>.wiki, a DR moveset's in its folder."""
    return dr_file(page, 'movelist.wiki') if dr_key(page) else SRC / f'{page}.wiki'


def measured_file(key):
    """A moveset's measured combos: tools/data/combos/<key>.json, a DR moveset's in its folder."""
    return dr_file(key, 'combos.json') if dr_key(key) else OUT / f'{key}.json'


def dr_roster():
    import os
    return Path(os.environ.get('TEKKEN3_DR_ROSTER') or WORK / 'roster')


def dr_radical(key):
    sys.path[:0] = [str(ROOT / 'tools/psp'), str(ROOT / 'tools/t5')]
    import dr_convert
    return dr_convert.fighter(key[3:])[2]


def pack_prefix(key):
    """(guest folder, prefix) of a key: 'kazuya' -> Kazuya-TTT1, 'unknown@paul'
    -> Unknown@Paul-TTT1 (a donor's moveset, Tetsujin / Unknown), 'dr-jin' -> Jin-DR."""
    if dr_key(key): return dr_roster(), f'{dr_radical(key)}-DR'
    if key in NATIVES: return WORK / 'natives' / key, f'{key.capitalize()}-TTT1'
    guest, _, donor = key.partition('@')
    name = guest.capitalize() + ('@' + donor.capitalize() if donor else '')
    return WORK / guest / 'guest', f'{name}-TTT1'


def stage_native(exe, key):
    """The moveset of native `key` as a donor of Unknown in the test build's
    catalogue (exe/mods/ttt1): Unknown@<Name>-TTT1-*, line of donors.txt."""
    import shutil
    folder, prefix = pack_prefix(key)
    cat, name = Path(exe).parent / 'mods/ttt1', key.capitalize()
    for f in ('combat.jmv', 'tables.jst', 'idle.poses', 'sfx.jus'):
        shutil.copyfile(folder / f'{prefix}-{f}', cat / f'Unknown@{name}-TTT1-{f}')
    moveset = json.loads((folder / 'import-report.json').read_text())['keys']['moveset']
    # First donor: the runtime reads at most 24 (DONOR_MAX), Unknown has 23.
    donors = cat / 'Unknown-TTT1-donors.txt'
    lines = [l for l in donors.read_text().splitlines() if l.split()[:1] not in ([n.capitalize()] for n in NATIVES)]
    head = 1 if lines[:1] == ['switch button'] else 0
    donors.write_text('\n'.join(lines[:head] + [f'{name} {moveset}'] + lines[head:]) + '\n')


# 10 hit combos: the start TTT's own command list names in words, as inputs, and the commands that
# list starts otherwise than the wiki (page -> wiki's start, TTT's).
STANCES = {'During Left Flamingo': 'f+3,', 'During Right Flamingo': 'f+4,'}
# After the stance, the wait with which the next move starts at the same frame from either of his
# stances (f+3 is 176 from one, 295 from the other): a second demonstration starts where the first
# one left him.
STANCE_WAIT = 18
TTT_COMMANDS = {'lei': ('b+1, 2, 1, 3+4', '1, 2, 1, 3+4'), 'yoshimitsu': ('4, 4, 2, 2, 1', '4, 4, 2, 2, 1, 1'),
                'jin': ('f, f+2, 1', 'f, f, N, 2, 1')}


def ten_command(page, command):
    """A 10 hit combo's command as parse() reads it: stance entered first (Hwoarang), [4~3] an
    ordinary pair of presses (Eddy), N+4 a press with no direction (Law)."""
    wiki, ttt = TTT_COMMANDS.get(page, ('', ''))
    if command.startswith(wiki): command = ttt + command[len(wiki):]
    for words, start in STANCES.items(): command = command.replace(words, start)
    return re.sub(r'\bN\+', '', re.sub(r'\[([^\]]*)\]', r'\1', command))


def candidates(key):
    """(name, command, announced moves): wiki combos, then move strings."""
    page = key.partition('@')[2] or key          # a donor has its character's page
    pages = [page] + BORROW.get(page, [])
    tens, strings, seen = [], [], set()
    for page in pages:
        f = wiki_file(page)
        if not f.is_file(): continue
        text = f.read_text()
        for title, cmd in re.findall(r'\[\[([^|\]]*Hit Combo[^|\]]*)\|(.+?)\]\]', text):
            cmd = ten_command(page, cmd)
            steps = parse(cmd)
            if steps and cmd not in seen:
                seen.add(cmd); tens.append((re.sub(r'\s*\(.*\)', '', title), cmd, steps))
        for section, name, raw in rows(text):
            if 'hrow' in section or 'ombo' in section and 'Hit' in name: continue
            cmd = re.sub(r'\[\[(?:[^|\]]*\|)?([^\]]*)\]\]', r'\1', raw)
            steps = parse(cmd)
            if not steps or cmd in seen: continue
            presses = sum(1 for s in steps if s[1])
            if presses >= 3 and sum(1 for s in steps if s[1] and not s[0]) >= 2:
                seen.add(cmd); strings.append((re.sub(r'\s*\(.*?\)', '', name), cmd, steps))
    strings.sort(key=lambda c: -sum(1 for s in c[2] if s[1]))
    # Command variants taken from the move's page (combos.py wiki): the
    # movelist sometimes notes another version than TTT (Lee: Shaolin Spin
    # Kicks 4, 3, 4; Armor King: Stagger Kick d+3+4, 4, 4).
    extra = OUT / 'wiki.json'
    if extra.is_file():
        for e in json.loads(extra.read_text()).get(key.partition('@')[2] or key, []):
            steps = parse(e['command'])
            flat = lambda c: re.sub(r'\s+', '', c)
            same = [c for c in strings if flat(c[1]) == flat(e['command'])]
            if same:                                   # already in the movelist: to the front
                strings.remove(same[0]); strings.insert(0, same[0]); continue
            if steps and flat(e['command']) not in {flat(x) for x in seen}:
                seen.add(e['command'])
                # at the front of the strings: the probe only takes the first ones
                (tens.append if e['ten'] else lambda c: strings.insert(0, c))((e['name'], e['command'], steps))
    return tens, strings


class Graph:
    """Cancel lists of the guest's combat pack (<Name>-TTT1-combat.jmv,
    written by moves.py). Entry: engine command (bits 0..3 = buttons 1..4,
    bit 4 = any of them, bits 5..13 = allowed directions, numpad 1..9),
    condition, parameter, destination (8192 + i), transition, then three
    frames: start and end of the press window, and the frame where the next
    move starts (measured in game: Armor King 170 -> 171, window 1..14, start
    at frame 8; for Kazuya end and start are equal)."""
    def __init__(self, key):
        folder, prefix = pack_prefix(key)
        d = (folder / f'{prefix}-combat.jmv').read_bytes()
        self.links = [jmv.cancels(d, i) for i in range(jmv.count(d))]

    def options(self, move, buttons, direction=0, held=0):
        """Possible follow-ups from `move` with these buttons (engine bits) and
        this direction (game input, 0 = neutral): (move, start, end, start
        frame, direction to hold). If the notation gives no direction and the
        follow-up needs one, the held one (`held`) is taken, otherwise the
        first allowed. The same button can lead to several moves depending on
        the frame (Michelle 171: 216 early, 228 from frame 8)."""
        pad, out, forced = NUMPAD[direction], [], []
        # A transition-2 link on the same button keeps an early press
        # (frames 1..7 of Bruce's jab) and goes through a linking move to the
        # follow-up, which takes no new press from its start frame (measured:
        # Bruce 1, 2 -> 240 then 248; press at frame 8: nothing). It is not a
        # branch: it gives the frame at which to press.
        early = {}
        for cmd, cond, param, dest, tr, ws, lo, hi in self.links[move]:
            if tr == 2 and cmd < 0xc000 and not cond: early[cmd] = min(early.get(cmd, 99), ws)
        # Without an ordinary link on this button, the transition-2 link is the
        # follow-up itself (Michelle 283: 1 -> 284, early press only).
        normal = {cmd for cmd, cond, param, dest, tr, *_ in self.links[move] if tr != 2 and cmd < 0xc000 and not cond}
        for cmd, cond, param, dest, tr, ws, lo, hi in self.links[move]:
            if cmd >= 0xc000 or cond or dest < BASE_ID or (tr == 2 and cmd in normal): continue
            ws = min(ws, early.get(cmd, ws))
            if cmd & 0x10: match = cmd & 15 and cmd & 15 & buttons == buttons and bin(buttons).count('1') == 1
            else: match = cmd & 15 == buttons
            if not match: continue
            allowed = cmd >> 5 & 0x1ff
            if not allowed or allowed >> (pad - 1) & 1: out.append((dest - BASE_ID, ws, lo, hi, direction))
            elif direction == 0:
                keep = NUMPAD.get(held)
                pick = keep if keep and allowed >> (keep - 1) & 1 else next(k for k in range(1, 10) if allowed >> (k - 1) & 1)
                forced.append((dest - BASE_ID, ws, lo, hi, GAME_DIR[pick]))
        # A follow-up taken as written comes before one that needs a direction the command does not
        # have (Jack-2 331: 1+2 -> 332, d+1+2 -> 340, two different 10 hit combos).
        return out + forced

    def auto(self, move):
        """Follow-ups without a press (command 0x10 alone: no button, no
        direction): (move, start frame). Jun 278 -> 236 on its own. A move that only
        leads to the next one (0xc000, no window: Jin 370 -> 371) counts too."""
        return [(dest - BASE_ID, hi) for cmd, cond, param, dest, tr, ws, lo, hi in self.links[move]
                if (cmd == 0x10 or cmd == 0xc000 and not (ws or lo or hi)) and not cond and dest >= BASE_ID]


# Buttons of the game's input -> bits of an engine command (1, 2, 4, 8 = buttons 1..4).
ENGINE = {8: 1, 1: 2, 4: 4, 2: 8}
# Directions of the game's input (1 up, 2 forward, 4 down, 8 back) -> numpad.
NUMPAD = {0: 5, 1: 8, 2: 6, 4: 2, 8: 4, 3: 9, 6: 3, 12: 1, 9: 7}
GAME_DIR = {v: k for k, v in NUMPAD.items()}


def engine_buttons(b): return sum(v for k, v in ENGINE.items() if b & k)


def chain(graph, first, steps):
    """([(move, start, end, start frame, auto)], steps) of a complete string
    according to the graph, from the move of the 1st press (every branch is
    tried, including through the follow-ups without a press, marked auto);
    the steps get the direction the graph requires. None if no branch reaches
    the end (or a WS / FC prefix after the 1st press)."""
    idx = [i for i, st in enumerate(steps) if st[1]]
    if any(steps[i][2] for i in idx[1:]): return None
    def walk(k, move, held, hops=0):
        if k == len(idx): return [], {}
        d, b, kind = steps[idx[k]]
        for dest, ws, lo, hi, used in graph.options(move, engine_buttons(b), d, held):
            rest = walk(k + 1, dest, used)
            if rest is not None:
                return [(dest, ws, lo, hi, False)] + rest[0], {idx[k]: used, **rest[1]}
        if hops < 3:
            for dest, hi in graph.auto(move):
                rest = walk(k, dest, held, hops + 1)
                if rest is not None:
                    return [(dest, 0, 0, hi, True)] + rest[0], rest[1]
        return None
    r = walk(1, first, steps[idx[0]][0]) if idx else None
    if r is None: return None
    out = list(steps)
    for i, used in r[1].items(): out[i] = (used, out[i][1], out[i][2])
    return r[0], out


def alternatives(graph, steps):
    """For a rejected combo: from the guard (move 0), each starting direction
    with which the same buttons give a complete string, with its moves. A
    renamed move or a wiki notation differing from TTT1 (Stone Fists, now
    Slap U Silly) shows up this way."""
    presses = [s for s in steps if s[1]]
    if not presses: return []
    found = []
    for cmd, cond, param, dest, *_ in graph.links[0]:
        if cmd >= 0xc000 or cmd & 0x10 or cmd & 15 != engine_buttons(presses[0][1]) or cond or dest < BASE_ID:
            continue
        allowed = cmd >> 5 & 0x1ff
        pads = [k for k in range(1, 10) if allowed >> (k - 1) & 1] or [5]
        r = chain(graph, dest - BASE_ID, steps)
        if r: found.append((pads, [dest - BASE_ID] + [m for m, *_ in r[0]]))
    return found


def timeline(steps, gaps):
    """Game inputs (buttons, directions, frames); gaps[k] = wait after the
    k-th button press."""
    out, k = [(0, 0, 0)], 0
    for d, b, kind in steps:
        if kind in ('N', 'run'): out.append((0, 0, RUN_FRAMES if kind == 'run' else 2)); continue
        if kind == 'tap': out += [(0, d, 2), (0, 0, 2)]; continue
        if kind in ('WS', 'FC'): out += [(0, 4, 12)] + ([(0, 0, 1)] if kind == 'WS' else [])
        # The direction alone first, 3 frames: a single one is not always enough at the start.
        if d and kind not in ('WS', 'FC'): out.append((0, d, 3 if k == 0 else 1))
        out.append((b, {'WS': 0, 'FC': d or 4}.get(kind, d), PRESS))
        out.append((0, 0, gaps[k] if k < len(gaps) else GAP)); k += 1
    return out


def presses(steps): return sum(1 for s in steps if s[1])


# ---------------------------------------------------------------- in game
# Practice without a player: savestate 8 (Practice select screen) of
# workspace/fixtures/ps1-saves, Jin confirmed for both players, then player
# 1's choice becomes the guest (the Practice grid has no guest tile), and
# MODE SELECT -> 1P FREESTYLE.
STATE, ACTOR = 0x800ae204, [0x800a9228, 0x800a9228 + 0x188c]
CURSOR, CHOICE = 0x80098106, [(0x80118688, 0x80118690), (0x80118704, 0x8011870c)]
JIN, GUEST_ID = 9, 23
NONE = 0xffff
U, R, D, L = 4, 5, 6, 7
PAD = {1: 15, 2: 12, 3: 14, 4: 13}          # square, triangle, cross, circle
def held(*bits):
    m = NONE
    for b in bits: m &= ~(1 << b)
    return m


def saves_fixture():
    """Savestate 8 (Practice select screen): the TTT1 test fixtures', otherwise the DR measurement one."""
    for d in (ROOT / 'workspace/fixtures/ps1-saves', ROOT / 'workspace/dr-a1/measure/saves'):
        if list(d.glob('*/state_*_slot08.pst')): return d
    raise SystemExit('no savestate 8 (Practice select screen) in workspace/fixtures/ps1-saves')


# DR natives (key -> Tekken 3 number, its square of the Practice grid), from their profiles
# (dr/<key>/moveset/profile.py, section COMBOS).
DR_NATIVE = {}
sys.path.append(str(ROOT / 'tools'))
import dr_profile
dr_profile.fill('combos', globals())


class Game:
    def __init__(self, exe, guest, work, port=None, player=0):
        import os, shutil, socket, subprocess
        sys.path.insert(0, str(ROOT / 'psxrecomp/tools'))
        import debug_client
        self.client, self.work, self.p = debug_client, work, None
        self.stances = bool(guest) and guest.endswith('hwoarang')
        if port: self.port = port; return
        work.mkdir(parents=True, exist_ok=True)
        shutil.copytree(saves_fixture(), work / 'saves', dirs_exist_ok=True)
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0)); self.port = s.getsockname()[1]
        env = dict(os.environ, SDL_AUDIO_DRIVER='dummy', TEKKEN3_TTT1_ROSTER='1',
                   TEKKEN3_GUEST_NATIVE='1', TEKKEN3_GUEST_UNVERIFIED='1',
                   TEKKEN3_NATIVE_MOVES='0')            # Jin picked without the MOVESET card
        for k in ('TEKKEN3_TTT1_ASSETS', 'TEKKEN3_JUN_ASSETS', 'TEKKEN3_GUEST', 'TEKKEN3_GUEST_P2'): env.pop(k, None)
        if guest and dr_key(guest):
            env['TEKKEN3_NATIVE_MOVES'], env['TEKKEN3_TTT1_ASSETS'] = 'dr', str(dr_roster().resolve())
            if guest[3:] not in DR_NATIVE: env['TEKKEN3_FORCE_FIGHTERS'] = f'{guest[3:]},-'
        elif guest:
            env['TEKKEN3_GUEST'], _, donor = guest.partition('@')
            if player: env['TEKKEN3_GUEST_P2'] = env['TEKKEN3_GUEST']
            if donor: env['TEKKEN3_TETSUJIN_MOVESET'] = donor   # Tetsujin per round, Unknown per fight
        self.p = subprocess.Popen([str(exe), '--game', str(ROOT / 'game.toml'), '--disc', str(ROOT / 'disc/Tekken 3 (USA).cue'),
                                   '--no-launcher', '--renderer', 'software', '--headless', '--debug-port', str(self.port),
                                   '--memcard-dir', str(work / 'saves')], cwd=ROOT, env=env,
                                  stdout=(work / 'game.log').open('w'), stderr=subprocess.STDOUT)
        end = time.monotonic() + 60
        while time.monotonic() < end:
            try:
                with socket.create_connection(('127.0.0.1', self.port), .2): return
            except OSError: time.sleep(.2)
        raise RuntimeError('debug server unreachable')
    def close(self):
        if self.p and self.p.poll() is None: self.p.terminate(); self.p.wait(timeout=15)
    def q(self, r): return self.client.query('127.0.0.1', self.port, r)
    def rd(self, a, n): return bytes.fromhex(self.q(dict(cmd='read_ram', addr=f'{a:08x}', len=n))['hex'])
    def u8(self, a): return self.rd(a, 1)[0]
    def u16(self, a): return int.from_bytes(self.rd(a, 2), 'little')
    def u32(self, a): return int.from_bytes(self.rd(a, 4), 'little')
    def w8(self, a, v): self.q(dict(cmd='write_ram', addr=f'{a:08x}', val=f'{v & 255:x}'))
    def w32(self, a, v):
        for k in range(4): self.w8(a + k, (v & 0xffffffff) >> 8 * k)
    def frame(self): return self.q(dict(cmd='frame'))['frame']
    def wait_frames(self, n):
        end = self.frame() + n
        while self.frame() < end: time.sleep(.05)
    def route(self, steps):
        self.q(dict(cmd='input_route_clear'))
        for n, b in steps: self.q(dict(cmd='input_route_append', frames=int(n), buttons=int(b)))
        self.q(dict(cmd='input_route_start'))
        while self.q(dict(cmd='input_route_status')).get('active'): time.sleep(.05)
    def tap(self, mask, frames=4): self.route([(frames, mask), (8, NONE)])
    def shot(self, name): self.q(dict(cmd='screenshot_file', path=str(self.work / name)))


def start(exe, guest, work, combo=False, choice=None, player=0):
    g = Game(exe, guest, work, player=player)
    try:
        g.q(dict(cmd='turbo', enabled=1))
        g.q(dict(cmd='savestate', op='load', slot=8))
        end = time.monotonic() + 60
        while g.u32(STATE) != 9:
            if time.monotonic() > end: raise RuntimeError('Practice select screen not reached')
            time.sleep(.3)
        g.wait_frames(30)
        # A DR native is chosen on the grid, on its own square: its number written afterwards did not
        # load the fight.
        native = DR_NATIVE.get(guest[3:], JIN) if guest and dr_key(guest) else JIN
        for p in (0, 1):
            target = native if p == player else JIN
            # Twelve Rights: after eleven player 1 is on Gon's cell, where Down does nothing. The closing
            # Up: player 2 starts on the cell player 1 confirmed, which can be on the second row.
            for move in [held(L)] + [held(R)] * 12 + [held(D)] + [held(R)] * 11 + [held(U)] + [held(R)] * 12:
                if g.u8(CURSOR + p) == target: break
                g.tap(move); g.wait_frames(6)
            if g.u8(CURSOR + p) != target: raise RuntimeError(f'Practice cell {target} not reached')
            g.tap(held(PAD[3])); g.wait_frames(30)
        if guest and not dr_key(guest) and choice is None: choice = GUEST_ID
        if choice is not None:
            for a in CHOICE[player]: g.w8(a, choice)
        end, nudge = time.monotonic() + 240, time.monotonic() + 10
        while not (g.u32(STATE) == 8 and g.u16(ACTOR[1] + 0x3f6) > 0):
            if time.monotonic() > end: g.shot('non-charge.png'); raise RuntimeError('fight not loaded')
            # STAGE SELECT (Expanded) sometimes waits for a confirmation on the select screen.
            if g.u32(STATE) == 9 and time.monotonic() > nudge: g.tap(held(PAD[3])); nudge = time.monotonic() + 3
            time.sleep(.5)
        g.wait_frames(120)
        g.q(dict(cmd='turbo', enabled=0))
        if combo:                                    # MODE SELECT -> COMBO TRAINING
            g.wait_frames(60)
            for move in (held(D), held(D)): g.tap(move); g.wait_frames(10)
            g.tap(held(PAD[3])); g.wait_frames(90)
            return g
        for attempt in range(8):                     # a press during the banner is lost
            g.tap(held(PAD[3])); g.wait_frames(60)
            before = g.u32(ACTOR[0] + 0x54)
            g.route([(4, held(PAD[1])), (6, NONE)])
            if g.u32(ACTOR[0] + 0x54) != before: break
            g.wait_frames(30)
        else:
            raise RuntimeError('1P FREESTYLE not reached')
        g.wait_frames(60)
        return g
    except Exception:
        g.close(); raise


def place(g, distance=700):
    """Player 1 idle, at `distance` from the dummy, on the smaller-x side (the
    game puts the dummy back in place every frame: only P1 is moved, x also
    copied at +0x410, +0xF68)."""
    x1, _, z1 = struct.unpack('<3i', g.rd(ACTOR[0], 12))
    x2, _, z2 = struct.unpack('<3i', g.rd(ACTOR[1], 12))
    x = x2 - distance                    # always on the same side: the pad depends on it
    for off in (0, 0x410, 0xf68): g.w32(ACTOR[0] + off, x)
    g.w32(ACTOR[0] + 8, z2)
    g.wait_frames(40)
    # Standing guard before the trial: after a crouching or back-turned string,
    # a direction sent too early is not taken (Stone Fists gave a jab).
    end = g.frame() + 120
    while g.u16(ACTOR[0] + 0xa0) != IDLE and g.frame() < end: g.wait_frames(4)
    # Hwoarang keeps the stance a string leaves him in: 3+4 switches it back.
    if g.stances and g.u16(ACTOR[0] + 0xa0) != IDLE: g.tap(held(PAD[3], PAD[4])); g.wait_frames(60)
    g.wait_frames(10)


def pad(b, d, facing_right):
    bits = [PAD[t] for t, m in BUTTON.items() if b & m]
    if d & 1: bits.append(U)
    if d & 4: bits.append(D)
    fwd, back = (R, L) if facing_right else (L, R)
    if d & 2: bits.append(fwd)
    if d & 8: bits.append(back)
    return held(*bits)


class Probe:
    """Plays an input timeline as player 1 and records, frame by frame, the
    moves the training logs: when the move's frame counter (actor +0x58)
    reaches byte +0x2D of its record (non-zero), the game logs the move number
    (actor +0xA0); see 0x800B7EF0."""
    def __init__(self, g, native=False):
        self.g, self.actor, self.hit = g, ACTOR[0], {}
        self.base = 0 if native else BASE_ID
        g.q(dict(cmd='turbo', enabled=1))          # the timeline is counted in frames
        g.q(dict(cmd='set_snapshot', slot=0, addr=f'{self.actor + 0x40:08x}'))
        g.q(dict(cmd='set_snapshot', slot=1, addr=f'{self.actor + 0x400:08x}'))

    def forward_is_right(self):
        """Is right on the pad forward? The engine tells: 3 frames of right, then
        the actor's directions are read (+0x402, command encoding: numpad n ->
        bit n + 4; 0x200 neutral, 0x400 forward, 0x100 back, measured). The
        position is not enough: after a string that turns them around, the
        fighter can have their back turned (Kunimitsu after Crouching Spin
        Kicks)."""
        g = self.g
        g.q(dict(cmd='input_route_clear'))
        g.q(dict(cmd='input_route_append', frames=3, buttons=int(held(R))))
        g.q(dict(cmd='input_route_append', frames=20, buttons=NONE))
        f0 = g.frame()
        g.q(dict(cmd='input_route_start'))
        while g.q(dict(cmd='input_route_status')).get('active'): time.sleep(.05)
        for f in range(f0, g.frame()):
            try:
                r = bytes.fromhex(g.q(dict(cmd='read_frame_ram', frame=f, addr=f'{self.actor + 0x402:08x}', len=2))['hex'])
            except Exception:
                continue
            bits = int.from_bytes(r, 'little')
            if bits & 1 << 10: return True
            if bits & 1 << 8: return False
        raise RuntimeError('pad direction unreadable (actor +0x402)')

    def logged_at(self, record):
        if record not in self.hit: self.hit[record] = self.g.u8(record + 0x2d)
        return self.hit[record]

    trials, seconds = 0, 0.0

    def play(self, tl):
        """[{frame, move}] of the logged moves, frame relative to the start."""
        t0 = time.monotonic()
        try: return self._play(tl)
        finally: Probe.trials += 1; Probe.seconds += time.monotonic() - t0

    def _play(self, tl):
        g = self.g
        place(g)
        right = self.forward_is_right()
        self.side = right
        g.q(dict(cmd='input_route_clear'))
        for b, d, n in tl:
            if n: g.q(dict(cmd='input_route_append', frames=int(n), buttons=int(pad(b, d, right))))
        g.q(dict(cmd='input_route_append', frames=90, buttons=NONE))
        f0 = g.frame()
        g.q(dict(cmd='input_route_start'))
        while g.q(dict(cmd='input_route_status')).get('active'): time.sleep(.05)
        f1 = g.frame()
        out, last, self.idle, self.changes, prev = [], None, [], [], None
        for f in range(f0, f1):
            try:
                r = bytes.fromhex(g.q(dict(cmd='read_frame_ram', frame=f, addr=f'{self.actor + 0x54:08x}',
                                           len=0x4e))['hex'])
            except Exception:
                continue
            record, counter = struct.unpack_from('<Ih', r, 0)[0], struct.unpack_from('<h', r, 4)[0]
            move = struct.unpack_from('<H', r, 0x4c)[0]
            if move == IDLE: self.idle.append(f - f0)
            if move != prev: self.changes.append((f - f0, move)); prev = move
            now = None
            if move >= self.base and 0x80000000 <= record < 0xa0000000:
                at = self.logged_at(record)
                if at and counter == at: now = (record, counter)
            # A hit stop (move connects) can hold the counter: once per move.
            if now and now != last: out.append(dict(frame=f - f0, move=move))
            last = now
        return out


def press_frames(tl):
    """Start frame of each button press in the timeline."""
    return [sum(e[2] for e in tl[:i]) for i, e in enumerate(tl) if e[0]]


def chained(p, steps, gaps, k):
    """Frames at which the moves of presses 1..k+1 are logged, or None if one
    of them does not start the follow-up. A press made early is kept by the
    game until the end of the current move: it is given the first move logged
    after it and after the previous move, within the frames following the
    later of the two (120 frames), with no return to guard in between
    (otherwise the press restarted the single move)."""
    tl = timeline(steps, gaps)
    pf = press_frames(tl)
    logs = [m['frame'] for m in p.play(tl)]
    used, last, out = -1, -1, []
    for i in range(k + 1):
        start = max(pf[i], last + 1)
        nxt = next((j for j in range(used + 1, len(logs)) if logs[j] >= start), None)
        if nxt is None or logs[nxt] >= start + 120: return None
        if i and any(last < f < logs[nxt] for f in p.idle): return None
        used, last = nxt, logs[nxt]
        out.append(last)
    return out


def computed(p, graph, steps, log):
    """Timeline computed from the graph. A trial measures the start of the
    first move; each press lands one frame after the start of the current
    move's press window, the next move is expected at its start frame. Then
    it realigns on the starts observed in game (at most 4 trials) until the
    whole string plays. Returns (delays, moves, steps) or None."""
    n = presses(steps)
    tl = timeline(steps, [GAP] * n)
    logs = p.play(tl)
    if not logs: return None
    first = logs[0]['move'] - p.base
    start = next((f for f, m in p.changes if m == first + p.base), None)
    found = chain(graph, first, steps)
    # The second press can come before the first move is logged and turn it into its follow-up
    # (Xiaoyu's u+4, 1: 157 -> 470), or the first move is no attack (Hwoarang's f+3, his stance):
    # the string then starts from a move played before. Of the starts that have the whole string,
    # the one whose moves this trial played the furthest.
    def played(move, links):
        seq, n = iter([m - p.base for f, m in p.changes]), 0
        for m in [move] + [l[0] for l in links]:
            if m not in seq: break
            n += 1
        return n
    best = played(first, found[0]) if found else 0
    for f, m in p.changes:
        if start is None or f >= start or m < p.base: continue
        other = chain(graph, m - p.base, steps)
        if other and played(m - p.base, other[0]) > best:
            best, first, start, found = played(m - p.base, other[0]), m - p.base, f, other
    if start is None or found is None:
        log(f'  outside the graph (first move {first})')
        for pads, moves in alternatives(graph, steps):
            log(f'    exists from the guard, numpad direction {pads}: moves {moves}')
        return None
    links, steps = found
    want = [first] + [m for m, *_ in links]
    pf0 = press_frames(tl)[0]
    seen_starts = {0: start}
    for attempt in range(4):
        presses_at, s = [pf0], seen_starts[0]
        for k, (move, ws, lo, hi, auto) in enumerate(links):
            if auto:                                  # the follow-up starts on its own
                s = seen_starts.get(k + 1, s + hi); continue
            press = max(s + min(max(ws, 1) + 1, max(lo, 1)), presses_at[-1] + PRESS + 1)
            if len(presses_at) == 1 and p.g.stances and steps[0][0] == DIRS['f']:
                press = max(press, pf0 + PRESS + STANCE_WAIT)
            presses_at.append(press)
            s = seen_starts.get(k + 1, max(s + hi, press + 1))
        gaps = [b - a - PRESS for a, b in zip(presses_at, presses_at[1:])] + [GAP]
        tl = timeline(steps, gaps)
        moves = [m['move'] - p.base for m in p.play(tl)]
        # Observed starts of the string's moves, in order, with no return to guard.
        got, j = {}, 0
        for f, m in p.changes:
            if m == IDLE and j: break
            if j < len(want) and m == want[j] + p.base: got[j] = f; j += 1
        if j == len(want):
            log(f'  delays {gaps}, {len(moves)} moves {moves} (computed, {attempt + 1} trial(s))')
            return gaps, moves, steps
        seen_starts = {**seen_starts, **got}
    log(f'  computation rejected: expected {want}, played {moves}, changes {p.changes}')
    return None


def fit(p, steps, log):
    """Delays after each press; returns (delays, moves) or None.

    Each press is aligned on the frame at which the previous move is logged
    (the start of its chaining window is close to it): increasing offsets,
    the first that chains, refined to within 2 frames, plus two frames of
    margin if they still chain. Too late, the press would start the single
    move."""
    n = presses(steps)
    gaps = [GAP] * n
    t0, trials = time.monotonic(), [0]
    def ok(k, gap):
        gaps[k - 1] = gap; trials[0] += 1
        if trials[0] > MAX_TRIALS: return None
        return chained(p, steps, gaps, k)
    logs = chained(p, steps, gaps, 0)
    if not logs:
        log('  first press with no logged move'); return None
    for k in range(1, n):
        pf = press_frames(timeline(steps, gaps))
        after = lambda o: max(2, logs[k - 1] + o - pf[k - 1] - PRESS)
        tried, found, prev = set(), None, None
        for o in (-30, -20, -12, -6, 0, 6, 12, 20, 30, 45):
            gap = after(o)
            if gap in tried: continue
            tried.add(gap)
            r = ok(k, gap)
            if r: found = (gap, r); break
            prev = gap
        if found is None:
            gaps[k - 1] = GAP
            tl = timeline(steps, gaps)
            log(f'  press {k + 1} never chained; delays {gaps[:k]}, presses {press_frames(tl)},'
                f' moves {[(m["frame"], m["move"] - p.base) for m in p.play(tl)]},'
                f' guard {p.idle[:1] + [f for a, f in zip(p.idle, p.idle[1:]) if f != a + 1]}')
            return None
        gap, logs = found
        for g in range((prev or 0) + 2, gap, 2):
            if g < 2: continue
            r = ok(k, g)
            if r: gap, logs = g, r; break
        r = ok(k, gap + 2)
        if r: gap, logs = gap + 2, r
        else: gaps[k - 1] = gap
        log(f'  press {k + 1}: delay {gaps[k - 1]}')
    tl = timeline(steps, gaps)
    moves = [m['move'] - p.base for m in p.play(tl)]
    log(f'  delays {gaps}, {len(moves)} moves {moves} ({trials[0]} trials, {time.monotonic() - t0:.0f} s)')
    return gaps, moves, steps


def probe(key, port=None, only=None, exe=ROOT / 'build-opt-dbg/Tekken_3_Expanded', command=None, tag=None, dropped=False):
    """<key> guest, or 't3:jin' (native witness, with command=...)."""
    OUT.mkdir(parents=True, exist_ok=True)
    native = key.startswith('t3:')
    if native: tens, strings = [(key, command, parse(command))], []
    else: tens, strings = candidates(key)
    result = dict(key=key, combos=[])
    saved = measured_file(key)
    keep = set()
    if (only or dropped) and not native and saved.is_file():
        result = json.loads(saved.read_text())       # --only / --dropped: those combos are replaced
        if dropped: keep = {c['command'] for c in result['combos'] if c['moves']}
        result['combos'] = [c for c in result['combos'] if (only and only not in c['name']) or c['command'] in keep]
    guest = None if native else f'unknown@{key}' if key in NATIVES else key   # dr-<name>: Game handles it
    if key in NATIVES and not port: stage_native(exe, key)
    work = RUN / (tag or key.replace(':', '-'))
    g = Game(None, guest, work, port) if port else start(exe, guest, work)
    try:
        p = Probe(g, native)
        graph = None if native else Graph(key)
        log = lambda s: print(s, flush=True)
        for name, cmd, steps in tens + strings[:6]:
            if only and only not in name: continue
            if cmd in keep: continue
            log(f'{key}: {name} [{cmd}]')
            # The graph is authoritative: outside the graph, the combo does not
            # exist in the TTT1 moveset (the fit() search only serves the native
            # witnesses).
            r = None
            for attempt in range(3 if graph else 1):     # a missed start (dash, direction) is replayed
                r = computed(p, graph, steps, log) if graph else fit(p, steps, log)
                if r: break
            how = 'graphe' if r else None
            if not r and graph:
                # Tried anyway (design choice): first with the starting
                # direction under which the graph holds the string (different
                # wiki name or notation), then by an in-game search.
                for pads, moves in alternatives(graph, steps):
                    first = next(i for i, st in enumerate(steps) if st[1])
                    alt = list(steps); alt[first] = (GAME_DIR[pads[0]], alt[first][1], alt[first][2])
                    log(f'  trial from numpad direction {pads[0]}')
                    r = computed(p, graph, alt, log)
                    if r: how = f'depart pave {pads[0]}'; break
                # After a dash, the move of the first button can wait (Heihachi's f, f, N, 2: from
                # frame 21 of the run, another move before).
                if not r and any(st[2] == 'N' for st in steps):
                    log('  trial after a longer run')
                    r = computed(p, graph, [(st[0], st[1], 'run') if st[2] == 'N' else st for st in steps], log)
                    if r: how = 'run'
                # The in-game search (fit) found nothing the graph had not already
                # said, at ~7 min per combo: the wiki variants (combos.py wiki)
                # replace it.
            result['combos'].append(dict(name=name, command=cmd, ten=(name, cmd, steps) in tens,
                                         gaps=r[0] if r else None, moves=r[1] if r else None, how=how,
                                         inputs=timeline(r[2], r[0]) if r else None))
            # In the candidates' order, so that measuring some again leaves the others in place.
            order = [c[1] for c in tens + strings]
            result['combos'].sort(key=lambda c: order.index(c['command']) if c['command'] in order else len(order))
            if not native and not tag: (measured_file(key)).write_text(json.dumps(result, indent=1), newline='\n')
        g.shot('end.png')
        print(f'{key}: trials {Probe.trials} in {Probe.seconds:.0f} s', flush=True)
    finally:
        g.close()
    return result


def check(key, exe=ROOT / 'build-opt-dbg/Tekken_3_Expanded', only=None, p2=False):
    """In game: does COMBO TRAINING open for the guest, and does the
    demonstration of each combo play the expected list?
    (the pack must be in the build's mods/ttt1)."""
    # --p2: the guest as P2 against Jin, COMBO PLAYER 2 (moves 8192 + 4096 + i).
    work = RUN / f'check-{key}{"-p2" if p2 else ""}'
    player = 1 if p2 else 0
    g = start(exe, key, work, combo=True, player=player)
    actor = ACTOR[player]
    results = []
    try:
        block = g.u32(0x800b8a2c)
        g.w8(block + 0x7b, player)                   # COMBO PLAYER
        g.shot('menu.png')
        g.q(dict(cmd='set_snapshot', slot=0, addr=f'{actor + 0x40:08x}'))
        for c in range(MAX_COMBOS):
            if only and c + 1 not in only: continue
            # COMBO TRAINING menu: COMBO TYPE (4th line) then OK (1st line).
            g.w8(block + 0x7c, c)
            g.tap(held(PAD[3])); g.wait_frames(90)
            g.shot(f'combo{c + 1}.png')
            expected = g.u16(0x800b8ce4)
            if not expected or expected > MAX_MOVES: break
            want = [g.u16(0x800b8ce6 + 2 * i) for i in range(expected)]
            g.wait_frames(60)
            # The demonstration starts from the fighter's state: wait for the guard
            # (after Crouching Spin Kicks, Kunimitsu is still turned around).
            end = g.frame() + 300
            while g.u16(actor + 0xa0) != IDLE and g.frame() < end: g.wait_frames(5)
            g.wait_frames(20)
            f0 = g.frame()
            g.route([(4, held(0)), (6, NONE)])           # PLAY = SELECT
            # The log is cleared at the end of the demonstration: read it during.
            got, end = [], g.frame() + 400
            while g.frame() < end:
                r = g.rd(0x800b8ce0, 4 + 100)
                n = min(int.from_bytes(r[:4], 'little'), 50)
                log = [int.from_bytes(r[4 + 2 * i:6 + 2 * i], 'little') for i in range(expected + 1, n)]
                if len(log) > len(got): got = log
                time.sleep(.05)
            changes, prev = [], None
            for f in range(f0, g.frame()):
                try: r = bytes.fromhex(g.q(dict(cmd='read_frame_ram', frame=f, addr=f'{actor + 0xa0:08x}', len=2))['hex'])
                except Exception: continue
                m = int.from_bytes(r, 'little')
                if m != prev: changes.append((f - f0, m - BASE_ID if m >= BASE_ID else -m)); prev = m
            # Does the demonstration play the whole list, in order?
            played = [m + BASE_ID for f, m in changes if m >= 0]
            it = iter(played)
            ok = all(any(m == x for x in it) for m in want)
            results.append(dict(combo=c + 1, want=want, played=played, ok=ok))
            print(f'{key} combo {c + 1}: {"OK" if ok else "FAIL"}, expected {[m - BASE_ID for m in want]},'
                  f' played {[m - BASE_ID for m in played]}', flush=True)
            g.tap(held(3)); g.wait_frames(60)            # Start: back to the mode menu
            g.shot(f'combo{c + 1}-menu.png')
    finally:
        g.close()
    return results


# ---------------------------------------------------------------- paquet
def chosen(key):
    r = json.loads((measured_file(key)).read_text())
    ok, seen = [], set()
    for c in r['combos']:
        # Two wiki notations can lead to the same string (Lee: Laser Edge
        # Machine Gun Kick and Laser Edge Kick Combo): a single combo.
        if c['moves'] and len(c['moves']) >= 2 and tuple(c['moves']) not in seen:
            seen.add(tuple(c['moves'])); ok.append(c)
    # A DR character: its 10 hit combos only, not the strings (design choice, 2026-11-08).
    if dr_key(key): ok = [c for c in ok if c['ten']]
    tens = [c for c in ok if c['ten']]
    short = sorted((c for c in ok if not c['ten']), key=lambda c: len(c['moves']))
    return (short[:max(2, FILL - len(tens))] + tens)[:MAX_COMBOS]


def pack(key):
    out = []
    for c in chosen(key):
        tl = [tuple(e) for e in c['inputs']]
        moves = c['moves'][:MAX_MOVES]
        if len(tl) > MAX_INPUTS: continue
        out.append(struct.pack('<HH', len(tl), len(moves)) +
                   b''.join(struct.pack('<BBH', b, d, n) for b, d, n in tl) +
                   b''.join(struct.pack('<H', m) for m in moves))
    return struct.pack('<H', len(out)) + b''.join(out), len(out)


def refresh(roster):
    """The combos packs a staged roster has, written again from the measured combos; returns the
    names of those that changed. A moveset's pack has a copy under every name that fights with it:
    the native's own (Xiaoyu for unknown@xiaoyu), Tetsujin's and Unknown's donors, and Unknown
    herself for Jun's. One measured for a donor alone (tetsujin@roger) comes last."""
    packs, changed = {}, []
    for key in sorted((p.stem for p in OUT.glob('*.json') if p.stem != 'wiki'), key=lambda k: ('@' in k, k)):
        guest, _, donor = key.partition('@')
        name = (donor or guest).capitalize()
        if guest == 'unknown': names = [name, f'Unknown@{name}']
        elif donor: names = [f'{guest.capitalize()}@{name}']
        else: names = [name, f'Tetsujin@{name}', f'Unknown@{name}'] + (['Unknown'] if key == 'jun' else [])
        data = pack(key)[0]
        packs.update({f'{n}-TTT1-combos.bin': data for n in names})
    for name, data in sorted(packs.items()):
        f = roster / name
        if f.is_file() and f.read_bytes() != data: f.write_bytes(data); changed.append(name)
    return changed


def donors(guest, quiet=False):
    """Combos of the movesets `guest` can take (Tetsujin, Unknown): a donor pack
    identical to that of an already probed guest reuses its combos pack;
    returns the keys still to probe."""
    import hashlib
    md5 = lambda f: hashlib.md5(f.read_bytes()).hexdigest()
    folder, prefix = pack_prefix(guest)
    name = prefix[:-5]
    own = {}
    for d in WORK.iterdir():
        f = d / 'guest' / f'{d.name.capitalize()}-TTT1-combat.jmv'
        if f.is_file() and (d / 'guest' / f'{d.name.capitalize()}-TTT1-combos.bin').is_file():
            own[md5(f)] = d / 'guest' / f'{d.name.capitalize()}-TTT1-combos.bin'
    todo = []
    for f in [folder / f'{prefix}-combat.jmv'] + sorted(folder.glob(f'{name}@*-TTT1-combat.jmv')):
        if not f.is_file(): continue
        src = own.get(md5(f))
        out = f.with_name(f.name.replace('-combat.jmv', '-combos.bin'))
        if src and src != out:
            out.write_bytes(src.read_bytes())
            if not quiet: print(f'{out.name:34s} <- {src.name}')
        elif not src and not out.is_file():
            donor = f.name.split('@')[1].split('-')[0].lower() if '@' in f.name else None
            todo.append(f'{guest}@{donor}' if donor else guest)
    if todo and not quiet: print('to probe:', ' '.join(todo))
    return todo


def main():
    if len(sys.argv) < 2: sys.exit(__doc__)
    cmd, keys = sys.argv[1], sys.argv[2:]
    if cmd == 'list':
        for key in keys:
            tens, strings = candidates(key)
            for name, c, steps in tens: print(f'10 {name:28s} {c}')
            for name, c, steps in strings: print(f'   {name:28s} {c}')
    elif cmd == 'bench':
        # bench <n>: n games probe Kazuya at the same time; total throughput in trials / min.
        n = int(keys[0])
        import subprocess
        t0 = time.monotonic()
        kids = [subprocess.Popen([sys.executable, '-u', __file__, 'probe', 'kazuya', f'--tag=bench{i}'],
                                 stdout=subprocess.PIPE, text=True) for i in range(n)]
        outs = [k.communicate()[0] for k in kids]
        wall = time.monotonic() - t0
        trials = sum(int(re.search(r'trials (\d+) in', o).group(1)) for o in outs if re.search(r'trials (\d+) in', o))
        play = [float(re.search(r'in (\d+) s', o).group(1)) for o in outs if re.search(r'in (\d+) s', o)]
        print(f'{n} games: {trials} trials in {wall:.0f} s (start-ups included), trials alone {play} s,'
              f' {60 * trials / max(play or [wall]):.1f} trials / min', flush=True)
    elif cmd == 'probe' and any(k.startswith('--jobs=') for k in keys):
        # One game per guest, at most n at a time.
        n = next(int(k[7:]) for k in keys if k.startswith('--jobs='))
        rest = [k for k in keys if not k.startswith('--jobs=')]
        todo = [k for k in rest if not k.startswith('--')]
        opts = [k for k in rest if k.startswith('--')]
        import subprocess
        running = []
        while todo or running:
            while todo and len(running) < n:
                key = todo.pop(0)
                running.append((key, subprocess.Popen([sys.executable, '-u', __file__, 'probe', key] + opts)))
            time.sleep(2)
            running = [(k, p) for k, p in running if p.poll() is None]
    elif cmd == 'probe':
        port = next((int(k[7:]) for k in keys if k.startswith('--port=')), None)
        exe = next((Path(k[6:]) for k in keys if k.startswith('--exe=')), ROOT / 'build-opt-dbg/Tekken_3_Expanded')
        only = next((k[7:] for k in keys if k.startswith('--only=')), None)
        command = next((k[6:] for k in keys if k.startswith('--cmd=')), None)
        tag = next((k[6:] for k in keys if k.startswith('--tag=')), None)
        for key in [k for k in keys if not k.startswith('--')]: probe(key, port, only, exe, command, tag, '--dropped' in keys)
    elif cmd == 'trace':
        # trace <key> "<command>" <delay,delay,...> [...]: each change of move
        key, commands = keys[0], keys[1].split(';')
        g = start(ROOT / 'build-opt-dbg/Tekken_3_Expanded', key, RUN / f'trace-{key}')
        try:
            p = Probe(g)
            for command, spec in [(c, sp) for c in commands for sp in keys[2:]]:
                gaps = [int(x) for x in spec.split(',')]
                tl = timeline(parse(command), gaps)
                print(command, flush=True)
                logs = p.play(tl)
                print('delays', gaps, 'presses', press_frames(tl), 'right = forward', p.side, flush=True)
                print('  changes', p.changes, flush=True)
                print('  log', [(m['frame'], m['move'] - p.base) for m in logs], flush=True)
        finally:
            g.close()
    elif cmd == 'check':
        only = next(([int(x) for x in k[7:].split(',')] for k in keys if k.startswith('--only=')), None)
        exe = next((Path(k[6:]) for k in keys if k.startswith('--exe=')), ROOT / 'build-opt-dbg/Tekken_3_Expanded')
        for key in [k for k in keys if not k.startswith('--')]: check(key, exe, only=only, p2='--p2' in keys)
    elif cmd == 'build':
        everything = not keys
        for key in keys or sorted(p.stem for p in OUT.glob('*.json') if p.stem != 'wiki'):
            folder, prefix = pack_prefix(key)
            if not folder.is_dir() or not (measured_file(key)).is_file(): print(f'{key}: skipped'); continue
            data, n = pack(key)
            (folder / f'{prefix}-combos.bin').write_bytes(data)
            print(f'{key:16s} {n} combos, {len(data)} bytes')
        if everything:                               # Tetsujin, Unknown: their donors
            for guest in sorted({p.parent.parent.name for p in WORK.glob('*/guest/*@*-TTT1-combat.jmv')}):
                donors(guest, quiet=True)
    elif cmd == 'wiki':
        # wiki <key> ...: for each rejected combo, does the move's wiki page
        # say it exists in TTT for this character, and under which commands?
        # The variants are added to the candidates (wiki.json).
        import subprocess, urllib.parse
        def page(title):
            q = dict(action='parse', page=title, prop='wikitext', format='json', redirects=1)
            out = subprocess.run(['curl', '-s', '-A', 'Mozilla/5.0', 'https://tekken.fandom.com/api.php?' +
                                  urllib.parse.urlencode(q)], capture_output=True).stdout
            try: return json.loads(out)['parse']['wikitext']['*']
            except Exception: return None
        found = json.loads((OUT / 'wiki.json').read_text()) if (OUT / 'wiki.json').is_file() else {}
        for key in keys:
            r = json.loads((measured_file(key)).read_text())
            text = wiki_file(key).read_text()
            name = PAGES.get(key, key.capitalize()).split()[0]
            for c in [c for c in r['combos'] if not c['moves']]:
                target = None
                m = re.search(r'\[\[([^|\]]+)\|\s*' + re.escape(c['command'].strip()) + r'\s*\]\]', text)
                if m: target = m.group(1)
                else:
                    for m in re.finditer(r'\[\[([^|\]]+)(?:\|([^\]]*))?\]\]', text):
                        if (m.group(2) or m.group(1)).strip() == c['name'].strip(): target = m.group(1); break
                w = page(target) if target else None
                if not w: print(f'{key:10s} {c["name"]:34s} page not found'); continue
                captions = [g.strip() for g in re.findall(r'\|\s*(TTT[^|\n<]*)', w) if not g.startswith('TTT2')]
                in_ttt = any(g == 'TTT' or name.lower() in g.lower() for g in captions)
                m = re.search(r'\|\s*Command\s*=\s*(.*)', w)
                variants = []
                for v in re.split(r'<br\s*/?>', m.group(1) if m else ''):
                    note = ' '.join(re.findall(r'\(([^)]*)\)', v))
                    v = re.sub(r"\(.*?\)|''", '', v).strip().strip(',')
                    if v and (not note or 'TTT' in note or 'onward' in note or 'TK3' in note):
                        variants.append(v)
                print(f'{key:10s} {c["name"]:34s} TTT: {"yes" if in_ttt else "no"} {captions}; variants {variants}')
                if in_ttt:
                    for v in variants:
                        if v != c['command'] and parse(v):
                            found.setdefault(key, []).append(dict(name=c['name'], command=v, ten=c['ten'], page=target))
        (OUT / 'wiki.json').write_text(json.dumps(found, indent=1))
    elif cmd == 'donors':
        # donors <guest>: combos of each moveset it can take. A donor pack
        # identical to the pack of an already probed guest reuses its combos;
        # the others (Tekken 3 characters for Unknown) are to be probed:
        # probe <guest>@<donor>.
        for guest in keys: donors(guest)
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
