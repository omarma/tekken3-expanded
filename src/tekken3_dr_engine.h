/* What the engine reads of each Dark Resurrection character, from its <Radical>-DR-engine.txt in the TTT1
 * catalogue (written by tools/dr_setup.py from dr/<key>/moveset/engine.json), and of each TTT1 guest, from
 * its <Name>-TTT1-engine.txt (tools/ttt1_stage_roster.py, from tools/data/ttt1_characters.json): the engine
 * holds no table of its own per character but a TTT1 catalogue's without those files. src/tekken3_ttt1_catalog.c
 * reads the files with the catalogue. */
#ifndef TEKKEN3_DR_ENGINE_H
#define TEKKEN3_DR_ENGINE_H
#include <stdint.h>

/* The beams of DR's lasers, beam types from TEKKEN3_DR_BEAM_FIRST (src/tekken3_ttt1_combat.c): per frame from
 * the record's first active frame, the tip's distance from the start and its elevation in tenths of a
 * degree, the last held; az (NULL: none), its turn from the fighter's facing in tenths of a degree, positive
 * the way the facing grows (Hellfire Blast swept by a direction held, Dv_beam_00L / R). shown: the frames drawn from the window's first (0, the whole window); from: the
 * table's own first frame (a throw, which has no active window: drawn whole, no capsule tested); sound:
 * the frame the laser's sound starts on when not the table's first; dodge: the CPU side-steps it (as the
 * arcade's Inferno). */
enum { TEKKEN3_DR_BEAM_FIRST=6, TEKKEN3_DR_BEAMS=8 };
typedef struct { const uint16_t *len; const int16_t *elev; unsigned n; int shown,from,sound,dodge; const int16_t *az; } Tekken3DrBeam;
/* The beam of a type, NULL when no DR character installed has it. */
const Tekken3DrBeam *tekken3_dr_beam(unsigned type);
/* The Tekken Force bosses of the j-th playable character, the TTT1 guests then the DR characters
 * (their engine data, a guest's from its <Name>-TTT1-engine.txt): its key, four boss keys (NULL:
 * none); 0 past the last one. */
int tekken3_guest_force_route(unsigned j,const char **key,const char *boss[4]);

#endif
