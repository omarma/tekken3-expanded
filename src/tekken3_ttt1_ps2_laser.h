/* Devil's and Angel's lasers drawn as Tekken Tag Tournament on the PS2 draws
 * them: the textures and the PS2 EFFECTS row (src/tekken3_ttt1_ps2_laser.c); the
 * beam's geometry is the renderer's (src/tekken3_ttt1_renderer.c). */
#ifndef TEKKEN3_TTT1_PS2_LASER_H
#define TEKKEN3_TTT1_PS2_LASER_H
#include <stdint.h>

/* An image in the upper VRAM half: its texture page and palette words (the
 * upper-half bits set, additive) and its top left texel in the page. */
typedef struct { uint16_t tpage, clut; uint8_t u, v; } Tekken3Ps2LaserImage;
enum {
    TEKKEN3_PS2_LASER_ORBS = 15,          /* images 0..14: the orb, one a frame */
    TEKKEN3_PS2_LASER_A = 15,             /* 15..22: the beam's body, A0..A7 (64 x 32) */
    TEKKEN3_PS2_LASER_B = 23,             /* 23..30: its tip, B0..B7 */
    TEKKEN3_PS2_LASER_IMAGES = 31,
    TEKKEN3_PS2_LASER_PACKET_BYTES = 1024 /* a player's packets for one display buffer */
};
/* 1 when player p's laser is drawn the PS2 way: PS2 EFFECTS on, the pack read,
 * its images placed this fight. Gives the images (Angel's palettes for Angel's
 * moves, Devil's otherwise) and player p's packet block for display buffer
 * `buffer` (0 or 1), declared to the upper half. 0: the arcade's yellow beam. */
int tekken3_ps2_laser_frame(unsigned p, unsigned buffer, const Tekken3Ps2LaserImage **images,
                            uint32_t *packets);
/* A Dark Resurrection character's own laser (<Radical>-DR-laser.tim of the
 * catalogue, tools/psp/dr_hitspark.py): the star at the beam's start, one image
 * a frame, then the ribbon's images, one for the whole beam a frame. Drawn
 * whenever that character fights, PS2 EFFECTS or not. */
enum {
    TEKKEN3_DR_LASER_STARS = 28,          /* images 0..27: the star (32 x 32) */
    TEKKEN3_DR_LASER_RIBBON = 28,         /* 28..35: the ribbon (32 x 16) */
    TEKKEN3_DR_LASER_IMAGES = 36
};
/* 1 when player p's laser is drawn the DR way: the images (TEKKEN3_DR_LASER_*)
 * and player p's packet block for display buffer `buffer`, as above. */
int tekken3_dr_laser_frame(unsigned p, unsigned buffer, const Tekken3Ps2LaserImage **images,
                           uint32_t *packets);
/* PS2 EFFECTS on, with a pack read and an upper half drawn. */
int tekken3_ps2_effects_on(void);
/* The pack's folder (mods/ttt-ps2-laser, or TEKKEN3_TTT_PS2_LASER_DIR). */
const char *tekken3_ps2_effects_dir(void);
/* The pack version the setup makes (tools/ps2/laser_version.py LASER_VERSION),
 * the oldest one this build still reads (OLDEST_READ), and the one in the
 * pack's version.txt: 0 without it. The lasers and Unknown's weapons read the
 * pack only between the two (B205, B208): an update without a usable PS2 disc
 * keeps the pack an earlier setup made. Versions 5 to 7 lack the endings' props
 * (5, 1.5.x's) or the later fighters' strong-hit effects, which fall back to
 * the TTT1 effect: their lasers, effects and weapons are read, and PS2 EFFECTS
 * shows; an older one is not, and the row stays hidden. */
enum { TEKKEN3_PS2_EFFECTS_PACK_VERSION = 8, TEKKEN3_PS2_EFFECTS_PACK_OLDEST = 5 };
int tekken3_ps2_effects_pack_version(void);
/* 1 when version (tekken3_ps2_effects_pack_version) is one this build reads. */
int tekken3_ps2_effects_pack_readable(int version);
/* Whether rectangle x, y, w, h of the upper VRAM half overlaps the cells the
 * lasers' images were placed in. */
int tekken3_ps2_laser_high_vram_used(int x, int y, int w, int h);
#endif
