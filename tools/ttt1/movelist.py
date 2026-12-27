#!/usr/bin/env python3
"""Move list (Practice COMMAND LIST) of the TTT1 guests.

Arcade TTT1 has no move list: it is taken from the Tekken wiki (Fandom,
pages "<Name>/Tekken Tag Tournament Movelist") and written in the format of
the Tekken 3 list, which the runtime puts in the player's buffer.

  python3 tools/ttt1/movelist.py [--fetch] [<key> ...]

The wiki text of the pages is in the repository, tools/data/wiki/<key>.wiki
(see its README: source and licence). --fetch downloads it again (MediaWiki
API, through curl) to update it; the setup does not use it. Output:
workspace/ttt1-import/<key>/guest/<Name>-TTT1-movelist.bin, then
tools/ttt1_stage_roster.py copies it with the guest.

T3 format (buffer of 0x1A0 bytes per player, P1 at 0x800A3628): one byte
= number of entries, then for each entry "name\\0 command\\0". The name
is ASCII (beyond ~29 characters it wraps onto two lines). In the command:
0x80..0x87 directions down-back, down, down-forward, back, forward, up-back,
up, up-forward; +8 = held direction; 0x90 = neutral; 0x91 + mask = buttons
(1 = bit 0, 2 = bit 1, 3 = bit 2, 4 = bit 3); ASCII text is shown as is
before the icons.
"""
import json, re, subprocess, sys, urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / 'workspace/ttt1-import'
SRC = ROOT / 'tools/data/wiki'                 # text of the wiki pages, in the repository
BUFFER = 0x1A0                       # bytes per player, count included
NAME_MAX = 29                        # one line
ICONS_MAX = 9                        # width of a command line
TEXT_MAX = 14

# Wiki page per guest. In TTT1, Angel has Devil's moves and Alex Roger's;
# Tetsujin copies a random character and has no list.
PAGES = {'kazuya': 'Kazuya Mishima', 'kunimitsu': 'Kunimitsu', 'michelle': 'Michelle Chang',
         'baek': 'Baek Doo San', 'armorking': 'Armor King', 'bruce': 'Bruce Irvin',
         'jack2': 'Jack-2', 'lee': 'Lee Chaolan', 'ganryu': 'Ganryu', 'pjack': 'Prototype Jack',
         'devil': 'Devil Kazuya', 'angel': 'Devil Kazuya', 'roger': 'Roger', 'alex': 'Roger',
         'jun': 'Jun Kazama', 'wang': 'Wang Jinrei',
         'unknown': 'Jun Kazama',     # her moveset at the start of a fight is Jun's
         # Movesets of Tekken 3 fighters that Unknown can take (donors only).
         'paul': 'Paul Phoenix', 'law': 'Forest Law', 'lei': 'Lei Wulong', 'king': 'King II',
         'yoshimitsu': 'Yoshimitsu', 'nina': 'Nina Williams', 'hwoarang': 'Hwoarang',
         'xiaoyu': 'Ling Xiaoyu', 'eddy': 'Eddy Gordo', 'jin': 'Jin Kazama', 'julia': 'Julia Chang',
         'bryan': 'Bryan Fury', 'heihachi': 'Heihachi Mishima', 'anna': 'Anna Williams',
         # Natives that Unknown never takes: their own import (natives/<key>).
         'kuma': 'Kuma II', 'ogre': 'Ogre', 'gunjack': 'Gun Jack', 'trueogre': 'True Ogre'}
DONOR_ONLY = {'paul', 'law', 'lei', 'king', 'yoshimitsu', 'nina', 'hwoarang', 'xiaoyu', 'eddy',
              'jin', 'julia', 'bryan', 'heihachi', 'anna'}
NATIVES = {'kuma', 'ogre', 'gunjack', 'trueogre'}

