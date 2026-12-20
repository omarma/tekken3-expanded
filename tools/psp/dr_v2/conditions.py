"""The requirement list of a DR cancel entry, in the engine's terms.

DR's condition numbers descend from Tekken 3's: most have an exact twin in the engine's own
tester. A pack entry holds one condition and one parameter; this module says what a DR list
becomes:

  - exact twins, one for one;
  - close twins: the opponent on a side (65, 66), the screen side facing (117, 118), a high
    attack coming (the set 34 + 52 + 81), the opponent within an eighth of a turn ahead (62 with
    8191: the front quadrant, 69);
  - what is left with two tests or more: a composed condition of the engine when it has one,
    else the engine's list of tests (each test a twin, the engine runs them one by one);
  - decided when the pack is built, nothing written: always true, who the character is, who
    plays, the game's mode and options (an ordinary fight);
  - the move's own frame counter (91, 92, 93): the entry's window;
  - parries: a hit taken, by the attack's height and limb (the parameter is DR's hit point
    here; the assembler turns it into the engine's bone);
  - an attack that touched an opponent in the air (26 to 33: the throw situations of an air
    throw), alone on its entry: the engine's condition for it, the situation packed with the
    reach;
  - dropped: walls and floors, the tag partner, rare states, random idle variants; the base's
    own locks are let go (the base has its own); other characters' variables are unknown.

Each verdict carries the label of its rule (the strings in translate()), which the coverage
report counts by.

translate() returns a Verdict: the entry is kept with (condition, parameter), or dropped by a
rule, or unknown (no rule applies: the coverage report counts it, and a reachable one stops
the build).
"""
import collections

# Exact twins: DR -> engine.
TWIN = {1: 1, 34: 24, 35: 25, 42: 26, 43: 27, 44: 28, 45: 29, 46: 30, 49: 33, 50: 34, 51: 35, 57: 36, 78: 48, 97: 49,
        99: 51, 101: 53, 102: 54, 103: 55, 105: 57, 110: 61, 113: 62, 114: 63, 115: 64, 116: 65, 119: 67}
TWIN.update({n: n for n in range(2, 18)})                 # throw situations: standing, crouching, down
TWIN.update({22 + k: 20 + k for k in range(4)})           # an attack turned into a throw
TWIN.update({69 + k: 39 + k for k in range(4)})           # the quadrant the opponent is in
TWIN.update({73 + k: 43 + k for k in range(4)})           # one's own
TWIN.update({106 + k: 58 + k for k in range(3)})          # throw escapes: the first press
# Close twins.
TWIN.update({65: 37, 66: 38, 117: 62, 118: 63})
# The engine's own additions for TTT1 (not back turned, the side the opponent is on).
TWIN.update({58: 76, 59: 77, 60: 78})
HIGH_COMING = 48
# "My angle to the opponent is under P" with P an eighth of a turn less one unit: the opponent is in the
# front quadrant (69), which holds one unit further each side.
ANGLE_UNDER, EIGHTH_TURN, IN_FRONT = 62, 0x1fff, 69
# Decided when the pack is built.
ALWAYS = {0, 109, 142}
I_AM, I_AM_NOT, MY_ROW, NOT_MY_ROW, WHO_PLAYS = 143, 144, 147, 148, 151
OPPONENT_IS, OPPONENT_IS_NOT = 145, 146
# An ordinary fight: no story, no recorded script, default options. These hold nothing then
# (their entries are the game's modes' own); the report lists the entries they removed.
MODES = {127, 155, 241, 242, 243, 244, 245, 246, 247, 248, 249, 253, 254, 263}
RANDOM = set(range(229, 240))                             # random idle variants
WALLS = {128, 135, 136, 176, 265, 285, 272, 273, 274, 275, 276, 277}   # walls, floors; 190 when it comes with them
WALL_VARIABLE = 190
PARTNER = set(range(220, 228))                            # the tag partner
LOCKS = {169, 178}                                        # the base's own locks
OTHERS = {172, 175, 180, 181, 183, 189, 191, 209, 210, 211, 212}       # other characters' variables
RARE = {18, 19, 20, 21}                                   # rare states
# "My attack touched an opponent in the air": 26 to 29 by the side the attacker stands on, 30 to 33 the
# same with the opponent's state 0x200. The engine's condition 91 takes the reach in the low 13 bits of
# its parameter and the situation (DR's number less 26) above.
AIR_HIT_SITUATIONS, AIR_HIT, AIR_HIT_REACH = range(26, 34), 91, 0x1fff
COUNTER = {91, 92, 93}                                    # the move's frame counter
VARIABLES = {171, 188}                                    # variables 3 and 4: records doubled
PARRIES = set(range(294, 330))                            # parries
# Parries: a hit taken while both fighters face each other. DR's 294..299 are the engine's 0x45..0x49 in
# order: I was hit; the opponent's attack is high, mid, low, high or mid and strikes with limb P.
# 312..316 are the same tests whatever the attack's "cannot be caught" mark (the engine's conditions
# always read it: a close twin). The sixth of each group, the opponent's move in a list, is dropped.
PARRY = {294 + k: 0x45 + k for k in range(5)}
PARRY_ANY_ATTACK = {c + 18: t for c, t in PARRY.items()}
PARRY_LISTS = {299, 317}
HIT_TAKEN = 0x45
# Sets of twins the engine tests together (its composed conditions), by their engine numbers, sorted.
# hit unguarded (26) and the opponent standing (34), crouching (35), down (53): the runtime's 85, 86, 87.
COMPOSED = {(26, 34): 85, (26, 35): 86, (26, 53): 87}
# Any other set of twins: the engine's condition "every group of a list has a test that holds". The entry's
# parameter names the list (the assembler numbers the lists and writes them with the pack's tables).
CONDITION_LIST = 90
# The engine's contact tests (a hit taken: its parries) run in its hit pass, not in a list.
CONTACT_TESTS = range(69, 76)

