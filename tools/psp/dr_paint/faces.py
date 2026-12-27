#!/usr/bin/env python3
"""Face expressions of a DR fighter: images of the size of the face image, which the game copies over it.

DR's face does not move in a fight. What moves is another mesh, shown in the intros and the wins only (sub-file 16:
a mask of 1 600 to 2 000 triangles on 26 joints, eyes and the inside of the mouth as objects of their own), played
by one face animation per intro or win. The game this model is built for changes a face the way the arcade does:
the image the mask reads is replaced by another of the same size (the model's .face file lists them).

So an expression is made from DR's animated mask, and from nothing else:
  1. the animated mask is posed twice, at rest and at the expression (a frame of one of DR's face animations, or
     joints turned by a given share of what an animation turns them) ;
  2. both poses are baked into the tile of the face image, through the very rays the accepted image was baked with
     (the chart of the built mask: bake.py), so a texel stands for the same place of the face in the three images ;
  3. a texel changes when the two bakes differ by more than a threshold, and only inside the zone the expression
     is meant to change (rows and columns of the tile) ; a changed texel takes the colour of the posed bake,
     corrected by what separates the accepted image from the bake of the rest pose around it ;
  4. every other texel is the accepted image's, index for index.

    python tools/psp/dr_paint/faces.py "Devil Jin c0" survey          (what each face animation does, frame by frame)
    python tools/psp/dr_paint/faces.py "Devil Jin c0" openings        (how open the eye and the mouth are, frame by frame)
    python tools/psp/dr_paint/faces.py "Devil Jin c0" candidates      (the board an expression is chosen on)
    python tools/psp/dr_paint/faces.py "Devil Jin c0" build blink     (one expression of the recipe, with its sheet)
"""
from __future__ import annotations

import argparse, copy, json, math, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'dr_body'), str(HERE.parent / 'study'), str(HERE.parent)]
import bake as BK

GLOBES = (100, 109)          # joints: the eyeballs ; 98, 107 the upper lids ; 97, 106 the lower lids ; 99, 108 and 101, 110 the brows ;
LIDS = (98, 107)             # 85 the jaw (the chin and the lower teeth) ; 90, 91 the tongue ; 86 to 89, 92, 93, 96, 102, 105 the lips ;
JAW = 85                     # 94, 95, 103, 104 the cheeks. The upper teeth are carried by the head (a joint of the body, under FACE)
FACE = 85                    # the first joint of the face
EYE, MOUTH = 1, 2            # kinds of triangle (Posed.kind): 0 skin and ears, 1 an eyeball, 2 teeth and inside of the mouth
TONGUE = (90, 91)            # the tongue, which some masks keep in the object of the skin
UPPER, LOWER = 1, 2          # rows of teeth (Posed.row): 0 neither


def inside_object(tobj, globe):
    """The object of the animated mask that holds the eyeballs, and with them the teeth and the inside of the mouth. Its
    place in the mask is each fighter's own: 2 after the skin and the ears, or 0 before them."""
    o, n = np.unique(tobj[globe], return_counts=True)
    if not len(o): raise ValueError('the animated mask has no eyeball')
    return int(o[n.argmax()])


class Posed:
    """The animated mask at a pose, as bake.Dr reads a source: triangles, their object, no side, all of the head."""

    def __init__(s, M, S=None):
        s.M = M; s.m = m = M.mesh(16); keep = m.live
        s.T = m.T[keep]; s.P = m.posed(S)[s.T]; s.tobj = m.tobj[keep]
        s.tside = np.full(len(s.T), ''); s.tpart = np.full(len(s.T), 'head')
        dom = m.dom[s.T]; globe = np.isin(dom, GLOBES).any(1); s.inside = inside_object(s.tobj, globe)
        s.kind = np.where((s.tobj != s.inside) & ~np.isin(dom, TONGUE).all(1), 0, np.where(globe, EYE, MOUTH))
        s.row = np.where(s.kind != MOUTH, 0, np.where((dom < FACE).all(1), UPPER, np.where((dom == JAW).all(1), LOWER, 0)))


