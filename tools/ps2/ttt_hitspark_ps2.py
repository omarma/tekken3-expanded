#!/usr/bin/env python3
"""The fighters' PS2 strong-hit effects, read on your Tekken Tag Tournament
(USA) PS2 disc (SLUS-20001) and converted to TTT Hitspark's 64 x 64 packs.

    python tools/ps2/ttt_hitspark_ps2.py --ttt-disc DISC --out DIR
    python tools/ps2/ttt_hitspark_ps2.py --ttt-disc DISC --sheet SHEET.png

Made by ttt_laser_install.py with the lasers (the PS2 EFFECTS content, TIPS
section 164); this file alone writes them for a check.

On the PS2 each Mishima has his own strong-hit animation, and Unknown hers
(a ghostly screaming face that comes apart in purple lightning; the same
bytes in her two costumes, F33): 128 x 128 4-bit
images, each with its own 16-colour palette (the colours fade from one to
the next), one image a frame (the hit spark study).
In TEKKEN.BIN the set is one run of 0x2100-byte GS uploads (image, then
palette), which runs on across the table's file boundaries: it is read by
its place in TEKKEN.BIN, not in one file. Its head (the set's table and the
top of image 0) is stored compressed, in a format not read here: image 0 is
left out and the animation starts on image 1 (Jin 29 images, Heihachi 33,
Kazuya and Devil 37, Unknown 34). Each set is checked by sha256: another version of the
disc is refused. Unknown's set (35 images, 1.. read) lies whole in her
costume 1 file.

Conversion: each 2 x 2 block keeps its brightest texel (the image's own
palette), which keeps the PS2's one-texel lightning strokes; colours 8 -> 5
bits with the STP bit (the PS1's additive mode blends only texels that have
it), black transparent. The Mishima at most 32 images (the engine reads the
frame from the game's UV, 2 x 16 cells): Heihachi's, Kazuya's and Devil's
last, the palest, go. Unknown keeps her 34 (LONG, design choice, F33):
past the game's cells the engine takes the sprite's age. Angel's (on the PS2 the same as Devil's)
is Devil's with gold palettes (ttt_laser_install.gold, as her laser).

The other fighters' (F48) are read whole from their fighter's file
instead, found by the program's costume table (ttt_models). The
first sector of such a file is scrambled on the disc, each 32-bit word XORed
with a generator k' = 0x071C3AB9 k + 0x3941 whose seed the first two words
give (a count and the size of its table); then nested tables [count, (offset,
size) x count]. Section 0 is the strong-hit effect: its image sets (GS
uploads, image then palette) and its layers, each a 0x38-byte header (frames,
a quad, animated or not, its set) then five floats a frame: x, y, z, scale,
transparency. A file with a breath, a laser or weapons holds several effects
there: the strong hit's is the first.

Lei's, Mokujin's, Ganryu's and Tetsujin's (LAYERED) are one animated layer:
frame t draws image t, the last one held, from the first frame with a scale;
the layer's transparency and the fighter's light (LIGHT) go into the frame's
palette, and the frames past the last image are that image again (up to the
engine's 35: MOST_LONG). Mokujin's leaves and Ganryu's rocks are not light:
their palettes carry an alpha, their background is not black, and the PS2
program blends them over the scene where it adds every other effect to it.
The PS1 has one bit a texel: a palette entry is opaque from 3/4 of alpha,
half-transparent from 1/4 (BLENDED: the engine blends such a pack half and
half, not additively), nothing below; each 2 x 2 block keeps its most opaque
texel.

The others (COMPOSED) are several layers: an animation and tens of particles
that fly from the hit, or particles only (Xiaoyu, Eddy). The pack holds the
images the layers show, 64 x 64 (a 256-colour image reduced to 16 colours),
each in its own palette; a second file, <Name>-PS2-hitlayers.hfl, gives each
layer's place, size, light and image frame by frame (composed_files), as the
PS2 program draws that fighter's effect (DRAWN).

Pack (the engine's .hfx, src/tekken3_hit_effects.c): 'HFX6', u16 version 1,
images n, side 64, palettes n, flags 1 (the palettes fade it) + 2 (BLENDED)
+ 4 (LAYERS: drawn from its .hfl), 0; n palettes of 16 colours; n images of
64 lines of 32 bytes (the left texel in the low nibble).
"""
from __future__ import annotations

import argparse
import hashlib
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/ps2'))
import ttt_disc  # noqa: E402
import ttt_models  # noqa: E402

