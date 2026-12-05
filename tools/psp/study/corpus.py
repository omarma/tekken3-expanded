#!/usr/bin/env python3
"""Corpus of the DR model study : every fighter model of Tekken: Dark Resurrection, read from the ISO only.

    python tools/psp/study/corpus.py            lists the costumes, checks that every model reads

One costume = one group of 16 files (tools/psp/data/dr_iso_characters.json). `Model` gives, for each of its four
meshes (2 combat, 5 shadow, 16 intro / win face, 19 detailed hands), numpy arrays in the rest pose (millimetres) :
vertices, texture coordinates, joints and weights, triangles and what they belong to (object, MIF group, pass,
block) ; the skeleton (bind matrices) ; the textures as RGBA images ; and the poses the game gives the model :
hand poses (hand pack of the moveset), face animations (face pack), the Practice stance (dr_stance).

Rest pose : DR models have one (TTT1 models do not). The vertices of the file are in it ; a pose is a 4 x 4 matrix
per joint, posed world x inverse of the bind world. Axes of the rest pose (checked on the sheets) : y up, the
character faces +z, its right side is -x (joints 7..10 and 15..17 are its right arm and leg).

Data folder (outside the repository) : DR_STUDY.
"""
from __future__ import annotations

import functools, math, os, struct, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import dr_iso as DI, dr_model as DM, ge_dump as G

# the setup's work folder (tools/psp/dr_model_install.py Chain), unless DR_STUDY names another
DATA = Path(os.environ.get('DR_STUDY') or Path(__file__).resolve().parents[3] / 'workspace/ttt1-import/dr-models/dr-study')
OUT = DATA / 'out'
WORLD = 2718.0                       # normalised vertex -> millimetres (the character's world matrix)
MESHES = {2: 'combat', 5: 'shadow', 16: 'face', 19: 'hands'}
SKEL_OF = {2: 3, 5: 6, 16: 17, 19: 20}
MIF_OF = {2: 4, 5: 7, 16: 18, 19: 21}
SHADOW_JOINTS = (0, 3, 4, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20)   # RAM 0x08B35DD0

FAMILIES = {
    'man': ['Paul', 'Law', 'Lei', 'Hwoarang', 'Eddy', 'Jin', 'Bryan', 'Heihachi', 'Kazuya', 'Lee', 'Steve', 'Wang',
              'Bruce', 'Baek', 'Raven', 'Feng', 'Dragunov'],
    'heavy man': ['King', 'Marduk', 'Ganryu', 'Armor King'],
    'woman': ['Nina', 'Xiaoyu', 'Christie', 'Julia', 'Anna', 'Asuka', 'Lili'],
    'creature': ['Yoshimitsu', 'Devil Jin', 'Jinpachi'],
    'animal': ['Kuma', 'Roger Jr.'],
    'robot': ['Jack-5', 'Mokujin'],
}
# Groups the ISO table lists under another name (seen on the roster sheet) : the two wooden dummies and a flat grey
# test model sit between other fighters' groups and carry a TTT1 fighter's moveset name.
RENAME = {('Kazuya', 2): ('Mokujin', 0), ('Kazuya', 3): ('Mokujin', 1), ('Kazuya', 4): ('Mannequin', 0)}
FAMILY = {n: f for f, ns in FAMILIES.items() for n in ns}

# Body parts, in the order of the TTT1 study ; joints of the common skeleton (0..110, the same for every fighter).
# Helper joints (23..54) go with the limb they sit on in the rest pose ; own joints (>= 111) are 'accessories'.
PARTS = ('torso', 'pelvis', 'thighs', 'tibias', 'feet', 'shoulders', 'arm', 'forearm', 'hands', 'head', 'accessories')
_J = {'torso': [2, 3, 23, 31, 32, 33, 34], 'pelvis': [0, 1, 4, 50, 54],
      'thighs': [15, 18, 47, 48, 51, 52], 'tibias': [16, 19, 29, 30, 49, 53], 'feet': [17, 20, 21, 22],
      'shoulders': [7, 11, 35, 41, 36, 42], 'arm': [8, 12, 27, 28, 37, 43], 'forearm': [9, 13, 38, 39, 40, 44, 45, 46],
      'hands': [10, 14, *range(55, 85)], 'head': [5, 6, 24, 25, 26, *range(85, 111)]}
