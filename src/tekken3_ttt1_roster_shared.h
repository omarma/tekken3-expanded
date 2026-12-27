/* Internal to the TTT1 roster's files (tekken3_ttt1_roster.c, _catalog.c,
 * _tiles.c, _modes.c, _fight_setup.c): no other file includes it. The
 * public interface is tekken3_ttt1_roster.h. */
#ifndef TEKKEN3_TTT1_ROSTER_SHARED_H
#define TEKKEN3_TTT1_ROSTER_SHARED_H

#include "tekken3_game.h"
#include "tekken3_context.h"
#include "tekken3_ttt1_ui_palette.h"
#include "tekken3_ttt1_roster.h"
#include "mod_plugins.h"
#include "psx_runtime.h"
#include <stdint.h>
#include <stddef.h>

/* Widest name bitmap, in halfwords: 19 is the widest stock name (YOSHIMITSU, 76px). */
enum { NAME_MAX_HALFWORDS=19 };
/* Movesets a guest may draw at random (Tetsujin, Unknown):
 * <data prefix>-donors.txt, one "<Donor> <TTT1 moveset key>" per line
 * (tools/ttt1_import.py --moveset); each donor's combat, tables, idle and
 * sound files are <Name>@<Donor>-TTT1-*. A line "switch button" makes the
 * draw happen on L1 in the fight (Unknown) instead of at each round start
 * (Tetsujin). Unknown has 23 donors. */
enum { DONOR_MAX=24 };
/* A TTT1 guest: files, interface, name and moveset key. Every guest of the
 * roster is its own character, ID 23 + its roster index, with its own
 * selector cell on the Tag page. A player's identity is a copy of the roster
 * entry under their cursor (then in their fight); the interface pack stays
 * owned by the roster. `generation` changes with a player's identity: the
 * other modules compare it with the one they loaded and reload on their own. */
typedef struct {
    char key[32],prefix[48],data_prefix[48],label[48],name[48];
    unsigned generation,catalog_index,name_halfwords,moveset;
    unsigned arena_owner;         /* Tekken 3 fighter whose arena it takes; NO_ARENA: the donor's (Jin's) */
    char hands[2];                /* grip of its two hands: F fist, O open, D follows the attacks, else the engine's own */
    char hand_rest;               /* pose asked for at rest: O open, F fist, else Jin's (a fist) */
    int third_costume;            /* <data prefix>-arcade-P3.3dm exists: Start picks it */
    int body;                     /* a native's other moveset with its own model (Jin-DR-arcade-P1.3dm) */
    /* `moves_generation` changes with the identity and with each moveset
     * drawn; `donor` is 0 for the guest's own moveset, else donor k+1. */
    unsigned moves_generation,donor_count,donor,previous_donor;
    int on_button;                /* draws on L1 in the fight, not at round start */
    char donor_prefix[DONOR_MAX][48];unsigned donor_moveset[DONOR_MAX];
    unsigned char *ui;
    uint32_t ui_size,ui_offsets[5],ui_lengths[5];
    uint16_t name_pixels[NAME_MAX_HALFWORDS*16];
    uint16_t loading_pixels[16*58];
    uint16_t *hd_tile;            /* <prefix>-tile-hd.bin, or NULL (hd_file_load) */
    uint16_t *hd_portrait;        /* <prefix>-portrait-hd.bin, or NULL */
    /* A DR character's: "locked" in the catalogue (its cell shown darkened, never chosen nor drawn).
     * Every character's: what its <data prefix>-engine.txt gives (engine_load), a TTT1 guest's from
     * the built-in table without one (legacy_guest). */
    int locked,hidden_boss;
    uint32_t tint;                /* loading screen colour, RGB; 0: the old pale tint */
    char force[4][32];
    int fist_reach;               /* the Supercharge glows' offset on the hand bone; 0: 80 */
    int ttt_stage;                /* the TTT stage it fights on whatever its arena; -1: its arena's */
    int push;                     /* radius of its elbows' body separation spheres; 0: the stock 96 */
    int bodies;                   /* percent of the body separation spheres in its fights, both fighters'; 0: the stock */
} Tekken3Guest;
/* The Tag page holds 18 cells: 8 x 2, then a ninth column of two (see
 * tag_place), so 18 guests: IDs 23..40. The DR characters have IDs of their
 * own from 41, whatever the number of guests (a design choice):
 * 23 at most, so that an ID stays under 64 (ID * 4 + costume in a byte, the
 * 64-entry tables below). One roster holds both, the guests at 0..17 and
 * the DR characters from GUEST_MAX: roster entry k. */
