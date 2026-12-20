#!/usr/bin/env python3
"""The props of Tekken Tag Tournament PS2's endings (USA, SLUS-20001): the
objects a scene script's cmd 25 draws, read on the player's disc.

    python tools/ps2/ttt_props.py DISC                        # Ganryu's bouquet: strips, parts, texture
    python tools/ps2/ttt_props.py DISC --sheet OUT.png        # its texture, palette by palette

The cmd 25 (screen task 0x3ACA70) draws object b & 0x3FFF of the scene's
stage, in the hand of actor a (the matrix at fighter object + 0x2A30: the
hand node 38 of the captures) or, when b & 0x4000, at the fixed matrix the
task builds at 0x8D7D00 (Ganryu's: rotation x -0.349 rad, then y 0.785 rad,
then translation (0, 0, 1500), in the captures' world frame).

Stage objects. The program's descriptor of stage s, at 0x520EC0 + 16 s in
version 1.00 (2.00 adds 256 bytes before it, as before the TEKKEN.BIN table:
0x100 further): u32 table, u32 count. The table holds (u32 count, u32 address) pairs, the
second one the stage's objects, 64 bytes each: the low half of word 0 is the
object's mesh in the stage's object packet. Ganryu's bouquet: stage 3,
object 19, mesh 11.

Stage files. The files of stage s start at TEKKEN.BIN 0xBC + 7 s (stage 3:
209 its textures, 210 its scene), at the 18 464-sector shift of the fighters'
models (ttt_models.Models.read). The object packet of the scene file starts
with u32 count, u32 table offset, 1, 1; the table holds `count` u32 offsets
of the meshes, all relative to the packet (mesh 0 at 0); on the disc they are
not relocated yet.

A mesh: 8 header quadwords, then VIF code. Each strip is five quadwords
unpacked (V4-32, to one of the double buffers of VU1) (a GIF A+D tag; ALPHA_1; CLAMP_1; TEX0_1;
the strip's GIF tag: PRIM, NLOOP, REGS ST RGBAQ XYZ2), then its NLOOP
vertices: colours (V4-8), ST (V2-32), and normal, position interleaved
(V3-32, cycle 4 / 2). PRIM 0x1C: textured, Gouraud, triangle strip; 0x5C
adds alpha blending (ALPHA 0x44: Cs a + Cd (1 - a)).

Textures. TEX0's TBP and CBP are relative to where the game uploads the
textures file: Ganryu's bouquet reads the 4-bit image 128 x 1160 uploaded to
block 0 at 0x16EA0 of file 209 (not the 128 x 1952 one at 0x454E0, which
replaces it in other scenes), with TBW 2, as uploaded: a TBP of 0x20 is 128
rows further (one PSMT4 page). Its palettes are the 8 x 2 PSMCT32 uploads to
blocks 704..720 (CSM1: index order), alpha 0..0x80.

Nothing read here goes into git.
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ttt_disc as T  # noqa: E402
import ttt_models as M  # noqa: E402

STAGE_OBJECTS = 0x520EC0
STAGE_FILE0, STAGE_FILES = 0xBC, 7
PSMT4, PSMCT32 = 0x14, 0x00
PRIM_BLEND = 0x40
# Ganryu's bouquet: the scene's stage, its object (cmd 25 b & 0x3FFF), the
# texture upload it reads (offset of the packet in the textures file, size).
BOUQUET = dict(stage=3, object=19, image_at=0x16EA0, image=(128, 1160), palettes=range(704, 721))
# The fixed matrix of a set-down prop (0x8D7D00): angles in radians, then the translation.
SET_DOWN = dict(x=-0.349, y=0.785, at=(0.0, 0.0, 1500.0))
# The parts of the bouquet, by palette (CBP relative to the upload).
PARTS = {705: 'paper', 713: 'ribbon', 704: 'ribbon shine', 716: 'leaves', 717: 'dome', 715: 'gerberas', 714: 'fill'}


class PropError(ValueError):
    """The disc does not hold the prop where it is expected."""


class Program:
    """SLUS_200.01 read at its program addresses, by its ELF loadable segments."""

    def __init__(self, data: bytes, shift: int = 0):
        self.data = data
        self.shift = shift          # how much further the version's data lies than 1.00's
        if data[:4] != b'ELF':
            raise PropError('the program is not an ELF file')
        phoff, = struct.unpack_from('<I', data, 0x1C)
        size, count = struct.unpack_from('<HH', data, 0x2A)
        self.segments = []
        for k in range(count):
            kind, offset, va, _, filesz = struct.unpack_from('<5I', data, phoff + k * size)
            if kind == 1 and filesz:
                self.segments.append((va, offset, min(filesz, len(data) - offset)))

    def w(self, a: int, n: int = 1):
        for va, o, size in self.segments:
            if va <= a and a + 4 * n <= va + size:
                return struct.unpack_from(f'<{n}I', self.data, a - va + o)
        raise PropError(f'{a:#x} is not in the program')


def program(disc: T.Disc) -> Program:
    """The program, with its version's shift from 1.00 (the TEKKEN.BIN table's)."""
    tables = {version: at for version, at, _ in T.TABLES}
    version = T.TekkenBin(disc).version
    return Program(disc.file(T.BOOT), tables[version] - tables['1.00'])


def stage_mesh(elf: Program, stage: int, obj: int) -> tuple[int, int]:
    """(mesh index in the stage's object packet, number of meshes the stage declares)."""
    table, count = elf.w(STAGE_OBJECTS + elf.shift + 16 * stage, 2)
    pairs = []
    for k in range(8):
        try:
            n, at = elf.w(table + 8 * k, 2)
        except PropError:
            raise PropError(f'stage {stage}: no object table at {STAGE_OBJECTS + elf.shift + 16 * stage:#x}') from None
        if not n:
            break
        pairs.append((n, at))
    if len(pairs) < 2 or obj >= pairs[1][0]:
        raise PropError(f'stage {stage}: no object {obj}')
    mesh = elf.w(pairs[1][1] + 64 * obj)[0] & 0xFFFF
    return mesh, pairs[0][0]


def object_packet(scene: bytes, meshes: int) -> int:
    """Offset of the object packet in a scene file: u32 count, u32 table, 1, 1,
    a table of `count` increasing offsets that starts at 0 and stays inside."""
    for o in range(0, len(scene) - 16, 16):
        n, tab, one, one2 = struct.unpack_from('<4I', scene, o)
        if n != meshes or one != 1 or one2 != 1 or not 16 <= tab < len(scene) - o - 4 * n:
            continue
        offs = struct.unpack_from(f'<{n}I', scene, o + tab)
        if offs[0] == 0 and all(a < b for a, b in zip(offs, offs[1:])) and offs[-1] < tab:
            return o
    raise PropError(f'no object packet of {meshes} meshes in the scene file')


def vif_codes(data: bytes, o: int, end: int):
    """(command, num, immediate, payload) of each VIF code from o to end."""
    while o + 4 <= end:
        code = struct.unpack_from('<I', data, o)[0]
        cmd, num, imm = (code >> 24) & 0x7F, (code >> 16) & 0xFF, code & 0xFFFF
        o += 4
        if cmd >= 0x60:                                         # UNPACK
            vn, vl = (cmd >> 2) & 3, cmd & 3
            words = ((num or 256) * (32 >> vl) * (vn + 1) + 31) // 32
            yield cmd, num, imm, data[o:o + 4 * words]
            o += 4 * words
        elif cmd == 0x20:                                       # STMASK
            o += 4
        elif cmd in (0x30, 0x31):                               # STROW, STCOL
            o += 16
        elif cmd == 0x4A:                                       # MPG
            o += 8 * (num or 256)
        elif cmd in (0x50, 0x51):                               # DIRECT, DIRECTHL
            o += 16 * (imm or 65536)
        else:
            yield cmd, num, imm, b''


def strips(scene: bytes, start: int, end: int) -> list[dict]:
    """The strips of the mesh from start to end: tex0, prim, and per vertex
    position, normal, (s, t), (r, g, b, a)."""
    out, cur = [], None
    for cmd, num, imm, pay in vif_codes(scene, start + 0x80, end):
        if cmd == 0x6C and num == 5:
            q = struct.unpack_from('<20I', pay)
            gif = q[16] | q[17] << 32
            cur = dict(tex0=q[12] | q[13] << 32, prim=(gif >> 47) & 0x7FF, count=gif & 0x7FFF)
            out.append(cur)
        elif cur is None or cmd < 0x60:
            continue
        elif cmd == 0x6E:
            cur['rgba'] = [tuple(pay[4 * i:4 * i + 4]) for i in range(num)]
        elif cmd == 0x64:
            cur['st'] = [struct.unpack_from('<2f', pay, 8 * i) for i in range(num)]
        elif cmd == 0x68:
            v = [struct.unpack_from('<3f', pay, 12 * i) for i in range(num)]
            cur['normal'], cur['pos'] = v[0::2], v[1::2]
    out = [s for s in out if s['count']]            # the last header of the mesh draws nothing
    good = [s for s in out if len(s.get('pos', ())) == s['count'] == len(s.get('st', ())) == len(s.get('rgba', ()))]
    if len(good) != len(out) or not good:
        raise PropError('a strip of the mesh does not read as expected')
    for s in good:
        t = s['tex0']
        s.update(tbp=t & 0x3FFF, tw=1 << ((t >> 26) & 15), th=1 << ((t >> 30) & 15), cbp=(t >> 37) & 0x3FFF,
                 psm=(t >> 20) & 63, blend=bool(s['prim'] & PRIM_BLEND))
    return good


def triangles(strip_list: list[dict]) -> list[dict]:
    """The strips as triangles (GS order, every other one turned back), degenerate ones left out."""
    out = []
    for number, s in enumerate(strip_list):
        for i in range(len(s['pos']) - 2):
            order = (i, i + 1, i + 2) if i % 2 == 0 else (i + 1, i, i + 2)
            p = [s['pos'][k] for k in order]
            u = [p[1][k] - p[0][k] for k in range(3)]
            v = [p[2][k] - p[0][k] for k in range(3)]
            n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            if abs(n[0]) + abs(n[1]) + abs(n[2]) < 1e-6:
                continue
            out.append(dict(points=p, normal=[s['normal'][k] for k in order], st=[s['st'][k] for k in order],
                            rgba=[s['rgba'][k] for k in order], cbp=s['cbp'], tbp=s['tbp'], tw=s['tw'], th=s['th'],
                            blend=s['blend'], strip=number))
    return out


class Texture:
    """The 4-bit image and the palettes a prop reads, as uploaded."""

    def __init__(self, textures_file: bytes, image_at: int, size: tuple[int, int], palettes):
        ups = {u.at: u for u in T.uploads(textures_file)}
        img = ups.get(image_at)
        if img is None or img.psm != PSMT4 or (img.width, img.height) != size or len(img.data) != size[0] * size[1] // 2:
            raise PropError(f'no {size[0]} x {size[1]} 4-bit image at {image_at:#x} of the textures file')
        self.width, self.height = size
        self.data = img.data
        self.palettes = {}
        for u in ups.values():
            dbp = (struct.unpack_from('<Q', textures_file, u.at + 16)[0] >> 32) & 0x3FFF
            if u.psm == PSMCT32 and (u.width, u.height) == (8, 2) and dbp in palettes:
                self.palettes[dbp] = [tuple(u.data[4 * i:4 * i + 4]) for i in range(16)]
        if set(self.palettes) != set(palettes):
            raise PropError(f'palettes {sorted(set(palettes) - set(self.palettes))} missing from the textures file')

    def index(self, x: int, y: int) -> int:
        b = self.data[(y * self.width + x) // 2]
        return b >> 4 if x & 1 else b & 15

    def texel(self, tri: dict, s: float, t: float):
        """The colour (r, g, b, a: 0..0x80) at (s, t) of a triangle's window: the GS's nearest texel, wrapping."""
        x = int(s * tri['tw']) % tri['tw']
        y = int(t * tri['th']) % tri['th'] + tri['tbp'] // 32 * 128
        if y >= self.height:
            return None
        return self.palettes[tri['cbp']][self.index(x, y)]


def read_prop(disc_path: Path, prop: dict = BOUQUET) -> tuple[list[dict], Texture]:
    """A prop's triangles (in its mesh's frame, PS2 units) and its texture."""
    strip_list, tex = read_strips(disc_path, prop)
    return triangles(strip_list), tex


def read_strips(disc_path: Path, prop: dict = BOUQUET) -> tuple[list[dict], Texture]:
    """A prop's strips (in its mesh's frame, PS2 units) and its texture."""
    with T.Disc(disc_path) as disc:
        elf = program(disc)
        models = M.Models(disc)
        mesh, meshes = stage_mesh(elf, prop['stage'], prop['object'])
        scene = models.read(STAGE_FILE0 + STAGE_FILES * prop['stage'] + 1)
        textures = models.read(STAGE_FILE0 + STAGE_FILES * prop['stage'])
    pk = object_packet(scene, meshes)
    n, tab = struct.unpack_from('<2I', scene, pk)
    offs = struct.unpack_from(f'<{n}I', scene, pk + tab)
    start = pk + offs[mesh]
    end = pk + (offs[mesh + 1] if mesh + 1 < n else tab)
    return strips(scene, start, end), Texture(textures, prop['image_at'], prop['image'], prop['palettes'])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('disc', type=Path)
    ap.add_argument('--sheet', type=Path, help="PNG: the prop's texture, under each of its palettes (Pillow)")
    args = ap.parse_args(argv)
    try:
        tris, tex = read_prop(args.disc)
    except (T.DiscError, PropError, OSError) as e:
        print(f'ttt_props: {e}', file=sys.stderr)
        return 1
    counts = {}
    for t in tris:
        counts[t['cbp']] = counts.get(t['cbp'], 0) + 1
    print(f'bouquet: {len(tris)} triangles')
    for cbp, n in sorted(counts.items()):
        print(f'  palette {cbp} ({PARTS.get(cbp, "?")}): {n}')
    if args.sheet:
        from PIL import Image
        cbps = sorted(counts)
        sheet = Image.new('RGBA', (tex.width * len(cbps), tex.height))
        for k, cbp in enumerate(cbps):
            pal = tex.palettes[cbp]
            for y in range(tex.height):
                for x in range(tex.width):
                    r, g, b, a = pal[tex.index(x, y)]
                    sheet.putpixel((k * tex.width + x, y), (r, g, b, min(255, a * 2)))
        sheet.save(args.sheet)
    return 0


if __name__ == '__main__':
    sys.exit(main())
