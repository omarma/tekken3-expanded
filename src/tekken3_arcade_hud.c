/* The fight HUD drawn with the arcade board's finer art (F41, 2026-11-20).
 *
 * hud-arcade.bin (tools/arcade_stages/hud.py, beside the arcade stages'
 * packs) holds sets of the board's 4-bit cells, each standing for a PS1
 * sprite: font 2 (the announcements: ROUND, READY?, K.O., PERFECT!...), PS1
 * 24 x 40 cells on page 14 (x 896), board 32 x 40; the round timer's digits
 * and infinity sign, PS1 16 x 46 (page 14, v 208), board 20 x 46; font 1
 * (STAGE n, WINNER, CONTINUE?...), PS1 14 x 24 (page 13 from u 172), board
 * 18 x 24; font 0 (the HUD's STAGE n and time, menus...), PS1 10 x 16 (page
 * 13, v 192..255), board 12 x 16, both fonts paired by character; the round
 * marks, PS1 15 x 18 (page 13, u 240, v 168), board 20 x 18.
 * Above native resolution, a PS1 sprite of such a cell (same page, UV and
 * size) is drawn over the same screen rectangle from the board's cell,
 * through the sprite's own palette, whatever it is
 * (psx_mod_gpu_sprite_hd_set_indexed): the two machines order the palettes'
 * colours alike.
 *
 * Each cell is also a region (psx_mod_gpu_sprite_hd_region_set): the
 * textured polygons that scale a glyph draw the board's too (the team
 * grid's and the results' scrolling TEKKEN band, sel_grid_bg_draw and its
 * twin in overlay 9, font 2 cells doubled; the moveset cards, font 1).
 *
 * Every screen: the game prints fonts 0, 1 and 2 (and font 3, font 2's
 * cells a pixel closer) through text_printf alone; text_timer_draw draws the
 * digits for the round timer and the selector's countdown; round_marks_draw
 * the marks in every fight HUD but Team Battle's and Tekken Force's (won and
 * empty: the same cell, two palettes).
 *
 * The cells go to 16 x 64 areas of the upper VRAM half outside the stage,
 * TTT Hitspark, the wolf, Unknown's weapons, the PS2 lasers, a cinematic's
 * props while it holds them and, while they are up, the selector's HD tiles
 * and portraits; chosen again whenever one of those changes (the props: the
 * HUD's next choice keeps clear of them, and they keep clear of its art).
 * On the title, the mode menu, the options (states 3..5), the selectors
 * and the loading screen (states 9..11, then 8 until the fight), once the
 * stage has stopped drawing, the loaded stage's rectangles count as free, as
 * for the selector's tiles, and the stage puts them back before it draws
 * again (tekken3_stage_high_vram_disturbed). A set that does not fit
 * beside them keeps the PS1's cells (the sets in the file's order), the
 * others are drawn: with the selector's portraits still up while the next
 * stage loads, under the loading screen's still picture. The PS2
 * lasers, Unknown's weapons and a cinematic's props keep clear of the
 * areas, the logo, the loading background's copies, the select art and the
 * ranking's tiles once chosen (tekken3_arcade_hud_high_vram_used).
 *
 * The title logo (menu_screen_draw: the title, the mode menu, the options'
 * blue background): the PS1 draws its 368 x 480 8-bit logo (VRAM x 512, y
 * 0) in 24 sprites, three columns of 128, 128 and 112 texels in two rows,
 * one palette a block (rows 506..511 at x 512, the options' rows 500..505).
 * While those texels are in VRAM (their fingerprint), the board's 512 x 480
 * logo goes to a 256 x 480 rectangle of the upper half, each block's part
 * written with the indices of that block's own palette (each colour of the
 * board's logo is in it; its background, index 0, takes the block's
 * background index), and the 24 sprites draw it through the game's
 * palettes, the blue ones included.
 *
 * The loading screen's background (loading_bg_draw): 42 textured quads, a
 * 6 x 7 grid of 32 x 32 4-bit cells of a 192 x 224 image (page 13), each
 * with its own 16-colour palette (rows 500..502), drawn once. Its texels
 * (u 0..172 seen; the columns past it hold font 1) are the board's 256 x
 * 240 background narrowed 1.4875 times, rows 10..233. While those texels
 * are in VRAM (their fingerprint; the game loads them some 18 frames before
 * it draws), two 15-bit copies of the board's background (hud.py builds
 * them cell by cell: a quad shows texels 32 k .. 32 k + 31 of its cell, and
 * the copies join where the PS1 drops a texel) go to the upper half, one
 * for the quads of columns 1-5 (u 0..160), one for those of column 6 (u
 * 160..192), and the quads draw them
 * (psx_mod_gpu_texture_hd_set, slots 2..7: two regions on each palette
 * row): the board's colours.
 *
 * The character select (state 9: Arcade, Time Attack, Survival, Practice,
 * Tekken Force; sel_bg_draw) scrolls a background of ten 4-bit plates, PS1
 * 48 x 64 (page x 512, y 256, each with its CLUT on row 499), as windows of
 * them (40 or 48 texels wide, cut at the screen's top). On that screen alone
 * (the set's SELECTOR flag) the board's 64 x 64 plates take 16 x 64 areas
 * too, their colours mapped to the PS1 CLUT's (the set's BOARD_PALETTE: the
 * cell carries the board's palette), and any sprite inside a plate draws the
 * same window of the board's (psx_mod_gpu_sprite_hd_region_set).
 * The banner under them (PLAYER / THE KING OF IRON FIST TOURNAMENT 3 /
 * SELECT, three 4-bit pieces in six sprites, page x 576, y 256) takes the
 * board's 288 x 128 banner, in its colours: hud.py cuts each sprite's part
 * of it onto a 15-bit sheet ('SELS'), put on that screen alone in a free
 * rectangle of the upper half; each PS1 region draws its part.
 *
 * The rankings (states 16 and 17) draw each stock fighter's 32 x 58 icon as
 * the selector does (the icon table 0x8002152C): while the selector's tiles
 * are not up, the HD tiles (B186, 64 x 116, tekken3_ttt1_stock_face_hd) of
 * the characters in the ranking's rows (ranking_screen, at most 10) go to
 * the room left in the upper half after the cells, and the icons draw them.
 *
 * TEKKEN3_ARCADE_HUD=0: the PS1 HUD. */
#include "gpu.h"
#include "mod_plugins.h"
#include "tekken3_game.h"
#include "tekken3_t3_roster.h"
#include "tekken3_arcade_hud.h"
#include "tekken3_arcade_stages.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_ttt1_wolf.h"
#include "tekken3_ttt1_ps2_weapons.h"
#include "tekken3_ttt1_roster.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern const char *tekken3_arcade_stages_dir(void);
extern unsigned tekken3_stage_draws(void);
extern int tekken3_ps2_laser_high_vram_used(int x, int y, int w, int h);
extern int tekken3_cine_props_high_vram_used(int x, int y, int w, int h);

