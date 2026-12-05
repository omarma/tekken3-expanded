/* What a Dark Resurrection move changes of the fight while it plays (src/tekken3_dr_moves.c): what the
 * other files of the mod call in it. */
#ifndef TEKKEN3_DR_MOVES_H
#define TEKKEN3_DR_MOVES_H

/* Each game frame, from the DR camera hook's frame step: state is the game's screen. */
void tekken3_dr_reach_step(unsigned state);
void tekken3_dr_attribute_step(unsigned state);

#endif
