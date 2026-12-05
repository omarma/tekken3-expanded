/* Props of the cinematics (the .cine instruction `prop`): see
 * tekken3_cine_props.h.
 *
 * The pack (tools/ps2/ttt_bouquet.py, PROPS_FORMAT 1): 'PRP1', u16 format,
 * u16 props; per prop char name[16], u16 image width (halfwords, <= 64),
 * u16 rows (<= 256), u16 palettes, u16 points, u16 polygons, u16 0; the 4-bit
 * image; the 16-colour palettes; the points (s16 x, y, z); the polygons, 20
 * bytes: u8 corners (3 or 4), u8 palette, u8 flags, u8 0, 4 x u16 point,
 * 4 x (u8 u, u8 v), in the GPU's corner order (a quad 0-1-2 then 1-2-3).
 * Read on first use, from the PS2 effects' folder (the PS2 EFFECTS option
 * plays no part: a prop belongs to its scene).
 *
 * The image and its palettes go together in the upper VRAM half (y 512..1023)
 * outside the stage pack, TTT Hitspark's cells, Unknown's wolf, the PS2
 * lasers and weapons, and the arcade HUD's art (its cells, and the loading
 * background's copies it keeps while those texels stay in VRAM, the fight
 * and the cinematic after it included: placed blind, the bouquet shared
 * (512, 512) with them and each rewrote it every frame, the flowers drawn
 * black); chosen again with each stage pack (its generation), uploaded
 * whenever the half does not hold them. The HUD and the PS2 lasers and
 * weapons keep clear of them in turn (tekken3_cine_props_high_vram_used),
 * whichever chooses last. The polygons (POLY_FT3,
 * opaque: texel 0 is see-through; clipped and cut, see emit_tri) are drawn with the actor, after its
 * head (src/tekken3_ttt1_renderer.c calls tekken3_cine_props_actor), through
 * its own view, linked in its order table at their corners' mean depth / 32,
 * the hilt's rule, from GPU-DMA packet memory declared to the half. Drawn
 * from the cinematic's loop through the floor's world view instead, the
 * wrist came out ~110 pixels under the hand on screen. */
#include "tekken3_cine_props.h"
#include "tekken3_ttt1_ps2_laser.h"
#include "gpu.h"
#include "mod_plugins.h"
#include "tekken3_game.h"
#include "tekken3_bytes.h"
#include "tekken3_arcade_stages.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_ttt1_wolf.h"
#include "tekken3_ttt1_ps2_weapons.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { FORMAT = 1, PROPS_MAX = 4, POINTS_MAX = 512, POLYGONS_MAX = 256, PALETTES_MAX = 16,
       ACTOR0 = TEKKEN3_ACTOR0,               /* not read: with the negative limits it keeps this enum 64-bit */
       TRIS_MAX = 2048, TRI_BYTES = 32, NEAR = 48, SPLIT_PX = 48, SPLIT_DEPTH = 4,
       GUARD_X0 = -600, GUARD_X1 = 1000, GUARD_Y0 = -500, GUARD_Y1 = 1000 };
#define SPLIT_RATIO 1.15
#define SLIVER 0.015

typedef struct {
    char name[17];
    unsigned w, h, palettes, points, polygons;
    const uint16_t *image, *palette;
    const unsigned char *point, *polygon;
    uint16_t x, y, clut_x, clut_y;          /* placed */
    double lo[3], hi[3];                    /* its points' box */
} Prop;
static struct {
    int tried, count;
    unsigned char *file;
    Prop prop[PROPS_MAX];
    uint32_t packets;
} pack;
static struct { int chosen; unsigned generation; } place;

extern int tekken3_ps2_laser_high_vram_used(int x, int y, int w, int h);
extern int tekken3_arcade_hud_high_vram_used(int x, int y, int w, int h);


