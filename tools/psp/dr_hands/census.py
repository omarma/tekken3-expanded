#!/usr/bin/env python3
"""Hand poses the moves of a DR fighter really ask for, read from the ISO.

    python tools/psp/dr_hands/census.py                 every fighter : <data>/hands/census.json and a Markdown report beside it
    python tools/psp/dr_hands/census.py "Devil Jin"     one fighter, printed

A hand pose of DR is a row of the fighter's default table (animation 0 of the hand pack of its moveset, 32 to 48
rows of 15 rotations). Timed move properties set it (the game's handler jumps on property - 0x814A) :

    0x814A  both hands   pose = value >> 8, fade in frames = value & 0xFF
    0x814B  hand 1 (left), 0x814C  hand 0 (right)   the same
    0x814D  both hands back to the defaults (hand 0 = pose 2, hand 1 = pose 1), fade = value & 0xFF
    0x814E..0x8150   a hand animation of the pack (intros and wins) : counted, not served by a pose list

`served(name)` is what a model of the fighter needs : the poses asked by 0x814A..0x814C, plus the two defaults.
"""
from __future__ import annotations

import argparse, collections, json, os, struct, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parent / 'study'), str(HERE.parent.parent / 't5')]
import dr_iso as DI

# the setup's work folder (tools/psp/dr_model_install.py Chain), unless DR_MODELS names another
DATA = Path(os.environ.get('DR_MODELS') or Path(__file__).resolve().parents[3] / 'workspace/ttt1-import/dr-models/dr-models') / 'hands'
DEFAULTS = (2, 1)                    # pose of hand 0 (right) and of hand 1 (left) after 0x814D and at load
POSE_PROPS = {0x814A: (0, 1), 0x814B: (1,), 0x814C: (0,)}
ANIM_PROPS = (0x814E, 0x814F, 0x8150)
HANDS = ('right', 'left')


def folder(name, costume=0):
    """Data folder of a fighter's hands : <data>/hands/<fighter>[-c<costume>]."""
    return DATA / (''.join(ch for ch in name.lower() if ch.isalnum()) + (f'-c{costume}' if costume else ''))


def moves(mot):
    """[(index, name, offset of the timed property list or None)] of a moveset file."""
    u32 = DI.u32
    mv = DI.HDR + u32(mot, 0x1E0); pl = DI.HDR + u32(mot, 0x1C8); out = []
    for i in range(u32(mot, 0x1E4)):
        name = mot[DI.HDR + u32(mot, mv + 76 * i):].split(b'\0')[0].decode('latin1')
        idx = u32(mot, mv + 76 * i + 0x30)
        out.append((i, name, None if idx == 0xFFFFFFFF else pl + 8 * idx))
    return out


def requests(mot):
    """Every hand request of a moveset : dict(move, name, frame, prop, hands, pose, fade) ; pose None = defaults,
    anim = number for the animation properties."""
    out = []
    for i, name, a in moves(mot):
        for k in range(64) if a is not None else ():
            x, v = struct.unpack_from('<II', mot, a + 8 * k)
            if not x and not v: break
            p, frame = x >> 16, x & 0xFFFF
            if p in POSE_PROPS:
                out.append(dict(move=i, name=name, frame=frame, prop=p, hands=POSE_PROPS[p], pose=v >> 8, fade=v & 0xFF))
            elif p == 0x814D:
                out.append(dict(move=i, name=name, frame=frame, prop=p, hands=(0, 1), pose=None, fade=v & 0xFF))
            elif p in ANIM_PROPS:
                out.append(dict(move=i, name=name, frame=frame, prop=p, hands=(0, 1) if p == 0x814E else (p == 0x814F,),
                                anim=v))
    return out


def table_size(mot):
    """Rows of the default hand table : frames of animation 0 of the hand pack, 48 at most (0 : no hand pack)."""
    pack = mot[DI.HDR + DI.u32(mot, 0x248):]
    if len(pack) < 12 or struct.unpack_from('<H', pack, 2)[0] == 0: return 0
    off = struct.unpack_from('<I', pack, 8)[0] & ~1
    return min(struct.unpack_from('<H', pack, off)[0], 0x30)


