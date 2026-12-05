#!/usr/bin/env python3
"""ATRAC3plus decoder (mono), in Python with numpy, for the lines of Tekken: Dark Resurrection.

    python tools/psp/atrac3plus.py IN.at3 OUT.wav

DR's spoken lines (tools/psp/dr_sounds.py replies) are RIFF .at3 files, ATRAC3plus mono
44 100 Hz; the player's install has no ffmpeg, so they are decoded here. This is a port of
FFmpeg's decoder (n7.1: libavcodec/atrac3plus.c, atrac3plusdsp.c, atrac3plusdec.c, atrac.c,
Copyright (c) 2010-2014 Maxim Poliakovski and FFmpeg contributors) restricted to mono channel
units, the only ones DR's lines use. Checked against ffmpeg on the 195 lines of the ISO (TIPS
section 49 decies): same length, float difference at most 4.3e-7, s16 at most 1. Its tables are
in atrac3plus_tables.py.

This file is free software under the GNU Lesser General Public License, version 2.1 or later
(as FFmpeg is): see licenses/LGPL-2.1.txt. Ported and modified by omarma, 2026-10-30.

decode(riff) -> PCM s16 mono (bytes) and its rate; decode_float(riff) -> numpy float array as
ffmpeg's 'fltp' output. Like ffmpeg, every frame of the data chunk is output (2048 samples each),
the encoder delay and the length of the 'fact' chunk are not applied.
"""
import math, struct, sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atrac3plus_tables as T

SUBBANDS, SB_SAMPLES = 16, 128
FRAME_SAMPLES = SUBBANDS * SB_SAMPLES
POWER_COMP_OFF = 15
GUID = bytes.fromhex('bfaa23e958cb7144a119fffa01e4ce62')   # KSDATAFORMAT ATRAC3plus in WAVEFORMATEXTENSIBLE


class Invalid(Exception):
    pass


# ---------------------------------------------------------------- bits and Huffman tables
class Bits:
    """MSB-first reader over one frame; reads past the end give zeros (ffmpeg's padding)."""
    def __init__(self, data):
        self.n = 8 * len(data) + 64
        self.v = int.from_bytes(bytes(data) + bytes(8), 'big')
        self.pos = 0

    def get(self, n):
        if not n: return 0
        self.pos += n
        return (self.v >> (self.n - self.pos)) & ((1 << n) - 1)

    def peek(self, n):
        return (self.v >> (self.n - self.pos - n)) & ((1 << n) - 1)

    def left(self):
        return self.n - 64 - self.pos


class VLC:
    """Canonical code from a codebook (count of codes of length 1..12) and its symbols in order
    (build_canonical_huff + ff_vlc_init_from_lengths)."""
    def __init__(self, cb, xlat):
        lens = [b for b in range(1, 13) for _ in range(cb[b - 1])]
        self.bits = lens[-1]
        self.table = [None] * (1 << self.bits)
        code = 0
        for ln, sym in zip(lens, xlat):
            first = code >> (32 - self.bits)
            for k in range(1 << (self.bits - ln)):
                self.table[first + k] = (sym, ln)
            code += 1 << (32 - ln)

    def read(self, b):
        e = self.table[b.peek(self.bits)]
        if e is None: raise Invalid('bad Huffman code')
        b.pos += e[1]
        return e[0]


def _vlcs(cbs, xlats):
    out, at = [], 0
    for cb in cbs:
        n = sum(cb)
        out.append(VLC(cb, xlats[at:at + n])); at += n
    return out


def _tables():
    wl, ct, at = [], [], 0
    for i in range(4):                       # wordlen and code-table books share one symbol list
        for cbs, dst in ((T.WL_CBS, wl), (T.CT_CBS, ct)):
            n = sum(cbs[i]); dst.append(VLC(cbs[i], T.WL_CT_XLATS[at:at + n])); at += n
    spec, at = [], 0
    for cb in T.SPECTRA_CBS:
        if cb[0] >= 0:
            n = sum(cb); spec.append(VLC(cb, T.SPECTRA_XLATS[at:at + n])); at += n
        else:
            spec.append(spec[-cb[0]])
    return wl, ct, _vlcs(T.SF_CBS, T.SF_XLATS), spec, _vlcs(T.GAIN_CBS, T.GAIN_XLATS), \
        _vlcs(T.TONE_CBS, T.TONE_XLATS)


