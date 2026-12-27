/* Where the game is: the scene, the mode, the round, and who drives each
 * side, read from the game's memory at each call (tekken3_context.h). */
#include "tekken3_context.h"
#include "tekken3_game.h"
#include "mod_plugins.h"
#include "tekken3_state.h"

/* The actor's driving flags: +0xC5 set by the fight's loader (the game's
 * code at 0x8002A1DC, fight phase 3) for a side the CPU drives, kept until
 * the next fight's loader (a Continue's countdown, Ogre's cutscene, True
 * Ogre and Tekken Force's bosses change the fighter, not this flag); +0xCA
 * set when a pad drives it, copied from +0xC5 at each move but in Practice,
 * whose dummy sets both (the pad, its script, or the CPU). TEKKEN3_HUMAN says
 * something else: that pad has a game going (the attract leaves player 2's
 * at 1, the Continue's countdown drops the loser's in the fight, a
 * challenger raises one while the CPU still drives the actor). */
enum { ACTOR_CPU_DRIVEN = 0xC5, ACTOR_PAD_DRIVEN = 0xCA };
/* The replay: 1 to 6 while the round's end is played again (2 set up, 3
 * started, 1 played, 4 ending, 6 run ahead, 5 over); 0 none, 7 recording, 8
 * turned off (the game's code at 0x80031D0C and 0x80032594). */
enum { REPLAY_FIRST = 1, REPLAY_LAST = 6 };
/* round_end_flags, set each frame from the two lives and the clock (the
 * game's code at 0x8003E474): time out (1), K.O. (2), double K.O. (4),
 * perfect (8), great (0x10); 0x20 alone is equal lives. */
enum { ROUND_END_FLAGS = 0x800ADE78u };
enum { ROUND_DECIDED = 0x1F };

static Tekken3Context context;
static uint8_t continuing, reloading;
static uint16_t was_human[2];

static Tekken3Scene scene_of(uint32_t screen, uint16_t phase) {
    switch (screen) {
    case TEKKEN3_SCREEN_SELECTOR: case TEKKEN3_SCREEN_VS_GRID: return TEKKEN3_SCENE_SELECTOR;
    case TEKKEN3_SCREEN_LOADING: return TEKKEN3_SCENE_LOADING;
    case TEKKEN3_SCREEN_FIGHT:
        return phase == TEKKEN3_FIGHT_PHASE_OGRE_SCENE || phase == TEKKEN3_FIGHT_PHASE_OGRE_SCENE_END
            ? TEKKEN3_SCENE_OGRE : TEKKEN3_SCENE_FIGHT;
    case TEKKEN3_SCREEN_EMBU: return TEKKEN3_SCENE_EMBU;
    case TEKKEN3_SCREEN_RESULTS: case TEKKEN3_SCREEN_SURVIVAL_RESULTS:
    case TEKKEN3_SCREEN_NAME_ENTRY: case TEKKEN3_SCREEN_RANKING: return TEKKEN3_SCENE_RESULTS;
    default: return TEKKEN3_SCENE_NONE;
    }
}

static Tekken3Selector selector_of(uint32_t screen, uint16_t phase) {
    if (screen == TEKKEN3_SCREEN_VS_GRID) return TEKKEN3_SELECTOR_GRID;
    if (screen == TEKKEN3_SCREEN_SELECTOR && phase <= 1 &&
        psx_mod_read_word(TEKKEN3_SELECTOR_OVERLAY) == TEKKEN3_SELECTOR_OVERLAY_CODE)
        return TEKKEN3_SELECTOR_PORTRAITS;
    return TEKKEN3_SELECTOR_NONE;
}

/* The attract's demo fight, its loading screen included (its natives draw
 * their moves there): the demo's mode on screen 8 or 11. The same mode also
 * covers the Embu, the screens around them and a Time Attack's ranking,
 * which are not the demo. A cinematic of the mod's engine loads in that
 * mode too: the TTT1 block, which builds that engine, leaves it out. */
const Tekken3Context *tekken3_context(void) {
    uint32_t replay = psx_mod_read_word(TEKKEN3_REPLAY_STATE);
    context.screen = tekken3_screen();
    context.phase = tekken3_phase();
    context.mode = tekken3_mode();
    context.scene = scene_of(context.screen, context.phase);
    context.demo = context.mode == TEKKEN3_MODE_DEMO &&
                   (context.screen == TEKKEN3_SCREEN_FIGHT || context.screen == TEKKEN3_SCREEN_LOADING);
    context.replay = replay >= REPLAY_FIRST && replay <= REPLAY_LAST;
    context.continuing = continuing;
    context.round_decided = (psx_mod_read_half(ROUND_END_FLAGS) & ROUND_DECIDED) != 0;
    context.selector = (uint8_t)selector_of(context.screen, context.phase);
    return &context;
}

