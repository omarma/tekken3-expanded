#!/usr/bin/env python3
"""Reader for a PPSSPP GE dump (.ppdmp): draw calls, vertices, bones, textures.

Format read from the PPSSPP 1.20.4 sources (GPU/Debugger/Record.cpp,
RecordFormat.h, Playback.cpp):
- 24-byte header: "PPSSPPGE", version u32 (6), disc identifier (9 bytes + 3);
- u32 command count, u32 buffer size;
- two compressed blocks (u32 size + zstd frame; snappy before version 5):
  the commands (type u8, sz u32, ptr u32, packed) then the buffer;
- INIT: 512 words of GE state; REGISTERS: raw GE command words
  (command << 24 | data); VERTICES / INDICES / TEXTUREn / CLUT: copies of
  RAM just before the PRIM call that uses them; FRAMEBUFn: texture in VRAM
  (16-byte header: address, buffer width, flags).

Matrices are sent word by word (BONEMATRIXDATA, WORLDMATRIX...) as
24-bit floats (data << 8). Vertex format, in order: weights,
texture coordinates, colour, normal, position; each field aligned on
its size, the vertex on the largest field.
"""
import struct, subprocess, sys
from pathlib import Path

CMD = dict(INIT=0, REGISTERS=1, VERTICES=2, INDICES=3, CLUT=4, TRANSFERSRC=5, MEMSET=6,
           MEMCPYDEST=7, MEMCPYDATA=8, DISPLAY=9, CLUTADDR=10, EDRAMTRANS=11)
PRIMS = ('points', 'lines', 'line_strip', 'triangles', 'triangle_strip', 'triangle_fan', 'rectangles')

def _zstd(b):
    try:
        from compression import zstd                    # Python 3.14 (Windows: no zstd command)
        return zstd.decompress(b)
    except ImportError: pass
    return subprocess.run(['zstd', '-d', '-c', '-q'], input=b, capture_output=True, check=True).stdout

def load(path):
    b = Path(path).read_bytes()
    assert b[:8] == b'PPSSPPGE', 'not a PPSSPP GE dump'
    ver = struct.unpack_from('<I', b, 8)[0]; game = b[12:21].rstrip(b'\0').decode()
    assert ver >= 5, f'version {ver}: snappy not supported'
    n, bufsz = struct.unpack_from("<II", b, 24); p = 32; parts = []
    for _ in range(2):
        sz = struct.unpack_from('<I', b, p)[0]; parts.append(_zstd(b[p + 4:p + 4 + sz])); p += 4 + sz
    cmds = [struct.unpack_from('<BII', parts[0], 9 * i) for i in range(n)]
    assert len(parts[1]) == bufsz
    return dict(version=ver, game=game, cmds=cmds, buf=parts[1])

def f24(d): return struct.unpack('<f', struct.pack('<I', (d & 0xffffff) << 8))[0]

# --- vertex format -----------------------------------------------------------
SZ = {0: 0, 1: 1, 2: 2, 3: 4}
COLSZ = {0: 0, 4: 2, 5: 2, 6: 2, 7: 4}

def vformat(vt):
    tc, col, nrm, pos = vt & 3, (vt >> 2) & 7, (vt >> 5) & 3, (vt >> 7) & 3
    wt, idx, wc, mc = (vt >> 9) & 3, (vt >> 11) & 3, ((vt >> 14) & 7) + 1, ((vt >> 18) & 7) + 1
    through = bool(vt & (1 << 23))
    off = 0; lay = {}; big = 1
    def field(name, n, size):
        nonlocal off, big
        if not size or not n: return
        off = (off + size - 1) & ~(size - 1); lay[name] = (off, n, size); off += n * size; big = max(big, size)
    if wt: field('w', wc, SZ[wt])
    field('uv', 2 if tc else 0, SZ[tc])
    if col: field('c', 1, COLSZ[col])
    field('n', 3 if nrm else 0, SZ[nrm])
    field('p', 3, SZ[pos])
    stride = (off + big - 1) & ~(big - 1)
    return dict(tc=tc, col=col, nrm=nrm, pos=pos, wt=wt, idx=idx, wc=wc if wt else 0, morph=mc,
                through=through, lay=lay, stride=stride * mc)

