#!/usr/bin/env python3
"""Sounds and interface of the characters of Tekken: Dark Resurrection PSP (ULUS10139), read from the ISO.

Map read on 2026-10-25. Decoders written here (nothing taken from another repository), except the
ATRAC3plus decoder of the voice lines: tools/psp/atrac3plus.py, a port of FFmpeg's decoder (LGPL, no
ffmpeg needed on the player's machine).

- Fight voices: file +12 of a character's group (tools/psp/dr_iso.py), bare PS-ADPCM bank
  (16-byte blocks, VAG without a header), 8 to 26 samples separated by the end flag (bit 0
  of byte 1); the first block is zero. The same for every costume.
- Move cries: the moveset's `voiceclip` list (move pointer +0x2C): a u16 sequence ended by
  0xFFFF; 0x7000 + n = breath n of the common bank 4991; 0x20xx not worked out (the game draws the
  attack cry itself). A character's bank can hold a laser sound (a sample played at its own rate,
  e.g. 16 000 Hz) with common sound 30 (bank 4991) 70 ms later (heard in PPSSPP, 2026-11-01).
- Voice lines: file +10 of the group, container (n, (offset, size) x n) of TKA3 (0x40 bytes) + RIFF
  ATRAC3plus mono 44100 Hz.
- Announcer (names): TKPDATA1 1, common PS-ADPCM bank of 37 samples, played at 18 002 Hz
  (pitch 0x688); one sample per character name.
- Interface: NTPP images (PSP NUT, swizzled CLUT8 / CLUT4): 12..65 large 256 x 256 portraits,
  2 selector grid (64 x 64 thumbnails, 128 x 32 names), 11 VS screen, 4 and 1258 tournament. Bare
  LZ files (flag byte first): dr_iso.Disc.lz.

Sub-commands:
  voices <character> <out> [--rate n]        voice bank as WAV (one file per sample)
  bank <n> <out> [--rate n]              PS-ADPCM bank of a TKPDATA1 file as WAV
  cries <character>                          the moveset's voiceclip sequences and the moves that play them
  lines <character> <out>                    .at3 of file +10 (ATRAC3plus) and their WAV (atrac3plus.py)
  images <n> <out>                       NTPP images of a TKPDATA1 file as PNG (Pillow)
  pack <key> <out> --radical R --sfx BASE.jus   <R>-DR-voices.juv and <R>-DR-sfx.jus (numpy)
  listen <key> <out>                     cries at the game's pitch and the announced name, 44 100 Hz, to sort them
"""
import argparse, collections, struct, sys, wave
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dr_iso as D
import layout as L

VOICES, LINES = 12, 10                         # position in a character's group of 16
ANNOUNCER = 1                                  # TKPDATA1: names spoken by the announcer
RATE = 22050                                   # rate of the PS-ADPCM banks (checked in PPSSPP)
ANNOUNCER_RATE = 18002                         # the announcer's pitch 0x688


# ---------------------------------------------------------------- PS-ADPCM
FILTERS = [(0, 0), (60, 0), (115, -52), (98, -55), (122, -60)]

def split(bank):
    """[(start, end)] of the samples of a bare bank: a sample ends on a block whose
    flag byte has bit 0 set; zero blocks in between are skipped."""
    out, start = [], None
    for o in range(0, len(bank) - 15, 16):
        blk = bank[o:o + 16]
        if start is None:
            if blk == bytes(16): continue
            start = o
        if blk[1] & 1: out.append((start, o + 16)); start = None
    if start is not None: out.append((start, len(bank)))
    return out

