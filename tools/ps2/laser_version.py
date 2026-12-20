"""The version of Devil's and Angel's PS2 laser file the setup makes
(ttt_laser_install.py, from the player's TTT PS2 disc).

Increase LASER_VERSION whenever the file the setup writes changes (its
format, the conversion, ttt_laser_install.py): the setup sees the older stamp
and makes it again from the disc. No imports here: the setup reads it without
numpy.
"""
from __future__ import annotations

from pathlib import Path

LASER_VERSION = 8           # 2: Angel's yellow (ANGEL_FILE); 3: the Mishima's strong-hit effects (HITSPARK_FILES); 4: Unknown's weapons (WEAPONS_FILE); 5: Unknown's strong-hit effect (F33); 6: the endings' props (PROPS_FILE); 7: Lei's, Mokujin's and Ganryu's strong-hit effects (F48); 8: every other fighter's, with their layers (COMPOSED)
FILE = 'ps2-laser.tim'      # Devil's: 32 TIMs, read by the game (step 3 of the PS2 laser)
ANGEL_FILE = 'ps2-laser-angel.tim'   # Angel's: the same images, yellow palettes
# The PS2 strong-hit effects (ttt_hitspark_ps2.py), 64 x 64 packs of TTT Hitspark's format.
# The fighters whose effect is an animation and particles around it, or particles only: a pack and its layers.
COMPOSED = ('Paul', 'Law', 'King', 'Yoshimitsu', 'Nina', 'Hwoarang', 'Xiaoyu', 'Eddy', 'Julia', 'Kuma', 'Panda', 'Bryan', 'Ogre',
            'Gunjack', 'Roger', 'Alex', 'Anna', 'Trueogre', 'Jack2', 'Pjack', 'Michelle', 'Wang', 'Lee', 'Armorking', 'Kunimitsu',
            'Jun', 'Bruce', 'Baek')
HITSPARK_FIGHTERS = ('Jin', 'Heihachi', 'Kazuya', 'Devil', 'Angel', 'Unknown', 'Lei', 'Mokujin', 'Ganryu', 'Tetsujin') + COMPOSED
HITSPARK_FILES = (tuple(f'{name}-PS2-hiteffect64.hfx' for name in HITSPARK_FIGHTERS) +
                  tuple(f'{name}-PS2-hitlayers.hfl' for name in COMPOSED))
# Unknown's PS2 katana and dagger (ttt_weapons.py, F29): both costumes, reduced to the arcade's budget.
WEAPONS_FILE = 'unknown-weapons.bin'
# The props the TTT endings' cinematics hold (ttt_bouquet.py): Ganryu's bouquet.
PROPS_FILE = 'ttt-props.bin'
STAMP = 'version.txt'
# The oldest version the game still reads (src/tekken3_ttt1_ps2_laser.h
# TEKKEN3_PS2_EFFECTS_PACK_OLDEST): 5, 1.5.x's, holds the same files as 6 but
# PROPS_FILE. An update without a usable disc keeps it (B208).
OLDEST_READ = 5


def read_stamp(folder: Path) -> int:
    try:
        return int((Path(folder) / STAMP).read_text(encoding='utf-8').strip())
    except (OSError, ValueError):
        return 0


def current(folder: Path) -> bool:
    """The folder holds the laser and strong-hit effect files of this version."""
    folder = Path(folder)
    return read_stamp(folder) >= LASER_VERSION and all((folder / f).is_file() for f in (FILE, ANGEL_FILE, *HITSPARK_FILES, WEAPONS_FILE, PROPS_FILE))


def readable(folder: Path) -> bool:
    """The game reads the folder's lasers, strong-hit effects and weapons
    (PS2 EFFECTS shows), maybe without the endings' props of this version."""
    folder = Path(folder)
    stamp = read_stamp(folder)
    if not OLDEST_READ <= stamp <= LASER_VERSION:
        return False
    # An earlier pack has only the first six fighters' effects (Jin to Unknown, version 5);
    # the game falls back to the TTT1 effect for a missing one.
    sparks = HITSPARK_FILES if stamp >= LASER_VERSION else tuple(f'{name}-PS2-hiteffect64.hfx' for name in HITSPARK_FIGHTERS[:6])
    return all((folder / f).is_file() for f in (FILE, ANGEL_FILE, *sparks, WEAPONS_FILE))