def _num(b, o, size, signed=True, flt=False):
    if size == 4: return struct.unpack_from('<f', b, o)[0]
    if size == 2: return struct.unpack_from('<h' if signed else '<H', b, o)[0]
    return struct.unpack_from('<b' if signed else '<B', b, o)[0]

def decode_vertices(data, vf, count):
    """Returns a list of vertices {p, n, uv, w, c} in normalised PSP values:
    positions and normals s8 / 128, s16 / 32768; uv u8 / 128, u16 / 32768;
    weights u8 / 128, u16 / 32768 (transformed mode). In "through" mode, raw."""
    out = []; L = vf['lay']; st = vf['stride']
    for i in range(count):
        o = i * st; v = {}
        if o + st > len(data): break
        for name, (fo, n, size) in L.items():
            if name == 'c':
                v['c'] = struct.unpack_from('<I' if size == 4 else '<H', data, o + fo)[0]; continue
            unsigned = name in ('uv', 'w')
            vals = [_num(data, o + fo + k * size, size, not unsigned) for k in range(n)]
            if size != 4 and not vf['through']:
                sc = 128.0 if size == 1 else 32768.0
                vals = [x / sc for x in vals]
            v[name] = vals
        out.append(v)
    return out

# --- state replay ------------------------------------------------------------
def draws(d):
    """Replays the commands and returns the list of PRIM calls with their state."""
    buf = d['buf']; regs = [0] * 256; bones = [[0.0] * 12 for _ in range(8)]
    mats = {k: [0.0] * n for k, n in (('world', 12), ('view', 12), ('proj', 16), ('tgen', 12))}
    mptr = dict(bone=0, world=0, view=0, proj=0, tgen=0)
    verts = idx = None; tex = {}; clut = None; out = []
    MAT = {0x3A: ('world', 0x3B), 0x3C: ('view', 0x3D), 0x3E: ('proj', 0x3F), 0x40: ('tgen', 0x41)}
    DATA = {v[1]: v[0] for v in MAT.values()}
    for t, sz, ptr in d['cmds']:
        chunk = buf[ptr:ptr + sz]
        if t == CMD['INIT']:
            regs = list(struct.unpack_from('<512I', chunk, 0))[:256]   # gstate: raw registers first
            regs = [w & 0xffffff for w in regs]
        elif t == CMD['VERTICES']: verts = chunk
        elif t == CMD['INDICES']: idx = chunk
        elif t == CMD['CLUT']: clut = chunk
        elif 0x10 <= t <= 0x1F:
            lvl = t & 7; tex[lvl] = (t >= 0x18, chunk)
        elif t == CMD['REGISTERS']:
            for (w,) in struct.iter_unpack('<I', chunk):
                op, dat = w >> 24, w & 0xffffff
                if op == 0x2A: mptr['bone'] = dat & 0x7f
                elif op == 0x2B:
                    i = mptr['bone']
                    if i < 96: bones[i // 12][i % 12] = f24(dat)
                    mptr['bone'] = i + 1
                elif op in MAT: mptr[MAT[op][0]] = dat & 0x1f
                elif op in DATA:
                    k = DATA[op]; i = mptr[k]
                    if i < len(mats[k]): mats[k][i] = f24(dat)
                    mptr[k] = i + 1
                elif op == 0x04:
                    vt = regs[0x12]; vf = vformat(vt); count = dat & 0xffff; prim = (dat >> 16) & 7
                    out.append(dict(i=len(out), prim=PRIMS[prim] if prim < 7 else prim, count=count, vt=vt, vf=vf,
                                    verts=verts, idx=idx if vf['idx'] else None,
                                    bones=[list(b) for b in bones[:vf['wc']]] if vf['wt'] else [],
                                    world=list(mats['world']), view=list(mats['view']), proj=list(mats['proj']),
                                    tex_on=bool(regs[0x1E] & 1), texaddr=(regs[0xA0] | ((regs[0xA8] & 0xff0000) << 8)),
                                    bufw=regs[0xA8] & 0xffff, texsize=regs[0xB8], texfmt=regs[0xC3] & 0xf,
                                    swizzle=bool(regs[0xC2] & 1), clutfmt=regs[0xC5], clut=clut,
                                    texmap=regs[0xC0], blend=bool(regs[0x21] & 1),
                                    tex=tex.get(0), uvscale=(f24(regs[0x48]), f24(regs[0x49])),
                                    uvoff=(f24(regs[0x4A]), f24(regs[0x4B]))))
                    verts = idx = None
                if op != 0x04: regs[op] = dat
    return out

def summary(path):
    d = load(path); ds = draws(d)
    print(f'{path} : {d["game"]} v{d["version"]}, {len(d["cmds"])} commands, {len(ds)} draw calls')
    for x in ds:
        vf = x['vf']; ts = x['texsize']
        print(f'{x["i"]:4} {str(x["prim"]):14} n={x["count"]:5} vt={x["vt"]:06x} stride={vf["stride"]:2} '
              f'{"through " if vf["through"] else ""}pos{vf["pos"]} nrm{vf["nrm"]} uv{vf["tc"]} col{vf["col"]} '
              f'weights{vf["wt"]}x{vf["wc"]} idx{vf["idx"]} '
              f'tex={"yes" if x["tex_on"] else "no"} {1 << (ts & 15)}x{1 << ((ts >> 8) & 15)} fmt{x["texfmt"]} '
              f'{"swz " if x["swizzle"] else ""}@{x["texaddr"]:08x}')


# --- transformation ----------------------------------------------------------
def m43(m, v):
    """GE 4 x 3 matrix (12 floats, columns x, y, z, translation) applied to v."""
    return [v[0] * m[k] + v[1] * m[3 + k] + v[2] * m[6 + k] + m[9 + k] for k in range(3)]

def skin(v, bones):
    """Position after skinning (weighted sum of the bones); without weights: unchanged."""
    if not bones or 'w' not in v: return list(v['p'])
    acc = [0.0, 0.0, 0.0]
    for w, b in zip(v['w'], bones):
        if w:
            q = m43(b, v['p']); acc = [acc[k] + w * q[k] for k in range(3)]
    return acc

def project(x, p):
    """World -> view -> projection -> normalised coordinates (x, y in -1..1)."""
    e = m43(x['view'], m43(x['world'], p)); P = x['proj']
    c = [e[0] * P[k] + e[1] * P[4 + k] + e[2] * P[8 + k] + P[12 + k] for k in range(4)]
    return (c[0] / c[3], c[1] / c[3], c[3]) if c[3] else None

def draw_vertices(x):
    return decode_vertices(x['verts'] or b'', x['vf'], x['count'])

# --- textures ----------------------------------------------------------------
TEXBPP = {0: 16, 1: 16, 2: 16, 3: 32, 4: 4, 5: 8, 6: 16, 7: 32}

def unswizzle(data, rowbytes, h):
    """PSP swizzle: blocks of 16 bytes x 8 rows, stored one row of blocks after another."""
    out = bytearray(rowbytes * h); bw = rowbytes // 16; o = 0
    for by in range(0, h, 8):
        for bx in range(bw):
            for r in range(8):
                if by + r < h and o + 16 <= len(data):
                    out[(by + r) * rowbytes + bx * 16:(by + r) * rowbytes + bx * 16 + 16] = data[o:o + 16]
                o += 16
    return bytes(out)

def color(c, fmt):
    if fmt == 3: return (c & 255, (c >> 8) & 255, (c >> 16) & 255, (c >> 24) & 255)
    if fmt == 0: return (((c & 31) * 255) // 31, (((c >> 5) & 63) * 255) // 63, (((c >> 11) & 31) * 255) // 31, 255)
    if fmt == 1: return (((c & 31) * 255) // 31, (((c >> 5) & 31) * 255) // 31, (((c >> 10) & 31) * 255) // 31, 255 if c >> 15 else 0)
    return ((c & 15) * 17, ((c >> 4) & 15) * 17, ((c >> 8) & 15) * 17, ((c >> 12) & 15) * 17)

def texture_image(x):
    """RGBA image (PIL) of a call's level-0 texture; CLUT4 / CLUT8 only."""
    from PIL import Image
    if not x['tex']: return None
    infb, chunk = x['tex']
    if infb: chunk = chunk[16:]
    w, h = 1 << (x['texsize'] & 15), 1 << ((x['texsize'] >> 8) & 15)
    bpp = TEXBPP[x['texfmt']]; rowbytes = x['bufw'] * bpp // 8
    data = unswizzle(chunk, rowbytes, h) if x['swizzle'] else chunk
    cf = x['clutfmt']; cfmt, shift, mask, start = cf & 3, (cf >> 2) & 31, (cf >> 8) & 255, ((cf >> 16) & 31) << 4
    csz = 4 if cfmt == 3 else 2; clut = x['clut'] or b''
    pal = [color(struct.unpack_from('<I' if csz == 4 else '<H', clut, i * csz)[0], cfmt) for i in range(len(clut) // csz)]
    im = Image.new('RGBA', (w, h)); px = im.load()
    for yy in range(h):
        for xx in range(w):
            if bpp == 8: i = data[yy * rowbytes + xx]
            elif bpp == 4: i = (data[yy * rowbytes + xx // 2] >> (4 * (xx & 1))) & 15
            else: return None
            i = ((i >> shift) & mask) | start
            px[xx, yy] = pal[i] if i < len(pal) else (255, 0, 255, 255)
    return im

# --- character extraction ----------------------------------------------------
def select(ds, side):
    """A character's calls: skinned, not in "through" mode, on the requested side of the
    screen (G = player 1 on the left, D = player 2), shadow excluded (flattened to y = 0)."""
    out = []
    for x in ds:
        if x['vf']['through'] or not x['vf']['wt'] or not x['verts']: continue
        vs = draw_vertices(x)
        P = [skin(v, x['bones']) for v in vs]
        W = [m43(x['world'], p) for p in P]
        if max(abs(w[1]) for w in W) < 1: continue                 # shadow
        S = [project(x, p) for p in P]; S = [q for q in S if q]
        cx = sum(q[0] for q in S) / len(S)
        if (cx < 0) == (side == 'G'): out.append(x)
    return out

def extract(dump, out, side, name):
    ds = draws(load(dump)); sel = select(ds, side)
    return write_model(sel, out, name, source=str(dump), side=side)

def write_model(sel, out, name, source, side='G', extra=None):
    """Model (.json, .obj, .mtl, PNG textures) from draw calls: those of a GE dump
    (extract) or those dr_model.py rebuilds from the ISO (same keys, plus "joints":
    the palette's joints, kept in "bone_joints", and "bone_keys": an addition to a
    bone's key, to separate joints whose matrices are equal)."""
    import json
    out = Path(out); (out / 'textures').mkdir(parents=True, exist_ok=True)
    bones = {}; mats = {}; info = {}; verts = {}; vlist = []; faces = []; joints = {}
    def bone_id(m, extra=None):
        k = tuple(round(f, 4) for f in m) + ((extra,) if extra is not None else ())
        if k not in bones: bones[k] = len(bones)
        return bones[k]
    for x in sel:
        # TEXMAPMODE != 0: computed coordinates (reflection by normal projection), no UV
        tk = (x['texaddr'], x['clutfmt'], bytes(x['clut'] or b''), x['texmap'] & 3)
        if tk not in mats:
            im = texture_image(x); mid = len(mats); mats[tk] = mid
            fn = f'tex{mid:02d}.png'
            if im: im.save(out / 'textures' / fn)
            info[mid] = dict(file=fn, addr=f'{x["texaddr"]:08x}',
                size=[1 << (x['texsize'] & 15), 1 << ((x['texsize'] >> 8) & 15)], fmt=x['texfmt'],
                             reflection=bool(x['texmap'] & 3), transparent=x['blend'])
        mid = mats[tk]
        ids = [bone_id(b, e) for b, e in zip(x['bones'], x.get('bone_keys') or [None] * len(x['bones']))]
        for i, j in zip(ids, x.get('joints', ())): joints.setdefault(i, set()).add(j)
        idx = []
        for v in draw_vertices(x):
            wts = sorted(((ids[k], round(w, 4)) for k, w in enumerate(v.get('w', [])) if w > 0), key=lambda t: -t[1])
            key = (tuple(round(c, 6) for c in v['p']), tuple(wts))
            if key not in verts:
                verts[key] = len(vlist)
                vlist.append(dict(p=v['p'], n=v.get('n'), w=wts, guard=m43(x['world'], skin(v, x['bones']))))
            uv = v.get('uv', [0, 0]); uv = [uv[0] * x['uvscale'][0] + x['uvoff'][0], uv[1] * x['uvscale'][1] + x['uvoff'][1]]
            idx.append((verts[key], uv))
        for k in range(len(idx) - 2):
            a, b, c = (idx[k], idx[k + 1], idx[k + 2]) if k % 2 == 0 else (idx[k + 1], idx[k], idx[k + 2])
            if len({a[0], b[0], c[0]}) == 3: faces.append(dict(v=[a[0], b[0], c[0]], uv=[a[1], b[1], c[1]], m=mid, draw=x['i']))
    bl = [list(k[:12]) for k, _ in sorted(bones.items(), key=lambda t: t[1])]
    model = dict(source=source, side=side, draws=[x['i'] for x in sel], bones_guard=bl,
                 view=sel[0]['view'], proj=sel[0]['proj'],
                 materials=[info[i] for i in range(len(info))], vertices=vlist, faces=faces)
    if joints: model['bone_joints'] = [sorted(joints.get(i, ())) for i in range(len(bl))]
    model.update(extra or {})
    (out / f'{name}.json').write_text(json.dumps(model))
    # OBJ: rest (as stored) and guard (after skinning, world frame)
    with open(out / f'{name}.mtl', 'w') as f:
        for i, m in enumerate(model['materials']):
            f.write(f'newmtl m{i:02d}\nmap_Kd textures/{m["file"]}\n')
    for pose in ('rest', 'guard'):
        sc = 1.0 if pose == 'rest' else 1 / 2718.0
        with open(out / f'{name}_{pose}.obj', 'w') as f:
            f.write(f'mtllib {name}.mtl\n')
            for v in vlist:
                p = v['p'] if pose == 'rest' else v['guard']
                f.write('v %.6f %.6f %.6f\n' % tuple(c * sc for c in p))
            nuv = 0; cur = None
            for fc in faces:
                for uv in fc['uv']: f.write('vt %.6f %.6f\n' % (uv[0], 1 - uv[1]))
            for fc in faces:
                if fc['m'] != cur: cur = fc['m']; f.write(f'usemtl m{cur:02d}\n')
                f.write('f ' + ' '.join(f'{vi + 1}/{nuv + k + 1}' for k, vi in enumerate(fc['v'])) + '\n'); nuv += 3
    wmax = max(len(v['w']) for v in vlist)
    print(f'{name}: {len(sel)} calls, {len(vlist)} vertices, {len(faces)} triangles, {len(bl)} bones, '
          f'{len(model["materials"])} textures, up to {wmax} weights per vertex -> {out}')
    return model

if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'extract':
        extract(sys.argv[2], sys.argv[3], *(sys.argv[4:6]))
    else:
        summary(sys.argv[1] if len(sys.argv) > 1 else 'workspace/psp/models/jin/capture/frame.ppdmp')