DIRS = {'d/b': 0, 'd': 1, 'd/f': 2, 'b': 3, 'f': 4, 'u/b': 5, 'u': 6, 'u/f': 7}
MOTIONS = {'qcf': 'd, d/f, f', 'qcb': 'd, d/b, b', 'hcf': 'b, d/b, d, d/f, f', 'hcb': 'f, d/f, d, d/b, b'}
PREFIX = [(r'^FC[,+]?\s*', 'Crouching '), (r'^WS[,+]?\s*', 'Rising '), (r'^SS[LR]?[,+]?\s*', 'Sidestep '),
          (r'^(Back to (the )?opponent|BT)[,+]?\s*', 'Back to foe '), (r'^On the back[,+]?\s*', 'Face up ')]


def fetch(key):
    p = dict(action='parse', page=f'{PAGES[key]}/Tekken Tag Tournament Movelist', prop='wikitext',
             format='json', redirects=1)
    out = subprocess.run(['curl', '-s', '-A', 'Mozilla/5.0',
                          'https://tekken.fandom.com/api.php?' + urllib.parse.urlencode(p)],
                         capture_output=True, check=True).stdout
    SRC.mkdir(parents=True, exist_ok=True)
    (SRC / f'{key}.wiki').write_text(json.loads(out)['parse']['wikitext']['*'])


def rows(text):
    """(section, name, command) of the wiki tables, in page order."""
    section = ''
    for block in re.split(r'^\|-\s*$', text, flags=re.M):
        # A block's rows come before the section title that ends it.
        cells = [c.strip() for c in re.findall(r'^[!|](?![}\-+])(?!\s*style)(.*)$', block, re.M)]
        name = re.sub(r'\[\[(?:[^|\]]*\|)?([^\]]*)\]\]', r'\1', cells[0]).strip() if cells else ''
        if len(cells) >= 2 and name and cells[1]: yield section, name, cells[1]
        for s in re.findall(r'^==+\s*(.*?)\s*==+', block, re.M): section = s


def buttons(spec):
    mask = 0
    for b in spec.split('+'):
        if b not in '1234' or not b: return None
        mask |= 1 << (int(b) - 1)
    return 0x91 + mask if mask != 15 else 0xA0


def command(raw):
    """T3 bytes of the command, or None if the notation is not understood."""
    c = re.sub(r'\([^)]*\)', ' ', raw).replace('[', ' ').replace(']', ' ')
    c = c.replace('~', ',').replace('...', '').strip().rstrip(',')
    c = re.sub(r'\s*\+\s*', '+', c)
    text = ''
    for pat, word in PREFIX:
        m = re.match(pat, c)
        if m: text, c = word, c[m.end():]; break
    m = re.match(r'^During ([A-Za-z\' ]+?)[, ]+(?=[A-Za-z/]*[+,\d]|[dbfuDBFUN](?:/[bfBF])?\b)', c)
    if m:
        text = f'During {m.group(1)} '
        if len(text) > TEXT_MAX: return None
        c = c[m.end():]
    for k, v in MOTIONS.items(): c = re.sub(rf'\b{k}\b', v, c, flags=re.I)
    out = []
    for step in re.split(r'[,\s]+', c.strip()):
        if not step: continue
        m = re.fullmatch(r'(?:([dubfDUBF](?:/[bfBF])?|N)(?:\+|$))?([1-4](?:\+[1-4])*)?', step)
        if not m or not (m.group(1) or m.group(2)): return None
        d, b = m.group(1), m.group(2)
        if d == 'N': out.append(0x90)
        elif d:
            if d.lower() not in DIRS: return None
            out.append(0x80 + DIRS[d.lower()] + (8 if d.isupper() or d[0].isupper() else 0))
        if b:
            code = buttons(b)
            if code is None: return None
            out.append(code)
    if not out or len(out) > ICONS_MAX: return None
    return text.encode('ascii') + bytes(out)


