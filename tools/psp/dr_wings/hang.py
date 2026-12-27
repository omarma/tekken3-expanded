#!/usr/bin/env python3
"""What hangs from a DR fighter on a bone of its own (a chain, a strap, a tassel), for the built model.

Namco hangs such things on an accessory bone: a row of the model with no animation channel, placed in its parent's
frame by an offset and a rest rotation, swung by the game's spring solver with a block of parameters of its own
(tools/ttt1/accessories.py). The polygons of the bone are welded to its parent:
they borrow the parent's vertices where the thing is attached.

DR models such a thing with few polygons already (the chain that hangs from Devil Jin's right arm: two ribbons of
seven quads that share an edge, 24 positions). It is taken as it is:

  - DR's positions (one for the vertices of its mesh that stand at the same place), its triangles paired back into
    the quads they were cut from, each corner with the place it reads on DR's image ;
  - a position DR weighs on a body bone belongs to that bone's piece of the model (the part of a chain that lies
    along the arm is the arm's, rigid) ; a position on the thing's own bone belongs to the accessory row ;
  - the accessory bone stands where DR's bone stands, turned as DR's (its first axis runs along the thing, as
    Namco's do), from the rest rotation the row can store (16 bits a turn) ;
  - every polygon is drawn from both sides and cut out by its image, as DR draws it (alpha blended, both sides).

Recipe (dr/<fighter>/model/body.json, key "hanging", a list of):
    name      the piece's name ; object: word of the name of DR's object ; bone: DR's joint that carries it
    row       the TTT1 row of the accessory bone (24 to 29)
    tile      the tile of the page its polygons read (one that holds DR's image of the object, as it is)
    spring    the twelve halfwords of the bone's spring block (default: the block most of Namco's tails and locks
              have, 32 1 128 24 128 128 and no collision) ; None: the bone stays rigid
    bias      steps of the drawing order its polygons are brought forward by

A long thing (a braid, a panel of cloth) bends: with the key "links" it is built on several accessory bones, each hung from
the one before, the first from the body, and not taken from DR as it is (build_long).

DR's rest pose is a pose to model in: a panel stands out straight in front of the body, a braid straight behind the
head, and DR's soft bones let them down. The game's spring solver pulls a bone towards the rest rotation of its row more
than it pulls it down, so the rest pose built here is the thing as it hangs: the recipe gives every point twice, where
it is on DR's model (what it reads there) and where it hangs.

Shapes (recipe key "hanging" of dr/<fighter>/model/body.json, beside hang.py's):

  grid     a cloth: rows of points across it, the first where it is attached. `layers`: the images it is drawn with, one per
           side ; each reads one of DR's objects where that object's nearest vertex reads it. Only the side that faces
           the camera is drawn, so the two layers may lie on the same points ; a layer may take fewer columns. `object` may be a
           list (a sheet DR cuts into several objects that read one image) ; `two`: one layer drawn from both sides.
           `chains`: [{"columns": [...], "links": [...]}, ...] in place of `links`: a wide sheet carried by several chains of
           bones side by side, each its own columns of points. The polygons between two chains take points of both, so the
           sheet stays whole while it twists and spreads.
  crossed  a rope or a braid: two ribbons that cross on its axis, each cut out by its image. The images are DR's own
           mesh seen from its side, section by section, so its outline is DR's: a tube with DR's swellings takes ten times
           the triangles. `sections`: [[from, to, turn], ...] along DR's z axis,
           seen from its side, turned by `turn` degrees round that axis if it is given (a square sheath is wider by its corner), [`across`] the half width seen ; `rows`: the
           points of the axis, each {"at": where it hangs, "half": half width there} ; `reads`: the section each strip reads ;
           `mirror`: the image holds one half, from the edge to the axis, and each strip is drawn as two halves: twice the
           triangles, and texels half as wide ; `least`: the share of a texel the thing must cover (less than a half keeps
           the fine points of a tuft).

  ribbons  a tied bow, the loose ends of a lace: too short to swing, it takes no bone of its own. DR's flat ribbons as they are, every
           pair of triangles one quad drawn from both sides, rigid on the body part of `joint` (no `links`, no `weld`). `tile`: a
           small image, DR's own averaged down to `size` ; `leave` in the body recipe keeps the rings from being cut round them.
           `repeat`: DR's image repeats along the thing (a belt): each ribbon reads it from its first line or column on ("turns": whole turns back only, for an image read past its edges). `clear`: as for a
           band. `front`: only the side DR's normals look out of is drawn (a belt round a body: its far side is never in sight).
  plate    a small thing DR models in thin bars or in pieces side by side (the frame of a buckle, two belt loops): one quad over `corners` (four points of DR's object `object`, from its
           top left as it is seen, clockwise), rigid as a ribbon, with an image of its own: the object seen straight on, laid between
           those corners (so its bars lie along the lines of the image), clear where it covers less than `least` of a texel. Several
           objects, one laid over the other: `object` is their list, the lowest first. `half`: a second joint, the corners go half with each.
  band     what DR wears round a bone, clear of the skin (a strap, the fur at the edge of a sleeve): `sides` quads from one of its
           edges to the other, drawn from both sides, rigid on the bone from `joint` to `to`. Each edge is where DR's own
           vertices are all round (DR's outline of that edge, met in `sides` directions, then made as tall and as wide as DR's), so a fringe flares as DR's does.
           `wraps`: how many times the image goes round. An image with clear texels is cut out where it is less opaque than `clear`.
  For ribbons and bands, `triangles`: [first, end) of DR's object, or a list of such ranges, when only a part of it is taken ; the tile's `box` [x, y, w, h]:
  the texels of DR's image it holds ; `tile` a name: a tile another thing brings, of `size` texels.

Common keys:
    name     the thing's name
    joint    DR's joint it hangs from: the first bone is hung from the row of that joint
    links    [{"row": TTT1 row, "to": last row of points this bone carries, "spring": its block (hang.SPRING)}, ...]
    weld     true: the first row of points belongs to the body part it is attached to ; false: to the first bone
    move     millimetres the whole thing is moved by (what the body it hangs from was moved by)
    bias     steps of the drawing order it is brought forward by
    ranks    {polygon's number: steps of its own, in place of `bias`}: seen from close, one bias for a band all round a limb
             puts one side of it over the skin and the other side through it
"""
from __future__ import annotations

