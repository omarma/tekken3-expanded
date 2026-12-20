#!/usr/bin/env python3
"""Unknown's ending of Tekken Tag Tournament (PS2), a video, made into a
movie of Tekken 3's own format from the player's disc, for the Arcade's
ending of Unknown (src/tekken3_cine_movie.c plays it in place of the movie
the game would show).

    python tools/ps2/ttt_fmv.py DISC OUT.str --tool TTT_FMV [--pcm-only]

DISC: your Tekken Tag Tournament USA PS2 disc (.cue, .bin or .iso).
TTT_FMV: tools/ps2/ttt_fmv.c built (the game's CMake target ttt-fmv).

On the disc (sectors FMV, inside TEKKEN.BIN but outside its table) the
movie is a fixed weave of 135 sectors: 7 sectors of sound (PS-ADPCM,
stereo by blocks of 1 024 bytes, 44 100 Hz, as the endings' music), then 16
packs of an MPEG program stream (8 sectors each, MPEG-2 video only, 640 x
448 at 29.97 frames a second). Once the sound ends, its 7 sectors hold
leftovers, some starting like a pack: the weave is followed, never the
headers.

What this writes (OUT, 2 352-byte sectors, a .str any PlayStation movie
reader opens): the weave of Tekken 3's endings (src/tekken3_cine_movie.c
lists what the game reads), 7 video sectors then 1 XA sound sector, read at
twice the CD speed (150 sectors a second);
- video at 20 frames a second (Tekken 3's movies: one frame every three
  vertical blanks), 320 x 224, MDEC bitstream version 3, each frame in its
  share of the video sectors (6 or 7), at the finest quantizer that fits;
- XA ADPCM, 4-bit stereo, 37 800 Hz (resampled from 44 100 Hz), woven
  SOUND_DELAY later than its picture, which the game shows that late.

Nothing read or written here goes into the repository.
"""
import argparse, hashlib, struct, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))

# Unknown's ending on the USA disc (absolute sectors; TEKKEN.BIN starts at
# 24), the sha256 of their 2 048-byte data, and the weave. Measured on
# version 1.00; version 2.00 (Greatest Hits) holds the same sectors (checked
# 2026-12-06). On another disc found() is False and the setup says the ending
# keeps the game's movie.
FMV = (80684, 104556, '53136adcfe763315ef86e9c07179e019f7c5aa479b93ddb35630a373eaa0cd34')
WEAVE_SOUND, WEAVE_PACKS, PACK = 7, 16, 8
SOUND_BLOCKS = 158               # 7-sector blocks of sound, the rest leftovers
SOURCE_RATE = (30000, 1001)
SOURCE_HZ = 44100

FPS, WIDTH, HEIGHT = 20, 320, 224
XA_HZ = 37800
VIDEO_A_GROUP, GROUP = 7, 8      # sectors: 7 video, then 1 sound
SECTORS_A_SECOND = 150
PAYLOAD = 2016                   # a video sector's frame bytes (2 048 - its 32-byte header)
XA_SAMPLES = 2016                # a sound sector's samples a channel
EXTRA_FRAMES = 4                 # encoded past the last frame played (Tekken 3's endings keep a few)
# A frame shows once its sectors are all read and decoded, about 0.1 s
# after the sound woven beside it plays (measured in the game, 2026-11-26:
# 73 to 123 ms, steady): the sound starts that much later.
SOUND_DELAY = 0.1


def disc_region(disc):
    """The movie's sectors (2 048 bytes each), None on another disc."""
    import ttt_cinematics as C
    path, size, offset = C.disc_sectors(disc)
    raw = bytearray()
    with path.open('rb') as f:
        for n in range(FMV[0], FMV[1]):
            f.seek(n * size + offset)
            raw += f.read(2048)
    return bytes(raw) if hashlib.sha256(raw).hexdigest() == FMV[2] else None


def found(disc):
    try: return disc_region(disc) is not None
    except (OSError, ValueError): return False


def demux(raw):
    """(MPEG-2 video elementary stream, PS-ADPCM sound) of the movie's sectors."""
    video, sound = bytearray(), bytearray()
    at, block, end = 0, 0, False
    while not end and at + WEAVE_SOUND * 2048 <= len(raw):
        if block < SOUND_BLOCKS:
            sound += raw[at:at + WEAVE_SOUND * 2048]
        at += WEAVE_SOUND * 2048
        block += 1
        for _ in range(WEAVE_PACKS):
            pack = raw[at:at + PACK * 2048]
            if pack[:4] != b'\0\0\1\xba':
                raise ValueError(f'no pack at sector {FMV[0] + at // 2048}: not the movie expected')
            i = 14 + (pack[13] & 7)
            while i < len(pack) and pack[i:i + 3] == b'\0\0\1':
                sid, length = pack[i + 3], struct.unpack_from('>H', pack, i + 4)[0]
                if sid == 0xB9: end = True; break
                if sid == 0xE0: video += pack[i + 9 + pack[i + 8]:i + 6 + length]
                i += 6 + length
            at += PACK * 2048
            if end or video.endswith(b'\0\0\1\xb7'): end = True; break
    return bytes(video), bytes(sound)


def sound_pcm(sound):
    """The sound as int16 (n, 2) at 44 100 Hz."""
    import numpy as np
    import ttt_cinematics as C
    block, pairs = 1024, len(sound) // 2048
    left = b''.join(sound[i * 2048:i * 2048 + block] for i in range(pairs))
    right = b''.join(sound[i * 2048 + block:(i + 1) * 2048] for i in range(pairs))
    return np.stack([C.decode(left), C.decode(right)], 1)


