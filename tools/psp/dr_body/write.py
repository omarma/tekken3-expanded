"""Writes a built body as a TTT1 model file (3DMK, 30 rows) and brings it to the engine's format.

The file uses only what the engine draws: a vertex belongs to one bone, or to two bones half and half ; no other
weight. How the pieces share vertices (the scheme the import chain of the guests already converts and the game
already plays):

  - a polygon is drawn by the LAST of the pieces its vertices belong to, in the engine's drawing order ; so a
    piece never draws a polygon that touches a later piece, and the bare chest is drawn by its neighbours ;
  - a vertex of an earlier piece is deposited whole in the cache by its piece (end group 4, weight 16) and
    borrowed from the cache by the piece that draws ;
  - a vertex welded between an earlier piece Q and the drawing piece P : Q deposits its half (group 4, weight 8),
    P adds its own half (group 2, weight 8) ; when a still later piece needs it, P deposits the result (group 1) ;
  - cache entries (1..255) are reused once their last reader is drawn ; tools/ttt1/model/convert.py reallocates
    them for the engine and translates the welds.

Polygons: the four families of the format (triangle / quad, flat / shaded). A flat polygon reads one lit colour
(its own normal), a shaded one a colour per corner (vertex normals). The engine lights at most about 84 normals
a row: over MAX_COLOURS the normals of a row are clustered.

Texture: a face that is not painted (tools/psp/dr_paint) reads a 4 x 4 texel swatch of one flat colour per
drawing piece, in one 16-colour image.
"""
from __future__ import annotations

import struct, subprocess, sys
from collections import defaultdict
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

NROWS = 30
HDR = 24 + NROWS * 56
MAX_LIST = 110                    # slots of a row's vertex list (the format's buffer holds 128)
MAX_COLOURS = 60                  # lit colours a row (TTT1's own models stop at 69)
SECOND = {2: 1, 6: 4, 22: 21, 23: 21}          # second meshes: the row that owns their bone
SWATCH = 4                        # texels a side of a colour swatch
CLUT = 1 << 6                     # palette on line 1 of the player's palettes, x = 0


def pad4(b): return b + b'\0' * (-len(b) % 4)


def cluster(N, k):
    """(index of each normal in a reduced list, the reduced list): identity when len(N) <= k, else k-means on the
    directions (deterministic start)."""
    if len(N) <= k: return np.arange(len(N)), N
    rng = np.random.default_rng(0); Cn = [N[rng.integers(len(N))]]
    for _ in range(k - 1):
        d = 1 - np.max(N @ np.array(Cn).T, axis=1); Cn.append(N[np.argmax(d)])
    Cn = np.array(Cn)
    for _ in range(20):
        lab = np.argmax(N @ Cn.T, axis=1)
        for j in range(k):
            sel = N[lab == j]
            if len(sel): c = sel.sum(0); Cn[j] = c / (np.linalg.norm(c) or 1)
    return np.argmax(N @ Cn.T, axis=1), Cn


def split_rows(faces, rows, cap):
    """Shares the faces of a piece between its rows (at most `cap` vertices each), growing compact regions."""
    import heapq
    if len({i for f in faces for i in f['v']}) <= cap: return [list(faces)] + [[] for _ in rows[1:]]
    by_v = defaultdict(list)
    for k, f in enumerate(faces):
        for i in f['v']: by_v[i].append(k)
    left = set(range(len(faces))); out = []
    for _ in rows:
        verts = set(); part = []; heap = []
        while True:
            if not heap:                                # the start, or a part not connected to the region: the first face left that fits
                rest = [k for k in sorted(left) if len(verts | set(faces[k]['v'])) <= cap]
                if not rest: break
                heap = [(0, rest[0])]
            _, k = heapq.heappop(heap)
            if k not in left: continue
            new = set(faces[k]['v']) - verts
            if len(verts) + len(new) > cap: continue
            left.discard(k); part.append(faces[k]); verts |= new
            for i in faces[k]['v']:
                for k2 in by_v[i]:
                    if k2 in left: heapq.heappush(heap, (len(set(faces[k2]['v']) - verts), k2))
        out.append(part)
    if left: return pack_rows(faces, rows, cap)                 # regions grown one after the other waste slots: lay whole parts
    return out


