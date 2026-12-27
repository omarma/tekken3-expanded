#!/usr/bin/env python3
"""Dark Resurrection movesets for the natives, read from the player's own ISO.

    python tools/dr_setup.py --iso "C:\\...\\Tekken Dark Resurrection.iso" [--roster DIR] [--force] [--ttt1 tektagt.zip]

Like the TTT1 install without MAME: the player's copy of
Tekken: Dark Resurrection (PSP, ULUS10139) is read directly, no PPSSPP, no
BIOS; each file read from it is checked against the SHA-1 of
tools/psp/data/dr_iso_files.json (a different or damaged dump stops here).
Needs the TTT1 import done first: a native's DR pack starts from its TTT1
pack. For each native of
tools/dr_import_version.py NATIVES: the animation fit on its identical moves
(tools/psp/dr_convert.py calibrate), its pack by the second chain (tools/psp/dr_v2/build.py, second_chain():
DR's graph on a TTT1 base, DR's move cameras, its balance layer for the DR BALANCE option), its line
"<ID> <key> <moveset> dr" in natives.txt, and its DR body when its model is
released (--ttt1: the tektagt.zip the DR model chain reads when its TTT1 study is not made yet,
ttt1_zip_needed). Then the DR page's screen images (-ui.jui, -name.4bpp, -label.txt,
every character's: the ones not released show as locked cells), the DR
characters of tools/dr_import_version.py CHARACTERS (their <Radical>-DR-*
packs, character()), then their catalogue dr-characters.txt
(tools/dr_catalog.py: the complete packs, and the others locked, written
after every other file), then the stamp dr-import-version.txt. What is made
comes from dr/released.txt; each character's own data from its folder
dr/<key>/ (tools/dr_profile.py).
The natives' movesets, the screen images and each DR character run side by side, each in a process of
its own (--jobs, one per core by default; install() jobs), then the natives' lines, the catalogue and the
stamp: the same files as one after the other, in the time of the longest part.
The catalogue and the stamp are removed first: an import cut short is redone.
Up to date (same stamp, nothing missing): nothing is done unless --force. An import that left a moveset or
a character out (dr_catalog.missing) is made again.

Needs numpy. DR's pose (tools/psp/dr_pose_fit.py) is computed to the bit as the PSP does, sines
included (tools/psp/vfpu_exact.py: no PPSSPP needed, B258). The launcher's setup calls it after
the TTT1 import when the player gives the DR ISO (launcher/setup_backend.py).
Nothing from the game is written outside the catalogue and workspace/dr-convert.
"""
import argparse, os, shutil, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tools/psp'), str(ROOT / 'tools/t5'), str(ROOT / 'tools/ttt1')]
import dr_import_version as V
import dr_catalog as C
import dr_profile as P
# Per character, from its profiles (dr/<key>/moveset/profile.py and model/profile.py, section DR_SETUP):
# the wiki's moves the pack leaves out (words of their row's title);
LEFT_OUT = {}
# a DR character's COMMAND LIST given row by row (titles of the wiki's rows, in order; tools/ttt1/movelist.py);
MOVELIST = {}
# the same, written with Tekken 3's word tiles and its numbered chain throws;
MOVELIST_WORDS = {}
# a DR character's TTT1 sound bank its DR move sounds start from;
SFX_BASE = {}
# a DR character's model: (costume, TTT1 slot its face mask's eyes are measured on), rebuilt from the discs
# by the DR model chain (tools/psp/dr_model_install.py);
MODEL = {}
# a native's DR body: its file of tools/psp/characters/ (tools/psp/convert_model.py).
NATIVE_BODY = {}
P.fill('dr_setup', globals())


def place(roster, source, name):
    """A copy of a roster file under a new name; the roster is often hard links:
    the target is removed first, never written through."""
    target = roster / name
    target.unlink(missing_ok=True)
    shutil.copyfile(roster / source, target)


def released(key, part):
    return part in V.RELEASE.get(key, ())


def disc_problem(iso):
    """Why this ISO cannot be used for the DR movesets, or None (the launcher asks before starting)."""
    if not Path(iso).is_file(): return 'It is no longer there (moved, renamed or deleted).'
    import dr_iso
    try:
        dr_iso.Disc(Path(iso)).raw(dr_iso.COMMON_ANIM)       # checked against the file table's SHA-1
    except (Exception, SystemExit):                          # dr_iso stops with SystemExit on a wrong image
        return 'It is not Tekken: Dark Resurrection USA (ULUS-10139) for PSP, or the image is incomplete or damaged.'
    return None


