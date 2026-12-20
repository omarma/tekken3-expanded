#pragma once
/* Dark Resurrection's cameras (src/tekken3_dr_camera.c): the win poses' shots, played over the round's end
 * camera. camera_apply_scaled (0x8004610C, hooked by src/tekken3_arcade_stages.c) copies a scene camera into the
 * live one: tekken3_dr_win_scene_begin, as it starts, writes the winner's DR win pose key into that scene camera
 * (1: written, its own words kept) and sets the projection; tekken3_dr_win_scene_end, once it has returned, puts
 * the scene camera's own words back (the game's shot goes on from them). tekken3_dr_win_pair, on each frame of the
 * round's end pose, takes the loser into a paired win pose (Devil Jin lifting it), once per pose:
 * tekken3_dr_win_pair_reset, on the round's end's other frames, readies it for the next one. Without the TTT1
 * characters mod the four do nothing (src/tekken3_ttt1_off.c). */
#include <stdint.h>
#include "cpu_state.h"

int tekken3_dr_win_scene_begin(CPUState *cpu, uint32_t scene);
void tekken3_dr_win_scene_end(uint32_t scene);
void tekken3_dr_win_pair(CPUState *cpu);
void tekken3_dr_win_pair_reset(void);
/* A DR win pose key is the camera (its close shots: src/tekken3_cine_near.c): the pose's frame, else -1. Called at
 * the end of each body part drawn; a key no longer written for a while is let go there. */
int tekken3_dr_win_close_shot(void);
/* The scale the view takes while a body part is drawn under that key (1: none). */
int tekken3_dr_win_close_scale(void);
