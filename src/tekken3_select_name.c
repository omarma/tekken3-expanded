/* The announcer calls a fighter's name when it is chosen on the cabinet
 * selector (Arcade, Time Attack, Survival, Practice, Tekken Force), as the
 * Tekken 3 arcade board does at its character select (button or timer: both
 * end in the same pick, which plays the name, then the pick's sound). The
 * PS1 plays only the pick's sound (0x50F4).
 *
 * The overlay's pick handler (0x8010DAB8, a1 = the player's block
 * 0x8011864C + 0x7C * player, kept in s0) asks for that sound once the
 * pick stands (jal 0x800753BC at 0x8010DC00): character at +0x1C,
 * costume at +0x20.
 * The name is the one the PS1's own announcer says (0x800757A8: Practice,
 * "<name> wins"): program 0, tone 0 of the fighter's voice bank, tone 11
 * when its record's voice byte is 0x15, none for ID * 4 + costume 0x22.
 * That bank is only loaded with the fight (files 0x60 + 4 * model, the VAB
 * head, and 0x61 + 4 * model, an archive whose member 2 is the body; model
 * = 0x800958C4[ID * 4 + costume], record = 0x80097D40[same]): here it is
 * read from the disc image on the host and the sample decoded. A TTT1 guest
 * says the name its pack carries (sound 1025, as at Practice).
 *
 * Mixed on the emulation thread by the spu_render wrapper (with the TTT1
 * characters, src/tekken3_ttt1_voices.c; without, src/tekken3_ttt1_off.c). */
#include "psx_runtime.h"
#include "mod_plugins.h"
#include "tekken3_game.h"
#include "tekken3_bytes.h"
#include "tekken3_disc.h"
#include "tekken3_main_menu.h"
#include "tekken3_host_clock.h"
#include "tekken3_select_name.h"
#include "tekken3_ttt1_roster.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { PICK_RETURN = 0x8010dc08u, MODEL_MAP = 0x800958c4u };
enum {
    PICK_SOUND = 0x50f4, PICK_CALL = 0x0c01d4ef,
    RATE = 44100, NAME_SOUND = 1025, CACHE_MAX = 96
};

typedef struct { unsigned key; int16_t *pcm; uint32_t frames; int scale; } Name; /* scale: 1/4096 */
typedef struct { const Name *name; uint32_t pos; } Voice;
static Name cache[CACHE_MAX];
static unsigned cached;
static Voice voices[2];

/* SPU ADPCM, 16-byte blocks of 28 samples, up to the block flagged as the
 * end; resampled to 44.1 kHz from the rate the tone plays it at. */
static int16_t *decode(const uint8_t *vag, uint32_t bytes, double rate, uint32_t *frames) {
    static const int f0[5] = {0, 60, 115, 98, 122}, f1[5] = {0, 0, -52, -55, -60};
    uint32_t blocks = bytes / 16, n = 0;
    int16_t *raw = malloc((size_t)blocks * 28 * sizeof *raw);
    if (!raw) return NULL;
    int s1 = 0, s2 = 0;
    for (uint32_t b = 0; b < blocks; b++) {
        const uint8_t *q = vag + b * 16;
        int shift = q[0] & 15, filter = q[0] >> 4;
        if (filter > 4) filter = 0;
        if (shift > 12) shift = 9;
        for (int i = 0; i < 28; i++) {
            int nib = (q[2 + i / 2] >> ((i & 1) * 4)) & 15;
            int s = (int16_t)(nib << 12) >> shift;
            s += (s1 * f0[filter] + s2 * f1[filter] + 32) >> 6;
            s = s > 32767 ? 32767 : s < -32768 ? -32768 : s;
            raw[n++] = (int16_t)s;
            s2 = s1; s1 = s;
        }
        if (q[1] & 1) break;
    }
    double step = rate / RATE;
    uint32_t out_n = step > 0 ? (uint32_t)((n - 1) / step) : 0;
    int16_t *out = out_n ? malloc(out_n * sizeof *out) : NULL;
    for (uint32_t i = 0; out && i < out_n; i++) {
        double at = i * step;
        uint32_t k = (uint32_t)at;
        double t = at - k;
        out[i] = (int16_t)lrint(raw[k] * (1 - t) + raw[k + 1 < n ? k + 1 : k] * t);
    }
    free(raw);
    *frames = out_n;
    return out;
}