def census(disc, name):
    mot = disc.lz(DI.group_of(name) + DI.GROUP['moveset'])
    rq = requests(mot); n = table_size(mot)
    stance = DI.u32(mot, 0xAC + 4)
    per = [collections.Counter(), collections.Counter()]          # per hand : pose -> requests
    fades = collections.defaultdict(collections.Counter)          # pose -> fade -> requests
    names = collections.defaultdict(list)
    defaults = 0; anims = 0; beyond = collections.Counter()
    for r in rq:
        if 'anim' in r: anims += 1; continue
        if r['pose'] is None:
            defaults += 1
            for h in (0, 1): fades[DEFAULTS[h]][r['fade']] += 1
            continue
        if r['pose'] >= n: beyond[r['pose']] += 1; continue
        for h in r['hands']: per[h][r['pose']] += 1
        fades[r['pose']][r['fade']] += 1
        if r['name'] not in names[r['pose']]: names[r['pose']].append(r['name'])
    # the stance : the last request of each hand on the stance move, else the defaults (dr_stance applies them so)
    guard = list(DEFAULTS)
    for r in rq:
        if r['move'] != stance or 'anim' in r: continue
        for h in r['hands']: guard[h] = DEFAULTS[h] if r['pose'] is None else r['pose']
    served = sorted(set(per[0]) | set(per[1]) | set(DEFAULTS) | set(guard))
    return dict(name=name, table=n, moves=len(moves(mot)), requests=len(rq), defaults=defaults, anims=anims,
                stance=guard, served=[p for p in served if p < n],
                right={str(k): v for k, v in sorted(per[0].items())}, left={str(k): v for k, v in sorted(per[1].items())},
                fades={str(k): {str(f): c for f, c in sorted(v.items())} for k, v in sorted(fades.items())},
                beyond={str(k): v for k, v in sorted(beyond.items())},
                moves_of={str(k): v[:12] for k, v in sorted(names.items())})


def served(name, disc=None):
    """Sorted poses a model of the fighter must store."""
    return census(disc or DI.Disc(), name)['served']


def report(rows):
    out = ['# DR hand poses served by the moves, per fighter', '',
           'Read from the ISO by `tools/psp/dr_hands/census.py`. Requests = timed properties 0x814A..0x814C of every',
           'move ; a request of both hands counts once per hand. Defaults = poses 2 (right) and 1 (left).', '',
           '| fighter | table | poses served | stance R / L | right hand : pose (requests) | left hand | 0x814D | hand animations | fades (frames) |',
           '|---|---:|---:|---|---|---|---:|---:|---|']
    for r in rows:
        side = lambda d: ' '.join(f'{k} ({v})' for k, v in sorted(d.items(), key=lambda kv: -kv[1]))
        fd = collections.Counter()
        for v in r['fades'].values():
            for f, c in v.items(): fd[int(f)] += c
        out.append(f"| {r['name']} | {r['table']} | {len(r['served'])} : {' '.join(map(str, r['served']))} | "
                   f"{r['stance'][0]} / {r['stance'][1]} | {side(r['right'])} | {side(r['left'])} | {r['defaults']} | {r['anims']} | "
                   f"{min(fd) if fd else '-'}..{max(fd) if fd else '-'} |")
    tot = collections.Counter()
    for r in rows:
        for d in (r['right'], r['left']):
            for k, v in d.items(): tot[int(k)] += v
    n = collections.Counter(len(r['served']) for r in rows)
    out += ['', f"Poses served per fighter : {min(len(r['served']) for r in rows)} to {max(len(r['served']) for r in rows)} "
            f"(distribution {dict(sorted(n.items()))}).", '',
            'All fighters, requests per pose and hand : ' + ', '.join(f'{k} ({v})' for k, v in tot.most_common()), '']
    return '\n'.join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='*')
    a = ap.parse_args()
    disc = DI.Disc()
    if a.names:
        for n in a.names: print(json.dumps(census(disc, n), indent=1))
        return
    rows = [census(disc, n) for n in DI.load_chars()]
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / 'census.json').write_text(json.dumps(rows, indent=1) + '\n', encoding='utf-8', newline='\n')
    (DATA / 'poses-served.md').write_text(report(rows), encoding='utf-8', newline='\n')
    print(report(rows)); print('->', DATA)


if __name__ == '__main__':
    main()
