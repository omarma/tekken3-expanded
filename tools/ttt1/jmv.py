#!/usr/bin/env python3
"""The combat pack of a moveset (<Name>-TTT1-combat.jmv), version 4: its layout, in one place.

tools/ttt1/moves.py writes it, the update steps of tools/ttt1_setup.py patch it in place,
tools/ttt1/pack_edit.py edits it after the fact, the checking tools read it, and the runtime
refuses a pack that fails ttt1_pack_validate (src/tekken3_ttt1_pack.h) before it writes anything
into the game. This module holds what all of them need to know: where each part is (read), what
the runtime accepts (invalid, validate) and how a pack is put together (Writer).

Layout, little-endian:

  header       8 words: magic, version 4, file size, number of records n, index of the
               neutral record, offset of the relocation table, number of relocations (4 n),
               offset of the records (32 + 16 n)
  entries      n x 16 bytes: the record's clip in the TTT1 bank, its address in TTT1 RAM (its
               provenance: what tells one record from another across packs), the offset of
               its record, the number of entries of its cancel list
  records      n x 56 bytes, 14 words each (CLIP .. DISTANCE below)
  data         the blocks the records point at, each 4-aligned: clips, cancel lists, sound
               lists, timed properties
  relocations  4 words a record: the offsets of its words CLIP, CANCELS, SOUNDS, PROPERTIES,
               which the runtime turns into addresses
  sequences    a count, then each input sequence: its command (SEQUENCE + rank), its number of
               words, the words (the first one is the history depth, the last one is zero)

A move is named by its record's number plus BASE_ID in cancel lists, reaction rows and the
runtime; STANCE is the engine's own standing move.

    python tools/ttt1/jmv.py [pack.jmv ...]     (default: workspace/ttt1-import/roster)

checks each pack as the runtime does and that reading it and writing it again gives the same
bytes; exit 1 when one fails.
"""
import collections
import struct
import sys
from pathlib import Path

MAGIC, VERSION = 0x314d554a, 4
HEADER, ENTRY, RECORD, CANCEL = 32, 16, 56, 12
# The runtime's limits (ttt1_pack_validate).
MAX_SIZE, MAX_RECORDS, MAX_SEQUENCES, MAX_CANCELS = 16 << 20, 2048, 1024, 4096
MAX_SOUNDS, MAX_PROPERTIES, CONDITIONS = 4, 256, 93
PROVENANCE = range(0x80010000, 0x80400000)

BASE_ID, STANCE = 8192, 3

# The 14 words of a record.
(CLIP, ATTRIBUTES, LEVEL, CANCELS, RECOVERY, DAMAGE, FRAMES, SOUNDS, PROPERTIES, FLAGS, LIMBS,
 ACTIVE, REACTION, DISTANCE) = range(14)
WORDS = 14
# The words that are offsets into the data area: one relocation each.
POINTERS = (CLIP, CANCELS, SOUNDS, PROPERTIES)
# The first and the last active frame of a record: two bytes of its word ACTIVE, by their offset
# in the record.
FIRST_ACTIVE, LAST_ACTIVE = 4 * ACTIVE + 1, 4 * ACTIVE + 2

# A clip: CLIP_MAGIC | number of frames, the number of channels (CLIP_HEADER bytes), then
# CHANNELS halfwords a frame.
CLIP_MAGIC, CHANNELS, CLIP_HEADER = 0x4a554e00, 57, 8

# Cancel commands at or above 0x8000: the end of the list (the record's recovery, always
# last), the two automatic links, an input sequence (SEQUENCE + its rank).
END, AUTOMATIC, SEQUENCE = 0xc000, (0xc001, 0xc002), 0xe000
# Depth of the PS1 input history: the first word of a sequence is 1..INPUT_HISTORY.
INPUT_HISTORY, SEQUENCE_WORDS = 60, range(3, 66)

# Hit limbs (the four bytes of word LIMBS) are bone numbers: 0..17 the PS1 skeleton, 18..23
# a guest's accessory bones. Above, only these markers, which the runtime resolves itself.
BONES = 24
UNDER_LEFT_FOOT, MIST_LIMB, BLADE_MID, BLADE_TIP, LASER_LIMB = 0x3b, 0x3c, 0x3d, 0x3e, 0x3f

Header = collections.namedtuple('Header', 'magic version size count neutral relocations_at relocations records_at')
Entry = collections.namedtuple('Entry', 'clip provenance record_at cancels')