WL_VLC, CT_VLC, SF_VLC, SPEC_VLC, GAIN_VLC, TONE_VLC = _tables()


def sign_extend(v, bits):
    s = 1 << (bits - 1)
    return (v & (s - 1)) - (v & s)


def log2i(v):
    return v.bit_length() - 1 if v > 0 else 0


def shape(start, vec, n):
    """unpack_vq_shape"""
    out = [0] * 32
    if n:
        out[0] = out[1] = out[2] = start
        for i in range(3, n):
            out[i] = start - vec[T.QU_NUM_TO_SEG[i] - 1]
    return out


QU_POS = T.QU_TO_SPEC_POS
SF_TAB = np.array(T.SF_TAB, np.float32).astype(np.float64)
MANT_TAB = np.array(T.MANT_TAB, np.float32).astype(np.float64)
PWC_LEVS = np.array(T.PWC_LEVS, np.float32).astype(np.float64)
NOISE = np.array(T.NOISE_TAB, np.float32).astype(np.float64)


# ---------------------------------------------------------------- frame state
class Gain:
    __slots__ = ('num', 'lev', 'loc')
    def __init__(self):
        self.num = 0; self.lev = [0] * 7; self.loc = [0] * 7
    def copy(self):
        g = Gain(); g.num = self.num; g.lev = self.lev[:]; g.loc = self.loc[:]; return g


class Env:
    __slots__ = ('has_start', 'has_stop', 'start', 'stop')
    def __init__(self):
        self.has_start = self.has_stop = self.start = self.stop = 0


class Tones:
    """Atrac3pWavesData: one subband's group of sine waves."""
    __slots__ = ('pend', 'curr', 'num', 'start_index')
    def __init__(self):
        self.pend = Env(); self.curr = Env(); self.num = 0; self.start_index = 0


class Synth:
    """Atrac3pWaveSynthParams; waves are [freq, amp_sf, amp_index, phase]."""
    def __init__(self):
        self.present = 0; self.amp_mode = 0; self.bands = 0; self.index = 0
        self.waves = [[0, 0, 0, 0] for _ in range(48)]