def given(text, pick, words=False):
    """The list given row by row: each title takes the first row of that name, throws included, in the
    given order. A title ending in THROW_TITLE gets Tekken 3's throw tag instead of those words.

    words: written as Tekken 3 writes its own lists, with its word tiles (WORDS) and its chain throws
    (CHAIN_TITLE). A throw that others follow is numbered in its title, 'Name (1) [Chain Throw]'; a row
    'During <that name> ...' then reads 'From 1,' and its buttons. The rows of one name with the same
    buttons from two throws make one line, 'From 2 4,'."""
    commands, marks = {}, {}
    for _, name, raw in rows(text): commands.setdefault(name, []).append(raw)
    titles = []
    for title in pick:
        tag = next((t for t in (CHAIN_TITLE, THROW_TITLE) if title.endswith(t) and (words or t == THROW_TITLE)), '')
        name = title[:len(title) - len(tag)].rstrip()
        mark = re.fullmatch(r'(.*\S)\s*\(([1-5])\)', name) if words else None
        if mark: name = mark.group(1); marks[name] = MARKS[int(mark.group(2)) - 1]
        titles.append((name, tag, b' ' + marks[name] if mark else b''))
    entries = []
    for name, tag, mark in titles:
        if name not in commands: raise ValueError(f'{name}: no row of that title')
        raw = commands[name][0]
        cmd = (follow_up(commands[name], marks) or command(raw)) if words else command(raw)
        if cmd is None: raise ValueError(f'{name}: command not understood ({raw})')
        if words: cmd = cmd.replace(b'Sidestep ', SIDE_STEP)
        label = tiles(name) if words else name.encode('ascii')
        entries.append(label + mark + {THROW_TITLE: THROW_TAG, CHAIN_TITLE: CHAIN_TAG, '': b''}[tag] + b'\0' + cmd + b'\0')
    data = bytes([len(entries)]) + b''.join(entries)
    if len(data) > BUFFER: raise ValueError(f'{len(data)} bytes, the screen holds {BUFFER}')
    return data, len(entries), []


def follow_up(raws, marks):
    """'From 1,' and the buttons of a chain throw, out of its rows 'During <throw> ... (or <throw>)'; None when
    it follows none of the numbered throws."""
    found, steps = [], None
    for raw in raws:
        for name in sorted(marks, key=len, reverse=True):
            if not raw.startswith(f'During {name} '): continue
            m = re.fullmatch(r'(.*?)(?:\s*\(or ([^)]*)\))?', raw[len(name) + 8:])
            cmd = command(m.group(1))
            if cmd is None or steps not in (None, cmd): break
            steps = cmd
            found += [marks[n] for n in (name, m.group(2)) if n in marks]
            break
    return b'\x03 ' + b''.join(sorted(set(found), key=MARKS.index)) + b',' + steps if found else None


def tiles(name):
    """A name with Tekken 3's word tiles in the place of the words it has them for."""
    out = name.encode('ascii')
    for word, code in sorted(WORDS.items(), key=lambda w: -len(w[0])): out = out.replace(word.encode(), bytes([code]))
    return out


# Tekken 3's "[Throw]" tag, right-aligned at the end of a name (its own lists put it on the throws).
THROW_TAG = b'\xfc\xfb\xfb \x04'
THROW_TITLE = '[Throw]'
# Its "[Chain Throw]" tag, the circled numbers 1 to 5 its chain throws answer to (each a pair of
# characters), and "During side step,".
CHAIN_TAG = b'\xfc\xfb\xfd\xfd \x02'
CHAIN_TITLE = '[Chain Throw]'
MARKS = [b'@#', b'\\$', b'^%', b'{*', b'}_']
SIDE_STEP = b'\x0a \xba,'
# Whole words its font draws from one byte (read on the screen, one code at a time).
WORDS = {'Break': 0x05, 'Lock': 0x06, 'Arm': 0x07, 'Leg': 0x08, 'Neck': 0x09, 'Smash': 0x0C, 'Right': 0x0E,
         'Punch': 0x0F, 'Kick': 0x10, 'Throw': 0x11, 'Combo': 0x12, 'Somersault': 0x13, 'Uppercut': 0x16,
         'Falling': 0x18, 'Deadly': 0x19, 'Power': 0x1A, 'Moonsault': 0x1B, 'Spin': 0x1C, 'Slap': 0x1D,
         'Windmill': 0x1F, 'Stretch': 0xA1, 'Nightmare': 0xA3, 'Double': 0xA5, 'Cross': 0xA6,
         'Handstand': 0xA7, 'Snake': 0xA8, 'Dragon': 0xA9, 'Twist': 0xAA, 'Cannon': 0xAB, 'Claw': 0xAC,
         'Hammer': 0xAD, 'Rush': 0xAE, 'Hand': 0xAF, 'Cut': 0xB1, 'Head': 0xB2, 'Jumping': 0xB3,
         'Phoenix': 0xB4, 'Roll': 0xB8, 'Crush': 0xB9, 'Fisherman': 0xBB, 'Chopper': 0xBC, 'Attack': 0xBD,
         'Flash': 0xBE, 'Elbow': 0xBF, 'Betrayer': 0xC0, 'Middle': 0xC1, 'Triple': 0xC2, 'Skyscraper': 0xC3}


