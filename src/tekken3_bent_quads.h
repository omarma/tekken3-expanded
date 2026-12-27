#pragma once
/* The half of a fighter's quad the body renderer (0x80036CAC) drops with the whole quad (src/tekken3_bent_quads.c).
 * begin: at a part's call. find: at its epilogue (0x800377F8), its vertices still in the scratchpad ; `cut`: a quad
 * with a corner nearer than that (SZ) is left out, 0 for none ; `scale`: the view's, for the part being drawn. link:
 * the halves found go in the display list, once the part's own packets are where they stay. */
#include <stdint.h>
#include "cpu_state.h"

void tekken3_bent_quads_begin(CPUState *cpu);
void tekken3_bent_quads_find(CPUState *cpu, uint32_t cut, int scale);
void tekken3_bent_quads_link(CPUState *cpu);