static int parse(const unsigned char *b, long size) {
    if (size < 8 || memcmp(b, "PRP1", 4) || tekken3_rd16(b + 4) != FORMAT) return 0;
    unsigned n = tekken3_rd16(b + 6);
    if (!n || n > PROPS_MAX) return 0;
    long at = 8;
    for (unsigned k = 0; k < n; k++) {
        Prop *p = &pack.prop[k];
        if (at + 28 > size) return 0;
        memcpy(p->name, b + at, 16); p->name[16] = 0;
        p->w = tekken3_rd16(b + at + 16); p->h = tekken3_rd16(b + at + 18); p->palettes = tekken3_rd16(b + at + 20);
        p->points = tekken3_rd16(b + at + 22); p->polygons = tekken3_rd16(b + at + 24);
        at += 28;
        if (!p->w || p->w > 64 || !p->h || p->h > 256 || !p->palettes || p->palettes > PALETTES_MAX ||
            !p->points || p->points > POINTS_MAX || !p->polygons || p->polygons > POLYGONS_MAX) return 0;
        long need = 2L * p->w * p->h + 32L * p->palettes + 6L * p->points + 20L * p->polygons;
        if (at + need > size) return 0;
        p->image = (const uint16_t *)(b + at); at += 2L * p->w * p->h;
        p->palette = (const uint16_t *)(b + at); at += 32L * p->palettes;
        p->point = b + at; at += 6L * p->points;
        for (int i = 0; i < 3; i++) { p->lo[i] = 1e9; p->hi[i] = -1e9; }
        for (unsigned k = 0; k < p->points; k++)
            for (int i = 0; i < 3; i++) {
                double v = (int16_t)tekken3_rd16(p->point + 6 * k + 2 * i);
                if (v < p->lo[i]) p->lo[i] = v;
                if (v > p->hi[i]) p->hi[i] = v;
            }
        p->polygon = b + at;
        for (unsigned i = 0; i < p->polygons; i++, at += 20) {
            const unsigned char *f = b + at;
            if ((f[0] != 3 && f[0] != 4) || f[1] >= p->palettes) return 0;
            for (unsigned c = 0; c < f[0]; c++) if (tekken3_rd16(f + 4 + 2 * c) >= p->points) return 0;
            for (unsigned c = 0; c < f[0]; c++) if (f[13 + 2 * c] >= p->h || f[12 + 2 * c] >= 4 * p->w) return 0;
        }
    }
    pack.count = (int)n;
    return at == size;
}

static void load(void) {
    if (pack.tried) return;
    pack.tried = 1;
    char path[4096];
    if (snprintf(path, sizeof path, "%s/ttt-props.bin", tekken3_ps2_effects_dir()) >= (int)sizeof path) return;
    FILE *f = fopen(path, "rb");
    if (!f) { fprintf(stderr, "Cine props: no %s (the setup makes it from the TTT PS2 disc)\n", path); return; }
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    pack.file = n > 0 && n < 4 * 1024 * 1024 ? malloc((size_t)n) : NULL;
    int good = pack.file && fread(pack.file, 1, (size_t)n, f) == (size_t)n && parse(pack.file, n);
    fclose(f);
    if (!good) {
        fprintf(stderr, "Cine props: %s unreadable or of another format\n", path);
        free(pack.file); pack.file = NULL; pack.count = 0;
        return;
    }
    fprintf(stderr, "Cine props: %s read, %d prop(s)\n", path, pack.count);
}

static Prop *find(const char *name) {
    load();
    for (int k = 0; k < pack.count; k++)
        if (!strcmp(pack.prop[k].name, name)) return &pack.prop[k];
    return NULL;
}
int tekken3_cine_prop_known(const char *name) { return find(name) != NULL; }

/* --- The upper half -------------------------------------------------------- */

static int free_for(int x, int y, int w, int h) {
    return !tekken3_stage_high_vram_used(x, y, w, h) && !tekken3_hit_effect_high_vram_used(x, y, w, h) &&
           !tekken3_ttt1_wolf_high_vram_used(x, y, w, h) && !tekken3_ps2_laser_high_vram_used(x, y, w, h) &&
           !tekken3_ps2_weapons_high_vram_used(x, y, w, h) && !tekken3_arcade_hud_high_vram_used(x, y, w, h);
}
static int overlaps(const Prop *p, int x, int y, int w, int h) {
    return x < p->x + (int)p->w && p->x < x + w && y < p->y + (int)p->h && p->y < y + h;
}
/* Each image inside one texture page (64 halfwords, 256 rows), its palettes in
 * a column of 16 halfwords beside it, all props of the pack. */