enum { SCREEN = TEKKEN3_SCREEN, PHASE = TEKKEN3_PHASE,    /* not read: they keep this enum unsigned */
       VERSION = 7, MAX_SETS = 8, MAX_CELLS = 256, MAX_AREAS = 128,
       SLOT0 = 256,                           /* after the selectors' slots */
       REGION_SLOTS = 256,                    /* psx_mod_gpu_sprite_hd_region_set's */
       AREA_W = 16, AREA_H = 64 };            /* halfwords x lines */
/* a set's flags (hud.py) */
enum { REGION = 1,                            /* the PS1 sprites show windows of the cell */
       BOARD_PALETTE = 2,                     /* each cell carries the board's palette, mapped to the PS1 CLUT's */
       SELECTOR = 4,                          /* in VRAM on the character select (state 9) only */
       NOT_SELECTOR = 8 };                    /* not drawn there: out of VRAM on it */

typedef struct {
    unsigned page, w, h;                      /* the PS1 sprite */
    unsigned aw, ah, hw;                      /* the board's cell: texels, halfwords */
    unsigned first, count, flags;             /* its cells in art.cell */
    unsigned per_area, across, areas;         /* cells in an area, across it; areas it needs */
} Set;

static struct {
    int ok;
    unsigned sets, cells, areas;
    Set set[MAX_SETS];
    uint8_t u[MAX_CELLS], v[MAX_CELLS];
    uint16_t clut[MAX_CELLS];                 /* BOARD_PALETTE: the PS1 sprite's CLUT word */
    const uint8_t *pal[MAX_CELLS];            /* BOARD_PALETTE: the board's 16 colours (u16 LE) */
    const uint8_t *cell[MAX_CELLS];           /* aw x ah indices, one a byte */
    uint8_t *file;
} art;

/* The title logo: the board's, and where the PS1's lies. */
enum { LOGO_W = 512, LOGO_H = 480, LOGO_PS1_X = 512, LOGO_PS1_HW = 184,
       LOGO_HW = 256, LOGO_SLOT0 = SLOT0 + 224 };
#define LOGO_PRINT 0x5fc5a1f2u                /* the PS1 logo's texels, one row in 8 (U.S. disc) */
static const unsigned logo_x0[3] = { 0, 178, 356 }, logo_x1[3] = { 178, 356, 512 };   /* board texels */
static const unsigned logo_hx[3] = { 0, 89, 178 };                                     /* in the rectangle */
static const unsigned logo_ps1_u[3] = { 0, 128, 0 }, logo_ps1_w[3] = { 128, 128, 112 };
static const unsigned logo_ps1_page[3] = { 8, 8, 10 };
static struct { int ok; const uint16_t *pal; const uint8_t *idx; } logo;
static uint16_t logo_buf[LOGO_H * LOGO_HW];

/* The loading screen's background: the board's, and the PS1's place. */
enum { BG_PS1_X = 832, BG_PS1_HW = 43, BG_ROWS = 224, BG_MAX_W = 256, BG_MAX_H = 256, BG_SLOT0 = 2 };
#define BG_PRINT 0x15be3783u                  /* the PS1 background's texels, one row in 4 (U.S. disc) */
/* its copies: wa x h for the quads of columns 1-5, wb x h for column 6 */
static struct { int ok; unsigned wa, wb, h; const uint16_t *pal; const uint8_t *idx;
                unsigned bands; const uint8_t *band;   /* the board's band's palette indices ('VSBN') */
                uint32_t tint; } vsbg;                  /* the band colour the copies carry (+1; 0: none yet) */
/* The PS1's band behind STAGE n / FIGHT n (loading_panel_draw): the loading
 * screen's objects from 0x800B8D60, 0x28 bytes each, kind 3, colour (GPU
 * 0xBBGGRR) at +0x14 (loading_panel_add, loading_panel_color_table). */
enum { LOADING_OBJS = 0x800b8d60, LOADING_OBJ = 0x28, LOADING_OBJ_COUNT = 0x40, PANEL_KIND = 3,
       ARCADE_PURPLE = 0x800068 };             /* Arcade's band (loading_panel_color_table[0]): the board's own */
static uint16_t bg_buf[BG_MAX_H * 2 * BG_MAX_W];

/* The character select's sheets: parts of the board's art, each drawn by the
 * PS1 sprites inside a region; 15-bit ('SELS'), or the board's 8-bit indices
 * ('SELI') the game maps to each region's PS1 4-bit indices (indexed). */
enum { MAX_SHEETS = 12, SHEET_REGION = 13 };   /* a region: u8 page, u, v, w, h, u16 x, y, w, h */
typedef struct {
    unsigned w, h, regions, indexed;          /* w, h: texels */
    const uint8_t *region, *px;
    uint16_t *texels;                         /* indexed: the 4-bit sheet, (w / 4) x h halfwords */
} Sheet;
static struct { unsigned n; Sheet s[MAX_SHEETS]; } sels;
static uint16_t sheet_row[256];
static unsigned sheet_hw(const Sheet *S) { return S->indexed ? S->w / 4 : S->w; }

/* The stock fighters' HD tiles on the rankings' icons. */
enum { FACES = 21, FACE_W = 64, FACE_H = 116, FACE_SLOT0 = SLOT0 + 192,
       ICON_TABLE = 0x8002152c,
       RANKING = 0x800cb878, RANKING_COUNT = RANKING + 0x0c, RANKING_IDS = RANKING + 0x0e, RANKING_ROWS = 10 };
static const unsigned ogre_rows[3] = { 24, 24, 10 };       /* True Ogre's icon: three strips */

static struct {
    int chosen;                               /* 1: chosen beside the following */
    unsigned generation; int wolf, roster, nostage, logo;
    int logo_x;                               /* the logo's rectangle (y 512), -1: none */
    int bg;                                   /* the loading background's texels are in VRAM */
    int faces;                                /* a ranking is up */
    uint32_t face_list;                       /* its rows' characters (a fingerprint) */
    int face_x[FACES], face_y[FACES];         /* each tile's place, -1: none */
    int bg_ax, bg_ay, bg_bx, bg_by;           /* its two copies (-1: none) */
    int selector;                             /* the character select is up: the SELECTOR sets too */
    int sheet_x[MAX_SHEETS], sheet_y[MAX_SHEETS];   /* the select's sheets (-1: none) */
    unsigned x[MAX_AREAS], y[MAX_AREAS];
    int area0[MAX_SETS];                      /* each set's first area; -1: the PS1's cells */
} place;
static int registered;

static int enabled(void) {
    static int on = -1;
    if (on < 0) { const char *e = getenv("TEKKEN3_ARCADE_HUD"); on = !(e && !strcmp(e, "0")); }
    return on;
}