def natives_line(roster, key):
    path = roster / 'natives.txt'
    lines = path.read_text().splitlines() if path.is_file() else []
    ttt1 = next((l.split() for l in lines if len(l.split()) >= 3 and l.split()[1] == key
                 and (len(l.split()) == 3 or l.split()[3] == 'ttt1')), None)
    if not ttt1: raise SystemExit(f'{key}: no TTT1 moveset in {path} (run the TTT1 import first)')
    line = f'{ttt1[0]} {key} {ttt1[2]} dr'
    lines = [l for l in lines if not (len(l.split()) == 4 and l.split()[1] == key and l.split()[3] == 'dr')] + [line]
    path.write_text('\n'.join(lines) + '\n')


# Files of the first chain's packs (tools/psp/dr_pack.py) that name the pack's records by their number: on a
# pack of the second chain they point at other moves (its record 470 is not the first chain's 470), so they are
# removed where an older import left them. The second chain's air cards, in its -tables.jst, replace -air.txt and
# -airpush.txt; its base plays TTT1's ground game, which replaces -ground.txt; it writes -hands.bin on its own
# records for a model with DR's hands; -combos.bin is written again below from combos.json, measured on its records.
FIRST_CHAIN_ONLY = ('air.txt', 'airpush.txt', 'ground.txt', 'hands.bin', 'combos.bin')


def second_chain(roster, key, radical):
    """A DR moveset's pack by the second chain (tools/psp/dr_v2/build.py full): DR's graph on its TTT1 base,
    with <Radical>-DR-combat.jmv, -tables.jst, -idle.poses, -sfx.jus, -voices.juv, -reach.txt, -camera.txt, -win-camera.txt,
    -hiteffect64.hfx, -hands.bin (a model with DR's hands), -hands-P1.bin to -P4.bin (DR's fingers on a TTT1 model) and -balance.txt (the balance layer the DR BALANCE
    option applies). Built in a process of
    its own (its modules' names, build, pack, sounds, are common ones that other DR tools use too) into
    workspace/dr-convert/v2/<key>, with its coverage report, then its <Radical>-DR-* files moved into the roster:
    a roster of hard links is never written through."""
    import subprocess, dr_convert, dr_iso
    stage = dr_convert.WORK / 'v2' / key
    if stage.is_dir():
        for f in stage.iterdir():
            if f.is_file(): f.unlink()
    stage.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, DR_ISO=str(dr_iso.ISO), PYTHONUTF8='1')
    sys.stdout.flush()
    done = subprocess.run([sys.executable, '-X', 'utf8', str(ROOT / 'tools/psp/dr_v2/build.py'), key, '--out', str(stage),
                           '--catalogue', str(roster)], cwd=ROOT, env=env)
    if done.returncode: raise SystemExit(f'{key}: the pack was not built (exit {done.returncode})')
    made = sorted(stage.glob(f'{radical}-DR-*'))
    if not any(f.name == f'{radical}-DR-combat.jmv' for f in made): raise SystemExit(f'{key}: no {radical}-DR-combat.jmv')
    for f in made: os.replace(f, roster / f.name)
    return [f.name for f in made]


