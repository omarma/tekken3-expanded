#!/usr/bin/env python3
"""Ganryu's bouquet of his TTT PS2 ending, rebuilt for the PS1 from the
player's disc (tools/ps2/ttt_props.py reads it), for the cinematic engine.

    python tools/ps2/ttt_bouquet.py DISC OUT.bin [--json OUT.json]

The PS2 mesh (stage 3, object 19: 576 triangles in 147 strips, seven parts
by palette) is rebuilt the way the arcade builds its props, on its own
outline, never by collapsing edges (that thins thin parts into lines):

- paper (705): the PS2 cone is already rings (6 levels of 8 or 9 vertices
  around its axis, the main axis of its vertices); every level resampled at
  the same 8 angles (a ring started at its own seam twisted the bands into
  holes), from the mean angle where the levels' texture starts (their
  lowest u), closed by a ninth point at u + 64 (the PS2 squeezes the whole
  texture back across one wedge); the level that its two neighbours give
  best by a straight line left out: 5 rings, 32 quads;
- ribbon (713), dome (717): each PS2 strip is a ladder of rungs (vertex
  pairs 2k, 2k + 1; a PS1 quad 0-1-2-3 draws the strip's two triangles
  exactly), ladders joined where one ends on the next one's first rung;
  rungs that a straight line between the kept ones gives within a
  tolerance are left out, the tolerance raised for the part's budget; the
  rails keep their width;
- leaves (716): the PS2 cone's outer band as it is (8 quads, mid ring to
  rim); its inner band lies inside the paper, unseen (a straight band from
  the inner ring to the rim, without the mid ring, went through the paper:
  dark wedges on it), and the 4 longest of its 24 thin blades;
- the flowers (715 orange, 714 yellow): each PS2 flower is an octagon of 8
  triangles; one flat card each, the plane through its vertices (least
  squares of position against texture), its corners at the texture square's
  corners, grown by FLOWER_GROWTH (the PS2 octagons are cupped: a flat card
  at their size looked smaller). FLOWERS of the 20 orange ones are kept:
  the ones whose loss uncovers the least of the bouquet seen from the front
  (greedy, on a grid). 18 (111 polygons), chosen on 2026-11-22 over 12 (105)
  in the game;
- the ribbon's shine (704, additive) is left out.

Texture: one 4-bit image of 128 x 256 texels (32 x 256 halfwords, one PS1
texture page) holding the windows the parts read (paper, the orange and
the yellow flower, the stripes the ribbon and the leaves share, the dome's
blades), with one 16-colour palette per part: 15 bits, alpha under 64 of
128 transparent (0), black 0x8000 (opaque). The dome's u, which wraps twice
on the PS2 (TW 64, u up to 128), is halved.

Frame: points in the mesh's frame (the PS2 hand node's when held) divided by
PS2_SCALE (the PS2 fighters are the arcade's x 1.2), s16.

The pack (format PROPS_FORMAT): 'PRP1', u16 format, u16 props; per prop:
char name[16], u16 image width (halfwords), u16 image rows, u16 palettes,
u16 points, u16 polygons, u16 0; the image; the palettes (16 halfwords
each); the points (s16 x, y, z); the polygons, 20 bytes: u8 corners (3 or
4), u8 palette, u8 flags (0), u8 0, 4 x u16 point, 4 x (u8 u, u8 v), in the
GPU's corner order. Nothing read from the disc goes into git.
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ttt_disc as T  # noqa: E402
import ttt_props as P  # noqa: E402

PROPS_FORMAT = 1
PS2_SCALE = 1.2
PAPER, RIBBON, SHINE, LEAVES, DOME, ORANGE, YELLOW = 705, 713, 704, 716, 717, 715, 714
BUDGET = {RIBBON: 28, DOME: 16}      # ribbon: its band on the stem whole (8), its loops 3 or 4 sides
BLADES = 4
PAPER_RINGS, PAPER_SIDES = 5, 8
FLOWER_GROWTH = 1.12
FLOWERS = 18
# Atlas: part -> (source x, source row, width, rows, atlas x, atlas row), texels.
ATLAS_SIZE = (128, 256)
WINDOWS = {
    PAPER: (64, 0, 64, 64, 0, 0),
    ORANGE: (64, 64, 64, 64, 64, 0),
    YELLOW: (64, 128, 64, 64, 0, 64),
    RIBBON: (64, 240, 64, 32, 64, 64),
    LEAVES: (64, 240, 64, 32, 64, 64),
    DOME: (0, 0, 64, 128, 0, 128),
}
PALETTE_ORDER = (PAPER, ORANGE, YELLOW, RIBBON, LEAVES, DOME)


# --- texture coordinates -------------------------------------------------------

def texel_uv(tri: dict, k: int) -> tuple[float, float]:
    s, t = tri['st'][k]
    return s * tri['tw'], t * tri['th'] + tri['tbp'] // 32 * 128


def atlas_uv(part: int, u: float, v: float) -> tuple[int, int]:
    sx, sy, w, h, ax, ay = WINDOWS[part]
    if part == DOME:
        u = u / 2.0
    x = min(max(u - sx, 0.0), w - 1)
    y = min(max(v - sy, 0.0), h - 1)
    return int(round(ax + x)), int(round(ay + y))


# --- paper: rings ---------------------------------------------------------------

def frame_of(points: np.ndarray):
    c = points.mean(0)
    _, _, vt = np.linalg.svd(points - c)
    ax = vt[0]
    if (points - c) @ ax @ np.ones(len(points)) < 0:
        ax = -ax
    e1 = vt[1]
    e2 = np.cross(ax, e1)
    return c, ax, e1, e2


def paper(tris: list[dict]) -> list[dict]:
    seen = {}
    for t in tris:
        for k, p in enumerate(t['points']):
            seen.setdefault(tuple(round(x, 2) for x in p), texel_uv(t, k))
    pts = np.array(list(seen))
    uvs = np.array(list(seen.values()))
    c, ax, e1, e2 = frame_of(pts)
    h = (pts - c) @ ax
    order = np.argsort(h)
    levels, cur = [], [order[0]]
    for i in order[1:]:
        if h[i] - h[cur[-1]] > 15:
            levels.append(cur)
            cur = []
        cur.append(i)
    levels.append(cur)
    # Every ring at the same angles around the axis (a ring started at its own
    # seam twisted the bands: holes), from the mean angle of the levels' seams
    # (their lowest u), the way u grows.
    angle = lambda q: np.arctan2((q - c) @ e2, (q - c) @ e1)  # noqa: E731
    seams, turn = [], 0.0
    for lv in levels:
        k = int(np.argmin(uvs[lv, 0]))
        seams.append(complex(np.cos(angle(pts[lv][k])), np.sin(angle(pts[lv][k]))))
        a = angle(pts[lv])
        o = np.argsort(a)
        du = np.diff(uvs[lv][o, 0])
        turn += np.sign(np.median(du)) if len(du) else 0
    theta0 = float(np.angle(sum(seams)))
    way = 1.0 if turn >= 0 else -1.0
    rings = []
    for lv in levels:
        lp, luv = pts[lv], uvs[lv]
        a = angle(lp)
        o = np.argsort(a)
        a, lp_sorted = a[o], lp[o]
        ring = []
        for j in range(PAPER_SIDES + 1):
            t = (theta0 + way * 2 * np.pi * j / PAPER_SIDES - a[0]) % (2 * np.pi) + a[0]
            k = int(np.searchsorted(a, t, side='right')) - 1
            k2 = (k + 1) % len(a)
            span = (a[k2] - a[k]) % (2 * np.pi) or 2 * np.pi
            f = ((t - a[k]) % (2 * np.pi)) / span
            ring.append(lp_sorted[k] + f * (lp_sorted[k2] - lp_sorted[k]))
        rings.append(dict(points=np.array(ring), v=float(luv[:, 1].mean()),
                          h=float(((np.array(ring) - c) @ ax).mean())))
    while len(rings) > PAPER_RINGS:
        worst = None
        for i in range(1, len(rings) - 1):
            a, b, m = rings[i - 1], rings[i + 1], rings[i]
            f = (m['h'] - a['h']) / (b['h'] - a['h'])
            err = np.linalg.norm(a['points'] + f * (b['points'] - a['points']) - m['points'], axis=1).max()
            if worst is None or err < worst[0]:
                worst = (err, i)
        rings.pop(worst[1])
    polys = []
    for a, b in zip(rings, rings[1:]):
        for j in range(PAPER_SIDES):
            q = [a['points'][j], a['points'][j + 1], b['points'][j], b['points'][j + 1]]
            uv = [(64 + 64 * j / PAPER_SIDES, a['v']), (64 + 64 * (j + 1) / PAPER_SIDES, a['v']),
                  (64 + 64 * j / PAPER_SIDES, b['v']), (64 + 64 * (j + 1) / PAPER_SIDES, b['v'])]
            polys.append(dict(part=PAPER, points=q, uv=[atlas_uv(PAPER, *x) for x in uv]))
    return polys


# --- ladders ------------------------------------------------------------------------

def ladder(strip: dict) -> list[tuple]:
    """The strip's rungs: (point a, uv a, point b, uv b), uv in texels."""
    fake = dict(st=strip['st'], tw=strip['tw'], th=strip['th'], tbp=strip['tbp'])
    out = []
    n = len(strip['pos'])
    for k in range(0, n - 1, 2):
        out.append((np.array(strip['pos'][k]), texel_uv(fake, k), np.array(strip['pos'][k + 1]), texel_uv(fake, k + 1)))
    if n % 2:            # a last vertex alone: a rung of one point (the last polygon is a triangle)
        out.append((np.array(strip['pos'][-1]), texel_uv(fake, n - 1), None, None))
    return out