unsigned tekken3_side_flags(unsigned player) {
    if (player > 1) return 0;
    return tekken3_actor_byte(player, ACTOR_CPU_DRIVEN) | (unsigned)tekken3_actor_byte(player, ACTOR_PAD_DRIVEN) << 8;
}

/* Past the loading phase the actor is the fight's, whatever the choice says
 * (Tekken Force's enemies and bosses, Ogre's cutscene, True Ogre, a team's
 * next member). In the loading phase it is written once it names the
 * choice's fighter in the choice's costume; until then it is zeroed, or
 * still the previous fight's. */
int tekken3_actor_ready(unsigned player) {
    uint16_t phase;
    if (player > 1 || tekken3_screen() != TEKKEN3_SCREEN_FIGHT) return 0;
    phase = tekken3_phase();
    if (phase != TEKKEN3_FIGHT_PHASE_LOAD) return phase > TEKKEN3_FIGHT_PHASE_LOAD;
    return tekken3_actor_half(player, TEKKEN3_ACTOR_ID) == psx_mod_read_half(TEKKEN3_FIGHTER_IDS + player * 2) &&
           (tekken3_actor_half(player, TEKKEN3_ACTOR_COSTUME) & 3) ==
               (psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES + player * 2) & 3);
}

/* The attract's demo fight and the Embu are shown, driven by nobody. In a
 * fight, the actor says it: the Continue's countdown leaves the player's
 * side the player's, a challenger's side stays the CPU's until the next
 * selector, Tekken Force started on pad 2 has the player in actor 0. In
 * Practice the player's side has a game going, the dummy is the pad's when
 * the pad drives it (+0xCA), the dummy otherwise. Before the actor (the
 * selectors, the loading screen, the fight's first phases), the side whose
 * pad has a game going is the human's. */
Tekken3Side tekken3_side(unsigned player) {
    uint32_t screen = tekken3_screen(), mode = tekken3_mode();
    if (player > 1) return TEKKEN3_SIDE_NONE;
    if (screen == TEKKEN3_SCREEN_EMBU) return TEKKEN3_SIDE_SHOWN;
    if (mode == TEKKEN3_MODE_DEMO && (screen == TEKKEN3_SCREEN_FIGHT || screen == TEKKEN3_SCREEN_LOADING))
        return TEKKEN3_SIDE_SHOWN;
    if (screen != TEKKEN3_SCREEN_FIGHT && screen != TEKKEN3_SCREEN_LOADING && screen != TEKKEN3_SCREEN_SELECTOR &&
        screen != TEKKEN3_SCREEN_VS_GRID) return TEKKEN3_SIDE_NONE;
    int pad_game = psx_mod_read_half(TEKKEN3_HUMAN + player * 2) != 0;
    if (!tekken3_actor_ready(player)) {
        if (pad_game) return TEKKEN3_SIDE_HUMAN;
        return mode == TEKKEN3_MODE_PRACTICE ? TEKKEN3_SIDE_DUMMY : TEKKEN3_SIDE_CPU;
    }
    if (mode == TEKKEN3_MODE_PRACTICE)
        return pad_game || tekken3_actor_byte(player, ACTOR_PAD_DRIVEN) ? TEKKEN3_SIDE_HUMAN : TEKKEN3_SIDE_DUMMY;
    return tekken3_actor_byte(player, ACTOR_CPU_DRIVEN) ? TEKKEN3_SIDE_CPU : TEKKEN3_SIDE_HUMAN;
}

/* The Continue: a side's human flag drops during the fight (its countdown,
 * fight phases 9 to 12), and the same fight loads again, straight or through
 * screen 1 and the selector. It lasts until that fight's actors load (fight
 * phase 3 after the loading screen): the fight's set-up before the loading
 * screen and the loading screen itself see it. Any other screen ends it. */
void tekken3_context_tick(void) {
    uint32_t screen = tekken3_screen();
    if (screen != TEKKEN3_SCREEN_FIGHT && screen != TEKKEN3_SCREEN_LOADING && screen != TEKKEN3_SCREEN_SELECTOR && screen != 1) {
        continuing = reloading = 0; was_human[0] = was_human[1] = 0;
    }
    if (screen == TEKKEN3_SCREEN_LOADING && continuing) reloading = 1;
    if (screen == TEKKEN3_SCREEN_FIGHT) {
        if (reloading && tekken3_phase() >= TEKKEN3_FIGHT_PHASE_LOAD) continuing = reloading = 0;
        for (unsigned p = 0; p < 2; p++) {
            uint16_t human = psx_mod_read_half(TEKKEN3_HUMAN + p * 2);
            if (was_human[p] && !human) { continuing = 1; reloading = 0; }
            was_human[p] = human;
        }
    }
}
/* What this module keeps in save states (tekken3_state.h). */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(context,continuing); TEKKEN3_KEEP(context,reloading); TEKKEN3_KEEP(context,was_human);
}