# ---------------------------------------------------------------- reading

def is_pack(data):
    return len(data) >= HEADER and struct.unpack_from('<2I', data) == (MAGIC, VERSION)


def header(data):
    """The header of a v4 pack. ValueError when `data` is not one."""
    if len(data) < HEADER or struct.unpack_from('<I', data)[0] != MAGIC: raise ValueError('not a combat pack')
    h = Header(*struct.unpack_from('<8I', data))
    if h.version != VERSION: raise ValueError(f'not a v4 combat pack (version {h.version})')
    return h


def count(data):
    """Number of records."""
    return struct.unpack_from('<I', data, 12)[0]


def neutral(data):
    """Index of the neutral record."""
    return struct.unpack_from('<I', data, 16)[0]


def entry(data, i):
    return Entry(*struct.unpack_from('<4I', data, HEADER + i * ENTRY))


def entries(data):
    return [entry(data, i) for i in range(count(data))]


def records_at(data):
    """Offset of record 0: the records follow the entries."""
    return HEADER + count(data) * ENTRY


def record_at(data, i):
    """Offset of record i, as its entry gives it."""
    return struct.unpack_from('<I', data, HEADER + i * ENTRY + 8)[0]


def record(data, i):
    """The 14 words of record i."""
    return struct.unpack_from('<14I', data, record_at(data, i))


def records(data):
    return [record(data, i) for i in range(count(data))]


def word_at(data, i, word):
    """Offset of one word of record i (to read it or to patch it in place)."""
    return record_at(data, i) + 4 * word


def limbs_at(data, i):
    """Offset of the four hit limbs of record i (one byte each)."""
    return word_at(data, i, LIMBS)


def cancels_at(data, at, n):
    """The n entries of the cancel list at offset `at` of `data` (a pack, or its data area
    alone): (command, condition << 8, parameter, destination, transition, three frame bytes)
    per entry."""
    return [struct.unpack_from('<4H4B', data, at + k * CANCEL) for k in range(n)]


def cancels(data, i):
    """The cancel list of record i, the last entry END."""
    return cancels_at(data, record(data, i)[CANCELS], entry(data, i).cancels)


def block_size(data, word, at, n=0):
    """Size of the data block at offset `at` of `data` (a pack, or its data area alone), by the
    word of POINTERS that points at it; a cancel list has n entries, the count of its record's
    entry. ValueError when a sound list or the timed properties do not end within the runtime's
    limits."""
    half = lambda k: struct.unpack_from('<H', data, at + k)[0]
    if word == CLIP: return CLIP_HEADER + data[at] * 2 * CHANNELS       # its frames: the low byte
    if word == CANCELS: return n * CANCEL
    if word == SOUNDS:
        ended = next((j for j in range(MAX_SOUNDS) if half(2 * j) == 0xffff), None)
        if ended is None: raise ValueError('sound list not ended')
        return 2 * (ended + 1)
    if word == PROPERTIES:
        ended = next((j for j in range(MAX_PROPERTIES) if not half(4 * j)), None)
        if ended is None: raise ValueError('timed properties not ended')
        return 4 * (ended + 1)
    raise ValueError(f'word {word} of a record points at no block')


def sequences_at(data):
    h = Header(*struct.unpack_from('<8I', data))
    return h.relocations_at + 4 * h.relocations


def sequence_list(data, at=0):
    """The input sequences of the section at offset `at` of `data`, in file order:
    (command, words), as Writer.finish takes them."""
    n = struct.unpack_from('<I', data, at)[0]; at += 4
    found = []
    for _ in range(n):
        command, words = struct.unpack_from('<HH', data, at)
        found.append((command, struct.unpack_from(f'<{words}H', data, at + 4))); at += 4 + 2 * words
    return found


def sequences(data):
    """The input sequences: command -> its words."""
    return dict(sequence_list(data, sequences_at(data)))


def sections(data):
    """(name, start, end) of the six parts of a pack, in file order."""
    h = header(data)
    data_at, tail = h.records_at + h.count * RECORD, h.relocations_at + 4 * h.relocations
    cuts = (('header', 0, HEADER), ('entries', HEADER, h.records_at), ('records', h.records_at, data_at),
            ('data', data_at, h.relocations_at), ('relocations', h.relocations_at, tail), ('sequences', tail, len(data)))
    if h.records_at != HEADER + h.count * ENTRY or any(a > b for _, a, b in cuts): raise ValueError('offsets out of order')
    return cuts