# ---------------------------------------------------------------- parameters (atrac3plus.c, channel 0 only)
class Unit:
    def __init__(self):
        self.wnd = [[0] * SUBBANDS, [0] * SUBBANDS]          # current, previous
        self.gain = [[Gain() for _ in range(SUBBANDS)], [Gain() for _ in range(SUBBANDS)]]
        self.tones = [[Tones() for _ in range(SUBBANDS)], [Tones() for _ in range(SUBBANDS)]]
        self.synth = [Synth(), Synth()]
        self.wordlen = [0] * 32; self.sf = [0] * 32; self.tab = [0] * 32
        self.prev_buf = np.zeros(FRAME_SAMPLES)
        self.pqf_a = np.zeros((23, 16)); self.pqf_b = np.zeros((23, 16))

    # -- word lengths
    def coded_units(self, b):
        self.fill_mode = b.get(2)
        if not self.fill_mode:
            self.num_coded = self.nqu
        else:
            self.num_coded = b.get(5)
            if self.num_coded > self.nqu: raise Invalid('coded units')
            if self.fill_mode == 3: self.split_point = b.get(2) + 1

    def decode_wordlen(self, b):
        wl = self.wordlen = [0] * 32
        weight = 0; self.fill_mode = 0
        mode = b.get(2)
        if mode == 0:
            for i in range(self.nqu): wl[i] = b.get(3)
        elif mode == 1:
            weight = b.get(2)
            self.coded_units(b)
            if self.num_coded:
                pos = b.get(5)
                if pos > self.num_coded: raise Invalid('WL mode 1')
                delta_bits = b.get(2); min_val = b.get(3)
                for i in range(pos): wl[i] = b.get(3)
                for i in range(pos, self.num_coded): wl[i] = (min_val + b.get(delta_bits)) & 7
        elif mode == 2:
            self.coded_units(b)
            if self.num_coded:
                flag = b.get(1); vlc = WL_VLC[b.get(1)]
                start = b.get(3)
                w = shape(start, T.WL_SHAPES[(start * 16 + b.get(4)) * 9:][:9], self.num_coded)
                wl[:] = w
                if not flag:
                    for i in range(self.num_coded): wl[i] = (wl[i] + vlc.read(b)) & 7
                else:
                    i = 0
                    for i in range(0, self.num_coded & ~1, 2):
                        if not b.get(1):
                            wl[i] = (wl[i] + vlc.read(b)) & 7
                            wl[i + 1] = (wl[i + 1] + vlc.read(b)) & 7
                    i = self.num_coded & ~1
                    if self.num_coded & 1: wl[i] = (wl[i] + vlc.read(b)) & 7
        else:
            weight = b.get(2)
            self.coded_units(b)
            if self.num_coded:
                vlc = WL_VLC[b.get(2)]
                wl[0] = b.get(3)
                for i in range(1, self.num_coded): wl[i] = (wl[i - 1] + vlc.read(b)) & 7
        if self.fill_mode == 2:
            for i in range(self.num_coded, self.nqu): wl[i] = 1
        elif self.fill_mode == 3:
            for i in range(self.num_coded, min(32, self.nqu - self.split_point)): wl[i] = 1
        if weight:
            w = T.WL_WEIGHTS[(weight - 1) * 32:]
            for i in range(self.nqu):
                wl[i] += w[i]
                if not 0 <= wl[i] <= 7: raise Invalid('WL index')
        for i in range(self.nqu - 1, -1, -1):
            if wl[i]: break
        else:
            i = -1
        self.used = i + 1

    # -- scale factors
    def sf_shape(self, b):
        start = b.get(6)
        return shape(start, T.SF_SHAPES[b.get(6) * 9:], self.used)

    def decode_sf(self, b):
        if not self.used: return
        sf = self.sf = [0] * 32
        weight = 0; n = self.used
        mode = b.get(2)
        if mode == 0:
            for i in range(n): sf[i] = b.get(6)
        elif mode == 1:
            weight = b.get(2)
            if weight == 3:
                sf[:] = self.sf_shape(b)
                num_long = b.get(5); delta_bits = b.get(2); min_val = b.get(4) - 7
                for i in range(num_long): sf[i] = (sf[i] + b.get(4) - 7) & 0x3F
                for i in range(num_long, n): sf[i] = (sf[i] + min_val + b.get(delta_bits)) & 0x3F
            else:
                num_long = b.get(5); delta_bits = b.get(3); min_val = b.get(6)
                if num_long > n or delta_bits == 7: raise Invalid('SF mode 1')
                for i in range(num_long): sf[i] = b.get(6)
                for i in range(num_long, n): sf[i] = (min_val + b.get(delta_bits)) & 0x3F
        elif mode == 2:
            vlc = SF_VLC[b.get(2) + 4]
            sf[:] = self.sf_shape(b)
            for i in range(n): sf[i] = (sf[i] + sign_extend(vlc.read(b), 4)) & 0x3F
        else:
            weight = b.get(2); sel = b.get(2)
            if weight == 3:
                vlc = SF_VLC[sel + 4]
                sf[:] = self.sf_shape(b)
                diff = (b.get(4) + 56) & 0x3F
                sf[0] = (sf[0] + diff) & 0x3F
                for i in range(1, n):
                    diff = (diff + sign_extend(vlc.read(b), 4)) & 0x3F
                    sf[i] = (diff + sf[i]) & 0x3F
            else:
                vlc = SF_VLC[sel]
                sf[0] = b.get(6)
                for i in range(1, n): sf[i] = (sf[i - 1] + vlc.read(b)) & 0x3F
        if weight and weight < 3:
            w = T.SF_WEIGHTS[(weight - 1) * 32:]
            for i in range(n):
                sf[i] -= w[i]
                if not 0 <= sf[i] <= 63: raise Invalid('SF index')

    # -- code tables
    def decode_code_tables(self, b):
        if not self.used: return
        self.full_table = b.get(1)
        tab = self.tab = [0] * 32
        mask = 7 if self.full_table else 3
        self.table_type = b.get(1)
        mode = b.get(2)
        if mode == 3: return                                  # master channel: nothing coded
        n = self.used
        if b.get(1):
            n = b.get(5)
            if n > self.used: raise Invalid('code table count')
        if mode == 0:
            nb = self.full_table + 2
            for i in range(n):
                if self.wordlen[i]: tab[i] = b.get(nb)
        elif mode == 1:
            vlc = CT_VLC[1] if self.full_table else CT_VLC[0]
            for i in range(n):
                if self.wordlen[i]: tab[i] = vlc.read(b)
        else:
            vlc, delta = (CT_VLC[1], CT_VLC[2]) if self.full_table else (CT_VLC[0], CT_VLC[0])
            pred = 0
            for i in range(n):
                if self.wordlen[i]:
                    tab[i] = vlc.read(b) if not i else (pred + delta.read(b)) & mask
                    pred = tab[i]

    # -- spectrum
    def decode_spectrum(self, b):
        spec = self.spectrum = np.zeros(FRAME_SAMPLES)
        self.power_levs = [POWER_COMP_OFF] * 5
        for qu in range(self.used):
            wl = self.wordlen[qu]
            if not wl: continue
            ct = self.tab[qu]
            if not self.full_table:
                ct = T.CT_RESTRICTED_TO_FULL[(self.table_type * 7 + wl - 1) * 4 + ct]
            idx = (self.table_type * 8 + ct) * 7 + wl - 1
            group, ncoef, bits, signed = T.SPECTRA_TABS[idx * 4:idx * 4 + 4]
            vlc = SPEC_VLC[idx]; mask = (1 << bits) - 1
            pos, end = QU_POS[qu], QU_POS[qu + 1]
            while pos < end:
                if group == 1 or b.get(1):
                    for _ in range(group):
                        val = vlc.read(b)
                        for _ in range(ncoef):
                            cf = val & mask
                            if signed: cf = sign_extend(cf, bits)
                            elif cf and b.get(1): cf = -cf
                            spec[pos] = cf; pos += 1
                            val >>= bits
                else:
                    pos += group * ncoef
        if self.used > 2:
            for i in range(T.SUBBAND_TO_NUM_POWGRPS[self.num_coded_sb - 1]):
                self.power_levs[i] = b.get(4)

    def subband_flags(self, b, out, n):
        for i in range(n): out[i] = 0
        if b.get(1):
            if b.get(1):
                for i in range(n): out[i] = b.get(1)
            else:
                for i in range(n): out[i] = 1

    # -- gain control
    def level_mode1(self, b, g):
        if g.num > 0: g.lev[0] = GAIN_VLC[2].read(b)
        for i in range(1, g.num): g.lev[i] = (g.lev[i - 1] + GAIN_VLC[3].read(b)) & 0xF

    def loc_mode0(self, b, g, pos):
        if not pos or g.loc[pos - 1] < 15:
            g.loc[pos] = b.get(5)
        elif g.loc[pos - 1] >= 30:
            g.loc[pos] = 31
        else:
            g.loc[pos] = g.loc[pos - 1] + b.get(log2i(30 - g.loc[pos - 1]) + 1) + 1

    def loc_mode1(self, b, g):
        if g.num > 0:
            g.loc[0] = b.get(5)
            for i in range(1, g.num):
                vlc = GAIN_VLC[7] if g.lev[i] <= g.lev[i - 1] else GAIN_VLC[9]
                g.loc[i] = g.loc[i - 1] + vlc.read(b)

    def decode_gain(self, b):
        gd = self.gain[0] = [Gain() for _ in range(SUBBANDS)]
        if not b.get(1): return
        coded = b.get(4) + 1
        num_gain = b.get(4) + 1 if b.get(1) else coded
        mode = b.get(2)                                       # number of points
        if mode == 0:
            for i in range(coded): gd[i].num = b.get(3)
        elif mode == 1:
            for i in range(coded): gd[i].num = GAIN_VLC[0].read(b)
        elif mode == 2:
            gd[0].num = GAIN_VLC[0].read(b)
            for i in range(1, coded): gd[i].num = (gd[i - 1].num + GAIN_VLC[1].read(b)) & 7
        else:
            delta_bits = b.get(2); min_val = b.get(3)
            for i in range(coded):
                gd[i].num = min_val + b.get(delta_bits)
                if gd[i].num > 7: raise Invalid('gain points')
        mode = b.get(2)                                       # levels
        if mode == 0:
            for g in gd[:coded]:
                for i in range(g.num): g.lev[i] = b.get(4)
        elif mode == 1:
            for g in gd[:coded]: self.level_mode1(b, g)
        elif mode == 2:
            if gd[0].num > 0: self.level_mode1(b, gd[0])
            for sb in range(1, coded):
                g, p = gd[sb], gd[sb - 1]
                for i in range(g.num):
                    pred = 7 if i >= p.num else p.lev[i]
                    g.lev[i] = (pred + GAIN_VLC[4].read(b)) & 0xF
        else:
            delta_bits = b.get(2); min_val = b.get(4)
            for g in gd[:coded]:
                for i in range(g.num):
                    g.lev[i] = min_val + b.get(delta_bits)
                    if g.lev[i] > 15: raise Invalid('gain level')
        mode = b.get(2)                                       # locations
        if mode == 0:
            for g in gd[:coded]:
                for i in range(g.num): self.loc_mode0(b, g, i)
        elif mode == 1:
            for g in gd[:coded]: self.loc_mode1(b, g)
        elif mode == 2:
            for i in range(gd[0].num): self.loc_mode0(b, gd[0], i)
            for sb in range(1, coded):
                g, p = gd[sb], gd[sb - 1]
                if g.num <= 0: continue
                g.loc[0] = ((p.loc[0] if p.num > 0 else 0) + GAIN_VLC[6].read(b)) & 0x1F
                for i in range(1, g.num):
                    more = i >= p.num
                    delta = GAIN_VLC[(g.lev[i] > g.lev[i - 1]) * 2 + more + 6].read(b)
                    g.loc[i] = g.loc[i - 1] + delta if more else (p.loc[i] + delta) & 0x1F
        else:
            delta_bits = b.get(2) + 1; min_val = b.get(5)
            for g in gd[:coded]:
                for i in range(g.num): g.loc[i] = min_val + i + b.get(delta_bits)
        for g in gd[:coded]:
            for i in range(g.num):
                if not 0 <= g.loc[i] <= 31 or (i and g.loc[i] <= g.loc[i - 1]):
                    raise Invalid('gain location')
        for sb in range(coded, num_gain): gd[sb] = gd[sb - 1].copy()

    # -- tones
    def decode_tones(self, b):
        dst = self.tones[0] = [Tones() for _ in range(SUBBANDS)]
        w = self.synth[0]
        w.present = b.get(1)
        if not w.present: return
        w.waves = [[0, 0, 0, 0] for _ in range(48)]
        w.amp_mode = b.get(1)
        if not w.amp_mode: raise Invalid('GHA amplitude mode 0 (unsupported, as in ffmpeg)')
        w.bands = TONE_VLC[0].read(b) + 1
        w.index = 0
        bands = range(w.bands)
        for sb in bands:                                      # envelope
            e = dst[sb].pend
            e.has_start = b.get(1); e.start = b.get(5) if e.has_start else -1
            e.has_stop = b.get(1); e.stop = b.get(5) if e.has_stop else 32
        mode = b.get(1)                                       # number of waves
        for sb in bands:
            dst[sb].num = b.get(4) if mode == 0 else TONE_VLC[1].read(b)
        for sb in bands:
            if w.index + dst[sb].num > 48: raise Invalid('too many tones')
            dst[sb].start_index = w.index; w.index += dst[sb].num
        for sb in bands:                                      # frequencies
            n = dst[sb].num
            if not n: continue
            iw = w.waves[dst[sb].start_index:dst[sb].start_index + n]
            if n > 1 and b.get(1):
                iw[n - 1][0] = b.get(10)
                for i in range(n - 2, -1, -1):
                    iw[i][0] = b.get(log2i(iw[i + 1][0]) + 1)
            else:
                for i in range(n):
                    if not i or iw[i - 1][0] < 512:
                        iw[i][0] = b.get(10)
                    else:
                        nb = log2i(1023 - iw[i - 1][0]) + 1
                        iw[i][0] = b.get(nb) + 1024 - (1 << nb)
        mode = b.get(1)                                       # amplitudes
        for sb in bands:
            n = dst[sb].num
            if not n: continue
            iw = w.waves[dst[sb].start_index:dst[sb].start_index + n]
            if mode == 0:
                for i in range(n if w.amp_mode else 1): iw[i][1] = b.get(6)
            elif w.amp_mode:
                for i in range(n): iw[i][1] = TONE_VLC[3].read(b) + 20
            else:
                iw[0][1] = TONE_VLC[4].read(b) + 24
        for sb in bands:                                      # phases
            for wv in w.waves[dst[sb].start_index:dst[sb].start_index + dst[sb].num]:
                wv[3] = b.get(5)

    def decode_unit(self, b):
        self.nqu = b.get(5) + 1
        if 28 < self.nqu < 32: raise Invalid('quant units')
        self.mute = b.get(1)
        self.decode_wordlen(b)
        self.num_sb = T.QU_TO_SUBBAND[self.nqu - 1] + 1
        self.num_coded_sb = T.QU_TO_SUBBAND[self.used - 1] + 1 if self.used else 0
        self.decode_sf(b)
        self.decode_code_tables(b)
        self.decode_spectrum(b)
        self.subband_flags(b, self.wnd[0], self.num_sb)
        self.decode_gain(b)
        self.decode_tones(b)
        if b.get(1): b.get(8)                                 # global noise: level, table (unused)