static int choose(void) {
    unsigned generation = tekken3_stage_high_vram_generation();
    if (place.chosen && place.generation == generation) return place.chosen > 0;
    place.generation = generation; place.chosen = -1;
    for (int k = 0; k < pack.count; k++) {
        Prop *p = &pack.prop[k];
        int found = 0;
        for (int y = 512; !found && y + (int)p->h <= 1024; y += 4) {
            if ((y - 512) % 256 + (int)p->h > 256) continue;
            for (int x = 0; !found && x + (int)p->w <= 1024; x += 4) {
                if (x % 64 + (int)p->w > 64 || !free_for(x, y, (int)p->w, (int)p->h)) continue;
                int clash = 0;
                for (int j = 0; j < k && !clash; j++) clash = overlaps(&pack.prop[j], x, y, (int)p->w, (int)p->h);
                if (!clash) { p->x = (uint16_t)x; p->y = (uint16_t)y; found = 1; }
            }
        }
        int cfound = 0;
        for (int y = 512; found && !cfound && y + (int)p->palettes <= 1024; y++)
            for (int x = 0; !cfound && x + 16 <= 1024; x += 16) {
                if (!free_for(x, y, 16, (int)p->palettes) || overlaps(p, x, y, 16, (int)p->palettes)) continue;
                int clash = 0;
                for (int j = 0; j < k && !clash; j++)
                    clash = overlaps(&pack.prop[j], x, y, 16, (int)p->palettes) ||
                            (x == pack.prop[j].clut_x && y < pack.prop[j].clut_y + (int)pack.prop[j].palettes &&
                             pack.prop[j].clut_y < y + (int)p->palettes);
                if (!clash) { p->clut_x = (uint16_t)x; p->clut_y = (uint16_t)y; cfound = 1; }
            }
        if (!found || !cfound) {
            fprintf(stderr, "Cine props: no room for %s's %ux%u image or its palettes in the upper VRAM half beside this stage\n",
                    p->name, p->w, p->h);
            return 0;
        }
    }
    place.chosen = 1;
    fprintf(stderr, "Cine props: images placed in the upper VRAM half (%s at %u, %u, palettes at %u, %u)\n",
            pack.prop[0].name, pack.prop[0].x, pack.prop[0].y, pack.prop[0].clut_x, pack.prop[0].clut_y);
    return 1;
}
static void upload(const Prop *p) {
    const uint16_t *hi = gpu_high_vram_pixels();
    int same = hi != NULL;
    for (unsigned r = 0; same && r < p->palettes; r++)
        same = !memcmp(hi + (size_t)(p->clut_y - 512 + r) * 1024 + p->clut_x, p->palette + 16 * r, 32);
    for (unsigned r = 0; same && r < p->h; r++)
        same = !memcmp(hi + (size_t)(p->y - 512 + r) * 1024 + p->x, p->image + r * p->w, 2 * p->w);
    if (same) return;
    psx_mod_gpu_high_vram_upload(p->clut_x, p->clut_y, 16, (int)p->palettes, p->palette);
    psx_mod_gpu_high_vram_upload(p->x, p->y, (int)p->w, (int)p->h, p->image);
}
int tekken3_cine_props_high_vram_used(int x, int y, int w, int h) {
    if (place.chosen != 1) return 0;
    for (int k = 0; k < pack.count; k++) {
        const Prop *p = &pack.prop[k];
        if (overlaps(p, x, y, w, h)) return 1;
        if (x < p->clut_x + 16 && p->clut_x < x + w && y < p->clut_y + (int)p->palettes && p->clut_y < y + h) return 1;
    }
    return 0;
}
void tekken3_cine_props_release(void) { place.chosen = 0; }

/* --- Drawing ------------------------------------------------------------------ */

/* This frame's step of each player and its place, set by the cinematic's loop
 * (tekken3_cine_props_frame), drawn when the game draws that actor. */
static struct { const Tekken3CineProp *step; int place[4]; } now[2];
void tekken3_cine_props_frame(unsigned p, const Tekken3CineProp *step, const int place[4]) {
    if (p >= 2) return;
    now[p].step = step;
    if (place) memcpy(now[p].place, place, sizeof now[p].place);
}