def angle_axis(R):
    """(angle in radians, unit axis) of a rotation matrix."""
    a = math.acos(max(-1.0, min(1.0, (np.trace(R) - 1) / 2)))
    v = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]])
    n = np.linalg.norm(v)
    return a, (v / n if n > 1e-9 else np.array([1.0, 0, 0]))


def rotation(a, v):
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * (K @ K)


def locals_of(M, sk, spec):
    """Locals of the face joints of a pose: {joint: 4 x 4}.
    spec: frame [animation, frame]: the joints as that frame has them ;
          only [joints]: of that frame, these joints alone ; the others as the pose `over` has them (a spec of the
                 same kind ; none: the rest pose of the mesh, whose mouth is open) ;
          share: the rotation from rest to the frame, taken that many times (1: the frame ; 1.3: 30 % further on
                 the same axis), and the translation from rest in the same proportion ;
          mirror True: the left joint of each pair takes the pose of the right one, mirrored (not written yet: the
                 poses used are symmetric to less than a degree, which the survey prints)."""
    if not spec or 'frame' not in spec: return {}
    a, f = spec['frame']; L = M.face_locals(a, f, sk); only = spec.get('only'); k = float(spec.get('share', 1.0)); out = locals_of(M, sk, spec.get('over'))
    for j, m in L.items():
        if only is not None and j not in only: continue
        if k != 1.0:
            R0 = sk.L[j][:3, :3]; ang, ax = angle_axis(R0.T @ m[:3, :3]); m = m.copy()
            m[:3, :3] = R0 @ rotation(ang * k, ax); m[:3, 3] = sk.L[j][:3, 3] + k * (m[:3, 3] - sk.L[j][:3, 3])
        out[j] = m
    return out


