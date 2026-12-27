"""A DR moveset pack being assembled: records that name each other, written at the end.

The runtime's formats are those of tools/ttt1/jmv.py (combat pack, version 4) and of the tables
pack tools/ttt1/moves.py writes (version 2). Here a record is an object: its 14 words, its poses,
its cancel list, sounds and timed properties, and where it comes from. Destinations (a cancel
entry's, a record's end, a reaction row's 14 moves, an engine alias) are records or the engine's
stance; numbers are given when the pack is written.

Every record carries its provenance (the report and the provenance check read it):
  layer   1 the common base (a TTT1 record), 2 a DR move, 3 a DR reaction
  source  ('ttt1', address) or ('dr', move number)
  rule    the label of the translation rule that made it, as the module that made it wrote it
  note    what dressed it, in words
"""
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / 'tools/ttt1')]
import jmv
import ttt1 as T

STANCE = jmv.STANCE
DYNC_MAX = 64                       # rows of the engine's rule on the opponent a pack may hold (tekken3_ttt1_combat.c)
# The bits of the pack's marker (fragment DRV2): a pack of this chain; a hit in the air ends the launcher's push.
SECOND_CHAIN, AIR_HIT_ENDS_PUSH = 1, 2
DEFR_MAX = 64                       # records of the pack the defender plays as its own (fragment DEFR), the same


class Rec:
    def __init__(self, words, poses, cancels, sounds, properties, provenance, clip_id, layer, source, rule, note=''):
        self.words, self.poses, self.cancels = list(words), poses, cancels
        self.sounds, self.properties = sounds, properties
        self.provenance, self.clip_id = provenance, clip_id
        self.layer, self.source, self.rule, self.note = layer, source, rule, note
        self.end = STANCE          # the record its end goes on to (low half of RECOVERY)
        self.row = None            # its reaction row, and the one within the clean-hit distance
        self.near = None
        self.threshold = 0
        self.number = None

    @property
    def frames(self): return self.words[jmv.FRAMES] & 255


class Row:
    """A reaction row: 14 victim moves (records, or engine numbers) and the 7 angle / push fields."""
    def __init__(self, victims, fields):
        self.victims, self.fields = list(victims), list(fields)
        self.number = None