def keep_rungs(rungs: list[tuple], tol: float) -> list[int]:
    """Douglas-Peucker on the rungs: the ones a straight line between the kept neighbours misses by more than tol."""
    mids = [r[0] if r[2] is None else (r[0] + r[2]) / 2 for r in rungs]
    cum = np.concatenate([[0], np.cumsum([np.linalg.norm(mids[i + 1] - mids[i]) for i in range(len(mids) - 1)])])
    keep = {0, len(rungs) - 1}

    def err(i, a, b):
        f = (cum[i] - cum[a]) / (cum[b] - cum[a]) if cum[b] > cum[a] else 0.5
        e = 0.0
        for side in (0, 2):
            pa, pb, pi = rungs[a][side], rungs[b][side], rungs[i][side]
            if pa is None or pb is None or pi is None:
                return math.inf
            e = max(e, float(np.linalg.norm(pa + f * (pb - pa) - pi)))
        return e

    def walk(a, b):
        if b - a < 2:
            return
        e, i = max((err(i, a, b), i) for i in range(a + 1, b))
        if e > tol:
            keep.add(i)
            walk(a, i)
            walk(i, b)
    walk(0, len(rungs) - 1)
    return sorted(keep)


def ladder_polys(part: int, rungs: list[tuple], kept: list[int]) -> list[dict]:
    out = []
    for a, b in zip(kept, kept[1:]):
        ra, rb = rungs[a], rungs[b]
        pts = [ra[0], ra[2], rb[0], rb[2]]
        uvs = [ra[1], ra[3], rb[1], rb[3]]
        keep = [k for k in range(4) if pts[k] is not None]
        out.append(dict(part=part, points=[pts[k] for k in keep], uv=[atlas_uv(part, *uvs[k]) for k in keep]))
    return out


