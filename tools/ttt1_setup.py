#!/usr/bin/env python3
"""Import the TTT1 characters from your own arcade ROM, then rebuild the game.

    python3 tools/ttt1_setup.py [character ...] [--ttt1 tektagt.zip] [--jobs N]
        [--tekken3 tekken3.zip] [--no-rebuild]
    python3 tools/ttt1_setup.py --update [--roster DIR]
    python3 tools/ttt1_setup.py --check-donor-reuse [--jobs N]

Without a character, every verified entry of tools/data/ttt1_characters.json
is imported, and with them everything built from those imports:

1. the guests, through tools/ttt1_import.py, read from the ROM without MAME
   (tools/ttt1/rom_ram.py; voices and sounds from C352 registers measured once,
   tools/data): the first one alone (it writes the shared select RAMs), the
   others in parallel;
2. the movesets Tetsujin draws and Unknown switches between (--moveset), one
   process per donor; Unknown's also give Tekken 3's own cast its TTT1 moves,
   and Kuma, Ogre, Gun Jack and True Ogre are read at their own index.
   A donor that is also a guest reuses the guest's moves and only gets its
   sounds, except the pairs of tools/data/ttt1_donor_reuse.json, which
   --check-donor-reuse (for developers, after a full import, whenever
   TTT1_IMPORT_VERSION changes) lists again;
3. Devil Jin (Jin confirmed with both punches): his model and his moves,
   once Jun, Devil and Unknown are imported;
4. Tekken 3's own fighters on their TTT1 arcade models (F32,
   tools/data/ttt1_native_models.json, tools/ttt1_native_model.py), one
   process per native, from the ROM regions and a select RAM of step 1;
5. the TTT Hitspark mod's strong-hit effects of Tekken 3's own cast, read
   from the ROM (tools/ttt1_hitspark.py), Jin's red lightning included;
6. with --tekken3, the arcade difficulty levels (tools/difficulty/import.py,
   read from both program ROMs, no MAME either);
7. the Practice move lists from the Tekken wiki pages kept in tools/data/wiki
   (the guests', and Kuma's, Ogre's, Gun Jack's and True Ogre's own), the
   COMBO TRAINING packs from tools/data/combos, the catalogue the TTT1
   Characters mod reads (tools/ttt1_stage_roster.py), and a rebuild
   so it all ships beside the executable.

A full import stamps the catalogue with TTT1_IMPORT_VERSION
(tools/ttt1_import_version.py: increment it whenever the import's output
changes). --update brings an older catalogue up to it with the update steps
listed there when they suffice (launcher/setup_backend.py).

Each import is logged under workspace/ttt1-import/logs. Game data stays under
workspace/ and the build folders.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse, json, os, shutil, subprocess, sys
import ttt1_import_version as V

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'workspace/ttt1-import'
LOGS = WORK / 'logs'
CHARACTERS = json.loads((ROOT / 'tools/data/ttt1_characters.json').read_text())
TABLE = CHARACTERS['characters']
# Kuma, Ogre, Gun Jack and True Ogre: their TTT1 moves have their own import (natives()).
NATIVES = list(CHARACTERS['natives'])


def run(args, **kwargs):
    subprocess.run([str(x) for x in args], check=True, **kwargs)


def characters():
    return [k for k, v in TABLE.items() if ('path' in v or 'force_index' in v) and 'asset' in v]


def imported(key):
    return (WORK / key / 'guest' / f'{key.capitalize()}-TTT1-combat.jmv').is_file()


def importer(args, key, *extra):
    command = [sys.executable, ROOT / 'tools/ttt1_import.py', key, *extra]
    if args.ttt1: command += ['--ttt1', args.ttt1]
    return command


def logged(command, log):
    """Run one import with its output in its own log; raise with the log's path."""
    LOGS.mkdir(parents=True, exist_ok=True)
    with open(log, 'w') as f:
        done = subprocess.run([str(x) for x in command], cwd=ROOT, stdout=f, stderr=subprocess.STDOUT)
    if done.returncode:
        raise RuntimeError(f'{Path(str(command[1])).name} {command[2]} failed; see {log.relative_to(ROOT)}')


def parallel(jobs, work):
    """work: [(label, command, log)], at most `jobs` at a time."""
    total = len(work)
    def one(item):
        label, command, log = item
        logged(command, log)
        return label
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        for n, label in enumerate(pool.map(one, work), 1):
            print(f'  [{n}/{total}] {label}', flush=True)