class Pack:
    def __init__(self, referent):
        self.ref = referent
        self.recs, self.neutral = [], None
        self.alia = {}                      # engine alias -> record
        self.sequences = dict(referent.pack.sequences)
        self.push = bytearray(referent.push)
        self.dynh, self.dync = [], []       # (record, mask, alt row, normal row, alt damage, normal damage), (record, entry, word)
        self.dropped = []                   # (record, entry) cut because its destination is not in the pack
        self.event_scripts = {}             # id -> entries: timed sound scripts added to the referent's
        # What the runtime reads only from a pack of this chain (optional fragments of the tables):
        self.marker = SECOND_CHAIN          # its bits (AIR_HIT_ENDS_PUSH: R514)
        self.air_cards = []                 # (attack record, reaction record or None, vertical speed, push curve or None)
        self.attribute_changes = []         # (record, frame, attributes)
        self.timers = []                    # (record, frame, value, 1 for the other fighter's timer)
        self.condition_lists = []           # a list: its groups, each a tuple of (condition, parameter)
        self.pair_pushes = []               # (record, frame): the bodies of a held pair push each other from that frame on
        self.blends = []                    # (record, frames): the length of the blend from the pose before the record
        self.turnings = []                  # (record, last frame, divisor): it turns to the opponent by a share of the angle left (R515)
        self.defenders = []                 # records the opponent plays as its own: a victim's reversal (R208)
        self.parried = []                   # (record, parry record, limb, the attacker's record) (R309)

    # ------------------------------------------------------------ from the referent

    def take(self, keep, describe):
        """The referent's records `keep` (in this order) as records of the pack: describe(i) ->
        (layer, rule, note, poses or None for the TTT1 clip). Entries to a record left out are cut."""
        ref, p = self.ref, self.ref.pack
        made = {}
        for i in keep:
            layer, rule, note, poses = describe(i)
            e = p.entries[i]
            made[i] = Rec(ref.words(i), poses if poses is not None else ref.clip(i), None, ref.sounds(i),
                          ref.properties(i), e.provenance, e.clip, layer, ('ttt1', e.provenance), rule, note)
        rows = {}
        def row(n):
            if n < T.NATIVE_ROWS: return n
            if n not in rows:
                r = ref.rows[n]
                rows[n] = Row([made.get(ref.target(v), STANCE) if ref.target(v) is not None else v for v in r[:T.VICTIMS]],
                              r[T.VICTIMS:])
            return rows[n]
        dync = {}
        for r in self._chunk_rows(b'DYNC', '<HHI'): dync.setdefault(r[0], []).append(r)
        for i in keep:
            rec, w = made[i], ref.words(i)
            end = ref.target(w[jmv.RECOVERY] & 0xffff)
            rec.end = made.get(end, STANCE) if end is not None else w[jmv.RECOVERY] & 0xffff
            rec.row = row(w[jmv.REACTION] >> 16)
            near, rec.threshold = ref.counters[w[jmv.DISTANCE]]
            rec.near = row(near)
            rec.cancels, kept_at = [], {}
            for k, c in enumerate(p.cancels[i]):
                t = ref.target(c[3])
                if t is not None and t not in made:
                    self.dropped.append((i, k)); continue
                kept_at[k] = len(rec.cancels)
                rec.cancels.append([c[0], c[1], c[2], made[t] if t is not None else c[3], *c[4:]])
            for _, entry, word in dync.get(i, ()):
                if entry in kept_at: self.dync.append((rec, kept_at[entry], word))
            self.recs.append(rec)
        for i, mask, alt, normal in self._chunk_rows(b'DYNH', '<4I'):
            if i in made:
                self.dynh.append((made[i], mask, row(alt & 0xffff), row(normal & 0xffff), alt >> 16, normal >> 16))
        for alias, destination in ref.alia.items():
            t = ref.target(destination)
            if t is None: self.alia[alias] = destination
            elif t in made: self.alia[alias] = made[t]
        if ref.pack.neutral in made: self.neutral = made[ref.pack.neutral]
        return made

    def _chunk_rows(self, name, form):
        data = self.ref.chunks.get(name, b'')
        n = struct.calcsize(form)
        return [struct.unpack_from(form, data, n * k) for k in range(len(data) // n)]

    # ------------------------------------------------------------ writing

    def _number(self, d):
        return jmv.BASE_ID + d.number if isinstance(d, Rec) else d

    def write(self):
        """(combat pack, tables pack)."""
        recs = self.recs
        for n, r in enumerate(recs): r.number = n
        # Sequences in use, renumbered in their old order.
        used = sorted({c[0] for r in recs for c in r.cancels if c[0] >= jmv.SEQUENCE})
        seq = {old: jmv.SEQUENCE + k for k, old in enumerate(used)}
        # Rows in use.
        rows = []
        def number(row):
            if isinstance(row, int): return row
            if row.number is None:
                row.number = T.NATIVE_ROWS + len(rows); rows.append(row)
            return row.number
        w = jmv.Writer(len(recs))
        clips = {}
        counters = bytearray(self.ref.tables[32 + len(self.ref.rows) * T.ROW + len(self.ref.push):][:T.NATIVE_COUNTERS * 4])
        for r in recs:
            blob = jmv.clip(r.poses)
            if blob not in clips: clips[blob] = w.append(blob)
            entries = b''.join(struct.pack('<4H4B', seq.get(c[0], c[0]), c[1], c[2], self._number(c[3]), *c[4:]) for c in r.cancels)
            words = list(r.words)
            words[jmv.CLIP] = clips[blob]
            words[jmv.CANCELS] = w.append(entries)
            words[jmv.SOUNDS] = w.append(jmv.sounds(r.sounds))
            words[jmv.PROPERTIES] = w.append(jmv.properties(r.properties))
            words[jmv.RECOVERY] = (words[jmv.RECOVERY] & 0xffff0000) | self._number(r.end)
            words[jmv.FRAMES] = (words[jmv.FRAMES] & 0xffffff00) | len(r.poses)
            words[jmv.REACTION] = (words[jmv.REACTION] & 0xffff) | number(r.row) << 16
            words[jmv.DISTANCE] = len(counters) // 4
            counters += struct.pack('<HH', number(r.near), r.threshold)
            w.record(r.number, words, r.clip_id, r.provenance, len(r.cancels))
        dynh = [(r.number, mask, number(a) | ad << 16, number(n) | nd << 16) for r, mask, a, n, ad, nd in self.dynh]
        # Rows no record names when written, which the balance layer points records at (DR BALANCE on: balanced copies of DR reactions).
        for row in getattr(self, 'extra_rows', ()): number(row)
        # A row's victims may name records: every row is numbered before any is written.
        done = 0
        while done < len(rows):
            for v in rows[done].victims:
                if isinstance(v, Rec) and v.number is None: raise ValueError('a reaction row names a record left out of the pack')
            done += 1
        combat = w.finish(self.neutral.number, [(seq[old], self.sequences[old]) for old in used])
        jmv.validate(combat)

        native = self.ref.tables[32:32 + T.NATIVE_ROWS * T.ROW]
        rx = bytearray(native)
        for row in rows:
            rx += struct.pack('<21H', *(self._number(v) for v in row.victims), *row.fields)
        tables = bytearray(32) + rx + self.push + counters
        def chunk(name, payload): tables.extend(name + struct.pack('<I', len(payload)) + payload)
        chunk(b'ALIA', b''.join(struct.pack('<HH', a, self._number(d)) for a, d in sorted(self.alia.items())))
        for name in (b'SRCA', b'GRUP'): chunk(name, self.ref.chunks[name])
        chunk(b'EVNT', self.ref.chunks[b'EVNT'] + b''.join(struct.pack('<II', i, len(e)) + struct.pack(f'<{len(e)}I', *e)
                                                           for i, e in sorted(self.event_scripts.items())))
        chunk(b'DYNH', b''.join(struct.pack('<4I', *row) for row in dynh))
        if self.dync:
            # A row names its entry by its place in the record's list: the referent's rows by number, the rows of
            # R204 by the entry itself (the list is final only now).
            def place(r, entry):
                if isinstance(entry, int): return entry
                at = next((k for k, c in enumerate(r.cancels) if c is entry), None)
                if at is None: raise ValueError(f'record {r.number} ({r.note}): an entry held against the opponent left its list')
                return at
            if len(self.dync) > DYNC_MAX:
                raise ValueError(f'{len(self.dync)} entries held against the opponent: the engine reads {DYNC_MAX} at most')
            chunk(b'DYNC', b''.join(struct.pack('<HHI', r.number, place(r, entry), word) for r, entry, word in self.dync))
        if self.defenders:
            if len(self.defenders) > DEFR_MAX:
                raise ValueError(f'{len(self.defenders)} records the defender plays as its own: the engine reads {DEFR_MAX} at most')
            chunk(b'DEFR', struct.pack(f'<{len(self.defenders)}H', *(r.number for r in self.defenders)))
        chunk(b'DRV2', struct.pack('<I', self.marker))
        if self.air_cards:
            chunk(b'AIRC', b''.join(struct.pack('<HHhH', a.number, r.number if isinstance(r, Rec) else 0xffff, speed,
                                                0xffff if curve is None else curve) for a, r, speed, curve in self.air_cards))
        if self.attribute_changes:
            chunk(b'ATTR', b''.join(struct.pack('<HHI', r.number, frame, attributes)
                                    for r, frame, attributes in sorted(self.attribute_changes, key=lambda x: (x[0].number, x[1]))))
        if self.timers:
            chunk(b'TIMR', b''.join(struct.pack('<4H', r.number, frame, value, other)
                                    for r, frame, value, other in sorted(self.timers, key=lambda x: (x[0].number, x[1]))))
        if self.condition_lists:
            halves = []
            for groups in self.condition_lists:
                halves.append(len(groups))
                for tests in groups: halves += [len(tests)] + [x for test in tests for x in test]
            if len(self.condition_lists) > 64 or len(halves) > 1024 or any(
                    not 0 < len(groups) <= 8 or any(not 0 < len(tests) <= 8 for tests in groups)
                    for groups in self.condition_lists):
                raise ValueError('the lists of tests pass the runtime limits (64 lists, 8 groups, 8 tests a group)')
            chunk(b'CNDL', struct.pack(f'<{len(halves)}H', *halves))
        if self.pair_pushes:
            rows = {}
            for r, frame in self.pair_pushes: rows[r.number] = min(frame, rows.get(r.number, frame))
            if len(rows) > 512: raise ValueError('more records with a pair that pushes than the runtime reads (512)')
            chunk(b'PUSH', b''.join(struct.pack('<HH', number, frame) for number, frame in sorted(rows.items())))
        if self.blends:
            if len(self.blends) > 64: raise ValueError('more records with a blend of their own than the runtime reads (64)')
            chunk(b'BLND', b''.join(struct.pack('<HH', r.number, frames)
                                    for r, frames in sorted(self.blends, key=lambda x: x[0].number)))
        if self.turnings:
            if len(self.turnings) > 64: raise ValueError('more records that turn to the opponent than the runtime reads (64)')
            chunk(b'TURN', b''.join(struct.pack('<3H', number, until, divisor) for number, until, divisor in
                                    sorted((r.number, until, divisor) for r, until, divisor in self.turnings)))
        if self.parried:
            if len(self.parried) > 64: raise ValueError('more parries that move the attacker than the runtime reads (64)')
            chunk(b'OPMV', b''.join(struct.pack('<4H', a.number, b.number, limb, c.number) for a, b, limb, c in self.parried))
        struct.pack_into('<8I', tables, 0, T.TABLES_MAGIC, T.TABLES_VERSION, len(tables), len(rx) // T.ROW, len(self.push),
                         len(counters) // 4, 0, 0)
        return combat, bytes(tables)
