#!/usr/bin/env python3
r"""TTT1 skeleton sheet of a Dark Resurrection fighter (the skeleton step of the DR model chain), from the ISO only.

    python tools/psp/dr_skeleton.py                      every fighter : sheets, table, checks
    python tools/psp/dr_skeleton.py "Devil Jin" Jin      some fighters
    python tools/psp/dr_skeleton.py --no-guard           skip the stance check (seconds instead of minutes)
    python tools/psp/dr_skeleton.py --poses Jin          how far a one-bone chest is from DR over its moves

A new DR model is written in the TTT1 format (3DMK : a header with a scale in percent, then one row per bone
with the bone's offset from its parent) and played by the DR moveset already converted to the 18 TTT1 bones
(dr_convert.py). The sheet says what goes in the header and in the rows, and which TTT1 row every DR joint
belongs to. Everything is computed from the skeleton of the fighter's model (sub-file 3 of its container).

What the sheet rests on (measured) :
- The converted moveset gives each TTT1 row the world rotation of one DR joint : row = C x joint x Q, with
  C = diag(1, -1, -1) (DR : y up, facing +z ; TTT1 : y down, facing -z) and Q a constant per row. Nominally Q is
  the identity for every row but the feet (a quarter turn about z) : a TTT1 bone frame is its DR joint's frame,
  and the offset of a row is the rest position of its joint seen from its parent's joint, in that parent's frame.
- The frames a model is BUILT in are those of the moveset pack it will play (decision of 2026-11-20) : Q is the
  constant the conversion fitted for the fighter (calibration-<fighter>.json of the bench's base folder ; the
  chest's is 5 to 8 degrees off the identity, the others under 2). `rest_frames` is the one place that computes
  them : the sheet and the bench (modelbench/poses.py, Rig.rest_frames, shared/landmarks-<fighter>.json) both call
  it. A fighter whose moveset is not converted yet has no calibration : its sheet keeps the nominal Q and says so
  (`frames.source`) ; it is rebuilt when the calibration exists. The proportions (`nominal`, `lengths`, the
  tables) are always the nominal ones : they do not depend on a moveset.
- TTT1 has one chest bone and one head bone, both hung from the hips ; DR has hips, spine, chest, neck, head.
  The chest row turns about the hips (joint 1) with the chest joint's rotation (3) ; its children (shoulders,
  head) are placed from the rest pose, spine and neck straight.
- The header's percentage multiplies the root translation of every animation frame (fighter_parts_init,
  0x80035B28 of Tekken 3 : scale << 12 / 100). It is DR's skeleton scale rounded to a whole percent ; what
  the rounding leaves is `root_gain`, a factor the moveset's root must carry (1 for every fighter but one).

Output, in DR_MODELS\skeletons : <fighter>.json, the sheet of
costume 0, and <fighter>-c<n>.json for a costume whose 18 bones differ ; a table with every fighter on a line ;
the acceptance checks ; each sheet against Namco's own TTT1 model of the fighter (three Markdown files).

Run with a Python that has numpy.
"""
from __future__ import annotations

import argparse, json, math, os, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE / 'study'), str(HERE)]

# the setup's work folder (tools/psp/dr_model_install.py Chain), unless DR_MODELS names another
DATA = Path(os.environ.get('DR_MODELS') or Path(__file__).resolve().parents[2] / 'workspace/ttt1-import/dr-models/dr-models')
OUT = DATA / 'skeletons'
STUDY_CACHE = Path(os.environ.get('DR_STUDY') or ROOT / 'workspace/ttt1-import/dr-models/dr-study') / 'out' / 'cache'

C_BASIS = np.diag([1.0, -1.0, -1.0])                 # DR world -> TTT1 world
FOOT = np.array([[0.0, -1, 0], [1, 0, 0], [0, 0, 1]])   # Q of the foot rows (DR foot frame -> TTT1 foot frame)
ROOT_JOINT = 1                                       # the hips : the animation's root position is theirs