/* A point of the bones' world through the actor's own view, as Unknown's PS2
 * weapons (src/tekken3_ttt1_renderer.c project_beam): into the frame of the
 * actor's bone 2, then the GTE's rotation, translation and projection the game
 * left for its head. */
static void project(const uint32_t *ctrl, uint32_t actor, const double w[3], double out[3]) {
    uint32_t bone = actor + TEKKEN3_ACTOR_BONES + 2 * TEKKEN3_BONE_SIZE;
    double m[9], d[3], l[3], c[3];
    for (unsigned i = 0; i < 9; i++) m[i] = (int16_t)psx_mod_read_half(bone + i * 2) / 4096.0;
    for (unsigned i = 0; i < 3; i++) d[i] = w[i] - (double)(int32_t)psx_mod_read_word(bone + 0x14 + i * 4);
    for (unsigned i = 0; i < 3; i++) l[i] = m[i] * d[0] + m[3 + i] * d[1] + m[6 + i] * d[2];
    int16_t r[9] = {(int16_t)ctrl[0], (int16_t)(ctrl[0] >> 16), (int16_t)ctrl[1], (int16_t)(ctrl[1] >> 16),
                    (int16_t)ctrl[2], (int16_t)(ctrl[2] >> 16), (int16_t)ctrl[3], (int16_t)(ctrl[3] >> 16), (int16_t)ctrl[4]};
    for (unsigned i = 0; i < 3; i++) c[i] = (r[i * 3] * l[0] + r[i * 3 + 1] * l[1] + r[i * 3 + 2] * l[2]) / 4096.0 + (double)(int32_t)ctrl[5 + i];
    double h = (double)(ctrl[26] & 0xffff), z = c[2] < 1 ? 1 : c[2];
    out[0] = (int32_t)ctrl[24] / 65536.0 + h * c[0] / z; out[1] = (int32_t)ctrl[25] / 65536.0 + h * c[1] / z; out[2] = c[2];
}

/* A point of the bones' world in the actor's camera space (as project, before the projection). */
static void camera_space(const uint32_t *ctrl, uint32_t actor, const double w[3], double c[3]) {
    uint32_t bone = actor + TEKKEN3_ACTOR_BONES + 2 * TEKKEN3_BONE_SIZE;
    double m[9], d[3], l[3];
    for (unsigned i = 0; i < 9; i++) m[i] = (int16_t)psx_mod_read_half(bone + i * 2) / 4096.0;
    for (unsigned i = 0; i < 3; i++) d[i] = w[i] - (double)(int32_t)psx_mod_read_word(bone + 0x14 + i * 4);
    for (unsigned i = 0; i < 3; i++) l[i] = m[i] * d[0] + m[3 + i] * d[1] + m[6 + i] * d[2];
    int16_t r[9] = {(int16_t)ctrl[0], (int16_t)(ctrl[0] >> 16), (int16_t)ctrl[1], (int16_t)(ctrl[1] >> 16),
                    (int16_t)ctrl[2], (int16_t)(ctrl[2] >> 16), (int16_t)ctrl[3], (int16_t)(ctrl[3] >> 16), (int16_t)ctrl[4]};
    for (unsigned i = 0; i < 3; i++) c[i] = (r[i * 3] * l[0] + r[i * 3 + 1] * l[1] + r[i * 3 + 2] * l[2]) / 4096.0 + (double)(int32_t)ctrl[5 + i];
}

/* The triangles a frame. Each polygon is clipped in camera space (texture
 * coordinates carried along) at z = NEAR and at the sides of a guard band
 * round the screen (GUARD: x -600..1000, y -500..1000), where the GPU's
 * coordinates still fit; then each triangle whose depth varies by more than
 * SPLIT_RATIO across it and that spans more than SPLIT_PX on screen is cut in
 * four (edge midpoints in camera space: the texture follows the perspective),
 * SPLIT_DEPTH times at most. The PS1 GPU maps a texture affinely over a
 * polygon: the bouquet near the camera (Ganryu's ending, 345-399, in front of
 * Michelle) came out in stretched bands; its polygons past the GPU's 11-bit
 * coordinates went missing. Each triangle a POLY_FT3 at its corners' mean
 * depth / 32. */