def chains(rung_lists: list[list[tuple]], eps: float = 0.5) -> list[list[tuple]]:
    """Ladders joined end to start where one's last rung is the next one's first
    (the leaves' cone: two bands of separate quads)."""
    same = lambda r, s: (r[2] is not None and s[2] is not None and  # noqa: E731
                         np.linalg.norm(r[0] - s[0]) < eps and np.linalg.norm(r[2] - s[2]) < eps)
    todo = [list(r) for r in rung_lists]
    out = []
    while todo:
        cur = todo.pop(0)
        grown = True
        while grown:
            grown = False
            for i, nxt in enumerate(todo):
                if same(cur[-1], nxt[0]):
                    cur += nxt[1:]
                elif same(cur[0], nxt[-1]):
                    cur = nxt[:-1] + cur
                else:
                    continue
                todo.pop(i)
                grown = True
                break
        out.append(cur)
    return out


def wraps(r: list[tuple], frame) -> bool:
    """Whether a ladder goes round the bouquet's axis (the ribbon's band on the stem)."""
    c, ax, e1, e2 = frame
    mids = [x[0] if x[2] is None else (x[0] + x[2]) / 2 for x in r]
    a = sorted(float(np.arctan2((m - c) @ e2, (m - c) @ e1)) for m in mids)
    gaps = [b - a_ for a_, b in zip(a, a[1:])] + [a[0] + 2 * np.pi - a[-1]]
    return max(gaps) < np.pi / 2


