"""What DR lays over a garment on triangles of its own, with a clear background (the laces down the side of a trouser leg),
drawn into the image of that garment (paint recipe, laid_over: [objects of DR]). It costs no polygon and no word: the
garment is read on DR's image as it is, and that image carries the laces.

Each corner of a laid triangle is read on the triangle of the garment under it that faces the same way (the lid that closes
a leg lies as near at the hem, and reads another place of the image) ; the triangle is then filled in the garment's image, a
texel taking what most of its points show."""
from __future__ import annotations
import numpy as np
import handpaint as HP

POINTS = 4          # points a side per texel
SAME_WAY = 0.3      # the least cosine between the two normals


def normals(P):
    n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]); return n / np.maximum(np.linalg.norm(n, axis=1), 1e-9)[:, None]


def over(src, image, objects, reach=60.0, clear=96):
    """DR's image number `image` with the objects laid over the triangles that read it drawn in: a copy, or the image itself
    when none of them lies on it. reach: how far from the garment they may stand (the other leg is farther)."""
    im = src.M.image(image); H, W = im.shape[:2]; wh = np.array([W, H], float); out = None
    reads = {int(o) for o in np.unique(src.tobj) if int(o) not in objects and src.M.gidx(src.m.objects[int(o)]['tag'], 0) == image}
    under = np.nonzero(np.isin(src.tobj, sorted(reads)))[0]
    if not len(under): return im
    UV = src.m.UV[src.T[under]] * wh; UV = UV - (np.floor(UV.mean(1) / wh) * wh)[:, None]
    P = src.P[under]; N = normals(P)
    for o in objects:
        top = src.M.image(src.M.gidx(src.m.objects[int(o)]['tag'], 0)); th, tw = top.shape[:2]
        for t in np.nonzero(src.tobj == o)[0]:
            Q = src.P[t]; q = normals(Q[None])[0]; facing = np.nonzero(N @ q > SAME_WAY)[0]
            if not len(facing): continue
            at = []; far = 0.0
            for p in Q:
                d, w = HP.closest_all(P[facing], p); k = int(d.argmin()); at.append(w[k] @ UV[facing[k]]); far = max(far, float(np.linalg.norm(w[k] @ P[facing[k]] - p)))
            if far > reach: continue                     # it lies on another garment (the other leg)
            a = np.array(at); own = src.m.UV[src.T[t]] * [tw, th]; area = (a[1] - a[0])[0] * (a[2] - a[0])[1] - (a[1] - a[0])[1] * (a[2] - a[0])[0]
            if abs(area) < 1e-6: continue
            if out is None: out = im.copy(); votes = {}
            lo = np.maximum(np.floor(a.min(0)), 0).astype(int); hi = np.minimum(np.ceil(a.max(0)), wh).astype(int)
            for y in range(lo[1], hi[1]):
                for x in range(lo[0], hi[0]):
                    for j in range(POINTS * POINTS):
                        p = np.array([x + (j % POINTS + 0.5) / POINTS, y + (j // POINTS + 0.5) / POINTS]) - a[0]
                        v1 = (p[0] * (a[2] - a[0])[1] - p[1] * (a[2] - a[0])[0]) / area; v2 = ((a[1] - a[0])[0] * p[1] - (a[1] - a[0])[1] * p[0]) / area
                        if v1 < 0 or v2 < 0 or v1 + v2 > 1: continue
                        u = own[0] + v1 * (own[1] - own[0]) + v2 * (own[2] - own[0]); c = top[int(u[1]) % th, int(u[0]) % tw]
                        votes.setdefault((y, x), []).append(tuple(int(z) for z in c[:3]) if c[3] >= clear else None)
    for (y, x), vs in (votes.items() if out is not None else ()):
        solid = [v for v in vs if v is not None]
        if 2 * len(solid) >= POINTS * POINTS: out[y, x, :3] = max(set(solid), key=solid.count)
    return im if out is None else out
