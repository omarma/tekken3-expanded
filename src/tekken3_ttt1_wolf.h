/* Unknown's wolf (src/tekken3_ttt1_wolf.c): what the other files of the mod
 * call in it. */
#ifndef TEKKEN3_TTT1_WOLF_H
#define TEKKEN3_TTT1_WOLF_H
#include <stdint.h>
#include "cpu_state.h"

void tekken3_ttt1_wolf_after_actor(CPUState *cpu,uint32_t actor);
int tekken3_ttt1_wolf_high_vram_used(int x,int y,int w,int h);

#endif
