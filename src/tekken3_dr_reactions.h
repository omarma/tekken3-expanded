/* A Dark Resurrection move's reactions on its victim (src/tekken3_dr_reactions.c): what the other files
 * of the mod call in it. */
#ifndef TEKKEN3_DR_REACTIONS_H
#define TEKKEN3_DR_REACTIONS_H

#include <stdint.h>

int tekken3_dr_air_reaction(unsigned p);
int tekken3_dr_ground_record(unsigned p,unsigned record);
int tekken3_dr_air_slam(unsigned p);
int tekken3_dr_air_push(unsigned p);

/* As the engine's motion update of a fighter starts (tools/build_ttt1_combat_hooks.py, 0x8003F098). */
void tekken3_dr_left_push(uint32_t actor);
/* As it lands a fighter from an arc (0x8003F39C). */
void tekken3_dr_landing(uint32_t actor);

/* Each game frame, from the DR camera hook's frame step: state is the game's screen. */
void tekken3_dr_reaction_end_step(unsigned state);
void tekken3_dr_air_push_step(unsigned state);

#endif
