/* Extra actors for the cinematic engine: copies of a fighter's model drawn
 * besides the two fighters, each with its own pose and place
 * (src/tekken3_cine_actors.c). The engine's `extra` figurants use them. */
#pragma once
#include <stdint.h>

/* A PS1 MATRIX as the game keeps it: 3 x 3 rotation in 4.12 fixed point,
 * row-major, then a translation in world units. */
typedef struct { int16_t m[9]; int32_t t[3]; } CineMatrix;

/* A fighter's pose, as the skeleton solver (0x8003AFCC) takes it: the root
 * (actor +0xF54) and the 18 local joint matrices (+0xF74, 32 bytes each).
 * The root here is relative to the fighter's base: its yaw undone, its
 * translation measured from the base (actor +0x00 / +0x08), so that a pose
 * can be put anywhere. */
enum { CINE_BONES = 18 };
typedef struct { CineMatrix root; CineMatrix local[CINE_BONES]; } CinePose;

/* Placement of an actor in the stage: world position (y down, the floor at
 * 0) and yaw, 0x10000 a turn (the fighters' +0x0E; 0x4000 turns x into z). */
typedef struct { int32_t x, y, z; int32_t yaw; } CinePlace;

enum { CINE_ACTORS_MAX = 32, CINE_CHANNELS = 57 };

struct CPUState;

/* A new actor drawn with player `source`'s model (0 or 1): same geometry,
 * same textures and palettes (the source's VRAM band), its own skeleton and
 * GPU packets. Returns its id, or -1 (no fight, Tekken Force, no memory
 * left: see cine_actor_bytes). Drawn from the next cine_actors_draw once it
 * has a pose. */
int cine_actor_add(unsigned source);
/* Stops drawing it; its memory is kept for the next cine_actor_add. */
void cine_actor_remove(int id);
void cine_actor_clear(void);
/* Pose and place, kept until changed: the actor holds the last one. */
void cine_actor_set(int id, const CinePose *pose, const CinePlace *place);
/* Not drawn this frame (0) or drawn (1), its pose and place kept. */
void cine_actor_show(int id, int shown);
/* A .cine pose line: 57 TTT1 channels, the root in
 * polar then 18 bones x 3 angles in the arcade bases, as the pose of player
 * `source`'s model (a native's T3 skeleton through the same basis change as
 * its TTT1 moves; the model's bone lengths). */
int cine_actor_pose_from_channels(unsigned source, const uint16_t ch[CINE_CHANNELS], CinePose *out);
void cine_actor_set_channels(int id, const uint16_t ch[CINE_CHANNELS], const CinePlace *place);
/* Where the root of a .cine pose line is with this place (the game's root
 * motion: base + yaw . (sin a . d, -h, cos a . d)). */
void cine_actor_root(const uint16_t ch[CINE_CHANNELS], const CinePlace *place, int32_t out[3]);
/* 1 if a sphere (world) can show on screen with the fighters' view
 * (0x800ADE20) and the GTE's projection; *depth its centre's view depth. */
int cine_actor_in_view(const struct CPUState *cpu, const int32_t centre[3], int32_t radius, int32_t *depth);
/* Draws the actors that have a pose and are shown. The cinematic engine
 * (src/tekken3_cine.c) calls it once a drawn frame, right after the
 * fighters' 0x8003A818, between two calls of the game: it calls the game
 * itself and gives the CPU back as it found it. Nothing on a frame the game
 * does not draw. */
void cine_actors_draw(struct CPUState *cpu);
/* The host's microseconds the last cine_actors_draw took (all of it: saved
 * state, skeletons, drawing) and how many actors it drew. */
uint32_t cine_actors_last_cost(unsigned *drawn);
/* GPU-addressable bytes one more actor of `source` takes (its packets). */
uint32_t cine_actor_bytes(unsigned source);
/* Nonzero while an extra actor is being drawn (the hooks that dress the
 * fighters must leave it alone). */
extern int tekken3_cine_actor_drawing;
