#!/usr/bin/env python3
"""Gathers the imported TTT1 guests into a single catalogue for the game.

  python3 tools/ttt1_stage_roster.py [--stamp]

Each guest imported by tools/ttt1_import.py (workspace/ttt1-import/<key>/guest)
is copied into workspace/ttt1-import/roster, with guests.txt: one key per line,
in the order of tools/data/ttt1_characters.json. The runtime reads it from
mods/ttt1 next to the executable; each build copies this folder there, and the
tool also installs it there right away for the existing builds (build*/). On
the select screen, R2 / L2 on the guest tile go to the next / previous guest.
Game data: workspace/ (ignored by git) and build folders, never the repository.
"""
import json, shutil
from pathlib import Path

from remove_tree import remove_tree   # B191: folders Explorer marked read-only

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'workspace/ttt1-import'
OUT = WORK / 'roster'
FILES = ('T3-ui.jui', 'T3-name.4bpp', 'T3-label.txt', 'TTT1-arcade-P1.3dm', 'TTT1-arcade-P1.relocs',
         'TTT1-arcade-P1.tim', 'TTT1-combat.jmv', 'TTT1-tables.jst', 'TTT1-idle.poses',
         'TTT1-hiteffect.tim')
def grip(entry):
    """guests.txt's fourth column: the grip of the guest's two hands (rows 13 and 17 of its
    model), one letter each -- F fist, O open, D follows the attacks, '-' leaves the engine's
    own (measured on the arcade by tools/ttt1_hands.lua) -- then, when the data gives it, the
    pose the engine asks for at rest (hand_rest: O open; without it, Jin's fist)."""
    return entry.get('hands', '--') + entry.get('hand_rest', '')


# Tekken 3 fighter IDs (names read in the game's character records).
T3_IDS = dict(paul=0, law=1, lei=2, king=3, yoshimitsu=4, nina=5, hwoarang=6, xiaoyu=7, eddy=8, jin=9,
              julia=10, kuma=11, bryan=12, heihachi=13, ogre=14, mokujin=15, gunjack=16, gon=17,
              anna=18, drb=19)
OPTIONAL = ('TTT1-voices.juv',           # Tetsujin does not speak
            'TTT1-sfx.jus',
            'TTT1-movelist.bin',           # tools/ttt1/movelist.py
            'TTT1-combos.bin',             # tools/ttt1/combos.py (COMBO TRAINING)
            'TTT1-hiteffect64.hfx',        # 64 x 64 strong-hit effect (F12), fallback on the 32 x 32 .tim
            'T3-tile-hd.bin',              # 64 x 116 grid tile (F28), fallback on the .jui's
            'T3-portrait-hd.bin',          # 168 x 252 large portrait in 15 bits (F28), fallback on the .jui's
            # costumes 2 (Kick) and 3 (Start)
            *(f'TTT1-arcade-P{c}.{e}' for c in (2, 3) for e in ('3dm', 'relocs', 'tim')),
            # Unknown's wolf and its glow (tools/ttt1_import.py spirit())
            *(f'TTT1-wolf.{e}' for e in ('3dm', 'relocs', 'glow')),
            # face expressions (tools/ttt1_import.py faces()): none for Kunimitsu, the Jacks...
            *(f'TTT1-arcade-P{c}.face' for c in (1, 2, 3)),
            # accessory springs (tools/ttt1/accessories.py): none for Tetsujin, Bruce, the Jacks...
            *(f'TTT1-arcade-P{c}.acc' for c in (1, 2, 3)),
            # hilt of Unknown's blade (tools/ttt1/hilt.py): hers only
            *(f'TTT1-arcade-P{c}.hilt' for c in (1, 2, 3)),
            # Tetsujin's sword and dagger (tools/ttt1/stick.py, B177), his tail on Roger's
            # moves (tools/ttt1/tail.py)
            *(f'TTT1-arcade-P{c}.{e}' for c in (1, 2, 3) for e in ('stick', 'tail')))


# MOVESET card of the select screen (src/tekken3_native_moves.c): the Tekken 3
# natives on their TTT1 moveset. T3 character number -> key.
T3_NATIVES = {0: 'paul', 1: 'law', 2: 'lei', 3: 'king', 4: 'yoshimitsu', 5: 'nina',
              6: 'hwoarang', 7: 'xiaoyu', 8: 'eddy', 9: 'jin', 10: 'julia', 11: 'kuma',
              12: 'bryan', 13: 'heihachi', 14: 'ogre', 16: 'gunjack', 18: 'anna', 20: 'trueogre'}
