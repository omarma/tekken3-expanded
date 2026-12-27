/* The guests' and natives' TTT1 models (src/tekken3_ttt1_mod.c and the files
 * named below): what the other files of the mod call in them, beside
 * tekken3_ttt1_assets.h. Each function is described where it is defined. */
#ifndef TEKKEN3_TTT1_MOD_H
#define TEKKEN3_TTT1_MOD_H
#include <stdint.h>
#include "tekken3_player.h"

/* Who a player is drawn and moved as: tekken3_player.h (tekken3_ttt1_native_models.c;
 * tekken3_t3_key_id: tekken3_ttt1_embu.c; tekken3_ttt1_select: tekken3_ttt1_mod.c). */
int tekken3_ttt1_native_variant_file(unsigned id,unsigned v);
int tekken3_ttt1_native_rp_model(unsigned id);
int tekken3_t3_key_id(const char *key);
void tekken3_ttt1_select(int enabled);

/* Devil Jin (tekken3_ttt1_native_models.c). */
void tekken3_devil_jin_set(unsigned player,int on);
int tekken3_devil_jin_requested(unsigned player);
int tekken3_devil_jin_egg(void);

/* A guest's graft on its actor (tekken3_ttt1_mod.c). */
void tekken3_ttt1_guest_now(unsigned player);
int tekken3_ttt1_guest_grafted(unsigned player);
uint32_t tekken3_ttt1_guest_skeleton(unsigned player);
/* A native drawn by its TTT1 model (not Devil Jin), its model's rows in
 * place: in a fight on its Tekken 3 moves (mode 3) or its TTT1 moves (mode
 * 4, F32 E6), the Embu's natives and a cinematic's (F32 E5). What F32 E4
 * does for it (hands, face, sword glow, Supercharge, bones 18 / 19) follows
 * it there too. */
static inline int tekken3_f32_native_drawn(unsigned player) {
    return player<2 && tekken3_player(player)->body==TEKKEN3_BODY_TTT1_OWN &&
           tekken3_ttt1_guest_skeleton(player);
}
void tekken3_ttt1_before_init(uint32_t model);
void tekken3_ttt1_after_init(void);
void tekken3_ttt1_moved_tiles_hide(void);

/* Accessories the renderer draws: stick, tail, hilt (tekken3_ttt1_accessories.c). */
int tekken3_ttt1_stick(unsigned player,unsigned *bone,unsigned *count,const int16_t (**points)[3], const unsigned char (**corners)[4],uint32_t words[][4]);
int tekken3_ttt1_tail(unsigned player,unsigned parity);
int tekken3_ttt1_tail_segment(unsigned player,unsigned s,double r[9],int32_t at[3],unsigned *count, const int16_t (**points)[3],const unsigned char (**corners)[4],uint32_t words[][4], const int16_t (**normals)[3]);
int tekken3_ttt1_hilt(unsigned player,unsigned moveset,unsigned *bone,const int16_t (**points)[3], const unsigned char (**corners)[4],uint32_t words[][4]);
unsigned tekken3_ttt1_hilt_costume(unsigned player);
/* Bones 22 / 23's own mesh (B199): the GTE set to its bone before the game draws it, from the renderer's
 * hook of 0x80036CAC. */
struct CPUState;
void tekken3_ttt1_own_bone_mesh(struct CPUState *cpu);
void tekken3_ttt1_joints_before_part(struct CPUState *cpu);

/* The point of a costume's head its beam starts from (tekken3_ttt1_accessories.c). */
int tekken3_ttt1_beam_start(unsigned player,uint32_t actor,int32_t out[3]);

/* Faces and the shine of a model (tekken3_ttt1_faces.c). */
void tekken3_ttt1_face_tick(unsigned player,int advanced,int expression,unsigned duration,unsigned flag);
void tekken3_ttt1_shine_tick(unsigned player);
int tekken3_ttt1_native_faces(unsigned player);
void tekken3_ttt1_native_face_cry(unsigned player,unsigned character,unsigned command,uint32_t return_address);
void tekken3_ttt1_native_face_bank_cry(unsigned player,unsigned character,unsigned command,unsigned frames);
int tekken3_ttt1_native_face_cry_take(unsigned player,unsigned *frames);
void tekken3_ttt1_native_face_probe(unsigned player);
void tekken3_ttt1_face_trace(unsigned player,int record,unsigned frame);
void tekken3_ttt1_face_round_start(void);

/* The Embu's casting (tekken3_ttt1_embu.c). */
int tekken3_ttt1_embu_native(unsigned player);
int tekken3_ttt1_embu_cast_active(void);

/* What the player record reads of a player here (tekken3_player.h): tekken3_ttt1_mod.c,
 * a native's TTT1 model tekken3_ttt1_native_models.c. */
struct Tekken3ModInputs;
void tekken3_mod_player_inputs(unsigned player,struct Tekken3ModInputs *in);
int tekken3_ttt1_native_model_of(unsigned player,unsigned id,unsigned costume,int by_costume);
const char *tekken3_ttt1_native_model_name(unsigned id);

#endif