import math, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / 'dr_body'), str(HERE.parent / 'study'), str(HERE.parent)]
import shape as SP

SNAP = 0.1                                               # mm: two vertices of DR's mesh closer than this are one position
SPRING = (32, 1, 128, 24, 128, 128, 0, 0, 0, 0, 0, 0)     # Namco's usual block (Devil's tail, Alex's and another tail, Jun's ribbon)
DEFAULTS = dict(name=None, object=None, bone=None, row=24, tile=None, spring=SPRING, bias=0)


def settings(recipe):
    out = []
    for h in (recipe or {}).get('hanging', ()):
        if 'links' in h or 'chains' in h or h.get('shape') in RIGID: continue                            # a long thing: long_settings
        H = dict(DEFAULTS); H.update({k: v for k, v in h.items() if not k.startswith('_')})
        if set(H) - set(DEFAULTS): raise SystemExit(f'recipe, hanging: no setting named {sorted(set(H) - set(DEFAULTS))}')
        if not all(H[k] is not None for k in ('name', 'object', 'bone', 'tile')): raise SystemExit('recipe, hanging: name, object, bone and tile are needed')
        out.append(H)
    return out


def rotation(angles):
    """The rest rotation a row stores as three angles of 16 bits a turn (tools/psp/modelbench/scene.rest_rotation)."""
    s, c = [], []
    for a in angles:
        t = (int(a) & 0xffff) / 65536 * 2 * math.pi; s.append(math.sin(t)); c.append(math.cos(t))
    a, b = c[0] * c[2], c[0] * s[2]; d, e = s[0] * c[2], s[0] * s[2]
    return np.array([[c[1] * c[2], d * s[1] - b, e + a * s[1]], [c[1] * s[2], a + e * s[1], b * s[1] - d], [-s[1], s[0] * c[1], c[0] * c[1]]])


def angles_of(R):
    """The three angles whose rotation is nearest R."""
    turn = lambda t: int(round(t / (2 * math.pi) * 65536)) & 0xffff
    return [turn(math.atan2(R[2][1], R[2][2])), turn(-math.asin(max(-1.0, min(1.0, R[2][0])))), turn(math.atan2(R[1][0], R[0][0]))]


