/* The music that follows the rounds (src/tekken3_round_music.c): what the
 * other files of the mod call in it. */
#ifndef TEKKEN3_ROUND_MUSIC_H
#define TEKKEN3_ROUND_MUSIC_H
#include <stdint.h>
#include "cpu_state.h"

void tekken3_round_music_call(CPUState *cpu);
void tekken3_round_music_tick(void);
int tekken3_round_music_level(int32_t *rounds);

#endif