class Pack:
    """A pack read whole: count, neutral, entries, records (14 words each), cancels (a list
    per record) and sequences. ValueError when `data` is not a v4 pack."""
    def __init__(self, data):
        h = self.header = header(data)
        self.data, self.count, self.neutral = data, h.count, h.neutral
        self.entries = entries(data)
        self.records = [struct.unpack_from('<14I', data, h.records_at + i * RECORD) for i in range(h.count)]
        self.cancels = [cancels_at(data, r[CANCELS], e.cancels) for r, e in zip(self.records, self.entries)]
        self.sequences = sequences(data)

    def index(self, provenance):
        """The record that comes from this TTT1 address."""
        return next(i for i, e in enumerate(self.entries) if e.provenance == provenance)


# ---------------------------------------------------------------- what the runtime accepts

def _target(move, n):
    return move == STANCE or BASE_ID <= move < BASE_ID + n


def invalid(data):
    """Why the runtime would refuse this pack (ttt1_pack_validate, the same tests in the same
    order), or None when it accepts it."""
    size = len(data)
    word = lambda at: struct.unpack_from('<I', data, at)[0]
    half = lambda at: struct.unpack_from('<H', data, at)[0]
    if size < HEADER or size > MAX_SIZE or word(0) != MAGIC or word(4) != VERSION or word(8) != size:
        return 'header: magic, version or size'
    n, r, ro = word(12), word(28), word(20)
    if not n or n > MAX_RECORDS or word(16) >= n or r != HEADER + n * ENTRY or r + n * RECORD > size or \
            ro < r + n * RECORD or ro > size or word(24) != 4 * n or 16 * n + 4 > size - ro:
        return 'header: counts or offsets'
    at = ro + 16 * n
    patterns = word(at); at += 4
    if patterns > MAX_SEQUENCES: return 'sequences: too many'
    for i in range(patterns):
        if at > size - 4: return f'sequence {i}: past the end'
        command, words = half(at), half(at + 2); at += 4
        if command != SEQUENCE + i or words not in SEQUENCE_WORDS or words * 2 > size - at or \
                not 1 <= half(at) <= INPUT_HISTORY or half(at + (words - 1) * 2):
            return f'sequence {i}: command, length, depth or end'
        at += words * 2
    if at != size: return 'sequences: do not end the file'
    data_at = r + n * RECORD
    for i in range(n):
        rp = r + i * RECORD
        cp, clip = word(rp + 12), word(rp)
        e = Entry(*struct.unpack_from('<4I', data, HEADER + i * ENTRY))
        if e.provenance not in PROVENANCE or e.record_at != rp or \
                struct.unpack_from('<4I', data, ro + i * 16) != (rp, rp + 12, rp + 28, rp + 32):
            return f'record {i}: entry or relocations'
        if clip < data_at or clip > ro - 8 or clip & 3 or word(clip) & 0xffffff00 != CLIP_MAGIC or \
                word(clip + 4) != CHANNELS or not data[clip] or data[clip] * 2 * CHANNELS > ro - clip - 8:
            return f'record {i}: clip'
        if cp < data_at or cp > ro or cp & 3 or not e.cancels or e.cancels > MAX_CANCELS or e.cancels * CANCEL > ro - cp:
            return f'record {i}: cancel list'
        if not _target(half(rp + 16), n): return f'record {i}: recovery'
        sounds, props = word(rp + 28), word(rp + 32)
        if sounds < data_at or sounds >= ro or sounds & 3 or props < data_at or props >= ro or props & 3:
            return f'record {i}: sounds or properties offset'
        for j in range(MAX_SOUNDS):
            if sounds + j * 2 > ro - 2: return f'record {i}: sounds past the data'
            if half(sounds + j * 2) == 0xffff: break
        else: return f'record {i}: sounds not ended'
        for j in range(MAX_PROPERTIES):
            if props + j * 4 > ro - 4: return f'record {i}: properties past the data'
            if not half(props + j * 4): break
        else: return f'record {i}: properties not ended'
        if any(BONES <= limb < UNDER_LEFT_FOOT or limb > LASER_LIMB for limb in data[rp + 40:rp + 44]):
            return f'record {i}: hit limb'
        for j in range(e.cancels):
            c = cp + j * CANCEL
            command = half(c)
            if not _target(half(c + 6), n) or data[c + 2] or data[c + 3] >= CONDITIONS or \
                    (command >= 0x8000 and command != END and command not in AUTOMATIC and
                     not SEQUENCE <= command < SEQUENCE + patterns):
                return f'record {i}: cancel entry {j}'
        if half(cp + (e.cancels - 1) * CANCEL) != END: return f'record {i}: cancel list not ended'
    return None