def ladders(part: int, strip_list: list[dict], budget: int, frame=None) -> list[dict]:
    """The part's ladders, simplified to the budget; one that goes round the axis keeps all its rungs
    (the ribbon's band: with half its sides it was a smaller square, unlike the PS2's)."""
    rungs = chains([ladder(s) for s in strip_list])
    whole = [frame is not None and wraps(r, frame) for r in rungs]
    lo, hi = 0.0, 1000.0
    best = None
    kept = lambda r, w, tol: list(range(len(r))) if w else keep_rungs(r, tol)  # noqa: E731
    for _ in range(40):
        tol = (lo + hi) / 2
        n = sum(len(kept(r, w, tol)) - 1 for r, w in zip(rungs, whole))
        if n <= budget:
            best, hi = tol, tol
        else:
            lo = tol
    tol = best if best is not None else hi
    out = []
    for r, w in zip(rungs, whole):
        out += ladder_polys(part, r, kept(r, w, tol))
    return out


# --- flowers --------------------------------------------------------------------

def components(tris: list[dict]) -> list[list[dict]]:
    par = {}

    def find(a):
        while par.setdefault(a, a) != a:
            a = par[a]
        return a
    key = lambda p: tuple(round(x, 1) for x in p)  # noqa: E731
    for t in tris:
        ks = [key(p) for p in t['points']]
        for k in ks[1:]:
            par[find(k)] = find(ks[0])
    groups = {}
    for t in tris:
        groups.setdefault(find(key(t['points'][0])), []).append(t)
    return list(groups.values())


def card(part: int, flower: list[dict]) -> dict:
    """A flat card: position = A [u, v, 1] fitted on the flower's vertices, corners at the window's corners."""
    rows, rhs = [], []
    for t in flower:
        for k in range(3):
            u, v = texel_uv(t, k)
            rows.append((u, v, 1.0))
            rhs.append(t['points'][k])
    A, *_ = np.linalg.lstsq(np.array(rows), np.array(rhs), rcond=None)
    sx, sy, w, h, ax, ay = WINDOWS[part]
    corners_uv = [(sx, sy), (sx + w, sy), (sx, sy + h), (sx + w, sy + h)]
    pts = [np.array((u, v, 1.0)) @ A for u, v in corners_uv]
    centre = sum(pts) / 4
    pts = [centre + FLOWER_GROWTH * (p - centre) for p in pts]
    uv = [(ax, ay), (ax + w - 1, ay), (ax, ay + h - 1), (ax + w - 1, ay + h - 1)]
    return dict(part=part, points=pts, uv=uv, centre=centre)


