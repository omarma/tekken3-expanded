#!/usr/bin/env python3
"""Corpus of the TTT1 model study.

Everything comes from tektagt.zip; nothing is written into the repository. Data folder
(outside the checkout, durable): $TTT1_STUDY.

    python tools/ttt1/study/corpus.py --ttt1 <path>/tektagt.zip

writes, when missing:
  rom/       tools/ttt1/extract.py (archives, animations, characters.csv)
  regions/   bankedroms.bin, maincpu_rom.bin (for tools/ttt1/rom_ram.py)

The other tools of this folder import this module:
  costumes()          the 119 model slots (character, variant, model, textures)
  Model(costume)      rows, polygons posed in the guard stance, textures
  BODY                TTT1 row -> body part
"""
from __future__ import annotations

import numpy as np
import argparse, csv, functools, hashlib, json, os, shutil, struct, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / 'tools/ttt1/model'), str(ROOT / 'tools/ttt1'), str(ROOT / 'tools')]
# the setup's work folder (tools/psp/dr_model_install.py Chain), unless TTT1_STUDY names another
DATA = Path(os.environ.get('TTT1_STUDY') or ROOT / 'workspace/ttt1-import/dr-models/ttt1-study')
ROM, REGIONS, OUT = DATA / 'rom', DATA / 'regions', DATA / 'out'

# TTT1 row -> (part, side). Tree: root 0; torso 1 (+ second meshes 2, 3); pelvis 4
# (+ 5, 6); legs 7-9 and 10-12 under the pelvis; arms 13-16 and 17-20 under the torso; head 21
# (+ 22, 23); accessory bones 24-29 (parts 18-23). Side: sign of the lateral offset (z) of the
# thigh and the shoulder; A (z < 0) = the character's right, B (z > 0) = left (Jin's tattoo
# on row 18, the flame of his trousers on row 7).
BODY = {0: ('root', ''), 1: ('torso', ''), 2: ('torso', ''), 3: ('torso', ''),
        4: ('pelvis', ''), 5: ('pelvis', ''), 6: ('pelvis', ''),
        7: ('thigh', 'A'), 8: ('tibia', 'A'), 9: ('foot', 'A'),
        10: ('thigh', 'B'), 11: ('tibia', 'B'), 12: ('foot', 'B'),
        13: ('shoulder', 'A'), 14: ('arm', 'A'), 15: ('forearm', 'A'), 16: ('main', 'A'),
        17: ('shoulder', 'B'), 18: ('arm', 'B'), 19: ('forearm', 'B'), 20: ('main', 'B'),
        21: ('head', ''), 22: ('head', ''), 23: ('head', ''),
        **{r: ('accessory', '') for r in range(24, 30)}}
BONE_OF = {2: 1, 3: 1, 5: 4, 6: 4, 22: 21, 23: 21}   # second mesh -> row that carries its bone
PARTS = ['torso', 'pelvis', 'thigh', 'tibia', 'foot', 'shoulder', 'arm', 'forearm', 'main', 'head', 'accessory']
FAMILIES = ('FT3', 'FT4', 'GT3', 'GT4')     # triangle / quad, flat (F) / gouraud (G), all textured

# Character families (for the averages per type).
KIND = {}
for _n in ('PAUL LAW LEI HWOARANG EDDY TIGER JIN BRYAN HEIHACHI KAZUYA WAN LEE BAEK BRUCE').split(): KIND[_n] = 'man'
for _n in ('KING', 'ARMOR KING', 'GANRYU'): KIND[_n] = 'heavy man'
for _n in ('NINA XIAOYU JULIA ANNA MICHELLE KUNIMITSU JUN UNK').split(): KIND[_n] = 'woman'
for _n in ('YOSHIMITSU', 'OGRE', 'TRUE OGRE', 'DEVIL', 'ANGEL'): KIND[_n] = 'creature'
for _n in ('KUMA', 'PANDA', 'ROGER', 'ALEX'): KIND[_n] = 'animal'
for _n in ('GUN JACK', 'JACK-2', 'P-JACK', 'MOKUJIN', 'TETSUJIN'): KIND[_n] = 'robot / puppet'


