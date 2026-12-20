/* The natives' moves and the CPU's draws (src/tekken3_native_moves.c): what
 * the other files of the mod call in it. Each function is described where
 * it is defined. */
#ifndef TEKKEN3_NATIVE_MOVES_H
#define TEKKEN3_NATIVE_MOVES_H
#include <stdint.h>

void tekken3_native_moves_tick(void);
uint16_t tekken3_native_moves_input(int player,uint16_t buttons);
const char *tekken3_native_moves_assign(unsigned slot,unsigned id,unsigned toss);
unsigned tekken3_native_moves_choices(unsigned id);
int tekken3_native_moves_force(unsigned p,unsigned id);
void tekken3_native_moves_mokujin_drawn(uint32_t actor,int forced);
int tekken3_native_moves_circle(unsigned p);
int tekken3_native_model_variant(unsigned slot,unsigned id,unsigned costume);
void tekken3_cpu_costume_fight_set_up(void);
int tekken3_cpu_native_variant(unsigned slot,unsigned id,unsigned costume);
int tekken3_cpu_guest_costume(unsigned slot,unsigned id,unsigned have);

/* What the player record reads of a player here (tekken3_player.h). */
struct Tekken3NativeMovesInputs;
void tekken3_native_moves_player_inputs(unsigned player,struct Tekken3NativeMovesInputs *in);

#endif
