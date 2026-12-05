#!/usr/bin/env python3
"""The hand rows of a DR fighter in TTT1's format : one list of positions per pose its moves ask for.

    python tools/psp/dr_hands/pack.py "Devil Jin c0"                        writes <data>/hands/<fighter>/
    python tools/psp/dr_hands/pack.py "Jin c0" --graft <ttt1.3dm> <out.3dm>  test model : a TTT1 model with these hands

Per hand (right : TTT1 row 16, left : row 20), in the frame of the row (TTT1 units) :

  <side>-positions.bin   the row's position block as TTT1 stores it : the lists one after the other, each one
                         u32 2 (1 + borrowed), borrowed slots, u32 own count, own x y z 0 (s16), six empty tails
  <side>.json            order of the lists (DR pose of each), pose table, polygons (slots : 0..5 the ring
                         borrowed from the forearm, then the own vertices ; corners stored as Namco does, clockwise
                         seen from outside), one outward normal per polygon, the measures, where each vertex sits
                         on DR's texture

Pose table (proposal for the engine, see the design note) : entries 0..3 the four levels of the native hand gauge
(open, 1/3, 2/3, fist : the served poses nearest to DR's poses 3 and 4 and to the two steps between them), 4..9
the native special poses (the open hand), 10 + k the k-th served DR pose. The borrowed slots are numbered 0..5
of the forearm's list here : the model's assembler renumbers them once the forearm exists.

<fighter>-hand-events.json : every hand request of the moveset (move, frame, hand, DR pose, table index, fade in
frames), for the moveset packer to retime on its records. `hands_file` writes them as JHD1 version 3 (frame, table
index of the right hand, of the left hand, fade), 255 = hand left as it is.

The graft replaces the hands of a TTT1 model of the same fighter by these (its forearm ring, its materials, the
texture of its nearest polygon) with the 17-step table TTT1 has, so that today's importer and engine take it : it
proves the format, it is not a model to ship. `--long` gives the graft the long pose table above instead (kept by
tools/ttt1/model/convert.py, played by the engine with <Name>-DR-hands.bin version 3) and writes the order of its
lists beside it (<out>.handlists.txt : the <Name>-DR-handlists.txt the moveset packer reads) ; `--fit` scales the
hands to the length of the donor's own (a DR hand is a quarter longer than the TTT1 hand of the same fighter and
goes with a skeleton of DR's lengths) : a test model to judge the poses in game on today's skeleton.
"""
from __future__ import annotations

import argparse, json, struct, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parent / 'study')]
import corpus as C
import build as B, census as CE

ROWS = (16, 20)
LEVELS = 4                 # entries 0..3 of the pose table : the native gauge
FIRST_DR = 10              # entry of the first served DR pose
MAX_NORMALS = 40           # lit colours of the row (Namco : 31 to 37 for a hand ; the engine's limit is 84)
pad4 = lambda b: b + bytes(-len(b) % 4)


# ------------------------------------------------------------------------------------------------ lists
def lists(M, hand, poses):
    """{DR pose: own positions (n, 3) int16 in the frame of the row}."""
    out = {}
    for k in poses:
        X = B.to_row(M, hand.side, hand.pose(hand.src.table[k])[hand.own])
        if np.abs(X).max() > 32767: raise ValueError('hand out of the 16-bit range')
        out[k] = np.rint(X).astype(np.int16)
    return out


def closure(hand, poses):
    """Closure of each pose against the fighter's open hand (pose 3) and fist (pose 4) : 0 open .. 1 fist, by how
    far the fingertips have gone (mean displacement of the last finger rings)."""
    tips = [i for i, n in enumerate(hand.names) if n[0] == 'F' and n[2] == '3']
    P = {k: hand.pose(hand.src.table[k])[tips] for k in set(poses) | {3, 4}}
    d = P[4] - P[3]; den = float((d * d).sum())
    return {k: float(((P[k] - P[3]) * d).sum() / den) for k in poses}