class Faces:
    """The expressions of a painted fighter. P: a part.Painter that has run (its tile mask.skin is the face image)."""

    def __init__(s, P):
        s.P = P; s.B = P.B; s.M = P.src.M; s.sk = s.M.skeleton_of(16)
        s.tile = next(t for t in P.tiles if t['name'] == 'mask.skin'); s.size = (s.tile['w'], s.tile['h'])
        s.chart = ch = copy.copy(P.charts['mask.skin']); ch.parts = None; ch.only = None; ch.hide = None
        s.spec = P.recipe['parts']['mask']; s._bakes = {}

    def skin(s, spec): return s.sk.skin(locals_of(s.M, s.sk, spec)) if spec and 'frame' in spec else None

    def chart_from(s, back=0.0):
        """The chart of the face image read from the front, as the textures of Jin v3's expressions were rendered: from
        a point `back` millimetres behind the head, so that a texel shows what stands straight ahead of its place on
        the built mask (0: the chart the accepted image was baked with, read from the centre of the head). Read from
        the centre, a lip that curls up before the teeth hides them: the lips came out thick and the teeth thin."""
        if not back: return s.chart
        ch = copy.copy(s.chart); ch.inner = np.array(ch.inner, float) - np.array([0, 0, back * s.B.scale]); ch.reach = float(ch.reach) + 1.5 * back * s.B.scale
        return ch

    def bake(s, spec=None, back=0.0):
        """The animated mask at a pose, baked in the tile of the face image as the accepted image was baked from the
        head of the fight: dict(rgb (h, w, 3), cover, object (h, w): the object most of a texel's points fell on)."""
        key = json.dumps([spec, back], sort_keys=True)
        if key in s._bakes: return s._bakes[key]
        src = Posed(s.M, s.skin(spec)); dr = BK.Dr(src); B = s.B; old = B.src; B.src = src
        try:
            b = BK.bake(B, s.chart_from(back), s.size, dr, n=s.P.recipe['samples'], how='object', smooth='mask.skin' in s.spec.get('smooth', ()), blend='mask.skin' in s.spec.get('blend', ()))
            b['object'] = s.objects(src, dr, back)
        finally: B.src = old
        rgb, ok = BK.fill(b['rgb'], b['cover']); b['rgb'] = rgb
        s._bakes[key] = b; return b

    def objects(s, src, dr, back=0.0):
        """Per texel, the share of its points whose ray meets first the eye, and the inside of the mouth ; of the
        mouth: the share that meets the upper teeth, the lower teeth, and the mean colour DR gives each row there."""
        w, h = s.size; X, Y, PT, FA = BK.samples(s.B, s.chart, s.size, s.P.recipe['samples']); ch = s.chart_from(back)
        PT = PT - ch.moved; C = np.broadcast_to(ch.inner - ch.moved, PT.shape)
        D = PT - C; sx = np.linalg.norm(D, axis=1); D = D / np.maximum(sx, 1e-9)[:, None]
        smax = np.minimum(sx * BK.WINDOW[0] + BK.WINDOW[1] * s.B.scale, ch.reach)
        tri, bary, _ = BK.cast(C, D, dr.P, smax, layers=1); t0 = np.maximum(tri[:, 0], 0); ob = np.where(tri[:, 0] >= 0, src.kind[t0], -1)
        cnt = np.zeros((h, w)); np.add.at(cnt, (Y, X), 1); out = {}
        for name, o in (('eye', EYE), ('mouth', MOUTH)):
            a = np.zeros((h, w)); np.add.at(a, (Y, X), ob == o); out[name] = a / np.maximum(cnt, 1)
        row = np.where(tri[:, 0] >= 0, src.row[t0], 0)
        if (row > 0).any(): col = dr.colour(t0, bary[:, 0], np.zeros(len(t0), bool))[0][:, :3]
        for name, o in (('upper', UPPER), ('lower', LOWER)):
            k = row == o; a = np.zeros((h, w)); np.add.at(a, (Y, X), k); out[name] = a / np.maximum(cnt, 1)
            c = np.zeros((h, w, 3))
            if k.any(): np.add.at(c, (Y[k], X[k]), col[k])
            out[name + '_rgb'] = c / np.maximum(a, 1)[..., None]
        return out

    def teeth(s, out, posed, changed):
        """The inside of an open mouth painted as Namco paints it in the arcade game (rule of the recipe, parts.mask.
        teeth: measured on the grimaces of TTT1 by ttt1_teeth.py). A face image is laid on a mask whose mouth is shut:
        the teeth cannot stand behind the lips, nor the upper teeth before the lower ones ; the paint has to say it.
          tone, saturation  the lightest teeth are as light as the lit skin round the mouth and no lighter, and keep
                            part of the skin's hue (a white tooth on a dark face comes forward) ;
          shadow            a line of shadow runs right above the teeth (times the skin) ;
          top               the first row of the upper teeth is darker than the next (the lip's shadow on them) ;
          line              a dark row parts the upper teeth from the lower teeth (times the teeth next to it): without
                            it the two rows read as one row of long teeth. Where the lower teeth show on two rows
                            of texels or more, it is the last texel of the upper teeth (Namco's TTT1 faces, Jin's
                            among them, shouting) ; where they show on one, it is that row itself, the lower teeth
                            darker behind the upper ones (Namco's TTT1 faces with their teeth set). The lower teeth are
                            a row of their own as soon as `lower` of a texel's points meet them (DR shows 3.5 mm
                            of them under the upper teeth: a texel and a half), painted with DR's own image of them.
        Returns (image, changed, measures)."""
        rule = s.spec.get('teeth'); O = posed['object']; mo = (O['mouth'] >= 0.5) & changed
        if not rule or not mo.any(): return out, changed, None
        import numeric as NU
        lum = lambda c: (np.asarray(c, float) * [.299, .587, .114]).sum(-1); sat = lambda c: (c.max(-1) - c.min(-1)) / np.maximum(c.max(-1), 1)
        R = s.tile['rgb']; h, w = R.shape[:2]; out = out.copy(); changed = changed.copy()
        # the two rows: a texel is of the lower teeth when more of its points meet them than the upper teeth
        under = np.zeros((h, w), bool); under[1:] = mo[:-1]                                      # right under a texel of the inside of the mouth
        low = (O['lower'] >= float(rule.get('lower', 0.3))) & (O['lower'] > O['upper']) & (mo | under); up = mo & ~low & (O['upper'] > 0)
        out[low] = O['lower_rgb'][low]; changed |= low; mo = mo | low
        ys, xs = np.nonzero(mo); band = np.zeros((h, w), bool); band[max(0, ys.min() - 8):ys.max() + 9] = True
        skin = band & ~NU.binary_dilation(changed, iterations=2); c_s = np.median(R[skin], axis=0); skin_l = float(np.median(lum(R[skin]))); lit = float(np.percentile(lum(R[skin]), 90))
        T = out[mo]; lt = lum(T); before = dict(teeth_over_lit=float(np.percentile(lt, 90) / lit), saturation_over_skin=float(np.median(sat(T[lt >= np.median(lt)])) / max(np.median(sat(R[skin])), 1e-6)))
        k = min(1.0, float(rule['tone']) * lit / max(np.percentile(lt, 90), 1e-6))              # never lighter than Namco's, never lightened
        g = lum(c_s); tint = g + float(rule['saturation']) * (c_s - g); tint = tint / lum(tint)   # the skin's hue, at a share of its saturation
        Lm = np.zeros((h, w)); Lm[mo] = lt * k; line, tops, lines = [], [], []
        for x in np.unique(xs):
            col = np.sort(ys[xs == x]); u = [y for y in col if up[y, x]]; lo = [y for y in col if low[y, x]]
            if len(u) >= 3:                                                                      # the lip's shadow on the first row of the upper teeth
                body = float(np.median([Lm[y, x] for y in u[1:]])); cap = float(rule['top']) * body
                Lm[u[0], x] = min(Lm[u[0], x], cap); tops.append(Lm[u[0], x] / max(body, 1e-6))
            if lo and len(u) >= 2 and u[-1] + 1 == lo[0]:                                        # the dark row that parts the two rows of teeth
                if len(lo) >= 2 and len(u) >= 3:                                                  # two rows of lower teeth or more: the last texel of the upper teeth
                    side = (float(np.mean([Lm[y, x] for y in u[1:-1]])) + float(np.mean([Lm[y, x] for y in lo]))) / 2; y = u[-1]
                else: side = float(np.max([Lm[y, x] for y in u[1:]])); y = lo[0]                    # one row of them: that row itself, the lower teeth behind the upper ones
                cap = float(rule['line']) * side; Lm[y, x] = min(Lm[y, x], cap); lines.append(Lm[y, x] / max(side, 1e-6))
            y = col.min() - 1                                                                    # the line of shadow above the teeth
            if y >= 0 and not mo[y, x]:
                l0 = float(lum(out[y, x])); cap = float(rule['shadow']) * skin_l; line.append(min(l0, cap) / skin_l)
                if l0 > cap: out[y, x] = out[y, x] * cap / l0; changed[y, x] = True
        out[mo] = np.clip(Lm[mo][:, None] * tint[None], 0, 255)
        # the texels no point of the mask reads (the gutter past the middle line of the face) repeat their neighbour, as the
        # bake left them: or the teeth before they were painted show in a stripe down the middle of the mouth
        gut = (posed['cover'] <= 0) & NU.binary_dilation(mo, iterations=3)
        if gut.any(): iy, ix = NU.nearest_indices(posed['cover'] <= 0); out[gut] = out[iy[gut], ix[gut]]; changed |= gut
        T = out[mo]; lt = lum(T); med = lambda v: float(np.median(v)) if len(v) else None
        after = dict(teeth_over_lit=float(np.percentile(lt, 90) / lit), saturation_over_skin=float(np.median(sat(T[lt >= np.median(lt)])) / max(np.median(sat(R[skin])), 1e-6)),
                     gaps_over_teeth=float(np.median(lt[lt < np.median(lt)]) / np.median(lt[lt >= np.median(lt)])), line_above_over_skin=med(line),
                     top_row_over_next=med(tops), line_between_rows=med(lines), columns_with_two_rows=len(lines),
                     rows_upper=[int(v) for v in np.nonzero(up.any(1))[0][[0, -1]]] if up.any() else None, rows_lower=[int(v) for v in np.nonzero(low.any(1))[0][[0, -1]]] if low.any() else None)
        return out, changed, dict(texels=int(mo.sum()), upper=int(up.sum()), lower=int(low.sum()), skin=skin_l, lit_skin=lit, scale=k, before=before, after=after,
                                  rule={k_: rule[k_] for k_ in ('tone', 'saturation', 'shadow', 'top', 'line')})

    def expression(s, e):
        """One expression of the recipe: dict(rgb: the image, changed (h, w) bool, rest and posed: the two bakes,
        outside: texels over the threshold that the zone leaves out)."""
        import numeric as NU
        back = float(e.get('from_front', 0.0)); rest = s.bake(e.get('rest'), back); posed = s.bake(e['pose'], back); R = s.tile['rgb']; h, w = R.shape[:2]
        d = np.abs(posed['rgb'] - rest['rgb']).max(-1); over = d > float(e.get('threshold', 12.0))
        zone = np.zeros((h, w), bool); (x0, x1), (y0, y1) = e.get('columns', (0, w - 1)), e.get('rows', (0, h - 1)); zone[y0:y1 + 1, x0:x1 + 1] = True
        changed = over & zone
        if e.get('close'):
            # a texel left between changed ones changes too: under the threshold between the two bakes, it may still
            # be far from them in the accepted image (the lip line of the mask of the fight is not, texel for texel,
            # that of the animated mask), and it stood out as a light dot in the dark of an open mouth
            changed = NU.binary_closing(np.pad(changed, 1), np.ones((3, 3), bool))[1:-1, 1:-1] & zone | changed
        # what separates the accepted image from the bake of the rest pose, around a changed texel: the mean of their
        # difference over the unchanged texels nearby (the two are baked from two meshes of DR, lit and painted alike
        # but not texel for texel)
        k = int(e.get('match', 5)); keep = (~changed).astype(float); diff = (R - rest['rgb']) * keep[..., None]
        num = np.stack([NU.uniform_filter(diff[..., i], k, mode='nearest') for i in range(3)], -1); den = NU.uniform_filter(keep, k, mode='nearest')
        shift = np.where(den[..., None] > 1e-6, num / np.maximum(den, 1e-6)[..., None], 0.0) * float(e.get('match_share', 1.0))
        out = R.copy(); out[changed] = np.clip(posed['rgb'] + shift, 0, 255)[changed]
        out, changed, teeth = s.teeth(out, posed, changed)
        return dict(rgb=out, changed=changed, outside=over & ~zone, rest=rest, posed=posed, difference=d, teeth=teeth)


    def indexed(s, expressions):
        """The palette of the face image with the colours the expressions add, and each expression as indices:
        (palette (k, 3) of 5 bits a channel, [index (h, w)]). The accepted image keeps its entries where they are ;
        an unchanged texel keeps its index ; the changed ones share the entries left."""
        import page as PG
        hue = s.spec.get('even', {}).get('mask.skin')
        if hue:                                            # a skin that keeps its hue (page.palette_even)
            pal = np.asarray(s.P.palettes['mask.skin'], int); new = [x['rgb'][x['changed']] for x in expressions]; allc = np.concatenate(new) if new else np.zeros((0, 3))
            if len(allc) and len(pal) < 256: pal = np.vstack([pal, PG.palette_even(allc, 256 - len(pal), hue)[0]])
            out = []
            for x, c in zip(expressions, new):
                idx = s.tile['index'].copy()
                if len(c): idx[x['changed']] = PG.apart(c * 31.0 / 255.0, pal, hue).argmin(1)
                out.append(idx)
            return pal, out
        pal0 = np.asarray(s.P.palettes['mask.skin'], int); idx0 = s.tile['index']; code = lambda c: c[..., 0] | c[..., 1] << 5 | c[..., 2] << 10
        new = [PG.to5(x['rgb'])[x['changed']] for x in expressions]; allc = np.concatenate(new) if new else np.zeros((0, 3), int)
        extra = allc[~np.isin(code(allc), code(pal0))] if len(allc) else allc
        add = PG.palette(extra, 256 - len(pal0))[0] if len(extra) and len(pal0) < 256 else np.zeros((0, 3), int)
        pal = np.vstack([pal0, add]); out = []
        for x, c5 in zip(expressions, new):
            idx = idx0.copy()
            if len(c5): idx[x['changed']] = (((c5[:, None, :] - pal[None]) ** 2) * PG.METRIC).sum(-1).argmin(1)
            out.append(idx)
        return pal, out