typedef struct { double c[3], u, v; } Vtx;
static struct { uint32_t o, end, ot; unsigned clut, tpage; double h, ofx, ofy; int full; } emit;
static void emit_tri(const Vtx *a, const Vtx *b, const Vtx *c, int depth) {
    const Vtx *t[3] = {a, b, c};
    double sx[3], sy[3], zlo = 1e9, zhi = 0;
    for (int k = 0; k < 3; k++) {
        sx[k] = emit.ofx + emit.h * t[k]->c[0] / t[k]->c[2];
        sy[k] = emit.ofy + emit.h * t[k]->c[1] / t[k]->c[2];
        if (t[k]->c[2] < zlo) zlo = t[k]->c[2];
        if (t[k]->c[2] > zhi) zhi = t[k]->c[2];
    }
    double far = 0;
    for (int k = 0; k < 3; k++) {
        double dx = sx[k] - sx[(k + 1) % 3], dy = sy[k] - sy[(k + 1) % 3], e = dx * dx + dy * dy;
        if (e > far) far = e;
    }
    if (depth < SPLIT_DEPTH && far > SPLIT_PX * SPLIT_PX && zhi > zlo * SPLIT_RATIO) {
        Vtx m[3];
        for (int k = 0; k < 3; k++) {
            const Vtx *p = t[k], *q = t[(k + 1) % 3];
            for (int i = 0; i < 3; i++) m[k].c[i] = (p->c[i] + q->c[i]) / 2;
            m[k].u = (p->u + q->u) / 2; m[k].v = (p->v + q->v) / 2;
        }
        emit_tri(a, &m[0], &m[2], depth + 1); emit_tri(&m[0], b, &m[1], depth + 1);
        emit_tri(&m[2], &m[1], c, depth + 1); emit_tri(&m[0], &m[1], &m[2], depth + 1);
        return;
    }
    /* A sliver (a flower's flat card seen edge on near the camera: a long
     * orange line across Michelle at 345-359; the PS2's cupped flowers show
     * none) is left out. */
    double area = fabs((sx[1] - sx[0]) * (sy[2] - sy[0]) - (sx[2] - sx[0]) * (sy[1] - sy[0])) / 2;
    if (far > 16 * 16 && area < SLIVER * far) return;
    if (emit.o + TRI_BYTES > emit.end) { emit.full = 1; return; }
    unsigned z = (unsigned)((a->c[2] + b->c[2] + c->c[2]) / 3) >> 5;
    if (z > 0x3fe) z = 0x3fe;
    psx_mod_write_word(emit.o + 4, 0x24808080u);
    for (int k = 0; k < 3; k++) {
        int u = (int)lround(t[k]->u), v = (int)lround(t[k]->v);
        uint32_t uv = (uint32_t)(v & 0xff) << 8 | (uint32_t)(u & 0xff);
        if (k == 0) uv |= (uint32_t)emit.clut << 16;
        if (k == 1) uv |= (uint32_t)emit.tpage << 16;
        psx_mod_write_word(emit.o + 8 + k * 8, ((uint32_t)(int32_t)lround(sy[k]) & 0xffff) << 16 | ((uint32_t)(int32_t)lround(sx[k]) & 0xffff));
        psx_mod_write_word(emit.o + 12 + k * 8, uv);
    }
    uint32_t slot = emit.ot + z * 4;
    psx_mod_write_word(emit.o, (psx_mod_read_word(slot) & 0xffffffu) | 7u << 24);
    psx_mod_write_word(slot, emit.o & 0xffffffu);
    emit.o += TRI_BYTES;
}
/* Sutherland-Hodgman: the part of polygon v[n] where a x + b y + c z + d >= 0. */
enum { CLIP_MAX = 12 };
static int clip_plane(const Vtx *v, int n, Vtx *out, double a, double b, double c, double d) {
    int m = 0;
    for (int k = 0; k < n; k++) {
        const Vtx *p = &v[k], *q = &v[(k + 1) % n];
        double fp = a * p->c[0] + b * p->c[1] + c * p->c[2] + d, fq = a * q->c[0] + b * q->c[1] + c * q->c[2] + d;
        if (fp >= 0 && m < CLIP_MAX) out[m++] = *p;
        if ((fp >= 0) != (fq >= 0) && m < CLIP_MAX) {
            double f = fp / (fp - fq);
            Vtx *r = &out[m++];
            for (int i = 0; i < 3; i++) r->c[i] = p->c[i] + f * (q->c[i] - p->c[i]);
            r->u = p->u + f * (q->u - p->u); r->v = p->v + f * (q->v - p->v);
        }
    }
    return m;
}
static void clip_poly(const Vtx *v, int n) {
    Vtx a[CLIP_MAX], b[CLIP_MAX];
    double h = emit.h, ox = emit.ofx, oy = emit.ofy;
    memcpy(a, v, sizeof *v * (size_t)n);
    /* z >= NEAR; GUARD_X0 <= ox + h x / z <= GUARD_X1; the same for y */
    n = clip_plane(a, n, b, 0, 0, 1, -NEAR);
    n = clip_plane(b, n, a, h, 0, ox - GUARD_X0, 0);
    n = clip_plane(a, n, b, -h, 0, GUARD_X1 - ox, 0);
    n = clip_plane(b, n, a, 0, h, oy - GUARD_Y0, 0);
    n = clip_plane(a, n, b, 0, -h, GUARD_Y1 - oy, 0);
    for (int k = 1; k + 1 < n; k++) emit_tri(&b[0], &b[k], &b[k + 1], 0);
}