/* 'T3AH', u16 version, u8 sets; per set: u8 PS1 page, PS1 w, h, board w, h,
 * count, flags; per cell: u8 PS1 u, v, (BOARD_PALETTE: u16 CLUT word, 16 x
 * u16 board colours), board w x h indices. */
static void load(void) {
    static int tried;
    if (tried) return;
    tried = 1;
    const char *dir = tekken3_arcade_stages_dir();
    if (!dir) return;
    char path[4096];
    snprintf(path, sizeof path, "%s/hud-arcade.bin", dir);
    FILE *f = fopen(path, "rb");
    if (!f) return;
    fseek(f, 0, SEEK_END); long n = ftell(f); fseek(f, 0, SEEK_SET);
    uint8_t *b = n > 16 ? malloc((size_t)n) : NULL;
    if (!b || fread(b, 1, (size_t)n, f) != (size_t)n) { free(b); fclose(f); return; }
    fclose(f);
    const uint8_t *p = b, *end = b + n;
#define NEED(k) do { if (p + (k) > end) goto bad; } while (0)
    NEED(7);
    if (memcmp(p, "T3AH", 4) || (p[4] | p[5] << 8) != VERSION) goto bad;
    art.sets = p[6]; p += 7;
    if (art.sets > MAX_SETS) goto bad;
    for (unsigned s = 0; s < art.sets; s++) {
        Set *S = &art.set[s];
        NEED(7);
        S->page = p[0]; S->w = p[1]; S->h = p[2];
        S->aw = p[3]; S->ah = p[4]; S->count = p[5]; S->flags = p[6]; p += 7;
        S->hw = (S->aw + 3) / 4;
        if (!S->w || !S->h || !S->aw || !S->ah || S->hw > AREA_W || S->ah > AREA_H ||
            art.cells + S->count > MAX_CELLS) goto bad;
        S->across = AREA_W / S->hw;
        S->per_area = S->across * (AREA_H / S->ah);
        S->first = art.cells;
        unsigned extra = S->flags & BOARD_PALETTE ? 34 : 0;
        for (unsigned i = 0; i < S->count; i++, art.cells++) {
            NEED(2 + extra + S->aw * S->ah);
            art.u[art.cells] = p[0]; art.v[art.cells] = p[1];
            art.clut[art.cells] = extra ? (uint16_t)(p[2] | p[3] << 8) : 0;
            art.pal[art.cells] = extra ? p + 4 : NULL;
            art.cell[art.cells] = p + 2 + extra;
            p += 2 + extra + S->aw * S->ah;
        }
        S->areas = (S->count + S->per_area - 1) / S->per_area;
        art.areas += S->areas;
    }
    if (p + 8 <= end && !memcmp(p, "LOGO", 4) && (p[4] | p[5] << 8) == LOGO_W && (p[6] | p[7] << 8) == LOGO_H) {
        p += 8;
        NEED(512 + LOGO_W * LOGO_H);
        logo.pal = (const uint16_t *)(const void *)p; logo.idx = p + 512; logo.ok = 1;
        p += 512 + LOGO_W * LOGO_H;
    }
    if (p + 10 <= end && !memcmp(p, "VSBG", 4)) {
        vsbg.wa = p[4] | p[5] << 8; vsbg.wb = p[6] | p[7] << 8; vsbg.h = p[8] | p[9] << 8;
        p += 10;
        if (!vsbg.wa || vsbg.wa > BG_MAX_W || !vsbg.wb || vsbg.wb > BG_MAX_W || !vsbg.h || vsbg.h > BG_MAX_H) goto bad;
        NEED(512 + (vsbg.wa + vsbg.wb) * vsbg.h);
        vsbg.pal = (const uint16_t *)(const void *)p; vsbg.idx = p + 512; vsbg.ok = 1;
        p += 512 + (vsbg.wa + vsbg.wb) * vsbg.h;
    }
    if (p + 5 <= end && !memcmp(p, "VSBN", 4)) {
        vsbg.bands = p[4]; p += 5;
        NEED(vsbg.bands);
        vsbg.band = p; p += vsbg.bands;
    }
    for (unsigned indexed = 0; indexed < 2; indexed++) {
        if (p + 5 > end || memcmp(p, indexed ? "SELI" : "SELS", 4)) continue;
        unsigned n = p[4], bytes = indexed ? 1 : 2;
        p += 5;
        if (sels.n + n > MAX_SHEETS) goto bad;
        for (unsigned k = 0; k < n; k++) {
            NEED(5);
            unsigned w = p[0] | p[1] << 8, h = p[2] | p[3] << 8, r = p[4];
            p += 5;
            if (!w || w > 256 || !h || h > 256 || (indexed && w % 4)) goto bad;
            NEED(r * SHEET_REGION + bytes * w * h);
            Sheet *S = &sels.s[sels.n++];
            S->w = w; S->h = h; S->regions = r; S->indexed = indexed;
            S->region = p; S->px = p + r * SHEET_REGION;
            S->texels = indexed ? calloc((size_t)(w / 4) * h, 2) : NULL;
            if (indexed && !S->texels) goto bad;
            p += r * SHEET_REGION + bytes * w * h;
        }
    }
#undef NEED
    if (art.areas > MAX_AREAS) goto bad;
    art.file = b; art.ok = psx_mod_gpu_high_vram_enable();
    fprintf(stderr, "Arcade HUD: %u sets, %u cells read from %s\n", art.sets, art.cells, path);
    return;
bad:
    free(b);
    fprintf(stderr, "Arcade HUD: %s is not a hud-arcade.bin of version %d\n", path, VERSION);
}

/* No stage draws on the title, the mode menu, the options, the selectors and
 * the loading screen, once the last frames of the fight are drawn: the stage
 * has not drawn for STAGE_QUIET frames (stage_quiet_tick, each frame). */
enum { STAGE_QUIET = 4, ROSTER_QUIET = 4 };
static unsigned stage_quiet;
static void stage_quiet_tick(void) {
    static unsigned last;
    unsigned d = tekken3_stage_draws();
    if (d != last) { last = d; stage_quiet = 0; }
    else if (stage_quiet < STAGE_QUIET) stage_quiet++;
}
static int stage_idle(void) {
    unsigned state = tekken3_screen();
    int loading = state == TEKKEN3_SCREEN_FIGHT && tekken3_phase() < TEKKEN3_FIGHT_PHASE_READY;    /* after the loading screen */
    return ((state >= TEKKEN3_SCREEN_TITLE && state <= TEKKEN3_SCREEN_OPTIONS) ||
            (state >= TEKKEN3_SCREEN_SELECTOR && state <= TEKKEN3_SCREEN_LOADING) ||
            state == TEKKEN3_SCREEN_NAME_ENTRY || state == TEKKEN3_SCREEN_RANKING || loading) &&
           stage_quiet >= STAGE_QUIET;
}