def build(src, H):
    """One hanging thing of the costume `src` (shape.Source). Returns dict(name, row, bone (offset, parent row,
    parent part, angles), R, origin (the row's frame in DR's rest world), positions [(p, the TTT1 row whose piece owns
    it or None for the accessory row)], quads / triangles [(position numbers counter-clockwise, texel of DR's image per
    corner)], image, size, dr (what DR has))."""
    import sheets as SH
    M = src.M; b = SH.Body(M); m = b.m; sk = M.skel; groups = M.mif(2)['groups']
    sel = np.array([H['object'] in groups[g]['name'] for g in b.group])
    if not sel.any(): raise SystemExit(f"hanging {H['name']}: DR has no object named *{H['object']}*")
    T = b.T[sel]; UV = b.uv[sel]; image = b.images[int(b.tex[sel][0])]; h, w = image.shape[:2]
    if len(set(b.tex[sel].tolist())) != 1: raise SystemExit(f"hanging {H['name']}: its object reads more than one image")
    row_of = {int(x['joint']): int(x['row']) for x in src.sheet['bones']}; part_of = {int(x['row']): k for k, x in enumerate(src.sheet['bones'])}
    num = {}; pts = []; owner = []
    def position(v):
        k = tuple(np.round(m.V[v] / SNAP).astype(int))
        if k not in num:
            num[k] = len(pts); pts.append(m.V[v].astype(float))
            j = int(m.J[v][int(np.argmax(m.W[v]))])
            if j == H['bone']: owner.append(None)
            elif j in row_of: owner.append(row_of[j])
            else: raise SystemExit(f"hanging {H['name']}: a vertex hangs from joint {j}, which is neither its bone nor a row of the model")
        return num[k]
    tris = [([position(v) for v in t], [(float(u * w), float(v_ * h)) for u, v_ in uv]) for t, uv in zip(T, UV)]
    # DR's triangles two by two, back into quads: two triangles that follow each other and share an edge
    quads, left = [], []; k = 0
    while k < len(tris):
        a, ua = tris[k]; nxt = tris[k + 1] if k + 1 < len(tris) else None
        shared = [x for x in a if nxt and x in nxt[0]]
        if nxt and len(shared) == 2 and len(set(a) | set(nxt[0])) == 4:
            i = next(i for i in range(3) if a[i] not in shared); a = a[i:] + a[:i]; ua = ua[i:] + ua[:i]      # the lone corner first
            d = next(x for x in nxt[0] if x not in shared); ud = nxt[1][nxt[0].index(d)]
            quads.append(([a[0], a[1], d, a[2]], [ua[0], ua[1], ud, ua[2]])); k += 2
        else: left.append((a, ua)); k += 1
    # the bone: where DR's stands, turned as DR's, as near as the row's three angles allow
    B = np.array(sk.B[H['bone']], float); parents = sorted({r for r in owner if r is not None})
    par_joint = int(sk.par[H['bone']])
    if par_joint not in row_of: raise SystemExit(f"hanging {H['name']}: its bone hangs from joint {par_joint}, which is not a row of the model")
    prow = row_of[par_joint]; F = src.frame[prow]
    ang = angles_of(F['R'].T @ B[:3, :3]); R = F['R'] @ rotation(ang)
    off = [int(round(x)) for x in F['R'].T @ (B[:3, 3] - F['origin'])]; origin = F['origin'] + F['R'] @ np.array(off, float)
    return dict(name=H['name'], row=int(H['row']), bone=dict(offset=off, parent_row=prow, parent_part=part_of[prow], rotation=ang, dr_joint=int(H['bone'])),
                R=R, origin=origin, positions=list(zip(pts, owner)), quads=quads, triangles=left, image=image, size=(w, h),
                spring=list(H['spring']) if H['spring'] else None, bias=int(H['bias']), tile=H['tile'],
                dr=dict(triangles=int(len(T)), positions=len(pts), on_parent=sum(o is not None for o in owner), rows=parents,
                        turned_deg=round(float(np.degrees(np.arccos(np.clip((np.trace(R.T @ B[:3, :3]) - 1) / 2, -1, 1)))), 3)))


# ---- long things: a chain of bones
COMMON = dict(name=None, joint=None, links=None, weld=False, move=(0, 0, 0), bias=0, ranks=None, shape=None)
GRID = dict(grid=None, layers=None, chains=None)
CROSSED = dict(object=None, sections=None, across=None, rows=None, reads=None, tile=None, mirror=False, samples=4, least=0.5)
RIBBONS = dict(object=None, tile=None, triangles=None, size=(4, 4), repeat=False, clear=0, front=False)
PLATE = dict(object=None, triangles=None, corners=None, tile=None, samples=6, least=0.4, front=True, half=None)
BAND = dict(object=None, tile=None, triangles=None, size=(4, 4), to=None, sides=6, wraps=1, clear=96)
SHAPES = dict(grid=GRID, crossed=CROSSED, ribbons=RIBBONS, plate=PLATE, band=BAND)
RIGID = ('ribbons', 'plate', 'band')                              # no bone of their own
LAYER = dict(object=None, tile=None, columns=None, shift=(0, 0), front=True, two=False)


def _with(defaults, given, what):
    d = dict(defaults); d.update({k: v for k, v in given.items() if not k.startswith('_')})
    if set(d) - set(defaults): raise SystemExit(f'recipe, hanging {what}: no setting named {sorted(set(d) - set(defaults))}')
    return d


