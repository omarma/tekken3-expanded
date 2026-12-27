#!/usr/bin/env python3
r"""Body of a DR fighter built by TTT1's rules (the body step of the DR model chain), from the ISO only.

    python tools/psp/dr_body/build.py "<fighter> c<costume>"                 the whole body (no head, no hands)
    python tools/psp/dr_body/build.py "<fighter> c<costume>" --only limbs    arms and legs alone (the calibration)
    python tools/psp/dr_body/build.py "<fighter> c<costume>" --name <run>    another output folder

Inputs: the fighter's combat mesh in its rest pose (study/corpus.py), its skeleton sheet (dr_skeleton.py: frames
of its moveset pack, girths to reach), the common rules (rules.py) and the fighter's recipe
(dr/<fighter>/model/body[-c<costume>].json, optional). Nothing is edited by hand, so the same command at install time
gives the same bytes.

Output, in DR_MODELS\body\<run> (default <run>: <fighter>-c<costume>) :
    <run>-ttt1.3dm      the body as a TTT1 model file (30 rows)
    textures.tex        the flat-colour texture (one colour per piece) until the paint step
    <run>.3dm .tim .relocs    the same in the engine's format (tools/ttt1/model/convert.py) : what the bench takes
    body.json           rings, counts per row, wrist rings for the hand tool, checks

Run with a Python that has numpy and Pillow (its sheets also need scipy).
"""
from __future__ import annotations

import argparse, hashlib, json, re, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rules as RU, shape as SP, body as BO, write as WR
import dr_skeleton as SK

OUT = SP.DATA / 'body'


def run_name(costume):
    name, c = costume.rsplit(' c', 1)
    return f'{SK.key(name)}-c{c}'


def load_recipe(costume):
    name, c = costume.rsplit(' c', 1)
    model = HERE.parents[2] / 'dr' / SK.key(name) / 'model'          # the fighter's folder (tools/dr_profile.py)
    for f in (model / f'body-c{c}.json', model / 'body.json'):
        if f.exists():
            r = json.loads(f.read_text(encoding='utf-8')); r['_file'] = f.name; return r
    return {'_file': None}


def build(costume, only=None, recipe=None):
    recipe = load_recipe(costume) if recipe is None else recipe
    src = SP.Source(costume, accessory_images=recipe.get('accessory_images', True), leave=recipe.get('leave', ()))
    B = BO.Body(src, recipe)
    if only == 'limbs':
        for side in 'DG':
            B.limb('arm', side); B.limb('leg', side)
    else:
        B.whole()
    return B