def moveset(roster, key, calibrated=False):
    """A DR moveset into the roster, a native's (V.NATIVES) or a DR character's (from its
    <Radical>-TTT1-* pack): the animation fit on its
    identical moves (tools/psp/dr_convert.py calibrate), its pack by the second chain (second_chain: <Radical>-DR-
    combat.jmv, -tables.jst, -idle.poses, -sfx.jus, -voices.juv, -reach.txt, DR's move cameras -camera.txt from
    dr/<key>/moveset/camera.json, -hiteffect64.hfx, the balance layer -balance.txt), its COMMAND LIST
    (-movelist.bin, from dr/<key>/moveset/movelist.wiki), its COMBO TRAINING (-combos.bin, from
    dr/<key>/moveset/combos.json); the first chain's files that name its records removed (FIRST_CHAIN_ONLY). Returns the files of the pack.
    calibrated: the fit was made by this import already (its model chain ran the same calibration on the same
    catalogue: workspace/dr-convert/calibration-<key>.json, the same bytes), not made twice."""
    import dr_convert
    radical = P.radical(key)                      # not dr_convert.fighter()'s, the TTT1 pack its sheet compares with
    if calibrated and (dr_convert.WORK / f'calibration-{key}.json').is_file():
        print(f'{key}: the animations fitted by its model chain', flush=True)
    else:
        print(f'{key}: fitting the animations on the identical moves', flush=True)
        dr_convert.calibrate(key, pack_dir=roster)
    print(f'{key}: building the pack', flush=True)
    for name in FIRST_CHAIN_ONLY: (roster / f'{radical}-DR-{name}').unlink(missing_ok=True)
    report = second_chain(roster, key, radical)
    # Its COMMAND LIST: the Tekken wiki's DR page (dr/<key>/moveset/movelist.wiki), the links of
    # its commands kept as their text (qcb is a link to the sway there).
    wiki = P.moveset_file(key, 'movelist.wiki')
    if wiki.is_file():
        sys.path.insert(0, str(ROOT / 'tools/ttt1'))
        import movelist, re
        text = re.sub(r'\[\[(?:[^|\]]*\|)?([^\]]*)\]\]', r'\1', wiki.read_text(encoding='utf-8'))
        text = '\n|-'.join(row for row in text.split('\n|-')
                           if not any(re.search(rf'^!.*{w}', row, re.M) for w in LEFT_OUT.get(key, ())))
        data, total, _ = movelist.build(f'dr-{key}', text, pick=MOVELIST.get(key), words=bool(MOVELIST_WORDS.get(key)))
        (roster / f'{radical}-DR-movelist.bin').write_bytes(data)
        print(f'{key}: COMMAND LIST of {data[0]} moves', flush=True)
    # Its COMBO TRAINING (Practice): the wiki's 10 hit combos, their timing and the records they play measured in
    # game on this chain's pack (tools/ttt1/combos.py probe dr-<key>, results in dr/<key>/moveset/combos.json).
    if P.moveset_file(key, 'combos.json').is_file():
        sys.path.insert(0, str(ROOT / 'tools/ttt1'))
        import combos
        data, count = combos.pack(f'dr-{key}')
        (roster / f'{radical}-DR-combos.bin').write_bytes(data)
        print(f'{key}: COMBO TRAINING of {count} combos', flush=True)
    return report


def ttt1_roms(roster):
    """The TTT1 import's ROM folder, beside the catalogue it made (workspace/ttt1-import)."""
    try: import convert_model                     # published with the first native DR body released
    except ImportError: raise SystemExit('no tools/psp/convert_model.py: no native DR body in this checkout')
    beside = Path(roster).parent / 'ttt1'
    return beside if (beside / 'bankedroms.bin').is_file() else convert_model.TTT1_FOLDER


def native_body(roster, key):
    """A native's DR body (<Radical>-DR-arcade-P*, its file of tools/psp/characters/), beside its DR pack."""
    try: import convert_model                     # published with the first native DR body released
    except ImportError: raise SystemExit('no tools/psp/convert_model.py: no native DR body in this checkout')
    import dr_iso                                 # the player's ISO: the chain's tools run apart, without DR_ISO
    convert_model.model(roster, iso=dr_iso.ISO, character=NATIVE_BODY[key], ttt1=ttt1_roms(roster))


def natives(roster):
    """After the natives' DR moveset packs (parts of install(), moveset()): each native's line in natives.txt,
    in the order of V.NATIVES, then its DR body when its model is released (NATIVE_BODY), here, after the
    lines, as before the parts ran apart. A body that fails leaves the native on its DR moves in its own model."""
    for key in V.NATIVES: natives_line(roster, key)
    for key in V.NATIVES:
        if key in NATIVE_BODY and released(key, 'model'):
            print(f'{key}: DR model', flush=True)
            try: native_body(roster, key)
            except (Exception, SystemExit) as error: print(f'{key}: DR model left out: {error!r}', flush=True)