enum { GUEST_MAX=18, GUEST_ID=23, DR_MAX=23, DR_ID=GUEST_ID+GUEST_MAX, ROSTER_MAX=GUEST_MAX+DR_MAX };
/* The stock grid, as the game has it: seven columns by three rows, 21
 * fighters, read from its own table (0x80022768) at start. The game finds a
 * cell as y * 7 + x (compiled in), so the Tag page keeps seven columns for
 * the game and only looks like the Tag page: guest k is the game's cell k,
 * drawn and navigated where tag_place puts it. */
enum { GRID_COLS=7, STOCK_GRID_CELLS=21 };
/* Tag page layout of the cabinet selector: the first sixteen guests on
 * eight columns by two rows, in catalogue order; the guests past them (Wang,
 * Unknown) make a ninth column, one per row. Guest IDs keep the catalogue
 * order whatever the layout. */
enum { TAG_BASE=16, TAG_BASE_COLS=8 };
/* Guest k is character GUEST_ID+k, DR character j DR_ID+j. All of them share
 * model 52: its file is loaded per player. */
enum { GUEST_MODEL=52,
       /* The menu's unused fighter-texture scratch, outside the font atlas
        * at x=896..943. Native fighter loading restores this area before play. */
       ICON_X=448, ICON_Y=160, ICON_PAGE=0x87,
       /* Tag page tiles (8bpp, 32x58): texture page (384,0), eight per row
        * from y=16; one 256-colour palette each at (0,480+k). Both areas are
        * empty while the selector runs, and the fighters' loading replaces
        * them before play. */
       TILE_X=384, TILE_Y=16, TILE_PAGE=0x86, TILE_PALETTE_Y=480,
       /* Loading-screen card palettes: rows 496 and 497 are empty there
        * (x 0..255). The stock loading screen draws its background with row
        * 502 and uses row 503: a card palette there shows through it. */
       LOADING_PALETTE_Y=496 };
/* HD grid tile (F28): <prefix>-tile-hd.bin, 64 x 116 15-bit texels cut from
 * the arcade portrait at the 32 x 58 tile's framing, twice its texels each
 * way (tools/ttt1/ui_art.py, hd_tile). Optional: without it the cell keeps the
 * 32 x 58 tile; with it, above native resolution, the runtime draws the
 * cell from it (hd_tiles_put). */
enum { HD_TILE_W=64, HD_TILE_H=116, HD_PORTRAIT_W=168, HD_PORTRAIT_H=252 };
enum { ALT_FACES=2 };
static const unsigned alt_face_id[ALT_FACES]={11,8},alt_face_costume[ALT_FACES]={1,2};
enum { STOCK_PAGE, TAG_PAGE, DR_PAGE, PAGES, DR_PAGE_COLS=6, DR_PAGE_MAX=12 };
enum { GRID_BLOCK_STRIDE=172, GRID_CHOOSING=3, GRID_CONFIRMED=4, GRID_HANDICAP_SET=12 };
enum { HD_SLOTS=GUEST_MAX+ALT_FACES, HD_COLS=16, HD_CARDS=2, T3_FACE_COUNT=21 };
/* R2 / L2, either player: the next page, the one before.
 * L1 stays with the outfit gallery at the selector; in a fight it switches
 * Unknown's moveset (tekken3_guest_switch_request). */
enum { PAD_L2=0x0100, PAD_R2=0x0200, PAD_L1=0x0400, ABSENT=22 };
/* L1 pressed in a fight by a player whose guest switches on it: frames left
 * for the switch to happen, which it does once the fighter is in stance
 * (tools: tekken3_ttt1_combat_tick). The game never sees that L1. A
 * quarter of a second: an L1 pressed as a move ends is kept for the stance. */
enum { SWITCH_WINDOW=15 };
/* A player who has already confirmed keeps their choice (the character is
 * stored apart from the cell), but their frame would sit on whatever the
 * other page has in that cell. Their cursor goes to HIDDEN_CELL, drawn off
 * screen, and comes back to its cell when their page returns. */
enum { CHOOSING=1, CHOOSING_CPU=3, HIDDEN_CELL=21, OFF_SCREEN=0x200, NO_CHARACTER=0xff };
enum { OPPONENTS=0x800afb18u };

