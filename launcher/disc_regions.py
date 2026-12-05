"""Tekken 3 PS1 discs other than the USA release (SLUS-00402).

The game is generated from the USA executable, and it reads TEKKEN3.BNS and
TEKKEN3.XAS as the USA disc lays them out. The European disc (SCES-01237)
holds the same videos, music and voices byte for byte, and 288 of the 303 BNS
files; the Japanese disc (SLPS-01300) 19 of the 22 videos and 240 BNS files.
A patch in tools/data/disc_regions/ rebuilds the USA data track from such a
disc: each USA sector is either copied from the player's disc (most of them)
or rebuilt from the patch's own bytes, delta-coded against the sectors of the
player's disc that no copy uses.

European disc: the result is the USA track itself (same SHA-1 as the Redump
dump). Japanese disc: the USA track, except its three videos that differ:
the opening and Xiaoyu's ending keep the Japanese versions (same size as the
USA ones, in their place) and Anna's ending the Japanese one, uncut, which is
longer: it goes after TEKKEN3.BNS, the two movie tables point to it, and the
ISO volume size and the CD-DA files' extents follow.

Patch file: MAGIC, u32 header length, JSON header, then an xz stream of four
length-prefixed blobs:
  map    runs over the target sectors: varint kind (0 copy, 1 patch), varint
         count, and for a copy the varint source sector;
  kinds  one byte per patched sector: how its body is stored (KIND_*);
  delta  the stored bodies as varint triples (add length, copy length, copy
         offset in the reference): reference = the stored form of each source
         sector no copy uses, in disc order;
  adds   the added bytes, in order.
"""
from __future__ import annotations

import hashlib
import json
import lzma
import struct
from pathlib import Path

SECTOR = 2352
BODY = SECTOR - 16          # subheader + data + EDC/ECC: the same at any LBA in Mode 2
SYNC = b'\x00' + b'\xff' * 10 + b'\x00'
MAGIC = b'T3DISCP1'
DATA = Path(__file__).resolve().parents[1] / 'tools' / 'data' / 'disc_regions'

# Stored forms of a sector body (the rest is computed again).
KIND_RAW = 0      # all 2336 bytes
KIND_FORM1 = 1    # subheader + 2048 bytes; EDC and ECC computed
KIND_FORM2 = 2    # subheader + 2324 bytes; EDC computed
KIND_FORM2_NO_EDC = 3   # subheader + 2324 bytes; EDC zero

# The supported discs: data track 1 as the player's dump has it.
SOURCES = [
    dict(serial='SCES-01237', name='Tekken 3 (Europe)', patch='SCES-01237.t3dp'),
    dict(serial='SLPS-01300', name='Tekken 3 (Japan)', patch='SLPS-01300.t3dp'),
]


class PatchError(Exception):
    pass


# --- EDC / ECC (CD-ROM Mode 2) ---------------------------------------------

def _tables():
    f_lut, b_lut, edc = [0] * 256, [0] * 256, [0] * 256
    for i in range(256):
        j = ((i << 1) ^ (0x11D if i & 0x80 else 0)) & 0xFF
        f_lut[i] = j
        b_lut[i ^ j] = i
        e = i
        for _ in range(8):
            e = (e >> 1) ^ (0xD8018001 if e & 1 else 0)
        edc[i] = e
    return f_lut, b_lut, edc


F_LUT, B_LUT, EDC_LUT = _tables()


def _ecc_indexes(major_count, minor_count, major_mult, minor_inc):
    size = major_count * minor_count
    out = []
    for major in range(major_count):
        index = (major >> 1) * major_mult + (major & 1)
        row = []
        for _ in range(minor_count):
            row.append(index)
            index += minor_inc
            if index >= size:
                index -= size
        out.append(row)
    return out


P_ROWS = _ecc_indexes(86, 24, 2, 86)
Q_ROWS = _ecc_indexes(52, 43, 86, 88)