def guests(args, wanted):
    first, rest = wanted[0], wanted[1:]
    print(f'Guests: {first} first, alone (it writes the shared select RAMs)...', flush=True)
    logged(importer(args, first), LOGS / f'{first}.log')
    print(f'  [1/{len(wanted)}] {first}', flush=True)
    if rest:
        print(f'Guests: the other {len(rest)}, {args.jobs} at a time...', flush=True)
        parallel(args.jobs, [(k, importer(args, k), LOGS / f'{k}.log') for k in rest])


def natives(args):
    """Kuma, Ogre, Gun Jack and True Ogre on their TTT1 moves: the natives the
    donors of Unknown leave out, captured at their own index (natives section)."""
    table = json.loads((ROOT / 'tools/data/ttt1_characters.json').read_text())['natives']
    print(f'Natives: {len(table)} TTT1 movesets, {args.jobs} at a time...', flush=True)
    # True Ogre converts Ogre's select RAM: run it after Ogre has written it.
    for keys in ([k for k in table if 'capture' not in table[k]], [k for k in table if 'capture' in table[k]]):
        parallel(args.jobs, [(k, importer(args, k), LOGS / f'native-{k}.log') for k in keys])


def donors(args, wanted):
    """Tetsujin's and Unknown's movesets, one process per donor, then their
    donors.txt written once (parallel runs would each write their own)."""
    sys.path.insert(0, str(ROOT / 'tools'))
    import ttt1_import as I
    for key in [k for k in wanted if TABLE[k].get('donors')]:
        entry, name = TABLE[key], key.capitalize()
        print(f'{name}: {len(entry["donors"])} movesets, {args.jobs} at a time...', flush=True)
        parallel(args.jobs, [(f'{key}@{d}', importer(args, key, '--moveset', d), LOGS / f'{key}@{d}.log')
                             for d in entry['donors']])
        missing = sorted(set(entry['donors']) - set(I.write_donors(key, entry, TABLE)))
        if missing: raise RuntimeError(f'{name}: movesets not imported: {", ".join(missing)}')


def check_donor_reuse(args):
    """Convert again every donor moveset that is also a guest, compare it with
    the guest's own files and write the pairs that differ, for this import
    version, to tools/data/ttt1_donor_reuse.json. After a full import."""
    sys.path.insert(0, str(ROOT / 'tools'))
    import ttt1_import as I
    convert = {}
    for key in [k for k in characters() if TABLE[k].get('donors')]:
        name, pairs = key.capitalize(), [d for d in TABLE[key]['donors'] if imported(d)]
        print(f'{name}: converting the {len(pairs)} movesets of guests, {args.jobs} at a time...', flush=True)
        parallel(args.jobs, [(f'{key}@{d}', importer(args, key, '--moveset', d, '--convert'), LOGS / f'{key}@{d}.log')
                             for d in pairs])
        convert[key] = [d for d in pairs if any(
            (WORK / key / 'guest' / f'{name}@{d.capitalize()}-TTT1-{e}').read_bytes() !=
            (WORK / d / 'guest' / f'{d.capitalize()}-TTT1-{e}').read_bytes() for e in I.REUSED)]
        print(f'  {name}: {len(pairs) - len(convert[key])} reusable, converted: {", ".join(convert[key]) or "none"}')
    I.REUSE.write_text(json.dumps(dict(import_version=V.TTT1_IMPORT_VERSION, convert=convert), indent=2) + '\n')
    print(f'{I.REUSE.relative_to(ROOT)} written.', flush=True)


def devil_jin():
    """Jin confirmed with both punches: TTT1 Jin's model with Devil's face (from
    Jun's capture), and TTT1 Jin's moves (Unknown's Jin) with Devil's grafted."""
    if not all(imported(k) for k in ('jun', 'devil', 'unknown')) or \
            not (WORK / 'unknown/guest/Unknown@Jin-TTT1-combat.jmv').is_file():
        print('Devil Jin: skipped (needs Jun, Devil and Unknown with its Jin moveset)', flush=True)
        return
    print('Devil Jin: model and moves...', flush=True)
    logged([sys.executable, ROOT / 'tools/ttt1_devil_jin.py'], LOGS / 'devil-jin.log')
    logged([sys.executable, ROOT / 'tools/ttt1_devil_jin_moves.py'], LOGS / 'devil-jin-moves.log')


