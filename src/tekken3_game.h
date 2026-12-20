/* The game's map: the addresses of Tekken 3 (SLUS-00402) that several files
 * of the mod read or write, the values they hold, and accessors over
 * psx_mod_read_* / psx_mod_write_*.
 *
 * Only what is shared is named here: an address a single file uses stays in
 * that file. Each accessor is exactly the call it stands for (same width,
 * same address), so adopting one changes no code. A read of another width,
 * or through an address worked out another way, keeps its own call with the
 * address named: the game's variables are not all read at one width across
 * the mod.
 *
 * The addresses are unsigned, as the bare literals were; the values, sizes
 * and offsets are int, as theirs were. An enum holds one kind only: with an
 * address among them, the values would be unsigned for one compiler (Clang
 * from 20 on, GCC from 13 on) and int for another, and a comparison with a
 * negative number would not give the same answer in every build. */
#ifndef TEKKEN3_GAME_H
#define TEKKEN3_GAME_H
#include <stdint.h>
#include "mod_plugins.h"

/* The state machine: the screen the game is on, its step within that screen,
 * and the block of the mode chosen at the modes menu, whose first word is
 * the mode's number. The game keeps the screen and the phase as halfwords,
 * each followed by a halfword of padding (0x800AE206, 0x800AE226) that
 * neither the game nor the mod writes: a word read and a halfword read of
 * them give the same value. The mode is a whole word. */
enum {
    TEKKEN3_SCREEN = 0x800AE204u,
    TEKKEN3_PHASE = 0x800AE224u,
    TEKKEN3_MODE = 0x800AFA88u
};

/* TEKKEN3_SCREEN. */
enum {
    TEKKEN3_SCREEN_TITLE_LOADING = 2,     /* loads the attract's overlay */
    TEKKEN3_SCREEN_TITLE = 3,
    TEKKEN3_SCREEN_MENU = 4,              /* the modes menu */
    TEKKEN3_SCREEN_OPTIONS = 5,           /* the options, and the records */
    TEKKEN3_SCREEN_EMBU = 6,
    TEKKEN3_SCREEN_FIGHT = 8,
    TEKKEN3_SCREEN_SELECTOR = 9,          /* the character select with portraits */
    TEKKEN3_SCREEN_VS_GRID = 10,          /* the grid of VS BATTLE SELECT */
    TEKKEN3_SCREEN_LOADING = 11,
    TEKKEN3_SCREEN_RESULTS = 12,          /* Team Battle's results */
    TEKKEN3_SCREEN_SURVIVAL_RESULTS = 14,
    TEKKEN3_SCREEN_NAME_ENTRY = 16,       /* a record's name entry */
    TEKKEN3_SCREEN_RANKING = 17           /* the rankings and the records, the continue */
};

/* TEKKEN3_PHASE on TEKKEN3_SCREEN_FIGHT (the other screens count their own
 * steps). The fight starts at LOAD after the loading screen; a round goes
 * through 5 to 7, then ROUND while it is fought. */
enum {
    TEKKEN3_FIGHT_PHASE_LOAD = 3,         /* fighters, arena and camera are loaded in this one */
    TEKKEN3_FIGHT_PHASE_READY = 6,        /* from here on the fighters are there and shown */
    TEKKEN3_FIGHT_PHASE_ROUND = 8,
    TEKKEN3_FIGHT_PHASE_OGRE_SCENE = 16,  /* the game's cutscene before True Ogre: 16, then 17 */
    TEKKEN3_FIGHT_PHASE_OGRE_SCENE_END = 17
};

/* TEKKEN3_MODE. */
enum {
    TEKKEN3_MODE_ARCADE = 0,
    TEKKEN3_MODE_VS = 1,
    TEKKEN3_MODE_TEAM_BATTLE = 2,
    TEKKEN3_MODE_TIME_ATTACK = 3,
    TEKKEN3_MODE_SURVIVAL = 4,
    TEKKEN3_MODE_PRACTICE = 5,
    TEKKEN3_MODE_DEMO = 6,                /* the attract's fight: no selector */
    TEKKEN3_MODE_TEKKEN_BALL = 7,
    TEKKEN3_MODE_TEKKEN_FORCE = 8
};

/* What the fight that loads is made of, written before the loading screen:
 * each player's fighter and costume (a halfword a player), whether a human
 * plays it (a halfword a player), the arena (a halfword in the game, its
 * high byte always 0, so a byte and a halfword agree; the mode block keeps
 * a copy, a byte) and True Ogre's dark look of it (a byte). */
enum {
    TEKKEN3_FIGHTER_IDS = 0x800ADD5Cu,
    TEKKEN3_FIGHTER_COSTUMES = 0x800ADD98u,
    TEKKEN3_HUMAN = 0x800AE1F8u,
    TEKKEN3_ARENA = 0x800ADC84u,
    TEKKEN3_ARENA_COPY = 0x800AFAA2u,
    TEKKEN3_DARK_ARENA = 0x800AFAA0u
};