def validate(data):
    """ValueError when the runtime would refuse this pack."""
    reason = invalid(data)
    if reason: raise ValueError(f'combat pack refused by the runtime: {reason}')


# ---------------------------------------------------------------- writing

def clip(poses):
    """A clip block: its frames, CHANNELS halfwords each."""
    return struct.pack('<II', CLIP_MAGIC | len(poses), CHANNELS) + b''.join(struct.pack(f'<{CHANNELS}H', *p) for p in poses)


def cancel(command, condition, parameter, destination, transition, window, end):
    """One cancel entry. window and end are the two timing halfwords of the TTT1 rule: the
    high byte of the first and both bytes of the second are the entry's three frame bytes."""
    return struct.pack('<4H4B', command, condition << 8, parameter, destination, transition, window >> 8, end & 255, end >> 8)


def cancel_list(entries):
    """A cancel list block: its entries as cancels() reads them."""
    return b''.join(struct.pack('<4H4B', *e) for e in entries)


def sounds(events):
    """A sound list block, ended by 0xffff."""
    return struct.pack(f'<{len(events) + 1}H', *events, 0xffff)


def properties(props):
    """A timed properties block: (frame, value) pairs, ended by a zero frame."""
    return b''.join(struct.pack('<HH', *p) for p in props) + b'\0' * 4


class Writer:
    """A pack being written. Data blocks go in first, in any order, each at the offset
    append() returns; record() then writes a record whose POINTERS words are such offsets;
    finish() adds the relocations, the sequences and the header."""
    def __init__(self, count):
        self.count = count
        self.blob = bytearray(HEADER + count * (ENTRY + RECORD))
        self.relocations = []

    def append(self, data):
        """A block in the data area, 4-aligned; its offset."""
        self.blob.extend(b'\0' * (-len(self.blob) % 4))
        offset = len(self.blob)
        self.blob.extend(data)
        return offset

    def record(self, i, words, clip, provenance, cancels):
        """Record i: its 14 words and its entry (the clip's place in the TTT1 bank, the
        record's TTT1 address, the number of entries of its cancel list)."""
        at = HEADER + self.count * ENTRY + i * RECORD
        struct.pack_into('<14I', self.blob, at, *words)
        self.relocations.extend(at + 4 * k for k in POINTERS)
        struct.pack_into('<4I', self.blob, HEADER + i * ENTRY, clip, provenance, at, cancels)

    def finish(self, neutral, sequences):
        """The pack. sequences: (command, words) in the order of their commands."""
        relocations_at = self.append(struct.pack(f'<{len(self.relocations)}I', *self.relocations))
        tail = struct.pack('<I', len(sequences))
        for command, words in sequences:
            tail += struct.pack('<HH', command, len(words)) + struct.pack(f'<{len(words)}H', *words)
        self.blob.extend(tail)
        struct.pack_into('<8I', self.blob, 0, MAGIC, VERSION, len(self.blob), self.count, neutral, relocations_at,
                         len(self.relocations), HEADER + self.count * ENTRY)
        return bytes(self.blob)


def rewrite(data):
    """The pack written again from what was read of it: the same bytes for a pack laid out
    as the converter lays it out (the check of this module against itself)."""
    p = Pack(data)
    cuts = {name: (a, b) for name, a, b in sections(data)}
    w = Writer(p.count)
    w.append(data[slice(*cuts['data'])])
    for i, (e, words) in enumerate(zip(p.entries, p.records)): w.record(i, words, e.clip, e.provenance, e.cancels)
    return w.finish(p.neutral, list(p.sequences.items()))


def main(arguments):
    root = Path(__file__).resolve().parents[2]
    packs = [Path(a) for a in arguments] or sorted((root / 'workspace/ttt1-import/roster').glob('*-combat*.jmv'))
    if not packs:
        print('no pack: import the TTT1 characters first, or name the packs'); return 2
    failed = 0
    for path in packs:
        data = path.read_bytes()
        reason = invalid(data)
        if reason is None and rewrite(data) != data: reason = 'read then written: not the same bytes'
        failed += reason is not None
        print(f'{path.name}: {reason or "ok"}')
    print(f'{len(packs) - failed} of {len(packs)} packs accepted')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
