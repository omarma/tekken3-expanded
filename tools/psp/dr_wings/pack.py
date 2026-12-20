#!/usr/bin/env python3
r"""The wings of a DR fighter for the built model: DR's shell brought down to the recipe's budget, in each pose the
model stores a list of positions for.

    python tools/psp/dr_wings/pack.py "Devil Jin c0"       writes DR_MODELS\wings\<fighter>-c<costume>\wings.json

Namco's own wings (Devil, Angel, True Ogre in TTT1) have no bone: they are the second row of the chest, a thin
closed shell per wing, and the row stores one list of positions per pose (folded, then the opening and the beat),
which the engine steps through. The built model does the same with DR's wings:

  - the shell of each wing is DR's own, reduced on DR's own vertices (reduce.py) to the budget the recipe gives ;
    the left wing is reduced, the right one is its mirror image, vertex for vertex ;
  - a list of positions is the wing as DR's bones pose it in one frame (shell.frames: the stance, then the frames of
    the soft-bone pack), seen from the chest: what moves with the chest stays where it rests ;
  - the rim of the reduced wing is moved outward on the image until its polygons cover every texel DR's wing shows
    (reduce.cover): a rim made of DR's own vertices is inscribed in DR's rim and cuts off what lies beyond each of
    its sides, while a polygon that passes DR's outline only reads clear texels there ;
  - in each list the kept vertices are moved so that the reduced faces, not their vertices, lie on DR's wing in that
    pose (reduce.fit): flat polygons strung between vertices of a rounded surface pass under it, and the wing came
    out smaller than DR's all round ;
  - each polygon reads DR's image where DR's vertices read it ; the texels DR's wing does not show are left clear, so
    a polygon that spans the gap between two feathers shows nothing there ;
  - a polygon of the front face and one of the back face on the same three vertices are one polygon, drawn from
    both sides ; every other polygon is seen from its own side only, as DR's and Namco's are ;
  - the engine orders a triangle by the depth of two of its corners, the first two given here ; they are the ends
    of its longest side, whose middle is the point of the triangle nearest to its centre. A feather is a triangle up
    to a metre long: ordered by its short side, it is ordered as if it lay at one of its ends (measured on Devil
    Jin, guard and frames of the moveset: pixels of the fighter drawn in the wrong order that show, 2.47 % as the
    polygons came, 1.96 % by their longest side, 2.57 % by their shortest) ;
  - polygons are shaded: a corner takes the normal of its face of the shell there (the front and the back of a
    vertex of the rim are lit apart), in the first list's pose. The format has one set of normals a row: the
    wings keep the light of the folded pose when they open, as Namco's do.

Recipe (dr/<fighter>/model/body.json, key "wings"):
    objects   words of the names of DR's two objects, the fighter's left wing first
    bones     DR's joints that pose the wings ; parent: the joint that carries them (the chest)
    budget    triangles a wing (chosen from the table of tools/psp/dr_wings/reduce.py: outline lost against budget)
    guard     weight of the stance among the frames the reduction is measured on ; every: one frame of the pack in
              so many is measured
    lost      the reduction's own (reduce.py): what an uncovered texel of DR costs, in millimetres
    lists     'stance': one list, the wings as the stance holds them ; 'flap': the poses the engine steps through
              when the fighter leaves the ground (below)
    bias      steps of the drawing order the wings are brought forward by
    fit       false: the kept vertices stay DR's own in every list (the reduced wing is then inscribed in DR's)
    cover     false: the rim stays on DR's own vertices on the image
    outward   how many times more it costs the fit to pass under DR's surface than over it (reduce.fit): the value
              that leaves the least of the outline wrong in the guard (missing or standing out), and among near
              equals the one that shares it most evenly (tools/psp/dr_wings/sheet.py gives both)

The flap. The engine plays the wings of a model with a state machine of the game's own (True Ogre's, which the mod
runs for the guests: src/tekken3_ttt1_hands.c, wings_step) and two tables of pose numbers in the game's data:

    0x80095888   poses 0 .. 16: the opening, two poses a frame while the fighter is in the air (8 frames), and the
                 same poses back, one a frame, when it lands (16 frames) ;
    0x8009589C   poses 16 .. 39: the beat, looped while it stays in the air ; every even pose is shown for two
                 frames, so the 24 poses of a loop last 35 frames.

So a model has 40 lists. Pose 0 is the stance. The beat of DR's pack is a loop too, of 24 frames for Devil Jin: pose
16 + k is its frame k (any other length is spread over the 24 poses). Poses 1 .. 15 are DR's opening, from the
stance to the first frame of the beat, spread evenly. DR beats its wings faster (24 frames a loop, not 35) and opens
them in 12 frames: the tempo is the engine's, the poses are DR's.

wings.json: the image the wings read and the texels they show, and per slot of the row (the left wing's vertices,
then their mirrors) its place on the image and its position in each list (DR's rest pose, millimetres) ; the
polygons on slots, counter-clockwise seen from outside, with the side they are seen from and a normal per corner ;
what the reduction costs. tools/psp/dr_paint/part.py reads it and refuses a file made with another recipe.
"""
from __future__ import annotations

