#!/usr/bin/env python3
r"""Build referent of a Dark Resurrection fighter : which TTT1 model has the same frame and the same bulk.

    python tools/psp/study/physique.py measure          girths of every DR fighter and every TTT1 costume (cached)
    python tools/psp/study/physique.py rank             table on stdout, physique.json, a markdown ranking ; the twin check
    python tools/psp/study/physique.py sheets [name ..] one sheet per fighter with no TTT1 twin (default : all of them)
    python tools/psp/study/physique.py twins [name ..]  the same sheet for fighters that have a twin (the check by eye)
    python tools/psp/study/physique.py equivalents      how the common fighters changed from TTT1 to DR, per family, and
                                                       what the fighters with no TTT1 version would measure in TTT1
    python tools/psp/study/physique.py preview [name ..] DR as it is beside DR at those target girths (build-*.png)

A DR fighter with no TTT1 version is built from scratch by Namco's TTT1 rules ; the referent is the TTT1 model that
shows those rules on a body of the same build (number of rings, sides of the tubes, budget per part, cut of the
clothes). It lends no geometry.

Distances between a DR fighter (costume 0) and a TTT1 costume of the same sex :
- skeleton : RMS gap of six lengths (thigh, shoulder height, shoulder width, arm, forearm, head height), in mm ;
- build    : RMS gap of seven girths taken on the meshes, each divided by pi (a mean diameter), in mm : chest,
             waist, hips, upper arm, forearm, thigh, shin ;
- relative : the 13 measures together, each counted in deviations from the mean of its own game's human fighters
             of that sex. This is the one the ranking uses : a DR body is bigger all round than its TTT1 version,
             so millimetres send every DR man to TTT1's biggest ; what carries over is where a fighter stands
             among the fighters of its game.
Both models are measured in the same pose : DR's rest pose (a T-pose). A TTT1 model has no rest pose ; it is put in
DR's by giving each of its 18 bones the rest rotation of its DR joint (dr_skeleton.py : row = C x joint x Q), which
is also what shows that table right : a TTT1 model posed that way stands in a clean T-pose.
A girth is the perimeter of the convex hull of a plane cut : limbs at mid-bone, across the bone ; chest at 60 % of
the shoulder height above the hips, waist at 10 %, hips half-way down to the hip joints. Accessory bones (TTT1 rows
24 to 29, DR joints 111 and up) are left out, unless a limb has nothing else at the cut (trouser legs hung on
accessory bones) ; clothes are not : a coat is part of the build.

Data (outside the repository) : DR_MODELS\physique : measures-dr.json, measures-ttt1.json, physique.json, the markdown
ranking, sheets\. The TTT1 side reads the study's extraction (TTT1_STUDY).

Run with a Python that has numpy and Pillow.
"""
from __future__ import annotations

import functools, importlib.util, json, math, os, statistics, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(HERE.parent)]
import corpus as DC, draw as D, sheets as SH, dr_skeleton as SK

# the setup's work folder (tools/psp/dr_model_install.py Chain), unless DR_MODELS names another
OUT = Path(os.environ.get('DR_MODELS') or ROOT / 'workspace/ttt1-import/dr-models/dr-models') / 'physique'
KEYS = ['thigh', 'shoulder_height', 'shoulder_width', 'arm', 'forearm', 'head_height']
GIRTHS = ['chest', 'waist', 'hips', 'arm', 'forearm', 'thigh', 'shin']
# DR names whose TTT1 name is not the same word
TWIN = {'Wang': 'WAN', 'Roger Jr.': 'ROGER', 'Jack-5': 'GUN JACK'}
HUMAN = ('man', 'heavy man', 'woman')
FLIP = np.array([1.0, -1.0, -1.0])                    # TTT1 world <-> DR world (dr_skeleton.C_BASIS)
ARMS = {15, 16, 19, 20}                              # forearms and hands : never part of a trunk cut
# TTT1 names shown on a fighter's sheet whatever their rank : the same person, the same fighting style or the same form
ALSO = {'Devil Jin': ('JIN', 'DEVIL'), 'Asuka': ('JUN',), 'Jinpachi': ('HEIHACHI', 'TRUE OGRE'), 'Marduk': ('GUN JACK', 'JACK-2', 'P-JACK', 'KING'), 'Christie': ('EDDY',), 'Steve': ('BRUCE', 'KING')}
REF = 'Jin c0'                                        # any fighter : the rest rotations of the common joints are shared


@functools.lru_cache(maxsize=1)
def TC():
    """The TTT1 study's corpus module (it is also called `corpus` : loaded under another name)."""
    spec = importlib.util.spec_from_file_location('ttt1_corpus', ROOT / 'tools/ttt1/study/corpus.py')
    m = importlib.util.module_from_spec(spec); sys.modules['ttt1_corpus'] = m; spec.loader.exec_module(m)
    return m


# ---------------------------------------------------------------- the two models, in DR's world

@functools.lru_cache(maxsize=1)
def rest_rotations():
    """{TTT1 row: world rotation (TTT1 world)} of DR's rest pose."""
    B = np.array(DC.Model(REF).skel.B)
    return {r: SK.C_BASIS @ B[SK.JOINT[r]][:3, :3] @ SK.Q[r] for r in SK.ROWS}