/* Whether the PS1's title logo is in VRAM: its texels' fingerprint, one row in 8. */
static int logo_in_vram(void) {
    const uint16_t *v = gpu_get_vram();
    if (!logo.ok || !v || tekken3_screen() == TEKKEN3_SCREEN_FIGHT) return 0;
    uint32_t h = 0x811C9DC5u;
    for (unsigned y = 0; y < LOGO_H; y += 8)
        for (unsigned x = 0; x < LOGO_PS1_HW; x++) h = (h ^ v[y * 1024 + LOGO_PS1_X + x]) * 0x01000193u;
    return h == LOGO_PRINT;
}

/* Whether the PS1's loading background is in VRAM: its texels' fingerprint, one row in 4. */
static int bg_in_vram(void) {
    const uint16_t *v = gpu_get_vram();
    if (!vsbg.ok || !v) return 0;
    uint32_t h = 0x811C9DC5u;
    for (unsigned y = 0; y < BG_ROWS; y += 4)
        for (unsigned x = 0; x < BG_PS1_HW; x++) h = (h ^ v[y * 1024 + BG_PS1_X + x]) * 0x01000193u;
    return h == BG_PRINT;
}

static int ov(int x, int y, int w, int h, int rx, int ry, int rw, int rh) {
    return rx >= 0 && x < rx + rw && rx < x + w && y < ry + rh && ry < y + h;
}
static int on_bg(int x, int y, int w, int h) {
    return ov(x, y, w, h, place.bg_ax, place.bg_ay, (int)vsbg.wa, (int)vsbg.h) ||
           ov(x, y, w, h, place.bg_bx, place.bg_by, (int)vsbg.wb, (int)vsbg.h);
}

static int on_logo(int x, int y, int w, int h) {
    return place.logo_x >= 0 && x < place.logo_x + LOGO_HW && place.logo_x < x + w && y < 512 + LOGO_H && 512 < y + h;
}

static int on_sheet(int x, int y, int w, int h) {
    for (unsigned k = 0; k < sels.n; k++)
        if (ov(x, y, w, h, place.sheet_x[k], place.sheet_y[k], (int)sheet_hw(&sels.s[k]), (int)sels.s[k].h)) return 1;
    return 0;
}

/* The character select draws no hit effect: TTT Hitspark's cells count as
 * free there (it compares its images with the half before it draws, and
 * puts them back). */
static int area_free(int x, int y, int w, int h) {
    return (place.nostage || !tekken3_stage_high_vram_used(x, y, w, h)) &&
           (place.selector || !tekken3_hit_effect_high_vram_used(x, y, w, h)) &&
           !tekken3_ttt1_wolf_high_vram_used(x, y, w, h) && !tekken3_ps2_weapons_high_vram_used(x, y, w, h) &&
           !tekken3_ps2_laser_high_vram_used(x, y, w, h) && !tekken3_ttt1_roster_high_vram_used(x, y, w, h) &&
           !tekken3_cine_props_high_vram_used(x, y, w, h);
}

static void clear_slots(void) {
    for (unsigned s = SLOT0; s < SLOT0 + MAX_CELLS; s++) psx_mod_gpu_sprite_hd_clear(s);
    for (unsigned s = 0; s < REGION_SLOTS; s++) psx_mod_gpu_sprite_hd_region_clear(s);
    for (unsigned s = BG_SLOT0; s < BG_SLOT0 + 6; s++) psx_mod_gpu_texture_hd_clear(s);
    registered = 0;
}