/* `stage-off`: a black screen-wide TILE linked BACKDROP_GAP behind the actor's
 * chest (its bone 2) in its order table: what lies further (the stage) is
 * covered, the actor drawn over it, as the PS2's close-up of Ganryu crying on
 * black (cmd 26). Leaving out the stage's own calls instead (the floor, the
 * tiles after 0x8006D014) left the actors out too. */
enum { BACKDROP_GAP = 1500 };
static int backdrop = -1;
static uint32_t backdrop_tiles;
void tekken3_cine_backdrop(int actor) { backdrop = actor; }
static void draw_backdrop(unsigned pl, const uint32_t *ctrl, uint32_t ot) {
    if (backdrop != (int)pl) return;
    if (!backdrop_tiles && !(backdrop_tiles = psx_mod_alloc_gpu_dma_memory(2 * 16, 16))) return;
    uint32_t actor = tekken3_actor(pl), b = actor + TEKKEN3_ACTOR_BONES + 2 * TEKKEN3_BONE_SIZE;
    double w[3], c[3];
    for (int i = 0; i < 3; i++) w[i] = (int32_t)psx_mod_read_word(b + 0x14 + 4 * (uint32_t)i);
    project(ctrl, actor, w, c);
    unsigned z = c[2] < 0 ? 0 : ((unsigned)c[2] + BACKDROP_GAP) >> 5;
    if (z > 0x3fe) z = 0x3fe;
    uint32_t t = backdrop_tiles + 16 * ((ot >> 12) & 1), slot = ot + z * 4;
    psx_mod_write_word(t + 4, 0x60000000u);                     /* TILE, black */
    psx_mod_write_word(t + 8, (uint32_t)(-320) & 0xffffu);      /* x -320, y 0 */
    psx_mod_write_word(t + 12, 480u << 16 | 1023u);             /* past both widescreen margins */
    psx_mod_write_word(t, (psx_mod_read_word(slot) & 0xffffffu) | 3u << 24);
    psx_mod_write_word(slot, t & 0xffffffu);
}