PART_OF = {j: p for p, js in _J.items() for j in js}
RIGHT = {7, 8, 9, 10, 15, 16, 17, 21, 27, 29, 35, 36, 37, 38, 39, 40, 47, 48, 49, 50, 31, 32, *range(55, 70)}
LEFT = {11, 12, 13, 14, 18, 19, 20, 22, 28, 30, 41, 42, 43, 44, 45, 46, 51, 52, 53, 54, 33, 34, *range(70, 85)}
FINGERS = ('thumb', 'index', 'middle', 'ring', 'little')
# face animation bone -> joint (dr_face_anim.BONE)
FACE_NAMES = {85: 'root', 90: 'jaw', 91: 'jaw (tip)', 100: 'eye R', 109: 'eye L', 98: 'eyelid R', 107: 'eyelid L'}

U32 = lambda b, o: struct.unpack_from('<I', b, o)[0]


def part_of(j, par):
    """Body part of a joint ; an own joint is an accessory whatever it hangs from."""
    return 'accessories' if j >= 111 else PART_OF.get(j, 'torso')


def side_of(j, par):
    k = j
    for _ in range(40):
        if k in RIGHT: return 'D'
        if k in LEFT: return 'G'
        if k < 0: break
        k = par[k]
    return ''


def anchor(j, par):
    """First common joint (< 111) above an own joint."""
    while j >= 111: j = par[j]
    return j


@functools.lru_cache(maxsize=1)
def disc(): return DI.Disc()


def costumes():
    """Every costume group of the ISO table, in its order : name, costume, group, family."""
    out = []
    for name, v in DI.load_chars().items():
        if name == '_': continue
        for c, g in enumerate(v['groups']):
            n, k = RENAME.get((name, c), (name, c))
            out.append(dict(name=n, costume=k, group=g, family=FAMILY.get(n, 'other'), key=f'{n} c{k}', iso=(name, c)))
    return out


def rot(e):
    cx, cy, cz = np.cos(e); sx, sy, sz = np.sin(e)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def quat_cols(q):
    """0x0896D0A0 : the game's matrix of a quaternion (x, y, z, w), columns as numpy columns (transpose of the usual)."""
    x, y, z, w = q; n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0; x, y, z, w = x / n, y / n, z / n, w / n
    U = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    return U.T


class Skeleton:
    def __init__(s, b):
        s.n = struct.unpack_from('<H', b, 2)[0]
        s.scale, o_par, o_t, o_r = struct.unpack_from('<f3I', b, 4)
        s.par = list(struct.unpack_from(f'<{s.n}i', b, o_par))
        s.T = np.array([struct.unpack_from('<3f', b, o_t + 12 * i) for i in range(s.n)])
        s.E = np.array([struct.unpack_from('<3f', b, o_r + 12 * i) for i in range(s.n)])
        s.L = [s.local(i) for i in range(s.n)]
        s.B = s.worlds(s.L)
        s.IB = [np.linalg.inv(m) for m in s.B]

    def local(s, i, R=None, T=None):
        m = np.eye(4); m[:3, :3] = rot(s.E[i]) if R is None else R; m[:3, 3] = s.T[i] if T is None else T
        return m

    def worlds(s, L):
        W = [None] * s.n
        for i in range(s.n): W[i] = L[i] if s.par[i] < 0 else W[s.par[i]] @ L[i]
        return W

    def skin(s, L):
        """Skin matrices (posed world x inverse bind) of a set of locals {joint: 4 x 4} over the rest pose."""
        LL = list(s.L)
        for j, m in L.items(): LL[j] = m
        W = s.worlds(LL)
        return np.array([W[i] @ s.IB[i] for i in range(s.n)])