static void choose(void) {
    unsigned generation = tekken3_stage_high_vram_generation();
    int wolf = tekken3_ttt1_wolf_high_vram_used(640, 512, 16, 64);
    int roster = tekken3_ttt1_roster_high_vram_mode(), nostage = stage_idle();
    int want_logo = logo_in_vram(), want_bg = bg_in_vram();
    unsigned state = tekken3_screen();
    int want_faces = (state == TEKKEN3_SCREEN_NAME_ENTRY || state == TEKKEN3_SCREEN_RANKING) && roster == 0,
        want_selector = state == TEKKEN3_SCREEN_SELECTOR;
    /* the ranking's rows (ranking_screen, overlay 6): only their characters' tiles are needed */
    int listed[FACES] = { 0 };
    uint32_t list = 0;
    if (want_faces) {
        unsigned count = psx_mod_read_half(RANKING_COUNT);
        for (unsigned i = 0; i < count && i < RANKING_ROWS; i++) {
            unsigned id = psx_mod_read_half(RANKING_IDS + 2 * i);
            if (id < FACES) listed[id] = 1;
            list = (list ^ (id + 1)) * 0x01000193u;
        }
    }
    if (place.chosen && place.generation == generation && place.wolf == wolf && place.roster == roster &&
        place.nostage == nostage && place.logo == want_logo && place.bg == want_bg && place.faces == want_faces &&
        place.face_list == list && place.selector == want_selector)
        return;
    /* When a selector gives its tiles back (the loading screen), its last
     * frame may still draw them: the room they leave is taken ROSTER_QUIET
     * frames later (the stage and the wolf, which only take room, at once). */
    static unsigned roster_quiet;
    if (place.chosen && place.roster == 1 && roster != 1 && place.generation == generation && place.wolf == wolf &&
        roster_quiet < ROSTER_QUIET) {
        roster_quiet++;
        return;
    }
    roster_quiet = 0;
    place.chosen = 1; place.generation = generation; place.wolf = wolf; place.roster = roster;
    place.nostage = nostage; place.logo = want_logo; place.bg = want_bg; place.faces = want_faces;
    place.face_list = list; place.selector = want_selector;
    clear_slots();                            /* the former areas may be someone else's now */
    place.logo_x = -1;
    if (want_logo)                            /* page-aligned: each column stays inside one 8-bit page */
        for (int x = 0; x + LOGO_HW <= 1024 && place.logo_x < 0; x += 64)
            if (area_free(x, 512, LOGO_HW, LOGO_H)) place.logo_x = x;
    if (want_logo && place.logo_x < 0)
        fprintf(stderr, "Arcade HUD: no 256 x 480 rectangle free in the upper VRAM half: the PS1's title logo\n");
    /* the loading background's copies, page-aligned (15-bit pages) */
    place.bg_ax = place.bg_bx = -1;
    for (int y = 512; want_bg && y <= 768 && place.bg_bx < 0; y += 256)
        for (int x = 0; x + 256 <= 1024 && place.bg_bx < 0; x += 64) {
            if (place.bg_ax < 0) {
                if (area_free(x, y, (int)vsbg.wa, (int)vsbg.h) && !on_logo(x, y, (int)vsbg.wa, (int)vsbg.h)) {
                    place.bg_ax = x; place.bg_ay = y;
                }
            } else if (area_free(x, y, (int)vsbg.wb, (int)vsbg.h) && !on_logo(x, y, (int)vsbg.wb, (int)vsbg.h) &&
                       !on_bg(x, y, (int)vsbg.wb, (int)vsbg.h)) {
                place.bg_bx = x; place.bg_by = y;
            }
        }
    if (place.bg_bx < 0) place.bg_ax = -1;
    if (want_bg && place.bg_ax < 0)
        fprintf(stderr, "Arcade HUD: no room in the upper VRAM half for the loading background: the PS1's\n");
    /* the character select's sheets first, from the top (the 16-line ones in
     * the gap under the selector's tiles), each inside one texture page (256
     * lines; 64 halfwords for the 4-bit ones, 256 for the 15-bit ones) */
    for (unsigned k = 0; k < MAX_SHEETS; k++) place.sheet_x[k] = -1;
    for (unsigned k = 0; want_selector && k < sels.n; k++) {
        int w = (int)sheet_hw(&sels.s[k]), h = (int)sels.s[k].h, page_w = sels.s[k].indexed ? 64 : 256;
        for (int y = 512; y + h <= 1024 && place.sheet_x[k] < 0; y += 4) {
            if ((y - 512) % 256 + h > 256) continue;
            for (int x = 0; x + w <= 1024 && place.sheet_x[k] < 0; x += AREA_W)
                if (x % 64 + w <= page_w && area_free(x, y, w, h) && !on_logo(x, y, w, h) && !on_bg(x, y, w, h) &&
                    !on_sheet(x, y, w, h)) {
                    place.sheet_x[k] = x; place.sheet_y[k] = y;
                }
        }
        if (place.sheet_x[k] < 0)
            fprintf(stderr, "Arcade HUD: no %d x %d rectangle free in the upper VRAM half: the PS1's select art\n", w, h);
    }
    /* the areas the sets drawn on this screen need */
    unsigned need = 0;
    for (unsigned s = 0; s < art.sets; s++)
        if (!((art.set[s].flags & SELECTOR) ? !want_selector : (art.set[s].flags & NOT_SELECTOR) && want_selector))
            need += art.set[s].areas;
    unsigned n = 0;
    /* from the left of the bottom band up: the PS2 lasers take theirs from the right;
     * 4 lines a step on the character select, where the room is in odd shapes */
    int step = want_selector ? 4 : AREA_H;
    for (int y = 1024 - AREA_H; y >= 512 && n < need; y -= step)
        for (int x = 0; x + AREA_W <= 1024 && n < need; x += AREA_W) {
            if ((y - 512) % 256 + AREA_H > 256) continue;
            int taken = 0;
            for (unsigned a = 0; a < n && !taken; a++)
                taken = ov(x, y, AREA_W, AREA_H, (int)place.x[a], (int)place.y[a], AREA_W, AREA_H);
            if (!taken && area_free(x, y, AREA_W, AREA_H) && !on_logo(x, y, AREA_W, AREA_H) &&
                !on_bg(x, y, AREA_W, AREA_H) && !on_sheet(x, y, AREA_W, AREA_H)) {
                place.x[n] = (unsigned)x; place.y[n] = (unsigned)y; n++;
            }
        }
    unsigned used = 0, kept = 0;
    for (unsigned s = 0; s < art.sets; s++)
        if ((art.set[s].flags & SELECTOR) ? !want_selector : (art.set[s].flags & NOT_SELECTOR) && want_selector)
            place.area0[s] = -1;
        else if (used + art.set[s].areas <= n) { place.area0[s] = (int)used; used += art.set[s].areas; }
        else { place.area0[s] = -1; kept++; }
    /* the rankings' HD tiles, in what is left: each inside one 256-line page */
    unsigned faces = 0, wanted = 0;
    for (unsigned id = 0; id < FACES; id++) {
        place.face_x[id] = -1;
        if (!want_faces || !listed[id] || !tekken3_ttt1_stock_face_hd(id)) continue;
        wanted++;
        for (int y = 512; y + FACE_H <= 1024 && place.face_x[id] < 0; y += 16) {
            if ((y - 512) % 256 + FACE_H > 256) continue;
            for (int x = 0; x + FACE_W <= 1024 && place.face_x[id] < 0; x += 16) {
                if (!area_free(x, y, FACE_W, FACE_H) || on_logo(x, y, FACE_W, FACE_H) || on_bg(x, y, FACE_W, FACE_H) ||
                    on_sheet(x, y, FACE_W, FACE_H))
                    continue;
                int clash = 0;
                for (unsigned s = 0; s < art.sets && !clash; s++)
                    for (int a = place.area0[s]; a >= 0 && a < place.area0[s] + (int)art.set[s].areas && !clash; a++)
                        clash = ov(x, y, FACE_W, FACE_H, (int)place.x[a], (int)place.y[a], AREA_W, AREA_H);
                for (unsigned o = 0; o < id && !clash; o++)
                    clash = ov(x, y, FACE_W, FACE_H, place.face_x[o], place.face_y[o], FACE_W, FACE_H);
                if (!clash) { place.face_x[id] = x; place.face_y[id] = y; faces++; }
            }
        }
    }
    if (faces < wanted)
        fprintf(stderr, "Arcade HUD: room for %u of %u HD tiles on the ranking's icons\n", faces, wanted);
    if (kept)
        fprintf(stderr, "Arcade HUD: %u of %u 16 x 64 areas free in the upper VRAM half (screen %u): %u of %u "
                "sets keep the PS1's cells\n", n, art.areas, (unsigned)tekken3_screen(), kept, art.sets);
    else
        fprintf(stderr, "Arcade HUD: %u areas of the upper VRAM half, from (%u, %u)\n",
                art.areas, place.x[0], place.y[0]);
}

/* For the others placing images in the upper half (the PS2 lasers, Unknown's
 * weapons): whether rectangle x, y, w, h overlaps an area the cells hold. */
int tekken3_arcade_hud_high_vram_used(int x, int y, int w, int h) {
    if (!place.chosen) return 0;
    if (on_logo(x, y, w, h) || on_bg(x, y, w, h) || on_sheet(x, y, w, h)) return 1;
    for (unsigned id = 0; id < FACES; id++)
        if (ov(x, y, w, h, place.face_x[id], place.face_y[id], FACE_W, FACE_H)) return 1;
    for (unsigned s = 0; s < art.sets; s++) {
        if (place.area0[s] < 0) continue;
        for (unsigned a = (unsigned)place.area0[s]; a < (unsigned)place.area0[s] + art.set[s].areas; a++)
            if (x < (int)place.x[a] + AREA_W && (int)place.x[a] < x + w &&
                y < (int)place.y[a] + AREA_H && (int)place.y[a] < y + h) return 1;
    }
    return 0;
}

static uint16_t buf[AREA_W * AREA_H];