def ttt1_world(TM, R, root=np.zeros(3)):
    """{row: (R, T)} of a TTT1 model for the world rotations R of its 18 bones (native_sheet.world without the
    pose decoding) ; second meshes share their bone's frame, accessory bones keep the file's rest rotation, and
    those the game swings (hair, tails, flaps) hang straight down."""
    import native_sheet as NS, simulate as SM
    from fmt import row, nrows
    from convert import ttt1_part_row
    m = TM.m; W = {0: (R[0], np.array(root, float))}; swing = TM.springs or {}
    def own(r):
        a = SM.vlist(m, r, True) if row(m, r)[10] else None
        return np.array([v[:3] for v in a['verts']], float).mean(0) if a and a['verts'] else None
    def get(r):
        if r in W: return W[r]
        if r in NS.SAME: W[r] = get(NS.SAME[r]); return W[r]
        w = row(m, r); p = w[6] & 0xff if w[6] >= 0 else 0
        pr = ttt1_part_row(p)
        if pr == r or pr >= nrows(m): pr = 0
        Rp, Tp = get(pr)
        Rw = R[r] if r in R else Rp @ NS.rotation(w[7:10], neg=False)
        if r - 6 in swing and own(r) is not None: Rw = NS.hang(Rw, own(r), 1.0)
        W[r] = (Rw, Tp + Rp @ np.array(w[3:6], float))
        return W[r]
    for r in range(nrows(m)): get(r)
    return W


class Posed:
    """Triangles of a model in DR's world (millimetres, y up, facing +z), ready for draw.render and for the cuts :
    P (m, 3, 3), uv (m, 3, 2), tex (m,), images, blend, trunk (m,) = neither forearm, hand nor accessory, body (m,) = not an
    accessory ; pts : the skeleton points the cuts start from."""
    def ground(s):
        """Feet on y = 0, hips on x = z = 0."""
        d = np.array([s.pts['hips'][0], s.P[s.body][..., 1].min(), s.pts['hips'][2]])
        s.P = s.P - d; s.pts = {k: v - d for k, v in s.pts.items()}; return s


def posed_with(m, V, S=None):
    """corpus.Mesh.posed for other rest positions V of the same vertices."""
    if S is None: return V
    Vh = np.concatenate([V, np.ones((len(V), 1))], 1)
    out = np.zeros((len(V), 3)); tot = np.zeros(len(V))
    for k in range(8):
        j = m.J[:, k]; w = m.W[:, k]; ok = (j >= 0) & (w > 0)
        if not ok.any(): continue
        Mx = S[np.where(ok, j, 0)]
        out += np.where(ok, w, 0)[:, None] * np.einsum('nij,nj->ni', Mx, Vh)[:, :3]; tot += np.where(ok, w, 0)
    out[tot <= 0] = V[tot <= 0]
    return out


def dr_posed(key, G=None, V=None):
    """A DR costume in the rest pose, or under the skin matrices G (the stance). V : other rest positions of its
    vertices (bulk_preview)."""
    M = SH.model(key); B = SH.Body(M); sk = M.skel; s = Posed()
    s.P = B.P(G) if V is None else posed_with(B.m, V, G)[B.T]; s.uv, s.tex, s.images, s.blend, s.holes = B.uv, B.tex, B.images, B.blend, False
    s.body = B.part != 'accessories'; s.trunk = s.body & ~np.isin(B.part, ('forearm', 'hands'))
    Bw = np.array(sk.B) if G is None else np.einsum('nij,njk->nik', G, np.array(sk.B))
    p = lambda j: Bw[j][:3, 3]
    s.pts = dict(hips=p(1), head=p(6), shR=p(8), elR=p(9), wrR=p(10), shL=p(12), elL=p(13), wrL=p(14),
                 hipR=p(15), knR=p(16), anR=p(17), hipL=p(18), knL=p(19), anL=p(20))
    s.Bw = Bw; s.name = key
    return s


def ttt1_posed(c, R=None, root=np.zeros(3), textured=True):
    """A TTT1 costume with the world rotations R of its 18 bones (TTT1 world ; default : DR's rest pose).
    textured=False skips the texture pages (the cuts do not need them)."""
    import simulate as SM
    from fmt import prim_verts
    from tex import vram_from_tims, page_image, PAL_Y
    TM = TC().Model(c); R = R or rest_rotations()
    W = ttt1_world(TM, R, root)
    order = [(r, None) for r in range(1, TM.n) if TM.active(r) and TM.rows[r - 1][12] > 2]
    geo = SM.assemble(order, TM.m, ttt1=True, variants=None,
                      xform=lambda r: ((W[r][0] * 4096).tolist(), W[r][1].tolist(), 0, 0, 1))
    P, UV, T, rows = [], [], [], []; mats = {}; vram = None
    for r, _ in order:
        ms = TM.materials(r); j = 0
        for k, fl in enumerate(TM.polys_raw(r)):
            for rec in fl:
                slots = prim_verts(k, rec); Q = [geo[r][x] for x in slots]
                mat, uv = (ms[j][1], ms[j][2]) if j < len(ms) else (None, None); j += 1
                if mat is None or None in Q or None in uv: continue
                if mat not in mats:
                    vram = vram or (vram_from_tims(TM.tex) if textured else None)
                    mats[mat] = (len(mats), np.array(page_image(vram, mat >> 16, mat & 0xffff, PAL_Y)) if textured else None)
                for a, b, e in ([(0, 1, 2)] if k in (0, 2) else [(0, 1, 2), (1, 3, 2)]):
                    P.append([Q[a], Q[b], Q[e]]); UV.append([uv[a], uv[b], uv[e]]); T.append(mats[mat][0]); rows.append(r)
    s = Posed(); s.P = np.array(P, float) * FLIP; s.uv = (np.array(UV, float) + 0.5) / 256.0; s.tex = np.array(T, int)
    s.images = [im for _, im in sorted(mats.values(), key=lambda x: x[0])]; s.blend = np.zeros(len(P), int); s.holes = True
    rows = np.array(rows); s.rows = rows
    s.body = rows < 24; s.trunk = s.body & ~np.isin(rows, list(ARMS))
    t = lambda r: W[r][1] * FLIP
    s.pts = dict(hips=t(0), head=t(21), shR=t(14), elR=t(15), wrR=t(16), shL=t(18), elL=t(19), wrL=t(20),
                 hipR=t(7), knR=t(8), anR=t(9), hipL=t(10), knL=t(11), anL=t(12))
    s.W = W; s.name = f"{c['name'].title()} v{c['variant']}"; s.scale = TM.scale
    return s


