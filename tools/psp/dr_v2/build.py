#!/usr/bin/env python3
"""A Dark Resurrection moveset assembled for the Tekken 3 runtime, second chain (<Name>-DR-*).

    python tools/psp/dr_v2/build.py jin --base-only --out DIR [--catalogue DIR]

The pack is built from DR's graph, layer by layer (tools/psp/dr_v2/pack.py): the common base is the
referent's TTT1 records dressed in DR's animation (base.py), the moves and the reactions are DR's.
--base-only stops after the base: a pack with no DR move, which must play as the referent's TTT1
pack does (the base alone is checked in the game before any move is added).

Writes <Name>-DR-combat.jmv, -tables.jst, -idle.poses, -sfx.jus, -hiteffect64.hfx (effects.py), and a report of
what was translated (the coverage of DR's graph; with --base-only, the coverage of the base, in JSON and Markdown)
into --out. Run with a Python that has numpy.
"""
import argparse
import collections
import json
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT / 'tools'), str(ROOT / 'tools/ttt1')]
import dr as DR
import jmv
import pack as P
import base as S
import ttt1 as T
import dr_import_version
import dr_profile


def same_base(ref, i, combat, tables_rows, rec, number_of):
    """Provenance check of a base record: the written record against the referent's, outside the 54
    rotation channels. Returns the list of what differs (empty: identical)."""
    out = []
    p = jmv.Pack(combat) if not isinstance(combat, jmv.Pack) else combat
    n = rec.number
    a, b = ref.words(i), p.records[n]
    for k in range(jmv.WORDS):
        if k in jmv.POINTERS: continue
        x, y = a[k], b[k]
        if k == jmv.RECOVERY:
            if x >> 16 != y >> 16: out.append('exit angle')
            t = ref.target(x & 0xffff)
            if (number_of.get(t, None) if t is not None else x & 0xffff) != (y & 0xffff) - (jmv.BASE_ID if t is not None else 0):
                out.append('end')
        elif k == jmv.REACTION:
            if x & 0xffff != y & 0xffff: out.append('push spheres')
        elif k == jmv.DISTANCE: pass                     # an index: the rows are compared below
        elif x != y: out.append(f'word {k}')
    theirs = [c for c in ref.pack.cancels[i] if ref.target(c[3]) is None or ref.target(c[3]) in number_of]
    mine = p.cancels[n]
    if len(theirs) != len(mine): out.append('list length')
    for c, d in zip(theirs, mine):
        t = ref.target(c[3])
        dest = jmv.BASE_ID + number_of[t] if t is not None else c[3]
        seq_free = (c[0] if c[0] < jmv.SEQUENCE else 0, c[1], c[2], dest, *c[4:])
        if seq_free != (d[0] if d[0] < jmv.SEQUENCE else 0, d[1], d[2], d[3], *d[4:]): out.append('list entry'); break
    at = b[jmv.CLIP]
    frames = combat.data[at] if isinstance(combat, jmv.Pack) else combat[at]
    data = p.data
    base = ref.clip(i)
    if frames != len(base): out.append('frames')
    else:
        for f, pose in enumerate(base):
            if struct.unpack_from('<3H', data, at + 8 + 2 * jmv.CHANNELS * f) != tuple(pose[:3]):
                out.append(f'root channels (frame {f})'); break
    if ref.sounds(i) != rec.sounds or ref.properties(i) != rec.properties: out.append('sounds or properties')
    return out


