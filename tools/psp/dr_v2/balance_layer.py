"""The balance layer of a DR moveset pack (layer 4 of the second chain): <Radical>-DR-balance.txt beside the pack.

dr/<key>/moveset/balance.tsv (the numbers retained from the character's balance sheet)
names the numbers changed by DR move; this module turns them into the pack's record numbers. The pack itself
stays DR's: the game applies the file when its DR BALANCE option (GAME OPTION) is on, as it loads the pack
(src/tekken3_ttt1_combat.c), and leaves it alone when the option is off.

One line per number, in decimal:
    damage <record> <value>                  the record's damage (low 14 bits of DAMAGE)
    free <record> <frame>                    the window start of the record's end entry (the frame it is free)
    property <record> <index> <value>        the value byte of the record's timed property <index> (a throw's
                                             damage, kinds 11 and 12)
    reaction <record> <row>                  the record's reaction row (high half of REACTION): a row the
                                             assembler added, naming a balanced copy of the DR reaction, or
                                             with the TTT1 reference's push curves on hit and on counter
    aircard <record> <speed> <reaction>      the record's in-air card rewritten: speed 0 and the card's own
                                             DR reaction (-1: the engine's own, when it is not a record)
A balanced copy of a DR reaction (prepare) is DR's own animation, pose for pose: the root's height over the
standing root brought to the reference's highest point, and the part in the air (from the start to the last frame
lifted) resampled to the reference's frames in the air; the fall and the floor are DR's. Its record and its row are
added at the end of the pack (no other record moves); they play only when the file names them (DR BALANCE on).
A DR move made into several records (a copy for the charge, a dressed base record) has its line on each.
A throw's damage is scaled, retained / DR's, on the records of that throw that deal it (DR's 0x803B / 0x803C on the attacker's
or the victim's side, reached from the throw's attempt), in proportion; a record that other throws reach too is
changed only when none of them retains another damage (1+3 and f+1+3 share their throw), and once. A property
of value 0 deals the record's own damage, which is then the number changed.
"""
import csv
import struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DAMAGE_KINDS = (11, 12)                       # the engine's property kinds a throw deals its damage by
DR_DAMAGE = (0x803B, 0x803C)
DEPTH = 3                                     # how far a throw's records are looked for from its attempt


def rows_of(key):
    path = ROOT / 'dr' / key / 'moveset' / 'balance.tsv'
    if not path.is_file(): return []
    with path.open(encoding='utf-8') as f: return list(csv.DictReader(f, delimiter='\t'))


def reach(m, start):
    """The DR moves a throw goes on to by its cancel entries, DEPTH deep: not by a move's end, not through the
    stance or the crouch (from where every throw is reached)."""
    seen, todo = set(), [(start, 0)]
    while todo:
        i, d = todo.pop()
        if i in seen or d > DEPTH or i >= len(m.moves) or i in (m.stance, m.crouch): continue
        seen.add(i)
        todo += [(m.resolve(c.move), d + 1) for c in m.cancels(i) if c.command != 0x8000]
    return seen