# ---------------------------------------------------------------- DSP (atrac3plusdsp.c, atrac.c)
def _half_imdct(n, scale):
    """av_tx inverse MDCT of n coefficients, half output (ff_tx_mdct_naive_inv)."""
    h = n // 2; j = np.arange(n) * 2 + 1; i = np.arange(h)
    d = np.cos(np.outer(4 * h - 2 * i - 1, j) * math.pi / (4 * n))
    u = np.cos(np.outer(3 * n + 2 * i + 1, j) * math.pi / (4 * n))
    return np.vstack([d, -u]) * scale


def _full_imdct(n, scale):
    """AV_TX_FULL_IMDCT: the half output in the middle, the outer quarters by symmetry."""
    half = _half_imdct(n, scale); q = n // 2
    full = np.zeros((2 * n, n))
    full[q:q + n] = half
    for i in range(q):
        full[i] = -full[n - i - 1]
        full[2 * n - i - 1] = full[n + i]
    return full


def _f32(x):
    return np.asarray(x, np.float32).astype(np.float64)


IMDCT = _full_imdct(128, -1.0)
PQF_DCT = _half_imdct(16, 32.0 / 32768.0)
SINE_128 = _f32([math.sin((i + 0.5) * (math.pi / 256)) for i in range(128)])
SINE_64 = _f32([math.sin((i + 0.5) * (math.pi / 128)) for i in range(64)])
SINE_TABLE = _f32([math.sin(2 * math.pi * i / 2048) for i in range(2048)])
HANN = _f32([(1.0 - math.cos(2 * math.pi * i / 256.0)) * 0.5 for i in range(256)])
AMP_SF = _f32([2.0 ** ((i - 3) / 4.0) for i in range(64)])
GAIN_TAB1 = [float(np.float32(2.0 ** (6 - i))) for i in range(16)]
GAIN_TAB2 = [float(np.float32(2.0 ** (-i / 4))) for i in range(-15, 16)]
PQF_C1 = _f32(T.IPQF_COEFFS1).reshape(12, 16)
PQF_C2 = _f32(T.IPQF_COEFFS2).reshape(12, 16)
SB_TO_QU = T.SUBBAND_TO_QU


