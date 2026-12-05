"""Software renderer of the DR study sheets : z-buffer, textures or flat colours, triangle edges.
Same look as the TTT1 study's sheets (tools/ttt1/study/draw.py on its branch) so the two sets compare.

Rest pose axes (millimetres, checked on the sheets) : y up, the character faces +z, its right hand is on -x. Views
are named by yaw : 0 = front, 180 = back, 90 = profile.
"""
from __future__ import annotations

import math
import numpy as np
from PIL import Image, ImageDraw, ImageFont

BG, PANEL, INK, GOLD = (34, 36, 40), (58, 62, 70), (240, 240, 240), (255, 210, 90)
PALETTE = [(230, 80, 70), (80, 170, 240), (110, 210, 110), (240, 190, 60), (190, 120, 230), (70, 210, 200),
           (240, 130, 180), (160, 160, 160), (250, 150, 70), (120, 130, 250), (200, 220, 90), (150, 100, 70)]


def font(n, bold=True):
    for f in (('C:/Windows/Fonts/segoeuib.ttf', 'C:/Windows/Fonts/arialbd.ttf') if bold else
              ('C:/Windows/Fonts/segoeui.ttf', 'C:/Windows/Fonts/arial.ttf')):
        try: return ImageFont.truetype(f, n)
        except OSError: pass
    return ImageFont.load_default()


def rot(yaw=0, pitch=0, roll=0):
    a, b, c = math.radians(yaw), math.radians(pitch), math.radians(roll)
    Ry = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    Rx = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
    Rz = np.array([[math.cos(c), -math.sin(c), 0], [math.sin(c), math.cos(c), 0], [0, 0, 1]])
    return Rz @ Rx @ Ry


def view(P, yaw=0, pitch=0, roll=0, basis=None):
    """Points (.., 3) of the model -> view space : x right, y down, z away from the eye."""
    Q = P @ basis.T if basis is not None else P
    Q = Q @ rot(yaw, pitch, roll).T
    return Q * np.array([1.0, -1.0, -1.0])


def fit(P, size, margin=0.92, **kw):
    """(scale, centre in view space) so that the points fill the cell."""
    V = view(P.reshape(-1, 3), **kw)
    lo, hi = V.min(0), V.max(0); c = (lo + hi) / 2
    s = margin * min(size[0] / max(hi[0] - lo[0], 1e-6), size[1] / max(hi[1] - lo[1], 1e-6))
    return s, c