class Mesh:
    """One NDPP in the rest pose. Arrays : V (n, 3) mm ; UV (n, 2) in 0..1 of the texture ; J, W (n, 8) joints and
    weights (joint -1 = none) ; has_normal ; T (m, 3) vertex indices ; per triangle : obj, group, block, passe ; per
    object : gidx, flags, passe, group."""
    def __init__(s, nd, jmap=None):
        s.nd = nd
        s.groups = struct.unpack_from('<H', nd, 10)[0]
        s.objects = DM.objects(nd)
        for o in s.objects: o.update(s.state(o['off']))
        V, UV, J, W, T, tobj, tblk, strips = [], [], [], [], [], [], [], []
        s.blocks = {}; s.vtypes = {}
        base = 0
        for oi, o in enumerate(s.objects):
            for c in o['chunks']:
                if struct.unpack_from('<H', nd, c + 4)[0] != 0x11: continue
                pal, prims = DM.chunk_prims(nd, c)
                pal = [jmap.get(j, j) if jmap else j for j in pal]
                s.blocks[c] = pal
                for vt, va, count, prim, uvs in prims:
                    vf = G.vformat(vt); s.vtypes[vt] = s.vtypes.get(vt, 0) + count
                    vs = G.decode_vertices(nd[va:va + count * vf['stride']], vf, count)
                    for v in vs:
                        V.append(v['p']); UV.append([v['uv'][0] * uvs[0], v['uv'][1] * uvs[1]] if 'uv' in v else [0, 0])
                        w = (v.get('w') or [1.0])[:8]
                        jj = [pal[k] if k < len(pal) and w[k] > 1e-6 else -1 for k in range(len(w))]
                        J.append(jj + [-1] * (8 - len(jj))); W.append([x if j >= 0 else 0.0 for x, j in zip(w, jj)] + [0.0] * (8 - len(w)))
                    n = count // 3 if prim == 3 else max(count - 2, 0)
                    for t in range(n):
                        a = base + (3 * t if prim == 3 else t)
                        tri = (a, a + 1, a + 2) if prim == 3 or t % 2 == 0 else (a + 1, a, a + 2)
                        T.append(tri); tobj.append(oi); tblk.append(c)
                    strips.append(n); base += count
        s.V = np.array(V, float).reshape(-1, 3) * WORLD; s.UV = np.array(UV, float).reshape(-1, 2)
        s.J = np.array(J, int).reshape(-1, 8); s.W = np.array(W, float).reshape(-1, 8)
        s.T = np.array(T, int).reshape(-1, 3); s.tobj = np.array(tobj, int); s.tblk = np.array(tblk, int)
        s.strips = strips
        # degenerate triangles of the strips (two equal corners) are not drawn
        P = s.V[s.T]
        area = np.linalg.norm(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), axis=1) / 2 if len(P) else np.zeros(0)
        s.area = area; s.live = area > 1e-6
        s.dom = np.where(s.W.max(1) > 0, s.J[np.arange(len(s.J)), s.W.argmax(1)], -1) if len(s.J) else np.zeros(0, int)

    def glist(s, o, maxn=64):
        out = {}
        for k in range(maxn):
            w = struct.unpack_from('<I', s.nd, o + 4 * k)[0]
            if w >> 24 in (0x0B, 0x0C): break
            out[w >> 24] = w & 0xFFFFFF
        return out

    def state(s, off):
        """Render state of an object, from its two GE lists (state +4, material +8) : cull (0x1D), no depth write
        (0xE7), alpha test (0x22, 0xDB), blend function (0xDF, fixed colour 0xE0), wrap (0xC7), texture function
        (0xC9), material : ambient 0x55, diffuse 0x56, specular 0x57 and its power 0x5B."""
        sa, sb = struct.unpack_from('<II', s.nd, off + 4)
        A, B = s.glist(sa), s.glist(sb)
        f24 = lambda d: struct.unpack('<f', struct.pack('<I', (d & 0xFFFFFF) << 8))[0]
        return dict(cull=A.get(0x1D, 0) & 1, zmask=A.get(0xE7, 0) & 1, ate=A.get(0x22, 0) & 1, atest=A.get(0xDB, 0),
                    blendf=A.get(0xDF, 0), fix=A.get(0xE0, 0), fixb=A.get(0xE1, 0), wrap=A.get(0xC7, 0), texfunc=A.get(0xC9, 0),
                    ambient=B.get(0x55, 0), diffuse=B.get(0x56, 0), specular=B.get(0x57, 0), shininess=f24(B.get(0x5B, 0)),
                    lists=(sa, sb))

    def posed(s, S=None):
        """Vertices under the skin matrices S (n joints, 4 x 4) ; None : rest pose."""
        if S is None: return s.V
        Vh = np.concatenate([s.V, np.ones((len(s.V), 1))], 1)
        out = np.zeros((len(s.V), 3)); tot = np.zeros(len(s.V))
        for k in range(8):
            j = s.J[:, k]; w = s.W[:, k]; ok = (j >= 0) & (w > 0)
            if not ok.any(): continue
            M = S[np.where(ok, j, 0)]
            out += np.where(ok, w, 0)[:, None] * np.einsum('nij,nj->ni', M, Vh)[:, :3]; tot += np.where(ok, w, 0)
        none = tot <= 0
        out[none] = s.V[none]
        return out