def power_compensation(u, out, rng, sb):
    lev = u.power_levs[T.SUBBAND_TO_POWGRP[sb]]
    if lev == POWER_COMP_OFF: return
    noise = NOISE[(rng + np.arange(SB_SAMPLES)) & 0x3FF]
    g1, g2 = u.gain[0][sb], u.gain[1][sb]
    gain_lev = 6 - g1.lev[0] if g1.num > 0 else 0
    gcv = 0
    for i in range(g2.num): gcv = max(gcv, gain_lev - (g2.lev[i] - 6))
    for i in range(g1.num): gcv = max(gcv, 6 - g1.lev[i])
    grp = PWC_LEVS[lev] / (1 << gcv)
    for qu in range(SB_TO_QU[sb] + (0 if sb else 2), SB_TO_QU[sb + 1]):
        wl = u.wordlen[qu]
        if wl <= 0: continue
        a, z = QU_POS[qu], QU_POS[qu + 1]
        out[a:z] += noise[:z - a] * (SF_TAB[u.sf[qu]] * MANT_TAB[wl] / (1 << wl) * grp)


def residual(u):
    out = np.zeros(FRAME_SAMPLES)
    if u.mute: return out
    rng = sum(u.sf[:u.used])
    sb_rng = [0] * SUBBANDS
    for sb in range(u.num_coded_sb):
        sb_rng[sb] = rng & 0x3FC; rng += 128
    for qu in range(u.used):
        wl = u.wordlen[qu]
        if wl > 0:
            a, z = QU_POS[qu], QU_POS[qu + 1]
            out[a:z] = u.spectrum[a:z] * (SF_TAB[u.sf[qu]] * MANT_TAB[wl])
    for sb in range(u.num_coded_sb): power_compensation(u, out, sb_rng[sb], sb)
    return out