def engine(roster, key):
    """<Radical>-DR-engine.txt, what the game reads of a DR character beside its pack, from
    dr/<key>/moveset/engine.json: "tint RRGGBB" (its loading screen), "force <four keys>" (its Tekken Force
    bosses), "hidden_boss" (it may replace the stage 9 boss), "push <radius>" (how far its elbows keep the
    opponent, for a guard longer than the stock ones), "bodies <percent>" (the size of both fighters' body separation
    spheres in its fights: DR's are 120 of the stock ones), "mokujin never" or "mokujin shares <key>"
    (Mokujin's DR draw: never its moves, or one share with that native's), per beam type of its lasers
    "beam <type> <shown> <start> <sound> <n> <n lengths> <n elevations> [<n turns>]" (src/tekken3_ttt1_combat.c;
    the turns from the facing, "az", for a beam that sweeps sideways), and
    "dodge <type>" for a beam the CPU side-steps."""
    source = P.moveset_file(key, 'engine.json')
    out = roster / f'{P.radical(key)}-DR-engine.txt'
    out.unlink(missing_ok=True)
    if not source.is_file(): return
    import json
    e = json.loads(source.read_text(encoding='utf-8'))
    text = []
    if 'tint' in e: text.append(f"tint {e['tint']}")
    if 'force' in e: text.append('force ' + ' '.join(e['force']))
    if e.get('hidden_boss'): text.append('hidden_boss')
    if 'push' in e: text.append(f"push {e['push']}")
    if 'bodies' in e: text.append(f"bodies {e['bodies']}")
    if 'mokujin' in e: text.append(f"mokujin {e['mokujin']}")
    for b in e.get('beams', ()):
        text.append(' '.join(map(str, ('beam', b['type'], b['shown'], b['start'], b['sound'], len(b['len']),
                                       *b['len'], *b['elev'], *b.get('az', ())))))
        if b.get('dodge'): text.append(f"dodge {b['type']}")
    out.write_text('\n'.join(text) + '\n', encoding='utf-8', newline='\n')


class ModelFailed(Exception):
    """A DR character's model chain stopped (tools/psp/dr_model_install.py), tektagt.zip found or not needed."""


def cause(error):
    """Why a DR character is left out, a word for the setup: 'tektagt.zip' (its model needs the zip and none
    is there), 'model' (its model chain stopped), 'pack' (the rest of its pack, from the ISO)."""
    if type(error).__name__ == 'NoTTT1Zip': return 'tektagt.zip'
    return 'model' if isinstance(error, ModelFailed) else 'pack'


def models():
    """The DR characters whose model this import builds (MODEL, released)."""
    return [k for k in V.CHARACTERS if k in MODEL and released(k, 'model')]


def ttt1_zip_needed(roster):
    """The DR characters whose model reads tektagt.zip at this import: models() when the DR model chain's
    TTT1 study is not in its work folder yet (a first DR import, or workspace/ deleted), else none."""
    keys = models()
    if not keys: return []
    try: import dr_model_install
    except ImportError: return []
    return keys if dr_model_install.needs_ttt1_zip(roster) else []


def character(roster, key, ttt1=None):
    """A DR character's <Radical>-DR-* pack (tools/dr_catalog.py PACK): its model when released (MODEL),
    its DR moveset, its voices, laser sound and name, its strong-hit lightning and laser images
    (tools/psp/dr_hitspark.py) from the ISO, and its engine data. ttt1: tektagt.zip for its model."""
    import dr_hitspark
    radical = P.radical(key)
    calibrated = False
    if key in MODEL and released(key, 'model'):
        import dr_model_install
        costume, eyes = MODEL[key]
        print(f'{key}: model {costume} (the DR model chain)', flush=True)
        chain = dr_model_install.Chain(costume, roster, eyes_from=eyes, ttt1=ttt1)
        try: chain.install(radical)
        except dr_model_install.NoTTT1Zip: raise
        except (Exception, SystemExit) as error: raise ModelFailed(f'{key} model: {error}') from error
        calibrated = chain.calibrated
    # Its lightning in 32 x 32 (-hiteffect.tim) and its laser's images, before the pack: the pack's own
    # -hiteffect64.hfx (DR's images as they are) replaces the one written here beside the .tim.
    if key in dr_hitspark.EFFECT:
        print(f'{key}: strong-hit lightning and laser', flush=True)
        dr_hitspark.build(key, radical, roster)
    if key in dr_hitspark.LASER: dr_hitspark.build_laser(key, radical, roster)
    # Its voices, laser sound and name come with the pack (the second chain's sounds, from its voices.json).
    moveset(roster, key, calibrated)
    engine(roster, key)