# ---------------------------------------------------------------- cuts

def cut(P, o, n):
    """Points where the plane (point o, normal n) crosses the edges of the triangles P (m, 3, 3)."""
    d = (P - o) @ n; out = []
    for a, b in ((0, 1), (1, 2), (2, 0)):
        da, db = d[:, a], d[:, b]; x = (da * db < 0)
        if x.any():
            t = (da[x] / (da[x] - db[x]))[:, None]
            out.append(P[x, a] + t * (P[x, b] - P[x, a]))
    return np.concatenate(out) if out else np.zeros((0, 3))


def hull_perimeter(Q):
    """Perimeter of the convex hull of 2D points."""
    pts = sorted(set(map(tuple, np.round(Q, 3))))
    if len(pts) < 3: return 0.0
    def half(ps):
        h = []
        for p in ps:
            while len(h) >= 2 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0: h.pop()
            h.append(p)
        return h
    H = half(pts)[:-1] + half(pts[::-1])[:-1]
    return float(sum(math.dist(H[i], H[(i + 1) % len(H)]) for i in range(len(H))))


def girths(s):
    """The seven girths of a model in the rest pose, and the width and depth of the three trunk cuts."""
    p = s.pts; out = {}
    for name, a, b, leg in (('arm', 'sh', 'el', False), ('forearm', 'el', 'wr', False), ('thigh', 'hip', 'kn', True), ('shin', 'kn', 'an', True)):
        v = []
        for side in 'RL':
            A, B = p[a + side], p[b + side]; L = np.linalg.norm(B - A); n = (B - A) / L; mid = (A + B) / 2
            for sel in (s.body, slice(None)):         # nothing there : the limb is dressed by accessory bones (trouser legs)
                X = cut(s.P[sel], mid, n)
                r = X - mid; r = r - np.outer(r @ n, n)
                keep = np.linalg.norm(r, axis=1) <= 0.5 * L
                if leg: keep &= (X[:, 0] - p['hips'][0]) * (mid[0] - p['hips'][0]) > 0      # its own side of the body
                if keep.sum() >= 3: break
            if keep.sum() < 3: continue
            u = np.cross(n, [0.0, 0.0, 1.0]); u = u / np.linalg.norm(u) if np.linalg.norm(u) > 1e-6 else np.array([1.0, 0, 0])
            w = np.cross(n, u)
            v.append(hull_perimeter(np.stack([r[keep] @ u, r[keep] @ w], 1)))
        out[name] = round(float(np.mean(v)), 1) if v else 0.0
    hy = p['hips'][1]; sh = (p['shR'][1] + p['shL'][1]) / 2 - hy; half = abs(p['shL'][0] - p['shR'][0]) / 2
    drop = hy - (p['hipR'][1] + p['hipL'][1]) / 2
    for name, y in (('chest', hy + 0.60 * sh), ('waist', hy + 0.10 * sh), ('hips', hy - 0.5 * drop)):
        for sel in (s.trunk, slice(None)):                    # nothing there : a skirt hung on accessory bones
            X = cut(s.P[sel], np.array([0.0, y, 0.0]), np.array([0.0, 1.0, 0.0]))
            X = X[np.abs(X[:, 0] - p['hips'][0]) <= half] if len(X) else X
            if len(X) >= 3: break
        if len(X) < 3: out[name] = 0.0; continue
        out[name] = round(hull_perimeter(X[:, [0, 2]]), 1)
        out[name + '_width'] = round(float(np.ptp(X[:, 0])), 1); out[name + '_depth'] = round(float(np.ptp(X[:, 2])), 1)
    return out


def skeleton_lengths(s):
    p = s.pts; d = lambda a, b: float(np.linalg.norm(p[a] - p[b]))
    return dict(thigh=round(d('hipR', 'knR')), shin=round(d('knR', 'anR')), shoulder_height=round(float(p['shR'][1] - p['hips'][1])),
                shoulder_width=round(abs(float(p['shL'][0] - p['shR'][0]))), arm=round(d('shR', 'elR')), forearm=round(d('elR', 'wrR')),
                head_height=round(float(p['head'][1] - p['hips'][1])), height=round(float(s.P[s.body][..., 1].max() - s.P[s.body][..., 1].min())))


def measure():
    OUT.mkdir(parents=True, exist_ok=True)
    dr = []
    for name, cs in SK.fighters().items():
        c = cs[0]; s = dr_posed(c['key'])
        dr.append(dict(name=name, family=c['family'], scale=round(float(SH.model(c['key']).skel.scale), 4),
                       skeleton=skeleton_lengths(s), girths=girths(s)))
        print('DR  ', name, dr[-1]['girths'], flush=True)
    (OUT / 'measures-dr.json').write_text(json.dumps(dr, indent=1), encoding='utf-8')
    tt = []
    for c in TC().costumes():
        s = ttt1_posed(c, textured=False)
        tt.append(dict(name=c['name'], variant=c['variant'], slot=c['slot'], kind=c['kind'], scale=s.scale / 100,
                       skeleton=skeleton_lengths(s), girths=girths(s)))
        print('TTT1', c['name'], c['variant'], tt[-1]['girths'], flush=True)
    (OUT / 'measures-ttt1.json').write_text(json.dumps(tt, indent=1), encoding='utf-8')


# ---------------------------------------------------------------- ranking