def imdct(x, wind_id, sb):
    if sb & 1: x = x[::-1]
    y = IMDCT @ x
    if wind_id & 2:
        y[:32] = 0; y[32:96] *= SINE_64
    else:
        y[:128] *= SINE_128
    if wind_id & 1:
        y[160:224] *= SINE_64[::-1]; y[224:] = 0
    else:
        y[128:] *= SINE_128[::-1]
    return y


def gain_compensation(x, prev, now, nxt):
    """ff_atrac_gain_compensation, id2exp_offset 6, loc_scale 2."""
    scale = GAIN_TAB1[nxt.lev[0]] if nxt.num else 1.0
    out = x[:SB_SAMPLES] * scale + prev
    if now.num:
        m = np.ones(SB_SAMPLES); pos = 0
        for i in range(now.num):
            last = now.loc[i] << 2
            lev = GAIN_TAB1[now.lev[i]]
            inc = GAIN_TAB2[(now.lev[i + 1] if i + 1 < now.num else 6) - now.lev[i] + 15]
            if pos < last: m[pos:last] = lev; pos = last
            while pos < last + 4:
                m[pos] = lev; lev *= inc; pos += 1
        out *= m
    return out, x[SB_SAMPLES:].copy()


def waves_synth(w, t, env, reg_offset, out):
    for wv in w.waves[t.start_index:t.start_index + t.num]:
        amp = AMP_SF[wv[1]] * ((wv[2] + 1) / 15.13 if not w.amp_mode else 1.0)
        inc = wv[0]
        pos = ((wv[3] & 0x1F) << 6) - (reg_offset ^ 128) * inc & 2047
        out += SINE_TABLE[(pos + inc * np.arange(128)) & 2047] * amp
    if env.has_start:
        pos = (env.start << 2) - reg_offset
        if 0 < pos <= 128:
            out[:pos] = 0
            if not env.has_stop or env.start != env.stop:
                out[pos:pos + 4] *= HANN[0:128:32][:len(out[pos:pos + 4])]
    if env.has_stop:
        pos = (env.stop + 1 << 2) - reg_offset
        if 0 < pos <= 128:
            out[pos - 4:pos] *= HANN[[96, 64, 32, 0]]
            out[pos:] = 0


