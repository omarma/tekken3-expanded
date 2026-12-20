/* Tekken 5 DR Content (mods/local-packages/tekken3.character.dr): the mod's
 * one feature, on or off in the mods menu, PC and Android. On, the Dark
 * Resurrection content the setup imported from the player's PSP disc is in
 * the game (natives.txt's "dr" lines, the DR characters of dr-characters.txt);
 * off, or without the package, none of it is: natives.txt's "dr" lines are
 * left out (src/tekken3_native_moves.c) and dr-characters.txt is not read
 * (src/tekken3_ttt1_catalog.c), so the MOVESET card, CPU MOVESET, the selector
 * and the loads never see a <Name>-DR-* file. The runtime calls the activation
 * at boot when the feature is on: a change takes a restart, as TTT Stages.
 *
 * GAME OPTION's DR BALANCE row (ON, OFF; ON by default, design choice of
 * 2026-11-29): ON, a DR moveset is played with its balance layer, the numbers
 * of <Name>-DR-balance.txt beside its pack (damage, the frame a move is free,
 * a throw's damage, and for juggles a balanced copy of a DR reaction that lifts
 * the victim too high or too long, and in-air cards that lift it again) brought
 * near the same moves of Tekken Tag Tournament;
 * OFF, the moveset is Dark Resurrection's as it is. The pack is the same
 * either way: src/tekken3_ttt1_combat.c applies the file as it loads a DR
 * pack, and loads it again when the row changed since. The choice is kept
 * beside the memory card in dr-balance.txt (on or off);
 * TEKKEN3_DR_BALANCE=on|off overrides it (benches). */
#include "mod_plugins.h"
#include "tekken3_dr_content.h"
#include "tekken3_game.h"
#include "tekken3_game_options.h"
#include "memcard.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "Tekken 5 DR Content"
#include "tekken3_log.h"

enum { SET_OFF = 0, SET_ON = 1, SETTINGS = 2, DEFAULT_SETTING = SET_ON,
       /* Arcade, VS, Team Battle, Time Attack, Survival, Practice, Tekken Ball, Tekken Force. */
       BALANCE_MODES = 0x1bf };
static const char *const labels[SETTINGS] = { "OFF", "ON" };
static const char *const words[SETTINGS] = { "off", "on" };

static int enabled;
static int setting = -1, forced, row = -1, shown = -1;

static void activate(void) {
    if(!enabled)LOG_INFO("on");
    enabled=1;
}
int tekken3_dr_content_enabled(void) { return enabled; }

static void setting_path(char *out, size_t size) {
    const char *card = NULL; out[0] = 0;
    if (memcard_debug_info(0, &card, NULL, NULL, NULL) || !card || !*card) return;
    const char *slash = strrchr(card, '/'), *back = strrchr(card, '\\');
    if (back && (!slash || back > slash)) slash = back;
    int n = slash ? (int)(slash - card) : 1;
    snprintf(out, size, "%.*s/dr-balance.txt", n, slash ? card : ".");
}
static int parse_setting(const char *word) {
    for (int i = 0; i < SETTINGS; i++) if (!strcmp(word, words[i])) return i;
    return DEFAULT_SETTING;
}
static void read_setting(void) {
    if (setting >= 0) return;
    setting = DEFAULT_SETTING;
    const char *e = getenv("TEKKEN3_DR_BALANCE");
    if (e && *e) { setting = parse_setting(e); forced = 1; return; }
    char path[4096]; setting_path(path, sizeof path);
    FILE *f = path[0] ? fopen(path, "rb") : NULL;
    char word[32] = "";
    if (f) { if (fscanf(f, "%31s", word) == 1) setting = parse_setting(word); fclose(f); }
}
static void save_setting(void) {
    char path[4096]; setting_path(path, sizeof path);
    FILE *f = path[0] ? fopen(path, "wb") : NULL;
    if (f) { fprintf(f, "%s\n", words[setting]); fclose(f); }
}
int tekken3_dr_balance_on(void) { read_setting(); return setting == SET_ON; }

/* Every VBlank: the row on the Options screen, its change kept. */
static void balance_tick(void) {
    if (!enabled || !psx_mod_game_started() || tekken3_screen() != TEKKEN3_SCREEN_OPTIONS) return;
    if (row < 0) {
        read_setting();
        row = tekken3_game_options_add("DR BALANCE", labels, SETTINGS, (unsigned)setting, DEFAULT_SETTING, BALANCE_MODES);
        shown = setting;
        if (row < 0) return;
    }
    int v = tekken3_game_options_value(row);
    if (v >= 0 && v < SETTINGS && v != shown) {
        shown = v;
        if (!forced) { setting = v; save_setting(); }
        LOG_INFO("DR BALANCE set to %s", words[v]);
    }
}

PSX_MOD_CONSTRUCTOR(register_dr_content) {
    (void)psx_mod_register_activation_plugin("tekken3.dr-content",activate);
    (void)psx_mod_register_vblank_plugin("tekken3.dr-content",balance_tick);
}