def build(zip_path: Path) -> None:
    import extract as E, arcade_model_probe as P
    # Whole when its last file is there (tools/ttt1/extract.py): a folder cut short, the setup closed meanwhile, is made again.
    if not (ROM / 'stages.csv').exists():
        if ROM.exists(): shutil.rmtree(ROM)
        DATA.mkdir(parents=True, exist_ok=True)
        E.main(['--ttt1', str(zip_path), '--output', str(ROM)])
    if not all((REGIONS / n).exists() for n in ('bankedroms.bin', 'maincpu_rom.bin')):
        sets = json.loads(P.MANIFEST.read_text(encoding='utf-8'))['sets']
        wanted = [r for r in sets[P.ttt_set(zip_path)]['regions'] if r['name'] in ('maincpu:rom', 'bankedroms')]
        regions, _ = P.reconstruct(zip_path, {'regions': wanted})
        REGIONS.mkdir(parents=True, exist_ok=True)
        (REGIONS / 'bankedroms.bin').write_bytes(regions['bankedroms'])
        (REGIONS / 'maincpu_rom.bin').write_bytes(regions['maincpu:rom'])
    OUT.mkdir(exist_ok=True)


@functools.lru_cache(maxsize=None)
def game() -> bytes:
    return (ROM / 'game.bin').read_bytes()


def gword(a: int, fmt: str = '<I'):
    """Reads the program at game address a (80010000 + ...)."""
    v = struct.unpack_from(fmt, game(), a - 0x80010000)
    return v[0] if len(v) == 1 else v


def _file(key: str) -> bytes:
    a, n = key.split('/')
    p = ROM / 'archive' / a / f'{n}.bin'
    return (p if p.exists() else p.with_suffix('.tim')).read_bytes()


@functools.lru_cache(maxsize=None)
def costumes() -> tuple:
    """One entry per (character, variant): dict index, variant, name, slot, model, tex, kind, sha."""
    out = []
    for r in csv.DictReader(open(ROM / 'characters.csv', encoding='utf-8')):
        m = _file(r['model'])
        out.append(dict(index=int(r['index']), variant=int(r['variant']), name=r['name'], slot=int(r['slot']),
                        model=r['model'], tex=r['textures'], moveset=int(r['moveset']),
                        kind=KIND[r['name']], sha=hashlib.sha1(m).hexdigest()[:10],
                        tsha=hashlib.sha1(_file(r['textures'])).hexdigest()[:10]))
    return tuple(out)


def label(c: dict) -> str:
    return f"{c['name'].title()} v{c['variant']} (slot {c['slot']})"