def load():
    """(DR measures, TTT1 measures) ; a TTT1 costume with a cut that found nothing is left out (one : Unknown v7)."""
    dr = json.loads((OUT / 'measures-dr.json').read_text(encoding='utf-8'))
    tt = json.loads((OUT / 'measures-ttt1.json').read_text(encoding='utf-8'))
    return dr, [t for t in tt if all(t['girths'].get(k, 0) > 0 for k in GIRTHS)]


def rms(a, b, keys, k=1.0):
    return math.sqrt(sum(((a[x] - b[x]) * k) ** 2 for x in keys) / len(keys))


def vector(m):
    return np.array([m['skeleton'][k] for k in KEYS] + [m['girths'][k] / math.pi for k in GIRTHS], float)


def populations(dr, tt):
    """Mean and deviation of the 13 measures over the human fighters of each sex, in each game : {(game, female)}."""
    out = {}
    for game, pop, fam in (('dr', dr, 'family'), ('ttt1', tt, 'kind')):
        for female in (False, True):
            V = np.array([vector(m) for m in pop if m[fam] in HUMAN and (m[fam] == 'woman') == female])
            out[game, female] = (V.mean(0), V.std(0) + 1e-9)
    return out


def distances(d, t, pop=None):
    """skeleton, build, both : millimetres. relative : the same 13 measures, each counted in deviations from the
    mean of its own game (same sex) : where the fighter stands among its game's fighters, not its size in
    millimetres. DR bodies are bigger all round than their TTT1 versions ; in millimetres every DR man lands on
    TTT1's biggest."""
    sk = rms(d['skeleton'], t['skeleton'], KEYS); bu = rms(d['girths'], t['girths'], GIRTHS, 1 / math.pi)
    out = dict(skeleton=sk, build=bu, both=math.sqrt((sk * sk + bu * bu) / 2))
    if pop:
        f = d['family'] == 'woman'; (md, sd), (mt, st) = pop['dr', f], pop['ttt1', f]
        out['relative'] = float(np.sqrt(np.mean(((vector(d) - md) / sd - (vector(t) - mt) / st) ** 2)))
    return out


def ranking(metric='relative'):
    """Per DR fighter : the TTT1 costumes of its sex by distance, and the rank of its twin among the TTT1 names (a
    name's distance is its closest costume's)."""
    dr, tt = load(); rows = []; pop = populations(dr, tt)
    for d in dr:
        female = d['family'] == 'woman'
        cands = [(distances(d, t, pop), t) for t in tt if (t['kind'] == 'woman') == female]
        cands.sort(key=lambda x: x[0][metric])
        names = []
        for dist, t in cands:
            if t['name'] not in names: names.append(t['name'])
        twin = TWIN.get(d['name'], d['name'].upper()); twin = twin if twin in names else None
        best_twin = next(((dist, t) for dist, t in cands if t['name'] == twin), None)
        rows.append(dict(name=d['name'], family=d['family'], scale=d['scale'], skeleton=d['skeleton'], girths=d['girths'], twin=twin,
                         twin_rank=names.index(twin) + 1 if twin else None,
                         twin_gap={k: round(v, 2) for k, v in best_twin[0].items()} if best_twin else None,
                         nearest=[dict(name=t['name'], variant=t['variant'], slot=t['slot'], kind=t['kind'], scale=t['scale'],
                                       **{k: round(v, 2) for k, v in dist.items()}, girths=t['girths'], lengths=t['skeleton'])
                                  for dist, t in cands[:24]]))
    return rows


def twin_check(rows):
    tw = [r for r in rows if r['twin'] and r['family'] in HUMAN]
    return dict(twins=len(tw), first=sum(r['twin_rank'] == 1 for r in tw), top3=sum(r['twin_rank'] <= 3 for r in tw),
                ranks={r['name']: r['twin_rank'] for r in tw})


def rank():
    res = {m: ranking(m) for m in ('skeleton', 'build', 'both', 'relative')}
    checks = {m: twin_check(r) for m, r in res.items()}
    for m, k in checks.items():
        print(f"{m:9}: {k['twins']} human twins, twin first {k['first']}, in the first three {k['top3']} ; ranks {k['ranks']}")
    rows = res['relative']
    (OUT / 'physique.json').write_text(json.dumps(dict(checks=checks, rows=rows), ensure_ascii=False, indent=1), encoding='utf-8')
    L = ['| DR fighter | family | scale | TTT1 twin: rank (skeleton mm / build mm / both mm / relative) | gap to the twin (skeleton mm, build mm, relative) | nearest in relative terms (gap) |',
         '|---|---|---:|---|---:|---|']
    by = {m: {r['name']: r for r in res[m]} for m in res}
    for r in rows:
        tw = '—' if not r['twin'] else f"{r['twin'].title()} : {by['skeleton'][r['name']]['twin_rank']} / {by['build'][r['name']]['twin_rank']} / {by['both'][r['name']]['twin_rank']} / {r['twin_rank']}"
        gap = '—' if not r['twin'] else f"{r['twin_gap']['skeleton']:.0f}, {r['twin_gap']['build']:.0f}, {r['twin_gap']['relative']:.2f}"
        seen = []; near = []
        for n in r['nearest']:
            if n['name'] in seen: continue
            seen.append(n['name']); near.append(f"{n['name'].title()} v{n['variant']} ({n['relative']:.2f})")
        L.append(f"| {r['name']} | {r['family']} | {r['scale']:g} | {tw} | {gap} | {', '.join(near[:4])} |")
    (OUT / 'ranking.md').write_text('\n'.join(L) + '\n', encoding='utf-8')
    for r in rows:
        print('%-11s %-11s twin %s rank %s | %s' % (r['name'], r['family'], r['twin'], r['twin_rank'],
              ', '.join('%s v%d %.2f (%.0f/%.0f)' % (n['name'], n['variant'], n['relative'], n['skeleton'], n['build']) for n in r['nearest'][:5])))
    return rows