def interface(roster):
    """The screen images of every DR character, made or not: portrait, tiles, name plate and label.
    A character still needs the rest of its pack to be listed. Their maker is published with the first
    DR character released: none without it."""
    try: import dr_ui
    except ImportError: return []
    print('Screen images of the DR characters', flush=True)
    keys = dr_ui.write(roster)
    print(f'DR screen images: {", ".join(keys) or "none"}', flush=True)
    return keys


def parts():
    """The parts of the import that read and write nothing of one another, (kind, key): each native's DR moveset
    pack, the DR page's screen images (only with DR characters to make), each DR character's pack, in the order
    they run one after the other."""
    return ([('native', k) for k in V.NATIVES] + ([('screens', '')] if V.CHARACTERS else [])
            + [('character', k) for k in V.CHARACTERS])


SHARED_FAILED = 3       # the status of the 'models' part when it has already named the characters left out


def shared_models(roster, ttt1=None):
    """What the DR model chains share in their work folder (tools/psp/dr_model_install.py Chain.common), made once.
    A failure leaves out every character with a model, named with its cause as part() does; the import's status is
    then SHARED_FAILED, and apart() starts none of them."""
    import dr_model_install
    costume, eyes = MODEL[models()[0]]
    try: dr_model_install.Chain(costume, roster, eyes_from=eyes, ttt1=ttt1).common()
    except (Exception, SystemExit) as error:
        if not isinstance(error, dr_model_install.NoTTT1Zip): error = ModelFailed(f'what the DR models share: {error}')
        for key in models(): print(f'{key} left out [{cause(error)}]: {error!r}', flush=True)
        raise SystemExit(SHARED_FAILED)


def part(roster, kind, key, ttt1=None):
    """One part (parts()). One character failing leaves it out, not the others nor the natives' movesets: its
    line names the cause, which the setup reads in its log (launcher/setup_backend.py dr_causes). A native's
    moveset or the screen images failing stops the import, as it always has."""
    if kind == 'native': moveset(roster, key)
    elif kind == 'screens': interface(roster)
    elif kind == 'models': shared_models(roster, ttt1)
    else:
        print(f'{key}: building the pack', flush=True)
        try: character(roster, key, ttt1)
        except (Exception, SystemExit) as error: print(f'{key} left out [{cause(error)}]: {error!r}', flush=True)


def part_args(roster, ttt1=None):
    """dr_setup.py's arguments for its parts run apart (main --part): the ISO as this process found it."""
    import dr_iso
    return ['--iso', dr_iso.ISO, '--roster', roster, *(['--ttt1', ttt1] if ttt1 else [])]


def apart(roster, work, jobs, ttt1=None):
    """The parts in processes of their own, `jobs` at a time: each one's lines written here as a block when it
    ends. The DR import is a single thread of Python (numpy's threads gained nothing, 2026-12-05): its parts
    side by side take the time of the longest, Devil Jin's model chain then his pack, instead of their sum
    (the setup's DR step 457 -> 299 s on a 16-core PC with Devil Jin's fit made once, 2026-12-05; the same
    bytes). One thread of numpy each, not one per core each.
    Two model chains or more write the same work folder: what they share is a part of its own ('models'), made first,
    and the characters with a model wait for it."""
    import subprocess, tempfile, time
    env = dict(os.environ, PYTHONUTF8='1', OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
    common = [sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), *map(str, part_args(roster, ttt1))]
    # The longest first (a DR character's model chain), for fewer processes than parts.
    waiting, running, failed = sorted(work, key=lambda p: p[0] != 'character'), {}, []
    total, done = len(waiting), 0
    built = {('character', k) for k in models()} & set(waiting)
    shared = ('models', '')
    if len(built) > 1: waiting.insert(0, shared)
    else: built = set()
    while waiting or running:
        while len(running) < jobs:
            hold = shared in waiting or shared in running
            ready = next((p for p in waiting if not (hold and p in built)), None)
            if ready is None: break
            waiting.remove(ready)
            kind, key = ready
            out = tempfile.TemporaryFile()
            running[(kind, key)] = (subprocess.Popen([*common, '--part', f'{kind}:{key}'], cwd=ROOT, env=env,
                                                     stdout=out, stderr=subprocess.STDOUT), out)
        time.sleep(0.2)
        for (kind, key), (proc, out) in list(running.items()):
            if proc.poll() is None: continue
            del running[(kind, key)]
            out.seek(0); sys.stdout.write(out.read().decode('utf-8', 'replace')); sys.stdout.flush(); out.close()
            if (kind, key) != shared:
                done += 1; print(f'[{done}/{total}] {key or kind}', flush=True)     # the setup shows it as its progress
            if proc.returncode == 0: continue
            if (kind, key) == shared:
                # Their chains would stop on the same work, or make it together again: none is started.
                waiting = [p for p in waiting if p not in built]
                if proc.returncode != SHARED_FAILED:
                    for k in models(): print(f'{k} left out [model]: what the DR models share stopped (exit {proc.returncode})', flush=True)
                continue
            # A character's part catches its own failures: this one stopped before (killed, out of memory).
            if kind == 'character': print(f'{key} left out [pack]: its part stopped (exit {proc.returncode})', flush=True)
            else: failed.append(f'{kind} {key}'.strip())
    if failed: raise SystemExit(f'DR import stopped: {", ".join(failed)} failed (above)')