NATIVE_FILES = ('combat.jmv', 'tables.jst', 'idle.poses', 'sfx.jus', 'movelist.bin', 'combos.bin')


def stage_natives(table):
    """<Name>-TTT1-* and natives.txt ("<T3 ID> <key> <TTT1 moveset>") for each
    native whose TTT1 moveset is imported: its own import
    (workspace/ttt1-import/natives/<key>: Kuma, Ogre, Gun Jack, True Ogre, which the
    cancel rule keeps out of the donors), otherwise Unknown's donor."""
    movesets = dict(table.get('unknown', {}).get('donor_movesets', {}))
    for key in T3_NATIVES.values():
        report = WORK / 'natives' / key / 'import-report.json'
        if report.is_file(): movesets[key] = json.loads(report.read_text())['keys']['moveset']
    lines, staged = [], []
    for t3, key in sorted(T3_NATIVES.items()):
        if key not in movesets: continue
        name = key.capitalize()
        own = WORK / 'natives' / key
        sources = {f: own / f'{name}-TTT1-{f}' for f in NATIVE_FILES}
        if not sources['combat.jmv'].is_file():
            unknown = WORK / 'unknown/guest'
            sources = {f: unknown / f'Unknown@{name}-TTT1-{f}' for f in NATIVE_FILES}
        if not all(sources[f].is_file() for f in NATIVE_FILES[:3]): continue
        for f, src in sources.items():
            if src.is_file(): shutil.copyfile(src, OUT / f'{name}-TTT1-{f}')
        lines.append(f'{t3} {key} {movesets[key]}\n'); staged.append(key)
    # Other sources' lines (DR, tools/dr_setup.py) stay, after the TTT1 ones (alternative 0 is
    # TTT1's: the cinematics force it), as long as their combat file is there.
    old = OUT / 'natives.txt'
    for line in (old.read_text().splitlines() if old.is_file() else []):
        f = line.split()
        if len(f) == 4 and f[3] != 'ttt1' and (OUT / f'{f[1].capitalize()}-{f[3].upper()}-combat.jmv').is_file():
            lines.append(line + '\n')
    (OUT / 'natives.txt').write_text(''.join(lines))
    print(f'{len(staged)} natives on a TTT1 moveset: {", ".join(staged) or "none"}')


def engine_text(entry):
    """<Name>-TTT1-engine.txt, what the game reads of a guest beside its files
    (src/tekken3_ttt1_catalog.c engine_load), from its entry of
    tools/data/ttt1_characters.json ("_engine" there) in the words of a DR
    character's <Radical>-DR-engine.txt (tools/dr_setup.py engine):
    "tint RRGGBB", "force <four keys>", "hidden_boss", "fist_reach <n>",
    "ttt_stage <n>". Empty for a guest without any: the file is written all
    the same, and its presence tells the game the catalogue has them (a
    catalogue before import version 34 has none: the game's built-in table)."""
    text = []
    if 'tint' in entry: text.append(f"tint {entry['tint']}")
    if 'force' in entry: text.append('force ' + ' '.join(entry['force']))
    if entry.get('hidden_boss'): text.append('hidden_boss')
    if 'fist_reach' in entry: text.append(f"fist_reach {entry['fist_reach']}")
    if 'ttt_stage' in entry: text.append(f"ttt_stage {entry['ttt_stage']}")
    return ''.join(line + '\n' for line in text)


def write_engine(folder, table, keys):
    """<Name>-TTT1-engine.txt of each guest key, in folder."""
    for key in keys:
        (Path(folder) / f'{key.capitalize()}-TTT1-engine.txt').write_text(
            engine_text(table.get(key, {})), encoding='utf-8', newline='\n')