# The 18 animated bones : TTT1 row, name, parent row, parent part (word 6 of the row, Namco's numbering),
# DR joint whose rotation the row takes, DR joint whose rest position is the row's pivot. The knees are the
# twins 29 and 30 : the game puts the shins (joints 16 and 19) where the twins are, not where the file binds them
# (7,6 mm beside on one fighter), then the ankle at its own translation from the shin (checked on the stance, check_guard).
# Sides : rows 7-9 and 13-16 are the fighter's right (z < 0 in TTT1, joints 15-17 and 7-10 of DR).
BONES = (
    (0, 'root', None, -1, 1, 1),
    (1, 'chest', 0, 0, 3, 1),
    (4, 'pelvis', 0, 0, 4, 1),
    (7, 'thigh R', 4, 2, 15, 15), (8, 'shin R', 7, 3, 16, 29), (9, 'foot R', 8, 4, 17, 17),
    (10, 'thigh L', 4, 2, 18, 18), (11, 'shin L', 10, 6, 19, 30), (12, 'foot L', 11, 7, 20, 20),
    (13, 'shoulder R', 1, 1, 7, 7), (14, 'arm R', 13, 9, 8, 8), (15, 'forearm R', 14, 10, 9, 9), (16, 'hand R', 15, 11, 10, 10),
    (17, 'shoulder L', 1, 1, 11, 11), (18, 'arm L', 17, 13, 12, 12), (19, 'forearm L', 18, 14, 13, 13), (20, 'hand L', 19, 15, 14, 14),
    (21, 'head', 1, 1, 6, 6),
)
ROWS = [b[0] for b in BONES]
NAME = {b[0]: b[1] for b in BONES}
PARENT = {b[0]: b[2] for b in BONES}
JOINT = {b[0]: b[4] for b in BONES}
PIVOT = {b[0]: b[5] for b in BONES}
Q = {r: (FOOT if r in (9, 12) else np.eye(3)) for r in ROWS}                 # the nominal Q
PS1_ROW = {0: 0, 1: 1, 4: 3, **{r: r - 2 for r in range(7, 22)}}             # TTT1 row -> row of the engine's 27-row format
TTT1_ROW = {v: k for k, v in PS1_ROW.items()}
SAME_ROWS = {2: 1, 3: 1, 5: 4, 6: 4, 22: 21, 23: 21}     # second meshes : the offset of the row that owns the bone
FRENCH = {'root': 'root', 'chest': 'chest', 'pelvis': 'pelvis', 'thigh': 'thigh', 'shin': 'shin', 'foot': 'foot',
          'shoulder': 'shoulder', 'arm': 'arm', 'forearm': 'forearm', 'hand': 'hand', 'head': 'head'}
# Lengths the two model studies name (T5) : sheet row, component
LENGTHS = (('hip_drop', 7, 0), ('hip_half_width', 7, 2), ('thigh', 8, 0), ('shin', 9, 0), ('shoulder_height', 13, 0),
           ('shoulder_half_width', 13, 2), ('clavicle', 14, 0), ('arm', 15, 0), ('forearm', 16, 0), ('head_height', 21, 0))
SCOPE = ('man', 'heavy man', 'woman', 'creature')    # humanoids ; animals and robots get a sheet, unchecked


def key(name: str) -> str:
    return ''.join(ch for ch in name.lower() if ch.isalnum())


def fr(name: str) -> str:
    w = name.split()
    return FRENCH[w[0]] + ({'R': ' R', 'L': ' L'}[w[1]] if len(w) > 1 else '')


def piece_rows():
    """{DR joint: (TTT1 row, piece name)} for the 111 common joints, and {helper joint: second row}, from
    tools/psp/characters/common.json (the table the v2 chain was built and checked on)."""
    c = json.loads((HERE / 'characters' / 'common.json').read_text(encoding='utf-8'))
    row = {}; first = {}
    for name, p in c['pieces'].items():
        first[name] = p['rows'][0]
        for j in p['bones']: row[j] = (p['rows'][0], name)
    second = {}
    for j, (a, b) in c['helpers'].items():
        j = int(j); mine = row[j][1]
        second[j] = first[b if mine == a else a]
    return row, second


def referent(name: str):
    """The fighter's build referent, chosen on the sheets (design choice, 2026-11-20): the TTT1 costume that shows
    Namco's rules on a body of the same build, its own TTT1 version when it has one; in its folder,
    dr/<key>/model/referent.json ({"ttt1": costume name, "variant": n, "also": [...], "out_of_range": bool}). The
    body keeps DR's bone lengths, its bulk brought back to the TTT1 equivalent (build_target). None: not chosen."""
    f = HERE.parents[1] / 'dr' / key(name) / 'model' / 'referent.json'
    if f.is_file():
        return dict(json.loads(f.read_text(encoding='utf-8')), source='chosen')
    return None


def build_target(name: str):
    """The girths the body step aims at for a fighter with no TTT1 version : DR's girth divided by how much the fighters both
    games have changed from TTT1 to DR in its family (study/physique.py equivalents ; design choice of 2026-11-20 :
    the bulk goes back to TTT1's, the bones stay DR's). None when the fighter has a TTT1 version or the table is not
    there."""
    f = DATA / 'physique' / 'equivalents.json'
    if not f.exists(): return None
    e = next((x for x in json.loads(f.read_text(encoding='utf-8'))['fighters'] if x['name'] == name), None)
    return dict(as_family=e['as_family'], girths=e['girths']) if e and 'girths' in e else None


def role(j: int) -> str:
    if j >= 111: return 'own'
    if j in set(JOINT.values()) | {0, 1, 2, 5, 21, 22, 29, 30}: return 'bone'
    if 55 <= j <= 84: return 'finger'
    if 85 <= j <= 110: return 'face'
    return 'helper'


def fighters():
    """Costume 0 of every fighter, in the ISO's order."""
    import corpus as C
    seen = {}
    for c in C.costumes():
        if c['name'] != 'Mannequin': seen.setdefault(c['name'], []).append(c)
    return seen


def so3(M):
    """Nearest rotation (the same projection as dr_convert.so3)."""
    U, _, Vt = np.linalg.svd(M)
    return U @ np.diag([1, 1, np.sign(np.linalg.det(U @ Vt))]) @ Vt


