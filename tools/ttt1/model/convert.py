#!/usr/bin/env python3
"""Converts a TTT1 3DMK model (30 rows) to the native Tekken 3 PS1 format (27 rows).

Placement: PS1 slot s <- TTT1 row S2T[s]. PS1 rows 2 and 4 are the second
meshes of the upper body and the pelvis (like row 20 for the head), which hold
TTT1 rows 2 and 5/6; the accessory bones 18..23 (PS1 rows 21..26) hold TTT1
rows 24..29. Nothing is removed.

Blocks:
- normals (word 0), polygons (word 1): same format, copied;
- textures (word 2): u32 materials -> u16 (palette | 0x8000 if 8-bit), UVs
  folded into the PS1 costume strip (page 6: x 0..63 -> y, x 64..127 -> y+128);
- positions (word 12, and its hand variants): cache indices doubled, tail
  fields 16 bits -> 9 bits (flag = half weight), final 2-bit group empty;
- hand pose table (word 13): pointers recomputed.
Each PS1 row points (word 12) to the position block of the TTT1 row preceding
the row of the next slot: that is where the engine reads them.

Usage: convert.py <TTT1 input .3dm> <PS1 output .3dm> [<output .relocs> [<TTT1 textures> <output textures>]]
"""
import sys, os, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import simulate as SM
from fmt import *
import texpack

# The PS1 engine only draws parts 0..21 (loop 0x80037A5C: slti 22), i.e. rows
# 1..24: the shins (TTT1 28 / 29, cache readers only) take rows 23 / 24. The
# biceps (TTT1 26 / 27) go to 25 / 26 and are drawn as SECOND MESHES of their arm
# (parts 10 / 14), right after it: their rigid bone is baked into the vertices
# (BAKE), their buffer borrows become cache borrows (rewire).
P2R = [0, 1, 3, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 21, 22, 23, 24]   # 0x8001a05c
BASE_S2T = {0: 0, 1: 1, 2: 2, 3: 4, 4: 6, **{s: s + 2 for s in range(5, 21)}}
BASE_SECOND = {1: 2, 2: 4, 17: 20}                      # part -> row drawn with it
ACC_ROWS, BAKE_ROWS = (21, 22, 23, 24), (25, 26)        # parts 18..21; second meshes
NROWS = 27
HDR = 24 + NROWS * 56

HOSTROW = {}        # baked PS1 row -> TTT1 row of the host sibling accessory (absent otherwise)
KEEP = frozenset()  # TTT1 rows kept on their own accessory part (convert(keep=...))
# B199: TTT1 rows the arcade swings (convert(swing=...)). One of them placed on row 25 / 26 (a second
# mesh, drawn with its host part) keeps its own bone, PS1 22 / 23, instead of being baked into the
# host's: OWN. The runtime solves that bone with the arcade's spring and loads it before the mesh is
# drawn (tekken3_ttt1_own_bone_mesh). Baked, it turned with its host, around the host's joint
# (Heihachi's left back coat panel with his right one, into his thigh). OWN_PARENT: PS1 bone its bone
# hangs from (the .acc carries it to the runtime).
SWING = frozenset()
OWN, OWN_PARENT = [], {}

def set_layout(s2t, second, hosts=None):
    global S2T, SECOND, DRAW, TORDER, BAKED, HOSTROW
    S2T, SECOND, HOSTROW = dict(s2t), dict(second), dict(hosts or {})
    DRAW = [r for p_ in range(1, 22) for r in ([P2R[p_]] + ([SECOND[p_]] if p_ in SECOND else []))]
    TORDER = [S2T[r] for r in DRAW]                     # draw order, in TTT1 rows
    BAKED = [r for r in SECOND.values() if r in BAKE_ROWS]   # PS1 rows with a baked bone
    OWN[:] = [r for r in BAKED if S2T[r] in SWING]      # B199: on their own bone 22 / 23 instead
    BAKED = [r for r in BAKED if r not in OWN]
    OWN_PARENT.clear()

def ttt1_part_row(p):
    """TTT1 part -> TTT1 row: 1 chest, 2 pelvis, 3..17 -> row p + 4, then the
    accessory bones 18.. -> row p + 6. Rows 22 and 23 are not parts: they are
    extra head meshes. Proof: Armor King has no row 22, and the cape
    (24 -> 25 -> 26) has parts 18 and 19 as parents."""
    return {0: 0, 1: 1, 2: 4}.get(p, p + 4 if p <= 17 else p + 6)

def ps1_part(T, p, s2t, second):
    """TTT1 part p -> PS1 part that carries its row (the host if a second mesh)."""
    t = ttt1_part_row(p)
    s = next((s for s, tt in s2t.items() if tt == t), None)
    if s is None: raise ValueError(f'TTT1 part {p} (row {t}) not placed')
    if s in P2R: return P2R.index(s)
    return next(q for q, r in second.items() if r == s)

PART_BONE = [0, 1, 11, 12, 13, 14, 15, 16, 17, 3, 4, 5, 6, 7, 8, 9, 10, 2, 18, 19, 20, 21, 22, 23]   # 0x8001a074

def limb_map(T):
    """TTT1 accessory bone (>= 18, numbered like its part) -> PS1 bone of the
    part that carries its row, for the current placement (S2T, SECOND)."""
    out = {}
    for b in range(18, nrows(T) - 6):
        try: out[b] = PART_BONE[ps1_part(T, b, S2T, SECOND)]
        except (ValueError, StopIteration): pass
        own = [s for s in OWN if S2T[s] == ttt1_part_row(b)]
        if own: out[b] = own[0] - 3                      # row 25 / 26: bone 22 / 23 (B199)
    return out

PART_OF_ROW = {r: r - 6 for r in range(24, 30)}   # accessory rows -> TTT1 parts 18..

def head_extra_rows(T):
    """Head meshes beyond the second (row 23 of Michelle, Devil, Angel): same
    parent and same offset as the head (row 21). The PS1 has only one second
    mesh per part; these take an accessory part attached to the head with no
    offset or rotation, drawn right after it."""
    h = row(T, 21)
    return [t for t in (23,) if t < nrows(T) and row(T, t)[10] and row(T, t)[1] > 2
            and row(T, t)[3:7] == h[3:7] and not any(row(T, t)[7:10])]

def accessory_rows(T):
    """TTT1 accessory bone rows that draw (24..; 21..23 are the head)."""
    return [t for t in range(24, nrows(T)) if row(T, t)[10] and row(T, t)[1] > 2]

def layouts(T):
    """Candidate placements, from the simplest to the most constrained. The
    accessories take parts 18..21 in order; beyond four, some become second
    meshes (baked bone) of a part that has none."""
    from itertools import combinations
    heads = head_extra_rows(T)
    # Passes, each tried only if the previous ones give nothing (placements
    # already valid, Kazuya, do not change):
    #  1. host with the same parent that follows the same bone (never an extra
    #     head mesh for a piece with another parent: Baek costume 2);
    #  2. host in the same rigid chain (accessory bones without animation up to
    #     the same animated bone), preferably the row drawn right before the piece
    #     (Michelle costume 2: lock 28 in the part of lock 27, which frees an
    #     accessory part for back piece 26);
    #  3. last resort: extra head mesh for any parent.
    # Pieces to keep (KEEP, convert(keep=...)): first the placements where none is
    # baked nor hosts a baked piece (it swings on its own, as on the arcade), then all.
    keep = KEEP & set(accessory_rows(T))
    for avoid in ((keep, frozenset()) if keep else (frozenset(),)):
        for mode in ('same', 'rigid', 'head'):
            yield from _layouts(T, heads, mode, avoid)

def rigid_root(T, t):
    """Animated bone that carries row t and the rest pose of t in its frame:
    (TTT1 part, 12-bit M, p). Accessory bones (parts >= 18) have no animation
    channel: their chain is rigid up to a part < 18. An extra head mesh follows
    the head (part 17) with no offset."""
    if t in head_extra_rows(T): return 17, [[4096, 0, 0], [0, 4096, 0], [0, 0, 4096]], [0, 0, 0]
    ident = [[4096, 0, 0], [0, 4096, 0], [0, 0, 4096]]
    w = row(T, t); M = bake_matrix(w) if any(w[7:10]) else ident; p = list(w[3:6]); par = w[6]
    while par >= 18:
        r = ttt1_part_row(par); wr = row(T, r)
        Mr = bake_matrix(wr) if any(wr[7:10]) else ident
        M = [[sum(Mr[i][k] * M[k][j] for k in range(3)) >> 12 for j in range(3)] for i in range(3)]
        p = [(sum(Mr[i][k] * p[k] for k in range(3)) >> 12) + wr[3 + i] for i in range(3)]
        par = wr[6]
    return par, M, p

def _layouts(T, heads, mode, avoid=frozenset()):
    from itertools import combinations
    acc = heads + accessory_rows(T)
    if len(acc) > len(ACC_ROWS) + len(BAKE_ROWS):
        raise ValueError(f'{len(acc)} accessory bones, {len(ACC_ROWS) + len(BAKE_ROWS)} places')
    for k in range(max(0, len(acc) - len(ACC_ROWS)), len(BAKE_ROWS) + 1):
        for baked in combinations([t for t in acc if t not in heads], k):
            if avoid & set(baked): continue
            parts = [t for t in acc if t not in baked]
            s2t = dict(BASE_S2T)
            mesh = lambda t: row(T, t)[10] and row(T, t)[1] > 2
            if mesh(5) and not mesh(6): s2t[4] = 5      # pelvis second mesh in row 5 (Baek, Ganryu)
            s2t.update(zip(ACC_ROWS, parts)); s2t.update(zip(BAKE_ROWS, baked))
            # slots without an accessory: empty TTT1 rows (nothing to draw, and
            # the row before them has no positions to pass on).
            # Their own word 12 (positions of the next row) does not count: the
            # PS1 word 12 comes from the row of the next slot (Michelle costume 3:
            # rows 25 and 28, with no mesh, carry the positions of 26 and 29).
            # Fully empty rows only if there are none.
            empty = [t for t in range(23, nrows(T)) if not row(T, t)[10]
                     and all(row(T, t)[k] <= 2 for k in (0, 1, 2, 12, 13)) and row(T, t - 1)[12] <= 2]
            empty = empty or [t for t in range(23, nrows(T)) if not row(T, t)[10]
                              and all(row(T, t)[k] <= 2 for k in (0, 1, 2, 13)) and row(T, t - 1)[12] <= 2]
            for s in ACC_ROWS + BAKE_ROWS:
                if s not in s2t:
                    if not empty: raise ValueError('no empty TTT1 row to fill in')
                    s2t[s] = empty.pop(0) if len(empty) > 1 else empty[0]
            second = dict(BASE_SECOND); hosts = {}
            placed = [t for s_, t in s2t.items() if s_ in ACC_ROWS]
            try:
                for s, t in zip(BAKE_ROWS, baked):
                    par = row(T, t)[6]
                    if any(row(T, u)[6] == PART_OF_ROW.get(t) for u in acc if u != t):
                        raise ValueError('parent of another accessory')      # its transform would be lost
                    q = ps1_part(T, par, s2t, second)
                    if 1 <= q <= 21 and q not in second:
                        second[q] = s; continue
                    # sibling accessory (same parent, or a head mesh if the parent is the head).
                    # An extra head mesh follows the head bone, not its TTT1 parent:
                    # for a piece with another parent, only as a last resort
                    # (Baek costume 2: the middle back panel, parent chest, followed
                    # the head: hole in the back, emblem cut).
                    head_parent = ps1_part(T, par, s2t, second) == 17
                    if mode == 'rigid':
                        root = rigid_root(T, t)[0]
                        sib = [u for u in placed if u not in baked and rigid_root(T, u)[0] == root]
                        sib.sort(key=lambda u: (u > t, -u))        # the row drawn right before first
                    else:
                        sib = [u for u in placed if u not in baked and
                               ((row(T, u)[6] == par and (u not in heads or mode == 'head')) or
                                (u in heads and head_parent))]
                    if mode == 'head' and not any(u in heads and not head_parent for u in sib):
                        raise ValueError('already tried without a head host')
                    sib = [u for u in sib if P2R.index(next(k for k, v in s2t.items() if v == u)) not in second
                           and u not in avoid]
                    if not sib: raise ValueError('no host')
                    h = sib[0]; hq = P2R.index(next(k for k, v in s2t.items() if v == h))
                    second[hq] = s; hosts[s] = h
            except (ValueError, StopIteration):
                continue
            yield s2t, second, hosts

set_layout({**BASE_S2T, 21: 24, 22: 25, 23: 28, 24: 29, 25: 26, 26: 27},
           {**BASE_SECOND, 10: 25, 14: 26})             # Kazuya, for the tools that import this module

def pack_fields(vals, bits):
    per = {9: 3, 2: 16}[bits]; out = struct.pack('<I', len(vals))
    for i in range(0, len(vals), per):
        w = 0
        for k, v in enumerate(vals[i:i + per]): w |= (v & ((1 << bits) - 1)) << (bits * k)
        out += struct.pack('<I', w)
    return out

def pad4(b): return b + b'\0' * (-len(b) % 4)

# Allocation of PS1 cache entries (0..127) by live range, like registers: a
# TTT1 entry is live from its store to its last read in draw order. Stores never
# read again go to entry 0 (trash).
ALLOC = {}          # (time, TTT1 entry, 'r'|'w') -> PS1 entry
G2_READS = {}       # G2 read event -> (reading TTT1 row, rank in G2)
DROPPED = set()     # removed G2 welds: (reading TTT1 row, rank in G2)
SLOTMAP = {}        # reading TTT1 row -> {old slot: new} after removal
CUR_T = [0]         # time of the row being converted
LEG_ROWS = range(3, 11)   # PS1 rows of the pelvis and both legs (parts 2..8): double-sided faces, see double_sided
DOUBLE_ROWS = LEG_ROWS    # the ones convert() marks; none for Unknown's wolf (B157, convert(double_sided=False))
WELDS = {}          # reading TTT1 row -> old slots whose weld (weight 12/4, ...) becomes 8/8
COPIED = []         # welds turned into copies: (reading TTT1 row, group, rank in the group, weight)
def natural_prev(t):
    """TTT1 row whose list occupied the buffer before t in TTT1 order."""
    return max((x for x in TORDER if x < t), default=None)

def list_len(a):
    return len(a['g1']) + len(a['g2']) + len(a['verts'])