/* The two fighters in the fight: one block a player. */
enum {
    TEKKEN3_ACTOR0 = 0x800A9228u,
    TEKKEN3_ACTOR1 = 0x800AAAB4u          /* TEKKEN3_ACTOR0 + TEKKEN3_ACTOR_SIZE */
};
enum {
    TEKKEN3_ACTOR_SIZE = 0x188C,
    TEKKEN3_ACTOR_COSTUME = 0x14,         /* halfword */
    TEKKEN3_ACTOR_MOVES = 0x16,           /* halfword: the fighter whose moves it plays */
    TEKKEN3_ACTOR_ID = 0x18,              /* halfword: the fighter */
    TEKKEN3_ACTOR_MODEL = 0x1C,           /* halfword: the model it wears */
    TEKKEN3_ACTOR_MOVE = 0x54,            /* word: the record of the move played */
    TEKKEN3_ACTOR_FRAME = 0x58,           /* the frame of that move */
    TEKKEN3_ACTOR_BONES = 0x8F4,          /* the bones' matrices, TEKKEN3_BONE_SIZE each */
    TEKKEN3_BONE_SIZE = 68
};

/* Drawing: the frame's drawing block (its word at +4 is the ordering
 * table), the display buffer drawn (0 or 1, flipped each drawn frame), the
 * world-to-view matrix (rotation, then translation at +0x14), the frame skip
 * (a word the fight's loop sets to 1 when the game runs late, to play a
 * frame of logic again without drawing it, then clears: the game's drawing
 * routines test it, and so does what the mod draws), and the game's sine
 * table. */
enum {
    TEKKEN3_OT = 0x800A8C54u,
    TEKKEN3_DRAW_BUFFER = 0x800ADEFCu,
    TEKKEN3_WORLD_VIEW = 0x800ADF70u,
    TEKKEN3_DRAW_SKIP = 0x800ADCA4u,
    TEKKEN3_SIN_TABLE = 0x8001E8C4u
};

/* The fight held: the pause menu is open; the fighters are frozen (the
 * game's pose solver then keeps the local matrices it is given). The
 * replay, a word: 0 none, 7 while the round is recorded, 1 to 6 while its
 * end is played again. */
enum {
    TEKKEN3_PAUSED = 0x80095494u,
    TEKKEN3_FIGHT_FREEZE = 0x80095468u,
    TEKKEN3_REPLAY_STATE = 0x8009BCA8u
};

/* The fighters' records (a word a fighter and costume: fighter * 4 +
 * costume), and two words of the save, one bit a fighter: the fighters
 * unlocked and those that have a third costume. */
enum {
    TEKKEN3_FIGHTER_RECORDS = 0x80097D40u,
    TEKKEN3_UNLOCKED_FIGHTERS = 0x80097EF0u,
    TEKKEN3_THIRD_COSTUMES = 0x80097EF4u
};

/* The selector's overlay, when loaded: its first instruction, which tells it
 * from the other overlays loaded at that address, and its block a player. */
enum {
    TEKKEN3_SELECTOR_OVERLAY = 0x8010FF4Cu,
    TEKKEN3_SELECTOR_BLOCKS = 0x8011864Cu
};
enum { TEKKEN3_SELECTOR_OVERLAY_CODE = 0x27BDFFD0 };   /* a word of code, not an address: it fits an int */
enum { TEKKEN3_SELECTOR_BLOCK_SIZE = 0x7C };

/* The mode block's other bytes that several files share: the fixed arena
 * (a camera from the origin) and the music of the fight (a copy, as the
 * arena's); its word at +0x24 counts the fights won in the mode (in
 * Arcade, the stages cleared). */
enum {
    TEKKEN3_FIXED_ARENA = 0x800AFAA1u,
    TEKKEN3_MUSIC_COPY = 0x800AFAA3u,
    TEKKEN3_MODE_PROGRESS = 0x800AFAACu
};

/* The fight's round (a word), its music (a halfword) and the streamed
 * music's block (its first halfword is the stream's state). */
enum {
    TEKKEN3_ROUND_NO = 0x80095484u,
    TEKKEN3_MUSIC = 0x800ADD08u,
    TEKKEN3_MUSIC_STREAM = 0x800A05D8u
};

/* The pads: the buttons held and the repeated presses, a halfword a pad;
 * the human players, a halfword (1 or 2 when one human plays); the CPU's
 * difficulty, a halfword. */
enum {
    TEKKEN3_PAD_HELD = 0x800ADD68u,
    TEKKEN3_PAD_REPEAT = 0x800ADF00u,
    TEKKEN3_HUMAN_MASK = 0x800ADF10u,
    TEKKEN3_CPU_DIFFICULTY = 0x800AE208u
};

/* Bytes of the save's options and unlocks: the speaker (0 mono), the
 * difficulty, the Embu's variant. Then the state main goes to after a
 * screen that hands over (a byte, the state it comes from at +1, its phase
 * at +2). */