def build(key, text=None, pick=None, words=False):
    text = (SRC / f'{key}.wiki').read_text() if text is None else text
    if pick: return given(text, pick, words)
    attacks, throws, skipped = [], [], []
    for section, name, raw in rows(text):
        cmd = command(raw)
        if cmd is None: skipped.append((name, raw)); continue
        throw = 'hrow' in section
        if not throw and len(cmd) == 1 and 0x91 <= cmd[0] < 0xA0: continue   # button alone
        name = re.sub(r'\s*\(.*?\)', '', name)
        if len(name) > NAME_MAX: name = name[:NAME_MAX].rstrip()
        entry = name.encode('ascii', 'replace') + b'\0' + cmd + b'\0'
        (throws if throw else attacks).append(entry)
    # Like the original list: the notable moves (direction, special command)
    # first, then the button strings, and at most three throws at the end;
    # each group keeps the wiki's order.
    def special(e):
        cmd = e[e.index(0) + 1:-1]
        return any(c < 0x91 for c in cmd)
    budget, picked = BUFFER - 1, set()
    order = [e for e in attacks if special(e)] + [e for e in attacks if not special(e)]
    for e in throws[:3] + order:
        if len(e) <= budget: picked.add(id(e)); budget -= len(e)
    chosen = [e for e in attacks if id(e) in picked] + [e for e in throws[:3] if id(e) in picked]
    return bytes([len(chosen)]) + b''.join(chosen), len(attacks) + len(throws), skipped


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    keys = args or [k for k in PAGES if k not in DONOR_ONLY]
    table = json.loads((ROOT / 'tools/data/ttt1_characters.json').read_text())['characters']
    for key in keys:
        # A guest whose moveset changes (Unknown): one list per donor,
        # <Name>@<Donor>-TTT1-movelist.bin, shown with that donor's moves.
        for donor in table.get(key, {}).get('donors', []) if key in args else []:
            if donor not in PAGES: continue
            try:
                if '--fetch' in sys.argv: fetch(donor)
                data, total, skipped = build(donor)
            except (KeyError, ValueError) as e:
                print(f'{key}@{donor}: no list ({e!r})'); continue
            guest = WORK / key / 'guest'
            if guest.is_dir():
                (guest / f'{key.capitalize()}@{donor.capitalize()}-TTT1-movelist.bin').write_bytes(data)
                print(f'{key}@{donor:10s} {data[0]:2d} entries of {total} readable')
        if key not in PAGES: continue
        if '--fetch' in sys.argv: fetch(key)
        data, total, skipped = build(key)
        guest = WORK / 'natives' / key if key in NATIVES else WORK / key / 'guest'
        if not guest.is_dir(): print(f'{key}: not imported, skipped'); continue
        (guest / f'{key.capitalize()}-TTT1-movelist.bin').write_bytes(data)
        print(f'{key:10s} {data[0]:2d} entries of {total} readable, {len(data)} bytes,'
              f' {len(skipped)} notations skipped')


if __name__ == '__main__':
    main()
