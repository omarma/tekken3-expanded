#!/usr/bin/env python3
"""A DR fighter's model rebuilt from the player's discs by the DR model chain, into a TTT1 catalogue.

    python tools/psp/dr_model_install.py "Devil Jin c0" DevilJin <roster> [--eyes-from 88] [--work DIR] [--ttt1 tektagt.zip]

The DR model chain, run in the order its inputs ask for, every step a
process of its own (the TTT1 study and the DR study both have a module named corpus):

  1. the TTT1 study's extraction and measures, from tektagt.zip (tools/ttt1/study/corpus.py, measure.py);
  2. the fighter's calibration (tools/psp/dr_convert.py calibrate, from its moveset sheet and the TTT1 pack of
     the catalogue), its build frames and bench poses (tools/psp/modelbench/poses.py frames, select);
  3. the build targets (tools/psp/study/physique.py measure, equivalents) and the skeleton sheet
     (tools/psp/dr_skeleton.py);
  4. the TTT1 face mask the head is built on (tools/psp/dr_body/mask_donor.py), the wings and hanging things
     (tools/psp/dr_wings/pack.py), the hands (tools/psp/dr_hands/pack.py);
  5. the body built and painted (tools/psp/dr_paint/part.py): .3dm, .tim, .relocs, .acc, .semi, .face, .beam ;
  6. for a fighter whose recipe asks for it, the joints the game works out in every pose (tools/psp/dr_body/joints.py): .jnt.

Nothing of the games is kept in the repository: every input is read from the DR ISO (tools/psp/dr_iso.py ISO),
tektagt.zip and the catalogue's TTT1 packs. tektagt.zip is read by step 1 only, when the work folder has no TTT1
study yet (needs_ttt1_zip): the one given (--ttt1, the zip the setup was given), else the one the TTT1 import's
source.json beside the catalogue names, else TTT1_ZIP; none of them there stops the chain with NoTTT1Zip (B203:
a zip moved, or workspace/ deleted with its source.json, left the setup's DR character out without a word).
The work folder (default <catalogue>/../dr-models) holds DR_MODELS, TTT1_STUDY and DR_STUDY; a step whose output
is there already is not run again. The files go into the catalogue as <Radical>-DR-arcade-P<costume + 1>.*, with
<Radical>-DR-handlists.txt for the pack's hand table (tools/psp/dr_pack.py HAND_LISTS).

Needs numpy and Pillow, as the player's setup installs them (tools/requirements-import.txt): the few scipy routines
the chain ran are in tools/psp/numeric.py since 2026-12-04 (B202). Rebuilt on 2026-11-25 from an empty work folder,
Devil Jin c0 came out identical to the byte to the model validated in game (74 320 bytes); without scipy, the same
polygons with those of its convex hulls in another order (DR import version 29).
"""
from __future__ import annotations

import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EXTS = ('3dm', 'tim', 'relocs', 'acc', 'semi', 'face', 'beam', 'jnt')
FIRST_DR = 10       # tools/psp/dr_hands/pack.py: the table entry of the first DR pose a model stores


def key(name):
    return ''.join(ch for ch in name.lower() if ch.isalnum())


class NoTTT1Zip(SystemExit):
    """The chain needs tektagt.zip (no TTT1 study in its work folder) and finds none: the setup names the cause."""


def work_folder(roster, work=None):
    """The chain's work folder: `work`, else dr-models beside the catalogue's folder."""
    return Path(work or Path(roster).resolve().parent / 'dr-models').resolve()


def needs_ttt1_zip(roster, work=None):
    """True when building a model reads tektagt.zip: the TTT1 study (step 1) is not in the work folder yet."""
    return not (work_folder(roster, work) / 'ttt1-study' / 'out' / 'measures.json').is_file()