enum {
    TEKKEN3_OPTION_SPEAKER = 0x80097F04u,
    TEKKEN3_OPTION_DIFFICULTY = 0x80097F06u,
    TEKKEN3_EMBU_VARIANT = 0x80097F20u,
    TEKKEN3_NEXT_STATE = 0x80097F38u
};

/* Tables of the game's own data: each fighter's model and costume to its
 * model (a byte at fighter * 4 + costume), the icons (8 bytes each: a word
 * u, v and CLUT, a halfword texture page), the stock team grid (6 bytes a
 * cell, fighter * 4 at +4), each fighter's hit effect header (6 bytes: a
 * halfword of frames, then the light's RGB), the 24 parts of a fighter
 * to their model row and to their bone (a byte each), and each model's
 * default hand pose (a byte a model: the pose argument of the game's hand
 * requests, 0 open, 1 fist). */
enum {
    TEKKEN3_MODEL_MAP = 0x800958C4u,
    TEKKEN3_ICON_TABLE = 0x8002152Cu,
    TEKKEN3_GRID_CELLS = 0x80022768u,
    TEKKEN3_EFFECT_HEADERS = 0x80027950u,
    TEKKEN3_PART_ROW = 0x8001A05Cu,
    TEKKEN3_PART_BONE = 0x8001A074u,
    TEKKEN3_MODEL_HAND_POSES = 0x80095950u
};

/* The fighters' models: each player's model header (a word a player), the
 * Embu's active models (a word a side). The hit effects: the head of the
 * active effects (a word), the three sprites (0x40 bytes each), the rows
 * of each player's effect (16 bytes a player), the light's timer (a word)
 * and matrix (3 x 3 halfwords). */
enum {
    TEKKEN3_MODELS = 0x8009BD28u,
    TEKKEN3_EMBU_MODELS = 0x800ADEC8u,
    TEKKEN3_FX_ACTIVE = 0x800A0988u,
    TEKKEN3_FX_SPRITES = 0x800A3408u,
    TEKKEN3_EFFECT_ROWS = 0x800A35C8u,
    TEKKEN3_LIGHT_TIMER = 0x8009E5ECu,
    TEKKEN3_LIGHT_MATRIX = 0x8009E5A0u
};

/* The stage: its camera (a word), its floor's routine and cell size (a
 * word each, set at each stage load) and the floor's mesh (a word); the
 * display buffers (0x1C bytes each, the word at +0x18 the start of the
 * buffer's primitives). */
enum {
    TEKKEN3_STAGE_CAMERA = 0x800A85C0u,
    TEKKEN3_FLOOR_FN = 0x8009E728u,
    TEKKEN3_FLOOR_CELL_SIZE = 0x8009E780u,
    TEKKEN3_FLOOR_MESH = 0x800ADD14u,
    TEKKEN3_DISPLAY_BUFFERS = 0x800AE040u
};

/* In the memory the screens' overlays share, valid while their screen is
 * up: the options' rows (20 bytes each, the first word the address of the
 * option's byte), the practice block (a word: its address), and each side's
 * block on the VS grid. */
enum {
    TEKKEN3_OPTIONS_ROWS = 0x800B908Cu,
    TEKKEN3_PRACTICE_BLOCK_PTR = 0x800B8A2Cu,
    TEKKEN3_VS_GRID_BLOCKS = 0x800B8D70u
};

static inline uint32_t tekken3_screen(void) { return psx_mod_read_word(TEKKEN3_SCREEN); }
static inline uint16_t tekken3_phase(void) { return psx_mod_read_half(TEKKEN3_PHASE); }
static inline uint32_t tekken3_mode(void) { return psx_mod_read_word(TEKKEN3_MODE); }

/* Player 0 or 1's block, and one of its fields by offset. */
static inline uint32_t tekken3_actor(unsigned player) { return TEKKEN3_ACTOR0 + player * TEKKEN3_ACTOR_SIZE; }
static inline uint8_t tekken3_actor_byte(unsigned player, unsigned field) {
    return psx_mod_read_byte(tekken3_actor(player) + field);
}
static inline uint16_t tekken3_actor_half(unsigned player, unsigned field) {
    return psx_mod_read_half(tekken3_actor(player) + field);
}
static inline uint32_t tekken3_actor_word(unsigned player, unsigned field) {
    return psx_mod_read_word(tekken3_actor(player) + field);
}
static inline void tekken3_actor_set_byte(unsigned player, unsigned field, uint8_t value) {
    psx_mod_write_byte(tekken3_actor(player) + field, value);
}
static inline void tekken3_actor_set_half(unsigned player, unsigned field, uint16_t value) {
    psx_mod_write_half(tekken3_actor(player) + field, value);
}
static inline void tekken3_actor_set_word(unsigned player, unsigned field, uint32_t value) {
    psx_mod_write_word(tekken3_actor(player) + field, value);
}

#endif