def spread(total, parts):
    """total shared out in proportion to parts (integers that add up to total)."""
    whole = sum(parts) or 1
    out = [total * p // whole for p in parts]
    for k in sorted(range(len(parts)), key=lambda k: -(total * parts[k] % whole))[:total - sum(out)]: out[k] += 1
    return out


LIFTED = 150                                  # the root that much over its standing height: the victim in the air


def balanced_poses(poses, standing, apex, lifted):
    """(poses, frame map) of a reaction brought to `apex` over the standing root and `lifted` frames in the air."""
    height = [p[1] - standing for p in poses]
    up = [f for f, h in enumerate(height) if h > LIFTED]
    if not up: return list(poses), (lambda f: f)
    n, top = up[-1] + 1, max(height)
    m = max(2, round(n * lifted / len(up)))
    k = apex / top if top > 0 else 1
    out = []
    for i in range(m):
        q = list(poses[round(i * (n - 1) / (m - 1))])
        if q[1] - standing > 0: q[1] = max(0, min(0xffff, standing + round((q[1] - standing) * k)))
        out.append(tuple(q))
    out += [tuple(p) for p in poses[n:]]
    def frame(f):
        if f <= 0 or f >= 255: return f
        return max(1, round((f - 1) * (m - 1) / (n - 1)) + 1) if f <= n else f + m - n
    return out, frame


def balanced_copy(a, rec, apex, lifted):
    """A copy of reaction record `rec` brought to the reference's highest point and frames in the air."""
    import copy
    import jmv
    standing = a.pk.neutral.poses[0][1]
    poses, frame = balanced_poses(rec.poses, standing, apex, lifted)
    c = copy.copy(rec)
    c.poses = poses
    w = list(rec.words)
    f = w[jmv.FRAMES]
    w[jmv.FRAMES] = (f & 0xff) | frame(f >> 8 & 255) << 8 | frame(f >> 16 & 255) << 16 | frame(f >> 24 & 255) << 24
    c.words = w
    c.cancels = [tuple(e[:5]) + (frame(e[5]), frame(e[6]), frame(e[7])) for e in rec.cancels]
    c.properties = [(frame(fr) if 0 < fr < 0x8000 else fr, v) for fr, v in rec.properties]
    c.number, c.rule, c.layer = None, 'R173', 4
    c.note = f'{rec.note}; balanced copy (R173): highest point {apex}, {lifted} frames in the air'
    return c


def prepare(a, key):
    """Before the pack is written: for each launch line of the balance layer, a balanced copy of the DR
    reaction its move's row names, and a row naming it, added at the end of the pack. Kept on `a` for lines()."""
    import pack as P
    a.balance_rows = []                           # (attack record, row added)
    m = a.m
    records = {}
    for r in a.pk.recs:
        if r.layer in (2, 3) and r.source[0] == 'dr': records.setdefault(r.source[1], []).append(r)
    copies, rows = {}, {}
    a.pk.extra_rows = []
    for row in rows_of(key):
        if row['field'] != 'launch' or row['dr_move'] not in m.names: continue
        apex, lifted = (int(x) for x in row['retained'].split('/'))
        for attack in records.get(m.by_name(row['dr_move']), ()):
            old = attack.row
            if old is None or isinstance(old, int): continue
            if id(old) not in rows:
                victims = []
                for v in old.victims:
                    # Only the cases that lift the victim (standing, crouching, counter: a side's or the guard's do not).
                    standing = a.pk.neutral.poses[0][1]
                    if isinstance(v, P.Rec) and v.layer == 3 and any(q[1] - standing > LIFTED for q in v.poses):
                        if (id(v), apex, lifted) not in copies:
                            copies[(id(v), apex, lifted)] = balanced_copy(a, v, apex, lifted)
                            a.pk.recs.append(copies[(id(v), apex, lifted)])
                        v = copies[(id(v), apex, lifted)]
                    victims.append(v)
                rows[id(old)] = P.Row(victims, list(old.fields))
                a.pk.extra_rows.append(rows[id(old)])
            a.balance_rows.append((attack, rows[id(old)]))
    # The push curves on hit and on counter hit of the TTT1 reference. The pack's push table starts with the
    # referent's (pack.Pack), so the reference row's curve numbers are the pack's own. On top of a launch's row when
    # the move has one (one row a record, the last written wins in lines()).
    import ttt1 as T
    import jmv
    pushed = {}
    for row in rows_of(key):
        if row['field'] != 'push' or row['dr_move'] not in m.names: continue
        address = int(row['reference'].split()[-1], 16)
        k = a.ref.by_address.get(address)
        if k is None: continue
        ref_row = a.ref.rows[a.ref.pack.records[k][jmv.REACTION] >> 16]
        hit, counter = ref_row[T.VICTIMS + 1], ref_row[T.VICTIMS + 3]
        current = dict((id(x), r) for x, r in a.balance_rows)
        for attack in records.get(m.by_name(row['dr_move']), ()):
            old = current.get(id(attack), attack.row)
            if old is None or isinstance(old, int): continue
            if (id(old), hit, counter) not in pushed:
                fields = list(old.fields)
                fields[1], fields[3] = hit, counter
                pushed[(id(old), hit, counter)] = P.Row(list(old.victims), fields)
                a.pk.extra_rows.append(pushed[(id(old), hit, counter)])
            a.balance_rows = [(x, r) for x, r in a.balance_rows if x is not attack] + [(attack, pushed[(id(old), hit, counter)])]


def lines(a, key):
    """The file's lines for an assembled pack (tools/psp/dr_v2/assemble.py Assembly, written)."""
    m = a.m
    records = {}
    for r in a.pk.recs:
        if r.layer in (2, 3) and r.source[0] == 'dr': records.setdefault(r.source[1], []).append(r)
    throws = [i for i, n in enumerate(m.names) if n.startswith('Thrmv')]
    owners = {}
    for t in throws:
        for i in reach(m, t): owners.setdefault(i, set()).add(t)
    out = []
    thrown = {m.by_name(r['dr_move']): int(r['retained']) for r in rows_of(key)
              if r['field'] == 'throw damage' and r['dr_move'] in m.names}
    for row in rows_of(key):
        move = row['dr_move']
        if move not in m.names: continue
        i = m.by_name(move)
        if row['field'] in ('launch', 'air card', 'push'): value = None
        else: value = int(row['retained'])
        if row['field'] == 'damage':
            out += [f'damage {r.number} {value}' for r in records.get(i, ())]
        elif row['field'] == 'free':
            out += [f'free {r.number} {value}' for r in records.get(i, ())]
        elif row['field'] == 'air card':
            # As corrected on 2026-11-29 after the juggles were measured again: speed 0, the card's own DR reaction kept. The engine's reaction
            # (-1) pops a victim hit on the floor higher than DR's card did (Paul d, f, 1+2: 266 against 4); speed 0
            # alone takes the lift away in the air (Devil Jin b+4: 1 565 against 1 638) and changes nothing on the
            # floor. A card whose reaction is not a record of the pack keeps the engine's.
            for r in records.get(i, ()):
                if r not in getattr(a, 'air', {}): continue
                rx = a.air[r][0]
                out.append(f'aircard {r.number} 0 {rx.number if getattr(rx, "number", None) is not None else -1}')
        elif row['field'] == 'throw damage':
            dealers = [j for j in sorted(reach(m, i)) if records.get(j)
                       and all(thrown.get(t, value) == value for t in owners.get(j, ()))
                       and any(p in DR_DAMAGE for _, p, _ in m.properties(j))]
            spots = []                                  # (record, property index or None for its damage, DR's value)
            for j in dealers:
                for r in records[j]:
                    for k, (frame, word) in enumerate(r.properties):
                        if word >> 8 in DAMAGE_KINDS:
                            v = word & 0xff
                            spots.append((r, k if v else None, v or r.words[5] & 0x3fff))
            dealt = int(row['dr'])
            if not spots or not dealt: continue
            # The throw's outcomes (from the front, from a side...) each deal its own damage: every one is scaled
            # by the same ratio, retained / DR's (the damage the game dealt), each record's values together.
            by_record = {}
            for r, k, v in spots: by_record.setdefault(r.number, []).append((r, k, v))
            for found in by_record.values():
                total = sum(v for _, _, v in found)
                for (r, k, v), n in zip(found, spread(round(total * value / dealt), [v for _, _, v in found])):
                    out.append(f'property {r.number} {k} {n}' if k is not None else f'damage {r.number} {n}')
    out += [f'reaction {attack.number} {row.number}' for attack, row in getattr(a, 'balance_rows', ())]
    once = {}
    for line in out: once.setdefault(tuple(line.split()[:-1]), line)      # a number written once, the first time
    return list(once.values())


def write(a, key, out):
    """<Radical>-DR-balance.txt beside the pack, when the character has a balance layer; the number of lines."""
    found = lines(a, key)
    path = Path(out) / f'{a.who["RADICAL"]}-DR-balance.txt'
    if not found:
        path.unlink(missing_ok=True)
        return 0
    path.write_text('\n'.join(found) + '\n', encoding='ascii')
    return len(found)
