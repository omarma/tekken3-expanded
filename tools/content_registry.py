"""The content registry (content_registry.json): what the setup makes from the
player's files and puts beside the game, one entry a content.

The setup (launcher/setup_backend.py), CMakeLists.txt (string(JSON)) and
tools/tests/run.py read the same entries: a new content is one entry here,
its version module and the setup step that makes it. The version numbers stay
in their modules (the entry names the module and the constant), beside their
history and the installer that writes the stamp.

Standard library only: the setup reads it before numpy is there.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILE = Path(__file__).with_suffix('.json')
FORMAT = 1
STAGES = ('always', 'ttt1', 'file', 'setup')


def load(path: Path = FILE) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if data.get('format') != FORMAT:
        raise ValueError(f'{path}: format {data.get("format")}, this checkout reads format {FORMAT}')
    return data['contents']


CONTENTS = load()
BY_KEY = {c['key']: c for c in CONTENTS}


def entry(key: str) -> dict:
    return BY_KEY[key]


def with_state() -> list[dict]:
    """The entries the setup records in .setup/ready.json and android.json."""
    return [c for c in CONTENTS if c.get('state')]


def installed_names() -> tuple[str, ...]:
    """The folders under mods/ the content goes into, in order, each once."""
    names = []
    for c in CONTENTS:
        name = Path(c['installed']).relative_to('mods').parts[0]
        if name not in names:
            names.append(name)
    return tuple(names)


def read_stamp(folder: Path, name: str = 'version.txt') -> int:
    """The version a folder was made at (the first word of its stamp); 0 without a readable one."""
    try:
        return int((Path(folder) / name).read_text(encoding='utf-8').split()[0])
    except (OSError, ValueError, IndexError):
        return 0


def version_module(key: str):
    """The module that holds the content's version, loaded once under its own name."""
    v = entry(key)['version']
    name = v['name']
    if name in sys.modules:
        return sys.modules[name]
    file = ROOT / v['file']
    if file.parent == ROOT / 'tools':
        # A module of tools/ itself: imported as its tools import it.
        tools = str(file.parent)
        if tools not in sys.path:
            sys.path.insert(0, tools)
        return importlib.import_module(name)
    # One of a tool's folder (arcade_stages/version.py...): by its path, under
    # the entry's name, so that two version.py never meet.
    spec = importlib.util.spec_from_file_location(name, file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.modules[name] = module
    return module


def version(key: str) -> int:
    """The version this checkout makes."""
    return getattr(version_module(key), entry(key)['version']['constant'])


def current(key: str, folder: Path) -> bool:
    """The folder holds this version's content: the module's own check when it
    names one (the files it needs), else the marker and a stamp this recent."""
    e = entry(key)
    v = e['version']
    if v.get('current'):
        return bool(getattr(version_module(key), v['current'])(folder))
    folder = Path(folder)
    return (folder / e['marker']).is_file() and read_stamp(folder, v['stamp']) >= version(key)


def check(contents: list[dict] | None = None) -> list[str]:
    """What is wrong with the entries; empty when nothing is."""
    contents = CONTENTS if contents is None else contents
    problems, keys = [], set()
    for c in contents:
        key = c.get('key', '?')
        if key in keys:
            problems.append(f'{key}: listed twice')
        keys.add(key)
        for field in ('installed', 'marker', 'stage'):
            if not c.get(field):
                problems.append(f'{key}: no {field}')
        if c.get('stage') not in STAGES:
            problems.append(f'{key}: stage {c.get("stage")!r} is none of {", ".join(STAGES)}')
        if not str(c.get('installed', '')).startswith('mods/'):
            problems.append(f'{key}: installed {c.get("installed")!r} is not under mods/')
        if c.get('stage') in ('always', 'ttt1', 'file') and not c.get('made'):
            problems.append(f'{key}: the build stages it but no made folder is named')
        v = c.get('version')
        if c.get('state') and not v:
            problems.append(f'{key}: recorded in ready.json without a version')
        if v:
            for field in ('file', 'name', 'constant', 'stamp'):
                if not v.get(field):
                    problems.append(f'{key}: version without {field}')
            if v.get('file') and not (ROOT / v['file']).is_file():
                problems.append(f'{key}: {v["file"]} not found')
    return problems