/* An area's halfwords, uploaded unless the half holds them already. */
static void put(unsigned x, unsigned y) {
    const uint16_t *hi = gpu_high_vram_pixels();
    if (hi) {
        int same = 1;
        for (unsigned r = 0; same && r < AREA_H; r++)
            same = !memcmp(hi + (size_t)(y - 512 + r) * 1024 + x, buf + r * AREA_W, AREA_W * 2);
        if (same) return;
    }
    psx_mod_gpu_high_vram_upload((int)x, (int)y, AREA_W, AREA_H, buf);
    if (place.nostage && tekken3_stage_high_vram_used((int)x, (int)y, AREA_W, AREA_H))
        tekken3_stage_high_vram_disturbed();
}

/* The board's logo in the PS1 blocks' indices, uploaded unless the half
 * holds it already; its 24 sprites registered with the cells. */
static void logo_tick(void) {
    if (place.logo_x < 0) return;
    const uint16_t *v = gpu_get_vram();
    uint8_t map[6][256];
    for (unsigned k = 0; k < 6 && !registered; k++) {   /* built again with each placement */
        const uint16_t *pal = v + (506 + k) * 1024 + 512;
        for (unsigned i = 0; i < 256; i++) {
            unsigned c = logo.pal[i] & 0x7FFF, best = 0, bd = ~0u;
            for (unsigned j = 0; j < 256 && bd; j++) {
                unsigned q = pal[j] & 0x7FFF;
                int dr = (int)(c & 31) - (int)(q & 31), dg = (int)(c >> 5 & 31) - (int)(q >> 5 & 31),
                    db = (int)(c >> 10 & 31) - (int)(q >> 10 & 31);
                unsigned d = (unsigned)(dr * dr + dg * dg + db * db);
                if (d < bd) { bd = d; best = j; }
            }
            map[k][i] = (uint8_t)best;
        }
        /* the background: the block's own, from its outer corner (the top row's
         * first texel, the bottom row's for the lower blocks) */
        unsigned row = k < 3 ? 0 : LOGO_H - 1, col = k % 3;
        uint16_t t = v[row * 1024 + LOGO_PS1_X + (col == 2 ? 128 : 0) + (col == 1 ? 64 : 0)];
        map[k][0] = (uint8_t)(t & 0xFF);
    }
    for (unsigned y = 0; y < LOGO_H && !registered; y++)
        for (unsigned c = 0; c < 3; c++) {
            const uint8_t *src = logo.idx + y * LOGO_W, *m = map[(y >= 256) * 3 + c];
            uint16_t *dst = logo_buf + y * LOGO_HW + logo_hx[c];
            for (unsigned x = logo_x0[c]; x < logo_x1[c]; x += 2) {
                unsigned a = m[src[x]], b = x + 1 < logo_x1[c] ? m[src[x + 1]] : 0;
                dst[(x - logo_x0[c]) / 2] = (uint16_t)(a | b << 8);
            }
        }
    const uint16_t *hi = gpu_high_vram_pixels();
    int same = hi != NULL;
    for (unsigned r = 0; same && r < LOGO_H; r++)
        same = !memcmp(hi + (size_t)r * 1024 + (unsigned)place.logo_x, logo_buf + r * LOGO_HW, LOGO_HW * 2);
    if (!same) {
        psx_mod_gpu_high_vram_upload(place.logo_x, 512, LOGO_HW, LOGO_H, logo_buf);
        if (place.nostage && tekken3_stage_high_vram_used(place.logo_x, 512, LOGO_HW, LOGO_H))
            tekken3_stage_high_vram_disturbed();
    }
    if (registered) return;
    unsigned slot = LOGO_SLOT0;
    for (unsigned r = 0; r < 2; r++)
        for (unsigned c = 0; c < 3; c++) {
            unsigned rows = r ? 224u : 256u;
            for (unsigned v0 = 0; v0 < rows; v0 += 64, slot++) {
                unsigned h = rows - v0 < 64 ? rows - v0 : 64;
                psx_mod_gpu_sprite_hd_set_indexed(slot, logo_ps1_page[c] | r << 4 | 1u << 7,
                                                  logo_ps1_u[c] | v0 << 8, logo_ps1_w[c], h,
                                                  (unsigned)place.logo_x + logo_hx[c], 512 + r * 256 + v0,
                                                  logo_x1[c] - logo_x0[c], h);
            }
        }
    fprintf(stderr, "Arcade HUD: the title logo drawn with the board's at (%d, 512)\n", place.logo_x);
}

/* The board's loading background in two 15-bit copies (built and uploaded
 * unless the half holds them), and the six regions of the PS1's quads. */
/* The PS1 band's colour on the loading screen (GPU 0xBBGGRR), +1; 0: none. */
static uint32_t panel_colour(void) {
    for (unsigned k = 0; k < LOADING_OBJ_COUNT; k++) {
        uint32_t o = LOADING_OBJS + k * LOADING_OBJ;
        if (psx_mod_read_half(o) == PANEL_KIND) return (psx_mod_read_word(o + 0x14) & 0xFFFFFF) + 1;
    }
    return 0;
}

/* The board's band in the mode's colour: each of its palette entries is the
 * dark ground (its green, the band having none) plus a share of the colour
 * (its blue over the band's strongest blue). Arcade's purple is the board's. */
static void band_palette(uint16_t *pal, uint32_t tint) {
    memcpy(pal, vsbg.pal, 512);
    if (!tint || !vsbg.bands || tint - 1 == ARCADE_PURPLE) return;
    uint32_t c = tint - 1;
    int tr = (int)(c & 255) >> 3, tg = (int)(c >> 8 & 255) >> 3, tb = (int)(c >> 16 & 255) >> 3, top = 1;
    for (unsigned i = 0; i < vsbg.bands; i++) {
        uint16_t q = vsbg.pal[vsbg.band[i]];
        int d = (q >> 10 & 31) - (q >> 5 & 31);
        if (d > top) top = d;
    }
    for (unsigned i = 0; i < vsbg.bands; i++) {
        uint16_t q = vsbg.pal[vsbg.band[i]];
        int ground = q >> 5 & 31, share = (q >> 10 & 31) - ground;
        if (share < 0) share = 0;
        int r = ground + tr * share / top, g = ground + tg * share / top, b = ground + tb * share / top;
        pal[vsbg.band[i]] = (uint16_t)((q & 0x8000) | (b > 31 ? 31 : b) << 10 | (g > 31 ? 31 : g) << 5 | (r > 31 ? 31 : r));
    }
}