# ---------------------------------------------------------------- what a DR body would be in TTT1

# measure -> how to read it from a record of measures-*.json
EQ = {'scale': lambda m: m['scale'] * 100,
      'height': lambda m: m['skeleton']['height'],
      'legs': lambda m: m['skeleton']['thigh'] + m['skeleton']['shin'],
      'head_height': lambda m: m['skeleton']['head_height'],
      'shoulder_width': lambda m: m['skeleton']['shoulder_width'],
      'upper_arm': lambda m: m['skeleton']['arm'],
      'forearm': lambda m: m['skeleton']['forearm'],
      'trunk': lambda m: (m['girths']['chest'] + m['girths']['waist'] + m['girths']['hips']) / 3,
      'arm_girth': lambda m: m['girths']['arm'],
      'forearm_girth': lambda m: m['girths']['forearm'],
      'thigh_girth': lambda m: m['girths']['thigh']}
EQ_FR = {'scale': 'scale', 'height': 'height', 'legs': 'leg (bones)', 'head_height': 'head height', 'shoulder_width': 'shoulder width',
         'upper_arm': 'arm (bone)', 'forearm': 'forearm (bone)', 'trunk': 'trunk girth', 'arm_girth': 'arm girth',
         'forearm_girth': 'forearm girth', 'thigh_girth': 'thigh girth'}
EQ_GROUP = {'man': 'man', 'heavy man': 'heavy man', 'woman': 'woman', 'creature': 'man'}
EQ_AS = {'Jinpachi': 'heavy man'}                    # a creature of the heavy men's build


def equivalents():
    """How much each fighter both games have changed from TTT1 to DR (first costume of each), the median change per
    family, and what the fighters with no TTT1 version would measure in TTT1 if they had changed as much : DR's
    measure divided by the family's median ratio. -> equivalents.json and a markdown table"""
    dr, tt = load(); first = {}
    for t in tt: first.setdefault(t['name'], t)
    pairs = []
    for d in dr:
        tw = TWIN.get(d['name'], d['name'].upper())
        if d['family'] in HUMAN and tw in first:
            pairs.append((d, first[tw], {k: f(d) / f(first[tw]) for k, f in EQ.items()}))
    med = {}
    for fam in HUMAN:
        rs = [r for d, t, r in pairs if d['family'] == fam]
        med[fam] = dict(n=len(rs), **{k: statistics.median(r[k] for r in rs) for k in EQ})
    # the seven girths one by one : what C2 aims at (decision of 2026-11-20 : bulk goes back to TTT1's, bones stay DR's)
    gm = {fam: {g: statistics.median(d['girths'][g] / t['girths'][g] for d, t, r in pairs if d['family'] == fam) for g in GIRTHS} for fam in HUMAN}
    pc = lambda x: f"{100 * (x - 1):+.0f} %"
    L = ['### Each fighter both games have, from TTT1 to DR (first costume of both games)', '',
         '| fighter | family | scale TTT1 → DR | ' + ' | '.join(EQ_FR[k] for k in EQ if k != 'scale') + ' |', '|---|---|---|' + '---:|' * (len(EQ) - 1)]
    for d, t, r in sorted(pairs, key=lambda x: -x[2]['trunk']):
        L.append(f"| {d['name']} | {d['family']} | {t['scale'] * 100:.0f} → {d['scale'] * 100:g} | " + ' | '.join(pc(r[k]) for k in EQ if k != 'scale') + ' |')
    L += ['', '### Median change per family', '', '| family | fighters | ' + ' | '.join(EQ_FR[k] for k in EQ) + ' |', '|---|---:|' + '---:|' * len(EQ)]
    for fam in HUMAN: L.append(f"| {fam} | {med[fam]['n']} | " + ' | '.join(pc(med[fam][k]) for k in EQ) + ' |')
    L += ['', '### The fighters with no TTT1 version: DR measure → TTT1 equivalent', '',
          '| fighter | change applied | ' + ' | '.join(EQ_FR[k] for k in ('scale', 'height', 'upper_arm', 'trunk', 'arm_girth', 'forearm_girth')) + ' |', '|---|---|' + '---|' * 6]
    out = []
    for d in dr:
        tw = TWIN.get(d['name'], d['name'].upper())
        if tw in first or d['family'] not in EQ_GROUP: continue
        fam = EQ_AS.get(d['name'], EQ_GROUP[d['family']]); m = med[fam]
        e = {k: f(d) / m[k] for k, f in EQ.items()}
        out.append(dict(name=d['name'], family=d['family'], as_family=fam, dr={k: round(f(d), 1) for k, f in EQ.items()}, ttt1={k: round(v, 1) for k, v in e.items()},
                        girths={g: dict(dr=d['girths'][g], ratio=round(gm[fam][g], 4), target=round(d['girths'][g] / gm[fam][g])) for g in GIRTHS}))
        L.append(f"| {d['name']} | {fam} | " + ' | '.join(f"{EQ[k](d):.0f} → {e[k]:.0f}" for k in ('scale', 'height', 'upper_arm', 'trunk', 'arm_girth', 'forearm_girth')) + ' |')
    FR = dict(chest='chest', waist='waist', hips='hips', arm='arm', forearm='forearm', thigh='thigh', shin='shin')
    L += ['', '### Girths aimed at for the fighters with no TTT1 version (DR girth → target)', '',
          '| fighter | ' + ' | '.join(FR[g] for g in GIRTHS) + ' |', '|---|' + '---|' * len(GIRTHS)]
    for o in out: L.append(f"| {o['name']} | " + ' | '.join(f"{o['girths'][g]['dr']:.0f} → {o['girths'][g]['target']}" for g in GIRTHS) + ' |')
    L += ['', '| family | ' + ' | '.join(FR[g] for g in GIRTHS) + ' |', '|---|' + '---:|' * len(GIRTHS)]
    for fam in HUMAN: L.append(f"| {fam}, from TTT1 to DR | " + ' | '.join(pc(gm[fam][g]) for g in GIRTHS) + ' |')
    (OUT / 'equivalents.md').write_text('\n'.join(L) + '\n', encoding='utf-8')
    (OUT / 'equivalents.json').write_text(json.dumps(dict(pairs=[dict(name=d['name'], family=d['family'], ratios={k: round(v, 4) for k, v in r.items()}) for d, t, r in pairs],
                                                           medians=med, girth_medians=gm, fighters=out), ensure_ascii=False, indent=1), encoding='utf-8')
    print(OUT / 'equivalents.md')