def table(hand, poses):
    """Pose table as indices into the stored lists (`poses` order)."""
    c = closure(hand, poses); near = lambda a: min(range(len(poses)), key=lambda i: abs(c[poses[i]] - a))
    levels = [near(i / (LEVELS - 1)) for i in range(LEVELS)]
    return levels + [levels[0]] * (FIRST_DR - LEVELS) + list(range(len(poses)))


def list_bytes(g1, verts):
    """One TTT1 list of positions : borrowed slots (bytes, 2 x (slot + 1) of the previous list), own vertices."""
    out = struct.pack('<I', 2 * (1 + len(g1))) + struct.pack('<I', len(g1)) + pad4(bytes(g1)) + struct.pack('<I', 0)
    out += struct.pack('<I', len(verts)) + b''.join(struct.pack('<4h', int(x), int(y), int(z), 0) for x, y, z in verts)
    return out + struct.pack('<6I', 0, 0, 0, 0, 0, 0)


def position_block(g1, L):
    return b''.join(list_bytes(g1, v) for v in L)


# ------------------------------------------------------------------------------------------------ polygons
def polygons(hand):
    """Polygons on slots (the borrowed ring first), corners as TTT1 stores them : clockwise seen from outside, a
    quad in strip order. Returns (triangles, quads) with the index of each in hand.polys."""
    slot = {v: i for i, v in enumerate(hand.borrowed + hand.own)}
    tris, quads = [], []
    for k, p in enumerate(hand.polys):
        q = tuple(slot[v] for v in B.flipped(p))
        (tris if len(q) == 3 else quads).append((k, q))
    return tris, quads


def normals(hand, X):
    """Outward unit normal of each polygon for positions X (all vertices, any frame)."""
    out = []
    for p in hand.polys:
        n = np.cross(X[p[1]] - X[p[0]], X[p[2]] - X[p[0]])
        if len(p) == 4: n = n + np.cross(X[p[3]] - X[p[1]], X[p[2]] - X[p[1]])
        out.append(B.unit(n))
    return np.array(out)


def merge_normals(N, most=MAX_NORMALS):
    """(index of the kept normal for each polygon, kept normals) : polygons facing the same way share a lit
    colour, as Namco's do ; the angle allowed grows until at most `most` are left."""
    for cos in (0.999, 0.99, 0.98, 0.96, 0.93, 0.9, 0.85, 0.8):
        kept, idx = [], []
        for n in N:
            j = next((i for i, m in enumerate(kept) if m @ n >= cos), None)
            if j is None: kept.append(n); j = len(kept) - 1
            idx.append(j)
        if len(kept) <= most: break
    return idx, np.array(kept)


def normal_block(Nk):
    out = struct.pack('<3I', 2, 0, 0) + struct.pack('<I', len(Nk))
    out += b''.join(struct.pack('<4h', *(int(round(c * 4096)) for c in n), 0) for n in Nk)
    return out + struct.pack('<2I', 0, 0)


def prim_block(tris, quads, colour):
    """Families 0 (flat triangles) and 1 (flat quads) : slots x 4 at bits 0, 7, 14 (and 23), then the lit colour
    4 x (index + 1)."""
    out = struct.pack('<I', len(tris))
    for k, (a, b, c) in tris: out += struct.pack('<2I', a * 4 | b * 4 << 7 | c * 4 << 14, 4 * (colour[k] + 1))
    out += struct.pack('<I', len(quads))
    for k, (a, b, c, d) in quads: out += struct.pack('<2I', (a * 4 | b * 4 << 7 | c * 4 << 14 | d * 4 << 23) & 0xFFFFFFFF, 4 * (colour[k] + 1))
    return out + struct.pack('<2I', 0, 0)