STRIDE, IMAGE, SIDE, MOST = 0x2100, 128 * 128 // 2, 64, 32
MOST_LONG = 35                          # the engine's most (src/tekken3_hit_effects.c PS2_HFX_MOST)
PALETTE_FADE, BLENDED, LAYERS = 1, 2, 4  # the pack's flags
OPAQUE, HALF = 0.75, 0.25               # a palette entry's alpha from which it is opaque, half-transparent
TINY = 0.05                             # a layer's scale under which the frame shows nothing (its quad is 100 x the scale wide)
SCRAMBLE_A, SCRAMBLE_C = 0x071C3AB9, 0x3941
PSMT4, PSMCT32 = 0x14, 0x00
LONG = {'Unknown': 34}                  # sets kept past MOST (the engine takes up to 35: src/tekken3_hit_effects.c PS2_HFX_MOST)
PALETTE_AT = IMAGE + 96                 # the palette's 64 bytes, after its upload header
# name: (TEKKEN.BIN file, where image 1's pixels are in it, images 1.., sha256 of their pixels and palettes)
SETS = {
    'Jin': (393, 0xe2f0, 29,
                 '44766ecc967c0186d60276d7bf7515dafcac2eeedebf498c5605f27a23a9f76e'),
    'Heihachi': (441, 0x135b10, 33,
                 '2fa6f4134486a488ec6b0000899bd2d07ca0781aa55aa0931bf88ab707f2c43b'),
    'Kazuya': (510, 0x47330, 37,
                 '1d4eaecc4161eb85bbe3d36edec8c030f67eccd7574f7169d422f6fec08d5b81'),
    'Devil': (585, 0x166350, 37,
                 'bc2f87380aaeea62ad0be7e54747c05c762cf7d2624c50510116daa802994f69'),
    # Unknown's costume 1 file (its data: file 693 of the F29 count); costume 2 has the same set.
    'Unknown': (615, 0x35b30, 34,
                'eb5020561b9686337eb2b2e0ce9bd9b581f6781841bf7da60543b1ae53e3dc76'),
}
# Read whole from the fighter's file: name: (character, costume, sha256 of the frames read: pixels, palettes, transparency)
LAYERED = {
    'Lei': (2, 0, '77d55731f987d5e848f0abd3cd16e4521fb2c6c17ea46a0eb708da6b411d41f7'),
    'Mokujin': (15, 2, '9ac51f8726d5a0b2b89f81fbbe8e4ea5c3469a0dbaa408c004f8cb1db8297478'),
    'Ganryu': (27, 0, 'adf08a016702f560373f5d3e8414bde840a5d365dcf5490acd8577c3d60a5cbe'),
    'Tetsujin': (15, 0, '3345780ea36f4638184359ff12a841ee2fc218b10318b53ce83648f3133da58d'),
}
# Effects of several layers, an animation and the particles around it (or particles only), read whole from the
# fighter's file: name: (character, costume, sha256 of the sets and layers read). Panda's is in Kuma's second
# costume; Alex's is Roger's.
COMPOSED = {
    'Paul':       ( 0, 0, 'bd0a9bb6efcf81f74b0e94800229907ee53847ba3dfd9d1bc721561afacc640e'),
    'Law':        ( 1, 0, '6b77c565971e9a894acfb2246b24e72ddad189bd039d021643d25399da8e6efe'),
    'King':       ( 3, 0, 'dca2f49a0889fda2bcd4104071d24352533385d0f52ccfa0dd675dadc333f611'),
    'Yoshimitsu': ( 4, 0, 'f381fc4f8e793ea56415913b450fb5d767ff9c1c41f3b1ab14d8c9a4ca8597e2'),
    'Nina':       ( 5, 0, '3960ea62c734b9a2d315056b013217c67ca828c4e16ccdad36d1ab0494cb112f'),
    'Hwoarang':   ( 6, 0, 'af645018fd3bd260444beac5d0b8b845e1b779c4bb8f33642361001d8753078c'),
    'Xiaoyu':     ( 7, 0, '30e0484500a166b1253e8ef10ca172f06f999fe3ec8ebc1003bf5c06657613fa'),
    'Eddy':       ( 8, 0, '070af4847d83377ec87659b231f739c784b3711b56df5ab0946ff52175294fe0'),
    'Julia':      (10, 0, '589b20c68b7158f3c8174eb05862da378d65e8af1c37e3bb1340cdc3a004dc4a'),
    'Kuma':       (11, 0, '2e6776d7e553b56ae12981307d6d68272af6e07fd7750ebbc5dccb37f202ad0f'),
    'Panda':      (11, 1, '23b29c362c89ded5e192a6582a880dafe3d04562ca953c0dd0f34b5923a8a77b'),
    'Bryan':      (12, 0, '1cd9cbe6e9bf22262ab88075996d2456b206806cf2cf23c4866fd56897858dfd'),
    'Ogre':       (14, 0, '3e70f063561fe37e5688789972886b8bf620406fcfa41d263a4b6552a3806166'),
    'Gunjack':    (16, 0, '7cca6775e7c969fb1a2a913d5148f15e22249f25e8867b9b1054a5a2a03a267d'),
    'Roger':      (17, 0, 'da5092b6385e21c1529d039c57f8fc7ff497d9a8f93f621de2c4b16cbc64e8bf'),
    'Alex':       (17, 1, 'da5092b6385e21c1529d039c57f8fc7ff497d9a8f93f621de2c4b16cbc64e8bf'),
    'Anna':       (18, 0, 'bf6ccb3c58fc8a7423211add5a470673f72ba042e34b2dd1385438273a7dfd6e'),
    'Trueogre':   (20, 0, '6771131f311939d1fda8d35082a826f3d348ac58014c7d2cd531d3e6c145a745'),
    'Jack2':      (21, 0, '471871d12724e09451ba222faa92ce5e27545e5b477d83a0a7b1f54d3b5868b1'),
    'Pjack':      (22, 0, 'b56d40aa02bd3b7298e2c3f45d86560dd0efa92e3cb6eb96eb828bcb656fec41'),
    'Michelle':   (23, 0, '5c2543d8e918128cab7e06c0cfc39c768e49609c954e936c9edb45824a116f87'),
    'Wang':       (24, 0, 'd38327353309af5ff888331e2e02d8aae7cce0a49f6a8e7e393a6cc6b723313a'),
    'Lee':        (25, 0, '213f135f1cf636ce908c5322a6b6300a75be031e2affedf014d94f77ac0d7d96'),
    'Armorking':  (26, 0, 'cfbfc633d2f2285a619f97b59a46632136a24f89e06ce1702914319cf74029c9'),
    'Kunimitsu':  (28, 0, '0f6adac17e74c58139cf6c6c70d79d6063bd55a3a156ce1182d9684f2ccf30c5'),
    'Jun':        (30, 0, 'c72f4fe36555688485bc7a1e7122efaeb43231c6e300f2684c8d787127852ab8'),
    'Bruce':      (31, 0, '4a7c23df4085eaa77b111036c67fc3900684d629612bdfac0a7050205f69cc2b'),
    'Baek':       (32, 0, 'a68cc64a8056dc5d8fa5e183c973f595863eedb8dbee0d1924a1da55e7c927c9'),
}
PSMT8 = 0x13
# How the PS2 program draws each fighter's effect (its table of 36 entries, and the routines Paul, Nina, Anna, Roger,
# Xiaoyu, Eddy, Jin and Jun have of their own): what multiplies the layers' places, the light of a frame without
# transparency (128: the image as it is, 255 twice as bright), what divides the squares' size (one number, or a still
# layer's then an animated one's), and how an animated layer goes through its images while it is not wholly
# transparent: HELD on the last one, in a LOOP, or one frame BEFORE (Paul and Jun start on image 0).
HELD, LOOP, BEFORE = range(3)
DRAWN = {
    'Paul': (1.5, 128, (1600, 800), BEFORE), 'Law': (2.099, 212, 504, HELD), 'King': (6.999, 227, 136, HELD),
    'Yoshimitsu': (2.149, 151, 536, HELD), 'Nina': (8.349, 204, 184, LOOP), 'Hwoarang': (1.199, 167, 376, HELD),
    'Xiaoyu': (2.0, 128, 300, HELD), 'Eddy': (1.5, 128, 400, HELD), 'Julia': (1.999, 110, 192, HELD),
    'Kuma': (3.499, 134, 124, HELD), 'Panda': (3.499, 156, 124, HELD), 'Bryan': (2.999, 193, 196, HELD),
    'Ogre': (1.399, 248, 213, HELD), 'Gunjack': (2.899, 134, 240, HELD), 'Roger': (1.299, 121, 536, LOOP),
    'Alex': (1.299, 121, 536, LOOP), 'Anna': (8.149, 234, 176, LOOP), 'Trueogre': (2.349, 223, 140, HELD),
    'Jack2': (2.449, 137, 208, HELD), 'Pjack': (2.799, 197, 220, HELD), 'Michelle': (1.749, 100, 208, HELD),
    'Wang': (2.999, 135, 220, HELD), 'Lee': (1.999, 178, 544, HELD), 'Armorking': (6.999, 128, 136, HELD),
    'Kunimitsu': (1.849, 164, 436, HELD), 'Jun': (1.5, 128, (800, 400), BEFORE), 'Bruce': (2.999, 180, 192, HELD),
    'Baek': (0.999, 137, 420, HELD),
}
# The same light for the effects of one animation (LAYERED): Mokujin's and Ganryu's, blended, are that much more opaque.
LIGHT = {'Lei': 157, 'Mokujin': 202, 'Ganryu': 233, 'Tetsujin': 255}
# A layer's square is SIDE_UNITS x its scale / its fighter's divisor wide, in the fighters' units: Armor King's
# animation 902 at scale 1.446 (150 pixels on the PS2's screen, where his particles' places, x 6.999, take 0.166
# pixel a unit).
SIDE_UNITS = 84870
NO_IMAGE = 0xFF                         # a frame of a layer that shows nothing
NOT_FOUND = "the PS2 strong-hit effects were not found, the fighters keep TTT1's"


