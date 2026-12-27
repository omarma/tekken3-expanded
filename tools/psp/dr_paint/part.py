#!/usr/bin/env python3
r"""Paints the built body of a DR fighter with DR's textures, one part of the body at a time.

    python tools/psp/dr_paint/part.py "<fighter> c<costume>" [<part>] [--no-sheets]

The work goes part by part (forearms, hands, arms, ...): a part is built, unwrapped, painted, measured against
the same part of DR and shown alone, and the next one starts only once it is accepted. This command paints every
part the paint recipe lists (dr/<fighter>/model/paint.json, key "parts": the parts done so far, each with the size of its
tiles and its share of the page) ; the pieces of the parts still to come keep one flat colour each. With <part>,
it also writes that part's sheets and measures (partsheet.py).

Nothing is drawn by hand: the disc (DR's combat mesh and images), the body rules and recipe (tools/psp/dr_body)
and the paint recipe give the same bytes at install time. Written under DR_MODELS\parts\<fighter>-c<costume>\ :

    <run>-ttt1.3dm           the body in TTT1's format, every polygon with its place on the page
    textures.tex             the page: one TIM per tile, 16 colours with its own palette
    <run>.3dm .tim .relocs   the same in the engine's format (tools/ttt1/model/convert.py)
    <run>-checker.*           the same model with a chequerboard on every painted tile (the shape, without the paint)
    page.png                 the page as the game holds it, and the polygons traced on it
    parts.json               tiles, palettes, colour errors, what the bake found, the budget part by part

How a part is painted (charts.py, bake.py, page.py):

  1. its pieces are unwrapped by the rings they were built with (a tube cut open), a horn or a flap laid flat ;
  2. each chart gets the tile size the recipe gives it: DR's own grain where the budget allows (as many texels
     across and down as DR spends on that surface, which the report gives: a finer tile laid across DR's
     texels tears their edges into noise) ; the part must hold in its share of the page ;
  3. a left chart and its right twin are both baked: one tile when they come out alike, two when DR paints the
     two sides differently ;
  4. each texel reads DR along the ray its surface was built on, and takes the colour most of its points agree on ;
  5. colours: 5 bits a channel, then one 16-colour palette per tile.

Paint recipe keys:
    page_budget   words of the 16 384 the body and the hands may take (the rest: head, expressions, accessories)
    head_parts    the parts that are pieces of the head: their words count against head_budget, not page_budget
    head_budget   words of the 16 384 the head may take (what is left after it: expressions, accessories)
    accessory_parts, accessory_budget   the same for what hangs from the fighter (wings, chains: tools/psp/dr_wings)
    budgets       {part: words} : the share of each part, agreed before the work
    parts         {part: {tiles: {chart without its side: [w, h]}, share: {chart without its side: true / false},
                  reflection: {chart without its side: eyes round it (bake.py Dr.reflected)},
                  relief: {chart without its side: factor}: what stands out of the plain colour of the tile (the bones of a bare
                  back, ten levels of light) is multiplied by it: the console keeps 32 levels a channel and drops the rest,
                  window: {chart without its side: [a, b]} (how far DR's skin is looked for, bake.WINDOW: small when other
                  skin stands close behind, a shoulder behind a jaw), validated: date}} : the parts
                  painted so far. More of a part, each {tile: ...} unless said: spread: its texels given more to one place than to
                  another ; blend: [tiles] whose texels are the mean of what they cover ; colours: how many it keeps, the rest left
                  to the expressions ; faces_box: {columns, rows}, the rectangle the expressions keep ; even: weight of the hue in
                  the choice of its colours (page.palette_even: a skin or a hair rounded channel by channel turns pink or yellow) ;
                  specks: a texel further than that from all its neighbours takes their median
                  hands: charts: {back, palm, finger, thumb: [w, h]}: the hands are painted in images of their own, one set for
                  the two (handpaint.unfold), instead of reading DR's images where DR's hand reads them ; over: {name: [w, h]}: the
                  images of what is laid over them (dr_body recipe, hands.over) ; bare: [chart]: nothing of it is
                  painted under it there ; webs: true: the skin between two fingers
                  reads the root of a finger ; band: {name: [right, left]}, each a list of 0..5, or of a polygon's corners by name: these faces of the band between forearm and wrist, or of the hand, read that image
                  laid over the hand ; smooth: true: DR's texels mixed when read
                  chest: halves: {cut, middle}: the torso wears a garment and is baked, the two sides twins (charts.chest_halves),
                  instead of reading DR's one image of a bare trunk
    share_under   the colour difference (0..255) under which two sides are one tile
    pool_images   true: the charts that read the same image of DR as it is, whatever their part, share one tile ; the
                  first of these parts pays for it
    image_cuts    {chart: [column, first]}: the image of DR that chart reads as it is makes two tiles, cut at that column,
                  each with its own colours ; first (optional): where the right one begins (charts.cut_image)
    laid_over     [objects of DR]: laid with a clear background over a garment read as it is (laces), they are drawn into its
                  image (laid.py)
    seams         {tiles: [...], reach, passes}: the skin tiles whose colours are brought together along the edges they
                  share (seams.py)
    filter        'major' (default) or 'mean' ; samples : points per texel side
"""
from __future__ import annotations

import argparse, hashlib, json, re, struct, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'dr_body'), str(HERE.parent / 'study'), str(HERE.parent)]
import build as BU, lit as LI, rules as RU, shape as SP, write as WR
import dr_skeleton as SK
import charts as CH, bake as BK, page as PG, handpaint as HP, laid as LD

OUT = SP.DATA / 'parts'
HANDS = SP.DATA / 'hands'
HAND_ROWS = {'D': 16, 'G': 20}
HAND_THIN = 0.6     # a hand polygon that reads fewer texels than this share of the median, for its size, gets its own image
DEFAULTS = dict(head_parts=[], head_budget=None, accessory_parts=[], accessory_budget=None, page_budget=9472, budgets={}, parts={}, share_under=20.0, samples=4, filter='major', skip_images=[], pool_images=False, image_cuts={}, laid_over=[])
SWATCH = 4          # texels a side of the flat colour of an unpainted piece
# Names of the parts, for the folders and the sheets
SEMI_COLOURS = 5        # palette entries a tile gives to its semi-transparent texels, at most (of 15)
TITLES = {'forearms': 'forearm', 'hands': 'hands', 'arms': 'arm', 'chest': 'torso', 'shoulders': 'shoulders',
          'pelvis': 'pelvis', 'thighs': 'thighs', 'shins': 'tibias', 'feet': 'feet', 'neck': 'neck-col', 'mask': 'mask', 'front': 'front', 'plate': 'plaque', 'side': 'temples-ears', 'hair': 'hair', 'fringe': 'fringe', 'horns': 'horns', 'wings': 'wings', 'chain': 'chain', 'hanging': 'pendants'}


def patched(im, rects):
    """DR's image with some rectangles taken from another place of it: [(x0, y0, x1, y1, dx, dy), ...]."""
    if not rects: return im
    out = im.copy()
    for x0, y0, x1, y1, dx, dy in rects: out[y0:y1, x0:x1] = im[y0 + dy:y1 + dy, x0 + dx:x1 + dx]
    return out


def run_name(costume):
    name, c = costume.rsplit(' c', 1)
    return f'{SK.key(name)}-c{c}'


def wing_tool(module='pack'):
    """A module of tools/psp/dr_wings under a name of its own (the hand tool has a pack.py too)."""
    name = f'dr_wings_{module}'
    if name not in sys.modules:
        import importlib.util
        spec = importlib.util.spec_from_file_location(name, HERE.parent / 'dr_wings' / f'{module}.py')
        mod = importlib.util.module_from_spec(spec); sys.modules[name] = mod; spec.loader.exec_module(mod)
    return sys.modules[name]


def load_recipe(costume):
    name, c = costume.rsplit(' c', 1); r = dict(DEFAULTS); r['_file'] = None
    model = HERE.parents[2] / 'dr' / SK.key(name) / 'model'          # the fighter's folder (tools/dr_profile.py)
    for f in (model / f'paint-c{c}.json', model / 'paint.json'):
        if f.exists(): r.update(json.loads(f.read_text(encoding='utf-8'))); r['_file'] = f.name; break
    return r


def relief(rgb, ok, factor):
    """The tile with its light and shade multiplied by `factor` about its mean light ; the hue of each texel is kept."""
    g = rgb.mean(-1); m = float(g[ok].mean()) if ok.any() else float(g.mean())
    return np.clip(rgb * ((m + (g - m) * factor) / np.maximum(g, 1.0))[..., None], 0, 255)


def difference(a, b):
    """How unlike two bakes of twin charts are: the 95th centile of the colour difference once each is averaged
    over 3 x 3 texels (a mark worn on one side only shows, a pattern shifted by a texel does not)."""
    import numeric as NU
    both = (a['cover'] >= 0.5) & (b['cover'] >= 0.5)
    if not both.any(): return 0.0
    blur = lambda x: np.stack([NU.uniform_filter(BK.fill(x['rgb'], x['cover'])[0][..., i], 3) for i in range(3)], -1)
    return float(np.percentile(np.abs(blur(a) - blur(b)).mean(-1)[both], 95))


