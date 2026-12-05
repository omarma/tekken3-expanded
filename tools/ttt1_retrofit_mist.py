#!/usr/bin/env python3
"""Retrofit the mist's hit limb in imported TTT1 move packs (<Name>-TTT1-combat*.jmv),
without a new import (B65, import version 7).

TTT1 spits the mist through a virtual limb 25: Nina's Evil Mist and Yoshimitsu's
Poison Breath, and a shared record of Nina's and Anna's. Before version 7 the
converter found no bone for it and wrote limb 0: no cloud, no hit. It now writes
a marker (tools/ttt1/combat_semantics.py hit_limbs), which the runtime gives the
engine as T3's own effect limb 25. The records are known by their TTT1 address
(the pack's provenance), the same on every verified ROM: Unknown's donors and the
natives' TTT1 moves, which are copies of them. Their four TTT1 limbs are 25, 0, 0, 0;
what goes into the pack is what the converter makes of them today.

    python3 tools/ttt1_retrofit_mist.py workspace/ttt1-import/roster
"""
import struct, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'ttt1'))
import jmv
from combat_semantics import TTT1_MIST, hit_limbs

# TTT1 records with limb 25 (all of them, checked against every selector capture).
MIST_RECORDS = {0x80050428: 'Nina Evil Mist', 0x8007b424: 'Nina', 0x80054730: 'Yoshimitsu Poison Breath',
                0x8007b458: 'Anna'}
# Their limbs as the converter writes them, and as it wrote them before version 7.
LIMBS, BEFORE = struct.pack('<I', hit_limbs(TTT1_MIST, None, None, {}, None)), bytes(4)


def retrofit(data):
    """Rewrites `data` (a v4 combat pack) in place; number of records changed."""
    done = 0
    for i, entry in enumerate(jmv.entries(data)):
        at = jmv.limbs_at(data, i)
        if entry.provenance in MIST_RECORDS and data[at:at + 4] == BEFORE:
            data[at:at + 4] = LIMBS; done += 1
    return done


def main(folders):
    for folder in folders:
        for path in sorted(Path(folder).rglob('*-TTT1-combat*.jmv')):
            data = bytearray(path.read_bytes())
            if retrofit(data):
                path.write_bytes(data)
                print(f'  {path.name}: mist hit limb', flush=True)


if __name__ == '__main__':
    main(sys.argv[1:] or ['workspace/ttt1-import/roster'])
