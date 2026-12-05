"""The few scipy routines the DR model chain runs (tools/psp/dr_model_install.py), in numpy alone.

A player's setup installs Pillow and numpy only (tools/requirements-import.txt): Devil Jin's model was
left out on a Python without scipy (B202, 2026-12-04). The image routines and the rotation give what scipy
gives, to the bit (compared with scipy 1.18 on thousands of random inputs and on the chain's own). The convex
hull gives Qhull's triangles but in an order of its own: Qhull's comes from how it builds the hull, and the
order of the polygons is written into the model (DR import version 29).

  binary_dilation, binary_erosion, binary_closing   scipy.ndimage's, border 0, structure a cross by default
  uniform_filter                                     scipy.ndimage.uniform_filter: the running mean of its C
                                                     code, operation for operation
  nearest_indices                                    scipy.ndimage.distance_transform_edt(~ok, return_distances
                                                     =False, return_indices=True): the nearest texel where ok,
                                                     ties to the lower column, then the lower row (its feature
                                                     transform, axis 0 then axis 1)
  convex_hull                                        the triangles of the hull of points in 3D, those of
                                                     scipy.spatial.ConvexHull(points).simplices where no four
                                                     points of the hull are in a plane, each turned outwards and
                                                     starting on its least index, sorted
  turn_share                                         Rotation.from_rotvec(Rotation.from_matrix(M).as_rotvec() * t)
                                                     .as_matrix()
"""
from __future__ import annotations

import math
import numpy as np

CROSS = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], bool)


def _offsets(structure):
    s = CROSS if structure is None else np.asarray(structure, bool)
    cy, cx = s.shape[0] // 2, s.shape[1] // 2
    return [(y - cy, x - cx) for y, x in zip(*np.nonzero(s))]


def _shifted(m, dy, dx, fill):
    """m moved by (dy, dx): out[y, x] = m[y - dy, x - dx], `fill` where that falls outside."""
    h, w = m.shape
    out = np.full((h, w), fill, bool)
    ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
    xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
    out[yd, xd] = m[ys, xs]
    return out


def binary_dilation(m, structure=None, iterations=1):
    """A texel is set when one of the structure's texels around it is (the structure reflected, as scipy's)."""
    m = np.asarray(m, bool); offs = _offsets(structure)
    for _ in range(iterations):
        out = np.zeros_like(m)
        for dy, dx in offs: out |= _shifted(m, dy, dx, False)
        m = out
    return m


def binary_erosion(m, structure=None, iterations=1):
    """A texel stays set when all of the structure's texels around it are; outside the image counts as unset."""
    m = np.asarray(m, bool); offs = _offsets(structure)
    for _ in range(iterations):
        out = np.ones_like(m)
        for dy, dx in offs: out &= _shifted(m, -dy, -dx, False)
        m = out
    return m


def binary_closing(m, structure=None, iterations=1):
    return binary_erosion(binary_dilation(m, structure, iterations), structure, iterations)


def _extended(a, before, after, mode):
    """Lines along the last axis extended as scipy.ndimage extends them."""
    pad = [(0, 0)] * (a.ndim - 1) + [(before, after)]
    if mode == 'nearest': return np.pad(a, pad, mode='edge')
    if mode == 'reflect': return np.pad(a, pad, mode='symmetric')
    if mode == 'mirror': return np.pad(a, pad, mode='reflect')
    if mode == 'wrap': return np.pad(a, pad, mode='wrap')
    raise ValueError(f'uniform_filter: mode {mode!r}')


def _uniform1d(a, size, axis, mode):
    """scipy's NI_UniformFilter1D on doubles: a running sum, its first window summed term by term, then
    moved on by (entering - leaving), each output that sum / size: the same operations in the same order."""
    x = np.moveaxis(np.asarray(a, np.float64), axis, -1)
    n = x.shape[-1]; before = size // 2; after = size - before - 1
    e = _extended(x, before, after, mode)
    out = np.empty(x.shape, np.float64)
    tmp = np.zeros(x.shape[:-1], np.float64)
    for k in range(size): tmp = tmp + e[..., k]
    out[..., 0] = tmp / float(size)
    for k in range(1, n):
        tmp = tmp + (e[..., k + size - 1] - e[..., k - 1])
        out[..., k] = tmp / float(size)
    return np.moveaxis(out, -1, axis)


def uniform_filter(a, size=3, mode='reflect'):
    """scipy.ndimage.uniform_filter(a, size, mode=mode): the mean over size texels along each axis in turn,
    in the input's type (a float image here)."""
    a = np.asarray(a)
    if a.dtype != np.float64: raise TypeError('uniform_filter: float64 images only')
    out = a
    if size > 1:
        for axis in range(a.ndim): out = _uniform1d(out, size, axis, mode)
    else:
        out = a.copy()
    return out