def tex_block(tris, quads, paint):
    """paint : {polygon: (material, [(u, v) per stored corner])}."""
    mats, uvs = [], []; recs = {0: [], 1: []}
    for fam, group in ((0, tris), (1, quads)):
        for k, q in group:
            m, uv = paint[k]
            if m not in mats: mats.append(m)
            idx = []
            for u, v in uv:
                e = (u & 255) | (v & 255) << 8
                if e not in uvs: uvs.append(e)
                idx.append(uvs.index(e))
            recs[fam].append(bytes([mats.index(m)] + idx))
    if len(uvs) > 255 or len(mats) > 255: raise ValueError('too many texture coordinates for one row')
    out = struct.pack('<I', 4 + 4 * len(mats)) + b''.join(struct.pack('<I', m) for m in mats)
    out += struct.pack('<H', 2 + 2 * len(uvs)) + b''.join(struct.pack('<H', e) for e in uvs)
    return out + bytes([len(tris)]) + b''.join(recs[0]) + bytes([len(quads)]) + b''.join(recs[1]) + bytes([0, 0])


# ------------------------------------------------------------------------------------------------ hand events
def events(M, tables):
    """Every hand request of the fighter's moveset with the table index of its pose : tables = (right, left)
    dicts {DR pose: table index}."""
    out = []
    for r in CE.requests(M.moveset):
        if 'anim' in r: continue
        for h in r['hands']:
            pose = CE.DEFAULTS[h] if r['pose'] is None else r['pose']
            if pose not in tables[h]: continue
            out.append(dict(move=r['move'], name=r['name'], frame=r['frame'], hand=h, pose=pose, index=tables[h][pose], fade=r['fade']))
    return out


def hands_file(records, n):
    """JHD1 version 3 : magic, version, record count n, n offsets (0 : nothing on that record), then at each
    offset a u16 count and count x (frame, table index of hand 0, of hand 1, fade in frames) bytes, 255 = hand
    left as it is. records : {record: [(frame, hand 0, hand 1, fade)]}. Version 2 had a zero for the fade."""
    head = bytearray(struct.pack('<4sII', b'JHD1', 3, n)) + bytes(4 * n); body = bytearray()
    for k, ev in sorted(records.items()):
        struct.pack_into('<I', head, 12 + 4 * k, len(head) + len(body))
        body += struct.pack('<H', len(ev)) + b''.join(struct.pack('<4B', min(f, 255), a, b, min(d, 255)) for f, a, b, d in ev)
    return bytes(head + body)


# ------------------------------------------------------------------------------------------------ package
def texture_of(hand):
    """For each own vertex, where it sits on DR's texture in the rest pose : (object of the mesh, u, v)."""
    src = hand.src; m = src.mesh; Th = src.t_arm; P = src.tris(Th); out = []
    for i in hand.own:
        d, t, bary = B.closest(P, hand.X[i]); tri = Th[t]
        uv = bary @ m.UV[m.T[tri]]
        out.append([int(m.tobj[tri]), round(float(uv[0]), 4), round(float(uv[1]), 4)])
    return out