/* Program 0's tone of the bank of model m: the sample, its rate for note 60
 * (44.1 kHz at the tone's centre note, raised by its shift in 1/128 of a
 * semitone: Xiaoyu's name, centre 90, shift 50, plays at pitch 0x2E3) and
 * its level as the announcer keys it on (volume 0x68 of 0x7F,
 * sound_volume_table[9], by the tone's, the program's and the bank's
 * volumes, 0x207D of the voice volume 0x3FFF for her). */
static int native_name(unsigned model, unsigned tone, Name *out) {
    uint32_t head_size = 0, arc_size = 0;
    uint8_t *head = tekken3_disc_file(0x60 + 4 * model, &head_size), *arc = tekken3_disc_file(0x61 + 4 * model, &arc_size);
    int ok = head && arc && head_size >= 0xa20 && tekken3_rd32(head) == 0x56414270;      /* "pBAV" */
    unsigned programs = ok ? tekken3_rd16(head + 0x12) : 0, vags = ok ? tekken3_rd16(head + 0x16) : 0;
    ok = ok && programs && programs <= 128 && head_size >= 0xa20 + programs * 0x200u && tone < head[0x20];
    const uint8_t *t = ok ? head + 0x820 + tone * 0x20 : NULL;
    unsigned vag = t ? tekken3_rd16(t + 22) : 0;
    ok = ok && vag >= 1 && vag <= vags && tekken3_rd32(arc) > 2 && 4 + 8 * 3u <= arc_size;
    uint32_t body = ok ? tekken3_rd32(arc + 4 + 16) : 0, body_size = ok ? tekken3_rd32(arc + 4 + 20) : 0;
    ok = ok && body <= arc_size && body_size <= arc_size - body;
    const uint8_t *sizes = ok ? head + 0x820 + programs * 0x200 : NULL;
    uint32_t at = 0, bytes = 0;
    for (unsigned i = 1; ok && i <= vag; i++) {
        if (i < vag) at += tekken3_rd16(sizes + 2 * i) * 8u; else bytes = tekken3_rd16(sizes + 2 * i) * 8u;
    }
    ok = ok && bytes && at + bytes <= body_size;
    if (ok) {
        double rate = RATE * pow(2.0, (60.0 - t[4] + t[5] / 128.0) / 12.0);
        double level = 0x68 / 127.0 * t[2] / 127.0 * head[0x20 + 1] / 127.0 * head[0x18] / 127.0;
        out->pcm = decode(arc + body + at, bytes, rate, &out->frames);
        out->scale = (int)lrint(level * 4096);
        ok = out->pcm != NULL;
        if (ok) fprintf(stderr, "Select name: model %u tone %u, sample %u, %u frames (%.0f Hz), level %d/4096\n",
                        model, tone, vag, out->frames, rate, out->scale);
    }
    free(head); free(arc);
    return ok;
}

/* The guest's pack: header of eight words (magic "JUS1", version 1, size,
 * count, rate 44100), entries of four words (index, offset, frames, -) in
 * index order, mono 16-bit PCM. Its level as at Practice
 * (src/tekken3_ttt1_sfx.c: TEKKEN3_TTT1_SFX_VOLUME, 200 % by default). */
static int guest_name(unsigned id, Name *out) {
    char path[4096];
    if (!tekken3_guest_sfx_pack_path(id, path, sizeof path)) return 0;
    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    uint8_t head[32], e[16];
    int ok = fread(head, 1, 32, f) == 32 && tekken3_rd32(head) == 0x3153554a && tekken3_rd32(head + 4) == 1 && tekken3_rd32(head + 16) == RATE;
    uint32_t count = ok ? tekken3_rd32(head + 12) : 0, size = ok ? tekken3_rd32(head + 8) : 0, offset = 0, frames = 0;
    for (uint32_t i = 0; ok && i < count && !frames; i++) {
        if (fread(e, 1, 16, f) != 16) ok = 0;
        else if (tekken3_rd32(e) == NAME_SOUND) { offset = tekken3_rd32(e + 4); frames = tekken3_rd32(e + 8); }
    }
    ok = ok && frames && offset >= 32 && frames <= (size - offset) / 2 && !fseek(f, (long)offset, SEEK_SET);
    out->pcm = ok ? malloc(frames * 2) : NULL;
    ok = out->pcm && fread(out->pcm, 2, frames, f) == frames;
    fclose(f);
    if (!ok) { free(out->pcm); out->pcm = NULL; return 0; }
    const char *v = getenv("TEKKEN3_TTT1_SFX_VOLUME");
    int boost = v ? atoi(v) : 200;
    boost = boost < 0 ? 0 : boost > 800 ? 800 : boost;
    out->frames = frames;
    out->scale = boost * 4096 / 100;
    fprintf(stderr, "Select name: guest %u from %s, %u frames\n", id, path, frames);
    return 1;
}

