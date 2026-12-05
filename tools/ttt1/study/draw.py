"""Software renderer of the study sheets: z-buffer, textures or flat colours, polygon edges.

A polygon is a dict from corpus.Model.geometry() (P = 3 or 4 3D points, uv, mat). The frame
is the game's: y points down, the character faces -z in its guard stance (see view()).
"""
from __future__ import annotations

import math, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corpus as C

BG, PANEL, INK, GOLD = (34, 36, 40), (58, 62, 70), (240, 240, 240), (255, 210, 90)
PALETTE = [(230, 80, 70), (80, 170, 240), (110, 210, 110), (240, 190, 60), (190, 120, 230), (70, 210, 200),
           (240, 130, 180), (160, 160, 160), (250, 150, 70), (120, 130, 250), (200, 220, 90), (150, 100, 70)]
PART_COLOUR = dict(zip(C.PARTS, PALETTE))


def font(n, bold=True):
    for f in (('C:/Windows/Fonts/segoeuib.ttf', 'C:/Windows/Fonts/arialbd.ttf') if bold else
              ('C:/Windows/Fonts/segoeui.ttf', 'C:/Windows/Fonts/arial.ttf')):
        try: return ImageFont.truetype(f, n)
        except OSError: pass
    return ImageFont.load_default()


def pages_of(model, polys):
    """{material: 256x256 RGBA image of its page with its palette}."""
    from tex import vram_from_tims, page_image, PAL_Y
    vram = vram_from_tims(model.tex)
    return {m: np.array(page_image(vram, m >> 16, m & 0xffff, PAL_Y)) for m in {p['mat'] for p in polys if p['mat'] is not None}}


def rot(yaw=0, pitch=0):
    a, b = math.radians(yaw), math.radians(pitch)
    Ry = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    Rx = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
    return Rx @ Ry


def bounds(polys):
    Q = np.array([q for p in polys for q in p['P'] if q is not None], float)
    return Q.min(0), Q.max(0)


def render(polys, size, scale, center, yaw=0, pitch=0, pages=None, colour=None, wire=False, ss=3,
           shade=False, wire_colour=(20, 20, 20, 255), alpha_holes=True):
    """polys -> RGBA image. pages: textures (pages_of); colour: function polygon -> (r, g, b) for
    a flat colour (instead of the texture); wire: edges of the visible polygons; shade: flat colours
    lit by the face normal (makes the volume readable)."""
    Wd, Hd = size[0] * ss, size[1] * ss
    R = rot(yaw, pitch)
    img = np.zeros((Hd, Wd, 4), np.uint8); zb = np.full((Hd, Wd), 1e18)
    edges = []
    for p in polys:
        if None in p['P']: continue
        P = (np.array(p['P'], float) - center) @ R.T
        X = P[:, 0] * scale * ss + Wd / 2; Y = P[:, 1] * scale * ss + Hd / 2; Z = P[:, 2]
        quad = len(P) == 4
        col = colour(p) if colour else None
        if col is not None and shade:
            n = np.cross(P[1] - P[0], P[2] - P[0]); ln = np.linalg.norm(n)
            k = 0.55 + 0.45 * abs(n[2] / ln) if ln else 1
            col = tuple(int(c * k) for c in col)
        drawn = False
        for a, b, c in ([(0, 1, 2), (1, 3, 2)] if quad else [(0, 1, 2)]):
            x, y, z = X[[a, b, c]], Y[[a, b, c]], Z[[a, b, c]]
            area = (x[1] - x[0]) * (y[2] - y[0]) - (x[2] - x[0]) * (y[1] - y[0])
            if abs(area) < 1e-9: continue
            x0, x1 = int(max(0, np.floor(x.min()))), int(min(Wd - 1, np.ceil(x.max())))
            y0, y1 = int(max(0, np.floor(y.min()))), int(min(Hd - 1, np.ceil(y.max())))
            if x1 < x0 or y1 < y0: continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + .5, np.arange(y0, y1 + 1) + .5)
            w0 = ((x[1] - gx) * (y[2] - gy) - (x[2] - gx) * (y[1] - gy)) / area
            w1 = ((x[2] - gx) * (y[0] - gy) - (x[0] - gx) * (y[2] - gy)) / area
            w2 = 1 - w0 - w1
            ins = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
            if not ins.any(): continue
            zz = w0 * z[0] + w1 * z[1] + w2 * z[2]
            sub = zb[y0:y1 + 1, x0:x1 + 1]
            if col is None:
                uv = np.array([p['uv'][a], p['uv'][b], p['uv'][c]], float)
                u = np.clip(w0 * uv[0, 0] + w1 * uv[1, 0] + w2 * uv[2, 0], 0, 255).astype(int)
                v = np.clip(w0 * uv[0, 1] + w1 * uv[1, 1] + w2 * uv[2, 1], 0, 255).astype(int)
                tx = pages[p['mat']][v, u]
                ok = ins & (zz < sub) & ((tx[..., 3] > 0) if alpha_holes else True)
                img[y0:y1 + 1, x0:x1 + 1][ok] = tx[ok]
                if not alpha_holes: img[y0:y1 + 1, x0:x1 + 1][ok, 3] = 255
            else:
                ok = ins & (zz < sub)
                img[y0:y1 + 1, x0:x1 + 1][ok] = (*col, 255)
            sub[ok] = zz[ok]; drawn = drawn or ok.any()
        if wire and drawn:
            order = (0, 1, 3, 2) if quad else (0, 1, 2)
            edges.append(([(X[i], Y[i], Z[i]) for i in order]))
    im = Image.fromarray(img, 'RGBA')
    if wire:
        d = ImageDraw.Draw(im)
        for e in edges:
            for i in range(len(e)):
                (xa, ya, za), (xb, yb, zb_) = e[i], e[(i + 1) % len(e)]
                # edge visible if its midpoint is not behind the z-buffer
                mx, my, mz = (xa + xb) / 2, (ya + yb) / 2, (za + zb_) / 2
                if 0 <= int(my) < Hd and 0 <= int(mx) < Wd and mz <= zb[int(my), int(mx)] + 6:
                    d.line([(xa, ya), (xb, yb)], fill=wire_colour, width=max(1, ss - 1))
    return im.resize(size, Image.LANCZOS) if ss > 1 else im


def fit(polys, size, margin=0.92, yaw=0, pitch=0):
    """(scale, center) so that the polygons fill the view."""
    Q = np.array([q for p in polys for q in p['P'] if q is not None], float)
    R = rot(yaw, pitch); c = (Q.min(0) + Q.max(0)) / 2
    V = (Q - c) @ R.T
    c = c + R.T @ np.array([(V[:, 0].min() + V[:, 0].max()) / 2, (V[:, 1].min() + V[:, 1].max()) / 2, 0])
    V = (Q - c) @ R.T
    s = margin * min(size[0] / max(np.ptp(V[:, 0]), 1e-6), size[1] / max(np.ptp(V[:, 1]), 1e-6))
    return s, c


def sheet(cells, cols, cell, title=None, pad=10, label_h=30, title_h=44):
    """cells: list of (RGBA image or None, label). -> RGB sheet."""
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