# ---------------------------------------------------------------- what the target girths look like

LIMB = {('arm', 'D'): (8, 9, 'arm'), ('arm', 'G'): (12, 13, 'arm'), ('forearm', 'D'): (9, 10, 'forearm'), ('forearm', 'G'): (13, 14, 'forearm'),
        ('thighs', 'D'): (15, 16, 'thigh'), ('thighs', 'G'): (18, 19, 'thigh'), ('tibias', 'D'): (16, 17, 'shin'), ('tibias', 'G'): (19, 20, 'shin')}
TRUNK = ('torso', 'pelvis', 'shoulders')


def bulk_preview(key, factor):
    """Rest positions of a DR costume's vertices with its bulk brought to the target girths : each limb scaled across
    its bone by factor[girth], the trunk scaled about the vertical through the hips by a factor that runs from the
    hips' through the waist's to the chest's and back to 1 at the shoulders (the shoulder joints do not move). A
    vertex on several joints takes the weighted mean of what each would do to it ; hands, feet and head are left
    alone ; a costume's own bones follow the part they hang from. A preview of the numbers, not the C2 build."""
    M = SH.model(key); m = M.mesh(2); sk = M.skel; par = sk.par; B = np.array(sk.B); p = lambda j: B[j][:3, 3]
    hips = p(1); sh = (p(8)[1] + p(12)[1]) / 2 - hips[1]; drop = hips[1] - (p(15)[1] + p(18)[1]) / 2
    ys = [hips[1] - 0.5 * drop, hips[1] + 0.10 * sh, hips[1] + 0.60 * sh, hips[1] + sh]
    fs = [factor['hips'], factor['waist'], factor['chest'], 1.0]
    V = m.V; out = np.zeros_like(V); tot = np.zeros(len(V))
    def moved(j):
        a = DC.anchor(int(j), par); part = DC.part_of(a, par); side = DC.side_of(a, par)
        if (part, side) in LIMB:
            j0, j1, g = LIMB[part, side]; n = p(j1) - p(j0); n = n / np.linalg.norm(n)
            r = V - p(j0); along = np.outer(r @ n, n)
            return p(j0) + along + (r - along) * factor[g]
        if part in TRUNK:
            f = np.interp(V[:, 1], ys, fs)[:, None]
            W = V.copy(); W[:, [0, 2]] = hips[[0, 2]] + (V[:, [0, 2]] - hips[[0, 2]]) * f
            return W
        return V
    cache = {}
    for k in range(8):
        j = m.J[:, k]; w = m.W[:, k]
        for jj in np.unique(j[(j >= 0) & (w > 0)]):
            if jj not in cache: cache[jj] = moved(jj)
            sel = (j == jj) & (w > 0)
            out[sel] += w[sel][:, None] * cache[jj][sel]; tot[sel] += w[sel]
    out[tot > 0] /= tot[tot > 0][:, None]; out[tot <= 0] = V[tot <= 0]
    return out


def preview(names, size=(560, 640)):
    """One sheet per fighter with no TTT1 version : DR as it is beside DR at the target girths (equivalents), in the
    rest pose from the front and in the stance from three quarters, the outline of DR as it is in gold over the
    target. The girths of the previewed body are measured again : the label gives what was reached."""
    E = json.loads((OUT / 'equivalents.json').read_text(encoding='utf-8'))['fighters']
    (OUT / 'sheets').mkdir(parents=True, exist_ok=True)
    FR = dict(chest='chest', waist='waist', hips='hips', arm='arm', forearm='forearm', thigh='thigh', shin='shin')
    for e in E:
        if names and e['name'] not in names: continue
        key = f"{e['name']} c0"; fac = {g: e['girths'][g]['target'] / e['girths'][g]['dr'] for g in GIRTHS}
        V2 = bulk_preview(key, fac)
        a = dr_posed(key).ground(); b = dr_posed(key, V=V2).ground()
        got = girths(b); was = girths(a)
        scale, centre = D.fit(a.P[a.body], size, yaw=0)
        ghost = D.render(a.P[a.body], size, scale, centre, colour=np.zeros((int(a.body.sum()), 3)), ss=1, yaw=0)
        line = lambda gs: ' · '.join(f"{FR[g]} {gs[g]:.0f}" for g in GIRTHS)
        cells = [(cell(a, size, scale, centre), f"DR as it is · {line(was)}"),
                 (cell(b, size, scale, centre, ghost=ghost), 'target · ' + ' · '.join(f"{FR[g]} {got[g]:.0f} ({e['girths'][g]['target']})" for g in GIRTHS))]
        G = stance(e['name'])
        if G is not None:
            ga = dr_posed(key, G); gb = dr_posed(key, G, V2); yaw = 30
            s2, c2 = D.fit(ga.P[ga.body], size, yaw=yaw)
            gh = D.render(ga.P[ga.body], size, s2, c2, colour=np.zeros((int(ga.body.sum()), 3)), ss=1, yaw=yaw)
            cells += [(cell(ga, size, s2, c2, yaw=yaw), 'DR as it is, in its stance'), (cell(gb, size, s2, c2, yaw=yaw, ghost=gh), 'target, in the same stance · gold = outline of DR as it is')]
        from PIL import Image, ImageDraw
        cols, pad, lh, th = len(cells), 10, 44, 48
        W = cols * (size[0] + pad) + pad; H = size[1] + lh + 2 * pad + th
        out = Image.new('RGB', (W, H), D.BG); d = ImageDraw.Draw(out)
        d.text((pad, 8), f"Target build · {e['name']} · DR's bones, bulk brought to the TTT1 equivalent ({e['as_family']}) · gold = outline of DR as it is", font=D.font(22), fill=D.INK)
        f = D.font(12)
        for i, (im, lab) in enumerate(cells):
            x = pad + i * (size[0] + pad); y = th + pad
            d.rectangle([x, y, x + size[0] - 1, y + size[1] - 1], fill=D.PANEL); out.paste(im, (x, y), im)
            a_, _, b_ = lab.partition(' · ')
            d.text((x + 4, y + size[1] + 4), a_, font=f, fill=D.GOLD)
            if b_: d.text((x + 4, y + size[1] + 22), b_, font=D.font(11), fill=D.INK)
        fn = OUT / 'sheets' / f"build-{SK.key(e['name'])}.png"
        out.save(fn); print(fn, out.size, {g: (round(got[g]), e['girths'][g]['target']) for g in GIRTHS}, flush=True)


