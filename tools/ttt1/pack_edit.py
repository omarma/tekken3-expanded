"""Edit a converted combat pack (<Name>-TTT1-combat.jmv, tools/ttt1/moves.py) after the fact:
add records, replace a record's clip, set its timing and cancel list, then write a pack the
runtime accepts.

The layout is tools/ttt1/jmv.py's: a pack is read with it, its records and its data area stay
open to changes here, and build() writes it again with jmv.Writer.
"""
import struct

import jmv


class Pack:
    """A pack open to changes. meta: per record, its entry as a list (the clip's place in the
    TTT1 bank, the record's TTT1 address, the record's offset, the number of entries of its
    cancel list); records: its 14 words as bytes; data: the data area, a block's offset in the
    file being data_at + its index; tail: the input sequences section.
    ValueError when `data` is not a v4 pack."""
    def __init__(self, data):
        self.neutral = jmv.header(data).neutral
        cuts = {name: (a, b) for name, a, b in jmv.sections(data)}
        self.meta = [list(e) for e in jmv.entries(data)]
        records = data[slice(*cuts['records'])]
        self.records = [bytearray(records[at:at + jmv.RECORD]) for at in range(0, len(records), jmv.RECORD)]
        self.data_at = cuts['data'][0]
        self.data = bytearray(data[slice(*cuts['data'])])
        self.tail = bytes(data[slice(*cuts['sequences'])])

    def word(self, i, k): return struct.unpack_from('<I', self.records[i], k * 4)[0]
    def set_word(self, i, k, v): struct.pack_into('<I', self.records[i], k * 4, v)
    def index(self, address): return next(i for i, m in enumerate(self.meta) if m[1] == address)

    def add_data(self, blob):
        """Append to the data area (4-aligned); returns its absolute offset."""
        self.data.extend(b'\0' * (-len(self.data) % 4))
        offset = self.data_at + len(self.data)
        self.data.extend(blob)
        return offset

    def cancels(self, i):
        return jmv.cancels_at(self.data, self.word(i, jmv.CANCELS) - self.data_at, self.meta[i][3])

    def set_cancels(self, i, entries):
        self.set_word(i, jmv.CANCELS, self.add_data(jmv.cancel_list(entries)))
        self.meta[i][3] = len(entries)

    def set_clip(self, i, poses):
        self.set_word(i, jmv.CLIP, self.add_data(jmv.clip(poses)))
        self.set_word(i, jmv.FRAMES, (self.word(i, jmv.FRAMES) & 0xffffff00) | len(poses))

    def set_props(self, i, props):
        """Timed properties: (frame, kind, arg), ended by a zero frame (kind 6 lights the
        fighter up, as the Supercharger and Force do)."""
        self.set_word(i, jmv.PROPERTIES, self.add_data(jmv.properties([(f, k << 8 | a) for f, k, a in props])))

    def set_level(self, i, level):
        """Hit level, coded as in Tekken 5 (low 16 bits): 0x10F low, 0x217 mid, 0x412 / 0x512
        high; high bits kept."""
        self.set_word(i, jmv.LEVEL, (self.word(i, jmv.LEVEL) & 0xffff0000) | (level & 0xffff))

    def set_timing(self, i, first, last, damage):
        self.records[i][jmv.FIRST_ACTIVE], self.records[i][jmv.LAST_ACTIVE] = first, last
        self.set_word(i, jmv.DAMAGE, (self.word(i, jmv.DAMAGE) & 0xffff0000) | damage)

    def add_record(self, like, address):
        """A copy of record `like` (same sounds, properties, hit data), under a TTT1 address
        of its own; returns its index (move jmv.BASE_ID + index)."""
        self.meta.append(list(self.meta[like])); self.meta[-1][1] = address
        self.records.append(bytearray(self.records[like]))
        return len(self.records) - 1

    def compact(self):
        """The data area with only what the records point at: set_clip / set_cancels append and
        leave the old block behind (a pack whose lists are rewritten by the hundred goes past
        the runtime's size limit). A block several records share is copied once."""
        new, moved = bytearray(), {}
        for i in range(len(self.records)):
            for k in jmv.POINTERS:
                o = self.word(i, k)
                if o not in moved:
                    at = o - self.data_at
                    n = jmv.block_size(self.data, k, at, self.meta[i][3])
                    new.extend(b'\0' * (-len(new) % 4))
                    moved[o] = self.data_at + len(new)
                    new.extend(self.data[at:at + n])
                self.set_word(i, k, moved[o])
        self.data = new

    def build(self):
        """The pack as a file: the data area moves by the entries and records added."""
        w = jmv.Writer(len(self.records))
        shift = w.append(self.data) - self.data_at
        for i, (meta, record) in enumerate(zip(self.meta, self.records)):
            words = list(struct.unpack(f'<{jmv.WORDS}I', record))
            for k in jmv.POINTERS: words[k] += shift
            w.record(i, words, meta[0], meta[1], meta[3])
        return w.finish(self.neutral, jmv.sequence_list(self.tail))