def native_models(jobs=None):
    """Tekken 3's own fighters on their TTT1 arcade models (F32): the slot of
    each selection button in tools/data/ttt1_native_models.json, converted
    as the guests' (tools/ttt1_native_model.py), one process per native. A
    slot that does not convert leaves that button on the PS1 model."""
    table = json.loads((ROOT / 'tools/data/ttt1_native_models.json').read_text(encoding='utf-8'))['natives']
    out = WORK / 'native-models'
    jobs = jobs or min(os.cpu_count() or 4, 12)
    print(f'Native models: {len(table)} fighters, {jobs} at a time...', flush=True)
    parallel(jobs, [(k, [sys.executable, ROOT / 'tools/ttt1_native_model.py', k, '--work', WORK, '--out', out],
                     LOGS / f'native-model-{k}.log') for k in table])
    done, failed = 0, []
    for k in table:
        report = json.loads((out / f'{k}-report.json').read_text(encoding='utf-8'))
        done += sum('error' not in r for r in report.values())
        failed += [f'{k} {b} ({r["slot"]})' for b, r in report.items() if 'error' in r]
    print(f'  {done} models' + (f'; kept on the PS1 model: {", ".join(failed)}' if failed else ''), flush=True)


def jin_omen(moves=False):
    """Jin's Omen: the Devil mark painted on his Tekken 3 face (from Jun's
    capture, like Devil Jin's face). moves: convert Unknown's Jin moveset
    again too (an update; a full import converts it with the donors)."""
    if not imported('jun') or moves and not imported('unknown'):
        print("Jin's Omen: skipped (needs Jun" + (' and Unknown' if moves else '') + ')', flush=True)
        return
    print("Jin's Omen...", flush=True)
    if moves:
        logged([sys.executable, ROOT / 'tools/ttt1_import.py', 'unknown', '--moveset', 'jin', '--convert'],
               LOGS / 'unknown@jin.log')
    logged([sys.executable, ROOT / 'tools/ttt1_jin_omen_mark.py'], LOGS / 'jin-omen.log')


def panda_tiger():
    """Panda's and Tiger's portraits and tiles, from TTT1's loading portraits."""
    print('Panda and Tiger portraits...', flush=True)
    logged([sys.executable, ROOT / 'tools/ttt1_panda_tiger.py'], LOGS / 'panda-tiger.log')


def devil_kick():
    """Devil imported again (captures reused): its Kick costume's model."""
    if not imported('devil'):
        print('Devil Kick costume: skipped (Devil not imported)', flush=True)
        return
    print('Devil Kick costume...', flush=True)
    logged([sys.executable, ROOT / 'tools/ttt1_import.py', 'devil'], LOGS / 'devil-kick.log')


def tarzan_crash():
    """Event scripts with an entry behind the previous one, kept past it (B50):
    the movesets that have one imported again (captures reused). Jack-2's
    script 490 (the Jacks' Tarzan win pose and its crash: Jack-2, Gun Jack's
    TTT1 moves, Tetsujin on Jack-2's), Heihachi's 410 / 411 (Unknown's
    Heihachi, also the native's TTT1 moves). Unknown's Yoshimitsu has one too,
    with nothing after it: its output is the same."""
    jobs = [(args, out) for args, out in (
        (['jack2'], 'jack2/guest/Jack2-TTT1-combat.jmv'),
        (['gunjack'], 'natives/gunjack/Gunjack-TTT1-combat.jmv'),
        (['tetsujin', '--moveset', 'jack2', '--convert'], 'tetsujin/guest/Tetsujin@Jack2-TTT1-combat.jmv'),
        (['unknown', '--moveset', 'heihachi', '--convert'], 'unknown/guest/Unknown@Heihachi-TTT1-combat.jmv'))
        if (WORK / out).is_file()]
    if not jobs:
        print('Event scripts: skipped (none of these movesets imported)', flush=True)
        return
    for args, _ in jobs:
        print(f"Event scripts: {' '.join(args)}...", flush=True)
        logged([sys.executable, ROOT / 'tools/ttt1_import.py', *args], LOGS / f"events-{'@'.join(args[::2][:2])}.log")