# ---------------------------------------------------------------- sheets

def outline(mask):
    """Edge pixels of a boolean mask."""
    m = np.asarray(mask); e = np.zeros_like(m)
    e[1:-1, 1:-1] = m[1:-1, 1:-1] & ~(m[:-2, 1:-1] & m[2:, 1:-1] & m[1:-1, :-2] & m[1:-1, 2:])
    return e


def cell(s, size, scale, centre, yaw=0, ghost=None):
    """A model textured ; ghost : another model's rendered cell (same view) whose outline is drawn over, in gold."""
    from PIL import Image
    im = D.render(s.P, size, scale, centre, uv=s.uv, tex=s.tex, images=s.images, blend=s.blend, holes=s.holes, yaw=yaw)
    if ghost is not None:
        a = np.array(im); e = outline(np.array(ghost)[..., 3] > 127)
        e = e | np.roll(e, 1, 0) | np.roll(e, 1, 1)
        a[e] = (255, 210, 90, 255); im = Image.fromarray(a, 'RGBA')
    return im


BONES = (('hips', 'head'), ('shR', 'shL'), ('shR', 'elR'), ('elR', 'wrR'), ('shL', 'elL'), ('elL', 'wrL'),
         ('hipR', 'hipL'), ('hipR', 'knR'), ('knR', 'anR'), ('hipL', 'knL'), ('knL', 'anL'))
CYAN = (90, 230, 255)


def bones(im, s, scale, centre, colour, yaw=0):
    """The skeleton points of a model drawn over its cell : hips to head, shoulder joints, elbows, wrists, hip
    joints, knees, ankles."""
    from PIL import ImageDraw
    d = ImageDraw.Draw(im); w, h = im.size
    def xy(k):
        v = D.view(np.asarray(s.pts[k], float), yaw=yaw) - centre
        return (v[0] * scale + w / 2, v[1] * scale + h / 2)
    for a, b in BONES: d.line([xy(a), xy(b)], fill=colour + (255,), width=2)
    for k in s.pts:
        x, y = xy(k); d.ellipse([x - 3, y - 3, x + 3, y + 3], fill=colour + (255,), outline=(0, 0, 0, 255))
    return im


def stance(name):
    """(skin matrices, posed joints) of the DR fighter's Practice stance."""
    M = SH.model(f'{name} c0'); G = SK.guard_matrices(M)
    return G


def ttt1_in_stance(c, dr):
    """A TTT1 costume under the rotations of a DR fighter's stance : each bone its DR joint's, the chest fitted on
    the shoulders and head (dr_skeleton.chest_fit), standing where the DR fighter stands."""
    from fmt import row
    TM = TC().Model(c); Wd = dr.Bw
    R = {r: SK.C_BASIS @ Wd[SK.JOINT[r]][:3, :3] @ SK.Q[r] for r in SK.ROWS}
    S = dict(bones=[dict(row=r, offset=list(row(TM.m, r)[3:6])) for r in SK.ROWS])
    R[1] = SK.chest_fit(S, Wd)
    s = ttt1_posed(c, R, SK.C_BASIS @ Wd[1][:3, 3])
    floor = dr.P[dr.body][..., 1].min()
    d = np.array([0.0, s.P[s.body][..., 1].min() - floor, 0.0]); s.P = s.P - d
    return s