def rows_resized(rgb, rm):
    """A band of columns of a baked tile with its rows resized: rm = dict(columns [first, last], feather, rows
    [[row shown, row of the bake it shows], ...]). Between the pairs the rows follow in proportion, two rows of the
    bake mixed where the answer falls between them ; over `feather` columns before `first` the effect fades.
    For a feature whose size the vertices cannot set: the grid has none where it would take one (the lips of a
    mask stand between two vertices 6 rows apart)."""
    h, w = rgb.shape[:2]; out = rgb.copy(); K = np.array(rm['rows'], float); c0, c1 = rm['columns']; fe = rm.get('feather', 0)
    src = np.interp(np.arange(h), K[:, 0], K[:, 1], left=np.nan, right=np.nan); keep = np.isnan(src); src = np.where(keep, np.arange(h), src)
    lo = np.clip(np.floor(src).astype(int), 0, h - 1); hi = np.clip(lo + 1, 0, h - 1); a = (src - lo)[:, None]
    for x in range(max(c0 - fe, 0), min(c1, w - 1) + 1):
        f = 1.0 if x >= c0 else (x - (c0 - fe) + 1) / (fe + 1.0)
        col = rgb[lo, x] * (1 - a) + rgb[hi, x] * a; out[:, x] = rgb[:, x] * (1 - f) + col * f
    return out