static void bg_tick(void) {
    if (place.bg_ax < 0) return;
    uint32_t tint = panel_colour();
    if (!registered || tint != vsbg.tint) {
        uint16_t pal[256];
        band_palette(pal, tint);
        vsbg.tint = tint;
        unsigned w = vsbg.wa + vsbg.wb;
        for (unsigned i = 0; i < vsbg.h * w; i++) {
            uint16_t col = pal[vsbg.idx[i]];
            bg_buf[i] = col ? col : 0x8000;                             /* black, not transparent */
        }
    }
    const uint16_t *hi = gpu_high_vram_pixels();
    for (unsigned k = 0; k < 2; k++) {
        unsigned x = (unsigned)(k ? place.bg_bx : place.bg_ax), y = (unsigned)(k ? place.bg_by : place.bg_ay);
        unsigned w = k ? vsbg.wb : vsbg.wa, off = k ? vsbg.wa : 0, stride = vsbg.wa + vsbg.wb;
        int same = hi != NULL;
        for (unsigned r = 0; same && r < vsbg.h; r++)
            same = !memcmp(hi + (size_t)(y - 512 + r) * 1024 + x, bg_buf + r * stride + off, w * 2);
        if (!same) {
            for (unsigned r = 0; r < vsbg.h; r++)
                psx_mod_gpu_high_vram_upload((int)x, (int)(y + r), (int)w, 1, bg_buf + r * stride + off);
            if (place.nostage && tekken3_stage_high_vram_used((int)x, (int)y, (int)w, (int)vsbg.h))
                tekken3_stage_high_vram_disturbed();
        }
    }
    if (registered) return;
    for (unsigned row = 0; row < 3; row++) {
        psx_mod_gpu_texture_hd_set(BG_SLOT0 + 2 * row, 13, 500 + row, 0, 256, 0, 0, 160, BG_ROWS,
                                   (unsigned)place.bg_ax, (unsigned)place.bg_ay, vsbg.wa, vsbg.h);
        psx_mod_gpu_texture_hd_set(BG_SLOT0 + 2 * row + 1, 13, 500 + row, 0, 256, 160, 0, 32, BG_ROWS,
                                   (unsigned)place.bg_bx, (unsigned)place.bg_by, vsbg.wb, vsbg.h);
    }
    fprintf(stderr, "Arcade HUD: the loading background drawn with the board's at (%d, %d), (%d, %d)\n",
            place.bg_ax, place.bg_ay, place.bg_bx, place.bg_by);
}

/* The rankings' icons: each stock fighter's HD tile uploaded unless the half
 * holds it already (the selector's code may make it again from the icon),
 * and its substitute (True Ogre's in three strips, as the selector's). */
static void faces_tick(void) {
    if (!place.faces) return;
    const uint16_t *hi = gpu_high_vram_pixels();
    for (unsigned id = 0; id < FACES; id++) {
        if (place.face_x[id] < 0) continue;
        const uint16_t *px = tekken3_ttt1_stock_face_hd(id);
        unsigned x = (unsigned)place.face_x[id], y = (unsigned)place.face_y[id];
        int same = px && hi;
        for (unsigned r = 0; same && r < FACE_H; r++)
            same = !memcmp(hi + (size_t)(y - 512 + r) * 1024 + x, px + r * FACE_W, FACE_W * 2);
        if (px && !same) {
            psx_mod_gpu_high_vram_upload((int)x, (int)y, FACE_W, FACE_H, px);
            if (place.nostage && tekken3_stage_high_vram_used((int)x, (int)y, FACE_W, FACE_H))
                tekken3_stage_high_vram_disturbed();
        }
        uint32_t uv = psx_mod_read_word(ICON_TABLE + id * 8);
        unsigned page = psx_mod_read_word(ICON_TABLE + id * 8 + 4) & 0xffff;
        unsigned slot = FACE_SLOT0 + id;
        if (!px) {
            psx_mod_gpu_sprite_hd_clear(slot);
            if (id == TEKKEN3_T3_TRUE_OGRE) { psx_mod_gpu_sprite_hd_clear(FACE_SLOT0 + FACES); psx_mod_gpu_sprite_hd_clear(FACE_SLOT0 + FACES + 1); }
            continue;
        }
        if (id == TEKKEN3_T3_TRUE_OGRE)
            for (unsigned k = 0; k < 3; k++)
                psx_mod_gpu_sprite_hd_set(k ? FACE_SLOT0 + FACES + k - 1 : slot, page, uv + k * 32, 32, ogre_rows[k],
                                          x, y + k * 48, FACE_W, ogre_rows[k] * 2);
        else
            psx_mod_gpu_sprite_hd_set(slot, page, uv, 32, 58, x, y, FACE_W, FACE_H);
    }
}

/* An indexed sheet's 4-bit texels: each region's board indices mapped to the
 * PS1 index found most often at the same places of the PS1 sprite's texels
 * (in VRAM now), so that the sprite's own CLUT colours it. */
static void sheet_build(Sheet *S) {
    const uint16_t *vram = gpu_get_vram();
    if (!vram) return;
    unsigned hw = S->w / 4;
    memset(S->texels, 0, (size_t)hw * S->h * 2);
    for (unsigned i = 0; i < S->regions; i++) {
        const uint8_t *g = S->region + i * SHEET_REGION;
        unsigned px = (g[0] & 15) * 64, py = (g[0] >> 4 & 1) * 256, u0 = g[1], v0 = g[2], w = g[3], h = g[4];
        unsigned sx = g[5] | g[6] << 8, sy = g[7] | g[8] << 8, sw = g[9] | g[10] << 8, sh = g[11] | g[12] << 8;
        static unsigned votes[256][16];
        memset(votes, 0, sizeof votes);
        for (unsigned y = 0; y < sh; y++)
            for (unsigned x = 0; x < sw; x++) {
                unsigned u = u0 + (2 * x + 1) * w / (2 * sw), v = v0 + (2 * y + 1) * h / (2 * sh);
                unsigned ps1 = vram[(py + v) * 1024 + px + u / 4] >> (4 * (u % 4)) & 15;
                votes[S->px[(sy + y) * S->w + sx + x]][ps1]++;
            }
        uint8_t map[256];
        for (unsigned c = 0; c < 256; c++) {
            unsigned best = 0;
            for (unsigned q = 1; q < 16; q++) if (votes[c][q] > votes[c][best]) best = q;
            map[c] = (uint8_t)best;
        }
        for (unsigned y = 0; y < sh; y++)
            for (unsigned x = 0; x < sw; x++) {
                unsigned t = sx + x;
                S->texels[(sy + y) * hw + t / 4] |= (uint16_t)(map[S->px[(sy + y) * S->w + t]] << (4 * (t % 4)));
            }
    }
}

/* The character select's sheets, uploaded unless the half holds them, and
 * their regions (region slots from `region`). */
