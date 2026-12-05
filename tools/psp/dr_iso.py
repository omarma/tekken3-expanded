#!/usr/bin/env python3
"""Direct reading of the Tekken: Dark Resurrection PSP (ULUS10139) ISO, without PPSSPP.

Map read on 2026-10-13:

- Plain ISO 9660; the data are in PSP_GAME/USRDIR/TKPDATA1.BIN (5004 files) and
  TKPDATA0.BIN (49 files, PSMF videos). No names: a file is a number in its table.
- File table: in the EBOOT (encrypted), in RAM at 0x08AFC234, 40 bytes per file:
  start sector (2048 bytes, relative to the archive), size (0xFFFFFFFF = absent), SHA-1 of the
  plain data, 0, seed, 0. It is copied into data/dr_iso_files.json (sub-command `table`, from a
  reference RAM); the player's import needs only the ISO and that file.
- Encryption (0x08950F6C): per sector, word by word, w ^= k then k = k * 5 + 3; k restarts from
  the seed at each sector. Seed of file n of its archive: 0x0A802600 + n * 0x00200201.
- Compression (0x08805CB8): LZ with a flag byte read bit 0 first, highest set bit = sentinel
  (0 = end); 1 = literal, 0 = big-endian 16-bit reference, distance = bits 0-10 (0 -> 0x800),
  length = bits 11-15 (0 -> 32). FF AC F4 31 files decompress to AC F4 31 01 + size.
- Character: group of 16 files (one group per costume); +8 moveset, +9 animations (container
  of 6, 0 = the character's animation pack), +11 customization items (PAC, names), +13
  fighting model (container: NTPP textures, NDPP meshes and GE lists, MIF, TK5 SPLJNT...).
  Common animations: file 4996. Animation decoding: tools/psp/dr_anim.py.
- Moveset: 0x274-byte header (29 table entries at +0x188), data after it; references
  as indices (index x size of the target list's element) or in bytes from the end of the
  header. Relocation transcribed from the game's function 0x08910D18 (`relocate`).

Sub-commands:
  ls                          the ISO's files
  table <ram>                 copies the file table from a reference RAM (.ppst or ram.bin)
  scan                        character groups (moveset names) -> data/dr_iso_characters.json
  extract <character> <dir>       moveset (raw + relocated), animations, model of a character
  anim <character> <move> [--frame n]   decoded pose of a move's animation
  verify <ram> [--player 1]   moveset relocated from the ISO == the RAM's moveset, byte for byte
  tsv <character> <out>           t5_moveset.py export from the ISO alone
"""
import argparse, hashlib, json, os, struct, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
# Default ISO for the command line: DR_ISO (a tool the setup runs in a process of its own gets it; the
# setup always names the player's ISO), else none: --iso or DR_ISO.
ISO = Path(os.environ['DR_ISO']) if os.environ.get('DR_ISO') else None
FILES = HERE / 'data/dr_iso_files.json'
CHARS = HERE / 'data/dr_iso_characters.json'
GRID = HERE / 'data/dr_practice_grid.json'
sys.path.insert(0, str(HERE))
import layout as L

SECTOR = 2048
ARCHIVES = ('TKPDATA1.BIN', 'TKPDATA0.BIN')   # order of the tables in the EBOOT
TABLE_RAM = 0x08AFC234                         # file table (EBOOT), 40 bytes per file
SEED0, SEED_STEP = 0x0A802600, 0x00200201
COMMON_ANIM = 4996                             # common animations (TKPDATA1)
GROUP = dict(moveset=8, anims=9, parts=11, model=13)   # position in a character's group of 16
MODE = 0x08B7519C                              # game mode (Practice: 0x0D), read by the relocator
PRACTICE = 0x0D
NAMES_STRIPPED = 0x08AEAD64                    # string put in place of the names if header byte +3 is 1