import argparse, hashlib, json, sys, time
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'dr_body'), str(HERE.parent / 'study'), str(HERE.parent)]
import shape as SP
import dr_skeleton as SK

OUT = SP.DATA / 'wings'
VERSION = 10          # of this file's output: raised when what wings.json holds changes
DEFAULTS = dict(objects=('L_wing', 'R_wing'), bones=(111, 112, 113, 114, 115, 116), parent=3, budget=64, guard=0.6, every=3,
                lists='stance', bias=0, lost=None, fit=True, cover=True, outward=1.0)
MIRROR = np.array([-1.0, 1.0, 1.0])
OPENING = 16         # poses 1 .. OPENING lead from the stance to the first pose of the beat (the game's table 0x80095888)
BEAT = 24            # poses OPENING .. OPENING + BEAT - 1 are the beat's loop (0x8009589C)
TABLE_PAD = 8        # entries of pose 0 after the last pose: the engine counts a table's poses up to the first that repeats entry 0


def run_name(costume):
    name, c = costume.rsplit(' c', 1)
    return f'{SK.key(name)}-c{c}'


def settings(recipe):
    """The wing settings of a body recipe (None: the fighter has no wings to build)."""
    if not recipe or not recipe.get('wings'): return None
    W = dict(DEFAULTS); W.update({k: v for k, v in recipe['wings'].items() if not k.startswith('_')})
    unknown = set(W) - set(DEFAULTS)
    if unknown: raise SystemExit(f'recipe, wings: no setting named {sorted(unknown)}')
    return W


def signature(W):
    return hashlib.sha1(json.dumps([VERSION, {k: (list(v) if isinstance(v, (list, tuple)) else v) for k, v in sorted(W.items())}]).encode()).hexdigest()[:16]


def consistent(tri):
    """True when every edge of the triangles is walked as often one way as the other: a closed surface turned one
    way throughout (an edge may be walked twice each way: where the two faces of a thin shell touch)."""
    seen = {}
    for a, b, c in tri:
        for e in ((a, b), (b, c), (c, a)): seen[e] = seen.get(e, 0) + 1
    return all(n == seen.get((b, a), 0) for (a, b), n in seen.items())


def volume(P, tri):
    Q = P - P.mean(0)
    return float(sum(Q[a] @ np.cross(Q[b], Q[c]) for a, b, c in tri)) / 6