def base_only(key, out, catalogue=None):
    who = dr_profile.character(key)
    moveset = DR.Moveset(who['NAME'])
    radical = S.referent_radical(moveset, who['RADICAL'], catalogue, S.named_base(key))
    ref = T.Referent(radical, catalogue)
    clips = DR.Clips(key, who['NAME'])
    plan = S.plan_for(ref, moveset, clips)
    pk = P.Pack(ref)
    keep = sorted(plan.why)
    made = pk.take(keep, lambda i: (1, plan.done[i][0], plan.done[i][1], plan.done[i][2]))
    combat, tables = pk.write()
    name = who['RADICAL']
    out.mkdir(parents=True, exist_ok=True)
    (out / f'{name}-DR-combat.jmv').write_bytes(combat)
    (out / f'{name}-DR-tables.jst').write_bytes(tables)
    (out / f'{name}-DR-idle.poses').write_bytes(b''.join(struct.pack(f'<{jmv.CHANNELS}H', *p) for p in pk.neutral.poses))
    (out / f'{name}-DR-sfx.jus').write_bytes((ref.catalogue / f'{radical}-TTT1-sfx.jus').read_bytes())

    # Provenance: every base record against the referent's.
    written = jmv.Pack(combat)
    number_of = {i: r.number for i, r in made.items()}
    differs = {i: d for i in keep if (d := same_base(ref, i, written, None, made[i], number_of))}
    if differs: raise SystemExit(f'base records that are not the referent\'s outside their rotations: {differs}')

    cut = collections.Counter(i for i, _ in pk.dropped)
    rules = collections.Counter(plan.done[i][0] for i in keep)
    rows = []
    for i in keep:
        rule, note, poses = plan.done[i]
        rows.append(dict(record=made[i].number, ttt1=ref.label(i), frames=ref.frames(i), base=plan.why[i], rule=rule, note=note,
                         dr=moveset.names[plan.partner[i]] if i in plan.partner else None,
                         engine=[f'0x{a:X}' for a in ref.engine.get(i, [])], entries_cut=cut.get(i, 0)))
    report = dict(character=key, dr=who['NAME'], referent=radical, records=len(keep), of_referent=ref.count,
                  rules=dict(rules), entries_cut=sum(cut.values()), aliases=len(pk.alia), size=len(combat), rows=rows)
    (out / 'base-report.json').write_text(json.dumps(report, indent=1))
    lines = [f'# Base of {who["NAME"]} (DR) on {radical}\'s TTT1 records', '',
             f'{len(keep)} base records of the referent\'s {ref.count}; by rule: '
             + ', '.join(f'{r} {n}' for r, n in sorted(rules.items())) + f'; {sum(cut.values())} entries to moves cut.', '',
             '| record | TTT1 | frames | rule | dressed by / why |', '|---:|---|---:|---|---|']
    for r in rows:
        if r['rule'] == 'R2' and r['note'].startswith('twin'): continue
        lines.append(f"| {r['record']} | {r['ttt1']} | {r['frames']} | {r['rule']} | {r['note']} |")
    twins = [r for r in rows if r['rule'] == 'R2' and r['note'].startswith('twin')]
    lines += ['', f'Twins ({len(twins)}, the same motion in both games): '
              + ', '.join(sorted({r['dr'] for r in twins}))]
    (out / 'base-report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'{name}: base of {len(keep)} records on {radical}\'s, ' + ', '.join(f'{r} {n}' for r, n in sorted(rules.items()))
          + f', {sum(cut.values())} entries cut, {len(combat)} bytes -> {out}')
    return report


