/* Props of the cinematics (`prop`): static textured objects a .cine puts in
 * an actor's hand or sets down on the stage (TTT PS2 endings, cmd 25:
 * Ganryu's bouquet), read from the props pack the setup makes from the TTT
 * PS2 disc (mods/ttt-ps2-laser/ttt-props.bin, tools/ps2/ttt_bouquet.py). */
#ifndef TEKKEN3_CINE_PROPS_H
#define TEKKEN3_CINE_PROPS_H
#include <stdint.h>

/* One `prop` step: from `frame` on, prop `name` (none when empty) held by
 * actor `actor`'s T3 bone `bone` (its points p go to R p + t in the bone's
 * frame), or set down (bone -1: R p + t in stage coordinates). m: R by rows
 * (x 4096), then t. */
typedef struct {
    int frame, actor, bone;
    char name[24];
    int32_t m[12];
} Tekken3CineProp;

/* This frame's step of player p (NULL: none) and its `place` (x, y, z,
 * angle), set by the cinematic's loop each frame. */
void tekken3_cine_props_frame(unsigned p, const Tekken3CineProp *step, const int place[4]);
/* Draws player p's step when the game draws that actor, after its head (the
 * GTE state `ctrl` it left, its order table `ot`). Nothing when the pack, the
 * prop or room in the upper VRAM half is missing (said once). */
void tekken3_cine_props_actor(unsigned p, const uint32_t *ctrl, uint32_t ot);
/* `stage-off`: black behind player `actor` this frame (-1: none), drawn with it. */
void tekken3_cine_backdrop(int actor);
/* Whether the pack holds a prop of that name. */
int tekken3_cine_prop_known(const char *name);
/* The cinematic is over: the images' place is chosen again next time. */
void tekken3_cine_props_release(void);
/* For the other users of the upper half: whether rectangle x, y, w, h
 * overlaps the props' image or palettes while a cinematic holds them. */
int tekken3_cine_props_high_vram_used(int x, int y, int w, int h);
#endif
