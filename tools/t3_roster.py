"""Tekken 3's own fighters: the one table the tools read.

It is the table of src/tekken3_t3_roster.h, row for row (tools/tests/test_t3_roster.py
fails when the two differ): the fighter's ID in the game, its name in the C code
(TEKKEN3_T3_<NAME>), its key (options, settings, the tools' arguments), the name its
installed files start with, and the name shown to the player.

The three spellings are not interchangeable. "Gunjack" and "Trueogre" are in the names of
files installed at players' (Gunjack-TTT1-combat.jmv): they stay as they are. A fighter
with no files of its own (Gon, Dr. Bosconovitch, Crow) has no file name; Crow has no key.

    import t3_roster
    t3_roster.IDS['jin']            # 9
    t3_roster.KEYS[16]              # 'gunjack'
    t3_roster.FILES['gunjack']      # 'Gunjack'
    t3_roster.SHOWN[16]             # 'Gun Jack'
    t3_roster.keys(0, 16)           # ['paul', ..., 'gunjack']
    t3_roster.ids('paul', 'jin')    # {'paul': 0, 'jin': 9}
"""
from collections import namedtuple

Fighter = namedtuple('Fighter', 'id name key files shown')

ROSTER = (
    Fighter(0, 'PAUL', 'paul', 'Paul', 'Paul'),
    Fighter(1, 'LAW', 'law', 'Law', 'Law'),
    Fighter(2, 'LEI', 'lei', 'Lei', 'Lei'),
    Fighter(3, 'KING', 'king', 'King', 'King'),
    Fighter(4, 'YOSHIMITSU', 'yoshimitsu', 'Yoshimitsu', 'Yoshimitsu'),
    Fighter(5, 'NINA', 'nina', 'Nina', 'Nina'),
    Fighter(6, 'HWOARANG', 'hwoarang', 'Hwoarang', 'Hwoarang'),
    Fighter(7, 'XIAOYU', 'xiaoyu', 'Xiaoyu', 'Xiaoyu'),
    Fighter(8, 'EDDY', 'eddy', 'Eddy', 'Eddy'),
    Fighter(9, 'JIN', 'jin', 'Jin', 'Jin'),
    Fighter(10, 'JULIA', 'julia', 'Julia', 'Julia'),
    Fighter(11, 'KUMA', 'kuma', 'Kuma', 'Kuma'),
    Fighter(12, 'BRYAN', 'bryan', 'Bryan', 'Bryan'),
    Fighter(13, 'HEIHACHI', 'heihachi', 'Heihachi', 'Heihachi'),
    Fighter(14, 'OGRE', 'ogre', 'Ogre', 'Ogre'),
    Fighter(15, 'MOKUJIN', 'mokujin', 'Mokujin', 'Mokujin'),
    Fighter(16, 'GUN_JACK', 'gunjack', 'Gunjack', 'Gun Jack'),
    Fighter(17, 'GON', 'gon', None, 'Gon'),
    Fighter(18, 'ANNA', 'anna', 'Anna', 'Anna'),
    Fighter(19, 'DR_B', 'drb', None, 'Dr. Bosconovitch'),
    Fighter(20, 'TRUE_OGRE', 'trueogre', 'Trueogre', 'True Ogre'),
    Fighter(21, 'CROW', None, None, 'Crow'),
)
assert [f.id for f in ROSTER] == list(range(len(ROSTER))), 'a row is not at its ID'

# In the order of the IDs, as every table below.
IDS = {f.key: f.id for f in ROSTER if f.key}              # key -> ID
KEYS = {f.id: f.key for f in ROSTER if f.key}             # ID -> key
FILES = {f.key: f.files for f in ROSTER if f.files}       # key -> the name of its files
FILES_BY_ID = {f.id: f.files for f in ROSTER if f.files}  # ID -> the name of its files
WITH_FILES = {f.key: f.id for f in ROSTER if f.files}     # key -> ID, the fighters with files of their own
SHOWN = [f.shown for f in ROSTER]                         # ID -> the name shown


def keys(first=0, last=len(ROSTER) - 1):
    """The keys of the IDs first..last, in order (fighters without a key left out)."""
    return [f.key for f in ROSTER[first:last + 1] if f.key]


def ids(*wanted):
    """key -> ID for those keys, in the order given."""
    return {key: IDS[key] for key in wanted}


def files_name(key):
    """The name the installed files of that fighter start with ('gunjack' -> 'Gunjack')."""
    return FILES[key]