def decode(adpcm):
    """PS-ADPCM -> PCM s16 (28 samples per 16-byte block)."""
    s1 = s2 = 0; pcm = []
    for o in range(0, len(adpcm) - 15, 16):
        shift, f = adpcm[o] & 15, min(adpcm[o] >> 4, 4)
        f0, f1 = FILTERS[f]
        for i in range(28):
            n = (adpcm[o + 2 + i // 2] >> (4 * (i & 1))) & 15
            if n >= 8: n -= 16
            v = ((n << 12) >> shift if shift <= 12 else 0) + ((s1 * f0 + s2 * f1 + 32) >> 6)
            v = max(-32768, min(32767, v)); pcm.append(v); s2, s1 = s1, v
    return pcm

def write_wav(path, pcm, rate):
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(struct.pack(f'<{len(pcm)}h', *pcm))

def bank_wavs(bank, out, rate):
    out.mkdir(parents=True, exist_ok=True)
    for i, (a, z) in enumerate(split(bank)):
        pcm = decode(bank[a:z]); write_wav(out / f'{i:02d}.wav', pcm, rate)
        print(f'{i:2d}  {len(pcm) / rate:5.2f} s  {z - a:6d} B')


# ---------------------------------------------------------------- move cries
def voiceclips(disc, name):
    """{u16 sequence: [moves]} from the relocated moveset's voiceclip list."""
    mot = D.moveset_from_iso(disc, name, D.H1, D.ANIMS1, D.COMMON1)
    ram = D.fake_ram(mot, D.H1)
    rd = lambda a, n: ram[a - L.RAM_BASE:a - L.RAM_BASE + n]
    m = L.Moveset(rd)
    out = collections.defaultdict(list)
    for i in range(m.lists['move'][1]):
        a = struct.unpack('<I', rd(m.move(i) + 0x2C, 4))[0]
        if not a: continue
        seq = []
        while len(seq) < 16:
            v = struct.unpack('<H', rd(a, 2))[0]; a += 2
            if v == 0xFFFF: break
            seq.append(v)
        out[tuple(seq)].append(m.move_name(i))
    return out


# ---------------------------------------------------------------- ATRAC3plus voice lines
def tka3(container):
    n = struct.unpack_from('<I', container, 0)[0]
    for i in range(n):
        o, size = struct.unpack_from('<II', container, 4 + 8 * i)
        e = container[o:o + size]
        assert e[:4] == b'TKA3', (i, e[:4])
        yield i, e[e.find(b'RIFF'):]


# ---------------------------------------------------------------- images NTPP
def ntpp_images(data):
    """Images of all the NTPP blocks of a file: dict(w, h, fmt, cf, data, pal)."""
    o = data.find(b'NTPP')
    while o >= 0:
        q = o + 0x10
        while q + 0x20 <= len(data):
            tot, pal, dat, hs = struct.unpack_from('<IIIH', data, q)
            if not tot or q + tot > len(data): break
            w, h = struct.unpack_from('<HH', data, q + 0x14)
            if dat: yield dict(w=w, h=h, fmt=data[q + 0x13], cf=data[q + 0x12],
                               data=data[q + hs:q + hs + dat], pal=data[q + hs + dat:q + hs + dat + pal])
            q += tot
        o = data.find(b'NTPP', o + 4)

def image(t):
    """RGBA image (Pillow) of a swizzled CLUT8 / CLUT4 texture (blocks of 16 bytes x 8 rows)."""
    from PIL import Image
    try: import ge_dump
    except ImportError: raise SystemExit('the textures need tools/psp/ge_dump.py, which is not published')
    bpp = {0x85: 8, 0x84: 4}.get(t['fmt'])
    if not bpp: return None
    rb = t['w'] * bpp // 8
    px = ge_dump.unswizzle(t['data'], rb, t['h'])
    cs = 4 if t['cf'] == 3 else 2
    pal = [ge_dump.color(struct.unpack_from('<I' if cs == 4 else '<H', t['pal'], i * cs)[0], t['cf'])
           for i in range(len(t['pal']) // cs)]
    im = Image.new('RGBA', (t['w'], t['h'])); put = im.load()
    for y in range(t['h']):
        for x in range(t['w']):
            i = px[y * rb + x] if bpp == 8 else (px[y * rb + x // 2] >> (4 * (x & 1))) & 15
            put[x, y] = pal[i] if i < len(pal) else (255, 0, 255, 255)
    return im

def file_data(disc, n):
    """Payload: FF AC F4 31 envelope, or bare LZ when the plain data does not start with an NTPP."""
    raw = disc.raw(n)
    if raw[:4] == b'\xff\xac\xf4\x31' or raw[:4] == b'NTPP': return D.plain(raw)
    try: d = D.unlz(raw)[0]
    except IndexError: return raw
    return d if b'NTPP' in d else raw


# ---------------------------------------------------------------- guest pack
# Cries of a new DR character in the TTT1 guests' format (tools/ttt1/voices.py): the +12 bank
# played at the character's SAS pitch (its table dr/<key>/moveset/voices.json, measured in PPSSPP), resampled
# to 44 100 Hz, sorted by category into <Radical>-DR-voices.juv ('JUV1', category << 16 | rank;
# 2 attack, 3 hit taken, 4 K.O., 5 victory, none empty). The laser (a sample of the bank at its
# own rate, laser()) and the announcer's name (file 1, 18 002 Hz) go to entries 1024
# and 1025 of <Radical>-DR-sfx.jus, the other entries taken from the base moveset's .jus.
# The table, per character: dr: name in dr_iso_characters.json; pitch: SAS pitch of the bank (measured in PPSSPP);
# voices: bank samples (+12) by category, in the .juv's rank order; laser: the laser's sound (sfx entry 1024) as DR
# plays it (PPSSPP's sound, 2026-11-01): bank sample `sample` at `rate` Hz, then `with` (common sound n, bank 4991)
# `at` seconds later, each at its gain: DR plays them at 0.2 and 0.13 against its cries at 0.385, Tekken 3 mixes the
# cries at a quarter and this pack at twice its level (src/tekken3_ttt1_sfx.c), so 0.2 x 0.25 / 0.385 / 2 = 0.065
# and 0.042; announcer: sample of TKPDATA1 1 (sfx entry 1025); line_gains: level of each line (container +10, sfx
# entries 1026 +) against its decoded level: Tekken 3 mixes the cries at a quarter, DR the lines at 1.3 times the
# cries, so 0.2; the intro's half that, under the announcer's Round 1, Fight (2026-10-30). common: DR's common
# sounds (bank 4991, category 1: 0x10nn) the moves play, {n: rate, gain}, sfx entries 1100 + n.
TABLE = 'voices.json'                            # in the character's moveset folder (tools/dr_profile.py)
OUT_RATE = 44100
JUV = 0x3156554a                                 # 'JUV1'; the .jus magic is taken from the base
CATEGORIES = {'attack': 2, 'damage': 3, 'ko': 4, 'victory': 5}


# The levels every DR pack is brought to, the TTT1 guests' for its cries and laser sound: RMS of a sound's
# active part (20 ms windows over -45 dBFS), dBFS, median of the installed guests (2026-11-25: DR's name
# played about 5 dB over TTT1's, its laser 5.5 dB and its cries 2.4 dB under).
# The name goes between the two announcers it is heard beside: at TTT1's own level (-16.8) DR's, a brighter
# voice, was heard 6 dB over Tekken 3's and 1.7 dB over TTT1's (loudest 100 ms, K-weighted: medians -7.5,
# -13.6 and -9.2 dB, 2026-12-26).
TTT1_LEVEL = {'name': -22.0, 'cry': -10.9, 'laser': -24.6}
KNEE = 0.75                                      # soft limiter: linear below 75 % of full scale
# Highest peak of a voice in the .jus (the announced name, a voice line): the engine mixes the .jus at twice its
# level (src/tekken3_ttt1_sfx.c, TEKKEN3_TTT1_SFX_VOLUME 200), so past half of full scale it goes out clipped.
CEILING = 0.49


def loudness(x):
    """RMS of x's active part (float, full scale 1), dBFS; None when silent."""
    import numpy as np
    w = OUT_RATE // 50
    n = len(x) // w
    if n == 0: return None
    r = np.sqrt((np.asarray(x[:n * w]).reshape(n, w) ** 2).mean(1))
    a = r[r > 10 ** (-45 / 20)]
    return float(20 * np.log10(np.sqrt((a ** 2).mean()))) if len(a) else None


def fit(clips, level):
    """PCM s16 clips (bytes) at one gain that brings their median loudness to TTT1_LEVEL[level], peaks past the
    knee bent smoothly under full scale (no hard clipping)."""
    import numpy as np
    xs = [np.frombuffer(c, '<i2').astype(np.float64) / 32768 for c in clips]
    ls = [l for l in map(loudness, xs) if l is not None]
    if not ls: return list(clips)
    gain = 10 ** ((TTT1_LEVEL[level] - float(np.median(ls))) / 20)
    out = []
    for x in xs:
        x = x * gain
        over = np.abs(x) > KNEE
        x[over] = np.sign(x[over]) * (KNEE + (1 - KNEE) * np.tanh((np.abs(x[over]) - KNEE) / (1 - KNEE)))
        out.append(np.clip(np.round(x * 32767), -32768, 32767).astype('<i2').tobytes())
    return out


def under_ceiling(pcm):
    """PCM s16 (bytes) turned down as a whole when its peak is past CEILING, else as it is."""
    import numpy as np
    x = np.frombuffer(pcm, '<i2').astype(np.float64)
    peak = np.abs(x).max() / 32768 if len(x) else 0
    if peak <= CEILING: return pcm
    return np.round(x * (CEILING / peak)).astype('<i2').tobytes()


def table(key):
    import json
    f = HERE.parents[1] / 'dr' / key / 'moveset' / TABLE
    if not f.is_file(): raise SystemExit(f'{key}: no {f}')
    return json.loads(f.read_text(encoding='utf-8'))


def resample(pcm, rate):
    """PCM s16 at `rate` -> 44 100 Hz, linear, as bytes."""
    import numpy as np
    x = np.asarray(pcm, dtype=np.float64)
    n = int(round(len(x) * OUT_RATE / rate))
    y = np.interp(np.arange(n) * (rate / OUT_RATE), np.arange(len(x)), x)
    return np.clip(np.round(y), -32768, 32767).astype('<i2').tobytes()


def samples(disc, t):
    """The +12 bank's samples, played at the character's pitch: [PCM 44 100 Hz]."""
    bank = disc.file(D.group_of(t['dr']) + VOICES)
    rate = RATE * t['pitch'] / 0x800
    return [resample(decode(bank[a:z]), rate) for a, z in split(bank)]


def announcer(disc, t):
    bank = disc.file(ANNOUNCER)
    a, z = split(bank)[t['announcer']]
    return under_ceiling(fit([resample(decode(bank[a:z]), ANNOUNCER_RATE)], 'name')[0])


def juv(clips, t):
    """<Radical>-DR-voices.juv: the table's samples by category, in its order."""
    for c in CATEGORIES:
        if not t['voices'][c]: raise SystemExit(f'{t["dr"]}: category {c} empty')
    slots = [(n, CATEGORIES[c], r) for c in CATEGORIES for r, n in enumerate(t['voices'][c])]
    if len(slots) > 32: raise SystemExit(f'{len(slots)} cries, the engine keeps 32')
    blob = bytearray(32 + 16 * len(slots))
    for i, (n, cat, rank) in enumerate(slots):
        pcm = clips[n]
        struct.pack_into('<4I', blob, 32 + 16 * i, n, len(blob), len(pcm) // 2, cat << 16 | rank)
        blob += pcm
    struct.pack_into('<8I', blob, 0, JUV, 1, len(blob), len(slots), OUT_RATE, 0, 0, 0)
    return bytes(blob)


LINE = 1026                                    # first voice line in the .jus (dr_pack LINE_SOUND)
COMMON, COMMON_BANK = 1100, 4991               # DR's common sound n (category 1, 0x10nn): .jus COMMON + n


def common(disc, t):
    """The table's common sounds (common: {n: rate, gain}), bank 4991, played at their pitch: {.jus index:
    PCM 44 100 Hz}. E.g. 0x22, a crackle a victory pose plays (0x815A 0x1022 of its move, 12 times),
    found in RAM during the pose, 16 000 Hz, at level 0.17 in DR (no music, PPSSPP)."""
    import numpy as np
    bank, out = disc.file(COMMON_BANK), {}
    parts = split(bank)
    for n, c in t.get('common', {}).items():
        a, z = parts[int(n)]
        x = np.frombuffer(resample(decode(bank[a:z]), c['rate']), '<i2').astype(np.float64) * c['gain']
        out[COMMON + int(n)] = np.clip(np.round(x), -32768, 32767).astype('<i2').tobytes()
    return out


def laser(disc, t):
    """The laser sound as DR plays it (table: laser): the +12 bank's sample at its own
    rate (e.g. 16 000 Hz, not the cries' pitch: played at the cries' pitch it came out high and short),
    then the common sound `with` (bank 4991) `at` seconds later, each at its own level (the pack at full
    scale saturated at twice the guests' mixer level), the whole at TTT1's laser level: PCM 44 100 Hz, None
    without a laser."""
    import numpy as np
    c = t.get('laser')
    if c is None: return None
    bank = disc.file(D.group_of(t['dr']) + VOICES)
    a, z = split(bank)[c['sample']]
    x = np.frombuffer(resample(decode(bank[a:z]), c['rate']), '<i2').astype(np.float64) * c['gain']
    w = c.get('with')
    if w:
        common = disc.file(COMMON_BANK)
        a, z = split(common)[w['common']]
        y = np.frombuffer(resample(decode(common[a:z]), w['rate']), '<i2').astype(np.float64) * w['gain']
        at = int(round(w['at'] * OUT_RATE))
        x = np.pad(x, (0, max(0, at + len(y) - len(x))))
        x[at:at + len(y)] += y
    return fit([np.clip(np.round(x), -32768, 32767).astype('<i2').tobytes()], 'laser')[0]


def jus(base, laser, name, lines=(), gains=(), extra=None):
    """The base .jus, the laser at 1024 (driver word of the TTT1 lasers), the name at 1025, the voice lines
    (PCM 44 100 Hz mono, already decoded) at 1026 + n, each at its level (table: line_gains), then extra
    ({index: PCM}, the common sounds)."""
    sys.path.insert(0, str(HERE.parent / 'ttt1'))
    import sfx as SFX
    magic, _, _, n, rate = struct.unpack_from('<5I', base)
    if rate != OUT_RATE: raise SystemExit(f'base .jus at {rate} Hz')
    entries = {}
    for i in range(n):
        index, at, frames, driver = struct.unpack_from('<4I', base, 32 + 16 * i)
        entries[index] = (driver, base[at:at + 2 * frames])
    if laser is not None: entries[SFX.LASER] = (SFX.RAW[SFX.LASER][1], laser)
    entries[SFX.NAME] = (entries.get(SFX.NAME, (0, b''))[0], name)
    import numpy as np
    for n, pcm in enumerate(lines):
        g = gains[n] if n < len(gains) else 1.0
        x = np.clip(np.round(np.frombuffer(pcm, '<i2').astype(np.float64) * g), -32768, 32767).astype('<i2')
        entries[LINE + n] = (entries[SFX.NAME][0], under_ceiling(x.tobytes()))
    for index, pcm in (extra or {}).items(): entries[index] = (entries[SFX.NAME][0], pcm)
    blob = bytearray(32 + 16 * len(entries))
    for i, index in enumerate(sorted(entries)):
        driver, pcm = entries[index]
        struct.pack_into('<4I', blob, 32 + 16 * i, index, len(blob), len(pcm) // 2, driver)
        blob += pcm
    struct.pack_into('<8I', blob, 0, magic, 1, len(blob), len(entries), OUT_RATE, 0, 0, 0)
    return bytes(blob)


def lines(disc, t):
    """The voice lines of file +10, decoded (tools/psp/atrac3plus.py): [PCM 44 100 Hz mono]."""
    try: import atrac3plus
    except ImportError: raise SystemExit('the voice lines need tools/psp/atrac3plus.py, which is not published')
    out = []
    for i, riff in tka3(disc.file(D.group_of(t['dr']) + LINES)):
        pcm, rate = atrac3plus.decode(riff)
        if rate != OUT_RATE: raise SystemExit(f'{t["dr"]}: voice line {i} at {rate} Hz')
        out.append(pcm)
    return out


def build(key, radical, out, base_sfx, iso=None):
    """Writes <radical>-DR-voices.juv and <radical>-DR-sfx.jus into out (the installed roster).
    iso: dr_iso.ISO if absent (tools/dr_setup.py passes the player's)."""
    t = table(key); disc = D.Disc(iso or D.ISO)
    clips = fit(samples(disc, t), 'cry')
    out = Path(out)
    for name, data in ((f'{radical}-DR-voices.juv', juv(clips, t)),
                       (f'{radical}-DR-sfx.jus', jus(Path(base_sfx).read_bytes(),
                                                     laser(disc, t),
                                                     announcer(disc, t), lines(disc, t),
                                                     t.get('line_gains', ()), common(disc, t)))):
        path = out / name
        path.unlink(missing_ok=True)             # a roster of hard links: never write through one
        path.write_bytes(data)
    return t


# ---------------------------------------------------------------- commands
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--iso', type=Path, default=D.ISO)
    sp = ap.add_subparsers(dest='cmd', required=True)
    c = sp.add_parser('voices'); c.add_argument('character'); c.add_argument('out', type=Path)
    c.add_argument('--rate', type=int, default=RATE); c.add_argument('--costume', type=int, default=0)
    c = sp.add_parser('bank'); c.add_argument('n', type=int); c.add_argument('out', type=Path)
    c.add_argument('--rate', type=int, default=RATE)
    c = sp.add_parser('cries'); c.add_argument('character')
    c = sp.add_parser('lines'); c.add_argument('character'); c.add_argument('out', type=Path)
    c = sp.add_parser('images'); c.add_argument('n', type=int); c.add_argument('out', type=Path)
    c = sp.add_parser('pack'); c.add_argument('key'); c.add_argument('out', type=Path)
    c.add_argument('--radical', required=True); c.add_argument('--sfx', type=Path, required=True)
    c = sp.add_parser('listen'); c.add_argument('key'); c.add_argument('out', type=Path)
    a = ap.parse_args()
    if a.cmd == 'pack':
        build(a.key, a.radical, a.out, a.sfx, a.iso)
        print(f'{a.radical}-DR-voices.juv, {a.radical}-DR-sfx.jus -> {a.out}'); return
    if a.cmd == 'listen':
        t = table(a.key); disc = D.Disc(a.iso); a.out.mkdir(parents=True, exist_ok=True)
        for name, pcm in [(f'{i:02d}.wav', c) for i, c in enumerate(samples(disc, t))] + [('name.wav', announcer(disc, t))]:
            with wave.open(str(a.out / name), 'wb') as w:
                w.setparams((1, 2, OUT_RATE, 0, 'NONE', 'not compressed')); w.writeframes(pcm)
        return
    disc = D.Disc(a.iso)
    if a.cmd == 'voices':
        bank_wavs(disc.file(D.group_of(a.character, a.costume) + VOICES), a.out, a.rate)
    elif a.cmd == 'bank':
        bank_wavs(disc.file(a.n), a.out, a.rate)
    elif a.cmd == 'cries':
        for seq, moves in sorted(voiceclips(disc, a.character).items(), key=lambda kv: -len(kv[1])):
            print(f'{len(moves):4d}  {" ".join(f"{v:04x}" for v in seq):24s} {", ".join(moves[:6])}')
    elif a.cmd == 'lines':
        try: import atrac3plus
        except ImportError: raise SystemExit('the voice lines need tools/psp/atrac3plus.py, which is not published')
        a.out.mkdir(parents=True, exist_ok=True)
        for i, riff in tka3(disc.file(D.group_of(a.character) + LINES)):
            (a.out / f'{i:02d}.at3').write_bytes(riff)
            pcm, rate = atrac3plus.decode(riff)
            write_wav(a.out / f'{i:02d}.wav', struct.unpack(f'<{len(pcm) // 2}h', pcm), rate)
            print(f'{i:2d}  {rate} Hz  {len(riff)} B  {len(pcm) / 2 / rate:.2f} s')
    elif a.cmd == 'images':
        a.out.mkdir(parents=True, exist_ok=True)
        for i, t in enumerate(ntpp_images(file_data(disc, a.n))):
            im = image(t)
            if im: im.save(a.out / f'{a.n}_{i:03d}_{t["w"]}x{t["h"]}.png')

if __name__ == '__main__':
    main()
