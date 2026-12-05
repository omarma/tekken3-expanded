/* The fighter's name said at the cabinet selector
 * (src/tekken3_select_name.c): what the other files of the mod call in it. */
#ifndef TEKKEN3_SELECT_NAME_H
#define TEKKEN3_SELECT_NAME_H
#include <stdint.h>
#include "cpu_state.h"

void tekken3_select_name_pick(CPUState *cpu);
void tekken3_select_name_mix(int16_t *out, int frames, int audible, const int16_t main_volume[2], int gain);
void tekken3_select_name_stop(void);

#endif