def long_settings(recipe):
    out = []
    for h in (recipe or {}).get('hanging', ()):
        if 'links' not in h and 'chains' not in h and h.get('shape') not in RIGID: continue
        H = _with({**COMMON, **SHAPES.get(h.get('shape'), CROSSED)}, h, h.get('name'))
        if H['shape'] not in SHAPES: raise SystemExit(f"recipe, hanging {H['name']}: shape is one of {', '.join(SHAPES)}")
        if H['shape'] == 'grid': H['layers'] = [_with(LAYER, x, f"{H['name']}, layer") for x in H['layers']]
        out.append(H)
    return out


def _frame(x, z):
    """A rotation whose first axis is x (along the thing, as Namco's bones) and whose third is as near z as it can be."""
    x = x / np.linalg.norm(x); y = np.cross(z, x); y /= np.linalg.norm(y)
    return np.stack([x, y, np.cross(x, y)], 1)


def _links(src, H, centres, wide):
    """The chain of bones: each stands at the row of points its part starts from, its first axis towards the last one it
    carries. centres: the middle of each row of points ; wide: the direction across the thing."""
    row_of = {int(x['joint']): int(x['row']) for x in src.sheet['bones']}; part_of = {int(x['row']): k for k, x in enumerate(src.sheet['bones'])}
    if H['joint'] not in row_of: raise SystemExit(f"hanging {H['name']}: joint {H['joint']} is not a row of the model")
    prow = row_of[H['joint']]; F = src.frame[prow]; PR, PO, part = F['R'], F['origin'], part_of[prow]; out = []; start = 0
    for k, L in enumerate(H['links']):
        end = int(L['to'])
        if not start < end < len(centres): raise SystemExit(f"hanging {H['name']}: link {k} carries no row of points")
        ang = angles_of(PR.T @ _frame(centres[end] - centres[start], wide)); R = PR @ rotation(ang)
        off = [int(round(x)) for x in PR.T @ (centres[start] - PO)]; origin = PO + PR @ np.array(off, float)
        spring = L.get('spring', SPRING)
        out.append(dict(name=f"{H['name']}.{k}", row=int(L['row']), bone=dict(offset=off, parent_part=part, rotation=ang), R=R, origin=origin,
                        spring=list(spring) if spring else None, length=round(float(np.linalg.norm(centres[end] - origin)), 1), rows=[start + (k > 0 or bool(H['weld'])), end]))
        PR, PO, part = R, origin, int(L['row']) - 6; start = end                       # an accessory row is part row - 6
    if start != len(centres) - 1: raise SystemExit(f"hanging {H['name']}: its links stop at row {start} of {len(centres) - 1}")
    return out, prow


def _owner(H, links, prow, r):
    """The piece a row of points belongs to: a link's name, or the TTT1 row of the body part it is attached to."""
    if r == 0 and H['weld']: return prow
    return next(L['name'] for L in links if r <= L['rows'][1])


def build_long(src, H):
    """One thing of the costume `src` (shape.Source). Returns dict(name, links (name, row, bone, R, origin, spring),
    positions [(p, owner)], faces [dict(v, uv in texels of DR's image or of its own tile, tile, two)], tiles (the images
    it brings to the page), bias, dr (what DR has))."""
    import sheets as SH
    b = SH.Body(src.M); m = b.m; move = np.array(H['move'], float)
    t = dict(grid=_grid, crossed=_crossed, ribbons=_ribbons, plate=_plate, band=_band)[H['shape']](src, H, b, m, move)
    for k, steps in (H.get('ranks') or {}).items(): t['faces'][int(k)]['bias'] = int(steps)
    return t


def _ribbons(src, H, b, m, move):
    T, UV, im = _taken(H, b)
    if len(T) % 2: raise SystemExit(f"hanging {H['name']}: object {H['object']} of DR is not made of ribbons")
    tile, tiles, (w, h) = _small(H, im)
    links, prow = _links(src, dict(H, links=()), T.reshape(-1, 3).mean(0)[None], None); positions = []; faces = []
    def vid(p):
        for i, (q, _) in enumerate(positions):
            if np.linalg.norm(q - p) < SNAP: return i
        positions.append((p, prow)); return len(positions) - 1
    for k in range(0, len(T), 2):
        A = [(vid(p + move), tuple(t)) for p, t in zip(T[k], UV[k])]; B = [(vid(p + move), tuple(t)) for p, t in zip(T[k + 1], UV[k + 1])]
        one = [i for i, (v, _) in enumerate(A) if v not in {x for x, _ in B}]; other = [x for x in B if x[0] not in {v for v, _ in A}]
        if len(one) != 1 or len(other) != 1: raise SystemExit(f"hanging {H['name']}: triangles {k} and {k + 1} are not the two halves of a ribbon")
        i = one[0]; q = [A[i], A[(i + 1) % 3], other[0], A[(i + 2) % 3]]; base = np.zeros(2)
        if H['repeat'] == 'turns': base = np.floor(np.mean([t for _, t in q], axis=0))
        elif H['repeat']: base = np.floor(np.min([t for _, t in q], axis=0) * (im.shape[1], im.shape[0]) + 0.5) / (im.shape[1], im.shape[0])
        faces.append(dict(v=[v for v, _ in q], uv=[((u - base[0]) * (w - 1), (t - base[1]) * (h - 1)) for _, (u, t) in q], tile=tile, two=not H['front']))
    return dict(name=H['name'], links=links, positions=positions, faces=faces, tiles=tiles, bias=int(H['bias']), dr=dict(triangles=len(T)))


