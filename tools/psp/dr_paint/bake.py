"""Fills a chart of the built body with DR's paint, texel by texel, through the correspondence of the two surfaces.

A ring of the built body is a cut of DR's mesh seen from the centre of the cut and scaled about it (dr_body/shape.py).
The way back is the same line: a point of the built surface looks at DR along the ray that leaves the centre line
of its tube and passes through it. Where that ray leaves the parts of DR's body the tube was cut from is the
surface the point stands for, whatever the distance between the two (a build target makes a trunk thinner than
DR's ; a six-sided ring cuts corners ; a ring around feather roots stands off the skin between them).
So nothing is projected across a gap and nothing is blurred by it.

Per texel, n x n points are sent, each one reads DR's texture at the nearest texel, not a smoothed one. The
texel then takes, of the colours its points brought back, the one most of them agree on ('major'): DR's images
are drawn texel by texel with few colours, and a new image about as fine as DR's keeps a one-texel line as a
line of DR's own colour, where a mean ('mean': plain area sampling) would spread it over two texels at half
strength. Layers DR stacks on the skin with alpha (a painted mark, a buckle) are composed outermost first, as DR
draws them. The paint is DR's own: its painted shadows and gradients come as they are, no light is computed.
"""
from __future__ import annotations

import math, os, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'dr_body'), str(HERE.parent / 'study'), str(HERE.parent)]
import charts as CH

WINDOW = (2.2, 15.0)         # DR's surface is looked for up to a x (distance of the built point) + b from the centre,
                             # and never beyond the radius the piece's rings were cut with
VIVID = (75.0, 190.0, 0.5)   # a vivid colour: its channels that far apart, or all of them above the second number ; the share of a texel's points it takes to make the texel vivid (at a half, a stroke of 6.8 mm came out 9.4 mm wide ; at 0.6, 4.4)
FINER = 0.8                  # ... and read texel for texel when its texels are at least that share of the tile's
COARSER = 1.25               # DR's image is smoothed when its texels are that many times the tile's
LAYERS = 3                   # surfaces composed along one ray
CUTOUT = 96                  # alpha under which a texel of an opaque object is a hole (the bench's threshold)
FINE = 80                    # DR's fineness under a chart: this centile of its points (where DR paints it finest, or nearly)
BUDGET = 1_500_000           # rays x triangles tested at once, by all the threads together
THREADS = max(1, min(8, os.cpu_count() or 1))   # cast(): its rays shared out, numpy working outside the GIL


def mesh_normals(m):
    """The normal DR stores with each vertex of a mesh (study/corpus.py Mesh), in the mesh's own order (n, 3)."""
    import struct
    import dr_model as DM, ge_dump as GD
    out = []
    for o in m.objects:
        for c in o['chunks']:
            if struct.unpack_from('<H', m.nd, c + 4)[0] != 0x11: continue
            for vt, va, count, prim, uvs in DM.chunk_prims(m.nd, c)[1]:
                vf = GD.vformat(vt)
                out += [v.get('n') or (0.0, 0.0, 0.0) for v in GD.decode_vertices(m.nd[va:va + count * vf['stride']], vf, count)]
    N = np.array(out, float).reshape(-1, 3)
    return N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9)


