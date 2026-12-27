/* Built only without the TTT1 characters mod (-DTEKKEN3_TTT1_CHARACTERS=OFF,
 * a setup without tektagt.zip): what the always-built code calls in the mod's
 * sources, answered as the mod would with nothing staged.
 * tools/test_ttt1_off_link.py fails when a new call has no answer here. */
#include "tekken3_cine_scene.h"
#include "tekken3_cine.h"
#include "spu.h"
#include <stddef.h>
#include <stdint.h>

#include "mod_plugins.h"
#include "tekken3_game.h"
#include "tekken3_ttt1_roster.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_ttt1_wolf.h"
#include "tekken3_ttt1_ps2_weapons.h"
#include "tekken3_ttt1_ps2_laser.h"
#include "tekken3_select_name.h"
#include "tekken3_dr_camera.h"
/* No guest page: the fighter in a cell of the state-10 grid (index y * 7 + x)
 * is the stock table's (0x80022768, 6 bytes a cell, fighter * 4 at +4),
 * 22 for none (src/tekken3_stage_select.c, the Practice dummy's card). */
unsigned tekken3_ttt1_grid_character(unsigned cell) {
    return cell >= 22 ? 22 : psx_mod_read_byte(TEKKEN3_GRID_CELLS + cell * 6 + 4) / 4;
}

/* No cinematic engine: the pace stays the player's (psxrecomp main.cpp). */
int tekken3_cine_scene_turbo(void) { return 0; }

/* No cinematic playing: a T3 stage at night in every fight of True Ogre's
 * (src/tekken3_arcade_stages.c). */
int tekken3_cine_engine_active(void) { return 0; }

/* No guests: the cabinet selector says natives' names only
 * (src/tekken3_select_name.c). */
int tekken3_guest_sfx_pack_path(unsigned id, char *out, size_t size) { (void)id; (void)out; (void)size; return 0; }

/* No guest pages, effects or weapons in VRAM: the arcade HUD
 * (src/tekken3_arcade_hud.c) has the whole upper half to place its art in,
 * and no HD tiles for the stock icons of the rankings (they stay). */
int tekken3_hit_effect_high_vram_used(int x, int y, int w, int h) { (void)x; (void)y; (void)w; (void)h; return 0; }
int tekken3_ttt1_wolf_high_vram_used(int x, int y, int w, int h) { (void)x; (void)y; (void)w; (void)h; return 0; }
int tekken3_ps2_weapons_high_vram_used(int x, int y, int w, int h) { (void)x; (void)y; (void)w; (void)h; return 0; }
int tekken3_ps2_laser_high_vram_used(int x, int y, int w, int h) { (void)x; (void)y; (void)w; (void)h; return 0; }
int tekken3_ttt1_roster_high_vram_used(int x, int y, int w, int h) { (void)x; (void)y; (void)w; (void)h; return 0; }
/* No cinematic engine: no props in the upper half. */
int tekken3_cine_props_high_vram_used(int x, int y, int w, int h) { (void)x; (void)y; (void)w; (void)h; return 0; }
int tekken3_ttt1_roster_high_vram_mode(void) { return 0; }
const uint16_t *tekken3_ttt1_stock_face_hd(unsigned id) { (void)id; return NULL; }

/* No DR movesets: the round's end camera stays the game's (src/tekken3_arcade_stages.c). */
int tekken3_dr_win_scene_begin(CPUState *cpu, uint32_t scene) { (void)cpu; (void)scene; return 0; }
void tekken3_dr_win_scene_end(uint32_t scene) { (void)scene; }
void tekken3_dr_win_pair(CPUState *cpu) { (void)cpu; }
void tekken3_dr_win_pair_reset(void) {}

/* Without the mod's voices, the name is mixed here, as they mix it. */
extern void __real_spu_render(int16_t *out, int frames);
extern void __real_spu_set_host_mix_volume(int sfx, int music);
extern void __real_spu_init(void);
extern int __real_spu_snapshot_read(const uint8_t *p, uint32_t len);
static int sfx_gain = 100;
void __wrap_spu_render(int16_t *out, int frames) {
    __real_spu_render(out, frames);
    if (!out || frames <= 0) return;
    SpuGlobalState g;
    spu_get_global_state(&g);
    int16_t main_volume[2] = {(int16_t)spu_read(0x1f801db8), (int16_t)spu_read(0x1f801dba)};
    tekken3_select_name_mix(out, frames, (g.ctrl & 0xc000) == 0xc000, main_volume, sfx_gain);
}
void __wrap_spu_set_host_mix_volume(int sfx, int music) {
    sfx_gain = sfx < 0 ? 0 : sfx > 100 ? 100 : sfx;
    __real_spu_set_host_mix_volume(sfx, music);
}
void __wrap_spu_init(void) { tekken3_select_name_stop(); __real_spu_init(); }
int __wrap_spu_snapshot_read(const uint8_t *p, uint32_t len) {
    int result = __real_spu_snapshot_read(p, len);
    if (result) tekken3_select_name_stop();
    return result;
}
