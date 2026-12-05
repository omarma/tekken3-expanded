"""The referent's TTT1 packs, read whole: where the common base of a DR moveset comes from.

A DR moveset's base layer (walks, dashes, jumps, the floor game...) is the TTT1 record of the
same role, trajectory and frames untouched. This module reads <Name>-TTT1-combat.jmv and
<Name>-TTT1-tables.jst as the TTT1 importer wrote them (tools/ttt1/moves.py) and gives each
record its TTT1 numbers: the logical numbers of the arcade's alias table (SRCA chunk), which
name a role the same way for every character, and the engine's own entry points (ALIA chunk).
"""
import collections
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / 'tools/ttt1')]
import jmv

TABLES_MAGIC, TABLES_VERSION = 0x3154534a, 2
ROW, NATIVE_ROWS, NATIVE_COUNTERS = 42, 633, 269
# A reaction row: 14 victim moves (standing, crouching x free, counter, side, side, back, guard;
# then the two floor slots), then the angle and the pushes. Fields 1, 3, 5, 6 of the last seven
# are indices of push curves (halfwords into the push table).
VICTIMS, FIELDS = 14, 7
PUSH_FIELDS = (1, 3, 5, 6)


def main_checkout():
    """The checkout that holds the imported catalogue (a worktree has no workspace of its own)."""
    git = ROOT / '.git'
    if git.is_file():
        common = Path(git.read_text().split(':', 1)[1].strip())
        return common.parents[2] if 'worktrees' in common.parts else ROOT
    return ROOT


def default_catalogue():
    here = ROOT / 'workspace/ttt1-import/roster'
    return here if here.is_dir() else main_checkout() / 'workspace/ttt1-import/roster'


class Referent:
    """A character's pack and tables: its TTT1 ones, or those of another source ('DR') to read a pack back."""
    def __init__(self, radical, catalogue=None, source='TTT1'):
        catalogue = Path(catalogue) if catalogue else default_catalogue()
        self.radical, self.catalogue = radical, catalogue
        self.data = (catalogue / f'{radical}-{source}-combat.jmv').read_bytes()
        self.tables = (catalogue / f'{radical}-{source}-tables.jst').read_bytes()
        jmv.validate(self.data)
        self.pack = p = jmv.Pack(self.data)
        self.count = p.count
        magic, version, size, rows, push, counters, _, _ = struct.unpack_from('<8I', self.tables)
        if (magic, version, size) != (TABLES_MAGIC, TABLES_VERSION, len(self.tables)):
            raise ValueError(f'{radical}-{source}-tables.jst: not a tables pack')
        at = 32
        self.rows = [struct.unpack_from('<21H', self.tables, at + r * ROW) for r in range(rows)]
        at += rows * ROW
        self.push = self.tables[at:at + push]; at += push
        self.counters = [struct.unpack_from('<HH', self.tables, at + 4 * k) for k in range(counters)]
        at += counters * 4
        self.chunks = collections.OrderedDict()
        while at < len(self.tables):
            name, n = self.tables[at:at + 4], struct.unpack_from('<I', self.tables, at + 4)[0]
            self.chunks[name] = self.tables[at + 8:at + 8 + n]; at += 8 + n
        srca = self.chunks[b'SRCA']
        self.srca = struct.unpack(f'<{len(srca) // 4}I', srca)
        alia = self.chunks[b'ALIA']
        # Engine alias (Tekken 3 move number) -> destination (8192 + record, or the stance 3).
        self.alia = dict(struct.unpack_from('<HH', alia, 4 * i) for i in range(len(alia) // 4))
        self.by_address = {e.provenance: i for i, e in enumerate(p.entries)}
        self.logical = collections.defaultdict(list)       # record -> its TTT1 logical numbers
        for n, a in enumerate(self.srca):
            if a in self.by_address: self.logical[self.by_address[a]].append(n)
        self.engine = collections.defaultdict(list)        # record -> the engine aliases that lead to it
        for alias, destination in sorted(self.alia.items()):
            t = self.target(destination)
            if t is not None: self.engine[t].append(alias)

    def target(self, destination):
        """Record a destination word names, None for the engine's stance or anything else."""
        t = destination - jmv.BASE_ID
        return t if 0 <= t < self.count else None

    def record_of(self, logical):
        """Record of a TTT1 logical number, None when the character has none there."""
        return self.by_address.get(self.srca[logical]) if 0 <= logical < len(self.srca) else None

    def words(self, i): return self.pack.records[i]

    def frames(self, i): return self.pack.records[i][jmv.FRAMES] & 255

    def clip(self, i):
        """The poses of record i's clip, 57 channels each."""
        at = self.pack.records[i][jmv.CLIP]
        n = self.data[at]
        return [list(struct.unpack_from(f'<{jmv.CHANNELS}H', self.data, at + 8 + 2 * jmv.CHANNELS * k)) for k in range(n)]

    def sounds(self, i):
        at, out = self.pack.records[i][jmv.SOUNDS], []
        while True:
            v = struct.unpack_from('<H', self.data, at + 2 * len(out))[0]
            if v == 0xffff: return out
            out.append(v)

    def properties(self, i):
        at, out = self.pack.records[i][jmv.PROPERTIES], []
        while True:
            frame, value = struct.unpack_from('<HH', self.data, at + 4 * len(out))
            if not frame: return out
            out.append((frame, value))

    def hits(self, i):
        """True when record i can hit: a damage, or limbs with an active window."""
        w = self.pack.records[i]
        return bool(w[jmv.DAMAGE] & 0x3fff) or bool(w[jmv.LIMBS] and w[jmv.ACTIVE] >> 8 & 0xffff)

    def label(self, i):
        """What record i is in TTT1's own numbers, for a report."""
        numbers = ', '.join(f'0x{n:X}' for n in self.logical.get(i, [])[:3]) or f'@{self.pack.entries[i].provenance:08X}'
        return f'TTT1 {numbers}'