class Dr:
    """DR's body as the bake reads it: the triangles of dr_body's Source (rest pose, body only, no additive pass)
    with their texture coordinates, image and how they are drawn."""

    def __init__(s, src, variant=0, skip_images=()):
        import sheets as SH
        m = src.m; M = src.M
        s.mesh = m; s.T = src.T; s.P = src.P; s.UV = m.UV[src.T]; s.side = src.tside; s.part = src.tpart
        blend = np.array([SH.blend_mode(o) for o in m.objects]); s.blend = blend[src.tobj]
        s.images = []; idx = {}; img = np.zeros(len(src.T), int) - 1; s.image_of_object = {}
        for oi in np.unique(src.tobj):
            g = M.gidx(m.objects[int(oi)]['tag'], variant)
            if g is None: continue
            if g not in idx: idx[g] = len(s.images); s.images.append(M.image(g))
            img[src.tobj == oi] = idx[g]; s.image_of_object[int(oi)] = idx[g]
        s.img = img; s.group = idx
        keep = (img >= 0) & ~np.isin(img, [idx[g] for g in skip_images if g in idx])
        if (s.blend == 2).any(): keep &= s.blend != 4          # a glossy layer: its colour texture, not the reflection under it
        s.keep = keep
        s.lo = s.P.min(1); s.hi = s.P.max(1); s.relief = np.zeros(len(s.P), bool)

    def reflected(s, tri, bary, chart, eyes):
        """Texture coordinates (n, 2) of points of a surface DR paints by reflection: its image is not laid on the
        surface, each point reads it where its normal points as the eye sees it (the middle of the image faces the
        eye). A baked texel has no eye: `eyes` of them stand round the tube, evenly, and each point is seen by the
        nearest, so that from any side the highlight DR shows there is there, once."""
        if not hasattr(s, 'N'): s.N = mesh_normals(s.mesh)[s.T]
        n = (bary[:, :, None] * s.N[tri]).sum(1); n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
        a = chart.axis[1]; u, v = chart.frame; step = 2 * math.pi / eyes
        th = np.arctan2(n @ v, n @ u); off = th - np.rint(th / step) * step; r = np.sqrt((n @ u) ** 2 + (n @ v) ** 2)
        return np.stack([0.5 + 0.499 * (n @ a), 0.5 - 0.499 * r * np.sin(off)], 1)

    def near(s, lo, hi, side='', parts=None, only=None, hide=None):
        """Triangles whose box meets the box (lo, hi), not of the other side of the body, of the parts named ; or
        the triangles `only`. What is rebuilt as a relief is seen by its own chart alone ; hide : more triangles
        this chart does not read."""
        if only is not None: return np.nonzero(s.keep & only)[0]
        k = s.keep & ~s.relief & (s.hi >= lo).all(1) & (s.lo <= hi).all(1)
        if hide is not None: k &= ~hide
        if side: k &= s.side != ('G' if side == 'D' else 'D')
        if parts is not None: k &= np.isin(s.part, parts)
        return np.nonzero(k)[0]

    def fineness(s):
        """Texels of its image each triangle spends per square millimetre."""
        if not hasattr(s, '_fine'):
            a3 = np.linalg.norm(np.cross(s.P[:, 1] - s.P[:, 0], s.P[:, 2] - s.P[:, 0]), axis=1) / 2
            wh = np.array([[s.images[i].shape[1], s.images[i].shape[0]] if i >= 0 else [0, 0] for i in s.img], float)
            uv = s.UV * wh[:, None, :]; d1 = uv[:, 1] - uv[:, 0]; d2 = uv[:, 2] - uv[:, 0]
            s._fine = np.abs(d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]) / 2 / np.maximum(a3, 1e-9)
        return s._fine

    def grain(s, tri, d):
        """Texels of its image DR spends per millimetre along the direction d (n, 3) on the triangles tri (n,) :
        DR's texels are seldom square on the body (a plate painted from above has texels a third as wide as
        long), and a tile laid with another grain than DR's tears the edges of DR's texels into noise."""
        if not hasattr(s, '_grad'):
            wh = np.array([[s.images[i].shape[1], s.images[i].shape[0]] if i >= 0 else [0, 0] for i in s.img], float)
            uv = s.UV * wh[:, None, :]; e1 = s.P[:, 1] - s.P[:, 0]; e2 = s.P[:, 2] - s.P[:, 0]
            n = np.cross(e1, e2); nn = np.maximum((n * n).sum(1), 1e-12)[:, None]
            a = np.cross(e2, n) / nn; b = np.cross(n, e1) / nn          # gradients of the two barycentric weights
            du1 = uv[:, 1] - uv[:, 0]; du2 = uv[:, 2] - uv[:, 0]
            s._grad = (a * du1[:, :1] + b * du2[:, :1], a * du1[:, 1:] + b * du2[:, 1:])
        gu, gv = s._grad[0][tri], s._grad[1][tri]
        return np.sqrt((gu * d).sum(1) ** 2 + (gv * d).sum(1) ** 2)

    def colour(s, tri, bary, smooth=False, uv=None):
        """(rgb (n, 3) float, alpha (n,) 0..1) of points given by triangle and barycentric weights: the nearest
        texel of the triangle's image, the image repeating ; alpha as DR draws the object.
        smooth: the four texels around the point, mixed as the PSP mixes them when it draws (DR's images are small,
        64 x 64 for half a face, and shown smoothed ; read by the nearest texel, their blocks of 3 mm come into the
        bake as steps and, across a grid that is not theirs, as saw teeth).
        uv: the points' own coordinates on the image, instead of those of the triangles' corners."""
        if uv is None: uv = (bary[:, :, None] * s.UV[tri]).sum(1)
        rgb = np.zeros((len(tri), 3)); al = np.zeros(len(tri))
        for i in np.unique(s.img[tri]):
            sel = s.img[tri] == i; im = s.images[i]; h, w = im.shape[:2]
            x = np.floor((uv[sel, 0] % 1.0) * w).astype(int) % w; y = np.floor((uv[sel, 1] % 1.0) * h).astype(int) % h
            px = im[y, x].astype(float)
            sm = np.broadcast_to(smooth, len(tri))[sel]         # smooth: one answer for all the points, or one per point
            if sm.any():
                fx = (uv[sel, 0][sm] % 1.0) * w - 0.5; fy = (uv[sel, 1][sm] % 1.0) * h - 0.5
                x0 = np.floor(fx).astype(int); y0 = np.floor(fy).astype(int); ax = (fx - x0)[:, None]; ay = (fy - y0)[:, None]
                x0, x1 = np.clip(x0, 0, w - 1), np.clip(x0 + 1, 0, w - 1); y0, y1 = np.clip(y0, 0, h - 1), np.clip(y0 + 1, 0, h - 1)
                px[sm] = (im[y0, x0] * (1 - ax) + im[y0, x1] * ax) * (1 - ay) + (im[y1, x0] * (1 - ax) + im[y1, x1] * ax) * ay
            rgb[sel] = px[:, :3]
            b = s.blend[tri[sel]]
            al[sel] = np.where(b == 1, px[:, 3] / 255.0, (px[:, 3] >= CUTOUT) | (b == 2))
        return rgb, al


