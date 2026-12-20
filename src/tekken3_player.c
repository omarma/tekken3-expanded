/* Who a player is: the record of tekken3_player.h, worked out on each call
 * from the facts the TTT1 block's modules give of their own state and from
 * the game's memory.
 *
 * The record keeps apart what the predicates answer in one expression: who
 * is in the place, read from one copy of the game chosen by one rule
 * (`from`); what draws it and whether its rows are in place; what it plays
 * and whether its tables are loaded; who drives it. The motion mode of
 * today (0, 2, 3, 4) is worked out again from those.
 *
 * A reading names the copy of the place's fighter the record is worked out
 * for (Tekken3Read): the place's own, by the one rule, or one of the two
 * copies the mod's questions read today, the fight's actor whatever the
 * screen and the fighter whose files are wanted. The same derivation serves
 * the three; where the copies agree, so do the records. */
#include "tekken3_player.h"
#include "tekken3_context.h"
#include "tekken3_game.h"
#include "tekken3_t3_roster.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_ttt1_roster.h"
#include "tekken3_ttt1_assets.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_native_moves.h"
#include "tekken3_cine.h"
#include <stdio.h>
#include <string.h>

enum { NO_NATIVE = 0xffff, NO_KEY = 32, ABSENT = 22, FORCE_ENEMY = 21, NATIVES = 21 };
/* Without the TTT1 catalogue, the one guest of the first builds: player 1,
 * while this byte of the game says 9. */
enum { FIRST_GUEST_FLAG = 0x80098106u, FIRST_GUEST = 9 };

typedef struct {
    Tekken3ModInputs mod;
    Tekken3RosterInputs roster;
    Tekken3NativeMovesInputs moves;
    Tekken3CombatInputs combat;
} Inputs;

static Tekken3Player players[2][TEKKEN3_READS];
static char own_files[NATIVES][40];


/* The files of native id's own TTT1 models, "" without any. */
static const char *own_model_files(int id) {
    if (id < 0 || id >= NATIVES) return "";
    if (!own_files[id][0]) {
        const char *name = tekken3_ttt1_native_model_name((unsigned)id);
        if (!name) return "";
        snprintf(own_files[id], sizeof own_files[id], "%s-Native-TTT1", name);
    }
    return own_files[id];
}

static void actor_fighter(unsigned p, uint16_t *id, uint16_t *costume) {
    *id = tekken3_actor_half(p, TEKKEN3_ACTOR_ID);
    *costume = tekken3_actor_half(p, TEKKEN3_ACTOR_COSTUME);
}

/* The Embu's actor: its +0x14 is the fighter * 4 + its costume; its +0x18
 * may still hold the fight before. */
static void embu_fighter(unsigned p, uint16_t *id, uint16_t *costume) {
    *costume = tekken3_actor_half(p, TEKKEN3_ACTOR_COSTUME);
    *id = (uint16_t)(*costume >> 2);
}

/* The place's fighter and costume. The one rule: a cinematic of the engine,
 * the actor once the fight's loader wrote it (tekken3_actor_ready), the
 * Embu, the portraits' selector, the loading choice. The actor's reading:
 * the actor. The files' reading: the Embu's graft, a cinematic's actor, the
 * actor in Ogre's cutscene and for Tekken Force's enemies (player 2), whose
 * fighters come without a loading choice; else the loading choice. */