def pack_rows(faces, rows, cap):
    """Shares the faces of a piece between its rows when growing regions one after the other does not fit them (the
    head of Devil Jin with its hair, fringe and horns: 307 vertices for three rows of 110). A vertex used by two rows
    takes a slot in each, so the faces that share vertices stay together where they can: the piece is taken apart
    into its connected parts (a horn, a ribbon of the fringe, the cap of the hair, the skin), the parts drawn over the
    others first (their bias: the first emitted is on top at equal depth) then the largest first, and each is laid
    whole in the first row that has room. A part too large for any row is cut: a compact region of it fills the
    emptiest row, and what is left is laid in turn. Within a row the faces keep the order they came in."""
    import heapq
    place = {id(f): k for k, f in enumerate(faces)}
    def parts(fs):
        parent = list(range(len(fs))); owner = {}
        def find(a):
            while parent[a] != a: parent[a] = parent[parent[a]]; a = parent[a]
            return a
        for k, f in enumerate(fs):
            for i in f['v']:
                if i in owner: parent[find(k)] = find(owner[i])
                else: owner[i] = k
        got = defaultdict(list)
        for k, f in enumerate(fs): got[find(k)].append(f)
        return list(got.values())
    verts = lambda fs: {i for f in fs for i in f['v']}
    rank = lambda fs: (-max(f.get('bias', 0) for f in fs), -len(verts(fs)), min(place[id(f)] for f in fs))
    used = [set() for _ in rows]; out = [[] for _ in rows]; todo = sorted(parts(list(faces)), key=rank)
    while todo:
        part = todo.pop(0); vs = verts(part)
        k = next((k for k in range(len(rows)) if len(used[k] | vs) <= cap), None)
        if k is not None: out[k] += part; used[k] |= vs; continue
        k = min(range(len(rows)), key=lambda k: len(used[k])); by_v = defaultdict(list)
        for j, f in enumerate(part):
            for i in f['v']: by_v[i].append(j)
        left = set(range(len(part))); took = []; heap = [(0, min(left, key=lambda j: place[id(part[j])]))]
        while heap:
            _, j = heapq.heappop(heap)
            if j not in left or len(used[k] | set(part[j]['v'])) > cap: continue
            left.discard(j); took.append(part[j]); used[k] |= set(part[j]['v'])
            for i in part[j]['v']:
                for j2 in by_v[i]:
                    if j2 in left: heapq.heappush(heap, (len(set(part[j2]['v']) - used[k]), j2))
        if not took: raise SystemExit(f'{len(faces)} faces: {sum(len(x) for x in [part] + todo)} do not fit in {len(rows)} rows of {cap} vertices')
        out[k] += took; todo = sorted(parts([part[j] for j in sorted(left)]) + todo, key=rank)
    return [sorted(fs, key=lambda f: place[id(f)]) for fs in out]