def survey(M, step=1):
    """What each face animation of a fighter does, frame by frame: how far the lids, the jaw and the eyeballs are
    turned from rest (degrees, right and left), read on the joints. Frames where a joint jumps by more than 40
    degrees from both its neighbours are the decoder's (dr_face_anim.py), not the game's: they are left out."""
    sk = M.skeleton_of(16); b, P = M.face_pack; out = []
    for a in range(P['n']):
        n = P['lengths'][a]; rows = []
        for f in range(0, n, step):
            L = M.face_locals(a, f, sk)
            rows.append([math.degrees(angle_axis(sk.L[j][:3, :3].T @ L[j][:3, :3])[0]) if j in L else 0.0 for j in (*LIDS, JAW, 100, 109)])
        r = np.array(rows); bad = np.zeros(len(r), bool)
        for i in range(1, len(r) - 1): bad[i] = bool((np.minimum(np.abs(r[i] - r[i - 1]), np.abs(r[i] - r[i + 1])) > 40).any())
        out.append(dict(animation=a, frames=n, angles=r, bad=bad))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('costume'); ap.add_argument('what', choices=['survey', 'openings', 'candidates', 'build']); ap.add_argument('name', nargs='?'); ap.add_argument('--out'); ap.add_argument('--step', type=int, default=3)
    a = ap.parse_args(argv)
    if a.what == 'survey':
        import corpus as C
        M = C.Model(a.costume)
        for s in survey(M):
            r = s['angles'][~s['bad']]; f = np.arange(s['frames'])[~s['bad']]
            print(f"animation {s['animation']}: {s['frames']} frames, {int(s['bad'].sum())} left out ; lids {r[:, 0].max():.1f} / {r[:, 1].max():.1f} deg at frame {f[r[:, 0].argmax()]} "
                  f"(frame 0: {r[0, 0]:.1f} / {r[0, 1]:.1f}) ; jaw {r[:, 2].max():.1f} at {f[r[:, 2].argmax()]} ; eyeballs {r[:, 3].max():.1f} / {r[:, 4].max():.1f}")
        return 0
    import part as PT
    try: import facesheet as FS                   # the sheets: a private tool
    except ImportError: FS = None
    P = PT.Painter(a.costume); P.run(); F = P.face['F'] if P.face else Faces(P)
    out = Path(a.out) if a.out else PT.OUT / PT.run_name(a.costume) / 'c5'
    if a.what == 'openings':
        # how open the eye and the mouth are in the face image, frame by frame: texels whose rays meet first the eye,
        # the inside of the mouth (the measure an expression is chosen on: the joints' angles do not tell)
        out.mkdir(parents=True, exist_ok=True); b, K = F.M.face_pack; res = {}; n0 = P.recipe['samples']; P.recipe['samples'] = 2
        (out / 'openings.json').unlink(missing_ok=True)
        o = F.objects(Posed(F.M), BK.Dr(Posed(F.M))); print(f"rest pose of the mesh: eye {o['eye'].sum():.1f} texels, mouth {o['mouth'].sum():.1f}", flush=True)
        for an in range(K['n']):
            rows = []
            for f in range(0, K['lengths'][an], a.step):
                src = Posed(F.M, F.skin(dict(frame=[an, f]))); o = F.objects(src, BK.Dr(src)); rows.append((f, float(o['eye'].sum()), float(o['mouth'].sum())))
            r = np.array(rows); res[an] = r.tolist()
            print(f"animation {an}: eye {r[0, 1]:.1f} texels at frame 0, least {r[:, 1].min():.1f} at {int(r[r[:, 1].argmin(), 0])}, most {r[:, 1].max():.1f} at {int(r[r[:, 1].argmax(), 0])} ; "
                  f"mouth {r[0, 2]:.1f} at frame 0, most {r[:, 2].max():.1f} at {int(r[r[:, 2].argmax(), 0])}", flush=True)
        P.recipe['samples'] = n0; (out / 'openings.json').write_text(json.dumps(res) + '\n', encoding='utf-8', newline='\n')
        return 0
    if a.what == 'candidates': FS.candidates(F, out); return 0
    FS.sheet(F, a.name, out)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