def resample(x, up=6, down=7, taps=48):
    """x (n, channels) at up / down its rate: windowed sinc, its cut below the
    lower Nyquist."""
    import numpy as np
    n_out = len(x) * up // down
    cut = 0.92 * min(1.0, up / down)                      # of the input's Nyquist
    half = taps // 2
    pad = np.concatenate([np.zeros((half, x.shape[1])), x.astype(np.float64), np.zeros((half + 1, x.shape[1]))])
    out = np.empty((n_out, x.shape[1]))
    for p in range(up):                                   # outputs up * m + p share their offset
        t0 = p * down / up
        base, frac = int(t0), t0 - int(t0)
        k = np.arange(-half + 1, half + 1)
        d = k - frac
        h = cut * np.sinc(cut * d) * (0.5 + 0.5 * np.cos(np.pi * d / (half + 0.5)))
        h /= h.sum()
        idx = np.arange(p, n_out, up)
        m = idx // up
        starts = m * down + base + half - half + 1       # position of k = -half + 1 in pad
        for c in range(x.shape[1]):
            win = np.lib.stride_tricks.sliding_window_view(pad[:, c], len(k))
            out[idx, c] = win[starts] @ h
    return np.clip(np.round(out), -32768, 32767).astype(np.int16)


def budgets(frames):
    """Each frame's video sectors (6 or 7: 7 of every 8 sectors, at FPS)."""
    share = SECTORS_A_SECOND / FPS * VIDEO_A_GROUP / GROUP
    return [int((f + 1) * share) - int(f * share) for f in range(frames)]


def bcd(n): return (n // 10) << 4 | n % 10


def sector(sub, data):
    """A 2 352-byte Mode 2 sector: its position left at 0 (the game's reader
    serves it where it plays it), no EDC / ECC (not checked)."""
    head = b'\0' + b'\xff' * 10 + b'\0' + bytes(3) + b'\x02'
    return head + sub + sub + data.ljust(2352 - 24, b'\0')


def weave(frames, xa_sectors, w, h):
    """The movie's sectors: video sectors with their headers, a sound sector
    every 8."""
    video = []
    for number, (frame, count) in enumerate(frames, 1):
        head8 = frame[:8]
        for chunk in range(count):
            part = frame[chunk * PAYLOAD:(chunk + 1) * PAYLOAD]
            header = struct.pack('<HHHHIIHH', 0x0160, 0x8001, chunk, count, number, len(frame), w, h) + head8 + bytes(4)
            video.append(header + part.ljust(PAYLOAD, b'\0'))
    out, k, sound = [], 0, 0
    eof_sound = (len(video) + VIDEO_A_GROUP - 1) // VIDEO_A_GROUP
    while k < len(video):
        for v in video[k:k + VIDEO_A_GROUP]:
            out.append(sector(bytes([1, 1, 0x48, 0]), v))
        k += VIDEO_A_GROUP
        data = xa_sectors[sound] if sound < len(xa_sectors) else bytes(2304)
        sound += 1
        sub = bytes([1, 1, 0x64 | (0x80 if sound == eof_sound else 0), 0x01])
        out.append(sector(sub, data))
    return out


def convert(disc, out, tool, work):
    import numpy as np
    raw = disc_region(disc)
    if raw is None:
        raise ValueError(f'{disc}: Unknown\'s ending was not found on it (not Tekken Tag Tournament USA for PS2?)')
    video, sound = demux(raw)
    (work / 'movie.m2v').write_bytes(video)
    pcm = resample(sound_pcm(sound))
    pcm = np.concatenate([np.zeros((int(SOUND_DELAY * XA_HZ), 2), np.int16), pcm])
    (work / 'sound.pcm').write_bytes(pcm.tobytes())
    pictures = video.count(b'\0\0\1\0')
    frames = int(pictures * FPS * SOURCE_RATE[1] / SOURCE_RATE[0])
    shares = budgets(frames)
    (work / 'budgets.txt').write_text(''.join(f'{n * PAYLOAD}\n' for n in shares))
    subprocess.run([str(tool), 'video', work / 'movie.m2v', work / 'movie.frames', *map(str, SOURCE_RATE), str(FPS),
                    str(WIDTH), str(HEIGHT), work / 'budgets.txt'], check=True)
    subprocess.run([str(tool), 'xa', work / 'sound.pcm', work / 'sound.xa'], check=True)
    data, frames_out, at = (work / 'movie.frames').read_bytes(), [], 0
    while at < len(data):
        n = struct.unpack_from('<I', data, at)[0]
        frames_out.append((data[at + 4:at + 4 + n], shares[len(frames_out)]))
        at += 4 + n
    xa = (work / 'sound.xa').read_bytes()
    xa_sectors = [xa[i:i + 2304] for i in range(0, len(xa), 2304)]
    sectors = weave(frames_out, xa_sectors, WIDTH, HEIGHT)
    out.write_bytes(b''.join(sectors))
    played = len(frames_out) - EXTRA_FRAMES
    print(f'{out.name}: {len(frames_out)} frames ({played} played), {len(sectors)} sectors, '
          f'{len(pcm) / XA_HZ:.2f} s of sound')
    return {'frames': played, 'sectors': len(sectors), 'width': WIDTH, 'height': HEIGHT}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('disc', type=Path)
    ap.add_argument('out', type=Path)
    ap.add_argument('--tool', type=Path, required=True, help='tools/ps2/ttt_fmv.c built')
    a = ap.parse_args(argv)
    with tempfile.TemporaryDirectory() as work:
        convert(a.disc, a.out, a.tool, Path(work))


if __name__ == '__main__':
    try: main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f'TTT movie failed: {error}', file=sys.stderr); sys.exit(1)