class Painter:
    def __init__(s, costume, recipe=None, log=print):
        s.costume = costume; s.recipe = R = recipe or load_recipe(costume); s.log = log
        s.B = BU.build(costume); s.src = s.B.src
        s.dr = BK.Dr(s.src, skip_images=R['skip_images'])
        for cf in s.B.cuffs.values(): s.dr.relief |= cf['horn']          # a horn rebuilt as a solid is read by its own chart alone
        if 'arms' in R['parts']: CH.lay_marks(s.B, 'arm', 0)             # the polygons of a painted mark, before the charts
        s.charts = {}; s.part_of = {}; s.hand = {}
        if 'hands' in R['parts']: s._hands()
        s.wings = wing_tool().load(costume, s.B.recipe) if 'wings' in R['parts'] else None
        if 'wings' in R['parts'] and s.wings is None: raise SystemExit(f'paint recipe: part wings, and the body recipe of {costume} has no wings')
        # what hangs on a bone of its own (tools/psp/dr_wings/hang.py): DR's polygons on an accessory row
        HG = wing_tool('hang'); s.hang = [HG.build(s.src, H) for H in HG.settings(s.B.recipe)] if 'hanging' in R['parts'] else []
        s.long = [HG.build_long(s.src, H) for H in HG.long_settings(s.B.recipe)] if 'hanging' in R['parts'] else []     # those that bend: a chain of bones
        if 'hanging' in R['parts'] and not s.hang and not s.long: raise SystemExit(f'paint recipe: part hanging, and the body recipe of {costume} hangs nothing')
        for part in R['parts']:
            if part in ('hands', 'wings', 'hanging'): continue
            if part not in CH.PARTS: raise SystemExit(f'paint recipe: no part named {part} (known: {sorted(CH.PARTS)})')
            for n, c in (CH.chest_halves(s.B, R['parts'][part]['halves']) if part == 'chest' and R['parts'][part].get('halves') else CH.PARTS[part](s.B)).items(): s.charts[n] = c; s.part_of[n] = part
            # spread {tile: {of: [columns, rows], columns: [[from, to], ...], rows: [[from, to], ...]}}: the texels of a tile
            # given to the places that need them. A corner laid at `from`, counted on a grid of the size `of`, is laid on the
            # texel `to` of the tile, and between two pairs in proportion: more rows for the eyes and the mouth, fewer for a
            # forehead under the hair. Only corners move, so a pair is worth writing where a line of them runs
            for base, sp in R['parts'][part].get('spread', {}).items():
                size = R['parts'][part]['tiles'][base]; way = []
                for i, axis in enumerate(('columns', 'rows')):
                    a, b = np.array(sp.get(axis) or [[0, 0], [sp['of'][i] - 1, size[i] - 1]], float).T
                    if (np.diff(a) <= 0).any() or (np.diff(b) <= 0).any() or b[0] < 0 or b[-1] > size[i] - 1: raise SystemExit(f'{base}: the {axis} of its spread must go up, inside the tile')
                    way.append((a / (sp['of'][i] - 1), b / (size[i] - 1)))
                for c in (c for n, c in s.charts.items() if s.part_of[n] == part and (c.base or n) == base):
                    c.faces = {k: [tuple(float(np.interp(v, *w)) for v, w in zip(p, way)) for p in q] for k, q in c.faces.items()}
        # one tile for every chart that reads the same image of DR as it is, across the parts
        for n, cut in R['image_cuts'].items(): CH.cut_image(s.charts, s.part_of, n, *cut)
        s.pools = CH.pool({n: (c, s.part_of[n]) for n, c in s.charts.items()}, list(R['parts'])) if R['pool_images'] else {}

    # ---- hands
    def _hands(s):
        """The built hands (tools/psp/dr_hands) : their files, and where each of their polygons reads DR's hand
        image once the six vertices they borrow are the last ring of the forearm built here."""
        folder = HANDS / SK.key(s.src.name)
        for side, k in (('D', 0), ('G', 1)):
            f = folder / f'{HP.hand_tool().SIDES[k]}.json'
            if not f.exists(): raise SystemExit(f'no hand files {f}: python tools/psp/dr_hands/pack.py "{s.costume}"')
            ring = next(r for r in s.B.rings.values() if r.get('limb') == 'arm' and r.get('side') == side and r.get('kind') == 'end')
            hp = HP.paint(s.src.M, k, [s.B.V[i]['p'] for i in ring['v']])
            s.hand[side] = dict(json=json.loads(f.read_text(encoding='utf-8')), positions=(folder / f'{f.stem}-positions.bin').read_bytes(),
                                paint=hp, ring=[ring['v'][i] for i in hp['order']])
            # The band from the forearm's last ring to the hand's wrist ring. When the forearm wears bracelets that ring is
            # the edge of the last one, and the band its far side: it reads the end of the bracelets' tile (hand_edge),
            # and the hand's own images are those of the hand alone.
            hand = hp['hand']; worn = 'forearm' + RU.SIDE_SUFFIX[side] in getattr(s.B, 'worn', {}); band = set(hand.borrowed)
            s.hand[side]['edge'] = {k for k, p in enumerate(hand.polys) if worn and band & set(p)}
            if worn:
                read = {p['image'] for k, p in enumerate(hp['polys']) if k not in s.hand[side]['edge']}
                hp['images'] = {g: im for g, im in hp['images'].items() if g in read}

    def hand_tile(s, side, k):
        """The tile polygon k of a hand reads: its DR image's, or the one the forearm's last band is painted with."""
        H = s.hand[side]
        if k in H['edge']: return s.hand_edge(side, k)[0]
        if 'laid' in H: return next(t for t in s.tiles if t['name'] == 'hand.' + H['laid'][k][0])
        return next(t for t in s.tiles if t['kind'] == 'hand' and t['image'] == H['paint']['polys'][k]['image'])

    def hand_edge(s, side, k):
        """(tile, texel) of a polygon of the band to the wrist that is the far side of the last bracelet: one texel for
        the whole of it, the one nearest to the mean of the bracelets' last line. A ring's flat side has one tone ;
        the line itself, stretched over the band, fans out in wide stripes."""
        H = s.hand[side]; poly = H['paint']['hand'].polys[k]; body = dict(zip(H['paint']['hand'].borrowed, H['ring']))
        pair = {body[v] for v in poly if v in body}
        f = next(f for f in s.paint if pair <= set(s.B.F[f]['v']) and s.part_of_face(f) == 'forearms')
        t, uv = s.paint[f]; at = dict(zip(s.B.F[f]['v'], uv)); y = at[next(iter(pair))][1]; line = t['rgb'][y]
        return t, (int(np.abs(line - line.mean(0)).sum(1).argmin()), y)

    def part_of_face(s, f):
        return next((s.part_of[n] for n, c in s.charts.items() if f in c.faces), None)

    def hand_tiles(s):
        """One tile per DR image the hands read, at DR's own size: the hand is not baked, its polygons read DR's
        image where DR's own hand reads it, so DR's texels come as they are.
        A polygon of the built hand is far larger than the polygons of DR it lies on, and reads one island of
        DR's image only: some end up on a few texels (the side of a finger, of the thumb) and come out as one
        flat colour. Those get a small image of their own, read from DR's surface, laid in the part of the tile
        no polygon of the built hand reads (more than half of it)."""
        out = {}; own = s.recipe['parts']['hands'].get('charts')
        if own:
            s.hand_stretched = {}; tiles = []
            for side, H in s.hand.items(): H['laid'], mm = HP.unfold(H['paint'])
            over = s.recipe['parts']['hands'].get('over', {})
            H = s.hand['D' if 'D' in s.hand else 'G']
            for c, (w, h) in own.items():
                soft = bool(s.recipe['parts']['hands'].get('smooth')); b = HP.bake_chart(H['paint'], s.dr, c, H['laid'], (w, h), s.recipe['samples'], smooth=soft); rgb, ok = BK.fill(b['rgb'], b['cover'])
                if over:                                           # what is laid over the hand is not painted on it as well
                    mask = np.isin(np.arange(len(s.src.tobj)), [t for o in H['paint']['hand'].over for t in o['tris'] + o['sleeve']]); g = HP.bake_chart(H['paint'], s.dr, c, H['laid'], (w, h), s.recipe['samples'], without=mask, smooth=soft)
                    n = np.bincount(b['tex'], minlength=w * h); share = np.bincount(b['tex'], mask[b['at']].astype(float), minlength=w * h) / np.maximum(n, 1)
                    share[n == 0] = 1.0
                    if c in s.recipe['parts']['hands'].get('bare', ()): share[:] = 0.0      # a finger that bends out of the band shows its root
                    rgb = HP.under(rgb, BK.fill(g['rgb'], g['cover'])[0], share.reshape(h, w))
                s.hand_stretched[c] = dict(on_hand_mm=[round(x, 1) for x in mm[c]], mm_per_texel=[round(mm[c][0] / w, 2), round(mm[c][1] / h, 2)], gap=round(b['gap'], 1))
                tiles.append(dict(name='hand.' + c, image=None, charts=[], w=w, h=h, deep=False, group='hand.' + c, kind='hand', part='hands', rgb=rgb,
                                  ok=np.ones((h, w), bool), cover=np.ones((h, w))))
            if s.recipe['parts']['hands'].get('webs'):
                for G in s.hand.values():
                    for q, at in HP.webs(G['paint']['hand'], G['laid']).items(): G['laid'][q] = at
            for name, faces in s.recipe['parts']['hands'].get('band', {}).items():
                for G, those in zip(s.hand.values(), faces):
                    for q, at in HP.band(G['paint']['hand'], name, those).items(): G['laid'][q] = at
            for c, (w, h) in over.items():
                for side in s.hand:                                # one image for the two hands: the right one's
                    hand = s.hand[side]['paint']['hand']; r, k, at = HP.over_tile(hand, c, s.src.M, (w, h)); laid = s.hand[side]['laid']
                    for q, uv in at.items(): laid[q] = (c, uv)
                    if side == 'D' or len(s.hand) == 1: rgb, ok = r, k
                tiles.append(dict(name='hand.' + c, image=None, charts=[], w=w, h=h, deep=False, group='hand.' + c, kind='hand', part='hands', rgb=rgb,
                                  ok=ok, cover=ok.astype(float), cutout=not ok.all(), semi=None))
            return tiles
        for side, H in s.hand.items():
            for g, im in H['paint']['images'].items():
                out.setdefault(g, dict(name=f'hand.{len(out)}', image=g, charts=[], w=im.shape[1], h=im.shape[0], deep=False, group=f'hand.{len(out)}',
                                       kind='hand', part='hands', rgb=im[..., :3].astype(float), ok=np.ones(im.shape[:2], bool),
                                       cover=np.ones(im.shape[:2])))
        tiles = list(out.values()); s.hand_patch = {}; s.hand_stretched = {}
        if not s.recipe['parts']['hands'].get('patches', True) or 'D' not in s.hand: return tiles
        H = s.hand['D']; hp = H['paint']; hand = hp['hand']; X = hp['positions']
        area3 = lambda q: sum(float(np.linalg.norm(np.cross(q[i] - q[0], q[i + 1] - q[0]))) / 2 for i in range(1, len(q) - 1))
        dens = {}
        for side, Hs in s.hand.items():
            for k, poly in enumerate(Hs['paint']['hand'].polys):
                if k in Hs['edge']: continue
                t = out[Hs['paint']['polys'][k]['image']]
                dens[(side, k)] = HP.area2(HP.around(s.hand_corners(side, k, t))) / max(area3(Hs['paint']['positions'][HP.around(poly)]), 1e-9)
        med = float(np.median(list(dens.values())))
        thin = sorted({k for (side, k), d in dens.items() if d < HAND_THIN * med})
        # DR's own grain on its hand: millimetres a texel
        dr = hp['dr']; a3 = np.linalg.norm(np.cross(dr['P'][:, 1] - dr['P'][:, 0], dr['P'][:, 2] - dr['P'][:, 0]), axis=1) / 2
        wh = np.array([[out[g]['w'], out[g]['h']] if g in out else [0, 0] for g in dr['group']], float); uv = dr['UV'] * wh[:, None, :]
        a2 = np.abs((uv[:, 1, 0] - uv[:, 0, 0]) * (uv[:, 2, 1] - uv[:, 0, 1]) - (uv[:, 1, 1] - uv[:, 0, 1]) * (uv[:, 2, 0] - uv[:, 0, 0])) / 2
        ok = (a2 > 0.5) & (a3 > 1.0); grain = float(np.median(np.sqrt(a3[ok] / a2[ok]))) if ok.any() else 8.0
        from PIL import Image, ImageDraw
        asked = len(thin)
        while True:
            # the texels the other polygons read, with a texel of margin ; then a free place for each small image,
            # the largest polygons first. A polygon left without a place keeps DR's texels: the search starts again
            # without it, so that no small image is laid over them.
            used = {g: Image.new('L', (t_['w'], t_['h']), 0) for g, t_ in out.items()}
            for side, Hs in s.hand.items():
                for k in range(len(Hs['paint']['hand'].polys)):
                    if k in thin or k in Hs['edge']: continue
                    g = Hs['paint']['polys'][k]['image']; c = HP.around(s.hand_corners(side, k, out[g]))
                    ImageDraw.Draw(used[g]).polygon([(x + 0.5, y + 0.5) for x, y in c], fill=255, outline=255)
                    ImageDraw.Draw(used[g]).line([(x + 0.5, y + 0.5) for x, y in c + c[:1]], fill=255, width=3)
            free = {g: np.asarray(im) == 0 for g, im in used.items()}; places = {}; left = []
            for k in sorted(thin, key=lambda k: -area3(X[HP.around(hand.polys[k])])):
                poly = hand.polys[k]; q = X[list(poly)]; g = hp['polys'][k]['image']; t_ = out[g]
                wl = float(np.linalg.norm(q[1] - q[0])); hl = float(np.linalg.norm(q[2] - q[0]))
                w = max(2, int(round(wl / grain)) + 1); h = max(2, int(round(hl / grain)) + 1); at = None
                while at is None and w >= 2 and h >= 2:
                    F = free[g]
                    for y in range(t_['h'] - h + 1):
                        for x in range(t_['w'] - w + 1):
                            if F[y:y + h, x:x + w].all(): at = (x, y); break
                        if at: break
                    if at is None:
                        if w >= h: w -= 1
                        else: h -= 1
                if at is None: left.append(k); continue
                x, y = at; free[g][y:y + h, x:x + w] = False; places[k] = (g, x, y, w, h)
            if not left: break
            thin = [k for k in thin if k not in left]
        for k, (g, x, y, w, h) in places.items():
            poly = hand.polys[k]; out[g]['rgb'][y:y + h, x:x + w] = HP.patch_colours(hp, poly, (w, h))
            c = [(x, y), (x + w - 1, y), (x, y + h - 1), (x + w - 1, y + h - 1)][:len(poly)]
            for side in s.hand: s.hand_patch[(side, k)] = c
        placed = len(places)
        s.hand_stretched = dict(polygons=asked, placed=placed, of=len(hand.polys), grain_mm=round(grain, 1),
                                area_share=round(sum(area3(X[HP.around(hand.polys[k])]) for k in thin) / sum(area3(X[HP.around(p)]) for p in hand.polys), 3),
                                free_texels_left=int(sum(f.sum() for f in free.values())))
        return tiles

    def hand_corners(s, side, k, t):
        """Texel corners of polygon k of a hand in its tile: its own small image when it has one, else DR's
        coordinates, the polygon brought back as a whole into the image when DR repeats it. [(x, y) texel of the
        tile per corner, in the polygon's own order]."""
        if k in s.hand[side]['edge']: return [s.hand_edge(side, k)[1]] * len(s.hand[side]['paint']['hand'].polys[k])
        if 'laid' in s.hand[side]:
            uv = s.hand[side]['laid'][k][1]
            return [(int(round(uv[v][0] * (t['w'] - 1))), int(round(uv[v][1] * (t['h'] - 1)))) for v in s.hand[side]['paint']['hand'].polys[k]]
        if (side, k) in getattr(s, 'hand_patch', {}): return list(s.hand_patch[(side, k)])
        p = s.hand[side]['paint']['polys'][k]
        uv = np.array(p['uv']); uv = uv - np.floor(uv.mean(0))
        x = np.clip(np.rint(uv[:, 0] * t['w']), 0, t['w'] - 1).astype(int); y = np.clip(np.rint(uv[:, 1] * t['h']), 0, t['h'] - 1).astype(int)
        return list(zip(x.tolist(), y.tolist()))

    def hand_rows(s, slot_of):
        """The two hand rows as blocks: the lists of tools/psp/dr_hands with their borrowed slots renumbered on
        the forearm's list, the polygons with their paint."""
        out = {}
        for side, H in s.hand.items():
            d = H['json']; row = HAND_ROWS[side]; fore = RU.LIMBS['arm']['rows'][side][1]
            slots = [slot_of[fore][i] for i in H['ring']]
            n = d['list_bytes']; pos = bytearray(H['positions'])
            # parts.hands.scale: the hand smaller or larger than DR's, about its joint (the wrist), every pose alike.
            # The six vertices borrowed from the forearm stay: the cuff does not change, the band to the hand's own
            # wrist ring tapers
            size = float(s.recipe['parts'].get('hands', {}).get('scale', 1.0))
            for at in range(0, len(pos), n):
                if struct.unpack_from('<2I', pos, at) != (14, 6): raise SystemExit('hand list: not six borrowed slots')
                pos[at + 8:at + 14] = bytes(2 * (x + 1) for x in slots)
                if size != 1.0:
                    count = struct.unpack_from('<I', pos, at + 20)[0]
                    for k in range(count):
                        x, y, z, w = struct.unpack_from('<4h', pos, at + 24 + 8 * k)
                        struct.pack_into('<4h', pos, at + 24 + 8 * k, *(int(round(c * size)) for c in (x, y, z)), w)
            hand = H['paint']['hand']; HB = HP.hand_tool(); slot = {v: i for i, v in enumerate(hand.borrowed + hand.own)}
            tris = [k for k, p in enumerate(hand.polys) if len(p) == 3]; quads = [k for k, p in enumerate(hand.polys) if len(p) == 4]
            stored = lambda k: [slot[v] for v in HB.flipped(hand.polys[k])]
            if [stored(k) for k in tris] != d['triangles'] or [stored(k) for k in quads] != d['quads']:
                raise SystemExit(f'{side} hand: the hand files are not those of this build of the hand')
            ahead = {k: b & 127 for o in getattr(hand, 'over', []) for k, b in o['bias'].items()}      # what is laid over the hand is drawn after it
            ahead.update({k: b & 127 for k, b in getattr(hand, 'order', {}).items()})
            col = d['polygon_colour']; normals = np.array(d['normals'])
            nb = struct.pack('<4I', 2, 0, 0, len(normals)) + b''.join(struct.pack('<4h', *(int(round(c * 4096)) for c in v), 0) for v in normals) + struct.pack('<2I', 0, 0)
            pb = struct.pack('<I', len(tris)) + b''.join(struct.pack('<2I', q[0] * 4 | q[1] * 4 << 7 | q[2] * 4 << 14 | ahead.get(tris[i], 0) << 25, 4 * (col[i] + 1))
                                                         for i, q in enumerate(map(stored, tris)))
            # The six quads of the band from the forearm's ring to the hand's wrist ring are drawn from both sides. The
            # 18 bones turn the whole of a forearm's twist at the wrist (Devil Jin's guard: 70 degrees on the right
            # one): past the 60 degrees of one of its six sides the band folds, and a quad that faces away is left out
            band = set(hand.borrowed); two = lambda k: (1 << 24 if band & set(hand.polys[k]) else 0) | ahead.get(k, 0) << 25
            pb += struct.pack('<I', len(quads)) + b''.join(struct.pack('<2I', (q[0] * 4 | q[1] * 4 << 7 | q[2] * 4 << 14 | q[3] * 4 << 23) & 0xFFFFFFFF,
                                                                       4 * (col[len(tris) + i] + 1) | two(quads[i])) for i, q in enumerate(map(stored, quads)))
            pb += struct.pack('<2I', 0, 0)
            mats, uvs, recs = [], [], {0: [], 1: []}
            for fam, group in ((0, tris), (1, quads)):
                for k in group:
                    t = s.hand_tile(side, k); mat = PG.material(t, s.pal_at[t['group']])
                    uv = dict(zip(hand.polys[k], [PG.corner(t, x, y) for x, y in s.hand_corners(side, k, t)]))
                    if mat not in mats: mats.append(mat)
                    idx = []
                    for v in HB.flipped(hand.polys[k]):
                        e = (uv[v][0] & 255) | (uv[v][1] & 255) << 8
                        if e not in uvs: uvs.append(e)
                        idx.append(uvs.index(e))
                    recs[fam].append(bytes([mats.index(mat)] + idx))
            tb = struct.pack('<I', 4 + 4 * len(mats)) + b''.join(struct.pack('<I', m) for m in mats)
            tb += struct.pack('<H', 2 + 2 * len(uvs)) + b''.join(struct.pack('<H', e) for e in uvs)
            tb += bytes([len(tris)]) + b''.join(recs[0]) + bytes([len(quads)]) + b''.join(recs[1]) + bytes([0, 0])
            out[row] = dict(positions=bytes(pos), table=[i * n for i in d['table']], normals=nb, polygons=pb, texture=tb)
        return out

    # ---- wings
    def wing_tile(s):
        """One tile: DR's own image of the wings, as it is. The texels DR's wings do not show are left clear: the
        polygons of the reduced wings span the gaps between the feathers, and the outline is cut by the texels."""
        d = s.wings; im = s.src.M.image(d['image']); ok = d['shown']
        if ok.shape != im.shape[:2]: raise SystemExit('wings: the wing file is not of this image')
        return dict(name='wings', image=d['image'], charts=[], w=im.shape[1], h=im.shape[0], deep=False, group='wings', kind='wing', part='wings',
                    rgb=im[..., :3].astype(float), ok=ok, cover=ok.astype(float), cutout=True, semi=None)

    def wing_faces(s, base):
        """The wings for the model's writer: (vertices, faces, the lists of positions of the further poses, the pose
        table), the vertices numbered from `base`. A corner reads DR's image where DR's vertex reads it."""
        d = s.wings; t = next(t for t in s.tiles if t['kind'] == 'wing'); mat = PG.material(t, s.pal_at[t['group']])
        at = [(int(np.clip(np.rint(u), 0, t['w'] - 1)), int(np.clip(np.rint(v), 0, t['h'] - 1))) for u, v in d['uv']]
        verts = [dict(p=np.array(p, float), pieces=('wings',), n=np.array([0.0, 1.0, 0.0])) for p in d['lists'][0]['positions']]
        faces = []
        for q in d['polygons']:
            faces.append(dict(v=[base + i for i in q['v']], colour=0, flat=False, two=q['side'] == 'both', bias=d['bias'], piece='wings', mat=mat,
                              uv=[PG.corner(t, *at[i]) for i in q['v']], n=q['n']))
            s.traced.setdefault(t['name'], []).append([at[i] for i in q['v']])
        lists = [{base + i: np.array(p, float) for i, p in enumerate(L['positions'])} for L in d['lists'][1:]]
        return verts, faces, lists, list(d.get('table', []))

    def hang_tiles(s):
        """The images the long hanging things bring to the page (a thing taken as DR made it reads a tile already there)."""
        return [dict(name=t['name'], charts=[], w=t['rgb'].shape[1], h=t['rgb'].shape[0], deep=False, group=t['name'], kind='hang', part='hanging', rgb=t['rgb'],
                     ok=t['ok'], cover=t['ok'].astype(float), cutout=not t['ok'].all(), semi=None) for L in s.long for t in L['tiles']]

    def long_faces(s, t, base):
        """A long hanging thing for the model's writer: (vertices, faces), the vertices numbered from `base`."""
        piece = {row: p for p, (rows, part, side) in RU.PIECES.items() for row in rows}; faces = []
        verts = [dict(p=np.array(p, float), pieces=tuple(piece[r] for r in own) if isinstance(own, tuple) else (piece.get(own, own),), n=np.array([0.0, 1.0, 0.0])) for p, own in t['positions']]
        for f in t['faces']:
            tile = next((x for x in s.tiles if x['name'] == f['tile']), None)
            if tile is None: raise SystemExit(f"hanging {t['name']}: no tile named {f['tile']} on the page")
            st = tile.get('stats', {}); x0 = st.get('columns', [0])[0]; y0 = st.get('lines', [0])[0]
            c = [(int(np.clip(np.rint(u) - x0, 0, tile['w'] - 1)), int(np.clip(np.rint(v) - y0, 0, tile['h'] - 1))) for u, v in f['uv']]
            faces.append(dict(v=[base + i for i in f['v']], colour=0, flat=True, two=f['two'], bias=f.get('bias', t['bias']), piece=t['name'],
                              mat=PG.material(tile, s.pal_at[tile['group']]), uv=[PG.corner(tile, *x) for x in c]))
            s.traced.setdefault(tile['name'], []).append(c)
        return verts, faces

    def hang_faces(s, t, base):
        """A hanging thing for the model's writer: (vertices, faces), the vertices numbered from `base`. A corner
        reads the tile where DR's corner reads DR's image ; the tile may hold only some lines of that image (a chain's
        links, cropped to the lines they are drawn on): what lies beyond is brought onto its first or last line."""
        tile = next((x for x in s.tiles if x['name'] == t['tile']), None)
        if tile is None: raise SystemExit(f"hanging {t['name']}: no tile named {t['tile']} on the page")
        lines = tile.get('stats', {}).get('lines', [0, tile['h']]); mat = PG.material(tile, s.pal_at[tile['group']])
        piece = {row: p for p, (rows, part, side) in RU.PIECES.items() for row in rows}
        verts = [dict(p=np.array(p, float), pieces=(piece[own],) if own is not None else (t['name'],), n=np.array([0.0, 1.0, 0.0])) for p, own in t['positions']]
        at = lambda uv: (int(np.clip(np.rint(uv[0]), 0, tile['w'] - 1)), int(np.clip(np.rint(uv[1]) - lines[0], 0, tile['h'] - 1)))
        faces = []
        for v, uv in t['quads'] + t['triangles']:
            c = [at(x) for x in uv]
            faces.append(dict(v=[base + i for i in v], colour=0, flat=True, two=True, bias=t['bias'], piece=t['name'], mat=mat, uv=[PG.corner(tile, *x) for x in c]))
            s.traced.setdefault(tile['name'], []).append(c)
        return verts, faces

    # ---- tiles
    def run(s):
        R = s.recipe; tiles = []; s.sharing = {}
        for part, spec in R['parts'].items():
            if part == 'hanging':
                mine = s.hang_tiles(); used = PG.used_words(mine); budget = R['budgets'].get(part)
                if budget is not None and used > budget: raise SystemExit(f'part {part}: {used} words, its share is {budget}')
                tiles += mine; continue
            if part == 'wings':
                mine = [s.wing_tile()]; used = PG.used_words(mine); budget = R['budgets'].get(part)
                if budget is not None and used > budget: raise SystemExit(f'part {part}: {used} words, its share is {budget}')
                tiles += mine; continue
            if part == 'hands':
                mine = s.hand_tiles(); used = PG.used_words(mine); budget = R['budgets'].get(part)
                if budget is not None and used > budget: raise SystemExit(f'part {part}: {used} words, its share is {budget}')
                tiles += mine; continue
            bases = {}
            for n, c in s.charts.items():
                if s.part_of[n] == part and c.base not in s.pools: bases.setdefault(c.base, []).append(n)
            for base, names in s.pools.items():            # a pooled image is paid for by the first part that reads it
                if s.part_of[names[0]] == part: bases[base] = names
            mine = []
            for base, names in bases.items():
                laid = s.charts[names[0]].decal; own = s.charts[names[0]].direct
                if own:                                    # DR's own image, as it is: no bake, the tile sizes itself
                    im = patched(LD.over(s.src, own['image'], R['laid_over'], 60.0 * s.B.scale) if R['laid_over'] else s.src.M.image(own['image']), own.get('patch')); (x0, y0), (w, h) = own['origin'], own['size']; crop = im[y0:y0 + h, x0:x0 + w, :3].astype(float)
                    fx, fy = spec['tiles'].get(base, (1, 1)) if 'shrink' not in own else own['shrink']
                    if (fx, fy) != (1, 1):                 # DR's image with fx texels across and fy down made one (their mean)
                        if w % fx or h % fy: raise SystemExit(f'{base}: {w} x {h} texels do not shrink by {fx} x {fy}')
                        crop = crop.reshape(h // fy, fy, w // fx, fx, 3).mean((1, 3)); w, h = w // fx, h // fy
                        im = np.dstack([crop, im[y0:y0 + h * fy, x0:x0 + w * fx, 3].astype(float).reshape(h, fy, w, fx).mean((1, 3))]); x0 = y0 = 0
                    clear = im[y0:y0 + h, x0:x0 + w, 3] < (BK.CUTOUT if own['cutout'] is True else own['cutout']) if own.get('cutout') else np.zeros((h, w), bool)      # a plate laid over the surface: cut out where its image is clear
                    # `mix`: the upper rows of the image take the colours of another image of DR, row for row and column
                    # for column (the roots of the fringe take the hair's own lines: black on the lined grey of the built
                    # hair, they read as strips laid on it). Whole down to the row `full`, none left at the row `until`.
                    mix = own.get('mix')
                    if mix and (fx, fy) == (1, 1):
                        other = s.src.M.image(mix['image'])
                        if other.shape[1] < x0 + w: raise SystemExit(f"{base}: the image mixed in is {other.shape[1]} texels wide, {x0 + w} are read")
                        for r in range(h):
                            k = float(np.clip((y0 + r - mix['full']) / max(mix['until'] - mix['full'], 1e-6), 0.0, 1.0))
                            if k < 1.0: crop[r] = (1 - k) * other[min(mix['row'] + y0 + r, other.shape[0] - 1), x0:x0 + w, :3] + k * crop[r]
                    # `soft`: DR's texels less opaque than that (and not clear) are the console's semi-transparent ones
                    semi = ~clear & (im[y0:y0 + h, x0:x0 + w, 3] < own['soft']) if own.get('soft') and own.get('cutout') else np.zeros((h, w), bool)
                    mine.append(dict(name=names[0], charts=list(names), w=w, h=h, deep=False, group=names[0], kind='bake', part=part, rgb=crop,
                                     ok=~clear, cover=(~clear).astype(float), cutout=bool(own.get('cutout')), semi=semi,
                                     stats=dict(points=0, missed=0.0, outside=0.0, gap=0.0, signed_gap=0.0, dr_fineness=0.0, triangles=0,
                                                dr_image=[int(im.shape[1]), int(im.shape[0])], columns=[x0, x0 + w], lines=[y0, y0 + h])))
                    continue
                if base not in spec['tiles'] and not laid: raise SystemExit(f'paint recipe, part {part}: no tile size for {base}')
                w, h = laid['size'] if laid else spec['tiles'][base]            # a mark laid texel for texel sizes its own tile
                if w % 4 and base not in spec.get('deep', ()): raise SystemExit(f'{base}: a 16-colour tile is a multiple of 4 texels wide')
                if s.charts[names[0]].repeat is not None:
                    mine.append(s.repeated(names[0], (w, h), part)); continue
                for n in names: s.charts[n].window = spec.get('window', {}).get(base)
                bakes = {n: BK.bake(s.B, s.charts[n], (w, h), s.dr, n=R['samples'], how='object' if base in spec.get('object', ()) else 'mean' if base in spec.get('mean', ()) else R['filter'], smooth=base in spec.get('smooth', ()), vivid='drop' if base in spec.get('no_vivid', ()) else base in spec.get('vivid', ()), eyes=spec.get('reflection', {}).get(base, 0), blend=base in spec.get('blend', ())) for n in names}
                right = next((n for n in names if (getattr(s.charts[n], 'mirror', None) or s.charts[n].side) != 'G'), names[0])
                left = s.charts[right].twin if s.charts[right].twin in names else None
                shared = False
                if left:
                    d = difference(bakes[right], bakes[left])
                    shared = bool(spec.get('share', {}).get(base, d <= R['share_under']))
                    s.sharing[base] = (shared, round(d, 2))
                for label, ns in ([(base, [right, left])] if shared else [(n, [n]) for n in names]):
                    b = bakes[ns[0]]; rgb, ok = BK.fill(b['rgb'], b['cover'])
                    for rm in spec.get('rows', {}).get(base, ()): rgb = rows_resized(rgb, rm)
                    if base in spec.get('relief', {}): rgb = relief(rgb, ok, spec['relief'][base])
                    if laid: rgb = s.inked(rgb, laid); ok = np.ones((h, w), bool)
                    mine.append(dict(name=label, charts=ns, w=w, h=h, deep=base in spec.get('deep', ()), group=label, kind='bake', part=part,
                                     rgb=rgb, ok=ok, cover=b['cover'], stats=b['stats'], cutout=s.charts[ns[0]].cutout))
            used = PG.used_words(mine); budget = R['budgets'].get(part)
            if budget is not None and used > budget: raise SystemExit(f'part {part}: {used} words, its share is {budget}')
            tiles += mine
        painted = {k for t in tiles for n in t['charts'] for k in s.charts[n].faces}
        if len(painted) < len(s.B.F):                      # the pieces still to come: one flat colour each
            idx = np.array([[(y // SWATCH) * 4 + x // SWATCH for x in range(4 * SWATCH)] for y in range(4 * SWATCH)])
            tiles.append(dict(name='swatch', charts=[], w=4 * SWATCH, h=4 * SWATCH, deep=False, group='swatch', kind='flat', part=None, index=idx))
        # specks {tile: limit}: a texel further than that (0..255) from every one of its neighbours takes their median: a
        # point of a strap or of a stud read through the skin
        for t in tiles:
            lim = R['parts'].get(t.get('part'), {}).get('specks', {}).get(t['name'])
            if lim and t['kind'] == 'bake':
                a = np.pad(t['rgb'].astype(float), ((1, 1), (1, 1), (0, 0)), constant_values=np.nan)
                N = np.stack([np.roll(a, (dy, dx), (0, 1))[1:-1, 1:-1] for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx])
                lone = np.nanmin(np.abs(N - t['rgb']).max(-1), axis=0) > lim; t['rgb'] = np.where(lone[..., None], np.nanmedian(N, axis=0), t['rgb'])
        s.seams = None
        if R.get('seams'):                                 # skin tiles brought together along the edges they share
            import seams as SE
            s.seams = SE.join(s, tiles, R['seams'])
        # colours
        palettes = {}; glist = []; s.stp = {}
        for t in tiles:
            own = R['parts'].get(t.get('part'), {}); even = own.get('even', {}).get(t['name'])     # even {tile: weight}: a skin or a hair that keeps its hue (page.palette_even)
            if t['kind'] == 'flat':
                cols = {k: RU.colour_of(p) for p, k in RU.COLOUR_INDEX.items()}
                palettes[t['group']] = PG.to5(np.array([cols.get(k, (0, 0, 0)) for k in range(16)], float)); t['error'] = (0.0, 0.0)
            elif t.get('cutout') and t.get('semi') is not None and t['semi'].any():
                # entry 0 is the transparent one ; the semi-transparent texels have entries of their own (the bit that
                # makes a texel semi-transparent belongs to the palette entry), SEMI_COLOURS at most ; the rest is opaque
                ok = t['ok'].reshape(-1); sm = t['semi'].reshape(-1) & ok; c5 = PG.to5(t['rgb']).reshape(-1, 3)
                n2 = min(len(np.unique(c5[sm], axis=0)), SEMI_COLOURS); pal2, idx2 = PG.palette(c5[sm], n2)
                pal1, idx1 = PG.palette(c5[ok & ~sm], 15 - len(pal2)) if (ok & ~sm).any() else (np.zeros((0, 3), int), np.zeros(0, int))
                full = np.zeros(len(ok), int); full[ok & ~sm] = idx1 + 1; full[sm] = idx2 + 1 + len(pal1)
                palettes[t['group']] = np.vstack([np.array([PG.TRANSPARENT]), pal1, pal2]); t['index'] = full.reshape(t['h'], t['w'])
                s.stp[t['group']] = list(range(1 + len(pal1), 1 + len(pal1) + len(pal2)))
                both = np.vstack([pal1, pal2]); bi = np.zeros(len(ok), int); bi[ok & ~sm] = idx1; bi[sm] = idx2 + len(pal1)
                t['error'] = PG.error(t['rgb'].reshape(-1, 3)[ok], both, bi[ok])
            elif t.get('cutout'):
                # entry 0 is the transparent one: the texels DR draws nothing on ; 15 colours for the rest
                ok = t['ok'].reshape(-1); c5 = PG.to5(t['rgb']).reshape(-1, 3)
                pal, idx = (PG.palette_even(t['rgb'].reshape(-1, 3)[ok], 15, even) if even else PG.palette(c5[ok], 15)) if ok.any() else (np.zeros((1, 3), int), np.zeros(0, int))
                full = np.zeros(len(ok), int); full[ok] = idx + 1
                palettes[t['group']] = np.vstack([np.array([PG.TRANSPARENT]), pal]); t['index'] = full.reshape(t['h'], t['w'])
                t['error'] = PG.error(t['rgb'].reshape(-1, 3)[ok], pal, idx) if ok.any() else (0.0, 0.0)
            else:
                wt = np.where(t['ok'], 1.0, 0.05).reshape(-1)
                n = min(own.get('colours', {}).get(t['name'], 256), 256) if t['deep'] else 16            # colours {tile: n}: entries left for the expressions
                pal, idx = PG.palette_even(t['rgb'], n, even, wt) if even else PG.palette(PG.to5(t['rgb']).reshape(-1, 3), n, wt)
                palettes[t['group']] = pal; t['index'] = idx.reshape(t['h'], t['w']); ok = t['ok'].reshape(-1)
                t['error'] = PG.error(t['rgb'].reshape(-1, 3)[ok], pal, idx[ok])
            glist.append(dict(name=t['group'], deep=bool(t['deep']), colours=len(palettes[t['group']])))
        # The expressions of the face (faces.py): images of the size of the face image and of its palette, which no
        # polygon reads ; the game copies one over the face image when the face changes (the model's .face file).
        s.face = None
        for part, spec in R['parts'].items():
            if not spec.get('faces'): continue
            import faces as FA
            s.tiles, s.palettes = tiles, palettes
            F = FA.Faces(s); X = [F.expression(e) for e in spec['faces']]; accepted = len(palettes['mask.skin']); pal, idx = F.indexed(X)
            palettes['mask.skin'] = pal
            for g in glist:
                if g['name'] == 'mask.skin': g['colours'] = len(pal)
            # faces_box {columns: [first, last], rows: [first, last]} of the part: the expressions keep that rectangle of the
            # face image alone, and the game copies them over it: a forehead no expression changes takes no room on the page
            W, H = F.tile['w'], F.tile['h']; fb = spec.get('faces_box', {}); c0, c1 = fb.get('columns', (0, W - 1)); r0, r1 = fb.get('rows', (0, H - 1))
            if c0 % 2 or (c1 + 1) % 2 or not (0 <= c0 < c1 < W and 0 <= r0 < r1 < H): raise SystemExit(f'faces_box: columns {c0} to {c1}, rows {r0} to {r1} (a word of the page holds two texels)')
            box = np.zeros((H, W), bool); box[r0:r1 + 1, c0:c1 + 1] = True
            for e, x, i in zip(spec['faces'], X, idx):
                lost = int((i != F.tile['index'])[~box].sum())
                if lost: raise SystemExit(f"expression {e['name']}: {lost} texels change outside the box of the expressions (faces_box)")
                i, c = i[r0:r1 + 1, c0:c1 + 1], x['rgb'][r0:r1 + 1, c0:c1 + 1]
                tiles.append(dict(name=f"mask.face.{e['name']}", charts=[], w=c1 + 1 - c0, h=r1 + 1 - r0, deep=True, group='mask.skin', kind='face', part=part,
                                  index=i, rgb=c, ok=np.ones(i.shape, bool), error=PG.error(c.reshape(-1, 3), pal, i.reshape(-1))))
            s.face = dict(F=F, X=X, index=idx, accepted=accepted, part=part, spec=spec['faces'], box=(c0 // 2, r0, (c1 + 1 - c0) // 2, r1 + 1 - r0))
            used = PG.used_words([t for t in tiles if t.get('part') == part]); budget = R['budgets'].get(part)
            if budget is not None and used > budget: raise SystemExit(f'part {part}: {used} words with its expressions, its share is {budget}')
        if not PG.pack(tiles): raise SystemExit('the tiles do not fit on the page')
        s.tiles, s.palettes, s.groups = tiles, palettes, glist
        s.pal_at = PG.place_palettes(glist)
        # where each face reads: {face: (tile, [(x, y) texel of the tile per vertex])}
        s.paint = {}
        for t in tiles:
            for n in t['charts']:
                for k, uv in CH.corners(s.charts[n], (t['w'], t['h'])).items(): s.paint[k] = (t, uv)
        return tiles

    def inked(s, rgb, laid):
        """The skin baked under a mark, with DR's image of the mark drawn over it texel for texel, DR's own alpha
        kept (the grey edge of a stroke stays a mix of ink and skin)."""
        im = s.src.M.image(laid['image']); H, W = im.shape[:2]; h, w = rgb.shape[:2]
        y, x = np.mgrid[0:h, 0:w]; U = x + laid['origin'][0]; V = y + laid['origin'][1]; x0, y0, x1, y1 = laid['box']
        px = im[V % H, U % W].astype(float); a = np.where((U >= x0) & (U < x1) & (V >= y0) & (V < y1), px[..., 3] / 255.0, 0.0)[..., None]
        return a * px[..., :3] + (1 - a) * rgb

    def repeated(s, name, size, part):
        """A tile that is DR's own image, not a bake: the image of the triangles `chart.repeat` (a link of a
        chain), cropped to the lines it draws on and laid side by side to the width asked. DR's texels come as
        they are ; every face of the chart reads the whole tile."""
        c = s.charts[name]; w, h = size; i = int(np.bincount(s.dr.img[c.repeat & (s.dr.img >= 0)]).argmax()); im = s.dr.images[i]
        if w % im.shape[1]: raise SystemExit(f'{name}: its tile is a whole number of DR images wide ({im.shape[1]} texels each)')
        rows = np.nonzero((im[..., 3] >= BK.CUTOUT).any(1))[0]; mid = (rows.min() + rows.max() + 1) // 2
        y0 = int(np.clip(mid - h // 2, 0, im.shape[0] - h)); crop = np.tile(im[y0:y0 + h], (1, w // im.shape[1], 1))
        ok = crop[..., 3] >= BK.CUTOUT
        return dict(name=name, charts=[name], w=w, h=h, deep=False, group=name, kind='bake', part=part, rgb=crop[..., :3].astype(float),
                    ok=ok, cover=ok.astype(float), cutout=True,
                    stats=dict(points=0, missed=0.0, outside=0.0, gap=0.0, signed_gap=0.0, dr_fineness=0.0, triangles=int(c.repeat.sum()),
                               dr_image=[int(im.shape[1]), int(im.shape[0])], lines=[y0, y0 + h], times=w // im.shape[1]))

    def chequered(s):
        """The same tiles with a chequerboard in place of the paint (cells of 4 texels, two tones of a hue per
        tile): the shape of a part without its paint, where a flat colour would hide a face turned inside out or
        a piece without relief. Returns (tiles, palettes)."""
        import colorsys
        tiles = []; palettes = {}
        for i, t in enumerate(s.tiles):
            t2 = dict(t)
            if t['kind'] != 'flat':
                y, x = np.mgrid[0:t['h'], 0:t['w']]; t2['index'] = ((x // 4 + y // 4) % 2).astype(int)
                r, g, b = colorsys.hsv_to_rgb((i * 0.31) % 1.0, 0.45, 1.0)
                palettes[t['group']] = PG.to5(np.array([[r * 255, g * 255, b * 255], [r * 110, g * 110, b * 110]]))
                if t.get('cutout'):                      # the chequerboard keeps the holes
                    t2['index'] = np.where(t['index'] > 0, t2['index'] + 1, 0)
                    palettes[t['group']] = np.vstack([np.array([PG.TRANSPARENT]), palettes[t['group']]])
            else: palettes[t['group']] = s.palettes[t['group']]
            tiles.append(t2)
        return tiles, palettes

    # ---- model
    def faces(s):
        """The body's faces with their place on the page: material and (u, v) per vertex."""
        B = s.B; rank = {p: RU.DRAW.index(RU.PIECES[p][0][0]) for p in RU.PIECES}
        swatch = next((t for t in s.tiles if t['kind'] == 'flat'), None); out = []; s.traced = {}
        corner = {0: (1, 1), 1: (2, 1), 2: (2, 2), 3: (1, 2)}; cut = (B.recipe.get('joints') or {}).get('split', ())
        for k, f in enumerate(B.F):
            d = B.drawer(f, rank); c = RU.COLOUR_INDEX[d]
            if k in s.paint: t, uv = s.paint[k]
            else: t = swatch; uv = [(SWATCH * (c % 4) + corner[j][0], SWATCH * (c // 4) + corner[j][1]) for j in range(len(f['v']))]
            s.traced.setdefault(t['name'], []).append(uv)
            # joints.split (body recipe): the quads of these pieces as the two triangles the engine draws. A quad an arm
            # twists folds over: its far half was drawn over its near one ; apart, each is kept or dropped on its own, and
            # none has to be drawn from both sides any more (from behind, some showed over the edge of the elbow)
            apart = d.rsplit('_', 1)[0] in cut
            for h in (((0, 1, 3), (1, 2, 3)) if len(f['v']) == 4 and apart else (range(len(f['v'])),)):
                out.append(dict(v=[f['v'][j] for j in h], colour=c, flat=f['flat'], two=f['two'] and not apart, bias=f['bias'], piece=d,
                                mat=PG.material(t, s.pal_at[t['group']]), uv=[PG.corner(t, *uv[j]) for j in h]))
        return out

    def write(s, name, out=None):
        B = s.B; src = s.src; out = Path(out) if out else OUT / name; out.mkdir(parents=True, exist_ok=True)
        N = B.normals(); at = B.laid(); verts = [dict(p=at[i], pieces=v['pieces'], n=N[i]) for i, v in enumerate(B.V)]
        colours = LI.light(B, src, verts, B.recipe['lit']) if B.recipe.get('lit') else None
        faces = s.faces()
        pieces = {p: dict(rows=list(rows), R=src.frame[rows[0]]['R'], origin=src.frame[rows[0]]['origin'])
                  for p, (rows, part, side) in RU.PIECES.items()}
        bones = {r: dict(offset=f['offset'], parent_part=f['parent_part']) for r, f in src.frame.items()}
        ttt1 = out / f'{name}-ttt1.3dm'; scale = src.sheet['header']['scale_percent']; poses = None
        if s.wings:
            # the wings have no bone: they are the chest's second row, with a list of positions per pose
            first, second = RU.PIECES['chest'][0]
            wv, wf, lists, table = s.wing_faces(len(verts)); verts += wv; faces += wf
            pieces['chest'] = dict(pieces['chest'], rows=[first])
            pieces['wings'] = dict(rows=[second], R=src.frame[first]['R'], origin=src.frame[first]['origin'])
            poses = {second: dict(lists=lists, table=table)}
        draw = list(RU.DRAW)
        for t in s.hang:
            # an accessory row: its bone has no animation channel, the game swings it ; drawn after the animated rows
            hv, hf = s.hang_faces(t, len(verts)); verts += hv; faces += hf
            pieces[t['name']] = dict(rows=[t['row']], R=t['R'], origin=t['origin'])
            bones[t['row']] = dict(offset=t['bone']['offset'], parent_part=t['bone']['parent_part'], rotation=t['bone']['rotation'])
            draw.append(t['row'])
        for t in s.long:
            hv, hf = s.long_faces(t, len(verts)); verts += hv; faces += hf
            for k in t['links']:
                pieces[k['name']] = dict(rows=[k['row']], R=k['R'], origin=k['origin']); bones[k['row']] = k['bone']; draw.append(k['row'])
        swing = [k['row'] for t in s.long for k in t['links']]; swing = sorted(swing + [t['row'] for t in s.hang]) if swing else ()
        rep = WR.write_3dmk(ttt1, scale, bones, pieces, draw, verts, faces, poses=poses, colours=colours)
        if s.hand:
            rows = s.hand_rows({r: x['slot_of'] for r, x in rep['rows'].items()})
            rep = WR.write_3dmk(ttt1, scale, bones, pieces, draw, verts, faces, hands=rows, poses=poses, colours=colours)
            for side, H in s.hand.items():
                for k, p in enumerate(H['paint']['polys']):
                    t = s.hand_tile(side, k); c = s.hand_corners(side, k, t)
                    s.traced.setdefault(t['name'], []).append(c if len(c) == 3 else [c[0], c[1], c[3], c[2]])
        (out / 'textures.tex').write_bytes(PG.tim_stream(s.tiles, s.pal_at, s.palettes, s.stp))
        shown = [next(t for t in s.tiles if t['name'] == 'mask.skin')] + [t for t in s.tiles if t['kind'] == 'face'] if s.face else []
        log = WR.to_engine(ttt1, out / 'textures.tex', out / name, [(t['x'], t['y'], *PG.words_of(t)) for t in shown], swing)
        s.face_file = s.write_face(out / f'{name}.face', log, shown)
        s.semi = WR.write_semi(out / f'{name}.semi', out / f'{name}.tim')
        HG = wing_tool('hang'); hung = s.hang + [k for t in s.long for k in t['links']]
        s.springs = HG.write_acc(out / f'{name}.acc', out / f'{name}.3dm', hung, HG.own_bones(log)) if hung else {}
        # where the fighter's beam leaves its head (recipe key beam: the name of a ring, the middle of whose vertices
        # it is): <model>.beam, 'BEM1' and the point in the frame of the head's row, as a vertex of the head is
        # stored. The game starts the beam there, carried by the head's bone, instead of at the arcade's fixed offset
        # from the joint (src/tekken3_ttt1_model_files.c read_beam)
        (out / f'{name}.beam').unlink(missing_ok=True); s.beam = None
        if s.recipe.get('beam'):
            ids = B.rings[s.recipe['beam']]['v']; hp = pieces['head']
            L = hp['R'].T @ (np.mean([at[i] for i in ids], axis=0) - hp['origin'])
            s.beam = [int(round(float(c))) for c in L]
            (out / f'{name}.beam').write_bytes(b'BEM1' + struct.pack('<3h', *s.beam))
        ct, cp = s.chequered()
        (out / 'textures-checker.tex').write_bytes(PG.tim_stream(ct, s.pal_at, cp))
        WR.to_engine(ttt1, out / 'textures-checker.tex', out / f'{name}-checker', swing=swing)
        PG.picture(s.tiles, s.palettes, polygons=s.traced).save(out / 'page.png')
        info = s.report(name, rep, log, out)
        if s.face_file: info['face'] = s.face_file
        if s.seams: info['seams'] = s.seams
        if s.beam: info['beam'] = dict(ring=s.recipe['beam'], point=s.beam)
        (out / 'parts.json').write_text(json.dumps(info, indent=1, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
        return info

    def write_face(s, path, log, shown):
        """The model's .face file, read by the game beside the model: 'FACE', the image shown (x, y, w, h in words and
        lines, where the conversion left it), the number of the expression of a blink, the number of expressions,
        the place of each, then the expressions of the engine's two flags (a move marked 0x800 ; a move of attribute
        4). An expression the fighter lacks is written as a number past the last (the game then changes nothing)."""
        path.unlink(missing_ok=True)
        if not shown: return None
        m = re.search(r'^face: (.*)$', log, re.M); at = [p for p in m.group(1).split(';')] if m else []
        if len(at) != len(shown) or 'removed' in at: raise SystemExit(f'face: the conversion did not keep the images of the face ({m.group(1) if m else "no line"})')
        at = [tuple(int(v) for v in p.split(',')) for p in at]; es = s.face['spec']; none = 6
        role = lambda r: next((i + 1 for i, e in enumerate(es) if r in e.get('roles', ())), none)
        w, h = PG.words_of(shown[0]); box = s.face['box']
        if box != (0, 0, w, h):                                                        # the expressions hold a part of the image: so does the one they replace
            x, y = at[0]; cut_image(path.with_suffix('.tim'), (x, y, w, h), box); at[0] = (x + box[0], y + box[1]); w, h = box[2:]
        path.write_bytes(b'FACE' + struct.pack(f'<6H{2 * len(es)}H2H', *at[0], w, h, role('blink'), len(es), *[v for p in at[1:] for v in p], role('flag_a'), role('flag_b')))
        return dict(shown=list(at[0]), size=[w, h], expressions={e['name']: list(p) for e, p in zip(es, at[1:])}, blink=role('blink'), flag_a=role('flag_a'), flag_b=role('flag_b'))

    def report(s, name, rep, log, out):
        R = s.recipe; m = re.search(r'(\d+) bytes, (\d+) relocations, (\d+) welds', log)
        tex = next((l for l in log.splitlines() if l.startswith('textures:')), '')
        tiles = []; by_part = {}
        for t in sorted(s.tiles, key=lambda t: (t['x'], t['y'])):
            words = PG.words_of(t)[0] * PG.words_of(t)[1]
            d = dict(name=t['name'], part=t['part'], kind=t['kind'], charts=t['charts'], size=[t['w'], t['h']], words=words,
                     at=[t['x'], t['y']], palette=list(s.pal_at[t['group']]), colours=int(len(s.palettes[t['group']])),
                     error_mean=round(t['error'][0], 2), error_p99=round(t['error'][1], 1))
            if t['kind'] == 'bake':
                c = s.charts[t['charts'][0]]
                d.update(on_body_mm=[round(c.width, 1), round(c.height, 1)],
                         mm_per_texel=[round(c.width / t['w'], 2), round(c.height / t['h'], 2)],
                         texels_per_100x100=round(t['w'] * t['h'] / max(c.width * c.height, 1e-9) * 1e4, 1),
                         bake={k: ([round(x, 2) for x in v] if isinstance(v, list) else round(v, 3) if isinstance(v, float) else v) for k, v in t['stats'].items()})
            if t['kind'] != 'flat': by_part[t['part']] = by_part.get(t['part'], 0) + words
            tiles.append(d)
        tri = {}
        for r, x in rep['rows'].items():
            part = RU.PIECES[x['piece']][1] if x['piece'] in RU.PIECES else TITLES.get(x['piece'], x['piece']); tri[part] = tri.get(part, 0) + x['triangles']
        used = sum(by_part.values()); head = sum(w for p, w in by_part.items() if p in R['head_parts']); whole = PG.PAGE_W * PG.PAGES * PG.PAGE_H
        acc = sum(w for p, w in by_part.items() if p in R['accessory_parts'])
        if used - head - acc > R['page_budget']: raise SystemExit(f"body and hands: {used - head - acc} words, their share is {R['page_budget']}")
        if R['head_budget'] is not None and head > R['head_budget']: raise SystemExit(f"head: {head} words, its share is {R['head_budget']}")
        if R['accessory_budget'] is not None and acc > R['accessory_budget']: raise SystemExit(f"accessories: {acc} words, their share is {R['accessory_budget']}")
        wings = dict(s.wings['measures'], lists=len(s.wings['lists']), bias=s.wings['bias'], rows={r: {k: v for k, v in x.items() if k != 'slot_of'} for r, x in rep['rows'].items() if x['piece'] == 'wings'}) if s.wings else None
        if s.hand: tri['hands'] = sum(len(p) - 2 for H in s.hand.values() for p in H['paint']['hand'].polys)
        hands = {side: dict(polygons=len(H['paint']['polys']), mean_distance=round(float(np.mean([p['distance'] for p in H['paint']['polys']])), 1),
                            lists=H['json']['lists']) for side, H in s.hand.items()}
        if s.hand: hands['own_images'] = s.hand_stretched
        hanging = [dict(name=t['name'], row=t['row'], bone=t['bone'], engine_bone=s.springs.get(t['name']), spring=t['spring'], tile=t['tile'], quads=len(t['quads']),
                        triangles=len(t['triangles']), positions=len(t['positions']), dr=t['dr'],
                        rows={r: {k: v for k, v in x.items() if k != 'slot_of'} for r, x in rep['rows'].items() if x['piece'] == t['name']}) for t in s.hang]
        hanging += [dict(name=t['name'], bias=t['bias'], positions=len(t['positions']), polygons=len(t['faces']), dr=t['dr'],
                         links=[dict({k: v for k, v in x.items() if k not in ('R', 'origin')}, engine_bone=s.springs.get(x['name'])) for x in t['links']],
                         rows={r: {k: v for k, v in x.items() if k != 'slot_of'} for r, x in rep['rows'].items() if x['piece'] in {y['name'] for y in t['links']}}) for t in s.long]
        return dict(costume=s.costume, name=name, recipe=R.get('_file'), hands=hands, wings=wings, hanging=hanging,
                    page=dict(words_painted=used, budget=R['page_budget'], whole=whole, body=used - head - acc, head=head, head_budget=R['head_budget'],
                              accessories=acc, accessory_budget=R['accessory_budget'], free=whole - used,
                              parts={p: dict(words=w, budget=R['budgets'].get(p), validated=R['parts'][p].get('validated')) for p, w in by_part.items()}),
                    sharing={b: dict(shared=v[0], difference=v[1]) for b, v in s.sharing.items()},
                    tiles=tiles,
                    model=dict(polygons=rep['polygons'], triangles=sum(tri.values()), triangles_by_part=tri, bytes_ttt1=rep['bytes'],
                               engine_bytes=int(m.group(1)) if m else None, relocations=int(m.group(2)) if m else None,
                               welds_turned_into_copies=int(m.group(3)) if m else None, texture_plan=tex),
                    files={f.name: hashlib.sha1(f.read_bytes()).hexdigest() for f in sorted(out.iterdir()) if f.suffix in ('.3dm', '.tim', '.tex', '.relocs')})


def cut_image(path, place, box):
    """Cuts one image of a .tim file around a rectangle of it (words and lines): every texel stays where it was, but the
    game looks an image up by its place and its size, and the rectangle the expressions replace becomes one of its own.
    Done once the model is converted: the conversion keeps in one piece the images a polygon reads across."""
    import texpack as TP
    data = path.read_bytes(); out = b''; found = 0; bx, by, bw, bh = box
    for t in TP.read_tims(data):
        x, y, w, h = t['x'], t['y'], t['w'], t['h']; here = (x, y, w, h) == tuple(place); found += here
        rows, cols = (sorted({0, by, by + bh, h}), sorted({0, bx, bx + bw, w})) if here else ([0, h], [0, w])
        for a, b in zip(rows, rows[1:]):
            for c, d in zip(cols, cols[1:]) if (a, b) == (by, by + bh) or not here else [(0, w)]:
                out += TP.write_tim(t['bpp'], x + c, y + a, d - c, b - a, [v for l in range(a, b) for v in t['pix'][l * w + c:l * w + d]], t['pal'])
    if found != 1: raise SystemExit(f'face: {found} images at {place} in {path.name}')
    path.write_bytes(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('costume'); ap.add_argument('part', nargs='?'); ap.add_argument('--name'); ap.add_argument('--out')
    ap.add_argument('--no-sheets', action='store_true')
    a = ap.parse_args(argv)
    P = Painter(a.costume); R = P.recipe
    if a.part and a.part not in R['parts']: raise SystemExit(f'{a.part}: not in the paint recipe ({list(R["parts"])})')
    P.run(); name = a.name or run_name(a.costume); out = Path(a.out) if a.out else OUT / name
    info = P.write(name, out)
    pg = info['page']
    print(f"{a.costume}: page of {pg['whole']} words: body and hands {pg['body']} of {pg['budget']}, head {pg['head']} of {pg['head_budget']}, "
          f"accessories {pg['accessories']} of {pg['accessory_budget']}, free {pg['free']}")
    print(f"{a.costume}: {pg['words_painted']} words painted ; model {info['model']['triangles']} triangles, "
          f"{info['model']['engine_bytes']} bytes, {info['model']['relocations']} relocations -> {out}")
    for p, x in pg['parts'].items(): print(f"  part {p}: {x['words']} words of {x['budget']}")
    for t in info['tiles']:
        if t['kind'] in ('hand', 'wing', 'hang'): print(f"  {t['name']:22} {t['size'][0]:3} x {t['size'][1]:<3} {t['words']:5} words  {'painted anew  ' if (info.get('hands') or {}).get('own_images', {}).get(t['name'][5:]) and t['kind'] == 'hand' else 'DR' + chr(39) + 's own image'}  colours {t['colours']:2}  error {t['error_mean']:.1f} (99 % under {t['error_p99']:.0f})")
        if t['kind'] != 'bake': continue
        b = t['bake']
        g = b.get('dr_mm_per_texel', [0, 0])
        print(f"  {t['name']:22} {t['size'][0]:3} x {t['size'][1]:<3} {t['words']:5} words  {t['mm_per_texel'][0]:.1f} x {t['mm_per_texel'][1]:.1f} mm a texel (DR {g[0]:.1f} x {g[1]:.1f})  "
              f"colours {t['colours']:2}  error {t['error_mean']:.1f} (99 % under {t['error_p99']:.0f})  gap {b['gap']:.1f} mm  missed {100 * b['missed']:.1f} %")
    for b, v in info['sharing'].items(): print(f"  {b}: left and right {'share one tile' if v['shared'] else 'have a tile each'} (difference {v['difference']})")
    if a.part == 'wings' and not a.no_sheets: wing_tool('sheet').sheets(P, name, out)
    elif a.part == 'hanging' and not a.no_sheets: wing_tool('sheet').hang_sheets(P, name, out)
    elif a.part and not a.no_sheets:
        try: import partsheet as PS               # the sheets: a private tool
        except ImportError: print('no sheets in this checkout (--no-sheets)'); return 0
        PS.sheets(P, a.part, name, out)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