def nearest_indices(empty):
    """scipy.ndimage.distance_transform_edt(empty, return_distances=False, return_indices=True) for a 2D
    mask: (rows, columns) of the nearest texel where `empty` is False. scipy's feature transform finds in each
    column the nearest such texel (the upper one of two as near), then along each row the nearest of those
    (the left one of two as near): the nearest texel of the image, ties to the lower column, then the lower
    row. Distances are whole numbers, compared exactly."""
    empty = np.asarray(empty, bool)
    if empty.ndim != 2: raise ValueError('nearest_indices: 2D masks only')
    h, w = empty.shape
    full = ~empty
    rows = np.arange(h)[:, None]
    big = np.int64(1) << 30
    # each column: the last full row at or above, the first at or below
    up = np.where(full, rows, -1); up = np.maximum.accumulate(up, axis=0)
    dn = np.where(full, rows, h); dn = np.minimum.accumulate(dn[::-1], axis=0)[::-1]
    du = np.where(up >= 0, rows - up, big); dd = np.where(dn < h, dn - rows, big)
    near = np.where(du <= dd, up, dn)                                     # the upper one of two as near
    has = (up >= 0) | (dn < h)
    g = np.where(has, np.minimum(du, dd), big).astype(np.int64)           # its distance in rows
    cols = np.arange(w, dtype=np.int64)
    dx2 = (cols[None, :] - cols[:, None]) ** 2                             # [x, c]: (c - x)^2
    iy = np.empty((h, w), np.int64); ix = np.empty((h, w), np.int64)
    for y in range(h):
        gy = g[y]
        d = np.where(gy[None, :] < big, gy[None, :] ** 2 + dx2, np.int64(1) << 62)  # [x, c]
        c = d.argmin(axis=1)                                              # the first of the nearest: the lower column
        ix[y] = c; iy[y] = near[y, c]
    if not full.any():
        iy[:] = -1; ix[:] = -1
    return np.stack([iy, ix]).astype(np.int32)


def convex_hull(points, eps=1e-9):
    """The triangles of the convex hull of points in 3D (rows of indices into points), each turned so that
    its normal points out and starting on its least index, in sorted order: the same whatever the order the hull
    was built in. A face of four points or more in a plane comes as triangles that cover it."""
    P = np.asarray(points, np.float64)
    n = len(P)
    if n < 4: raise ValueError('convex_hull: 4 points or more')
    scale = float(np.abs(P - P.mean(0)).max()) or 1.0
    tol = eps * scale ** 3
    vol = lambda a, b, c, d: float(np.dot(np.cross(P[b] - P[a], P[c] - P[a]), P[d] - P[a]))
    # a first tetrahedron
    i0 = 0
    i1 = int(np.argmax(np.linalg.norm(P - P[i0], axis=1)))
    cr = np.linalg.norm(np.cross(P[i1] - P[i0], P - P[i0]), axis=1); i2 = int(np.argmax(cr))
    vs = np.array([vol(i0, i1, i2, k) for k in range(n)]); i3 = int(np.argmax(np.abs(vs)))
    if abs(vs[i3]) <= tol: raise ValueError('convex_hull: the points are in a plane')
    faces = [(i0, i1, i2), (i0, i2, i3), (i0, i3, i1), (i1, i3, i2)] if vs[i3] < 0 else \
            [(i0, i2, i1), (i0, i3, i2), (i0, i1, i3), (i1, i2, i3)]
    done = {i0, i1, i2, i3}
    for k in range(n):
        if k in done: continue
        seen = [f for f in faces if vol(*f, k) > tol]
        if not seen: continue
        edges = {}
        for a, b, c in seen:
            for e in ((a, b), (b, c), (c, a)): edges[e] = edges.get(e, 0) + 1
        horizon = [e for e in edges if (e[1], e[0]) not in edges]
        faces = [f for f in faces if f not in seen] + [(a, b, k) for a, b in horizon]
    first = lambda f: f[f.index(min(f)):] + f[:f.index(min(f))]
    return np.array(sorted(first(f) for f in faces), np.int32).reshape(-1, 3)


def _quat_from_matrix(M):
    """Rotation.from_matrix for one matrix (Markley's method, as scipy): (x, y, z, w), of length 1."""
    M = np.asarray(M, np.float64)
    tr = M[0, 0] + M[1, 1] + M[2, 2]
    dec = [M[0, 0], M[1, 1], M[2, 2], tr]
    i = int(np.argmax(dec)); q = np.empty(4)
    if i != 3:
        j, k = (i + 1) % 3, (i + 2) % 3
        q[i] = 1 - tr + 2 * M[i, i]
        q[j] = M[j, i] + M[i, j]
        q[k] = M[k, i] + M[i, k]
        q[3] = M[k, j] - M[j, k]
    else:
        q[0] = M[2, 1] - M[1, 2]; q[1] = M[0, 2] - M[2, 0]; q[2] = M[1, 0] - M[0, 1]; q[3] = 1 + tr
    return q / math.sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3])


def turn_share(M, t):
    """The rotation M turned by a share t of its angle about its own axis:
    Rotation.from_rotvec(Rotation.from_matrix(M).as_rotvec() * t).as_matrix()."""
    q = _quat_from_matrix(M)
    if q[3] < 0: q = -q
    n = math.sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2])
    angle = 2 * math.atan2(n, q[3])
    scale = 2 + angle ** 2 / 12 + 7 * angle ** 4 / 2880 if angle <= 1e-3 else angle / math.sin(angle / 2)
    v = scale * q[:3] * t
    angle = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    scale = 0.5 - angle ** 2 / 48 + angle ** 4 / 3840 if angle <= 1e-3 else math.sin(angle / 2) / angle
    x, y, z = scale * v; w = math.cos(angle / 2)
    x2, y2, z2, w2 = x * x, y * y, z * z, w * w
    xy, zw, xz, yw, yz, xw = x * y, z * w, x * z, y * w, y * z, x * w
    return np.array([[x2 - y2 - z2 + w2, 2 * (xy - zw), 2 * (xz + yw)],
                     [2 * (xy + zw), -x2 + y2 - z2 + w2, 2 * (yz - xw)],
                     [2 * (xz - yw), 2 * (yz + xw), -x2 - y2 + z2 + w2]])