def unknown_wolf():
    """Unknown's wolf spirit (F08): its model and the glow of its effects, from
    the ROM regions and Unknown's capture (tools/ttt1_import.py --spirit)."""
    if not imported('unknown'):
        print("Unknown's wolf: skipped (Unknown not imported)", flush=True)
        return
    print("Unknown's wolf...", flush=True)
    logged([sys.executable, ROOT / 'tools/ttt1_import.py', 'unknown', '--spirit'], LOGS / 'unknown-wolf.log')


def hit_effect_64():
    """Guests' strong-hit effect in 64 x 64 (F12), from the ROM regions
    (tools/ttt1_import.py hit_effect_64_update, no MAME), and the Tekken 3
    natives' for the TTT Hitspark mod (tools/ttt1_hitspark.py)."""
    sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tools/ttt1')]
    import ttt1_import as I, ttt1_hitspark
    for key in [k for k in characters() if imported(k)]:
        I.hit_effect_64_update(key, TABLE[key])
    ttt1_hitspark.write()


def costumes_of(key):
    """(rank, slot, TTT1 model) of each costume of an imported guest that the import converted."""
    report = json.loads((WORK / key / 'import-report.json').read_text())
    for c, slot in enumerate(TABLE[key].get('costumes') or [report['keys']['slot']], 1):
        model = WORK / key / ('ttt1.3dm' if c == 1 else f'costume{c}/ttt1.3dm')
        if slot is None or not model.is_file() or \
                not (WORK / key / 'guest' / f'{key.capitalize()}-TTT1-arcade-P{c}.3dm').is_file(): continue
        yield c, slot, model


RECONVERTED = set()     # guests whose costumes reconvert() made again in this run


def reconvert(key):
    """An imported guest's costumes converted again as a full import writes them: model, textures,
    face, springs, .hilt and .stick of each (captures and ROM regions reused), then its move packs'
    hit limbs on the bones of those models (tools/ttt1_retrofit_hit_limbs.py)."""
    sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tools/ttt1'), str(ROOT / 'tools/ttt1/model')]
    import ttt1_import as I, ttt1_retrofit_hit_limbs as H
    ram, out = WORK / 'captures' / f'{key}-select-ram.bin', WORK / key / 'guest'
    limb_maps = {}
    for c, slot, model in costumes_of(key):
        m = I.model(ram, slot, out, key.capitalize(), model.parent, c)
        limb_maps[c] = m['limbs']
        print(f'  {key} costume {c}: {m["bytes"]} bytes', flush=True)
    RECONVERTED.add(key)
    if 1 not in limb_maps: return
    body = json.loads((WORK / key / 'import-report.json').read_text())['keys']['body']
    for name, what in H.guest(out, key.capitalize(), ram.read_bytes(), body, limb_maps).items():
        print(f'  {name}: hit limbs {what}', flush=True)


def guest_hit_limbs_step(roster, work):
    """The guests' move packs with their hit limbs on the bones of their converted models
    (B235): a guest whose costumes another step of this update already converted again is done."""
    for key in [k for k in characters() if imported(k) and k not in RECONVERTED]: reconvert(key)


def reconvert_costumes(key, what):
    """One guest's costumes converted again (reconvert), or the reason they are not."""
    if not imported(key):
        print(f"{what}: skipped ({key.capitalize()} not imported)", flush=True)
        return
    reconvert(key)


def unknown_hilt_step(roster, work):
    """Unknown's costumes converted again with the hilt of her blade (tools/ttt1/hilt.py, B107)."""
    reconvert_costumes('unknown', "Unknown's blade hilt")


def tetsujin_weapons_step(roster, work):
    """Tetsujin's costumes (Kinjin's on Start) converted again with the sword and the dagger TTT1
    draws by code on Yoshimitsu's and Kunimitsu's moves (tools/ttt1/stick.py, B177): the same
    model and textures, a .stick beside each."""
    reconvert_costumes('tetsujin', "Tetsujin's sword and dagger")
def tetsujin_tail_step(roster, work):
    """Tetsujin's and Kinjin's tail on Roger's and Alex's moves (tools/ttt1/tail.py): a .tail
    beside each costume, from its .stick; in the import's guest folder too when it is there, so
    that the roster staged again from it keeps the tail."""
    sys.path.insert(0, str(ROOT / 'tools/ttt1'))
    import tail
    folders = [roster] + ([WORK / 'tetsujin/guest'] if work else [])
    for folder in folders:
        for stick in sorted(folder.glob('Tetsujin-TTT1-arcade-P*.stick')):
            print(f'  {stick.with_suffix(".tail").name}: {tail.write(stick.with_suffix(".tail"), stick)} quads', flush=True)


