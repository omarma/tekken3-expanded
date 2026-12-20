/* Who a player is (src/tekken3_player.c): one record a player, who is in the
 * place, what draws it, what it plays and who drives it, worked out on each
 * call from the facts each module of the TTT1 block gives of its own state
 * (the four *_player_inputs functions) and from the game's memory.
 *
 * The mod's questions of who a player is, what draws it and what it plays
 * read it, each in the reading it follows (Tekken3Read). */
#ifndef TEKKEN3_PLAYER_H
#define TEKKEN3_PLAYER_H
#include <stdint.h>
#include "tekken3_context.h"

/* Who is in the place. */
typedef enum {
    TEKKEN3_WHO_NONE,          /* no fighter there (22) */
    TEKKEN3_WHO_NATIVE,        /* one of Tekken 3's own, 0..20 */
    TEKKEN3_WHO_FORCE_ENEMY,   /* 21: Tekken Force's soldiers */
    TEKKEN3_WHO_GUEST,         /* a TTT1 guest */
    TEKKEN3_WHO_DR             /* a Dark Resurrection character */
} Tekken3Who;

/* Where the place's fighter is read at this moment: the one rule that says
 * which of the game's copies stands for the place. */
typedef enum {
    TEKKEN3_FROM_NOTHING,      /* the title, the menus: the last loading choice */
    TEKKEN3_FROM_CURSOR,       /* the portraits' selector: the fighter under the cursor */
    TEKKEN3_FROM_CHOICE,       /* the loading choice: the loading screen, the grid, a fight before its loading phase */
    TEKKEN3_FROM_ACTOR,        /* the fight from its loading phase on: the actor */
    TEKKEN3_FROM_EMBU,         /* the Embu: the actor of the side's active model */
    TEKKEN3_FROM_CINE          /* a cinematic of the mod's engine: the actor its scene set */
} Tekken3From;

/* Which copy of the place's fighter a reading of the record takes. The
 * place's own (the one rule, Tekken3From) is tekken3_player. The two others
 * are for the questions that want another copy on purpose: the files to
 * read, and what follows the last fight until the next one is loaded (its
 * reaction tables, the move list, the model the roster keeps). Each is the
 * same record, worked out for another fighter where the copies part. */
typedef enum {
    TEKKEN3_READ_PLACE,        /* the one rule */
    TEKKEN3_READ_ACTOR,        /* the fight's actor whatever the screen: the last fight's out of one */
    TEKKEN3_READ_FILES,        /* the fighter whose model files are wanted: the loading choice, but the
                                * actor where a scene changed it without one (a cinematic of the engine,
                                * Ogre's cutscene, Tekken Force's enemies), and the Embu's graft */
    TEKKEN3_READS
} Tekken3Read;

/* What draws it. */
typedef enum {
    TEKKEN3_BODY_PS1,          /* the game's model */
    TEKKEN3_BODY_TTT1_OWN,     /* a native's own TTT1 model, grafted on its PS1 model */
    TEKKEN3_BODY_GUEST,        /* a guest's or a DR character's files, in Jin's envelope */
    TEKKEN3_BODY_DEVIL_JIN,    /* the easter egg: Jin's TTT1 model, Devil's face */
    TEKKEN3_BODY_DR_OWN,       /* Jin's DR body, on his DR moves */
    TEKKEN3_BODY_CAST          /* the Embu: a guest on the model of the native whose part it plays */
} Tekken3Body;

/* What it plays, and the way its moves run. */
typedef enum { TEKKEN3_MOVES_T3, TEKKEN3_MOVES_TTT1, TEKKEN3_MOVES_DR } Tekken3Moves;
typedef enum {
    TEKKEN3_RUN_GAME,          /* the game's moves: motion modes 0 and 3 */
    TEKKEN3_RUN_ENVELOPE,      /* a pack through the guests' adapter, on Jin's skeleton: mode 2 */
    TEKKEN3_RUN_OWN_SKELETON   /* a pack on the native's own skeleton: mode 4 */
} Tekken3Run;