static void sheets_tick(unsigned region) {
    const uint16_t *hi = gpu_high_vram_pixels();
    static unsigned frame;
    frame++;
    for (unsigned k = 0; k < sels.n; k++) {
        Sheet *S = &sels.s[k];
        if (place.sheet_x[k] < 0) continue;
        unsigned x = (unsigned)place.sheet_x[k], y = (unsigned)place.sheet_y[k], hw = sheet_hw(S);
        /* again now and then: the select's textures may land after its first frame */
        if (S->indexed && (!registered || frame % 16 == 0)) sheet_build(S);
        int disturbed = 0;
        for (unsigned r = 0; r < S->h; r++) {
            const uint16_t *row = S->texels ? S->texels + (size_t)r * hw : sheet_row;
            if (!S->indexed)
                for (unsigned c = 0; c < hw; c++)
                    sheet_row[c] = (uint16_t)(S->px[2 * (r * hw + c)] | S->px[2 * (r * hw + c) + 1] << 8);
            if (hi && !memcmp(hi + (size_t)(y - 512 + r) * 1024 + x, row, hw * 2)) continue;
            psx_mod_gpu_high_vram_upload((int)x, (int)(y + r), (int)hw, 1, row);
            disturbed = 1;
        }
        if (disturbed && place.nostage && tekken3_stage_high_vram_used((int)x, (int)y, (int)hw, (int)S->h))
            tekken3_stage_high_vram_disturbed();
        if (registered) continue;
        for (unsigned i = 0; i < S->regions && region < REGION_SLOTS; i++) {
            const uint8_t *g = S->region + i * SHEET_REGION;
            unsigned sx = g[5] | g[6] << 8, sy = g[7] | g[8] << 8, sw = g[9] | g[10] << 8, sh = g[11] | g[12] << 8;
            psx_mod_gpu_sprite_hd_region_set(region++, g[0], g[1], g[2], g[3], g[4],
                                             x + (S->indexed ? sx / 4 : sx), y + sy, sw, sh, (int)S->indexed);
        }
        fprintf(stderr, "Arcade HUD: select art sheet %u (%u x %u%s) at (%u, %u)\n", k, S->w, S->h,
                S->indexed ? ", indexed" : "", x, y);
    }
}

/* The character select's rising streaks (one every 4 frames, 1 x 160, 16
 * pixels a frame): the PS1 starts each at grey 0x60 and dims it by 4..7 a
 * frame; the board starts at 0xA0 and dims by 6..9 (its display lists). The
 * selection overlay is interpreted, so its two immediates are rewritten once
 * it is loaded; it comes back from the disc with the PS1 values. */
static void streaks_tick(void) {
    if (psx_mod_read_word(0x8010ea00u) != 0x27bdffc8u ||   /* addiu sp,sp,-0x38 */
        psx_mod_read_word(0x8010ea64u) != 0x30420003u)     /* andi v0,v0,3 */
        return;
    if (psx_mod_read_word(0x8010ea4cu) == 0x24020060u)     /* li v0,0x60 */
        psx_mod_write_code_word(0x8010ea4cu, 0x240200a0u); /* li v0,0xA0 */
    if (psx_mod_read_word(0x8010ea68u) == 0x24420004u)     /* addiu v0,v0,4 */
        psx_mod_write_code_word(0x8010ea68u, 0x24420006u); /* addiu v0,v0,6 */
}

/* Every frame (tekken3_main_menu_vblank). */
void tekken3_arcade_hud_tick(void) {
    if (!enabled()) return;
    stage_quiet_tick();
    load();
    if (!art.ok || !psx_mod_gpu_high_vram_ready()) {
        if (registered) clear_slots();
        place.chosen = 0;
        return;
    }
    streaks_tick();
    choose();
    unsigned cells = 0, region = 0;
    const uint16_t *vram = gpu_get_vram();
    for (unsigned s = 0; s < art.sets; s++) {
        const Set *S = &art.set[s];
        if (place.area0[s] < 0) continue;
        unsigned a = (unsigned)place.area0[s];
        cells += S->count;
        for (unsigned i0 = 0; i0 < S->count; i0 += S->per_area, a++) {
            memset(buf, 0, sizeof buf);
            for (unsigned i = i0; i < S->count && i < i0 + S->per_area; i++) {
                unsigned k = i - i0, cx = (k % S->across) * S->hw, cy = (k / S->across) * S->ah;
                unsigned j = S->first + i;
                const uint8_t *src = art.cell[j];
                uint8_t map[16];
                for (unsigned c = 0; c < 16; c++) map[c] = (uint8_t)c;
                if (art.pal[j] && vram) {
                    /* each board colour to the nearest of the PS1 CLUT's (the
                     * transparent one to a transparent one, if any) */
                    const uint16_t *clut = vram + ((art.clut[j] >> 6) & 0x1FF) * 1024 + (art.clut[j] & 0x3F) * 16;
                    for (unsigned c = 0; c < 16; c++) {
                        unsigned col = (unsigned)(art.pal[j][2 * c] | art.pal[j][2 * c + 1] << 8), bd = ~0u;
                        for (unsigned q = 0; q < 16 && bd; q++) {
                            unsigned pc = clut[q];
                            if (!col != !pc) continue;
                            int dr = (int)(col & 31) - (int)(pc & 31), dg = (int)(col >> 5 & 31) - (int)(pc >> 5 & 31),
                                db = (int)(col >> 10 & 31) - (int)(pc >> 10 & 31);
                            unsigned d = (unsigned)(dr * dr + dg * dg + db * db);
                            if (d < bd) { bd = d; map[c] = (uint8_t)q; }
                        }
                    }
                }
                for (unsigned r = 0; r < S->ah; r++)
                    for (unsigned c = 0; c < S->aw; c++)
                        buf[(cy + r) * AREA_W + cx + c / 4] |= (uint16_t)(map[src[r * S->aw + c] & 15] << (4 * (c % 4)));
                if (!registered) {
                    if (S->flags & REGION) {
                        if (region < REGION_SLOTS)
                            psx_mod_gpu_sprite_hd_region_set(region++, S->page, art.u[j], art.v[j], S->w, S->h,
                                                             place.x[a] + cx, place.y[a] + cy, S->aw, S->ah, 1);
                    } else {
                        uint32_t uv = art.u[j] | art.v[j] << 8;
                        psx_mod_gpu_sprite_hd_set_indexed(SLOT0 + j, S->page, uv, S->w, S->h,
                                                          place.x[a] + cx, place.y[a] + cy, S->aw, S->ah);
                        /* and the polygons that scale the cell (the team grid's and results'
                         * scrolling band, font 2; the moveset cards, font 1) */
                        if (region < REGION_SLOTS)
                            psx_mod_gpu_sprite_hd_region_set(region++, S->page, art.u[j], art.v[j], S->w, S->h,
                                                             place.x[a] + cx, place.y[a] + cy, S->aw, S->ah, 1);
                    }
                }
            }
            put(place.x[a], place.y[a]);
        }
    }
    logo_tick();
    bg_tick();
    faces_tick();
    sheets_tick(region);
    if (!registered) fprintf(stderr, "Arcade HUD: %u PS1 cells drawn with the board's art\n", cells);
    registered = 1;
}