def tetsujin_donors_step(roster, work):
    """The donor movesets Tetsujin's list names that the import lacks (B239: Wang, whose
    import came after the list), each imported as a new import does, with its move list
    and combos, then Tetsujin-TTT1-donors.txt written again; the roster is staged again
    from the work files. A donor already there is kept as it is."""
    if not imported('tetsujin'):
        print("Tetsujin's movesets: skipped (Tetsujin not imported)", flush=True)
        return
    sys.path.insert(0, str(ROOT / 'tools'))
    import ttt1_import as I
    entry, out = TABLE['tetsujin'], WORK / 'tetsujin' / 'guest'
    missing = [d for d in entry['donors'] if not (out / f'Tetsujin@{d.capitalize()}-TTT1-combat.jmv').is_file()]
    for d in missing:
        print(f'  Tetsujin@{d.capitalize()}...', flush=True)
        logged([sys.executable, ROOT / 'tools/ttt1_import.py', 'tetsujin', '--moveset', d], LOGS / f'tetsujin@{d}.log')
    absent = sorted(set(entry['donors']) - set(I.write_donors('tetsujin', entry, TABLE)))
    if absent: raise RuntimeError(f'Tetsujin: movesets not imported: {", ".join(absent)}')
    if missing:
        run([sys.executable, ROOT / 'tools/ttt1/movelist.py', 'tetsujin'], cwd=ROOT)
        run([sys.executable, ROOT / 'tools/ttt1/combos.py', 'donors', 'tetsujin'], cwd=ROOT)
    print(f"  Tetsujin: {len(entry['donors'])} movesets" + (f", new: {', '.join(missing)}" if missing else ''), flush=True)


def hitspark():
    """The natives' and the common TTT Hitspark packs again, from the ROM
    regions (tools/ttt1_hitspark.py): the throw spark, the knockdown smoke and
    the poison mist (F22)."""
    sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tools/ttt1')]
    import ttt1_hitspark
    ttt1_hitspark.write()


def ui_hd():
    """The guests' interface packs made again as a new import makes them
    (ttt1_import.ui_ttt1, from the ROM regions: new palettes, HD tile and
    portrait, F28), then Panda's and Tiger's."""
    sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tools/ttt1')]
    import ttt1_import as I
    for key in [k for k in characters() if imported(k)]:
        I.ui_ttt1(key, TABLE[key], WORK / key / 'guest', key.capitalize(), WORK / key)
    panda_tiger()


def has_work_files():
    """The import's work files are there: the ROM regions and the captures
    (gone once the setup's "free up disk space" deleted workspace/)."""
    return (WORK / 'ttt1/bankedroms.bin').is_file() and (WORK / 'captures').is_dir()


def hands_step(roster, work):
    """Fist pose and per-guest grips (tools/ttt1_retrofit_hands.py; guests.txt's
    fourth column)."""
    import ttt1_retrofit_hands as H
    H.main([WORK if work else roster])     # WORK: the guests' own folders and the roster
    if work: return                        # staged again from the table after the steps
    grip_column(roster)


def grip_column(roster):
    """guests.txt's fourth column again from the table (ttt1_stage_roster.grip)."""
    from ttt1_stage_roster import grip
    listed = roster / 'guests.txt'
    lines = [l.split() for l in listed.read_text(encoding='utf-8').splitlines() if l.split()]
    listed.write_text(''.join(' '.join([*(w + ['-', '-'])[:3], grip(TABLE.get(w[0], {}))]) + '\n'
                              for w in lines), encoding='utf-8')


def hand_rest_step(roster, work):
    """The hand pose at rest (hand_rest, B223): guests.txt only."""
    grip_column(roster)


def guest_engine_step(roster, work):
    """Each guest's engine data, until then a table of the game's own (VS tint,
    Tekken Force bosses, hidden boss, fist reach, TTT stage), in its
    <Name>-TTT1-engine.txt (tools/ttt1_stage_roster.py engine_text), for the
    guests guests.txt lists. Written in the roster with or without the work
    files: the restaging writes the same."""
    import ttt1_stage_roster as R
    listed = roster / 'guests.txt'
    keys = [l.split()[0] for l in listed.read_text(encoding='utf-8').splitlines() if l.split()] if listed.is_file() else []
    R.write_engine(roster, TABLE, keys)


