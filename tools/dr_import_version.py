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

DR_IMPORT_VERSION = 64            # 2: <Name>-DR-camera.txt (DR's move cameras)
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
                                   # 31: a DR move of more than 255 frames goes on from where it is at the cut, its
                                   #     late entries on the record that holds their frames (the second records of
                                   #     Paul's and Devil Jin's long win poses, which a round's end does not play); in
                                   #     a throw, from the frame where DR lets the pair go, the two bodies push each
                                   #     other again (the PUSH fragment of <Name>-DR-tables.jst: the throw escapes and
                                   #     the tackle's arm locks, Paul's own throws, Devil Jin's beam throw); a DR entry
                                   #     that waits for one button let go reads that button alone (Devil Jin's held
                                   #     charge goes off when 2 is let go, 1 held or not); a record made from DR names
                                   #     as its end the record its end entry starts, the pose the engine blends its last
                                   #     frames into (the punches from the mount were thrown standing up; a throw's
                                   #     victim left lying rose towards the stance before lying down)
                                   # 32: DR's throw cameras played as DR plays them (DRCAM 5): one track per side of
                                   #     the line, DR's zoom, DR's shot and its weight back to the fight camera
                                   # 33 (dev): Devil Jin's 1+2 swept by d or u held (Dv_beam_00L / R) with its beam, types 12
                                   #     and 13 turning from the facing as DR's (they played without one)
                                   # 33 (other line): two lines of work merged, the higher + 1: 32 was first stamped by a line
                                   #     without 31's changes, so an install at 32 is made again with them; and a
                                   #     waiting loop is also two base records that end on each other (Paul's DR
                                   #     crouch dresses the crouch the engine knows: one crouch instead of two, his
                                   #     opponent crouching plays its own animations). The released packs that
                                   #     change: Jin's and Devil Jin's -combat.jmv and -tables.jst; Paul's
                                   #     -combat.jmv, -tables.jst, -camera.txt and -balance.txt
                                   # 34: two lines of work merged, the higher + 1: dev's 33 (Devil Jin's aimed beams) and the
                                   #     other line's 31 and 33 (DR throw cameras, setup, a new DR moveset)
                                   # 35: <Name>-DR-win-camera.txt, each win pose's own camera (DR's ceremony shot, read from
                                   #     the ISO by tools/psp/dr_v2/win_cameras.py); the other files as 34
                                   # 36: the win camera file's poses that take the loser with them marked (Devil Jin lifting
                                   #     it, "DRWIN 2"); the other files as 35
                                   # 37: a win or intro pose's sparks on a bone lit again 10 frames after each of DR's
                                   #     (two at once, as DR shows them: Devil Jin's win pose D); <Radical>-DR-hitlayers.hfl,
                                   #     the strong-hit effect on as many squares as DR draws it, each turned its own way
                                   #     (Devil Jin: three); a win or intro pose's face expressions where DR's animated face
                                   #     shows one of the costume's (dr/<key>/moveset/faces.tsv); the other files as 36
                                   # 38: a win pose's eye moved back where the profile asks (WIN_CAMERA BACK: Win D of Paul,
                                   #     whose opening shot was his shoulder); the other files as 37
                                   # 39: the name plates' drawn glyphs outlined as the font's letters, not a block the
                                   #     size of their cell (tools/ttt1/glyphs.py, B254: the V of DEVIL JIN); the other
                                   #     files as 38
                                   # 40: a push curve of more than eight unequal values resampled into eight of the same
                                   #     travel over the same frames, not cut (Devil Jin's -tables.jst: one curve); the
                                   #     other files as 39
                                   # 41 (dev): the DR moveset of a character in development (dr/dev.txt); the released
                                   #     files as 40
                                   # 42: an entry on held buttons left out for its pressed twin only when the twin is one the
                                   #     character can take, and one with a test of its own kept, both in a list of tests
                                   #     (Paul's tackle, 2, 1, 2, 1+2 held: the arm breaker; Jin's u/f+1+2, u/b+3+4 held:
                                   #     its 42 damage form); Jin's and Paul's packs, the other files as 41
                                   # 45: <Name>-DR-hands-P1.bin to -P4.bin, DR's fingers on a fighter's TTT1 models, frame
                                   #     by frame, on his entrances and win poses (dr/<key>/moveset/hands.json, Paul the
                                   #     first; tools/psp/dr_v2/hand_shapes.py); the other files as 42
                                   # 47: the knock-out is DR's to its end (R650, R651): the beaten fighter goes on, face down, to
                                   #     holding his belly; the five characters' packs, the other files as 45
                                   # 48: <Name>-DR-hands-P<n>.bin for every fighter with a hands.json, no longer the first alone; the others as 47
                                   # 50: <Name>-DR-hands-P<n>.bin for a model built with DR's hands (Devil Jin): its fingers through
                                   #     DR's hand animations; the other files as 48
                                   # 51: a parry that puts the attacker in a move of its own (the OPMV fragment of
                                   #     <Name>-DR-tables.jst: Jin's b+1, 2 and b+1, 4, Paul's d/b+2); the released packs that
                                   #     change: Jin's and Paul's -combat.jmv and -tables.jst; Paul's -camera.txt, -win-camera.txt
                                   #     and -balance.txt (record numbers)
                                   # 52: on a TTT1 body taller than DR's, or with longer clavicles, the poses of DR's moves at the
                                   #     fighter's TTT1 height and with the shoulders' rise in the length of DR's clavicle; the
                                   #     released packs that change: King's -combat.jmv and -idle.poses
                                   # 53: the start of the next rounds at the stance's own height, for a character whose profile
                                   #     says HEIGHTS; no released pack changes
                                   # 54: a profile's ENTRANCE_OFF_PLACE brings an entrance that ends off its place back in a straight line
                                   #     (R511), a command list may keep Tekken 3's words and number its chain throws, a profile may
                                   #     ask for the win poses' shoulders under the collar (R512); the released
                                   #     packs as 52
                                   # 56: the F of the name plates drawn with the font's shades; a move's own speed for a victim hit
                                   #     in the air (R315, a key of the profile); no released pack changes
                                   # 57: a profile may arm the charge from the gesture's first frame, for DR's length (R513); no
                                   #     released pack changes
                                   # 58: a hit in the air ends what is left of the launcher's push, for a profile that asks for it
                                   #     (R514, a bit of the DRV2 fragment); the released pack that changes: Paul's -tables.jst
                                   # 59: the profile keys of 54 and 57 and the silent throw attempts asked for by the released movesets: 1+2+3+4
                                   #     charges, and from its first frame; the opponent answers a tackle; entrances over in time; King's
                                   #     d/f+3, 4 strikes with the toe. The -combat.jmv, -tables.jst, -sfx.jus and hands files of all four change
                                   # 60: one more character in development (dr/dev.txt); no released pack changes
                                   # 61: King's strikes with the wider reach of Jin, Paul and Devil Jin (King-DR-reach.txt);
                                   #     the other files as 60
                                   # 62: a win pose's camera read in DR's own range (win_cameras.py folded): Devil Jin's fourth
                                   #     pose without its jump 14 frames after the cut (DevilJin-DR-win-camera.txt); the other
                                   #     released files as 61
                                   # 63: one timed sound of a character in development at the level of his cries; no released
                                   #     pack changes
                                   # 64: the announced name and the voice lines under half of full scale (dr_sounds.CEILING: the engine
                                   #     doubles them, DevilJin-DR-sfx.jus's name went out clipped), the name 5 dB lower, between
                                   #     Tekken 3's announcer and TTT1's; four common sounds of Jin, Paul
                                   #     and Devil Jin at DR's pitch (a running tackle's throw, the hits to the belly): their
                                   #     -sfx.jus; the other released files as 62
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
