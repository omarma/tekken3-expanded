/* The engine tables the TTT1 guests need beside their packs
 * (src/tekken3_ttt1_cpu.c): the CPU's spacing table, its own moves and
 * Tekken Force's boss routes, each extended with rows for the guests. */
#ifndef TEKKEN3_TTT1_CPU_H
#define TEKKEN3_TTT1_CPU_H
#include <stdint.h>
#include "mod_plugins.h"

/* Points the lui / addiu pair at high_at / low_at, which loads a table's
 * address into register reg, at target instead. */
static inline void tekken3_ttt1_patch_base(uint32_t high_at,uint32_t low_at,unsigned reg,uint32_t target) {
    psx_mod_write_code_word(high_at,0x3c000000u|(reg<<16)|((target+0x8000)>>16));
    psx_mod_write_code_word(low_at,0x24000000u|(reg<<21)|(reg<<16)|(target&65535));
}

/* Every frame of the fight tick: each table copied and extended once its
 * code is there. */
void tekken3_ttt1_install_cpu_table(void);
void tekken3_ttt1_install_cpu_moves(void);
void tekken3_ttt1_install_force_bosses(void);

#endif
