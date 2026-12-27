"""A DR moveset's moves and reactions, from DR's graph, onto the common base.

The graph is everything reached from the stance, the crouch and the DR moves that dress the base,
through the cancel lists, the ends, the hit lists' reaction cells. A DR move is either a move of
the base (the referent's TTT1 record stands for it), or a record of its own written field by
field from DR (its words, cancel list, hit entries, reactions, conditions and properties): nothing is
taken from a TTT1 record.

Every object is given one state in the coverage (cover): converted by a rule, the base, dropped
by a rule, to do (its rule is known and not written yet), or unknown.
"""
import collections
import re
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT / 'tools'), str(ROOT / 'tools/ttt1')]
import conditions as C
import dr as DR
import faces as FACES
import jmv
import others as OT
import pack as P
import base as S
import sounds as SND
import transitions as TR
import ttt1 as T
import dr_profile

STANCE = jmv.STANCE
# The level's label (high byte), DR's to the engine's; the low byte is the same in both.
LEVELS = {0x512: 0x412, 0x41f: 0x31f, 0x707: 0x607, 0x806: 0x706, 0xa00: 0x800}
# The three tables below were measured on the moves both games have (a DR animation that is a TTT1
# clip re-encoded, same active frames: 649 for Jin), DR's word beside the word of the referent's pack.
# The window kind of the attributes (bits 11-15), DR's to the engine's. 7 and 21 by the run of
# the numbers (no shared move has them); a kind not listed is kept and counted.
KINDS = {1: 1, 2: 2, 3: 3, 5: 4, 6: 5, 7: 6, 12: 7, 13: 8, 14: 9, 15: 10, 20: 11, 21: 12, 23: 1,
         # Kind 25 in DR, 13 in TTT1, is the engine's 12 (a low passes under during the move's frames in the
         # air); Devil Jin's flight is of that kind too.
         25: 12,
         # Kind 22 in DR is a label nothing reads: the kind is kept at the fighter's +0x185 as a move starts, and
         # the seven places of DR's code that read it compare it with 14, 15, 18, 19, 23, 24, 25 and 26 only. TTT1
         # has such a label too, its kind 12, on the same moves (a low drop kick's end on the floor, a seated
         # stance's moves: 70 frames in both games); the engine keeps it as 14, which no rule of its own reads.
         22: 14}
# The flags word, bit by bit. 0x20 is the engine's combo count, 0x40 the victim following its
# thrower; DR's bit 31 gives the engine's two root flags (the second one is set on 8 shared moves in 10).
FLAGS = {0x1: 0x100, 0x2: 0x200, 0x4: 0x1000, 0x20: 0x40000, 0x40: 0x80000, 0x20000000: 0x40000000,
         0x80000000: 0x30000000}
# The engine's flag that keeps a move's travel when the move is left (the root's place becomes the
# fighter's). DR keeps it at every change of move: without the flag the next move of a string starts
# back where the first began (1, 2: the second punch 440 short). TTT1 has it on all but the moves that
# stay in place; every record made from DR has it.
# And the flag beside it, read by the fight camera: the fighter's point is its root, not its place.
# A DR reaction carries its flight in the clip; without the flag the camera stayed on the place and the
# victim left the screen (b+4). TTT1 has it on 857 records of 989; every record made from DR has both.
KEEPS_TRAVEL = 0x30000000
# The flag of a victim that follows its thrower: a held fighter taken into a record with it is anchored again
# at the change (transitions 33 and 34), the only place the engine reads it.
FOLLOWS_THROWER = 0x80000
# The pairing transition (the thrower's side of a throw), and the transitions that start a record from its
# first frame.
THROW_PAIR, RESTARTS = 33, (0, 6, 33, 34)
RESTARTS_FROM_ONE = (0, 6, 12, 13, 14)          # the strikes' own: the ones R310 may change
# The engine's throw situations (conditions 2 to 17: standing, crouching, down), and its automatic link (no button,
# no direction).
THROW_SITUATIONS, FORCED = range(2, 18), 0x10
FOUR_BUTTONS = 0xf                    # the engine's command 1+2+3+4 (R502)
# Hit points whose joint the converter has no row for, and the engine's bone the shared moves give them.
# 110 hangs straight below the left foot, 350 of DR's units, on every frame of a move (read in PPSSPP on the hit
# capsule): a marker the runtime places (limb_position). Without it a left kick that rises had no limb and never touched.
POINT_BONES = {1: 1, 3: 2, 110: jmv.UNDER_LEFT_FOOT}
# Provenance of a record made from a DR move: an address no TTT1 record has, inside the range the
# runtime accepts, 16 apart (a move's doubled or cut records take the addresses between).
DR_PROVENANCE, DR_CLIP = 0x80300000, 0xD0000000
# Command word (dr.py): special commands of the low half, flags of the high half.
PRESSED, ANY = 0x2000, 0x1000         # of command >> 16: the buttons just pressed (the usual), any of them
HELD = 0x00f0                         # buttons held
# An input sequence is the special command SEQUENCES + its rank in the file's table (0x8001..0x8004 the
# dashes and side steps, 0x8005 / 0x8006 a group's bounds). A step: a direction alone (bit 30), buttons
# pressed (bit 29, the last step) or buttons with no flag (a press on the way); bits 20-23, buttons held.
SEQUENCES = 0x8007
STEP_DIRECTION, STEP_PRESSED, STEP_HELD = 0x400, 0x200, 0x0ff
EXACT = 0x400                         # of the low half: a flag on the direction (not read; the direction is kept)
KEYPAD = {0x2: 1, 0x4: 2, 0x8: 3, 0x10: 4, 0x20: 5, 0x40: 6, 0x80: 7, 0x100: 8, 0x200: 9}
# Reaction list (80 bytes): 7 pushbacks (standing, back, left, right, counter, down, guard), 6
# directions, 2 rotations, the vertical speed, then 15 cells: 1..14 are the row's 14 moves.
PUSHES, DIRECTIONS, ROTATIONS, SPEED, CELLS = 0, 28, 40, 48, 50
ROW_PUSHES = (0, 4, 5, 6)             # the pushbacks a row has: hit, counter, down, guard
SIDE_CELLS = set(range(5, 11))        # the cells of a hit from a side or from behind
NEAR, IN_AIR, CROUCHING = 34, 289, 51   # hit-list conditions: within a distance, the victim in the air, crouching
AIR_FALL = 'sDw_AIR00_'                       # the fall of a victim hit in the air by an attack with no entry of its own for one (R410)
NOT_DOWN = 102                        # a cancel entry's condition: the opponent not on the floor (R501)
COUNTER_HIT = 105                     # hit-list condition: a counter hit, the victim not in the air (R500)
# Hit points off DR's skeleton that stand in for a bone of it: 112 is the right foot's (bone 16), 111 the
# left foot's (bone 20: Paul's f,f+3 and u/f+3, left kicks, alone on it; without it they had no limb).
# Game bones 23..26 have no joint in the model file (dr_pose.OS_JOINT): each is a point of a foot, on a bone
# of DR's own hierarchy (parent pointer at bone + 0x80, read in PPSSPP: the same on two fighters): 23 on the
# right foot (16), 24 on its toe (17), 25 on the left foot (20), 26 on its toe (21). They stand in for that
# foot (the converter has no toe). Without them a dropkick's limbs foot -> shoulder lost the foot and hit
# with the shoulder alone, far behind. Bone 22 (on the head, 263 to 274 in front of it: off the body, where
# beams start) is left without a bone, as are the moves that name it.
POINTS = {112: 16, 111: 20, 23: 16, 24: 16, 25: 20, 26: 20}
TOES = {17: 16, 21: 20}               # the toes themselves, on their foot, when the profile asks (R504)
# The timed properties of a move, by class: (state, rule). 'to do': the rule is known
# and not written yet; 'tolerated': not read in DR's code, few uses, counted.
DAMAGE_DEALT = 0x803B
# R309: as an entry is taken, the other fighter goes to a move of this moveset (its number), from its first frame
# and keeping his facing (read in DR's code): a parried punch carries the attacker off balance.
OPPONENT_MOVE = 0x8094
# R310: a move that sets its own turning mode on its first frame, whatever the entry into it says (the engine's
# transition of that mode, transitions.py START).
TURNING_MODE = 0x8071
# Scripted damage to the fighter playing the record (a throw's victim side, DR's life read in PPSSPP on Jin's
# u/f+1+2 and Devil Jin's throw into the laser): the engine's property 12, which T3 takes off the life of whoever
# plays the record (throw_damage_bonus), held or not.
DAMAGE_TAKEN = 0x803C
# Timed effects that have a twin among the engine's properties. On a bone of the fighter (the value is DR's
# bone): a hit's spark, the fighter's own strong-hit effect, the other fighter's, the dust. Without a bone: the
# dust at the feet, the three camera shakes.
BONE_EFFECTS = {0x801E: 8, 0x8019: 6, 0x801C: 7, 0x8020: 10}
# 0x801B is 0x8019 with its bone in the value's high byte (Devil Jin's win B, 13 sparks on his hand; the
# first chain read it so, dr_pack.py ceremony_sounds).
BONE_HIGH = {0x801B: 0x8019}
# DR's sparks on a bone (0x8019) outlast the 20 frames between two of them: Devil Jin's win pose D lights them every
# 20 frames and DR shows them without a gap, two at once (pink in 279 of its 293 frames, four to six bolts on screen,
# filmed 2026-12-19). The engine's strong-hit effect they become (property 6) plays DR's 18 images once, so a win or
# intro pose lights it again 10 frames later.
STRONG_EFFECT, RELIGHT = 6, (10,)
HIT_GLOW, TOUCHED = 0x8019, 42         # the fighter's own effect, and DR's condition 'touched and not guarded' (R408)
POSE_NAME = re.compile(r'_(Win|Start)_')
PLAIN_EFFECTS = {0x8009: 4, 0x8001: 1, 0x8002: 2, 0x8003: 3}
PROPERTY_CLASSES = {}
for _ids, _class in (
        ((0x803D, 0x803E, 0x803F, 0x8040), ('to do', '3.2 damage')),
        (range(0x814A, 0x8159), ('to do', '3.2 hands, face')),
        ((0x815A,), ('converted', '3.2 sounds')),
        ((0x815B, 0x815E, 0x80DD, 0x80DE), ('converted', '3.2 sounds')),          # sounds.py
        ((0x815F, 0x8159, 0x8078), ('to do', '3.2 sounds')),
        ((0x8001, 0x8002, 0x8003, 0x8004, 0x8005, 0x8006, 0x8009, 0x800A, 0x800B, 0x800D, *range(0x8018, 0x8021), 0x802B,
          0x8032, 0x8033, 0x803A), ('to do', '3.2 effects')),
        ((0x80A3, 0x80A4, 0x80A5, 0x80AA, 0x80AB), ('to do', 'M4 pushes')),
        ((0x8073,), ('converted', 'M3')),
        ((0x8096, 0x8097, 0x809B), ('to do', 'R25')),
        ((0x80A7, 0x80B8, 0x80B3, 0x80C1, 0x80C2), ('to do', 'M4 gravity')),
        ((0x8067,), ('converted', 'R72 charge')),
        (range(0x8042, 0x8065), ('to do', 'R23 variables')),
        ((0x8071, 0x8068, 0x8069, 0x807D), ('to do', '3.2 rotation')),
        ((0x809C, 0x807B), ('dropped', 'A2')),
        # R203: a guard's spark on a bone (DR's effect 13), which no effect of the engine twins: lost (A10).
        ((0x8021,), ('dropped', 'R203')),
        ((0x80EB,), ('dropped', 'A13')),
        # R301: the round is told the pose is over before its last frame (a win pose); the engine plays a pose whole.
        ((0x80CD,), ('dropped', 'R301')),
        # Three flags of the fighter with no twin (read in DR's code): 0x807A is read by the floor routine of the
        # feet alone (no height correction while it is set: a throw's victim), 0x80ED by the combo display (as
        # 0x80EB), 0x807E by the contact between the two bodies alone (a contact is noted on the other fighter even
        # without damage). The floor, the counter and the contacts are the engine's.
        ((0x807A, 0x807E, 0x80ED), ('dropped', 'R181')),
        ((0x806F,), ('converted', 'R22')),
        ((0x806C, 0x8076), ('to do', 'R192')),                                     # written in _properties
        ((0x8082,), ('to do', '3.2 counted turned')),
        ((0x8088, 0x808D), ('dropped', 'R33')),
        ((0x8041, 0x8065, 0x80B4, 0x80E3, 0x80E7, 0x80EA, 0x8162, 0x8168), ('dropped', 'A11')),
        ((0x80E0, 0x806E, 0x807F, 0x8077, 0x80EE, 0x80CB, 0x80A2, 0x8094, 0x806A, 0x80E4, 0x8083, 0x80E5, 0x809D, 0x80E9,
          0x80C6, 0x809E, 0x809F, 0x8070), ('tolerated', '3.2'))):
    PROPERTY_CLASSES.update({_id: _class for _id in _ids if _id not in PROPERTY_CLASSES})
