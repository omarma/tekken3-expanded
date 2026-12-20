#!/usr/bin/env python3
"""Bring an imported guest's TTT1 move packs (<Name>-TTT1-combat*.jmv) in line
with its converted models' accessory bones, without a new import.

A record's hit limbs that are accessory bones (TTT1 18 and above) are written
as the PS1 bone that carries that piece in the converted model (convert.limb_map,
tools/ttt1/combat_semantics.py hit_limbs). Since import version 32 a piece the
arcade swings keeps its own bone, 22 / 23, instead of being baked into its
host: Roger's tail tip (TTT1 limb 20) is bone 22, no longer his host's 19.
Updates that convert the models again left the move packs on the old bones,
so an updated install hit with the tail one segment short of a new import.

Each record's limbs are made again from its TTT1 record (the pack's provenance)
in the guest's select capture, the way the converter makes them; limbs below
18, the laser and the mist stay as they are. A record whose other limbs do not
match its TTT1 record is left alone. Costumes 2 and 3 get their own pack
exactly when their bones differ from costume 1's (tools/ttt1_import.py
costumes). Running it again changes nothing.

    python3 tools/ttt1_retrofit_hit_limbs.py <guest key> ...
"""
import json, shutil, struct, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'ttt1'))
import jmv
from combat_semantics import hit_limbs, TTT1_LASER, TTT1_MIST

LIMBS_AT = 0x28     # word 10 of a TTT1 move record (tools/ttt1/moves.py source_record)


def source_limbs(ram, address):
    return struct.unpack_from('<I', ram, (address & 0x3fffff) + LIMBS_AT)[0]


def retrofit(data, ram, body, limb_map):
    """Rewrites `data` (a v4 combat pack) in place; number of records changed."""
    done = 0
    for i, entry in enumerate(jmv.entries(data)):
        at = jmv.limbs_at(data, i)
        source = struct.pack('<I', source_limbs(ram, entry.provenance))
        made = struct.pack('<I', hit_limbs(struct.unpack('<I', source)[0], None, body, limb_map, lambda limb: None))
        kept = {TTT1_LASER: jmv.LASER_LIMB, TTT1_MIST: jmv.MIST_LIMB}
        laser_type = source[0] == TTT1_LASER          # its second byte is the beam's type
        if any(data[at + k] != kept.get(source[k], source[k]) for k in range(4)
               if (source[k] < 18 or source[k] in kept) and not (k == 1 and laser_type)):
            continue                                   # not this TTT1 record's limbs
        new = bytes(made[k] if source[k] >= 18 and source[k] not in kept else data[at + k] for k in range(4))
        if new != data[at:at + 4]:
            data[at:at + 4] = new; done += 1
    return done


def guest(folder, name, ram, body, limb_maps):
    """The packs of one guest in `folder` (its import folder): limb_maps, the
    accessory bones of each converted costume {rank: {TTT1 bone: PS1 bone}}.
    A donor's moves that reuse this guest's pack as it is (<Host>@<Name>, beside
    the host's files, tools/ttt1_import.py reusable) follow it.
    Returns {file name: 'changed' / 'added' / 'removed'}."""
    out = {}
    base_path, tables = folder / f'{name}-TTT1-combat.jmv', folder / f'{name}-TTT1-tables.jst'
    before = base_path.read_bytes(); base = bytearray(before)
    if retrofit(base, ram, body, limb_maps[1]):
        base_path.write_bytes(base); out[base_path.name] = 'changed'
        for copy in folder.parent.parent.glob(f'*/guest/*@{name}-TTT1-combat.jmv'):
            if copy.read_bytes() == before:
                copy.write_bytes(base); out[copy.name] = 'changed'
    for c in (2, 3):
        path, own_tables = folder / f'{name}-TTT1-combat-P{c}.jmv', folder / f'{name}-TTT1-tables-P{c}.jst'
        if c not in limb_maps or limb_maps[c] == limb_maps[1]:
            data = None                                # costume 1's moves
        else:
            data = bytearray(path.read_bytes() if path.is_file() else base)
            retrofit(data, ram, body, limb_maps[c])
            if data == base: data = None
        if data is None:
            if path.is_file(): out[path.name] = 'removed'
            path.unlink(missing_ok=True); own_tables.unlink(missing_ok=True)
        elif not path.is_file() or path.read_bytes() != data:
            out[path.name] = 'changed' if path.is_file() else 'added'
            path.write_bytes(data)
            if not own_tables.is_file(): shutil.copyfile(tables, own_tables)   # tables hold no limbs
    return out


def main(keys):
    """Each guest's costumes converted again (tools/ttt1_setup.py reconvert),
    which brings its move packs in line."""
    import ttt1_setup as S
    for key in keys: S.reconvert(key)


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    main(sys.argv[1:])