def _plate(src, H, b, m, move):
    layers = [_taken(dict(H, object=o), b) for o in (H['object'] if isinstance(H['object'], (list, tuple)) else [H['object']])]; w, h = H['tile']['size']
    C = np.array(H['corners'], float); links, prow = _links(src, dict(H, links=()), C.mean(0)[None], None); n = int(H['samples']); q = (np.arange(n) + 0.5) / n
    x = C[1] + C[2] - C[0] - C[3]; x /= np.linalg.norm(x); y = C[3] + C[2] - C[0] - C[1]; y -= (y @ x) * x; y /= np.linalg.norm(y); E = np.stack([x, y])
    K = (C - C.mean(0)) @ E.T; rgb = np.zeros((h, w, 3)); ok = np.zeros((h, w), bool); flat = []
    for T, UV, im in layers:
        A = (T - C.mean(0)) @ E.T; d = (A[:, 1, 0] - A[:, 0, 0]) * (A[:, 2, 1] - A[:, 0, 1]) - (A[:, 2, 0] - A[:, 0, 0]) * (A[:, 1, 1] - A[:, 0, 1])
        k = np.abs(d) > 1e-6; flat.append((A[k], UV[k], d[k], im))
    for r in range(h):
        for c in range(w):
            s, t = (g.ravel()[:, None] for g in np.meshgrid((c + q) / w, (r + q) / h)); p = (1 - t) * ((1 - s) * K[0] + s * K[1]) + t * ((1 - s) * K[3] + s * K[2]); X, Y = p[:, :1], p[:, 1:]; seen = np.zeros((n * n, 4))
            for A, UV, d, im in flat:
                l1 = ((X - A[:, 0, 0]) * (A[:, 2, 1] - A[:, 0, 1]) - (A[:, 2, 0] - A[:, 0, 0]) * (Y - A[:, 0, 1])) / d
                l2 = ((A[:, 1, 0] - A[:, 0, 0]) * (Y - A[:, 0, 1]) - (X - A[:, 0, 0]) * (A[:, 1, 1] - A[:, 0, 1])) / d
                hit = (l1 >= -1e-6) & (l2 >= -1e-6) & (l1 + l2 <= 1 + 1e-6); i = np.nonzero(hit.any(1))[0]; f = hit[i].argmax(1)
                a, e = l1[i, f, None], l2[i, f, None]; u = (1 - a - e) * UV[f, 0] + a * UV[f, 1] + e * UV[f, 2]; ih, iw = im.shape[:2]
                v = im[np.floor(u[:, 1] * ih).astype(int) % ih, np.floor(u[:, 0] * iw).astype(int) % iw]; k = v[:, 3] >= 128; seen[i[k]] = v[k]
            k = seen[:, 3] > 0
            if k.any() and k.mean() >= H['least']: rgb[r, c] = seen[k, :3].mean(0); ok[r, c] = True
    uv = [(0, 0), (w - 1, 0), (w - 1, h - 1), (0, h - 1)]; v = [0, 1, 2, 3]
    T = layers[0][0]; own = prow if H['half'] is None else (_links(src, dict(H, links=(), joint=H['half']), C.mean(0)[None], None)[1], prow)
    if np.cross(C[1] - C[0], C[3] - C[0]) @ np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]).sum(0) < 0: v, uv = v[::-1], uv[::-1]          # turned as DR's own
    face = dict(v=v, uv=uv, tile=H['tile']['name'], two=not H['front'])
    return dict(name=H['name'], links=links, positions=[(p + move, own) for p in C], faces=[face], tiles=[dict(name=H['tile']['name'], rgb=rgb, ok=ok)], bias=int(H['bias']),
                dr=dict(triangles=sum(len(x[0]) for x in layers)))