def calibration(name):
    """The constants the moveset conversion fitted for a fighter (shared/calibration-<fighter>.json, the file its
    pack was built with) : dict(file, Q={TTT1 row: 3 x 3}, same_joints, frames), or None when the fighter has none."""
    f = DATA / 'shared' / f'calibration-{key(name)}.json'
    if not f.exists(): return None
    cal = json.loads(f.read_text(encoding='utf-8'))
    rj = {TTT1_ROW[int(r)]: j for r, j in cal['row_joint'].items()}
    return dict(file=f.name, Q={TTT1_ROW[int(r)]: so3(np.array(q, float)) for r, q in cal['Q'].items()},
                same_joints=all(rj[r] == JOINT[r] for r in ROWS), frames=cal.get('frames'))


def rest_frames(sk, Qrow=None):
    """The frames a model of this skeleton is built in : {TTT1 row: dict(R, origin, pivot, offset)}, in DR's world
    (millimetres, y up), for the row constants Qrow (default : the nominal Q).
      R       rest rotation of the row : its joint's rest rotation times Q ;
      origin  the point a vertex of the row is counted from : the bind position of the row's joint, the hips for
              the chest row (it turns about the root, as in every TTT1 model). A vertex v of DR's rest pose goes
              into the row by R^T (v - origin) ;
      pivot   where the row's bone sits : the joint's rest position, except the shins, which the game puts on
              the knee twins (29 / 30), and the feet, which follow at their own translation from the shin ;
      offset  the bone offset the file stores : the pivot seen from the parent's pivot, in the parent's frame.
    The world basis C of the conversion cancels out of the vertices and of the offsets ; the bench multiplies R,
    origin and pivot by it (modelbench/poses.py)."""
    Qrow = Qrow or Q
    B = np.array(sk.B); p = lambda j: B[j][:3, 3]
    F = {}
    for r in ROWS:
        pr = PARENT[r]; j = JOINT[r]
        R = so3(B[j][:3, :3] @ Qrow[r])
        if pr is None or (PIVOT[r] == PIVOT[pr] and r != 0):          # root ; chest and pelvis turn about the hips
            pivot = p(ROOT_JOINT).copy()
        elif r in (9, 12):                                            # the ankle : its own translation from the shin
            pivot = F[pr]['pivot'] + B[JOINT[pr]][:3, :3] @ np.array(sk.T[j], float)
        else:
            pivot = p(PIVOT[r]).copy()
        origin = p(ROOT_JOINT).copy() if r == 1 else p(j).copy()
        off = np.zeros(3) if pr is None else F[pr]['R'].T @ (pivot - F[pr]['pivot'])
        F[r] = dict(R=R, origin=origin, pivot=pivot, offset=off)
    return F


def offsets(sk, Qrow=None):
    """{row: exact offset (3 floats)} : rest position of the row's pivot seen from its parent's pivot, in the parent
    row's frame (the parent joint's rest rotation, times the parent's Q)."""
    return {r: f['offset'] for r, f in rest_frames(sk, Qrow).items()}


