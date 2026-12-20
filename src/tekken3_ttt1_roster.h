/* The guests' roster (src/tekken3_ttt1_roster.c and the files split from it:
 * tekken3_ttt1_catalog.c, _tiles.c, _modes.c, _fight_setup.c): what the other
 * files of the mod call in it, beside tekken3_ttt1_assets.h (the guest slot's
 * identity). Each function is described where it is defined, in the file named
 * with its group. */
#ifndef TEKKEN3_TTT1_ROSTER_H
#define TEKKEN3_TTT1_ROSTER_H
#include <stddef.h>
#include <stdint.h>

/* The catalogue: a guest by key or by character ID, what it owns (catalog.c;
 * roster.c: enabled and the descriptor tables; tiles.c: activate). */
int tekken3_ttt1_roster_enabled(void);
void tekken3_ttt1_roster_activate(void);
int tekken3_guest_id(const char *key);
const char *tekken3_guest_key(unsigned id);
int tekken3_guest_character(unsigned id);
int tekken3_dr_character(unsigned id);
char tekken3_guest_hand(unsigned id,unsigned hand);
int tekken3_guest_fist_reach(unsigned id);
char tekken3_guest_hand_rest(unsigned id);
int tekken3_guest_sfx_pack_path(unsigned id,char *out,size_t size);
int tekken3_guest_costumes_any(void);
unsigned tekken3_guest_costume_files_for(unsigned player,unsigned *id);
uint32_t tekken3_descriptor_table(void);
uint32_t tekken3_guest_descriptor(unsigned id);

/* A player's identity: the guest it follows, the moves a native plays (catalog.c). */
void tekken3_guest_follow(unsigned player,unsigned id,unsigned costume);
int tekken3_native_moves_set(unsigned player,unsigned id,const char *key,unsigned moveset,const char *source);
unsigned tekken3_native_moves_id(unsigned player);
int tekken3_native_body(unsigned player);
void tekken3_guest_note_guard(unsigned defender);

/* The selectors (roster.c), their tiles and faces in the upper VRAM half, the
 * rankings (tiles.c). */
void tekken3_ttt1_roster_tick(void);
uint16_t tekken3_guest_selector_input(int player,uint16_t buttons);
int tekken3_ttt1_selector_page(void);
unsigned tekken3_ttt1_grid_character(unsigned cell);
int tekken3_ttt1_tiles_up(void);
int tekken3_ttt1_roster_high_vram_mode(void);
int tekken3_ttt1_roster_high_vram_used(int x,int y,int w,int h);
const uint16_t *tekken3_ttt1_stock_face_hd(unsigned id);
int tekken3_ranking_face_ok(unsigned slot);
void tekken3_ranking_face(unsigned slot,unsigned id);
void tekken3_ranking_faces_restore(void);

/* The Embu (fight_setup.c) and Ogre's scene (catalog.c). */
int tekken3_ttt1_embu_effect_guest(unsigned player);
void tekken3_ogre_lift_reload(unsigned p1,unsigned c1,unsigned p2,unsigned c2);

/* What the player record reads of a player here (tekken3_player.h; catalog.c). */
struct Tekken3RosterInputs;
void tekken3_roster_player_inputs(unsigned player,unsigned id,struct Tekken3RosterInputs *in);

#endif
