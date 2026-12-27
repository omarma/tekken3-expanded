/* The TTT1 moves in the fight (src/tekken3_ttt1_combat.c): what the other
 * files of the mod call in it. Each function is described where it is
 * defined. */
#ifndef TEKKEN3_TTT1_COMBAT_H
#define TEKKEN3_TTT1_COMBAT_H
#include <stdint.h>
#include "tekken3_hit_effects.h"

/* Every frame, and the pose a TTT1 move gives. */
void tekken3_ttt1_combat_tick(void);
void tekken3_ttt1_ball_sword_tick(void);
const uint16_t *tekken3_ttt1_decoded_pose(uint32_t input);
int tekken3_ttt1_pose_height(uint32_t clip,int frame);
int tekken3_ttt1_record_index(unsigned p,uint32_t record);
uint32_t tekken3_ttt1_pack_move_record(unsigned id);
int tekken3_ttt1_pack_record(uint32_t record);
uint32_t tekken3_ttt1_push_base(void);
unsigned tekken3_ttt1_push_shift(unsigned s);
void tekken3_ttt1_timer_step(unsigned state);

/* What a pack made from Dark Resurrection's moves adds. */
int tekken3_ttt1_air_card(unsigned p,int *reaction,int *speed,int *curve);
int tekken3_ttt1_air_hit_ends_push(unsigned p);
int tekken3_ttt1_attribute_change(unsigned p,uint32_t *attributes,unsigned *from);

/* Lasers. */
int tekken3_ttt1_has_lasers(unsigned p);
int tekken3_ttt1_laser_record(unsigned p,uint32_t record);
int tekken3_laser_beam(unsigned p,int32_t v[6],int *fade);
int tekken3_laser_age(unsigned p,int32_t s[3]);

/* What the strong-hit effects (tekken3_hit_effects.h, included above, with
 * their own functions) read of a pack. */
Tekken3GuestHitEffect *tekken3_ttt1_guest_hit_effect(unsigned s,int follow);
int tekken3_ttt1_pack_loaded(unsigned s);

/* A fighter in a win pose of its DR moves. */
int tekken3_dr_win_posing(unsigned p);
/* A fighter in the round entrance of its DR moves. */
int tekken3_dr_entrance(unsigned p);

/* What the player record reads of a player here (tekken3_player.h). */
struct Tekken3CombatInputs;
void tekken3_combat_player_inputs(unsigned player,struct Tekken3CombatInputs *in);

#endif
