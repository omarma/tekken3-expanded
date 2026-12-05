/* The arcade's HUD (src/tekken3_arcade_hud.c): what the other files of the
 * mod call in it. */
#ifndef TEKKEN3_ARCADE_HUD_H
#define TEKKEN3_ARCADE_HUD_H

void tekken3_arcade_hud_tick(void);
int tekken3_arcade_hud_high_vram_used(int x, int y, int w, int h);

#endif
