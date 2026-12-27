/* The cinematic engine (src/tekken3_cine*.c): what its files call in one
 * another and what the rest of the mod calls in them. Each function is
 * described where it is defined. tekken3_cine_scene.h (the pace of a scene,
 * for the runtime) and tekken3_cine_props.h (the props) stay apart. */
#ifndef TEKKEN3_CINE_H
#define TEKKEN3_CINE_H
#include <stdint.h>
#include <stdlib.h>
#include "cpu_state.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_ttt1_roster.h"

/* A fighter as a .cine and the triggers table name one: a number, a guest's
 * key or a Tekken 3 fighter's key. -1: no such fighter. */
static inline int tekken3_cine_character_id(const char *token) {
    if(*token>='0' && *token<='9') return atoi(token);
    int k=tekken3_guest_id(token);
    return k>=0?k:tekken3_t3_key_id(token);
}

/* src/tekken3_cine.c: the player of a .cine. A cinematic is prepared, then
 * played in a running fight; while it plays, its frame, camera, and what it
 * asks of each player (model, hands, wings, eyes, effects, light, music). */
int tekken3_cine_prepare(const char *path);
int tekken3_cine_play(const char *path,int pre,void (*on_done)(void));
void tekken3_cine_abandon(void);
int tekken3_cine_preloading(void);
int tekken3_cine_engine_active(void);
int tekken3_cine_engine_frame(void);
int tekken3_cine_camera(int16_t eye[3],int16_t target[3]);
void tekken3_cine_record_camera(const int32_t view[6]);
int tekken3_cine_scene_of(int *arena,int *dark,char character[2][32],int costume[2]);
int tekken3_cine_ttt_stage(void);
int tekken3_cine_look(unsigned player);
const char *tekken3_cine_model(unsigned player,int *known);
int tekken3_cine_hand(unsigned player,unsigned hand);
const int16_t (*tekken3_cine_hand_shape(unsigned player,unsigned hand,unsigned *vertices))[3];
int tekken3_cine_wings(unsigned player);
int tekken3_cine_eyes(unsigned player);
const char *tekken3_cine_effect(unsigned player);
int tekken3_cine_light(void);
const uint16_t *tekken3_cine_clip_pose(uint32_t clip);
int tekken3_cine_music_mix(int16_t *out,int frames,int audible,int gain,int *mute);
void tekken3_cine_test_tick(void);

/* src/tekken3_cine_hooks.c: the game's hooks. tekken3_cine_frame: a
 * cinematic's frame while one plays, -1 otherwise; tekken3_cine_pending: one
 * plays or its scene loads. */
int tekken3_cine_frame(void);
int tekken3_cine_pending(void);
void tekken3_cine_hooks_tick(void);

/* src/tekken3_cine_scene.c: a cinematic's own scene, loaded from anywhere. */
int tekken3_cine_play_scene(const char *path,int scene_flags,void (*on_done)(void));
int tekken3_cine_scene_loading(void);
void tekken3_cine_scene_tick(void);

/* src/tekken3_cine_trigger.c: the triggers table, and the rotation of the
 * attract's Embus kept beside the memory card. */
int tekken3_cine_triggers_load(const char *dir);
void tekken3_cine_trigger_tick(unsigned state);
int tekken3_cine_trigger_arcade_end(void);
int tekken3_cine_trigger_embu(void);
void tekken3_cine_trigger_left(void);
const char *tekken3_cine_trigger_movie(unsigned p1,int *frames,int *width,int *height);
/* src/tekken3_cine_movie.c: the Arcade's ending movies of the trigger table. */
void tekken3_cine_movie_tick(unsigned state);
int tekken3_embu_guests_turn(void);
void tekken3_embu_rotation_load(void);
void tekken3_embu_rotation_save(void);
void tekken3_embu_rotation_forget(void);

/* src/tekken3_cine_floor.c: the floor of the close shots, around the game's
 * own floor routine. */
void tekken3_cine_floor_before(void);
void tekken3_cine_floor_after(CPUState *cpu, uint32_t p1, uint32_t p2);

/* src/tekken3_cine_near.c: the near plane of a cinematic's actors. */
void tekken3_cine_near_begin(CPUState *cpu, uint32_t packets);
int tekken3_cine_actor_near(uint32_t actor);

/* src/tekken3_cine_swap.c: the files of the characters a cinematic swaps in. */
void tekken3_cine_swap_loading(int on,unsigned side);
void tekken3_cine_swap_forget(void);
int tekken3_cine_swap_read(CPUState *cpu);

#endif