def build(costume, recipe, log=print):
    """Reduces the wings and poses them: the content of wings.json."""
    import sheets as SH
    import shell as WS, reduce as WR
    W = settings(recipe)
    if W is None: raise SystemExit(f'{costume}: its body recipe has no wings')
    M = SH.model(costume); body = SH.Body(M); first = min(W['bones'])
    L, Rw = WS.Shell(body, W['objects'][0], first), WS.Shell(body, W['objects'][1], first); to = L.mirror_of(Rw)
    if L.key != Rw.key: raise SystemExit(f'{costume}: the two wings do not read the same image')
    for sh in (L, Rw):
        if not consistent([tuple(int(x) for x in t) for t in sh.tri]): raise SystemExit(f'{sh.tag}: not a closed shell turned one way')
    out_ = 1.0 if volume(L.V, L.tri) > 0 else -1.0             # DR's turn: +1 when its triangles are counter-clockwise seen from outside
    log(f'{costume}: {len(L.tri)} triangles and {len(L.V)} positions a wing, image {L.size[0]} x {L.size[1]}, mirror images of each other')
    out = OUT / run_name(costume); out.mkdir(parents=True, exist_ok=True)
    cache = out / 'frames.npy'
    if cache.exists(): F = list(np.load(cache))
    else: F = WS.frames(M, list(W['bones'])); np.save(cache, np.array(F))
    log(f'{len(F)} frames: the stance, then {len(F) - 1} of the soft-bone pack')
    # the reduction, measured on the stance and on one frame of the pack in `every`, both wings (the right one mirrored)
    use = [0] + list(range(2, len(F), int(W['every']))); g = float(W['guard'])
    weight = [g] + [(1 - g) / (len(use) - 1)] * (len(use) - 1)
    P = [WS.in_parent(L, F[k], W['parent']) for k in use] + [(WS.in_parent(Rw, F[k], W['parent']) * MIRROR)[to] for k in use]
    t0 = time.time()
    kept, polys, ms = WR.ladder(L, np.array(P), weight + weight, [int(W['budget'])], **({'lost': float(W['lost'])} if W['lost'] else {}))[int(W['budget'])]
    log(f"reduced to {ms['triangles']} triangles on {ms['positions']} positions in {time.time() - t0:.0f} s: area lost {100 * ms['lost']:.1f} %, "
        f"off DR's surface {ms['mean']:.0f} mm on average, {ms['p95']:.0f} mm for 95 % of it")
    slot = {v: i for i, v in enumerate(kept)}; n = len(kept)
    # the places on the image: whole texels, as a polygon's corner stores them ; the rim pushed out to cover DR's wing
    w_, h_ = L.size; uv = np.array(L.uv, float); uv[kept] = np.clip(np.rint(uv[kept]), 0, [w_ - 1, h_ - 1]); covered = None
    if W['cover']:
        uv, c0, c1 = WR.cover(L, polys, uv, L.size); covered = (c0, c1)
        log(f"rim pushed out on the image: {100 * c0:.1f} % of the wing's area left uncovered -> {100 * c1:.1f} %")
    # polygons counter-clockwise seen from outside: a polygon keeps DR's turn (it lies the same way round on the image
    # as the triangles of DR's face it replaces) ; the mirror wing turns the other way
    left = []
    for (a, b, c), side in polys:
        a, b, c = (slot[int(x)] for x in ((a, b, c) if out_ > 0 else (a, c, b)))
        left.append(((a, b, c), side))
    right = [((a + n, c + n, b + n), side) for (a, b, c), side in left]
    # the lists of positions: left wing's kept vertices, then their mirrors on the right wing
    # each list: the frames of DR it is made of, [(frame, weight)] (two when it falls between two frames)
    between = lambda t, seq: [(seq[int(t)], 1.0)] if abs(t - round(t)) < 1e-6 else [(seq[int(t)], 1 - (t - int(t))), (seq[int(t) + 1], t - int(t))]
    if W['lists'] == 'stance': frames = [[(0, 1.0)]]; table = []
    elif W['lists'] == 'flap':
        spans = WS.pack_frames(M)
        if len(spans) != 2 or 1 + sum(spans) != len(F): raise SystemExit(f'{costume}: the pack of its wings is not an opening and a beat ({spans})')
        n_open, n_beat = spans; opening = list(range(n_open + 2)); beat = list(range(n_open + 1, n_open + 1 + n_beat)) + [n_open + 1]
        frames = [between(i * (len(opening) - 1) / OPENING, opening) for i in range(OPENING)]
        frames += [between(k * n_beat / BEAT, beat) for k in range(BEAT)]
        table = list(range(len(frames))) + [0] * TABLE_PAD
        log(f"flap: {len(frames)} lists: the stance, {OPENING - 1} poses of DR's opening ({n_open} frames), {BEAT} of its beat ({n_beat} frames)")
    else: raise SystemExit(f"recipe, wings: lists is 'stance' or 'flap', not {W['lists']}")
    lists = []; fitted = []
    for mix in frames:
        A = sum(w * WS.in_parent(L, F[k], W['parent']) for k, w in mix); B = sum(w * WS.in_parent(Rw, F[k], W['parent']) for k, w in mix)[to]   # the right wing in the left one's order
        if W['fit']:
            kw = dict(uv=uv, outward=float(W['outward']), turn=out_)
            (A2, a0, a1, ah), (B2, b0, b1, bh) = WR.fit(L, kept, polys, A, **kw), WR.fit(L, kept, polys, B * MIRROR, **kw)
            fitted.append((a0, a1, b0, b1, ah, bh)); lists.append(np.concatenate([A2, B2 * MIRROR]))
        else: lists.append(np.concatenate([A[kept], B[kept]]))
    if fitted:
        f = np.array(fitted); log(f"faces laid on DR's surface: root mean square distance {f[:, [0, 2]].mean():.1f} mm -> {f[:, [1, 3]].mean():.1f} mm ; on average {f[:, [4, 5]].mean():+.1f} mm over DR's surface")
    X = lists[0]
    def long_first(v):
        """The polygon turned so that its first two corners are the ends of its longest side."""
        a, b, c = v; L = [np.linalg.norm(X[a] - X[b]), np.linalg.norm(X[b] - X[c]), np.linalg.norm(X[c] - X[a])]; k = int(np.argmax(L))
        return (a, b, c) if k == 0 else (b, c, a) if k == 1 else (c, a, b)
    left = [(long_first(v), side) for v, side in left]; right = [(long_first(v), side) for v, side in right]
    # normals of the first list's pose: per face of the shell and per vertex, the sum of its polygons' (by their area)
    acc = {'front': np.zeros((2 * n, 3)), 'back': np.zeros((2 * n, 3))}; pn = []
    for (a, b, c), side in left + right:
        nn = np.cross(X[b] - X[a], X[c] - X[a]); pn.append(nn)
        for f in (('front', 'back') if side == 'both' else (side,)):
            for i in (a, b, c): acc[f][i] += nn if (f == 'front' or side != 'both') else -nn
    unit = lambda v: v / max(np.linalg.norm(v), 1e-12)
    polygons = []
    for ((a, b, c), side), nn in zip(left + right, pn):
        f = 'front' if side == 'both' else side
        polygons.append(dict(v=[a, b, c], side=side, n=[[round(float(x), 4) for x in unit(acc[f][i])] for i in (a, b, c)]))
    # checks: the reduced shell is closed (each edge twice, the polygons seen from both sides counted on each face),
    # and each polygon looks the way DR's face does where it lies
    def shell_edges(ps):
        e = {}
        for (a, b, c), side in ps:
            for _ in range(2 if side == 'both' else 1):
                for x in ((a, b), (b, c), (c, a)): e[frozenset(x)] = e.get(frozenset(x), 0) + 1
        return e
    open_edges = sum(1 for v in shell_edges(left).values() if v % 2)          # 4: where a polygon seen from both sides meets the two faces
    dn = np.cross(L.V[L.tri[:, 1]] - L.V[L.tri[:, 0]], L.V[L.tri[:, 2]] - L.V[L.tri[:, 0]]) * out_
    R0 = L.V[kept]; turned = 0; judged = 0
    for (a, b, c), side in left:
        f = side != 'back'; q = L.uv[[kept[a], kept[b], kept[c]]].mean(0)[None]
        nn = np.cross(R0[b] - R0[a], R0[c] - R0[a])
        for t in np.nonzero(L.front == f)[0]:
            if (WR.barycentric(q, L.uv[L.tri[t]]) >= -1e-9).all():
                judged += 1; turned += float(nn @ dn[t]) <= 0; break
    log(f'reduced shell: {open_edges} open edges ; {turned} of {judged} polygons judged look the other way than DR there')
    mask = WR.shown(L)
    return dict(
        costume=costume, signature=signature(W), settings={k: (list(v) if isinstance(v, tuple) else v) for k, v in W.items()},
        image=int(L.key), size=[int(L.size[0]), int(L.size[1])], shown=[''.join('1' if x else '0' for x in row) for row in mask],
        slots=2 * n, per_wing=n, dr=dict(triangles=int(len(L.tri)), positions=int(len(L.V))),
        uv=[[round(float(x), 3) for x in uv[v]] for v in kept] * 2,
        lists=[dict(frames=[[int(k), round(float(w), 4)] for k, w in mix], positions=[[round(float(x), 1) for x in p] for p in Xk]) for mix, Xk in zip(frames, lists)],
        table=table,
        polygons=polygons, bias=int(W['bias']),
        measures=dict(triangles=int(ms['triangles']), positions=int(ms['positions']), both_sides=sum(1 for _, s_ in left if s_ == 'both'),
                      area_lost=round(ms['lost'], 4), off_mean_mm=round(ms['mean'], 1), off_p95_mm=round(ms['p95'], 1), off_worst_mm=round(ms['worst'], 1),
                      open_edges=open_edges, turned=int(turned), judged=judged,
                      uncovered_before=round(covered[0], 4) if covered else None, uncovered=round(covered[1], 4) if covered else None,
                      rms_before_mm=round(float(np.array(fitted)[:, [0, 2]].mean()), 1) if fitted else None,
                      rms_after_mm=round(float(np.array(fitted)[:, [1, 3]].mean()), 1) if fitted else None,
                      over_surface_mm=round(float(np.array(fitted)[:, [4, 5]].mean()), 1) if fitted else None))


def load(costume, recipe):
    """wings.json of a costume, checked against the recipe (None: the recipe has no wings)."""
    W = settings(recipe)
    if W is None: return None
    f = OUT / run_name(costume) / 'wings.json'
    if not f.exists(): raise SystemExit(f'no wing file {f}: python tools/psp/dr_wings/pack.py "{costume}"')
    d = json.loads(f.read_text(encoding='utf-8'))
    if d.get('signature') != signature(W): raise SystemExit(f'{f}: made with another recipe: python tools/psp/dr_wings/pack.py "{costume}"')
    d['shown'] = np.array([[c == '1' for c in row] for row in d['shown']])
    return d


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('costume')
    a = ap.parse_args(argv)
    import build as BU
    d = build(a.costume, BU.load_recipe(a.costume)); out = OUT / run_name(a.costume)
    (out / 'wings.json').write_text(json.dumps(d, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
    m = d['measures']
    print(f"{a.costume}: {m['triangles']} triangles a wing on {m['positions']} positions ({m['both_sides']} seen from both sides), "
          f"{d['slots']} slots, {len(d['lists'])} list(s) -> {out / 'wings.json'}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
