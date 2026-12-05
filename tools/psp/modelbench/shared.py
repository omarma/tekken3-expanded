#!/usr/bin/env python3
"""Base of the DR model work (the bench): where the durable data lives and how it is rebuilt.

    python tools/psp/modelbench/shared.py            checks the sources, lists what is there and what is missing

Everything read from the games stays out of the repository's files, in one data folder:

    DR_MODELS (environment variable; default: the setup's work folder, DATA below)
      shared/   inputs every run shares: calibration-<fighter>.json (DR joint -> TTT1 row, from the
               moveset conversion), poses-<fighter>.json (the frames of the moveset the bench poses)
      refs/    reference candidates in the engine's format (refs.py builds or copies them)
      bench/    one folder per bench run: sheets, measures.json, a Markdown report
      cache/   decoded intermediates, safe to delete

Sources (never copied into the repository): the DR ISO (dr_iso.ISO, DR_ISO) and tektagt.zip (TTT1_ZIP). The two
study folders (DR_STUDY, TTT1_STUDY) are read where they already hold what is needed (TTT1 ROM extraction).
"""
from __future__ import annotations

import json, os, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parent / 'study'), str(ROOT / 'tools/ttt1/model'),
                str(ROOT / 'tools/ttt1'), str(ROOT / 'tools')]

# the setup's work folder (tools/psp/dr_model_install.py Chain), unless DR_MODELS names another
DATA = Path(os.environ.get('DR_MODELS') or ROOT / 'workspace/ttt1-import/dr-models/dr-models')
SHARED, REFS, BENCH, CACHE = DATA / 'shared', DATA / 'refs', DATA / 'bench', DATA / 'cache'
TTT1_ZIP = Path(os.environ['TTT1_ZIP']) if os.environ.get('TTT1_ZIP') else None      # read by the TTT1 study alone
TTT1_STUDY = Path(os.environ.get('TTT1_STUDY') or ROOT / 'workspace/ttt1-import/dr-models/ttt1-study')


def ensure():
    for d in (SHARED, REFS, BENCH, CACHE): d.mkdir(parents=True, exist_ok=True)


def stands_on(k: str) -> str:
    """The Tekken 3 fighter a DR character's moveset stands on (move_sheet FIGHTERS, its profile); itself without one."""
    sys.path.insert(0, str(ROOT / 'tools'))
    import dr_profile
    return dr_profile.profile(k, 'moveset').get('MOVE_SHEET', {}).get('FIGHTERS', (None, k))[1]


def key(name: str) -> str:
    """'Devil Jin' -> 'deviljin' (file names of the data folder)."""
    return ''.join(ch for ch in name.lower() if ch.isalnum())


def calibration(fighter: str) -> dict:
    """DR joint -> TTT1 row constants of the moveset conversion (dr_convert.py calibrate): world basis C, one
    rotation Q per row, the joint of each row. It is fitted per fighter, and the bench must use the file the
    fighter's moveset pack was built with: with it, the rows the bench gives a candidate are those of the
    installed stance clip to 0.01 degree (poses.py check --idle) ; with another fighter's file they are 0.3 to
    3.5 degrees off (Jin's on Devil Jin). A fighter without its own file takes that of the Tekken 3 fighter its
    moveset stands on (its profile, dr/<key>/moveset/profile.py), with a warning."""
    for k in (key(fighter), stands_on(key(fighter))):
        f = SHARED / f'calibration-{k}.json'
        if f.exists():
            d = json.loads(f.read_text(encoding='utf-8')); d['file'] = f.name
            if k != key(fighter):
                print(f'WARNING: no calibration-{key(fighter)}.json in {SHARED}, using {f.name} (rows a few degrees off)',
                      file=sys.stderr)
            return d
    raise SystemExit(f'no calibration-{key(fighter)}.json in {SHARED}: tools/psp/dr_convert.py calibrate --char {key(fighter)}')


def main():
    import dr_iso as DI
    ensure()
    rows = [('DR ISO', DI.ISO or 'DR_ISO not set'), ('tektagt.zip', TTT1_ZIP or 'TTT1_ZIP not set'), ('TTT1 ROM extraction', TTT1_STUDY / 'rom' / 'game.bin'),
            ('data folder', DATA)]
    rows += [(f'shared/{f.name}', f) for f in sorted(SHARED.glob('*'))]
    rows += [(f'refs/{d.name}', d) for d in sorted(REFS.glob('*')) if d.is_dir()]
    for label, p in rows: print(f"{'ok ' if Path(p).exists() else 'MISSING'} {label:32} {p}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
