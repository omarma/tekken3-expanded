"""What the files of the other characters make of a move name.

A move no entry and no reaction cell of a character's file leads to (an orphan of the coverage
report) is often a move of another character kept in the file, or the victim's side of another
character's throw. reach() tells, for every character of the disc, the names of its moves and
whether its own file leads to each: from its 37 aliases, by any cancel entry and any reaction cell,
whatever their conditions. Read once from the ISO (a minute), then kept in workspace/dr-v2/cache.

    python tools/psp/dr_v2/others.py NAME [NAME...]     who holds these moves, and who reaches them
"""
import json
import os
import pickle
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import dr as DR

CELLS = 50                            # the 15 cells of a reaction list (assemble.py)
CACHE = DR.WORK / 'cache' / 'others-reach.pkl'


def _reach(m):
    out = {}
    for i in range(len(m.moves)):
        to = {m.resolve(c.move) for c in m.cancels(i)}
        a = m.moves[i].hits
        while a:
            req, _, rx = struct.unpack_from('<III', m.mot, m.o(a))
            to.update(m.resolve(d) for d in struct.unpack_from('<15H', m.mot, m.o(rx) + CELLS)[1:])
            if not [c for c in m.requirements(req) if c != (0, 0)]: break
            a += 12
        out[i] = {d for d in to if d < len(m.moves)}
    seen, todo = set(), [m.resolve(0x8000 + k) for k in range(DR.ALIASES)]
    while todo:
        i = todo.pop()
        if i in seen or i >= len(m.moves): continue
        seen.add(i)
        todo += out[i]
    return seen


def reach():
    """{character: {move name: True when the character's own file leads to it}}."""
    if CACHE.is_file(): return pickle.loads(CACHE.read_bytes())
    out = {}
    for name in json.loads(DR.D.CHARS.read_text(encoding='utf-8')):
        if name == '_': continue
        m = DR.Moveset(name)
        seen = _reach(m)
        names = {}
        for i, n in enumerate(m.names): names[n] = names.get(n, False) or i in seen
        out[name] = names
    # Several packs are built side by side (tools/dr_setup.py): the cache is written whole under a name of this
    # process's, then put in place in one step, never read half written by another.
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    staged = CACHE.with_name(f'{CACHE.name}.{os.getpid()}.tmp')
    staged.write_bytes(pickle.dumps(out))
    try: os.replace(staged, CACHE)
    except OSError: staged.unlink(missing_ok=True)       # another process's, the same table, is in place
    return out


if __name__ == '__main__':
    table = reach()
    for name in sys.argv[1:]:
        who = [c for c, names in table.items() if name in names]
        print(f"{name}: held by {len(who)} ({', '.join(who[:8])}{'...' if len(who) > 8 else ''}); "
              f"reached in {', '.join(c for c in who if table[c][name]) or 'none'}")