def hand_fists_step(roster, work):
    """The fist at TTT1's 17th hand pose, not the last (tools/ttt1_retrofit_hands.py)."""
    import ttt1_retrofit_hands as H
    H.main([WORK if work else roster])     # WORK: the guests' own folders and the roster


def half_welds_step(roster, work):
    """Guests' models converted again with half welds on whole vertices (convert.half_welds, B70):
    model, textures, face and springs of each costume, as a full import writes them (captures
    and ROM regions reused), then Devil Jin's model."""
    for key in [k for k in characters() if imported(k)]: reconvert(key)
    devil_jin()


def accessories_step(roster, work):
    """Springs of the guests' accessory bones from the arcade's table (tools/ttt1/accessories.py):
    a .acc per costume, next to its model, from the converted model's layout."""
    sys.path[:0] = [str(ROOT / 'tools/ttt1'), str(ROOT / 'tools/ttt1/model')]
    import accessories, convert
    from fmt import load
    for key in [k for k in characters() if imported(k)]:
        ram = (WORK / 'captures' / f'{key}-select-ram.bin').read_bytes()
        for c, slot, model in costumes_of(key):
            out = WORK / key / 'guest' / f'{key.capitalize()}-TTT1-arcade-P{c}.acc'
            convert.convert(load(model), keep=accessories.keep_rows(ram, slot))
            springs = accessories.write(out, ram, slot, {s: t for s, t in convert.S2T.items() if s > 20})
            if not springs['swinging']: out.unlink()
            print(f'  {key} costume {c}: springs on bones {", ".join(springs["swinging"]) or "none"}', flush=True)


def mist_step(roster, work):
    """The mist's hit limb in the move packs (tools/ttt1_retrofit_mist.py, B65)."""
    import ttt1_retrofit_mist as M
    M.main([WORK if work else roster])     # WORK: the guests' own folders and the roster


def native_limbs_step(roster, work):
    """Ogre's and True Ogre's left-arm and horn hit limbs in their move packs (tools/ttt1_retrofit_native_limbs.py, B106)."""
    import ttt1_retrofit_native_limbs as N
    N.main([WORK if work else roster])     # WORK: the natives' own folders and the roster


def window_kinds_step(roster, work):
    """TTT1's window kinds renumbered to Tekken 3's in the move packs (tools/ttt1_retrofit_window_kinds.py, B179)."""
    import ttt1_retrofit_window_kinds as K
    K.main([WORK if work else roster])     # WORK: every pack of the import and the roster


def native_movelists_step(roster, work):
    """Kuma's, Ogre's, Gun Jack's and True Ogre's Practice move lists for their TTT1
    moves (tools/ttt1/movelist.py, from tools/data/wiki): into their own folders,
    staged again after the steps; without the work files, straight into the roster,
    for the natives its natives.txt lists."""
    if work:
        run([sys.executable, ROOT / 'tools/ttt1/movelist.py', *NATIVES], cwd=ROOT)
        return
    sys.path.insert(0, str(ROOT / 'tools/ttt1'))
    import movelist as M
    listed = roster / 'natives.txt'
    staged = {l.split()[1] for l in listed.read_text(encoding='utf-8').splitlines()
              if len(l.split()) > 1} if listed.is_file() else set()
    for key in [k for k in NATIVES if k in staged]:
        (roster / f'{key.capitalize()}-TTT1-movelist.bin').write_bytes(M.build(key)[0])


def tetsujin_name_step(roster, work):
    """Tetsujin's announced name (B173): TTT1 splices it from three driver
    samples (tools/ttt1/sfx.py NAME_RAW); its sound packs, its own and each
    donor moveset's, written again with the same sounds plus the name."""
    if not imported('tetsujin'): return
    sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tools/ttt1')]
    import ttt1_import as I, sfx
    out, ram = WORK / 'tetsujin' / 'guest', WORK / 'captures' / 'tetsujin-select-ram.bin'
    for report in sorted(out.glob('sfx-report*.json')):
        own = report.stem.removeprefix('sfx-report')
        indexes = [e['index'] for e in json.loads(report.read_text())['entries'] if e['index'] != sfx.NAME]
        I.sounds(ram, indexes, TABLE['tetsujin']['sound'], out, 'Tetsujin' + own)