def sheet(name, costumes):
    """The skeleton sheet of a fighter (dict) from its costume 0 ; the other costumes are checked against it."""
    import corpus as C
    c = costumes[0]; M = C.Model(c); sk = M.skel; m = M.mesh(2)
    suffix = f"-c{c['costume']}" if c['costume'] else ''
    B = np.array(sk.B); p = lambda j: B[j][:3, 3]
    cal = calibration(name)
    Qrow = cal['Q'] if cal else Q
    F = rest_frames(sk, Qrow); ex = {r: f['offset'] for r, f in F.items()}
    nominal = offsets(sk)                                              # the proportions : nominal Q, whatever the moveset
    pct = int(round(sk.scale * 100))
    bones = []
    for r, nm, pr, part, j, pv in BONES:
        o = ex[r]; oi = [int(round(x)) for x in o]
        dr = float(np.linalg.norm(sk.T[j] if r in (9, 12) else p(pv) - p(PIVOT[pr]))) if pr is not None else 0.0
        bones.append(dict(row=r, ps1_row=PS1_ROW[r], name=nm, parent_row=pr, parent_part=part, joint=j, pivot_joint=pv,
                          offset=oi, exact=[round(float(x), 3) for x in o], dr_length=round(dr, 3),
                          length=round(float(np.linalg.norm(oi)), 3),
                          nominal=[int(round(x)) for x in nominal[r]],
                          frame=np.round(Qrow[r], 6).tolist(), calibration_deg=round(angle(Q[r].T @ Qrow[r]), 3),
                          rest_rotation=np.round(F[r]['R'], 6).tolist(), rest_origin=np.round(F[r]['origin'], 3).tolist(),
                          rest_pivot=np.round(F[r]['pivot'], 3).tolist()))
    # every joint of the model -> its row
    row_of, second = piece_rows()
    used = np.zeros(sk.n, int); dom = np.zeros(sk.n, int)
    live = np.unique(m.T[m.live])
    for v in live:
        for j, w in zip(m.J[v], m.W[v]):
            if w > 0: used[j] += 1
        if m.dom[v] >= 0: dom[m.dom[v]] += 1
    joints = []; orphans = []
    for j in range(sk.n):
        a = C.anchor(j, sk.par)
        e = dict(joint=j, parent=int(sk.par[j]), role=role(j), vertices=int(used[j]), dominant=int(dom[j]))
        if a in row_of:
            e['row'] = row_of[a][0]; e['piece'] = row_of[a][1]
            if j in second and (e['role'] == 'helper' or j == 2): e['second_row'] = second[j]   # spine, elbows, knees
            if j >= 111: e['anchor'] = a
        elif used[j]: orphans.append(j)
        joints.append(e)
    # the other costumes : same common skeleton ?
    others = []
    for oc in costumes[1:]:
        try:
            s2 = C.Model(oc).skel; e2 = offsets(s2, Qrow)
            diff = {r: [int(round(x)) for x in e2[r]] for r in ROWS if [int(round(x)) for x in e2[r]] != [int(round(x)) for x in ex[r]]}
            others.append(dict(costume=oc['costume'], joints=s2.n, own=max(0, s2.n - 111), scale=round(float(s2.scale), 4),
                               bones_gap=round(max(float(np.abs(e2[r] - ex[r]).max()) for r in ROWS), 3), rows_changed=diff))
        except Exception as e:                                         # a costume that does not read
            others.append(dict(costume=oc['costume'], error=f'{type(e).__name__}: {e}'))
    ln = {k: abs(next(b for b in bones if b['row'] == r)['nominal'][i]) for k, r, i in LENGTHS}
    return dict(
        name=name, key=key(name) + suffix, family=c['family'], in_scope=c['family'] in SCOPE, costume=c['costume'], group=c['group'],
        header=dict(rows=30, scale_percent=pct, dr_scale=round(float(sk.scale), 4),
                    root_gain=round(float(sk.scale) * 100 / pct, 5)),
        frames=dict(source=cal['file'] if cal else 'nominal', calibrated=bool(cal),
                    note=('the frames of the moveset pack the fighter plays (conversion constants, chest included)' if cal else
                          'no calibration yet : nominal frames, to rebuild once the fighter has a converted moveset'),
                    vertex='rest_rotation^T (v - rest_origin), v in DR rest pose (mm) ; offset = rest_pivot seen from the parent pivot'),
        referent=referent(name), build_target=build_target(name),
        root=dict(joint=ROOT_JOINT, rest_height=round(float(p(ROOT_JOINT)[1]), 2),
                  pelvis_gap=round(float(np.linalg.norm(p(4) - p(1))), 3)),
        basis=C_BASIS.astype(int).tolist(), same_rows={str(k): v for k, v in SAME_ROWS.items()},
        bones=bones, lengths=ln, joints=joints, joints_total=sk.n, own_joints=sk.n - 111,
        orphans=orphans, costumes=others)


# ---------------------------------------------------------------- checks

def check_lengths(S, tol=0.01):
    """Every bone of the sheet within `tol` of DR's ; returns (worst relative gap, its row)."""
    worst = (0.0, None)
    for b in S['bones']:
        if b['dr_length'] < 1e-6: continue
        g = abs(b['length'] - b['dr_length']) / b['dr_length']
        if g > worst[0]: worst = (g, b['row'])
    return dict(worst=round(worst[0], 5), row=worst[1], ok=worst[0] <= tol)


def kabsch(A, B):
    """Rotation R minimising sum |R a - b|^2 over the rows of A and B."""
    U, _, Vt = np.linalg.svd(B.T @ A)
    return U @ np.diag([1, 1, np.sign(np.linalg.det(U @ Vt))]) @ Vt


def chest_fit(S, Wd):
    """The one chest rotation (TTT1 world) that best carries the sheet's shoulders and head, hung from the hips,
    onto DR's : rigid fit of the three offsets on the three joints. DR bends between hips, spine, chest and neck ;
    the chest joint's own rotation leaves the shoulders where a straight spine would put them."""
    ofs = {b['row']: np.array(b['offset'], float) for b in S['bones']}
    hips = Wd[ROOT_JOINT][:3, 3]
    A = np.array([ofs[r] for r in (13, 17, 21)]); B = np.array([C_BASIS @ (Wd[PIVOT[r]][:3, 3] - hips) for r in (13, 17, 21)])
    return kabsch(A, B)


def sheet_q(S):
    """{row: Q} of a sheet (its `frame` entries)."""
    return {b['row']: np.array(b['frame'], float) for b in S['bones']}


def ttt1_pose(S, Wd, chest='joint'):
    """TTT1 skeleton of the sheet under DR world matrices Wd (joint -> 4 x 4) : {row: (R, T)} in TTT1's world,
    as the engine builds it (T = parent's T + parent's R x offset). chest : 'joint' = the chest joint's rotation,
    'fit' = chest_fit."""
    Qs = sheet_q(S)
    R = {r: C_BASIS @ Wd[JOINT[r]][:3, :3] @ Qs[r] for r in ROWS}
    if chest == 'fit': R[1] = chest_fit(S, Wd)
    ofs = {b['row']: np.array(b['offset'], float) for b in S['bones']}
    T = {0: C_BASIS @ Wd[ROOT_JOINT][:3, 3]}
    for r in ROWS[1:]:
        T[r] = T[PARENT[r]] + R[PARENT[r]] @ ofs[r]
    return {r: (R[r], T[r]) for r in ROWS}


