#!/usr/bin/env python3
r"""The grid of a face mask of TTT1, read from the arcade ROM, for the head builder of a DR fighter.

    python tools/psp/dr_body/mask_donor.py <slot> [--out <file>]

Namco builds every face of TTT1 as a mask: the polygons of the head that read the face image (half a face, read in
mirror). The head builder (body.mask) lays the grid of one of those masks on DR's face: same polygons, same
neighbours, each vertex carried by computed landmarks and brought onto DR's skin. This tool writes that grid, in a
process of its own (the TTT1 study and the DR study both have a module named corpus).

Written to DR_MODELS\donors\mask-<slot>.json (nothing of Namco's goes into the repository; the file is rebuilt
from the player's ROM): vertices in the head's frame (x forward, y to the fighter's left, z up, origin at the head's
joint), polygons (vertex numbers as stored, flat or shaded, texel of the face image per corner), the size of the
image, and the landmarks: eyes and mouth computed by the TTT1 study when it has them, the tip of the nose (the
foremost vertex of the middle line), the chin (the lowest vertex of the front of the middle line).
"""
from __future__ import annotations

import argparse, json, os, sys, time
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'ttt1' / 'study'))
import corpus as C, sheets as S                                                # noqa: E402

# the setup's work folder (tools/psp/dr_model_install.py Chain), unless DR_MODELS names another
DATA = Path(os.environ.get('DR_MODELS') or Path(__file__).resolve().parents[3] / 'workspace/ttt1-import/dr-models/dr-models')


