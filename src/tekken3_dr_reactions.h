/* A Dark Resurrection move's reactions on its victim (src/tekken3_dr_reactions.c): what the other files
 * of the mod call in it. */
#ifndef TEKKEN3_DR_REACTIONS_H
#define TEKKEN3_DR_REACTIONS_H

int tekken3_dr_air_reaction(unsigned p);
int tekken3_dr_ground_record(unsigned p,unsigned record);
int tekken3_dr_air_slam(unsigned p);
int tekken3_dr_air_push(unsigned p);

/* Each game frame, from the DR camera hook's frame step: state is the game's screen. */
void tekken3_dr_reaction_end_step(unsigned state);
void tekken3_dr_air_push_step(unsigned state);

#endif