def angle(R):
    return math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(R) - 1) / 2))))


def guard_matrices(M):
    """Skin matrices of the Practice stance (dr_stance), cached ; None when the simulation fails."""
    cache = DATA / 'cache'; cache.mkdir(parents=True, exist_ok=True)
    name = f"stance-{M.c['key'].replace(' ', '_')}.npy"
    for f in (cache / name, STUDY_CACHE / name):
        if f.exists():
            a = np.load(f); return a if a.size else None
    S = None
    for n in (40, 12, 2):
        try: S = M.guard(n); break
        except BaseException: S = None
    np.save(cache / name, S if S is not None else np.zeros(0))
    return S


def check_guard(S, M):
    """The sheet's skeleton under the stance's rotations, against DR's own joints : gap of each row's pivot (mm),
    height gap of the ankles, and how far a rigid foot (TTT1 has no toe bone) sinks under DR's sole."""
    G = guard_matrices(M)
    if G is None: return dict(error='stance not simulated')
    sk = M.skel; B = np.array(sk.B); Wd = np.einsum('nij,njk->nik', G, B)
    gaps = {}; W = None
    for mode in ('joint', 'fit'):
        W = ttt1_pose(S, Wd, mode); g = {}
        for r in ROWS:
            if r in (1, 4): continue                               # they turn about the hips : no pivot of their own
            g[r] = round(float(np.linalg.norm(W[r][1] - C_BASIS @ Wd[JOINT[r]][:3, 3])), 2)   # shins : joints 16, 19
        gaps[mode] = g
    tilt = round(angle(W[1][0].T @ (C_BASIS @ Wd[3][:3, :3] @ sheet_q(S)[1])), 1)   # fitted chest against the chest joint
    ankle = {r: round(float(-(W[r][1][1]) - Wd[JOINT[r]][1, 3]), 2) for r in (9, 12)}   # TTT1 y is down
    # soles : the foot's vertices skinned by DR, and carried rigidly by the ankle
    m = M.mesh(2); V = m.posed(G); Vh = np.concatenate([m.V, np.ones((len(m.V), 1))], 1)
    floor = float(V[np.unique(m.T[m.live])][:, 1].min()); sole = {}
    for r, js in ((9, (17, 21)), (12, (20, 22))):
        sel = np.isin(m.dom, js)
        if not sel.any(): continue
        rigid = (Vh[sel] @ G[JOINT[r]].T)[:, :3]
        sole[r] = dict(dr=round(float(V[sel][:, 1].min() - floor), 1), rigid=round(float(rigid[:, 1].min() - floor), 1))
    legs = max(abs(v) for v in ankle.values())
    up = (13, 14, 15, 16, 17, 18, 19, 20, 21)
    return dict(pivot_gap=gaps, ankle_height_gap=ankle, sole=sole, floor=round(floor, 1), ok=legs <= 5.0,
                legs_worst=max(gaps['joint'][r] for r in (7, 8, 9, 10, 11, 12)),
                upper_joint=max(gaps['joint'][r] for r in up), upper_fit=max(gaps['fit'][r] for r in up),
                shoulders_joint=max(gaps['joint'][13], gaps['joint'][17]), shoulders_fit=max(gaps['fit'][13], gaps['fit'][17]),
                head_joint=gaps['joint'][21], head_fit=gaps['fit'][21], fit_tilt_deg=tilt)


def check_frames(S):
    """The sheet's frames against the file the bench writes for the fighter (shared/landmarks-<fighter>.json, by
    modelbench/poses.py frames) : both come from rest_frames, so the gaps are the files' rounding. None when the
    bench has no file for the fighter."""
    f = DATA / 'shared' / f"landmarks-{key(S['name'])}.json"
    if not f.exists() or S['costume']: return None
    R = json.loads(f.read_text(encoding='utf-8')); Cb = np.array(R['C']); g = dict(rotation=0.0, origin=0.0, offset=0.0)
    for b in S['bones']:
        w = R['rows'][str(b['ps1_row'])]
        g['rotation'] = max(g['rotation'], float(np.abs(Cb @ np.array(b['rest_rotation']) - np.array(w['rotation'])).max()))
        g['origin'] = max(g['origin'], float(np.abs(Cb @ np.array(b['rest_origin']) - np.array(w['position'])).max()))
        g['offset'] = max(g['offset'], float(np.abs(np.array(b['exact']) - np.array(w['offset'])).max()))
    same = R.get('calibration') == S['frames']['source']
    return dict(file=f.name, same_calibration=same, **{k: round(v, 6) for k, v in g.items()},
                ok=same and g['rotation'] < 1e-4 and g['origin'] < 0.01 and g['offset'] < 0.01)


