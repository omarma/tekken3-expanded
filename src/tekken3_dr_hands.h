/* The hands of a model on its Dark Resurrection moves (src/tekken3_dr_hands.c): what the other files of
 * the mod call in it. */
#ifndef TEKKEN3_DR_HANDS_H
#define TEKKEN3_DR_HANDS_H

int tekken3_dr_hand(unsigned p,unsigned h);
int tekken3_dr_hand_indexed(unsigned p);
int tekken3_dr_hand_long(unsigned p);
unsigned tekken3_dr_hand_fade(unsigned p,unsigned h,unsigned *age,unsigned *request);

#endif