def training_combos_step(roster, work):
    """The COMBO TRAINING packs again from tools/data/combos (B250): as a new import does
    from the work files, staged again after the steps; without them, straight into the
    roster, for the packs it already has."""
    if work:
        run([sys.executable, ROOT / 'tools/ttt1/combos.py', 'build'], cwd=ROOT)
        return
    sys.path.insert(0, str(ROOT / 'tools/ttt1'))
    import combos
    print(f'  {len(combos.refresh(roster))} packs changed', flush=True)


UPDATE_STEPS = {'hands': hands_step,
                'devil-jin': lambda roster, work: devil_jin(),
                'panda-tiger': lambda roster, work: panda_tiger(),
                'devil-kick': lambda roster, work: devil_kick(),
                'accessories': accessories_step,
                'tarzan-crash': lambda roster, work: tarzan_crash(),
                'jin-omen': lambda roster, work: jin_omen(moves=True),
                'hand-fists': hand_fists_step,
                'mist': mist_step,
                'half-welds': half_welds_step,
                'unknown-wolf': lambda roster, work: unknown_wolf(),
                'hit-effect-64': lambda roster, work: hit_effect_64(),
                'native-limbs': native_limbs_step,
                'unknown-hilt': unknown_hilt_step,
                'tetsujin-weapons': tetsujin_weapons_step,
                'tetsujin-tail': tetsujin_tail_step,
                'hit-effect-64-more': lambda roster, work: hitspark(),
                'exact-welds': half_welds_step,
                'ui-hd': lambda roster, work: ui_hd(),
                'native-models': lambda roster, work: native_models(),
                'native-movelists': native_movelists_step,
                'waist-faces': lambda roster, work: (half_welds_step(roster, work), native_models()),
                'tetsujin-name': tetsujin_name_step,
                'cache-welds': lambda roster, work: (half_welds_step(roster, work), native_models()),
                'window-kinds': window_kinds_step,
                'hand-rest': hand_rest_step,
                'guest-engine': guest_engine_step,
                'spring-pieces': lambda roster, work: (half_welds_step(roster, work), native_models()),
                'guest-hit-limbs': guest_hit_limbs_step,
                'tetsujin-donors': tetsujin_donors_step,
                'training-combos': training_combos_step}


def update(roster):
    """The update steps from the roster's stamp to TTT1_IMPORT_VERSION, in
    order, then the new stamp. Steps that need the work files restage the
    roster from them."""
    installed = V.read_stamp(roster)
    steps = V.update_steps(installed)
    if steps is None:
        raise ValueError(f'{roster}: import version {installed} needs a new import to reach {V.TTT1_IMPORT_VERSION}')
    work = has_work_files()
    if not work and any(V.STEPS[s][0] == 'workspace' for s in steps):
        raise ValueError(f'{roster}: the update needs the import work files under {WORK}, which are gone')
    print(f'TTT1 import version {installed} -> {V.TTT1_IMPORT_VERSION}: {len(steps)} update step(s)', flush=True)
    for n, step in enumerate(steps, 1):
        print(f'Update {n}/{len(steps)}: {V.STEPS[step][1]} ({step})', flush=True)
        UPDATE_STEPS[step](roster, work)
    if work and steps and roster.resolve() == (WORK / 'roster').resolve():
        run([sys.executable, ROOT / 'tools/ttt1_stage_roster.py', '--stamp'], cwd=ROOT)
    else:
        V.write_stamp(roster)
    print(f'TTT1 characters at import version {V.TTT1_IMPORT_VERSION}.', flush=True)