SIDE_WALK = 0x2B                      # turning mode of DR's walk round the opponent (the base walks its own way)
ATTRIBUTES_FROM = 0x8073
# The charge. DR: property 0x8067 arms the fighter's charge timer (150 frames: every hit given or
# taken is a counter, the fists glow red); with 0x80E9 beside it, only if the move touched nothing (Jin's
# Power Stance). The engine: a record with the Supercharge bit of FLAGS arms its own (120 frames, the
# fists' glow, red on a DR pack) as the fighter leaves it.
CHARGE, CHARGE_UNTOUCHED, VOICE = 0x8067, 0x80E9, 0x815A
# Parries. DR: property 0x806F on a move says the attack cannot be caught (the parry conditions 295..311
# read it). The engine: bit 0x800 of FLAGS, which its conditions 0x46..0x49 read the same way.
NOT_CAUGHT, NOT_CAUGHT_FLAG = 0x806F, 0x800
# Turns. DR: property 0x807D (frame | 0x4000, value) turns the fighter by the value at that frame (0x8000 a half
# turn: Paul's st4_yE, the victim of Push Away, where TTT1 writes the same change with its transition 134). At
# the move's first frame the engine's bit 7 of the transition into it does it; later in the move: to do.
TURN_BY = 0x807D
# A held pair (R192): 0x8076 the two bodies push each other again, 0x806C the two are no longer moved together
# at the stage's limits.
PAIR_PUSHES, PAIR_MOVES = 0x8076, 0x806C
# The length of the blend from the pose before into a move, written as the move starts, over the length both games
# work out by themselves (up to the first active frame, 16 at most): the pack's BLND rows.
BLEND_LENGTH = 0x80A0
# A parry that is not a grab (DR's block poses, a move that goes on as another when touched early) ends
# the attack it caught. The engine lets a caught attack hit again on its next active frame unless the
# record entered says otherwise: bit 0x40 of its spare byte (ACTIVE's top byte, beside the strong-hit effect's bits: spark()).
ENDS_THE_ATTACK = 0x40 << 24
GRABS = (33, 34)
SUPERCHARGE = 0x10000
CHARGE_LASTS, DR_CHARGE_LASTS = 120, 150      # frames: the engine's charge, DR's (counted from the move's first frame)
BUTTONS_HELD = 88                     # the engine's test: every button of the parameter is held
# DR's third variable: a count of frames that runs down (Jin's hidden charge, set to 300 by the Power
# Stance's hidden step). The engine keeps one a fighter (the pack's TIMR rows set it, condition 89 reads it).
TIMER_AT_LEAST, TIMER_TEST = 89, 171
TIMER_SET, TIMER_SET_OTHER = 0x8044, 0x8047
# The round's poses. DR picks them in the list of the move behind alias 0x8000 by tests on the game:
# 247 = 0 the fighters come in, 242 = 10 with 244 = 0 the match is won (the pose by a button held). The
# engine asks for them by number. DR's poses of a round lost (242 = 9 with 245 = 1) are not taken: the loser
# of a round getting up for the next one, a moment the engine has not; its pose of a match lost standing
# (0xD6C, then 0xD6D) stays the base's (design choice, 2026-11-29).
COMES_IN, ROUND_STATE, MATCH_RESULT = 247, 242, 244
ENTRANCES, NEXT_ROUNDS, WINS = (0, 2), 1, (0xd67, 0xd68, 0xd69, 0xd6a)
# R221: the tests of a win pose's entry that only say the match is won (241 4, 242 10, 244 0, 248 0). Of two entries
# on the same button held, the one with no other test (an opponent's, 149; the game's state, 155) is the button's
# pose; the other is a pose for one opponent, which the engine cannot tell.
WIN_TESTS = {241, ROUND_STATE, MATCH_RESULT, 248}
# An entrance's last frames blend into the stance's first pose (the first chain's INTRO_SETTLE).
SETTLE = 48
# An entrance DR ends farther than this from the fighter's place (root distance of its last frame) is moved whole
# onto the place first (R200): DR cuts to the other fighter before it ends, the engine keeps the camera on him.
ENTRANCE_OFF_PLACE = 300
# R220: the frames of an entrance the round's start shows before the fight (fighter_round_start_move starts an
# entrance of 0x97 frames or more at its length - 0x95: its last 150 frames).
ENTRANCE_SHOWN = 150
NO_INPUT, HIT_LANDED, GOES_ON = 0x10, 1, 2      # an entry with no command; the engine's condition; the transition that keeps the frame
# The knock-out (R650): DR's test of a fighter with no life left, the engine's, and DR's alias of the fall its code
# asks for by number (the engine's 0xD66).
DR_KNOCKED_OUT, KNOCKED_OUT, FALL = 110, 61, 0x8019
GUARD_FROM = 0x8066                   # property: the reaction may guard from this frame
# DR lights a move's beam with property 0x80AD and puts it out with 0x80AE. The engine draws and sweeps
# a beam on a record whose first limb is the laser's (0x3F), the second byte its type: the trajectory measured
# for that move (the character's DR_PACK LASERS, its beams in engine.json).
BEAM_ON, BEAM_OFF, LASER_LIMB = 0x80AD, 0x80AE, 0x3F
# The engine's condition 84: none of the buttons of its value is held.
BUTTONS_UP = 84
# Bits 24-27 of a DR command, read in DR's command test: the buttons 1 to 4 that are not held (a state, not the
# moment they are let go: the fighter's input word has, beside the buttons just pressed and the buttons held,
# the buttons not held), whatever the command's direction and its buttons pressed ask. The mask is the value of
# the engine's condition 84. A command of one of these bits alone, with no button and no direction (a move held
# on a button that goes on when the button is let go), is the same test and an entry with no command (R123).
NOT_HELD = 0x0f00
# The high half of a DR command at 0x4000 to 0x4003 is no button mask but four tests of their own (the same
# code): no button just pressed, no button held, a button just pressed, a button held. 0x4001 is the only one
# the 34 files use (two entries): the engine's condition 84 on the four buttons. The three others have no entry.
NO_BUTTON_HELD, ALL_BUTTONS = 0x4001, 0xf
# DR's turning mode 0x21, which the engine has not: the two entries of the 34 files that take it go on into the
# moves of the charge (property CHARGE).
CHARGE_MODE = 0x21
TURN_SHARE = 40                         # in that mode the fighter turns, each frame, by the 40th of the angle left (measured)
SPEEDS = (DR.SPEED_SET, DR.SPEED_ADD, DR.SPEED_FLOOR)
# R206. DR's eight variables of a fighter, by their index in the conditions that
# test them (169 + i: at least, 177 + i: at most, 185 + i: equal): the properties that set one of the fighter's
# own, and those that change it otherwise. A move's property setting a variable to 0 that the file never sets
# to anything else and never tests changes nothing: dropped, counted.
VARIABLE_SET = {0x8042: 0, 0x8043: 1, 0x8044: 2, 0x8048: 3, 0x804E: 4, 0x804B: 5, 0x8053: 6, 0x805A: 7}
VARIABLE_CHANGE = {**{p: 3 for p in (0x8049, 0x804A)}, **{p: 4 for p in range(0x804F, 0x8053)},
                   **{p: 5 for p in (0x804C, 0x804D)}, **{p: 6 for p in range(0x8054, 0x805A)},
                   **{p: 7 for p in (0x805B, 0x805C)}}
VARIABLE_TESTS = (169, 177, 185)
# R17: a push curve's values past the engine's eight.
CURVE_VALUES = 8


def resampled(n, step, values):
    """R17: a push curve of more than CURVE_VALUES unequal values, as the engine's curve of the same travel over the
    same frames. Both games move a pushed fighter, each frame f, by step while f < n plus values[f]; the engine
    holds eight values. The frames past the eighth, up to the last that moves, take one constant step (their
    travel's mean, the constant part lengthened to the last of them); the first eight carry the rest, the
    rounding on the eighth."""
    moved = [step * (f < n) + (values[f] if f < len(values) else 0) for f in range(max(n, len(values)))]
    while moved and not moved[-1]: moved.pop()
    tail = moved[CURVE_VALUES:]
    if not tail: return 0, 0, moved
    constant = round(sum(tail) / len(tail))
    head = [x - constant for x in moved[:CURVE_VALUES]]
    head[-1] += sum(tail) - constant * len(tail)
    return len(moved), constant, head


class Cover:
    """What became of every object of the graph."""
    def __init__(self):
        self.counts = collections.Counter()
        self.items = collections.defaultdict(list)
        self.target = None                                  # the move the entry being translated leads to
        self.missed = collections.defaultdict(set)          # move -> (state, rule) of the entries to it not converted
        self.last = None                                    # the last (what, state, rule) counted

    def add(self, what, state, rule='', where='', why=''):
        self.counts[(what, state, rule)] += 1
        self.last = (what, state, rule)
        if what == 'entry' and state != 'converted' and self.target is not None: self.missed[self.target].add((state, rule))
        if state in ('unknown', 'to do') or (state == 'dropped' and what == 'move'):
            self.items[(what, state, rule)].append((where, why))


def rebase(poses, origin):
    """The poses with their root counted from the root of pose `origin` (heading and distance over the floor:
    channels 0 and 2); the height and the joints are kept."""
    import math
    turn = 65536 / (2 * math.pi)
    place = lambda p: (p[2] * math.sin(p[0] / turn), p[2] * math.cos(p[0] / turn))
    x0, z0 = place(origin)
    out, heading = [], origin[0]
    for p in poses:
        x, z = place(p)
        x, z = x - x0, z - z0
        distance = round(math.hypot(x, z))
        if distance: heading = round(math.atan2(x, z) * turn) & 0xffff
        out.append([heading, p[1], min(distance, 0xffff), *p[3:]])
    return out


def settle(poses, to, frames, straight=False):
    """Poses whose last frames blend into pose `to` (smoothstep, the last one is `to`): the root's turn,
    height and offset in a line, each row's world rotation by slerp (the first chain's dr_pack.settled).
    straight (R511): the place over the floor goes to `to`'s in a line. The turn (the direction the place lies in)
    and the offset blended apart draw an arc."""
    import math
    import dr_convert as X
    turn = 65536 / (2 * math.pi)
    place = lambda p: (p[2] * math.sin(p[0] / turn), p[2] * math.cos(p[0] / turn))
    frames = min(frames, len(poses) - 1)
    T, out, prev = X.ttt1_world(to), [list(p) for p in poses[:len(poses) - frames]], None
    for i in range(len(poses) - frames, len(poses)):
        p = poses[i]
        u = (i - (len(poses) - frames - 1)) / frames
        t = u * u * (3 - 2 * u)
        W = X.ttt1_world(p)
        j = X.ttt1_joints({r: X.slerp_matrix(W[r], T[r], t) for r in W}, prev); prev = j
        root = [int(round(X.s16(a) + t * X.s16(X.s16(b) - X.s16(a)))) & 0xffff for a, b in zip(p[:3], to[:3])]
        if straight:
            x, z = (a + t * (b - a) for a, b in zip(place(p), place(to)))
            root[2] = round(math.hypot(x, z))
            root[0] = round(math.atan2(x, z) * turn) & 0xffff if root[2] else out[-1][0]
        out.append([*root, *[int(round(v)) & 0xffff for v in j]])
    return out