def donor(slot, eyes_from=None):
    c = S.by_slot(slot); f = C.face(slot)
    if not f: raise SystemExit(f'slot {slot}: no animated face')
    M = C.Model(c); polys, geo, W = M.geometry(); zone = S.head_zones(M, polys); R, T = W[21]; x0, y0 = f['shown']; fw, fh = f['size']
    mask = [p for p in polys if zone.get(id(p)) == 'face' and None not in p['P'] and p['row'] in (21, 22, 23)]
    loc = lambda q: np.round((np.array(q) - T) @ R, 2)
    V = []; idx = {}; P = []
    for p in mask:
        per = 2 if (p['mat'] >> 23) & 3 else 4; vs = []
        for q in p['P']:
            k = tuple(np.round(loc(q)).astype(int))
            if k not in idx: idx[k] = len(V); V.append(loc(q).tolist())
            vs.append(idx[k])
        uv = [[round((C.vram_xy(p['mat'], u)[0] - x0) * per, 2), round(C.vram_xy(p['mat'], u)[1] - y0, 2)] for u in p['uv']]
        P.append(dict(v=vs, flat=p['fam'] < 2, uv=uv))
    Va = np.array(V); mid = Va[np.abs(Va[:, 1]) <= 1.0]
    tip = mid[mid[:, 0].argmax()]; front = mid[mid[:, 0] > tip[0] - 45]; chin = front[front[:, 2].argmin()]
    E = None
    meas = C.OUT / 'measures.json'          # the TTT1 study's (TTT1_STUDY, tools/ttt1/study/measure.py)
    if meas.exists():
        for x in json.loads(meas.read_text(encoding='utf-8')):
            if x['slot'] in (slot, eyes_from) and x.get('eyes'): E = x['eyes']
    # the forehead: the polygons of the head that touch the top of the mask, above the eyes, in front, between the
    # mask's sides (rules F1 to F5 of the study). Vertices of its own list ; those of the mask's top edge are the same
    # points (body.mask finds them by their place).
    keys = set(idx); ez = E['eye_z'] if E else float(Va[:, 2].max()) - 43.0; half = float(np.abs(Va[:, 1]).max())
    FV = []; fidx = {}; FP = []
    for p in polys:
        if zone.get(id(p)) in (None, 'face') or None in p['P'] or p['row'] not in (21, 22, 23): continue
        K = [tuple(np.round(loc(q)).astype(int)) for q in p['P']]; m = np.mean(K, axis=0)
        if not (m[2] > ez + 15 and m[0] > 40 and abs(m[1]) < half): continue
        vs = []
        for q, k in zip(p['P'], K):
            if k not in fidx: fidx[k] = len(FV); FV.append(loc(q).tolist())
            vs.append(fidx[k])
        FP.append(dict(v=vs, flat=p['fam'] < 2, mat=int(p['mat'])))
    # only the group of polygons (one image) that shares vertices with the mask
    by = {}
    for p in FP: by.setdefault(p['mat'], []).append(p)
    best = max(by.values(), key=lambda ps: len({k for k in fidx if fidx[k] in {i for p in ps for i in p['v']}} & keys)) if by else []
    front = dict(vertices=FV, polygons=[dict(v=p['v'], flat=p['flat']) for p in best], triangles=sum(1 if len(p['v']) == 3 else 2 for p in best))
    # the side of the face: the other polygons of the head that read the forehead's image (cheek and jaw behind the
    # mask, the point of the temple, the ear), not those of the collar (rules T1 to T4 of the study)
    SV = []; sidx = {}; SP = []; mat0 = best[0]['mat'] if best else None; taken = {tuple(sorted(tuple(np.round(FV[i]).astype(int)) for i in p['v'])) for p in best}
    for p in polys:
        if p['mat'] != mat0 or zone.get(id(p)) in (None, 'face', 'col') or None in p['P'] or p['row'] not in (21, 22, 23): continue
        K = [tuple(np.round(loc(q)).astype(int)) for q in p['P']]
        if tuple(sorted(K)) in taken: continue
        vs = []
        for q, k in zip(p['P'], K):
            if k not in sidx: sidx[k] = len(SV); SV.append(loc(q).tolist())
            vs.append(sidx[k])
        SP.append(dict(v=vs, flat=p['fam'] < 2))
    side = dict(vertices=SV, polygons=SP, triangles=sum(1 if len(p['v']) == 3 else 2 for p in SP))
    out = dict(slot=slot, name=c['name'], variant=c['variant'], front=front, side=side, image=[int(fw * (2 if (mask[0]['mat'] >> 23) & 3 else 4)), int(fh)],
               vertices=V, polygons=P, triangles=sum(1 if len(p['v']) == 3 else 2 for p in P),
               landmarks=dict(nose_tip=tip.tolist(), chin=chin.tolist(), top=float(Va[:, 2].max()), bottom=float(Va[:, 2].min()),
                              eyes=None if not E else dict(z=E['eye_z'], x=E['eye_x'], spacing=E['spacing'], mouth_z=round(E['eye_z'] - E['eye_mouth'], 2),
                                                           image=E['centres'][0], mouth_line=E['mouth_v'])))
    return out


def write_shared(out, text, tries=20, wait=0.1):
    """The file written whole or not at all: two fighters on the same donor, built at the same time, write and read it.
    Windows refuses to replace a file another process holds open: when it already says the same, it is left as it is,
    else the replacement is tried again."""
    same = lambda: out.is_file() and out.read_text(encoding='utf-8') == text
    if same(): return
    aside = out.with_name(f'{out.name}.{os.getpid()}')
    try:
        aside.write_text(text, encoding='utf-8', newline='\n')
        for left in reversed(range(tries)):
            try: os.replace(aside, out); return
            except PermissionError:
                if same(): return
                if not left: raise
                time.sleep(wait)
    finally: aside.unlink(missing_ok=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('slot', type=int); ap.add_argument('--out'); ap.add_argument('--eyes-from', type=int, help='slot of the same face the TTT1 study computed the eyes on')
    a = ap.parse_args(argv)
    d = donor(a.slot, a.eyes_from); out = Path(a.out) if a.out else DATA / 'donors' / f'mask-{a.slot}.json'
    out.parent.mkdir(parents=True, exist_ok=True); write_shared(out, json.dumps(d, indent=1) + '\n')
    print(f"{d['name']} v{d['variant']} (slot {a.slot}): {len(d['polygons'])} polygons, {d['triangles']} triangles, {len(d['vertices'])} vertices, image {d['image']}, landmarks {d['landmarks']} -> {out}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
