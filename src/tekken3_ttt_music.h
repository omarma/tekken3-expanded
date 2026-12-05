/* The TTT stages' music (src/tekken3_ttt_music.c): what the other files of
 * the mod call in it. */
#ifndef TEKKEN3_TTT_MUSIC_H
#define TEKKEN3_TTT_MUSIC_H
#include <stdint.h>

int tekken3_ttt_music_mix(int16_t *out, int frames, int audible, const int16_t main_volume[2], int gain);
void tekken3_ttt_music_state_reset(void);

#endif