class Assembly:
    def __init__(self, key, catalogue=None):
        self.key = key
        self.who = dr_profile.character(key)
        profile = dr_profile.profile(key, 'moveset').get('DR_PACK', {})
        self.me = profile.get('DR_CHARACTER')
        self.first_script = profile.get('MOVE_SCRIPTS')
        self.lasers = profile.get('LASERS', {})                 # DR move -> its beam's type
        self.faces = FACES.table(key)                           # DR move -> its face expressions (faces.tsv)
        self.heading_turns = set(profile.get('HEADING_TURNS', ()))   # moves entered a half turn round (entry())
        self.steps = set(profile.get('STEPS', ()))              # movements of the character's own the base takes in (R306)
        self._test_groups = {}                                  # DR move -> its entries' lists of tests (R186)
        self._opponents = {}                                    # id(pack entry) -> (entry, the keys it holds against) (R204)
        self.m = m = DR.Moveset(self.who['NAME'])
        self.radical = S.referent_radical(m, self.who['RADICAL'], catalogue, profile.get('BASE'))
        self.ref = T.Referent(self.radical, catalogue)
        self.clips = DR.Clips(key, self.who['NAME'])
        self.clips.warm(range(len(m.moves)))     # converting the clips is most of a build: on several processes
        # DR's playback speed baked into the clips and the frames, for a character whose profile says so.
        if profile.get('PLAYBACK_SPEED'): m.bake_playback(self.clips)
        self.plan = S.plan_for(self.ref, m, self.clips)
        self.heights = bool(profile.get('HEIGHTS'))
        if self.heights: S.dr_heights(self.plan)      # the base at DR's height (R305)
        self.cover = Cover()
        self.pk = P.Pack(self.ref)
        keep = sorted(self.plan.why)
        self.made = self.pk.take(keep, lambda i: (1, *self.plan.done[i]))
        self._ttt1_of = {rec: k for k, rec in self.made.items()}
        # DR move -> the base record that stands for it: by role first, then by twin, then turned.
        self.base_of = {}
        role = [(k, d) for k, d in self.plan.partner.items() if not self.plan.done[k][1].startswith('twin')]
        twins = [(k, d) for k, d in self.plan.partner.items() if self.plan.done[k][1].startswith('twin')]
        # Not the reactions the base's own hits bring along (the rising kicks' victims, TTT1's records whole): a DR
        # reaction that happens to be the same motion is DR's own record, not one of those.
        brought = self._brought()
        for k, d in role + twins + list(self.plan.turned.items()):
            if k not in brought: self.base_of.setdefault(d, self.made[k])
        self.partner = {self.made[k]: d for k, d in self.plan.partner.items()}     # base record -> the DR move dressing it
        # What each base record's TTT1 list asked to reach a TTT1 move of the character (the entries cut):
        # DR's move on the same command from the same place is a move too, not a movement of DR's own.
        self.cut = collections.defaultdict(set)
        for k, at in self.pk.dropped:
            e = self.ref.pack.cancels[k][at]
            self.cut[self.made[k]].add((e[0], e[1] >> 8))
        # R306: the character's own steps that TTT1's list has not (DR_PACK STEPS, by name). A12 leaves out the
        # movements the base has not; these carry moves of their own: their entries are kept on the base record, ahead
        # of the base's own on the same command (a base walk took it, and the moves behind never came). By name, not
        # by command: DR's list has other movements on the same command, and those stay the base's.
        self.steps = set(profile.get('STEPS', ()))
        self.entrance_names = profile.get('ENTRANCES')          # R308: the two entrances of round 1, by name
        self.own_turning = bool(profile.get('OWN_TURNING'))     # R310: its moves' own turning modes are kept
        # R311: a timed property at 0x8000 | n runs n frames after the entry into the move (DR's scheduler compares
        # n with the frames elapsed since then): read so for the characters whose profile says it.
        self.entry_frames = bool(profile.get('ENTRY_FRAMES'))
        self.opponent_moves = []          # R309: (source record, condition, limb, parry record, the attacker's record)
        self.rec_of = {}                  # DR move -> its own record
        # The base records that play TTT1's motion turned round from DR's, and the DR moves they stand for.
        self.turned_records = {self.made[k] for k in self.plan.turned if k in self.made}
        self.turned_moves = {d for k, d in self.plan.turned.items() if self.base_of.get(d) is self.made.get(k)}
        self.rows, self.curves = {}, {}
        self.air = {}                     # record -> (reaction record, vertical speed, push curve index): the in-air card
        self.todo = collections.deque()
        self.reached = self._reachable()
        self._sequences = {}
        self.four_buttons_first = bool(profile.get('FOUR_BUTTONS_FIRST'))    # R502
        self.air_speeds = dict(profile.get('AIR_SPEEDS') or {})              # R315
        self.mist_point = profile.get('MIST_POINT')                         # R503
        # R514: DR's end of a launcher's push as its victim is hit again in the air (the engine lets it run).
        if profile.get('AIR_HIT_ENDS_PUSH'): self.pk.marker |= P.AIR_HIT_ENDS_PUSH
        self.charge_from_start = bool(profile.get('CHARGE_FROM_START'))     # R513
        self.own_charge = self._charge_gesture() if profile.get('OWN_CHARGE') else frozenset()      # R515
        self.toes = bool(profile.get('TOES'))                               # R504
        self.victim_answers = bool(profile.get('VICTIM_ANSWERS'))           # R505
        self.entrances_in_time = bool(profile.get('ENTRANCES_IN_TIME'))     # R507
        self.lines_said_whole = profile.get('LINES_SAID_WHOLE', ())         # R409: sounds.py
        self.hit_glows = bool(profile.get('HIT_GLOWS'))                     # R408: spark()
        self.air_lifts = tuple(profile.get('AIR_LIFTS', ()))                # R410: hit_data()
        absent = [n for n in (*self.air_lifts, *([AIR_FALL] if self.air_lifts else ())) if n not in self.m.names]
        if absent: raise SystemExit(f'{key}: AIR_LIFTS names no move of DR: {absent}')
        self.entrance_off_place = profile.get('ENTRANCE_OFF_PLACE')          # R511
        self.stance = self.pk.neutral
        self._knock_outs()
        self._stance()
        self._base_lists()
        self._engine_moves()
        wins = self._ceremonies()
        self.win_poses = set(wins)          # their sounds start at frame 2 (sounds.py, R222)
        while self.todo: self._lists(*self.todo.popleft())
        # A win pose ends as the base's does: on the stance once its animation is over (DR's list ends it on
        # itself: its scene is over by then, the engine's goes on).
        for rec in wins: rec.cancels[-1][3:5] = [STANCE, 6]
        # An entrance ends on its last frame, the blend into the stance played whole.
        for rec in self.entrances:
            end = rec.cancels[-1]
            if end[0] == jmv.END and end[5]: end[5] = end[7] = len(rec.poses)
        if self.first_script is None: self.cover.add('sounds', 'to do', '3.2 sounds', key, 'no script ids for this character')
        else: self.pk.event_scripts, _ = SND.apply(self, self.first_script)
        self._ends()
        self._chain_long()
        self._throw_exits()
        self._charges()
        self._throw_follow_ups()
        self._body_turns(key)
        unused = [n for n in self.air_lifts if self.rec_of.get(self.m.by_name(n)) not in self.air]
        if unused: raise SystemExit(f'{key}: AIR_LIFTS names attacks that hit nobody or are not in the pack: {unused}')
        unused = set(self.air_speeds) - {self.m.names[rec.source[1]] for rec in self.air if rec.source[0] == 'dr'}
        if unused: raise ValueError(f'{key}: AIR_SPEEDS names moves with no in-air card: {sorted(unused)}')
        self.pk.air_cards = [(rec, reaction, speed, curve) for rec, (reaction, speed, curve) in self.air.items()]
        self.clips.save()

    def _body_turns(self, key):
        """R314: the records of the moves DR turns beyond their animation (body_turns.json) play them turned. Last:
        the turns a record's entries and its end ask (R108, R109) are read on the animation as DR reads them, on
        its hips, not on where the trunk went."""
        for move, turn in self.m.body_turns(self.clips, dr_profile.moveset_file(key, 'body_turns.json')).items():
            rec = self.rec_of.get(move)
            if rec is None: continue
            rec.poses = DR.turned(self.clips.X, rec.poses, *turn)
            self.cover.add('move', 'converted', 'R314', rec.note, "turned by DR's own turns of the body and the trunk")

    def _half_round(self, poses):
        """A clip turned half round about the fighter's place: its root's heading channel and its hips."""
        import numpy as np
        X, D = self.clips.X, np.diag([-1.0, 1.0, -1.0])
        out, prev = [], None
        for pose in poses:
            e = X.euler(D @ X.rotation([X.s16(c) for c in pose[3:6]]))
            e = e if prev is None else X.nearest(e, prev)
            prev = e
            out.append([(pose[0] + 0x8000) & 0xffff, pose[1], pose[2], *[int(round(v)) & 0xffff for v in e], *pose[6:]])
        return out

    def _throw_exits(self):
        """The end of a record made from DR turns the fighter by the turn its hips made during it,
        when DR gives no exit angle. The engine turns a fighter by the record's exit angle as it ends
        (fighter_cancel_step, every end); TTT1 gives each of its throws the turn of the hips between the last
        pose and the next record's first; DR gives it to some moves (Paul's Ul_tacUdeh_n 0x6022, the same as
        the hips' turn) and turns the others while they play (Paul's V_pljn_n, 1+3: about -24 500 in DR, 0
        written; its victim V_pljn_y, which lay down turned round from the base's lying state). Every record
        made from DR, not only the ones a throw leads into, its end on any record (the stance, a DR record, the base's floor states as the engine plays them: bit 7 of the end is a half turn
        already), by a transition that keeps the fighter's way (6). The turn: the yaw of the rotation from
        the hips' last pose to the next record's first (a lying body's forward points up)."""
        import math
        X = self.clips.X
        def yaw(a, b):
            A, B = X.ttt1_world(a)[0], X.ttt1_world(b)[0]
            R = B @ A.T
            return math.atan2(R[0, 2] - R[2, 0], R[0, 0] + R[2, 2])
        def end_turn(rec):
            """The turn the end of a record made from DR asks (65536 a turn), or None."""
            if rec.layer == 1 or rec.words[jmv.RECOVERY] >> 16 or not rec.poses or not rec.cancels: return None
            end = rec.cancels[-1]
            if end[0] != jmv.END or end[4] & 0x7f != 6: return None
            nxt = self.pk.neutral if end[3] == STANCE else end[3]
            if not isinstance(nxt, P.Rec) or not nxt.poses: return None
            turn = round(yaw(rec.poses[-1], nxt.poses[0]) / (2 * math.pi) * 65536)
            if end[4] & 0x80: turn += 0x8000                    # the engine takes a half turn off at the change
            return (turn + 32768) % 65536 - 32768
        # An attack DR turns half round while it plays (Paul's Co_AokilkL0, the low kick from the floor: DR
        # turns him at its frame 12, the kick lands at 20) faces the right way when it lands: its clip is played
        # turned half round (the root's heading channel and the hips, as the body stays where it is on the
        # screen) and every entry into it turns the fighter at the change (bit 7). With the exit angle (below)
        # instead, the engine took the fighter as facing away during the attack, and its body push (both moves
        # active, the fighters facing each other: at least 400) threw him back 300 units as the kick landed.
        alia = {d for d in self.pk.alia.values() if isinstance(d, P.Rec)}
        turned = []
        for rec in self.pk.recs:
            turn = end_turn(rec)
            if turn is None or abs(abs(turn) - 0x8000) > 0x1555 or not rec.words[jmv.ACTIVE] >> 8 & 255 or rec in alia: continue
            rec.poses = self._half_round(rec.poses)
            for r in self.pk.recs:
                for c in r.cancels:
                    if c[3] is rec: c[4] ^= 0x80
            turned.append(rec)
            # An entry that leaves it before its end turns him back: the move entered is not turned (a strike that
            # goes on into another move when it hits: the fighter flipped round at the change).
            for c in rec.cancels[:-1]:
                if c[3] is not rec: c[4] ^= 0x80
            self.cover.add('move', 'converted', 'R109', rec.note, 'turned half round, entered turned')
        # R406. Such an attack that goes on to another move (a string of them) turns the fighter at the change only
        # where the hips are more than a quarter turn apart between the pose left and the pose taken: from one turned
        # attack to the next, the half turn was counted twice and the second one went the wrong way.
        for rec in turned:
            for c in rec.cancels:
                to = self.pk.neutral if c[3] == STANCE else c[3]
                if c[0] == jmv.END or c[4] & 0x7f in GRABS or not isinstance(to, P.Rec) or not to.poses: continue
                left = min(max(c[7] or c[5], 1), len(rec.poses))
                # A change that goes on with the gesture takes the next move at the frame after the one left, not at its first.
                taken = min(left, len(to.poses) - 1) if c[4] & 0x7f == GOES_ON else 0
                gap = abs(yaw(rec.poses[left - 1], to.poses[taken]))
                kind = c[4] & 0x7f | (0x80 if gap > math.pi / 2 else 0)
                if kind != c[4]:
                    self.cover.add('entry turn', 'converted', 'R406', rec.note, f'-> {to.note}: hips {math.degrees(gap):.0f} degrees')
                c[4] = kind
        for rec in self.pk.recs:
            if rec.layer == 1 or rec.words[jmv.RECOVERY] >> 16 or not rec.poses or not rec.cancels: continue
            end = rec.cancels[-1]
            if end[0] != jmv.END or end[4] & 0x7f != 6: continue
            nxt = self.pk.neutral if end[3] == STANCE else end[3]
            if not isinstance(nxt, P.Rec) or not nxt.poses: continue
            turn = round(yaw(rec.poses[-1], nxt.poses[0]) / (2 * math.pi) * 65536)
            if end[4] & 0x80: turn += 0x8000                    # the engine takes a half turn off at the change
            turn = (turn + 32768) % 65536 - 32768
            if abs(turn) < 0x1555: continue                    # under 30 degrees: no turn
            rec.words[jmv.RECOVERY] = (rec.words[jmv.RECOVERY] & 0xffff) | (-turn & 0xffff) << 16
            self.cover.add('move', 'converted', 'R108', rec.note, f'exit angle {-turn & 0xffff:#x}')

    def _ends(self):
        """R195. A record made from DR names as its end the record its end entry starts. The engine blends a
        record's last frames into the first pose of the record named as its end (the low half of RECOVERY),
        whatever its end entry then starts: named the stance, a throw's victim whose end goes to one of DR's own
        lying states rose to the stance's height over its last frames and dropped again, and a fighter
        punching from the mount stood up during each punch. DR writes the same move in a move's `rest` field
        and in its end entry, and every record of the base names its end entry's record, whatever the entry's
        transition; a base record was named already when `rest` was one of the character's aliases."""
        for rec in self.rec_of.values():
            if rec.end != STANCE or not rec.cancels: continue
            end = rec.cancels[-1]
            if end[0] != jmv.END or not isinstance(end[3], P.Rec): continue
            rec.end = end[3]
            self.cover.add('move', 'converted', 'R195', rec.note, f'ends on {end[3].note}')

    def _chain_long(self):
        """A DR move of more than 255 frames (the engine's frame count is a byte) is cut into records
        chained by their end (R28), the first carrying the move's hits and sounds. R190: every entry, timed
        property, timer and change of attributes goes on the record that holds its frames, counted from that
        record's start (a window across a cut is shared); the end goes on the last record. The timed sounds
        past the first record are already in scripts of their own (sounds.py, R198). Then every window
        is clamped to the engine's byte."""
        parts = {}
        for rec in list(self.pk.recs):
            more = getattr(rec, 'more', None)
            rec.more = None
            if not more: continue
            whole, chain = rec.poses + more, [rec]
            while more:
                w = list(rec.words)
                w[jmv.ACTIVE] = 0
                w[jmv.FRAMES] &= 0xff
                nxt = P.Rec(w, more[:255], [], getattr(rec, 'later_sounds', {}).get(len(chain), []), [],
                            rec.provenance, rec.clip_id, rec.layer,
                            rec.source, 'R28', f'{rec.note}, from frame {255 * len(chain)}')
                nxt.row, nxt.near, nxt.threshold = 0, 0, 0
                self.pk.recs.append(nxt)
                self.cover.add('move', 'converted', 'R28', rec.note, f'from frame {255 * len(chain)}')
                chain.append(nxt)
                more = more[255:]
            parts[rec] = (chain, whole)
        for rec, (chain, _) in parts.items():
            entries, end, properties, after = rec.cancels[:-1], rec.cancels[-1], rec.properties, rec.end
            moved = 0
            for k, part in enumerate(chain):
                part.cancels = [x for e in entries if (x := self._part(e, k, chain))]
                if k: moved += len(part.cancels)
                # (a property that falls on the first frame of a next record: at its frame 2, R193)
                part.properties = [(max(f - 255 * k, 2) if k else f, v) for f, v in properties
                                   if 255 * k < f <= 255 * (k + 1) or (k == 0 and f <= 0)]
                # The end: on the last record, its window counted from that record's start (DR closes an end's
                # window at 255 whatever the move's length: up to the last frame).
                frame = lambda f: min(max(f - 255 * k, 1), 255) if f else 0
                last = [*end[:5], frame(end[5]), 255 if end[6] >= 255 else frame(end[6]), frame(end[7])]
                part.cancels.append(last if part is chain[-1] else [*end[:3], chain[k + 1], 6, *end[5:]])
                part.end = chain[k + 1] if part is not chain[-1] else after
            if moved: self.cover.add('entry', 'converted', 'R190', rec.note, f'{moved} entries past frame 255')
        for table in (self.pk.attribute_changes, self.pk.timers):
            for n, (rec, at, *rest) in enumerate(table):
                if rec in parts and at > 255:
                    k = min((at - 1) // 255, len(parts[rec][0]) - 1)
                    table[n] = (parts[rec][0][k], at - 255 * k, *rest)
        # A pair that pushes from a frame on goes on doing so in the records that follow the cut.
        for rec, at in list(self.pk.pair_pushes):
            if rec not in parts: continue
            chain = parts[rec][0]
            k = min((at - 1) // 255, len(chain) - 1)
            self.pk.pair_pushes.remove((rec, at))
            self.pk.pair_pushes += [(chain[k], at - 255 * k)] + [(part, 1) for part in chain[k + 1:]]
        # The two sides of a throw cut at the same frame: the thrower's next record is taken by the pairing
        # transition (33) and its row names the victim's next record, so the pair stays held (the engine
        # resets the hold on any other change). Neither side moves its anchor there (the flag that would
        # re-anchor a held side is cleared), so their poses go on from the clip's origin as before the cut.
        # Only a move the pack enters by the pairing transition: one the engine starts by itself (a win pose
        # whose row names the loser's move) holds nobody, and the transition would pair the two there.
        paired = set()
        pairs = {id(e[3]) for rec in self.pk.recs for e in rec.cancels if e[4] & 0x3f == THROW_PAIR}
        for rec, (chain, _) in parts.items():
            row = rec.row if isinstance(rec.row, P.Row) else None
            victim = row.victims[0] if row else None
            if victim not in parts or id(rec) not in pairs: continue
            other = parts[victim][0]
            for k in range(1, min(len(chain), len(other))):
                chain[k - 1].cancels[-1][4] = THROW_PAIR
                chain[k].row = P.Row([other[k], *row.victims[1:]], row.fields)
                for side in (chain[k], other[k]):
                    side.words[jmv.FLAGS] &= ~FOLLOWS_THROWER
                    paired.add(side)
            self.cover.add('move', 'converted', 'R190', rec.note, f'held through the cut with {victim.note}')
        # A record taken by the end of the one before (transition 6) is anchored where that one's root is
        # (the records made from DR keep the travel): its root is counted from there, not from the clip's origin.
        for rec, (chain, whole) in parts.items():
            for k, part in enumerate(chain[1:], 1):
                if part in paired: continue
                part.poses = rebase(part.poses, whole[255 * k - 1])
        for rec in self.pk.recs:
            for e in rec.cancels:
                if max(e[5:8]) > 255: e[5:8] = [min(x, 255) for x in e[5:8]]

    @staticmethod
    def _part(e, k, chain):
        """The part of entry e (window in the frames of the whole move) on record k of its chain, or None."""
        low, high, count = e[5:8]
        first, last = 255 * k + 1, 255 * (k + 1)
        if k and (high < first or low > last or not high): return None
        if not k and low > last: return None
        # An entry into the move itself that goes on from the frame it is at stays on this record; one that
        # starts the move again goes to its first record.
        target = chain[k] if e[3] is chain[0] and e[4] & 0x3f not in RESTARTS else e[3]
        frame = lambda f: min(max(f - 255 * k, 1), 255) if f else 0
        return [*e[:3], target, e[4], frame(max(low, first)) if low else 0, frame(min(high, last)), frame(count)]

    def _deaths(self):
        """The moves DR plays on a fighter with no life left: those its lists enter on that test, the fall its code
        asks for by number, and what each ends on. A death has no way out: nothing but an end in it and in
        all it goes on to (some throws also send a beaten victim to the ordinary floor states, which stay the
        base's)."""
        m = self.m
        found = {m.resolve(c.move) for i in range(len(m.moves)) if m.moves[i].cancels
                 for c in m.cancels(i) if any(x == DR_KNOCKED_OUT for x, _ in c.conditions)}
        out = set()
        for d in found | {m.resolve(FALL)}:
            chain = []
            while d < len(m.moves) and d != m.stance and d not in chain and d not in out:
                ways = list(m.cancels(d))
                if len(ways) != 1 or ways[0].command != DR.END: break
                chain.append(d)
                d = m.resolve(ways[0].move)
            else:
                if d in chain or d in out: out.update(chain)
        return out

    def _knock_outs(self):
        """R650. The knock-out is DR's from the fall to the end, not the base's. DR's falls end on a clip of their own
        (face down, the fighter holds his belly; on his back, DR's own pose), which the base has not: its
        fall, the same motion, ends on the still floor state. The base's records of these moves leave the base (each
        entry to them, and the engine's numbers that name them, go to DR's records).
        R651. A base record's own entry on the test of the knock-out gives way to the one of the DR move it stands
        for, the turned floor states included (the half turn is entry()'s). A base record that stands for no
        DR move, or for one without that entry, takes the one of DR's stance when it led to the fall."""
        m = self.m
        deaths = self._deaths()
        old = {self.made[k]: d for k, d in self.plan.partner.items() if d in deaths and k in self.made}
        self.base_deaths = {d for d in deaths if self.base_of.pop(d, None) is not None}
        knocked = lambda d: [c for c in m.cancels(d) if any(x == DR_KNOCKED_OUT for x, _ in c.conditions)]
        stands = {self.made[k]: d for k, d in [*self.plan.partner.items(), *self.plan.turned.items()] if k in self.made}
        stands[self.stance] = m.stance
        for rec in self.made.values():
            at = next((n for n, e in enumerate(rec.cancels) if e[0] == NO_INPUT and e[1] >> 8 == KNOCKED_OUT), None)
            if at is None: continue
            d = stands.get(rec)
            fall = old.get(rec.cancels[at][3]) == m.resolve(FALL)
            new = [e for c in knocked(d) if (e := self.entry(d, c, base=rec))] if d is not None else []
            if not new and fall: new = [e for c in knocked(m.stance) if (e := self.entry(m.stance, c, base=rec))]
            if not new: continue
            rec.cancels = [e for n, e in enumerate(rec.cancels) if n < at] + new + [
                e for e in rec.cancels[at + 1:] if not (e[0] == NO_INPUT and e[1] >> 8 == KNOCKED_OUT)]
            self.cover.add('entry', 'converted', 'R651', rec.note, f'-> {new[0][3].note}')
        for rec in self.made.values():
            if rec in old: continue
            for e in rec.cancels:
                if e[3] in old: e[3] = self.record(old[e[3]])
            if rec.end in old: rec.end = self.record(old[rec.end])
        for alias, rec in list(self.pk.alia.items()):
            if rec in old:
                self.pk.alia[alias] = self.record(old[rec])
                self.cover.add('engine number', 'converted', 'R650', m.names[old[rec]], f'0x{alias:X}')

    def half_turn_at_start(self, d):
        """True when DR move d turns its fighter a half turn on its first frame."""
        return any(pid == TURN_BY and value & 0xffff == 0x8000 and (frame & 0x3fff) <= 1
                   for frame, pid, value in self.m.properties(d)) if d < len(self.m.moves) else False

    def _brought(self):
        """The base records that are in the base only as the reaction of one of its hits, or as what such a
        reaction goes on to and nothing else leads to."""
        import re
        why, out = self.plan.why, set()
        for _ in range(len(why)):
            more = {k for k, w in why.items() if k not in out and (w.startswith('reaction of')
                    or ((found := re.search(r'of record (\d+)$', w)) and int(found.group(1)) in out))}
            if not more: break
            out |= more
        return out

    # ------------------------------------------------------------ the graph

    def hit_entries(self, i):
        """The hit list of move i: (conditions, damage word, reaction list address); the last has no condition."""
        a, out = self.m.moves[i].hits, []
        while a:
            req, damage, rx = struct.unpack_from('<III', self.m.mot, self.m.o(a))
            conds = [c for c in self.m.requirements(req) if c != (0, 0)]
            out.append((conds, damage, rx))
            if not conds: break
            a += 12
        return out

    def cells(self, rx):
        return struct.unpack_from('<15H', self.m.mot, self.m.o(rx) + CELLS)

    def _reachable(self):
        """Every DR move reached from the stance, the crouch and the base's DR moves, by entries this
        character can take."""
        m, seen = self.m, set()
        todo = [m.stance, m.crouch] + list(self.base_of)
        while todo:
            i = todo.pop()
            if i in seen or i >= len(m.moves): continue
            seen.add(i)
            for c in m.cancels(i):
                if C.translate(c.conditions, self.me).state == 'dropped': continue
                if c.word & 0x3c00 == TR.NO_CHANGE: continue
                todo.append(m.resolve(c.move))
            for _, _, rx in self.hit_entries(i):
                if m.moves[i].active_start or self.names_reaction(rx): todo += [m.resolve(d) for d in self.cells(rx)[1:]]
        return seen

    def hits(self, i):
        return bool(self.m.moves[i].active_start)

    # ------------------------------------------------------------ commands

    def sequence(self, steps, budget):
        """The pack's command of an input sequence: (buttons, keypad direction) per step."""
        words = (budget, *(b << 8 | d for b, d in steps), 0)
        if len(words) not in jmv.SEQUENCE_WORDS or not 1 <= budget <= jmv.INPUT_HISTORY: return None
        if words not in self._sequences:
            known = {tuple(w): c for c, w in self.pk.sequences.items()}
            if words in known: self._sequences[words] = known[words]
            else:
                command = max(self.pk.sequences, default=jmv.SEQUENCE - 1) + 1
                self.pk.sequences[command] = words
                self._sequences[words] = command
        return self._sequences[words]

    def command(self, c, name):
        """(the pack's command, None) or (None, why not)."""
        m = self.m
        low, high = c.command & 0xffff, c.command >> 16
        self.held = 0                    # the buttons the command wants held (the entry's condition takes them)
        self.released = 0                # the buttons the command wants let go (the same)
        if c.command == DR.END: return jmv.END, None
        if high == NO_BUTTON_HELD or high & NOT_HELD:
            # Buttons not held: the test goes to the entry's condition, the rest of the command is read as usual.
            self.released = ALL_BUTTONS if high == NO_BUTTON_HELD else (high & NOT_HELD) >> 8
            high = 0 if high == NO_BUTTON_HELD else high & ~NOT_HELD
            if low >= 0x8000: return None, f'command flags (0x{c.command:X})'
        if not high and low in (DR.DASH_FORWARD, DR.DASH_BACK): return 0xc000 + (low & 3), None
        if not high and low in (DR.SIDE_STEP_1, DR.SIDE_STEP_2): return None, 'A4'
        at, count = m.t['inputSequence']
        if not high and SEQUENCES <= low < SEQUENCES + count:
            window, _, n, inputs = struct.unpack_from('<BbHI', m.mot, m.o(at) + 8 * (low - SEQUENCES))
            steps, held = [], 0
            for k in range(n):
                word = m.u32(inputs + 4 * k)
                d, buttons, flags = word & 0xffff, word >> 16 & 15, word >> 20
                if d and d not in KEYPAD: return None, f'sequence step on several directions (0x{d:X})'
                if flags & STEP_HELD:
                    # A direction taken while buttons are held: the same buttons on every step, or no twin.
                    if buttons or flags & ~STEP_HELD or (steps and not held) or (held and held != flags & STEP_HELD):
                        return None, f'held buttons in a sequence step (0x{word:X})'
                    held = flags & STEP_HELD
                    steps.append((0, KEYPAD.get(d, 5))); continue
                if held: return None, f'held buttons in a sequence step (0x{word:X})'
                if flags not in ((0, STEP_PRESSED) if buttons else (STEP_DIRECTION,)):
                    return None, f'sequence step with flags (0x{word:X})'
                steps.append((buttons, KEYPAD.get(d, 5)))
            if not window: return None, 'sequence with no window'
            # R189: the engine reads a sequence in its input history (INPUT_HISTORY frames); a longer DR window is
            # cut to it.
            if window > jmv.INPUT_HISTORY: self.cover.add('sequence window', 'converted', 'R189', name, f'{window} frames')
            command = self.sequence(steps, min(window, jmv.INPUT_HISTORY))
            if command: self.held = held
            return (command, None) if command else (None, 'sequence out of the input history')
        if low >= 0x8000: return None, f'special command 0x{low:X}'
        if high & HELD and not high & 0xff00:
            if low & ~(0x3fe | EXACT): return None, f'direction bits 0x{low:X}'
            self.held = (high & HELD) >> 4
            return (low & 0x3fe) << 4 | 0x10, None
        if high & HELD or high & 0xff00 & ~(PRESSED | ANY): return None, f'command flags (0x{c.command:X})'
        if low & ~(0x3fe | EXACT): return None, f'direction bits 0x{low:X}'
        if self.released and high & 15 & self.released: return None, f'command flags (0x{c.command:X})'
        buttons, directions = high & 15, (low & 0x3fe) << 4
        if not buttons: return directions | 0x10, None
        return buttons | directions | (0x10 if high & ANY else 0), None

    # ------------------------------------------------------------ destinations

    def target(self, d):
        """What a DR move number is in the pack: the engine's stance, a base record, or its own record."""
        d = self.m.resolve(d)
        if d == self.m.stance: return STANCE
        if d in self.base_of: return self.base_of[d]
        return self.record(d)

    def record(self, i, layer=2):
        """The record of DR move i, made on first use (its list is written once the walk reaches it)."""
        if i in self.rec_of: return self.rec_of[i]
        m, mv = self.m, self.m.moves[i]
        name = m.names[i]
        try: poses = self.clips.poses(i)
        except Exception as e:
            self.cover.add('move', 'unknown', '', name, f'no animation ({e})')
            poses = [list(self.stance.poses[0])]
        more = poses[255:]                          # the frames past 255, records chained by their end
        poses = poses[:255]
        w = [0] * jmv.WORDS
        w[jmv.ATTRIBUTES] = self.attributes(mv, name)
        w[jmv.LEVEL] = (mv.level & 0xffff0000) | LEVELS.get(mv.level & 0xffff, mv.level & 0xffff)
        w[jmv.FLAGS] = self.flags(mv, name)
        if any(pid == NOT_CAUGHT and value for _, pid, value in m.properties(i)): w[jmv.FLAGS] |= NOT_CAUGHT_FLAG
        w[jmv.RECOVERY] = (mv.exit_angle & 0xffff) << 16
        w[jmv.FRAMES] = len(poses) | (mv.air_start & 255) << 8 | (mv.air_end & 255) << 16 | (mv.hold & 255) << 24
        w[jmv.LIMBS] = self.limbs(i)
        w[jmv.ACTIVE] = (mv.active_start & 255) << 8 | (mv.active_end & 255) << 16 | self.spark(i) << 24
        w[jmv.REACTION] = mv.spheres & 0xffff
        rec = P.Rec(w, poses, [], [], [], DR_PROVENANCE + 16 * i, DR_CLIP | self.clips.animation(i) & 0xffffff, layer,
                    ('dr', i), 'R8', name)
        rec.row = rec.near = 0
        rec.more = more
        self.rec_of[i] = rec
        self.pk.recs.append(rec)
        rest = m.resolve(mv.rest) if 0x8000 <= mv.rest < 0x8000 + DR.ALIASES else None
        rec.end = STANCE if rest in (None, m.stance) else self.base_of.get(rest, STANCE)
        damage = self.hit_data(i, rec)
        rec.words[jmv.DAMAGE] = (mv.push & 0xffff) << 16 | damage & 0xffff
        self.cover.add('move', 'converted', 'R8')
        self.todo.append((rec, i))
        return rec

    def attributes(self, mv, name):
        kind = mv.attributes >> 11 & 31
        if kind not in KINDS: self.cover.add('attributes', 'unknown', 'R41', name, f'window kind {kind}')
        return mv.attributes & ~(31 << 11) | KINDS.get(kind, kind) << 11

    def flags(self, mv, name):
        word, out = mv.flags & 0xffffffff, KEEPS_TRAVEL
        for bit in range(32):
            if not word >> bit & 1: continue
            if 1 << bit in FLAGS: out |= FLAGS[1 << bit]
            else: self.cover.add('flag', 'tolerated', 'R40', '', f'bit 0x{1 << bit:X}')
        return out

    def spark(self, i):
        """The strong-hit effect of an attack, by DR's rule, in the record's spare byte (the engine
        takes the record's answer instead of its own rule): 0x80 the rule is DR's, 1 lit on a hit, 2 lit
        on a clean hit. DR lights it when the hit entry's damage is 21 or more, whatever part is hit;
        the entry of a clean hit (within a distance) has its own damage."""
        if not self.m.moves[i].active_start: return 0
        hit = clean = None
        for conds, damage, _ in self.hit_entries(i):
            if not conds: hit = damage
            elif conds[0][0] == NEAR and clean is None: clean = damage
        if hit is None or hit >= 16384: return 0
        if self.hit_glows and self.glows_on_hit(i): return 0x83
        return 0x80 | int(hit >= 21) | int((clean if clean is not None else hit) >= 21) << 1

    def glows_on_hit(self, i):
        """R408 (HIT_GLOWS): the attack lights the fighter's own effect on its limb as soon as it touches, not guarded,
        whatever its damage: an entry under that condition alone whose properties hold 0x8019. The engine lights the
        strong-hit effect, which is that effect on a DR pack, at the touch."""
        return any([n for n, _ in c.conditions] == [TOUCHED] and any(p == HIT_GLOW for p, _ in c.properties) for c in self.m.cancels(i))

    def limbs(self, i):
        """The four hit limbs, DR's game bones as the engine's (the converter's joint rows)."""
        word, out = self.m.moves[i].limbs, []
        # R503 (DR_PACK MIST_POINT): the point a breath strikes from is no bone; the engine has its own limb for it, a
        # cloud with its hit and its sound. Without it the move had no limb and touched nobody.
        if self.mist_point and word & 0xff == self.mist_point and self.m.moves[i].active_end:
            self.cover.add('move', 'converted', 'R503', self.m.names[i], "strikes with the engine's cloud")
            return jmv.MIST_LIMB
        for k in range(4):
            point = word >> 8 * k & 0xff
            # R504 (DR_PACK TOES): a kick that strikes with the toe keeps its foot. Without a bone for the toe the knee
            # struck alone, short of the opponent.
            if self.toes and point in TOES:
                point = TOES[point]; self.cover.add('move', 'converted', 'R504', self.m.names[i], 'its toe strikes as its foot')
            out.append(POINT_BONES[point] if point in POINT_BONES else self.clips.bone(POINTS.get(point, point)))
        for k in (0, 2):                                   # an end point off the skeleton: the pair's start bone, swept
            if word >> 8 * k & 0xff and not out[k] and out[k + 1]: out[k], out[k + 1] = out[k + 1], 0
        return sum(b << 8 * k for k, b in enumerate(out))

    # ------------------------------------------------------------ hits and reactions

    def push_values(self, address):
        """A DR pushback: (frames of the constant step, the step, the values after it), or None."""
        if not address: return None
        n, step, count, ext = struct.unpack_from('<hhII', self.m.mot, self.m.o(address))
        return n, step, list(struct.unpack_from(f'<{count}h', self.m.mot, self.m.o(ext))) if count and ext else []

    def curve(self, address):
        """The push table index of a DR pushback (at most 8 values after the constant step)."""
        m = self.m
        if not address: return self._still()
        n, step, more = self.push_values(address)
        if len(more) > CURVE_VALUES and len(set(more[CURVE_VALUES:])) > 1:
            n, step, more = resampled(n, step, more)
            self.cover.add('push', 'converted', 'R17 resampled')
        elif len(more) > CURVE_VALUES:
            self.cover.add('push', 'converted', 'R17', f'{len(more)} values', f'values past the eighth: {sum(more[8:])} of travel')
        else: self.cover.add('push', 'converted', '2.4')
        data = struct.pack('<10h', n, step, *(more + [0] * 8)[:8])
        if not any(data): return self._still()
        if data not in self.curves:
            self.curves[data] = len(self.pk.push) // 2
            self.pk.push += data
        return self.curves[data]

    def _still(self):
        """No push in DR is a curve of zeros of its own. The row's index 0 is not 'no push' in the
        engine: it is the first curve of the table, TTT1's, and the victim went 560 further (b+4)."""
        data = bytes(20)
        if data not in self.curves:
            self.curves[data] = len(self.pk.push) // 2
            self.pk.push += data
        return self.curves[data]

    def cell(self, d, layer=3):
        """A reaction cell: the engine's stance, a base record, or the DR reaction's record."""
        d = self.m.resolve(d)
        if d >= len(self.m.moves) or d in (self.m.stance, self.m.resolve(0x8000 + DR.ALIASES - 1)): return STANCE
        if d in self.base_of: return self.base_of[d]
        return self.record(d, layer)

    def names_reaction(self, rx):
        """True when a reaction list names a move in one of its 14 cells (the last alias is the empty move)."""
        none = {self.m.resolve(0x8000 + DR.ALIASES - 1), 0}
        return any(self.m.resolve(d) not in none for d in self.cells(rx)[1:])

    def row(self, rx):
        if rx in self.rows: return self.rows[rx]
        m = self.m
        pushes = struct.unpack_from('<7I', m.mot, m.o(rx) + PUSHES)
        directions = struct.unpack_from('<6H', m.mot, m.o(rx) + DIRECTIONS)
        rotations = struct.unpack_from('<2I', m.mot, m.o(rx) + ROTATIONS)
        if any(rotations): self.cover.add('reaction list', 'unknown', '', hex(rx), 'body rotations')
        # The engine has one push for the front, the sides and the back: DR's side and back pushes, when they
        # differ, are dropped.
        if len({pushes[k] for k in (0, 1, 2, 3)}) > 1: self.cover.add('reaction list', 'dropped', 'A1')
        victims = [self.cell(d) for d in self.cells(rx)[1:]]
        # DR's side 1 is the engine's side 3. Both games take the quadrant of the victim's facing less
        # its angle to the attacker, from the same quarter turns, but their worlds are mirror images: the same
        # hit gives the angle the other sign (measured on one hit in both games, 2026-11-29). The engine's row
        # holds side 1 (busy1) then side 3 (busy3), as DR's list does: DR's two pairs swap.
        victims[4:6], victims[6:8] = victims[6:8], victims[4:6]
        fields = [directions[0], self.curve(pushes[0]), 0, self.curve(pushes[4]), directions[5], self.curve(pushes[5]),
                  self.curve(pushes[6])]
        self.rows[rx] = row = P.Row(victims, fields)
        self.cover.add('reaction list', 'converted', '2.3')
        return row

    def same_but_pushes(self, one, other):
        """Two reaction lists that differ by their pushbacks of a hit alone (the down and guard ones alike)."""
        m = self.m
        one, other = (m.mot[m.o(rx):m.o(rx) + CELLS + 30] for rx in (one, other))
        curves = lambda data: [self.push_values(p) for p in struct.unpack_from('<7I', data)[5:]]
        return one[DIRECTIONS:] == other[DIRECTIONS:] and curves(one) == curves(other)

    def same_counter(self, one, other):
        """Two reaction lists that do the same to a victim hit as he attacks, from the front: the two counter cells (3
        standing, 4 crouching), the counter pushback, no rotation. Returns the directions a counter hit is pushed
        in, the first list's and the other's, where the two pushes move him and differ; else None. False: not the same."""
        def read(rx):
            push = self.push_values(struct.unpack_from('<7I', self.m.mot, self.m.o(rx) + PUSHES)[4])
            return ([self.m.resolve(d) for d in self.cells(rx)[3:5]], push,
                    struct.unpack_from('<2Ih', self.m.mot, self.m.o(rx) + ROTATIONS),
                    struct.unpack_from('<h', self.m.mot, self.m.o(rx) + DIRECTIONS)[0])
        (*alike, mine), (*others, theirs) = read(one), read(other)
        if alike != others: return False
        push = alike[1]
        moves = push and (push[0] * push[1] or any(push[2]))
        return (mine, theirs) if moves and mine != theirs else None

    def hit_data(self, i, rec):
        """The record's row, clean-hit row and threshold; returns its damage word."""
        name = self.m.names[i]
        entries = self.hit_entries(i)
        if not entries: return 0
        conds, damage, rx = entries[-1]
        # A move that does not hit and names no reaction has no row (a throw's sides do not hit and
        # name the victim's move in their first cell).
        if not self.hits(i) and not self.names_reaction(rx): return damage
        rec.row = rec.near = self.row(rx)
        for conds, d, rx in entries[:-1]:
            numbers = [c for c, _ in conds]
            if numbers == [NEAR] and rec.near is rec.row:
                rec.near, rec.threshold = self.row(rx), conds[0][1]
                same = d & 0x3fff == round((damage & 0x3fff) * 1.5)
                self.cover.add('hit entry', 'converted', 'R14', name, '' if same else f'near damage {d & 0x3fff}, not 1.5 x {damage & 0x3fff}')
            elif numbers == [IN_AIR]:
                speed = struct.unpack_from('<h', self.m.mot, self.m.o(rx) + SPEED)[0]
                push = struct.unpack_from('<I', self.m.mot, self.m.o(rx) + PUSHES)[0]
                if name in self.air_speeds:
                    # R315 (DR_PACK AIR_SPEEDS): the profile's own vertical speed, for a victim the next hit of a string
                    # must find at DR's height: the engine moves him before it takes gravity off, DR after.
                    self.cover.add('hit entry', 'converted', 'R315', name, f'vertical speed {self.air_speeds[name]}, {speed} in DR')
                    speed = self.air_speeds[name]
                # The card of the move for a victim in the air. One card a move: the cell of a victim
                # hit from the front (the sides' cells, when they differ, are counted).
                cells = self.cells(rx)
                self.air[rec] = (self.cell(cells[1]), -speed, self.curve(push) or None)
                # front, the two sides, the back (cells 3 and 4 are the counter hit's)
                sides = len({self.m.resolve(cells[k]) for k in (1, 5, 7, 9)}) > 1
                self.cover.add('hit entry', 'converted', 'M1')
                if sides: self.cover.add('hit entry', 'tolerated', 'R26 sides', name, 'the sides have other reactions in the air: the front\'s is taken')
            elif sorted(numbers) == sorted([NEAR, IN_AIR]):
                # A clean hit on a victim in the air. The engine adds the two by itself (the air card
                # for the reaction, the near threshold for the damage): nothing more to write when the entry
                # names the air entry's reaction list and the near entry's damage.
                air = [x for x in entries[:-1] if [c for c, _ in x[0]] == [IN_AIR]]
                near = [x for x in entries[:-1] if [c for c, _ in x[0]] == [NEAR]]
                if air and near and air[0][2] == rx and near[0][1] == d and dict(near[0][0])[NEAR] == dict(conds)[NEAR]:
                    self.cover.add('hit entry', 'converted', 'R102')
                else: self.cover.add('hit entry', 'to do', 'R102', name, 'in the air and near: not the air entry and the near entry together')
            elif numbers == [CROUCHING] and d == damage and self.same_but_pushes(rx, entries[-1][2]):
                # R300. A crouching victim is pushed otherwise, all else alike. The engine has one push curve a
                # row, whatever the victim's stance: the ordinary entry's is taken for both.
                self.cover.add('hit entry', 'converted', 'R300 close', name, 'the push of a crouching victim: the ordinary entry\'s')
            elif numbers == [COUNTER_HIT] and d == damage and self.same_counter(rx, entries[-1][2]) is not False:
                # R500. An entry of its own for a counter hit, whose reaction to one is the ordinary entry's. The
                # engine takes a row's counter cells and counter push for a counter hit by itself: the ordinary
                # entry's row does what this one says. Its direction has one place a row: the ordinary hit's.
                turned = self.same_counter(rx, entries[-1][2])
                note = f'pushed at {turned[0]} in DR, {turned[1]} here' if turned else 'nothing lost from the front'
                self.cover.add('hit entry', 'converted', 'R500 close', name, f'a counter hit: the ordinary entry\'s row ({note})')
            elif set(numbers) & C.WALLS or C.WALL_VARIABLE in numbers: self.cover.add('hit entry', 'dropped', 'A2')
            elif set(numbers) & C.VARIABLES: self.cover.add('hit entry', 'to do', 'R23', name, f'under {numbers}')
            else: self.cover.add('hit entry', 'unknown', '', name, f'under {numbers}')
        if name in self.air_lifts:
            # R410 (AIR_LIFTS). No entry of its own for a victim in the air: DR lifts him again on its ordinary fall. The
            # engine reads the way the limb goes, and one that comes down slams him to the floor: a card with that
            # fall and no speed of its own keeps him on the engine's arc.
            if rec in self.air: raise SystemExit(f'AIR_LIFTS: {name} has an entry of its own for a victim in the air')
            self.air[rec] = (self.cell(self.m.by_name(AIR_FALL)), 0, None)
            self.cover.add('hit entry', 'converted', 'R410', name, 'a victim in the air is lifted, not slammed')
        self.cover.add('hit entry', 'converted', '2.3')
        return damage

    # ------------------------------------------------------------ cancel lists

    def covered_in_air(self, source, c):
        """R501: entry c is held to an opponent in the air alone (289, no test of the engine), and the same list has
        the same entry (command, destination, transition, window, options, properties) for an opponent who is not down
        (102), which one in the air is not either."""
        if [x for x, _ in c.conditions] != [IN_AIR]: return False
        m = self.m
        shape = lambda x: (x.command, m.resolve(x.move), x.word, x.start, x.end, x.frame, x.options, tuple(x.properties))
        return any([n for n, _ in x.conditions] == [NOT_DOWN] and shape(x) == shape(c) for x in m.cancels(source))

    def entry(self, source, c, base=None):
        """The pack entry of DR entry c of move `source`, or None (dropped, to do or unknown: counted)."""
        m, cover = self.m, self.cover
        where = m.names[source]
        d = m.resolve(c.move)
        cover.target = d
        name = m.names[d] if d < len(m.moves) else f'#{d}'
        v = C.translate(c.conditions, self.me)
        if v.state == 'dropped':
            cover.add('entry', 'dropped', v.rule); return None
        kind, how = TR.kind(c.word)
        rule = ''
        if how == 'carrier':
            cover.add('entry', 'to do' if c.properties else 'dropped', 'R33', where, f'properties {[hex(p) for p, _ in c.properties]}')
            return None
        if v.state == 'unknown' and self.covered_in_air(source, c):
            cover.add('entry', 'dropped', 'R501', where, f'-> {name}: the opponent in the air, taken by the entry for one not down'); return None
        if v.state == 'unknown':
            cover.add('entry', 'to do' if v.rule in ('R20', 'R22', 'R21') else 'unknown', v.rule, where, f'-> {name}: {"; ".join(v.notes)}')
            return None
        if v.variable and (v.variable[0] != TIMER_TEST or v.condition):
            cover.add('entry', 'to do', 'R23', where, f'-> {name}: variable test {v.variable}'); return None
        if d >= len(m.moves):
            cover.add('entry', 'unknown', '', where, f'destination {d}'); return None
        command, why = self.command(c, name)
        condition, parameter = v.condition, v.parameter
        if v.variable: condition, parameter = TIMER_AT_LEAST, v.variable[1]
        groups = None
        if v.tests and not v.variable:
            # R186: a set of tests no condition of the engine covers is a list of the pack. Entries of one DR
            # list that are the same entry but for one test are one entry, that test a group of the list.
            groups = self.test_groups(source).get(id(c))
            if groups is None:
                cover.add('entry', 'converted', 'R186 in a group', where, f'-> {name}'); return None
        if self.held:
            # Buttons held: the entry beside it that takes the same buttons pressed, to the same move in the same
            # frames, stands for it, when it is one this character can take (a list common to all the characters
            # has both, each for some of them). Without one the engine's test of buttons held (88) takes the
            # entry's condition; an entry that has tests of its own takes the engine's list of tests, 88 one more.
            held = self.held
            twin = c.command & 0xffff < 0x8000 and any(
                x is not c and m.resolve(x.move) == d and x.command & 0xffff < 0x8000 and x.command >> 16 & PRESSED
                and x.command >> 16 & 15 & held and x.start <= c.end and c.start <= x.end
                and C.translate(x.conditions, self.me).state != 'dropped' for x in m.cancels(source))
            if twin:
                cover.add('entry', 'dropped', 'R54', where, f'-> {name}: buttons held'); return None
            if not condition: condition, parameter = BUTTONS_HELD, held
            else:
                if groups is None and (condition >= C.CONDITION_LIST or condition in C.CONTACT_TESTS):
                    cover.add('entry', 'to do', 'R54', where, f'-> {name}: buttons held and the test {condition}')
                    return None
                groups = tuple(sorted((groups or (((condition, parameter),),)) + (((BUTTONS_HELD, held),),)))
                condition, parameter = C.CONDITION_LIST, 0
        if self.released:
            # Buttons let go: an entry with no command on the engine's test of the buttons let go (84); an entry that
            # already has a test of its own waits (one condition an entry).
            if condition:
                cover.add('entry', 'to do', 'R123', where, f'-> {name}: buttons released and the test {condition}')
                return None
            condition, parameter = BUTTONS_UP, self.released
        if command is None and why.startswith('held buttons'):
            cover.add('entry', 'to do', 'R54', where, f'-> {name}: {why}')
            return None
        if command is None:
            cover.add('entry', 'dropped' if why == 'A4' else 'unknown', why if why == 'A4' else '', where, f'-> {name}: {why}')
            return None
        moving = command in jmv.AUTOMATIC or (command < 0x8000 and not command & 0xf and command & ~0x1f)
        if d != m.stance and d not in self.base_of and moving and base is not None and not self.hits(d) \
                and (command, v.condition) not in self.cut[base] and name not in self.steps:
            # A movement DR has and the base has not (turns, side walk): the base moves its own way. Not a
            # move TTT1 too enters by this direction from here (the crouch dash): that one is the character's.
            # Nor a step the profile names (R306, DR_PACK STEPS): it carries moves of the character's own.
            cover.add('entry', 'dropped', 'A12', where, f'-> {name}'); return None
        if base is not None and (d == m.stance or d in self.base_of):
            cover.add('entry', 'dropped', 'R4'); return None                      # the base's own entries lead there
        if kind is None and how == 'end marker':
            cover.add('entry', 'dropped', 'R30', where, f'-> {name}: no transition word'); return None
        if kind is None and d == source and c.word & 0x3c00 == 0x400 and 0x21 <= c.word & 0x3f <= 0x37:
            # The move goes on as itself and only takes one of DR's turning modes the engine has not (0x25:
            # the block poses of a parry). Nothing to write: the pose plays in the mode it was entered with.
            cover.add('entry', 'dropped', 'R30', where, f'-> {name}: only sets turning mode 0x{c.word & 0x3f:X}'); return None
        if kind is None and c.word & 0x3f == SIDE_WALK:
            cover.add('entry', 'dropped', 'A12', where, f'-> {name}'); return None
        if source in self.own_charge and d in self.own_charge:
            # R515: inside the gesture of the character's own charge, one animation that goes on.
            if d == source: cover.add('entry', 'dropped', 'R515', where, f'-> {name}: goes on as itself'); return None
            kind, how, rule = GOES_ON, 'exact' if kind == GOES_ON else 'close', 'R515'
        if kind is None and c.word & 0x3f == CHARGE_MODE and any(pid == CHARGE for _, pid, _ in m.properties(d)):
            # The charge is the base's: its TTT1 record, dressed by DR's animation when it is the same motion.
            cover.add('entry', 'dropped', 'R184', where, f'-> {name}: the charge is the one of the base'); return None
        if kind is None and d != source:
            # R202: DR's turning modes 0x22 to 0x25 into another move follow the opponent as the engine does.
            follow, why = TR.follow(c.word)
            if follow is not None: kind, how, rule = follow, why, 'R202'
        if kind is None:
            cover.add('entry', 'unknown', 'R30', where, f'-> {name}: transition word 0x{c.word:X} ({how})'); return None
        if self.own_turning and kind in RESTARTS_FROM_ONE and d < len(m.moves) and d != m.stance and d not in self.base_of:
            # R310: a move that sets its turning mode on frame 1 follows the opponent in that mode.
            mode = next((value for frame, pid, value in m.properties(d) if pid == TURNING_MODE and frame == 1), None)
            if isinstance(TR.START.get(mode), int) and TR.START[mode] != kind:
                kind = TR.START[mode]
                cover.add('entry turn', 'converted', 'R310', where, f'-> {name}: turning mode {mode} of its first frame')
        low, high, count = c.start, c.end, c.frame
        if v.counter:                                                               # the move's frame counter
            test, n = v.counter
            if test == 92: high = min(high, max(n - 1, 1))
            elif test == 91: low = max(low, n)
            else: low = high = n
        if v.rule.startswith('R22') and v.condition != C.HIT_TAKEN and parameter:
            # The limb the caught attack strikes with: DR's hit point, as the engine's bone (as limbs()).
            parameter = POINT_BONES[parameter] if parameter in POINT_BONES else self.clips.bone(POINTS.get(parameter, parameter))
            if not parameter:
                cover.add('entry', 'to do', 'R22', where, f'-> {name}: limb {v.parameter} has no bone'); return None
        if v.rule.startswith('R22') and kind & 0x3f not in GRABS and d < len(m.moves) and d != m.stance and d not in self.base_of:
            self.record(d).words[jmv.ACTIVE] |= ENDS_THE_ATTACK
        left = []
        for pid, value in c.properties:
            if pid == OPPONENT_MOVE and v.rule.startswith('R22') and v.condition != C.HIT_TAKEN and parameter:
                attacker = self.cell(value)
                if attacker is not STANCE:
                    self.opponent_moves.append((source, condition << 8, parameter, self.target(d), attacker))
                    cover.add('entry property', 'converted', 'R309', where, f'-> {name}: the attacker plays {m.names[m.resolve(value)]}')
                    continue
            left.append(pid)
        if left: cover.add('entry property', 'to do', 'R24', where, f'-> {name}: {[hex(p) for p in left]}')
        cover.add('entry', 'converted', v.rule or rule or ('R30' if how == 'exact' else 'R30 close'))
        # A base record that keeps TTT1's motion where DR's is the same motion a half turn round (the
        # face-down states) starts turned from where a DR move ends: the fighter turns with the change
        # (the engine's bit 7 of the transition: its heading less a half turn), in or out of such a record.
        if (d in self.turned_moves) != (base is not None and base in self.turned_records): kind ^= 0x80
        # A move DR turns half round as it starts: the change into it turns the fighter (bit 7).
        # Not into a base record: it plays TTT1's motion, the test above decides there.
        # A move DR has the fighter play facing the opponent it went over (Devil Jin's dive after his flight
        # passes over the opponent and keeps its heading: DR keeps the flight's turning mode, the engine has not it)
        # is entered a half turn round, the character's own list (DR_PACK HEADING_TURNS, read in DR's Command List).
        # One half turn when both say so.
        # R191: DR's half turn at the first frame is a turn of the fighter only where the hips are half round
        # between the pose left and the pose taken; elsewhere it is the heading DR's walls read (R188).
        turn = d != m.stance and d not in self.base_of and self.half_turn_at_start(d)
        if turn:
            hips = self.hips_turn(source, c, d)
            turn = hips is not None and abs(abs(hips) - 180) <= 45
            cover.add('entry turn', 'converted' if turn else 'dropped', 'R191', where,
                      f'-> {name}: hips ' + ('not measured' if hips is None else f'{hips:+.1f} degrees'))
        if turn or m.names[d] in self.heading_turns:
            kind ^= 0x80
        if groups is not None:
            if groups not in self.pk.condition_lists: self.pk.condition_lists.append(groups)
            parameter = self.pk.condition_lists.index(groups)
        # The window as DR gives it: _chain_long puts it on the record that holds its frames, then clamps.
        out = [command, condition << 8, parameter, self.target(d), kind, low, high, count]
        if v.opponents: self._opponents[id(out)] = (out, v.opponents)
        return out

    def _per_key(self, rec, entries):
        """R204: an entry held against a DR character is made once for each of the engine's moveset keys that
        character is, each with its row of the engine's rule on the opponent (fragment DYNC: the key and
        OPPONENT_APPLIED), in DR's order. DR's list names one character an entry; the same entry for two numbers
        that are one key in the game (Jin and Devil Jin, a number twice) is made once."""
        out, made = [], set()
        for e in entries:
            held = self._opponents.pop(id(e), None)
            if held is None or held[0] is not e:
                out.append(e); continue
            for key in held[1]:
                shape = (tuple(e), key)
                if shape in made:
                    self.cover.add('entry', 'dropped', 'R204', rec.note, 'the same entry for the same key'); continue
                made.add(shape)
                copy = list(e)
                self.pk.dync.append((rec, copy, key | C.OPPONENT_APPLIED))
                out.append(copy)
        return out

    def test_groups(self, source):
        """For the entries of DR move `source` that take the engine's list of tests (R186): id(entry) -> the
        groups of its list, a tuple of sorted tuples of (condition, parameter). Entries that are one entry but
        for one test (same command, destination, transition, window, options and properties, and nothing
        between them but entries to that destination by that command and transition) share a list where that
        test is a group of their tests: the first of them is in the result, the others are not."""
        if source not in self._test_groups:
            m, out = self.m, {}
            entries = m.cancels(source)
            tests = [C.translate(x.conditions, self.me) for x in entries]
            tests = [v.tests if v.state == 'kept' and not v.variable else () for v in tests]
            way = lambda x: (x.command, m.resolve(x.move), x.word)
            shape = lambda x: way(x) + (x.start, x.end, x.frame, x.options, tuple(x.properties))
            taken = set()
            for i, c in enumerate(entries):
                if not tests[i] or i in taken: continue
                best = []
                for t in tests[i]:
                    rest = sorted(x for x in tests[i] if x != t)
                    twins = []
                    for k in range(i + 1, len(entries)):
                        if way(entries[k]) != way(c): break
                        if k in taken or shape(entries[k]) != shape(c) or len(tests[k]) != len(tests[i]): continue
                        other = [x for x in tests[k] if x not in rest]
                        if len(other) == 1 and sorted(rest + other) == sorted(tests[k]): twins.append((k, other[0]))
                    if twins and len(twins) + 1 > len(best): best = [(i, t)] + twins
                taken.update(k for k, _ in best)
                alternatives = tuple(sorted({t for _, t in best}))
                out[id(c)] = tuple(sorted([(x,) for x in tests[i] if not best or x != best[0][1]]
                                          + ([alternatives] if best else [])))
            self._test_groups[source] = out
        return self._test_groups[source]

    def hips_turn(self, source, c, d):
        """The turn of the hips, in degrees, from the pose DR move `source` plays as entry c leaves it (its last
        pose for the end entry, the frame of the change otherwise) to the first pose of move d."""
        import math
        X = self.clips.X
        try: a, b = self.clips.poses(source), self.clips.poses(d)
        except Exception: return None
        if not a or not b: return None
        at = len(a) if c.command == DR.END else min(max(c.frame or c.start, 1), len(a))
        A, B = X.ttt1_world(a[at - 1])[0], X.ttt1_world(b[0])[0]
        R = B @ A.T
        return math.degrees(math.atan2(R[0, 2] - R[2, 0], R[0, 0] + R[2, 2]))

    def guards(self, i, rec):
        """A reaction that may guard from frame n takes the engine's entry for it, on frame n - 1."""
        out = []
        for frame, pid, value in self.m.properties(i):
            if pid != GUARD_FROM: continue
            # Bit 15 of the frame is DR's "from the start" (as for the attributes from a frame on), bit 14 a flag.
            at = 1 if frame & 0x8000 else max((frame & 0x3fff) - 1, 1)
            out.append([0x10, 0, 0, rec, 27 if value == 2 else 26, at, at, 0])
            self.cover.add('property', 'converted', 'R32')
        return out

    def _lists(self, rec, i):
        """The cancel list of a record made from DR move i: DR's entries in DR's order, the end last."""
        entries, end, ended = [], None, None
        for c in self.m.cancels(i):
            e = self.entry(i, c)
            if e is None:
                if c.command == DR.END: ended = self.cover.last
                continue
            if e[0] == jmv.END: end = e
            else: entries.append(e)
        if end is None:
            # The move DR goes on to is one a rule leaves out (the walk round the opponent): the move
            # ends on the stance, and the entry is already counted under that rule. Anything else is unknown.
            if not ended or ended[1] != 'dropped':
                self.cover.add('entry', 'unknown', '', self.m.names[i], 'no end entry: ends on the stance')
            end = [jmv.END, 0, 0, STANCE, 6, 0, 0, 0]
        rec.cancels = self.guards(i, rec) + self._per_key(rec, entries) + [end]
        self._properties(i, rec)
        if self.m.names[i] in self.faces:
            rec.properties += FACES.properties(self.faces[self.m.names[i]], self.m.moves[i].frames)
            self.cover.add('property', 'converted', 'face expressions', self.m.names[i])

    @property
    def idle_variables(self):
        """R206: the indices of the fighter's variables its DR file sets to 0 alone (never to another value, never
        changed otherwise) and never tests, in any move, entry or hit list."""
        if getattr(self, '_idle_variables', None) is None:
            m, written, tested = self.m, set(), set()
            def look(pid, value):
                if pid in VARIABLE_SET and value & 0xffff: written.add(VARIABLE_SET[pid])
                if pid in VARIABLE_CHANGE: written.add(VARIABLE_CHANGE[pid])
            def test(c):
                for t in VARIABLE_TESTS:
                    if t <= c < t + 8: tested.add(c - t)
            for i in range(len(m.moves)):
                for _, pid, value in m.properties(i): look(pid, value)
                for c in m.cancels(i) if m.moves[i].cancels else ():
                    for x, p in c.requirements:
                        if x >= 0x8000: look(x, p)
                        else: test(x)
                for conds, _, _ in self.hit_entries(i):
                    for x, p in conds:
                        if x >= 0x8000: look(x, p)
                        else: test(x)
            self._idle_variables = set(range(8)) - written - tested
        return self._idle_variables

    def _beam_twin(self, i):
        """R209: the beam of a move with none measured, when a measured move is the same laser: the same animation,
        the same hit limbs, the same active frames, the beam lit and put out on the same frames (a copy of a move
        that differs only by its list or its reaction). None otherwise."""
        m = self.m
        def shape(k):
            mv = m.moves[k]
            return (mv.anim, mv.limbs, mv.active_start, mv.active_end,
                    tuple((f, pid) for f, pid, _ in m.properties(k) if pid in (BEAM_ON, BEAM_OFF)))
        mine = shape(i)
        return next((kind for other, kind in self.lasers.items() if other in m.names and shape(m.by_name(other)) == mine), None)

    def _properties(self, i, rec):
        """The move's timed properties, each by its class (PROPERTY_CLASSES)."""
        name = self.m.names[i]
        for frame, pid, value in self.m.properties(i):
            if pid == GUARD_FROM: continue
            if pid == ATTRIBUTES_FROM:
                # The move's attributes from this frame on (bit 14 of the frame is a flag, bit 15 the start).
                at = 1 if frame & 0x8000 else max(frame & 0x3fff, 1)
                kind = value >> 11 & 31
                value = value & ~(31 << 11) | KINDS.get(kind, kind) << 11
                # From the first frame: the record's own attributes (the engine sets them as the move starts).
                if at == 1: rec.words[jmv.ATTRIBUTES] = value
                else: self.pk.attribute_changes.append((rec, at, value))
            if pid in (TIMER_SET, TIMER_SET_OTHER):
                at = 1 if frame & 0x8000 else max(frame & 0x3fff, 1)
                self.pk.timers.append((rec, at, value & 0x7fff, int(pid == TIMER_SET_OTHER)))
                self.cover.add('property', 'converted', 'R23 timer')
                continue
            if pid == PAIR_PUSHES:
                # R192. DR marks, each frame, the two fighters of a held pair, and bodies so marked do not push
                # each other; this property, "every frame from n on", drops the mark of both while the throw
                # goes on. The engine has the same mark: the pack's PUSH rows drop it from that frame on.
                form, at = frame & 0xe000, max(frame & 0x1fff, 1)
                if form != 0x4000 or value != 1: self.cover.add('property', 'to do', 'R192', name, f'0x{pid:X} at 0x{frame:X} = {value}')
                elif at > self.m.moves[i].frames: self.cover.add('property', 'dropped', 'R192', name, f'from frame {at}, past the end of the move')
                else:
                    self.pk.pair_pushes.append((rec, at))
                    self.cover.add('property', 'converted', 'R192')
                continue
            if pid == BLEND_LENGTH:
                if frame & 0x8000 and frame & 0x3fff <= 1 and 0 <= value <= 255:
                    self.pk.blends.append((rec, value))
                    self.cover.add('property', 'converted', 'M70')
                else: self.cover.add('property', 'to do', 'M70', name, f'0x{pid:X} at 0x{frame:X} = {value}')
                continue
            if pid == PAIR_MOVES:
                # R192. DR's flag "the two of a pair are moved together at the stage's limits", put out at a
                # frame. The engine moves a pair together only where its play area ends, which an ordinary
                # fight never reaches (its stages have no wall): nothing to put out.
                self.cover.add('property', 'dropped', 'R192', '', f'0x{pid:X}')
                continue
            if pid in (BEAM_ON, BEAM_OFF):
                # The beam is the engine's, over the record's active frames (or the frames its type
                # gives), so only the lighting says something: the record's limbs become the laser's.
                kind = self.lasers.get(name) or self._beam_twin(i)
                if not kind:
                    self.cover.add('property', 'to do', 'R122', name, f'0x{pid:X}: no beam measured for this move')
                    continue
                if pid == BEAM_ON: rec.words[jmv.LIMBS] = LASER_LIMB | kind << 8
                self.cover.add('property', 'converted', 'R122' if name in self.lasers else 'R209',
                               '' if name in self.lasers else name)
                continue
            if pid in (DAMAGE_DEALT, DAMAGE_TAKEN):
                # Scripted damage to the opponent: the engine's property 11 at the same frame; to oneself: 12.
                # R193: the engine plays a timed property on the frame that passes it, never on a record's
                # first frame (its frame before is the last one of the record left): a damage of frame 1 is
                # written at frame 2.
                at = frame if 0 < frame < 0x8000 else 1
                if at < 2: self.cover.add('property', 'converted', 'R193', name, 'damage of frame 1 at frame 2')
                rec.properties.append((max(at, 2), (11 if pid == DAMAGE_DEALT else 12) << 8 | value & 0xff))
                self.cover.add('property', 'converted', '3.2 damage')
                continue
            if pid in BONE_HIGH and 0 < frame < 0x8000: pid, value = BONE_HIGH[pid], value >> 8
            if (pid in BONE_EFFECTS or pid in PLAIN_EFFECTS) and 0 < frame < 0x8000:
                # A spark on one of the fighter's own bones (a throw's blows land without a hit test:
                # DR lights them by this property), the dust of a body that lands: the engine's properties
                # 8 (its value the bone, as the hit limbs are numbered) and 4, at the same frame.
                # The same way, the fighter's own strong-hit effect on a bone (6), the other fighter's
                # (7), the dust on a bone (10), the camera's shakes (1 to 3).
                if pid in PLAIN_EFFECTS: rec.properties.append((frame, PLAIN_EFFECTS[pid] << 8))
                else:
                    bone = POINT_BONES[value] if value in POINT_BONES else self.clips.bone(POINTS.get(value, value))
                    prop = BONE_EFFECTS[pid] << 8 | bone & 0xff
                    rec.properties.append((frame, prop))
                    if BONE_EFFECTS[pid] == STRONG_EFFECT and POSE_NAME.search(name):
                        rec.properties += [(frame + k, prop) for k in RELIGHT if frame + k < self.m.moves[i].frames]
                self.cover.add('property', 'converted', '3.2 effects')
                continue
            if pid == TURN_BY:
                # A turn: at the first frame by the transition into the move; a turn by 0 is no turn; a half turn
                # later in the move is not written. Any other angle is no turn of the fighter: DR keeps there the
                # heading its response to a wall reads (the way a thrown body flies), and the engine has no wall.
                if not value & 0xffff: self.cover.add('property', 'dropped', 'R106', name, 'a turn by 0')
                elif value & 0xffff == 0x8000 and (frame & 0x3fff) <= 1: self.cover.add('property', 'converted', 'R106')
                elif value & 0xffff == 0x8000:
                    self.cover.add('property', 'to do', 'R106', name, f'a turn by 0x{value & 0xffff:X} at frame {frame & 0x3fff}')
                else: self.cover.add('property', 'dropped', 'R188', name, f'the heading the walls read, 0x{value & 0xffff:X}')
                continue
            if pid in SPEEDS and (i in self.m.baked or i in self.m.unbaked):
                # The playback speed: baked into the record's clip and frames (dr.py bake_playback), or waiting.
                if i in self.m.baked: self.cover.add('property', 'converted', 'R25')
                else: self.cover.add('property', 'to do', 'R25', name, f'0x{pid:X}: {self.m.unbaked[i]}')
                continue
            if pid in VARIABLE_SET and not value & 0xffff and VARIABLE_SET[pid] in self.idle_variables:
                self.cover.add('property', 'dropped', 'R206', name, f'0x{pid:X} = 0: variable {VARIABLE_SET[pid] + 1} never set otherwise nor tested')
                continue
            state, rule = PROPERTY_CLASSES.get(pid, ('unknown', ''))
            self.cover.add('property', state, rule, name if state in ('unknown', 'to do') else '', f'0x{pid:X}')
        rec.properties.sort()

    def _throw_follow_ups(self):
        """R230. The reaction to an attack a throw goes on with, on a victim the throw's own clip holds turned
        round. In both games a throw's victim has the thrower's direction and its clip turns the body to face
        him. As a hit takes a fighter out of a move, DR adds to his direction the turn that move's animation
        had made: the victim faces the attacker, and falls feet to him. The engine keeps the direction and
        starts the reaction on it, back to the attacker: the body turned half round on the hit and fell head to him.
        The attack's air card names a copy of the reaction whose clip is turned half round, and every way out of
        the copy turns the fighter at the change (bit 7), so what follows has DR's direction. Only an attack that
        nothing but a throw leads to (its victim is always that throw's), when the two poses at the hit are a
        half turn apart, give or take 30 degrees."""
        import math
        X = self.clips.X
        made = lambda r: isinstance(r, P.Rec) and r.layer != 1 and r.poses
        pairs = {id(e[3]) for r in self.pk.recs for e in r.cancels if e[4] & 0x3f == THROW_PAIR}
        copies = {}
        for attack, (reaction, speed, curve) in list(self.air.items()):
            into = [(r, e) for r in self.pk.recs for e in r.cancels if e[3] is attack]
            if not into or not made(reaction) or not all(id(r) in pairs and isinstance(r.row, P.Row) for r, _ in into): continue
            first = max(attack.words[jmv.ACTIVE] >> 8 & 255, 1)
            turns = []
            for thrower, e in into:
                victim = thrower.row.victims[0]
                if not made(victim): break
                held = victim.poses[min(e[7] + first, len(victim.poses)) - 1]
                A, B = X.ttt1_world(held)[0], X.ttt1_world(reaction.poses[0])[0]
                R = B @ A.T
                turns.append(abs(math.atan2(R[0, 2] - R[2, 0], R[0, 0] + R[2, 2])) / math.pi * 0x8000)
            if len(turns) < len(into) or max(turns) < 0x1555: continue
            if min(turns) < 0x8000 - 0x1555:
                self.cover.add('hit entry', 'to do', 'R230', attack.note, 'a throw\'s victim turned otherwise than half round')
                continue
            if reaction not in copies:
                new = P.Rec(reaction.words, self._half_round(reaction.poses), [[*e[:4], e[4] ^ 0x80, *e[5:]] for e in reaction.cancels],
                            list(reaction.sounds), list(reaction.properties), reaction.provenance + 4, reaction.clip_id,
                            reaction.layer, reaction.source, 'R230', f'{reaction.note} (turned half round)')
                new.end, new.row, new.near, new.threshold = reaction.end, reaction.row, reaction.near, reaction.threshold
                self.pk.recs.append(new)
                for table in (self.pk.attribute_changes, self.pk.timers, self.pk.pair_pushes):
                    table += [(new, *rest) for rec, *rest in table if rec is reaction]
                copies[reaction] = new
            self.air[attack] = (copies[reaction], speed, curve)
            self.cover.add('hit entry', 'converted', 'R230', attack.note, f'on a throw\'s victim: {reaction.note} turned half round')

    def _charges(self):
        """The records that arm the charge, as the first chain wrote them (validated in the game then).
        A move that arms it at its start: its record and the record of the gesture that leads to it by
        itself (an entry with no command) both carry the bit, so the fists glow from the gesture's start
        (on the second alone the glow came once the pose was over). A move that arms it only if it
        touched nothing: _whiff_charge."""
        m = self.m
        for i, rec in list(self.rec_of.items()):
            props = m.properties(i)
            if i in self.own_charge or not any(pid == CHARGE for _, pid, _ in props): continue
            if any(pid == CHARGE_UNTOUCHED for _, pid, _ in props):
                self._whiff_charge(i, rec, props); continue
            rec.words[jmv.FLAGS] |= SUPERCHARGE
            for q, lead in self.rec_of.items():
                if any(c.command == 0 and m.resolve(c.move) == i for c in m.cancels(q)[:-1]):
                    lead.words[jmv.FLAGS] |= SUPERCHARGE
        if self.charge_from_start: self._charge_from_start()
        if self.own_charge: self._own_charge()

    def _is_charge(self, c):
        """True for a DR entry of the four buttons pressed, with no direction, into the character's own charge."""
        return c.command == (PRESSED | ALL_BUTTONS) << 16 and self.m.resolve(c.move) in self.own_charge

    def _charge_gesture(self):
        """R515 (DR_PACK OWN_CHARGE): the moves of the character's own charge: what the stance's four buttons lead to,
        and what goes on from there but the stance. One of them must arm the charge."""
        m = self.m
        first = next((m.resolve(c.move) for c in m.cancels(m.stance) if c.command == (PRESSED | ALL_BUTTONS) << 16), None)
        seen, todo = set(), [first]
        while todo:
            i = todo.pop()
            if i is None or i in seen or i == m.stance: continue
            seen.add(i)
            todo += [m.resolve(c.move) for c in m.cancels(i)]
        if not any(pid == CHARGE for i in seen for _, pid, _ in m.properties(i)):
            raise ValueError('OWN_CHARGE: the four buttons lead to no charge')
        return frozenset(seen)

    def _own_charge(self):
        """R515: DR's charge gesture, kept whole, with DR's charge on the engine's. DR arms 150 frames at a frame of the
        gesture; the engine arms 120 as a record with the bit is left. So a move that arms at frame n is cut there and
        again at n + 30, into records that go on in the same animation: the ones left at a cut carry the bit. A move
        that arms on its second frame is armed by the one before it, left on its first. A move entered past a frame
        that arms does not arm there, as in DR: a chain of records for each way in.

        A button that takes effect later (the held form, 1+2+3 again, from frame 120) holds the engine's next move from
        the moment it is read, and the cuts with it: where one is still to come, that entry leads at once to records of
        its own, that answer nothing more, are cut at the same frames and go on to its destination at DR's frame.

        A move entered in DR's turning mode 0x21, which the engine lacks, turns its fighter to the opponent by a 40th
        of the angle left each frame, up to the frame before the one
        where an entry with no command ends the mode, into another move or into itself (the pack's TURN rows)."""
        m, again, made = self.m, DR_CHARGE_LASTS - CHARGE_LASTS, {}
        gesture = {i: self.rec_of[i] for i in sorted(self.own_charge) if i in self.rec_of}
        lists = {i: list(rec.cancels) for i, rec in gesture.items()}
        move_of = {rec: i for i, rec in gesture.items()}
        arms = {i: sorted(frame for frame, pid, _ in m.properties(i) if pid == CHARGE) for i in gesture}
        copies = collections.Counter()

        def copy(i, note):
            rec = gesture[i]; copies[i] += 1
            if copies[i] > 15: raise ValueError(f'R515: too many copies of {rec.note}')
            new = P.Rec(list(rec.words), rec.poses, [], list(rec.sounds), list(rec.properties), rec.provenance + copies[i],
                        rec.clip_id, rec.layer, rec.source, 'R515', f'{rec.note} ({note})')
            new.end, new.row, new.near, new.threshold = rec.end, rec.row, rec.near, rec.threshold
            self.pk.recs.append(new)
            return new

        def goes(to, frame): return [NO_INPUT, 0, 0, to, GOES_ON, frame, frame, frame]

        def bit(rec, on): rec.words[jmv.FLAGS] = rec.words[jmv.FLAGS] & ~SUPERCHARGE | SUPERCHARGE * bool(on)

        def chain(i, entered):
            """The first record of move i for a fighter who comes in after its frame `entered`."""
            left, led = tuple(n for n in arms[i] if n > max(entered, 2)), 2 in arms[i] and entered < 2
            if (i, left, led) in made: return made[i, left, led]
            fresh, last = not any(k[0] == i for k in made), len(gesture[i].poses)
            cuts = sorted({f for n in left for f in (n, n + again) if f < last} | ({again} if led else set()))
            bits = [True] * len(cuts) + [any(n < last <= n + again for n in left)]
            parts = [gesture[i] if fresh and not k else copy(i, f'from frame {([entered] + cuts)[k] + 1}') for k in range(len(cuts) + 1)]
            made[i, left, led] = parts[0]
            held = {}
            def wait(n, e, k):
                """The record that waits from part k for entry e (rank n of the list) to take effect."""
                if (n, k) not in held:
                    rec = held[n, k] = copy(i, f'held to frame {e[7]}')
                    bit(rec, bits[k])
                    more = k < len(cuts) and cuts[k] < e[7]
                    rec.cancels = [goes(wait(n, e, k + 1), cuts[k]) if more else goes(chain(move_of[e[3]], e[7]), e[7]),
                                   [*lists[i][-1][:5], last, 255, last]]
                return held[n, k]
            for k, part in enumerate(parts):
                bit(part, bits[k])
                out, cut = [], cuts[k] if k < len(cuts) else None
                for n, e in enumerate(lists[i][:-1]):
                    if e[3] not in move_of: out.append(list(e))
                    elif cut is None or e[7] <= cut: out.append([*e[:3], chain(move_of[e[3]], e[7]), *e[4:]])
                    elif e[0] != NO_INPUT and e[5] <= cut: out.append([*e[:3], wait(n, e, k), GOES_ON, e[5], min(e[6], cut), e[5]])
                part.cancels = out + ([goes(parts[k + 1], cut)] if cut else []) + [list(lists[i][-1])]
            return parts[0]

        start = m.resolve(next(c.move for c in m.cancels(m.stance) if self._is_charge(c)))
        chain(start, 0)
        entered = {(m.resolve(c.move), c.word & 0x3f) for i in (m.stance, *gesture) for c in m.cancels(i)}
        for i in (i for i in gesture if (i, CHARGE_MODE) in entered):
            left = min((c.frame for c in m.cancels(i) if not c.command), default=len(gesture[i].poses))
            records = [gesture[i], *(rec for rec in self.pk.recs if rec.rule == 'R515' and rec.source == gesture[i].source)]
            self.pk.turnings += [(rec, left - 1, TURN_SHARE) for rec in records]
        # The first move, left on its first frame for one that arms on its second: it arms as it is left.
        for e in lists[start]:
            if e[0] == NO_INPUT and e[7] < 2 and 2 in arms.get(move_of.get(e[3]), ()): bit(gesture[start], True)
        self.cover.add('move', 'converted', 'R515', gesture[start].note, "the character's own charge gesture, for DR's length")

    def _charge_from_start(self):
        """R513 (DR_PACK CHARGE_FROM_START): the base's charge (1+2+3+4) armed from the gesture's first frame, for
        DR's length. The engine arms it as the record is left: at the gesture's end, a second late (no glow, no
        counter until then) and 30 frames longer than DR's. The gesture goes on, in the same animation, in a copy
        from its second frame (armed as the first is left), then in one without the bit once the engine's charge,
        armed again there, has what is left of DR's to run."""
        again = DR_CHARGE_LASTS - CHARGE_LASTS
        for rec in [r for r in self.pk.recs if r.layer == 1 and r.words[jmv.FLAGS] & SUPERCHARGE]:
            if not rec.poses or len(rec.poses) <= again + 1: continue
            own, copies = list(rec.cancels), []
            for k, note in ((1, 'charged'), (2, 'charged again')):
                new = P.Rec(list(rec.words), rec.poses, list(own), list(rec.sounds), list(rec.properties),
                            rec.provenance + 4 * k, rec.clip_id, 2, rec.source, 'R513', f'{rec.note} ({note})')
                new.end, new.row, new.near, new.threshold = rec.end, rec.row, rec.near, rec.threshold
                self.pk.recs.append(new); copies.append(new)
            charged, rest = copies
            rest.words[jmv.FLAGS] &= ~SUPERCHARGE
            rec.cancels = [[NO_INPUT, 0, 0, charged, GOES_ON, 1, 1, 1]] + own
            charged.cancels = [[NO_INPUT, 0, 0, rest, GOES_ON, again, again, again]] + own
            self.cover.add('move', 'converted', 'R513', rec.note, "charged from its first frame, for DR's length")

    def _whiff_charge(self, i, rec, props):
        """A move that holds the charge unless it touched the opponent (Jin's Power Stance, b+1+2: at
        contact it pushes him back and the charge is off; from afar the charge stays). The engine arms
        its charge as a record with the bit is left, and ends it only on a hit taken or given. So the
        charge comes at the motion's peak (DR's cry on the move), by copies of the record that go on
        with the same animation: touched before the peak, a copy that arms nothing; untouched at the
        peak, a copy with the bit that lasts one frame, then a copy for the rest. The last two have no
        striking limb: the engine lights both fists only on a move without one, and the push ends
        there."""
        mv = self.m.moves[i]
        first, last = mv.active_start, mv.active_end
        cries = [frame for frame, pid, _ in props if pid == VOICE and first < frame <= last]
        if not last or not cries:
            self.cover.add('move', 'to do', 'R72', self.m.names[i], 'a charge kept untouched, without a peak to arm it at')
            return
        peak = cries[0]
        own = list(rec.cancels)

        def copy(k, note):
            new = P.Rec(list(rec.words), rec.poses, [], list(rec.sounds), list(rec.properties), rec.provenance + 4 * k,
                        rec.clip_id, rec.layer, rec.source, 'R72', f'{rec.note} ({note})')
            new.end, new.row, new.near, new.threshold = rec.end, rec.row, rec.near, rec.threshold
            self.pk.recs.append(new)
            return new
        quiet, charged, rest = copy(1, 'touched'), copy(2, 'charge'), copy(3, 'after the charge')
        charged.words[jmv.FLAGS] |= SUPERCHARGE
        charged.words[jmv.LIMBS] = rest.words[jmv.LIMBS] = 0
        quiet.cancels, rest.cancels = list(own), list(own)
        charged.cancels = [[NO_INPUT, 0, 0, rest, GOES_ON, peak + 1, peak + 1, peak + 1]] + list(own)
        rec.cancels = [[NO_INPUT, HIT_LANDED << 8, 0, quiet, GOES_ON, min(first, 255), min(peak - 1, 255), min(first, 255)],
                       [NO_INPUT, 0, 0, charged, GOES_ON, peak, peak, peak]] + own

    def _moves_of(self, base, d):
        """The entries of the list of DR move d that lead to a move, for the base record standing for it.
        The base keeps its own entry for a command it already has (the floor game is the base's), unless
        TTT1's list had a move of the character on that command before it (the crouch dash, on
        down from the forward walk's stop, ahead of the crouch) or it is one of his own steps (R306): there DR's
        move comes first, as TTT1's did."""
        have = {(e[0], e[1]) for e in base.cancels if (e[0], e[1] >> 8) not in self.cut[base]}
        out = []
        for c in self.m.cancels(d):
            if c.command == DR.END: continue
            if any(x == DR_KNOCKED_OUT for x, _ in c.conditions) and (
                    (NO_INPUT, KNOCKED_OUT << 8) in have or self.m.resolve(c.move) in self.base_deaths):
                continue    # R651: done where the base has the test; elsewhere it goes on to a record that has it
            e = self.entry(d, c, base=base)
            if e is None: continue
            if (e[0], e[1]) in have and self.m.names[self.cover.target] not in self.steps:
                self.cover.add('entry', 'dropped', 'R38'); continue
            out.append(e)
        return out

    def _compose(self, base, d):
        """A base record's list: its own entries without input first (the knock-out, the forced states),
        then DR's moves, then its own entries on a direction, its end last. An entry without input that
        TTT1's list has after its entries on a button stays after DR's moves. The engine takes the first entry
        of the list that holds (fighter_cancel_step); the side step's hold (0x10, transition 44, frames 1 to 9)
        is after every attack in TTT1's list, and put first it took every frame up to 9: a button pressed in
        the side step's first 9 frames was lost (Devil Jin's Devil Twister, SS+2; DR plays it from the side
        step's frame 2)."""
        own = base.cancels
        k = self._ttt1_of.get(base)
        theirs = self.ref.pack.cancels[k] if k is not None else []
        first_button = next((n for n, e in enumerate(theirs) if e[0] < 0x8000 and e[0] & 0xf), len(theirs))
        late = {(e[0], e[1], e[2], *e[4:]) for e in theirs[first_button:] if e[0] == 0x10}
        is_late = lambda e: (e[0], e[1], e[2], *e[4:]) in late
        end = [e for e in own if e[0] == jmv.END]
        forced = [e for e in own if e[0] == 0x10 and not is_late(e)]
        rest = [e for e in own if e[0] not in (jmv.END, 0x10) or (e[0] == 0x10 and is_late(e))]
        if any(is_late(e) for e in own): self.cover.add('base list', 'converted', 'R110', base.note, 'its hold kept after the moves')
        # R502 (DR_PACK FOUR_BUTTONS_FIRST): the base's move on the four buttons (the charge) is ahead of DR's moves, as
        # it is ahead of every button in TTT1's list and in DR's: after them a throw's two buttons took it.
        # R515 (OWN_CHARGE): not where DR's list has the character's own charge on them, which takes its place.
        ours = bool(self.own_charge) and any(self._is_charge(c) for c in self.m.cancels(d))
        if ours:
            self.cover.add('base list', 'converted', 'R515', base.note, "the character's own charge on the four buttons")
            rest = [e for e in rest if e[0] != FOUR_BUTTONS]
            base.cancels = own = [e for e in own if e[0] != FOUR_BUTTONS]
        four = [e for e in rest if self.four_buttons_first and e[0] == FOUR_BUTTONS]
        if four: self.cover.add('base list', 'converted', 'R502', base.note, 'its move on the four buttons kept first')
        rest = [e for e in rest if not any(e is f for f in four)]
        base.cancels = forced + four + self._per_key(base, self._moves_of(base, d)) + rest + end

    def _stance(self):
        """The stance is the character's (layer 2): DR's fields, DR's animation, and TTT1's list for what
        leads to the base."""
        m, mv, rec = self.m, self.m.moves[self.m.stance], self.stance
        w = rec.words
        w[jmv.ATTRIBUTES] = self.attributes(mv, m.names[m.stance])
        w[jmv.LEVEL] = mv.level
        w[jmv.RECOVERY] = (mv.exit_angle & 0xffff) << 16
        w[jmv.DAMAGE] = (mv.push & 0xffff) << 16
        w[jmv.FLAGS] = self.flags(mv, m.names[m.stance])
        w[jmv.LIMBS] = w[jmv.ACTIVE] = 0
        w[jmv.REACTION] = mv.spheres & 0xffff
        rec.poses = self.clips.poses(m.stance)
        w[jmv.FRAMES] = len(rec.poses)
        rec.layer, rec.source, rec.rule, rec.note = 2, ('dr', m.stance), 'R4', m.names[m.stance]
        rec.end, rec.row, rec.near, rec.threshold = STANCE, 0, 0, 0
        self.cover.add('move', 'converted', 'R4')
        self._compose(rec, m.stance)

    def _base_lists(self):
        for base, d in sorted(self.partner.items(), key=lambda x: x[0].provenance):
            if base is self.stance: continue
            if d not in self.reached and d != self.m.crouch:
                self.cover.add('base list', 'dropped', 'R38', self.m.names[d], 'the DR move is not reached in DR\'s graph'); continue
            self._compose(base, d)
            self.cover.add('base list', 'converted', 'R38')

    def _engine_moves(self):
        """The engine's numbers for attacks (the common jump attacks its CPU picks by number): each leads
        to DR's move at the same place of the graph, the move DR's list gives for the command and window
        TTT1's list gives the TTT1 attack for, from a base record and the DR move that stands for it."""
        ref, m = self.ref, self.m
        for x, aliases in sorted(self.plan.engine_moves.items()):
            found = None
            for k in sorted(self.made):
                d = self.plan.partner.get(k)
                if d is None or found is not None: continue
                keys = [(e[0], e[1] >> 8, e[5], e[6]) for e in ref.pack.cancels[k] if ref.target(e[3]) == x]
                if not keys: continue
                theirs = {}
                for c in m.cancels(d):
                    v = C.translate(c.conditions, self.me)
                    t = m.resolve(c.move)
                    if v.state != 'kept' or t >= len(m.moves) or TR.kind(c.word)[0] is None: continue
                    command, _ = self.command(c, m.names[t])
                    if command is None or self.held or self.released: continue
                    theirs.setdefault((command, v.condition, min(c.start, 255), min(c.end, 255)), t)
                    theirs.setdefault((command, v.condition), t)
                for key in keys:
                    found = theirs.get(key, theirs.get(key[:2]))
                    if found is not None: break
            for alias in aliases:
                if found is None:
                    self.pk.alia.pop(alias, None)
                    self.cover.add('engine number', 'unknown', 'R39', ref.label(x), f'0x{alias:X}: no DR move at the same place')
                else:
                    self.pk.alia[alias] = self.target(found)
                    self.cover.add('engine number', 'converted', 'R39')

    def _ceremonies(self):
        """The round's poses, each of the engine's numbers on DR's move at the same place of DR's list.
        0 and 2, the two entrances of round 1: DR's first two entrances in the list's order (DR draws among
        them; one alone takes both numbers). 1, the start of the next rounds: the move the list ends on, the
        stance (the base's record keeps its length and its way on, in the stance's animation). 0xD67 to
        0xD6A, the win pose of buttons 1 to 4: DR's win pose on that button held. What the engine has no
        moment for is left: the poses of a round lost (its loser getting up for the next one) and of a
        round won, the draw, the other entrances, the poses of the continue screen. The engine's pose of
        a match lost standing (0xD6C, 0xD6D) stays the base's. Returns the win poses' records."""
        m, ref = self.m, self.ref
        root = m.resolve(0x8000)
        entrances, wins, plain = [], {}, set()
        for c in m.cancels(root):
            tests, d = dict(c.conditions), m.resolve(c.move)
            if d >= len(m.moves) or d == m.stance: continue
            if tests.get(COMES_IN) == 0 and d not in entrances: entrances.append(d)
            elif tests.get(ROUND_STATE) == 10 and tests.get(MATCH_RESULT) == 0 and not c.command & 0xffff:
                held = c.command >> 20 & 15
                if held in (1, 2, 4, 8) and not c.command >> 16 & 15:
                    # R221: the first entry on the button, unless one after it on the same button has no test
                    # but the won match's (a pose against one opponent listed first, 2026-12-21).
                    k = held.bit_length() - 1
                    if k in plain: continue
                    if set(tests) <= WIN_TESTS:
                        if k in wins and wins[k] != d:
                            self.cover.add('round pose', 'converted', 'R221', m.names[d], f'button {k + 1}, over {m.names[wins[k]]} (a test of the opponent or of the game)')
                        wins[k] = d; plain.add(k)
                    else: wins.setdefault(k, d)
        # R308: the two entrances the profile names (DR_PACK ENTRANCES), in the place of the first two of DR's list.
        # DR cuts to the other fighter before an entrance ends: one that ends with the back to him turned round in
        # view, into the stance, once the fight had begun.
        if self.entrance_names:
            listed = {m.names[d]: d for d in entrances}
            absent = [n for n in self.entrance_names if n not in listed]
            if absent: raise ValueError(f"{', '.join(absent)}: not an entrance of {self.key} (DR's: {', '.join(listed)})")
            entrances = [listed[n] for n in self.entrance_names]
            for d in entrances: self.cover.add('round pose', 'converted', 'R308', m.names[d], 'an entrance named by the profile')
        made = []

        def give(alias, d, what):
            if alias not in ref.alia: return None
            rec = self.record(d)
            rec.rule = 'R80'
            self.pk.alia[alias] = rec
            self.cover.add('round pose', 'converted', 'R80', '', f'{what}: {m.names[d]}')
            return rec
        settled, self.entrances = set(), []
        for k, alias in enumerate(ENTRANCES):
            rec = give(alias, entrances[min(k, len(entrances) - 1)], f'entrance {k + 1}') if entrances else None
            if rec is None or id(rec) in settled: continue
            settled.add(id(rec))
            # Played to its last frame, its last SETTLE frames blended into the stance's first pose. DR cuts
            # to the other fighter before an entrance ends (its end entry at 150 of Devil Jin's 176 frames); the
            # engine's 16-frame tail blend alone snapped the fighter into his guard as the fight began (a joint
            # turned 153 degrees). The first chain did the same (dr_pack.py INTRO_SETTLE).
            # R200: an entrance ending over a thousand units off its place is moved whole so its last frame is
            # on it; SETTLE alone pulled the fighter back in a spiral over its 48 frames (heading and distance
            # blended channel by channel). The entrances ending on their place or near it are left as they are.
            # R511 (DR_PACK ENTRANCE_OFF_PLACE): a nearer limit the profile gives, the same spiral showing on a shorter
            # way; the entrances then settle in a straight line.
            # R220: an entrance of more than 255 frames keeps its last ENTRANCE_SHOWN frames, those the round's
            # start shows, its timed properties counted from there (DR.Moveset.trim; a sound of the frames left out
            # is dropped, a line said there is said as the entrance starts). Cut into records (R28), an entrance
            # of 255 + 3 frames (2026-12-21) was played from its first frame, its first record whole: the fighter
            # stood frozen 105 frames into the fight, then his last record, neither moved nor blended, jumped him
            # off his place and back.
            # R308: so does one the profile names, from ENTRANCE_SHOWN frames on: past them the fight has begun.
            more = list(getattr(rec, 'more', None) or [])
            rule, cut = self.entrance_cut(len(rec.poses), len(more))
            if cut:
                whole = rec.poses + more
                d = rec.source[1]
                m.trim(d, cut, drop=(SND.TIMED, SND.OTHER))
                mv = m.moves[d]
                rec.poses, rec.more = whole[cut:], []
                rec.words[jmv.FRAMES] = len(rec.poses) | (mv.air_start & 255) << 8 | (mv.air_end & 255) << 16 | (mv.hold & 255) << 24
                self.cover.add('round pose', 'converted', rule, rec.note, f'its last {ENTRANCE_SHOWN} of {len(whole)} frames')
            near = self.entrance_off_place
            if rec.poses[-1][2] > (ENTRANCE_OFF_PLACE if near is None else near):
                self.cover.add('round pose', 'converted', 'R200' if near is None else 'R511', rec.note, f'moved {rec.poses[-1][2]} units onto the place')
                rec.poses = rebase(rec.poses, rec.poses[-1])
            rec.poses = settle(rec.poses, self.stance.poses[0], SETTLE, near is not None)
            self.entrances.append(rec)
            self.cover.add('round pose', 'converted', 'R112', rec.note, f'its last {SETTLE} frames into the stance')
        for k, alias in enumerate(WINS):
            if k in wins: made.append(give(alias, wins[k], f'win pose, button {k + 1}'))
            else: self.cover.add('round pose', 'to do', 'R80', m.names[root], f'no win pose on button {k + 1} held')
        # The next rounds' start: the base's record in the stance's animation.
        k = ref.target(ref.alia.get(NEXT_ROUNDS, 0)) if NEXT_ROUNDS in ref.alia else None
        if k is not None and k in self.made:
            rec = self.made[k]
            # dressed as the base is: TTT1's root channels, the stance's rotations, frame for frame
            rec.poses = S.dress(rec.poses, self.stance.poses)
            if self.heights:                                     # at the stance's own height too, as the base is (R305)
                own = self.stance.poses
                rec.poses = [[p[0], own[f % len(own)][1], *p[2:]] for f, p in enumerate(rec.poses)]
            rec.rule, rec.note = 'R80', "the next rounds' start, in the stance's animation"
            self.cover.add('round pose', 'converted', 'R80', '', "the next rounds' start: the stance's animation")
        return [r for r in made if r is not None]

    def entrance_cut(self, frames, more):
        """The rule and the count of an entrance's first frames left out: R220, all but its last ENTRANCE_SHOWN when
        it takes a second record (`more` frames); R507 (DR_PACK ENTRANCES_IN_TIME), the same for an entrance of 151 to
        255 frames, which held the fighter still into the fight for all it has over them; R308, the same for the
        entrances the profile names."""
        if more: return 'R220', frames + more - ENTRANCE_SHOWN
        if self.entrance_names and frames > ENTRANCE_SHOWN: return 'R308', frames - ENTRANCE_SHOWN
        if self.entrances_in_time and frames > ENTRANCE_SHOWN: return 'R507', frames - ENTRANCE_SHOWN
        return None, 0

    def every_move(self):
        """A state for each move of the DR file, reached or not: {move: (state, rule, why)}.

        Reached: a record of its own ('converted'), or the base stands for it ('base'), or the walk
        dropped every entry to it. Not reached: by which rule the entries that lead to it were dropped
        (walls, another character's, the CPU's branch, a game mode), or 'engine' (an alias the game's
        code names: the base's), or 'ceremony' (behind the alias of the round's start and end), or
        'orphan': no cancel entry and no reaction cell of the file leads to it. An orphan's rule says
        who else holds a move of that name (others.py): 'reached elsewhere' (the file of another
        character leads to it), 'in no file reached', 'only here'."""
        m = self.m
        ways = collections.defaultdict(list)                 # move -> (source, why the way is not taken, or '')
        cells = collections.defaultdict(set)                 # move -> the cells (1..14) that name it
        for i in range(len(m.moves)):
            for c in m.cancels(i):
                d = m.resolve(c.move)
                if d >= len(m.moves) or d == i: continue
                v = C.translate(c.conditions, self.me)
                if v.state == 'dropped': why = v.rule + (' ' + v.notes[0] if v.notes else '')
                elif v.state == 'unknown': why = 'to do ' + (v.rule or 'unknown')
                elif v.variable: why = 'to do R23'
                else: why = ''
                ways[d].append((i, why))
            for conds, _, rx in self.hit_entries(i):
                wall = bool({c for c, _ in conds} & (C.WALLS | {C.WALL_VARIABLE}))
                for k, d in enumerate(self.cells(rx)[1:], 1):
                    d = m.resolve(d)
                    if d < len(m.moves) and d != i:
                        ways[d].append((i, 'A2' if wall else ''))
                        if not wall: cells[d].add(k)
        aliases = {m.resolve(0x8000 + k): k for k in range(DR.ALIASES)}
        ceremony = m.resolve(0x8000)
        out, roots = {}, {}
        for i in range(len(m.moves)):
            if i in self.rec_of: out[i] = ('converted', self.rec_of[i].rule, '')
            elif i in self.base_of or i == m.stance: out[i] = ('base', 'R1', '')
            elif self.cover.missed.get(i):
                # Reached in DR's graph, no record: what became of the entries that lead to it.
                found = self.cover.missed[i]
                state = next((x for x in ('unknown', 'to do', 'dropped') if any(st == x for st, _ in found)), 'dropped')
                roots[i] = (state, ', '.join(sorted({r for st, r in found if st == state and r})) or 'command', '')
            elif i not in self.reached:
                live = [why for s, why in ways.get(i, []) if s in self.reached]
                if i == ceremony: roots[i] = ('dropped', 'R80', 'a pose of the round the engine has no moment for')
                elif i in aliases: roots[i] = ('base', 'engine', f'alias 0x{0x8000 + aliases[i]:X}, named by the game\'s code')
                elif live:
                    rules = sorted({w.split()[0] + (' another character' if 'for character' in w or 'not for this' in w
                                    else ' the CPU' if 'CPU' in w else ' a game mode' if 'mode' in w else '') for w in live if w})
                    roots[i] = ('to do' if any(r.startswith('to') for r in rules) else 'dropped', ', '.join(rules), '')
                elif not ways.get(i): roots[i] = ('orphan', '', 'no entry and no reaction cell leads to it')
            elif any(s in self.base_of or s == m.stance for s, _ in ways.get(i, [])):
                # Reached, from a move the base stands for: what that move goes on to or lands is the
                # base record's own (its TTT1 end, its TTT1 reaction row).
                roots[i] = ('base', 'R1 goes on', 'what a base move goes on to or lands: its own in the base')
            elif cells.get(i) and cells[i] <= SIDE_CELLS:
                roots[i] = ('tolerated', 'R26 sides', 'the side or back variant of a reaction in the air')
        # A move reached only from moves that have no record takes their state.
        settled = set(out)                                    # converted or the base: no reason to take from them
        def trace(i, seen):
            if i in roots: return roots[i]
            for s, _ in ways.get(i, []):
                if s in settled or s in seen: continue
                found = trace(s, seen | {i})
                if found: return found
            return None
        for i in range(len(m.moves)):
            if i in out: continue
            found = roots.get(i) or trace(i, frozenset())
            out[i] = found if found else ('orphan', '', 'a group of moves no entry leads into')
        elsewhere = OT.reach()
        for i, (state, rule, why) in out.items():
            if state != 'orphan': continue
            who = sorted(c for c, names in elsewhere.items() if c != self.who['NAME'] and m.names[i] in names)
            there = [c for c in who if elsewhere[c][m.names[i]]]
            out[i] = ('orphan', 'reached elsewhere' if there else 'in no file reached' if who else 'only here',
                      ', '.join(there) if there else f'held by {len(who)} other files' if who else why)
        return out

    # ------------------------------------------------------------ the pack

    def _reversals(self):
        """R208: a victim's reversal. A throw's victim plays the thrower's records (a pair row's first cell), and the
        engine refuses a fighter's input on a record of the other's pack (tekken3_ttt1_combat.c, the cancel test: only
        the automatic links, a reaction's harmless exit, and the records of the pack the defender plays as its own).
        When an input entry of such a record leads, by automatic links, to a throw attempt (pair entries under the
        throw situations), the victim throws back: the record, and every record the fighter then plays on its own
        way (automatic links, pairs and ends, up to the stance), are listed as the defender's (fragment DEFR), so the
        press is read and the attempt holds with this pack's limbs.
        R505 (DR_PACK VICTIM_ANSWERS): the answer whose press pairs the two at once, without an attempt (the way out of
        a parry's riposte, f+1+3 / f+2+4), and the base's own among them: the record that reads the press is listed, and
        the answer's when it reads presses in its turn (a tackle rolled over, then the punches)."""
        def made(r): return isinstance(r, P.Rec) and r.layer != 1
        def attempt(r): return any(c[0] == FORCED and c[4] == THROW_PAIR and c[1] >> 8 in THROW_SITUATIONS for c in r.cancels)
        def leads(r, seen):
            return attempt(r) or any(c[0] == FORCED and made(c[3]) and c[3] not in seen and leads(c[3], seen | {c[3]})
                                     for c in r.cancels)
        victims = {c[3].row.victims[0] for r in self.pk.recs for c in r.cancels
                   if c[4] == THROW_PAIR and made(c[3]) and c[3].row and made(c[3].row.victims[0])}
        # The victim's own way on from there: its automatic links and its ends, among the records made from DR.
        played, todo = set(victims), list(victims)
        while todo:
            for c in todo.pop().cancels:
                if c[0] in (FORCED, jmv.END) and made(c[3]) and c[3] not in played: played.add(c[3]); todo.append(c[3])
        own, todo = [], []
        for r in sorted(played, key=lambda r: self.pk.recs.index(r)):
            ways = [c[3] for c in r.cancels if c[0] < jmv.END and c[0] != FORCED and made(c[3]) and leads(c[3], {c[3]})]
            if not ways: continue
            self.cover.add('entry', 'converted', 'R208', r.note, 'the victim throws back: its records listed as its own')
            for x in [r, *ways]:
                if x not in own: own.append(x); todo.append(x)
        while todo:
            for c in todo.pop().cancels:
                x = c[3]
                if c[0] in (FORCED, jmv.END) and made(x) and x not in own: own.append(x); todo.append(x)
        if self.victim_answers:
            held = {c[3].row.victims[0] for r in self.pk.recs for c in r.cancels
                    if c[4] == THROW_PAIR and isinstance(c[3], P.Rec) and c[3].row and isinstance(c[3].row.victims[0], P.Rec)}
            # bit 7 of the transition: the pair starts a half turn round.
            answers = lambda r: [c[3] for c in r.cancels if c[0] < 0x8000 and c[0] & 0xf and c[4] & ~0x80 == THROW_PAIR]
            todo = [r for r in self.pk.recs if r in held and answers(r)]
            for r in todo:
                if r in own: continue
                self.cover.add('entry', 'converted', 'R505', r.note, 'the victim\'s answer: its record listed as its own')
                own.append(r); todo += [x for x in answers(r) if isinstance(x, P.Rec) and answers(x)]
        self.pk.defenders = own

    def _parried(self):
        """R309: the parries that put the attacker in a move, one row for each record holding their entry, in DR's order."""
        for source, condition, limb, parry, attacker in self.opponent_moves:
            for rec in self.pk.recs:
                if rec.source == ('dr', source) and any(c[1] == condition and c[2] == limb and c[3] is parry for c in rec.cancels):
                    if (rec, parry, limb, attacker) not in self.pk.parried: self.pk.parried.append((rec, parry, limb, attacker))

    def write(self):
        self._reversals()
        self._parried()
        return self.pk.write()
