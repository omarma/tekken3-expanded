"""The transition word of a DR cancel entry and the engine's transition of the same behaviour.

DR says how a move is entered by three fields of one word (read in its move-start function); the
engine by one number (fighter_move_advance's switch):

    bits 0-5   A  the turning mode set for the move (DR's modes are the engine's + 1)
    bits 6-9   B  the orientation the move starts from (0x80 kept, 0x100 turned to the opponent at
                  once, 0x140 / 0x180 towards the opponent, 0x200 the heading)
    bits 10-13 C  the frame the move starts at (0 the first, 0x400 goes on, 0x800 a frame set by a
                  property, 0xC00 the last, 0x1000 one back, 0x1400 goes on and may guard,
                  0x1800 / 0x1C00 throws, 0x2000 the air arc, 0x2400 no move change: the entry
                  only runs the properties of its list)
    bit 15        the fighter is counted turned round: the engine's bit 7

twin(word) -> (transition or None, how): 'exact', 'close: ...', 'carrier' (no move change: the
entry only runs its properties), 'none: ...' (no twin: the coverage report counts it, a reachable
one stops the build).
"""
# (A, starting over) -> transition; 'B..' picks between two by the start orientation.
START = {0x00: 'B0', 0x02: 12, 0x03: 13, 0x04: 14, 0x0B: 15, 0x0C: 9, 0x0E: 16, 0x0F: 24, 0x10: 28, 0x12: 23, 0x13: 'B13'}
GOES_ON = {0x01: 'B1', 0x02: 20, 0x04: 21, 0x0E: 18, 0x0F: 22, 0x11: 29}
CLOSE = {(0x11, 0): (28, 'the engine adds its 24-frame lock'), (0x13, 0x400): ('B13', 'starts at frame 1'),
         (0x01, 0): (6, 'turning mode left as it is')}
NO_CHANGE, TURNED = 0x2400, 0x8000
# DR's turning modes 0x22 to 0x25 (read in DR's code: the angle closes on the opponent's by 1/30, 1/20, 1/10, 1/5 of
# the gap each frame), which the engine has not: into another move, the engine's transition that follows the
# opponent at the nearest speed (starting over: 12 the slowest, 13, 14 the fastest; going on: 20, 21). The engine
# follows until the move's active frame, and a move with none (a reaction) turns to the opponent in 16 frames
# at most (its transition 11). The same move going on keeps the rule above: nothing to write (assemble.py).
FOLLOW = {0x22: 12, 0x23: 12, 0x24: 13, 0x25: 14}
FOLLOW_ON = {0x22: 20, 0x23: 20, 0x24: 21, 0x25: 21}


def twin(word):
    a, b, c = word & 0x3F, word & 0x3C0, word & 0x3C00
    if word & 0xffff == 0x3FFF: return None, 'end marker'
    if c == NO_CHANGE: return None, 'carrier'
    if c in (0x1800, 0x1C00): return (33 if c == 0x1800 else 34), 'exact'
    if c == 0x2000: return 30, 'exact'
    if c == 0x0C00: return 7, 'exact'
    if c == 0x1000: return 8, 'exact'
    if c == 0x1400: return 26, 'exact'

    def pick(t):
        if t == 'B0': return 0 if b == 0x100 else 6
        if t == 'B1': return 1 if b == 0x80 else 2
        if t == 'B13': return 10 if b == 0x80 else 11
        return t
    lost = 'close: the start frame a property sets is lost (R33)' if c == 0x800 else 'exact'
    t = (GOES_ON if c == 0x400 else START).get(a)
    if t is not None: return pick(t), lost
    if (a, c & 0x400) in CLOSE:
        t, why = CLOSE[(a, c & 0x400)]
        return pick(t), 'close: ' + why
    return None, f'none: turning mode 0x{a:X}'


def kind(word):
    """The pack's transition byte, or None: the engine's number, bit 7 when DR counts the fighter turned round."""
    t, how = twin(word)
    return (None if t is None else t | (0x80 if word & TURNED else 0)), how


def follow(word):
    """For an entry into another move in one of DR's turning modes 0x22 to 0x25: (the pack's transition byte, how),
    or (None, how) for another word."""
    a, c = word & 0x3F, word & 0x3C00
    if a not in FOLLOW or c in (NO_CHANGE, 0x0C00, 0x1000, 0x1400, 0x1800, 0x1C00, 0x2000): return None, 'none'
    t = (FOLLOW_ON if c == 0x400 else FOLLOW)[a]
    why = f'close: turning mode 0x{a:X} followed at the engine\'s speed' + (', the start frame a property sets is lost (R33)' if c == 0x800 else '')
    return t | (0x80 if word & TURNED else 0), why