static Tekken3From place(unsigned p, Tekken3Read read, int cine, const Tekken3ModInputs *m,
                         uint16_t *id, uint16_t *costume) {
    uint32_t screen = tekken3_screen();
    if (read == TEKKEN3_READ_ACTOR) {
        actor_fighter(p, id, costume);
        return cine ? TEKKEN3_FROM_CINE : TEKKEN3_FROM_ACTOR;
    }
    if (read == TEKKEN3_READ_FILES) {
        if (screen == TEKKEN3_SCREEN_EMBU) {
            embu_fighter(p, id, costume);
            if (m->embu_want >= 0) *id = (uint16_t)m->embu_want;
            return TEKKEN3_FROM_EMBU;
        }
        if (cine) { actor_fighter(p, id, costume); return TEKKEN3_FROM_CINE; }
        if (screen == TEKKEN3_SCREEN_FIGHT) {
            uint16_t phase = tekken3_phase();
            if (phase == TEKKEN3_FIGHT_PHASE_OGRE_SCENE || phase == TEKKEN3_FIGHT_PHASE_OGRE_SCENE_END ||
                (p == 1 && tekken3_mode() == TEKKEN3_MODE_TEKKEN_FORCE)) {
                actor_fighter(p, id, costume);
                return TEKKEN3_FROM_ACTOR;
            }
        }
    } else {
        if (cine || tekken3_actor_ready(p)) {
            actor_fighter(p, id, costume);
            return cine ? TEKKEN3_FROM_CINE : TEKKEN3_FROM_ACTOR;
        }
        if (screen == TEKKEN3_SCREEN_EMBU) { embu_fighter(p, id, costume); return TEKKEN3_FROM_EMBU; }
        if (screen == TEKKEN3_SCREEN_SELECTOR && psx_mod_read_word(TEKKEN3_SELECTOR_OVERLAY) == TEKKEN3_SELECTOR_OVERLAY_CODE) {
            uint32_t block = TEKKEN3_SELECTOR_BLOCKS + p * TEKKEN3_SELECTOR_BLOCK_SIZE;
            *id = (uint16_t)psx_mod_read_word(block + 0x1c);
            *costume = (uint16_t)psx_mod_read_word(block + 0x20);
            return TEKKEN3_FROM_CURSOR;
        }
    }
    *id = psx_mod_read_half(TEKKEN3_FIGHTER_IDS + p * 2);
    *costume = psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES + p * 2);
    return screen == TEKKEN3_SCREEN_LOADING || screen == TEKKEN3_SCREEN_VS_GRID || screen == TEKKEN3_SCREEN_FIGHT
        ? TEKKEN3_FROM_CHOICE : TEKKEN3_FROM_NOTHING;
}

static Tekken3Who who_of(unsigned id) {
    if (id < FORCE_ENEMY) return TEKKEN3_WHO_NATIVE;
    if (id == FORCE_ENEMY) return TEKKEN3_WHO_FORCE_ENEMY;
    if (id == ABSENT) return TEKKEN3_WHO_NONE;
    if (tekken3_dr_character(id) >= 0) return TEKKEN3_WHO_DR;
    return tekken3_guest_character(id) >= 0 ? TEKKEN3_WHO_GUEST : TEKKEN3_WHO_NONE;
}

