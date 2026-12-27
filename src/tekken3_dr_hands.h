/* The hands of a model on its Dark Resurrection moves (src/tekken3_dr_hands.c, _dr_hand_shapes.c): what the other files of
 * the mod call in it. */
#ifndef TEKKEN3_DR_HANDS_H
#define TEKKEN3_DR_HANDS_H

#include <stdint.h>

int tekken3_dr_hand(unsigned p,unsigned h);
int tekken3_dr_hand_indexed(unsigned p);
int tekken3_dr_hand_long(unsigned p);
unsigned tekken3_dr_hand_fade(unsigned p,unsigned h,unsigned *age,unsigned *request);
/* DR's fingers on a model's hand this frame (dr_model: one built with DR's hands), NULL for the hand the game shows. */
enum { TEKKEN3_DR_HAND_VERTICES=120 };
const int16_t (*tekken3_dr_hand_shape(unsigned p,unsigned h,int dr_model,const int16_t (*own)[3],unsigned count))[3];

#endif