def clear(data: bytes) -> bytes:
    """A fighter's file with its first sector unscrambled; ValueError if it is not one."""
    d0, d1 = struct.unpack_from('<2I', data)
    for count in range(1, 64):
        k = d0 ^ count
        if d1 ^ ((SCRAMBLE_A * k + SCRAMBLE_C) & 0xFFFFFFFF) != (8 + 8 * count + 15) // 16 * 16: continue
        words = list(struct.unpack_from('<512I', data))
        for i in range(512):
            words[i] ^= k
            k = (SCRAMBLE_A * k + SCRAMBLE_C) & 0xFFFFFFFF
        return struct.pack('<512I', *words) + data[2048:]
    raise ValueError('not a fighter file')


def table(data: bytes, at: int):
    """[(place, size)] of the table at `at`, the places from the start of DATA."""
    count = struct.unpack_from('<I', data, at)[0]
    if not 0 < count < 512: raise ValueError(f'a table of {count} at {at:#x}')
    return [(at + o, n) for o, n in (struct.unpack_from('<2I', data, at + 4 + 8 * i) for i in range(count))]


def upload(data: bytes, at: int):
    """(format, width, height, pixels, end) of the GS upload at `at`."""
    if data[at:at + 16] != ttt_disc.AD_TAG: raise ValueError(f'no GS upload at {at:#x}')
    regs = {struct.unpack_from('<Q', data, at + 24 + 16 * r)[0]: struct.unpack_from('<Q', data, at + 16 + 16 * r)[0] for r in range(4)}
    size = 16 * (struct.unpack_from('<Q', data, at + 80)[0] & 0x7FFF)
    blit, rect = regs.get(ttt_disc.BITBLTBUF, 0), regs.get(ttt_disc.TRXREG, 0)
    return blit >> 56 & 0x3F, rect & 0xFFF, rect >> 32 & 0xFFF, data[at + 96:at + 96 + size], at + 96 + size


