#ifndef TEKKEN3_STATE_H
#define TEKKEN3_STATE_H

#include <stdint.h>

/* The mod's own variables in save states.
 *
 * A save state holds the game's memory, the video memory and the mod's
 * memory. What the mod's C code holds about the game in progress (the moves
 * a player chose, the costume drawn for the CPU, which model is in which
 * block, the words of the game it replaced and gives back later) is in none
 * of them: a state loaded by another launch met variables that described
 * another game, and a state loaded again in the same launch met those of
 * the moment of the load, not of the save.
 *
 * A module keeps a variable in the states with TEKKEN3_KEEP: its bytes
 * are written with every state and put back by every load, before the game
 * runs again. Only plain data qualifies: numbers, addresses of the game's
 * or the mod's memory, bytes read from a file. Never a host pointer, an open
 * file, or a setting read from the options (a state does not change the
 * options). A variable is known by its name and its size: a state of
 * another build gives back those it still has in the same shape.
 */

/* Keeps `bytes` at `data` under `name` (a string that outlives the call). A variable that
 * registers after a state was made is not in that state: its load gives it back the bytes it
 * had when it registered, so it registers before anything writes it. */
void tekken3_state_keep(const char *name, void *data, unsigned bytes);

/* The same for the address of a block of the mod's memory or of its GPU aperture, allocated
 * when first needed (`if (!block) block = allocate`). A state made before the allocation
 * says 0: the load keeps the block this launch allocated since, which lies beyond what the
 * state restored, where it would otherwise be allocated again at each load. The variable may
 * also be inside a larger one that is kept. */
void tekken3_state_keep_block(const char *name, uint32_t *address);

/* `count` such addresses in an array, each a block of its own: name[0], name[1]... */
void tekken3_state_keep_blocks(const char *name, uint32_t *addresses, unsigned count);

/* The same for a buffer of the host's memory (malloc), or none: `pointer` is the address of the
 * variable that points at it, in a kept variable or not; it holds *count elements of `each` bytes
 * (`count` kept elsewhere). The load frees the launch's buffer and puts the state's in its place,
 * null if the state had none. With `count` null the buffer is not carried: every load frees it and
 * leaves null, for what the module reads again from a file when it finds none. */
void tekken3_state_keep_buffer(const char *name, void *pointer, const uint32_t *count, unsigned each);
/* A host buffer of `count` bytes read from a file and then changed in places (a move pack): the state
 * carries the places that differ from the file, and the file is read again when the state loads.
 * `file` writes the file's path for `context` (called after the plain variables are back, so it may
 * read them) and returns 0 when there is none. A file that changed since the state was saved leaves
 * the pointer null, with a line in the log. */
typedef int (*Tekken3StateFile)(const void *context, char *path, unsigned size);
void tekken3_state_keep_file_buffer(const char *name, void *pointer, const uint32_t *count, Tekken3StateFile file,
                                    const void *context);

/* Calls `after` once the variables of a load are back (or were not there):
 * for what a module derives from them and holds outside the states. */
typedef enum {
    TEKKEN3_STATE_SAME_LAUNCH,   /* made by this launch */
    TEKKEN3_STATE_OTHER_LAUNCH,  /* made by another launch, with its variables */
    TEKKEN3_STATE_NO_VARIABLES   /* made by a build that kept none */
} Tekken3StateLoad;
void tekken3_state_after(void (*after)(Tekken3StateLoad load));

/* The key of what a module read from files for a fighter (the generation it was read for), which
 * is not in the state: after any load it holds TEKKEN3_STATE_STALE, a value no generation takes,
 * so the module reads its files again for the loaded game. A generation counts from the state's
 * after a load and may then name another fighter with a number this launch met before. */
#define TEKKEN3_STATE_STALE 0xFFFFFFF1u
void tekken3_state_stale(unsigned *key);

/* Loads so far, of any kind: a module compares it with the count it saw. */
unsigned tekken3_state_loads(void);
/* The mod's start-up: tekken3_state_startup(0) on each frame before it has run (a load asked for
 * then waits), tekken3_state_startup(1) once it has. */
void tekken3_state_startup(int done);

/* A module lists what it keeps in one function that runs before main:
 *
 *     PSX_MOD_CONSTRUCTOR(keep_in_states) {
 *         TEKKEN3_KEEP(roster, guests); TEKKEN3_KEEP_BLOCK(roster, pool_memory);
 *     }
 *
 * and a function's own variable where it is declared, under a name of its own:
 *
 *     static uint32_t memory; TEKKEN3_KEEP_BLOCK_HERE("mod.hand_lists.memory", memory);
 */
#define TEKKEN3_KEEP(module, variable)     tekken3_state_keep(#module "." #variable, &(variable), (unsigned)sizeof(variable))
#define TEKKEN3_KEEP_BLOCK(module, variable)     tekken3_state_keep_block(#module "." #variable, &(variable))
#define TEKKEN3_KEEP_BUFFER(module, variable, count, each) \
    tekken3_state_keep_buffer(#module "." #variable, &(variable), count, each)
#define TEKKEN3_KEEP_HERE(name, variable)     do { static int tekken3_kept_here; if (!tekken3_kept_here) { tekken3_kept_here = 1;          tekken3_state_keep(name, &(variable), (unsigned)sizeof(variable)); } } while (0)
#define TEKKEN3_KEEP_BLOCK_HERE(name, variable)     do { static int tekken3_kept_here; if (!tekken3_kept_here) { tekken3_kept_here = 1;          tekken3_state_keep_block(name, &(variable)); } } while (0)
#define TEKKEN3_STALE_HERE(key)     do { static int tekken3_kept_here; if (!tekken3_kept_here) { tekken3_kept_here = 1; tekken3_state_stale(&(key)); } } while (0)
/* An array of blocks, of any shape: every word of it is one. */
#define TEKKEN3_KEEP_BLOCKS(module, array)     tekken3_state_keep_blocks(#module "." #array, (uint32_t *)(array), (unsigned)(sizeof(array) / sizeof(uint32_t)))
#define TEKKEN3_KEEP_BLOCKS_HERE(name, array)     do { static int tekken3_kept_here; if (!tekken3_kept_here) { tekken3_kept_here = 1;          tekken3_state_keep_blocks(name, (uint32_t *)(array), (unsigned)(sizeof(array) / sizeof(uint32_t))); } } while (0)

#endif
