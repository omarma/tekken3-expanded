#!/usr/bin/env python3
"""Map of the RAM of Tekken: Dark Resurrection PSP (ULUS10139), PSP addresses.

Read on a Practice save state (2026-10-13), checked by writes in game. The moveset
reuses the structures of Tekken 5 PS2 (tools/t5/t5_moveset.py), little-endian;
the header has 37 aliases per table instead of 36, hence the list table at +0x188.
"""
import struct

RAM_BASE = 0x08800000                       # user RAM, 24 MiB

# Player structure
P1 = 0x08B75930                             # player 1; player 2 = P1 + PSIZE
PSIZE = 0x8D0
MOTBIN = 0x50                               # address of the moveset header (copies at +0x54, +0x58, +0xBC)
CUR_MOVE = 0xC0                             # current move (address of its record; copy at +0xC4)
MOVE_FRAME = 0xB0                           # frame of the move, u32 = frame x 4096 (copies that drive nothing: +0x96..+0xA4 u16, +0xA8/+0xAC float)

# Moveset header
NAMES = 0x08                                # 4 pointers: character, author, date, full date
N_ALIAS = 37                                # T5 PS2 : 36
ALIAS_ORIG = 0x18                           # original aliases (37 words)
ALIAS = 0xAC                                # current aliases (37 words), the ones 0x8000 + n reads
TABLE = 0x188                               # (address, count) of the 15 lists; T5 PS2: 0x180
LISTS = ['reactions', 'requirement', 'hitCondition', 'pushback', 'pushbackExtradata', 'cancel', 'groupCancel',
         'cancelExtradata', 'extraMoveProperty', 'moveBeginningProp', 'moveEndingProp', 'move', 'voiceclip',
         'inputSequence', 'input']

# Records (as in T5 PS2)
MOVE_SIZE = 76                              # +0 name, +0x14 cancel list, +0x24 length, +0x44/+0x46 active frames
MOVE_CANCEL = 0x14
CANCEL_SIZE = 24                            # command, requirements, destination (+8), window...
CANCEL_DEST = 8
STANCE_ALIAS = 1                            # alias 1 = standing guard
REQ_SIZE = 4                                # condition u16, parameter u16
REQ_END = 330                               # end of a requirement list; T5 PS2: 321 (numbers shifted by 9)
INPUT_SEQ_BASE = 0x8013                     # command 0x8013 + i = input sequence i (as in T5 PS2)


class Moveset:
    """Reads a DR moveset through a function read(address, size) (live PPSSPP or a RAM dump)."""
    def __init__(s, read, player=0):
        s.read = read
        s.player = P1 + player * PSIZE
        s.hdr = s.u32(s.player + MOTBIN)
        s.name = s.cstr(s.u32(s.hdr + NAMES))
        s.lists = {n: struct.unpack('<II', read(s.hdr + TABLE + i * 8, 8)) for i, n in enumerate(LISTS)}
        s.aliases = list(struct.unpack(f'<{N_ALIAS}I', read(s.hdr + ALIAS, N_ALIAS * 4)))
        s.stance = s.aliases[STANCE_ALIAS]

    def u32(s, a): return struct.unpack('<I', s.read(a, 4))[0]
    def cstr(s, a, n=64):
        b = s.read(a, n); return b[:b.find(b'\0') if b'\0' in b else n].decode('latin1')
    def move(s, i): return s.lists['move'][0] + i * MOVE_SIZE
    def move_name(s, i): return s.cstr(s.u32(s.move(i)))
    def index(s, addr): return (addr - s.lists['move'][0]) // MOVE_SIZE
    def find(s, name):
        return next(i for i in range(s.lists['move'][1]) if s.move_name(i) == name)

    def recovery(s, i):
        """Address of the 0x8000 entry (end of animation) of move i's cancel list."""
        a = s.u32(s.move(i) + MOVE_CANCEL)
        for k in range(512):
            if s.u32(a + k * CANCEL_SIZE) == 0x8000: return a + k * CANCEL_SIZE
        raise ValueError(f'move {i}: no 0x8000 entry')


def ram_reader(path):
    """read() over a RAM dump (ram.bin, 24 MiB from RAM_BASE)."""
    data = open(path, 'rb').read()
    return lambda a, n: data[a - RAM_BASE:a - RAM_BASE + n]