def export(B, name, out=None):
    """Writes the body's files into its folder ; returns body.json's content."""
    src = B.src; out = Path(out) if out else OUT / name; out.mkdir(parents=True, exist_ok=True)
    rank = {p: RU.DRAW.index(RU.PIECES[p][0][0]) for p in RU.PIECES}
    N = B.normals(); at = B.laid()
    verts = [dict(p=at[i], pieces=v['pieces'], n=N[i]) for i, v in enumerate(B.V)]
    faces = []
    for f in B.F:
        d = B.drawer(f, rank)
        faces.append(dict(v=f['v'], colour=RU.COLOUR_INDEX[d], flat=f['flat'], two=f['two'], bias=f['bias'], piece=d))
    pieces = {p: dict(rows=list(rows), R=src.frame[rows[0]]['R'], origin=src.frame[rows[0]]['origin'])
              for p, (rows, part, side) in RU.PIECES.items()}
    bones = {r: dict(offset=f['offset'], parent_part=f['parent_part']) for r, f in src.frame.items()}
    ttt1 = out / f'{name}-ttt1.3dm'
    rep = WR.write_3dmk(ttt1, src.sheet['header']['scale_percent'], bones, pieces, RU.DRAW, verts, faces)
    WR.write_swatches(out / 'textures.tex', {k: RU.colour_of(p) for p, k in RU.COLOUR_INDEX.items()})
    log = WR.to_engine(ttt1, out / 'textures.tex', out / name)
    m = re.search(r'(\d+) bytes, (\d+) relocations, (\d+) welds', log)
    tri = {}
    for r, x in rep['rows'].items():
        part = RU.PIECES[x['piece']][1]; tri[part] = tri.get(part, 0) + x['triangles']
    info = dict(
        costume=src.key, name=name, recipe=B.recipe.get('_file'), sheet=src.sheet_file.name, frames=src.sheet['frames']['source'],
        scale_percent=src.sheet['header']['scale_percent'], girth_factor={k: round(v, 4) for k, v in B.factor.items()},
        source=dict(body_triangles=int(len(src.T)), left_out_own_bones=src.left_out),
        counts=dict(vertices=len(B.V), polygons=rep['polygons'], triangles=rep['triangles'], bytes_ttt1=rep['bytes'],
                    cache_entries=rep['cache_entries'], triangles_by_part=tri),
        engine=dict(bytes=int(m.group(1)) if m else None, relocations=int(m.group(2)) if m else None,
                    welds_turned_into_copies=int(m.group(3)) if m else None, log=log.strip().splitlines()[-3:]),
        rows={str(r): {k: v for k, v in x.items() if k != 'slot_of'} for r, x in rep['rows'].items()},
        rings={n: dict(pieces=r['pieces'], vertices=len(r['v']), **{k: r[k] for k in r if k not in ('v', 'pieces', 'centre')})
               for n, r in B.rings.items()},
        wrists=wrists(B, rep),
        files={f.name: hashlib.sha1(f.read_bytes()).hexdigest() for f in sorted(out.iterdir()) if f.suffix in ('.3dm', '.tim', '.tex', '.relocs')})
    (out / 'body.json').write_text(json.dumps(info, indent=1, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
    return info


def wrists(B, rep):
    """For the hand tool: the ring each forearm ends on, the six vertices the hand row borrows. Per side: the row
    of the forearm, the slots of the ring in that row's vertex list, and the ring in the hand row's frame."""
    out = {}
    for side, sx in RU.SIDE_SUFFIX.items():
        ring = next((r for n, r in B.rings.items() if r.get('limb') == 'arm' and r.get('side') == side and r.get('kind') == 'end'), None)
        if ring is None: continue
        rows = RU.LIMBS['arm']['rows'][side]; hand = B.src.frame[rows[2]]
        slots = rep['rows'].get(rows[1], {}).get('slot_of', {})
        out[side] = dict(forearm_row=rows[1], hand_row=rows[2], slots=[slots.get(i) for i in ring['v']],
                         in_hand_frame=[np.round(hand['R'].T @ (B.V[i]['p'] - hand['origin']), 1).tolist() for i in ring['v']],
                         note='first vertex towards the top of the arm in the rest pose, then turning towards its back')
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('costume'); ap.add_argument('--only', choices=('limbs',)); ap.add_argument('--name'); ap.add_argument('--out')
    a = ap.parse_args(argv)
    B = build(a.costume, a.only)
    name = a.name or run_name(a.costume) + ('-limbs' if a.only == 'limbs' else '')
    info = export(B, name, a.out)
    c = info['counts']
    print(f"{a.costume}: {c['vertices']} vertices, {c['polygons']} polygons, {c['triangles']} triangles {c['triangles_by_part']}, "
          f"{c['bytes_ttt1']} bytes (TTT1), engine {info['engine']['bytes']} bytes, {info['engine']['relocations']} relocations, "
          f"{info['engine']['welds_turned_into_copies']} welds turned into copies -> {Path(a.out) if a.out else OUT / name}")
    for r, x in info['rows'].items():
        print(f"  row {r:>2} {x['piece']:11} slots {x['slots']:3} (borrowed {x['borrowed']}, own {x['own']}, welded {x['welded']}) "
              f"polygons {x['polygons']:3} ({x['quads']} quads, {x['flat']} flat) triangles {x['triangles']:3} colours {x['colours']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