/* State and steps shared by the roster's files, each defined in the file
 * named above its group. Hidden: they stay inside the program (or the
 * Android library) and are reached as directly as when they were static,
 * without a GOT or .refptr indirection. */
#if defined(__clang__) || defined(__ELF__)
#pragma GCC visibility push(hidden)
#endif
/* tekken3_ttt1_catalog.c */
extern Tekken3Guest tekken3_roster_guests[2];
extern Tekken3Guest tekken3_roster[ROSTER_MAX];
extern unsigned tekken3_roster_count,tekken3_roster_dr_count;
extern unsigned tekken3_roster_native_id[2];
extern Tekken3Guest tekken3_roster_alt_faces[ALT_FACES];
extern unsigned tekken3_roster_switch_request[2];
extern int tekken3_roster_lift_player;
void tekken3_roster_select_guest(void);
void tekken3_roster_follow(unsigned player,unsigned id);
void tekken3_roster_follow_costume(unsigned player,unsigned costume);
void tekken3_roster_reset_button_donor(unsigned player);
unsigned tekken3_roster_draw(unsigned count);
void tekken3_roster_alt_faces_load(void);
void tekken3_roster_cpu_switch_tick(void);
const char *tekken3_roster_fighter_name(unsigned id);
/* tekken3_ttt1_tiles.c */
extern int tekken3_roster_tiles_active;
extern unsigned tekken3_roster_tiles_frame;
extern int tekken3_roster_faces_held;
extern int tekken3_roster_icon_palettes_saved;
void tekken3_roster_tiles_upload(void);
void tekken3_roster_tiles_release(void);
void tekken3_roster_grey_rows_release(void);
void tekken3_roster_places_show(void);
void tekken3_roster_hd_card_put(unsigned p,const Tekken3Guest *g,uint32_t uv);
void tekken3_roster_hd_portraits_tick(void);
void tekken3_roster_face_lend(unsigned slot,const Tekken3Guest *g);
void tekken3_roster_icon_palettes_move(int save);
void tekken3_roster_results_history_patch(void);
void tekken3_roster_loading_card_palette(unsigned p);
void tekken3_roster_portrait_reload(unsigned player);
void tekken3_roster_portraits_tick(unsigned state);
/* tekken3_ttt1_modes.c */
const Tekken3Guest *tekken3_roster_survival_face(unsigned id);
void tekken3_roster_survival_tick(unsigned state);
void tekken3_roster_time_attack_beaten(unsigned state);
void tekken3_roster_survival_guests_beaten(unsigned state);
void tekken3_roster_force_bosses_beaten(unsigned state);
void tekken3_roster_opponents_tick(unsigned state);
void tekken3_roster_team_tick(unsigned state);
/* tekken3_ttt1_fight_setup.c */
extern int tekken3_roster_demo_taken;
extern int tekken3_roster_arena_pending;
extern unsigned tekken3_roster_arena_value,tekken3_roster_music_value;
void tekken3_roster_effect_headers(void);
void tekken3_roster_embu_effect_headers(unsigned state);
void tekken3_roster_arena_tick(unsigned state);
/* tekken3_ttt1_roster.c */
extern uint32_t tekken3_roster_team_table;
extern Ttt1UiPalette tekken3_roster_loading_palette[2];
extern int tekken3_roster_loading_card_drawn[2];
extern uint32_t tekken3_roster_stock_icon_uv,tekken3_roster_stock_icon_page;
extern int tekken3_roster_initialized;
extern int tekken3_roster_grid_page;
int tekken3_roster_page_on_screen(void);
#if defined(__clang__) || defined(__ELF__)
#pragma GCC visibility pop
#endif