def effect(data: bytes):
    """A fighter file's strong-hit effect when it is one animated layer: ([(pixels, palette)], [(scale,
    transparency) a frame]). ValueError for another shape (several layers: particles)."""
    data = clear(data)
    (sets_at, _), (layers_at, _) = table(data, table(data, 0)[0][0])[:2]
    sets, layers = table(data, sets_at), table(data, layers_at)
    if len(sets) != 1 or len(layers) != 1: raise ValueError(f'{len(sets)} sets, {len(layers)} layers')
    images = []
    for at, _ in table(data, sets[0][0]):
        psm, w, h, pixels, end = upload(data, at)
        cpsm, cw, ch, palette, _ = upload(data, end)
        if (psm, w, h, cpsm, cw * ch) != (PSMT4, 128, 128, PSMCT32, 16): raise ValueError('not 128 x 128, 16 colours')
        images.append((pixels, palette))
    at, size = layers[0]
    count = struct.unpack_from('<I', data, at)[0]
    animated, which = struct.unpack_from('<2H', data, at + 0x34)
    if not animated & 1 or which or size < 0x38 + 20 * count: raise ValueError('not an animated layer')
    return images, [struct.unpack_from('<5f', data, at + 0x38 + 20 * f)[3:] for f in range(count)]


def frames(images, keys, most=MOST_LONG):
    """[(pixels, palette, transparency)] of the frames the game shows, at most `most`."""
    out = [(*images[min(t, len(images) - 1)], fade) for t, (scale, fade) in enumerate(keys) if scale > TINY and fade < 1]
    return out[:most]


def layered_digest(shown) -> str:
    return hashlib.sha256(b''.join(px + pal + struct.pack('<f', fade) for px, pal, fade in shown)).hexdigest()


def layered(disc: Path):
    """{name: frames} of LAYERED on DISC; ttt_disc.DiscError on another disc."""
    out = {}
    try:
        with ttt_disc.Disc(disc) as d:
            models = ttt_models.Models(d)
            for name, (character, costume, _) in LAYERED.items():
                out[name] = frames(*effect(models.read(345 + 3 * models.model(character, costume))))
    except ttt_disc.DiscError as error:
        raise ttt_disc.DiscError(f'{error}: not Tekken Tag Tournament USA (SLUS-20001) for PS2. {NOT_FOUND}') from None
    except (OSError, ValueError, IndexError, struct.error) as error:
        raise ttt_disc.DiscError(f'{disc}: unreadable ({error}). {NOT_FOUND}') from None
    for name, shown in out.items():
        want = LAYERED[name][2]
        if want and layered_digest(shown) != want:
            raise ttt_disc.DiscError(f'{disc}: not Tekken Tag Tournament USA (SLUS-20001) for PS2 '
                                     f"({name}'s effect differs). {NOT_FOUND}")
    return out


def alphas(palette: bytes, fade: float = 0.0, light: int = 128):
    """Each palette entry's opacity, 0..1 (the GS's 0x80 is 1), under the layer's transparency and its fighter's light."""
    return [min(palette[4 * i + 3] / 128 * (1 - fade) * light / 128, 1.0) for i in range(16)]


def is_blended(shown) -> bool:
    """The set's palettes carry an alpha (more than off and full): it is not light."""
    return len({pal[4 * i + 3] for _, pal, _ in shown for i in range(16)}) > 2


