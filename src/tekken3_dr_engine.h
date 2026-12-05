/* What the engine reads of each Dark Resurrection character, from its <Radical>-DR-engine.txt in the TTT1
 * catalogue (written by tools/dr_setup.py from dr/<key>/moveset/engine.json): the engine holds no table of
 * its own per DR character. src/tekken3_ttt1_roster.c reads the files with the catalogue. */
#ifndef TEKKEN3_DR_ENGINE_H
#define TEKKEN3_DR_ENGINE_H
#include <stdint.h>

/* The beams of DR's lasers, beam types from TEKKEN3_DR_BEAM_FIRST (src/tekken3_ttt1_combat.c): per frame from
 * the record's first active frame, the tip's distance from the start and its elevation in tenths of a
 * degree, the last held. shown: the frames drawn from the window's first (0, the whole window); from: the
 * table's own first frame (a throw, which has no active window: drawn whole, no capsule tested); sound:
 * the frame the laser's sound starts on when not the table's first; dodge: the CPU side-steps it (as the
 * arcade's Inferno). */
enum { TEKKEN3_DR_BEAM_FIRST=6, TEKKEN3_DR_BEAMS=6 };
typedef struct { const uint16_t *len; const int16_t *elev; unsigned n; int shown,from,sound,dodge; } Tekken3DrBeam;
/* The beam of a type, NULL when no DR character installed has it. */
const Tekken3DrBeam *tekken3_dr_beam(unsigned type);
/* The Tekken Force bosses of the j-th playable DR character: its key, four boss keys (NULL: none);
 * 0 past the last one. */
int tekken3_dr_force_route(unsigned j,const char **key,const char *boss[4]);
/* A DR character's place in Mokujin's DR draw: 0 drawn as any, 1 never, 2 one share with the native
 * *with (either's moves at random). */
int tekken3_dr_mokujin(const char *key,const char **with);

#endif
