#!/usr/bin/env python3
"""Imports a Tekken Tag Tournament (arcade) character as a native guest of Tekken 3.

    python3 tools/ttt1_import.py <character> [--ttt1 tektagt.zip]

<character> is a key of tools/data/ttt1_characters.json (kunimitsu, bruce...);
a key of its natives section (kuma, ogre, gunjack, trueogre) imports only the
TTT1 moveset of that Tekken 3 native (MOVESET card of the select screen).
Runs, with no character-specific code:

1. RAM of the select screen for the character and for the Xiaoyu witness,
   rebuilt from the ROM (tools/ttt1/rom_ram.py) and stored under
   workspace/ttt1-import/captures/; the keys read at 0x29EF00 must match
   the table;
2. model: TTT1 bank -> PS1 format (tools/ttt1/model/convert.py, placement
   deduced from the model) and textures packed into the costume band
   (texpack.py);
3. animations, solo combat, voices and sounds (tools/ttt1/motion.py, moves.py,
   voices.py, sfx.py: C352 registers logged once in MAME and kept in
   tools/data/, replayed over the local c352.bin, without MAME);
4. name (PS1 font, tools/ttt1/glyphs.py) and interface: large portrait of
   TTT1's loading screen and grid thumbnail, read from the ROM, and the tiles
   cropped from them (tools/ttt1/ui_art.py, ui.py);
5. strong-hit effect: the character's sheet (archives 3 + 4 of the ROM, placed
   as in a fight's VRAM), converted into a Tekken 3 effect pack
   (tools/ttt1/hit_effect.py).

Everything comes from local files: a non-merged tektagt.zip (World TEG2/VER.C1, US TEG3/VER.C1 or VER.B, Japan TEG1/VER.C1, each chip verified by SHA-1 by
arcade_model_probe.reconstruct) and a Tekken 3 USA disc (disc/, for the
executable and the name font). The repository holds no game data: no model,
no texture, no portrait, no sound.

Output: workspace/ttt1-import/<character>/guest/, which
tools/ttt1_stage_roster.py puts into the game's catalogue; on its own, run with
TEKKEN3_GUEST=<character> TEKKEN3_TTT1_ASSETS=<folder>.
Game data: everything stays under workspace/ (ignored by git).
"""
import argparse, contextlib, errno, json, os, shutil, struct, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tools/ttt1'), str(ROOT / 'tools/ttt1/model')]
TABLE = ROOT / 'tools/data/ttt1_characters.json'
WORK = ROOT / 'workspace/ttt1-import'
CAPTURES = WORK / 'captures'
TTT1 = WORK / 'ttt1'                                 # ROM regions, rebuilt and verified
SOURCE = WORK / 'source.json'                        # paths picked in the file dialog
KEYS, DIRECTORY = 0x29ef00, 0x302238


def choose(title, pattern):
    import tkinter as tk
    from tkinter import filedialog
    window = tk.Tk(); window.withdraw()
    value = filedialog.askopenfilename(title=title, filetypes=[('Required file', pattern)])
    window.destroy()
    if not value: raise SystemExit('Import cancelled.')
    return Path(value).resolve()


def sources(args):
    """The local TTT1 ROM, verified chip by chip; remembered."""
    if not (ROOT / 'disc/SLUS_004.02').is_file():
        raise SystemExit('First generate the game from your Tekken 3 USA disc (disc/SLUS_004.02).')
    known = json.loads(SOURCE.read_text()) if SOURCE.exists() else {}
    zip_path = args.ttt1 or (Path(known['ttt1']) if known.get('ttt1') and Path(known['ttt1']).is_file() else None)
    zip_path = (zip_path or choose('Your tektagt.zip (TTT1 arcade, non-merged)', '*.zip')).resolve()
    WORK.mkdir(parents=True, exist_ok=True)
    # Read and written by parallel imports: write only if it changes, and in
    # one go (otherwise another import can read an empty file).
    text = json.dumps(dict(ttt1=str(zip_path)), indent=2) + '\n'
    if not SOURCE.is_file() or SOURCE.read_text() != text:
        tmp = SOURCE.with_name(f'.source-{os.getpid()}.json'); tmp.write_text(text); os.replace(tmp, SOURCE)
    names = ('bankedroms.bin', 'c352.bin', 'sub.bin', 'maincpu_rom.bin')
    if not all((TTT1 / n).is_file() for n in names):
        import arcade_model_probe as probe
        print('Verifying the chips of tektagt.zip...', flush=True)
        definition = json.loads(probe.MANIFEST.read_text())['sets'][probe.ttt_set(zip_path)]
        regions, _ = probe.reconstruct(zip_path, definition)
        TTT1.mkdir(exist_ok=True)
        for k, data in regions.items(): (TTT1 / (k.replace(':', '_') + '.bin')).write_bytes(data)


@contextlib.contextmanager
def file_lock(path):
    """Exclusive lock on path (created if needed) between processes, released
    on exit from the block or with the process."""
    with open(path, 'a+b') as f:
        if os.name == 'nt':
            import msvcrt
            f.seek(0)
            while True:
                try: msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1); break
                except OSError as e:             # LK_LOCK gives up after 10 s: wait again
                    if e.errno != errno.EDEADLOCK: raise
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        yield                                    # closing the file releases the lock