def check_calibration(S):
    """The moveset conversion's fitted row rotations (calibration-<fighter>.json of the bench's base folder)
    against the sheet's : same joint per row, and the angle between its Q and the sheet's, in degrees."""
    out = {}
    for f in sorted((DATA / 'shared').glob('calibration-*.json')):
        cal = json.loads(f.read_text())
        ps1 = {0: 0, 1: 1, 3: 4, **{k: k + 2 for k in range(5, 20)}}      # PS1 anim row -> TTT1 row
        rj = {ps1[int(r)]: j for r, j in cal['row_joint'].items()}
        same = all(rj[r] == JOINT[r] for r in ROWS)
        ang = {}
        for r, q in cal['Q'].items():
            D = np.array(q).T @ Q[ps1[int(r)]]
            ang[ps1[int(r)]] = round(math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(D) - 1) / 2)))), 2)
        Cg = math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(np.array(cal['C']).T @ C_BASIS) - 1) / 2))))
        out[f.stem.split('-', 1)[1]] = dict(same_joints=same, basis_deg=round(Cg, 2), chest_deg=ang[1],
                                            others_max_deg=max(v for r, v in ang.items() if r != 1), frames=cal.get('frames'))
    return out


# ---------------------------------------------------------------- one chest bone against DR's spine

def poses(name, step=7, per_move=4):
    """Shoulder and head positions of the sheet's skeleton over a sample of the fighter's moves, played with the
    converted rotations, against DR's own joints. Three ways to turn the one chest bone :
      joint  : the chest joint's rotation (what Q = identity gives) ;
      fitted : that rotation times the constant the calibration fitted on the moves TTT1 and DR share ;
      chord  : the chest joint's rotation swung so that the hips-to-head line falls on DR's ;
      fit    : the rigid fit of the sheet's shoulders and head on DR's (chest_fit).
    Median and 90th percentile of the gap in millimetres."""
    import corpus as C, dr_convert as DC
    ch = DC.DRChar(name); sk = C.Model(f'{name} c0').skel; S = sheet(name, [next(c for c in C.costumes() if c['key'] == f'{name} c0')])
    ofs = offsets(sk)                                                  # nominal : each mode below applies its own chest rotation
    S = dict(S, bones=[dict(b, offset=[float(x) for x in ofs[b['row']]], frame=Q[b['row']].tolist()) for b in S['bones']])
    cal = DATA / 'shared' / f'calibration-{key(name)}.json'
    Qc = np.array(json.loads(cal.read_text())['Q']['1']) if cal.exists() else None
    neck_rest = ofs[21] / np.linalg.norm(ofs[21])                     # hips -> head, straight, in the chest frame
    frames = []
    for mi in range(0, 2000, step):
        try: anim, root_yaw = ch.move(mi); n = ch.frames(anim)
        except Exception: break
        if not 0 < n <= 600: continue
        for f in range(0, n, max(1, n // per_move)):
            try: frames.append(ch.world(anim, f, root_yaw)[0])
            except Exception: break
    def swing(a, b):
        v = np.cross(a, b); s = np.linalg.norm(v); c = float(a @ b)
        if s < 1e-9: return np.eye(3)
        k = v / s; K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]]); t = math.atan2(s, c)
        return np.eye(3) + math.sin(t) * K + (1 - math.cos(t)) * K @ K
    res = {}
    for mode in ('joint', 'fitted', 'chord', 'fit'):
        if mode == 'fitted' and Qc is None: continue
        E = {13: [], 17: [], 21: []}; tilt = []
        for W in frames:
            R3 = W[3][:3, :3]; hips = W[1][:3, 3]
            if mode == 'fitted': R = R3 @ Qc
            elif mode == 'chord':
                d = W[6][:3, 3] - hips; d /= np.linalg.norm(d)
                Sw = swing(R3 @ neck_rest, d); R = Sw @ R3
                tilt.append(math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(Sw) - 1) / 2)))))
            elif mode == 'fit':
                R = C_BASIS @ chest_fit(S, W); tilt.append(angle(R.T @ R3))
            else: R = R3
            for r in E: E[r].append(float(np.linalg.norm(hips + R @ ofs[r] - W[PIVOT[r]][:3, 3])))
        res[mode] = {NAME[r]: [round(float(np.median(v)), 1), round(float(np.percentile(v, 90)), 1)] for r, v in E.items()}
        if tilt: res[mode]['swing_deg'] = [round(float(np.median(tilt)), 1), round(float(np.percentile(tilt, 90)), 1)]
    bend = [math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(W[2][:3, :3].T @ W[3][:3, :3] @ (np.array(sk.B[2])[:3, :3].T @ np.array(sk.B[3])[:3, :3]).T) - 1) / 2))))
            for W in frames]
    res['frames'] = len(frames); res['spine_to_chest_deg'] = [round(float(np.median(bend)), 1), round(float(np.percentile(bend, 90)), 1)]
    return res


# ---------------------------------------------------------------- against Namco's own TTT1 sheets

TWIN = {'Wang': 'WAN', 'Roger Jr.': 'ROGER', 'Jack-5': 'GUN JACK'}      # DR names whose TTT1 name is another word


