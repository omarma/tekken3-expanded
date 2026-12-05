/* The guests' and natives' TTT1 models (src/tekken3_ttt1_mod.c): what the
 * other files of the mod call in it, beside tekken3_ttt1_assets.h. Each
 * function is described where it is defined. */
#ifndef TEKKEN3_TTT1_MOD_H
#define TEKKEN3_TTT1_MOD_H
#include <stdint.h>

/* Who a player is drawn and moved as. */
unsigned tekken3_ttt1_motion_mode(void);
unsigned tekken3_ttt1_player_motion_mode(unsigned player);
int tekken3_ttt1_native_model_player(unsigned player);
int tekken3_ttt1_native_variant_file(unsigned id,unsigned v);
int tekken3_ttt1_native_rp_model(unsigned id);
int tekken3_f32_e4_on(void);
int tekken3_f32_native_drawn(unsigned player);
int tekken3_t3_key_id(const char *key);
void tekken3_ttt1_select(int enabled);

/* Devil Jin. */
void tekken3_devil_jin_set(unsigned player,int on);
int tekken3_devil_jin_requested(unsigned player);
int tekken3_devil_jin_player(unsigned player);
int tekken3_devil_jin_moves(unsigned player);
int tekken3_devil_jin_egg(void);
int tekken3_jin_drawn_player(unsigned player);

/* A guest's graft on its actor. */
void tekken3_ttt1_guest_now(unsigned player);
int tekken3_ttt1_guest_grafted(unsigned player);
uint32_t tekken3_ttt1_guest_skeleton(unsigned player);
void tekken3_ttt1_before_init(uint32_t model);
void tekken3_ttt1_after_init(void);
void tekken3_ttt1_moved_tiles_hide(void);

/* Accessories the renderer draws: stick, tail, hilt. */
int tekken3_ttt1_stick(unsigned player,unsigned *bone,unsigned *count,const int16_t (**points)[3], const unsigned char (**corners)[4],uint32_t words[][4]);
int tekken3_ttt1_tail(unsigned player,unsigned parity);
int tekken3_ttt1_tail_segment(unsigned player,unsigned s,double r[9],int32_t at[3],unsigned *count, const int16_t (**points)[3],const unsigned char (**corners)[4],uint32_t words[][4], const int16_t (**normals)[3]);
int tekken3_ttt1_hilt(unsigned player,unsigned moveset,unsigned *bone,const int16_t (**points)[3], const unsigned char (**corners)[4],uint32_t words[][4]);
unsigned tekken3_ttt1_hilt_costume(unsigned player);

/* The point of a costume's head its beam starts from. */
int tekken3_ttt1_beam_start(unsigned player,uint32_t actor,int32_t out[3]);

/* Faces and the shine of a model. */
void tekken3_ttt1_face_tick(unsigned player,int advanced,int expression,unsigned duration,unsigned flag);
void tekken3_ttt1_shine_tick(unsigned player);
int tekken3_ttt1_native_faces(unsigned player);
void tekken3_ttt1_native_face_cry(unsigned player,unsigned character,unsigned command,uint32_t return_address);
int tekken3_ttt1_native_face_cry_take(unsigned player,unsigned *frames);
void tekken3_ttt1_native_face_probe(unsigned player);

/* The Embu's casting. */
int tekken3_ttt1_embu_native(unsigned player);
int tekken3_ttt1_embu_cast_active(void);

#endif