class Model:
    """A TTT1 3DMK model and its textures."""

    def __init__(self, c: dict):
        from fmt import nrows, row
        self.c = c
        self.m = _file(c['model']); self.tex = _file(c['tex'])
        self.n = nrows(self.m)
        self.rows = [row(self.m, r) for r in range(self.n)]
        self.scale = struct.unpack_from('<I', self.m, 4)[0]

    def active(self, r: int) -> bool:
        return bool(self.rows[r][10])

    def polys_raw(self, r: int):
        """Polygon families of row r: 4 lists of records."""
        from fmt import parse_b, block
        w = self.rows[r]
        return parse_b(block(self.m, w[1])) if w[1] > 2 else [[], [], [], []]

    def positions(self, r: int, ttt1=True):
        """Position lists of row r (block d of row r - 1): one per variant."""
        import simulate as SM
        from fmt import block
        if r == 0 or self.rows[r - 1][12] <= 2: return []
        return SM.variants(block(self.m, self.rows[r - 1][12]), ttt1)

    def materials(self, r: int):
        from fmt import parse_c_ttt1, block
        w = self.rows[r]
        return parse_c_ttt1(block(self.m, w[2])) if w[2] > 2 else []

    @functools.cached_property
    def pose(self):
        """Guard stance (first frame of the idle) of the character's moveset."""
        import rom_ram as R, native_sheet as NS
        bank = R.load(REGIONS)[0]
        return NS.idle_pose(R.boot(REGIONS), bank, self.c['index'], self.c['variant'])

    def world(self, pose=None):
        import native_sheet as NS
        return NS.world(self.m, pose or self.pose)

    def geometry(self, pose=None, variants=None, hang=True):
        """Posed polygons: list of dict(row, fam, slots, P [3 or 4 3D points], uv, mat, rec).
        hang: the spring accessory bones (hair, coat tails, tails) hang as in the game instead of
        keeping the file's rest pose (native_sheet: largest drop that does not cross the body)."""
        import simulate as SM, native_sheet as NS, rom_ram as R
        from fmt import prim_verts
        order = [(r, None) for r in range(1, self.n) if self.active(r) and self.rows[r - 1][12] > 2]
        def build(W):
            return SM.assemble(order, self.m, ttt1=True, variants=variants,
                               xform=lambda r: ((W[r][0] * 4096).tolist(), W[r][1].tolist(), 0, 0, 1))
        def tris_of(geo, rows):
            out = []
            for r, _ in order:
                if r not in rows: continue
                for k, fl in enumerate(self.polys_raw(r)):
                    for rec in fl:
                        P = [geo[r][s] for s in prim_verts(k, rec)]
                        for a, b, c in ([(0, 1, 2)] if k in (0, 2) else [(0, 1, 2), (1, 3, 2)]):
                            if None not in (P[a], P[b], P[c]): out.append((P[a], P[b], P[c]))
            return np.array(out, float).reshape(-1, 3, 3)
        pose = pose or self.pose
        W = NS.world(self.m, pose); geo = build(W)
        swing = self.springs if hang else {}
        rows = {b + 6 for b in swing}
        if rows and len(tris_of(geo, rows)):
            body = NS.inside(tris_of(geo, NS.BODY_ROWS))
            probe = lambda t: np.concatenate([t.reshape(-1, 3), (t + t[:, [1, 2, 0]]).reshape(-1, 3) / 2, t.mean(1)])
            rest = int(body(probe(tris_of(geo, rows))).sum())
            for k in np.linspace(1, 0, 21)[:-1]:
                W2 = NS.world(self.m, pose, set(swing), k); g = build(W2)
                pr = probe(tris_of(g, rows))
                if int(body(pr).sum()) <= rest + NS.TOUCH * len(pr): geo, W = g, W2; break
        out = []
        for r, _ in order:
            mats = self.materials(r); j = 0
            for k, fl in enumerate(self.polys_raw(r)):
                for rec in fl:
                    slots = prim_verts(k, rec)
                    mat, uv = (mats[j][1], mats[j][2]) if j < len(mats) else (None, None); j += 1
                    out.append(dict(row=r, fam=k, slots=slots, P=[geo[r][s] for s in slots], uv=uv, mat=mat, rec=rec))
        return out, geo, W

    @functools.cached_property
    def springs(self):
        """{TTT1 bone 18..23: block of 12 halfwords}: accessory bones the arcade game swings (tools/ttt1/accessories.py)."""
        import accessories, rom_ram as R
        return accessories.blocks(R.select(R.boot(REGIONS), self.c['index'], self.c['variant']), self.c['slot'])

    def influences(self):
        """Vertex origin: {row: [cell -> {bone: weight}]} after the row is processed
        (128 buffer cells), replaying the assembly of simulate.assemble (exact TTT1 rules)
        on symbolic weights. A vertex owned by row r is {bone(r): 1}; a weld adds shares
        in sixteenths, normalised to a total of 1. Hand variant 0.
        bone(r) = the row that carries the bone (second meshes: 2, 3 -> 1; 5, 6 -> 4; 22, 23 -> 21)."""
        import simulate as SM
        from fmt import block
        bone = lambda r: BONE_OF.get(r, r)
        cache, cachew = {}, {}
        scratch, scratchw = [None] * 128, [16] * 128
        out = {}
        def comb(part, pw, v, w):
            tot = pw + w
            if not tot: return v
            S = {b: x * pw for b, x in part.items()}       # part: normalised, weighs pw sixteenths
            for b, x in v.items(): S[b] = S.get(b, 0) + x * w
            return {b: x / tot for b, x in S.items()}
        for r in range(1, self.n):
            if not self.active(r) or self.rows[r - 1][12] <= 2: continue
            a = SM.variants(block(self.m, self.rows[r - 1][12]), True)[0]
            L = [scratch[b // 2 - 1] if 0 <= b // 2 - 1 < 128 else None for b in a['g1']]
            L += [cache.get(e) for e in a['g2']]
            s = len(L); L += [{bone(r): 1.0} for _ in a['verts']]
            before, beforew, cache0, cachew0 = list(scratch), list(scratchw), dict(cache), dict(cachew)
            copies = []
            for gi, grp in enumerate(a['tails'][:5]):
                for f in grp:
                    if s >= len(L): break
                    idx = f & 0xff; t = idx // 2 - 1; w = (f >> 8) & 0x1f; v = L[s]
                    if v is not None:
                        if gi == 0:
                            if cache.get(idx) is not None: L[s] = comb(cache[idx], cachew.get(idx, 16), v, w)
                            cache[idx] = L[s]; cachew[idx] = 16
                        elif gi == 1:
                            if cache0.get(idx) is not None: L[s] = comb(cache0[idx], cachew0.get(idx, 16), v, w)
                        elif gi == 2:
                            if 0 <= t < 128 and before[t] is not None: L[s] = comb(before[t], beforew[t], v, w)
                        elif gi == 3:
                            cache[idx] = v; cachew[idx] = w
                        elif gi == 4:
                            copies.append((t, s, w))
                    s += 1
            scratch[:len(L)] = L; scratchw[:len(L)] = [16] * len(L)
            for t, sl, w in copies:
                if 0 <= t < 128 and L[sl] is not None: scratch[t] = L[sl]; scratchw[t] = w
            out[r] = list(scratch)
        return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--ttt1', type=Path, default=os.environ.get('TTT1_ZIP'), required=not os.environ.get('TTT1_ZIP'))
    a = ap.parse_args(argv)
    build(a.ttt1)
    cs = costumes()
    print(f'{len(cs)} slots, {len({c["sha"] for c in cs})} distinct models, '
          f'{len({c["tsha"] for c in cs})} distinct texture sets -> {DATA}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())


# --- Program tables (the game's code at 80102A38, 8010D6D8, 80163554) ---

FACES, FACE_POS, FACE_SIZE = 0x801945D8, 0x80193FE0, 0x801940CC
FACE_IDLE, FACE_FLAG, FACE_ATTR = 0x801949C0, 0x80194A40, 0x80194AC0       # per slot: expression
HAND_3D8, HAND_DEFAULT, HAND_HIT, HAND_ALT = 0x801943D8, 0x80194458, 0x801944D8, 0x80194558
# set_accessory_flags (80163554): flags +0x1268 per slot
FLAGS = {**{s: 0x1000 for s in (18, 19, 40, 88, 89)}, **{s: 3 for s in (32, 33, 102, 103)},
         66: 0x202, 110: 0x202, 67: 0x402, 8: 0xC, 9: 0xC, 79: 0xC, 78: 0x14,
         58: 0x20, 59: 0x20, 115: 0x20, **{s: 0x80 for s in (30, 31, 100, 101, 107)},
         **{s: 0x40 for s in (22, 23, 92, 93)}}


def face(slot: int):
    """Face expressions of a slot, or None: dict(shown=(x, y), size=(w, h) in VRAM halfwords
    and lines, rest=(x, y) where the arcade game keeps the rest image, alt=[(x, y) or None] x 5
    (expressions 1..5), blink, flag, attr = expression for the blink, for moves with flag 0x800 and
    for moves with attribute 4). Positions relative to the player's texture base."""
    g = game(); e = struct.unpack_from('8b', g, FACES - 0x80010000 + 8 * slot)
    if e[0] < 0: return None
    pos = lambda k: struct.unpack_from('<2h', g, FACE_POS - 0x80010000 + 4 * k)
    return dict(shown=pos(e[0]), size=struct.unpack_from('<2h', g, FACE_SIZE - 0x80010000 + 4 * e[1]),
                rest=pos(e[2]) if e[2] >= 0 else None, alt=[pos(k) if k >= 0 else None for k in e[3:]],
                blink=gword(FACE_IDLE + slot, 'B'), flag=gword(FACE_FLAG + slot, 'B'), attr=gword(FACE_ATTR + slot, 'B'))


def hand_tables(slot: int):
    return dict(t3d8=gword(HAND_3D8 + slot, 'B'), default=gword(HAND_DEFAULT + slot, 'B'),
                hit=gword(HAND_HIT + slot, 'B'), alt=gword(HAND_ALT + slot, 'B'), flags=FLAGS.get(slot, 0))


def region(model, x, y, w, h, mode, clut):
    """RGBA image of a VRAM rectangle (x, w in halfwords) read in mode 0 (4 bits) or 1 (8 bits)."""
    from tex import vram_from_tims, rgba, PAL_Y
    from PIL import Image
    v = vram_from_tims(model.tex); per = 4 if mode == 0 else 2
    cx, cy = (clut & 63) * 16, ((clut >> 6) & 0x1ff) + PAL_Y
    im = Image.new('RGBA', (w * per, h)); px = im.load()
    for j in range(h):
        for i in range(w * per):
            hw = v[y + j][x + i // per]
            k = (hw >> (4 * (i % 4))) & 15 if mode == 0 else (hw >> (8 * (i % 2))) & 255
            px[i, j] = rgba(v[cy][cx + k])
    return im


def vram_xy(mat, uv):
    """Texture corner -> (x in halfwords, y) in the player's VRAM."""
    page = mat >> 16; mode = (page >> 7) & 3
    return (page & 15) * 64 + uv[0] / (4 if mode == 0 else 2 if mode == 1 else 1), (256 if page & 16 else 0) + uv[1]
