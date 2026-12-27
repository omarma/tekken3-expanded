#!/usr/bin/env python3
"""The cabinet voices of Tekken 3's own fighters, heard on their TTT1 moves.

    python tools/ttt1_native_voices.py [--ttt1 workspace/ttt1-import/ttt1] [--out DIR]

One <Name>-TTT1-voices.juv per voice table of Tekken Tag Tournament's own
(tools/ttt1/voices.py, the guests' format): attack, damage, KO and victory
cries, decoded from the ROM regions with the registers the chip was given.
Panda, Kuma's other costume, has her own voices, as in both games; Tiger's
are Eddy's samples; Mokujin has none. The game picks the file by the voice
number Tekken 3 gives the fighter (src/tekken3_ttt1_voices.c native_voices).
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools/ttt1'))

# File name -> TTT1 sound profile (byte 8 of the character's record, extract.RECORDS).
PROFILES = {'Paul': 0, 'Law': 1, 'Lei': 2, 'King': 3, 'Yoshimitsu': 4, 'Nina': 5, 'Hwoarang': 6,
            'Xiaoyu': 7, 'Eddy': 8, 'Jin': 9, 'Julia': 10, 'Kuma': 11, 'Panda': 12, 'Bryan': 13,
            'Heihachi': 14, 'Ogre': 15, 'Gunjack': 18, 'Anna': 20, 'Trueogre': 37}


def write(ttt1, out):
    """Every pack into out; ttt1: the folder of the ROM regions. Returns the files' names."""
    import rom_ram
    import voices
    ttt1, out = Path(ttt1), Path(out)
    ram = rom_ram.boot(str(ttt1))
    sub, c352 = (ttt1 / 'sub.bin').read_bytes(), (ttt1 / 'c352.bin').read_bytes()
    out.mkdir(parents=True, exist_ok=True)
    done = []
    for name, profile in PROFILES.items():
        done.append(f'{name}-TTT1-voices.juv')
        (out / done[-1]).write_bytes(voices.pack(ram, profile, sub, c352)[0])
    return done


if __name__ == '__main__':
    work = ROOT / 'workspace/ttt1-import'
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--ttt1', type=Path, default=work / 'ttt1', help='the ROM regions of an import')
    ap.add_argument('--out', type=Path, default=work / 'native-voices')
    a = ap.parse_args()
    print(f'{len(write(a.ttt1, a.out))} voice packs -> {a.out}')