def capture_select(key, entry):
    """Select-screen RAM, cursor on the character: rebuilt from the ROM
    (tools/ttt1/rom_ram.py, identical to the MAME captures for what the import
    reads), stored under captures/ as the captures were."""
    import rom_ram as R
    ram = CAPTURES / f'{key}-select-ram.bin'
    if ram.exists(): return ram
    CAPTURES.mkdir(parents=True, exist_ok=True)
    # Imports run in parallel (tools/ttt1_setup.py) and Devil / Angel both make
    # the Jacks' capture (capture_aliases). One process makes it, the others
    # wait for it: on Windows, replacing a file another import has open, or
    # opening one being replaced, fails (B96). The temporary file keeps readers
    # that do not lock from seeing a half-written capture.
    with file_lock(ram.with_name(ram.name + '.lock')):
        if ram.exists(): return ram
        temp = ram.with_name(f'{ram.name}.{os.getpid()}.tmp')
        temp.write_bytes(R.select(R.boot(TTT1), *R.character(key, entry), entry.get('force_moveset')))
        os.replace(temp, ram)
    print(f'Select RAM (ROM) -> {ram.name}')
    return ram


def check_keys(ram, key, entry):
    moveset, body, sound, asset2 = struct.unpack_from('<4H', ram.read_bytes(), KEYS + 0x10)
    got = dict(asset=asset2 // 2, moveset=moveset, body=body, sound=sound)
    want = {k: entry[k] for k in got if k in entry}
    if any(got[k] != v for k, v in want.items()):
        raise SystemExit(f'{key}: keys read {got}, expected {want} -- the cursor is elsewhere')
    return dict(got, slot=asset2)                        # model slot, costume included


# Extra costumes (slots 109..): (texture, model) logged in a TTT1 fight,
# 2026-09-24 -- model found in the fight's RAM, compared with the same guest on
# Punch; texture found in VRAM (images and palettes). Textures 223.., models
# 246.., unrelated to the slot order: the rule 246 + (slot - 109) gave Anna's
# costumes. The game takes these pairs from its table 0x8019E3B4 (slot at
# index k -> archives 26/k and 27/k, tools/ttt1/extract.py): Devil on Kick =
# texture 230 and model 253 (purple Devil), confirmed by capture on 2026-10-04;
# costume 1's model 175 left 272 texture corners shifted.
EXTRA = {109: (227, 250), 110: (230, 253), 115: (236, 259), 116: (237, 260),
         117: (238, 261), 118: (239, 262),
         # Unknown (index 33, force_index): models found on hover (0x354108),
         # logged on 2026-09-25; 114 (variant 7) is the wolf, not a costume:
         # 26/012 + 27/012 (index 12 of 0x8019E3B4), mounted by 0x801694A8 (F08).
         112: (233, 256), 113: (234, 257), 114: (235, 258),
         # Natives (F32 E2): the arcade also takes from 26/k + 27/k the slots of
         # table 0x8019E3B4 below 109 (char_model_entry_load, at 0x80163554: True
         # Ogre 32, 33, 102, 103; Anna 36, 37; King 76) and Anna 111. Directory 24
         # holds other files under these numbers (24/036 does not convert).
         32: (223, 246), 33: (224, 247), 102: (225, 248), 103: (226, 249),
         36: (228, 251), 37: (229, 252), 76: (231, 254), 111: (232, 255)}


def entries(slot):
    """(texture, model) entries of directory 0x302238 for a slot.
    Slots 0..108: textures 0..108, models 109..217. Beyond: table EXTRA,
    which takes precedence (slots of table 0x8019E3B4)."""
    if slot in EXTRA: return EXTRA[slot]
    if slot < 109: return slot, 109 + slot
    if slot not in EXTRA: raise SystemExit(f'slot {slot}: extra costume not logged in a fight (EXTRA)')
    return EXTRA[slot]


# Face expressions (TTT1 0x80104C64 and neighbours, select-screen RAM). Per slot,
# 8 bytes at 0x801945D8: byte 0 = cell of the shown image, byte 1 = size, byte 2 =
# cell where the game saves the neutral image (outside the atlas), bytes 3.. = cells
# of expressions 1, 2... up to -1. Cell k = (x, y) at 0x80193FE0 + 4k, size k = (w, h)
# at 0x801940CC + 4k, in halfwords from the atlas corner. Expression e from a property
# 0x25 + e (duration = argument, combat_semantics); when the duration ends, neutral for
# 1..255 random frames, then the blink expression 0x801949C0[slot] for 3 frames
# (0x80105978). Each frame (0x80105904), a record with flag 0x800 (+0x24) forces
# 0x80194A40[slot], otherwise one with flag 4 (+4) without bit 22 (+0x24) 0x80194AC0.
FACES, FACE_POS, FACE_SIZE, FACE_BLINK = 0x1945d8, 0x193fe0, 0x1940cc, 0x1949c0
FACE_FLAG_A, FACE_FLAG_B = 0x194a40, 0x194ac0
# Jin's forehead (B196). Jin's five slots carry flag 0x1000 (set_accessory_flags,
# 0x80163554 file): on every expression change, 0x80104C64 also copies a 16 x 32
# image over the shown forehead 0x801940E4[k]: for expression 5 (the Devil face of
# the Omen) the tattooed one 0x80194104[k], for any other the plain one back. k is
# the costume as char_face_vram_load numbers Jin's slots when it saves that plain one.
FOREHEAD_SHOWN, FOREHEAD_DEVIL = 0x1940e4, 0x194104
FOREHEAD_COSTUME = {88: 0, 89: 1, 18: 2, 19: 3, 40: 4}
FOREHEAD_EXPRESSION, FOREHEAD_SIZE = 5, (16, 32)


def forehead(d, slot):
    """(expression, shown (x, y, w, h), its Devil image (x, y, w, h)) or None."""
    k = FOREHEAD_COSTUME.get(slot)
    if k is None: return None
    shown = struct.unpack_from('<2h', d, FOREHEAD_SHOWN + 4 * k)
    devil = struct.unpack_from('<2H', d, FOREHEAD_DEVIL + 4 * k)
    return FOREHEAD_EXPRESSION, (*shown, *FOREHEAD_SIZE), (*devil, *FOREHEAD_SIZE)


def faces(d, slot):
    """(shown rectangle, [cells of expressions 1..], expressions for blink and for
    flags A and B) or None."""
    e = struct.unpack_from('8b', d, FACES + slot * 8)
    if e[0] < 0: return None
    pos = lambda k: struct.unpack_from('<2h', d, FACE_POS + 4 * k)
    w, h = struct.unpack_from('<2h', d, FACE_SIZE + 4 * e[1])
    sources = []
    for k in e[3:]:
        if k < 0: break
        sources.append(pos(k))
    return (*pos(e[0]), w, h), sources, (d[FACE_BLINK + slot], d[FACE_FLAG_A + slot], d[FACE_FLAG_B + slot])


def model(ram, slot, out, name, work, costume=1, stem=None, double_sided=True, eyes_shut=None, face_flags=None):
    """stem: file names after the name (Unknown's wolf: 'TTT1-wolf'), otherwise
    the costume 'TTT1-arcade-P<costume>'. eyes_shut: expression written in place
    of the arcade's blink (natives, B176: tools/data/ttt1_native_models.json)."""
    import convert, texpack, check_texpack
    from fmt import load
    bank = (TTT1 / 'bankedroms.bin').read_bytes(); d = ram.read_bytes()
    work.mkdir(parents=True, exist_ok=True)
    ti, mi = entries(slot)
    mo, mn = struct.unpack_from('<II', d, DIRECTORY + mi * 8)
    to, tn = struct.unpack_from('<II', d, DIRECTORY + ti * 8)
    (work / 'ttt1.3dm').write_bytes(bank[mo:mo + mn]); (work / 'ttt1.tex').write_bytes(bank[to:to + tn])
    src, tex = load(work / 'ttt1.3dm'), bank[to:to + tn]
    face = faces(d, slot)
    shown, sources, (blink, flag_a, flag_b) = face or ((), [], (0, 0, 0))
    if face and eyes_shut is not None: blink = eyes_shut
    # B194: the expressions of flags A (hit reaction) and B (eyes shut) for a slot the
    # cabinet gives none (Anna: 0 / 0 in TTT1, pain and eyes shut on Tekken 3's board).
    if face and face_flags is not None: flag_a, flag_b = face_flags
    import hilt, stick, tail
    # hilt of Unknown's blade, Mokujin's staff (F32 E5): drawn outside the model
    extra = hilt.prims(d, slot) + stick.prims(d, slot)
    # B196: Jin's plain and tattooed foreheads, kept whole and in place as the face's images.
    brow = face and forehead(d, slot)
    brows = list(brow[1:]) if brow else []
    try:
        report = texpack.plan(tex, src, [shown] + [(x, y) + shown[2:] for x, y in sources] + brows if face else (), extra)
    except ValueError as e:
        if not str(e).startswith('face:'): raise
        print(f'WARNING: {e}; costume without face expressions')
        face = None; report = texpack.plan(tex, src, (), extra)
    import accessories
    # Bones the arcade swings or collides: kept on their own part (F32, Heihachi); one that must be a
    # second mesh keeps its own bone, 22 / 23 (B199).
    ps1, relocs = convert.convert(src, keep=accessories.keep_rows(d, slot), double_sided=double_sided,
                                  swing=accessories.swing_rows(d, slot) if stem is None else ())
    base = out / f'{name}-{stem or f"TTT1-arcade-P{costume}"}'
    base.with_suffix('.3dm').write_bytes(ps1)
    base.with_suffix('.relocs').write_bytes(struct.pack(f'<{len(relocs)}I', *relocs))
    base.with_suffix('.tim').write_bytes(texpack.repack(tex))
    # Read by tekken3_ttt1_face_tick(): 'FACE', shown image (x, y, w, h) at its place in
    # the .tim, blink expression, number of expressions, their images (x, y), then
    # the expressions of flags A and B; for Jin (B196) the forehead's expression, the
    # shown forehead (x, y), the Devil one (x, y) and their size.
    base.with_suffix('.face').unlink(missing_ok=True)
    placed = face and [texpack.face_at(*shown)] + [texpack.face_at(x, y, *shown[2:]) for x, y in sources]
    if brow and face: placed_brows = [texpack.face_at(*r) for r in brows]
    if face and (None in placed or brow and None in placed_brows):
        print('WARNING: textures trimmed (texpack, step 5): costume without face expressions')
    elif face:
        tail = struct.pack('<7H', brow[0], *placed_brows[0], *placed_brows[1], *brows[0][2:]) if brow else b''
        base.with_suffix('.face').write_bytes(b'FACE' + struct.pack(
            f'<6H{2 * len(sources)}H2H', *placed[0], *shown[2:], blink, len(sources), *sum(placed[1:], ()),
            flag_a, flag_b) + tail)
        report['face'] = dict(shown=placed[0], size=shown[2:], expressions=placed[1:], blink=blink,
                              flag_a=flag_a, flag_b=flag_b)
        if brow: report['face']['forehead'] = dict(expression=brow[0], shown=placed_brows[0],
                                                   devil=placed_brows[1], size=brows[0][2:])
    layout = {s: t for s, t in convert.S2T.items() if s > 20}
    # Springs of the accessory bones (tails, hair, coat tails...), from the arcade's
    # table 0x8019D674 for this slot, on the PS1 bones of this placement.
    springs = accessories.write(base.with_suffix('.acc'), d, slot, layout, convert.OWN, convert.OWN_PARENT)
    if not springs['swinging']: base.with_suffix('.acc').unlink()
    if hilt.write(base.with_suffix('.hilt'), d, slot, convert.ps1_uv): print('blade hilt: 14 quads')
    weapons = stick.write(base.with_suffix('.stick'), d, slot, convert.ps1_uv)
    if weapons: print('Mokujin staff: 18 quads' if weapons == 1 else 'sword and dagger (Tetsujin): 18 + 17 quads')
    # Tetsujin's / Kinjin's tail on Roger's and Alex's moves, made from his sword's blade
    if name == 'Tetsujin' and tail.write(base.with_suffix('.tail'), base.with_suffix('.stick')):
        print('tail (Roger moves): 3 segments')
    print(f'model: {len(ps1)} B, {len(relocs)} relocations, rows 21..26 <- {layout}, '
          f'second meshes {convert.SECOND}')
    lost = convert.unplaced(src)
    if lost: print(f'WARNING: TTT1 rows with a mesh but no PS1 place, not drawn: {lost}')
    print(f'textures: {report["total"]} halfwords, {len(report["moved"])} moved, '
          f'{len(report["reduced"])} reduced to 16 colours')
    bad = check_texpack.main(work / 'ttt1.3dm', work / 'ttt1.tex', base.with_suffix('.3dm'), base.with_suffix('.tim'))
    return dict(bytes=len(ps1), relocations=len(relocs), layout=layout, second=convert.SECOND, limbs=convert.limb_map(src), unplaced_rows=lost,
                textures=report, texture_mismatches=bad, accessories=springs)


def spirit(ram, slot, out, name, work):
    """Unknown's wolf (F08, GH#42): its model (variant 7, same skeleton as hers)
    as <Name>-TTT1-wolf.3dm / .relocs / .tim, and the glow of its effects
    (archive 06, tools/ttt1/spirit.py) as <Name>-TTT1-wolf.glow."""
    import spirit as S, rom_ram as R
    # Not double-sided: the engine would paint the inside of its back over its belly (B157).
    report = model(ram, slot, out, name, work / 'wolf', stem='TTT1-wolf', double_sided=False)
    for e in ('face', 'acc'): (out / f'{name}-TTT1-wolf.{e}').unlink(missing_ok=True)
    files = [R.file(TTT1, 6, n) for n in range(10)]
    pack, glow = S.build(R.load(TTT1)[2], files, (out / f'{name}-TTT1-wolf.tim').read_bytes(), S.BONES)
    (out / f'{name}-TTT1-wolf.glow').write_bytes(pack)
    print(f'wolf: glow {len(pack)} B, {glow}')
    return dict(model=report, glow=glow)


def motion(ram, witness, out, name, work):
    import motion as M
    r = M.export(ram.read_bytes(), witness.read_bytes(), (TTT1 / 'bankedroms.bin').read_bytes(),
                 work, name, witness.name)
    shutil.copyfile(work / f'{name}-TTT1-idle.poses', out / f'{name}-TTT1-idle.poses')
    print(f'animations: {len(r["records"])} records, {len(r["clips"])} clips')
    return dict(records=len(r['records']), clips=len(r['clips']), idle=r['idle_source'], manifest=r)


def capture_aliases(moveset):
    """Alias table (0x2A7350) of the character who has this moveset, read from
    its select capture (made if needed): the Jacks' rules on the reaction to
    Devil's / Angel's lasers (tools/ttt1/moves.py SELF_MOVESET)."""
    table = json.loads(TABLE.read_text())
    for key, entry in list(table['characters'].items()) + list(table['natives'].items()):
        if entry.get('moveset', entry.get('t3')) != moveset or 'capture' in entry or 'path' not in entry and \
                entry.get('force_index') is None: continue
        data = capture_select(key, entry).read_bytes()
        if struct.unpack_from('<H', data, KEYS + 0x10)[0] == moveset:
            import moves as C
            return C.alias_table(data)
    return None


def moves(ram, keys, records, limb_map, out, name, suffix=''):
    import moves as C
    combat, tables, report = C.convert(ram.read_bytes(), (TTT1 / 'bankedroms.bin').read_bytes(),
                                       records, keys['moveset'], keys['body'], limb_map, aliases_of=capture_aliases)
    if suffix:                                         # costume: only what differs from costume 1
        same = (out / f'{name}-TTT1-combat.jmv').read_bytes() == combat and \
               (out / f'{name}-TTT1-tables.jst').read_bytes() == tables
        for f in (f'{name}-TTT1-combat{suffix}.jmv', f'{name}-TTT1-tables{suffix}.jst'): (out / f).unlink(missing_ok=True)
        if same: return dict(shared=True)
    (out / f'{name}-TTT1-combat{suffix}.jmv').write_bytes(combat)
    (out / f'{name}-TTT1-tables{suffix}.jst').write_bytes(tables)
    print(f'combat: {report["records"]} records, {report["cancel_entries"]} cancels, '
          f'rules left out {report["omitted_rules"]}')
    if report['truncated_event_scripts']:
        print(f'WARNING: event scripts truncated at an unknown entry: {report["truncated_event_scripts"]}')
    if report['skipped_event_entries']:
        print(f'event scripts, backward entries left out (never played): {report["skipped_event_entries"]}')
    if report['defender_specific_cancel_rules']:
        print(f'laser reaction: {report["defender_specific_cancel_rules"]} rules of the Jacks, '
              f'{report["laser_reaction_moves"]} records of their own')
    return {k: report[k] for k in ('records', 'clips', 'cancel_entries', 'omitted_rules',
                                   'defender_specific_cancel_rules', 'laser_reaction_moves',
                                   'omitted_conditions', 'truncated_event_scripts', 'skipped_event_entries',
                                   'sound_indexes')}


def costumes(ram, keys, entry, records, limbs, out, name, work):
    """Costumes 2 and 3 (Kick, Start on the TTT1 select screen), slots logged
    by tools/ttt1_select_probe.lua: <Name>-TTT1-arcade-P2 / -P3. A -P<n> moves
    file only if the costume's skeleton changes the moves. A costume that does
    not convert is reported and left out, without stopping.
    null in the list: no costume at that rank (Tetsujin on Kick)."""
    slots = entry.get('costumes', [keys['slot']])
    for c in (2, 3):
        for e in ('3dm', 'relocs', 'tim', 'face', 'acc', 'hilt', 'stick'): (out / f'{name}-TTT1-arcade-P{c}.{e}').unlink(missing_ok=True)
        for f in (f'{name}-TTT1-combat-P{c}.jmv', f'{name}-TTT1-tables-P{c}.jst'): (out / f).unlink(missing_ok=True)
    report = {'1': dict(slot=slots[0])}
    for c, slot in enumerate(slots[1:], 2):
        if slot is None: continue                          # no costume: the game falls back on costume 1
        print(f'costume {c} (slot {slot}):')
        try:
            m = model(ram, slot, out, name, work / f'costume{c}', c)
        except ValueError as e:
            print(f'WARNING: costume {c} not converted, left out: {str(e).splitlines()[-1]}')
            for e in ('3dm', 'relocs', 'tim', 'face', 'acc', 'hilt', 'stick'): (out / f'{name}-TTT1-arcade-P{c}.{e}').unlink(missing_ok=True)
            report[str(c)] = dict(slot=slot, error=str(e))
            continue
        mv = moves(ram, keys, records, m['limbs'], out, name, f'-P{c}') if m['limbs'] != limbs else dict(shared=True)
        report[str(c)] = dict(slot=slot, model=m, moves=mv)
    return report


def voices(ram, keys, out, name):
    import voices as V
    data = ram.read_bytes()
    if not V.sound_table(data, keys['sound'])[1]:
        print('WARNING: no voice sample in its sound profile (Tetsujin): no voice pack')
        return dict(samples=0)
    r = V.build(data, keys['sound'], (TTT1 / 'sub.bin').read_bytes(),
                (TTT1 / 'c352.bin').read_bytes(), out, name)
    print(f'voices: {len(r["samples"])} samples, groups {r["group_counts"]}')
    return dict(samples=len(r['samples']), groups=r['group_counts'])


def sounds(ram, indexes, profile, out, name):
    import sfx
    # TTT1 (8011418x, 801148D0) answers a hit on a fighter of sound profile 18, 30 or 35
    # (Gun Jack, Jack-2, P.Jack) with a metallic clang instead of the limb's impact; T3 does so
    # for its ID 16 only. The Jacks' packs carry the clang (tekken3_ttt1_sfx.c).
    if profile in sfx.METAL_PROFILES: indexes = sorted(set(indexes) | set(sfx.METAL_HIT_SOUNDS))
    data = ram.read_bytes()
    announced = sfx.name_index(data, profile)
    # Without MAME: the driver's C352 writes, measured once (tools/data/
    # ttt1_sfx_registers.json), replayed over the local c352.bin. Empty
    # entries of the table have no sound (Tetsujin's name is a direct
    # request instead: sfx.NAME_RAW).
    table = sfx.table(data)
    need = {i for i in set(indexes) | {announced} if i in sfx.RAW or (0 < i < len(table) and table[i][0])}
    recorded = sfx.measured((TTT1 / 'c352.bin').read_bytes(), need)
    if announced in recorded:
        pcm, info = recorded[announced]
        recorded[sfx.NAME] = (pcm, dict(info, index=sfx.NAME, name_of_index=announced))
        indexes = list(indexes) + [sfx.NAME]
    r = sfx.build(indexes, recorded, out, name)
    print(f'non-voice sounds: {r["sounds"]} sounds ({r["bytes"]} B)' +
          (f', silent or missing {r["silent_or_missing"]}' if r['silent_or_missing'] else '') +
          (f', cut at the oracle step {r["truncated"]}' if r['truncated'] else ''))
    return {k: r[k] for k in ('sounds', 'bytes', 'silent_or_missing', 'truncated')}


def name_bitmap(label, out, name):
    import glyphs
    img, prov = glyphs.name_image(label)
    px = img.tobytes()
    (out / f'{name}-T3-name.4bpp').write_bytes(bytes(px[i] | px[i + 1] << 4 for i in range(0, len(px), 2)))
    img.point(lambda p: min(255, p * 17)).save(out / f'{name}-T3-name.png')
    (out / f'{name}-T3-label.txt').write_text(label + '\n')    # select-screen text, read by the runtime
    print(f'name: {label}, {img.width} px')
    return dict(label=label, width=img.width, glyphs=prov)


def hit_effect(key, entry, out, name, work):
    """The character's strong-hit effect, as TTT1 sends it to VRAM in a fight
    (sheet of archives 3 + 4, rebuilt from the ROM by rom_ram.effect_vram),
    converted into a Tekken 3 effect pack."""
    import hit_effect as H, rom_ram as R
    # Length of the effect in TTT1 (hit_frames: 22 for the Mishimas, 30 otherwise)
    vram, frames = R.effect_vram(TTT1, *R.character(key, entry)), entry.get('hit_frames', H.T3_FRAMES)
    pack = H.t3_pack(vram, 0, frames)
    (out / f'{name}-TTT1-hiteffect.tim').write_bytes(pack)
    H.preview(pack).save(work / 'strong-hit.png')
    print(f'strong-hit effect: {len(pack) // 576} images 32 x 32 (preview {(work / "strong-hit.png").relative_to(ROOT)})')
    return dict(frames=len(pack) // 576, bytes=len(pack), **hit_effect_64(vram, frames, out, name, work))


def hit_effect_64(vram, frames, out, name, work):
    """The same effect in 64 x 64, TTT1's size (F12, GH#112): the runtime
    draws it from upper VRAM, the 32 x 32 staying the fallback."""
    import hit_effect as H
    pack = H.hfx_pack(vram, 0, frames)
    (out / f'{name}-TTT1-hiteffect64.hfx').write_bytes(pack)
    H.hfx_preview(pack).save(work / 'strong-hit-64.png')
    print(f'strong-hit effect 64 x 64: {frames} images ({len(pack)} bytes)')
    return dict(bytes_64=len(pack))


def hit_effect_64_update(key, entry):
    """Update step hit-effect-64 (tools/ttt1_setup.py): the 64 x 64 pack of an
    already imported guest, from the ROM regions (without MAME)."""
    import rom_ram as R
    work = WORK / key
    import hit_effect as H
    return hit_effect_64(R.effect_vram(TTT1, *R.character(key, entry)), entry.get('hit_frames', H.T3_FRAMES),
                         work / 'guest', key.capitalize(), work)


def ui_ttt1(key, entry, out, name, work):
    """Interface taken from TTT1, read from the ROM: large loading portrait
    (rom_ram.portrait); grid tiles and loading icons cropped from that portrait
    where the TTT1 grid thumbnail shows (thumbnail: archive and file, logged
    on the MAME captures; enlarged thumbnail if the portrait is another
    render). Without a thumbnail of its own (tile shared with another: Angel,
    Alex; hidden tile: Tetsujin), the table's tile_box framing, otherwise the
    cropped head."""
    import ui_art, ui as U, rom_ram as R
    w, h, pixels, pal = R.portrait(TTT1, *R.character(key, entry))
    portrait = ui_art.rgba(pixels, w, h, pal)
    portrait.save(work / 'ttt1-portrait.png')
    thumb = None
    if entry.get('thumbnail'):
        w, h, pixels, pal = R.tim8(R.file(TTT1, *entry['thumbnail']))
        thumb = ui_art.rgba(pixels, w, h, pal, clear_zero=False).convert('RGB')
        thumb.save(work / 'ttt1-vignette-grille.png')
    else:
        (work / 'ttt1-vignette-grille.png').unlink(missing_ok=True)
    images, how = ui_art.t3_images(portrait, thumb, entry.get('tile_box'))
    print(f'grid tiles: {how}')
    pack, tims = U.pack(images)
    for (iname, *_), tim in zip(U.SPECS, tims):
        images[iname].save(out / f'{name}-T3-{iname}-source.png')
        (out / f'{name}-T3-{iname}.tim').write_bytes(tim)
    (out / f'{name}-T3-ui.jui').write_bytes(pack)
    print(f'interface: {len(pack)} B, portrait and tiles from the TTT1 ROM')
    # F28: HD grid tile (64 x 116, same framing) and HD large portrait (168 x 252, 15 bits),
    # drawn by the game above x1; no HD tile if the tile comes from the enlarged thumbnail.
    U.write_hd(images, ui_art.hd_tile(portrait, thumb, entry.get('tile_box'))[0], out, name)
    return dict(source='ttt1', bytes=len(pack), thumbnail=entry.get('thumbnail'))


def donor_moveset(entry, table, donor_key):
    """TTT1 moveset of a donor: that of a guest of the table, or of a Tekken 3
    native TTT1 also has (donor_movesets, Unknown)."""
    if donor_key in table and 'moveset' in table[donor_key]: return table[donor_key]['moveset']
    return entry['donor_movesets'][donor_key]


# A donor that is also a guest: its moves files, already converted for it,
# equal the conversion on the host (the ROM, verified at install, is the same
# for everyone), except for the pairs in REUSE, which
# tools/ttt1_setup.py --check-donor-reuse keeps up to date. A list from another
# import version: everything is converted.
REUSE = ROOT / 'tools/data/ttt1_donor_reuse.json'
REUSED = ('combat.jmv', 'tables.jst', 'idle.poses')


def write_donors(key, entry, table):
    """<Name>-TTT1-donors.txt, the list the runtime reads: the donors whose combat is
    imported, each with its TTT1 moveset. "switch button": switch with L1 in a fight
    (Unknown), otherwise a draw at each round (Tetsujin). Returns those donors."""
    out, name = WORK / key / 'guest', key.capitalize()
    ready = [d for d in entry['donors'] if (out / f'{name}@{d.capitalize()}-TTT1-combat.jmv').is_file()]
    mode = 'switch button\n' if entry.get('donor_switch') == 'button' else ''
    (out / f'{name}-TTT1-donors.txt').write_text(mode + ''.join(f'{d.capitalize()} {donor_moveset(entry, table, d)}\n' for d in ready))
    return ready


def reusable(key, donor_key):
    """The sounds of guest donor_key's moveset if its moves files serve as they
    are for key@donor_key; None: convert."""
    import ttt1_import_version as V
    rules, report = json.loads(REUSE.read_text()), WORK / donor_key / 'import-report.json'
    if rules['import_version'] != V.TTT1_IMPORT_VERSION or donor_key in rules['convert'].get(key, []) \
            or not report.is_file(): return None
    report = json.loads(report.read_text())               # written last: the guest is complete
    if report.get('import_version') != V.TTT1_IMPORT_VERSION: return None
    return report['moves']['sound_indexes']


def donor(key, entry, table, donor_key, witness, own, convert_all=False):
    """Tetsujin with a donor's moveset: TTT1 draws it at random (0x801293F0) at
    selection, at each round and at each tag entry. The select capture forces
    the draw (tools/ttt1_select_probe.lua, TTT1_MOVESET): the game itself loads
    that moveset on Tetsujin, whose body (code 15) stays the one the move rules
    see. Output: <Name>@<Donor>-TTT1-combat.jmv, -tables.jst, -idle.poses and
    -sfx.jus next to Tetsujin's files."""
    import convert
    from fmt import load
    moveset = donor_moveset(entry, table, donor_key)
    work = WORK / key; out = work / 'guest'
    name = f'{key.capitalize()}@{donor_key.capitalize()}'
    sound_indexes = None if convert_all else reusable(key, donor_key)
    if sound_indexes is not None:
        print(f'\n{name} (moveset {moveset}): moves reused from {donor_key}/guest')
        for e in REUSED:
            shutil.copyfile(WORK / donor_key / 'guest' / f'{donor_key.capitalize()}-TTT1-{e}', out / f'{name}-TTT1-{e}')
        # The sounds follow the host's body. Sound table and profiles: the same
        # in every select capture, the host's is enough.
        keys = check_keys(own, key, entry)
        return dict(donor=donor_key, reused=True, sounds=sounds(own, sound_indexes, keys['sound'], out, name))
    print(f'\n{name} (moveset {moveset}):')
    ram = capture_select(f'{key}@{donor_key}', dict(entry, force_moveset=moveset))
    keys = check_keys(ram, key, dict(entry, moveset=moveset))
    convert.convert(load(work / 'ttt1.3dm'))            # model placement, read by limb_map
    limbs = convert.limb_map(load(work / 'ttt1.3dm'))
    report = dict(donor=donor_key, keys=keys)
    report['motion'] = motion(ram, witness, out, name, work / f'@{donor_key}')
    records = report['motion'].pop('manifest')['records']
    report['moves'] = moves(ram, keys, records, limbs, out, name)
    # The announced name is the body's (the guest's sound profile), whatever the donor.
    report['sounds'] = sounds(ram, report['moves']['sound_indexes'], keys['sound'], out, name)
    (work / f'@{donor_key}' / 'import-report.json').write_text(json.dumps(report, indent=2, default=str) + '\n')
    return report


def native(key, entry):
    """Tekken 3 native on its TTT1 moveset when Unknown does not take it (Kuma,
    Ogre, Gun Jack, True Ogre: cancel rule, tools/data/ttt1_characters.json,
    natives). Capture of the TTT1 native itself at its index (force_index, like
    Unknown): moveset and body are its own. Output
    workspace/ttt1-import/natives/<key>/<Name>-TTT1-combat.jmv, -tables.jst,
    -idle.poses and -sfx.jus, which tools/ttt1_stage_roster.py stages (natives.txt)."""
    import convert
    from fmt import load
    work = WORK / 'natives' / key; work.mkdir(parents=True, exist_ok=True)
    name = key.capitalize()
    print(f'\n{entry["label"]} (native, index {entry["force_index"]}):')
    # True Ogre: the TTT1 select screen cannot show him (broken model, empty
    # keys); he has Ogre's moveset (14) and his own body and sound (record of
    # index 20): Ogre's capture, his own keys.
    own = {k: entry[k] for k in ('body', 'sound') if 'capture' in entry and k in entry}
    ram = capture_select(entry.get('capture', key), entry)
    witness = capture_select('xiaoyu', dict(path=''))
    keys = dict(check_keys(ram, key, {k: v for k, v in entry.items() if k not in own}), **own)
    print(f'{entry["label"]}: {keys}')
    # Limb placement read from the native's TTT1 model (the hit rules), as
    # for a donor from Unknown's.
    bank, d = (TTT1 / 'bankedroms.bin').read_bytes(), ram.read_bytes()
    mo, mn = struct.unpack_from('<II', d, DIRECTORY + entries(keys['slot'])[1] * 8)
    (work / 'ttt1.3dm').write_bytes(bank[mo:mo + mn])
    convert.convert(load(work / 'ttt1.3dm'))
    limbs = convert.limb_map(load(work / 'ttt1.3dm'))
    # The native plays on its Tekken 3 model: its own accessory limbs
    # (Ogre 19 = left hand, True Ogre 19 = end of the arm, 23 = tip of the
    # horns, B106).
    limbs.update({int(k): v for k, v in entry.get('limbs', {}).items()})
    report = dict(native=key, label=entry['label'], keys=keys)
    report['motion'] = motion(ram, witness, work, name, work / 'motion')
    records = report['motion'].pop('manifest')['records']
    report['moves'] = moves(ram, keys, records, limbs, work, name)
    report['sounds'] = sounds(ram, report['moves']['sound_indexes'], keys['sound'], work, name)
    (work / 'import-report.json').write_text(json.dumps(report, indent=2, default=str) + '\n')
    print(f'\nnative ready: {work.relative_to(ROOT)}; game catalogue: python3 tools/ttt1_stage_roster.py')
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('character')
    ap.add_argument('--ttt1', type=Path, help='your non-merged tektagt.zip (World TEG2/VER.C1, US TEG3/VER.C1 or VER.B, Japan TEG1/VER.C1)')
    ap.add_argument('--moveset', action='append', metavar='DONOR',
                    help='character with a randomly drawn moveset (Tetsujin): import this donor moveset '
                         '(repeatable; all = every donor of the table)')
    ap.add_argument('--convert', action='store_true',
                    help='with --moveset: convert even a donor already imported as a guest')
    ap.add_argument('--spirit', action='store_true',
                    help="only the character's spirit (Unknown's wolf, spirit key of the table)")
    a = ap.parse_args()
    data = json.loads(TABLE.read_text())
    table, key = data['characters'], a.character.lower()
    if key in data.get('natives', {}):                 # native that is not one of Unknown's donors (Kuma, Ogre...)
        sources(a)
        native(key, data['natives'][key])
        return
    if key not in table: raise SystemExit(f'{key} unknown; choose from: {", ".join(table)}')
    entry = table[key]
    if ('path' not in entry and 'force_index' not in entry) or 'asset' not in entry:
        raise SystemExit(f'{key}: path or keys not verified ({entry.get("unverified", "")})')
    name = key.capitalize()
    sources(a)
    work = WORK / key; out = work / 'guest'
    out.mkdir(parents=True, exist_ok=True)
    if a.moveset:
        donors = entry.get('donors')
        if not donors: raise SystemExit(f'{key} has a fixed moveset: --moveset does not apply')
        wanted = donors if 'all' in a.moveset else a.moveset
        unknown = [d for d in wanted if d not in donors]
        if unknown: raise SystemExit(f'{", ".join(unknown)}: not a donor of {key}; choose from: {", ".join(donors)}')
        if not (work / 'ttt1.3dm').is_file(): raise SystemExit(f'import {key} itself first')
        witness = capture_select('xiaoyu', dict(path=''))
        # The witness is Xiaoyu: her own moveset as a donor (Unknown) would
        # leave nothing apart from it. Take the guest's own capture instead.
        own = capture_select(key, entry)
        for d in wanted:
            same = donor_moveset(entry, table, d) == struct.unpack_from('<H', witness.read_bytes(), KEYS + 0x10)[0]
            donor(key, entry, table, d, own if same else witness, own, a.convert)
        write_donors(key, entry, table)
        print(f'\ndonors ready: {", ".join(wanted)}; game catalogue: python3 tools/ttt1_stage_roster.py')
        return

    ram = capture_select(key, entry)
    if a.spirit:
        if 'spirit' not in entry: raise SystemExit(f'{key} has no spirit (spirit key of the table)')
        spirit(ram, entry['spirit'], out, name, work)
        return
    witness = capture_select('xiaoyu', dict(path=''))
    keys = check_keys(ram, key, entry)
    print(f'{entry["label"]}: {keys}')

    import ttt1_import_version as V
    report = dict(character=key, label=entry['label'], keys=keys, import_version=V.TTT1_IMPORT_VERSION)
    report['model'] = model(ram, keys['slot'], out, name, work)   # 0x29EF16, costume included (Angel 67)
    report['motion'] = motion(ram, witness, out, name, work)
    records = report['motion'].pop('manifest')['records']
    report['moves'] = moves(ram, keys, records, report['model']['limbs'], out, name)
    report['costumes'] = costumes(ram, keys, entry, records, report['model']['limbs'], out, name, work)
    if 'spirit' in entry: report['spirit'] = spirit(ram, entry['spirit'], out, name, work)
    report['voices'] = voices(ram, keys, out, name)
    report['sounds'] = sounds(ram, report['moves']['sound_indexes'], keys['sound'], out, name)
    report['name'] = name_bitmap(entry['label'], out, name)
    report['ui'] = ui_ttt1(key, entry, out, name, work)
    report['hit_effect'] = hit_effect(key, entry, out, name, work)
    (work / 'import-report.json').write_text(json.dumps(report, indent=2, default=str) + '\n')
    print(f'\nguest ready: {out.relative_to(ROOT)}')
    print(f'game catalogue: python3 tools/ttt1_stage_roster.py; on its own: '
          f'TEKKEN3_GUEST={key} TEKKEN3_TTT1_ASSETS={out.relative_to(ROOT)}')


if __name__ == '__main__':
    main()