/* Roster entry k's character ID, and whether it holds a character. */
static inline unsigned entry_id(unsigned k){return k<GUEST_MAX?GUEST_ID+k:DR_ID+k-GUEST_MAX;}
static inline int entry_used(unsigned k){return k<GUEST_MAX?k<tekken3_roster_count:k-GUEST_MAX<tekken3_roster_dr_count;}
/* A character that can be chosen and drawn: not a locked DR character. */
static inline int entry_playable(unsigned k){return entry_used(k) && !tekken3_roster[k].locked;}
/* The icon word of player p's loading card: u | v << 8 | palette << 16, texture page ICON_PAGE. */
static inline uint32_t card_uv(unsigned p){return ((uint32_t)((LOADING_PALETTE_Y+p)<<6)<<16)|(ICON_Y<<8)|(p*32);}
static inline void copy_host(uint32_t dst,const unsigned char *src,unsigned n) {
    for(unsigned i=0;i<n;i++)psx_mod_write_byte(dst+i,src[i]);
}
static inline void patch(uint32_t address,uint32_t expected,uint32_t replacement) {
    uint32_t actual=psx_mod_read_word(address);
    if(actual==expected)psx_mod_write_code_word(address,replacement);
}
/* The face for character `id` in `costume` (0 punch, 1 kick, 2 Start), or NULL. */
static inline const Tekken3Guest *alt_face(unsigned id,unsigned costume) {
    for(unsigned i=0;i<ALT_FACES;i++)
        if(tekken3_roster_alt_faces[i].ui && id==alt_face_id[i] && costume==alt_face_costume[i])return &tekken3_roster_alt_faces[i];
    return NULL;
}
static inline int alt_face_character(unsigned id){return id==alt_face_id[0] || id==alt_face_id[1];}
static inline int survival_end(unsigned state) {
    return state==TEKKEN3_SCREEN_SURVIVAL_RESULTS && tekken3_mode()==TEKKEN3_MODE_SURVIVAL;
}
static inline unsigned dr_shown(void){return tekken3_roster_dr_count<DR_PAGE_MAX?tekken3_roster_dr_count:DR_PAGE_MAX;}
/* Whether roster entry k is a cell of page `on`. */
static inline int entry_on_page(int on,unsigned k) {
    return on==TAG_PAGE?k<tekken3_roster_count:on==DR_PAGE && k>=GUEST_MAX && k-GUEST_MAX<dr_shown();
}
/* Time Attack's end: TIME ATTACK CLEAR and YOUR TIME (state 13), then the
 * name entry (16). Their icons of the player and of the fighters beaten are
 * the stock sheet's, by ID: a guest's comes from its Tag page tile, put up
 * at the first such icon (as on Team Battle's loading screen) and kept
 * until the end. */
static inline int time_attack_end(unsigned state) {
    return (state==13 || state==TEKKEN3_SCREEN_NAME_ENTRY) && tekken3_mode()==TEKKEN3_MODE_TIME_ATTACK;
}
/* Team Battle's FIGHT screen (FIGHT 1, 2...: the teams lined up): a few
 * frames of state 11, then state 8 before the fight's own phases (phase 3
 * there, 6 and on once the fighters show). */
static inline int team_screen(unsigned state) {
    return tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE &&
        (state==TEKKEN3_SCREEN_LOADING || (state==TEKKEN3_SCREEN_FIGHT && tekken3_phase()<TEKKEN3_FIGHT_PHASE_READY));
}
/* T3's KO replay (0x80031D0C) does not play the fight again: it writes back
 * each frame's record and clips (+0x54, +0x187C, +0x1880), recorded over the
 * last 300 frames, and those name her packs in guest memory. A switch while
 * it played (the fight's state and phase are still 8) loaded a pack over the
 * area the first replayed frames name: she changed style in the replay
 * (B137, GH#187). No switch while it plays (tekken3_context.h: replay states
 * 1 to 6), from the CPU or L1. */
static inline int replay_playing(void){return tekken3_context()->replay;}
/* The round is decided (B147, GH#198; tekken3_context.h): the K.O. fall and
 * the replay that follows play her moves of the round: a switch there sent
 * the fallen opponent into the new pack, then into the replay. No switch from
 * then on, a design choice (TTT1 takes no Tag after a K.O. either). */
static inline int round_decided(void){return tekken3_context()->round_decided;}
static inline int results_overlay_stock(void) {
    return psx_mod_read_word(0x800ee368)==0x24060058 && psx_mod_read_word(0x800ee374)==0x24120058 &&
        psx_mod_read_word(0x800f0e50)==0x28820016 && psx_mod_read_word(0x800f0e1c)==0x3c02800c &&
        psx_mod_read_word(0x800f0e20)==0x24429158;
}
/* The loading screen's card of player p: their guest's, or Panda's or
 * Tiger's for the costume they fight in; NULL for any other fighter. */
static inline const Tekken3Guest *card_face(unsigned p) {
    unsigned id=psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2);
    if(tekken3_guest_character(id)>=0)return &tekken3_roster_guests[p];
    return alt_face(id,psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+p*2));
}
static inline int hidden_boss(unsigned k){return tekken3_roster[k].hidden_boss;}

#endif