def main(stamp=False):
    """stamp: write the current import version (tools/ttt1_import_version.py),
    for a full import; otherwise the catalogue keeps the version it had."""
    import ttt1_import_version as V
    table = json.loads((ROOT / 'tools/data/ttt1_characters.json').read_text())['characters']
    version = V.TTT1_IMPORT_VERSION if stamp else V.read_stamp(OUT)
    remove_tree(OUT)
    OUT.mkdir(parents=True)
    if version: V.write_stamp(OUT, version)
    staged, missing = [], []
    for key in table:
        name, guest = key.capitalize(), WORK / key / 'guest'
        paths = [guest / f'{name}-{suffix}' for suffix in FILES]
        if not all(p.is_file() for p in paths):
            missing.append(key); continue
        paths += [p for p in (guest / f'{name}-{suffix}' for suffix in OPTIONAL) if p.is_file()]
        # Moveset drawn at random (Tetsujin): the list of donors and their files.
        if (guest / f'{name}-TTT1-donors.txt').is_file():
            paths += [guest / f'{name}-TTT1-donors.txt', *sorted(guest.glob(f'{name}@*-TTT1-*'))]
        for p in paths: shutil.copyfile(p, OUT / p.name)
        staged.append(key)
    # One guest per line: its key, then its TTT1 moveset key (0x29EF00), which
    # opponent-specific hit rules of the other guest test; '-' when TTT1 draws
    # it at random (Tetsujin). Third column: the Tekken 3 fighter whose arena
    # the guest takes (its ID; '-' keeps the donor's, Jin's).
    def arena(k):
        owner = table[k].get('arena')
        return str(T3_IDS[owner]) if owner else '-'
    # Fourth column: the hands (grip()).
    (OUT / 'guests.txt').write_text(''.join(f'{k} {table[k].get("moveset", "-")} {arena(k)} {grip(table[k])}\n' for k in staged))
    # Beside each guest's files, what the game reads of it (engine_text): VS tint, Tekken Force
    # bosses, hidden boss, fist reach, TTT stage.
    write_engine(OUT, table, staged)
    # Devil Jin easter egg (tools/ttt1_devil_jin.py): a model and a name, read
    # when Jin is confirmed with both punches, so not a guest line; his moves
    # (tools/ttt1_devil_jin_moves.py) when built.
    egg = sorted((WORK / 'devil-jin/guest').glob('Jin-*'))
    moves = sorted((WORK / 'devil-jin/guest').glob('DevilJin-TTT1-*'))
    for p in egg + moves: shutil.copyfile(p, OUT / p.name)
    if egg: print('Devil Jin: model and name staged' + (', with his moves' if moves else ''))
    # Jin's Omen (tools/ttt1_jin_omen_mark.py): the Devil mark painted on his
    # Tekken 3 face while an Omen move shows it.
    omen = sorted((WORK / 'jin-omen/guest').glob('Jin-TTT1-omen-mark.bin'))
    for p in omen: shutil.copyfile(p, OUT / p.name)
    if omen: print("Jin's Omen: Devil mark staged")
    # Panda and Tiger (tools/ttt1_panda_tiger.py): Kuma's and Eddy's faces
    # once those costumes are confirmed.
    faces = sorted(p for p in (WORK / 'panda-tiger/guest').glob('*-T3-*') if p.name.endswith(('-ui.jui', '-hd.bin')))
    for p in faces: shutil.copyfile(p, OUT / p.name)
    if faces: print('Panda and Tiger: portraits staged')
    # TTT Hitspark (tools/ttt1_hitspark.py): the natives' TTT1 strong-hit effects in 64 x 64,
    # and the common sparks (Spark-, Guard-).
    sparks = sorted((WORK / 'hitspark').glob('*-TTT1-hiteffect64.hfx'))
    for p in sparks: shutil.copyfile(p, OUT / p.name)
    if sparks: print(f'TTT Hitspark: {len(sparks)} packs staged (natives and common sparks)')
    # F32: the natives on their TTT1 model (tools/ttt1_native_model.py), one
    # file per select button, <Name>-Native-TTT1-arcade-P<variant + 1>.
    natives = sorted((WORK / 'native-models').glob('*-Native-TTT1-arcade-P*.*'))
    for p in natives: shutil.copyfile(p, OUT / p.name)
    if natives: print(f'Natives on a TTT1 model: {len({p.stem for p in natives})} models')
    # The natives' cabinet voices (tools/ttt1_native_voices.py): <Name>-TTT1-voices.juv, heard on
    # their TTT1 moves.
    voices = sorted((WORK / 'native-voices').glob('*-TTT1-voices.juv'))
    for p in voices: shutil.copyfile(p, OUT / p.name)
    if voices: print(f'Natives with their TTT1 voices: {len(voices)}')
    print(f'{len(staged)} guests: {", ".join(staged)}')
    if missing: print(f'not imported: {", ".join(missing)}')
    stage_natives(table)
    for exe in sorted(ROOT.glob('build*/Tekken_3_Expanded*')):
        if not exe.is_file(): continue
        dest = exe.parent / 'mods/ttt1'
        remove_tree(dest)
        shutil.copytree(OUT, dest)
        print(f'installed: {dest.relative_to(ROOT)}')


if __name__ == '__main__':
    import sys
    main(stamp='--stamp' in sys.argv[1:])