def render(P, size, scale, centre, uv=None, tex=None, images=None, colour=None, wire=False, ss=3, shade=False,
           wire_colour=(20, 20, 20, 255), blend=None, cut=96, holes=False, **kw):
    """Triangles P (m, 3, 3) -> RGBA image.
    Textured : uv (m, 3, 2) in 0..1, tex (m,) index into images (list of RGBA arrays). blend (m,) : 0 = opaque (the
    texel's alpha is ignored, as in the game's opaque pass) ; 1 = alpha-blended over what is behind, drawn after the
    opaque ones, far to near, without writing depth ; 2 = layer (the game's second pass of a shiny material : colour
    texture over its reflection base, same triangles) : replaces what is at the same depth ; 3 = additive ;
    4 = reflection base (its texture is an environment map) : drawn in the mean colour of the map.
    Flat : colour (m, 3) ; shade lights it by the face normal ; blended triangles are cut out by their texture
    (alpha >= cut) when uv / tex / images are given. wire : the visible edges. holes : an opaque triangle is cut out
    by its transparent texels (TTT1 models, tools/psp/study/physique.py) ; its texels of an alpha between 0 and 255
    (the console's semi-transparent texels: 128) are drawn after everything opaque, far to near, mixed with what is
    behind them, without writing depth."""
    Wd, Hd = size[0] * ss, size[1] * ss
    V = view(P, **kw) - centre
    X = V[..., 0] * scale * ss + Wd / 2; Y = V[..., 1] * scale * ss + Hd / 2; Z = V[..., 2]
    C = np.zeros((Hd, Wd, 3)); A = np.zeros((Hd, Wd)); zb = np.full((Hd, Wd), 1e18)
    edges = []
    m = len(P); bl = np.zeros(m, int) if blend is None else np.asarray(blend)
    first = [i for i in range(m) if bl[i] in (0, 4)]
    layer = [i for i in range(m) if bl[i] == 2]
    second = sorted((i for i in range(m) if bl[i] in (1, 3)), key=lambda i: -Z[i].mean())
    part = set()
    if holes and images is not None and colour is None:
        some = [bool(((im_[..., 3] > 0) & (im_[..., 3] < 255)).any()) for im_ in images]
        part = {i for i in first if bl[i] == 0 and some[tex[i]]}
    late = sorted(list(second) + list(part), key=lambda i: -Z[i].mean()); done = set()
    mean = {}
    for i in first + layer + late:
        again = i in part and i in done; done.add(i)                 # second visit of a triangle with semi-transparent texels
        x, y, z = X[i], Y[i], Z[i]
        area = (x[1] - x[0]) * (y[2] - y[0]) - (x[2] - x[0]) * (y[1] - y[0])
        if abs(area) < 1e-9: continue
        x0, x1 = int(max(0, math.floor(x.min()))), int(min(Wd - 1, math.ceil(x.max())))
        y0, y1 = int(max(0, math.floor(y.min()))), int(min(Hd - 1, math.ceil(y.max())))
        if x1 < x0 or y1 < y0: continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + .5, np.arange(y0, y1 + 1) + .5)
        w0 = ((x[1] - gx) * (y[2] - gy) - (x[2] - gx) * (y[1] - gy)) / area
        w1 = ((x[2] - gx) * (y[0] - gy) - (x[0] - gx) * (y[2] - gy)) / area
        w2 = 1 - w0 - w1
        ins = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        if not ins.any(): continue
        zz = w0 * z[0] + w1 * z[1] + w2 * z[2]
        sub = zb[y0:y1 + 1, x0:x1 + 1]; cs = C[y0:y1 + 1, x0:x1 + 1]; as_ = A[y0:y1 + 1, x0:x1 + 1]
        tx = None
        if images is not None and uv is not None and (colour is None or bl[i] in (1, 3)):
            im = images[tex[i]]; h, w = im.shape[:2]
            u = (w0 * uv[i, 0, 0] + w1 * uv[i, 1, 0] + w2 * uv[i, 2, 0]) * w
            v = (w0 * uv[i, 0, 1] + w1 * uv[i, 1, 1] + w2 * uv[i, 2, 1]) * h
            tx = im[np.floor(v).astype(int) % h, np.floor(u).astype(int) % w]
        if colour is None:
            if bl[i] == 4:
                if tex[i] not in mean: mean[tex[i]] = images[tex[i]][..., :3].reshape(-1, 3).mean(0)
                ok = ins & (zz < sub)
                cs[ok] = mean[tex[i]]; as_[ok] = 1; sub[ok] = zz[ok]
            elif bl[i] == 0 and again:
                ok = ins & (zz < sub) & (tx[..., 3] > 0) & (tx[..., 3] < 255)
                a = tx[..., 3][ok] / 255.0
                cs[ok] = tx[ok][:, :3] * a[:, None] + cs[ok] * (1 - a[:, None]); as_[ok] = a + as_[ok] * (1 - a)
            elif bl[i] == 0:
                ok = ins & (zz < sub)
                if holes: ok &= (tx[..., 3] == 255) if i in part else (tx[..., 3] > 0)
                cs[ok] = tx[ok][:, :3]; as_[ok] = 1; sub[ok] = zz[ok]
            elif bl[i] == 2:
                ok = ins & (zz <= sub + 1e-3 * (1 + np.abs(sub)))
                cs[ok] = tx[ok][:, :3]; as_[ok] = 1; sub[ok] = np.minimum(sub[ok], zz[ok])
            elif bl[i] == 3:
                ok = ins & (zz < sub) & (tx[..., 3] > 0)
                a = tx[..., 3][ok] / 255.0
                cs[ok] = np.minimum(255, tx[ok][:, :3] * a[:, None] + cs[ok]); as_[ok] = np.maximum(as_[ok], a)
            else:
                ok = ins & (zz < sub) & (tx[..., 3] > 0)
                a = tx[..., 3][ok] / 255.0
                cs[ok] = tx[ok][:, :3] * a[:, None] + cs[ok] * (1 - a[:, None]); as_[ok] = a + as_[ok] * (1 - a)
        else:
            col = np.array(colour[i], float)
            if shade:
                n = np.cross(V[i, 1] - V[i, 0], V[i, 2] - V[i, 0]); ln = np.linalg.norm(n)
                col = col * (0.55 + 0.45 * abs(n[2] / ln) if ln else 1)
            ok = ins & ((zz <= sub + 1e-3 * (1 + np.abs(sub))) if bl[i] == 2 else (zz < sub))
            if tx is not None and bl[i] in (1, 3): ok &= tx[..., 3] >= cut
            cs[ok] = col; as_[ok] = 1; sub[ok] = np.minimum(sub[ok], zz[ok])
        if wire and ok.any(): edges.append((x, y, z))
    img = np.zeros((Hd, Wd, 4), np.uint8)
    img[..., :3] = np.clip(C, 0, 255); img[..., 3] = np.clip(A * 255, 0, 255)
    im = Image.fromarray(img, 'RGBA')
    if wire:
        d = ImageDraw.Draw(im)
        for x, y, z in edges:
            for a in range(3):
                b = (a + 1) % 3
                mx, my, mz = (x[a] + x[b]) / 2, (y[a] + y[b]) / 2, (z[a] + z[b]) / 2
                if 0 <= int(my) < Hd and 0 <= int(mx) < Wd and mz <= zb[int(my), int(mx)] + 4:
                    d.line([(x[a], y[a]), (x[b], y[b])], fill=wire_colour, width=max(1, ss - 1))
    return im.resize(size, Image.LANCZOS) if ss > 1 else im