def ttt1_corpus():
    """The TTT1 study's corpus module (tools/ttt1/study/corpus.py ; it is also called `corpus`, so it is loaded
    under another name). Reads the study's extraction of tektagt.zip (TTT1_STUDY)."""
    import importlib.util
    if 'ttt1_corpus' not in sys.modules:
        spec = importlib.util.spec_from_file_location('ttt1_corpus', ROOT / 'tools/ttt1/study/corpus.py')
        m = importlib.util.module_from_spec(spec); sys.modules['ttt1_corpus'] = m; spec.loader.exec_module(m)
    return sys.modules['ttt1_corpus']


def namco_rows():
    """{TTT1 name: [(variant, scale %, {row: (offset, parent part)})]} read from the 3DMK files."""
    T = ttt1_corpus(); out = {}
    for c in T.costumes():
        M = T.Model(c)
        out.setdefault(c['name'], []).append((c['variant'], M.scale, {r: (list(M.rows[r][3:6]), M.rows[r][6]) for r in ROWS}))
    return out


def twins(sheets):
    """Each sheet against the first costume of the fighter's TTT1 version : the layout must be the same (parents,
    side of each limb, bones along x) ; the lengths differ by what the fighter changed between the two games."""
    N = namco_rows()
    # 1. the layout, on every TTT1 model : parents as in BONES, limbs along x, right side at z < 0
    bad = []
    for name, cs in N.items():
        for v, sc, rows in cs:
            for r, nm, pr, part, j, pv in BONES:
                o, par = rows[r]
                if r and par != part: bad.append(f'{name} v{v} row {r} : parent {par}, expected {part}')
                if r in (8, 9, 11, 12, 14, 15, 16, 18, 19, 20, 21) and (o[1] or o[2]): bad.append(f'{name} v{v} row {r} : offset {o} off the x axis')
                if r in (7, 13) and o[2] >= 0 or r in (10, 17) and o[2] <= 0: bad.append(f'{name} v{v} row {r} : side {o}')
    cols = (('hip', 7, 0), ('half hip width', 7, 2), ('thigh', 8, 0), ('shin', 9, 0), ('shoulder (top)', 13, 0), ('shoulder (side)', 13, 2),
            ('clavicle', 14, 0), ('arm', 15, 0), ('forearm', 16, 0), ('head', 21, 0))
    L = ['| fighter | family | scale DR / TTT1 | ' + ' | '.join(c[0] for c in cols) + ' | max gap | mean gap (shin excluded) |',
         '|---|---|---:|' + '---:|' * (len(cols) + 2)]
    out = []
    for S in sheets:
        tw = TWIN.get(S['name'], S['name'].upper())
        if tw not in N: continue
        v, sc, rows = N[tw][0]
        mine = {b['row']: b['nominal'] for b in S['bones']}
        cells = []; gaps = []
        for nm, r, i in cols:
            a, b = abs(mine[r][i]), abs(rows[r][0][i]); gaps.append((a - b, nm))
            cells.append(f'{a} / {b} ({a - b:+d})')
        worst = max(gaps, key=lambda g: abs(g[0])); mean = sum(abs(g) for g, nm in gaps if nm != 'shin') / (len(gaps) - 1)
        signs = all((mine[r][2] > 0) == (rows[r][0][2] > 0) for r in (7, 10, 13, 17))
        out.append(dict(name=S['name'], twin=tw, scale=(S['header']['scale_percent'], sc), gaps={nm: g for g, nm in gaps}, same_sides=signs))
        if S.get('referent') is None: S['referent'] = dict(ttt1=tw, variant=v, source='twin')
        L.append(f"| {S['name']} | {S['family']} | {S['header']['scale_percent']} / {sc} | " + ' | '.join(cells) + f" | {worst[0]:+d} ({worst[1]}) | {mean:.0f} |")
    return '\n'.join(L), out, bad


# ---------------------------------------------------------------- output

def ref_label(r):
    if not r: return '—'
    also = ''.join(f" ; {a['ttt1'].title()} v{a['variant']}" for a in r.get('also', []))
    main = f"{r['ttt1'].title()} v{r['variant']}" if r.get('ttt1') else 'none'
    return main + (' (twin)' if r.get('source') == 'twin' else ' (chosen)') + (', out of range' if r.get('out_of_range') else '') + also


def table(sheets):
    L = ['| fighter | family | DR scale | header % | root gain | hip (down, side) | thigh | shin | shoulder (up, side) | clavicle | arm | forearm | head | bones | own bones | TTT1 referent |',
         '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|']
    for S in sheets:
        o = {b['row']: b['nominal'] for b in S['bones']}; h = S['header']
        L.append(f"| {S['name']} | {S['family']} | {h['dr_scale']:g} | {h['scale_percent']} | {h['root_gain']:g} | {o[7][0]}, {abs(o[7][2])} | {o[8][0]} | {o[9][0]} | "
                 f"{o[13][0]}, {abs(o[13][2])} | {o[14][0]} | {o[15][0]} | {o[16][0]} | {o[21][0]} | {S['joints_total']} | {S['own_joints']} | {ref_label(S.get('referent'))} |")
    return '\n'.join(L)


