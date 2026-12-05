"""Repacking of TTT1 textures into the PS1 folded costume page (128 x 128 halfwords).

The PS1 engine has a single texture page per player: 128 x 128 halfwords,
folded into 64 x 256 (x 0..63 -> y, x 64..127 -> y + 128). An image therefore
cannot straddle x = 64. TTT1 atlases often overflow (up to x = 160) and some
exceed the budget of 16,384 halfwords. plan() packs the images:

1. the costume's facial expression images (TTT1 table 0x801945D8, see faces()
   in tools/ttt1_import.py: the displayed image and its replacements) are
   neither transposed nor reduced, and stay in place if the rest fits around
   them: the runtime copies one over the other (tekken3_ttt1_face_tick(), .face file);
2. the others stay in place when they fit, otherwise they are packed into the
   free areas (transposed if needed: UVs swapped, lossless);
3. if the budget is not enough, 256-colour images drop to 16 colours (own
   palette, in a 16-colour slot no kept image uses), those that lose the least
   first. This is the only loss, and it is recorded in REPORT.
4. palettes stay within the player's rows 0..3: an atlas palette beyond them
   (Unknown's row 4, which landed on player 2's palettes) is moved to a free
   slot.
5. last resort, if none of this fits (Unknown costume 2: 18,112 halfwords with
   everything reduced): images no polygon reads are removed (facial expressions
   included: the costume keeps its base face, without .face) and the others are
   cropped to the UVs read, then step 3 runs again. Atlases that fitted do not change.

Images overlapped by the same polygon form a group, moved as one block.
"""
import struct
from PIL import Image

W, H, FOLD = 128, 128, 64
LAYOUT = None                                      # filled by plan()
REPORT = {}

def read_tims(t):
    out = []; p = 0
    while p + 8 <= len(t):
        mg, fl = struct.unpack_from('<II', t, p)
        if mg != 16: break
        p += 8; pal = None
        for ispal in ((True, False) if fl & 8 else (False,)):
            sz, x, y, w, h = struct.unpack_from('<I4H', t, p)
            data = list(struct.unpack_from(f'<{w*h}H', t, p + 12))
            if ispal: pal = (x, y, w, h, data)
            else: out.append(dict(bpp=fl & 3, x=x, y=y, w=w, h=h, pix=data, pal=pal))
            p += sz
    return out

def write_tim(bpp, x, y, w, h, pix, pal):
    fl = bpp | (8 if pal else 0)
    b = struct.pack('<II', 16, fl)
    if pal:
        px, py, pw, ph, pd = pal
        b += struct.pack('<I4H', 12 + pw * ph * 2, px, py, pw, ph) + struct.pack(f'<{len(pd)}H', *pd)
    b += struct.pack('<I4H', 12 + w * h * 2, x, y, w, h) + struct.pack(f'<{len(pix)}H', *pix)
    return b

def ppw_of(bpp): return 4 if bpp == 0 else 2