def install(roster, ttt1=None, jobs=1):
    """Everything after the ISO check: no catalogue nor stamp while the files are written, the parts (the
    natives' movesets, the DR characters' screen images and packs: parts()), then the natives' lines, the
    catalogue and the stamp. ttt1: tektagt.zip for the DR models (ttt1_zip_needed). jobs: parts at a time,
    each in a process of its own (apart); 1 runs them here one after the other."""
    C.remove(roster)
    (roster / V.STAMP).unlink(missing_ok=True)
    work = parts()
    if jobs > 1 and len(work) > 1: apart(roster, work, jobs, ttt1)
    else:
        for kind, key in work: part(roster, kind, key, ttt1)
    natives(roster)
    # Last: the catalogue names only complete packs, then the stamp.
    keys = C.write(roster)
    V.write_stamp(roster)
    print(f'DR movesets {", ".join(V.NATIVES) or "none"} written to {roster} (version {V.DR_IMPORT_VERSION})')
    print(f'DR characters: {", ".join(keys) or "none"}')
    gone = C.missing(roster)
    if gone: print(f'DR import partial, missing: {", ".join(gone)}')
    return keys


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--iso', type=Path, required=True)
    ap.add_argument('--roster', type=Path, default=ROOT / 'workspace/ttt1-import/roster')
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--ttt1', type=Path, help="tektagt.zip, for the DR characters' models (else the TTT1 import's source.json)")
    ap.add_argument('--jobs', type=int, default=os.cpu_count() or 1,
                    help='parts of the import at a time, each in a process of its own (default: one per core; 1: one after the other)')
    ap.add_argument('--part', help=argparse.SUPPRESS)       # kind:key, one part run apart (apart())
    a = ap.parse_args()
    roster = a.roster.resolve()
    if a.part:
        # One part, for the import that started it (apart): its ISO already checked, its catalogue and stamp
        # its own to write once every part is done.
        import dr_iso
        dr_iso.ISO = a.iso.resolve()
        kind, key = a.part.split(':', 1)
        part(roster, kind, key, a.ttt1.resolve() if a.ttt1 else None)
        return
    if not (roster / 'natives.txt').is_file() or not C.ttt1_ready(roster):
        raise SystemExit(f'{roster}: no TTT1 catalogue (run the TTT1 import first)')
    if V.read_stamp(roster) == V.DR_IMPORT_VERSION and not a.force:
        gone = C.missing(roster)
        if not gone:
            print(f'DR movesets up to date (version {V.DR_IMPORT_VERSION})'); return
        print(f'DR import made again, left out last time: {", ".join(gone)}')
    if not a.iso.is_file(): raise SystemExit(f'{a.iso}: no such ISO')
    import dr_iso
    dr_iso.ISO = a.iso.resolve()
    dr_iso.Disc(dr_iso.ISO).raw(dr_iso.COMMON_ANIM)          # checked against the file table's SHA-1
    install(roster, a.ttt1.resolve() if a.ttt1 else None, jobs=max(1, min(a.jobs, len(parts()))))


if __name__ == '__main__':
    main()