def coverage(cards: list[dict], axis_frame, grid: int = 96) -> np.ndarray:
    """Which card shows at each cell of a grid seen down the axis (front), -1 none."""
    c, ax, e1, e2 = axis_frame
    allp = np.array([p for q in cards for p in q['points']])
    x, y = (allp - c) @ e1, (allp - c) @ e2
    lo, hi = min(x.min(), y.min()), max(x.max(), y.max())
    best = np.full((grid, grid), -1)
    depth = np.full((grid, grid), -np.inf)
    gx = lo + (np.arange(grid) + 0.5) * (hi - lo) / grid
    X, Y = np.meshgrid(gx, gx)
    for i, q in enumerate(cards):
        p = np.array(q['points'])
        px, py, pz = (p - c) @ e1, (p - c) @ e2, (p - c) @ ax
        ctr = np.array([px.mean(), py.mean()])
        rad = np.linalg.norm(np.stack([px, py], 1) - ctr, axis=1).max() * 0.6   # the flower, not the card's corners
        inside = (X - ctr[0]) ** 2 + (Y - ctr[1]) ** 2 <= rad ** 2
        nearer = inside & (pz.mean() > depth)
        best[nearer] = i
        depth[nearer] = pz.mean()
    return best


def choose_flowers(cards: list[dict], others: list[dict], n: int, axis_frame) -> list[dict]:
    keep = list(range(len(cards)))
    while len(keep) > n:
        loss = []
        for i in keep:
            rest = [cards[k] for k in keep if k != i] + others
            loss.append(((coverage(rest, axis_frame) >= 0).sum(), i))
        _, drop = max(loss)
        keep.remove(drop)
    return [cards[k] for k in keep]


# --- the whole bouquet ------------------------------------------------------------------

def rebuild(strip_list: list[dict], flowers: int) -> list[dict]:
    tris = P.triangles(strip_list)
    by = lambda cbp: [t for t in tris if t['cbp'] == cbp]  # noqa: E731
    frame = frame_of(np.array([p for t in by(PAPER) for p in t['points']]))
    polys = paper(by(PAPER))
    polys += ladders(RIBBON, [s for s in strip_list if s["cbp"] == RIBBON], BUDGET[RIBBON], frame)
    cone_ids = {t['strip'] for t in max(components(by(LEAVES)), key=len)}
    blades = [s for i, s in enumerate(strip_list) if s['cbp'] == LEAVES and i not in cone_ids]
    cone = [s for i, s in enumerate(strip_list) if s['cbp'] == LEAVES and i in cone_ids]
    along = lambda rung: float((rung[0] - frame[0]) @ frame[1])  # noqa: E731
    for r in chains([ladder(s) for s in cone]):
        if along(r[0]) > along(r[-1]):
            r = r[::-1]
        polys += ladder_polys(LEAVES, r, [len(r) - 2, len(r) - 1])      # the outer band: mid ring to rim
    blades.sort(key=lambda s: -max(np.linalg.norm(np.array(a) - np.array(b)) for a in s['pos'] for b in s['pos']))
    for s in blades[:BLADES]:
        r = ladder(s)
        polys += ladder_polys(LEAVES, r, list(range(len(r))))
    polys += ladders(DOME, [s for s in strip_list if s['cbp'] == DOME], BUDGET[DOME])
    yellow = [card(YELLOW, f) for f in components(by(YELLOW))]
    orange = [card(ORANGE, f) for f in components(by(ORANGE))]
    polys += yellow
    polys += choose_flowers(orange, yellow, flowers, frame)
    return polys