typedef struct {
    Tekken3Who who;
    Tekken3From from;
    uint16_t id;               /* the fighter, the game's number */
    uint16_t costume;          /* as the game keeps it: its low two bits are the costume */
    uint8_t devil_jin;         /* the easter egg stands for this fighter */
    uint8_t devil_jin_moves;   /* Devil Jin's own moves stand for the side: the request, his moves
                                * installed, the loading choice Jin in his punch costume */
    uint8_t moves_body;        /* the side's native moveset brings its own model (Jin's DR moves),
                                * whoever the place's fighter is */
    int8_t cast_for;           /* the Embu: the native whose part a guest plays, -1 */
    int8_t drawn;              /* Mokujin in a fight: the fighter whose moves he drew (actor +0x16), -1 */
    Tekken3Body body;
    int8_t variant;            /* a native's TTT1 model (0..4, 7), -1 */
    uint8_t grafted;           /* the model's rows are in the envelope the game draws */
    const char *model_prefix;  /* the files the model is read from, "" for the game's */
    Tekken3Moves moves;
    Tekken3Run run;
    uint8_t pack_v2;           /* a pack of the second kind (a TTT1 base, DR moves) */
    uint8_t switches;          /* draws another moveset on L1 (Unknown) */
    uint8_t tables_ready;      /* the pack's tables are loaded */
    uint8_t pack_refused;      /* the side's pack was read for its present moves and refused (damaged,
                                * old, tables rejected): the fighter plays Tekken 3's moves */
    unsigned moves_key;        /* the TTT1 moveset key its moves' rules test */
    const char *moves_prefix;  /* the pack it plays, "" for the game's moves */
    /* What the roster keeps for the side, whoever the place's fighter is:
     * the one of its three records its questions answer from (Devil Jin's
     * moves while they stand, else a native's other moves while one is set,
     * else the last guest shown there). The moves' questions answer from it
     * today; the fields above are the same answers for the place's fighter.
     * These, game_key and rules_key are the same in every reading: their
     * questions read the place's record. */
    uint16_t kept_native;      /* the native the side's other moves were set for, 0xffff */
    uint8_t kept_dr;           /* that record's pack is Dark Resurrection's: its files' name ends in -DR */
    uint8_t kept_switches;     /* that record draws another moveset on L1 */
    unsigned kept_key;         /* its TTT1 moveset key, a donor's if one is drawn */
    const char *kept_moves;    /* its pack, a donor's if one is drawn */
    uint16_t game_key;         /* the moves key the game keeps in the side's actor (+0x16) */
    unsigned rules_key;        /* the moveset key the hit rules read of the side's fighter: the game's key
                                * for a native (a Mokujin's is his draw's), the kept record's under the
                                * guests' key, TEKKEN3_KEY_NONE past the natives' shared ones */
    unsigned generation, moves_generation;
    Tekken3Side side;
    uint8_t motion_mode;       /* 0, 2, 3, 4: what the mod's predicates give today */
} Tekken3Player;

/* The moves keys of the game: the actor's +0x16 and a move header's second
 * byte. The natives share 0..18 with TTT1's rules; every guest and DR
 * character fights under the mod's own. */
enum { TEKKEN3_KEY_SHARED_LAST = 18, TEKKEN3_KEY_GUEST = 23, TEKKEN3_KEY_NONE = 32 };

/* On a pack's moves in the fight: motion modes 2 and 4, unless the pack was
 * refused (a refused pack plays Tekken 3's moves, as the loader's message
 * says). A pack not read yet counts: its first read is what this asks for. */
static inline int tekken3_player_packed(const Tekken3Player *pl) {
    return (pl->motion_mode == 2 || pl->motion_mode == 4) && !pl->pack_refused;
}
/* A native on the pack of its own moves, whatever draws it: mode 4, or
 * Jin's DR moves on his DR body (mode 2). Its cries and its strong-hit
 * effect follow those moves, not the body (a design choice, 2026-12-09). */
static inline int tekken3_player_on_own_pack(const Tekken3Player *pl) {
    return !pl->devil_jin && (pl->motion_mode == 4 || (pl->motion_mode == 2 && pl->body == TEKKEN3_BODY_DR_OWN));
}
/* A guest or a DR character in the fight, on its own files, voice and
 * key: mode 2, neither Devil Jin nor Jin on his DR body. */
static inline int tekken3_player_guest_fights(const Tekken3Player *pl) {
    return pl->motion_mode == 2 && !pl->devil_jin && pl->body != TEKKEN3_BODY_DR_OWN;
}
/* A guest or a DR character, by the fighter's number. */
static inline int tekken3_player_from_catalogue(const Tekken3Player *pl) {
    return pl->who == TEKKEN3_WHO_GUEST || pl->who == TEKKEN3_WHO_DR;
}

const Tekken3Player *tekken3_player(unsigned player);
const Tekken3Player *tekken3_player_read(unsigned player, Tekken3Read read);

/* The mod's questions of who a player is, what draws it and what it plays:
 * each reads the place's record (the one rule). The questions that follow
 * the last fight's actor or the files wanted on purpose read
 * tekken3_player_read where they are asked. */

/* Devil Jin, the easter egg, stands for the player's fighter. */
static inline int tekken3_devil_jin_player(unsigned player) {
    return player < 2 && tekken3_player(player)->devil_jin;
}
/* Devil Jin's own moves stand for the side. */
static inline int tekken3_devil_jin_moves(unsigned player) {
    return player < 2 && tekken3_player(player)->devil_jin_moves;
}
/* Jin on his DR moves, drawn by his DR body. */
static inline int tekken3_jin_body_player(unsigned player) {
    return player < 2 && tekken3_player(player)->body == TEKKEN3_BODY_DR_OWN;
}
/* Jin drawn by a body not his own that keeps his cries, name and key:
 * Devil Jin, or Jin on his DR body. */
