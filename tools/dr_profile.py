"""The Dark Resurrection characters' profiles: one folder per character, read by the shared DR code.

    dr/<key>/character.py       who it is: name, kind, radical, DR page rank, screen image framing,
                                the forms tools/release/public_check.py looks for while it is not released
    dr/<key>/moveset/           its DR moveset: profile.py (its entries in the shared tables), sheet.tsv,
                                movelist.wiki, camera.json, turns.json... and engine.json (what the game
                                reads of it: tint, Tekken Force bosses, beams...)
    dr/<key>/model/             its DR model: profile.py, the model chain's recipes (body.json, paint.json)

The shared code (tools/psp/dr_pack.py, tools/t5/move_sheet.py, tools/dr_setup.py...) names no character:
its per-character tables start empty and fill() adds each profile's entries, for every profile there is.
What the import makes is decided by dr/released.txt alone (tools/dr_import_version.py): a released
checkout holds the released characters' folders, and the roster files (character.py) of the DR page.

A profile is read without running it (literal values only), as public_check.py reads it.
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DR = ROOT / 'dr'
PARTS = ('moveset', 'model')
# The tables merged as they are (keyed by move or by DR name), not under the character's key.
MERGED = {('dr_camera', 'SHARED'), ('move_sheet', 'PLAYED')}


def literal(node):
    """A literal value, dict(name=value, ...) included."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'dict' and not node.args:
        return {k.arg: literal(k.value) for k in node.keywords}
    if isinstance(node, ast.Dict):
        return {literal(k): literal(v) for k, v in zip(node.keys, node.values)}
    if isinstance(node, (ast.Tuple, ast.List)):
        values = [literal(e) for e in node.elts]
        return tuple(values) if isinstance(node, ast.Tuple) else values
    return ast.literal_eval(node)


def literals(path):
    """The top-level assignments of a profile file, its literal values only."""
    values = {}
    for node in ast.parse(Path(path).read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            values[node.targets[0].id] = literal(node.value)
    return values


def keys():
    """Every character with a folder here, in key order."""
    return tuple(sorted(p.parent.name for p in DR.glob('*/character.py')))


def character(key):
    return literals(DR / key / 'character.py')


def profile(key, part):
    """The tables of a character's part ({} without one)."""
    f = DR / key / part / 'profile.py'
    return literals(f) if f.is_file() else {}


def path(key, part, name):
    """A file of a character's part: dr/<key>/<part>/<name>."""
    return DR / key / part / name


def moveset_file(key, name):
    return path(key, 'moveset', name)


def model_file(key, name):
    return path(key, 'model', name)


def radical(key):
    return character(key)['RADICAL']


def _add(g, module, key, name, value):
    table = g[name]
    if (module, name) in MERGED:
        table.update(value)
    elif isinstance(table, dict):
        table[key] = value
    elif value and key not in table:
        g[name] = tuple(table) + (key,)


def fill(module, g, section=None):
    """Adds every profile's entries for `module` (section MODULE of its profile.py) to the module's
    tables (its globals()): a tuple gets the key when the entry is true, a dict the entry under the key."""
    section = section or module.upper()
    for key in keys():
        for part in PARTS:
            for name, value in profile(key, part).get(section, {}).items():
                _add(g, module, key, name, value)