def rewired(T, t):
    """Position variants of TTT1 reader t. If other rows are drawn between its
    previous TTT1 row and itself (or if that row comes after it), the buffer
    borrows (g1) from the cells they overwrite are rerouted to the cache entry
    the previous row had copied there (g2). The other buffer cells (permanent)
    stay readable."""
    vs = SM.variants(block(T, row(T, t - 1)[12]), True)
    nat = natural_prev(t)
    if nat is None or not vs[0]['g1']: return vs
    i_t = TORDER.index(t)
    if nat in TORDER[:i_t]:
        between = TORDER[TORDER.index(nat) + 1:i_t]
        if not between: return vs
        # Overwritten cells: the list of each row drawn in between, and the cells
        # where it copies vertices (group 4, Michelle costume 2, Kunimitsu
        # costume 3); the others stay readable. Read from the raw list: rerouting
        # changes neither its length nor group 4, and rewired(x) could ask for t
        # again (accessories drawn in reverse TTT1 order, 25 before 24: endless
        # recursion for Hwoarang Punch and Julia Kick).
        over = set()
        for x in between:
            for rx in SM.variants(block(T, row(T, x - 1)[12]), True) if row(T, x - 1)[12] > 2 else []:
                over |= set(range(list_len(rx)))
                over |= {(f & 0xff) // 2 - 1 for f in rx['tails'][4]}
    else:
        over = set(range(128))                           # the previous row is not drawn yet
    pa = rewired(T, nat)[0]; n1p = len(pa['g1']); pp = pa.get('perm', {})
    out = []
    for a in vs:
        ents, keep, moved = [], [], []
        for j, b in enumerate(a['g1']):
            k = b // 2 - 1
            if k not in over: keep.append(j); continue
            k = pp.get(k, k)                             # cell of the previous list after its own permutation
            if not (n1p <= k < n1p + len(pa['g2'])): raise ValueError(f'row {t}: borrow {b // 2 - 1} overwritten and outside the cache')
            ents.append(pa['g2'][k - n1p]); moved.append(j)
        if not ents: out.append(a); continue
        g1 = list(a['g1'])
        a = dict(a); a['g2'] = ents + list(a['g2']); a['g1'] = [g1[j] for j in keep]
        # Mixed borrows: those left in the buffer keep the head of the list, the
        # others move to the cache right after; convert_positions composes this
        # permutation into SLOTMAP (polygons, next list).
        perm = {j: i for i, j in enumerate(keep + moved) if i != j}
        if perm: a['perm'] = perm
        out.append(a)
    return out

def _buffer_writers(T, order):
    """For each row of `order`: {buffer cell: row that last wrote it} before it.
    A row writes its list (cells 0..n-1) then its group 4 copies."""
    buf, seen = {}, {}
    for r in order:
        if row(T, r - 1)[12] <= 2: continue
        a = SM.variants(block(T, row(T, r - 1)[12]), True)[0]
        seen[r] = dict(buf)
        for k in range(list_len(a)): buf[k] = r
        for f in a['tails'][4]: buf[(f & 0xff) // 2 - 1] = r
    return seen

def stale_buffer_reads(T):
    """Buffer reads (g1 borrows left in the buffer after rewired, group 3 welds outside
    the list) whose cell, in PS1 draw order (TORDER), was written by a different row
    than in TTT1 order (rows ascending). rewired only reroutes the cells overwritten
    BETWEEN the reader and its previous row; a cell left by an older row (group 4
    copies) that the placement draws elsewhere went unseen. B153, Anna Punch / Kick
    (slots 36 / 37): piece 24, baked into the right shin, stores cells 14..17 that
    panel 26 reads (24 -> 25 -> 26 on the arcade); drawn before the arms, its cells are
    overwritten and the top of the panel follows the right shoulder.
    [(reader, 'g1' | 'g3', cell, TTT1 writer, PS1 writer)]."""
    ttt, ps1, out = _buffer_writers(T, sorted(TORDER)), _buffer_writers(T, TORDER), []
    for r in TORDER:
        if r not in ps1: continue
        a = SM.variants(block(T, row(T, r - 1)[12]), True)[0]
        try: g1 = rewired(T, r)[0]['g1']
        except ValueError: g1 = a['g1']          # convert_layout will reject it anyway
        n = list_len(a)
        reads = [('g1', b // 2 - 1) for b in g1] + [('g3', (f & 0xff) // 2 - 1) for f in a['tails'][2]
                                                    if (f & 0xff) // 2 - 1 >= n]
        out += [(r, kind, k, ttt[r].get(k), ps1[r].get(k)) for kind, k in reads if ttt[r].get(k) != ps1[r].get(k)]
    return out

_SIN = None
def bake_matrix(w):
    """Rest rotation (words 7..9) as in accessory_rotation(): the game's sine
    table at 0x8001e8c4, 12-bit math."""
    global _SIN
    if _SIN is None:
        E = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../../disc/SLUS_004.02'), 'rb').read()
        _SIN = lambda off: struct.unpack_from('<h', E, 0x8001e8c4 + off - 0x80010000 + 0x800)[0]
    m12 = lambda a, b: (a * b) >> 12
    sn, cs = [], []
    for ang in w[7:10]:
        o = ((ang & 0xffffffff) >> 3) & 0x1ffe; sn.append(_SIN(o)); cs.append(_SIN(o + 0x800))
    a, b = m12(cs[0], cs[2]), m12(cs[0], sn[2]); d, e = m12(sn[0], cs[2]), m12(sn[0], sn[2])
    return [[m12(cs[1], cs[2]), m12(d, sn[1]) - b, e + m12(a, sn[1])],
            [m12(cs[1], sn[2]), a + m12(e, sn[1]), m12(b, sn[1]) - d],
            [-sn[1], m12(sn[0], cs[1]), m12(cs[0], cs[1])]]

def bake(T, t, a, host=None):
    """Own vertices of reader t expressed in the frame of its parent part, or
    of the sibling accessory `host` (same parent): v' = Mh^T (Mt v + pt - ph)."""
    w = row(T, t); M = bake_matrix(w); a = dict(a)
    vs = [[(sum(M[i][k] * v[k] for k in range(3)) >> 12) + w[3 + i] for i in range(3)] for v in a['verts']]
    if host is not None:
        # Host frame, through the shared rigid chain (same parent: Mh, ph of its
        # row; extra head mesh: identity).
        _, Mt, pt = rigid_root(T, t); _, Mh, ph = rigid_root(T, host)
        vs = [[(sum(Mt[i][k] * v[k] for k in range(3)) >> 12) + pt[i] for i in range(3)] for v in a['verts']]
        vs = [[sum(Mh[k][i] * (v[k] - ph[k]) for k in range(3)) >> 12 for i in range(3)] for v in vs]
    a['verts'] = [tuple(v) + (0,) for v in vs]
    return a

def plan_cache(T, order):
    from collections import defaultdict
    ev = []; times = {}; tm = 0
    for t in order:
        if row(T, t - 1)[12] <= 2: continue
        vs = rewired(T, t)
        times[t] = tm
        for a in vs:
            for e in a['g2']: ev.append((tm, e, 'r'))
            for gi, grp in enumerate(a['tails'][:5]):
                for j, f in enumerate(grp):
                    e = f & 0xff
                    if gi == 0: ev += [(tm + 1, e, 'r'), (tm + 1.5, e, 'x')]   # G1: reads then rewrites the SAME entry
                    elif gi == 1:
                        ev.append((tm + 1, e, 'r'))
                        if len(vs) == 1: G2_READS[(tm + 1, e, 'r')] = (t, j)
                    elif gi == 3: ev.append((tm + 1.5, e, 'w'))
        tm += 2
    byE = defaultdict(list)
    for x in sorted(set(ev)): byE[x[1]].append(x)
    ranges = []                                   # (start, end, entry, [events])
    for e, L in byE.items():
        cur = None
        for t_, _, k in L:
            if k == 'w':
                if cur: ranges.append(cur)
                cur = [t_, t_, e, [(t_, e, 'w')]]
            elif k == 'x':                              # G1 rewrite: extends the current range
                if cur is None: cur = [t_, t_, e, []]
                cur[1] = t_; cur[3].append((t_, e, 'x'))
            else:
                if cur is None: cur = [-1, t_, e, []]
                cur[1] = t_; cur[3].append((t_, e, 'r'))
        if cur: ranges.append(cur)
    # Too many live entries at the same time: remove smoothing welds (single G2
    # read, piece outside the hands) covering the peak, vertex kept as is.
    def peak_of(rs):
        pts = sorted(set(x for r in rs for x in r[:2]))
        return max(((sum(1 for r in rs if r[0] <= p_ <= r[1]), p_) for p_ in pts), default=(0, 0))
    live = [rg for rg in ranges if any(x[2] == 'r' for x in rg[3])]
    # Entry 0 is forbidden: the engine reloads a word as soon as only zeros are
    # left, a null field at the end of a word desyncs the whole block (in-game freeze).
    while peak_of(live)[0] > 127:
        p_ = peak_of(live)[1]
        cands = [rg for rg in live if rg[0] <= p_ <= rg[1] and len([x for x in rg[3] if x[2] == 'r']) == 1
                 and G2_READS.get([x for x in rg[3] if x[2] == 'r'][0])]
        if not cands: raise ValueError('more than 128 live cache entries, nothing to remove')
        rg = max(cands, key=lambda r: r[1] - r[0])
        rd = [x for x in rg[3] if x[2] == 'r'][0]
        DROPPED.add(G2_READS[rd]); live.remove(rg)
        for x in rg[3]:
            if x[2] == 'w': ranges.append([x[0], x[0], rg[2], [x]])     # store now dead
        ranges.remove(rg)
    free_at = {}                                  # register -> end of occupation
    dead = [rg for rg in ranges if not any(x[2] == 'r' for x in rg[3])]
    for rg in sorted(live, key=lambda r: r[0]):
        reg = next((r for r in range(1, 128) if free_at.get(r, -2) < rg[0]), None)
        if reg is None: raise ValueError('more than 128 live cache entries')
        free_at[reg] = rg[1]
        for x in rg[3]: ALLOC[x] = reg
    # stores never read again: any register free at that time
    occ = {}
    for rg in live:
        occ.setdefault(ALLOC[rg[3][-1]], []).append((rg[0], rg[1]))
    for rg in dead:
        t_ = rg[0]
        reg = next((r for r in range(1, 128) if all(not (a <= t_ <= b) for a, b in occ.get(r, []))), None)
        if reg is None: continue          # cache full: store never read again, removed (convert_positions)
        for x in rg[3]: ALLOC[x] = reg
    return times

def ps1_entry(e, kind='r', dt=0):
    return ALLOC[(CUR_T[0] + dt, e, kind)]

def remap_slot_byte(b, mp):
    """buffer borrow byte (slot = b/2 - 1) renumbered."""
    sl = b // 2 - 1
    return 2 * (mp[sl] + 1) if sl in mp else b

HALF = dict(c={}, s={}, moved=0)   # half (marked store) or whole content, per TTT1 entry

def convert_positions(a, reader=None, prev_reader=None, half=None, track=False):
    """One TTT1 position list (dict parse_a + tails) -> PS1 bytes.

    PS1 rule (0x80036F2C..0x800370E0): marked read = own/2 + stored, marked
    store = own/2. A marked weld is therefore only right if the stored value is
    a HALF. When the value read is whole (vertex of the previous list, full
    store, G1 rewrite), the vertex becomes a plain copy: a buffer borrow (g1) or
    a cache borrow (g2), with no weld math."""
    a = dict(a); tails = [list(g) for g in a['tails']]; verts = list(a['verts'])
    hc, hs = half if half else (HALF['c'], HALF['s'])
    pm = SLOTMAP.get(prev_reader, {})
    n1, n2 = len(a['g1']), len(a['g2']); s0 = n1 + n2
    g1 = [remap_slot_byte(b, pm) for b in a['g1']]
    g2 = [2 * ps1_entry(e) for e in a['g2']]
    drops = set(j for (r_, j) in DROPPED if r_ == reader)
    fate = {}; v = 0; new_c = dict(hc); copies = {}; halved = []
    for gi, grp in enumerate(tails[:5]):
        for j, f in enumerate(grp):
            low = f & 0xff; w = (f >> 8) & 0x1f
            if track and w not in (0, 8, 16): WELDS.setdefault(reader, set()).add(s0 + v)
            dead = gi == 3 and (CUR_T[0] + 1.5, low, 'w') not in ALLOC   # store never read again, cache full
            if dead: fate[v] = ('drop',)
            elif gi == 1 and j in drops: fate[v] = ('drop',)
            elif gi in (0, 1) and not hc.get(low, False): fate[v] = ('g2', 2 * ps1_entry(low, 'r', 1))
            elif gi == 2 and not hs.get(low, False): fate[v] = ('g1', remap_slot_byte(low, pm))
            if track and v in fate and fate[v][0] != 'drop': COPIED.append((reader, gi, j, w))
            if gi == 0: new_c[low] = False                 # G1 rewrite (or copy): whole value
            elif gi == 3 and not dead: new_c[low] = w < 16
            elif gi == 4: copies[low] = w < 16
            if (gi == 4 or (gi == 3 and not dead)) and w < 16: halved.append(2 * (s0 + v + 1))   # marked store: the own cell becomes a half
            v += 1
    if track:
        # permanent buffer of 128 cells: the list only overwrites its own cells,
        # the rest keeps its state (half copies stored by earlier rows)
        n_list = s0 + len(verts)
        for k in [k for k in hs if k // 2 - 1 < n_list]: del hs[k]
        hc.clear(); hc.update(new_c)
        for k in halved: hs[k] = True
        hs.update(copies)
        HALF['moved'] += sum(1 for x in fate.values() if x[0] != 'drop')
    add1 = [fate[k][1] for k in sorted(fate) if fate[k][0] == 'g1']
    add2 = [fate[k][1] for k in sorted(fate) if fate[k][0] == 'g2']
    n1n, n2n = n1 + len(add1), n2 + len(add2); s0n = n1n + n2n
    mp = {}
    for j in range(n2): mp[n1 + j] = n1n + j
    k1 = k2 = 0
    for k in sorted(fate):
        if fate[k][0] == 'g1': mp[s0 + k] = n1 + k1; k1 += 1
        elif fate[k][0] == 'g2': mp[s0 + k] = n1n + n2 + k2; k2 += 1
    keep = [k for k in range(len(verts)) if k not in fate]
    tail_end = [k for k in sorted(fate) if fate[k][0] == 'drop']
    for i, k in enumerate(keep + tail_end): mp[s0 + k] = s0n + i
    mp = {o: n for o, n in mp.items() if o != n}
    if mp: SLOTMAP[reader] = mp
    verts = [verts[k] for k in keep + tail_end]
    g1 += add1; g2 += add2
    # The engine fills the list IN PLACE: borrow j writes cell j. A borrow that
    # reads a cell k < j therefore reads a cell already rewritten. TTT1 avoids
    # this case; renumbering the previous list can bring it back: the borrows
    # are then reordered (cells read in ascending order) and renumbered.
    if any(b // 2 - 1 < j for j, b in enumerate(g1)):
        order = sorted(range(len(g1)), key=lambda j: g1[j] // 2 - 1)
        g1 = [g1[j] for j in order]
        if any(b // 2 - 1 < j for j, b in enumerate(g1)):
            raise ValueError(f'row {reader}: crossed buffer borrows, no in-place order')
        pos = {old: new for new, old in enumerate(order)}
        full = {o: mp.get(o, o) for o in range(s0 + len(a['verts']))}
        full = {o: (pos[n] if n < len(g1) else n) for o, n in full.items()}
        mp = {o: n for o, n in full.items() if o != n}
        if mp: SLOTMAP[reader] = mp
        else: SLOTMAP.pop(reader, None)
    perm = a.get('perm')                              # rerouted mixed borrows (rewired)
    if perm:
        full = {o: mp.get(perm.get(o, o), perm.get(o, o)) for o in range(s0 + len(a['verts']))}
        mp = {o: n for o, n in full.items() if o != n}
        if mp: SLOTMAP[reader] = mp
        else: SLOTMAP.pop(reader, None)
    if any(b > 255 for b in g1 + g2): raise ValueError('cache entry > 127')
    head = 2 * (1 + len(g1) + len(g2))
    out = struct.pack('<I', head)
    out += struct.pack('<I', len(g1)) + pad4(bytes(g1))
    out += struct.pack('<I', len(g2)) + pad4(bytes(g2))
    out += struct.pack('<I', len(verts)) + b''.join(struct.pack('<4h', *v_[:3], 0) for v_ in verts)
    v = 0
    for gi, grp in enumerate(tails[:5]):
        vals = []
        for f in grp:
            low = f & 0xff; w = (f >> 8) & 0x1f
            if v in fate: v += 1; continue
            v += 1
            if gi in (0, 1): byte = 2 * ps1_entry(low, 'r', 1)   # G1: read then store, same entry
            elif gi == 3: byte = 2 * ps1_entry(low, 'w', 1.5)
            elif gi == 2: byte = remap_slot_byte(low, pm)          # taken back from the buffer
            else: byte = remap_slot_byte(low, mp)                  # copy to the buffer
            if byte > 255: raise ValueError('cache index > 127')
            flag = 1 if gi in (0, 1, 2) else (1 if w < 16 else 0)  # read: half; partial store: half
            vals.append((flag << 8) | byte)
        out += pack_fields(vals, 9)
    out += pack_fields([], 2)
    return out

def ps1_uv(page, clut, u, v):
    """TTT1 UV -> (PS1 material, UV u | v << 8 in the costume strip), after packing."""
    mode, cl, X, sub, Y = texpack.remap_uv(page, clut, u, v)   # images outside the fold moved
    ppw = 4 >> mode
    pm = (cl & 0x7fff) | (0x8000 if mode == 1 else 0)
    Yf = Y + (128 if X >= 64 else 0); Xf = X % 64                # fold of the costume strip
    return pm, ((Xf * ppw + sub) & 255) | ((Yf & 255) << 8)

def convert_texture(c):
    prims = parse_c_ttt1(c)
    mats = []; uvs = []; stream = []
    fam_counts = [0, 0, 0, 0]
    for k, mat, uv in prims:
        page, clut = mat >> 16, mat & 0xffff
        idx = []; pm = None
        for u, v in uv:
            pm, e = ps1_uv(page, clut, u, v)
            if e not in uvs: uvs.append(e)
            idx.append(uvs.index(e))
        if pm not in mats: mats.append(pm)
        stream.append((k, mats.index(pm), idx)); fam_counts[k] += 1
    if len(uvs) > 255 or len(mats) > 255: raise ValueError('too many UVs or materials')
    uvoff = 2 + 2 * len(mats)
    body = struct.pack('<H', uvoff) + b''.join(struct.pack('<H', m) for m in mats)
    body += struct.pack('<H', 2 + 2 * len(uvs)) + b''.join(struct.pack('<H', e) for e in uvs)
    for k in range(4):
        body += bytes([fam_counts[k]])
        for kk, mi, idx in stream:
            if kk == k: body += bytes([mi] + idx)
    return pad4(body)

DOUBLE_SIDED = 0x01000000   # bit 24 of word 0 (triangles, 0x8003739C) or of word 1 (quads, 0x8003749C): drawn even when facing away

def double_sided(b, welds):
    """Marks as double-sided the polygons with a vertex that is an approximated weld. The PS1 can
    only blend in equal parts: a 12/4 weld turned 8/8 moves the vertex, and on a bent leg it flips
    the face; the engine discards back faces (NCLIP <= 0), hence a hole behind Lee's knee. No
    polygon uses this bit in the imported models."""
    b = bytearray(b); p = 0
    for k in range(4):
        n = struct.unpack_from('<I', b, p)[0]; p += 4; st = 12 if k == 3 else 8
        for i in range(n):
            w = struct.unpack_from('<I', b, p + i * st)[0]
            sh = (0, 7, 14) if k in (0, 2) else (0, 7, 14, 23)
            if any(((w >> s) & 0x1fc) // 4 in welds for s in sh):
                at = p + i * st + (4 if k in (1, 3) else 0)      # word 0 of a quad carries the 4th vertex up to bit 31
                struct.pack_into('<I', b, at, struct.unpack_from('<I', b, at)[0] | DOUBLE_SIDED)
        p += n * st
    return bytes(b)

LEG_ONLY = range(5, 11)   # PS1 rows of both legs (parts 3..8), without the pelvis (rows 3 and 4)

def weld_partners(T):
    """{(reading TTT1 row, vertex of its list): TTT1 rows on the other side of the weld}, in
    TTT1 order. Cache read (groups 1, 2): the row that wrote the entry; buffer read (group 3):
    the row whose list or store occupies the cell; store (groups 4, 5): the rows that read
    it. Vertices numbered as in WELDS (g1, g2 borrows, then groups 1..5)."""
    lists = {r: SM.variants(block(T, row(T, r - 1)[12]), True)[0] for r in range(1, nrows(T)) if row(T, r - 1)[12] > 2}
    buf, cache, out = {}, {}, {}
    for r in sorted(lists):
        a = lists[r]; s0 = len(a['g1']) + len(a['g2']); v = 0
        for gi, g in enumerate(a['tails'][:5]):
            for f in g:
                low = f & 0xff
                wr = cache.get(low) if gi in (0, 1) else buf.get(low // 2 - 1) if gi == 2 else None
                if wr:
                    out.setdefault((r, s0 + v), set()).add(wr[0])
                    if wr[1] is not None: out.setdefault((wr[0], wr[1]), set()).add(r)
                v += 1
        for p in range(s0 + v + len(a['verts'])): buf[p] = (r, None)
        b = s0
        for gi, g in enumerate(a['tails'][:5]):
            for j, f in enumerate(g):
                if gi == 3: cache[f & 0xff] = (r, b + j)
                elif gi == 0: cache[f & 0xff] = (r, None)
                elif gi == 4: buf[(f & 0xff) // 2 - 1] = (r, b + j)
            b += len(g)
    return out

def leg_welds(T, t, s, welds, partners, t2s):
    """Approximated welds of row t (PS1 row s) that touch a leg: all of them on a leg; on
    the pelvis, only the hip ones. The waist ones (pelvis <-> torso, or between the two
    pelvis meshes) do not bend like a knee: their double-sided faces, drawn at their depth
    rank, showed in front of the belly (B160, Hwoarang Punch)."""
    if s in LEG_ONLY: return welds
    return {v for v in welds if any(t2s.get(p) in LEG_ONLY for p in partners.get((t, v), ()))}

def remap_prims(b, mp):
    if not mp: return b
    b = bytearray(b); p = 0
    for k in range(4):
        n = struct.unpack_from('<I', b, p)[0]; p += 4; st = 12 if k == 3 else 8
        for i in range(n):
            w = struct.unpack_from('<I', b, p + i * st)[0]
            for sh in ((0, 7, 14) if k in (0, 2) else (0, 7, 14, 23)):
                sl = ((w >> sh) & 0x1fc) // 4
                if sl in mp: w = (w & ~(0x1fc << sh)) | ((mp[sl] * 4) << sh)
            struct.pack_into('<I', b, p + i * st, w & 0xffffffff)
        p += n * st
    return bytes(b)

def unplaced(T):
    """TTT1 rows that carry a mesh but have no PS1 slot (e.g. Michelle's third
    head mesh, row 23): lost, to be reported."""
    return [t for t in range(nrows(T)) if row(T, t)[10] and row(T, t)[1] > 2 and t not in S2T.values()
            and t not in FOLDED and t not in MERGED and t not in MOVED]

# Welds on a whole vertex. TTT1 welds an own vertex V to the value read (buffer cell, group 3,
# or cache entry, group 2) with weights 16 (whole value) and w: (16 P + w V) / (16 + w). The PS1
# can only do own/2 + stored value, right only if the value is a half: convert_positions turns it
# into a copy of P, and the vertex follows the other bone entirely (top of the thighs of Michelle
# costume 3: the hem of the shorts stays on the pelvis). Here, before conversion, the row that
# wrote P gets an auxiliary vertex (same coordinates) that stores half of it (group 4, weight 8)
# in a free cache entry, and the reader reads that half (group 2; a buffer reader switches to it):
# 8/8 weld. Through the cache only: the buffer has only 110 cells (0x80036CAC: SXY at
# 0x1F800000 + 4 k, SZ at 0x1F8001B8 + 2 k; beyond that, cell 110 overwrites the depths, hence
# in-game spikes) and the hips already use them. Only if w >= HALF_WELD_MIN: P's share is
# 16/(16+w), 76 % for w = 5, halfway between the copy (100 %) and the half; the half alone makes
# the shorts bend (crotch and hem: weight 5). Below that, the copy is closer.
HALF_WELDS = True
BUFFER_TOP = 109    # last buffer cell (110 cells), also the highest in TTT1 models
HALF_WELD_MIN = 5
HALF_DONE = []      # welds done: (writer row, reading row, group, weight)
HALF_SKIPPED = []   # welds w >= HALF_WELD_MIN left as copies: (reason, reading row, weight)

def list_bytes(a):
    """TTT1 position list (parse_a + tails) -> bytes, the inverse of SM.variants."""
    out = struct.pack('<I', 2 * (1 + len(a['g1']) + len(a['g2'])))
    for g in (a['g1'], a['g2']):
        out += struct.pack('<I', len(g)) + pad4(bytes(g))
    out += struct.pack('<I', len(a['verts'])) + b''.join(struct.pack('<4h', *v) for v in a['verts'])
    for gi, g in enumerate(a['tails']):
        bits, per = (16, 2) if gi < 5 else (8, 4)
        out += struct.pack('<I', len(g))
        for i in range(0, len(g), per):
            w = 0
            for k, v in enumerate(g[i:i + per]): w |= v << (bits * k)
            out += struct.pack('<I', w)
    return out

def rebuild(T, new, added=None, words=None):
    """TTT1 model with blocks replaced ({offset: bytes}) or added ({(row, word): bytes}),
    and row words set ({(row, word): value, or ('bloc', old offset)}), row offsets
    recomputed. Blocks with variants (pose tables, word 13) are never replaced by a
    block of another size: their internal pointers stay right with the block's offset."""
    so = offsets(T); out = bytearray(T[:so[0]]); at = {}
    for o in so[:-1]:
        at[o] = len(out); out += pad4(new.get(o, block(T, o)))
    extra = {}
    for key, b in (added or {}).items():
        extra[key] = len(out); out += pad4(b)
    for r in range(nrows(T)):
        w = list(row(T, r))
        for k in (0, 1, 2, 12, 13):
            if w[k] > 2: w[k] = at[w[k]]
        for (rr, k), v in (words or {}).items():
            if rr == r: w[k] = at[v[1]] if isinstance(v, tuple) else v
        for (rr, k), o in extra.items():
            if rr == r: w[k] = o
        struct.pack_into('<14i', out, 24 + r * 56, *w)
        if w[13] > 2:
            p = w[13]; old = row(T, r)[13]; n = len(block(T, old)) // 4
            for i in range(n):
                e = struct.unpack_from('<I', out, p + 4 * i)[0]
                o = max(x for x in so[:-1] if x <= e); struct.pack_into('<I', out, p + 4 * i, at[o] + e - o)
    return bytes(out)

# Welds with free weights. At the knee (and the other joints) TTT1 welds an own vertex V of the
# reader to the buffer cell where the writer stored its vertex U, with weights w and 16 - w:
# (pw U + w V) / 16 on screen. The PS1 can only do V/2 + U/2: 14/2 turned 8/8 pulled Devil's calf
# 6/16 towards the thigh (B145, 45 to 78 units), 12/4 pushed it 4/16 towards the shin. If the
# reader is the writer's child (or its parent), the joint is the child's origin: the point o (the
# child's offset) in the parent's frame, 0 in its own. Scaling each vertex around it, child
# v -> v w / 8, parent u -> o + (u - o) pw / 8, makes the 8/8 weld exact in every pose (both bones
# pass through o). Only for a store read by this single reader, in TTT1 order as in PS1 order,
# and that no polygon of the writer draws.
# Same rule for cache welds (B176): group 2 (cache read, list B of the arcade renderer,
# func_8010DC94) blends the reader's own vertex V with the group 4 store (list C) of a writer
# vertex U, weights w and 16 - w. Xiaoyu Punch (84 / 14): the right thigh (row 10) takes its top
# vertices that way at 12/4 and 4/12 on the pelvis meshes (rows 5 and 6); turned 8/8, the back of
# the thigh stayed stuck to the pelvis when the leg went back (flattened). Secondary meshes (2, 3
# of the chest; 5, 6 of the pelvis; 22, 23 of the head) carry their host's bone (zero offset and
# rotation): the weld between one of them and the host's child is handled like the host's.
EXACT_WELDS = True
EXACT_CACHE_WELDS = True   # B176: also the cache welds (group 2 on a group 4 store)
EXACT_DONE = []     # welds made exact: (reading row, writer row, reader weight, writer weight)
SECOND_HOST = {2: 1, 3: 1, 5: 4, 6: 4, 22: 21, 23: 21}   # secondary mesh -> row that carries its bone
EXACT_CACHE = []    # cache welds made exact: (reading row, 1, rank in group 2)

def exact_welds(T, order, skip=frozenset()):
    """TTT1 model where the group 3 welds (and group 2, EXACT_CACHE_WELDS) with complementary
    weights other than 8/8 are scaled around the joint and become 8/8.
    `order`: PS1 draw order (TORDER). skip: cache welds (row, 1, rank) to leave alone
    (convert: the conversion made them copies, the scaled vertex would be copied as is)."""
    lists = {r: SM.variants(block(T, row(T, r - 1)[12]), True) for r in range(1, nrows(T)) if row(T, r - 1)[12] > 2}
    one = {r: dict(vs[0], tails=[list(g) for g in vs[0]['tails']], verts=[list(v) for v in vs[0]['verts']])
           for r, vs in lists.items() if len(vs) == 1}
    def bounds(a):
        b = [0]
        for g in a['tails'][:5]: b.append(b[-1] + len(g))
        return b
    def reads(order):
        """Buffer and cache reads: (reader, group 3 | 'g1' | group 1 or 2 | 'g2', rank) ->
        writer (row, own vertex, weight, group of its store (4 buffer, 3 cache), rank in that
        group) or None (list cell, group 1 rewrite, row with poses)."""
        cur, ccur, out = {}, {}, {}
        for r in order:
            if r not in one:
                for p in range(max(len(a['g1']) + len(a['g2']) + len(a['verts']) for a in lists[r])): cur[p] = None
                for vi, a in enumerate(lists[r]):     # its cache reads count (a store read twice stays)
                    for j, e in enumerate(a['g2']): out[(r, 'g2', (vi, j))] = ccur.get(e)
                    for gi in (0, 1):
                        for j, f in enumerate(a['tails'][gi]): out[(r, gi, (vi, j))] = ccur.get(f & 0xff)
                for a in lists[r]:
                    for gi in (0, 3):
                        for f in a['tails'][gi]: ccur[f & 0xff] = None
                continue
            a = one[r]; b = bounds(a)
            for j, f in enumerate(a['tails'][2]): out[(r, 2, j)] = cur.get((f & 0xff) // 2 - 1)
            for j, x in enumerate(a['g1']): out[(r, 'g1', j)] = cur.get(x // 2 - 1)
            # the cache as it was before the row (list B; list A and the g2 borrows also read a store again)
            for j, e in enumerate(a['g2']): out[(r, 'g2', j)] = ccur.get(e)
            for gi in (0, 1):
                for j, f in enumerate(a['tails'][gi]): out[(r, gi, j)] = ccur.get(f & 0xff)
            s0 = len(a['g1']) + len(a['g2'])        # list cell: ('L', row, own vertex)
            for p in range(s0 + len(a['verts'])): cur[p] = ('L', r, p - s0, None, None) if p >= s0 else None
            for j, f in enumerate(a['tails'][4]): cur[(f & 0xff) // 2 - 1] = (r, b[4] + j, (f >> 8) & 0x1f, 4, j)
            for f in a['tails'][0]: ccur[f & 0xff] = None
            for j, f in enumerate(a['tails'][3]): ccur[f & 0xff] = (r, b[3] + j, (f >> 8) & 0x1f, 3, j)
        return out
    rt, rp = reads(sorted(lists)), reads([r for r in order if r in lists])
    readers = {}
    for k, wr in rt.items():
        if wr: readers.setdefault(wr[:2], []).append(k)
    def drawn(r, i):                            # own vertex i of row r drawn by one of its polygons
        a = one[r]; s = len(a['g1']) + len(a['g2']) + i
        return any(s in prim_verts(k, p) for k, fl in enumerate(parse_b(block(T, row(T, r)[1]))) for p in fl) if row(T, r)[1] > 2 else False
    def host(r):                                # row that carries r's bone (secondary mesh with no offset)
        h = SECOND_HOST.get(r)
        return h if h is not None and not any(row(T, r)[3:6]) and not any(row(T, r)[7:10]) else r
    part = lambda r: next((p for p in range(nrows(T)) if ttt1_part_row(p) == host(r)), None)
    changed = set()
    # reader's group -> group of the store it reads (3: buffer, group 5; 2: cache, group 4)
    kinds = {2: 4, **({1: 3} if EXACT_CACHE_WELDS else {})}
    # a piece baked into another part (BAKED: accessory on a sibling's or its parent's bone) no
    # longer turns around its joint on the PS1: its cache welds stay 8/8 (Michelle 1, row 26)
    baked = {S2T[b] for b in BAKED}
    # a cache store also leaves its weighted value in its list cell: a borrow of that cell
    # (g1, group 3 weld) would read the scaled vertex
    in_list = {wr[1:3] for wr in list(rt.values()) + list(rp.values()) if wr and wr[0] == 'L'}
    for (r, g, j), wr in rt.items():
        if g not in kinds or r not in one or not wr or rp.get((r, g, j)) != wr or wr[3] != kinds[g]: continue
        a = one[r]; i = bounds(a)[g] + j; w = (a['tails'][g][j] >> 8) & 0x1f
        x, u, pw, gw, jw = wr
        if w in (0, 8, 16) or pw + w != 16 or readers[wr[:2]] != [(r, g, j)] or drawn(x, u): continue
        if g == 1 and (r in baked or x in baked or (r, g, j) in skip or (x, u) in in_list): continue
        R, W = row(T, r), row(T, x)
        if R[6] == part(x): o, (cs, ps), (cw, pp) = R[3:6], (w, False), (pw, True)        # reader is the child
        elif W[6] == part(r): o, (cs, ps), (cw, pp) = W[3:6], (w, True), (pw, False)      # writer is the child
        else: continue
        scale = lambda v, c, parent: [round(o[k] + (v[k] - o[k]) * c / 8) if parent else round(v[k] * c / 8) for k in range(3)]
        V, U = scale(a['verts'][i], cs, ps), scale(one[x]['verts'][u], cw, pp)
        if any(abs(c) > 32767 for c in V + U): continue
        a['verts'][i][:3], one[x]['verts'][u][:3] = V, U
        a['tails'][g][j] = (a['tails'][g][j] & ~0x1f00) | 8 << 8
        one[x]['tails'][gw][jw] = (one[x]['tails'][gw][jw] & ~0x1f00) | 8 << 8
        changed |= {r, x}; EXACT_DONE.append((r, x, w, pw))
        if g == 1: EXACT_CACHE.append((r, g, j))
    new = {}
    for r in changed:
        o = row(T, r - 1)[12]; bts = list_bytes(dict(one[r], verts=[tuple(v) for v in one[r]['verts']]))
        new[o] = bts + block(T, o)[len(bts):]
    return rebuild(T, new) if new else T

def half_welds(T, order):
    """TTT1 model where the welds convert_positions just turned into copies (COPIED, dry run
    on T) read a half stored in the cache by an auxiliary vertex. `order`: PS1 draw order
    (TORDER); a moved cell must survive in this order and in TTT1 order."""
    lists = {r: SM.variants(block(T, row(T, r - 1)[12]), True) for r in range(1, nrows(T)) if row(T, r - 1)[12] > 2}
    lists = {r: [dict(a, tails=[list(g) for g in a['tails']], g1=list(a['g1'])) for a in vs] for r, vs in lists.items()}
    def bounds(a):                              # starts of groups 1..5 then of the vertices without a group
        b = [0]
        for g in a['tails'][:5]: b.append(b[-1] + len(g))
        return b
    def group_of(a, i):
        b = bounds(a); g = next((k for k in range(5) if b[k] <= i < b[k + 1]), 5)
        return g, (a['tails'][g][i - b[g]] if g < 5 else None)
    def simulate(order):
        """Reads (time, reader, variant, 'g1'|group, rank, cell, writer) and lifetimes of the buffer
        values. Writer: (row, own vertex) for a cell of its list, (row, vertex, weight) for a store
        (group 5 to the buffer, group 4 to the cache), None for a borrow or a rewrite."""
        cur, ccur, reads, life = {}, {}, [], {}
        for tm, r in enumerate(order):
            for vi, a in enumerate(lists[r]):
                for j, b in enumerate(a['g1']):
                    reads.append((tm, r, vi, 'g1', j, b // 2 - 1, cur.get(b // 2 - 1)))
                for j, f in enumerate(a['tails'][2]):
                    reads.append((tm, r, vi, 2, j, (f & 0xff) // 2 - 1, cur.get((f & 0xff) // 2 - 1)))
                for j, f in enumerate(a['tails'][1]):
                    reads.append((tm, r, vi, 1, j, f & 0xff, ccur.get(f & 0xff)))
            for s in {x[5] for x in reads if x[0] == tm and x[3] != 1}:
                if s in life: life[s][-1][1] = tm
            a = lists[r][0]; s0 = len(a['g1']) + len(a['g2']); b = bounds(a)
            for p in range(max(len(v['g1']) + len(v['g2']) + len(v['verts']) for v in lists[r])):
                cur[p] = (r, p - s0) if p >= s0 else None; life.setdefault(p, []).append([tm, tm])
            for j, f in enumerate(a['tails'][3]): ccur[f & 0xff] = (r, b[3] + j, (f >> 8) & 0x1f)
            for f in a['tails'][0]: ccur[f & 0xff] = None
            for j, f in enumerate(a['tails'][4]):
                t = (f & 0xff) // 2 - 1; cur[t] = (r, b[4] + j, (f >> 8) & 0x1f); life.setdefault(t, []).append([tm, tm])
        return reads, life
    orders = [sorted(lists), [r for r in order if r in lists]]
    sims = [simulate(o) for o in orders]
    times = [{r: i for i, r in enumerate(o)} for o in orders]
    used = {f & 0xff for vs in lists.values() for a in vs for gi in (0, 1, 3) for f in a['tails'][gi]}
    used |= {b for vs in lists.values() for a in vs for b in a['g2']}
    free_entries = [e for e in range(255, 0, -1) if e not in used]
    want = {}                                   # (writer, own vertex) -> [(reader, group, rank, weight)]
    for r, gi, j, w in COPIED:
        if w < HALF_WELD_MIN: continue
        skip = lambda why: HALF_SKIPPED.append((why, r, w))
        if gi not in (1, 2) or r not in lists or len(lists[r]) > 1: skip('group 1 or poses'); continue
        wr = next(x for x in sims[0][0] if x[1] == r and x[3] == gi and x[4] == j)[6]
        if not wr or wr[0] == r or len(lists[wr[0]]) > 1: skip('borrowed value'); continue
        x, i = wr[0], wr[1]
        g, f = group_of(lists[x][0], i)
        if gi == 1 and (len(wr) < 3 or wr[2] != 16): skip('rewritten value'); continue   # whole group 4 store only
        if gi == 2 and (g in (0, 1, 2) or (g in (3, 4) and (f >> 8) & 0x1f != 16)): skip('welded value'); continue
        if any(t.get(x, 1e9) >= t.get(r, -1) for t in times): skip('order'); continue
        want.setdefault((x, i), []).append((r, gi, j, w))
    for key in list(want)[len(free_entries):]:
        HALF_SKIPPED.extend(('cache full', r, w) for r, gi, j, w in want.pop(key))
    ents = {key: free_entries[n] for n, key in enumerate(want)}

    def live_across(s, t0, t1, k):              # a buffer value written before t1 and read after t0
        return any(b0 < t1 and b1 > t0 for b0, b1 in sims[k][1].get(s, []) + taken[k].get(s, []))
    def plan(q, helpers, conv):
        """Positions of the vertices of row q: auxiliaries (own vertices `helpers`) at the end of
        group 4, group 3 vertices of ranks `conv` at the end of group 2; the others stay where they
        are as much as possible (shifting everything would send vertices read later into cells
        already overwritten). Returns (blocks in the new order, {cell: new cell}, {group 5 rank:
        new cell}) or the reason for the failure."""
        a = lists[q][0]; s0 = len(a['g1']) + len(a['g2']); b = bounds(a); V = len(a['verts'])
        n3 = b[3] - b[2]
        blocks = [[('v', i) for i in range(b[0], b[1])],
                  [('v', i) for i in range(b[1], b[2])] + [('v', b[2] + j) for j in sorted(conv)],
                  [('v', b[2] + j) for j in range(n3) if j not in conv],
                  [('v', i) for i in range(b[3], b[4])] + [('h', i) for i in helpers],
                  [('v', i) for i in range(b[4], b[5])],
                  [('v', i) for i in range(b[5], V)]]
        place, start, ordered = {}, 0, []
        for blk in blocks:
            rng = range(start, start + len(blk)); kept = set(); rest = []
            for it in blk:
                if it[0] == 'v' and it[1] in rng: place[it] = it[1]; kept.add(it[1])
                else: rest.append(it)
            for it, p in zip(rest, [p for p in rng if p not in kept]): place[it] = p
            ordered.append(sorted(blk, key=lambda it: place[it])); start += len(blk)
        L0, L1 = s0 + V, s0 + start
        if L1 > BUFFER_TOP + 1: return 'list too long'   # 110 cells (Eddy Punch, row 23: 108 + 5)
        mp = {s0 + it[1]: s0 + p for it, p in place.items() if it[0] == 'v' and it[1] != p}
        if any(live_across(s, times[k][q], times[k][q], k) for s in range(L0, L1) for k in (0, 1)):
            return 'list enlarged'             # the enlarged list would overwrite a value still read
        # The engine stores all the list's vertices before the welds: a group 3 read of q in the
        # added part would read back a vertex of q (probe, Bruce costume 1: pelvis 62 -> 70, reads
        # 63..69, spikes). TTT1 always keeps them beyond the list.
        if any(L0 <= (f & 0xff) // 2 - 1 < L1 for v in lists[q] for f in v['tails'][2]):
            return 'list enlarged'
        moved, keep = {}, {(f & 0xff) // 2 - 1 for f in a['tails'][4]}
        for j5, f in enumerate(a['tails'][4]):  # group 5 stores the enlarged list would cover
            t = (f & 0xff) // 2 - 1
            if t >= L1: continue
            wrt = (q, b[4] + j5, (f >> 8) & 0x1f)
            last = [max([x[0] for x in sims[k][0] if x[6] == wrt and x[5] == t], default=times[k][q]) for k in (0, 1)]
            s = next((s for s in range(BUFFER_TOP, L1 - 1, -1) if s not in keep and s not in moved.values()
                      and not any(live_across(s, times[k][q], last[k], k) for k in (0, 1))), None)
            if s is None: return 'no free cell'
            moved[j5] = s
            for k in (0, 1): taken[k].setdefault(s, []).append((times[k][q], last[k]))
        def overwritten(s, r, k):               # cell s written between q and reader r?
            if r not in times[k]: return False
            tq, tr = times[k][q], times[k][r]
            return any(tq < b0 < tr for b0, _ in sims[k][1].get(s, [])) or any(b0 < tr and b1 > tq for b0, b1 in taken[k].get(s, []))
        if any(overwritten(mp[x[5]], x[1], k) for x in sims[0][0] if x[6] and len(x[6]) == 2 and x[6][0] == q
               and x[5] in mp and x[3] != 1 for k in (0, 1)):
            return 'moved vertex overwritten'
        return ordered, mp, moved

    def spare_row(q):
        """TTT1 row of the second mesh of the part whose main mesh is q, if it is empty and
        drawn right after q (pelvis: row 6, chest: row 2): it can carry q's auxiliaries in a
        list of its own, without touching q's."""
        s = next((s for s, t in S2T.items() if t == q and s in P2R), None)
        s2 = SECOND.get(P2R.index(s)) if s is not None else None
        if s2 is None: return None
        t2 = S2T[s2]
        if (row(T, t2)[10] and row(T, t2)[1] > 2) or row(T, t2 - 1)[12] > 2 or t2 in lists: return None
        if template(q) is None: return None
        return t2 if t2 in order and order.index(t2) == order.index(q) + 1 else None
    def template(q):
        """A triangle of q and its texture: (family, record, material, UVs), or None."""
        w = row(T, q)
        if w[1] <= 2 or w[2] <= 2: return None
        fams, prims = parse_b(block(T, w[1])), parse_c_ttt1(block(T, w[2]))
        for k in (0, 2):
            tex = [x for x in prims if x[0] == k]
            if fams[k] and tex and len(tex) == len(fams[k]): return k, fams[k][0], tex[0][1], tex[0][2]
        return None
    while True:                                 # removes the welds of a row that cannot be rearranged
        helpers, conv = {}, {}
        for (x, i), rds in want.items():
            helpers.setdefault(x, []).append(i)
            for r, gi, j, w in rds:
                if gi == 2: conv.setdefault(r, set()).add(j)
        taken = ({}, {}); plans = {}; spares = {}; bad = None
        for q, hs in helpers.items():           # second mesh list: cells 0..h-1 overwritten
            t2 = spare_row(q)
            if t2 and not any(live_across(s, times[k][q] + .5, times[k][q] + .5, k) for s in range(len(hs)) for k in (0, 1)):
                spares[q] = t2
        for q in sorted(set(helpers) | set(conv)):
            p = plan(q, [] if q in spares else helpers.get(q, []), conv.get(q, set()))
            if isinstance(p, str): bad = (q, p); break
            plans[q] = p
        if not bad: break
        q, why = bad
        for key in [k for k, rds in want.items() if k[0] == q or any(r == q for r, *_ in rds)]:
            HALF_SKIPPED.extend((why, r, w) for r, gi, j, w in want.pop(key))
        if not want: return T
    # 1. reads of the moved vertices and stores, then welds redirected to the cache, on the
    #    original lists (field ranks unchanged at this stage)
    for q, (ordered, mp, moved) in plans.items():
        b4 = bounds(lists[q][0])[4]
        for tm, r, vi, grp, j, s, wr in sims[0][0]:
            if not wr or wr[0] != q or grp == 1: continue
            if len(wr) == 2 and s in mp: ns = mp[s]
            elif len(wr) == 3 and wr[1] - b4 in moved and s == (lists[q][0]['tails'][4][wr[1] - b4] & 0xff) // 2 - 1:
                ns = moved[wr[1] - b4]
            else: continue
            if grp == 'g1': lists[r][vi]['g1'][j] = 2 * (ns + 1)
            else: f = lists[r][vi]['tails'][2][j]; lists[r][vi]['tails'][2][j] = (f & ~0xff) | 2 * (ns + 1)
    for (x, i), rds in want.items():
        for r, gi, j, w in rds:
            f = lists[r][0]['tails'][gi][j]; lists[r][0]['tails'][gi][j] = (f & ~0xff) | ents[(x, i)]
            HALF_DONE.append((x, r, gi, w))
    # 2. lists of the second meshes (auxiliaries only: vertices of the main mesh, half stores
    #    in the cache), then each rearranged row: vertices and fields (already rewired) in the
    #    new order
    added, words = {}, {}
    for q, t2 in spares.items():
        hs = helpers[q]
        added[(t2 - 1, 12)] = list_bytes(dict(g1=[], g2=[], verts=[lists[q][0]['verts'][i] for i in hs],
                                              tails=[[], [], [], [ents[(q, i)] | 8 << 8 for i in hs], [], []]))
        # The runtime only arms a guest second mesh with polygons and the mesh flag (word 10):
        # a zero-area triangle (vertex 0 three times, discarded by NCLIP), with material, UVs
        # and normals taken from a triangle of q.
        w = row(T, q); k, rec, mat, uv = template(q)
        polys = b''.join(struct.pack('<I', n) for n in ([1] if k == 0 else [0, 0, 1]))
        polys = polys + struct.pack('<II', 0, struct.unpack_from('<I', rec, 4)[0])
        polys += b''.join(struct.pack('<I', 0) for _ in range(3 - k))
        tex = struct.pack('<II', 8, mat) + struct.pack('<4H', 8, *[u | v << 8 for u, v in uv])
        tex += bytes([0] * k + [1, 0, 0, 1, 2] + [0] * (3 - k))
        added[(t2, 1)] = polys; added[(t2, 2)] = tex
        words[(t2, 10)] = 1
        if w[0] > 2: words[(t2, 0)] = ('bloc', w[0])
    new = {}
    for q, (ordered, mp, moved) in plans.items():
        a = lists[q][0]; b = bounds(a)
        for j5, s in moved.items(): a['tails'][4][j5] = (a['tails'][4][j5] & ~0xff) | 2 * (s + 1)
        def field(it):
            if it[0] == 'h': return ents[(q, it[1])] | 8 << 8   # half store in the cache
            return group_of(a, it[1])[1]
        verts = [a['verts'][it[1]] for blk in ordered for it in blk]
        tails = [[field(it) for it in blk] for blk in ordered[:5]] + [list(a['tails'][5])]
        lists[q] = [dict(a, verts=verts, tails=tails)]
        if mp and row(T, q)[1] > 2: new[row(T, q)[1]] = remap_prims(block(T, row(T, q)[1]), mp)
    for r in lists:
        o = row(T, r - 1)[12]; bts = b''.join(list_bytes(a) for a in lists[r])
        if bts != block(T, o)[:len(bts)]: new[o] = bts
    return rebuild(T, new, added, words) if new or added else T

# Folded pieces (F32). The PS1 has six slots for the accessories and the extra head meshes
# (parts 18..21, rows 25 / 26 with a baked bone); the old costumes of Hwoarang and Julia (TTT1
# slots 12 and 21) have seven: a third head mesh (row 23) and six accessory bones. Like F26
# (to_ps1: the extra pieces folded into their parent at rest), a piece B goes into a piece A of the
# same rigid chain: vertices and normals in A's frame (bake, host A), list, normals, polygons and
# textures appended to A's; row B becomes empty. Only for a leaf with no effect on the rest: B
# neither reads nor writes the buffer, does not write the cache, carries no piece; A writes
# nothing; no row after A reads the cells (positions, colours) the enlarged list covers. B follows
# A rigidly: if A swings (spring), B swings with it, at rest relative to it.
FOLDED = {}         # folded TTT1 row -> TTT1 row that holds it (last convert)
COLOUR_LIMIT = 90   # a piece's colours: 0x1F800290 + 4 (k + 1), below the depth buffer

def colour_fields(fam, ws):
    """Colour bytes of a polygon (800361A8: colour k at SCR_COL + 4 (k + 1))."""
    if fam == 0: return [ws[1]]
    if fam == 1: return [ws[1] & 0x1fc]
    if fam == 2: return [ws[1] & 0x1fc, (ws[1] >> 7) & 0x1fc, ws[1] >> 16]
    return [ws[1] & 0x1fc, ws[2] & 0x1fc, (ws[2] >> 7) & 0x1fc, ws[2] >> 16]

def remap_polygon(fam, rec, slots, colours):
    """Polygon record with its cells (positions) and colours renumbered."""
    ws = list(struct.unpack_from(f'<{len(rec) // 4}I', rec))
    w = ws[0]
    for sh in ((0, 7, 14) if fam in (0, 2) else (0, 7, 14, 23)):
        sl = ((w >> sh) & 0x1fc) // 4
        w = (w & ~(0x1fc << sh)) | ((slots[sl] * 4) << sh)
    ws[0] = w & 0xffffffff
    c = [4 * (colours[f // 4 - 1] + 1) for f in colour_fields(fam, ws)]
    gour = lambda x, c3: (x & ~(0x1fc | 0x1fc << 7 | 0xffff0000)) | c3[0] | c3[1] << 7 | c3[2] << 16
    if fam == 0: ws[1] = c[0]
    elif fam == 1: ws[1] = (ws[1] & ~0x1fc) | c[0]
    elif fam == 2: ws[1] = gour(ws[1], c)
    else: ws[1] = (ws[1] & ~0x1fc) | c[0]; ws[2] = gour(ws[2], c[1:])
    return struct.pack(f'<{len(ws)}I', *[x & 0xffffffff for x in ws])

def texture_bytes(prims):
    """TTT1 block c (the inverse of parse_c_ttt1): [(family, material, [(u, v)...])] per family."""
    mats, uvs, fam = [], [], [[] for _ in range(4)]
    for k, mat, uv in prims:
        if mat not in mats: mats.append(mat)
        idx = []
        for u, v in uv:
            if u | v << 8 not in uvs: uvs.append(u | v << 8)
            idx.append(uvs.index(u | v << 8))
        fam[k].append(bytes([mats.index(mat)] + idx))
    if len(mats) > 255 or len(uvs) > 255 or any(len(f) > 255 for f in fam): raise ValueError('textures too large')
    out = struct.pack('<I', 4 + 4 * len(mats)) + b''.join(struct.pack('<I', m) for m in mats)
    out += struct.pack('<H', 2 + 2 * len(uvs)) + b''.join(struct.pack('<H', e) for e in uvs)
    for f in fam: out += bytes([len(f)]) + b''.join(f)
    return pad4(out)

def normal_bytes(a):
    """Normal block without colour stores (two empty groups), as parse_a reads it."""
    out = struct.pack('<I', 4 * (1 + len(a['g1']) + len(a['g2'])))
    for g in (a['g1'], a['g2']): out += struct.pack('<I', len(g)) + pad4(bytes(g))
    out += struct.pack('<I', len(a['verts'])) + b''.join(struct.pack('<4h', *v) for v in a['verts'])
    return out + b'\0' * 8

def fold_rows(T, A, B):
    """TTT1 model where piece B is folded into piece A (see FOLDED), or ValueError."""
    if not (A < B and {A, B} <= set(accessory_rows(T))): raise ValueError('not two accessories')
    if row(T, A - 1)[13] > 2 or row(T, B - 1)[13] > 2 or row(T, A - 1)[12] <= 2 or row(T, B - 1)[12] <= 2:
        raise ValueError('pose table or missing list')
    if any(row(T, u)[6] == PART_OF_ROW[B] for u in range(nrows(T)) if u != B): raise ValueError('B carries a piece')
    if rigid_root(T, A)[0] != rigid_root(T, B)[0]: raise ValueError('different rigid chains')
    vA, vB = (SM.variants(block(T, row(T, r - 1)[12]), True) for r in (A, B))
    if len(vA) > 1 or len(vB) > 1: raise ValueError('variants')
    LA, LB = vA[0], vB[0]
    if any(LA['tails'][g] for g in (0, 3, 4)): raise ValueError('A writes')
    if LB['g1'] or any(LB['tails'][g] for g in (0, 2, 3, 4)): raise ValueError('B reads the buffer or writes')
    between = [u for u in range(A + 1, B) if row(T, u - 1)[12] > 2]
    written = {f & 0xff for u in between for a in SM.variants(block(T, row(T, u - 1)[12]), True)
               for g in (0, 3) for f in a['tails'][g]}
    if written & (set(LB['g2']) | {f & 0xff for f in LB['tails'][1]}): raise ValueError('B cache rewritten before B')
    NA, NB = (parse_a(block(T, row(T, r)[0])) for r in (A, B))
    for r, N in ((A, NA), (B, NB)):
        if block(T, row(T, r)[0])[N['used']:] != b'\0' * 8: raise ValueError('colour stores')
    if NB['g2'] and any(block(T, row(T, u)[0])[parse_a(block(T, row(T, u)[0]))['used']:].strip(b'\0')
                        for u in between if row(T, u)[0] > 2):
        raise ValueError('B colours rewritten before B')
    nA, nB = list_len(LA), list_len(LB)
    cA = len(NA['g1']) + len(NA['g2']) + len(NA['verts'])
    cB = len(NB['g1']) + len(NB['g2']) + len(NB['verts'])
    nM, cM = nA + nB, cA + cB - len(NB['g1'])
    if nM > BUFFER_TOP + 1 or cM > COLOUR_LIMIT: raise ValueError('list too long')
    if NB['g1'] and B != A + 1: raise ValueError('colours borrowed by B')
    if any(not (0 <= b // 2 - 1 < cA) for b in NB['g1']): raise ValueError('colours borrowed outside A')
    for u in range(A + 1, nrows(T)):                 # readers after A: buffer and colours
        if u == B: continue
        if row(T, u - 1)[12] > 2:
            for a in SM.variants(block(T, row(T, u - 1)[12]), True):
                if any(b // 2 - 1 < nM for b in a['g1']) or any((f & 0xff) // 2 - 1 < nM for f in a['tails'][2]):
                    raise ValueError(f'row {u} reads the cells of the enlarged list')
        if row(T, u)[0] > 2 and any(b // 2 - 1 < cM for b in parse_a(block(T, row(T, u)[0]))['g1']):
            raise ValueError(f'row {u} reads the colours of the enlarged piece')
    # Enlarged list: A's borrows, A's then B's cache, vertices group by group (A then B)
    LBb = bake(T, B, LB, host=A)
    def starts(a):                                   # first cell of each group, then end of list
        b = [len(a['g1']) + len(a['g2'])]
        for g in a['tails'][:5]: b.append(b[-1] + len(g))
        return b + [b[0] + len(a['verts'])]
    sA, sB = starts(LA), starts(LB)
    mA = {j: j for j in range(len(LA['g1']) + len(LA['g2']))}
    mB = {len(LB['g1']) + j: len(LA['g1']) + len(LA['g2']) + j for j in range(len(LB['g2']))}
    verts, at = [], len(LA['g1']) + len(LA['g2']) + len(LB['g2'])
    for g in range(6):
        for L, s, m in ((LA, sA, mA), (LBb, sB, mB)):
            for i in range(s[g], s[g + 1]):
                m[i] = at; at += 1; verts.append(L['verts'][i - s[0]])
    M = dict(g1=list(LA['g1']), g2=list(LA['g2']) + list(LB['g2']), verts=verts,
             tails=[list(LA['tails'][g]) + list(LB['tails'][g]) for g in range(6)])
    for r, L, n, m in ((A, LA, nA, mA), (B, LB, nB, mB)):  # cells outside the list: only beyond the enlarged list
        for k, fl in enumerate(parse_b(block(T, row(T, r)[1]))):
            for p in fl:
                for sl in prim_verts(k, p):
                    if sl >= n and (r == B or sl < nM): raise ValueError(f'row {r} draws a cell outside the list')
                    if sl >= n: m[sl] = sl
    # Normals: A's borrows, A's then B's cache, A's then B's normals (turned towards A)
    _, Mt, _ = rigid_root(T, B); _, Mh, _ = rigid_root(T, A)
    turn = lambda v: tuple(sum(Mh[k][i] * (sum(Mt[k][j] * v[j] for j in range(3)) >> 12) for k in range(3)) >> 12
                           for i in range(3)) + (0,)
    n1, n2 = len(NA['g1']), len(NA['g2'])
    cmA = {k: (k if k < n1 + n2 else k + len(NB['g2'])) for k in range(cA)}
    cmB = {k: cmA[NB['g1'][k] // 2 - 1] for k in range(len(NB['g1']))}
    cmB.update({len(NB['g1']) + j: n1 + n2 + j for j in range(len(NB['g2']))})
    cmB.update({len(NB['g1']) + len(NB['g2']) + j: cA + len(NB['g2']) + j for j in range(len(NB['verts']))})
    N = dict(g1=list(NA['g1']), g2=list(NA['g2']) + list(NB['g2']),
             verts=list(NA['verts']) + [turn(v) for v in NB['verts']])
    fams = [[], [], [], []]
    for r, m, cm in ((A, mA, cmA), (B, mB, cmB)):
        for k, fl in enumerate(parse_b(block(T, row(T, r)[1]))):
            fams[k] += [remap_polygon(k, p, m, cm) for p in fl]
    polys = b''.join(struct.pack('<I', len(f)) + b''.join(f) for f in fams)
    tex = parse_c_ttt1(block(T, row(T, A)[2])) + parse_c_ttt1(block(T, row(T, B)[2]))
    tex = texture_bytes(sorted(tex, key=lambda x: x[0]))          # stable: A then B in each family
    # Rows: A gets the new blocks, B becomes an empty row (no mesh, no list)
    mine = {(A - 1, 12), (A, 0), (A, 1), (A, 2), (B - 1, 12), (B, 0), (B, 1), (B, 2)}
    old = {row(T, r)[k] for r, k in mine}
    others = {row(T, r)[k] for r in range(nrows(T)) for k in (0, 1, 2, 12, 13) if (r, k) not in mine}
    new = {o: b'' for o in old - others if o > 2}
    added = {(A - 1, 12): list_bytes(M), (A, 0): normal_bytes(N), (A, 1): polys, (A, 2): tex}
    words = {(B - 1, 12): 0, (B, 0): 0, (B, 1): 0, (B, 2): 0, (B, 10): 0, (B, 11): 0,
             **{(B, k): v for k, v in zip(range(3, 10), (0, 0, 0, -1, 0, 0, 0))}}
    return rebuild(T, new, added, words)

def fold_accessories(T):
    """Folds pieces (fold_rows) while there are more than PS1 slots. Preference: B child
    of A, then same parent, then same rigid chain; on a tie, the smallest enlarged list."""
    FOLDED.clear()
    while len(head_extra_rows(T) + accessory_rows(T)) > len(ACC_ROWS) + len(BAKE_ROWS):
        acc = accessory_rows(T); best = None
        for A in acc:
            for B in acc:
                if B <= A: continue
                try: T2 = fold_rows(T, A, B)
                except (ValueError, StopIteration): continue
                rank = (row(T, B)[6] != PART_OF_ROW[A], row(T, B)[6] != row(T, A)[6],
                        list_len(SM.variants(block(T, row(T, A - 1)[12]), True)[0]) +
                        list_len(SM.variants(block(T, row(T, B - 1)[12]), True)[0]))
                if best is None or rank < best[0]: best = (rank, A, B, T2)
        if best is None: break                       # _layouts will tell how many pieces for how many slots
        _, A, B, T = best; FOLDED[B] = A
    return T

# Third meshes of the chest and the pelvis (F32). TTT1 draws up to three meshes per part: chest
# 1 / 2 / 3, pelvis 4 / 5 / 6 (same bone, no offset). The PS1 has only two (rows 1 / 2 and 3 / 4):
# rows 3 and 5 were lost, and the next row borrowed from the buffer vertices they had not stored
# (17 natives: Yoshimitsu, Xiaoyu, Eddy, Tiger, Jin, Hwoarang, Gun Jack, Lei). Parts 18..21 are
# drawn after the head, far from rows 4..7 which read what 3 and 5 leave in the buffer and the
# cache. Two ways, tried in order:
# - merge (merge_rows): B is merged into piece A drawn right before it on the same bone
#   (2 + 3, 5 + 6 or 4 + 5), a single list: A's borrows, A's then B's cache, vertices group by
#   group (A then B), polygons appended. B's borrows disappear: its polygons read the values
#   where they are;
# - accessory slot (move_row), if the merged list exceeds 110 cells (Gun Jack, Lei): B is drawn
#   after the head, attached to the chest with no offset; its vertices read by other rows are
#   still computed at their rank, in A's list (or row 1's).
# The model is rebuilt by provenance (ir_build): each borrow, buffer weld and polygon corner names
# the value it reads, not a cell; emit replays the rows in TTT1 order and places each read where
# its value is. The buffer is full (Yoshimitsu Punch: cells 39 to 109 used after row 3): a value
# the longer list would overwrite goes through the cache (_to_cache: its store writes a new entry,
# its readers read it there; _reroute if the entry is taken again before the read). Same for the
# colours (SCR_COL buffer, global table).
# Checked offline: same corners (TTT1 simulator, 6 poses), same colours, same textures.
MERGED = {}         # merged TTT1 row -> TTT1 row that holds it (last convert)
EXTRA_MESHES = ((2, 3), (5, 6), (4, 5))   # candidate merges (A, B), in order (see merge_extra_meshes)

def _own(r, j): return ('L', r, j)          # own vertex j (cell j of the list) of row r

def pos_flow(T, rename=None):
    """Provenance of the buffer (128 cells) and of the position cache, rows in TTT1 order.
    Tags: ('L', r, j) value of cell j of r's list (a borrow carries the tag of what it copies),
    ('D', e, w) partial store, ('C3', e, w) partial store to the cache, ('V', r) row with poses,
    ('P', k) / ('PC', e) initial state. Returns (buffer states before / after each row, cache
    before / after, reads). Read: (row, variant, kind, rank, cell or entry, tag); kinds 'g1',
    'g2' (borrows), 0 / 1 / 2 (welds), ('poly', family, rank, corner) outside the list."""
    rename = rename or {}
    sc = [('P', k) for k in range(128)]; ca = {}; reads = []; pre, post, cpre, cpost = {}, {}, {}, {}
    cg = lambda c, e: c.get(e, ('PC', e))
    for r in range(1, nrows(T)):
        pre[r], cpre[r] = list(sc), dict(ca); n = 0
        if row(T, r - 1)[12] > 2:
            vs = SM.variants(block(T, row(T, r - 1)[12]), True)
            for vi, a in enumerate(vs):
                for j, b in enumerate(a['g1']): reads.append((r, vi, 'g1', j, b // 2 - 1, pre[r][b // 2 - 1]))
                for j, e in enumerate(a['g2']): reads.append((r, vi, 'g2', j, e, cg(cpre[r], e)))
                for gi in (0, 1):
                    for j, f in enumerate(a['tails'][gi]): reads.append((r, vi, gi, j, f & 0xff, cg(cpre[r], f & 0xff)))
                for j, f in enumerate(a['tails'][2]):
                    reads.append((r, vi, 2, j, (f & 0xff) // 2 - 1, pre[r][(f & 0xff) // 2 - 1]))
            if len(vs) == 1:
                a = vs[0]; s0 = len(a['g1']) + len(a['g2']); n = s0 + len(a['verts'])
                own = lambda j: rename.get(r, {}).get(j, _own(r, j))
                lst = [pre[r][b // 2 - 1] for b in a['g1']] + [cg(cpre[r], e) for e in a['g2']] + [own(j) for j in range(s0, n)]
                sc[:n] = lst; b0 = s0
                for gi, g in enumerate(a['tails'][:5]):
                    for j, f in enumerate(g):
                        s, w, e = b0 + j, (f >> 8) & 0x1f, f & 0xff
                        if gi == 0: ca[e] = lst[s]
                        elif gi == 3: ca[e] = lst[s] if w == 16 else ('D', lst[s], w)
                        elif gi == 4: sc[e // 2 - 1] = lst[s] if w == 16 else ('D', lst[s], w)
                    b0 += len(g)
            else:
                n = max(list_len(a) for a in vs)
                for k in range(n): sc[k] = ('V', r)
                for a in vs:
                    for f in a['tails'][4]: sc[(f & 0xff) // 2 - 1] = ('V', r)
                    for gi in (0, 3):
                        for f in a['tails'][gi]: ca[f & 0xff] = ('V', r)
                n = min(list_len(a) for a in vs)
        post[r], cpost[r] = list(sc), dict(ca)
        if row(T, r)[1] > 2:
            for k, fl in enumerate(parse_b(block(T, row(T, r)[1]))):
                for i, p in enumerate(fl):
                    for c, sl in enumerate(prim_verts(k, p)):
                        if sl >= n: reads.append((r, 0, ('poly', k, i, c), 0, sl, sc[sl]))
    return pre, post, cpre, cpost, reads

def colour_list(T, r):
    """Normal block of row r: parse_a and the two groups of references (global cache, buffer)."""
    b = block(T, row(T, r)[0]); N = parse_a(b); p = N['used']; dep = []
    for _ in range(2):
        n = struct.unpack_from('<I', b, p)[0] if p + 4 <= len(b) else 0; p += 4
        dep.append(list(b[p:p + n])); p += (n + 3) & ~3
    return N, dep

def colour_bytes(N, dep):
    out = normal_bytes(N)[:-8]
    for g in dep: out += struct.pack('<I', len(g)) + pad4(bytes(g))
    return out

def colour_flow(T, rename=None):
    """Provenance of the colours (char_render_model, step 2): SCR_COL buffer (cell k = byte 2k + 2
    of the borrows and references, 4k + 4 of the polygons), global table. Tags ('K', r, j) or
    ('PK', k) / ('PG', e). Returns as pos_flow; reads 'g1', 'g2', ('poly', family, rank, field)."""
    rename = rename or {}
    sc = [('PK', k) for k in range(128)]; gt = {}; reads = []; pre, post, gpre, gpost = {}, {}, {}, {}
    gg = lambda g, e: g.get(e, ('PG', e))
    for r in range(1, nrows(T)):
        pre[r], gpre[r] = list(sc), dict(gt); n = 0
        if row(T, r)[0] > 2:
            N, dep = colour_list(T, r)
            for j, b in enumerate(N['g1']): reads.append((r, 0, 'g1', j, b // 2 - 1, pre[r][b // 2 - 1]))
            for j, e in enumerate(N['g2']): reads.append((r, 0, 'g2', j, e, gg(gpre[r], e)))
            s0 = len(N['g1']) + len(N['g2']); n = s0 + len(N['verts'])
            own = lambda j: rename.get(r, {}).get(j, ('K', r, j))
            lst = [pre[r][b // 2 - 1] for b in N['g1']] + [gg(gpre[r], e) for e in N['g2']] + [own(j) for j in range(s0, n)]
            sc[:n] = lst
            for j, e in enumerate(dep[0]): gt[e] = lst[s0 + j]
            for j, e in enumerate(dep[1]): sc[e // 2 - 1] = lst[s0 + len(dep[0]) + j]
        post[r], gpost[r] = list(sc), dict(gt)
        if row(T, r)[1] > 2:
            for k, fl in enumerate(parse_b(block(T, row(T, r)[1]))):
                for i, p in enumerate(fl):
                    ws = struct.unpack_from(f'<{len(p) // 4}I', p)
                    for c, f in enumerate(colour_fields(k, ws)):
                        if f // 4 - 1 >= n: reads.append((r, 0, ('poly', k, i, c), 0, f // 4 - 1, sc[f // 4 - 1]))
    return pre, post, gpre, gpost, reads

KINDS = ('pos', 'col')
DEP_GROUP = {'pos': 4, 'col': 1}               # group of the buffer stores
LIST_TOP = {'pos': BUFFER_TOP + 1, 'col': COLOUR_LIMIT}

def _items(T, r, kind):
    """List of row r: (g1, g2, own vertices [(vertex, group, field)]), groups in flow order.
    Positions: groups 0..4 of the welds, 5 (8-bit field), 6 (no field); colours: 0 (reference
    to the global cache), 1 (reference to the buffer), 2 (nothing)."""
    if kind == 'pos':
        a = SM.variants(block(T, row(T, r - 1)[12]), True)[0]; it = []; i = 0
        for g in range(6):
            for f in a['tails'][g]: it.append((a['verts'][i], g, f)); i += 1
        it += [(v, 6, None) for v in a['verts'][i:]]
        return list(a['g1']), list(a['g2']), it
    N, dep = colour_list(T, r); it = []; i = 0
    for g in range(2):
        for f in dep[g]: it.append((N['verts'][i], g, f)); i += 1
    it += [(v, 2, None) for v in N['verts'][i:]]
    return list(N['g1']), list(N['g2']), it

def _set_slot(f, s): return (f & ~0xff) | 2 * (s + 1)

class Lost(Exception):
    """Value not found during emission (flow, tag, row, kind, states)."""
    def __init__(self, kind, tag, r, how, pre, cache, post=None, lst=None):
        super().__init__(f'{kind}: row {r} ({how}): value {tag} lost')
        self.kind, self.tag, self.r, self.how, self.pre, self.cache, self.post, self.lst = kind, tag, r, how, pre, cache, post, lst

def _find(state, t, k):
    if 0 <= k < 128 and state[k] == t: return k
    return next((i for i in range(128) if state[i] == t), None)

def ir_build(T):
    """Rows of T by provenance: each borrow, buffer weld and polygon corner names the value it
    reads (tag from pos_flow / colour_flow) and the original cell, preferred at emission.
    ir[r] = dict(pos, col, raw, polys); pos / col: dict(g1 [(tag, cell)], g2 [(entry, expected
    tag)], own [dict(v, g, f, id, ...)]); raw: reads of a row with poses; polys: per family
    [(record, [(tag, cell)] positions, [(tag, cell)] colours)]."""
    pre, post, cpre, cpost, reads = pos_flow(T)
    kpre, kpost, gpre, gpost, _ = colour_flow(T)
    ir = {}
    for r in range(1, nrows(T)):
        R = ir[r] = dict(pos=None, col=None, raw=None, polys=None)
        if row(T, r - 1)[12] > 2:
            vs = SM.variants(block(T, row(T, r - 1)[12]), True)
            if len(vs) > 1:
                R['raw'] = [x[1:] for x in reads if x[0] == r and not isinstance(x[2], tuple)]
            else:
                g1, g2, it = _items(T, r, 'pos'); s0 = len(g1) + len(g2); c = dict(cpre[r]); own = []
                for i, (v, g, f) in enumerate(it):
                    d = dict(v=v, g=g, f=f, id=_own(r, s0 + i))
                    if g == 0: d['exp'] = c.get(f & 0xff, ('PC', f & 0xff)); c[f & 0xff] = d['id']
                    elif g == 1: d['exp'] = cpre[r].get(f & 0xff, ('PC', f & 0xff))
                    elif g == 2: d['src'] = (pre[r][(f & 0xff) // 2 - 1], (f & 0xff) // 2 - 1)
                    elif g == 4: d['slot'] = (f & 0xff) // 2 - 1
                    own.append(d)
                R['pos'] = dict(g1=[(pre[r][b // 2 - 1], b // 2 - 1) for b in g1],
                                g2=[(e, cpre[r].get(e, ('PC', e))) for e in g2], own=own)
        if row(T, r)[0] > 2:
            g1, g2, it = _items(T, r, 'col'); s0 = len(g1) + len(g2)
            own = [dict(v=v, g=g, f=f, id=('K', r, s0 + i), slot=(f & 0xff) // 2 - 1 if g == 1 else None)
                   for i, (v, g, f) in enumerate(it)]
            R['col'] = dict(g1=[(kpre[r][b // 2 - 1], b // 2 - 1) for b in g1],
                            g2=[(e, gpre[r].get(e, ('PG', e))) for e in g2], own=own)
        if row(T, r)[1] > 2:
            R['polys'] = []
            for fam, fl in enumerate(parse_b(block(T, row(T, r)[1]))):
                out = []
                for p in fl:
                    ws = struct.unpack_from(f'<{len(p) // 4}I', p)
                    out.append((p, [(post[r][s], s) for s in prim_verts(fam, p)],
                                [(kpost[r][f // 4 - 1], f // 4 - 1) for f in colour_fields(fam, ws)]))
                R['polys'].append(out)
    return ir

def _value(kind, d):
    """Tag of the value own vertex d stores (buffer or cache), or None."""
    if kind == 'pos':
        if d['g'] in (3, 4): w = (d['f'] >> 8) & 0x1f; return d['id'] if w == 16 else ('D', d['id'], w)
        return d['id'] if d['g'] == 0 else None
    return d['id'] if d['g'] in (0, 1) else None

def emit(T, ir, rows_new=None):
    """Replays the rows in TTT1 order, placing each read where its value is; returns
    {(row, word): bytes} of the changed blocks, or raises Lost. Checks the cache reads."""
    sc = [('P', k) for k in range(128)]; ca = {}; ks = [('PK', k) for k in range(128)]; kg = {}
    out = {}
    for r in range(1, nrows(T)):
        R = ir[r]; pre, c0 = list(sc), dict(ca); n = 0; lst = []
        if R['raw'] is not None:
            o = row(T, r - 1)[12]
            vs = [dict(a, g1=list(a['g1']), tails=[list(g) for g in a['tails']]) for a in SM.variants(block(T, o), True)]
            for vi, kind, j, s, t in R['raw']:
                if kind in ('g1', 2):
                    ns = _find(pre, t, s)
                    if ns is None: raise Lost('pos', t, r, 'raw', pre, c0)
                    if kind == 'g1': vs[vi]['g1'][j] = 2 * (ns + 1)
                    else: vs[vi]['tails'][2][j] = _set_slot(vs[vi]['tails'][2][j], ns)
                elif c0.get(s, ('PC', s)) != t: raise Lost('pos', t, r, 'cache', pre, c0)
            out[(r - 1, 12)] = b''.join(list_bytes(a) for a in vs)
            n = max(list_len(a) for a in vs)
            for k in range(n): sc[k] = ('V', r)
            for a in vs:
                for f in a['tails'][4]: sc[(f & 0xff) // 2 - 1] = ('V', r)
                for gi in (0, 3):
                    for f in a['tails'][gi]: ca[f & 0xff] = ('V', r)
            n = min(list_len(a) for a in vs)
        elif R['pos']:
            P = R['pos']; g1 = []
            for t, s in P['g1']:
                ns = _find(pre, t, s)
                if ns is None: raise Lost('pos', t, r, 'g1', pre, c0)
                g1.append(2 * (ns + 1))
            for e, t in P['g2']:
                if c0.get(e, ('PC', e)) != t: raise Lost('pos', t, r, 'cache', pre, c0)
            own = sorted(P['own'], key=lambda d: d['g']); c = dict(c0); fields = []
            for d in own:
                g, f = d['g'], d['f']
                if g == 0:
                    if c.get(f & 0xff, ('PC', f & 0xff)) != d['exp']: raise Lost('pos', d['exp'], r, 'cache', pre, c0)
                    c[f & 0xff] = d['id']
                elif g == 1:
                    if c0.get(f & 0xff, ('PC', f & 0xff)) != d['exp']: raise Lost('pos', d['exp'], r, 'cache', pre, c0)
                elif g == 2:                     # the PS1 stores the whole list before the welds: the
                    t_, s_ = d['src']            # value read must lie beyond it (engine_rules)
                    nl = len(g1) + len(P['g2']) + len(own)
                    # the cell of a marked store keeps its half (see below): a weld reads it
                    # as before (convert_positions knows it is a half: 8/8 weld)
                    ok = lambda x: x[0] == 'Hd' and x[1] == t_
                    ns = next((i for i in [s_] * (s_ >= nl) + list(range(nl, 128)) if pre[i] == t_), None)
                    if ns is None: ns = s_ if s_ >= nl and ok(pre[s_]) else next((i for i in range(nl, 128) if ok(pre[i])), None)
                    if ns is None: raise Lost('pos', t_, r, 't2', pre, c0)
                    f = _set_slot(f, ns)
                elif g == 3: c[f & 0xff] = _value('pos', d)
                elif g == 4: f = _set_slot(f, d['slot'])
                fields.append(f)
            lst = [pre[b // 2 - 1] for b in g1] + [c0.get(e, ('PC', e)) for e, _ in P['g2']] + [d['id'] for d in own]
            n = len(lst)
            if n > LIST_TOP['pos']: raise ValueError(f'row {r}: list of {n} vertices')
            sc[:n] = lst
            # PS1 rule (0x80036CAC), not TTT1: after the list, the groups run in order and in
            # place; a marked store (weight < 16, groups 3 and 4) leaves only the half in its own
            # cell, and a copy (group 4) copies the cell as it is at that moment (an earlier copy
            # may have covered it). Read as whole, that half pulled spikes towards the top-left
            # corner of the screen (Eddy 87 / 17, rows 3 / 5 merged).
            s0 = len(g1) + len(P['g2'])
            for i, d in enumerate(own):
                if d['g'] not in (3, 4): continue
                s = s0 + i
                w = (d['f'] >> 8) & 0x1f
                if w < 16: sc[s] = ('Hd', d['id'], w) if sc[s] == d['id'] else ('H', r, s)
                if d['g'] == 4: sc[d['slot']] = _value('pos', d) if sc[s][0] == 'Hd' else sc[s]
            ca = c
            out[(r - 1, 12)] = list_bytes(dict(g1=g1, g2=[e for e, _ in P['g2']], verts=[d['v'] for d in own],
                                              tails=[[f for d, f in zip(own, fields) if d['g'] == k] for k in range(6)]))
        kpre_, g0 = list(ks), dict(kg); klst = []
        if R['col']:
            K = R['col']; g1 = []
            for t, s in K['g1']:
                ns = _find(kpre_, t, s)
                if ns is None: raise Lost('col', t, r, 'g1', kpre_, g0)
                g1.append(2 * (ns + 1))
            for e, t in K['g2']:
                if g0.get(e, ('PG', e)) != t: raise Lost('col', t, r, 'cache', kpre_, g0)
            own = sorted(K['own'], key=lambda d: d['g'])
            klst = [kpre_[b // 2 - 1] for b in g1] + [g0.get(e, ('PG', e)) for e, _ in K['g2']] + [d['id'] for d in own]
            if len(klst) > LIST_TOP['col']: raise ValueError(f'row {r}: {len(klst)} colours')
            ks[:len(klst)] = klst
            for d in own:
                if d['g'] == 0: kg[d['f'] & 0xff] = d['id']
                elif d['g'] == 1: ks[d['slot']] = d['id']
            dep = [[d['f'] for d in own if d['g'] == 0], [2 * (d['slot'] + 1) for d in own if d['g'] == 1]]
            out[(r, 0)] = colour_bytes(dict(g1=g1, g2=[e for e, _ in K['g2']], verts=[d['v'] for d in own]), dep)
        if R['polys'] is not None:
            b = b''
            for fam, fl in enumerate(R['polys']):
                b += struct.pack('<I', len(fl))
                for p, cs, cc in fl:
                    sl = {}
                    for (t, s), s_old in zip(cs, prim_verts(fam, p)):
                        ns = _find(sc, t, s)
                        if ns is None: raise Lost('pos', t, r, 'poly', pre, c0, sc, lst)
                        sl[s_old] = ns
                    co = {}
                    ws = struct.unpack_from(f'<{len(p) // 4}I', p)
                    for (t, s), f in zip(cc, colour_fields(fam, ws)):
                        ns = _find(ks, t, s)
                        if ns is None: raise Lost('col', t, r, 'poly', kpre_, g0, ks, klst)
                        co[f // 4 - 1] = ns
                    b += remap_polygon(fam, p, sl, co)
            out[(r, 1)] = b
    return out

def _fresh(ir, kind):
    used = set()
    for R in ir.values():
        X = R[kind]
        if X:
            used |= {e for e, _ in X['g2']} | {d['f'] & 0xff for d in X['own'] if d['f'] is not None and d['g'] in ((0, 1, 3) if kind == 'pos' else (0,))}
    if kind == 'pos':
        for R in ir.values():
            for vi, k, j, s, t in R['raw'] or []:
                if k in ('g2', 0, 1): used.add(s)
    return next(e for e in range(254, 1, -2) if e not in used and e not in (0,))

def _to_cache(ir, kind, t, T=None):
    """Value t no longer goes through the buffer: its store (or the vertex that carries it) writes
    it into the cache, and its readers read it there (cache borrow, cache weld). ValueError if impossible."""
    base = t[1] if t[0] == 'D' else t
    hit = [(r, d) for r, R in ir.items() if R[kind] for d in R[kind]['own'] if d['id'] == base]
    if not hit: raise ValueError(f'{kind}: value {t} without a vertex')
    r0, d = hit[0]
    if _value(kind, d) == t and (kind == 'pos' and d['g'] in (0, 3) or kind == 'col' and d['g'] == 0):
        e = d['f'] & 0xff
    elif kind == 'pos' and ((d['g'] == 4 and _value(kind, d) == t) or (d['g'] in (5, 6) and t == base)):
        e = _fresh(ir, 'pos'); w = (d['f'] >> 8) & 0x1f if d['g'] == 4 else 16
        d['g'], d['f'] = 3, (w << 8) | e; d.pop('slot', None)
    elif kind == 'col' and d['g'] in (1, 2) and t == base:
        e = _fresh(ir, 'col'); d['g'], d['f'], d['slot'] = 0, e, None
    else: raise ValueError(f'{kind}: value {t} welded, not stored')
    for r, R in ir.items():
        X = R[kind]
        if R['raw'] and kind == 'pos' and any(tt == t for _, k, _, _, tt in R['raw'] if k in ('g1', 2)):
            raise ValueError(f'row with poses {r} reads {t}')
        if not X: continue
        if any(tt == t for tt, _ in X['g1']):
            X['g1'] = [(tt, s) for tt, s in X['g1'] if tt != t]; X['g2'].append((e, t))
        if kind == 'pos':
            for o in X['own']:
                if o['g'] == 2 and o['src'][0] == t:
                    o['g'], o['f'], o['exp'] = 1, (o['f'] & ~0xff) | e, t; o.pop('src')
    return e

def _reroute(ir, kind, t):
    """Value t, overwritten in its cache entry before being read, goes through a new entry: its
    store (group 4 of the positions, global reference of the colours) and its readers change entry."""
    hit = [d for R in ir.values() if R[kind] for d in R[kind]['own']
           if _value(kind, d) == t and d['g'] == (3 if kind == 'pos' else 0)]
    if not hit: raise ValueError(f'{kind}: cache entry of {t} overwritten, no store to move')
    d = hit[0]; old = d['f'] & 0xff; e = _fresh(ir, kind); d['f'] = (d['f'] & ~0xff) | e
    for R in ir.values():
        X = R[kind]
        if R['raw'] and kind == 'pos' and any(tt == t for _, k, _, _, tt in R['raw'] if k in ('g2', 0, 1)):
            raise ValueError(f'row with poses: reads {t} from the cache')
        if not X: continue
        X['g2'] = [(e if (ee, tt) == (old, t) else ee, tt) for ee, tt in X['g2']]
        for o in X['own']:
            if kind == 'pos' and o['g'] in (0, 1) and o.get('exp') == t and o['f'] & 0xff == old:
                if o['g'] == 0: raise ValueError(f'{kind}: {t} read again and rewritten in the cache (group 1)')
                o['f'] = (o['f'] & ~0xff) | e

def _split(ir, t):
    """Whole value t is that of a marked store: on the PS1 its cell keeps only half of it (emit).
    A plain vertex with the same coordinates, added at the end of its row, carries the whole value;
    the readers of t read it. Returns False if t is not such a store (or is already split)."""
    hit = [R['pos'] for R in ir.values() if R['pos'] for d in R['pos']['own']
           if d['id'] == t and d['g'] in (3, 4) and (d['f'] >> 8) & 0x1f < 16]
    new = ('S', t)
    if not hit or any(o['id'] == new for o in hit[0]['own']): return False
    X = hit[0]; d = next(o for o in X['own'] if o['id'] == t)
    X['own'].append(dict(v=d['v'], g=6, f=None, id=new))
    rn = lambda x: new if x == t else x
    for R in ir.values():
        if R['raw'] and any(tt == t for *_, tt in R['raw']): raise ValueError(f'row with poses reads {t}')
        if R['pos']:
            R['pos']['g1'] = [(rn(tt), s) for tt, s in R['pos']['g1']]
            for o in R['pos']['own']:
                if 'src' in o: o['src'] = (rn(o['src'][0]), o['src'][1])
        if R['polys']:
            R['polys'] = [[(p, [(rn(tt), s) for tt, s in cs], cc) for p, cs, cc in fl] for fl in R['polys']]
    return True

def _fix(ir, L):
    """One fix for loss L, or ValueError."""
    if L.kind == 'pos' and L.how != 'cache' and _split(ir, L.tag): return
    if L.how == 'cache': return _reroute(ir, L.kind, L.tag)
    X = ir[L.r][L.kind]
    cache_has = next((e for e, v in L.cache.items() if v == L.tag), None)
    if L.how == 'poly' and X:
        if L.tag in L.pre: X['g1'].append((L.tag, L.pre.index(L.tag))); return
        if cache_has is not None: X['g2'].append((cache_has, L.tag)); return
        if L.tag in L.lst:                       # list value overwritten by a store of the row
            p = L.lst.index(L.tag)
            d = next((d for d in X['own'] if d.get('slot') == p and d['g'] == DEP_GROUP[L.kind]), None)
            if d is not None: _to_cache(ir, L.kind, _value(L.kind, d)); return
    if L.how in ('g1', 't2') and cache_has is not None and X:
        if L.how == 'g1':
            X['g1'] = [(tt, s) for tt, s in X['g1'] if tt != L.tag]; X['g2'].append((cache_has, L.tag)); return
        for o in X['own']:
            if o['g'] == 2 and o['src'][0] == L.tag:
                o['g'], o['f'], o['exp'] = 1, (o['f'] & ~0xff) | cache_has, L.tag; o.pop('src')
        return
    _to_cache(ir, L.kind, L.tag)

def ir_merge(T, ir, A, B):
    """Row A of ir = A then B (same bone): A's borrows, A's then B's cache (except A's values),
    vertices group by group, polygons appended; B's buffer borrows disappear (its polygons read
    the values where they are). Row B empty."""
    _, _, cpre, _, _ = pos_flow(T); _, _, gpre, _, _ = colour_flow(T)
    RA, RB = ir[A], ir[B]
    for kind, cp, P in (('pos', cpre, 'PC'), ('col', gpre, 'PG')):
        XA, XB = RA[kind], RB[kind]
        mine = {_value(kind, d) for d in XA['own']} - {None}
        g2 = list(XA['g2'])
        for e, t in XB['g2']:
            if t == cp[A].get(e, (P, e)): g2.append((e, t))
            elif t not in mine: raise ValueError(f'{kind}: row {B}: cache {e}: partial store of A')
        RA[kind] = dict(g1=list(XA['g1']), g2=g2, own=[dict(d) for d in XA['own']] + [dict(d) for d in XB['own']])
    RA['polys'] = [a + b for a, b in zip(RA['polys'], RB['polys'])]
    ir[B] = dict(pos=None, col=None, raw=None, polys=None)

def merge_rows(T, A, B):
    """TTT1 model where piece B is merged into piece A (see MERGED), or ValueError."""
    wa, wb = row(T, A), row(T, B)
    if wa[3:10] != wb[3:10] or any(wa[3:6]) or any(wa[7:10]): raise ValueError('not the same bone')
    for r in (A, B):
        if not (row(T, r)[10] and row(T, r)[1] > 2 and row(T, r)[2] > 2 and row(T, r)[0] > 2):
            raise ValueError(f'row {r} without a mesh')
        if row(T, r - 1)[12] <= 2 or row(T, r - 1)[13] > 2: raise ValueError(f'row {r}: list missing or with poses')
        if len(SM.variants(block(T, row(T, r - 1)[12]), True)) > 1: raise ValueError('variants')
    pre, post, cpre, cpost, _ = pos_flow(T)
    LA, LB = (SM.variants(block(T, row(T, r - 1)[12]), True)[0] for r in (A, B))
    # Reads of B that would see the state before A once merged: rejected if A changed the value
    wA0 = {f & 0xff for f in LA['tails'][0]}; wA3 = {f & 0xff for f in LA['tails'][3]}
    if {f & 0xff for f in LB['tails'][0]} & wA3: raise ValueError('cache: store of A read again or covered by B (group 1)')
    if {f & 0xff for f in LB['tails'][1]} & (wA0 | wA3): raise ValueError('cache: weld of B on a value of A')
    if any(post[A][(f & 0xff) // 2 - 1] != pre[A][(f & 0xff) // 2 - 1] for f in LB['tails'][2]):
        raise ValueError('buffer: weld of B on a value of A')
    ir = ir_build(T); ir_merge(T, ir, A, B)
    tex = parse_c_ttt1(block(T, row(T, A)[2])) + parse_c_ttt1(block(T, row(T, B)[2]))
    return _assemble(T, ir, B, [A], {(A, 2): texture_bytes(sorted(tex, key=lambda x: x[0]))}, {})

def _solve(T, ir):
    seen = {}
    while True:
        try: return emit(T, ir)
        except Lost as L:
            key = (L.kind, L.tag, L.r, L.how); seen[key] = seen.get(key, 0) + 1
            if seen[key] > 30 or sum(seen.values()) > 3000: raise ValueError(str(L))
            _fix(ir, L)

def route_stale(T, stale):
    """Model T where each stale value read from the buffer (stale_buffer_reads) goes through the
    cache: its store (group 4 copy) becomes a cache store (PS1 group 4, same weight), its g1
    borrows cache borrows, its buffer welds cache welds (_to_cache). The cache, allocated by
    live range in draw order (plan_cache), keeps it until the reader. ValueError if a value
    cannot go through it."""
    pre = pos_flow(T)[0]
    ir = ir_build(T)
    for t in dict.fromkeys(pre[r][k] for r, _, k, _, _ in stale):
        _to_cache(ir, 'pos', t)
    out = _solve(T, ir)
    new, added = {}, {}
    for (r, k), b in out.items():
        o = row(T, r)[k]
        if o <= 2: added[(r, k)] = b; continue
        ob = block(T, o)
        if ob[:len(b)] == b and not ob[len(b):].strip(b'\0'): continue
        new[o] = b + ob[len(b):] if k == 12 and ir[r + 1]['raw'] is not None else b
    return rebuild(T, new, added, {})

def _assemble(T, ir, B, rebuilt, added, words):
    """Final model: emitted blocks (those of the `rebuilt` rows, and of the rows without a block,
    added), row B empty."""
    out = _solve(T, ir)
    mine = {(r - 1, 12) for r in rebuilt + [B]} | {(r, k) for r in rebuilt + [B] for k in (0, 1, 2)}
    old = {row(T, r)[k] for r, k in mine}
    keep = {row(T, r)[k] for r in range(nrows(T)) for k in (0, 1, 2, 12, 13) if (r, k) not in mine}
    keep |= {v[1] for v in words.values() if isinstance(v, tuple)}
    new = {o: b'' for o in old - keep if o > 2}
    for (r, k), b in out.items():
        o = row(T, r)[k]
        if (r, k) in mine or o <= 2: added[(r, k)] = b; continue
        ob = block(T, o)
        if ob[:len(b)] == b and not ob[len(b):].strip(b'\0'): continue
        new[o] = b + ob[len(b):] if k == 12 and ir[r + 1]['raw'] is not None else b
    words = {(B - 1, 12): 0, (B, 0): 0, (B, 1): 0, (B, 2): 0, (B, 10): 0, (B, 11): 0,
             **{(B, k): v for k, v in zip(range(3, 10), (0, 0, 0, -1, 0, 0, 0))}, **words}
    return rebuild(T, new, added, words)

# If the merged list exceeds the buffer (Gun Jack, Lei: 111 to 121 cells), B keeps its list but is
# drawn in a free accessory slot D (24..29), attached to A's part with no offset or rotation (same
# bone), after the head. Its vertices that other rows read (outputs) are still computed at their
# original place in the order: they move into the list of a host row on the same bone drawn before
# B (A, otherwise row 1). These vertices must be raw (no weld). Its borrows and polygons find their
# values as for the merge (cache if needed).
MOVED = {}          # moved TTT1 row -> accessory slot (last convert)

def move_row(T, B, host):
    """TTT1 model where piece B is drawn in an accessory slot (see MOVED), or ValueError."""
    if row(T, host)[3:10] != row(T, B)[3:10] or any(row(T, B)[3:6]) or any(row(T, B)[7:10]):
        raise ValueError('not the same bone')
    for r in {host, B}:
        if row(T, r - 1)[12] <= 2 or row(T, r - 1)[13] > 2 or len(SM.variants(block(T, row(T, r - 1)[12]), True)) > 1:
            raise ValueError(f'row {r}: list missing or with poses')
    if not (row(T, B)[10] and row(T, B)[1] > 2 and row(T, B)[2] > 2 and row(T, B)[0] > 2): raise ValueError(f'row {B} without a mesh')
    D = next((d for d in range(24, nrows(T)) if not row(T, d)[10] and all(row(T, d)[k] <= 2 for k in (0, 1, 2))
              and row(T, d - 1)[12] <= 2 and row(T, d - 1)[13] <= 2), None)
    if D is None: raise ValueError('no free accessory slot')
    read = {k: {x[5] for x in f(T)[4] if x[0] != B} for k, f in (('pos', pos_flow), ('col', colour_flow))}
    ir = ir_build(T); RB = ir[B]; RH = ir[host]; moved = 0
    for kind in KINDS:
        outs = [d for d in RB[kind]['own'] if d['id'] in read[kind] or _value(kind, d) in read[kind]]
        if kind == 'pos' and any(d['g'] in (0, 1, 2) for d in outs): raise ValueError('output of B welded')
        RB[kind]['own'] = [d for d in RB[kind]['own'] if d not in outs]
        RH[kind]['own'] = RH[kind]['own'] + [dict(d) for d in outs]; moved += len(outs)
    ir[D] = dict(RB); ir[B] = dict(pos=None, col=None, raw=None, polys=None)
    part = 1 if B <= 3 else 2                         # chest (rows 1..3) or pelvis (4..6)
    words = {(D, 2): ('bloc', row(T, B)[2]), (D, 10): row(T, B)[10], (D, 11): row(T, B)[11],
             **{(D, k): v for k, v in zip(range(3, 10), (0, 0, 0, part, 0, 0, 0))}}
    out = _assemble(T, ir, B, [], {}, words)
    MOVED[B] = D
    return out

def merge_extra_meshes(T):
    """Merges the third meshes of the chest and the pelvis (merge_rows) while row 3 or 5 carries
    a mesh with no PS1 slot. Models without these rows do not change."""
    MERGED.clear(); MOVED.clear()
    mesh = lambda t: row(T, t)[10] and row(T, t)[1] > 2
    # (lost row, second mesh that keeps its slot, tries: merge (A, B) or move (B, host))
    for lost, second, tries in ((3, 2, (('merge', 2, 3), ('place', 3, 2), ('place', 3, 1))),
                                (5, 6, (('merge', 5, 6), ('merge', 4, 5), ('place', 5, 4)))):
        if not (mesh(lost) and mesh(second)): continue      # without a second mesh, 5 takes its slot
        why = []
        for how, x, y in tries:
            try:
                if how == 'merge': T2 = merge_rows(T, x, y); MERGED[y] = x
                else: T2 = move_row(T, x, y)
            except (ValueError, StopIteration, KeyError) as e:
                why.append(f'{how} {x} {y}: {e}'); continue
            T = T2; break
        else: print(f'row {lost} without a slot: ' + '; '.join(why))
    return T

def convert(src, keep=(), double_sided=True, swing=()):
    """Tries the candidate placements in order; the first that converts wins. keep: TTT1
    accessory rows that the arcade swings with a bound (mode 1 of its solver,
    tools/ttt1/accessories.py keep_rows); when a piece must be baked (more pieces than parts
    18..21), another one is, and not onto them, if a placement converts (Heihachi LK / RK: his
    right panel, bounded by the right thigh, followed the left panel and went into the thigh;
    F32). Without keep, the usual placements. With EXACT_WELDS, the free-weight welds are first
    made exact (exact_welds). With HALF_WELDS, the placement is converted twice: dry run (lost
    welds, COPIED), then on the model with half welds (half_welds); the dry-run conversion stays
    if the second fails. More pieces than PS1 slots: some are folded first (fold_accessories).
    double_sided=False: no double-sided face (double_sided); Unknown's wolf, whose rows 3..10 are
    the pelvis and the thighs of a torso the engine draws in the order of its lists: its back
    faces showed in front of the belly (B157). swing: TTT1 accessory rows the arcade swings
    (tools/ttt1/accessories.py swing_rows); one that must go to row 25 / 26 keeps its own bone
    there (OWN, B199) instead of being baked into its host's."""
    global KEEP, DOUBLE_ROWS, SWING
    DOUBLE_ROWS = LEG_ROWS if double_sided else ()
    errors = []; HALF_DONE.clear(); HALF_SKIPPED.clear(); KEEP = frozenset(keep); SWING = frozenset(swing)
    src = fold_accessories(merge_extra_meshes(src))
    # Stale buffer reads (stale_buffer_reads, B153). Three passes, each only if the previous ones
    # give nothing: 'clean', the placements without any (the pre-B153 choice when there was one:
    # nothing changes for them); 'routed', those whose stale values go through the cache
    # (route_stale; Anna Punch / Kick, a single possible placement); 'any', all of them, as is,
    # as before B153.
    for mode in ('clean', 'routed', 'any'):
        for s2t, second, hosts in layouts(src):
            set_layout(s2t, second, hosts)
            EXACT_DONE.clear(); EXACT_CACHE.clear(); T = exact_welds(src, TORDER) if EXACT_WELDS else src
            stale = stale_buffer_reads(T) if mode != 'any' else []
            if stale and mode == 'clean': continue
            if stale:
                try:
                    T = route_stale(T, stale); left = stale_buffer_reads(T)
                except ValueError as e:
                    left = [str(e)]
                if left:
                    errors.append(f'{sorted(s2t.items())[21:]}: stale buffer {left[:4]}'); continue
            elif mode == 'routed': continue                 # already tried in the first pass
            def redo(skip, routed=bool(stale)):      # B176: cache welds left at 8/8
                T2 = exact_welds(src, TORDER, skip)
                return route_stale(T2, stale_buffer_reads(T2)) if routed else T2
            out = _convert_placed(T, s2t, errors, redo if EXACT_WELDS else None)
            if out is not None: return out
    raise ValueError('no placement converts:\n' + '\n'.join(errors))

def _convert_placed(T, s2t, errors, redo=None):
    """Conversion of the current placement (set_layout); None if it does not convert. redo(skip):
    the model redone without the cache welds `skip` made exact (B176)."""
    try:
        out = convert_layout(T)
        # A cache weld made exact that the conversion turns into a copy (value read whole on the
        # PS1: Ganryu, his apron) would copy the scaled vertex: it stays 8/8 (B176).
        skip = set()
        while redo is not None:
            lost = ({(r, 1, j) for r, gi, j, _ in COPIED if gi == 1} | {(r, 1, j) for r, j in DROPPED}) & set(EXACT_CACHE)
            if not lost: break
            skip |= lost
            EXACT_DONE.clear(); EXACT_CACHE.clear(); T = redo(frozenset(skip))
            out = convert_layout(T)
    except ValueError as e:
        errors.append(f'{sorted(s2t.items())[21:]}: {e}'); return None
    if HALF_WELDS:
        dropped = len(DROPPED); T2 = half_welds(T, TORDER)
        if T2 is not T:
            try:
                out2 = convert_layout(T2)
                if len(DROPPED) <= dropped: return out2
                e = 'cache full, smoothing welds removed'
            except ValueError as err: e = err
            print(f'half welds abandoned ({e})')
            HALF_SKIPPED.extend(('conversion', r, w) for _, r, _, w in HALF_DONE)
            HALF_DONE.clear(); out = convert_layout(T)
    return out

HAND_ROWS = (13, 17)      # PS1 rows of the two hands (the engine's 0x80034844 callers)
REGULAR_POSES = 17        # TTT1's open -> fist progression; some characters have more poses after it


def hand_steps(ents, n):
    """Hand pose table. The PS1 engine only uses indices 0..3 (open, two half poses,
    closed fist; 4 and above = special poses, pose 0 for Jin). TTT1 stores 17 poses in a
    regular open -> fist progression: copied as is, index 3 was only a quarter of the way
    to closed and the hands stayed open. The first four indices therefore take poses 0,
    1/3, 2/3 and 16 (0, 5, 11, 16); the next ones pose 0, like the natives. The vertex
    lists do not change. Baek, Lee and Ganryu have an 18th pose, Armor King an 18th and a
    19th: separate poses after the progression, the last one more open than pose 0 (flat
    hand). The fist is therefore pose 16, not the last one.
    A long table is kept as it is: one already laid out as the engine reads it, entries 0..3 the four
    levels, 4..9 the native special poses (the open hand of level 0), and from 10 on the poses a moveset
    asks for by their index (a model built with one list per pose). No TTT1 table has
    that shape: its entries 4..9 are steps of the closing, each its own list."""
    if n < 8 or long_table(ents): return ents
    steps = [round(i * (min(n, REGULAR_POSES) - 1) / 3) for i in range(4)]
    return [ents[s] for s in steps] + [ents[0]] * (len(ents) - 4)


def long_table(ents):
    return len(ents) > 10 and all(x == ents[0] for x in ents[4:10]) and any(x != ents[0] for x in ents[10:])


def hand_poses(e, n):
    """The number of poses of the progression at the head of the table: up to the last entry that
    differs from pose 0. TTT1 Jin: 17, as many as lists. A model that stores one list in two (9) keeps
    the table of 17 poses: counting the lists would make the fist (index 3) the list of pose 8, half
    closed."""
    return max(n, 1 + max((k for k in range(len(e)) if e[k] != e[0]), default=0))


def convert_layout(src):
    T = src; ALLOC.clear(); G2_READS.clear(); DROPPED.clear(); SLOTMAP.clear()
    HALF['c'].clear(); HALF['s'].clear(); HALF['moved'] = 0; WELDS.clear(); COPIED.clear()
    times = plan_cache(T, TORDER)
    blocks = bytearray(); rows = {}; relocs = [16]
    def put(b):
        off = HDR + len(blocks); blocks.extend(pad4(b)); return off
    # position blocks: one entry per TTT1 row that carries them (with its variants)
    pos_off = {}
    for t in [rd - 1 for rd in TORDER]:                  # DRAW order: half / whole state
        w = row(T, t)
        if w[12] <= 2: continue
        if t + 1 not in times: continue
        vs = rewired(T, t + 1)
        if t + 1 in [S2T[r] for r in BAKED]:
            sb = next(r for r in BAKED if S2T[r] == t + 1)
            vs = [bake(T, t + 1, a, HOSTROW.get(sb)) for a in vs]
        CUR_T[0] = times[t + 1]
        rd = t + 1; od = TORDER
        prev_rd = natural_prev(rd)                          # the list its borrows point to
        snap = (dict(HALF['c']), dict(HALF['s']))
        pos_off[t] = [put(convert_positions(a, rd, prev_rd, half=(dict(snap[0]), dict(snap[1])))) for a in vs]
        convert_positions(vs[0], rd, prev_rd, track=True)       # half / whole state after the row
    partners, t2s = weld_partners(T), {t: s for s, t in S2T.items()}
    for s in range(NROWS):
        t = S2T[s]; w = list(row(T, t)); new = [0] * 14
        new[3:12] = w[3:12]
        if s >= 21 and w[6] >= 0: new[6] = ps1_part(T, w[6], S2T, SECOND)   # parent in PS1 parts
        if s >= 21 and t in head_extra_rows(T): new[3:10] = [0, 0, 0, 17, 0, 0, 0]  # bone = the head
        if s in BAKED:
            new[3:6] = [0, 0, 0]; new[7:10] = [0, 0, 0]   # bone baked into the vertices
            new[6] = next(q for q, r in SECOND.items() if r == s)   # host part (word 6, read by the runtime)
        if s in OWN:                                       # B199: its own offset, rest and bone 22 / 23
            OWN_PARENT[s - 3] = PART_BONE[ps1_part(T, w[6], S2T, SECOND)]
            new[6] = next(q for q, r in SECOND.items() if r == s)   # host part: drawn right after it
        if w[0] > 2: new[0] = put(block(T, w[0]))          # normals: copied
        prims = double_sided(block(T, w[1]), leg_welds(T, t, s, WELDS.get(t, set()), partners, t2s)) \
            if s in DOUBLE_ROWS and w[1] > 2 else block(T, w[1]) if w[1] > 2 else b''
        if w[1] > 2: new[1] = put(remap_prims(prims, SLOTMAP.get(t, {})))
        if w[2] > 2: new[2] = put(convert_texture(block(T, w[2])))
        nxt = S2T.get(s + 1)
        src_t = (nxt - 1) if nxt is not None else t
        if src_t in pos_off: new[12] = pos_off[src_t][0]
        elif row(T, src_t)[12] == 2: new[12] = 2
        tab = row(T, src_t)[13]                              # the table goes with the positions it selects
        if tab > 2 and src_t in pos_off:                     # pose table (hands, wings)
            e = struct.unpack_from(f'<{len(block(T, tab)) // 4}I', block(T, tab))
            olds = [x for x in SM.variants(block(T, row(T, src_t)[12]), True)]
            # TTT1 offsets of the variants -> converted offsets
            p = row(T, src_t)[12]; starts = []
            for a in olds:
                starts.append(p)
                q = a['used']
                for bits, vals in zip((16, 16, 16, 16, 16, 8), a['tails']):
                    per = {16: 2, 8: 4}[bits]; q += 4 + 4 * ((len(vals) + per - 1) // per)
                p += q
            remap = dict(zip(starts, pos_off[src_t]))
            ents = [remap.get(x, pos_off[src_t][0]) for x in e]
            if s in HAND_ROWS: ents = hand_steps(ents, hand_poses(e, len(olds)))     # not the wings
            new[13] = put(b''.join(struct.pack('<I', x) for x in ents))
            relocs += [new[13] + 4 * i for i in range(len(e))]
        rows[s] = new
        relocs += [24 + s * 56 + 4 * k for k in (0, 1, 2, 12, 13) if new[k] > 2]
    hdr = struct.pack('<6I', NROWS, struct.unpack_from('<I', T, 4)[0], 0x4B4D4433, 0, HDR - 8, 0)
    body = b''.join(struct.pack('<14I', *[x & 0xffffffff for x in rows[s]]) for s in range(NROWS))
    return hdr + body + bytes(blocks), sorted(relocs)

if __name__ == '__main__':
    src = load(sys.argv[1])
    if len(sys.argv) > 5:                                    # textures: packing before the UVs
        tex = open(sys.argv[4], 'rb').read()
        # face images (x,y,w,h;...) the game copies onto the first: each one stays a whole image
        faces = [tuple(int(v) for v in f.split(',')) for f in sys.argv[6].split(';')] if len(sys.argv) > 6 and sys.argv[6] else []
        print('textures:', texpack.plan(tex, src, faces))
        if faces: print('face:', ';'.join('%d,%d' % p if p else 'removed' for p in (texpack.face_at(*f) for f in faces)))
    # accessory rows (24,25,...) the game swings: one put on row 25 / 26 keeps its own bone (B199), and the line `own:` names
    # the bone it hangs from (22<18: what the .acc file needs)
    out, rel = convert(src, swing=[int(r) for r in sys.argv[7].split(',')] if len(sys.argv) > 7 else ())
    if OWN: print('own:', ' '.join(f'{b}<{p}' for b, p in sorted(OWN_PARENT.items())))
    open(sys.argv[2], 'wb').write(out)
    if len(sys.argv) > 3: open(sys.argv[3], 'wb').write(struct.pack(f'<{len(rel)}I', *rel))
    if len(sys.argv) > 5:
        open(sys.argv[5], 'wb').write(texpack.repack(tex))
        print('textures repacked ->', sys.argv[5])
    print(f'{sys.argv[1]} -> {sys.argv[2]}: {len(out)} bytes, {len(rel)} relocations, {HALF["moved"]} welds turned into copies')