def control(sheets):
    L = ['| fighter | lengths: worst gap | guard, legs: worst pivot gap | guard, shoulders / head: chest = joint 3 | guard, shoulders / head: fitted chest (angle to joint 3) | ankles: height gap R / L | rigid sole minus DR sole R / L | bones drawn without a row | other costumes on the same 18 offsets (else: rows changed) |',
         '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for S in sheets:
        k = S['checks']; g = k.get('guard') or {}
        if 'pivot_gap' in g:
            a = g['ankle_height_gap']; so = g['sole']
            piv = f"{g['legs_worst']:.1f} | {g['shoulders_joint']:.0f} / {g['head_joint']:.0f} | {g['shoulders_fit']:.0f} / {g['head_fit']:.0f} ({g['fit_tilt_deg']:.0f}°)"; ank = f"{a[9]:+.1f} / {a[12]:+.1f}"
            sol = ' / '.join(f"{so[str(r) if str(r) in so else r]['rigid'] - so[str(r) if str(r) in so else r]['dr']:+.0f}" if (r in so or str(r) in so) else '—' for r in (9, 12))
        else: piv = '— | — | —'; ank = sol = '—'
        same = sum(1 for c in S['costumes'] if not c.get('rows_changed', {0: 0}))
        chg = '; '.join(f"c{c['costume']} : " + ', '.join(f"{fr(NAME[int(r)])} {o}" for r, o in c['rows_changed'].items())
                        for c in S['costumes'] if c.get('rows_changed'))
        L.append(f"| {S['name']}{'' if S['in_scope'] else ' (out of scope)'} | {100 * k['lengths']['worst']:.2f} % ({fr(NAME[k['lengths']['row']])}) | {piv} | {ank} | {sol} | "
                 f"{len(S['orphans'])} | {same} of {len(S['costumes'])}{' (' + chg + ')' if chg else ''} |")
    return '\n'.join(L)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('names', nargs='*'); ap.add_argument('--no-guard', action='store_true')
    ap.add_argument('--poses', action='store_true', help='one chest bone against DR over the moves of the named fighters')
    a = ap.parse_args()
    import corpus as C
    OUT.mkdir(parents=True, exist_ok=True)
    if a.poses:
        out = {}
        for n in a.names or ['Jin']:
            out[n] = poses(n); print(n, json.dumps(out[n]))
            (OUT / f'poses-{key(n)}.json').write_text(json.dumps(out[n], indent=1))
        return
    F = fighters(); sheets = []
    for name, cs in F.items():
        if a.names and name not in a.names: continue
        S = sheet(name, cs)
        S['checks'] = dict(lengths=check_lengths(S), frames=check_frames(S))
        if S['checks']['frames'] and not S['checks']['frames']['ok']:
            print(f"WARNING {name} : the sheet and {S['checks']['frames']['file']} disagree {S['checks']['frames']} "
                  f"(python tools/psp/modelbench/poses.py frames \"{name}\")", file=sys.stderr)
        if not a.no_guard: S['checks']['guard'] = check_guard(S, C.Model(cs[0]))
        (OUT / f"{S['key']}.json").write_text(json.dumps(S, indent=1), encoding='utf-8')
        for oc in S['costumes']:                                   # a costume with other bones : its own sheet
            if not oc.get('rows_changed'): continue
            c2 = next(c for c in cs if c['costume'] == oc['costume']); S2 = sheet(name, [c2])
            S2['checks'] = dict(lengths=check_lengths(S2))
            if not a.no_guard: S2['checks']['guard'] = check_guard(S2, C.Model(c2))
            (OUT / f"{S2['key']}.json").write_text(json.dumps(S2, indent=1), encoding='utf-8')
        g = S['checks'].get('guard', {})
        print(f"{name:11} {S['header']['scale_percent']:4d} %  frames {S['frames']['source']:26} lengths {100 * S['checks']['lengths']['worst']:.2f} %  "
              f"guard legs {g.get('legs_worst', '-')} upper {g.get('upper_joint', '-')} fit {g.get('upper_fit', '-')}  ankles {g.get('ankle_height_gap', '-')}  orphans {len(S['orphans'])}", flush=True)
        sheets.append(S)
    if not a.names:
        md, tw, bad = twins(sheets)                                 # also names the twin as referent
        for S in sheets: (OUT / f"{S['key']}.json").write_text(json.dumps(S, indent=1), encoding='utf-8')
        (OUT / 'table.md').write_text(table(sheets) + '\n', encoding='utf-8')
        (OUT / 'check.md').write_text(control(sheets) + '\n', encoding='utf-8')
        (OUT / 'twins.md').write_text(md + '\n', encoding='utf-8')
        (OUT / 'twins.json').write_text(json.dumps(dict(twins=tw, layout_faults=bad), indent=1, ensure_ascii=False), encoding='utf-8')
        print(f'twins : {len(tw)} fighters against their TTT1 sheet ; layout faults over the TTT1 models : {len(bad)}')
        for b in bad[:20]: print('  ', b)
        cal = check_calibration(sheets[0])
        (OUT / 'calibration.json').write_text(json.dumps(cal, indent=1))
        print('calibrations', json.dumps(cal))
    print(OUT)


if __name__ == '__main__':
    main()
