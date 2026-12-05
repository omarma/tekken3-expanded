#!/usr/bin/env python3
"""TTT1's strong-hit effects for the Tekken 3 natives (TTT Hitspark mod, F12).

  python3 tools/ttt1_hitspark.py [--ttt1 tektagt.zip]

TTT1 has its own 64 x 64 sheet for each Tekken 3 character except Gon and
Dr. B (archives 3 + 4, tools/ttt1/rom_ram.py, without MAME). For each native:
<Name>-TTT1-hiteffect64.hfx (tools/ttt1/hit_effect.py, hfx_pack), of the length
T3 plays for it (header 0x80027950: 22 for Jin's and Heihachi's lightning, 30
otherwise), in workspace/ttt1-import/hitspark (ignored by git);
tools/ttt1_stage_roster.py puts them in the catalogue (mods/ttt1). The runtime
draws them in place of the native's 32 x 32 effect (src/tekken3_ttt1_combat.c).
Also Jin-TTT1-hiteffect.tim, Jin's red lightning as a 32 x 32 T3 pack, which
the TTT cinematics take along (tools/ttt_cinematics.py). Replaces the former
mod for Jin's red lightning (tools/ttt1_jin_hit_effect.py).

And TTT1's two shared sparks, 30 images of 64 x 64 each, which the runtime
shows in place of T3's: Spark-TTT1-hiteffect64.hfx, the burst of a hit that
connects (row 28 of 8001AD30, its red palette from the ROM; MAME shows it
green with the factory setting of the Service Options option), and
Guard-TTT1-hiteffect64.hfx, the sparks of a guarded hit (row 30, game tint
80 / 96 / 128: bluish grey). tools/ttt1/rom_ram.py SPARK_ROW, GUARD_ROW.
Then (F22) Throw-TTT1-hiteffect64.hfx, the pink spark of a throw (row 29,
28 images, tint 128 / 80 / 128), Smoke-TTT1-hiteffect64.hfx, the smoke of a
knockdown (row 33, 30 images), and Mist-TTT1-hiteffect64.hfx, Nina's and
Yoshimitsu's poison mist: 21 images taken from the smoke sheet, with its own
palette (rom_ram.mist); the runtime finds them in the smoke's cells and only
places the palette.
"""
import argparse, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import ttt1_import as I
import t3_roster

OUT = I.WORK / 'hitspark'
# Tekken 3 native (ID) -> its character in TTT1 (the same number); Gon (17)
# and Dr. B (19) are not in TTT1: the runtime gives them Heihachi's pack, their
# 22-image T3 pack being his, byte for byte (F22).
NATIVES = dict(t3_roster.WITH_FILES)
MISHIMA = (9, 13)                      # 22 images, like the T3 header; 30 for the others
COMMON = dict(Spark='SPARK_ROW', Guard='GUARD_ROW', Throw='THROW_ROW', Smoke='SMOKE_ROW')   # TTT1's length


def write(out=OUT):
    import hit_effect as H, rom_ram as R
    out.mkdir(parents=True, exist_ok=True)
    for key, character in NATIVES.items():
        frames = 22 if character in MISHIMA else 30
        vram = R.effect_vram(I.TTT1, character, 0)
        (out / f'{t3_roster.FILES[key]}-TTT1-hiteffect64.hfx').write_bytes(H.hfx_pack(vram, 0, frames))
        if key == 'jin': (out / 'Jin-TTT1-hiteffect.tim').write_bytes(H.t3_pack(vram, 0, frames))
    for name, row in COMMON.items():
        vram = R.effect_row_vram(I.TTT1, getattr(R, row))
        (out / f'{name}-TTT1-hiteffect64.hfx').write_bytes(H.hfx_pack(vram, 0, R.effect_row_frames(I.TTT1, getattr(R, row))))
    order, palette = R.mist(I.TTT1)
    (out / 'Mist-TTT1-hiteffect64.hfx').write_bytes(H.hfx_pack(R.effect_row_vram(I.TTT1, R.SMOKE_ROW), 0, order=order, palette=palette))
    print(f'TTT Hitspark: {len(NATIVES)} natives, {len(COMMON)} shared sparks and the mist in {out.relative_to(ROOT)}')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--ttt1', type=Path, help='your non-merged tektagt.zip (World TEG2/VER.C1, US TEG3/VER.C1 or VER.B, Japan TEG1/VER.C1)')
    a = ap.parse_args()
    I.sources(a)
    write()


if __name__ == '__main__':
    main()