def points(im, P, scale, centre, size, labels=None, colour=(90, 255, 120), r=3, **kw):
    """Draws points (n, 3) of the model on a rendered cell, with optional labels."""
    V = view(np.asarray(P, float), **kw) - centre
    d = ImageDraw.Draw(im); f = font(11)
    for k, v in enumerate(V):
        x, y = v[0] * scale + size[0] / 2, v[1] * scale + size[1] / 2
        d.ellipse([x - r, y - r, x + r, y + r], fill=colour, outline=(0, 0, 0))
        if labels: d.text((x + r + 1, y - 6), str(labels[k]), font=f, fill=colour)
    return im


def sheet(cells, cols, cell, title=None, pad=10, label_h=30, title_h=44):
    """cells : list of (RGBA image or None, label) -> RGB sheet."""
    rows = (len(cells) + cols - 1) // cols
    W = cols * (cell[0] + pad) + pad; H = rows * (cell[1] + label_h + pad) + pad + (title_h if title else 0)
    out = Image.new('RGB', (W, H), BG); d = ImageDraw.Draw(out)
    y0 = pad + (title_h if title else 0)
    if title: d.text((pad, 8), title, font=font(26), fill=INK)
    f = font(15)
    for i, (im, lab) in enumerate(cells):
        x = pad + (i % cols) * (cell[0] + pad); y = y0 + (i // cols) * (cell[1] + label_h + pad)
        d.rectangle([x, y, x + cell[0] - 1, y + cell[1] - 1], fill=PANEL)
        if im is not None: out.paste(im, (x, y), im if im.mode == 'RGBA' else None)
        d.text((x + 4, y + cell[1] + 4), lab, font=f, fill=GOLD)
    return out