def write_3dmk(path, scale, bones, pieces, draw, verts, faces, hands=None, poses=None, colours=None, packed=False):
    """Writes the model.
      scale   header percentage ; bones {row: dict(offset, parent_part)} for the 18 animated rows ; an accessory row
              (24 to 29: a bone the game swings, with no animation channel) also gives rotation, the three angles of
              its rest rotation in its parent's frame (16 bits a turn), and is named in `draw` after the others ;
      pieces  {name: dict(rows=[TTT1 rows], R (3 x 3), origin (3,))} : a vertex p of the rest pose is R^T (p - origin)
              in the piece's rows ; draw : the TTT1 rows in the engine's drawing order ;
      verts   [dict(p (3,), pieces (one or two names), n (3,) normal in the rest pose)] ; `lit` {name: normal} gives the
              normal a piece lights the vertex with in place of n (tools/psp/dr_body/lit.py) ;
      faces   [dict(v (3 or 4 vertex numbers, counter-clockwise seen from outside), colour (1..15), flat, two, bias)] ;
              a painted face also has mat (its material word: page and palette) and uv ((u, v) per vertex of v) ;
              a shaded face may have n (a normal per vertex of v, rest pose) in place of its vertices' normals: the two
              faces of a thin shell are lit apart at the vertices they share ;
      hands   {row: dict(positions, normals, polygons, texture: the row's blocks as bytes ; table: offsets of the
              pose lists inside positions)} : the hand rows of tools/psp/dr_hands, whose borrowed slots must
              already name the forearm's list (slot_of in the report of a first pass).
      poses   {row: dict(lists: [{vertex number: p (3,)}, ...], table: [number of a list, ...])} : a row that stores
              more than one list of positions, as Namco's wings do (a list per pose, no bone). The first list is the
              rest pose of `verts` ; each further list gives other positions to the row's own vertices it names ;
              the table (may be empty) is what the engine steps through.
      colours the most lit colours a row may have (default: MAX_COLOURS).
    Returns a dict of what was written (per row: slots, own, borrowed, welded, polygons, colours, cache entries)."""
    piece_of_row = {r: p for p, d in pieces.items() for r in d['rows']}
    rank = {p: min(draw.index(r) for r in d['rows']) for p, d in pieces.items()}
    vp = [tuple(v['pieces']) for v in verts]
    # 1. the piece that draws each face
    by_piece = defaultdict(list)
    for f in faces:
        p = max({k for i in f['v'] for k in vp[i]}, key=lambda k: rank[k])
        by_piece[p].append(f)
    row_faces = {}
    for p, fs in by_piece.items():
        fs = sorted(fs, key=lambda f: -f.get('bias', 0))                 # layers first: at equal depth the first emitted is on top
        for r, part in zip(pieces[p]['rows'], (pack_rows if packed and len(pieces[p]['rows']) > 1 else split_rows)(fs, pieces[p]['rows'], MAX_LIST)):
            if part: row_faces[r] = part
    # 2. what each vertex is to each row ; what the earlier pieces must deposit
    need_full, need_half, need_redep, roles = defaultdict(set), defaultdict(set), set(), {}
    for r in draw:
        p = piece_of_row.get(r)
        if r not in row_faces: continue
        ro = {}
        for i in sorted({i for f in row_faces[r] for i in f['v']}):
            pc = vp[i]
            if len(pc) == 1 and pc[0] == p: ro[i] = ('own',)
            elif len(pc) == 1: ro[i] = ('borrow', pc[0]); need_full[pc[0]].add(i)
            elif p in pc:
                q = next(k for k in pc if k != p); ro[i] = ('weld', q); need_half[q].add(i)
            else:
                last = max(pc, key=lambda k: rank[k]); first = min(pc, key=lambda k: rank[k])
                ro[i] = ('borrow', last); need_half[first].add(i); need_redep.add((last, i))
        roles[r] = ro
    for p, d in pieces.items():                                          # deposits of vertices the piece draws nothing with
        dep = need_full[p] | need_half[p] | {i for (q, i) in need_redep if q == p}
        have = set().union(*[set(roles.get(r, {})) for r in d['rows']]) if d['rows'] else set()
        for i in sorted(dep - have):
            cands = [r for r in d['rows'] if r in roles] or [d['rows'][0]]
            r0 = min(cands, key=lambda r: len(roles.get(r, {})))
            if len(roles.get(r0, {})) >= MAX_LIST:
                r0 = next((r for r in d['rows'] if r not in roles), r0)
            roles.setdefault(r0, {}); row_faces.setdefault(r0, [])
            pc = vp[i]
            roles[r0][i] = ('own',) if len(pc) == 1 or i in need_half[p] else ('weld', next(k for k in pc if k != p))
    # 3. cache entries: one per deposit, alive until its last reader
    t_of = {r: k for k, r in enumerate(draw)}; dep_row = {}
    for r in draw:
        p = piece_of_row.get(r)
        for i, ro in roles.get(r, {}).items():
            if ro[0] == 'own' and i in need_full[p]: dep_row.setdefault(('full', i), r)
            if ro[0] == 'own' and i in need_half[p]: dep_row.setdefault(('half', i), r)
            if ro[0] == 'weld' and i in need_half[p]: dep_row.setdefault(('half', i), r)
    last_read = defaultdict(int)
    for r in draw:
        for i, ro in roles.get(r, {}).items():
            if ro[0] == 'borrow':
                key = ('half', i) if (ro[1], i) in need_redep else ('full', i)
                last_read[key] = max(last_read[key], t_of[r])
            elif ro[0] == 'weld': last_read[('half', i)] = max(last_read[('half', i)], t_of[r])
    entry, busy = {}, {}
    for key, r in sorted(dep_row.items(), key=lambda kv: (t_of[kv[1]], kv[0])):
        if key not in last_read: continue
        e = next(e for e in range(1, 256) if busy.get(e, -1) < t_of[r])
        entry[key] = e; busy[e] = last_read[key]
    for r in draw:                                                       # every read has its deposit, made earlier
        for i, ro in roles.get(r, {}).items():
            key = None
            if ro[0] == 'borrow': key = ('half', i) if (ro[1], i) in need_redep else ('full', i)
            elif ro[0] == 'weld': key = ('half', i)
            if key and (key not in entry or t_of[dep_row[key]] >= t_of[r]):
                raise SystemExit(f'row {r}: vertex {i} ({ro}) reads a cache entry nothing deposited before it')
    # 4. blocks
    blocks = bytearray(); words = {r: [0] * 14 for r in range(NROWS)}; report = {}
    def put(b):
        off = HDR + len(blocks); blocks.extend(pad4(b)); return off
    def local(p, x): return pieces[p]['R'].T @ (np.asarray(x, float) - pieces[p]['origin'])
    pos_block = {}
    for r in draw:
        if r not in roles: continue
        p = piece_of_row[r]; ro = roles[r]
        g2 = [i for i, x in ro.items() if x[0] == 'borrow']
        grp = {1: [], 2: [], 4: [], 0: []}
        for i, x in ro.items():
            if x[0] == 'weld': grp[1 if (p, i) in need_redep else 2].append(i)
            elif x[0] == 'own':
                dep = any(k in entry and dep_row.get(k) == r for k in (('full', i), ('half', i)))
                grp[4 if dep else 0].append(i)
        own = grp[1] + grp[2] + grp[4] + grp[0]
        slots = {i: k for k, i in enumerate(g2 + own)}
        if len(slots) > MAX_LIST and not packed:                        # what a piece must deposit for the others did not fit: its parts laid whole take fewer slots
            return write_3dmk(path, scale, bones, pieces, draw, verts, faces, hands, poses, colours, packed=True)
        if len(slots) > MAX_LIST: raise SystemExit(f'row {r} ({p}): {len(slots)} slots, more than {MAX_LIST}')
        g2b = [entry[('half', i)] if (ro[i][1], i) in need_redep else entry[('full', i)] for i in g2]
        t1 = [(8 << 8) | entry[('half', i)] for i in grp[1]]
        t2 = [(8 << 8) | entry[('half', i)] for i in grp[2]]
        t4 = [((16 << 8) | entry[('full', i)]) if (('full', i) in entry and dep_row[('full', i)] == r)
              else ((8 << 8) | entry[('half', i)]) for i in grp[4]]
        def a_list(moved):
            b = struct.pack('<3I', 2 * (1 + len(g2)), 0, len(g2)) + pad4(bytes(g2b)) + struct.pack('<I', len(own))
            for i in own:
                x, y, z = (int(round(c)) for c in local(p, moved.get(i, verts[i]['p'])))
                if max(abs(x), abs(y), abs(z)) > 32767: raise SystemExit(f'row {r}: vertex {i} out of 16 bits')
                b += struct.pack('<4h', x, y, z, 0)
            for t in (t1, t2, [], t4, []):
                b += struct.pack('<I', len(t))
                for k in range(0, len(t), 2): b += struct.pack('<I', t[k] | ((t[k + 1] << 16) if k + 1 < len(t) else 0))
            return b + struct.pack('<I', 0)
        pos_block[r] = [a_list({})]
        for moved in (poses or {}).get(r, {}).get('lists', ()):
            if set(moved) - set(own): raise SystemExit(f'row {r}: a list of positions moves a vertex that is not its own')
            pos_block[r].append(a_list(moved))
        # lit colours: vertex normals for the shaded polygons, one normal per flat polygon
        fs = row_faces.get(r, [])
        R = pieces[p]['R']
        def unit(n):
            l = np.linalg.norm(n); return n / l if l > 1e-9 else np.array([0.0, 1.0, 0.0])
        normals, vcol, fcol, ccol = [], {}, {}, {}
        for i in sorted({i for f in fs if not f.get('flat') and 'n' not in f for i in f['v']}):
            vcol[i] = len(normals); normals.append(unit(R.T @ np.asarray(verts[i].get('lit', {}).get(p, verts[i]['n']), float)))
        for k, f in enumerate(fs):
            if not f.get('flat') and 'n' in f:                           # a normal per corner, given with the face
                for i, n in zip(f['v'], f['n']): ccol[(k, i)] = len(normals); normals.append(unit(R.T @ np.asarray(n, float)))
            if f.get('flat'):
                P = [np.asarray(verts[i]['p'], float) for i in f['v']]
                n = np.cross(P[1] - P[0], P[2] - P[0]) if len(P) == 3 else np.cross(P[2] - P[0], P[3] - P[1])
                fcol[k] = len(normals); normals.append(unit(R.T @ n))
        lab, cent = cluster(np.array(normals).reshape(-1, 3), colours or MAX_COLOURS) if normals else (np.zeros(0, int), np.zeros((0, 3)))
        nb = struct.pack('<4I', 4, 0, 0, len(cent))
        for n in cent: nb += struct.pack('<4h', *(int(round(c * 4096)) for c in n), 0)
        nb += struct.pack('<2I', 0, 0)
        # polygons, by family: flat triangle, flat quad, shaded triangle, shaded quad. The engine wants the corners
        # clockwise seen from outside ; a quad is its corners 0 1 2 then 1 3 2.
        fam = {0: [], 1: [], 2: [], 3: []}; tex = {0: [], 1: [], 2: [], 3: []}
        mats, uvs = [], []
        def uv_index(u, v):
            e = (u & 255) | ((v & 255) << 8)
            if e not in uvs: uvs.append(e)
            return uvs.index(e)
        MAT = CLUT                                                      # page 0, 16 colours, palette line 1
        for k, f in enumerate(fs):
            v = list(f['v']); quad = len(v) == 4; flat = bool(f.get('flat'))
            order = [v[0], v[3], v[1], v[2]] if quad else [v[0], v[2], v[1]]
            sl = [slots[i] * 4 for i in order]
            flags = ((1 << 24) if f.get('two') else 0) | ((f.get('bias', 0) & 0x7f) << 25)
            col = (lambda i: 4 * (int(lab[fcol[k]]) + 1)) if flat else (lambda i: 4 * (int(lab[ccol[(k, i)] if (k, i) in ccol else vcol[i]]) + 1))
            c = [col(i) for i in order]
            if not quad:
                w0 = sl[0] | sl[1] << 7 | sl[2] << 14 | flags
                w1 = c[0] if flat else c[0] | c[1] << 7 | c[2] << 16
                fam[0 if flat else 2].append(struct.pack('<2I', w0, w1))
            else:
                w0 = (sl[0] | sl[1] << 7 | sl[2] << 14 | sl[3] << 23) & 0xffffffff
                if flat: fam[1].append(struct.pack('<2I', w0, c[0] | flags))
                else: fam[3].append(struct.pack('<3I', w0, c[0] | flags, c[1] | c[2] << 7 | c[3] << 16))
            if 'uv' in f:                                                # painted: a material and a corner per vertex
                mat = f['mat']; at = dict(zip(v, f['uv']))
                cu = [uv_index(*at[i]) for i in order]
            else:
                mat = MAT
                u0, v0 = SWATCH * (f['colour'] % 4), SWATCH * (f['colour'] // 4)
                corner = {0: (1, 1), 1: (2, 1), 2: (1, 2), 3: (2, 2)}
                cu = [uv_index(u0 + corner[j][0], v0 + corner[j][1]) for j in range(len(order))]
            if mat not in mats: mats.append(mat)
            tex[(1 if quad else 0) + (0 if flat else 2)].append(bytes([mats.index(mat)] + cu))
        if any(len(fam[k]) > 255 for k in fam) or len(uvs) > 255: raise SystemExit(f'row {r}: more than 255 polygons or texture corners')
        pb = b''.join(struct.pack('<I', len(fam[k])) + b''.join(fam[k]) for k in range(4))
        uvoff = 4 + 4 * len(mats)
        cb = struct.pack('<I', uvoff) + b''.join(struct.pack('<I', m) for m in mats)
        cb += struct.pack('<H', 2 + 2 * len(uvs)) + b''.join(struct.pack('<H', e) for e in uvs)
        cb += b''.join(bytes([len(tex[k])]) + b''.join(tex[k]) for k in range(4))
        w = words[r]; w[10] = 1
        w[0] = put(nb)
        if fs: w[1] = put(pb); w[2] = put(cb)
        tri = sum(2 if len(f['v']) == 4 else 1 for f in fs)
        report[r] = dict(piece=p, slots=len(slots), borrowed=len(g2), own=len(own), welded=len(grp[1]) + len(grp[2]),
                         deposits=len(grp[4]) + len(grp[1]), polygons=len(fs), triangles=tri, quads=sum(len(f['v']) == 4 for f in fs),
                         flat=sum(bool(f.get('flat')) for f in fs), colours=len(cent), normals=len(normals),
                         slot_of={int(i): int(k) for i, k in slots.items()})
    # 5. rows: bones, parents, blocks ; the positions of row r are named by word 12 of row r - 1
    for r in range(NROWS):
        w = words[r]; b = bones.get(SECOND.get(r, r))
        if r == 0:
            # the root's first block is what the engine recognises a TTT1 skeleton by: an empty normal block
            w[0] = put(struct.pack('<6I', 4, 0, 0, 0, 0, 0)); w[6] = -1; w[10] = 1
        elif b is not None and (r in bones or r in roles):
            w[3:6] = [int(x) for x in b['offset']]; w[6] = int(b['parent_part'])
            if r in bones and b.get('rotation') is not None: w[7:10] = [int(x) for x in b['rotation']]
        else: w[6] = -1
    for r in range(NROWS - 1):
        if r + 1 not in pos_block: continue
        at = put(b''.join(pos_block[r + 1])); words[r][12] = at; size = len(pos_block[r + 1][0])
        table = (poses or {}).get(r + 1, {}).get('table')
        if table:
            if max(table) >= len(pos_block[r + 1]): raise SystemExit(f'row {r + 1}: its pose table names a list it does not have')
            words[r][13] = put(b''.join(struct.pack('<I', at + size * k) for k in table))
        report[r + 1]['lists'] = len(pos_block[r + 1]); report[r + 1]['list_bytes'] = size
    for r, h in (hands or {}).items():                                   # rows written elsewhere, taken as they are
        w = words[r]; w[10] = 1
        w[0] = put(h['normals']); w[1] = put(h['polygons']); w[2] = put(h['texture'])
        at = put(h['positions']); words[r - 1][12] = at
        if h.get('table'): words[r - 1][13] = put(b''.join(struct.pack('<I', at + x) for x in h['table']))
    words[NROWS - 1][12] = 2
    data = struct.pack('<6I', NROWS, int(scale), 0x4B4D4433, 0, HDR - 8, 0)
    data += b''.join(struct.pack('<14i', *[int(x) for x in words[r]]) for r in range(NROWS)) + bytes(blocks)
    Path(path).write_bytes(data)
    return dict(bytes=len(data), rows=report, cache_entries=max(entry.values(), default=0),
                triangles=sum(x['triangles'] for x in report.values()), polygons=sum(x['polygons'] for x in report.values()))


def write_swatches(path, colours):
    """The flat-colour texture: one 16-colour image of 16 x 16 texels, a 4 x 4 swatch per colour index ; colours :
    {index 1..15: (r, g, b)}. TIM stream of the TTT1 format (image at the origin of the costume's band, palette on
    line 1)."""
    sys.path.insert(0, str(ROOT / 'tools/ttt1/model'))
    import texpack as TP
    c15 = lambda r, g, b: (r >> 3) | (g >> 3) << 5 | (b >> 3) << 10
    pal = [0] + [c15(*colours.get(k, (255, 0, 255))) or 0x8000 for k in range(1, 16)]
    rows = [[(y // SWATCH) * 4 + x // SWATCH for x in range(16)] for y in range(16)]
    Path(path).write_bytes(TP.write_tim(0, 0, 0, 4, 16, TP.pack_px(rows, 0), (0, 1, 16, 1, pal)))


def write_semi(path, tim):
    """The model's semi-transparent palettes (.semi): those of the engine's .tim of which a colour that is not black
    has its top bit set, as the game's mod reads them (src/tekken3_ttt1_model_files.c, read_semi): 'SEM1', u16 count, u16 0,
    then (line << 6) | x / 16 for each palette, relative to the player's palette lines. The mod then draws the
    polygons of those palettes semi-transparent: only the texels whose entry has the bit are mixed. No such palette:
    no file. Returns the list. (Same file as tools/psp/convert_model.py write_semi wrote for the first DR models.)"""
    import struct
    d = Path(tim).read_bytes(); o = 0; out = []
    while o + 8 < len(d) and struct.unpack_from('<I', d, o)[0] == 16:
        flags = struct.unpack_from('<I', d, o + 4)[0]; o += 8
        if flags & 8:
            n, x, y, w, h = struct.unpack_from('<I4H', d, o); pal = struct.unpack_from(f'<{w * h}H', d, o + 12); word = (y << 6) | (x >> 4)
            if word not in out and any(c & 0x8000 and c & 0x7FFF for c in pal): out.append(word)
            o += n
        o += struct.unpack_from('<I', d, o)[0]
    path = Path(path)
    if out: path.write_bytes(b'SEM1' + struct.pack(f'<HH{len(out)}H', len(out), 0, *out))
    elif path.exists(): path.unlink()
    return out


def to_engine(ttt1, tex, out, faces=(), swing=()):
    """tools/ttt1/model/convert.py: the 30-row file and its textures -> <out>.3dm, .relocs, .tim (27 rows).
    faces: the images of the face (x, y, w, h in words and lines), the one shown first: each stays a whole image, and
    the log's line `face:` says where each one ends up. swing: the accessory rows the game swings, when there are more than
    the four parts the engine draws: the others keep a bone of their own. Returns the conversion's log."""
    out = Path(out)
    cmd = [sys.executable, str(ROOT / 'tools/ttt1/model/convert.py'), str(ttt1), str(out.with_suffix('.3dm')),
           str(out.with_suffix('.relocs')), str(tex), str(out.with_suffix('.tim'))]
    if faces or swing: cmd.append(';'.join(','.join(str(int(v)) for v in f) for f in faces))
    if swing: cmd.append(','.join(str(int(r)) for r in swing))
    log = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if log.returncode: raise SystemExit(log.stdout + log.stderr)
    return log.stdout
