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


def write_acc(path, model, things):
    """The spring blocks of the accessory bones (<model>.acc, read by the game's mod: tools/ttt1/accessories.py).
    The converter chooses which of the engine's four accessory rows each bone goes to: found again in the converted
    model by the bone's offset and rest rotation. Returns {name: the engine's bone}."""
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
    Path(path).write_bytes(ACC.pack(entries))
    return out