def ttt1_zip(roster, given=None):
    """tektagt.zip: the one given, else the one the catalogue was imported from (source.json beside it),
    else TTT1_ZIP; the first that is a file."""
    tried = []
    if given:
        if Path(given).is_file(): return Path(given)
        tried.append(f'{given} (given) is not there')
    f = Path(roster).parent / 'source.json'
    if f.is_file():
        try: p = json.loads(f.read_text(encoding='utf-8')).get('ttt1')
        except ValueError: p = None
        if p and Path(p).is_file(): return Path(p)
        tried.append(f'{p} (named by {f}) is not there' if p else f'{f} names none')
    else:
        tried.append(f'no {f}')
    p = os.environ.get('TTT1_ZIP')
    if p and Path(p).is_file(): return Path(p)
    tried.append(f'TTT1_ZIP {p} is not there' if p else 'no TTT1_ZIP')
    raise NoTTT1Zip('no tektagt.zip: ' + '; '.join(tried))


class Chain:
    def __init__(s, costume, roster, work=None, eyes_from=None, log=print, ttt1=None):
        s.costume, s.roster = costume, Path(roster).resolve()
        s.name, c = costume.rsplit(' c', 1); s.c = int(c); s.key = key(s.name)
        s.work = work_folder(s.roster, work)
        s.ttt1 = ttt1
        s.data, s.study, s.dr_study = s.work / 'dr-models', s.work / 'ttt1-study', s.work / 'dr-study'
        s.eyes_from, s.log = eyes_from, log
        # True once build() has run the calibration (workspace/dr-convert/calibration-<key>.json just written, for
        # the catalogue being made): the character's DR moveset takes it instead of fitting the same moves again.
        s.calibrated = False
        s.env = dict(os.environ, DR_MODELS=str(s.data), TTT1_STUDY=str(s.study), DR_STUDY=str(s.dr_study),
                     PYTHONUTF8='1')
        import dr_iso
        s.env['DR_ISO'] = str(dr_iso.ISO)

    def start(s, what, *args):
        """A step started in a process of its own; finish() waits for it."""
        s.log(f'{s.key} model: {what}', flush=True)
        out, err = tempfile.TemporaryFile(), tempfile.TemporaryFile()
        p = subprocess.Popen([sys.executable, '-X', 'utf8', *map(str, args)], cwd=ROOT, env=s.env, stdout=out, stderr=err)
        return what, p, out, err

    def finish(s, step):
        """The step's output once it has ended; SystemExit when it failed."""
        what, p, out, err = step
        p.wait()
        text = []
        for f in (out, err):
            f.seek(0); text.append(f.read().decode('utf-8', 'replace')); f.close()
        if p.returncode:
            raise SystemExit(f'{s.key} model: {what} failed\n{text[0][-2000:]}\n{text[1][-4000:]}')
        return text[0]

    def run(s, what, *args):
        return s.finish(s.start(what, *args))

    def body_recipe(s):
        return json.loads((ROOT / 'dr' / s.key / 'model' / 'body.json').read_text(encoding='utf-8'))

    def study_steps(s, zip_):
        s.run('TTT1 study', 'tools/ttt1/study/corpus.py', '--ttt1', zip_)
        s.run('TTT1 measures', 'tools/ttt1/study/measure.py')

    def build_targets(s):
        if (s.data / 'physique' / 'equivalents.json').is_file(): return
        s.run('builds', 'tools/psp/study/physique.py', 'measure')
        s.run('build targets', 'tools/psp/study/physique.py', 'equivalents')

    def common(s):
        """What the chains of all the fighters share in the work folder, the same whoever makes it: the TTT1 study and
        the build targets. Made once before chains that run at the same time (tools/dr_setup.py apart), which then find it
        there: two of them making it together stopped one (2026-12-23)."""
        s.data.mkdir(parents=True, exist_ok=True)
        if not (s.study / 'out' / 'measures.json').is_file(): s.study_steps(ttt1_zip(s.roster, s.ttt1))
        s.build_targets()

    def build(s):
        """The chain's steps in the order their inputs ask for. Three read nothing of one another and start
        together: the wings, if the body recipe has some (DR's shell and the recipe; the body and paint read them
        last), the TTT1 study (tektagt.zip) and the calibration (the catalogue's TTT1 pack); the build frames wait
        for the last two. Each writes its own folder: wings/, ttt1-study/, shared/ and workspace/dr-convert. With the
        calibration and the paint on several cores too: 240 -> 98 s on a 16-core PC, the same bytes (2026-12-05)."""
        s.data.mkdir(parents=True, exist_ok=True)
        shared = s.data / 'shared'; shared.mkdir(exist_ok=True)
        cal = shared / f'calibration-{s.key}.json'
        study = not (s.study / 'out' / 'measures.json').is_file()
        zip_ = ttt1_zip(s.roster, s.ttt1) if study else None          # NoTTT1Zip before any step starts
        running = []
        try:
            wings = s.start('wings', 'tools/psp/dr_wings/pack.py', s.costume) if s.body_recipe().get('wings') else None
            if wings: running.append(wings)
            calibration = None
            if not cal.is_file():
                calibration = s.start('calibration', 'tools/psp/dr_convert.py', 'calibrate', '--char', s.key, '--packs', s.roster)
                running.append(calibration)
            if study: s.study_steps(zip_)
            if calibration:
                running.remove(calibration); s.finish(calibration)
                shutil.copyfile(ROOT / 'workspace/dr-convert' / f'calibration-{s.key}.json', cal)
                s.calibrated = True
            if not (shared / f'landmarks-{s.key}.json').is_file(): s.run('build frames', 'tools/psp/modelbench/poses.py', 'frames', s.name)
            if not (shared / f'poses-{s.key}.json').is_file(): s.run('bench poses', 'tools/psp/modelbench/poses.py', 'select', s.name)
            s.build_targets()
            s.run('skeleton', 'tools/psp/dr_skeleton.py', s.name)
            donor = s.body_recipe().get('head', {}).get('mask', {}).get('donor')
            if donor is not None:
                s.run('face mask', 'tools/psp/dr_body/mask_donor.py', donor, *(['--eyes-from', s.eyes_from] if s.eyes_from else []))
            s.run('hands', 'tools/psp/dr_hands/pack.py', s.costume)
            if wings: running.remove(wings); s.finish(wings)
        finally:
            # a step failed: the ones still running are stopped, not left behind the setup
            for _, p, out, err in running:
                p.kill(); p.wait(); out.close(); err.close()
        out = s.work / 'model' / f'{s.key}-c{s.c}'
        s.run('body and paint', 'tools/psp/dr_paint/part.py', s.costume, '--out', out, '--no-sheets')
        if s.body_recipe().get('joints'):
            s.run('joints', 'tools/psp/dr_body/joints.py', s.costume, out / f'{s.key}-c{s.c}.3dm')
        return out

    def install(s, radical):
        out = s.build()
        run = f'{s.key}-c{s.c}'
        for ext in EXTS:
            src, dst = out / f'{run}.{ext}', s.roster / f'{radical}-DR-arcade-P{s.c + 1}.{ext}'
            dst.unlink(missing_ok=True)
            if src.is_file(): shutil.copyfile(src, dst)
        # the hand table's lists (dr_pack.py hand_lists): "hand first-entry pose ..." per hand
        hands = s.data / 'hands' / s.key
        rows = []
        for h, side in enumerate(('right', 'left')):
            d = json.loads((hands / f'{side}.json').read_text(encoding='utf-8'))
            rows.append(' '.join(map(str, (h, FIRST_DR, *d['lists']))))
        (s.roster / f'{radical}-DR-handlists.txt').write_text('\n'.join(rows) + '\n', encoding='utf-8', newline='\n')
        size = (s.roster / f'{radical}-DR-arcade-P{s.c + 1}.3dm').stat().st_size
        s.log(f'{s.key} model: {s.costume} installed, {size} bytes', flush=True)
        return size


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('costume'); ap.add_argument('radical'); ap.add_argument('roster', type=Path)
    ap.add_argument('--eyes-from', type=int); ap.add_argument('--work', type=Path)
    ap.add_argument('--iso', type=Path)
    ap.add_argument('--ttt1', type=Path, help='tektagt.zip (else source.json beside the catalogue, else TTT1_ZIP)')
    a = ap.parse_args(argv)
    sys.path[:0] = [str(HERE)]
    import dr_iso
    if a.iso: dr_iso.ISO = a.iso.resolve()
    Chain(a.costume, a.roster, a.work, a.eyes_from, ttt1=a.ttt1).install(a.radical)


if __name__ == '__main__':
    sys.path[:0] = [str(HERE)]
    main()