def edc(data) -> int:
    e = 0
    lut = EDC_LUT
    for byte in data:
        e = (e >> 8) ^ lut[(e ^ byte) & 0xFF]
    return e


def _ecc_block(src, rows, dest, at):
    f_lut, b_lut = F_LUT, B_LUT
    count = len(rows)
    for major, row in enumerate(rows):
        a = b = 0
        for index in row:
            t = src[index]
            a = f_lut[a ^ t]
            b ^= t
        a = b_lut[f_lut[a] ^ b]
        dest[at + major] = a
        dest[at + major + count] = a ^ b


def fill_form1(sector: bytearray) -> None:
    """EDC and ECC of a Mode 2 Form 1 sector (header zeroed for the ECC)."""
    struct.pack_into('<I', sector, 0x818, edc(memoryview(sector)[0x10:0x818]))
    work = bytearray(sector[12:])
    work[0:4] = b'\0\0\0\0'
    _ecc_block(work, P_ROWS, sector, 0x81C)
    work[0x810:0x810 + 172] = sector[0x81C:0x81C + 172]
    _ecc_block(work, Q_ROWS, sector, 0x8C8)


def header(lba: int) -> bytes:
    """Sync and BCD address of a data-track sector (2 s pregap), Mode 2."""
    at = lba + 150
    m, s, f = at // 4500, at // 75 % 60, at % 75
    bcd = lambda v: (v // 10) << 4 | v % 10
    return SYNC + bytes((bcd(m), bcd(s), bcd(f), 2))


def stored_form(body: bytes) -> tuple[int, bytes]:
    """(kind, bytes) of a 2336-byte body, the shortest form that rebuilds it."""
    if body[2] & 0x20:
        payload = body[:8 + 2324]
        e = struct.unpack_from('<I', body, 8 + 2324)[0]
        if e == 0:
            return KIND_FORM2_NO_EDC, payload
        if e == edc(payload):
            return KIND_FORM2, payload
        return KIND_RAW, body
    payload = body[:8 + 2048]
    sector = bytearray(16) + bytearray(body)
    fill_form1(sector)
    if bytes(sector[16:]) == body:
        return KIND_FORM1, payload
    return KIND_RAW, body


def rebuild_body(kind: int, payload: bytes) -> bytes:
    if kind == KIND_RAW:
        return payload
    if kind == KIND_FORM1:
        sector = bytearray(16) + bytearray(payload) + bytearray(BODY - len(payload))
        fill_form1(sector)
        return bytes(sector[16:])
    if kind in (KIND_FORM2, KIND_FORM2_NO_EDC):
        e = edc(payload) if kind == KIND_FORM2 else 0
        return payload + struct.pack('<I', e)
    raise PatchError(f'unknown sector kind {kind}')


def reference_form(body: bytes) -> bytes:
    """A source sector as the delta's reference holds it: no EDC/ECC."""
    return body[:8 + (2324 if body[2] & 0x20 else 2048)]


# --- varints -----------------------------------------------------------------

def put_varint(out: bytearray, value: int) -> None:
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return


class Reader:
    def __init__(self, data: bytes):
        self.data, self.at = data, 0

    def varint(self) -> int:
        value = shift = 0
        while True:
            byte = self.data[self.at]
            self.at += 1
            value |= (byte & 0x7F) << shift
            shift += 7
            if not byte & 0x80:
                return value

    def blob(self) -> bytes:
        n = self.varint()
        out = self.data[self.at:self.at + n]
        self.at += n
        return out


# --- reading a patch -----------------------------------------------------------

def read_header(path: Path) -> dict:
    with Path(path).open('rb') as f:
        if f.read(8) != MAGIC:
            raise PatchError(f'{Path(path).name} is not a disc patch')
        n = struct.unpack('<I', f.read(4))[0]
        return json.loads(f.read(n).decode('utf-8'))


def read_patch(path: Path) -> tuple[dict, bytes]:
    data = Path(path).read_bytes()
    if data[:8] != MAGIC:
        raise PatchError(f'{Path(path).name} is not a disc patch')
    n = struct.unpack_from('<I', data, 8)[0]
    head = json.loads(data[12:12 + n].decode('utf-8'))
    return head, lzma.decompress(data[12 + n:])


def file_sha1(path: Path) -> str:
    h = hashlib.sha1()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1 << 22), b''):
            h.update(block)
    return h.hexdigest()


