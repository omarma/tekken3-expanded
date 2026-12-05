/* The TTT1 moves' sounds (src/tekken3_ttt1_sfx.c): what the other files of
 * the mod call in it. */
#ifndef TEKKEN3_TTT1_SFX_H
#define TEKKEN3_TTT1_SFX_H
#include <stdint.h>

void tekken3_ttt1_sfx_tick(void);
void tekken3_ttt1_sfx_round_start(void);
void tekken3_ttt1_sfx_stop(void);
void tekken3_ttt1_sfx_mix(int16_t *out,int frames,int audible,const int16_t main_volume[2],int gain);

#endif