static inline int tekken3_jin_drawn_player(unsigned player) {
    if (player > 1) return 0;
    const Tekken3Player *pl = tekken3_player(player);
    return pl->devil_jin || pl->body == TEKKEN3_BODY_DR_OWN;
}
/* A native drawn by a TTT1 model of its own (F32), Devil Jin's included: on
 * its Tekken 3 moves (mode 3) or its TTT1 moves (mode 4), at the Embu and in
 * a cinematic by its costume, else by the button that picked it. */
static inline int tekken3_ttt1_native_model_player(unsigned player) {
    if (player > 1) return 0;
    Tekken3Body body = tekken3_player(player)->body;
    return body == TEKKEN3_BODY_TTT1_OWN || body == TEKKEN3_BODY_DEVIL_JIN;
}
/* The motion mode: 0 the game's, 2 a pack in Jin's envelope (a guest, a DR
 * character, Devil Jin on his moves, Jin's DR body), 3 a native's TTT1 model
 * on Tekken 3's moves, 4 a native's pack on its own skeleton. */
static inline unsigned tekken3_ttt1_player_motion_mode(unsigned player) {
    return player < 2 ? tekken3_player(player)->motion_mode : 0;
}
static inline unsigned tekken3_ttt1_motion_mode(void) { return tekken3_ttt1_player_motion_mode(0); }
/* On a pack's moves in the fight: the combat's and the sounds' question. */
static inline int tekken3_ttt1_moves(unsigned player) {
    return player < 2 && tekken3_player_packed(tekken3_player(player));
}
/* On a pack of the second kind (a TTT1 base, DR moves) in the fight. */
static inline int tekken3_ttt1_pack_v2(unsigned player) {
    const Tekken3Player *pl = player < 2 ? tekken3_player(player) : 0;
    return pl && tekken3_player_packed(pl) && pl->pack_v2;
}

/* The facts each module gives of a player: its own state, read and never
 * changed, and never through one of the questions the record answers. `id`
 * is the place's fighter, for what the roster looks up by fighter. */
typedef struct Tekken3ModInputs {
    uint8_t control;           /* the fight's flag block is known */
    uint8_t fight_flag;        /* its byte: 1 while a guest or a native's TTT1 moves are in the fight */
    uint8_t guest_mode;        /* its byte +12: the guests' motion mode */
    uint8_t initializing;      /* an actor is being set up */
    uint8_t devil_jin;         /* the easter egg's request */
    uint8_t devil_jin_moves;   /* Devil Jin's own moves are installed (their file, the setting) */
    uint8_t envelope_rows;     /* the fight's Jin envelope holds the player's model rows */
    uint8_t actor_rows;        /* the actor's model, whichever it is, holds them */
    uint8_t embu_native;       /* the Embu's side shows its native on that native's TTT1 model */
    int8_t embu_cast;          /* the Embu: the native whose part the side's guest plays, -1 */
    int8_t embu_part;          /* the Embu: the native whose model the side's graft is on, -1 without a graft */
    int8_t embu_want, embu_variant;  /* the Embu: the native last wanted on its own TTT1 model and that model, -1 */
    const char *model_files;   /* the files of the model in place, "" */
} Tekken3ModInputs;

typedef struct Tekken3RosterInputs {
    uint8_t roster;            /* the TTT1 catalogue is read */
    uint8_t identity;          /* the record the roster answers for: 0 the guest, 1 a native's other moves, 2 Devil Jin's moves */
    uint16_t native_id;        /* the native on its other moves, 0xffff */
    uint8_t native_body;       /* that moveset brings its own model (Jin's DR body) */
    uint8_t on_button;         /* the guest switches on L1 */
    uint8_t donor_count;
    uint8_t native_switches;   /* the native's record draws another moveset on L1 */
    int16_t guest_index;       /* the guest record's catalogue entry */
    unsigned guest_key, native_key, devil_key;           /* the moveset keys, a donor's if one is drawn */
    const char *guest_files, *native_files;              /* the records' data prefixes */
    const char *guest_moves, *native_moves, *devil_moves;/* the records' moves (a donor's) */
    const char *id_files;      /* the place's guest or DR character's data prefix in the catalogue, "" */
    unsigned generation, moves_generation;
} Tekken3RosterInputs;

typedef struct Tekken3NativeMovesInputs {
    uint8_t continuing;        /* the same fight again after a Continue */
    uint8_t mokujin_ttt;
    int8_t want;               /* the MOVESET card's choice: 0 Tekken 3's moves */
} Tekken3NativeMovesInputs;

typedef struct Tekken3CombatInputs {
    uint8_t loaded, v2, tables;
    uint8_t attempted;         /* the slot's pack was read for the slot's generation */
    unsigned generation;
} Tekken3CombatInputs;

#endif