static const Name *name_for(unsigned id, unsigned costume) {
    unsigned a = id * 4 + (costume & 3), key;
    int guest = id >= 23;
    unsigned model = 0, tone = 0;
    if (guest) key = 0x10000 + id;
    else {
        if (a == 0x22) return NULL;                     /* Eddy's third costume: no name */
        /* A costume without a model of its own: the first costume's. */
        if (a < 0x5c && (int8_t)psx_mod_read_byte(MODEL_MAP + a) < 0) a = id * 4;
        uint32_t record = psx_mod_read_word(TEKKEN3_FIGHTER_RECORDS + 4 * (a >= 0x5d ? 0x58 : a));
        int m = a < 0x5c ? (int8_t)psx_mod_read_byte(MODEL_MAP + a) : -1;
        if (m < 0 || !record) return NULL;
        model = (unsigned)m;
        tone = psx_mod_read_byte(record + 8) == 0x15 ? 11 : 0;
        key = model * 16 + tone;
    }
    for (unsigned i = 0; i < cached; i++) if (cache[i].key == key) return cache[i].pcm ? &cache[i] : NULL;
    if (cached == CACHE_MAX) return NULL;
    Name *n = &cache[cached++];
    memset(n, 0, sizeof *n);
    n->key = key;
    uint64_t t0 = tekken3_host_ns();
    if (!(guest ? guest_name(id, n) : native_name(model, tone, n)))
        fprintf(stderr, "Select name: no name for character %u costume %u\n", id, costume + 1);
    fprintf(stderr, "Select name: loaded in %.2f ms\n", (tekken3_host_ns() - t0) / 1e6);
    return n->pcm ? n : NULL;
}

/* 0x800753BC's wrapper (src/tekken3_main_menu.c), on entry. */
void tekken3_select_name_pick(CPUState *cpu) {
    if ((cpu->pc != 0 && cpu->pc != 0x800753bc) || (cpu->gpr[5] & 0xffff) != PICK_SOUND || cpu->gpr[31] != PICK_RETURN ||
        psx_mod_read_half(TEKKEN3_SCREEN) != TEKKEN3_SCREEN_SELECTOR || psx_mod_read_word(PICK_RETURN - 8) != PICK_CALL)
        return;
    uint32_t block = cpu->gpr[16];
    if (block != TEKKEN3_SELECTOR_BLOCKS && block != TEKKEN3_SELECTOR_BLOCKS + TEKKEN3_SELECTOR_BLOCK_SIZE) return;
    /* TEKKEN3_SELECT_NAME=0 (benches): the stock pick, without the name. */
    static int off = -1;
    if (off < 0) { const char *e = getenv("TEKKEN3_SELECT_NAME"); off = e && *e == '0'; }
    if (off) return;
    unsigned player = (block - TEKKEN3_SELECTOR_BLOCKS) / TEKKEN3_SELECTOR_BLOCK_SIZE;
    unsigned id = psx_mod_read_word(block + 0x1c), costume = psx_mod_read_word(block + 0x20);
    const Name *n = name_for(id, costume);
    voices[player] = (Voice){n, 0};
    /* The fast loads wait for it, as for the mode's sound (src/tekken3_main_menu.c). */
    if (n) tekken3_main_menu_hold_sound((int)(n->frames / 735) + 2);
    fprintf(stderr, "Select name: P%u character %u costume %u%s (%u frames)\n", player + 1, id, costume + 1,
            n ? "" : ", silent", n ? n->frames : 0);
}

void tekken3_select_name_stop(void) { memset(voices, 0, sizeof voices); }

/* out: the stereo output about to be queued; gain: the host SFX volume, 0..100. */
void tekken3_select_name_mix(int16_t *out, int frames, int audible, const int16_t main_volume[2], int gain) {
    for (unsigned p = 0; p < 2; p++) {
        Voice *v = &voices[p];
        if (!v->name) continue;
        for (int f = 0; f < frames && v->pos < v->name->frames; f++, v->pos++) {
            int32_t value = audible ? (int32_t)((int64_t)v->name->pcm[v->pos] * v->name->scale / 4096 * gain / 100) : 0;
            for (unsigned k = 0; k < 2; k++) {
                int32_t mixed = (int32_t)out[f * 2 + k] + value * main_volume[k] / 32768;
                out[f * 2 + k] = (int16_t)(mixed > 32767 ? 32767 : mixed < -32768 ? -32768 : mixed);
            }
        }
        if (v->pos >= v->name->frames) v->name = NULL;
    }
}