def colour15(c) -> int:
    r, g, b, a = c
    if a < 64:
        return 0
    v = sum(((x * 31 + 127) // 255) << (5 * i) for i, x in enumerate((r, g, b)))
    return v or 0x8000


def image_and_palettes(tex: P.Texture) -> tuple[list[int], list[list[int]]]:
    w, h = ATLAS_SIZE
    idx = [[0] * w for _ in range(h)]
    for part, (sx, sy, ww, hh, ax, ay) in WINDOWS.items():
        for y in range(hh):
            for x in range(ww):
                idx[ay + y][ax + x] = tex.index(sx + x, sy + y)
    halfwords = []
    for y in range(h):
        for x in range(0, w, 4):
            halfwords.append(idx[y][x] | idx[y][x + 1] << 4 | idx[y][x + 2] << 8 | idx[y][x + 3] << 12)
    palettes = [[colour15(c) for c in tex.palettes[cbp]] for cbp in PALETTE_ORDER]
    return halfwords, palettes


def corner_order(p: dict) -> dict:
    """GPU order: a quad 0-1-2-3 is drawn as 0-1-2 and 1-2-3 (the strips' order already)."""
    return p


def prop_bytes(name: str, polys: list[dict], halfwords, palettes) -> bytes:
    points, index, faces = [], {}, []
    for p in polys:
        ids = []
        for q in p['points']:
            s = tuple(int(round(x / PS2_SCALE)) for x in q)
            if s not in index:
                index[s] = len(points)
                points.append(s)
            ids.append(index[s])
        faces.append((len(ids), PALETTE_ORDER.index(p['part']), ids, p['uv']))
    w, h = ATLAS_SIZE[0] // 4, ATLAS_SIZE[1]
    out = bytearray(name.encode().ljust(16, b'\0')[:16])
    out += struct.pack('<6H', w, h, len(palettes), len(points), len(faces), 0)
    out += struct.pack(f'<{len(halfwords)}H', *halfwords)
    for pal in palettes:
        out += struct.pack('<16H', *pal)
    for s in points:
        out += struct.pack('<3h', *s)
    for n, pal, ids, uv in faces:
        ids4 = ids + [ids[-1]] * (4 - n)
        uv4 = list(uv) + [uv[-1]] * (4 - n)
        out += struct.pack('<4B4H', n, pal, 0, 0, *ids4)
        for u, v in uv4:
            out += struct.pack('<2B', u, v)
    return bytes(out)


def build(disc: Path) -> tuple[bytes, dict]:
    strip_list, tex = P.read_strips(disc)
    halfwords, palettes = image_and_palettes(tex)
    pack = bytearray(b'PRP1') + struct.pack('<2H', PROPS_FORMAT, 1)
    report = {}
    for v, n in (('bouquet', FLOWERS),):
        polys = rebuild(strip_list, n)
        pack += prop_bytes(v, polys, halfwords, palettes)
        counts = {}
        for p in polys:
            counts[P.PARTS[p['part']]] = counts.get(P.PARTS[p['part']], 0) + 1
        report[v] = dict(polygons=len(polys), parts=counts,
                         polys=[dict(part=p['part'], points=[[float(x) for x in q] for q in p['points']],
                                     uv=[list(map(int, u)) for u in p['uv']]) for p in polys])
    return bytes(pack), dict(versions=report, palettes=palettes, image=halfwords)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('disc', type=Path)
    ap.add_argument('out', type=Path)
    ap.add_argument('--json', type=Path, help='the rebuilt polygons, for control sheets')
    args = ap.parse_args(argv)
    try:
        pack, report = build(args.disc)
    except (T.DiscError, P.PropError, OSError) as e:
        print(f'ttt_bouquet: {e}', file=sys.stderr)
        return 1
    args.out.write_bytes(pack)
    for v, r in report['versions'].items():
        print(f'{v}: {r["polygons"]} polygons ' + ', '.join(f'{k} {n}' for k, n in r['parts'].items()))
    if args.json:
        args.json.write_text(json.dumps(report))
    return 0


if __name__ == '__main__':
    sys.exit(main())