def rebuild():
    sys.path.insert(0, str(ROOT / 'psxrecomp/tools'))
    from toolchain_pack import resolve_toolchain_bin, activate_toolchain_bin
    toolchain = resolve_toolchain_bin(ROOT)
    if toolchain: activate_toolchain_bin(toolchain)
    cmake = shutil.which('cmake') or next(
        (str(p) for p in (ROOT / 'toolchain/bin/cmake.exe', ROOT / 'toolchain/bin/cmake') if p.is_file()), None)
    if not cmake:
        raise ValueError('Import succeeded. Put cmake on PATH, then run: '
                         'cmake -S . -B build-release && cmake --build build-release --target psx-runtime')
    build = ROOT / 'build-release'
    # The TTT1 package and the difficulty levels are staged
    # only if present when CMake configures: configure again after an import.
    configure = [cmake, '-S', ROOT, '-B', build]
    if not (build / 'CMakeCache.txt').is_file():
        configure += ['-DCMAKE_BUILD_TYPE=Release']
        if shutil.which('ninja'): configure += ['-G', 'Ninja']
    run(configure)
    run([cmake, '--build', build, '--target', 'psx-runtime', '-j', str(os.cpu_count() or 8)])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('character', nargs='*', help='keys of tools/data/ttt1_characters.json (default: all)')
    ap.add_argument('--ttt1', type=Path, help='non-merged tektagt.zip, World TEG2/VER.C1, US TEG3/VER.C1 or VER.B, Japan TEG1/VER.C1')
    ap.add_argument('--jobs', type=int, default=min(os.cpu_count() or 4, 12),
                    help='imports at a time (default: the CPU count, at most 12)')
    ap.add_argument('--tekken3', type=Path,
                    help='tekken3.zip (Tekken 3 arcade, TET2/VER.E1): the arcade difficulty levels')
    ap.add_argument('--no-rebuild', action='store_true')
    ap.add_argument('--update', action='store_true',
                    help='bring the imported catalogue up to this import version, without a new import')
    ap.add_argument('--check-donor-reuse', action='store_true',
                    help='developers: list again the donors that cannot reuse their guest moves')
    ap.add_argument('--roster', type=Path, default=WORK / 'roster', help='with --update: the catalogue')
    args = ap.parse_args()
    if args.update:
        update(args.roster.resolve())
        return
    if args.check_donor_reuse:
        check_donor_reuse(args)
        return
    if not (ROOT / 'disc/SLUS_004.02').is_file():
        raise ValueError('Run the launcher and Generate & rebuild with your USA Tekken 3 disc first.')
    for module in ('PIL', 'numpy'):
        try: __import__(module)
        except ImportError:
            raise ValueError(f'Missing {module}. Install the importer dependencies: '
                             f'{Path(sys.executable).name} -m pip install --require-hashes --only-binary=:all: -r tools/requirements-import.txt')
    wanted = [k.lower() for k in args.character] or characters()
    unknown = [k for k in wanted if k not in TABLE]
    if unknown: raise ValueError(f'unknown character(s): {", ".join(unknown)}')

    guests(args, wanted)
    donors(args, wanted)
    if not args.character: natives(args)
    devil_jin()
    jin_omen()
    panda_tiger()
    if not args.character: native_models(args.jobs)
    print("TTT Hitspark: the natives' strong-hit effects...", flush=True)
    command = [sys.executable, ROOT / 'tools/ttt1_hitspark.py']
    if args.ttt1: command += ['--ttt1', args.ttt1]
    logged(command, LOGS / 'hitspark.log')
    if args.tekken3:
        print('Arcade difficulty levels...', flush=True)
        command = [sys.executable, ROOT / 'tools/difficulty/import.py', '--tekken3', args.tekken3]
        if args.ttt1: command += ['--tektagt', args.ttt1]
        logged(command, LOGS / 'difficulty.log')
    # Practice's COMMAND LIST comes from the Tekken wiki pages kept in the
    # repository (tools/data/wiki): no network needed, the same lists for everyone.
    # A full import also gives Kuma, Ogre, Gun Jack and True Ogre theirs, for
    # their own TTT1 moves (natives/<key>).
    run([sys.executable, ROOT / 'tools/ttt1/movelist.py', *wanted, *([] if args.character else NATIVES)], cwd=ROOT)
    # COMBO TRAINING: the measured combos (tools/data/combos) become each guest's pack.
    run([sys.executable, ROOT / 'tools/ttt1/combos.py', 'build'], cwd=ROOT)
    # A full import stamps the catalogue with this import version; importing
    # some characters only keeps the stamp the catalogue had.
    run([sys.executable, ROOT / 'tools/ttt1_stage_roster.py', *([] if args.character else ['--stamp'])], cwd=ROOT)
    if not args.no_rebuild: rebuild()
    print('TTT1 characters imported.', flush=True)


if __name__ == '__main__':
    try: main()
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f'Import failed: {error}', file=sys.stderr); sys.exit(1)