def _taken(H, b):
    k = np.nonzero(b.obj == H['object'])[0]; t = H['triangles']
    if t: k = np.concatenate([k[slice(*x)] for x in (t if isinstance(t[0], (list, tuple)) else [t])])
    if not len(k): raise SystemExit(f"hanging {H['name']}: DR has no such triangles in object {H['object']}")
    return b.P()[k], b.uv[k], b.images[int(b.tex[k[0]])]


def _small(H, im):
    """(tile name, the tiles it brings, size) of a rigid thing: DR's image, or a box of it, averaged down."""
    t = H['tile']
    if isinstance(t, str): return t, [], H['size']
    x, y, iw, ih = t.get('box', (0, 0, im.shape[1], im.shape[0])); w, h = t['size']
    if iw % w or ih % h: raise SystemExit(f"hanging {H['name']}: {iw} x {ih} texels do not shrink to {w} x {h}")
    a = im[y:y + ih, x:x + iw].astype(float).reshape(h, ih // h, w, iw // w, 4); o = a[..., 3:]
    rgb = np.where(o.sum((1, 3)) > 0, (a[..., :3] * o).sum((1, 3)) / np.maximum(o.sum((1, 3)), 1e-9), 0.0); ok = o.mean((1, 3))[..., 0] >= H.get('clear', 0)
    return t['name'], [dict(name=t['name'], rgb=rgb, ok=ok)], (w, h)


def _band(src, H, b, m, move):
    T, UV, im = _taken(H, b); tile, tiles, (w, h) = _small(H, im); n = int(H['sides'])
    o = np.asarray(src.joint(H['joint']), float); a = np.asarray(src.joint(H['to']), float) - o; a /= np.linalg.norm(a)
    u = np.array([0.0, 1.0, 0.0]); u = u - (u @ a) * a; u /= np.linalg.norm(u); s = np.cross(a, u)
    X = T.reshape(-1, 3) - o; t = X @ a; ang = np.arctan2(X @ s, X @ u); r = np.hypot(X @ s, X @ u); v = UV.reshape(-1, 2)[:, 1]
    mid = (v.min() + v.max()) / 2; edges = []
    for on in (v < mid, v >= mid):                                         # the edge on the first line of the image, the one on its last
        k = np.argsort(ang[on]); A, R, Z = ang[on][k], r[on][k], t[on][k]; j = np.r_[1:len(A), 0]
        Q = np.stack([R * np.cos(A), R * np.sin(A)], 1); E = np.zeros((n, 3))
        for i, q in enumerate(2 * np.pi * np.arange(n) / n):               # where each direction leaves DR's outline
            d = np.array([np.cos(q), np.sin(q)]); side = d[0] * Q[:, 1] - d[1] * Q[:, 0]; best = 0.0
            for x in np.nonzero(side * side[j] <= 0)[0]:
                w_ = side[x] / (side[x] - side[j[x]]) if side[x] != side[j[x]] else 0.0; p = (1 - w_) * Q[x] + w_ * Q[j[x]]
                if p @ d > best: best = p @ d; E[i] = (*(best * d), (1 - w_) * Z[x] + w_ * Z[j[x]])
            if best <= 0: raise SystemExit(f"hanging {H['name']}: an edge of object {H['object']} does not go round the bone")
        lo, hi = E[:, :2].min(0), E[:, :2].max(0); E[:, :2] = Q.min(0) + (E[:, :2] - lo) / (hi - lo) * np.ptp(Q, axis=0)
        edges.append(o + E[:, 2:] * a + E[:, :1] * u + E[:, 1:2] * s + move)
    links, prow = _links(src, dict(H, links=()), edges[0].mean(0)[None], None); faces = []; per = n / H['wraps']
    for k in range(n):
        c = (k % per) / per; x0, x1 = int(round(c * w)), int(round((c + 1 / per) * w)) - 1; j = (k + 1) % n
        faces.append(dict(v=[k, j, n + j, n + k], uv=[(x0, 0), (x1, 0), (x1, h - 1), (x0, h - 1)], tile=tile, two=True))
    if (edges[1] - edges[0]).mean(0) @ a < 0:                              # its front outwards whichever edge comes first: a bias brings a back forward the wrong way
        for f in faces: f['v'].reverse(); f['uv'].reverse()
    return dict(name=H['name'], links=links, positions=[(p, prow) for e in edges for p in e], faces=faces, tiles=tiles, bias=int(H['bias']), dr=dict(triangles=len(T)))


def _grid(src, H, b, m, move):
    G = [[(np.array(p['dr'], float), np.array(p['at'], float) + move) for p in r] for r in H['grid']]
    n = len(G[0])
    if any(len(r) != n for r in G): raise SystemExit(f"hanging {H['name']}: its rows of points are not of one length")
    P = np.array([[q for _, q in r] for r in G])
    wide = P[:, -1].sum(0) - P[:, 0].sum(0); vid = lambda r, c: r * n + c
    if H['chains']:
        links = []; of = {}
        for k, ch in enumerate(H['chains']):
            got, prow = _links(src, dict(H, name=f"{H['name']}{k}", links=ch['links']), P[:, ch['columns']].mean(1), wide)
            links += got; of.update({c: got for c in ch['columns']})
        if sorted(c for ch in H['chains'] for c in ch['columns']) != list(range(n)): raise SystemExit(f"hanging {H['name']}: each column belongs to one chain")
    else:
        links, prow = _links(src, H, P.mean(1), wide); of = {c: links for c in range(n)}
    positions = [(P[r, c], _owner(H, of[c], prow, r)) for r in range(len(G)) for c in range(n)]
    faces = []; tiles = []; tris = 0
    for L in H['layers']:
        sel = np.isin(b.obj, L['object'])
        if not sel.any(): raise SystemExit(f"hanging {H['name']}: DR has no object {L['object']}")
        T, UV = b.T[sel], b.uv[sel]; tris += len(T); im = b.images[int(b.tex[sel][0])]; h, w = im.shape[:2]
        flat = T.reshape(-1); uv = UV.reshape(-1, 2); V = m.V[flat]
        def reads(p):
            d = np.linalg.norm(V - p, axis=1); k = d <= d.min() + 1.0
            return tuple(np.median(uv[k], axis=0) * (w, h) + np.array(L['shift'], float))
        t = L['tile']
        if isinstance(t, dict): tiles.append(dict(name=t['name'], rgb=im[..., :3].astype(float), ok=im[..., 3] > 0)); t = t['name']
        cols = list(L['columns']) if L['columns'] else list(range(n))
        for r in range(len(G) - 1):
            for a, c in zip(cols[:-1], cols[1:]):
                v = [(r, a), (r, c), (r + 1, c), (r + 1, a)]                       # turned so that its front is the side it is seen from
                if not L['front']: v = v[::-1]
                faces.append(dict(v=[vid(*x) for x in v], uv=[reads(G[x][y][0]) for x, y in v], tile=t, two=bool(L['two'])))
    return dict(name=H['name'], links=links, positions=positions, faces=faces, tiles=tiles, bias=int(H['bias']), dr=dict(triangles=tris))


def section_image(m, b, obj, sections, across, size, samples=4, mirror=False, least=0.5):
    """DR's object seen from its side, straight on, each section of its length on its own share of the lines of one image of
    `size` (w, h). Returns (rgb, ok): a texel is clear where the object covers less than `least` of it. Each line is centred on
    what the object covers there. mirror: one half only, the edge on the first column and the axis past the last one."""
    sel = b.obj == obj; T = b.T[sel]; UV0 = b.uv[sel]; im = b.images[int(b.tex[sel][0])]; ih, iw = im.shape[:2]
    P0 = m.V[T] - m.V[T].reshape(-1, 3).mean(0) * [1, 1, 0]
    w, h = size; lines = h // len(sections); rgb = np.zeros((h, w, 3)); ok = np.zeros((h, w), bool); q = (np.arange(samples) + 0.5) / samples
    for s, (z0, z1, *turn) in enumerate(sections):
        a = np.radians(turn[0] if turn else 0); c, n = np.cos(a), np.sin(a)
        X = P0[..., 0] * c - P0[..., 1] * n; A = np.stack([P0[..., 2], P0[..., 0] * n + P0[..., 1] * c], -1)
        d = (A[:, 1, 0] - A[:, 0, 0]) * (A[:, 2, 1] - A[:, 0, 1]) - (A[:, 2, 0] - A[:, 0, 0]) * (A[:, 1, 1] - A[:, 0, 1])
        k = np.abs(d) > 1e-6; X, UV, A, d = X[k], UV0[k], A[k], d[k]
        for y in range(lines):
            zs = z0 + (z1 - z0) * (y + q) / lines; cut = []
            for i, j in ((0, 1), (1, 2), (2, 0)):
                U, V = A[:, i], A[:, j]; t = (zs.mean() - U[:, 0]) / np.where(U[:, 0] == V[:, 0], np.inf, V[:, 0] - U[:, 0]); on = (t >= 0) & (t <= 1) & (U[:, 0] != V[:, 0])
                cut += list((U + (V - U) * t[:, None])[on, 1])
            mid = (max(cut) + min(cut)) / 2 if cut else 0.0
            for x in range(w):
                e = (mid + across * (1 - (1 if mirror else 2) * (x + q) / w))[None, :]
                z, e = (g.reshape(-1, 1) for g in np.broadcast_arrays(zs[:, None], e))
                l1 = ((z - A[:, 0, 0]) * (A[:, 2, 1] - A[:, 0, 1]) - (A[:, 2, 0] - A[:, 0, 0]) * (e - A[:, 0, 1])) / d
                l2 = ((A[:, 1, 0] - A[:, 0, 0]) * (e - A[:, 0, 1]) - (z - A[:, 0, 0]) * (A[:, 1, 1] - A[:, 0, 1])) / d
                l0 = 1 - l1 - l2; hit = (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6)
                f = np.where(hit, l0 * X[:, 0] + l1 * X[:, 1] + l2 * X[:, 2], -np.inf).argmax(1); got = hit.any(1)
                if got.mean() < least: continue
                i = np.arange(len(f))[got]; f = f[got]; t = l0[i, f, None] * UV[f, 0] + l1[i, f, None] * UV[f, 1] + l2[i, f, None] * UV[f, 2]
                p = im[np.floor(t[:, 1] * ih).astype(int) % ih, np.floor(t[:, 0] * iw).astype(int) % iw]
                rgb[s * lines + y, x] = p[:, :3].mean(0); ok[s * lines + y, x] = True
    return rgb, ok


def _crossed(src, H, b, m, move):
    C = np.array([r['at'] for r in H['rows']], float) + move; half = [float(r['half']) for r in H['rows']]; side = np.array([1.0, 0, 0])
    if len(H['reads']) != len(C) - 1: raise SystemExit(f"hanging {H['name']}: one section to read per strip")
    links, prow = _links(src, H, C, side); positions = []; faces = []; w, h = H['tile']['size']; lines = h // len(H['sections'])
    for k in range(2):
        for r in range(len(C)):
            t = C[min(r + 1, len(C) - 1)] - C[max(r - 1, 0)]; d = side if k else np.cross(t / np.linalg.norm(t), side)
            for s in (1, -1): positions.append((C[r] + s * half[r] * d / np.linalg.norm(d), _owner(H, links, prow, r)))
    n = 2 * len(C); axis = len(positions); mirror = bool(H['mirror'])
    if mirror: positions += [(C[r], _owner(H, links, prow, r)) for r in range(len(C))]
    for k in range(2):
        for r, s in enumerate(H['reads']):
            a = k * n + 2 * r; y0, y1 = s * lines, (s + 1) * lines - 1
            uv = [(0, y0), (w - 1, y0), (w - 1, y1), (0, y1)]; c = axis + r
            for v in ([a, c, c + 1, a + 2], [a + 1, c, c + 1, a + 3]) if mirror else ([a, a + 1, a + 3, a + 2],):
                faces.append(dict(v=v, uv=uv, tile=H['tile']['name'], two=True))
    rgb, ok = section_image(m, b, H['object'], H['sections'], float(H['across']), (w, h), int(H['samples']), mirror, float(H['least']))
    return dict(name=H['name'], links=links, positions=positions, faces=faces, tiles=[dict(name=H['tile']['name'], rgb=rgb, ok=ok)], bias=int(H['bias']),
                dr=dict(triangles=int((b.obj == H['object']).sum())))


def own_bones(log):
    """{engine's bone 22 or 23: the bone it hangs from} of the converter's log (its line `own:`)."""
    line = next((x for x in log.splitlines() if x.startswith('own:')), 'own:')
    return {int(a): int(b) for a, b in (x.split('<') for x in line[4:].split())}


def write_acc(path, model, things, parents=None):
    """The spring blocks of the accessory bones (<model>.acc, read by the game's mod: tools/ttt1/accessories.py).
    The converter chooses which of the engine's four accessory rows each bone goes to: found again in the converted
    model by the bone's offset and rest rotation. parents: {engine's bone 22 or 23: the bone it hangs from}, from the
    converter's log (own_bones). Returns {name: the engine's bone}."""
    sys.path[:0] = [str(HERE.parents[1] / 'ttt1'), str(HERE.parents[1] / 'ttt1' / 'model')]
    import accessories as ACC
    from fmt import row, nrows
    m = Path(model).read_bytes(); entries = {}; out = {}
    for t in things:
        if not t['spring']: continue
        hit = [b for b in ACC.BONES if ACC.PS1_ROW[b] < nrows(m) and list(row(m, ACC.PS1_ROW[b])[3:6]) == t['bone']['offset']
               and [x & 0xffff for x in row(m, ACC.PS1_ROW[b])[7:10]] == t['bone']['rotation']]
        if len(hit) != 1: raise SystemExit(f"{t['name']}: its bone is not one of the converted model's accessory rows ({hit})")
        entries[hit[0]] = (t['row'] - 6, (t['spring'] + [0] * 12)[:12], 0); out[t['name']] = hit[0]   # no bound
    Path(path).write_bytes(ACC.pack(entries, parents))
    return out