def identify(track1: Path) -> dict | None:
    """The supported non-USA disc whose data track this is, with its patch
    header, or None. The size is checked first: hashing 600 MB takes time."""
    try:
        size = Path(track1).stat().st_size
    except OSError:
        return None
    for source in SOURCES:
        path = DATA / source['patch']
        try:
            head = read_header(path) if path.is_file() else None
        except (OSError, ValueError, PatchError):
            continue
        if head and head['source']['size'] == size and file_sha1(track1) == head['source']['sha1']:
            return dict(source, path=path, header=head)
    return None


def apply(patch: Path, track1: Path, out: Path, progress=None) -> dict:
    """Write the patch's target track from the player's track 1; return the
    header. Checked: the source's SHA-1 (identify) and the target's."""
    head, body = read_patch(patch)
    r = Reader(body)
    runs_blob, kinds, ops_blob, adds = r.blob(), r.blob(), r.blob(), r.blob()
    runs, rr = [], Reader(runs_blob)
    while rr.at < len(runs_blob):
        kind, count = rr.varint(), rr.varint()
        runs.append((kind, count, rr.varint() if kind == 0 else None))
    total = sum(count for _, count, _ in runs)
    if total != head['target']['sectors']:
        raise PatchError('the patch is damaged (sector map)')
    source_sectors = Path(track1).stat().st_size // SECTOR
    used = bytearray(source_sectors)
    for kind, count, start in runs:
        if kind == 0:
            if start + count > source_sectors:
                raise PatchError('the patch does not match this disc')
            used[start:start + count] = b'\1' * count
    with Path(track1).open('rb') as src:
        # The delta's reference: the stored form of every source sector no copy uses.
        reference = bytearray()
        for lba in range(source_sectors):
            if not used[lba]:
                src.seek(lba * SECTOR + 16)
                reference += reference_form(src.read(BODY))
        # The patched sectors' stored forms.
        stored, orr, add_at = bytearray(), Reader(ops_blob), 0
        while orr.at < len(ops_blob):
            add, copy, offset = orr.varint(), orr.varint(), orr.varint()
            stored += adds[add_at:add_at + add]
            add_at += add
            stored += reference[offset:offset + copy]
        sizes = {KIND_RAW: BODY, KIND_FORM1: 8 + 2048, KIND_FORM2: 8 + 2324, KIND_FORM2_NO_EDC: 8 + 2324}
        h = hashlib.sha1()
        lba = stored_at = patched = 0
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        temp = Path(out).with_suffix('.tmp')
        with temp.open('wb') as dst:
            for kind, count, start in runs:
                while count:
                    step = min(count, 4096)
                    block = bytearray()
                    if kind == 0:
                        src.seek(start * SECTOR)
                        raw = src.read(step * SECTOR)
                        for i in range(step):
                            block += header(lba + i)
                            block += raw[i * SECTOR + 16:(i + 1) * SECTOR]
                        start += step
                    else:
                        for i in range(step):
                            k = kinds[patched]
                            n = sizes[k]
                            block += header(lba + i) + rebuild_body(k, bytes(stored[stored_at:stored_at + n]))
                            stored_at += n
                            patched += 1
                    h.update(block)
                    dst.write(block)
                    lba += step
                    count -= step
                    if progress:
                        progress(lba / total)
    if h.hexdigest() != head['target']['sha1']:
        temp.unlink(missing_ok=True)
        raise PatchError('the converted disc does not have the expected content')
    temp.replace(out)
    return head