class Model:
    def __init__(s, c):
        if isinstance(c, str): c = next(x for x in costumes() if x['key'] == c)
        s.c = c; s.name = c['name']; s.costume = c['costume']; s.group = c['group']; s.iso = c['iso']
        s.raw = disc().raw(c['group'] + DI.GROUP['model'])
        s.sub = DM.subfiles(s.raw)
        s.nt = next((x for x in s.sub if x[:4] == b'NTPP'), b'')
        s.tex = DM.textures(s.nt) if s.nt else {}
        s.skel = Skeleton(DM.skeleton_file(s.sub))
        s._mesh = {}; s._img = {}

    # ---- meshes
    def has(s, k): return k < len(s.sub) and s.sub[k][:4] == b'NDPP'

    def skeleton_of(s, k):
        if k == 2: return s.skel
        return Skeleton(DM.subfiles(s.sub[SKEL_OF[k]])[0])

    def mif(s, k=2):
        b = s.sub[MIF_OF[k]]
        n, tab, strs = U32(b, 0x10), U32(b, 0x14), U32(b, 0x18)
        groups = []
        for e in range(n):
            o = tab + 0xC0 * e; q = strs + U32(b, o)
            groups.append(dict(name=b[q:b.index(b'\0', q)].decode('ascii', 'replace'), flags=U32(b, o + 0x50),
                               zoffset=struct.unpack_from('<f', b, o + 0x68)[0]))
        blocks = {t.rstrip(b'\0').decode(): b.find(t) for t in (b'OPTINFO\0', b'CHARMOTHS\0', b'ITMCHSET\0', b'TEXANIM\0',
                  b'ETCTEX\0', b'OBJOPPDIST\0', b'OBJOPC\0') if b.find(t) >= 0}
        opt = {}
        if 'OPTINFO' in blocks:
            t = blocks['OPTINFO'] + 0x10
            opt = dict(struct.unpack_from('<ii', b, t + 0x10 + 0x10 * k) for k in range(U32(b, t)))
        return dict(groups=groups, blocks=blocks, optinfo=opt, raw=b)

    def texanim(s, k=2):
        """TEXANIM block of a mesh's MIF : texture slots. Returns (uses, slots) :
        uses  = [(group, slot, [object numbers in the group])] ;
        slots = [dict(dest=GIDX the objects name, sources=[NTPP GIDX ...], uses=[index in uses ...])].
        Layout (u32) : uses, slots ; per use : group, slot, n, 0, n object numbers, n zero words (run-time pointers) ;
        a zero word ; per slot : n identifiers, n uses, the destination, the n - 1 sources, the uses, a zero word."""
        m = s.mif(k); b = m['raw']; i = m['blocks'].get('TEXANIM')
        if i is None: return [], []
        size = U32(b, i + 0xC); d = b[i + 0x10:i + size]
        w = struct.unpack_from(f'<{len(d) // 4}I', d)
        nu, ns = w[0], w[1]; p = 2; uses = []
        for _ in range(nu):
            g, sl, n = w[p], w[p + 1], w[p + 2]
            uses.append((g, sl, list(w[p + 4:p + 4 + n]))); p += 4 + 2 * n
        p += 1; slots = []
        for _ in range(ns):
            n, r = w[p], w[p + 1]
            slots.append(dict(dest=w[p + 2], sources=list(w[p + 3:p + 2 + n]), uses=list(w[p + 2 + n:p + 2 + n + r])))
            p += 3 + n + r
        return uses, slots

    def mesh(s, k=2):
        if k not in s._mesh:
            jmap = None
            if k == 5:
                soft = s.mif(2)['optinfo']; jmap = dict(enumerate(SHADOW_JOINTS))
                jmap.update({j: soft[i] for i, j in s.mif(5)['optinfo'].items() if i in soft})
            s._mesh[k] = Mesh(s.sub[k], jmap)
        return s._mesh[k]

    # ---- textures
    def gidx(s, tag, variant=0):
        """NTPP identifier an object's tag reads : itself ; or the entry with the same low 24 bits (tags are
        0x10xxxxxx, some NTPP entries 0x00xxxxxx) ; or source number `variant` of its TEXANIM slot."""
        if tag in s.tex: return tag
        for sl in s.texanim()[1]:
            if sl['dest'] == tag and sl['sources']:
                g = sl['sources'][min(variant, len(sl['sources']) - 1)]
                return g if g in s.tex else None
        low = tag & 0xFFFFFF
        return low if low in s.tex else None

    def image(s, g):
        """RGBA array (h, w, 4) of an NTPP texture."""
        if g not in s._img:
            t = s.tex[g]; w, h = t['w'], t['h']
            row = w if t['fmt'] == 5 else w // 2
            row16 = max(16, (row + 15) & ~15)
            data = G.unswizzle(t['data'], row16, h) if len(t['data']) >= row16 * h and row16 >= 16 else t['data']
            a = np.frombuffer(data, np.uint8)[:row16 * h].reshape(h, row16)[:, :row]
            if t['fmt'] == 5: idx = a
            else:
                idx = np.zeros((h, w), np.uint8); idx[:, 0::2] = a & 15; idx[:, 1::2] = a >> 4
            pal = t['pal']
            if t['clutfmt'] == 3: P = np.frombuffer(pal, np.uint8).reshape(-1, 4)
            else:
                p = np.frombuffer(pal, '<u2').astype(int)
                if t['clutfmt'] == 0: P = np.stack([(p & 31) * 255 // 31, (p >> 5 & 63) * 255 // 63, (p >> 11) * 255 // 31, np.full(len(p), 255)], 1)
                elif t['clutfmt'] == 1: P = np.stack([(p & 31) * 255 // 31, (p >> 5 & 31) * 255 // 31, (p >> 10 & 31) * 255 // 31, (p >> 15) * 255], 1)
                else: P = np.stack([(p & 15) * 17, (p >> 4 & 15) * 17, (p >> 8 & 15) * 17, (p >> 12) * 17], 1)
            P = np.concatenate([P, np.zeros((256, 4), P.dtype)])[:256]
            s._img[g] = P[idx].astype(np.uint8)
        return s._img[g]

    # ---- poses
    @functools.cached_property
    def moveset(s): return disc().lz(s.group + DI.GROUP['moveset'])

    @functools.cached_property
    def hand_table(s):
        import dr_pose as P
        return P.hand_table(s.moveset[DI.HDR + DI.u32(s.moveset, 0x248):])

    def hand_locals(s, right=None, left=None, sk=None):
        """Locals of the finger joints for a pose of each hand (15 quaternions, or None : rest).
        0x0896F24C : hand 0 = joints 55..69, hand 1 = joints 70..84 with the mirror D M D."""
        sk = sk or s.skel; L = {}
        for h, pose in ((0, right), (1, left)):
            if pose is None: continue
            for k, q in enumerate(pose):
                j = 55 + 15 * h + k
                if j >= sk.n: continue
                R = quat_cols(q)
                if h:
                    D = np.diag([1, -1, 1]) if k % 3 == 0 else np.diag([1, -1, -1])
                    R = D @ R @ D
                L[j] = sk.local(j, R=R)
        return L

    # ---- face animations (sub-file 2 of the animation container, dr_face_anim.py)
    @functools.cached_property
    def face_pack(s):
        import dr_face_anim as FA
        sub = DM.subfiles(disc().raw(s.group + DI.GROUP['anims']))
        if len(sub) <= 2 or len(sub[2]) < 16: return None
        b = sub[2]; P = FA.pack(b)
        P['lengths'] = [struct.unpack_from('<H', b, o)[0] for o in P['offs']]
        return b, P

    def face_locals(s, anim, frame, sk=None):
        """Locals of the face joints at a frame of a face animation : rotation tracks (types 5..8) give the whole
        local rotation (the game's quaternion matrix), position tracks (20) the translation in fifths of a millimetre,
        scale tracks (4) a percentage per axis."""
        import dr_face_anim as FA
        sk = sk or s.skeleton_of(16); b, P = s.face_pack
        v = FA.frame_values(b, P, anim, frame)
        R, T, K = {}, {}, {}
        for t in range(P['tracks']):
            j = FA.BONE[P['bonemap'][t]]; x = v[3 * t:3 * t + 3]; ty = P['types'][t]
            if ty == 20: T[j] = np.array(x) / 5.0
            elif ty == 4: K[j] = np.array(x) / 100.0
            else: R[j] = quat_cols(FA.to_quat(x))
        L = {}
        for j in set(R) | set(T) | set(K):
            if j >= sk.n: continue
            # The scale track (jaw tip, joint 91 : up to 132 %) is read but not applied : as a plain scale of the
            # joint it throws the inside of the mouth through the cheek ; what the game does with it is not established.
            L[j] = sk.local(j, R=R.get(j, rot(sk.E[j])), T=T.get(j))
        return L

    def guard(s, images=40):
        """Skin matrices of the Practice stance (dr_stance : animation, gaze, leg IK, helper bones, soft bones)."""
        import dr_stance as GA
        M = GA.stance(disc(), s.iso[0], images=images, costume=s.iso[1])
        S = np.tile(np.eye(4), (s.skel.n, 1, 1))
        for j, m in enumerate(M):
            if m is None: continue
            S[j, :3, 0], S[j, :3, 1], S[j, :3, 2] = m[0:3], m[3:6], m[6:9]
            S[j, :3, 3] = np.array(m[9:12]) * WORLD
        return S


def main():
    import hashlib
    cs = costumes(); seen = {}; bad = 0
    for c in cs:
        try:
            M = Model(c); m = M.mesh(2)
            h = hashlib.sha1(M.sub[2]).hexdigest()[:10]; dup = seen.get(h); seen.setdefault(h, c['key'])
            print(f"{c['key']:16} group {c['group']:5} {c['family']:12} {M.skel.n:4} art. {int(m.live.sum()):5} tri "
                  f"{len(M.tex):4} tex  meshes {[k for k in MESHES if M.has(k)]}{'  = ' + dup if dup else ''}")
        except Exception as e:
            bad += 1; print(f"{c['key']:16} group {c['group']} : ERROR {type(e).__name__} {e}")
    print(f'{len(cs)} costumes, {len(seen)} distinct combat meshes, {bad} unreadable')


if __name__ == '__main__':
    main()