def sheet_for(r, size=(430, 560), n=4):
    """One sheet : the DR fighter and its n nearest TTT1 costumes (one per name), in the rest pose from the front with
    the DR outline and skeleton (gold) and its own skeleton (cyan) over each, and in the DR fighter's stance from
    three quarters. One scale for the whole sheet."""
    by = {(c['name'], c['variant']): c for c in TC().costumes()}
    seen = []; near = []
    for x in r['nearest']:
        if x['name'] in seen: continue
        seen.append(x['name']); near.append(x)
    near = near[:n]
    if r['name'] in ALSO:                                    # outside the fighter's sex too (a fighter may play another's moves)
        drm, ttm = load(); d = next(x for x in drm if x['name'] == r['name']); pop = populations(drm, ttm)
        for nm in ALSO[r['name']]:
            if nm in [x['name'] for x in near]: continue
            t = min((t for t in ttm if t['name'] == nm), key=lambda t: distances(d, t, pop)['relative'])
            near.append(dict(name=t['name'], variant=t['variant'], slot=t['slot'], kind=t['kind'], scale=t['scale'],
                             **{k: round(v, 2) for k, v in distances(d, t, pop).items()}, girths=t['girths'], lengths=t['skeleton']))
    dr = dr_posed(f"{r['name']} c0").ground()
    tt = [ttt1_posed(by[(x['name'], x['variant'])]).ground() for x in near]
    allP = np.concatenate([dr.P[dr.body].reshape(-1, 3)] + [t.P[t.body].reshape(-1, 3) for t in tt])
    scale, centre = D.fit(allP, size, yaw=0)
    ghost = D.render(dr.P[dr.body], size, scale, centre, colour=np.zeros((int(dr.body.sum()), 3)), ss=1, yaw=0)
    g = r['girths']; k = r['skeleton']
    num = lambda gi, sk: (f"chest {gi['chest']:.0f} waist {gi['waist']:.0f} hips {gi['hips']:.0f} · arm {gi['arm']:.0f} / {gi['forearm']:.0f} · "
                          f"leg {gi['thigh']:.0f} / {gi['shin']:.0f}")
    cells = [(bones(cell(dr, size, scale, centre), dr, scale, centre, D.GOLD), f"DR {r['name']} · scale {r['scale']:g} · shoulders {k['shoulder_width']} · {num(g, k)}")]
    for x, t in zip(near, tt):
        cells.append((bones(bones(cell(t, size, scale, centre, ghost=ghost), dr, scale, centre, D.GOLD), t, scale, centre, CYAN),
                      f"{t.name} · {x['scale'] * 100:.0f} % · relative gap {x['relative']:.2f} (bones {x['skeleton']:.0f} mm, build {x['build']:.0f} mm) · {num(x['girths'], x['lengths'])}"))
    G = stance(r['name'])
    if G is not None:
        dg = dr_posed(f"{r['name']} c0", G)
        tg = [ttt1_in_stance(by[(x['name'], x['variant'])], dg) for x in near]
        allP = np.concatenate([dg.P[dg.body].reshape(-1, 3)] + [t.P[t.body].reshape(-1, 3) for t in tg])
        # every model about its own hips, one scale
        yaw = 30
        s2, _ = D.fit(allP - np.concatenate([np.tile(dg.pts['hips'], (int(dg.body.sum()) * 3, 1))] + [np.tile(t.pts['hips'], (int(t.body.sum()) * 3, 1)) for t in tg]), size, yaw=yaw)
        for m, lab in [(dg, f"DR {r['name']} in its stance")] + [(t, f"{t.name} in the stance of {r['name']}") for t in tg]:
            _, c2 = D.fit(m.P[m.body], size, yaw=yaw)
            cells.append((cell(m, size, s2, c2, yaw=yaw), lab))
    # labels are long : two lines
    from PIL import Image, ImageDraw
    cols = 1 + len(near); pad, lh, th = 10, 44, 48
    rows = (len(cells) + cols - 1) // cols
    W = cols * (size[0] + pad) + pad; H = rows * (size[1] + lh + pad) + pad + th
    out = Image.new('RGB', (W, H), D.BG); d = ImageDraw.Draw(out)
    d.text((pad, 8), f"Build referent · {r['name']} ({r['family']}) and its nearest in TTT1 · gold = outline and bones of the DR model, blue = bones of the TTT1 model, same scale", font=D.font(22), fill=D.INK)
    f = D.font(12)
    for i, (im, lab) in enumerate(cells):
        x = pad + (i % cols) * (size[0] + pad); y = th + pad + (i // cols) * (size[1] + lh + pad)
        d.rectangle([x, y, x + size[0] - 1, y + size[1] - 1], fill=D.PANEL)
        if im is not None: out.paste(im, (x, y), im)
        a, _, b = lab.partition(' · chest ')
        d.text((x + 4, y + size[1] + 4), a, font=f, fill=D.GOLD)
        if b: d.text((x + 4, y + size[1] + 22), 'chest ' + b, font=f, fill=D.INK)
    return out


def sheets(names, twins=False):
    rows = json.loads((OUT / 'physique.json').read_text(encoding='utf-8'))['rows']
    (OUT / 'sheets').mkdir(parents=True, exist_ok=True)
    for r in rows:
        if names and r['name'] not in names: continue
        if not names and (bool(r['twin']) != twins or r['family'] not in HUMAN + ('creature',)): continue
        if r['twin'] and twins:                                   # the twin first, whatever its rank
            dr, tt = load(); d = next(x for x in dr if x['name'] == r['name']); pop = populations(dr, tt)
            best = min((t for t in tt if t['name'] == r['twin']), key=lambda t: distances(d, t, pop)['relative'])
            e = dict(name=best['name'], variant=best['variant'], slot=best['slot'], kind=best['kind'], scale=best['scale'],
                     **{k: round(v, 2) for k, v in distances(d, best, pop).items()}, girths=best['girths'], lengths=best['skeleton'])
            r = dict(r, nearest=[e] + [x for x in r['nearest'] if x['name'] != best['name']])
        im = sheet_for(r)
        f = OUT / 'sheets' / f"{'twin' if r['twin'] else 'referent'}-{SK.key(r['name'])}.png"
        im.save(f); print(f, im.size, flush=True)


def main():
    a = sys.argv[1:]
    if not a or a[0] == 'measure': measure()
    if not a or a[0] == 'rank': rank()
    if a and a[0] == 'sheets': sheets(a[1:])
    if a and a[0] == 'twins': sheets(a[1:], twins=True)
    if a and a[0] == 'equivalents': equivalents()
    if a and a[0] == 'preview': preview(a[1:])


if __name__ == '__main__':
    main()