def generate_tones(u, sb, out):
    now, nxt = u.tones[1][sb], u.tones[0][sb]
    if nxt.pend.has_start and nxt.pend.start < nxt.pend.stop:
        nxt.curr.has_start = 1; nxt.curr.start = nxt.pend.start + 32
    elif now.pend.has_start:
        nxt.curr.has_start = 1; nxt.curr.start = now.pend.start
    else:
        nxt.curr.has_start = 0; nxt.curr.start = 0
    if now.pend.has_stop and now.pend.stop >= nxt.curr.start:
        nxt.curr.has_stop = 1; nxt.curr.stop = now.pend.stop
    elif nxt.pend.has_stop:
        nxt.curr.has_stop = 1; nxt.curr.stop = nxt.pend.stop + 32
    else:
        nxt.curr.has_stop = 0; nxt.curr.stop = 64
    r1 = now.curr.stop >= 32
    r2 = nxt.curr.start < 32
    reg1 = np.zeros(128); reg2 = np.zeros(128)
    if now.num and r1: waves_synth(u.synth[1], now, now.curr, 128, reg1)
    if nxt.num and r2: waves_synth(u.synth[0], nxt, nxt.curr, 0, reg2)
    if now.num and nxt.num and r1 and r2:
        reg1 *= HANN[128:]; reg2 *= HANN[:128]
    else:
        if now.num and not now.curr.has_stop: reg1 *= HANN[128:]
        if nxt.num and not nxt.curr.has_start: reg2 *= HANN[:128]
    out += reg1 + reg2