def full(key, out, catalogue=None):
    """The whole pack: the base, DR's moves and reactions; and the coverage of DR's graph."""
    import assemble
    a = assemble.Assembly(key, catalogue)
    # Layer 4: the balanced copies of DR reactions (DR BALANCE), added at the end of the pack before it is written.
    import balance_layer
    balance_layer.prepare(a, key)
    # R510: DR's moves at the height the fighter has in TTT1, on a TTT1 body taller than DR's (DR_PACK STATURE=False: not).
    import stature
    stood = stature.apply(a, a.ref.catalogue, dr_profile.profile(key, 'moveset').get('DR_PACK', {}).get('STATURE', True))
    # R509: the shoulders' rise in the length of DR's clavicle, when the TTT1 body's is longer (DR_PACK SHOULDERS=False: not).
    import shoulders
    rose = shoulders.apply(a, a.ref.catalogue, dr_profile.profile(key, 'moveset').get('DR_PACK', {}).get('SHOULDERS', True))
    # R512: the shoulders of the win poses under the collar, for a profile that asks for it (DR_PACK WIN_SHOULDERS).
    settled = shoulders.settle(a, a.ref.catalogue, dr_profile.profile(key, 'moveset').get('DR_PACK', {}).get('WIN_SHOULDERS'))
    combat, tables = a.write()
    name = a.who['RADICAL']
    out.mkdir(parents=True, exist_ok=True)
    (out / f'{name}-DR-combat.jmv').write_bytes(combat)
    (out / f'{name}-DR-tables.jst').write_bytes(tables)
    (out / f'{name}-DR-idle.poses').write_bytes(b''.join(struct.pack(f'<{jmv.CHANNELS}H', *p) for p in a.stance.poses))
    import sounds
    base = a.ref.catalogue / f'{a.radical}-TTT1-sfx.jus'
    if sounds.MS.table(key): sounds.files(key, out, base, getattr(a, 'lines', None))   # DR's cries, move sounds and lines, from the ISO
    else: (out / f'{name}-DR-sfx.jus').write_bytes(base.read_bytes())
    # The reach of the character's hits, the profile's (the engine widens the victim's spheres by it
    # while the fighter is on a record of this pack). Measured again on this chain: without it two hits
    # DR lands at the same distance miss (the jump-back punch, the third hit of a string).
    reach = dr_profile.profile(key, 'moveset').get('DR_PACK', {}).get('REACH')
    if reach: (out / f'{name}-DR-reach.txt').write_text(str(reach) + chr(10))
    # DR's move cameras (a throw's camera, the cut of a heavy hit), the character's measured tracks
    # put on this pack's records by the tool that wrote them for the first chain; the engine plays them.
    tracks = ROOT / 'dr' / key / 'moveset' / 'camera.json'
    if tracks.is_file():
        sys.path.insert(0, str(ROOT / 'tools/psp'))
        import dr_camera
        on = dict(moves={a.m.names[i]: dict(record=r.number) for i, r in a.rec_of.items()})
        made = dr_camera.pack(out / f'{name}-DR-camera.txt', on, tracks, ROOT / 'dr' / key / 'moveset' / 'sheet.tsv', log=lambda *_: None)
        print(f'{name}: {made} camera tracks')
    # DR's win pose cameras (each pose's animated shot), read from the ISO's ceremony bank; the engine plays them
    # over the round's end camera while the winner is in a DR win pose.
    import win_cameras
    (out / f'{name}-DR-win-camera.txt').unlink(missing_ok=True)
    back = dr_profile.profile(key, 'moveset').get('WIN_CAMERA', {}).get('BACK')
    wins = win_cameras.write(a, out / f'{name}-DR-win-camera.txt', log=lambda *_: None, back=back)
    if wins: print(f'{name}: {wins} win pose cameras')
    # The character's own strong-hit effect, DR's images (the runtime plays it while the fighter is on
    # this pack of moves).
    import effects
    effect = effects.build(key, out)
    # DR's hand poses on this pack's records, for a model rebuilt with DR's hands (its hand lists beside it in
    # the catalogue, written by the DR model chain).
    import hand_poses
    with_hands = hand_poses.write(a, key, a.ref.catalogue, out)
    if with_hands: print(f'{name}: hand poses on {with_hands} records')
    # DR's finger movements on the hands of a character's TTT1 models (dr/<key>/moveset/hands.json).
    import hand_shapes
    for made, size in hand_shapes.write(a, key, a.ref.catalogue, out): print(f'{name}: {made}, {size} bytes')
    # Layer 4: the balance layer beside the pack (dr/<key>/moveset/balance.tsv by record), applied by the game when
    # its DR BALANCE option is on; the pack stays DR's (design choice of 2026-11-29: DR's moves as they are,
    # the balancing in a layer apart).
    import balance_layer
    balanced = balance_layer.write(a, key, out)
    if balanced: print(f'{name}: balance layer, {balanced} numbers')
    counts = sorted(a.cover.counts.items())
    lines = [f'# Coverage of the DR graph of {a.who["NAME"]}', '',
             f'{len(a.reached)} DR moves reached of {len(a.m.moves)}; {len(a.rec_of)} records made from DR, '
             f'{len(a.made)} base records; {len(a.rows)} reaction rows, {len(a.curves)} push curves.', '',
             '| object | state | rule | count |', '|---|---|---|---:|']
    lines += [f'| {what} | {state} | {rule} | {n} |' for (what, state, rule), n in counts]
    moves = a.every_move()
    tally = collections.Counter((state, rule) for state, rule, _ in moves.values())
    lines += ['', f'## Every move of the file: {len(moves)}', '', '| state | rule | moves | of which attacks |', '|---|---|---:|---:|']
    for (state, rule), n in sorted(tally.items()):
        attacks = sum(1 for i, v in moves.items() if v[:2] == (state, rule) and a.m.moves[i].active_start)
        lines.append(f'| {state} | {rule} | {n} | {attacks} |')
    for (state, rule) in sorted(tally):
        if state in ('converted', 'base'): continue
        names = [a.m.names[i] + ('*' if a.m.moves[i].active_start else '') for i, v in moves.items() if v[:2] == (state, rule)]
        lines += ['', f'### {state}' + (f' ({rule})' if rule else '') + f': {len(names)} (* an attack)', '', ', '.join(names)]
    for (what, state, rule), items in sorted(a.cover.items.items()):
        lines += ['', f'## {what}: {state}' + (f' ({rule})' if rule else '') + f', {len(items)}', '']
        grouped = collections.Counter(f'{where}: {why}' if where else why for where, why in items)
        lines += [f'- {text}' + (f' (x{n})' if n > 1 else '') for text, n in sorted(grouped.items())[:400]]
    (out / 'coverage.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    records = [dict(record=r.number, layer=r.layer, source=list(r.source), rule=r.rule, note=r.note, frames=len(r.poses),
                    **({'stands_for': a.m.names[a.partner[r]]} if r in a.partner else {}))
               for r in a.pk.recs]
    (out / 'records.json').write_text(json.dumps(dict(character=key, records=records,
                                                      dr={a.m.names[i]: r.number for i, r in a.rec_of.items()}), indent=0))
    states = collections.Counter()
    for (what, state, rule), n in counts: states[state] += n
    print(f'{name}: {len(a.pk.recs)} records ({len(a.rec_of)} from DR), {len(combat)} bytes; ' + ', '.join(f'{s} {n}' for s, n in sorted(states.items())) + f' -> {out}')
    if stood: print(f'{name}: a body {stood[0]:.2f} times DR\'s, stands {stood[1]:.0f} lower on {stood[2]} records')
    if rose: print(f'{name}: shoulders at {rose[0][0]:.2f} of their rise on {rose[1]} records, {rose[2]} left as the TTT1 clips they are')
    if settled: print(f'{name}: shoulders under the collar in {settled} win poses')
    if effect: print(f'{name}: strong-hit effect, {effect[1]} images from the {effect[0]} of DR' +
                     (f', on {effect[2]} turned squares' if effect[2] > 1 else ''))
    return a


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('character', choices=sorted(dr_import_version.RELEASE))
    ap.add_argument('--base-only', action='store_true', help='the base alone, no DR move')
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--catalogue', type=Path, help='folder of the TTT1 packs (default workspace/ttt1-import/roster)')
    a = ap.parse_args()
    (base_only if a.base_only else full)(a.character, a.out, a.catalogue)


if __name__ == '__main__':
    main()
