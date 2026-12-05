/*
 * Tekken 3 true-widescreen activation.
 *
 * Guarded visibility-angle alternatives reveal the original stage sections
 * without changing the section grid or writing guest code pages. This static
 * plugin selects the screen shape before renderer initialization: the shape
 * of the screen or window (4:3 up to 16:9, followed live), or a fixed 16:9,
 * 16:10 or 4:3. Every widened view derives from the resulting side margin.
 * Disabled, both the renderer and the guest visibility cone remain exact 4:3.
 */
#include "mod_plugins.h"
#include "tekken3_game.h"
#include "gpu.h"
#include <string.h>

#define TW_PACKAGE "tekken3.enhancement.true-widescreen"
#define TW_FEATURE "true-widescreen"

static int option_is(const char *option, const char *value, int fallback)
{
    char text[16];
    if (!psx_mod_option_value(TW_PACKAGE, TW_FEATURE, option, text, sizeof(text)))
        return fallback;
    return strcmp(text, value) == 0;
}

/* Tekken 3 clips its drawing area to rows 20..467 of its 480-line screen in
 * most scenes, leaving a black band above and below the picture; the world,
 * the stage backdrops and the HUD are still drawn there. "Fill the black
 * bands" lets them show, only in the scenes where the whole band fills
 * (measured on every mode, 2026-11-21): options (game state 5), fights of
 * every mode with their K.O., round and pause screens (8), continue and
 * records (17) and the movie theater (19). The character selectors (9, 10)
 * only draw fragments of their frame there and keep their bands. */
enum { T3_BAND_TOP = 20, T3_BAND_BOTTOM = 467, T3_SCREEN_BOTTOM = 479 };
static int fill_bands;

static void tekken3_true_widescreen_activate(void)
{
    char shape[16] = "screen";
    (void)psx_mod_option_value(TW_PACKAGE, TW_FEATURE, "screen-shape", shape, sizeof(shape));
    if (strcmp(shape, "16:10") == 0) {
        (void)psx_mod_set_fixed_display_aspect(16u, 10u);
    } else if (strcmp(shape, "4:3") == 0) {
        (void)psx_mod_set_fixed_display_aspect(4u, 3u);
    } else {
        /* 16:9 shapes the first window; "screen" then follows the window or
         * the device's screen, from 4:3 to 16:9 (wider screens keep 16:9). */
        (void)psx_mod_set_fixed_display_aspect(16u, 9u);
        if (strcmp(shape, "16:9") != 0)
            (void)psx_mod_set_adaptive_display_aspect(16u, 9u);
    }
    fill_bands = option_is("fill-bands", "true", 1);
    /* Tekken never clears its 3D framebuffer: while the fight camera pulls
     * back, stage sections briefly leave gaps that the PS1 fills with the
     * previous frame. Keep the wide surface's history the same way. */
    gpu_ws_set_nw_world_history(1);
}

static void tekken3_band_fill_tick(void)
{
    int on = 0;
    if (fill_bands && psx_mod_game_started()) {
        const uint32_t state = tekken3_screen();
        /* State 8 starts in phase 3, the loading wait, while the last picture
         * of the selector or the versus screen stays up: those keep their bands
         * until the fight starts (phase 5; rounds then go 8, 5, 7, 8). */
        const uint32_t phase = psx_mod_read_word(TEKKEN3_PHASE) & 0xFFFFu;
        on = state == TEKKEN3_SCREEN_OPTIONS || (state == TEKKEN3_SCREEN_FIGHT && phase >= 5u) ||
             state == TEKKEN3_SCREEN_RANKING || state == 19u;
    }
    gpu_set_letterbox_fill(on, T3_BAND_TOP, T3_BAND_BOTTOM, T3_SCREEN_BOTTOM);
}

/* Tekken Force's invisible walls. The overlay's stage setup (0x800B2AB4)
 * stores the left and right limits of the walk, in world units, as the
 * immediates of four ADDIUs: the stage's limits (-2553 and 1971; a boss
 * stage, id 0x12, has its own) end at the edges of the 4:3 screen, and the
 * camera does not read them. In 16:9 the player stopped that far inside the
 * wider view. Move each limit out by the width the wide view adds on its side:
 * 15 world units per screen pixel at the player's depth (measured, Michelle
 * at seven positions of stage 1's start; 61 px per side at 16:9, 915 units).
 * Only words that hold the stock immediates, or the ones written for the
 * previous margin, are rewritten: once per load of the overlay, and again when
 * the margin changes (a window resized while the shape follows it). A changed
 * overlay is left alone. */
enum { FORCE_WALL_UNITS_PER_PIXEL = 15 };
static const struct { uint32_t at, word; int side; } force_walls[] = {
    {0x800B2AD4u, 0x2402F607u, -1}, {0x800B2B00u, 0x2402F673u, -1},
    {0x800B2AF0u, 0x240207B3u, +1}, {0x800B2B18u, 0x2402087Fu, +1},
};
static int walls_margin;   /* the margin the current limits were widened for */
static int widened(int stock, int side, int margin)
{
    return stock + side * margin * FORCE_WALL_UNITS_PER_PIXEL;
}
static void tekken3_force_walls_tick(void)
{
    int margin = psx_ws_x_margin();
    if (margin < 0) margin = 0;
    if (!psx_mod_game_started() ||
        psx_mod_read_word(0x800B2658u) != 0x27BDFFB8u)   /* the Tekken Force overlay */
        return;
    const int previous = walls_margin;
    for (unsigned i = 0; i < sizeof force_walls / sizeof force_walls[0]; i++) {
        const uint32_t op = force_walls[i].word & 0xFFFF0000u;
        const int stock = (int16_t)(force_walls[i].word & 0xFFFFu);
        const int side = force_walls[i].side;
        const uint32_t word = psx_mod_read_word(force_walls[i].at);
        if (word != force_walls[i].word &&
            word != (op | ((uint32_t)widened(stock, side, previous) & 0xFFFFu)))
            continue;
        const uint32_t target = op | ((uint32_t)widened(stock, side, margin) & 0xFFFFu);
        if (word != target) psx_mod_write_code_word(force_walls[i].at, target);
    }
    /* The setup has usually run already: the limits it stored are the two
     * words at 0x800B6608 (left) and 0x800B6610 (right), still the stock
     * ones for a stage not yet widened. */
    static const struct { uint32_t at; int stock[2]; int side; } stored[] = {
        {0x800B6608u, {-2553, -2445}, -1}, {0x800B6610u, {1971, 2175}, +1},
    };
    for (unsigned i = 0; i < 2; i++) {
        const int value = (int)psx_mod_read_word(stored[i].at);
        for (unsigned k = 0; k < 2; k++) {
            const int stock = stored[i].stock[k];
            if (value != stock && value != widened(stock, stored[i].side, previous)) continue;
            const int target = widened(stock, stored[i].side, margin);
            if (value != target) psx_mod_write_word(stored[i].at, (uint32_t)target);
            break;
        }
    }
    walls_margin = margin;
}

static void tekken3_true_widescreen_tick(void)
{
    tekken3_band_fill_tick();
    tekken3_force_walls_tick();
}

PSX_MOD_CONSTRUCTOR(tekken3_register_visual_plugins)
{
    (void)psx_mod_register_activation_plugin(
        "tekken3.true-widescreen", tekken3_true_widescreen_activate);
    (void)psx_mod_register_vblank_plugin(
        "tekken3.true-widescreen", tekken3_true_widescreen_tick);
}