def ipqf(u, x):
    """ff_atrac3p_ipqf: 16-band synthesis; the ring of 24 IDCT outputs as a running history."""
    idct = PQF_DCT @ x.reshape(SUBBANDS, SB_SAMPLES)          # (16, 128): one column per sample
    a = np.concatenate([idct[8:16], idct[15:7:-1]]).T         # buf1 as used by outputs 0..7 / 8..15
    bb = np.concatenate([idct[7::-1], idct[0:8]]).T           # buf2
    ha = np.vstack([u.pqf_a, a]); hb = np.vstack([u.pqf_b, bb])
    out = np.zeros((SB_SAMPLES, 16))
    for t in range(12):
        out += ha[23 - 2 * t:23 - 2 * t + SB_SAMPLES] * PQF_C1[t]
        out += hb[22 - 2 * t:22 - 2 * t + SB_SAMPLES] * PQF_C2[t]
    u.pqf_a = ha[-23:]; u.pqf_b = hb[-23:]
    return out.reshape(-1)


def reconstruct(u, spectrum):
    time = np.zeros(FRAME_SAMPLES)
    for sb in range(u.num_sb):
        s = slice(sb * SB_SAMPLES, (sb + 1) * SB_SAMPLES)
        y = imdct(spectrum[s], (u.wnd[1][sb] << 1) + u.wnd[0][sb], sb)
        time[s], u.prev_buf[s] = gain_compensation(y, u.prev_buf[s], u.gain[1][sb], u.gain[0][sb])
    u.prev_buf[u.num_sb * SB_SAMPLES:] = 0
    if u.synth[0].present or u.synth[1].present:
        for sb in range(u.num_sb):
            if u.tones[0][sb].num or u.tones[1][sb].num:
                generate_tones(u, sb, time[sb * SB_SAMPLES:(sb + 1) * SB_SAMPLES])
    out = ipqf(u, time)
    u.wnd.reverse(); u.gain.reverse(); u.tones.reverse(); u.synth.reverse()
    return out


# ---------------------------------------------------------------- container
def riff(data):
    """(channels, rate, block_align, data) of a RIFF ATRAC3plus file."""
    if data[:4] != b'RIFF' or data[8:12] != b'WAVE': raise Invalid('not a RIFF WAVE')
    o, fmt, body = 12, None, None
    while o + 8 <= len(data):
        tag, size = data[o:o + 4], struct.unpack_from('<I', data, o + 4)[0]
        if tag == b'fmt ': fmt = data[o + 8:o + 8 + size]
        elif tag == b'data': body = data[o + 8:o + 8 + size]
        o += 8 + size + (size & 1)
    if fmt is None or body is None: raise Invalid('no fmt or data chunk')
    tag, channels, rate, _, align = struct.unpack_from('<HHIIH', fmt)
    if tag != 0xFFFE or fmt[24:40] != GUID: raise Invalid('not ATRAC3plus')
    return channels, rate, align, body


def decode_float(data):
    channels, rate, align, body = riff(data)
    if channels != 1: raise Invalid(f'{channels} channels: only mono is decoded here')
    u = Unit(); frames = []
    for o in range(0, len(body) - align + 1, align):
        b = Bits(body[o:o + align])
        if b.get(1): raise Invalid('start bit')
        out = np.zeros(FRAME_SAMPLES)
        while b.left() >= 2:
            unit = b.get(2)
            if unit == 3: break
            if unit != 0: raise Invalid(f'channel unit {unit} in a mono stream')
            u.decode_unit(b)
            out = reconstruct(u, residual(u))
        frames.append(out)
    return (np.concatenate(frames) if frames else np.zeros(0)), rate


def decode(data):
    """PCM s16 mono (bytes), rate: ffmpeg's float output converted as swresample does."""
    x, rate = decode_float(data)
    return np.clip(np.rint(x * 32768.0), -32768, 32767).astype('<i2').tobytes(), rate


def main():
    import wave
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    pcm, rate = decode(Path(sys.argv[1]).read_bytes())
    with wave.open(sys.argv[2], 'wb') as w:
        w.setparams((1, 2, rate, 0, 'NONE', 'not compressed')); w.writeframes(pcm)


if __name__ == '__main__':
    main()