def package(key, poses=None, out=None):
    M = C.Model(key); cen = CE.census(C.disc(), M.iso[0]); poses = poses or cen['served']
    out = Path(out) if out else CE.folder(M.name, M.costume)
    out.mkdir(parents=True, exist_ok=True); tabs = []; size = 0
    for side in (0, 1):
        hand = B.Hand(M, side); L = lists(M, hand, poses); tb = table(hand, poses)
        g1 = [2 * (i + 1) for i in range(6)]
        blk = position_block(g1, [L[k] for k in poses]); size += len(blk)
        tris, quads = polygons(hand)
        N = normals(hand, B.to_row(M, side, hand.pose(hand.src.table[poses[tb[0]]])) @ np.eye(3))
        colour, Nk = merge_normals(N)
        turned = {k: len(hand.flips(hand.pose(hand.src.table[k]))) for k in poses}
        wrong = sorted({d for k in poses for d in hand.inside_out(hand.pose(hand.src.table[k]))})
        if wrong: raise SystemExit(f'{key} {B.SIDES[side]} hand : {", ".join(wrong)} wound inside out (build.Hand.inside_out)')
        (out / f'{B.SIDES[side]}-positions.bin').write_bytes(blk)
        d = dict(costume=key, side=B.SIDES[side], row=ROWS[side], frame=B.row_frame(M, side)[3], counts=hand.counts(),
                 lists=poses, list_bytes=len(blk) // len(poses), table=tb, table_note='0..3 native levels, 4..9 native special poses, 10 + k served DR pose k',
                 borrowed=g1, triangles=[list(q) for _, q in tris], quads=[list(q) for _, q in quads],
                 polygon_colour=[colour[k] for k, _ in tris] + [colour[k] for k, _ in quads],
                 normals=np.round(Nk, 4).tolist(), turned=turned, measures=hand.measures,
                 wrist_ring=np.round(B.to_row(M, side, hand.X[[hand.idx[f'W{i}'] for i in range(6)]]), 1).tolist(),
                 borrowed_ring=np.round(B.to_row(M, side, hand.X[hand.borrowed]), 1).tolist(),
                 dr_texture=texture_of(hand))
        (out / f'{B.SIDES[side]}.json').write_text(json.dumps(d, default=float) + '\n', encoding='utf-8', newline='\n')
        tabs.append({k: FIRST_DR + i for i, k in enumerate(poses)})
        print(f"{key} {B.SIDES[side]} : {len(poses)} lists of {len(blk) // len(poses)} bytes ({len(blk)} bytes), table of {len(tb)} entries, "
              f"{len(tris)} triangles + {len(quads)} quads, {len(Nk)} lit colours, turned {sum(turned.values())}")
    ev = events(M, tabs)
    (out / 'hand-events.json').write_text(json.dumps(dict(costume=key, defaults=list(CE.DEFAULTS), stance=cen['stance'], events=ev)) + '\n',
                                          encoding='utf-8', newline='\n')
    print(f'{len(ev)} hand events, {size} bytes of lists for both hands (17 lists of Namco : {2 * 17 * (len(blk) // len(poses))}) ->', out)
    return out