def blended_colour15(rgb, alpha: float) -> int:
    """A palette entry of a blended pack: opaque (no STP bit, never the PS1's transparent 0), half-transparent
    (STP), or nothing."""
    if alpha < HALF: return 0
    r, g, b = (min(31, (c + 4) >> 3) for c in rgb)
    v = r | g << 5 | b << 10
    return v | 0x8000 if alpha < OPAQUE else v or 1


def layered_hfx(shown, light: int = 128) -> bytes:
    """The .hfx of a layered effect's frames: the layer's transparency, and its fighter's `light` (128: the image as
    it is), in each frame's palette."""
    import ttt_laser_install as laser
    blended = is_blended(shown)
    head = b'HFX6' + struct.pack('<6H', 1, len(shown), SIDE, len(shown), PALETTE_FADE | (BLENDED if blended else 0), 0)
    palettes, pictures = b'', b''
    for pixels, palette, fade in shown:
        rgb = colours(palette)
        if blended:
            alpha = alphas(palette, fade, light)
            palettes += struct.pack('<16H', *(blended_colour15(c, a) for c, a in zip(rgb, alpha)))
            pictures += shrink(pixels, rgb, alpha)
        else:
            lit = [tuple(min(255, int(v * (1 - fade) * light / 128 + 0.5)) for v in c) for c in rgb]
            palettes += struct.pack('<16H', *(laser.colour15(*c) for c in lit))
            pictures += shrink(pixels, lit)
    return head + palettes + pictures


def effect_at(data: bytes) -> int:
    """Where the strong-hit effect is in a clear fighter file: section 0, or the first of the effects it holds (a
    fighter with a breath, a laser or weapons has others after it)."""
    at = table(data, 0)[0][0]
    first = table(data, at)[0][0]                  # the effect's sets, or the first effect
    inner = table(data, first)[0][0]               # a set, or that effect's sets
    try: one = data[table(data, inner)[0][0]:][:16] == ttt_disc.AD_TAG
    except (ValueError, struct.error, IndexError): one = False
    return at if one else first


