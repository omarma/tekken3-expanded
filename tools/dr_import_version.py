"""Version of what the Dark Resurrection import produces (tools/dr_setup.py), apart from the TTT1 import's.

RULE: any change to the DR import that changes its output files (the animation
converter, the pack builder, a moveset or a character added, the catalogue)
increments DR_IMPORT_VERSION. A change of the DR import does not ask for a new
TTT1 import, nor the other way round (tools/ttt1_import_version.py).

tools/dr_setup.py writes the stamp (dr-import-version.txt) into the TTT1
catalogue last, after its <Name>-DR-* files and dr-characters.txt; a catalogue
with an older stamp, or none, is imported again.

What the import makes comes from the release list, dr/released.txt (and dr/dev.txt in a private
checkout): NATIVES and CHARACTERS below.

Kept free of other imports than the standard library, like tools/ttt1_import_version.py.
"""
import ast
from pathlib import Path

DR_IMPORT_VERSION = 30            # 2: <Name>-DR-camera.txt (DR's move cameras)
                                   # 3: DR's strong-hit effect on each attack record (byte 47)
                                   # 4: <Name>-DR-movelist.bin (COMMAND LIST from the Tekken wiki's DR page)
                                   # 5: dr-characters.txt, the DR characters' catalogue (tools/dr_catalog.py)
                                   # 6: the DR characters' screen images; <Name>-DR-reach.txt
                                   # 7: two lines of work merged: the higher + 1
                                   # 8: the DR portraits without their red glow
                                   # 9: the DR portraits sharpened after the bust's enlargement
                                   # 10: five DR selector tiles framed again
                                   # 11: four more tiles framed again
                                   # 12: the DR portraits stored 1.30 times narrower, as T3's 368 x 480 mode widens them
                                   # 13: copied records of DR ground moves lose their model's push, air window and frame held (dr_pack.air_windows)
                                   # 14: two lines of work merged: the higher + 1
                                   # 15: a reaction's knocked-out end lying the other way from DR's fall taken out (dr_pack.ko_lying)
                                   # 16: b+1+2 (Power Stance) charges from afar at its peak; DR's moves going on in one animation go on
                                   # 17: DR's deaths on the knocked-out victim, at DR's frame (dr_pack.deaths; replaces ko_lying)
                                   # 18: the ukemi at DR's frame on DR's reactions, none where DR has none (dr_pack.ukemi)
                                   # 19: DR's throw cameras drawn among their variants (DRCAM 2, dr_camera.py variants)
                                   # 20: <Name>-DR-combos.bin, COMBO TRAINING's 10 hit combos; Jin's 10 hit combo whole (dr_pack feint)
                                   #     Since 1.5.0 (F34): Jin's alone, experimental (NATIVES below)
                                   # 21: DR's cries, swings, impacts and timed sounds on the DR moves
                                   #     (<Name>-DR-voices.juv, -sfx.jus; tools/psp/dr_move_sounds.py, F35)
                                   # 22: a follow-up on the same animation goes on with it, not from frame 1
                                   #     (dr_pack.goes_on: 4~3 on a fighter down, the L.L.R.K.'s 3+4; B165)
                                   # 23: u/f+4 hits (DR's point 112 = the right foot, DR's forward jump); a new move's
                                   #     recovery timed on the guard reaction it really gets (dr_pack.guard_window, B185)
                                   # 24: the jumps' attacks DR's from their own frame, no ground move in mid-air; DR's lying
                                   #     states paired, the rising kicks back (dr_pack.in_air_records, lying_states, B193)
                                   # 25: the DR line merged: <Name>-DR-hands.bin version 3 (a model's long hand table) and
                                   #     dr-characters.txt for the characters in development; the released files as 24
                                   # 26: one folder per DR character (dr/<key>/), released by dr/released.txt: every DR
                                   #     page character in dr-characters.txt (locked unless released), their engine data
                                   #     in <Radical>-DR-engine.txt; Paul's DR moveset and Devil Jin released
                                   # 27: a running tackle's mount for every DR moveset; Devil Jin's Infinite Power pushes in
                                   #     the air; a DR character's name, cries and laser at the TTT1 guests' levels
                                   # 28: <Name>-DR-ground.txt, DR's floor kept by a DR reaction's victim; DR's rolls up end
                                   #     on DR's crouch (dr_pack.ground_records, ground_ends); the tackle on contact in the
                                   #     whole run, the tackle, mount and stomp on DR's animations (dr_pack.run_moves)
                                   # 29: the DR model chain without scipy (tools/psp/numeric.py, B202): Devil Jin's model
                                   #     made on a Python with Pillow and numpy only; its convex hulls (hair cap, cuff
                                   #     horns) in an order of their own, the same polygons drawn in another order
                                   # 30: the DR movesets by the second chain (tools/psp/dr_v2/build.py): DR's graph on
                                   #     a TTT1 base, with <Name>-DR-balance.txt for the DR BALANCE option; the first
                                   #     chain's files that name its records (-air.txt, -airpush.txt, -ground.txt,
                                   #     -hands.bin, -combos.bin) removed
STAMP = 'dr-import-version.txt'
CATALOG = 'dr-characters.txt'
DR = Path(__file__).resolve().parents[1] / 'dr'


def release(dr=DR, private=True):
    """{key: parts} of dr/released.txt, with dr/dev.txt's added when there (a private checkout; not with
    private=False): the DR content this checkout makes."""
    out = {}
    for name in ('released.txt', 'dev.txt') if private else ('released.txt',):
        try: lines = (Path(dr) / name).read_text(encoding='utf-8').splitlines()
        except OSError: continue
        for line in lines:
            words = line.split('#')[0].split()
            if words: out.setdefault(words[0], set()).update(words[1:])
    return out


def kind(key, dr=DR):
    """'native' or 'character' (dr/<key>/character.py KIND), None without the file."""
    try: tree = ast.parse((Path(dr) / key / 'character.py').read_text(encoding='utf-8'))
    except OSError: return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', None) == 'KIND':
            return ast.literal_eval(node.value)
    return None


RELEASE = release()
# The natives that have a DR moveset (Tekken 3 fighters: the DR moveset is one more of theirs).
NATIVES = tuple(k for k, parts in sorted(RELEASE.items()) if 'moveset' in parts and kind(k) == 'native')
# The DR characters the import makes from the ISO, those of the DR page that are not locked.
CHARACTERS = tuple(k for k, parts in sorted(RELEASE.items()) if 'moveset' in parts and kind(k) == 'character')


def read_stamp(roster):
    """The DR import version of a roster; 0 without a readable stamp."""
    try: return int((Path(roster) / STAMP).read_text(encoding='utf-8').split()[0])
    except (OSError, ValueError, IndexError): return 0


def write_stamp(roster, version=DR_IMPORT_VERSION):
    (Path(roster) / STAMP).write_text(f'{version}\n', encoding='utf-8')