# ------------------------------------------------------------------------------------------------ graft
def graft(key, donor, dst, poses=None, long=False, fit=False):
    """A TTT1 model of the same fighter with the built hands in place of its own."""
    sys.path += [str(ROOT / 'tools/ttt1/model')]
    import simulate as SM, convert as CV
    from fmt import load, row, block, prim_verts, parse_b, parse_c_ttt1
    T = load(donor); M = C.Model(key); cen = CE.census(C.disc(), M.iso[0]); poses = poses or cen['served']
    new, words = {}, {}; stored = []
    for side in (0, 1):
        r = ROWS[side]; hand = B.Hand(M, side); L = lists(M, hand, poses); c = closure(hand, poses)
        dl = SM.variants(block(T, row(T, r - 1)[12]), True); nb = len(dl[0]['g1'])
        own0 = np.array([v[:3] for v in dl[0]['verts']], float)
        # --fit : the open hand as long as the donor's (x runs along the fingers from the hand joint)
        k0 = min(poses, key=lambda k: abs(c[k]))
        size = float(own0[:, 0].max()) / float(L[k0][:, 0].max()) if fit else 1.0
        if fit: L = {k: np.rint(v * size).astype(np.int16) for k, v in L.items()}
        # the donor's cuff : which borrowed slot each of its own wrist vertices is joined to
        fams = parse_b(block(T, row(T, r)[1])); mats = parse_c_ttt1(block(T, row(T, r)[2])); recs = []
        for k in range(4):
            for rec in fams[k]: recs.append(prim_verts(k, rec))
        pair = {}
        for sl in recs:
            c4 = sl if len(sl) == 3 else (sl[0], sl[1], sl[3], sl[2])
            for i in range(len(c4)):
                a, b = c4[i], c4[(i + 1) % len(c4)]
                if (a < nb) != (b < nb): pair[max(a, b)] = min(a, b)
        wrist = np.array([own0[o - nb] for o in pair]); wb = list(pair.values())
        W = B.to_row(M, side, hand.X[[hand.idx[f'W{i}'] for i in range(6)]]) * size
        take = []
        for w in W:
            order = np.argsort(np.linalg.norm(wrist - w, axis=1))
            take.append(next(wb[i] for i in order if wb[i] not in take))
        g1 = [dl[0]['g1'][b] for b in take]
        # 17 steps of the closing, each on the stored list of nearest closure (the importer keeps steps 0, 5, 11, 16)
        near = lambda a: min(range(len(poses)), key=lambda i: abs(c[poses[i]] - a))
        blocks = [list_bytes(g1, L[k]) for k in poses]; at = np.cumsum([0] + [len(b) for b in blocks])
        old = row(T, r - 1)[12]; tb_old = block(T, row(T, r - 1)[13]); n = len(tb_old) // 4
        tb = [old + int(at[near(i / 16)]) for i in range(17)] + [old + int(at[near(0)])] * (n - 17)
        if long:                                         # the table of the design note, the rest on the open hand
            ti = table(hand, poses)
            if len(ti) > n: raise ValueError(f'the donor table has {n} entries, the long table needs {len(ti)}')
            tb = [old + int(at[i]) for i in ti + [ti[0]] * (n - len(ti))]
            stored.append(f"{side} {FIRST_DR} {' '.join(map(str, poses))}")
        new[old] = b''.join(blocks); new[row(T, r - 1)[13]] = b''.join(struct.pack('<I', e) for e in tb)
        # polygons, lit colours, paint of the donor's nearest polygon
        tris, quads = polygons(hand); X0 = B.to_row(M, side, hand.pose(hand.src.table[poses[near(0)]])) * size
        colour, Nk = merge_normals(normals(hand, X0))
        cen_d = []
        for sl in recs:
            pts = [own0[s - nb] for s in sl if s >= nb]
            cen_d.append(np.mean(pts, 0) if pts else np.full(3, 1e9))
        cen_d = np.array(cen_d); paint = {}
        for k, q in tris + quads:
            j = int(np.linalg.norm(cen_d - X0[list(hand.polys[k])].mean(0), axis=1).argmin())
            uv = [x for x in mats[j][2] if x is not None] or [(0, 0)]
            paint[k] = (mats[j][1], [uv[min(i, len(uv) - 1)] for i in range(len(q))])
        new[row(T, r)[0]] = normal_block(Nk); new[row(T, r)[1]] = prim_block(tris, quads, colour)
        new[row(T, r)[2]] = tex_block(tris, quads, paint)
        print(f'{B.SIDES[side]} hand : {len(poses)} lists, borrowed ring on the donor slots {take}, {len(Nk)} lit colours'
              + (f', scaled by {size:.3f}' if fit else ''))
    Path(dst).write_bytes(CV.rebuild(T, new, words=words))
    if long: Path(str(dst) + '.handlists.txt').write_text(''.join(ln + '\n' for ln in stored), encoding='utf-8', newline='\n')
    # read back
    T2 = load(dst)
    for side in (0, 1):
        v = SM.variants(block(T2, row(T2, ROWS[side] - 1)[12]), True)
        f = parse_b(block(T2, row(T2, ROWS[side])[1]))
        print(f'  read back {B.SIDES[side]} : {len(v)} lists of {len(v[0]["verts"])} own vertices, polygons per family {[len(x) for x in f]}')
    print('->', dst)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('costume'); ap.add_argument('--poses'); ap.add_argument('--out')
    ap.add_argument('--graft', nargs=2, metavar=('TTT1_MODEL', 'OUT'))
    ap.add_argument('--long', action='store_true', help='graft : the long pose table (entries 10 + k = the k-th list)')
    ap.add_argument('--fit', action='store_true', help='graft : hands scaled to the length of the donor hands')
    a = ap.parse_args()
    poses = [int(x) for x in a.poses.split(',')] if a.poses else None
    if a.graft: graft(a.costume, a.graft[0], a.graft[1], poses, a.long, a.fit)
    else: package(a.costume, poses, a.out)


if __name__ == '__main__':
    main()