def composed_effect(data: bytes):
    """A fighter file's strong-hit effect, whatever its shape: (sets, layers). A set: [(side, colours, pixels,
    palette)], side 64 or 128, colours 16 or 256, the pixels one index a byte, the palette RGBA in index order. A
    layer: (animated, set, [(x, y, z, scale, transparency) a frame])."""
    data = clear(data)
    (sets_at, _), (layers_at, _) = table(data, effect_at(data))[:2]
    sets = []
    for set_at, _ in table(data, sets_at):
        images = []
        for at, _ in table(data, set_at):
            psm, w, h, pixels, end = upload(data, at)
            cpsm, cw, ch, palette, _ = upload(data, end)
            if w != h or w not in (64, 128) or cpsm != PSMCT32 or (psm, cw * ch) not in ((PSMT4, 16), (PSMT8, 256)):
                raise ValueError(f'a {w} x {h} image of format {psm:#x}, {cw * ch} colours')
            if psm == PSMT4:
                pixels = bytes(v for b in pixels[:w * h // 2] for v in (b & 15, b >> 4))
            else:
                # The GS stores a 256-colour palette with entries 8..15 and 16..23 of each 32 exchanged.
                order = [i if (i >> 3 & 3) in (0, 3) else i ^ 0x18 for i in range(256)]
                palette = b''.join(palette[4 * i:4 * i + 4] for i in order)
            images.append((w, cw * ch, pixels[:w * h], palette[:4 * cw * ch]))
        sets.append(images)
    layers = []
    for at, size in table(data, layers_at):
        count = struct.unpack_from('<I', data, at)[0]
        animated, which = struct.unpack_from('<2H', data, at + 0x34)
        if which >= len(sets) or size < 0x38 + 20 * count: raise ValueError(f'a layer of {count} frames on set {which}')
        layers.append((animated & 1, which, [struct.unpack_from('<5f', data, at + 0x38 + 20 * f) for f in range(count)]))
    return sets, layers


def composed_digest(sets, layers) -> str:
    h = hashlib.sha256()
    for images in sets:
        for _, _, pixels, palette in images: h.update(pixels + palette)
    for animated, which, keys in layers:
        h.update(struct.pack('<2H', animated, which) + b''.join(struct.pack('<5f', *k) for k in keys))
    return h.hexdigest()


def composed(disc: Path):
    """{name: (sets, layers)} of COMPOSED on DISC; ttt_disc.DiscError on another disc."""
    out = {}
    try:
        with ttt_disc.Disc(disc) as d:
            models = ttt_models.Models(d)
            for name, (character, costume, _) in COMPOSED.items():
                out[name] = composed_effect(models.read(345 + 3 * models.model(character, costume)))
    except ttt_disc.DiscError as error:
        raise ttt_disc.DiscError(f'{error}: not Tekken Tag Tournament USA (SLUS-20001) for PS2. {NOT_FOUND}') from None
    except (OSError, ValueError, IndexError, struct.error) as error:
        raise ttt_disc.DiscError(f'{disc}: unreadable ({error}). {NOT_FOUND}') from None
    for name, found in out.items():
        want = COMPOSED[name][2]
        if want and composed_digest(*found) != want:
            raise ttt_disc.DiscError(f'{disc}: not Tekken Tag Tournament USA (SLUS-20001) for PS2 '
                                     f"({name}'s effect differs). {NOT_FOUND}")
    return out


def sixteen(pixels: bytes, palette: bytes):
    """A 256-colour image in 16: (indices, [rgb]). Entry 0 is black (light that adds nothing); the other 15 by a
    median cut of the colours used, each weighted by its texels, the same on every machine."""
    import ttt_laser_install as laser
    rgb = [tuple(palette[4 * i:4 * i + 3]) for i in range(256)]
    count = {}
    for i in pixels:
        if laser.colour15(*rgb[i]): count[rgb[i]] = count.get(rgb[i], 0) + 1
    boxes = [sorted(count)] if count else []
    while len(boxes) < 15:
        best = None
        for b, box in enumerate(boxes):
            if len(box) < 2: continue
            spans = [max(c[k] for c in box) - min(c[k] for c in box) for k in range(3)]
            score = (max(spans) * sum(count[c] for c in box), -b)
            if best is None or score > best[0]: best = (score, b, spans.index(max(spans)))
        if best is None: break
        _, b, axis = best
        box = sorted(boxes[b], key=lambda c: (c[axis], c))
        half, run, cut = sum(count[c] for c in box) / 2, 0, 1
        for k, c in enumerate(box[:-1], 1):
            run += count[c]
            cut = k
            if run >= half: break
        boxes[b:b + 1] = [box[:cut], box[cut:]]
    chosen, index = [(0, 0, 0)], {}
    for box in boxes:
        weight = sum(count[c] for c in box)
        chosen.append(tuple(int(sum(c[k] * count[c] for c in box) / weight + 0.5) for k in range(3)))
        for c in box: index[c] = len(chosen) - 1
    chosen += [(0, 0, 0)] * (16 - len(chosen))
    return bytes(index.get(rgb[i], 0) for i in pixels), chosen


def cell(side: int, colours: int, pixels: bytes, palette: bytes):
    """An image of a set as the pack holds it: (64 x 64 packed 4-bit indices, 16 15-bit colours), light added to
    the scene."""
    import ttt_laser_install as laser
    if colours == 256: pixels, rgb = sixteen(pixels, palette)
    else: rgb = [tuple(palette[4 * i:4 * i + 3]) for i in range(16)]
    packed = bytes(pixels[i] | pixels[i + 1] << 4 for i in range(0, len(pixels), 2))
    return shrink(packed, rgb) if side == 128 else packed, struct.pack('<16H', *(laser.colour15(*c) for c in rgb))


def light_of(fade: float, full: int) -> int:
    """A frame's light, 0..255 (128: the image as it is), from its transparency and the fighter's full light."""
    return max(0, min(255, int((1 - fade) * full + 0.5)))


def images_shown(keys, count: int, rule: int):
    """The image an animated layer shows at each frame: the PS2 program steps it on every frame that is not wholly
    transparent."""
    out, seen = [], 0
    for key in keys:
        before = seen
        if key[4] < 1: seen += 1
        out.append(min(before, count - 1) if rule == BEFORE else seen % count if rule == LOOP else min(seen, count - 1))
    return out


def composed_files(sets, layers, drawn, most=MOST_LONG):
    """(the .hfx, the .hfl) of an effect of several layers, `drawn` its fighter's entry of DRAWN. The pack: the
    images its layers show, the longest animation first, each in its own palette, at most `most` (an animation too
    long drops images evenly, the image before held). The layers: for each frame its place from the hit (x, y up,
    z ahead of the attacker, the fighters' units), the side of its square, its light (128: the image as it is) and
    its image in the pack.

    .hfl: 'HFL1', u16 version 1, layers, frames of the longest, 0; a layer: u16 frames, 0, then a frame: s16 x, y,
    z, u16 side, u8 light, u8 image (NO_IMAGE: nothing)."""
    reach, full, divisor, rule = drawn
    still, moving = divisor if isinstance(divisor, tuple) else (divisor, divisor)
    for images in sets:
        if len({palette[4 * i + 3] for _, _, _, palette in images for i in range(len(palette) // 4)}) > 2:
            raise ValueError('a set with an alpha: not light')
    side = lambda animated, key: min(65535, int(SIDE_UNITS * key[3] / (moving if animated else still) + 0.5))
    shown = lambda animated, key: key[3] > 0 and light_of(key[4], full) > 0 and side(animated, key) > 0
    image_of = lambda animated, which, keys: images_shown(keys, len(sets[which]), rule) if animated else [0] * len(keys)
    used = {}
    for animated, which, keys in layers:
        used.setdefault(which, set()).update(i for i, key in zip(image_of(animated, which, keys), keys) if shown(animated, key))
    used = {which: sorted(images) for which, images in used.items() if images}
    order = sorted(used, key=lambda which: (-len(used[which]), which))
    excess = sum(len(v) for v in used.values()) - most
    held = {}                                     # (set, image) -> the image shown in its place
    if excess > 0:
        longest = used[order[0]]
        keep = len(longest) - excess
        if keep < 2: raise ValueError('too many images')
        kept = sorted({longest[int(k * (len(longest) - 1) / (keep - 1) + 0.5)] for k in range(keep)})
        for image in longest: held[(order[0], image)] = max((k for k in kept if k <= image), default=kept[0])
        used[order[0]] = kept
    place = {}
    for which in order:
        for image in used[which]: place[(which, image)] = len(place)
    palettes, pictures = b'', b''
    for which, image in place:
        picture, palette = cell(*sets[which][image])
        pictures += picture
        palettes += palette
    pack = b'HFX6' + struct.pack('<6H', 1, len(place), SIDE, len(place), LAYERS, 0) + palettes + pictures
    body, count, length = b'', 0, 0
    whole = lambda v: max(-32768, min(32767, int(v * reach + (0.5 if v >= 0 else -0.5))))
    for animated, which, keys in layers:
        frames = max((t + 1 for t, key in enumerate(keys) if shown(animated, key)), default=0)
        if not frames: continue
        body += struct.pack('<2H', frames, 0)
        for key, image in zip(keys[:frames], image_of(animated, which, keys)):
            x, y, z, _, fade = key
            body += struct.pack('<3hH2B', whole(x), whole(y), whole(z), side(animated, key), light_of(fade, full),
                                place[(which, held.get((which, image), image))] if shown(animated, key) else NO_IMAGE)
        count += 1
        length = max(length, frames)
    return pack, b'HFL1' + struct.pack('<4H', 1, count, length, 0) + body


def read_set(d: ttt_disc.Disc, tekken: ttt_disc.TekkenBin, name: str):
    """[(pixels, 64 palette bytes)] of `name`'s images 1.. from TEKKEN.BIN."""
    entry, offset, count, _ = SETS[name]
    at = tekken.entries[entry][0] * 2048 + offset
    size = (count - 1) * STRIDE + PALETTE_AT + 64
    data = d.read(tekken.lba + at // 2048, size + 2048)[at % 2048:at % 2048 + size]
    return [(data[k * STRIDE:k * STRIDE + IMAGE], data[k * STRIDE + PALETTE_AT:k * STRIDE + PALETTE_AT + 64])
            for k in range(count)]


def digest(images) -> str:
    return hashlib.sha256(b''.join(p + c for p, c in images)).hexdigest()


def sets(disc: Path):
    """{name: images} on DISC; ttt_disc.DiscError on another disc."""
    try:
        with ttt_disc.Disc(disc) as d:
            tekken = ttt_disc.TekkenBin(d)
            out = {name: read_set(d, tekken, name) for name in SETS}
    except ttt_disc.DiscError as error:
        raise ttt_disc.DiscError(f'{error}: not Tekken Tag Tournament USA (SLUS-20001) for PS2. {NOT_FOUND}') from None
    except (OSError, struct.error) as error:
        raise ttt_disc.DiscError(f'{disc}: unreadable ({error}). {NOT_FOUND}') from None
    for name, images in out.items():
        want = SETS[name][3]
        if want and digest(images) != want:
            raise ttt_disc.DiscError(f'{disc}: not Tekken Tag Tournament USA (SLUS-20001) for PS2 '
                                     f"({name}'s set differs). {NOT_FOUND}")
    return out


def colours(palette: bytes):
    return [tuple(palette[4 * i:4 * i + 3]) for i in range(16)]


def shrink(pixels: bytes, palette, alpha=None) -> bytes:
    """128 x 128 -> 64 x 64 indices, each 2 x 2 block's brightest texel (with `alpha`, a blended set: its most
    opaque one, the brightest of them), packed."""
    luma = [0.299 * r + 0.587 * g + 0.114 * b for r, g, b in palette]
    if alpha: luma = [1000 * round(a, 3) + v / 256 for a, v in zip(alpha, luma)]
    row = lambda y: [v for b in pixels[y * 64:y * 64 + 64] for v in (b & 15, b >> 4)]
    out = bytearray()
    for y in range(SIDE):
        top, bottom = row(2 * y), row(2 * y + 1)
        line = [max((top[2 * x], top[2 * x + 1], bottom[2 * x], bottom[2 * x + 1]), key=lambda i: luma[i])
                for x in range(SIDE)]
        out += bytes(line[x] | line[x + 1] << 4 for x in range(0, SIDE, 2))
    return bytes(out)


def hfx(images, recolour=None, most=MOST) -> bytes:
    """The .hfx of a set: one palette an image, at most `most` images."""
    import ttt_laser_install as laser
    images = images[:most]
    head = b'HFX6' + struct.pack('<6H', 1, len(images), SIDE, len(images), 1, 0)
    palettes = b''.join(struct.pack('<16H', *(laser.colour15(*(recolour(*c) if recolour else c))
                                             for c in colours(p))) for _, p in images)
    return head + palettes + b''.join(shrink(px, colours(p)) for px, p in images)


def files(disc: Path):
    """{file name: bytes} of the nine packs (Angel's: Devil's in gold)."""
    import ttt_laser_install as laser
    found = sets(disc)
    out = {f'{name}-PS2-hiteffect64.hfx': hfx(images, most=LONG.get(name, MOST)) for name, images in found.items()}
    out['Angel-PS2-hiteffect64.hfx'] = hfx(found['Devil'], laser.gold)
    for name, shown in layered(disc).items(): out[f'{name}-PS2-hiteffect64.hfx'] = layered_hfx(shown, LIGHT[name])
    for name, found in composed(disc).items():
        out[f'{name}-PS2-hiteffect64.hfx'], out[f'{name}-PS2-hitlayers.hfl'] = composed_files(*found, DRAWN[name])
    return out


def sheet(disc: Path, out: Path):
    """Each set, its PS2 128 x 128 images over their 64 x 64 conversion (x2)."""
    from PIL import Image, ImageDraw
    import ttt_laser_install as laser
    found = sets(disc)
    rows = [(n, i, None) for n, i in found.items()] + [('Angel', found['Devil'], laser.gold)]
    more = layered(disc)
    cols = max([len(i) for _, i, _ in rows] + [len(shown) for shown in more.values()])
    page = Image.new('RGB', (cols * 130 + 70, (len(rows) + len(more)) * 260), (40, 40, 40))
    draw = ImageDraw.Draw(page)
    # The layered effects: each frame as the PS2 blends it over grey (its alpha and the layer's transparency), over
    # its 64 x 64 conversion as the PS1 blends it.
    for r, (name, shown) in enumerate(more.items(), len(rows)):
        blended = is_blended(shown)
        pack = layered_hfx(shown, LIGHT[name])
        draw.text((2, r * 260 + 2), name, fill=(255, 255, 0))
        for k, (px, pal, fade) in enumerate(shown):
            rgb, alpha = colours(pal), alphas(pal, fade, LIGHT[name])
            big = Image.new('RGB', (128, 128)); small = Image.new('RGB', (64, 64))
            mix = (lambda c, a: tuple(int(v * a + 40 * (1 - a)) for v in c)) if blended else (lambda c, a: tuple(min(255, int(v * (1 - fade)) + 40) for v in c))
            big.putdata([mix(rgb[i], alpha[i]) for b in px for i in (b & 15, b >> 4)])
            clut = struct.unpack_from('<16H', pack, 16 + 32 * k)
            def ps1(v):
                c = tuple(((v >> s & 31) << 3) for s in (0, 5, 10))
                if not v: return (40, 40, 40)
                if not blended: return tuple(min(255, x + 40) for x in c)
                return tuple((x + 40) // 2 for x in c) if v & 0x8000 else c
            at = 16 + 32 * len(shown) + k * 2048
            small.putdata([ps1(clut[i]) for b in pack[at:at + 2048] for i in (b & 15, b >> 4)])
            x = 70 + k * 130
            page.paste(big, (x, r * 260))
            page.paste(small.resize((128, 128), Image.NEAREST), (x, r * 260 + 130))
    for r, (name, images, recolour) in enumerate(rows):
        draw.text((2, r * 260 + 2), name, fill=(255, 255, 0))
        for k, (px, p) in enumerate(images[:LONG.get(name, MOST)]):
            pal = [recolour(*c) if recolour else c for c in colours(p)]
            flat = [c for rgb in pal for c in rgb]
            big = Image.frombytes('P', (128, 128), bytes(v for b in px for v in (b & 15, b >> 4)))
            big.putpalette(flat)
            small = Image.frombytes('P', (64, 64), bytes(v for b in shrink(px, colours(p)) for v in (b & 15, b >> 4)))
            small.putpalette(flat)
            x = 70 + k * 130
            page.paste(big.convert('RGB'), (x, r * 260))
            page.paste(small.convert('RGB').resize((128, 128), Image.NEAREST), (x, r * 260 + 130))
    out.parent.mkdir(parents=True, exist_ok=True)
    page.save(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--ttt-disc', type=Path, required=True)
    ap.add_argument('--out', type=Path)
    ap.add_argument('--sheet', type=Path)
    ap.add_argument('--digests', action='store_true', help="print each set's sha256")
    args = ap.parse_args(argv)
    try:
        if args.digests:
            for name, images in sets(args.ttt_disc).items(): print(name, len(images), digest(images))
            for name, shown in layered(args.ttt_disc).items():
                print(name, len(shown), layered_digest(shown), 'blended' if is_blended(shown) else 'light')
            for name, found in composed(args.ttt_disc).items():
                pack, moves = composed_files(*found, DRAWN[name])
                print(name, composed_digest(*found), struct.unpack_from('<H', pack, 6)[0], 'images,',
                      *struct.unpack_from('<2H', moves, 6), 'layers and frames')
        if args.sheet: sheet(args.ttt_disc, args.sheet)
        if args.out:
            args.out.mkdir(parents=True, exist_ok=True)
            for name, data in files(args.ttt_disc).items(): (args.out / name).write_bytes(data)
    except ttt_disc.DiscError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