Verdict = collections.namedtuple('Verdict', 'state rule condition parameter counter variable notes tests')


def verdict(state, rule, condition=0, parameter=0, counter=None, variable=None, notes=(), tests=()):
    return Verdict(state, rule, condition, parameter, counter, variable, tuple(notes), tuple(tests))


def translate(conditions, me, row=None):
    """What a DR requirement list becomes for character number `me` (its hit-table row `row`).
    state: 'kept', 'dropped' or 'unknown'. counter: (91 / 92 / 93, n) for the entry's window.
    variable: (171 / 188, n) for the doubled records (the engine has no variable: such a record is made
    twice). tests: for the engine's list of tests (CONDITION_LIST), its (condition, parameter) pairs, sorted."""
    notes, left, counter, variable, air = [], [], None, None, None
    numbers = {c for c, _ in conditions}
    if numbers & WALLS or (WALL_VARIABLE in numbers and numbers & {135, 285}):
        return verdict('dropped', 'A2')
    for c, p in conditions:
        if c in ALWAYS: continue
        if c == I_AM:
            if p != me: return verdict('dropped', 'R21', notes=[f'for character {p}'])
        elif c == I_AM_NOT:
            if p == me: return verdict('dropped', 'R21', notes=['not for this character'])
        elif c in (MY_ROW, NOT_MY_ROW):
            # The row is not known here: these entries (a fighter down standing up, the loser's end) are the
            # round's, which the engine's own controller runs.
            if row is None: return verdict('dropped', 'R21', notes=[f"table row {p}: left to the engine's round controller"])
            if (p == row) != (c == MY_ROW): return verdict('dropped', 'R21', notes=[f'table row {p}'])
        elif c == WHO_PLAYS:
            if p: return verdict('dropped', 'R21', notes=['the CPU\'s branch'])
        elif c in MODES: return verdict('dropped', 'R21', notes=[f'mode or option {c}'])
        elif c in RANDOM: return verdict('dropped', 'A8')
        elif c in PARTNER: return verdict('dropped', 'A3')
        elif c in RARE: return verdict('dropped', 'A6')
        elif c in AIR_HIT_SITUATIONS: air = (c, p)
        elif c in LOCKS: notes.append('A4')
        elif c in COUNTER: counter = (c, p)
        elif c in VARIABLES: variable = (c, p)
        elif (c, p) == (ANGLE_UNDER, EIGHTH_TURN):
            if (IN_FRONT, 0) not in conditions: left.append((IN_FRONT, 0))
        else: left.append((c, p))
    numbers = [c for c, _ in left]
    if air:
        # With another test, or a reach the parameter cannot hold: no single condition says it.
        if left or air[1] > AIR_HIT_REACH: return verdict('dropped', 'A6', notes=['an air throw with another test'])
        return verdict('kept', 'R187', AIR_HIT, air[1] | (air[0] - AIR_HIT_SITUATIONS[0]) << 13, counter, variable, notes)
    if not left: return verdict('kept', 'R21' if conditions else '', counter=counter, variable=variable, notes=notes)
    if any(c in OTHERS for c in numbers):
        return verdict('unknown', 'A5', notes=[f'variable test {sorted(set(numbers) & OTHERS)}'])
    if len(left) == 1 and numbers[0] in PARRY_LISTS:
        return verdict('dropped', 'A7', notes=['a parry of given moves of the opponent'])
    if len(left) == 1 and (numbers[0] in PARRY or numbers[0] in PARRY_ANY_ATTACK):
        c, p = left[0]
        return verdict('kept', 'R22' if c in PARRY else 'R22 close', PARRY.get(c) or PARRY_ANY_ATTACK[c], p,
                       counter, variable, notes)
    if any(c in PARRIES for c in numbers):
        return verdict('unknown', 'R22', notes=['parry: the opponent turned away, or a composed test'])
    if any(c in (OPPONENT_IS, OPPONENT_IS_NOT) for c in numbers):
        return verdict('unknown', 'R21', notes=['the opponent is a given character: not translated yet'])
    if sorted(numbers) == [34, 52, 81] or sorted(numbers) == [34, 52, 81, 85]:      # a high attack coming
        return verdict('kept', 'R19', HIGH_COMING, 0, counter, variable, notes)
    if len(left) == 1:
        c, p = left[0]
        if c in TWIN: return verdict('kept', 'R19' if c in (65, 66, 117, 118) else 'R18', TWIN[c], p, counter, variable, notes)
        return verdict('unknown', '', notes=[f'condition {c}'])
    if all(c in TWIN for c in numbers):
        key = tuple(sorted(TWIN[c] for c in numbers))
        if key in COMPOSED:
            return verdict('kept', 'R20', COMPOSED[key], next(p for c, p in left if p) if any(p for _, p in left) else 0,
                           counter, variable, notes)
        tests = sorted({(TWIN[c], p) for c, p in left})
        if not any(t in CONTACT_TESTS for t, _ in tests):
            return verdict('kept', 'R186', CONDITION_LIST, 0, counter, variable, notes, tests)
        return verdict('unknown', 'R20', notes=[f'needs a composed condition: DR {sorted(numbers)}'])
    return verdict('unknown', '', notes=[f'conditions {sorted(numbers)}'])
