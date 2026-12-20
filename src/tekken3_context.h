/* Where the game is (src/tekken3_context.c): one reading of the scene, the
 * mode and the round, and of who drives each side, worked out from the
 * game's memory alone. Built in every build, the TTT1 characters on or off.
 *
 * The mod's questions about the context and the sides read it: the attract's
 * demo, the replay, the selectors, the round decided, the Continue, who
 * drives a side, and the player's record (tekken3_player.c) for its side
 * and its scene. */
#ifndef TEKKEN3_CONTEXT_H
#define TEKKEN3_CONTEXT_H
#include <stdint.h>

/* What happens on screen, as the game's state machine says it. A cinematic
 * of the mod's engine runs on the fight's screen; it is the TTT1 block's to
 * tell (tekken3_cine_pending). */
typedef enum {
    TEKKEN3_SCENE_NONE,        /* the title, the menus, the options */
    TEKKEN3_SCENE_SELECTOR,    /* a character selector: the portraits (9) or the grid (10) */
    TEKKEN3_SCENE_LOADING,
    TEKKEN3_SCENE_FIGHT,       /* a fight: its loading phases, its rounds, its win poses, the Continue */
    TEKKEN3_SCENE_OGRE,        /* the game's own cutscene before True Ogre: fight phases 16 and 17 */
    TEKKEN3_SCENE_EMBU,
    TEKKEN3_SCENE_RESULTS      /* results, rankings, name entry */
} Tekken3Scene;

/* Which selector is open. Two questions of the mod ask for one or the other:
 * the roster's pages live on the portraits alone, the MOVESET card opens on
 * both (with its own states of the grid). */
typedef enum {
    TEKKEN3_SELECTOR_NONE,
    TEKKEN3_SELECTOR_PORTRAITS, /* screen 9, its overlay loaded, before the choice is taken (phase 0 or 1) */
    TEKKEN3_SELECTOR_GRID       /* screen 10: VS, Team Battle, Tekken Ball, Practice's dummy */
} Tekken3Selector;

/* Who drives a side. */
typedef enum {
    TEKKEN3_SIDE_NONE,         /* no fight on the way */
    TEKKEN3_SIDE_HUMAN,
    TEKKEN3_SIDE_CPU,
    TEKKEN3_SIDE_DUMMY,        /* Practice's other side, unless a pad drives it */
    TEKKEN3_SIDE_SHOWN         /* nobody: the attract's demo fight, the Embu */
} Tekken3Side;

typedef struct {
    Tekken3Scene scene;
    uint32_t screen, mode;     /* the game's, as tekken3_game.h names them */
    uint16_t phase;
    uint8_t demo;              /* the attract's fight: the demo's mode on the fight's or the loading screen */
    uint8_t replay;            /* the round's end played again (replay states 1 to 6) */
    uint8_t continuing;        /* a Continue: from a side's human leaving during the fight to the fight loaded again */
    uint8_t round_decided;     /* the round has a result: time out, K.O., double K.O., perfect, great */
    uint8_t selector;          /* Tekken3Selector */
} Tekken3Context;

const Tekken3Context *tekken3_context(void);
/* The fight's actor holds the side's fighter: on the fight's screen once
 * its loader wrote it. The loading phase starts on an actor still zeroed (ID
 * 0, no driving flag); it holds the loading choice's fighter a VBlank later. */
int tekken3_actor_ready(unsigned player);
/* Who drives the side: the actor's driving flags once it is written; before
 * (a selector, the loading screen, the fight's first phases), the game's
 * flag that the side's pad has a game going (TEKKEN3_HUMAN). */
Tekken3Side tekken3_side(unsigned player);
/* No pad drives the side: the CPU, Practice's dummy off the pad, a fight
 * shown by the attract. */
static inline int tekken3_side_padless(Tekken3Side side) {
    return side == TEKKEN3_SIDE_CPU || side == TEKKEN3_SIDE_DUMMY || side == TEKKEN3_SIDE_SHOWN;
}
/* The actor's own driving flags, as the fight's loader wrote them: +0xC5 (1
 * for the CPU) and +0xCA. */
unsigned tekken3_side_flags(unsigned player);
/* Once a VBlank, in every build: the Continue's detector, the only state the
 * reading keeps. */
void tekken3_context_tick(void);

#endif
