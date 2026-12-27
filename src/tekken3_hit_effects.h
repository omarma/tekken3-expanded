/* The strong-hit effects (src/tekken3_hit_effects.c): the 32 x 32 effect of a
 * TTT1 pack, TTT Hitspark (64 x 64) and PS2 EFFECTS, the common sparks, and
 * the effects of the Embu and cutscenes. Each function is described where it
 * is defined. */
#ifndef TEKKEN3_HIT_EFFECTS_H
#define TEKKEN3_HIT_EFFECTS_H
#include <stdint.h>

/* A 64 x 64 strong-hit effect pack (TTT Hitspark). */
typedef struct { unsigned char *data; unsigned images,palettes,flags,bytes; } Tekken3Hfx;
/* A guest pack's own strong-hit effect, kept with the pack
 * (tekken3_ttt1_combat.c): the 32 x 32 effect and, in 64 x 64,
 * <Name>-TTT1-hiteffect64.hfx. */
typedef struct {
    unsigned char *hit_effect;unsigned hit_effect_frames;int hit_effect_attempted;
    Tekken3Hfx hfx;
} Tekken3GuestHitEffect;

/* A guest's 32 x 32 pack in VRAM each frame of the fight; leave: it is to go
 * up again when next placed. */
void tekken3_hit_effect_place(unsigned player);
void tekken3_hit_effect_leave(unsigned player);

/* The strong-hit effects and their place in the upper VRAM half. */
unsigned tekken3_ttt1_hit_effect_frames(unsigned s,unsigned rgb[3]);
int tekken3_ps2_hfx_header_under(unsigned p,uint32_t header);
int tekken3_hit_effect_high_vram_used(int x,int y,int w,int h);
void tekken3_ttt1_embu_effects(void);
void tekken3_ttt1_embu_effects_reset(void);
void tekken3_ttt1_embu_light(int embu);
void tekken3_ttt1_embu_hit_effect(unsigned player);

#endif