def cast(O, D, P, smax, layers=LAYERS):
    """Rays (O, D unit) against triangles P (t, 3, 3). Per ray, the `layers` outermost crossings at a distance
    in (0, smax]: (triangle (r, layers) or -1, barycentric weights (r, layers, 3), distance (r, layers))."""
    r = len(O); t = len(P)
    tri = np.zeros((r, layers), int) - 1; bary = np.zeros((r, layers, 3)); dist = np.zeros((r, layers))
    if not t or not r: return tri, bary, dist
    p0 = P[:, 0]; e1 = P[:, 1] - p0; e2 = P[:, 2] - p0
    # Each ray is worked out alone (sums over its own three coordinates, maxima over its own triangles): the same
    # numbers in any batch, so the batches go to THREADS threads, each a share of BUDGET (2026-12-05, the same bytes).
    threads = min(THREADS, max(1, r * t // BUDGET))
    step = max(1, BUDGET // threads // t)

    def batch(a0):
        o = O[a0:a0 + step]; d = D[a0:a0 + step]
        h = np.cross(d[:, None, :], e2[None]); a = (e1[None] * h).sum(-1)
        ok = np.abs(a) > 1e-9; f = 1.0 / np.where(ok, a, 1.0)
        sv = o[:, None, :] - p0[None]; u = f * (sv * h).sum(-1)
        q = np.cross(sv, e1[None]); v = f * (d[:, None, :] * q).sum(-1); tt = f * (e2[None] * q).sum(-1)
        ok &= (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6) & (tt > 1e-6) & (tt <= smax[a0:a0 + step, None])
        tt = np.where(ok, tt, -np.inf); rows = np.arange(len(o))
        for l in range(layers):
            j = tt.argmax(1); best = tt[rows, j]; hit = np.isfinite(best)
            tri[a0:a0 + step, l] = np.where(hit, j, -1); dist[a0:a0 + step, l] = np.where(hit, best, 0)
            uu, vv = u[rows, j], v[rows, j]
            bary[a0:a0 + step, l] = np.stack([1 - uu - vv, uu, vv], 1)
            # the next layer is under this one, not the same surface drawn twice (a seam, a doubled triangle)
            tt = np.where(tt >= best[:, None] - 0.05, -np.inf, tt)

    starts = range(0, r, step)
    if threads > 1:
        with ThreadPoolExecutor(threads) as pool: list(pool.map(batch, starts))
    else:
        for a0 in starts: batch(a0)
    return tri, bary, dist


def samples(B, chart, size, n):
    """The points of the built surface under the texels of a chart laid in a tile of `size`: (texel x, texel y,
    point (k, 3), face (k,)), n x n points a texel, on the two triangles the game cuts a quad into."""
    w, h = size; pos = CH.corners(chart, size); X, Y, PT, FA = [], [], [], []
    read = getattr(chart, 'read', None) or {}              # vertices that read DR's paint elsewhere than where they stand
    off = (np.arange(n) + 0.5) / n
    for k, uv in pos.items():
        v = B.F[k]['v']; P3 = np.array([read.get(i, B.V[i]['p']) for i in v]); U = np.array(uv, float)
        for tri in ([(0, 1, 2)] if len(v) == 3 else [(0, 1, 3), (1, 2, 3)]):
            a, b, c = U[list(tri)]; den = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            if abs(den) < 1e-9: continue
            x0, x1 = int(min(a[0], b[0], c[0])), int(max(a[0], b[0], c[0])); y0, y1 = int(min(a[1], b[1], c[1])), int(max(a[1], b[1], c[1]))
            xs = (np.arange(x0, min(x1, w - 1) + 1)[:, None] + off[None]).ravel(); ys = (np.arange(y0, min(y1, h - 1) + 1)[:, None] + off[None]).ravel()
            gx, gy = np.meshgrid(xs, ys)
            w1 = ((gx - a[0]) * (c[1] - a[1]) - (gy - a[1]) * (c[0] - a[0])) / den
            w2 = ((b[0] - a[0]) * (gy - a[1]) - (b[1] - a[1]) * (gx - a[0])) / den
            w0 = 1 - w1 - w2; inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
            if not inside.any(): continue
            W = np.stack([w0[inside], w1[inside], w2[inside]], 1)
            X.append(np.floor(gx[inside]).astype(int)); Y.append(np.floor(gy[inside]).astype(int))
            PT.append(W @ P3[list(tri)]); FA.append(np.full(int(inside.sum()), k))
    if not X: return np.zeros(0, int), np.zeros(0, int), np.zeros((0, 3)), np.zeros(0, int)
    return np.concatenate(X), np.concatenate(Y), np.concatenate(PT), np.concatenate(FA)


def bake(B, chart, size, dr, n=4, how='major', smooth=False, vivid=False, eyes=0, blend=False):
    """The chart painted from DR in a tile of `size` (w, h) texels.
    Returns dict(rgb (h, w, 3) float 0..255, cover (h, w) : share of the texel's points that found DR's paint,
    stats: points, outside (nothing of the chart's own parts on the ray), missed (nothing at all), gap and
    signed_gap (distance DR - built along the ray, mm), dr_fineness (texels per square millimetre of the DR
    triangles the points fell on, centile FINE) ; face_fine {face: (that fineness for the face, the 92nd centile of
    the fineness of what DR lays over the surface with alpha: zero when less than a twelfth of the face has any)}."""
    # eyes: what DR paints by reflection is read by its normals (Dr.reflected) ; 0: as any other image
    # blend: with how='object', the mean of the object's points even where DR's image is as fine as the tile: a thin line
    # (a lash, the edge of a lip) fades over two texels instead of going down in steps ; for a tile fine enough
    w, h = size; X, Y, PT, FA = samples(B, chart, size, n)
    PT = PT - chart.moved                                    # back to where DR has the solid
    if chart.axis is not None:
        o, a = chart.axis; C = chart.centre_at((PT - o) @ a)
    else:
        C = np.broadcast_to(chart.inner - chart.moved, PT.shape)
    D = PT - C; sx = np.linalg.norm(D, axis=1); D = D / np.maximum(sx, 1e-9)[:, None]
    win = chart.window or WINDOW; smax = np.minimum(sx * win[0] + win[1] * B.scale, chart.reach)
    reach = float(smax.max()) if len(sx) else 0.0
    lo = C.min(0) - reach; hi = C.max(0) + reach
    near = dr.near(lo, hi, chart.side, chart.parts, chart.only, chart.hide); P = dr.P[near]
    tri, bary, dist = cast(C, D, P, smax)
    # nothing there: the surface nearest to the built point on the whole ray, whatever the part
    miss = tri[:, 0] < 0
    if miss.any():
        wide = dr.near(lo, hi, chart.side, None, chart.only, chart.hide); own = len(near)
        t2, b2, d2 = cast(C[miss], D[miss], dr.P[wide], np.full(int(miss.sum()), chart.reach), layers=8)
        gap = np.where(t2 >= 0, np.abs(d2 - sx[miss, None]), np.inf); j = gap.argmin(1); r = np.arange(len(j))
        near = np.concatenate([near, wide]); found = t2[r, j]
        tri[miss] = -1; tri[miss, 0] = np.where(found >= 0, found + own, -1); bary[miss, 0] = b2[r, j]; dist[miss, 0] = d2[r, j]
    rgb = np.zeros((len(PT), 3)); left = np.ones(len(PT))
    # smooth: only where DR's image is coarser than the tile. An image as fine as the tile (an eye) is read texel
    # for texel: smoothed and averaged, its pupil and its whites melt into one grey.
    mm = math.sqrt(max(chart.width / w, 1e-6) * max(chart.height / h, 1e-6)) if smooth else 0.0
    coarse = (1.0 / np.sqrt(np.maximum(dr.fineness(), 1e-9)) > COARSER * mm) if smooth else np.zeros(len(dr.P), bool)
    for l in range(tri.shape[1]):
        sel = (tri[:, l] >= 0) & (left > 1e-3)
        if not sel.any(): break
        at = near[tri[sel, l]]; uv = None
        if eyes and chart.frame is not None and (dr.blend[at] == 4).any():
            uv = np.where((dr.blend[at] == 4)[:, None], dr.reflected(at, bary[sel, l], chart, eyes), (bary[sel, l][:, :, None] * dr.UV[at]).sum(1))
        c, al = dr.colour(at, bary[sel, l], coarse[at], uv)
        rgb[sel] += (left[sel] * al)[:, None] * c; left[sel] *= 1 - al
    got = 1 - left
    acc = np.zeros((h, w, 3)); wt = np.zeros((h, w)); cnt = np.zeros((h, w))
    np.add.at(acc, (Y, X), rgb); np.add.at(wt, (Y, X), got); np.add.at(cnt, (Y, X), 1)
    out = acc / np.maximum(wt, 1e-9)[..., None]
    if how == 'object' and len(PT):
        # A mean, but never across two objects of DR: per texel the object most of its points fell on, and the mean
        # of those points only. An eye is an object of its own behind dark lids: averaged with them, its opening
        # lost a texel on every side and the look changed.
        ok = (got >= 0.5) & (tri[:, 0] >= 0); ob = B.src.tobj[near[np.maximum(tri[:, 0], 0)]][ok]; tex = (Y * w + X)[ok]; col = rgb[ok] / got[ok, None]
        key = tex * 4096 + ob; uq, inv, num = np.unique(key, return_inverse=True, return_counts=True)
        mean = np.zeros((len(uq), 3)); np.add.at(mean, inv, col); mean /= num[:, None]; t_of = uq // 4096
        order = np.lexsort((num, t_of)); last = np.r_[t_of[order][1:] != t_of[order][:-1], True]
        pick = order[last]; flat = out.reshape(-1, 3).copy(); flat[t_of[pick]] = mean[pick]
        # an object read texel for texel (as fine as the tile): the colour most of its points agree on, not their mean
        # (as fine as the tile, not finer: an image much finer than the tile, an ear on texels of 5 mm, is averaged like
        # any other ; the colour most points agree on then comes out as noise)
        fine = (~coarse & (1.0 / np.sqrt(np.maximum(dr.fineness(), 1e-9)) >= FINER * mm))[near[np.maximum(tri[:, 0], 0)]][ok]; won = np.zeros(len(uq), bool); won[pick] = True; mine = won[inv] & fine
        if mine.any() and not blend:
            c5 = np.clip(np.rint(col[mine] * 31.0 / 255.0), 0, 31).astype(np.int64); k2 = tex[mine] * 32768 + (c5[:, 0] | c5[:, 1] << 5 | c5[:, 2] << 10)
            u2, i2, n2 = np.unique(k2, return_inverse=True, return_counts=True); m2 = np.zeros((len(u2), 3)); np.add.at(m2, i2, col[mine]); m2 /= n2[:, None]
            t2 = u2 // 32768; share = np.bincount(tex[mine], minlength=w * h) / np.maximum(np.bincount(tex[won[inv]], minlength=w * h), 1)
            o2 = np.lexsort((n2, t2)); l2 = np.r_[t2[o2][1:] != t2[o2][:-1], True]; p2 = o2[l2]; p2 = p2[share[t2[p2]] >= 0.5]; flat[t2[p2]] = m2[p2]
        out = flat.reshape(h, w, 3)
    if how == 'major' and len(PT):
        ok = got >= 0.5; col = rgb[ok] / got[ok, None]; tex = (Y * w + X)[ok]
        c5 = np.clip(np.rint(col * 31.0 / 255.0), 0, 31).astype(np.int64)
        key = tex * 32768 + (c5[:, 0] | c5[:, 1] << 5 | c5[:, 2] << 10)
        uq, inv, num = np.unique(key, return_inverse=True, return_counts=True)
        mean = np.zeros((len(uq), 3)); np.add.at(mean, inv, col); mean /= num[:, None]
        # per texel the colour with the most points ; between equals, the one nearest to the texel's mean
        t_of = uq // 32768; far = np.abs(mean - out.reshape(-1, 3)[t_of]).sum(1)
        order = np.lexsort((-far, num, t_of)); last = np.r_[t_of[order][1:] != t_of[order][:-1], True]
        pick = order[last]; flat = out.reshape(-1, 3).copy(); flat[t_of[pick]] = mean[pick]; out = flat.reshape(h, w, 3)
    if vivid and len(PT):
        # A vivid colour (a gem: red, with a white heart) is never mixed with the skin around it: a texel most of whose
        # points are vivid takes the colour most of those agree on, the others the mean of their other points.
        # Averaged, a red stroke 6 mm wide came out pink, twice as wide and without its white heart.
        # (judged, and taken, on DR's own texels, not smoothed: smoothed, the pink between the red and the skin counted
        # as vivid too and the stroke came out 1.7 times as wide)
        ok = (got >= 0.5) & (tri[:, 0] >= 0); tex = (Y * w + X)[ok]; mixed = rgb[ok] / got[ok, None]
        col, _ = dr.colour(near[tri[ok, 0]], bary[ok, 0], False)
        viv = ((col.max(1) - col.min(1)) > VIVID[0]) | (col.min(1) > VIVID[1])
        nall = np.bincount(tex, minlength=w * h); nviv = np.bincount(tex[viv], minlength=w * h); flat = out.reshape(-1, 3).copy()
        if viv.any():
            c5 = np.clip(np.rint(col[viv] * 15.0 / 255.0), 0, 15).astype(np.int64); k2 = tex[viv] * 4096 + (c5[:, 0] | c5[:, 1] << 4 | c5[:, 2] << 8)
            u2, i2, n2 = np.unique(k2, return_inverse=True, return_counts=True); m2 = np.zeros((len(u2), 3)); np.add.at(m2, i2, col[viv]); m2 /= n2[:, None]
            t2 = u2 // 4096; o2 = np.lexsort((n2, t2)); l2 = np.r_[t2[o2][1:] != t2[o2][:-1], True]; p2 = o2[l2]
            p2 = p2[nviv[t2[p2]] >= VIVID[2] * nall[t2[p2]]]
            if vivid == 'drop':
                # the vivid colour is shown by a plate laid over this surface: none of it here. A texel takes the mean
                # of its other points ; one that has none is left to be filled from its neighbours.
                part = nviv > 0; gone = part & (nviv >= nall); wt.reshape(-1)[gone] = 0.0
            else:
                flat[t2[p2]] = m2[p2]; part = (nviv > 0) & (nviv < VIVID[2] * nall)
            rest = ~viv & part[tex]
            if rest.any():
                acc2 = np.zeros((w * h, 3)); np.add.at(acc2, tex[rest], mixed[rest]); n3 = np.bincount(tex[rest], minlength=w * h); sel = n3 > 0; flat[sel] = acc2[sel] / n3[sel, None]
        out = flat.reshape(h, w, 3)
    hit = tri[:, 0] >= 0
    stats = dict(points=int(len(PT)), missed=float((~hit).mean()) if len(PT) else 0.0,
                 outside=float(miss.mean()) if len(PT) else 0.0,
                 gap=float(np.abs(dist[hit, 0] - sx[hit]).mean()) if hit.any() else 0.0,
                 signed_gap=float((dist[hit, 0] - sx[hit]).mean()) if hit.any() else 0.0,
                 dr_fineness=float(np.percentile(dr.fineness()[near[tri[hit, 0]]], FINE)) if hit.any() else 0.0,
                 triangles=int(len(near)))
    # DR's grain under the chart: millimetres a texel across the image and down it (median over the points)
    if hit.any():
        if chart.kind == 'tube': ds, dt = np.cross(np.broadcast_to(chart.axis[1], D[hit].shape), D[hit]), np.broadcast_to(chart.axis[1], D[hit].shape)
        else: ds, dt = np.broadcast_to(chart.across, D[hit].shape), np.broadcast_to(chart.down, D[hit].shape)
        ds = ds / np.maximum(np.linalg.norm(ds, axis=1, keepdims=True), 1e-9); top = near[tri[hit, 0]]
        gs, gt = dr.grain(top, ds), dr.grain(top, dt)
        stats['dr_mm_per_texel'] = [float(1 / max(np.median(gs), 1e-6)), float(1 / max(np.median(gt), 1e-6))]
    # how finely DR paints what each face covers (the layer on top: a mark laid on the skin counts for the face)
    top = near[np.maximum(tri[:, 0], 0)]; fine = dr.fineness()[top]; laid = np.where(dr.blend[top] == 1, fine, 0.0); face_fine = {}
    for k in np.unique(FA[hit]) if hit.any() else ():
        m = hit & (FA == k); face_fine[int(k)] = (float(np.percentile(fine[m], FINE)), float(np.percentile(laid[m], 92)))
    return dict(rgb=out, cover=np.where(cnt > 0, wt / np.maximum(cnt, 1), 0.0), count=cnt, stats=stats, face_fine=face_fine)


def fill(rgb, cover, least=0.5):
    """The texels no point reached (outside the faces, or where DR has a hole) take the colour of the nearest
    painted texel: what a polygon reads on the edge of its chart is paint, never a background."""
    import numeric as NU
    ok = cover >= least
    if not ok.any(): return rgb, ok
    idx = NU.nearest_indices(~ok)
    return rgb[idx[0], idx[1]], ok