void tekken3_cine_props_actor(unsigned pl, const uint32_t *ctrl, uint32_t ot) {
    if (pl < 2) draw_backdrop(pl, ctrl, ot);
    if (pl >= 2 || !now[pl].step) return;
    const Tekken3CineProp *s = now[pl].step;
    Prop *p = find(s->name);
    static int told_missing;
    if (!p) {
        if (!told_missing++) fprintf(stderr, "Cine props: no prop \"%s\" in the pack, not drawn\n", s->name);
        return;
    }
    if (!psx_mod_gpu_high_vram_ready() || !choose()) return;
    if (!pack.packets) {
        uint32_t a = psx_mod_alloc_gpu_dma_memory(4 * TRIS_MAX * TRI_BYTES, 16);
        if (!a || !psx_mod_gpu_high_vram_source(a, 4 * TRIS_MAX * TRI_BYTES)) {
            static int told;
            if (!told++) fprintf(stderr, "Cine props: no GPU-DMA packet memory or upper-half source left\n");
            return;
        }
        pack.packets = a;
    }
    upload(p);
    uint32_t actor = tekken3_actor(pl);
    /* Prop frame -> the bones' world. Held: the bone's matrix (actor + 0x8F4 +
     * 68 bone: rotation x 4096 by rows, the position at +0x14) after the
     * step's. Set down, the step gives the cinematic's frame (its camera's):
     * the bones' world turned by the actor's place angle about its place
     * (x' = x cos a + z sin a, z' = z cos a - x sin a; measured on Ganryu's
     * ending, angle 0x4000): turned back by -a. */
    double R[9], T[3], B[9], b[3];
    for (int i = 0; i < 9; i++) R[i] = s->m[i] / 4096.0;
    for (int i = 0; i < 3; i++) T[i] = s->m[9 + i];
    if (s->bone >= 0) {
        uint32_t m = actor + TEKKEN3_ACTOR_BONES + (uint32_t)s->bone * TEKKEN3_BONE_SIZE;
        for (int i = 0; i < 9; i++) B[i] = (int16_t)psx_mod_read_half(m + 2 * (uint32_t)i) / 4096.0;
        for (int i = 0; i < 3; i++) b[i] = (int32_t)psx_mod_read_word(m + 0x14 + 4 * (uint32_t)i);
    } else {
        const int *pc = now[pl].place;
        double ang = pc[3] * 2 * 3.141592653589793 / 65536, ca = cos(ang), sa = sin(ang);
        double At[9] = {ca, 0, -sa, 0, 1, 0, sa, 0, ca}, P[3] = {pc[0], pc[1], pc[2]};
        memcpy(B, At, sizeof B);
        for (int i = 0; i < 3; i++) b[i] = P[i] - (At[3 * i] * P[0] + At[3 * i + 1] * P[1] + At[3 * i + 2] * P[2]);
    }
    double R2[9], T2[3];
    for (int i = 0; i < 3; i++) {
        for (int j = 0; j < 3; j++) R2[3 * i + j] = B[3 * i] * R[j] + B[3 * i + 1] * R[3 + j] + B[3 * i + 2] * R[6 + j];
        T2[i] = b[i] + B[3 * i] * T[0] + B[3 * i + 1] * T[1] + B[3 * i + 2] * T[2];
    }
    /* The eye inside the prop's box (its points' own frame) with part of it
     * behind the camera: not drawn. Ganryu's close-up (586-675) has the camera
     * inside the bouquet on the PS2 (its points -241 to 174 deep), which shows
     * none of it; drawn, its ribbon filled the screen. The box alone is not
     * enough: a cone's box reaches far past it (345-359, the bouquet 364 to
     * 726 deep, the eye inside its box). */
    int inside = 0;
    {
        double eye[3] = {0, 0, 0}, w[3], d[3], loc[3], RT[9];
        /* the eye in the bones' world: undo the actor's view (bone 2, then the GTE) */
        uint32_t bone = actor + TEKKEN3_ACTOR_BONES + 2 * TEKKEN3_BONE_SIZE;
        double m[9], r[9];
        for (unsigned i = 0; i < 9; i++) m[i] = (int16_t)psx_mod_read_half(bone + i * 2) / 4096.0;
        int16_t g[9] = {(int16_t)ctrl[0], (int16_t)(ctrl[0] >> 16), (int16_t)ctrl[1], (int16_t)(ctrl[1] >> 16),
                        (int16_t)ctrl[2], (int16_t)(ctrl[2] >> 16), (int16_t)ctrl[3], (int16_t)(ctrl[3] >> 16), (int16_t)ctrl[4]};
        for (int i = 0; i < 9; i++) r[i] = g[i] / 4096.0;
        double l[3];
        for (int i = 0; i < 3; i++) l[i] = -( (double)(int32_t)ctrl[5 + 0] * r[0 * 3 + i] + (double)(int32_t)ctrl[5 + 1] * r[1 * 3 + i] + (double)(int32_t)ctrl[5 + 2] * r[2 * 3 + i]);
        for (int i = 0; i < 3; i++) w[i] = (int32_t)psx_mod_read_word(bone + 0x14 + 4 * (uint32_t)i) + m[3 * i] * l[0] + m[3 * i + 1] * l[1] + m[3 * i + 2] * l[2];
        (void)eye;
        for (int i = 0; i < 3; i++) d[i] = w[i] - T2[i];
        /* R2 is a rotation times a scale: its inverse is R2^T / scale^2 */
        double sc2 = R2[0] * R2[0] + R2[3] * R2[3] + R2[6] * R2[6];
        for (int i = 0; i < 9; i++) RT[i] = R2[(i % 3) * 3 + i / 3] / sc2;
        for (int i = 0; i < 3; i++) loc[i] = RT[3 * i] * d[0] + RT[3 * i + 1] * d[1] + RT[3 * i + 2] * d[2];
        inside = loc[0] > p->lo[0] && loc[0] < p->hi[0] && loc[1] > p->lo[1] && loc[1] < p->hi[1] && loc[2] > p->lo[2] && loc[2] < p->hi[2];
    }
    static double cam[POINTS_MAX][3];
    for (unsigned k = 0; k < p->points; k++) {
        const unsigned char *q = p->point + 6 * k;
        double l[3] = {(int16_t)tekken3_rd16(q), (int16_t)tekken3_rd16(q + 2), (int16_t)tekken3_rd16(q + 4)}, w[3];
        for (int i = 0; i < 3; i++) w[i] = T2[i] + R2[3 * i] * l[0] + R2[3 * i + 1] * l[1] + R2[3 * i + 2] * l[2];
        camera_space(ctrl, actor, w, cam[k]);
        if (inside && cam[k][2] < 0) return;
    }
    unsigned u0 = p->x % 64 * 4, v0 = (p->y - 512) % 256;
    emit.o = pack.packets + (pl * 2 + ((ot >> 12) & 1)) * TRIS_MAX * TRI_BYTES;
    emit.end = emit.o + TRIS_MAX * TRI_BYTES;
    emit.ot = ot; emit.full = 0;
    emit.tpage = (unsigned)(p->x / 64 | ((p->y - 512) / 256) << 4 | 0x800);
    emit.h = (double)(ctrl[26] & 0xffff); emit.ofx = (int32_t)ctrl[24] / 65536.0; emit.ofy = (int32_t)ctrl[25] / 65536.0;
    for (unsigned i = 0; i < p->polygons; i++) {
        const unsigned char *f = p->polygon + 20 * i;
        unsigned n = f[0];
        emit.clut = (unsigned)(0x8000 | (p->clut_y + f[1] - 512) << 6 | p->clut_x / 16);
        Vtx v[4];
        for (unsigned c = 0; c < n; c++) {
            memcpy(v[c].c, cam[tekken3_rd16(f + 4 + 2 * c)], sizeof v[c].c);
            v[c].u = u0 + f[12 + 2 * c]; v[c].v = v0 + f[13 + 2 * c];
        }
        clip_poly(v, 3);
        if (n == 4) { Vtx w[3] = {v[1], v[3], v[2]}; clip_poly(w, 3); }
    }
    static int told_full;
    if (emit.full && !told_full++) fprintf(stderr, "Cine props: more than %d triangles in a frame, the rest left out\n", TRIS_MAX);
}

/* The upper half asked for when the pack is there (TTT Stages asks for it too). */
static void props_activate(void) {
    char path[4096];
    if (snprintf(path, sizeof path, "%s/ttt-props.bin", tekken3_ps2_effects_dir()) >= (int)sizeof path) return;
    FILE *f = fopen(path, "rb");
    if (!f) return;
    fclose(f);
    if (!psx_mod_gpu_high_vram_enable()) fprintf(stderr, "Cine props: no upper VRAM half, the props will not be drawn\n");
}

PSX_MOD_CONSTRUCTOR(register_cine_props) {
    (void)psx_mod_register_activation_plugin("tekken3.cine-props", props_activate);
}