def pixels(tile):
    """colour indices, per row, in pixels."""
    ppw = ppw_of(tile['bpp']); rows = []
    for r in range(tile['h']):
        line = []
        for hw in tile['pix'][r * tile['w']:(r + 1) * tile['w']]:
            for k in range(ppw): line.append((hw >> (16 // ppw * k)) & ((1 << (16 // ppw)) - 1))
        rows.append(line)
    return rows

def pack_px(rows, bpp):
    ppw = ppw_of(bpp); bits = 16 // ppw; out = []
    for line in rows:
        line = line + [0] * (-len(line) % ppw)
        for i in range(0, len(line), ppw):
            out.append(sum(line[i + k] << (bits * k) for k in range(ppw)))
    return out

def clut_of(tile):
    px, py = tile['pal'][:2]
    return (py << 6) | (px >> 4)

# --- groups ------------------------------------------------------------------

EXTRA = []          # polygons drawn outside the model (Unknown's hilt), set by plan()

def _prims(T):
    from fmt import row, nrows, block, parse_c_ttt1
    out = list(EXTRA)
    for r in range(nrows(T)):
        w = row(T, r)
        if w[2] > 2: out += parse_c_ttt1(block(T, w[2]))
    return out

def _hit(tile, X, v, strict):
    if strict: return tile['x'] <= X < tile['x'] + tile['w'] and tile['y'] <= v < tile['y'] + tile['h']
    return tile['x'] <= X <= tile['x'] + tile['w'] and tile['y'] <= v <= tile['y'] + tile['h']

def _corner(page, u):
    mode = (page >> 7) & 3; ppw = 4 >> mode
    return mode, (page & 15) * 64 + u // ppw

def groups(tiles, T):
    """Unions of images referenced by the same polygon (same palette, same mode)."""
    parent = list(range(len(tiles)))
    def find(i):
        while parent[i] != i: parent[i] = parent[parent[i]]; i = parent[i]
        return i
    for k, mat, uv in _prims(T):
        page, clut = mat >> 16, mat & 0xffff
        hit = set()
        for u, v in uv:
            mode, X = _corner(page, u)
            cands = [i for i, t in enumerate(tiles) if t['bpp'] == mode and clut_of(t) == clut and _hit(t, X, v, True)]
            # Model palette with no image: TTT1 draws with the texture's palette
            # (Devil costume 2: same UVs as costume 1, shifted palettes).
            cands = cands or [i for i, t in enumerate(tiles) if t['bpp'] == mode and _hit(t, X, v, True)]
            hit.update(cands[:1])
        hit = sorted(hit)
        for i in hit[1:]: parent[find(i)] = find(hit[0])
    out = {}
    for i in range(len(tiles)): out.setdefault(find(i), []).append(i)
    res = []
    for members in out.values():
        ts = [tiles[i] for i in members]
        x0, y0 = min(t['x'] for t in ts), min(t['y'] for t in ts)
        x1, y1 = max(t['x'] + t['w'] for t in ts), max(t['y'] + t['h'] for t in ts)
        if sum(t['w'] * t['h'] for t in ts) != (x1 - x0) * (y1 - y0):
            raise ValueError(f'images {[(t["x"], t["y"]) for t in ts]} linked by a polygon but not rectangular')
        res.append(dict(members=members, x=x0, y=y0, w=x1 - x0, h=y1 - y0, bpp=ts[0]['bpp']))
    return res

# --- packing ----------------------------------------------------------------

class Grid:
    def __init__(self): self.rows = [0] * H
    def free(self, x, y, w, h):
        if x < 0 or y < 0 or x + w > W or y + h > H or (x < FOLD < x + w): return False
        m = ((1 << w) - 1) << x
        return all(not (self.rows[y + i] & m) for i in range(h))
    def take(self, x, y, w, h):
        m = ((1 << w) - 1) << x
        for i in range(h): self.rows[y + i] |= m

def _dims(g):
    """(width, height) in halfwords, upright then transposed if possible."""
    ppw = ppw_of(g['bpp']); out = [(g['w'], g['h'], False)]
    if g.get('face'): return out                    # copied pixel by pixel onto another one
    wpx = g['w'] * ppw
    if g['h'] % ppw == 0 and (g['h'] // ppw, wpx) != (g['w'], g['h']): out.append((g['h'] // ppw, wpx, True))
    return out

ORDERS = (lambda g: (-g['h'], -g['w']), lambda g: (-g['w'], -g['h']),
          lambda g: (-g['w'] * g['h'], -g['h']), lambda g: (-max(g['w'], g['h']), -g['w'] * g['h']))

def _place_once(gs, keep_in_place, key):
    grid = Grid(); where = {}; xs, ys = {0, FOLD}, {0}
    rest = []
    for i in sorted(range(len(gs)), key=lambda i: not gs[i].get('pinned')):
        g = gs[i]
        if (g.get('pinned') or keep_in_place) and grid.free(g['x'], g['y'], g['w'], g['h']):
            grid.take(g['x'], g['y'], g['w'], g['h']); where[i] = (g['x'], g['y'], False)
            xs.add(g['x'] + g['w']); ys.add(g['y'] + g['h'])
        elif g.get('pinned'):
            raise ValueError(f'pinned image ({g["x"]}, {g["y"]}) outside the area')
        else: rest.append(i)
    for i in sorted(rest, key=lambda i: key(gs[i])):
        # bottom-left corner: candidate positions at the edges of images already placed
        best = None
        for w, h, tr in _dims(gs[i]):
            for y in sorted(ys):
                for x in sorted(xs):
                    if grid.free(x, y, w, h) and (best is None or (y, x) < best[:2]):
                        best = (y, x, w, h, tr)
                        break
        if not best: return None
        y, x, w, h, tr = best
        grid.take(x, y, w, h); where[i] = (x, y, tr); xs.add(x + w); ys.add(y + h)
    return where

def _place_exact(gs, limit=300000):
    """Backtracking search, for tight atlases: fill the first free cell (column
    by column) with an image, or give up the free column down to the next
    obstacle, within the limit of the spare cells."""
    grid = Grid(); where = {}
    for i, g in enumerate(gs):
        if g.get('pinned'):
            if not grid.free(g['x'], g['y'], g['w'], g['h']): return None
            grid.take(g['x'], g['y'], g['w'], g['h']); where[i] = (g['x'], g['y'], False)
    left = [i for i in range(len(gs)) if i not in where]
    slack = W * H - sum(gs[i]['w'] * gs[i]['h'] for i in range(len(gs)))
    if slack < 0: return None
    nodes = [0]; full = (1 << W) - 1
    def first_free():
        # First column with a free cell (bit 0 in the AND of the rows), then
        # its first free cell: the same order as scanning column by column,
        # without testing the W x H cells one by one.
        busy = full
        for r in grid.rows: busy &= r
        cols = ~busy & full
        if not cols: return None
        x = (cols & -cols).bit_length() - 1; bit = 1 << x
        for y in range(H):
            if not grid.rows[y] & bit: return x, y
    def run_down(x, y):
        bit = 1 << x; n = 0
        while y + n < H and not grid.rows[y + n] & bit: n += 1
        return n
    def untake(x, y, w, h):
        m = ((1 << w) - 1) << x
        for k in range(h): grid.rows[y + k] &= ~m
    def dfs(slack):
        nodes[0] += 1
        if nodes[0] > limit: return False
        if not left: return True
        c = first_free()
        if c is None: return False
        x, y = c; seen = set()
        for i in sorted(left, key=lambda i: -gs[i]['w'] * gs[i]['h']):
            for w, h, tr in _dims(gs[i]):
                if (w, h) in seen or not grid.free(x, y, w, h): continue
                seen.add((w, h))
                grid.take(x, y, w, h); left.remove(i); where[i] = (x, y, tr)
                if dfs(slack): return True
                untake(x, y, w, h); left.append(i); del where[i]
        n = run_down(x, y)                               # lost cell: the free column
        if n <= slack:
            grid.take(x, y, 1, n)
            if dfs(slack - n): return True
            untake(x, y, 1, n)
        return False
    return where if dfs(slack) else None

def _place(gs, keep_in_place):
    for key in ORDERS:
        where = _place_once(gs, keep_in_place, key)
        if where: return where
    return None if keep_in_place else _place_exact(gs)

def _quantize(g, tiles):
    """8-bit group -> 4 bits, 16 colours, index 0 transparent if used.
    Returns (4-bit pixel rows, 16-entry palette, mean squared error)."""
    rows = [[] for _ in range(g['h'])]
    for i in g['members']:
        t = tiles[i]; px = pixels(t)
        for r in range(t['h']):
            rows[t['y'] - g['y'] + r].append((t['x'] - g['x'], px[r]))
    rows = [sum((seg for _, seg in sorted(line)), []) for line in rows]
    pal = tiles[g['members'][0]]['pal'][4]
    rgb = lambda c: ((c & 31) << 3, ((c >> 5) & 31) << 3, ((c >> 10) & 31) << 3)
    used = sorted(set(c for r in rows for c in r))
    clear = [c for c in used if pal[c] == 0]
    opaque = [c for c in used if pal[c] != 0]
    n = 15 if clear else 16
    im = Image.new('RGB', (max(1, len(opaque)), 1)); im.putdata([rgb(pal[c]) for c in opaque] or [(0, 0, 0)])
    q = im.quantize(colors=min(n, max(1, len(opaque))), method=Image.Quantize.MEDIANCUT)
    qp = q.getpalette(); qi = list(q.getdata())
    base = 1 if clear else 0
    newpal = [0] * 16
    for i in range(min(n, len(qp) // 3)):
        c = (qp[3*i] >> 3) | (qp[3*i+1] >> 3) << 5 | (qp[3*i+2] >> 3) << 10
        newpal[base + i] = c | 0x8000 if c == 0 else c
    m = {c: base + qi[j] for j, c in enumerate(opaque)}
    for c in clear: m[c] = 0
    err = 0
    for j, c in enumerate(opaque):
        a, b = rgb(pal[c]), qp[3*qi[j]:3*qi[j]+3]
        err += sum((x - y) ** 2 for x, y in zip(a, b)) * sum(r.count(c) for r in rows)
    npx = sum(len(r) for r in rows)
    return [[m[c] for c in r] for r in rows], newpal, err / max(1, npx)

# Player palettes: x 0..255 of rows 504 + 4 * player + 0..3, in 16-colour slots.
# Beyond x = 256, row 2 holds game palettes (the K.O. one at (272, 506)); row 4
# is already player 2's first row (508: Jin's face, blackened by the palettes in
# row 4 of Unknown's atlas).
AREA_ROWS, AREA_SLOTS = 4, 16

def _slots(pal):
    x, y, w = pal[:3]
    return [(y, k) for k in range(x // 16, (x + w + 15) // 16)]

def _palettes(tiles, gs, quant):
    """Palette slots of the kept (not reduced) images. Returns (free slots, in
    allocation order; {(x, y, w) outside the area: (x, y) inside the area}),
    or None if a palette outside the area finds no room. An atlas palette may
    already occupy rows 2 and 3 (Unknown, Baek): a reduced image must not
    write its own there."""
    kept = [tiles[k]['pal'] for i, g in enumerate(gs) if i not in quant for k in g['members'] if tiles[k]['pal']]
    inside = lambda s: s[0] < AREA_ROWS and s[1] < AREA_SLOTS
    taken = {s for p in kept for s in _slots(p) if all(map(inside, _slots(p)))}
    free = [(r, k) for r in (2, 3, 1, 0) for k in range(AREA_SLOTS) if (r, k) not in taken]
    moved = {}
    for p in kept:
        key = tuple(p[:3])
        if all(map(inside, _slots(p))) or key in moved: continue
        n = len(_slots(p))
        run = next(([(r, k + j) for j in range(n)] for r, k in free
                    if all((r, k + j) in free for j in range(n))), None)
        if not run: return None
        for s in run: free.remove(s)
        moved[key] = (run[0][1] * 16, run[0][0])
    return free, moved

def _pal_at(pal):
    """Palette of a kept image, at its final position."""
    if not pal: return pal
    x, y = LAYOUT['pal_moved'].get(tuple(pal[:3]), pal[:2])
    return (x, y) + tuple(pal[2:])

def _used(tiles, gs, T):
    """Rectangle (x0, y0, x1, y1) in halfwords that the polygons read in each
    group, None if it is never read; same lookup as _group_at."""
    box = [None] * len(gs)
    for k, mat, uv in _prims(T):
        page, clut = mat >> 16, mat & 0xffff
        for u, v in uv:
            mode, X = _corner(page, u); i = None
            for any_clut in (False, True):
                for strict in (True, False):
                    i = next((i for i, g in enumerate(gs) if g['bpp'] == mode and _hit(g, X, v, strict)
                              and (any_clut or clut_of(tiles[g['members'][0]]) == clut)), None)
                    if i is not None: break
                if i is not None: break
            if i is None: continue
            g = gs[i]; X, v = min(X, g['x'] + g['w'] - 1), min(v, g['y'] + g['h'] - 1)  # right / bottom edge excluded
            b = box[i] or (X, v, X + 1, v + 1)
            box[i] = (min(b[0], X), min(b[1], v), max(b[2], X + 1), max(b[3], v + 1))
    return box

def _trim(tiles, gs, T):
    """Step 5: removes the groups never read, crops the others (a single,
    unpinned image) to what they read. Returns (images, groups, dropped, cropped)."""
    box = _used(tiles, gs, T)
    tiles = list(tiles); out = []; dropped = []; cropped = []
    for g, b in zip(gs, box):
        if b is None:
            dropped.append((g['x'], g['y'], g['w'], g['h'])); continue
        if g.get('pinned') or len(g['members']) > 1 or b == (g['x'], g['y'], g['x'] + g['w'], g['y'] + g['h']):
            out.append(g); continue
        k = g['members'][0]; t = tiles[k]
        x0, y0, x1, y1 = b
        pix = [hw for r in range(y0 - t['y'], y1 - t['y'])
               for hw in t['pix'][r * t['w'] + x0 - t['x']:r * t['w'] + x1 - t['x']]]
        tiles[k] = dict(t, x=x0, y=y0, w=x1 - x0, h=y1 - y0, pix=pix)
        cropped.append(dict(at=(g['x'], g['y']), size=(g['w'], g['h']), kept=(x0, y0, x1 - x0, y1 - y0)))
        out.append(dict(g, x=x0, y=y0, w=x1 - x0, h=y1 - y0))
    return tiles, out, dropped, cropped

def _holds_face(g, p):
    """Group g is the face image p = (x, y, w, h): the same rectangle, or (B194, Anna's
    slot 106) an image with the same origin and width and at least its height, whose top
    rows the cabinet copies (16 x 48 faces in 16 x 64 images)."""
    x, y, w, h = p
    return (g['x'], g['y'], g['w']) == (x, y, w) and g['h'] >= h

def plan(tex, T, faces=(), extra=()):
    """Computes the packing; remap_uv() and repack() apply it. faces:
    rectangles (x, y, w, h) of the facial expression images, each one a whole
    atlas image; face_at() then gives their position. extra: polygons
    (family, material, UVs) the game draws outside the model with this atlas
    (tools/ttt1/hilt.py): their images are read like the model's."""
    EXTRA[:] = ()
    tiles = read_tims(tex)
    model_box = _used(tiles, groups(tiles, T), T)
    EXTRA[:] = extra
    gs = groups(tiles, T)
    # Images only these polygons read (a few pixels on screen): reduced before
    # the model's when the budget is not enough (Unknown costume 2).
    for g, b, m in zip(gs, _used(tiles, gs, T), model_box): g['extra_only'] = b is not None and m is None
    for p in faces:
        if not any(_holds_face(g, p) for g in gs):
            raise ValueError(f'face: no image {tuple(p)} in the atlas')
    for keep in (True, False):
        for g in gs:
            g['face'] = any(_holds_face(g, p) for p in faces)
            # In place if the rest fits around it and it does not straddle the
            # fold (Alex, 32 x 32 at (40, 96)), otherwise packed like the others.
            g['pinned'] = keep and g['face'] and g['x'] + g['w'] <= W and g['y'] + g['h'] <= H \
                and not g['x'] < FOLD < g['x'] + g['w']
        try:
            return _plan(tiles, gs)
        except ValueError as e:
            if 'do not fit' not in str(e): raise
        if not faces: break
    for g in gs: g['face'] = g['pinned'] = False    # step 5: without expressions
    tiles, gs, dropped, cropped = _trim(tiles, gs, T)
    report = _plan(tiles, gs, halve=True)
    report.update(dropped=dropped, cropped=cropped)
    LAYOUT['dropped'] = dropped
    return report

def _halve(g, tiles, axis):
    """16-colour image (alone in its group) at half resolution along one axis
    ('h': rows, 'w': columns): average of pixel pairs, mapped to the nearest
    colour of its own palette. Returns (rows, error), error as in _quantize
    (squared deviation per original pixel)."""
    t = tiles[g['members'][0]]; pal = t['pal'][4]; px = pixels(t)
    if axis == 'w': px = [list(c) for c in zip(*px)]
    rgb = lambda c: ((c & 31) << 3, ((c >> 5) & 31) << 3, ((c >> 10) & 31) << 3)
    opaque = [k for k in range(len(pal)) if pal[k] != 0]
    out = []; err = 0
    for r in range(0, len(px), 2):
        pair = px[r:r + 2]; line = []
        for cs in zip(*pair):
            solid = [c for c in cs if pal[c] != 0]
            if not solid: line.append(cs[0]); continue
            m = [sum(rgb(pal[c])[j] for c in solid) / len(solid) for j in range(3)]
            k = min(opaque, key=lambda k: sum((a - b) ** 2 for a, b in zip(rgb(pal[k]), m)))
            err += sum(sum((a - b) ** 2 for a, b in zip(rgb(pal[c]), rgb(pal[k]))) for c in solid)
            line.append(k)
        out.append(line)
    if axis == 'w': out = [list(c) for c in zip(*out)]
    return out, err / max(1, sum(len(r) for r in px))

def _plan(tiles, gs, halve=False):
    """Steps 1 to 4; with halve (step 5), a 16-colour image can also drop to
    half resolution along one axis: reductions and halvings in a single order,
    those that lose the least first (a 256-colour face loses more at 16 colours
    than a lock of hair at half height). While the palettes do not fit, only a
    reduction helps."""
    global LAYOUT
    quant = {}                                       # group index -> (4-bit rows, palette, error)
    half = {}                                        # group index -> (axis, 4-bit rows, error)
    cands = [i for i, g in enumerate(gs) if g['bpp'] == 1 and not g.get('face')]
    errs = {i: _quantize(gs[i], tiles)[2] for i in cands}
    scored = sorted(cands, key=lambda i: (not gs[i].get('extra_only'), errs[i]))
    halves = []
    if halve:
        for i, g in enumerate(gs):
            if g['bpp'] != 0 or g.get('face') or len(g['members']) > 1: continue
            halves.append(min(((a,) + _halve(g, tiles, a) for a in 'hw'), key=lambda h: h[2]) + (i,))
        halves.sort(key=lambda h: h[2])
    while True:
        # The palettes must fit too: Unknown fills rows 0..3 with four
        # 256-colour palettes and has four more in row 4. Reducing all the
        # images of a 256-colour palette frees its row.
        pals = _palettes(tiles, gs, quant)
        view = []
        for i, g in enumerate(gs):
            if i in quant: view.append(dict(g, bpp=0, w=g['w'] // 2 + g['w'] % 2))
            elif i in half:
                rows = half[i][1]
                view.append(dict(g, w=(len(rows[0]) + 3) // 4, h=len(rows)))
            else: view.append(g)
        where = pals and len(pals[0]) >= len(quant) and (_place(view, True) or _place(view, False))
        if where: break
        pal_ok = pals and len(pals[0]) >= len(quant)
        if halves and pal_ok and (not scored or halves[0][2] < errs[scored[0]] and not gs[scored[0]].get('extra_only')):
            a, rows, err, i = halves.pop(0); half[i] = (a, rows, err); continue
        if scored: i = scored.pop(0); quant[i] = _quantize(gs[i], tiles); continue
        raise ValueError('textures: do not fit, even reduced to 16 colours' if pal_ok
                         else 'textures: no free palette left in the player rows')
    free, pal_moved = pals
    for i, (r, k) in zip(list(quant), free): quant[i] = quant[i][:3] + ((r << 6) | k,)
    LAYOUT = dict(tiles=tiles, groups=view, src=gs, where=where, quant=quant, half=half, pal_moved=pal_moved)
    moved = [(g['x'], g['y']) for i, g in enumerate(gs) if where[i][:2] != (g['x'], g['y']) or where[i][2]]
    REPORT.clear(); REPORT.update(
        total=sum(t['w'] * t['h'] for t in tiles), moved=moved,
        transposed=[(gs[i]['x'], gs[i]['y']) for i in where if where[i][2]],
        palettes_moved={f'{k[0]},{k[1]}': v for k, v in pal_moved.items()},
        reduced=[dict(at=(gs[i]['x'], gs[i]['y']), size=(gs[i]['w'], gs[i]['h']), rms=round(q[2] ** 0.5, 1))
                 for i, q in quant.items()])
    if half:
        REPORT['halved'] = [dict(at=(gs[i]['x'], gs[i]['y']), size=(gs[i]['w'], gs[i]['h']), axis=a, rms=round(e ** 0.5, 1))
                            for i, (a, _, e) in half.items()]
    return REPORT

def face_at(x, y, w, h):
    """Final position (x, y) of the face image (x, y, w, h) (plan() must have run),
    None if step 5 removed the expressions."""
    if 'dropped' in LAYOUT: return None
    i = next(i for i, g in enumerate(LAYOUT['src']) if _holds_face(g, (x, y, w, h)))
    dx, dy, tr = LAYOUT['where'][i]
    # A single image, as is: the runtime looks for it whole in the .tim.
    assert LAYOUT['src'][i]['face'] and not tr and len(LAYOUT['src'][i]['members']) == 1
    return dx, dy

def _group_at(page, clut, u, v):
    mode, X = _corner(page, u)
    gs = LAYOUT['src']
    for any_clut in (False, True):                  # see groups(): texture's palette
        for strict in (True, False):
            for i, g in enumerate(gs):
                if g['bpp'] != mode: continue
                if not any_clut and clut_of(LAYOUT['tiles'][g['members'][0]]) != clut: continue
                if _hit(g, X, v, strict): return i, mode, X
    raise ValueError(f'UV ({u}, {v}) page {page:#x} palette {clut:#x} outside every image')

def remap_uv(page, clut, u, v):
    """(TTT1 page, palette, u, v) -> (mode, palette, absolute halfword X, subpixel, Y) after repacking."""
    mode = (page >> 7) & 3; ppw = 4 >> mode
    if LAYOUT is None: return mode, clut, (page & 15) * 64 + u // ppw, u % ppw, v
    i, mode, X = _group_at(page, clut, u, v); g = LAYOUT['src'][i]
    clut = clut_of(dict(pal=_pal_at(LAYOUT['tiles'][g['members'][0]]['pal'])))   # the image's palette, which TTT1 uses
    px, py = (X - g['x']) * ppw + u % ppw, v - g['y']            # pixel in the group
    dx, dy, tr = LAYOUT['where'][i]
    if i in LAYOUT['quant']: mode, ppw, clut = 0, 4, LAYOUT['quant'][i][3]
    if i in LAYOUT.get('half', {}):
        if LAYOUT['half'][i][0] == 'h': py //= 2
        else: px //= 2
    if tr: px, py = py, px
    return mode, clut, dx + px // ppw, px % ppw, dy + py

def _tim(bpp, x, y, w, h, pix, pal):
    """write_tim, except for a 16 x 64 image at (0, 0) after step 5: the old
    tekken3_ttt1_face() took Jun's facial expression from there and copied it
    to (16, 64). Written in two halves, it is not recognised by a runtime that
    predates .face files (the current runtime only reads those)."""
    if LAYOUT.get('dropped') and (x, y, w, h) == (0, 0, 16, 64):
        return write_tim(bpp, x, y, w, 32, pix[:w * 32], pal) + write_tim(bpp, x, y + 32, w, 32, pix[w * 32:], pal)
    return write_tim(bpp, x, y, w, h, pix, pal)

def repack(tex):
    """Writes the images at their new position (plan() must have run)."""
    L = LAYOUT; out = b''
    for i, g in enumerate(L['src']):
        dx, dy, tr = L['where'][i]
        if i in L.get('half', {}):
            rows = L['half'][i][1]; t = L['tiles'][g['members'][0]]
            if tr: rows = [list(c) for c in zip(*rows)]
            out += _tim(0, dx, dy, (len(rows[0]) + 3) // 4, len(rows), pack_px(rows, 0), _pal_at(t['pal']))
            continue
        if i in L['quant']:
            rows, pal, _, clut = L['quant'][i]
            if tr: rows = [list(c) for c in zip(*rows)]
            wpx = len(rows[0]); w = (wpx + 3) // 4
            out += _tim(0, dx, dy, w, len(rows), pack_px(rows, 0), ((clut & 63) * 16, clut >> 6, 16, 1, pal))
            continue
        for k in g['members']:
            t = L['tiles'][k]
            if not tr:
                out += _tim(t['bpp'], dx + t['x'] - g['x'], dy + t['y'] - g['y'], t['w'], t['h'], t['pix'], _pal_at(t['pal']))
                continue
            ppw = ppw_of(t['bpp']); rows = pixels(t)
            trows = [list(c) for c in zip(*rows)]                  # (x, y) -> (y, x)
            ox, oy = (t['y'] - g['y']), (t['x'] - g['x']) * ppw    # original pixel in the transposed group
            out += _tim(t['bpp'], dx + ox // ppw, dy + oy, t['h'] // ppw, len(trows), pack_px(trows, t['bpp']), _pal_at(t['pal']))
    return out
