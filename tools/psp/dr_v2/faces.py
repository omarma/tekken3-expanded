"""A DR character's face expressions in its win and intro poses: dr/<key>/moveset/faces.tsv, written onto the
records that play those moves as the engine's timed face properties.

DR animates a face (property 0x8158, the face animation of the pose) that the engine's models cannot follow:
their face is one image among a few (<model>.face, src/tekken3_ttt1_faces.c). The table names, per pose, the
passages where DR's face clearly shows one of them, measured on DR's animated face (eyelids, lips, mouth width)
on 2026-12-19: eyes closed, a cry, clenched teeth, a breath. Where the fighter talks the face stays as it is.

faces.tsv: one line a passage, tab-separated: DR's move name, its first and last frame (DR's frames: a win pose
plays at DR's speed), the expression (1 to 5, the number in the costume's .face). '#' starts a comment.

The engine's property (src/tekken3_ttt1_combat.c face_relay): kind 0x40 for expression 1, 0x40 + e for e of 2
to 5, its value the frames the expression holds (255 at most: a longer passage is written again where the first
ends); never on a record's first frame (R193).
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HOLD_MOST = 255


def table(key, root=ROOT):
    """{DR move name: [(first frame, last frame, expression)]} of dr/<key>/moveset/faces.tsv, {} without one."""
    path = root / 'dr' / key / 'moveset' / 'faces.tsv'
    out = {}
    if not path.is_file(): return out
    for n, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        line = line.split('#', 1)[0].strip()
        if not line: continue
        cells = line.split('\t')
        if len(cells) != 4: raise ValueError(f'{path}:{n}: four cells expected, tab-separated')
        move, first, last, expression = cells[0], int(cells[1]), int(cells[2]), int(cells[3])
        if not 1 <= expression <= 5 or not 0 < first <= last: raise ValueError(f'{path}:{n}: {line}')
        out.setdefault(move, []).append((first, last, expression))
    return out


def properties(passages, frames):
    """The timed properties [(frame, value)] of a move's passages, within its `frames`."""
    out = []
    for first, last, expression in passages:
        kind = 0x40 if expression == 1 else 0x40 + expression
        at, last = max(first, 2), min(last, frames)
        while at <= last:
            hold = min(last - at + 1, HOLD_MOST)
            out.append((at, kind << 8 | hold))
            at += hold
    return out