# ---------------------------------------------------------------- ISO 9660
class Iso:
    """Minimal ISO 9660 reader: paths -> (sector, size)."""
    def __init__(s, path=ISO):
        s.f = open(path, 'rb'); s.files = {}
        pvd = s.sector(16)
        if pvd[1:6] != b'CD001': raise SystemExit(f'{path}: not an ISO 9660 image')
        s._walk(pvd[156:190], '')

    def sector(s, n, count=1):
        s.f.seek(n * SECTOR); return s.f.read(count * SECTOR)

    def _walk(s, rec, path):
        lba, size = struct.unpack_from('<I', rec, 2)[0], struct.unpack_from('<I', rec, 10)[0]
        d = s.sector(lba, (size + SECTOR - 1) // SECTOR); i = 0
        while i < size:
            n = d[i]
            if not n: i = (i // SECTOR + 1) * SECTOR; continue
            r = d[i:i + n]; name = r[33:33 + r[32]]
            if name not in (b'\0', b'\1'):
                p = f"{path}/{name.decode().split(';')[0]}"
                if r[25] & 2: s._walk(r, p)
                else: s.files[p] = (struct.unpack_from('<I', r, 2)[0], struct.unpack_from('<I', r, 10)[0])
            i += n

    def lba(s, name):
        return next(v for k, v in s.files.items() if k.upper().endswith('/' + name.upper()))


# ---------------------------------------------------------------- encryption, compression
def seed(n): return (SEED0 + n * SEED_STEP) & 0xFFFFFFFF

def keystream(k):
    w = []
    for _ in range(SECTOR // 4): w.append(k); k = (k * 5 + 3) & 0xFFFFFFFF
    return int.from_bytes(struct.pack(f'<{SECTOR // 4}I', *w), 'little')

def decrypt(raw, k):
    ks = keystream(k); out = bytearray()
    for o in range(0, len(raw), SECTOR):
        out += (int.from_bytes(raw[o:o + SECTOR], 'little') ^ ks).to_bytes(SECTOR, 'little')
    return bytes(out)

def unlz(src, pos=0):
    """Decompressor of 0x08805CB8; returns (data, position after the final 0)."""
    out = bytearray(); t = src[pos]; pos += 1
    while t:
        while t >= 2:
            if t & 1: out.append(src[pos]); pos += 1
            else:
                v = src[pos] << 8 | src[pos + 1]; pos += 2
                dist, n = v & 0x7FF or 0x800, v >> 11 & 0x1F or 0x20
                s = len(out) - dist
                for k in range(n): out.append(out[s + k])
            t >>= 1
        t = src[pos]; pos += 1
    return bytes(out), pos

def plain(data):
    """Payload of a decrypted file: bare LZ (movesets, DD 00 18 01...) or an FF AC F4 31 envelope."""
    if data[:4] == b'\xff\xac\xf4\x31': return unlz(data)[0]
    return data


# ---------------------------------------------------------------- archives
class Disc:
    def __init__(s, iso=None, table=FILES):
        iso = iso or ISO
        if iso is None: raise SystemExit('no Dark Resurrection ISO: --iso, or the DR_ISO environment variable')
        s.iso = Iso(iso)
        s.table = json.loads(Path(table).read_text(encoding='utf-8'))
        s.base = {a: s.iso.lba(a)[0] for a in ARCHIVES}

    def raw(s, n, archive='TKPDATA1.BIN', check=True):
        """File n decrypted, checked against the SHA-1 of the EBOOT's table. About fifty
        files (sounds, TKPDATA1 6 to 9) are not encrypted: the SHA-1 tells which."""
        sec, size, sha = s.table[archive][n]
        if size in (0, 0xFFFFFFFF): return b''
        s.iso.f.seek((s.base[archive] + sec) * SECTOR)
        raw = s.iso.f.read((size + SECTOR - 1) // SECTOR * SECTOR)
        d = decrypt(raw, seed(n))[:size]
        if check and hashlib.sha1(d).hexdigest()[:len(sha)] != sha:
            d = raw[:size]
            if hashlib.sha1(d).hexdigest()[:len(sha)] != sha:
                raise SystemExit(f'{archive} file {n}: SHA-1 differs (an ISO other than ULUS10139?)')
        return d

    def file(s, n, archive='TKPDATA1.BIN'): return plain(s.raw(n, archive))
    def lz(s, n, archive='TKPDATA1.BIN'): return unlz(s.raw(n, archive))[0]


def ram_of(path):
    """24 MiB of user RAM (0x08800000): raw dump or PPSSPP save state (.ppst, zstd)."""
    b = Path(path).read_bytes()
    if Path(path).suffix.lower() != '.ppst': return b
    from compression import zstd                        # Python 3.14
    u = zstd.decompress(b[b.find(b'\x28\xb5\x2f\xfd'):])
    m = u.find(b'Memory\0')                              # section: name (16 bytes), 3 words, size, data
    size = struct.unpack_from('<I', u, m + 0x1C)[0]
    mem = u[m + 0x20:m + 0x20 + size]                    # from 0x08000000
    return mem[L.RAM_BASE - 0x08000000:L.RAM_BASE - 0x08000000 + (24 << 20)]


def table_from_ram(ram):
    """The EBOOT's two file tables: TKPDATA1 (seeds from 0), then TKPDATA0."""
    o = TABLE_RAM - L.RAM_BASE; out = {}
    for a in ARCHIVES:
        rows = []
        while True:
            e = struct.unpack_from('<10I', ram, o)
            if e[8] != seed(len(rows)) or e[7] or e[9]: break
            rows.append([e[0], e[1], ram[o + 8:o + 28].hex()[:12]]); o += 40
        out[a] = rows
    return out


# ---------------------------------------------------------------- moveset
HDR = 0x274                                    # header; byte references start here
def u32(b, o): return struct.unpack_from('<I', b, o)[0]
def u16(b, o): return struct.unpack_from('<H', b, o)[0]


def container(data, base):
    """Addresses of the sub-files of a container (count, then (offset, size)) loaded at `base` (0x08970968)."""
    n = u32(data, 0)
    return [base + u32(data, 4 + 8 * k) if k < n else 0 for k in range(6)]


def anim_table(pack, off=0):
    """Offsets of a pack's animations (u16 0x64, u16 count, u16 bone count + types, u32 offsets)."""
    bones = struct.unpack_from('<h', pack, off + 4)[0]
    tab = off + 6 + 2 * bones + (0 if bones & 1 else 2)
    return tab


class Relocator:
    """Transcription of 0x08910D18: moveset loaded at H, the character's animations (container loaded at
    `anims_at`), common animations loaded at `common_at`. The packs are given as bytes to
    read the animations' lengths (a u16 at the start of each)."""
    def __init__(s, mot, H, anims, anims_at, common, common_at, mode=PRACTICE):
        s.m = bytearray(mot); s.H = H; s.SB = H + HDR; s.mode = mode
        s.anims, s.anims_at, s.common, s.common_at = anims, anims_at, common, common_at

    def g(s, o): return u32(s.m, o)
    def p(s, o, v): struct.pack_into('<I', s.m, o, v & 0xFFFFFFFF)
    def at(s, a): return a - s.H                         # RAM address -> offset in the moveset
    def lst(s, e): return s.g(e), s.g(e + 4)             # (relocated address, count) of a table entry

    def run(s):
        m, g, p, SB = s.m, s.g, s.p, s.SB
        for o in (8, 0xC, 0x10, 0x14): p(o, g(o) + SB)
        for o in range(0x188, 0x270, 8): p(o, g(o) + SB)
        packs = container(s.anims, s.anims_at)
        for k in range(6): p(0x244 + 8 * k, packs[k])
        s.packs = {0x4000: (packs[0], s.anims, packs[0] - s.anims_at),
                   0x8000: (s.common_at, s.common, 0)}
        own = g(0x240)                                   # internal pack (neither 0x4000 nor 0x8000)
        s.packs[0] = (own, s.m, s.at(own))
        a, c = s.lst(0x1E0)
        for i in range(c):
            mv = s.at(a + 76 * i)
            if m[3]: p(mv, NAMES_STRIPPED); p(mv + 4, NAMES_STRIPPED)
            else: p(mv, g(mv) + SB); p(mv + 4, g(mv + 4) + SB)
            p(mv + 0x20, g(0x198) + 12 * g(mv + 0x20))
            ch = u16(m, 0)
            if ch < 15 or ch == 16: s.anim(mv)
            p(mv + 0x14, g(0x1B0) + 24 * g(mv + 0x14))
            for f, e, sz in ((0x30, 0x1C8, 8), (0x34, 0x1D0, 8), (0x38, 0x1D8, 8), (0x2C, 0x1E8, 2)):
                v = g(mv + f); p(mv + f, 0 if v == 0xFFFFFFFF else g(e) + sz * v)
        for e in (0x1B0, 0x1B8): s.cancels(e)
        s.each(0x198, 12, ((0, 0x190, 4), (8, 0x188, 80)))           # hitCondition
        s.each(0x1F0, 8, ((4, 0x1F8, 4),))                          # inputSequence
        s.each(0x1D0, 8, ((0, 0x190, 4),)); s.each(0x1D8, 8, ((0, 0x190, 4),))
        s.each(0x188, 80, tuple((k * 4, 0x1A0, 12) for k in range(7)))   # reactions -> pushback
        s.each(0x1A0, 12, ((8, 0x1A8, 2),))                         # pushback -> extradata
        a, c = s.lst(0x218)
        for i in range(c):
            for k in range(7): o = s.at(a + 44 * i) + 4 * k; p(o, g(o) + SB)
        s.each(0x208, 20, ((0x10, 0x210, 4),))
        s.each(0x238, 8, ((4, 0x1C8, 8),))
        m[2] = 1; p(0x270, 0)
        return bytes(m)

    def each(s, entry, size, fields):
        a, c = s.lst(entry)
        for i in range(c):
            r = s.at(a + size * i)
            for f, target, sz in fields: s.p(r + f, s.g(target) + sz * s.g(r + f))

    def anim(s, mv):
        v = s.g(mv + 8)
        key = 0x4000 if v & 0x4000 else 0x8000 if v & 0x8000 else 0
        if key: v &= 0x3FFF; s.p(mv + 8, v)
        addr, pack, off = s.packs[key]
        e = u32(pack, anim_table(pack, off) + 4 * v)
        ptr = addr + (e & ~1)
        s.p(mv + 8, ptr)
        struct.pack_into('<H', s.m, mv + 0x24, u16(pack, off + (e & ~1)))

    def conds(s, req):
        out, o = [], s.at(req)
        while True:
            c = u16(s.m, o)
            if c == L.REQ_END: return out
            out.append(c); o += 4

    def cancels(s, entry):
        a, c = s.lst(entry)
        for i in range(c):
            r = s.at(a + 24 * i)
            s.p(r + 4, s.g(0x190) + 4 * s.g(r + 4)); s.p(r + 0xC, s.g(0x1C0) + 4 * s.g(r + 0xC))
            cmd, cs, ext = s.g(r), s.conds(s.g(r + 4)), s.g(s.at(s.g(r + 0xC)))
            arcade = s.mode in (0x20, 0x21, 0x26)
            o = 1 if cmd == 0 else 0
            if any(0x126 <= x < 0x8000 for x in cs): o |= 0x202 if arcade else 2
            if any(0x138 <= x < 0x8000 for x in cs): o |= 4
            if 0x8162 in cs: o |= 8
            if cmd or {0x6A, 0x6B, 0x6C} & set(cs): o |= 0x10
            if ext & 0x3C00 != 0x2400: o |= 0x40
            if ext & 0x3F == 0x10: o |= 0x80
            if arcade and ext & 0x3C00 == 0x1800: o |= 0x100
            struct.pack_into('<H', s.m, r + 0x16, o)


# ---------------------------------------------------------------- characters
def char_name(mot):
    return mot[HDR + u32(mot, 8):mot.index(b'\0', HDR + u32(mot, 8))].decode('shift_jis', 'replace')


def load_chars():
    return {k: v for k, v in json.loads(CHARS.read_text(encoding='utf-8')).items() if k != '_'}


def group_of(name, costume=0):
    c = load_chars()[name]
    return c['groups'][costume]


def moveset_from_iso(disc, name, H, anims_at, common_at, mode=PRACTICE, costume=0):
    g = group_of(name, costume)
    mot = disc.lz(g + GROUP['moveset'])
    return Relocator(mot, H, disc.raw(g + GROUP['anims']), anims_at, disc.raw(COMMON_ANIM), common_at, mode).run()


def witness(ram, player):
    """What the reference RAM tells of the load addresses: header, animation container, common animations."""
    rd = lambda a, n: ram[a - L.RAM_BASE:a - L.RAM_BASE + n]
    H = u32(rd(L.P1 + player * L.PSIZE + L.MOTBIN, 4), 0)
    hdr = rd(H, HDR)
    e0 = u32(hdr, 0x244)
    return H, e0, u32(rd(MODE, 4), 0)


# ---------------------------------------------------------------- commands
def cmd_ls(a):
    for p, (lba, size) in sorted(Iso(a.iso).files.items()): print(f'{lba:8d} {size:11d} {p}')


def cmd_table(a):
    t = table_from_ram(ram_of(a.ram))
    lines = ['{', ' "_": "File tables of TKPDATA1.BIN / TKPDATA0.BIN (EBOOT of ULUS10139, RAM 0x08AFC234): '
             '[sector in the archive, size in bytes (4294967295 = absent), start of the SHA-1 of the plain data]. '
             'Seed of file n: 0x0A802600 + n * 0x00200201. tools/psp/dr_iso.py table <ram>.",']
    for k, a_ in enumerate(ARCHIVES):
        rows = ',\n'.join('  ' + json.dumps(r) for r in t[a_])
        lines.append(f' "{a_}": [\n{rows}\n ]' + (',' if k == 0 else ''))
    FILES.write_text('\n'.join(lines) + '\n}\n', encoding='utf-8', newline='\n')
    print({k: len(v) for k, v in t.items()}, '->', FILES)


JP = {'[ポール]': 'Paul', '[ ロウ ]': 'Law', '[ 雷 武龍 ]': 'Lei', '[キング]': 'King', '吉光': 'Yoshimitsu',
      '[ニーナ]': 'Nina', '[花郎]': 'Hwoarang', '凌 暁雨': 'Xiaoyu', '[クリスティ]': 'Christie',
      '[エディ・ゴルドー]': 'Eddy', '風間 仁': 'Jin', '[ ジュリア ]': 'Julia', '[クマ]': 'Kuma', 'ブライアン': 'Bryan',
      '三島 平八': 'Heihachi', '[ 三島 一八 ]': 'Kazuya', '[ 李 超狼 ]': 'Lee', 'ボクサー': 'Steve',
      '[ VALE-TUDO ]': 'Marduk', '[ジャック５]': 'Jack-5', '[ロジャー]': 'Roger Jr.', '[ANNA]': 'Anna',
      '[ 王 椋雷 ]': 'Wang', '[厳竜]': 'Ganryu', '[ 飛鳥 ]': 'Asuka', 'ブルース': 'Bruce', 'BAEK DOO SAN': 'Baek',
      '[DEVIL JIN]': 'Devil Jin', '[黒人忍者]': 'Raven', '[太極拳]': 'Feng', '[アマキン]': 'Armor King',
      '[EMILIE]': 'Lili', '[新キャラ(大佐)]': 'Dragunov', '[鉄拳5ボス]': 'Jinpachi'}


def cmd_scan(a):
    """Groups of 16 files whose +8 is a moveset; moveset name -> grid name."""
    d = Disc(a.iso); found = {}
    rows = d.table['TKPDATA1.BIN']
    for n, (sec, size, _) in enumerate(rows):
        if size in (0, 0xFFFFFFFF) or size > 1 << 20: continue
        b = d.raw(n)
        if b[:4] != b'\xdd\x00\x18\x01': continue
        mot = unlz(b)[0]
        if mot[4:8] != b'COM\0' or 'STORY' in char_name(mot) or u32(mot, 0x1E4) < 256: continue
        g = n - GROUP['moveset']                         # +0: small moveset of a few moves (sKAM)
        head = d.raw(g)
        if head[:4] != b'\xdd\x00\x18\x01' or u32(unlz(head)[0], 0x1E4) > 32: continue
        found.setdefault(char_name(mot), []).append(g)
    grid = [k for k in json.loads(GRID.read_text(encoding='utf-8')) if k != '_']
    out = {'_': 'Dark Resurrection characters in TKPDATA1.BIN: first file of each group of 16 '
                '(one group per costume; +8 moveset, +9 animations, +11 model). tools/psp/dr_iso.py scan --write.'}
    for jp, groups in found.items():
        out[JP.get(jp, jp)] = dict(moveset_name=jp, groups=groups)
    for k, v in out.items(): print(k, v)
    print('grid entries without a moveset:', [k for k in grid if k not in out], file=sys.stderr)
    if a.write: CHARS.write_text(json.dumps(out, ensure_ascii=False, indent=1) + '\n', encoding='utf-8', newline='\n')


def cmd_verify(a):
    ram = ram_of(a.ram)
    H, e0, mode = witness(ram, a.player - 1)
    d = Disc(a.iso)
    for name, c in load_chars().items():                 # the character: the one whose moveset has this name
        g = c['groups'][0]
        mot0 = d.lz(g + GROUP['moveset'])
        if mot0[HDR:HDR + 64] == ram[H - L.RAM_BASE + HDR:H - L.RAM_BASE + HDR + 64]: break
    else: raise SystemExit('moveset of the RAM not found in the ISO')
    anims = d.raw(g + GROUP['anims'])
    anims_at = e0 - u32(anims, 4)
    common = d.raw(COMMON_ANIM)
    # Common pack: from a 0x8000 move of the file, its RAM address minus its offset.
    mv = HDR + u32(mot0, 0x1E0)
    for i in range(u32(mot0, 0x1E4)):
        v = u32(mot0, mv + 76 * i + 8)
        if v & 0x8000:
            ptr = u32(ram, H - L.RAM_BASE + mv + 76 * i + 8)
            common_at = ptr - (u32(common, anim_table(common) + 4 * (v & 0x3FFF)) & ~1); break
    out = Relocator(mot0, H, anims, anims_at, common, common_at, mode).run()
    live = ram[H - L.RAM_BASE:H - L.RAM_BASE + len(out)]
    diff = [i for i in range(0, len(out), 4) if out[i:i + 4] != live[i:i + 4]]
    print(f'{name} (group {g}): moveset {len(out)} bytes at 0x{H:08X}, animations at 0x{anims_at:08X}, '
          f'common at 0x{common_at:08X}, mode 0x{mode:X}: {"IDENTICAL" if not diff else f"{len(diff)} words differ"}')
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True); a.out.write_bytes(out)
    return not diff


def fake_ram(mot, H):
    """24 MiB of RAM where only player 1 and his moveset exist: enough for t5_moveset.py to read."""
    ram = bytearray(24 << 20)
    struct.pack_into('<I', ram, L.P1 + L.MOTBIN - L.RAM_BASE, H)
    ram[H - L.RAM_BASE:H - L.RAM_BASE + len(mot)] = mot
    return bytes(ram)


# Load addresses read in a Practice save state (the same for any character as player 1).
H1, ANIMS1, COMMON1 = 0x09571B80, 0x09657000, 0x08CC1700


def cmd_tsv(a):
    d = Disc(a.iso)
    mot = moveset_from_iso(d, a.character, H1, ANIMS1, COMMON1, costume=a.costume)
    ram = fake_ram(mot, H1)
    if a.ram_out: a.ram_out.parent.mkdir(parents=True, exist_ok=True); a.ram_out.write_bytes(ram)
    sys.path.insert(0, str(HERE.parent / 't5'))
    import t5_moveset as T
    m = T.Moveset(ram, 0, T.DR)
    lines = ['notation\tname\tfirst\tlast\tanim\tdamage\thitlevel']
    for i, note in m.walk().items():
        v = m.moves[i]
        lines.append(f"{note}\t{v['name']}\t{v['first']}\t{v['last']}\t{v['anim_len']}\t{v['damage']}\t{v['hitlevel']:08x}")
    a.out.parent.mkdir(parents=True, exist_ok=True); a.out.write_bytes(('\n'.join(lines) + '\n').encode())
    print(f'{m.name}: {len(m.moves)} moves, {len(lines) - 1} attacks -> {a.out}', file=sys.stderr)


def cmd_extract(a):
    d = Disc(a.iso); g = group_of(a.character, a.costume); out = Path(a.dir); out.mkdir(parents=True, exist_ok=True)
    mot = d.lz(g + GROUP['moveset'])
    (out / 'moveset.bin').write_bytes(mot)
    (out / 'moveset_ram.bin').write_bytes(moveset_from_iso(d, a.character, H1, ANIMS1, COMMON1, costume=a.costume))
    anims = d.raw(g + GROUP['anims'])
    for k in range(u32(anims, 0)):
        o, n = struct.unpack_from('<II', anims, 4 + 8 * k); (out / f'anims_{k}.bin').write_bytes(anims[o:o + n])
    (out / 'common_anims.bin').write_bytes(d.raw(COMMON_ANIM))
    (out / 'parts.pac').write_bytes(d.raw(g + GROUP['parts']))
    body = d.raw(g + GROUP['model'])                     # container: NTPP, NDPP, MIF, TK5 SPLJNT...
    for k in range(u32(body, 0)):
        o, n = struct.unpack_from('<II', body, 4 + 8 * k)
        tag = body[o:o + 4].rstrip(b'\0').decode('latin1') if body[o:o + 4].isalpha() or body[o:o + 3] == b'MIF' else 'bin'
        (out / f'model_{k:02d}_{tag.strip()}.bin').write_bytes(body[o:o + n])
    print(f'{a.character} group {g} -> {out}')


def cmd_anim(a):
    """Pose of a move (animation read and decoded from the ISO) at a given frame."""
    import dr_anim as A
    d = Disc(a.iso); g = group_of(a.character, a.costume)
    mot = d.lz(g + GROUP['moveset'])
    mv = HDR + u32(mot, 0x1E0)
    i = next(i for i in range(u32(mot, 0x1E4)) if mot[HDR + u32(mot, mv + 76 * i):].split(b'\0')[0].decode('latin1') == a.move)
    v = u32(mot, mv + 76 * i + 8)
    if v & 0x8000: pack, n, src = d.raw(COMMON_ANIM), v & 0x3FFF, 'common'
    else:
        c = d.raw(g + GROUP['anims']); o, size = struct.unpack_from('<II', c, 4)
        pack, n, src = c[o:o + size], v & 0x3FFF, 'character'
    anim = pack[A.pack_offsets(pack)[n]:]
    frames = struct.unpack_from('<H', anim, 0)[0]
    print(f'{a.move}: move {i}, animation {n} ({src}), {frames} frames')
    for b, q in enumerate(A.pose(anim, a.frame)):
        print(f'  bone {b:2d} ' + ' '.join(f'{x:10.5f}' for x in q))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--iso', type=Path, default=ISO)
    sp = ap.add_subparsers(dest='cmd', required=True)
    sp.add_parser('ls')
    p = sp.add_parser('table'); p.add_argument('ram')
    p = sp.add_parser('scan'); p.add_argument('--write', action='store_true')
    p = sp.add_parser('verify'); p.add_argument('ram'); p.add_argument('--player', type=int, default=1)
    p.add_argument('--out', type=Path)
    p = sp.add_parser('tsv'); p.add_argument('character'); p.add_argument('out', type=Path)
    p.add_argument('--costume', type=int, default=0); p.add_argument('--ram-out', type=Path)
    p = sp.add_parser('extract'); p.add_argument('character'); p.add_argument('dir'); p.add_argument('--costume', type=int, default=0)
    p = sp.add_parser('anim'); p.add_argument('character'); p.add_argument('move'); p.add_argument('--frame', type=int, default=1)
    p.add_argument('--costume', type=int, default=0)
    a = ap.parse_args()
    r = globals()['cmd_' + a.cmd](a)
    if r is False: sys.exit(1)


if __name__ == '__main__':
    main()