static void derive(unsigned p, Tekken3Read read, Tekken3Player *out, Inputs *in) {
    Tekken3Player pl;
    int cine = tekken3_cine_pending() != 0;
    uint32_t screen = tekken3_screen();
    int embu = screen == TEKKEN3_SCREEN_EMBU;
    uint16_t id = 0, costume = 0;
    memset(&pl, 0, sizeof pl);
    tekken3_mod_player_inputs(p, &in->mod);
    const Tekken3ModInputs *m = &in->mod;
    pl.from = place(p, read, cine, m, &id, &costume);
    pl.id = id; pl.costume = costume;
    pl.who = who_of(id);
    tekken3_roster_player_inputs(p, id, &in->roster);
    tekken3_native_moves_player_inputs(p, &in->moves);
    tekken3_combat_player_inputs(p, &in->combat);
    const Tekken3RosterInputs *r = &in->roster;
    const Tekken3CombatInputs *c = &in->combat;
    int native = pl.who == TEKKEN3_WHO_NATIVE,
        guest = r->roster ? pl.who == TEKKEN3_WHO_GUEST || pl.who == TEKKEN3_WHO_DR
                          : p == 0 && psx_mod_read_byte(FIRST_GUEST_FLAG) == FIRST_GUEST;
    int own_moves = native && r->native_id == id;     /* the place's native is the one on other moves */

    /* Who. Devil Jin is the reading's own fighter, Jin in his punch
     * costume, while the request stands; never the Embu's Jin, whom no
     * button picked (B211). His own moves follow the loading choice,
     * whatever the reading, and stand where he can: not at the Embu, and in
     * a cinematic only for its Jin (else the side's files were asked of his
     * moves' record, which has no model). */
    pl.devil_jin = native && m->devil_jin && !embu && id == TEKKEN3_T3_JIN && (costume & 3) == 0;
    pl.devil_jin_moves = m->devil_jin_moves && m->devil_jin && !embu &&
                         psx_mod_read_half(TEKKEN3_FIGHTER_IDS + p * 2) == TEKKEN3_T3_JIN &&
                         psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES + p * 2) == 0;
    if (cine && pl.devil_jin_moves)                   /* a scene's other fighter on his side is not him */
        pl.devil_jin_moves = tekken3_actor_half(p, TEKKEN3_ACTOR_ID) == TEKKEN3_T3_JIN &&
                             (tekken3_actor_half(p, TEKKEN3_ACTOR_COSTUME) & 3) == 0;
    pl.moves_body = r->native_body && r->native_id == TEKKEN3_T3_JIN && !m->devil_jin;
    pl.cast_for = m->embu_cast;
    pl.drawn = pl.from == TEKKEN3_FROM_ACTOR && id == TEKKEN3_T3_MOKUJIN
        ? (int8_t)tekken3_actor_half(p, TEKKEN3_ACTOR_MOVES) : -1;

    /* What draws it. While the side's moveset brings Jin's DR body, no
     * native of the side is drawn by its own TTT1 model. The Embu: the graft
     * in place (the files' reading: the one last wanted); the actor's
     * reading knows no part played there. A cinematic: a native by its
     * costume. Else a native by the button that picked it. */
    int own = -1;                                     /* the native whose own TTT1 model it is */
    pl.variant = -1;
    if (pl.moves_body) pl.body = native && id == TEKKEN3_T3_JIN ? TEKKEN3_BODY_DR_OWN : guest ? TEKKEN3_BODY_GUEST : TEKKEN3_BODY_PS1;
    else if (pl.devil_jin) pl.body = TEKKEN3_BODY_DEVIL_JIN;
    else if (embu) {
        if (read == TEKKEN3_READ_FILES ? m->embu_want >= 0 : m->embu_native) {
            pl.body = TEKKEN3_BODY_TTT1_OWN; pl.variant = m->embu_variant;
            own = read == TEKKEN3_READ_FILES ? m->embu_want : m->embu_part;
        } else pl.body = read != TEKKEN3_READ_ACTOR && m->embu_cast >= 0 ? TEKKEN3_BODY_CAST
                       : guest ? TEKKEN3_BODY_GUEST : TEKKEN3_BODY_PS1;
    } else {
        int v = !native ? -1 : tekken3_ttt1_native_model_of(p, id, costume, cine);
        if (v >= 0) { pl.body = TEKKEN3_BODY_TTT1_OWN; pl.variant = (int8_t)v; own = id; }
        else pl.body = guest ? TEKKEN3_BODY_GUEST : TEKKEN3_BODY_PS1;
    }
    pl.grafted = embu ? pl.body != TEKKEN3_BODY_PS1 : m->envelope_rows;
    switch (pl.body) {
    case TEKKEN3_BODY_DEVIL_JIN: pl.model_prefix = "Jin-TTT1"; break;
    case TEKKEN3_BODY_TTT1_OWN: pl.model_prefix = own_model_files(own); break;
    case TEKKEN3_BODY_GUEST: pl.model_prefix = r->id_files; break;
    case TEKKEN3_BODY_CAST: pl.model_prefix = r->guest_files; break;
    case TEKKEN3_BODY_DR_OWN: pl.model_prefix = r->native_files; break;
    default: pl.model_prefix = ""; break;
    }

    /* What it plays. */
    if (pl.devil_jin) pl.moves = pl.devil_jin_moves ? TEKKEN3_MOVES_TTT1 : TEKKEN3_MOVES_T3;
    else if (own_moves) pl.moves = strstr(r->native_files, "-DR") ? TEKKEN3_MOVES_DR : TEKKEN3_MOVES_TTT1;
    else if (pl.who == TEKKEN3_WHO_DR) pl.moves = TEKKEN3_MOVES_DR;
    else pl.moves = guest ? TEKKEN3_MOVES_TTT1 : TEKKEN3_MOVES_T3;
    {
        int ogre = !cine && screen == TEKKEN3_SCREEN_FIGHT &&
                   (tekken3_phase() == TEKKEN3_FIGHT_PHASE_OGRE_SCENE || tekken3_phase() == TEKKEN3_FIGHT_PHASE_OGRE_SCENE_END);
        if (own_moves && pl.body != TEKKEN3_BODY_DR_OWN && !ogre) pl.run = TEKKEN3_RUN_OWN_SKELETON;
        else if (pl.body == TEKKEN3_BODY_GUEST || pl.body == TEKKEN3_BODY_DR_OWN ||
                 (pl.body == TEKKEN3_BODY_DEVIL_JIN && pl.moves != TEKKEN3_MOVES_T3))
            pl.run = TEKKEN3_RUN_ENVELOPE;
        else pl.run = TEKKEN3_RUN_GAME;
    }
    /* In place: the one rule's fighter is the fight's once its actor is
     * written; the two other readings ask for the actor's or the files'
     * fighter as it stands. */
    int in_place = read != TEKKEN3_READ_PLACE || pl.from == TEKKEN3_FROM_ACTOR || pl.from == TEKKEN3_FROM_CINE;
    pl.tables_ready = c->loaded && c->tables;
    /* Read for the side's present moves (the roster's generation) and refused. */
    pl.pack_refused = c->attempted && !c->loaded && c->generation == r->moves_generation;
    pl.pack_v2 = in_place && pl.run != TEKKEN3_RUN_GAME && c->loaded && c->v2;
    pl.switches = pl.who == TEKKEN3_WHO_GUEST && r->on_button && r->donor_count > 1;
    if (pl.devil_jin && pl.moves != TEKKEN3_MOVES_T3) { pl.moves_key = r->devil_key; pl.moves_prefix = r->devil_moves; }
    else if (own_moves) { pl.moves_key = r->native_key; pl.moves_prefix = r->native_moves; }
    else if (guest) { pl.moves_key = r->guest_key; pl.moves_prefix = r->guest_moves; }
    else { pl.moves_key = NO_KEY; pl.moves_prefix = ""; }
    pl.generation = r->generation; pl.moves_generation = r->moves_generation;

    /* What the roster keeps for the side, as its own questions choose it:
     * Devil Jin's moves, a native's other moves, the last guest. The key the
     * hit rules read: the actor's, the kept record's under the guests'. */
    {
        int kept = pl.devil_jin_moves ? 2 : r->native_id != NO_NATIVE ? 1 : 0;
        pl.kept_native = r->native_id;
        pl.kept_key = kept == 2 ? r->devil_key : kept == 1 ? r->native_key : r->guest_key;
        pl.kept_moves = kept == 2 ? r->devil_moves : kept == 1 ? r->native_moves : r->guest_moves;
        pl.kept_switches = kept == 2 ? 0 : kept == 1 ? r->native_switches : r->on_button && r->donor_count > 1;
        size_t n = strlen(pl.kept_moves);
        pl.kept_dr = n > 3 && !strcmp(pl.kept_moves + n - 3, "-DR");
        pl.game_key = tekken3_actor_half(p, TEKKEN3_ACTOR_MOVES);
        pl.rules_key = pl.game_key == TEKKEN3_KEY_GUEST ? pl.kept_key
                     : pl.game_key <= TEKKEN3_KEY_SHARED_LAST ? pl.game_key : TEKKEN3_KEY_NONE;
    }

    /* Who drives it. */
    pl.side = cine ? TEKKEN3_SIDE_SHOWN : tekken3_side(p);

    /* Today's motion mode: a native's pack on its own skeleton (4); else a
     * body of the mod whose rows are in the fight's envelope: Devil Jin 2 or
     * 3 by his moves, Jin's DR body 2, a native's TTT1 model 3, a guest the
     * flag block's mode. The one rule gives it on the fight's screen, for
     * the fight's fighter; the actor's reading whenever the flag block says
     * a fight (it keeps the last fight's byte out of one). */
    int fight = m->control && m->fight_flag == 1 && !m->initializing &&
                (read != TEKKEN3_READ_PLACE || (screen == TEKKEN3_SCREEN_FIGHT && in_place));
    if (fight && pl.run == TEKKEN3_RUN_OWN_SKELETON) pl.motion_mode = 4;
    else if (fight && m->envelope_rows && pl.body != TEKKEN3_BODY_PS1)
        pl.motion_mode = pl.body == TEKKEN3_BODY_DEVIL_JIN ? (pl.moves != TEKKEN3_MOVES_T3 ? 2 : 3)
                       : pl.body == TEKKEN3_BODY_DR_OWN ? 2 : pl.body == TEKKEN3_BODY_TTT1_OWN ? 3 : m->guest_mode;
    *out = pl;
}

const Tekken3Player *tekken3_player_read(unsigned player, Tekken3Read read) {
    Inputs in;
    if (player > 1) player = 0;
    if ((unsigned)read >= TEKKEN3_READS) read = TEKKEN3_READ_PLACE;
    derive(player, read, &players[player][read], &in);
    return &players[player][read];
}

const Tekken3Player *tekken3_player(unsigned player) { return tekken3_player_read(player, TEKKEN3_READ_PLACE); }

