/* Source-derived solo combat adapter. See combat-report.json for coverage. */
#include "tekken3_dr_engine.h"
#include "tekken3_dr_content.h"
#include "tekken3_game.h"
#include "tekken3_context.h"
#include "tekken3_bytes.h"
#include "tekken3_t3_roster.h"
#include "psx_runtime.h"
#include "mod_plugins.h"
#include "tekken3_ttt1_pack.h"
#include "tekken3_ttt1_assets.h"
#include "savestate.h"
#include "tekken3_fight_camera.h"
#include "gpu_render.h"
#include "gpu.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_hit_effects.h"
#include "tekken3_ttt1_cpu.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_ttt1_roster.h"
#include "tekken3_jin_omen.h"
#include "tekken3_cine.h"
#include "tekken3_native_moves.h"
#include "tekken3_dr_reactions.h"
#include "tekken3_arcade_stages.h"
#include "tekken3_ttt1_ps2_laser.h"
#include "tekken3_player.h"
#define LOG_MODULE "TTT1 combat"
#include "tekken3_log.h"
#if defined(PSX_DEBUG_SERVER_LITE) || !defined(PSX_NO_DEBUG_TOOLS)
#include "host_osd.h"
#endif
#include "tekken3_state.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

/* A player on TTT1 moves (tekken3_ttt1_moves): a guest (mode 2) or a native
 * fighter on its TTT1 moveset (mode 4, its own model and native key). */
extern void __real_func_8002D178(CPUState *cpu);
extern void __real_func_80038B4C(CPUState *cpu);
extern void __real_func_800389C0(CPUState *cpu);
extern void __real_func_8002CC28(CPUState *cpu);
extern void __real_func_8002EE94(CPUState *cpu);
extern void __real_func_8002CD7C(CPUState *cpu);
extern void __real_func_80059890(CPUState *cpu);
extern void __real_func_80056764(CPUState *cpu);
extern void __real_func_8002C580(CPUState *cpu);
static unsigned char cpu_decided[2];
extern void __real_func_8006A3BC(CPUState *cpu);
extern void __real_func_8002D264(CPUState *cpu);
extern void __real_func_8002E8D0(CPUState *cpu);
extern void __real_func_8002D8B4(CPUState *cpu);
extern void __real_func_8002E0BC(CPUState *cpu);
extern void __real_func_8002A914(CPUState *cpu);
extern void __real_func_8002D07C(CPUState *cpu);
extern void func_8002CA84(CPUState *cpu);
/* Each player's guest has its own slot: player 1's guest is slot 0, player
 * 2's slot 1, so the two can be different characters. Guest move IDs are
 * 8192+i for slot 0 and 8192+4096+i for slot 1: a move that animates the
 * other fighter (a throw's victim) still names its own graph. The reaction,
 * pushback and counter tables of both guests are merged into the one set the
 * engine reads (install_tables). */
enum { RECORDS_MAX=2048 };
/* T3's fire breath: True Ogre's ID, the effect limb of his breaths (records
 * 311, 366, 3962 of his own moves). T3's mist: effect limb 25, Nina's Evil
 * Mist and Yoshimitsu's Poison Breath on their own moves, the same as TTT1's
 * virtual limb 25 (0x8006F0F4 -> 0x8006ECA4: a cloud of effect objects from
 * the head, whose capsules hit). */
enum { EFFECT_FIRE_LIMB=24, EFFECT_MIST_LIMB=25 };
/* TTT1 numbers the points of Yoshimitsu's sword 22 (tip) and 23 (middle of
 * the blade); his T3 model has them as bones 18 and 19, which his own win
 * poses light on. Timed properties 6..10 (0x800458C8) light an effect at the
 * world position of the bone in their argument: on the native, the slots of
 * bones 20..23 stay at (0, 0, 0), the arena's centre (B48, GH#73). */
enum { TTT1_SWORD_TIP=22, TTT1_SWORD_MID=23, T3_SWORD_TIP=18, T3_SWORD_MID=19 };
/* A native skeleton on Yoshimitsu's TTT1 moves: Yoshimitsu's, or Mokujin's
 * when he drew them (F43: moves key 4, his stick where the sword is). */
static int native_yoshimitsu_moves(unsigned s) {
    if(s>1)return 0;
    const Tekken3Player *pl=tekken3_player(s);
    return pl->kept_native==TEKKEN3_T3_YOSHIMITSU ||
           (pl->kept_native==TEKKEN3_T3_MOKUJIN && pl->game_key==TEKKEN3_T3_YOSHIMITSU);
}
static void native_effect_bones(unsigned s,unsigned char *prop) {
    if(!native_yoshimitsu_moves(s))return;
    unsigned kind=prop[3],bone=prop[2];
    if(kind<6 || kind>10)return;
    if(bone==TTT1_SWORD_TIP)prop[2]=T3_SWORD_TIP;
    else if(bone==TTT1_SWORD_MID)prop[2]=T3_SWORD_MID;
}
enum { SLOT_BASE=8192, SLOT_STRIDE=4096, ALIAS_ENTRIES=SLOT_BASE+2*SLOT_STRIDE,
       NATIVE_ROWS=633, NATIVE_PUSH=0xce8-0x75c, NATIVE_COUNTERS=(0x7c10-0x77dc)/4 };
typedef struct {uint16_t source,native;unsigned count;uint32_t clips[128];} ContactGroup;
typedef struct {
    unsigned generation;int attempted,loaded;
    unsigned char *data;uint32_t guest,size,count,records,neutral;
    char file[96];            /* the pack's file, in the asset root: `data` is read from it, then changed in places */
    /* Bytes at guest: header, records, then each record's clip header and
     * cancel list (load_combat). */
    uint32_t guest_size;
    /* Records of one pack: Unknown's King moveset has 1238 (Lei 1082,
     * Xiaoyu 1133); guest move IDs leave SLOT_STRIDE per slot. */
    uint32_t clip_addresses[RECORDS_MAX],clip_offsets[RECORDS_MAX];
    uint32_t patterns[1024];unsigned pattern_count;
    uint16_t native_aliases[4023];uint32_t source_aliases[5515];
    /* Guest record -> the first engine alias it stands for, plus one (0: a
     * move of the guest's own, such as a unique throw victim clip). */
    uint16_t recovery[SLOT_STRIDE];
    ContactGroup groups[64];unsigned group_count;
    struct {unsigned record,mask,alternate,normal;} dynamic_hits[64];unsigned dynamic_count;
    /* Fragment DYNC: cancel rules conditioned on the OPPONENT, written by
     * tools/ttt1/moves.py as (record u16, rule index u16, opponent u32). The
     * fragment is optional, emitted only when non-empty. Only rows flagged
     * OPPONENT_APPLIED are applied (opponent_rule_holds); the others keep
     * their rule for everyone. */
    struct {unsigned record,rule,opponent;} opponent_cancels[64];unsigned opponent_cancel_count;
    /* Fragment DEFR (optional): records the defender plays from this pack as
     * its own moves, the Jacks' haywire after a laser (SELF_MOVESET). */
    uint16_t defender_records[64];unsigned defender_count;
    /* The pack's tables, native parts included: nr rows of 42 bytes, np
     * pushback bytes, nc counters; and its event scripts (EVNT). */
    unsigned char *tables;unsigned nr,np,nc,table_bytes;
    /* Records the pack's own reaction rows put a hit fighter on (B73). */
    unsigned char reaction_records[SLOT_STRIDE];
    unsigned char *events;unsigned event_bytes;
    /* Its strong-hit effect: 32 x 32, and the same effect in 64 x 64 (TTT
     * Hitspark): <Name>-TTT1-hiteffect64.hfx. */
    Tekken3GuestHitEffect effect;
    /* Optional fragments of a pack assembled from Dark Resurrection's graph. A pack
     * without them plays as it always did.
     * DRV2: bit 1, the pack's reactions end on its own base (no turn to the opponent as the victim leaves one);
     *       bit 2, a hit in the air ends what is left of the launcher's push (tekken3_dr_left_push).
     * AIRC: per attack record, what a victim hit in the air gets (DR's hit entry for a victim in the
     *       air): its reaction (a record of the pack, 0xFFFF: the engine's own), the arc's vertical
     *       speed (positive is down, 0: the engine's formula) and the push curve (0xFFFF: none).
     * ATTR: a record's attributes from a frame on (DR changes them during a move: a get-up that is
     *       crouching, then standing).
     * TIMR: a record that sets a fighter's timer at a frame (DR's third variable: a count of frames that
     *       runs down, read by condition 89): the one playing the record, or the other fighter.
     * CNDL: the lists condition 90 names, as halves: a list is its number of groups, then each group its
     *       number of tests and the tests, (condition, parameter).
     * PUSH: a record from a frame on which the two bodies of a held pair push each other again (DR drops
     *       the pair's mark there while the throw goes on).
     * BLND: the length of the blend from the previous pose into a record, in frames, where DR gives the move
     *       one of its own (__wrap_func_8003C8F0).
     * TURN: a record during which the fighter turns to the opponent, up to a frame of it: each frame, a
     *       share of the angle left (record, last frame, divisor).
     * OPMV: a parry that puts the attacker in a move (__wrap_func_8002D8B4): the record played, the one the
     *       parry leads to, the limb the attack strikes with, the attacker's record. */
    unsigned v2;
    uint16_t condition_lists[1024],condition_list_at[64];unsigned condition_list_count;
    struct {uint16_t record,frame;} pair_pushes[512];unsigned pair_push_count;
    struct {uint16_t record,frames;} blends[64];unsigned blend_count;
    struct {uint16_t from,to,limb,attacker;} parried[64];unsigned parried_count;
    /* A DR pack's balance layer (<Name>-DR-balance.txt beside it): -1 without one, else the DR BALANCE
     * setting it was loaded with (1: the file applied, 0: Dark Resurrection's numbers). */
    int balance;
    /* Its in-air cards rewritten (aircard lines), applied once the tables are read: record, speed, reaction. */
    struct {uint16_t record;int16_t speed;int reaction;} balance_air[64];unsigned balance_air_count;
    struct {uint16_t attack,reaction;int16_t speed;uint16_t curve;} air_cards[256];unsigned air_card_count;
    struct {uint16_t record,frame;uint32_t attributes;} attribute_changes[512];unsigned attribute_change_count;
    struct {uint16_t record,frame,value,other;} timer_sets[32];unsigned timer_set_count;
    struct {uint16_t record,until,divisor;} turnings[64];unsigned turning_count;
} GuestCombat;
static GuestCombat slots[2];
/* The pack a switch in the fight (Unknown) left: its guest memory is intact
 * in the player's other area until the next switch, and the fighter still
 * plays its stance, whose clips the engine keeps asking for (pose).
 * switching: SWITCH_TO retires the current pack into the other area;
 * SWITCH_UNDO (the new pack failed to load) drops the failed one and keeps
 * the retired pack the fighter still plays. */
enum { SWITCH_NONE, SWITCH_TO, SWITCH_UNDO };
static GuestCombat retired[2];static int switching[2];
/* The opponent stays on the pack she left (B147, GH#198): hit before the
 * switch, it still plays that pack's reactions - a juggle, a long stun, a
 * K.O. fall - whose records and links name the old pack. retired_records:
 * where ready() had put that pack's records (still in the other area). */
static uint32_t retired_records[2];
static void free_combat(GuestCombat *c) {
    free(c->data);free(c->tables);free(c->events);free(c->effect.hit_effect);free(c->effect.hfx.data);
    memset(c,0,sizeof *c);
    for(unsigned s=0;s<2;s++)if(c==&retired[s])retired_records[s]=0;
}
/* Unknown's hand bone that holds her blade (limb_position). */
enum { BLADE_BONE=10, LEFT_FOOT=17 };
typedef struct {
    uint32_t native_base,native_common,alias_table,original_alias,header,records,source,hit_bones;
    unsigned char *lasers;     /* beam type per record, 0 when not a laser */
    uint32_t *blades;          /* limbs of a record hitting with Unknown's blade, else 0 */
    /* True Ogre's breath on Gon (gon_breath_rule): the scratch copy of the
     * breath record, and the breath's list with T3's rule first. */
    uint32_t gon_breath,gon_rules;unsigned gon_rule_room;
    /* What the records were built for: the slot's identity, its offsets in
     * the merged tables, the other player's guest records, and the engine's
     * last link of the two alias tables (__wrap_func_8002D07C). */
    unsigned generation,rx_shift,counter_shift,other_generation,links;uint32_t other_records;
} PlayerCombat;
static PlayerCombat players[2];
/* How many times the engine has finished linking the two alias tables. */
static unsigned alias_links;
/* Where the rows and counters of slot s start in the merged tables, beyond the
 * native ones: slot 1 follows slot 0's. */
static unsigned rx_shift[2],push_shift[2],counter_shift[2];
static uint32_t push_table=0x8001075c;           /* T3_PUSH */
uint32_t tekken3_ttt1_push_base(void) {return push_table;}
unsigned tekken3_ttt1_push_shift(unsigned s) {return s<2?push_shift[s]:0;}
static unsigned slot_base(unsigned s) {return SLOT_BASE+s*SLOT_STRIDE;}
/* The player whose guest record this is, or -1. */
static int record_owner(uint32_t record) {
    for(unsigned p=0;p<2;p++)if(slots[p].loaded && players[p].records && record>=players[p].records &&
       record<players[p].records+slots[p].count*56 && (record-players[p].records)%56==0)return (int)p;
    return -1;
}
/* A record of the pack player s left at a switch (B147), whose area the
 * next switch only reuses. */
static int retired_record(unsigned s,uint32_t record) {
    uint32_t base=retired_records[s];
    return s<2 && base && retired[s].loaded && record>=base && record<base+retired[s].count*56 && (record-base)%56==0;
}
/* The merged reaction tables, two copies used in turn (install_tables): a
 * fighter keeps pointers into the copy it was hit with (hit_entry +0x1A8,
 * push_curve +0x110), which a switch's rebuild must not overwrite. */
static uint32_t merged_buf[2],merged_events;static unsigned merged_side;
/* The fighter `actor` still plays the pack player s left: its move, the
 * move it shows or the one it has queued is one of its records. */
static int on_retired(unsigned s,uint32_t actor) {
    if(s>1 || !retired_records[s])return 0;
    for(unsigned k=0;k<3;k++)if(retired_record(s,psx_mod_read_word(actor+(k==0?0x54:k==1?0x4c:0x1a4))))return 1;
    return 0;
}
static int source_record(uint32_t record) {
    return record_owner(record)>=0 || retired_record(0,record) || retired_record(1,record);
}
/* For the face of a native on its Tekken 3 moves (src/tekken3_ttt1_mod.c, native_face_tick): a
 * record of either player's pack. A fighter hit by a player on a pack plays that pack's reaction
 * records, which lie in the mod's memory, not in the game's. */
int tekken3_ttt1_pack_record(uint32_t record) {return source_record(record);}
/* For the DR cameras (src/tekken3_dr_camera.c): player p's record as an
 * index of its own pack, -1 when it is not one. */
int tekken3_ttt1_record_index(unsigned p,uint32_t record) {
    if(p>1 || !tekken3_ttt1_moves(p) || record_owner(record)!=(int)p)return -1;
    return (int)((record-players[p].records)/56);
}
/* The record a pack move ID names (8192 + 4096 slot + index, a reaction row's cell), 0 for any other: what
 * fighter_set_move gives a pair's victim (__wrap_func_8002D178), for a pair the DR cameras start. */
uint32_t tekken3_ttt1_pack_move_record(unsigned id) {
    if(id<SLOT_BASE || id>=SLOT_BASE+2*SLOT_STRIDE)return 0;
    unsigned s=(id-SLOT_BASE)/SLOT_STRIDE,index=(id-SLOT_BASE)%SLOT_STRIDE;
    if(!tekken3_ttt1_moves(s) || !slots[s].loaded || index>=slots[s].count)return 0;
    return players[s].records+index*56;
}
/* What a pack assembled from Dark Resurrection's graph adds (GuestCombat): its marker, the card of
 * player p's current record for a victim hit in the air (1 when it has one), and the attributes its
 * current record takes from its current frame on (1 when a change is due at or before that frame;
 * the latest one). The marker: tekken3_ttt1_pack_v2 (tekken3_player.h). */
int tekken3_ttt1_air_card(unsigned p,int *reaction,int *speed,int *curve) {
    if(p>1 || !tekken3_ttt1_moves(p) || !slots[p].air_card_count)return 0;
    int record=tekken3_ttt1_record_index(p,tekken3_actor_word(p,TEKKEN3_ACTOR_MOVE));
    for(unsigned i=0;record>=0 && i<slots[p].air_card_count;i++)if(slots[p].air_cards[i].attack==(unsigned)record) {
        *reaction=slots[p].air_cards[i].reaction==0xffff?-1:slots[p].air_cards[i].reaction;
        *speed=slots[p].air_cards[i].speed;
        *curve=slots[p].air_cards[i].curve==0xffff?-1:slots[p].air_cards[i].curve;
        return 1;
    }
    return 0;
}
/* Player p's pack asks that a hit in the air end the launcher's push (DRV2's bit 2). */
int tekken3_ttt1_air_hit_ends_push(unsigned p) { return p<2 && tekken3_ttt1_moves(p) && (slots[p].v2&2)!=0; }
int tekken3_ttt1_attribute_change(unsigned p,uint32_t *attributes,unsigned *from) {
    if(p>1 || !tekken3_ttt1_moves(p) || !slots[p].attribute_change_count)return 0;
    uint32_t actor=tekken3_actor(p);
    int record=tekken3_ttt1_record_index(p,psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE)),frame=(int16_t)psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME),found=0;
    /* Asked between two frames of the game: the change of frame n is due once frame n - 1 is played, for
     * the engine to play frame n with it. */
    for(unsigned i=0;record>=0 && i<slots[p].attribute_change_count;i++)
        if(slots[p].attribute_changes[i].record==(unsigned)record && slots[p].attribute_changes[i].frame<=frame+1 &&
           (!found || slots[p].attribute_changes[i].frame>=*from)) {
            *attributes=slots[p].attribute_changes[i].attributes;*from=slots[p].attribute_changes[i].frame;found=1;
        }
    return found;
}
/* TURN. DR has a turning mode Tekken 3 lacks: each frame, the fighter turns by a share of the angle left to the
 * opponent, from where his hips are (King's charge, a 40th: 26 degrees over the gesture against a still
 * opponent). His path turns with him from there on: his root is anchored again, as the engine does in its own
 * modes that turn a fighter on the way. Not in a replay, which plays the turns it recorded. */
enum { ACTOR_FACING=0x0e, ACTOR_ANGLE_TO_OPPONENT=0x2a, ACTOR_FACING_SHOWN=0x2c, ACTOR_REANCHOR=0xbe, REPLAY_ACTIVE=0x800a04cdu };
static void turn_to_opponent(uint32_t actor,int divisor) {
    int gap=(int16_t)(psx_mod_read_half(actor+ACTOR_ANGLE_TO_OPPONENT)-psx_mod_read_half(actor+ACTOR_FACING)),turn=gap/divisor;
    if(!turn || psx_mod_read_byte(REPLAY_ACTIVE))return;
    uint16_t facing=(uint16_t)(psx_mod_read_half(actor+ACTOR_FACING)+turn);
    psx_mod_write_half(actor+ACTOR_FACING,facing);psx_mod_write_half(actor+ACTOR_FACING_SHOWN,facing);
    psx_mod_write_byte(actor+ACTOR_REANCHOR,1);
}
static int16_t fighter_timer[2];
/* One game frame of the fighters' turns (TURN, above) and timers (TIMR): each timer runs down by one, then a record that reaches the
 * frame of one of its rows sets the timer of the fighter playing it, or of the other one (a reaction of the
 * pack played by its victim). The timers are the fight's: none outside a fight, none kept from a round
 * to the next. A game frame is one step of the engine's counter (0x800AFA4C), which a pause holds. */
void tekken3_ttt1_timer_step(unsigned state) {
    static uint32_t seen_frame,seen_round,last_record[2];
    TEKKEN3_KEEP_HERE("combat.timer_step.last_record",last_record);
    TEKKEN3_KEEP_HERE("combat.timer_step.seen_frame",seen_frame);
    TEKKEN3_KEEP_HERE("combat.timer_step.seen_round",seen_round);
    static int last_frame[2];
    TEKKEN3_KEEP_HERE("combat.timer_step.last_frame",last_frame);
    uint32_t now=psx_mod_read_word(0x800afa4c),round=psx_mod_read_word(TEKKEN3_ROUND_NO);
    if(state!=TEKKEN3_SCREEN_FIGHT || round!=seen_round) {
        seen_round=round;seen_frame=now;
        for(unsigned p=0;p<2;p++){fighter_timer[p]=0;last_record[p]=0;}
        return;
    }
    if(now==seen_frame)return;
    seen_frame=now;
    for(unsigned p=0;p<2;p++)if(fighter_timer[p]>0)fighter_timer[p]--;
    for(unsigned p=0;p<2;p++) {
        uint32_t actor=tekken3_actor(p),record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);
        int frame=(int16_t)psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME),owner=record_owner(record);
        /* a record entered, or started again: only the rows from the frame it is entered at */
        if(record!=last_record[p] || frame<last_frame[p]){last_record[p]=record;last_frame[p]=frame-1;}
        if(owner>=0) {
            unsigned i=(record-players[owner].records)/56;
            for(unsigned k=0;k<slots[owner].timer_set_count;k++)
                if(slots[owner].timer_sets[k].record==i && slots[owner].timer_sets[k].frame>last_frame[p] &&
                   slots[owner].timer_sets[k].frame<=frame)
                    fighter_timer[slots[owner].timer_sets[k].other?p^1:p]=(int16_t)slots[owner].timer_sets[k].value;
            for(unsigned k=0;k<slots[owner].turning_count && frame>last_frame[p];k++)
                if(slots[owner].turnings[k].record==i && frame<=slots[owner].turnings[k].until)
                    turn_to_opponent(actor,slots[owner].turnings[k].divisor);
        }
        last_frame[p]=frame;
    }
}
/* PUSH. Each frame the game marks the two fighters of a held pair (0x80043CA8), and two bodies so marked
 * are not pushed apart by the routine that follows. A fighter on a record of a pack with a row for it,
 * at the row's frame or after: the mark is dropped for both, this frame. The pair stays held (its damage,
 * its escapes and its links are untouched); only the bodies push each other as outside a throw. */
enum { ACTOR_HELD_PAIR=0xd9 };
extern void __real_func_80043CA8(CPUState *cpu);
void __wrap_func_80043CA8(CPUState *cpu) {
    __real_func_80043CA8(cpu);
    for(unsigned p=0;p<2;p++) {
        uint32_t actor=tekken3_actor(p),record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);
        int owner=record_owner(record),frame=(int16_t)psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME);
        if(owner<0 || !slots[owner].pair_push_count)continue;
        unsigned i=(record-players[owner].records)/56;
        for(unsigned k=0;k<slots[owner].pair_push_count;k++)
            if(slots[owner].pair_pushes[k].record==i && (int)slots[owner].pair_pushes[k].frame<=frame) {
                psx_mod_write_byte(tekken3_actor(0)+ACTOR_HELD_PAIR,0);
                psx_mod_write_byte(tekken3_actor(1)+ACTOR_HELD_PAIR,0);
                return;
            }
    }
}
/* A player's moves changed: a new guest at the selector, or a moveset drawn at
 * round start (Tetsujin). Everything read from the files goes and reloads.
 * Mid-fight the engine's slot still names our header, in guest memory about
 * to be reused: hand it back its native header first. */
static void follow_identity(unsigned s) {
    unsigned generation=tekken3_guest_moves_generation(s);
    /* A DR pack loaded with the other DR BALANCE setting is loaded again (the row changed between fights). */
    int rebalance=slots[s].loaded && slots[s].balance>=0 && slots[s].balance!=tekken3_dr_balance_on();
    if(slots[s].generation==generation && !rebalance)return;
    GuestCombat *c=&slots[s];
    uint32_t engine_slot=0x800adc20+s*4;
    if(players[s].header && psx_mod_read_word(engine_slot)==players[s].header)
        psx_mod_write_word(engine_slot,players[s].native_base);
    free(players[s].lasers);free(players[s].blades);
    if(switching[s]==SWITCH_TO) {
        free_combat(&retired[s]);
        retired[s]=*c;memset(c,0,sizeof *c);
        if(retired[s].loaded)retired_records[s]=players[s].records;
        tekken3_guest_pool_flip(s);
    } else {
        if(switching[s]!=SWITCH_UNDO)free_combat(&retired[s]);
        free_combat(c);
        tekken3_guest_pool_reset(s);
    }
    c->generation=generation;
    memset(&players[s],0,sizeof players[s]);
}
/* What the strong-hit effects (src/tekken3_hit_effects.c) read of the pack of
 * player s: its own effect, once its moves are followed if follow is set,
 * and whether the pack is loaded. */
Tekken3GuestHitEffect *tekken3_ttt1_guest_hit_effect(unsigned s,int follow) {
    if(follow)follow_identity(s);
    return &slots[s].effect;
}
int tekken3_ttt1_pack_loaded(unsigned s) { return slots[s].loaded; }
/* Condition 83 (tools/ttt1/moves.py SELF_MOVESET): the fighter playing the
 * record has TTT1 moveset param. Kept on the reaction to Devil and Angel's
 * lasers (TTT1 alias E23), which the defender plays from the shooter's pack:
 * the Jacks (Gun Jack 0x10, Jack-2 0x13, P.Jack 0x14) go haywire into the
 * Windmill Punch, the others take the plain stun. Keys as the hit rules
 * read them: a guest by its TTT1 moveset (key 23, Tetsujin / Unknown by
 * the one they drew), the natives' shared keys 0..18 are TTT1's (Gun Jack
 * 16 on either moveset). */
enum { SELF_MOVESET=83 };
/* Condition 84 (tools/psp/dr_pack.py BUTTONS_UP): none of the buttons of its
 * value is held (actor +0x406, the commands' coding: 1 = 0x1 .. 4 = 0x8). DR's
 * release of 1+2 (command 0x2000000) firing a charged move at the
 * level the charge reached (HEIHACHI_TEST: 1..20 level 1, 21..65 level 2). */
enum { BUTTONS_UP=84 };
/* Conditions 85..87: two of the engine's own tests on one entry (DR writes them as a list: its follow-ups
 * that come out on a hit only when the opponent stood, crouched or lay): the attack hit unguarded (26)
 * and the opponent stands (34), crouches (35), is down (53). */
enum { HIT_STANDING=85, HIT_CROUCHING=86, HIT_DOWN=87 };
/* Condition 88, the other side of 84: every button of its value is held (DR's entries on buttons held:
 * a throw's variant, a stance's hidden step). */
enum { BUTTONS_HELD=88 };
/* Condition 89: the fighter's timer (the pack's TIMR fragment) is at its value or above. */
enum { TIMER_AT_LEAST=89 };
/* Condition 90: every group of a list of the pack (its CNDL fragment, the entry's value is the list) has
 * a test that holds. DR writes an entry's tests as a list; the sets no single condition of the engine
 * covers (in range, hit or counter hit, the opponent standing, facing) are tested one by one, each by
 * the test that owns it. */
enum { CONDITION_LIST=90 };
/* Condition 91: the attack touched an opponent in the air. The game works out a throw's situation only for
 * an opponent on the ground (0x800310CC); this is the same test for one in the air, as DR makes it: the
 * hit landed, the opponent in the air and free, within a sixth of a turn ahead, then the side the attacker
 * stands on (0, 2, 1, 3: ranks 0 to 3) and the opponent's state bit 0x200 (4 more). The entry's value:
 * the reach in its low 13 bits, at the distance or over as for the ground situations; the situation
 * above. The victim it pairs leaves its fall (air_hit_pair_start). */
enum { AIR_HIT=91 };
/* Condition 92: the attack touched a standing opponent behind the attacker's back, and the attacker is on one
 * of the opponent's sides. The game's own situations 18 and 19 (0x800310CC) are the same test for the front and
 * the back of the opponent; it has no number for the sides, which DR has (20, 21). The entry's value, as for
 * condition 91: the reach in its low 13 bits, the side above (ranks 2 and 3: quadrants 1 and 3; 0 and 1, the
 * front and the back, hold too). */
enum { BACK_HIT_SIDE=92, SOURCE_CONDITIONS_END=BACK_HIT_SIDE };
/* The quadrant of the opponent the attacker stands in (+0x40), as the rank both conditions carry. */
static const unsigned char side_rank[4]={0,2,1,3};
static uint32_t air_hit_victim,air_hit_record;
/* The pairing that a condition 91 opened (the victim's start, asked by 0x8002D75C while the thrower still
 * plays the record the condition held on): the victim's clip carries its own height, and the pairing
 * transition touches neither the world height nor the fall's arc. Height at the floor, arc stopped. */
static void air_hit_pair_start(uint32_t victim) {
    uint32_t thrower=victim==TEKKEN3_ACTOR0?TEKKEN3_ACTOR1:TEKKEN3_ACTOR0;
    if(victim!=air_hit_victim || psx_mod_read_word(thrower+TEKKEN3_ACTOR_MOVE)!=air_hit_record)return;
    air_hit_victim=0;
    psx_mod_write_word(victim+4,0);
    psx_mod_write_half(victim+0x92,0);psx_mod_write_half(victim+0x94,0);psx_mod_write_half(victim+0x9c,0);
}
static unsigned fighter_moveset(uint32_t actor) {
    int p=actor==TEKKEN3_ACTOR0?0:actor==TEKKEN3_ACTOR1?1:-1;
    if(p<0)return TEKKEN3_KEY_NONE;
    return tekken3_player((unsigned)p)->rules_key;
}
int tekken3_ttt1_source_condition(uint32_t actor,unsigned kind) {
    /* Contact conditions 69..75 remain in the separate contact pass. */
    return kind>=76 && kind<=SOURCE_CONDITIONS_END && source_record(psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE));
}
/* Tekken Ball's walk and dash boost (B41, GH#94). Every frame the Ball
 * overlay (0x800B068C) rewrites each player's 6-byte entry at 0x800B6678
 * from the T3 move number at actor +0xA0: 24 and 26 (back walk, back step)
 * get 30 units a frame, frames 3..9; 30 and 32 (the backdash's start) 150 a
 * frame, frames 5..12, and an early exit at frame 18 (byte 5, read at
 * 0x8002DB9C), which 31 and 33 also get. 0x8003F5C4 pushes the fighter
 * backwards (+0 angle 0x8000) by that much. A fighter on TTT1 moves plays
 * pack numbers (8192 + i), so the entry stayed empty: a plain backdash
 * (about 745) where the T3 one goes about 1935. Its own records with one of
 * those engine aliases (recovery) get the same entry, just before each of
 * the two readers (tools/build_ttt1_combat_hooks.py). */
void tekken3_ttt1_ball_boost(uint32_t actor) {
    unsigned player=psx_mod_read_half(actor+0x12);
    uint32_t record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);
    if(player>1 || record_owner(record)!=(int)player)return;
    unsigned alias=slots[player].recovery[(record-players[player].records)/56];
    if(!alias)return;
    uint32_t entry=0x800b6678+player*6;
    switch(alias-1) {
    case 24: case 26:
        psx_mod_write_half(entry,0x8000);psx_mod_write_byte(entry+2,30);
        psx_mod_write_byte(entry+3,3);psx_mod_write_byte(entry+4,9);break;
    case 30: case 32:
        psx_mod_write_half(entry,0x8000);psx_mod_write_byte(entry+2,150);
        psx_mod_write_byte(entry+3,5);psx_mod_write_byte(entry+4,12);psx_mod_write_byte(entry+5,18);break;
    case 31: case 33:
        psx_mod_write_byte(entry+5,18);break;
    }
}
/* Yoshimitsu's sword breaks the ball in Tekken Ball (B92, GH#146). The Ball
 * overlay (ball_move, 0x800B1734) breaks it on an unblockable hit (move id
 * +0x64 0x607 or 0x706) by moves key 4, Yoshimitsu's, unless the move is the
 * throw 0x181 or strikes with an effect capsule; any other unblockable sends
 * it homing. Every guest fights with key 23: Unknown on Yoshimitsu's moves
 * sent it. The overlay is interpreted, so its test is rewritten in place (the
 * same 17 words, load delays filled instead of nops) to take the key from a
 * mask in the immediate at 0x800B1738, a bit per player whose moves are
 * Yoshimitsu's as the hit rules read them (fighter_moveset): the native on
 * either moveset, Mokujin drawing his, a guest on his TTT1 moves. Kunimitsu's
 * blade does the same (F31, GH#195): her TTT1 moves (moveset 26, hers,
 * Unknown's or Tetsujin's on them) set the bit too. Only while such a guest
 * fights, checked every frame (the fight's guest ticks stop without one);
 * otherwise the overlay's own words are put back. */
enum { BALL_SWORD_SITE=0x800b1734u };
enum { BALL_SWORD_WORDS=17, BALL_SWORD_MASK=1, BALL_SWORD_KEY=4, BALL_SWORD_KUNIMITSU=26 };
static const uint32_t ball_sword_stock[BALL_SWORD_WORDS]={
    0x86430016,0x00000000,0x14620023,0x24020607,0x96430064,0x00000000,0x10620003,0x24020706,0x1462001d,
    0x00000000,0x32e20008,0x1440001a,0x24020181,0x864300a0,0x00000000,0x10620016,0x00000000};
static const uint32_t ball_sword_bits[BALL_SWORD_WORDS]={
    0x86410012,   /* lh   at, 0x12(s2)      player */
    0x24030000,   /* li   v1, mask          bit 0/1: that player's moves are Yoshimitsu's or Kunimitsu's */
    0x00231806,   /* srlv v1, v1, at */
    0x30630001,   /* andi v1, v1, 1 */
    0x96410064,   /* lhu  at, 0x64(s2)      move id */
    0x10600020,   /* beqz v1, 0x800B17CC    no sword: the other hits */
    0x864300a0,   /*  lh  v1, 0xA0(s2)      move number */
    0x24020607,   /* li   v0, 0x607 */
    0x10220003,   /* beq  at, v0, unblockable */
    0x24020706,   /*  li  v0, 0x706 */
    0x1422001b,   /* bne  at, v0, 0x800B17CC */
    0x00000000,
    0x32e20008,   /* unblockable: andi v0, s7, 8   effect capsule */
    0x14400018,   /* bnez v0, 0x800B17CC */
    0x24020181,   /*  li  v0, 0x181         the throw */
    0x10620016,   /* beq  v1, v0, 0x800B17CC */
    0x00000000};  /* then 0x800B1778: the ball breaks */
void tekken3_ttt1_ball_sword_tick(void) {
    if(tekken3_screen()!=TEKKEN3_SCREEN_FIGHT || psx_mod_read_byte(TEKKEN3_MODE)!=TEKKEN3_MODE_TEKKEN_BALL)return;
    unsigned mask=0,guest=0,stock=1,patched=1;
    for(unsigned p=0;p<2;p++) {
        uint32_t actor=tekken3_actor(p);
        unsigned moves=fighter_moveset(actor);
        if(moves!=BALL_SWORD_KEY && moves!=BALL_SWORD_KUNIMITSU)continue;
        mask|=1u<<p;guest|=tekken3_player(p)->game_key==TEKKEN3_KEY_GUEST;
    }
    for(unsigned i=0;i<BALL_SWORD_WORDS;i++) {
        uint32_t w=psx_mod_read_word(BALL_SWORD_SITE+i*4);
        stock&=w==ball_sword_stock[i];
        patched&=i==BALL_SWORD_MASK?(w&0xffff0000u)==ball_sword_bits[i]:w==ball_sword_bits[i];
    }
    if(!stock && !patched)return;     /* another overlay there */
    for(unsigned i=0;i<BALL_SWORD_WORDS;i++) {
        uint32_t w=guest?ball_sword_bits[i]|(i==BALL_SWORD_MASK?mask:0):ball_sword_stock[i];
        if(psx_mod_read_word(BALL_SWORD_SITE+i*4)!=w)psx_mod_write_code_word(BALL_SWORD_SITE+i*4,w);
    }
}
int tekken3_ttt1_source_transition(CPUState *cpu) {
    uint32_t actor=cpu->gpr[17];unsigned kind=cpu->gpr[3];
    if(kind<45 || kind>47 || !source_record(psx_mod_read_word(actor+0x1a4)))return 0;
    /* TTT 80100E24..80100EF4, called only after the native transition's
     * frame gate has committed. s2 retains the native root-refresh decision. */
    psx_mod_write_half(actor+0x58,1);psx_mod_write_half(actor+0x50,1);
    psx_mod_write_half(actor+0x74,0);
    psx_mod_write_word(actor+0x4c,psx_mod_read_word(actor+0x1a4));
    psx_mod_write_byte(actor+0xb9,kind==45?8:kind-34);
    if(kind==45)psx_mod_write_half(actor+0x2c,psx_mod_read_half(actor+0x2a));
    psx_mod_write_half(actor+0xe,psx_mod_read_half(actor+(kind==45?0x2a:0x34)));
    if(kind==45 || cpu->gpr[18]) {
        psx_mod_write_word(actor,psx_mod_read_word(actor+0xf68));
        psx_mod_write_word(actor+8,psx_mod_read_word(actor+0xf70));
    }
    return 1;
}
/* TTT's camera-plane axis (80113620: 0x400 - camera yaw, in 4096 units) as a
 * 16-bit facing. The PS1 camera yaw is an 18-bit angle, 0x40000 a turn
 * (80064810: atan << 6, masked 0x3FFFF; 80064E10 reads its sine at yaw >> 6);
 * taken as 16-bit, the axis drifted by three times the camera's turn and the
 * guest swung to the side on these moves as soon as the fight had rotated. */
static int camera_axis(void) {
    return (0x4000-((tekken3_fight_camera_yaw()&0x3ffff)>>2))&0xffff;
}
int tekken3_ttt1_source_rotation(uint32_t actor) {
    unsigned mode=psx_mod_read_byte(actor+0xb9);
    if((mode!=12 && mode!=13) || !source_record(psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE)))return 0;
    /* TTT 80112E70 / 80112EA0: the camera-plane axis (+0x3C) or its
     * perpendicular (+0x3E), closest half-turn, eight-frame blend. */
    int axis=camera_axis();
    if(psx_mod_read_half(actor+0x12))axis+=0x8000;
    if(mode==13)axis=(int16_t)axis-0x4000;
    int facing=psx_mod_read_half(actor+0x2c);
    int delta=(int16_t)(facing-axis);
    unsigned distance=(uint16_t)(delta<0?65535-delta:delta);
    if(distance>=0x4000)axis+=0x8000;
    int frame=(int16_t)psx_mod_read_half(actor+0x5c);if(frame>8)frame=8;
    int step=(int16_t)(((int16_t)(axis-facing)*frame)/8);
    if(step>0x71c)step=0x71c;if(step< -0x71c)step= -0x71c;
    psx_mod_write_half(actor+0x2c,(uint16_t)(facing+step));
    psx_mod_write_half(actor+0xe,(uint16_t)(facing+step));
    return 1;
}
/* One of the engine's own tests, on a copy of the entry that names it. */
enum { NESTED_RETURN=0x80010000 };
static unsigned native_condition(CPUState *cpu,uint32_t entry,uint32_t actor,uint32_t other,unsigned kind) {
    static uint32_t copy;
    TEKKEN3_KEEP_BLOCK_HERE("combat.native_condition.copy",copy);
    if(!copy && !(copy=psx_mod_alloc_guest_memory(16,4)))return 0;
    for(unsigned i=0;i<12;i++)psx_mod_write_byte(copy+i,psx_mod_read_byte(entry+i));
    psx_mod_write_byte(copy+3,(uint8_t)kind);
    /* A nested call that stops at a return address never reached: the engine's function leaves through
     * its jump table and comes back by the dispatcher, a direct call would run its first block only. */
    uint32_t ra=cpu->gpr[31];
    cpu->gpr[4]=copy;cpu->gpr[5]=actor;cpu->gpr[6]=other;cpu->gpr[31]=NESTED_RETURN;cpu->pc=0;
    psx_savestate_hold++;   /* no save state inside the nested call */
    psx_dispatch_call(cpu,0x8002e0bc,NESTED_RETURN);
    psx_savestate_hold--;
    cpu->gpr[31]=ra;
    return cpu->gpr[2]!=0;
}
void __wrap_func_8002E0BC(CPUState *cpu) {
    if(cpu->pc==0 || cpu->pc==0x8002e0bc) {
        unsigned kind=psx_mod_read_byte(cpu->gpr[4]+3),actor=cpu->gpr[5],match=0;
        if(kind==CONDITION_LIST && source_record(psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE))) {
            /* Each test on a copy of the entry that carries the test's own parameter. */
            static uint32_t item;
            TEKKEN3_KEEP_BLOCK_HERE("combat.condition_list.item",item);
            uint32_t entry=cpu->gpr[4],other=cpu->gpr[6],ra=cpu->gpr[31],record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);
            int owner=record_owner(record);
            const GuestCombat *c=owner>=0?&slots[owner]:retired_record(0,record)?&retired[0]:&retired[1];
            unsigned list=psx_mod_read_half(entry+4);
            if(list<c->condition_list_count && (item || (item=psx_mod_alloc_guest_memory(16,4)))) {
                const uint16_t *l=c->condition_lists+c->condition_list_at[list];
                unsigned groups=*l++;
                for(unsigned i=0;i<12;i++)psx_mod_write_byte(item+i,psx_mod_read_byte(entry+i));
                for(match=1;match && groups;groups--) {
                    unsigned tests=*l++;
                    for(match=0;tests;tests--,l+=2)if(!match) {
                        psx_mod_write_half(item+4,l[1]);
                        match=native_condition(cpu,item,actor,other,l[0]);
                    }
                }
            }
            cpu->gpr[4]=entry;cpu->gpr[5]=actor;cpu->gpr[6]=other;cpu->gpr[31]=ra;
            cpu->gpr[2]=match;cpu->pc=ra;return;
        }
        if(kind==TIMER_AT_LEAST && source_record(psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE))) {
            cpu->gpr[2]=(actor==TEKKEN3_ACTOR0 || actor==TEKKEN3_ACTOR1) &&
                        fighter_timer[actor==TEKKEN3_ACTOR1]>=(int16_t)psx_mod_read_half(cpu->gpr[4]+4);
            cpu->pc=cpu->gpr[31];return;
        }
        if(kind==BUTTONS_HELD && source_record(psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE))) {
            unsigned wanted=psx_mod_read_half(cpu->gpr[4]+4);
            cpu->gpr[2]=(psx_mod_read_half(actor+0x406)&wanted)==wanted;cpu->pc=cpu->gpr[31];return;
        }
        if(kind>=HIT_STANDING && kind<=HIT_DOWN && source_record(psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE))) {
            uint32_t entry=cpu->gpr[4],other=cpu->gpr[6],ra=cpu->gpr[31];
            static const unsigned char second[3]={34,35,53};
            match=native_condition(cpu,entry,actor,other,26) && native_condition(cpu,entry,actor,other,second[kind-HIT_STANDING]);
            cpu->gpr[4]=entry;cpu->gpr[5]=actor;cpu->gpr[6]=other;cpu->gpr[31]=ra;
            cpu->gpr[2]=match;cpu->pc=ra;return;
        }
        if(kind==AIR_HIT && source_record(psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE))) {
            uint32_t other=cpu->gpr[6];
            unsigned value=psx_mod_read_half(cpu->gpr[4]+4),side=psx_mod_read_half(actor+0x40);
            match=psx_mod_read_byte(actor+0xd1) && psx_mod_read_byte(other+0xdb) && !psx_mod_read_byte(other+0xdf) &&
                  (int16_t)psx_mod_read_half(actor+0x30)<0x2aaa && side<4 &&
                  side_rank[side]+(psx_mod_read_word(other+0x60)&0x200?4u:0u)==value>>13 &&
                  (value&0x1fff)>=psx_mod_read_word(actor+0xf4);
            if(match) {air_hit_victim=other;air_hit_record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);}
            cpu->gpr[2]=match;cpu->pc=cpu->gpr[31];return;
        }
        if(kind==BACK_HIT_SIDE && source_record(psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE))) {
            uint32_t other=cpu->gpr[6];
            unsigned value=psx_mod_read_half(cpu->gpr[4]+4),side=psx_mod_read_half(actor+0x40);
            match=psx_mod_read_byte(actor+0xd1) && !psx_mod_read_byte(other+0xdb) && !psx_mod_read_byte(other+0xdf) &&
                  (int16_t)psx_mod_read_half(actor+0x30)>=0x5556 && (psx_mod_read_word(other+0x60)&2) && side<4 &&
                  side_rank[side]==value>>13 && (value&0x1fff)>=psx_mod_read_word(actor+0xf4);
            cpu->gpr[2]=match;cpu->pc=cpu->gpr[31];return;
        }
        if(kind>=76 && kind<=BUTTONS_UP && source_record(psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE))) {
            int relative=(int16_t)psx_mod_read_half(actor+0x2e);
            if(kind==SELF_MOVESET)match=fighter_moveset(actor)==psx_mod_read_half(cpu->gpr[4]+4);
            else if(kind==BUTTONS_UP)match=!(psx_mod_read_half(actor+0x406)&psx_mod_read_half(cpu->gpr[4]+4));
            else if(kind==76)match=(int16_t)psx_mod_read_half(actor+0x30)<=0x4000;
            else if(kind==77)match=relative<0;
            else if(kind==78)match=relative>=0;
            else {
                int axis=camera_axis();
                unsigned quarter=(uint16_t)(psx_mod_read_half(actor+0x2c)-axis+0x2000)/0x4000;
                static const unsigned wanted[4]={1,2,0,3};
                match=quarter==wanted[kind-79];
            }
            cpu->gpr[2]=match;cpu->pc=cpu->gpr[31];return;
        }
    }
    __real_func_8002E0BC(cpu);
}
static int load_tables(unsigned s,const char *root) {
    GuestCombat *c=&slots[s];
    char path[4096];snprintf(path,sizeof path,"%s/%s-tables.jst",root,tekken3_guest_moves_prefix_for(s));
    FILE *f=fopen(path,"rb");if(!f)return 0;
    unsigned char h[32];if(fread(h,1,32,f)!=32){fclose(f);return 0;}
    uint32_t bytes=tekken3_rd32(h+8),nr=tekken3_rd32(h+12),np=tekken3_rd32(h+16),nc=tekken3_rd32(h+20);
    uint32_t fixed=nr*42+np+nc*4;
    if(tekken3_rd32(h)!=0x3154534a || tekken3_rd32(h+4)!=2 || nr<633 || nr>4096 ||
       np<1420 || np>65534 || (np&1) || nc<269 || nc>4096 ||
       bytes<32+fixed || bytes>1024*1024 || tekken3_rd32(h+24) || tekken3_rd32(h+28)){fclose(f);return 0;}
    unsigned char *p=malloc(bytes-32);if(!p){fclose(f);return 0;}
    int ok=fread(p,1,bytes-32,f)==bytes-32 && fgetc(f)==EOF;fclose(f);
    if(!ok){free(p);return 0;}
    unsigned chunks=0,event_offset=0,event_bytes=0;
    for(unsigned at=fixed;ok && at<bytes-32;) {
        if(bytes-32-at<8){ok=0;break;}
        unsigned type=tekken3_rd32(p+at),n=tekken3_rd32(p+at+4);at+=8;
        if(n>bytes-32-at){ok=0;break;}
        if(type==0x41494c41 && !(chunks&1) && n%4==0) {
            chunks|=1;
            for(unsigned i=0;i<n;i+=4) {
                unsigned a=ttt1_pack_half(p+at+i),b=ttt1_pack_half(p+at+i+2);
                if(a>=4023 || c->native_aliases[a] || !ttt1_pack_target(b,c->count)){ok=0;break;}
                c->native_aliases[a]=b;
                if(b>=SLOT_BASE && b-SLOT_BASE<SLOT_STRIDE && !c->recovery[b-SLOT_BASE])
                    c->recovery[b-SLOT_BASE]=(uint16_t)(a+1);
            }
        } else if(type==0x41435253 && !(chunks&2) && n==sizeof c->source_aliases) {
            chunks|=2;for(unsigned i=0;i<5515;i++)c->source_aliases[i]=tekken3_rd32(p+at+i*4);
        } else if(type==0x50555247 && !(chunks&4)) {
            chunks|=4;
            for(unsigned i=0;i<n;) {
                if(n-i<8 || c->group_count>=64){ok=0;break;}
                ContactGroup *g=&c->groups[c->group_count++];
                g->source=ttt1_pack_half(p+at+i);g->native=ttt1_pack_half(p+at+i+2);
                g->count=tekken3_rd32(p+at+i+4);i+=8;
                /* native 0xFFFF: TTT-only group, no stock counterpart. */
                if(g->count>128 || g->count*4>n-i || (g->native>=52 && g->native!=0xffff)){ok=0;break;}
                for(unsigned k=0;k<g->count;k++)g->clips[k]=tekken3_rd32(p+at+i+k*4);
                i+=g->count*4;
            }
        } else if(type==0x544e5645 && !(chunks&8)) {
            chunks|=8;event_offset=at;event_bytes=n;
            for(unsigned i=0;i<n;) {
                if(n-i<8){ok=0;break;}
                unsigned id=tekken3_rd32(p+at+i),ne=tekken3_rd32(p+at+i+4);i+=8;
                if(id<1024 || id>=4096 || !ne || ne>256 || ne*4>n-i || tekken3_rd32(p+at+i+(ne-1)*4)){ok=0;break;}
                unsigned prev=0;
                for(unsigned k=0;k+1<ne;k++) {
                    unsigned v=tekken3_rd32(p+at+i+k*4),frame=v&4095;
                    if(!frame || frame<prev || ((v>>12)&15)>3)ok=0;prev=frame;
                }
                i+=ne*4;
            }
        } else if(type==0x484e5944 && !(chunks&16) && n%16==0 && n/16<=64) {
            chunks|=16;c->dynamic_count=n/16;
            for(unsigned i=0;i<c->dynamic_count;i++) {
                c->dynamic_hits[i].record=tekken3_rd32(p+at+i*16);
                c->dynamic_hits[i].mask=tekken3_rd32(p+at+i*16+4);
                c->dynamic_hits[i].alternate=tekken3_rd32(p+at+i*16+8);
                c->dynamic_hits[i].normal=tekken3_rd32(p+at+i*16+12);
                if(c->dynamic_hits[i].record>=c->count || (c->dynamic_hits[i].alternate&65535)>=nr || (c->dynamic_hits[i].normal&65535)>=nr)ok=0;
            }
        } else if(type==0x434e5944 && !(chunks&32) && n%8==0 && n/8<=64) {
            chunks|=32;c->opponent_cancel_count=n/8;
            for(unsigned i=0;i<c->opponent_cancel_count;i++) {
                c->opponent_cancels[i].record=ttt1_pack_half(p+at+i*8);
                c->opponent_cancels[i].rule=ttt1_pack_half(p+at+i*8+2);
                c->opponent_cancels[i].opponent=tekken3_rd32(p+at+i*8+4);
                if(c->opponent_cancels[i].record>=c->count)ok=0;
            }
        } else if(type==0x52464544 && !(chunks&64) && n%2==0 && n/2<=64) {
            chunks|=64;c->defender_count=n/2;
            for(unsigned i=0;i<c->defender_count;i++) {
                c->defender_records[i]=(uint16_t)ttt1_pack_half(p+at+i*2);
                if(c->defender_records[i]>=c->count)ok=0;
            }
        } else if(type==0x32565244 && !(chunks&128) && n==4) {
            chunks|=128;c->v2=tekken3_rd32(p+at);
        } else if(type==0x43524941 && !(chunks&256) && n%8==0 && n/8<=256) {
            chunks|=256;c->air_card_count=n/8;
            for(unsigned i=0;i<c->air_card_count;i++) {
                c->air_cards[i].attack=(uint16_t)ttt1_pack_half(p+at+i*8);
                c->air_cards[i].reaction=(uint16_t)ttt1_pack_half(p+at+i*8+2);
                c->air_cards[i].speed=(int16_t)ttt1_pack_half(p+at+i*8+4);
                c->air_cards[i].curve=(uint16_t)ttt1_pack_half(p+at+i*8+6);
                if(c->air_cards[i].attack>=c->count || (c->air_cards[i].reaction!=0xffff && c->air_cards[i].reaction>=c->count) ||
                   (c->air_cards[i].curve!=0xffff && c->air_cards[i].curve*2u+20>np))ok=0;
            }
        } else if(type==0x52545441 && !(chunks&512) && n%8==0 && n/8<=512) {
            chunks|=512;c->attribute_change_count=n/8;
            for(unsigned i=0;i<c->attribute_change_count;i++) {
                c->attribute_changes[i].record=(uint16_t)ttt1_pack_half(p+at+i*8);
                c->attribute_changes[i].frame=(uint16_t)ttt1_pack_half(p+at+i*8+2);
                c->attribute_changes[i].attributes=tekken3_rd32(p+at+i*8+4);
                if(c->attribute_changes[i].record>=c->count || !c->attribute_changes[i].frame)ok=0;
            }
        } else if(type==0x524d4954 && !(chunks&1024) && n%8==0 && n/8<=32) {
            chunks|=1024;c->timer_set_count=n/8;
            for(unsigned i=0;i<c->timer_set_count;i++) {
                c->timer_sets[i].record=(uint16_t)ttt1_pack_half(p+at+i*8);
                c->timer_sets[i].frame=(uint16_t)ttt1_pack_half(p+at+i*8+2);
                c->timer_sets[i].value=(uint16_t)ttt1_pack_half(p+at+i*8+4);
                c->timer_sets[i].other=(uint16_t)ttt1_pack_half(p+at+i*8+6);
                if(c->timer_sets[i].record>=c->count || !c->timer_sets[i].frame || c->timer_sets[i].value>0x7fff ||
                   c->timer_sets[i].other>1)ok=0;
            }
        } else if(type==0x4c444e43 && !(chunks&2048) && n%2==0 && n/2<=1024) {
            chunks|=2048;
            for(unsigned i=0;i<n/2;i++)c->condition_lists[i]=(uint16_t)ttt1_pack_half(p+at+i*2);
            /* A test is one the engine's tester runs by itself: not a list, not a contact test (69..75), not
             * an air throw's (91, which prepares the pairing its own entry opens). */
            for(unsigned i=0;ok && i<n/2;) {
                unsigned groups=c->condition_lists[i];
                if(c->condition_list_count>=64 || !groups || groups>8){ok=0;break;}
                c->condition_list_at[c->condition_list_count++]=(uint16_t)i++;
                for(;ok && groups;groups--) {
                    unsigned tests=i<n/2?c->condition_lists[i++]:0;
                    if(!tests || tests>8 || tests*2>n/2-i){ok=0;break;}
                    for(;tests;tests--,i+=2) {
                        unsigned kind=c->condition_lists[i];
                        if(!kind || (kind>=CONDITION_LIST && kind!=BACK_HIT_SIDE) || (kind>=69 && kind<=75))ok=0;
                    }
                }
            }
        } else if(type==0x48535550 && !(chunks&4096) && n%4==0 && n/4<=512) {
            chunks|=4096;c->pair_push_count=n/4;
            for(unsigned i=0;i<c->pair_push_count;i++) {
                c->pair_pushes[i].record=(uint16_t)ttt1_pack_half(p+at+i*4);
                c->pair_pushes[i].frame=(uint16_t)ttt1_pack_half(p+at+i*4+2);
                if(c->pair_pushes[i].record>=c->count || !c->pair_pushes[i].frame)ok=0;
            }
        } else if(type==0x4e525554 && !(chunks&8192) && n%6==0 && n/6<=64) {
            chunks|=8192;c->turning_count=n/6;
            for(unsigned i=0;i<c->turning_count;i++) {
                c->turnings[i].record=(uint16_t)ttt1_pack_half(p+at+i*6);
                c->turnings[i].until=(uint16_t)ttt1_pack_half(p+at+i*6+2);
                c->turnings[i].divisor=(uint16_t)ttt1_pack_half(p+at+i*6+4);
                if(c->turnings[i].record>=c->count || !c->turnings[i].divisor || c->turnings[i].divisor>1024)ok=0;
            }
        } else if(type==0x444e4c42 && !(chunks&32768) && n%4==0 && n/4<=64) {
            chunks|=32768;c->blend_count=n/4;
            for(unsigned i=0;i<c->blend_count;i++) {
                c->blends[i].record=(uint16_t)ttt1_pack_half(p+at+i*4);
                c->blends[i].frames=(uint16_t)ttt1_pack_half(p+at+i*4+2);
                if(c->blends[i].record>=c->count || c->blends[i].frames>255)ok=0;
            }
        } else if(type==0x564d504f && !(chunks&16384) && n%8==0 && n/8<=64) {
            chunks|=16384;c->parried_count=n/8;
            for(unsigned i=0;i<c->parried_count;i++) {
                const unsigned char *r=p+at+i*8;
                c->parried[i].from=(uint16_t)ttt1_pack_half(r);c->parried[i].to=(uint16_t)ttt1_pack_half(r+2);
                c->parried[i].limb=(uint16_t)ttt1_pack_half(r+4);c->parried[i].attacker=(uint16_t)ttt1_pack_half(r+6);
                if(c->parried[i].from>=c->count || c->parried[i].to>=c->count || c->parried[i].attacker>=c->count)ok=0;
            }
        } else ok=0;
        at+=n;
    }
    /* DYNC (bit 32) is optional: only the five mandatory chunks are
     * required, otherwise packs without a conditional rule would be rejected. */
    if((chunks&31)!=31)ok=0;
    for(unsigned i=633;ok && i<nr;i++) {
        for(unsigned k=0;k<14;k++)if(!ttt1_pack_target(ttt1_pack_half(p+i*42+k*2),c->count))ok=0;
        for(unsigned k=15;k<21;k+=2)if(ttt1_pack_half(p+i*42+k*2)*2+20>np)ok=0;
        if(ttt1_pack_half(p+i*42+40)*2+20>np)ok=0;
    }
    if(!ok){LOG_ERROR("%s, tables rejected (fragments 0x%X)",tekken3_guest_name_for(s),chunks);free(p);return 0;}
    /* Slot 1's graph lives at 8192+4096: move its reaction rows' targets. */
    if(s)for(unsigned i=NATIVE_ROWS;i<nr;i++)for(unsigned k=0;k<14;k++) {
        unsigned t=ttt1_pack_half(p+i*42+k*2);
        if(t>=SLOT_BASE)tekken3_wr16(p+i*42+k*2,t+s*SLOT_STRIDE);
    }
    for(unsigned i=NATIVE_ROWS;i<nr;i++)for(unsigned k=0;k<14;k++) {
        unsigned t=ttt1_pack_half(p+i*42+k*2);
        if(t>=slot_base(s) && t<slot_base(s)+c->count)c->reaction_records[t-slot_base(s)]=1;
    }
    for(unsigned i=0;i<c->parried_count;i++)c->reaction_records[c->parried[i].attacker]=1;
    c->events=event_bytes?malloc(event_bytes):NULL;
    if(event_bytes && !c->events){free(p);return 0;}
    if(event_bytes)memcpy(c->events,p+event_offset,event_bytes);
    c->event_bytes=event_bytes;
    c->tables=p;c->nr=nr;c->np=np;c->nc=nc;c->table_bytes=bytes-32;
    return 1;
}
/* Yoshimitsu's sitting win pose (T3 alias 0xD68, TTT1 0x1293) lights his
 * effect at frame 205, but the arcade starts the next round at frame 201
 * (MAME): the spark is never seen there. T3 lets the pose run on: at 205
 * the sword is at the end of its forward cut and whips back three frames
 * later, leaving the spark in the air (B48). Whoever plays his TTT1 moves
 * (the native, Unknown) lights it at frame 191 instead, as the cut arrives:
 * the blade then stays out over the spark until 206 (B60, GH#73). */
enum { WIN_SITTING=0xd68, WIN_SITTING_CUT=191, YOSHIMITSU_MOVES=4 };
static void sitting_pose_effect(unsigned s,const GuestCombat *c) {
    unsigned target=c->native_aliases[WIN_SITTING];
    if(tekken3_guest_moveset(s)!=YOSHIMITSU_MOVES || target<SLOT_BASE || target-SLOT_BASE>=c->count)return;
    uint32_t props=psx_mod_read_word(c->guest+c->records+(target-SLOT_BASE)*56+32);
    for(uint32_t at=props;;at+=4) {
        uint32_t prop=psx_mod_read_word(at);
        unsigned kind=prop>>24&255;
        if(!(prop&0xffff))break;
        if(kind>=6 && kind<=10)psx_mod_write_word(at,(prop&~0xffffu)|WIN_SITTING_CUT);
    }
}
/* GAME OPTION's DR BALANCE (src/tekken3_dr_content.c): the balance layer of a DR pack, read and applied to
 * the pack's bytes once checked, before anything is written into the game. One number a line:
 *     damage <record> <value>            the low 14 bits of the record's DAMAGE word
 *     free <record> <frame>              the window start of its end entry (0xC000): the frame it is free
 *     property <record> <index> <value>  the value byte of its timed property <index> (a throw's damage)
 *     reaction <record> <row>            its reaction row (high half of REACTION): a row of the pack's tables
 *                                        naming a balanced copy of the DR reaction (juggles, 2026-11-29)
 *     aircard <record> <speed> <reaction> its in-air card's speed and reaction (-1: the engine's own), kept for
 *                                        apply_balance_air once the tables are read
 * (tools/psp/dr_v2/balance_layer.py). A line that names nothing of the pack is skipped. Returns -1 without a
 * file, else the setting applied (1 on, 0 off). */
static int apply_balance(unsigned s,GuestCombat *c,const char *root) {
    char path[4096];
    snprintf(path,sizeof path,"%s/%s-balance.txt",root,tekken3_guest_moves_prefix_for(s));
    FILE *f=fopen(path,"rb");
    if(!f)return -1;
    int on=tekken3_dr_balance_on();
    unsigned changed=0,skipped=0,rows=0;
    char line[128],field[16];
    c->balance_air_count=0;
    /* The rows of the pack's tables (their header, +12), for a reaction line to name one that exists. */
    snprintf(path,sizeof path,"%s/%s-tables.jst",root,tekken3_guest_moves_prefix_for(s));
    FILE *t=on?fopen(path,"rb"):NULL;
    unsigned char head[16];
    if(t){if(fread(head,1,16,t)==16)rows=tekken3_rd32(head+12);fclose(t);}
    while(on && fgets(line,sizeof line,f)) {
        unsigned rec,a,b=0;
        int sa,sb,n;
        if(sscanf(line,"%15s",field)==1 && !strcmp(field,"aircard")) {
            if(sscanf(line,"%15s %u %d %d",field,&rec,&sa,&sb)==4 && rec<c->count && c->balance_air_count<64 &&
               sa>=-32768 && sa<=32767 && sb>=-1 && sb<(int)c->count) {
                c->balance_air[c->balance_air_count].record=(uint16_t)rec;
                c->balance_air[c->balance_air_count].speed=(int16_t)sa;
                c->balance_air[c->balance_air_count++].reaction=sb;
            } else skipped++;
            continue;
        }
        n=sscanf(line,"%15s %u %u %u",field,&rec,&a,&b);
        if(n<3 || rec>=c->count){skipped++;continue;}
        uint32_t rp=c->records+rec*56;
        if(!strcmp(field,"damage") && n==3) {
            uint32_t w=(tekken3_rd32(c->data+rp+20)&~0x3fffu)|(a&0x3fffu);
            for(unsigned k=0;k<4;k++)c->data[rp+20+k]=(unsigned char)(w>>8*k);
            changed++;
        } else if(!strcmp(field,"free") && n==3 && a<256) {
            uint32_t cp=tekken3_rd32(c->data+rp+12),count=tekken3_rd32(c->data+32+rec*16+12),j;
            for(j=0;j<count && cp+j*12+12<=c->size;j++)
                if(ttt1_pack_half(c->data+cp+j*12)==0xc000){c->data[cp+j*12+9]=(unsigned char)a;changed++;break;}
            if(j==count)skipped++;
        } else if(!strcmp(field,"reaction") && n==3 && a<rows && a<0x10000) {
            uint32_t w=(tekken3_rd32(c->data+rp+48)&0xffffu)|a<<16;
            for(unsigned k=0;k<4;k++)c->data[rp+48+k]=(unsigned char)(w>>8*k);
            changed++;
        } else if(!strcmp(field,"property") && n==4 && b<256) {
            uint32_t props=tekken3_rd32(c->data+rp+32),k;
            for(k=0;k<=a && props+k*4+4<=c->size && ttt1_pack_half(c->data+props+k*4);k++)
                if(k==a){c->data[props+k*4+2]=(unsigned char)b;changed++;break;}
            if(k!=a)skipped++;
        } else skipped++;
    }
    fclose(f);
    changed+=c->balance_air_count;
    LOG_INFO("%s, DR BALANCE %s, %u numbers changed%s",tekken3_guest_name_for(s),on?"on":"off",changed,
            skipped?" (some lines name nothing of the pack)":"");
    return on;
}
/* The aircard lines of the balance layer, on the in-air cards just read (load_tables): a card of the record is
 * rewritten; a record with no card is left as it is (the engine's formula already). */
static void apply_balance_air(GuestCombat *c) {
    for(unsigned k=0;k<c->balance_air_count;k++)
        for(unsigned i=0;i<c->air_card_count;i++)
            if(c->air_cards[i].attack==c->balance_air[k].record) {
                c->air_cards[i].speed=c->balance_air[k].speed;
                c->air_cards[i].reaction=c->balance_air[k].reaction<0?0xffff:(uint16_t)c->balance_air[k].reaction;
            }
}
static int load_combat(unsigned s) {
    follow_identity(s);
    GuestCombat *c=&slots[s];
    if(c->attempted)return c->loaded;c->attempted=1;
    const char *root=tekken3_ttt1_asset_root();if(!root)return 0;
    char path[4096];FILE *f;
    snprintf(c->file,sizeof c->file,"%s-combat.jmv",tekken3_guest_moves_prefix_for(s));
    snprintf(path,sizeof path,"%s/%s",root,c->file);
    if(!(f=fopen(path,"rb")))return 0;
    unsigned char header[32];
    if(fread(header,1,32,f)!=32 || tekken3_rd32(header)!=0x314d554a || tekken3_rd32(header+4)!=4){fclose(f);return 0;}
    c->size=tekken3_rd32(header+8);c->count=tekken3_rd32(header+12);c->neutral=tekken3_rd32(header+16);c->records=tekken3_rd32(header+28);
    uint32_t ro=tekken3_rd32(header+20),rn=tekken3_rd32(header+24);
    if(c->size>16*1024*1024 || c->count>RECORDS_MAX || !c->count || c->neutral>=c->count || c->records!=32+c->count*16 || c->records+c->count*56>c->size || ro>c->size || rn>(c->size-ro)/4){fclose(f);return 0;}
    c->data=(unsigned char*)malloc(c->size);if(!c->data){fclose(f);return 0;}
    memcpy(c->data,header,32);
    int ok=fread(c->data+32,1,c->size-32,f)==c->size-32 && fgetc(f)==EOF;fclose(f);
    for(unsigned i=0;ok && i<rn;i++) {
        uint32_t r=tekken3_rd32(c->data+ro+i*4);
        if(r>c->size-4 || (r&3) || tekken3_rd32(c->data+r)>=c->size)ok=0;
    }
    if(!ok || !ttt1_pack_validate(c->data,c->size)){
        LOG_ERROR("%s, rejected invalid combat pack",tekken3_guest_name_for(s));
        free(c->data);c->data=NULL;return 0;
    }
    c->balance=apply_balance(s,c,root);
    /* Slot 1's graph lives at 8192+4096: move each record's next move and
     * its cancel destinations, now that the pack has been checked. Records
     * may share a cancel list (records copied from the stance by
     * tools/ttt1/pack_edit.py, as the old way's ending packs were): each
     * entry moves once. Moved once per record, the stance's destinations
     * went past 0x8000 for the CPU's Kazuya and Devil, read as negative
     * aliases: stray records (B30). */
    unsigned char *moved=s?calloc(c->size/8+1,1):NULL;
    if(s && !moved){free(c->data);c->data=NULL;return 0;}
    if(s)for(unsigned i=0;i<c->count;i++) {
        uint32_t rp=c->records+i*56,cp=tekken3_rd32(c->data+rp+12),n=tekken3_rd32(c->data+32+i*16+12);
        if(ttt1_pack_half(c->data+rp+16)>=SLOT_BASE)tekken3_wr16(c->data+rp+16,ttt1_pack_half(c->data+rp+16)+s*SLOT_STRIDE);
        for(unsigned j=0;j<n;j++) {
            uint32_t at=cp+j*12+6;
            if(moved[at>>3]&1u<<(at&7))continue;
            moved[at>>3]|=(unsigned char)(1u<<(at&7));
            unsigned char *e=c->data+at;
            if(ttt1_pack_half(e)>=SLOT_BASE)tekken3_wr16(e,ttt1_pack_half(e)+s*SLOT_STRIDE);
        }
    }
    free(moved);
    /* Keep decoded motion in host memory; guest records point at compact
     * clip headers consumed by the decoder bridge. */
    uint32_t compact=c->records+c->count*56;
    for(unsigned i=0;i<c->count;i++) {
        uint32_t n=tekken3_rd32(c->data+32+i*16+12);
        if(n>4096){free(c->data);c->data=NULL;return 0;}
        uint32_t rp=c->records+i*56;
        compact+=8+n*12+8;
        unsigned props=tekken3_rd32(c->data+rp+32),j=0;
        do {compact+=4;} while(ttt1_pack_half(c->data+props+j++*4));
    }
    c->guest=tekken3_guest_pool_alloc(s,compact,16);
    if(!c->guest){LOG_ERROR("%s, cannot allocate %u guest bytes",tekken3_guest_name_for(s),compact);return 0;}
    c->guest_size=compact;
    uint32_t cursor=c->records+c->count*56;
    for(unsigned i=0;i<cursor;i++)psx_mod_write_byte(c->guest+i,c->data[i]);
    for(unsigned i=0;i<c->count;i++) {
        uint32_t rp=c->records+i*56,cp=tekken3_rd32(c->data+rp+12),n=tekken3_rd32(c->data+32+i*16+12)*12;
        uint32_t clip=tekken3_rd32(c->data+rp);
        if(cp>c->size || n>c->size-cp || clip>c->size-8)return 0;
        c->clip_addresses[i]=c->guest+cursor;c->clip_offsets[i]=clip;
        for(unsigned j=0;j<8;j++)psx_mod_write_byte(c->guest+cursor+j,c->data[clip+j]);
        psx_mod_write_word(c->guest+rp,c->guest+cursor);cursor+=8;
        psx_mod_write_word(c->guest+rp+12,c->guest+cursor);
        for(unsigned j=0;j<n;j++)psx_mod_write_byte(c->guest+cursor+j,c->data[cp+j]);
        cursor+=n;
        uint32_t sounds=tekken3_rd32(c->data+rp+28),props=tekken3_rd32(c->data+rp+32);
        psx_mod_write_word(c->guest+rp+28,c->guest+cursor);
        for(unsigned j=0;j<8;j++)psx_mod_write_byte(c->guest+cursor+j,j<6?c->data[sounds+j]:255);
        cursor+=8;
        psx_mod_write_word(c->guest+rp+32,c->guest+cursor);
        unsigned j=0;
        do {native_effect_bones(s,c->data+props+j*4);
            for(unsigned k=0;k<4;k++)psx_mod_write_byte(c->guest+cursor+k,c->data[props+j*4+k]);cursor+=4;}
        while(ttt1_pack_half(c->data+props+j++*4));
    }
    uint32_t po=ro+rn*4;
    if(po>c->size-4)return 0;
    c->pattern_count=tekken3_rd32(c->data+po);po+=4;if(c->pattern_count>1024)return 0;
    for(unsigned i=0;i<c->pattern_count;i++) {
        if(po>c->size-4)return 0;
        unsigned command=c->data[po]|(unsigned)c->data[po+1]<<8,n=c->data[po+2]|(unsigned)c->data[po+3]<<8;po+=4;
        if(command!=0xe000+i || n<3 || n>65 || n*2>c->size-po)return 0;
        c->patterns[i]=tekken3_guest_pool_alloc(s,n*2,4);if(!c->patterns[i])return 0;
        for(unsigned j=0;j<n*2;j++)psx_mod_write_byte(c->patterns[i]+j,c->data[po+j]);po+=n*2;
    }
    if(!load_tables(s,root)) {
        /* The fighter falls back to its T3 moves. Test builds (debug server
         * or debug tools) say so on screen too, an old or damaged pack being
         * otherwise only in the log (B50); the public build keeps the log. */
        LOG_ERROR("%s, TTT1 moves not loaded (tables rejected)",tekken3_guest_name_for(s));
#if defined(PSX_DEBUG_SERVER_LITE) || !defined(PSX_NO_DEBUG_TOOLS)
        char msg[128];
        snprintf(msg,sizeof msg,"%s: TTT1 moves not loaded (tables rejected), see the log",tekken3_guest_name_for(s));
        host_osd_push(msg,6000);
#endif
        return 0;
    }
    apply_balance_air(c);
    sitting_pose_effect(s,c);
    LOG_INFO("%s, loaded %u source records and %u input sequences at %08X",tekken3_guest_name_for(s),c->count,c->pattern_count,c->guest);
    c->loaded=1;
    return 1;
}
/* The engine reads one reaction table, one pushback table, one counter table
 * and one event-script table. They hold the native entries followed by slot
 * 0's then slot 1's own, so slot 1's row, pushback and counter indices move
 * past slot 0's (rx_shift, push_shift, counter_shift); ready() applies them
 * to its records. Rebuilt whenever a slot is loaded or released, each time
 * in the other of two copies (merged_buf): a fighter hit before the rebuild
 * keeps its row and pushback curve (B147: Unknown's switch while her
 * opponent flew pushed it with the new pack's bytes, across the stage). */
enum { MERGED_BYTES=0x40000, EVENT_BYTES=0x20000 };
/* Tekken 3's own tables, which the patched pairs name in SLUS_004.02. */
enum { T3_EVENTS=0x800971f8, T3_ROWS=0x80010ce8, T3_PUSH=0x8001075c, T3_COUNTERS=0x800177dc };
static void patch_bases(uint32_t events,uint32_t rows,uint32_t counters) {
    tekken3_ttt1_patch_base(0x80041400,0x80041404,2,events);
    tekken3_ttt1_patch_base(0x8002d7ac,0x8002d7b4,2,rows);
    tekken3_ttt1_patch_base(0x80044590,0x80044598,2,rows);
    tekken3_ttt1_patch_base(0x80044608,0x80044610,3,rows);
    tekken3_ttt1_patch_base(0x80044664,0x8004466c,2,rows);
    tekken3_ttt1_patch_base(0x800445c4,0x800445cc,2,counters);
    tekken3_ttt1_patch_base(0x80044ac0,0x80044ac4,3,counters);
}
/* The fighter in the place of player s plays Tekken 3 moves of its own: neither
 * a guest nor a native on its TTT1 moves. The player's guest identity does
 * not move when a team's next member or the attract mode's next fight is a
 * native (B129, GH#178): its slot is the previous fighter's. Whatever draws
 * the native: on its TTT1 model (the default since E6) or as Devil Jin on
 * Tekken 3's moves, it kept the guest's merged tables (install_tables). */
/* On a pack's moves, as the last fight's actor: the merged reaction tables
 * and the combat tick's pack block stay with the fight just played until the
 * next fight's actor is loaded (a design choice, 2026-12-10). */
static int actor_on_pack(unsigned player) {
    return player<2 && tekken3_player_packed(tekken3_player_read(player,TEKKEN3_READ_ACTOR));
}
static int native_on_t3_moves(unsigned s) {
    if(!tekken3_ttt1_roster_enabled())return 0;
    const Tekken3Player *pl=tekken3_player_read(s,TEKKEN3_READ_ACTOR);
    return !tekken3_player_from_catalogue(pl) && pl->kept_native!=pl->id;
}
static void install_tables(void) {
    static unsigned installed[2];
    TEKKEN3_KEEP_HERE("combat.install_tables.installed",installed);
    unsigned key[2];
    /* A slot left by its player (a native back on Tekken 3 moves: its
     * identity moved on, its moves are not played) is no part of them. */
    for(unsigned s=0;s<2;s++)key[s]=slots[s].loaded && slots[s].tables &&
        (actor_on_pack(s) || (slots[s].generation==tekken3_guest_moves_generation(s) && !native_on_t3_moves(s)))?
        slots[s].generation:0;
    /* What the engine reads now, from its code: a save state brings its own. */
    uint32_t high=psx_mod_read_word(0x8002d7ac),low=psx_mod_read_word(0x8002d7b4);
    uint32_t engine=(high<<16)+(uint32_t)(int16_t)low;
    int on_copy=engine && (engine==merged_buf[0] || engine==merged_buf[1]);
    if(on_copy && engine==merged_buf[merged_side] && key[0]==installed[0] && key[1]==installed[1])return;
    const GuestCombat *first=key[0]?&slots[0]:key[1]?&slots[1]:NULL;
    if(!first) {
        /* Nobody on TTT1 moves: the engine reads Tekken 3's tables again,
         * not the last fight's copy (B129). */
        installed[0]=installed[1]=0;
        if(!on_copy)return;
        patch_bases(T3_EVENTS,T3_ROWS,T3_COUNTERS);
        push_table=T3_PUSH;
        LOG_INFO("reaction tables back to Tekken 3's");
        return;
    }
    /* The copy the engine does not read: the one it reads stays whole for
     * the fighters already hit. */
    unsigned side=on_copy?engine!=merged_buf[0]?0:1:merged_side;
    if(!merged_buf[side] && !(merged_buf[side]=psx_mod_alloc_guest_memory(MERGED_BYTES,16)))return;
    if(!merged_events && !(merged_events=psx_mod_alloc_guest_memory(EVENT_BYTES,16)))return;
    uint32_t merged=merged_buf[side];
    unsigned rows=NATIVE_ROWS,push=NATIVE_PUSH,counters=NATIVE_COUNTERS;
    for(unsigned s=0;s<2;s++) {
        rx_shift[s]=rows-NATIVE_ROWS;push_shift[s]=push-NATIVE_PUSH;counter_shift[s]=counters-NATIVE_COUNTERS;
        if(!key[s])continue;
        rows+=slots[s].nr-NATIVE_ROWS;push+=slots[s].np-NATIVE_PUSH;counters+=slots[s].nc-NATIVE_COUNTERS;
    }
    if(rows*42+push+counters*4>MERGED_BYTES){LOG_ERROR("merged reaction tables too large");return;}
    uint32_t row_at=merged,push_base=merged+rows*42,counter_base=push_base+push;
    uint32_t push_at=push_base,counter_at=counter_base;
    const unsigned char *native=first->tables;
    for(unsigned i=0;i<NATIVE_ROWS*42;i++)psx_mod_write_byte(row_at++,native[i]);
    for(unsigned i=0;i<NATIVE_PUSH;i++)psx_mod_write_byte(push_at++,native[first->nr*42+i]);
    for(unsigned i=0;i<NATIVE_COUNTERS*4;i++)psx_mod_write_byte(counter_at++,native[first->nr*42+first->np+i]);
    for(unsigned s=0;s<2;s++) {
        if(!key[s])continue;
        const GuestCombat *c=&slots[s];
        const unsigned char *t=c->tables;
        for(unsigned i=NATIVE_ROWS;i<c->nr;i++)for(unsigned k=0;k<21;k++) {
            unsigned v=ttt1_pack_half(t+i*42+k*2);
            /* Halfwords 15, 17, 19, 20: pushback offsets, in halfwords. */
            if((k==15 || k==17 || k==19 || k==20) && v*2>=NATIVE_PUSH)v+=push_shift[s]/2;
            psx_mod_write_half(row_at,(uint16_t)v);row_at+=2;
        }
        for(unsigned i=NATIVE_PUSH;i<c->np;i++)psx_mod_write_byte(push_at++,t[c->nr*42+i]);
        for(unsigned i=NATIVE_COUNTERS;i<c->nc;i++) {
            unsigned rx=ttt1_pack_half(t+c->nr*42+c->np+i*4),threshold=ttt1_pack_half(t+c->nr*42+c->np+i*4+2);
            if(rx>=NATIVE_ROWS)rx+=rx_shift[s];
            psx_mod_write_half(counter_at,(uint16_t)rx);psx_mod_write_half(counter_at+2,(uint16_t)threshold);counter_at+=4;
        }
    }
    /* Event scripts: native IDs below 470, then each guest's by TTT1 script
     * ID (a shared ID names the same script, the first slot's is kept), then
     * those of a pack left at a switch that the others lack: its records
     * still play on the opponent (B147). */
    uint32_t cursor=merged_events+4096*4;
    psx_mod_write_word(cursor,0);
    for(unsigned i=0;i<4096;i++)psx_mod_write_word(merged_events+i*4,i<470?psx_mod_read_word(0x800971f8+i*4):cursor);
    cursor+=4;
    for(unsigned k=0;k<4;k++) {
        unsigned s=k&1;
        if(k<2?!key[s]:!retired_records[s])continue;
        const GuestCombat *g=k<2?&slots[s]:&retired[s];
        const unsigned char *e=g->events;
        for(unsigned i=0;e && i<g->event_bytes;) {
            unsigned id=tekken3_rd32(e+i),ne=tekken3_rd32(e+i+4);i+=8;
            if(psx_mod_read_word(merged_events+id*4)==merged_events+4096*4 &&
               cursor+ne*4<=merged_events+EVENT_BYTES) {
                psx_mod_write_word(merged_events+id*4,cursor);
                for(unsigned k=0;k<ne;k++)psx_mod_write_word(cursor+k*4,tekken3_rd32(e+i+k*4));
                cursor+=ne*4;
            }
            i+=ne*4;
        }
    }
    patch_bases(merged_events,merged,counter_base);
    push_table=push_base;merged_side=side;
    installed[0]=key[0];installed[1]=key[1];
    LOG_INFO("reaction tables merged: %u rows, %u pushback bytes, %u counters (%s%s%s)",
            rows,push,counters,key[0]?tekken3_guest_name_for(0):"",key[0]&&key[1]?" + ":"",key[1]?tekken3_guest_name_for(1):"");
}
/* Reaction destinations are engine entries even when the record sits in the
 * character's bank: being thrown by Paul plays a victim clip stored with Jin.
 * Keep the aliases named by the 633 native reaction rows (0x80010CE8) and by
 * the paired-reaction list (0x800174C4), and what they lead to (+16, and a
 * terminal cancel 0xC000), but never follow into an entry the guest already
 * plays itself: that would reach the donor's attacks. */
static void keep_native_reactions(const GuestCombat *c,uint32_t aliases,uint32_t missing,unsigned char keep[4023]) {
    static uint16_t pending[4023];unsigned head=0,tail=0;
    memset(keep,0,4023);
    for(unsigned i=0;i<NATIVE_ROWS;i++)for(unsigned k=0;k<14;k++) {
        unsigned alias=psx_mod_read_half(0x80010ce8+i*42+k*2);
        if(alias<4023 && !keep[alias]){keep[alias]=1;pending[tail++]=(uint16_t)alias;}
    }
    for(uint32_t at=0x800174c4;at<0x800177dc;at+=2) {
        unsigned alias=psx_mod_read_half(at);
        if(alias<4023 && !keep[alias]){keep[alias]=1;pending[tail++]=(uint16_t)alias;}
    }
    while(head<tail) {
        unsigned alias=pending[head++];
        if(c->native_aliases[alias])continue;
        uint32_t record=psx_mod_read_word(aliases+alias*4);
        if(record==missing || record<0x80010000 || record>0x801fffc8)continue;
        unsigned next=psx_mod_read_half(record+16);
        if(next<4023 && !keep[next]){keep[next]=1;pending[tail++]=(uint16_t)next;}
        uint32_t cancel=psx_mod_read_word(record+12);
        for(unsigned i=0;i<1024 && cancel>=0x80010000 && cancel<=0x801ffff4;i++,cancel+=12) {
            unsigned command=psx_mod_read_half(cancel);
            if(command==0xc00d)break;          /* end of a shared cancel subroutine */
            if(command!=0xc000)continue;
            next=psx_mod_read_half(cancel+6);
            if(next<4023 && !keep[next]){keep[next]=1;pending[tail++]=(uint16_t)next;}
            break;
        }
    }
}
/* True Ogre's 1+2 breath on Gon (B120, GH#170). Gon breathes fire himself:
 * in T3 he takes a scratch. The breath 0x137 opens on an automatic rule
 * (command 0x0010, frames 1..10) towards 0xF7A when the opponent's move key
 * is Gon's (key test 0x42 = 0x2F + 19, cancel_next 0x8002DE24): the same
 * breath, for 1 damage and reaction row 0x220 (Gon's 0xA57, then his
 * stance). TTT1 has no Gon: its breath (Hell's Flame, active on 0x137's
 * frames 58..126) burnt him for 39 and floored him. The pack's breath takes
 * T3's rule first, towards a copy of itself with 0xF7A's damage and
 * reaction, which alias 0xF7A names. T3 always enters 0x137 at frame 1;
 * the pack enters its breath at frame 12 from the rising states (records
 * 492..517), so the rule holds up to the frame before the flames. The
 * other breath (0x16E, d/f+1+2) has no such rule: it passes over Gon in
 * both games. */
enum { T3_BREATH=0x137 };
static void gon_breath_rule(unsigned player) {
    const GuestCombat *c=&slots[player];
    PlayerCombat *p=&players[player];
    if(tekken3_player(player)->kept_native!=TEKKEN3_T3_TRUE_OGRE)return;
    uint32_t breath=psx_mod_read_word(p->original_alias+T3_BREATH*4),rule=0;
    if(breath<0x80010000 || breath>0x801fffc8)return;
    uint32_t list=psx_mod_read_word(breath+12);
    for(unsigned k=0;k<64 && list>=0x80010000 && list<=0x801ffff4;k++,list+=12) {
        unsigned command=psx_mod_read_half(list),key=psx_mod_read_byte(list+2);
        if(command==0xc000)break;
        if(command==0x10 && key>=0x2f && key<0x46){rule=list;break;}  /* the opponent's key */
    }
    unsigned target=rule?psx_mod_read_half(rule+6):4023;
    uint32_t scratch=target<4023?psx_mod_read_word(p->original_alias+target*4):0;
    if(scratch<0x80010000 || scratch>0x801fffc8)return;
    for(unsigned i=0;i<c->count;i++) {
        uint32_t dst=p->records+i*56,own=psx_mod_read_word(dst+12);
        if(psx_mod_read_byte(psx_mod_read_word(dst+40))!=EFFECT_FIRE_LIMB ||
           psx_mod_read_byte(dst+45)!=psx_mod_read_byte(breath+45) || psx_mod_read_byte(dst+46)!=psx_mod_read_byte(breath+46))continue;
        unsigned n=1;
        while(n<1024 && psx_mod_read_half(own+(n-1)*12)!=0xc000)n++;
        if(!p->gon_breath)p->gon_breath=tekken3_guest_pool_alloc(player,56,16);
        if(p->gon_rule_room<n+1){p->gon_rules=tekken3_guest_pool_alloc(player,(n+1)*12,4);p->gon_rule_room=p->gon_rules?n+1:0;}
        if(!p->gon_breath || !p->gon_rules)return;
        for(unsigned j=0;j<56;j+=4)psx_mod_write_word(p->gon_breath+j,psx_mod_read_word(dst+j));
        psx_mod_write_half(p->gon_breath+0x14,psx_mod_read_half(scratch+0x14));    /* damage */
        psx_mod_write_byte(p->gon_breath+0x2c,psx_mod_read_byte(scratch+0x2c));    /* hitstun */
        psx_mod_write_half(p->gon_breath+0x32,psx_mod_read_half(scratch+0x32));    /* reaction row */
        psx_mod_write_half(p->gon_breath+0x34,psx_mod_read_half(scratch+0x34));    /* counter index */
        for(unsigned j=0;j<12;j+=4)psx_mod_write_word(p->gon_rules+j,psx_mod_read_word(rule+j));
        unsigned last=psx_mod_read_byte(dst+45)-1u;
        if(last>psx_mod_read_byte(rule+10) && last<255)psx_mod_write_byte(p->gon_rules+10,(unsigned char)last);
        for(unsigned j=0;j<n*12;j+=4)psx_mod_write_word(p->gon_rules+12+j,psx_mod_read_word(own+j));
        psx_mod_write_word(dst+12,p->gon_rules);
        psx_mod_write_word(p->alias_table+target*4,p->gon_breath);
        LOG_INFO("%s, P%u breath record %u takes T3's rule on Gon (0x%X -> 0x%X, %d damage)",
                tekken3_guest_name_for(player),player+1,i,T3_BREATH,target,(int16_t)psx_mod_read_half(scratch+0x14));
        return;
    }
}
static int ready(unsigned player) {
    /* One-off diagnostic, trace topic guest-why (TEKKEN3_GUEST_WHY=1): says WHICH check refuses.
     * load_combat() has several silent exits. */
    if(tekken3_trace_on(TEKKEN3_TRACE_GUEST_WHY)) {
        static int said[2];
        if(!said[player]) {
            unsigned mode=tekken3_player_read(player,TEKKEN3_READ_ACTOR)->motion_mode;
            int lc=load_combat(player);
            uint32_t slot=0x800adc20+player*4,base=psx_mod_read_word(slot);
            said[player]=1;
            LOG_TRACE(TEKKEN3_TRACE_GUEST_WHY,"%s, why P%u: motion_mode=%u load_combat=%d "
                    "slot=%08X base=%08X mot0=%08X",
                    tekken3_guest_name_for(player),player+1,mode,lc,slot,base,base?psx_mod_read_word(base):0);
        }
    }
    if(player>1 || !actor_on_pack(player) || !load_combat(player))return 0;
    install_tables();
    GuestCombat *c=&slots[player];
    PlayerCombat *p=&players[player];
    const unsigned other=1-player;
    uint32_t other_records=slots[other].loaded?players[other].records:0;
    uint32_t slot=0x800adc20+player*4,base=psx_mod_read_word(slot);
    if(base==p->header)base=p->native_base;
    /* A move header: 1, then its key - Jin's 9 under a guest, the native's
     * own (0..18) under a native on its TTT1 moves. */
    unsigned header=base>=0x80010000 && base<=0x801f0000?psx_mod_read_word(base)&0xffff:0;
    if((header&255)!=1 || (tekken3_player_read(player,TEKKEN3_READ_ACTOR)->motion_mode==4?
                           header>>8>TEKKEN3_KEY_SHARED_LAST:header>>8!=TEKKEN3_T3_JIN))return 0;
    uint32_t common=psx_mod_read_word(0x800adc28);
    if(base!=p->native_base || psx_mod_read_word(slot)!=p->header || common!=p->native_common ||
       psx_mod_read_word(base+8)!=p->source || psx_mod_read_word(base+12)!=p->original_alias ||
       p->generation!=c->generation || p->rx_shift!=rx_shift[player] ||
       p->counter_shift!=counter_shift[player] || p->other_records!=other_records ||
       p->other_generation!=slots[other].generation || p->links!=alias_links) {
        uint32_t source=psx_mod_read_word(base+8);
        p->original_alias=psx_mod_read_word(base+12);
        /* The word before the table is read too: alias -1. A fighter knocked
         * out in the same frame as its opponent, the opponent decided first
         * (fighters_move_decide, 0x800451B8), gets no hit reaction (the
         * opponent's +0xB7 is 1 after its KO move): fighter_move_decide
         * (0x80045248) then tests the record of its next move, still -1,
         * and starts the KO collapse 0xD66 when that record is a standing
         * one. Tekken 3's table has 0 before it, a record that passes: both
         * fighters fall together. Whatever the guest pool held there kept
         * the fighter on its own move to its end, the collapse a second
         * late (B180, GH#230): the same word as Tekken 3's goes there. */
        if(!p->alias_table) {
            uint32_t table=tekken3_guest_pool_alloc(player,16+ALIAS_ENTRIES*4,16);
            p->alias_table=table?table+16:0;
        }
        if(!p->header)p->header=tekken3_guest_pool_alloc(player,64,16);
        if(!p->records)p->records=tekken3_guest_pool_alloc(player,c->count*56,16);
        if(!p->hit_bones)p->hit_bones=tekken3_guest_pool_alloc(player,c->count*8,16);
        if(!p->alias_table || !p->header || !p->records || !p->hit_bones)return 0;
        psx_mod_write_word(p->alias_table-4,psx_mod_read_word(p->original_alias-4));
        for(unsigned i=0;i<64;i+=4)psx_mod_write_word(p->header+i,psx_mod_read_word(base+i));
        uint32_t idle=p->records+c->neutral*56;
        unsigned native_count=psx_mod_read_word(base)>>16;
        static unsigned char keep[4023];
        keep_native_reactions(c,p->original_alias,source-56,keep);
        for(unsigned i=0;i<ALIAS_ENTRIES;i++)psx_mod_write_word(p->alias_table+i*4,idle);
        for(unsigned i=0;i<4023;i++) {
            uint32_t original=psx_mod_read_word(p->original_alias+i*4);
            /* Shared engine reactions remain available, and so do the
             * reactions stored in the Jin cache. Its other moves (attacks)
             * must never animate the guest. */
            if(original>=source && original<source+native_count*56 && !keep[i])continue;
            if(original==source-56)continue; /* native missing-alias record */
            psx_mod_write_word(p->alias_table+i*4,original);
        }
        for(unsigned i=0;i<c->count;i++) {
            uint32_t dst=p->records+i*56;
            for(unsigned j=0;j<56;j+=4)psx_mod_write_word(dst+j,psx_mod_read_word(c->guest+c->records+i*56+j));
            /* Reaction row (high half of +48) and counter index (+52) in the
             * merged tables. */
            uint32_t reaction=psx_mod_read_word(dst+48);
            if((reaction>>16)>=NATIVE_ROWS)reaction+=rx_shift[player]<<16;
            psx_mod_write_word(dst+48,reaction);
            uint32_t counter=psx_mod_read_word(dst+52);
            if(counter>=NATIVE_COUNTERS)psx_mod_write_word(dst+52,counter+counter_shift[player]);
            uint32_t limbs=tekken3_rd32(c->data+c->records+i*56+40);
            if(!p->lasers)p->lasers=calloc(c->count,1);
            /* A first limb of 24 or more sends T3's hit test (80047BBC) to
             * the effect-object capsules used by True Ogre's fire breath,
             * so the laser's actor capsule would never be tested. Keep the
             * beam type aside and give the engine an ordinary limb: the
             * sweep wrapper replaces its capsule with the beam anyway. */
            /* True Ogre on his TTT1 moves: TTT1 breathes his fire through
             * the laser's virtual limb 24, T3 through its own effect limb 24
             * (0x8006F0F4 each active frame, then the effect-object capsules):
             * the engine's flames, their hit and sound, on his T3 model. */
            int fire=(limbs&255)==TTT1_PACK_LASER_LIMB &&
                     tekken3_player(player)->kept_native==TEKKEN3_T3_TRUE_OGRE;
            if(p->lasers)p->lasers[i]=(limbs&255)==TTT1_PACK_LASER_LIMB && !fire?(limbs>>8&255)|0x80:0;
            if(fire)limbs=(limbs&~0xffffu)|EFFECT_FIRE_LIMB;
            else if((limbs&255)==TTT1_PACK_LASER_LIMB)limbs=(limbs&~255u)|17;
            /* The mist: the engine's own cloud, its hit and its sound. */
            else if((limbs&255)==TTT1_PACK_MIST_LIMB)limbs=(limbs&~255u)|EFFECT_MIST_LIMB;
            /* Blade points, and the one under the left foot: kept aside for the
             * capsules, the hand or the foot for the engine (the same reason as the laser). */
            if(!p->blades)p->blades=calloc(c->count,4);
            int blade=0;
            for(unsigned k=0;k<4;k++) {
                unsigned b=limbs>>(8*k)&255;
                if(b==TTT1_PACK_BLADE_MID || b==TTT1_PACK_BLADE_TIP){blade=1;limbs=(limbs&~(255u<<(8*k)))|BLADE_BONE<<(8*k);}
                if(b==TTT1_PACK_UNDER_LEFT_FOOT){blade=1;limbs=(limbs&~(255u<<(8*k)))|LEFT_FOOT<<(8*k);}
            }
            if(p->blades)p->blades[i]=blade?tekken3_rd32(c->data+c->records+i*56+40):0;
            psx_mod_write_word(p->hit_bones+i*8,limbs);
            psx_mod_write_word(p->hit_bones+i*8+4,0);
            psx_mod_write_word(dst+40,p->hit_bones+i*8);
            psx_mod_write_word(p->alias_table+(slot_base(player)+i)*4,dst);
        }
        /* The other player's guest moves too, for the reactions it plays on
         * this fighter (a throw's victim). */
        if(other_records)for(unsigned i=0;i<slots[other].count;i++)
            psx_mod_write_word(p->alias_table+(slot_base(other)+i)*4,other_records+i*56);
        psx_mod_write_word(p->alias_table+3*4,p->records+c->neutral*56);
        for(unsigned i=0;i<4023;i++)if(c->native_aliases[i]) {
            unsigned index=c->native_aliases[i]==3?c->neutral:c->native_aliases[i]-SLOT_BASE;
            psx_mod_write_word(p->alias_table+i*4,p->records+index*56);
        }
        gon_breath_rule(player);
        psx_mod_write_word(p->header+12,p->alias_table);
        /* A guest's moves go by key 23; a native on its TTT1 moves and Devil
         * Jin keep their own key, which the other fighter's rules test. */
        if(tekken3_ttt1_roster_enabled() && tekken3_player_guest_fights(tekken3_player_read(player,TEKKEN3_READ_ACTOR)))
            psx_mod_write_byte(p->header+1,TEKKEN3_KEY_GUEST);
        /* Native cache headers may be shared by two actors. Keep them intact. */
        psx_mod_write_word(slot,p->header);
        p->native_base=base;p->native_common=common;p->source=source;
        p->generation=c->generation;p->rx_shift=rx_shift[player];p->counter_shift=counter_shift[player];
        p->other_records=other_records;p->other_generation=slots[other].generation;p->links=alias_links;
        LOG_INFO("%s, installed P%u alias table, original=%08X custom=%08X records=%08X",
                tekken3_guest_name_for(player),player+1,p->original_alias,p->alias_table,p->records);
    }
    /* The shared T3 move keys are 0..18; a guest opponent (native key 23)
     * has its own TTT1 key. Console-only fighters have no arcade key.
     * Panda/Tiger use their existing shared move headers, just as the native
     * hit resolver does. */
    unsigned source_key=tekken3_player(other)->rules_key;
    for(unsigned i=0;i<c->dynamic_count;i++) {
        uint32_t address=p->records+c->dynamic_hits[i].record*56+48;
        unsigned row=source_key<32 && (c->dynamic_hits[i].mask&(1u<<source_key))?
                    c->dynamic_hits[i].alternate:c->dynamic_hits[i].normal;
        /* Low half: reaction row. High half: damage + 1 when it depends on
         * the opponent too (0 in older packs: the record keeps its own). */
        unsigned rx=row&65535,damage=row>>16;
        if(rx>=NATIVE_ROWS)rx+=rx_shift[player];
        psx_mod_write_word(address,(psx_mod_read_word(address)&65535)|(rx<<16));
        if(damage)psx_mod_write_half(address-48+20,damage-1);
    }
    return 1;
}
/* Round start (0x8002A914), where T3 draws Mokujin's moveset (0x8002AA54).
 * A guest with donors (Tetsujin) draws one here, Unknown takes her own back
 * (tekken3_guest_draw_moveset), and their moves are rebuilt
 * before the routine puts the fighters back in their stance. Only on entry:
 * a sliced call resumes through this wrapper with pc at the resume point. */
void tekken3_ttt1_sfx_round_start(void);
void __wrap_func_8002A914(CPUState *cpu) {
    if((cpu->pc==0 || cpu->pc==0x8002a914) && tekken3_ttt1_roster_enabled())
        for(unsigned p=0;p<2;p++)if(tekken3_guest_draw_moveset(p))ready(p);
    /* B174: T3 reads Down for Mokujin's wood in this routine (0x8002AA44):
     * the same for Tetsujin's metal (tekken3_ttt1_sfx.c). */
    if(cpu->pc==0 || cpu->pc==0x8002a914)tekken3_ttt1_sfx_round_start();
    __real_func_8002A914(cpu);
}
/* As a fight loads (0x8006A158), 0x8002D07C links the two players' alias
 * tables: an alias missing from one fighter's file takes the other's record
 * (reactions stored with the attacker: Paul hit by Bryan's d/f+4 plays
 * 0xAD6, a record of Bryan's file). Each player's table is the one its slot
 * header (0x800ADC20 + 4 * player) names. A custom table is a copy of that
 * table, made by ready(); the routine is sliced over frames, and a copy made
 * between two slices kept the links of the fighter before: in Team Battle,
 * Paul on his TTT1 moves facing Mokujin after Angel played Jin's file's
 * record there, cut to his stance at once (B81). The links go to the native
 * tables, the custom ones are copied again once the routine has returned. */
void __wrap_func_8002D07C(CPUState *cpu) {
    static uint32_t caller;
    TEKKEN3_KEEP_HERE("combat.alias_link.caller",caller);
    uint32_t custom[2]={0,0};
    if(cpu->pc==0 || cpu->pc==0x8002d07c) {
        caller=cpu->gpr[31];
        for(unsigned p=0;p<2;p++) {
            uint32_t slot=0x800adc20+p*4;
            if(players[p].header && psx_mod_read_word(slot)==players[p].header) {
                custom[p]=players[p].header;psx_mod_write_word(slot,players[p].native_base);
            }
        }
    }
    __real_func_8002D07C(cpu);
    for(unsigned p=0;p<2;p++)if(custom[p])psx_mod_write_word(0x800adc20+p*4,custom[p]);
    if(caller && cpu->pc==caller){caller=0;alias_links++;}
}
/* Moves of a fighter on its Tekken 3 moves (actor +0xA0) and their TTT1
 * alias, for the on-hit rules that name an opponent's move (condition 74) or
 * a TTT1 group of clips (75). The standard throws, 1+3 and 2+4 (T3 0xAE8 /
 * 0xAEC, TTT1 0xEDC / 0xEE0), are in TTT1's group 0x19C, which Tekken 3
 * lacks: Anna's Chaos Judgement (records 303 / 304, aliases 0x539 / 0x53A,
 * Unknown's in her style alike) parries them there, the only such rule of
 * the 72 packs (B90). */
static const struct { uint16_t ttt1,t3; } t3_twins[]={
    {0x125,0xf7},{0x45a,0x351},{0x47f,0x36f},{0xb56,0x85d},{0xedc,0xae8},{0xee0,0xaec},
};
static unsigned t3_twin(unsigned ttt1) {
    for(unsigned i=0;i<sizeof t3_twins/sizeof *t3_twins;i++)if(t3_twins[i].ttt1==ttt1)return t3_twins[i].t3;
    return 0xffff;
}
/* Whether the fighter on Tekken 3 moves whose clip is anim plays the twin of
 * a move of group g: that move's TTT1 clip in the pack of slot s. */
static int t3_move_in_group(unsigned s,const ContactGroup *g,uint32_t anim) {
    for(unsigned p=0;p<2;p++) {
        uint32_t actor=tekken3_actor(p),record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);
        if(!record || record_owner(record)>=0 || psx_mod_read_word(record)!=anim)continue;
        unsigned move=psx_mod_read_half(actor+0xa0);
        for(unsigned t=0;t<sizeof t3_twins/sizeof *t3_twins;t++) {
            uint32_t source=t3_twins[t].t3==move?slots[s].source_aliases[t3_twins[t].ttt1]:0;
            for(unsigned i=0;source && i<slots[s].count;i++)if(tekken3_rd32(slots[s].data+36+i*16)==source) {
                unsigned clip=tekken3_rd32(slots[s].data+32+i*16);
                for(unsigned k=0;k<g->count;k++)if(g->clips[k]==clip)return 1;
            }
        }
    }
    return 0;
}
void __wrap_func_8002D264(CPUState *cpu) {
    unsigned param=(uint16_t)cpu->gpr[5];
    if((cpu->pc==0 || cpu->pc==0x8002d264) && (slots[0].loaded || slots[1].loaded) && (param&0x4000)) {
        /* Contact groups are TTT1's global motion lists: the same source ID
         * names the same group in every guest's pack. */
        const ContactGroup *g=NULL;
        unsigned owner=0;
        for(unsigned s=0;s<2 && !g;s++)if(slots[s].loaded)
            for(unsigned i=0;i<slots[s].group_count;i++)if(slots[s].groups[i].source==(param&0x3fff)){g=&slots[s].groups[i];owner=s;}
        if(g) {
            /* The packs left at a switch too: their clips still play on the
             * opponent (B147), as pose() finds them. */
            for(unsigned k=0;k<4;k++) {
                const GuestCombat *pk=k<2?&slots[k]:&retired[k-2];
                if(pk->loaded)for(unsigned i=0;i<pk->count;i++)if(pk->clip_addresses[i]==cpu->gpr[4]) {
                    unsigned clip=tekken3_rd32(pk->data+32+i*16),match=0;
                    for(unsigned n=0;n<g->count;n++)if(g->clips[n]==clip)match=1;
                    cpu->gpr[2]=match;cpu->pc=cpu->gpr[31];return;
                }
            }
            if(g->native==0xffff){cpu->gpr[2]=t3_move_in_group(owner,g,cpu->gpr[4]);cpu->pc=cpu->gpr[31];return;}
            cpu->gpr[5]=g->native;
        } else {cpu->gpr[2]=0;cpu->pc=cpu->gpr[31];return;}
    }
    __real_func_8002D264(cpu);
}
void __wrap_func_8002E8D0(CPUState *cpu) {
    if((cpu->pc==0 || cpu->pc==0x8002e8d0) && (slots[0].loaded || slots[1].loaded) &&
       psx_mod_read_byte(cpu->gpr[4]+3)==74 && (psx_mod_read_half(cpu->gpr[4]+4)&0x8000)) {
        unsigned alias=psx_mod_read_half(cpu->gpr[4]+4)&0x7fff,match=0;
        uint32_t defender=cpu->gpr[5],attacker=cpu->gpr[6],record=psx_mod_read_word(attacker+TEKKEN3_ACTOR_MOVE);
        int owner=record_owner(record);
        if(owner>=0) {
            unsigned i=(record-players[owner].records)/56;
            match=alias<5515 && slots[owner].source_aliases[alias]==tekken3_rd32(slots[owner].data+36+i*16);
        }
        unsigned native=t3_twin(alias);
        if(native!=0xffff && psx_mod_read_half(attacker+0xa0)==native)match=1;
        match=match && (int16_t)psx_mod_read_half(defender+0x30)<0x2aaa &&
                       (int16_t)psx_mod_read_half(attacker+0x30)<0x2aaa;
        cpu->gpr[2]=match;cpu->pc=cpu->gpr[31];return;
    }
    __real_func_8002E8D0(cpu);
}
/* 0x8002D8B4 (a0 a fighter hit this frame, +0xCE; a1 its opponent as
 * 0x80045C18 names it) reads the on-hit rules of the fighter's record
 * (0x8002E708, conditions 69..75: the opponent's move or clip). For a fighter
 * hit during its move that opponent is the slot in +0x22, which the engine
 * copies from the hit record only as the damage is applied, after this pass:
 * the attacker of the hit before, and player 1 itself until it is first hit.
 * Player 1's Chaos Judgement then looked for a throw in its own clip and
 * never parried (B90); player 2's slot 0 was right by chance. TTT1
 * (0x800FC654 -> 0x80101794) passes the other fighter. A fighter on a TTT1
 * pack gets the attacker of its hit record in use (+0x13C, two of 0x2C
 * bytes: attacker +0x20, in use +0x21); one on its Tekken 3 moves keeps the
 * engine's way.
 *
 * When a rule takes, the engine starts its move, drops the hit and clears
 * the attacker's "has already hit" marks (+0x83, one per slot): right for a
 * reversal, which grabs the attacker, but an attack parried without a grab
 * hits again on its next active frame. A pack says which of its records
 * end the attack they were entered on (the record's spare byte +0x2F, bit
 * 0x40: a parry's block pose): the attacker's mark for this fighter is set
 * again, its "connected" marks stay cleared.
 *
 * A Dark Resurrection parry may also put the attacker in a move of the pack
 * (its OPMV rows: the punch turned aside carries him off balance). There the
 * change is made as the parry takes: the move is queued for the attacker as
 * the engine queues a fighter's (0x8002D7B4), from its first frame, his
 * facing kept (transition 6), in the place of anything he had queued. The
 * answer is a strike and does its own damage: the engine's rule for a parry
 * (half the parried attack's and 25, +0xEA) is a reversal's there. */
enum { ACTOR_MOVE_FRAME=0x198, ACTOR_TRANSITION=0x19a, ACTOR_FORCED_DAMAGE=0xea };
static void parried_attacker(unsigned player,uint32_t actor,uint32_t attacker,uint32_t from,uint32_t to) {
    const GuestCombat *c=&slots[player];
    uint32_t base=players[player].records,limbs=psx_mod_read_word(attacker+TEKKEN3_ACTOR_MOVE);
    if(!c->parried_count || !limbs || !(limbs=psx_mod_read_word(limbs+40)))return;
    for(unsigned i=0;i<c->parried_count;i++) {
        if(from!=base+c->parried[i].from*56u || to!=base+c->parried[i].to*56u)continue;
        unsigned k=0;
        while(k<4 && psx_mod_read_byte(limbs+k)!=c->parried[i].limb)k++;
        if(k==4)continue;
        psx_mod_write_half(attacker+0x1a0,slot_base(player)+c->parried[i].attacker);
        psx_mod_write_word(attacker+0x1a4,base+c->parried[i].attacker*56u);
        psx_mod_write_half(attacker+ACTOR_MOVE_FRAME,1);
        psx_mod_write_half(attacker+ACTOR_TRANSITION,6);
        psx_mod_write_half(attacker+0x19c,0);psx_mod_write_half(attacker+0x19e,0);
        psx_mod_write_half(actor+ACTOR_FORCED_DAMAGE,0);
        return;
    }
}
void __wrap_func_8002D8B4(CPUState *cpu) {
    /* The routine can be left and entered again before it returns: what it was
     * called with is kept until it is back at its caller. */
    static struct { uint32_t caller,actor,attacker; } call;
    TEKKEN3_KEEP_HERE("combat.hit.call",call);
    uint32_t actor=cpu->gpr[4];
    unsigned player=actor==TEKKEN3_ACTOR1;
    if(cpu->pc==0 || cpu->pc==0x8002d8b4) {
        call.caller=0;
        if(actor==tekken3_actor(player) && psx_mod_read_byte(actor+0xce) &&
           record_owner(psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE))==(int)player) {
            for(unsigned i=0;i<2;i++)if(psx_mod_read_byte(actor+0x13c+i*0x2c+0x21)) {
                unsigned slot=psx_mod_read_byte(actor+0x13c+i*0x2c+0x20);
                if(slot<3)cpu->gpr[5]=tekken3_actor(slot);
                break;
            }
            call.caller=cpu->gpr[31];call.actor=actor;call.attacker=cpu->gpr[5];
        }
    }
    __real_func_8002D8B4(cpu);
    if(call.caller && cpu->pc==call.caller) {
        actor=call.actor;player=actor==TEKKEN3_ACTOR1;
        uint32_t attacker=call.attacker;
        call.caller=0;
        if(!psx_mod_read_byte(actor+0xce)) {
            /* The rule took: +0xCE is cleared and +0x1A4 is the move it queued. */
            uint32_t queued=psx_mod_read_word(actor+0x1a4);
            unsigned slot=psx_mod_read_byte(actor+0x1e);
            if(record_owner(queued)==(int)player && slot<3 &&
               attacker>=TEKKEN3_ACTOR0 && attacker<TEKKEN3_ACTOR0+3*TEKKEN3_ACTOR_SIZE && (attacker-TEKKEN3_ACTOR0)%TEKKEN3_ACTOR_SIZE==0) {
                if(psx_mod_read_byte(queued+0x2f)&0x40)psx_mod_write_byte(attacker+0x83+slot,1);
                parried_attacker(player,actor,attacker,psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE),queued);
            }
        }
    }
}
/* TTT1 lasers (Devil / Angel). Their hit ends on a virtual limb 24 that the
 * arcade's laser routine (80116F8C / 8011707C) places at the tip of a beam:
 * it starts at the head plus an offset and grows every frame from the first
 * frame of the move's active window (length 0 on that frame: t of
 * func_80117544 and the others in the arcade's C, measured image by image
 * by tools/ttt1_laser_frames.lua), then slides along the floor (the tip
 * stops at y = 0, 801171A8). The arcade picks the beam by move ID
 * (80116C1C) and builds it in the fighter's yaw alone (+0x28, recomputed
 * every frame), with no bone matrix: T3's facing +0x2C is the same angle
 * (forward = sin, cos, as 8002A224 measures the angle to the opponent).
 * Offsets and steps measured in MAME (tools/data/ttt1_lasers.json), and
 * found again in the arcade routines. */
static const struct { int16_t fwd,up,step_fwd,step_down; } laser_beams[]={
    {0,0,0,0},
    {-49,170,199,0},      /* 1 Inferno (1+2): 0x1448, 80117544, 200 a frame */
    {99,160,101,110},     /* 2 Devil Blaster (3+4): 0x1449, 801177F8, 102 / 110 */
    /* 3 Reverse Devil Blaster (3+4, 3+4): 0x144B, the Blaster's routine. The
     * arcade's yaw is still the one before the flight over the opponent:
     * the beam goes back towards him while the model faces away. */
    {99,160,101,110},
    {40,170,290,-78},     /* 4 Air Inferno (u+1+2): 80117DD0, 300 a frame at 15 degrees up */
    /* 5 Sky sweep (clip 0xAE0088, 0x1292 / 0x1294): 80117AC0. Straight up
     * by 200 a frame for 9 frames (1 800), then the tip swings round the yaw
     * by 0x200 a frame between about +-0x3000, at a random length (0..1023)
     * on each horizontal axis (rand() twice: x = n1 sin, z = n2 cos). */
    {-140,160,0,-200},
    /* 6..11: DR's lasers, from the start of the head as Inferno; length and
     * elevation frame by frame from the record's first active frame (dr_beams). */
    {-49,170,0,0},
    {-49,170,0,0},
    {-49,170,0,0},
    {-49,170,0,0},
    {-49,170,0,0},
    {-49,170,0,0},
    /* 12, 13: Hellfire Blast swept by d or u held (Dv_beam_00L / R), its turns from the facing too. */
    {-49,170,0,0},
    {-49,170,0,0},
};
/* The beams of DR's lasers (types 6..), measured in PPSSPP, in T3 units (DR x 0.947): a DR character's
 * own, read with its engine data (src/tekken3_dr_engine.h, tekken3_dr_beam): none without one. */
enum { DR_BEAM_SHOWN=600 };    /* below that length the beam is not drawn yet */
/* The first frame of a beam's table: the record's first active one, or the table's own (a throw). */
static int beam_first(uint32_t record,unsigned type) {
    const Tekken3DrBeam *b=tekken3_dr_beam(type);
    if(b && b->from)return b->from;
    return psx_mod_read_byte(record+45);
}
/* Per player: the move the beam belongs to, its facing when it started
 * (the Reverse Blaster's), and the sky sweep's state, stepped once a frame. */
#define LASER_TURN (6.283185307179586/65536)  /* radians per unit of a 16-bit angle */
static struct { uint32_t record; int frame; uint16_t facing; int sweep,turning; uint32_t seed; int32_t dx,dz; } beams[2];
/* Beam ends in world space, v[0..2] start and v[3..5] tip; returns the
 * number of frames the beam has grown (0 before it appears). */
static int laser_ends(uint32_t actor,uint32_t record,unsigned type,int32_t v[6]) {
    if(!type || type>=sizeof laser_beams/sizeof *laser_beams)type=1;
    uint32_t head=actor+0x908+2*68;
    int32_t hx=(int32_t)psx_mod_read_word(head),hy=(int32_t)psx_mod_read_word(head+4),hz=(int32_t)psx_mod_read_word(head+8);
    int frame=(int)psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME),first=beam_first(record,type);
    int n=frame-first;if(n<0)n=0;
    unsigned p=actor!=TEKKEN3_ACTOR0;
    uint16_t facing=psx_mod_read_half(actor+0x2c);
    if(beams[p].record!=record || frame<beams[p].frame) {
        beams[p].record=record;beams[p].facing=facing;beams[p].sweep=0;beams[p].turning=0;
        beams[p].dx=beams[p].dz=0;beams[p].seed=0x5eed+p;beams[p].frame=-1;
    }
    /* The arcade's yaw does not move during the move; T3 keeps turning the
     * fighter to the opponent, and a beam on that facing followed whoever
     * side-stepped it. The direction is held from the beam's first frame
     * (the Reverse Blaster's from the start of the move). */
    if(type!=3 && n<=1)beams[p].facing=facing;
    facing=beams[p].facing;
    double yaw=facing*LASER_TURN;
    double fx=sin(yaw),fz=cos(yaw);
    double sx=hx+fx*laser_beams[type].fwd,sz=hz+fz*laser_beams[type].fwd,sy=hy-laser_beams[type].up;
    /* A costume that says where its beam leaves its head (.beam: the gem of a Dark
     * Resurrection forehead) starts there, carried by the head's bone as the head leans;
     * the arcade's fixed offset from the joint ended inside such a head. */
    int32_t own[3];
    if(tekken3_ttt1_beam_start(p,actor,own)) { sx=own[0];sy=own[1];sz=own[2]; }
    double ex=sx+fx*laser_beams[type].step_fwd*n,ez=sz+fz*laser_beams[type].step_fwd*n;
    double ey=sy+(double)laser_beams[type].step_down*n;
    const Tekken3DrBeam *db=tekken3_dr_beam(type);
    if(db) {
        unsigned i=(unsigned)n<db->n?(unsigned)n:db->n-1;
        double len=db->len[i],el=db->elev[i]*(3.141592653589793/1800);
        double bx=fx,bz=fz;
        if(db->az) {
            double a=yaw+db->az[i]*(3.141592653589793/1800);
            bx=sin(a);bz=cos(a);
        }
        ex=sx+bx*len*cos(el);ez=sz+bz*len*cos(el);ey=sy-len*sin(el);  /* y grows downwards */
        beams[p].frame=frame;
        if(ey>0)ey=0;
        v[0]=(int32_t)sx;v[1]=(int32_t)sy;v[2]=(int32_t)sz;v[3]=(int32_t)ex;v[4]=(int32_t)ey;v[5]=(int32_t)ez;
        return len>=DR_BEAM_SHOWN?n+1:0;
    }
    if(type==5) {
        if(frame!=beams[p].frame) {
            beams[p].frame=frame;
            if(n>9) {
                /* 80117BD0: swing, turning back past +-0x3000; lengths
                 * from the random generator, one per axis. */
                beams[p].sweep+=beams[p].turning?-0x200:0x200;
                if((uint16_t)(beams[p].sweep+0x2fff)>=0x5fff)beams[p].turning^=1;
                double a=(uint16_t)(facing+beams[p].sweep)*LASER_TURN;
                beams[p].seed=beams[p].seed*1103515245u+12345u;
                beams[p].dx=(int32_t)(((beams[p].seed>>16)&0x3ff)*sin(a));
                beams[p].seed=beams[p].seed*1103515245u+12345u;
                beams[p].dz=(int32_t)(((beams[p].seed>>16)&0x3ff)*cos(a));
            }
        }
        if(n>9)n=9;
        ex=sx+beams[p].dx;ez=sz+beams[p].dz;ey=sy-200.0*n;
    } else beams[p].frame=frame;
    if(ey>0)ey=0;                                   /* floor: the beam slides along it */
    v[0]=(int32_t)sx;v[1]=(int32_t)sy;v[2]=(int32_t)sz;v[3]=(int32_t)ex;v[4]=(int32_t)ey;v[5]=(int32_t)ez;
    return n;
}
static void laser_capsule(uint32_t actor,uint32_t record,unsigned type,uint32_t capsule) {
    int32_t v[6];laser_ends(actor,record,type,v);
    for(unsigned i=0;i<6;i++)psx_mod_write_word(capsule+i*4,(uint32_t)v[i]);
}
/* For the renderer: the visible beam of player p this frame, if its current
 * move is a laser, the beam has appeared and the active window has not
 * ended (func_80116B68 drops the beam on the first frame past it). */
/* For the round's end (src/tekken3_ttt1_sfx.c): player p, on a DR pack of moves (a DR character, Jin on
 * his DR moves, Mokujin on a DR draw: as its entrance, tekken3_dr_entrance), in its win pose, the
 * record an engine win alias (0xD67..0xD6A) names or the one its end goes to (record word +16): a
 * DR pose longer than a record goes on there (tools/psp/dr_pack.py CEREMONY_WHOLE). 1 while a record
 * follows or the frame is WIN_POSE_LEAD frames or more before the last, 2 past that (the round's end
 * goes on then: the screen cuts a few frames later, before the pose's end and the stance it goes to),
 * 0 out of a win pose. */
enum { WIN_POSE_LEAD=10 };
int tekken3_dr_win_posing(unsigned p) {
    if(p>1 || !tekken3_ttt1_moves(p) || !players[p].records)return 0;
    uint32_t actor=tekken3_actor(p),record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE),base=players[p].records;
    if(!tekken3_player(p)->kept_dr)return 0;
    if(record<base || record>=base+slots[p].count*56 || (record-base)%56)return 0;
    unsigned at=(record-base)/56,last=psx_mod_read_byte(record+24)-1;
    int before=psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME)+WIN_POSE_LEAD<last?1:2;
    for(unsigned a=0xd67;a<=0xd6a;a++) {
        unsigned pose=slots[p].native_aliases[a];
        if(pose<SLOT_BASE || pose-SLOT_BASE>=slots[p].count)continue;
        pose-=SLOT_BASE;
        unsigned next=psx_mod_read_half(base+pose*56+16);
        int rest=next>=slot_base(p) && next-slot_base(p)<slots[p].count?(int)(next-slot_base(p)):-1;
        if(at==pose)return rest>=0?1:before;
        if(rest>=0 && at==(unsigned)rest)return before;
    }
    return 0;
}
/* For the sounds (src/tekken3_ttt1_sfx.c): player p, on a Dark Resurrection moveset (pack prefix
 * <Name>-DR), in its round entrance, the record an engine entrance alias names (0 and 2, the poses
 * fighter_round_start_move draws). */
int tekken3_dr_entrance(unsigned p) {
    if(p>1 || !tekken3_ttt1_moves(p) || !players[p].records)return 0;
    if(!tekken3_player(p)->kept_dr)return 0;
    uint32_t actor=tekken3_actor(p),record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE),base=players[p].records;
    if(record<base || record>=base+slots[p].count*56 || (record-base)%56)return 0;
    unsigned at=(record-base)/56;
    for(unsigned a=0;a<=2;a+=2) {
        unsigned pose=slots[p].native_aliases[a];
        if(pose>=SLOT_BASE && pose-SLOT_BASE<slots[p].count && at==pose-SLOT_BASE)return 1;
    }
    return 0;
}
int tekken3_laser_beam(unsigned p,int32_t v[6],int *fade) {
    if(p>1 || !tekken3_ttt1_moves(p) || !players[p].records)return 0;
    uint32_t actor=tekken3_actor(p),record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE),base=players[p].records;
    if(record<base || record>=base+slots[p].count*56 || (record-base)%56)return 0;
    unsigned laser=players[p].lasers?players[p].lasers[(record-base)/56]:0;
    if(!laser)return 0;
    int frame=(int)psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME);
    unsigned type=laser&0x7f;
    int start=beam_first(record,type),last=psx_mod_read_byte(record+46);
    /* A DR beam DR stops drawing before the window's end (shown). */
    const Tekken3DrBeam *db=tekken3_dr_beam(type);
    if(db && db->shown)last=start+db->shown-1;
    if(frame>last || frame<start)return 0;
    /* The arcade's fade (80117280): 4096 at the start of the active window, 0 thirty frames
     * after its end; it scales the beam's colour and its width (80117354: 50 + 100 f units). */
    int span=last-start+30;
    if(span<1)span=1;
    *fade=(span-(frame-start))*4096/span;
    if(*fade<0)*fade=0;
    return laser_ends(actor,record,laser&0x7f,v)>0;
}
/* For the sounds: the frame player p's laser sound starts at (its record's first active one, a
 * throw's table's own or its sound frame), 0 when the record is none of its guest's lasers. */
int tekken3_ttt1_laser_record(unsigned p,uint32_t record) {
    if(p>1 || !players[p].records || !players[p].lasers)return 0;
    uint32_t base=players[p].records;
    if(record<base || record>=base+slots[p].count*56 || (record-base)%56)return 0;
    unsigned laser=players[p].lasers[(record-base)/56],type=laser&0x7f;
    const Tekken3DrBeam *db=laser?tekken3_dr_beam(type):NULL;
    if(db && db->sound)return db->sound;
    return laser?beam_first(record,type):0;
}
/* For the PS2 drawing (src/tekken3_ttt1_ps2_laser.c): the frames since player
 * p's laser move opened its active window (0 on its first frame, where the
 * PS2 draws its first orb), -1 outside a laser move or before the window;
 * s = where the beam starts. */
int tekken3_laser_age(unsigned p,int32_t s[3]) {
    if(p>1 || !tekken3_ttt1_moves(p) || !players[p].records || !players[p].lasers)return -1;
    uint32_t actor=tekken3_actor(p),record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE),base=players[p].records;
    if(record<base || record>=base+slots[p].count*56 || (record-base)%56)return -1;
    unsigned laser=players[p].lasers[(record-base)/56];
    int age=(int)psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME)-beam_first(record,laser&0x7f);
    if(!laser || age<0)return -1;
    int32_t v[6];laser_ends(actor,record,laser&0x7f,v);
    for(unsigned i=0;i<3;i++)s[i]=v[i];
    return age;
}
/* Whether player p's moves hold a laser (Devil's and Angel's). */
int tekken3_ttt1_has_lasers(unsigned p) {
    if(p>1 || !tekken3_ttt1_moves(p) || !players[p].lasers)return 0;
    for(unsigned i=0;i<slots[p].count;i++)if(players[p].lasers[i])return 1;
    return 0;
}
/* Swept limbs. A limb pair with no start bone sweeps the limb from where it
 * was the frame before. TTT1 primes that start on every frame of the move
 * (8010A9A8, from the main loop), but T3 only calls 8006A3BC inside the
 * active window (80041FB4): taking the start from the capsule itself left
 * it where the last attack that swept ended - another move, another place
 * in the arena - and the first active frame (the only one, for many moves)
 * hit or missed depending on what was played before. The runtime keeps the
 * limb's position of the previous frame itself. */
/* Unknown's blade (TTT1 limbs 22 and 23, pack markers TTT1_PACK_BLADE_*):
 * fixed points of her hand bone 10, along the glowing blade the renderer
 * draws there, read in TTT1 (fighter + 0xA8C + limb * 0x50, the positions
 * 0x8010A9A8 takes) in the frame of that bone on Yoshimitsu's moveset.
 * Native Yoshimitsu on his TTT1 moves shares the pack, but his T3 model's
 * hand bone is a quarter turn about x from hers: the same points put his
 * blade flat out to the side, where TTT1 holds it straight up in front of
 * him in the Flash (b+1 then 4), and the cut hit an opponent standing
 * against him that the arcade's misses. His sword bones 18 / 19 sit at
 * (103, -723, 0) / (102, -362, 0) in that hand's frame; they are not
 * refreshed every frame, so the hand's matrix with that offset gives the
 * points. */
/* True Ogre's horn tip, TTT1 limb 23 (Buffalo Horn, the end of Demon's
 * Feast): joint 2 moved by (800, 0, 600), the point TTT1 computes on every
 * frame (MAME: fighter + 0xA8C + 23 * 0x50, 1000 from joint 2) and T3 as
 * joint 23 (0x80041F4C, offset 0x8001DC40), but only outside the move's
 * active window: read from the joint, the hit took the horn where it was the
 * frame before the window, up to 1800 below the tip that tosses (B106). */
enum { TTT1_HORN_TIP=23, HORN_BONE=2 };
/* A Dark Resurrection hit point off the skeleton (its number 110): straight below the left foot, whichever way
 * the foot points, 350 of that game's units, 330 here. Left kicks that rise over the opponent hit with it. */
enum { UNDER_FOOT=330 };
/* The hit limbs a pack marks with a number of their own, kept aside for the capsules. */
static int point_limb(unsigned limb) {
    return limb==TTT1_PACK_BLADE_MID || limb==TTT1_PACK_BLADE_TIP || limb==TTT1_PACK_UNDER_LEFT_FOOT;
}
static void limb_position(uint32_t actor,unsigned limb,uint32_t out[3]) {
    if(limb==TTT1_PACK_UNDER_LEFT_FOOT) {
        limb_position(actor,LEFT_FOOT,out);
        out[1]+=UNDER_FOOT;
        return;
    }
    int horn=limb==TTT1_HORN_TIP &&
             tekken3_player(actor==TEKKEN3_ACTOR0?0:1)->kept_native==TEKKEN3_T3_TRUE_OGRE;
    if(limb!=TTT1_PACK_BLADE_MID && limb!=TTT1_PACK_BLADE_TIP && !horn) {
        for(unsigned axis=0;axis<3;axis++)out[axis]=psx_mod_read_word(actor+0x908+limb*68+axis*4);
        return;
    }
    uint32_t m=actor+TEKKEN3_ACTOR_BONES+(horn?HORN_BONE:BLADE_BONE)*TEKKEN3_BONE_SIZE;
    int32_t length=limb==TTT1_PACK_BLADE_TIP?727:364;
    int native=native_yoshimitsu_moves(actor==TEKKEN3_ACTOR0?0:1);
    const int32_t blade[3]={100,native?-length:0,native?0:length},tip[3]={800,0,600};
    const int32_t *l=horn?tip:blade;
    for(unsigned i=0;i<3;i++) {
        int32_t v=(int32_t)psx_mod_read_word(m+0x14+i*4);
        for(unsigned j=0;j<3;j++)v+=((int16_t)psx_mod_read_half(m+(i*3+j)*2)*l[j])>>12;
        out[i]=(uint32_t)v;
    }
}
/* Yoshimitsu's win poses light their effect on TTT1's points 22 and 23
 * (timed properties 6..10, 0x800458C8 reads actor + 0x908 + 68 * bone). On
 * Unknown they are her blade's, but her T3 model has no such bones: the
 * slots stayed at (0, 0, 0) and the spark lit at the arena's centre (B60,
 * GH#73). While T3 runs a fighter's timed properties, the slots hold the
 * blade's points, then get their own values back. On a continuation (a call
 * the function made) the actor is in s2, where it keeps it. */
extern void __real_func_800458C8(CPUState *cpu);
void __wrap_func_800458C8(CPUState *cpu) {
    uint32_t actor=cpu->pc==0 || cpu->pc==0x800458c8?cpu->gpr[4]:cpu->gpr[18];
    int p=actor==TEKKEN3_ACTOR0?0:actor==TEKKEN3_ACTOR1?1:-1;
    /* F32 E4: native Yoshimitsu drawn by his TTT1 model, on his T3 moves (B48: his win poses light
     * on bones 18 / 19, the tip and middle of his PS1 sword). On the TTT1 model those bones are
     * accessories: the slots hold the TTT1 blade's tip and middle (the cabinet's glow points, bone
     * 10's frame: 0x80193A44) while the properties run. */
    if(p>=0 && tekken3_f32_native_drawn((unsigned)p) &&
       psx_mod_read_half(actor+TEKKEN3_ACTOR_ID)==TEKKEN3_T3_YOSHIMITSU) {
        static const int32_t blade[2][3]={{-50,0,950},{40,0,575}};
        uint32_t saved[2][3],m=actor+TEKKEN3_ACTOR_BONES+BLADE_BONE*TEKKEN3_BONE_SIZE;
        static int probe=-1;
        if(probe<0)probe=tekken3_trace_on(TEKKEN3_TRACE_HAND_PROBE);
        uint32_t record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE),prop=record?psx_mod_read_word(record+32):0;
        unsigned frame=psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME);
        for(unsigned i=0;probe && prop && i<64;i++,prop+=4) {
            unsigned at=psx_mod_read_half(prop),op=psx_mod_read_half(prop+2);
            if(!at)break;
            if(at==frame && op>>8>=6 && op>>8<=10 && ((op&255)==T3_SWORD_TIP || (op&255)==T3_SWORD_MID))
                LOG_TRACE_AS(TEKKEN3_TRACE_HAND_PROBE,"TTT1 hands","sword prop P%d kind %u bone %u frame %u",p+1,op>>8,op&255,frame);
        }
        for(unsigned k=0;k<2;k++) {
            uint32_t at=actor+0x908+(T3_SWORD_TIP+k)*68;
            for(unsigned i=0;i<3;i++) {
                int32_t v=(int32_t)psx_mod_read_word(m+0x14+i*4);
                for(unsigned j=0;j<3;j++)v+=((int16_t)psx_mod_read_half(m+(i*3+j)*2)*blade[k][j])>>12;
                saved[k][i]=psx_mod_read_word(at+i*4);psx_mod_write_word(at+i*4,(uint32_t)v);
            }
        }
        __real_func_800458C8(cpu);
        for(unsigned k=0;k<2;k++)for(unsigned i=0;i<3;i++)
            psx_mod_write_word(actor+0x908+(T3_SWORD_TIP+k)*68+i*4,saved[k][i]);
        return;
    }
    if(p<0 || !tekken3_guest_switches_on_button((unsigned)p) || tekken3_guest_moveset((unsigned)p)!=YOSHIMITSU_MOVES) {
        __real_func_800458C8(cpu);
        return;
    }
    uint32_t saved[2][3];
    for(unsigned k=0;k<2;k++) {
        uint32_t at=actor+0x908+(TTT1_SWORD_TIP+k)*68,pos[3];
        limb_position(actor,k?TTT1_PACK_BLADE_MID:TTT1_PACK_BLADE_TIP,pos);
        for(unsigned i=0;i<3;i++){saved[k][i]=psx_mod_read_word(at+i*4);psx_mod_write_word(at+i*4,pos[i]);}
    }
    __real_func_800458C8(cpu);
    for(unsigned k=0;k<2;k++)for(unsigned i=0;i<3;i++)
        psx_mod_write_word(actor+0x908+(TTT1_SWORD_TIP+k)*68+i*4,saved[k][i]);
}
/* The limbs of player p's record: kept aside for a blade, else the engine's. */
/* A record of player p's pack that the defender plays as its own (DEFR):
 * the Jacks' haywire after Devil or Angel's laser. */
static int defender_record_in(const GuestCombat *c,uint32_t base,uint32_t record) {
    if(!base || record<base || (record-base)%56 || (record-base)/56>=c->count)return 0;
    for(unsigned i=0;i<c->defender_count;i++)if(c->defender_records[i]==(record-base)/56)return 1;
    return 0;
}
static int defender_record(unsigned p,uint32_t record) {return defender_record_in(&slots[p],players[p].records,record);}
static uint32_t record_limbs(unsigned p,uint32_t record) {
    uint32_t base=players[p].records;
    if(players[p].blades && record>=base && (record-base)%56==0 && (record-base)/56<slots[p].count &&
       players[p].blades[(record-base)/56])return players[p].blades[(record-base)/56];
    return psx_mod_read_word(psx_mod_read_word(record+40));
}
typedef struct { uint32_t record; unsigned frame; int valid; uint32_t pos[3]; } SweepSample;
/* Two samples per limb pair (the latest, the one before): the per-frame tick
 * may run before or after the capsules within a frame. */
static SweepSample sweep[2][2][2];
/* A sample of another record still counts when it is from the frame just
 * before: a string may switch records mid-clip - Kazuya's Spinning Demon,
 * d/f+4 then 4 late, leaves 276 for 277 on frame 16, its only active frame.
 * Forgetting the samples there left the foot without a sweep, a point: the
 * first kick hit only when the foot ended inside the opponent, where TTT1,
 * priming the start on every frame, sweeps it. */
static int follows(const SweepSample *h,uint32_t record,unsigned frame) {
    return h->valid && h->frame<frame && (h->record==record || frame-h->frame<=2);
}
static void keep_sweep(unsigned player,unsigned k,uint32_t record,unsigned frame,const uint32_t pos[3]) {
    SweepSample *h=sweep[player][k];
    /* Another move, or the same one started again (its frame went back,
     * or its pack was reloaded at the same address): forget the old ones. */
    if(!h[0].valid || (h[0].frame!=frame && !follows(&h[0],record,frame)) ||
       (h[0].frame==frame && h[0].record!=record))h[0].valid=h[1].valid=0;
    else if(h[0].frame!=frame)h[1]=h[0];
    h[0].record=record;h[0].frame=frame;h[0].valid=1;
    for(unsigned axis=0;axis<3;axis++)h[0].pos[axis]=pos[axis];
}
static const SweepSample *earlier_sweep(unsigned player,unsigned k,uint32_t record,unsigned frame) {
    for(unsigned i=0;i<2;i++) {
        const SweepSample *h=&sweep[player][k][i];
        if(follows(h,record,frame))return h;
    }
    return NULL;
}
static void sample_sweeps(unsigned player) {
    uint32_t actor=tekken3_actor(player),record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);
    unsigned frame=psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME);
    if(!source_record(record))return;
    uint32_t limbs=record_limbs(player,record);
    for(unsigned k=0;k<2;k++) {
        unsigned end=limbs>>(16*k)&255,start=limbs>>(16*k+8)&255;
        if(!end || start || (end>=24 && !point_limb(end)))continue;
        uint32_t pos[3];
        limb_position(actor,end,pos);
        keep_sweep(player,k,record,frame,pos);
    }
}
/* 0x8003C8F0: the frames of pose blend when a fighter changes move - up to
 * the new move's first active frame (record +45), so that the blend is over
 * when the move hits. A switch on the active frame itself leaves none and
 * T3 falls back on 4 or 16 frames: Kazuya's Spinning Demon, second kick
 * pressed late, leaves 276 for 277 on frame 16, the kick's only active frame,
 * and the foot was blended with the previous pose - a quarter of its path,
 * short of the opponent. TTT1 goes on with the clip there (MAME: the foot
 * covers 4839 units from frame 15 to 16 against 4927 in 276 alone). A
 * guest's move entered inside its active window takes no blend.
 * A record with a length of its own (the pack's BLND rows) takes that one instead, where the game starts a
 * blend at all; as the game's, never past the end of the move, and none under two frames. */
extern void __real_func_8003C8F0(CPUState *cpu);
static int own_blend(uint32_t record) {
    int owner=record_owner(record);
    const GuestCombat *c=owner>=0?&slots[owner]:retired_record(0,record)?&retired[0]:retired_record(1,record)?&retired[1]:NULL;
    if(!c || !c->blend_count)return -1;
    unsigned i=(record-(owner>=0?players[owner].records:retired_records[c==&retired[1]]))/56;
    for(unsigned k=0;k<c->blend_count;k++)if(c->blends[k].record==i)return c->blends[k].frames;
    return -1;
}
void __wrap_func_8003C8F0(CPUState *cpu) {
    if(cpu->pc==0 || cpu->pc==0x8003c8f0) {
        uint32_t actor=cpu->gpr[4],record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);
        if((actor==TEKKEN3_ACTOR0 || actor==TEKKEN3_ACTOR1) && source_record(record) &&
           psx_mod_read_word(actor+0x1824)!=record) {
            unsigned first=psx_mod_read_byte(record+45),last=psx_mod_read_byte(record+46);
            int frame=(int16_t)psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME);
            if(first && frame>=(int)first && frame<=(int)last) {
                cpu->gpr[2]=0;cpu->pc=cpu->gpr[31];return;
            }
            int own=own_blend(record);
            if(own>=0) {
                __real_func_8003C8F0(cpu);
                if(cpu->gpr[2]) {
                    int left=(int)psx_mod_read_byte(record+24)-frame;
                    if(own>left)own=left;
                    cpu->gpr[2]=own<2?0:(uint32_t)own;
                }
                return;
            }
        }
    }
    __real_func_8003C8F0(cpu);
}
void __wrap_func_8006A3BC(CPUState *cpu) {
    if(cpu->pc==0 || cpu->pc==0x8006a3bc) {
        uint32_t actor=cpu->gpr[4];
        for(unsigned p=0;p<2;p++) if(actor==TEKKEN3_ACTOR0+p*TEKKEN3_ACTOR_SIZE) {
            /* The pack the record is from: the fighter's own guest moves, or
             * the other's haywire moves it plays as its own (any fighter). */
            uint32_t record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);
            unsigned q=defender_record(p^1,record)?p^1:p;
            if(q==p && !(tekken3_ttt1_moves(p) && players[p].records))break;
            uint32_t base=players[q].records;
            if(record<base || record>=base+slots[q].count*56 || (record-base)%56)break;
            uint32_t limbs=record_limbs(q,record);
            unsigned laser=players[q].lasers?players[q].lasers[(record-base)/56]:0;
            if(laser){laser_capsule(actor,record,laser&0x7f,actor+0x1ac);cpu->pc=cpu->gpr[31];return;}
            if((limbs&255)==EFFECT_FIRE_LIMB || (limbs&255)==EFFECT_MIST_LIMB)break;   /* fire, mist: the engine's own */
            /* Arcade 8010AEFC..8010B178 uses two pairs of limb IDs. A
             * zero second ID sweeps the first limb from its previous
             * position. Otherwise the capsule joins two current joints.
             * Core limb numbering 0..17 is unchanged in the PS1 skeleton. */
            for(unsigned k=0;k<2;k++) {
                unsigned end=limbs>>(16*k)&255,start=limbs>>(16*k+8)&255;
                if(!end)continue;
                uint32_t capsule=actor+0x1ac+k*24;
                unsigned frame=psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME);
                /* Sweep: from the limb's position of an earlier frame of
                 * this move; none yet (the move's first frame): no sweep. */
                const SweepSample *earlier=start?NULL:earlier_sweep(p,k,record,frame);
                uint32_t now[3],first[3];
                limb_position(actor,end,now);
                if(start)limb_position(actor,start,first);
                for(unsigned axis=0;axis<3;axis++) {
                    uint32_t from=start?first[axis]:earlier?earlier->pos[axis]:now[axis];
                    psx_mod_write_word(capsule+axis*4,from);
                    psx_mod_write_word(capsule+12+axis*4,now[axis]);
                }
                if(!start)keep_sweep(p,k,record,frame,now);
            }
            cpu->pc=cpu->gpr[31];return;
        }
    }
    __real_func_8006A3BC(cpu);
}
/* 0x8002CC28 tests a cancel entry's command for the actor in a0 (0: no).
 * A fighter that a guest's move animates (a throw's victim, a reaction of
 * the guest's own, __wrap_func_8002D178) stands on that guest's record and
 * reads its cancel list: its own inputs then started the guest's moves - a
 * CPU Kuma or Jack-2 played Kazuya's. On another player's guest record, only
 * the automatic links (0xC000..0xDFFF: end of the clip, transitions) count,
 * which bring the fighter back to its own moves. Command 0x0010 (no button,
 * no direction: the clip's own automatic follow-up, e.g. the face-down
 * juggle fall 0xD6E -> 0xD6F at frame 32) reads no input either: it passes.
 * Among those is the guard window of a stun: a reaction (the stagger kicks'
 * 0x229A, for one) has at its 9th frame an entry of command 0x0010 whose
 * destination is the record itself, transition kind 26: it does not change the
 * clip, it raises the actor's +0xB6, which lets the pad pick the guard flags
 * (0x1052 stand guard back, 0x2829 crouch guard down-back, at 0x8004043C) for
 * the rest of the stun. Refused, the victim's pad was never read and the next
 * hit of the series always landed. */
/* The defender's own rules on a laser reaction (condition SELF_MOVESET), and
 * every rule of the moves they lead to (DEFR): the Jacks' haywire, whose
 * links are automatic (command 0x0010). */
static int defender_rule(uint32_t actor,unsigned owner,int old,uint32_t entry) {
    uint32_t record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);
    return psx_mod_read_byte(entry+3)==SELF_MOVESET ||
           (old?defender_record_in(&retired[owner],retired_records[owner],record):defender_record(owner,record));
}
/* The victim's way out of a reaction (B73). The stagger that Jin's u/f+4
 * leaves (record 707, TTT1 0x8007940C, a record every TTT1 character has)
 * lists, at its 40th frame, back held (0x0930, four facings) towards the
 * guards 804 / 809 / 783 / 787, forward (0x2490) towards 806, 1+2 and 3+4
 * towards 783 / 787. TTT1 (MAME): the victim holding down-back leaves on
 * 783 there and guards the next low hit; refused, it stayed on 707 and every
 * hit of the string landed (Nina's d+3, 2 alike). In all 72 packs, the
 * button and direction entries of the records the pack's reaction rows name
 * lead to clips that cannot hit (no limbs, no damage) - guards, rolls, side
 * rolls - except on some characters' own reactions (118 entries, Anna's
 * chain throws among them): those still need the attacker's say. Not during
 * the attacker's throw (+0x74): a throw's victim clip goes with the
 * thrower's (__wrap_func_8002D178). */
static int reaction_exit(unsigned owner,int old,uint32_t actor,uint32_t entry) {
    /* old: the victim plays the pack its attacker left at a switch (B147). */
    const GuestCombat *c=old?&retired[owner]:&slots[owner];
    uint32_t base=old?retired_records[owner]:players[owner].records,record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);
    if(!c->reaction_records[(record-base)/56])return 0;
    if((int16_t)tekken3_actor_half(owner,0x74)>0)return 0;
    unsigned id=psx_mod_read_half(entry+6);
    if(id<slot_base(owner) || id>=slot_base(owner)+c->count)return 0;
    uint32_t target=base+(id-slot_base(owner))*56;
    uint32_t limbs=old?psx_mod_read_word(psx_mod_read_word(target+40)):record_limbs(owner,target);
    return !limbs && !psx_mod_read_half(target+0x14);
}
/* A cancel rule on the opponent (fragment DYNC) whose row carries
 * OPPONENT_APPLIED (tools/ttt1/moves.py: Jin's Omen, more damage against
 * Kazuya and Jun, deflected by Jin, Heihachi and Devil) holds only against
 * that TTT1 moveset, read as for SELF_MOVESET. Rows without the flag keep
 * the rule for everyone, as before. The rule is the entry's position in the
 * list of the player's current record (12 bytes an entry). */
enum { OPPONENT_APPLIED=0x100 };
static int opponent_rule_holds(unsigned player,uint32_t actor,uint32_t entry) {
    const GuestCombat *c=&slots[player];
    uint32_t record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);
    if(!c->opponent_cancel_count || record_owner(record)!=(int)player)return 1;
    uint32_t list=psx_mod_read_word(record+12);
    if(entry<list || (entry-list)%12)return 1;
    unsigned index=(record-players[player].records)/56,rule=(entry-list)/12;
    for(unsigned i=0;i<c->opponent_cancel_count;i++)
        if(c->opponent_cancels[i].record==index && c->opponent_cancels[i].rule==rule &&
           (c->opponent_cancels[i].opponent&OPPONENT_APPLIED))
            return fighter_moveset(TEKKEN3_ACTOR0+(1-player)*TEKKEN3_ACTOR_SIZE)==(c->opponent_cancels[i].opponent&255);
    return 1;
}
void __wrap_func_8002CC28(CPUState *cpu) {
    unsigned player=cpu->gpr[4]==TEKKEN3_ACTOR1?1:0;
    if((cpu->pc==0 || cpu->pc==0x8002cc28) && cpu->gpr[4]==tekken3_actor(player) &&
       !opponent_rule_holds(player,cpu->gpr[4],cpu->gpr[5])) {
        cpu->gpr[2]=0;cpu->pc=cpu->gpr[31];return;
    }
    if((cpu->pc==0 || cpu->pc==0x8002cc28) && cpu->gpr[4]==tekken3_actor(player)) {
        uint32_t current=psx_mod_read_word(cpu->gpr[4]+TEKKEN3_ACTOR_MOVE);
        int owner=record_owner(current),old=0;
        for(unsigned s=0;s<2 && owner<0;s++)if(retired_record(s,current)){owner=(int)s;old=1;}
        const GuestCombat *pack=owner<0?NULL:old?&retired[owner]:&slots[owner];
        unsigned command=psx_mod_read_half(cpu->gpr[5]);
        /* Only that guest's own lists: the engine's look-ahead at the end of
         * a clip reads the victim's own list (B42, __wrap_func_8002D178),
         * native or, on a TTT1 pack (a guest, a native on its TTT1 moves),
         * in guest memory too - refused, it fell back on the guest's dash
         * and was hit from behind whatever its pad (B68). */
        uint32_t lists=pack?pack->guest:0;
        if(pack && (unsigned)owner!=player && command!=0x10 && (command<0xc000 || command>=0xe000) &&
           cpu->gpr[5]>=lists && cpu->gpr[5]-lists<pack->guest_size &&
           !defender_rule(cpu->gpr[4],(unsigned)owner,old,cpu->gpr[5]) &&
           !reaction_exit((unsigned)owner,old,cpu->gpr[4],cpu->gpr[5])) {
            cpu->gpr[2]=0;cpu->pc=cpu->gpr[31];return;
        }
    }
    if((cpu->pc==0 || cpu->pc==0x8002cc28) && cpu->gpr[4]==tekken3_actor(player) && players[player].native_base) {
        unsigned command=psx_mod_read_half(cpu->gpr[5]);
        if(command>=0xe000 && command<0xe000+slots[player].pattern_count) {
            cpu->gpr[5]=slots[player].patterns[command-0xe000];cpu->pc=0;
            func_8002CA84(cpu);return;
        }
    }
    __real_func_8002CC28(cpu);
}
/* Reaction category of a fighter hit while airborne. 0x8002EE94 (a0 the victim,
 * a1 the attacker) picks a row of the table at 0x8001A630 - the engine alias in
 * +2, a modifier in +0 - and stores the category at +0x90, the alias at +0x1A0
 * and the modifier at +0x96. TTT1's chooser (0x8011643C) has a branch Tekken 3
 * lacks: a victim in the face-down stage of a juggle (flags bit 0x200, or
 * already on 0x128B..0x128D) falls on 0x128B once its counter (+0x3E0 here,
 * +0x3BC there) reaches 110, else on 0x128D (Tekken 3's 0xD62) while its pelvis
 * is lower than 736 (|+0xF6C|; -1042 standing), else on 0x128C (the arcade's
 * delay slot sets 5 before the branch that keeps it, 6 follows it).
 * Tekken 3 knows neither bit 0x200 nor 0x128B / 0x128C, so a juggle hit on a
 * fighter lying face-down always came out as category 0, the face-up fall.
 * For an attacker on TTT1 moves that branch is taken here, with the attacker's
 * own records of the two aliases (the importer keeps them in the pack).
 * Everything else, and every attacker on Tekken 3 moves, goes to the original
 * function untouched. */
static unsigned guest_alias_in(const GuestCombat *c,unsigned slot,unsigned source_alias) {
    if(!c->loaded || !c->data || source_alias>=5515)return 0;
    uint32_t record=c->source_aliases[source_alias];
    if(!record)return 0;
    for(unsigned i=0;i<c->count;i++)if(tekken3_rd32(c->data+36+i*16)==record)return slot_base(slot)+i;
    return 0;
}
static unsigned guest_alias(unsigned slot,unsigned source_alias) {return guest_alias_in(&slots[slot],slot,source_alias);}
void __wrap_func_8002EE94(CPUState *cpu) {
    if((cpu->pc==0 || cpu->pc==0x8002ee94) && (cpu->gpr[5]==TEKKEN3_ACTOR0 || cpu->gpr[5]==TEKKEN3_ACTOR1) &&
       cpu->gpr[4]!=cpu->gpr[5]) {
        unsigned attacker=cpu->gpr[5]==TEKKEN3_ACTOR1;
        uint32_t victim=cpu->gpr[4];
        unsigned face_down=0,low=0;
        int air=ready(attacker)?tekken3_dr_air_reaction(attacker):-1;
        if(air>=0 && (unsigned)air<slots[attacker].count) {
            /* A DR pack's own reaction in the air (tekken3_dr_reactions.c), as TTT1's branch below. */
            unsigned alias=slot_base(attacker)+(unsigned)air;
            /* its category: 2 (a fall on the engine's arc), 1 with the table's own modifier for a card
             * that slams the victim down */
            unsigned slam=tekken3_dr_air_slam(attacker)!=0,modifier=slam?psx_mod_read_half(0x8001a630+4*1):0;
            psx_mod_write_half(victim+0x90,slam?1:2);
            psx_mod_write_half(victim+0x1a0,alias);
            psx_mod_write_half(victim+0x96,modifier);
            cpu->gpr[2]=modifier;cpu->gpr[3]=alias;cpu->pc=cpu->gpr[31];return;
        }
        if(tekken3_ttt1_moves(attacker) && ready(attacker) && (face_down=guest_alias(attacker,0x128b)) &&
           (low=guest_alias(attacker,0x128c))) {
            uint32_t flags=psx_mod_read_word(victim+0x60);
            int number=(int16_t)psx_mod_read_half(victim+0xa0),frame=(int16_t)psx_mod_read_half(victim+TEKKEN3_ACTOR_FRAME);
            /* A victim still on the pack she left at a switch numbers its
             * moves in that pack (B147). */
            int old=on_retired(attacker,victim) &&
                    (number==(int)guest_alias_in(&retired[attacker],attacker,0x128b) ||
                     number==(int)guest_alias_in(&retired[attacker],attacker,0x128c));
            if((flags&0x200) || old || number==(int)face_down || number==(int)low || number==0xd62 ||
               ((number==0xd63 || number==0xd64) && frame>=19)) {
                int32_t counter=(int32_t)psx_mod_read_word(victim+0x3e0),height=(int32_t)psx_mod_read_word(victim+0xf6c);
                unsigned alias,modifier;
                if(height<0)height=-height;
                if(counter>=110){alias=face_down;modifier=0x226;}
                else if((int16_t)height>=736){alias=low;modifier=0;}
                else {modifier=psx_mod_read_half(0x8001a630+4*2);alias=psx_mod_read_half(0x8001a630+4*2+2);}
                LOG_TRACE(TEKKEN3_TRACE_JUGGLE,"juggle P%u: flags %04X number %04X frame %d counter %d height %d -> alias %04X",
                            attacker+1,flags,number&0xffff,frame,counter,height,alias);
                psx_mod_write_half(victim+0x90,2);
                psx_mod_write_half(victim+0x1a0,alias);
                psx_mod_write_half(victim+0x96,modifier);
                cpu->gpr[2]=modifier;cpu->gpr[3]=alias;cpu->pc=cpu->gpr[31];return;
            }
        }
    }
    __real_func_8002EE94(cpu);
}
/* Tekken 3's combo counter (victim +0x80: the Practice's COMBO and DAMAGE,
 * the damage scaling of the next hit) moves at each of the victim's
 * transitions (0x8002F7E8). A victim just hit that does not go from one
 * reaction to another starts again at 0, except two aliases written in the
 * code (0x8002F8A0): 0xCC6 adds one, 0x9A6 keeps the count. Both belong to
 * the Machine Gun Cannon (1, 2, 1 on a counter hit), a third hit without a
 * hit box whose damage is a timed property (T3 11): its victim plays the
 * paired reaction 0xCC6, then waits on 0x9A6 before the hit lands. The
 * Changs on TTT1 moves send their victim to their own records of the two,
 * TTT1 aliases 0x11CA and 0xCFC (the same records in every TTT1 table), pack
 * numbers there: the third hit started a new combo (2 Combo, Damage 26
 * where Julia on T3 moves has 3 and 46; B67, GH#124). Called with the
 * victim's next alias, sign-extended. */
uint32_t tekken3_ttt1_paired_alias(uint32_t number) {
    for(unsigned s=0;s<2;s++) {
        if(number<slot_base(s) || number>=slot_base(s)+SLOT_STRIDE)continue;
        if(number==guest_alias(s,0x11ca))return 0xcc6;
        if(number==guest_alias(s,0xcfc))return 0x9a6;
    }
    return number;
}
/* B221 (GH#276): a throw that deals its damage in several parts (Law's 1+3 on
 * his TTT1 moves: 7 at the grab, frame 32, then 23 at the slam, frame 64) KOed
 * a victim with little life on the first part: the KO and its cry (0x8004439C
 * and 0x80040EA0, both on the frame the life reaches 0) came with the grab,
 * the throw was cut at frame 123 and its kiai face outlived it. TTT1 does the
 * same (0x800FB534); a design choice (2026-12-11): while the attacker's record
 * still has a throw damage property (T3 11) after this frame, a part leaves
 * the victim 1 life, and the last part KOs it. The total dealt is unchanged. */
static int throw_damage_later(uint32_t a) {
    uint32_t record=psx_mod_read_word(a+TEKKEN3_ACTOR_MOVE);
    if(!source_record(record))return 0;
    unsigned frame=psx_mod_read_half(a+TEKKEN3_ACTOR_FRAME);
    uint32_t prop=psx_mod_read_word(record+32);
    if(!prop)return 0;
    for(unsigned i=0;i<256;i++,prop+=4) {
        unsigned at=psx_mod_read_half(prop),op=psx_mod_read_half(prop+2);
        if(!at)break;
        if(op>>8==11 && at>frame)return 1;
    }
    return 0;
}
/* A throw's damage. The attacker's timed property (TTT1 24, T3 11) sets +0xE4
 * to 1 on its frame; 0x800449B4 then takes +0xEC (or the record's damage,
 * +0x5E) from the opponent only while that one is still thrown (+0x74 < 0).
 * TTT1 (0x800FB534) takes it whatever the victim does. Ganryu's side throws
 * let their victim go (a 0x0010 entry of type 6 at frames 60 / 51, which
 * clears +0x74) before their damage at 66 / 58: they dealt nothing (B52).
 * For an attacker on TTT1 moves, the damage is taken as TTT1 does. With its
 * victim held, 0x800449B4 reads the opponent's +0xEC after a call of its own,
 * which returns past this wrap: B221's bound is written there beforehand. */
extern void __real_func_800449B4(CPUState *cpu);
void __wrap_func_800449B4(CPUState *cpu) {
    uint32_t victim=cpu->gpr[4];
    int entry=(cpu->pc==0 || cpu->pc==0x800449b4) && (victim==TEKKEN3_ACTOR0 || victim==TEKKEN3_ACTOR1);
    int part=0,held=0;
    if(entry) {
        unsigned attacker=victim==TEKKEN3_ACTOR0;
        uint32_t a=tekken3_actor(attacker);
        held=(int16_t)psx_mod_read_half(victim+0x74)<0;
        if(tekken3_ttt1_moves(attacker) && psx_mod_read_byte(a+0xe4)==1) {
            int16_t damage=(int16_t)psx_mod_read_half(a+0xec);
            part=damage?damage:(int16_t)psx_mod_read_half(a+0x5e);
            int life=(int16_t)psx_mod_read_half(victim+0x3f6);
            if(life>0 && part>=life && throw_damage_later(a)) {
                LOG_TRACE(TEKKEN3_TRACE_THROWS, "P%u throw part of %d left 1 life of %d, a later part KOs",attacker+1,part,life);
                part=life-1;
                if(part)psx_mod_write_half(a+0xec,(uint16_t)part);
                else psx_mod_write_byte(a+0xe4,0);
            }
            else if(life>0 && part>=life)
                LOG_TRACE(TEKKEN3_TRACE_THROWS, "P%u throw KO at frame %u of record %d",attacker+1,psx_mod_read_half(a+TEKKEN3_ACTOR_FRAME),
                        tekken3_ttt1_record_index(attacker,psx_mod_read_word(a+TEKKEN3_ACTOR_MOVE)));
        }
    }
    __real_func_800449B4(cpu);
    if(part>0 && !held)cpu->gpr[2]+=part;
}
/* hit_impact (0x80076C28: a0 power, a1 victim, a2 attacker): T3 lights the
 * attacker's strong-hit effect when the power, max(base, base x the hit
 * sphere's 90..140 % or x 1.5 clean), is 21 or more. DR's packs say per
 * record what DR does (tools/psp/dr_pack.py sparks(), byte 47: 0x80 DR's
 * rule, 0x01 lit on a hit, 0x02 on a clean hit, victim +0xD4): the power is
 * moved across 21 when they differ, the damage dealt stays T3's. */
extern void __real_func_80076C28(CPUState *cpu);
void __wrap_func_80076C28(CPUState *cpu) {
    unsigned side=cpu->gpr[6];
    if((cpu->pc==0 || cpu->pc==0x80076c28u) && side<2 && tekken3_ttt1_moves(side) && players[side].records) {
        uint32_t record=tekken3_actor_word(side,TEKKEN3_ACTOR_MOVE),base=players[side].records;
        if(record>=base && (record-base)%56==0 && (record-base)/56<slots[side].count) {
            unsigned rule=psx_mod_read_byte(record+0x2f);
            if(rule&0x80) {
                int lit=rule&(psx_mod_read_byte(cpu->gpr[5]+0xd4)?2:1);
                int16_t power=(int16_t)cpu->gpr[4];
                if(lit && power<21)cpu->gpr[4]=21;
                else if(!lit && power>=21)cpu->gpr[4]=20;
            }
        }
    }
    __real_func_80076C28(cpu);
}
/* The engine entries whose TTT1 records carry Unknown's switch rule (cancel
 * 0x800B, condition 0xA6), the same in her 23 movesets (TTT1 RAM, read
 * through combat_semantics.native_aliases): stance, walks, crouch, dashes,
 * sidesteps - not only the stance at rest. */
static int switch_entry(unsigned alias) {
    static const unsigned char entries[]={0x03,0x15,0x16,0x18,0x1a,0x1b,0x1c,0x1d,0x1e,0x1f,0x20,0x21,
        0x24,0x25,0x26,0x27,0x28,0x2c,0x2d,0x2e,0x2f,0x30,0x31,0x33,0x34,0x35,0x36,0x38,0x39,0x3a,
        0x3b,0x3c,0x3d,0x3e,0x3f,0x40,0x41,0x42,0x43,0x44,0x45,0x46,0x7f};
    if(alias>=0x11b && alias<=0x11e)return 1;
    for(unsigned i=0;i<sizeof entries;i++)if(entries[i]==alias)return 1;
    return 0;
}
static int may_switch(unsigned player,uint32_t record) {
    /* Not while the opponent still plays the pack she left at her last
     * switch (B147): this one would load over it. TTT1 has no such wait (its
     * moves stay resident); it lasts as long as the reaction, a juggle at
     * most, and the switch then happens (L1's window, the CPU's next try). */
    if(on_retired(player,TEKKEN3_ACTOR0+(1-player)*TEKKEN3_ACTOR_SIZE))return 0;
    if(record==players[player].records+slots[player].neutral*56)return 1;
    for(unsigned alias=0;alias<=0x11e;alias++)
        if(switch_entry(alias) && psx_mod_read_word(players[player].alias_table+alias*4)==record)return 1;
    return 0;
}
/* Unknown's L1 (tekken3_guest_switch_request): once she is in one of the
 * moves TTT1 allows it from (switch_entry), her moves are rebuilt from the
 * drawn donor and she takes its stance record, as TTT1's rule leads to the
 * stance. */
static void switch_moveset(unsigned player) {
    if(!tekken3_guest_switch_request(player))return;
    uint32_t actor=tekken3_actor(player);
    if(!slots[player].loaded || !may_switch(player,psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE)))return;
    tekken3_guest_switch_done(player);
    /* The new pack goes to the player's other area. The engine's saved
     * poses still name clips of the old pack, which pose() finds there
     * intact: loaded over the old one, they read the new pack's data and
     * the fighter jumped elsewhere in the arena. The fighter then takes the
     * new stance as the engine starts a move (0x8002D5F0): move ID +0x1A0,
     * record +0x54, +0x4C and +0x1A4, frame +0x58 = 1. The old records'
     * own links would not do: they name moves by their index in the old
     * pack. +0x1A4 is the move the engine queues: it plays the current one
     * up to the frame at +0x198 first (fighter_move_advance, 0x8002F3AC in
     * the game's code) and takes no cancel meanwhile (fighter_cancel_step,
     * 0x8002D9E8). Left at its value, that was the stance's 60 frames, a
     * second with no move after L1 (F14); at 1 the stance starts on the
     * next frame and takes moves at once, as TTT1's switch, a cancel into
     * the new stance (0x800FD268: the cancel's move read in the new table). */
    switching[player]=SWITCH_TO;
    int drawn=tekken3_guest_switch_moveset(player),switched=drawn && ready(player);
    if(drawn && !switched) {
        /* A pack that does not load must not strand her on the old one,
         * which no switch could leave: take the previous moveset back. */
        LOG_WARNING("%s, P%u moveset did not load, back to the previous one",
                tekken3_guest_name_for(player),player+1);
        switching[player]=SWITCH_UNDO;
        switched=tekken3_guest_switch_undo(player) && ready(player);
    }
    switching[player]=SWITCH_NONE;
    if(!switched)return;
    uint32_t stance=players[player].records+slots[player].neutral*56;
    psx_mod_write_half(actor+0x1a0,3);
    psx_mod_write_word(actor+0x54,stance);psx_mod_write_word(actor+0x4c,stance);psx_mod_write_word(actor+0x1a4,stance);
    psx_mod_write_half(actor+0x58,1);psx_mod_write_half(actor+0x198,1);
    /* The stance starts with the switch rule's transition: 6 in every
     * movesets' rule (kind 0x3186, TTT1 RAM), which keeps her facing
     * (fighter_move_advance, 0x8002F3AC: rot = rot2). The one left pending
     * here was the stance's own, 0: rot = angle_opp, and a switch with her
     * back turned faced her to the opponent (B147, GH#198; TTT PS2 and PS3
     * keep her back turned). No half-turn either (+0x19C, +0x19E). */
    psx_mod_write_half(actor+0x19a,6);psx_mod_write_half(actor+0x19c,0);psx_mod_write_half(actor+0x19e,0);
}
int tekken3_ttt1_switch_ready(unsigned player) {
    return player<2 && tekken3_ttt1_moves(player) && slots[player].loaded &&
           may_switch(player,tekken3_actor_word(player,TEKKEN3_ACTOR_MOVE));
}
/* The CPU keeps its own copy of a fighter's alias table (0x8009F2E8 +
 * 4 * index and 0x8009F318 + 0x330 * index + 12, index = actor +0x1886),
 * set when its initialization ran: before a guest's table was installed,
 * or while the slot still named the previous guest's. The CPU then drew its
 * moves from another table: a CPU Kuma or Jack-2 played Kazuya's (UAT,
 * 2026-09-26). Upstream fixed it for Jun in v0.1.3 (d073392, "opponents no
 * longer copy her moves"); here, before each CPU decision, a guest's copy
 * is its own table (a native on its TTT1 moves too), and a stock fighter's
 * copy that still names a guest's table goes back to its own header's. */
enum { CPU_ALIASES=0x8009f2e8u, CPU_STATE=0x8009f318u };
enum { CPU_STATE_SIZE=0x330 };
/* The CPU and the lasers. T3's CPU has a defence for the native breaths
 * (0x80059A4C marks Ogre's and Gon's, +0x200 / +0x201), but it is a guard
 * and turns the CPU passive: tried on the lasers, which cannot be blocked,
 * it stood in every beam. Measured with the same protocol in both games
 * (tools/test_cpu_lasers.py, tools/ttt1_cpu_lasers.lua: the two put 2500
 * apart, a shot after a varying delay): TTT1's CPU at SUPER HARD keeps its
 * distance and side-steps, hit by 1 Inferno in 11 and 1 Blaster in 10;
 * T3's at HARD (the same strength) runs in and takes 6 in
 * 8 (17 in 19 from 3500). Here, when a guest's Inferno or Blaster starts,
 * a dice by difficulty (EASY 30 %, MEDIUM 55 %, HARD 80 %, the arcade levels
 * of the Options menu 85 to 95 %) has
 * the CPU side-step until the beam is over, with the side step's inputs
 * (__wrap_func_8002C580): a tap of up or down whenever it is free (not
 * attacking, standing), again every 24 frames, nothing held in between.
 * Starting its side-step move directly (aliases 59 / 127) let its own
 * held inputs turn it into a jump (seen in play, 2026-10-02),
 * and a list of free moves taken from the bench missed most of a real
 * fight. T3's defence against Ogre's fire is no help here: it holds back
 * (input 0x8000, 40 frames), a guard, against a beam no guard stops.
 * A DR beam its engine data marks "dodge" (Devil Jin's 1+2, flight 1+2 and dive) as Inferno. Air Inferno (and
 * DR's) and the win pose are left out. TEKKEN3_CPU_LASER_DODGE=0
 * turns it off (measurements). */
enum { DODGE_GAP=24 };
static struct { uint32_t record; int start,dodge,stepped; unsigned dir,seed; } dodges[2];
/* Returns 1 with the CPU's inputs of the frame in *input when it is
 * answering a laser. */
static int cpu_laser_dodge(uint32_t self,uint32_t *input) {
    static int off=-1;
    if(off<0){const char *e=getenv("TEKKEN3_CPU_LASER_DODGE");off=e && *e=='0';}
    if(off || (self!=TEKKEN3_ACTOR0 && self!=TEKKEN3_ACTOR1))return 0;
    unsigned me=self!=TEKKEN3_ACTOR0,q=!me;
    uint32_t opponent=tekken3_actor(q);
    if(!tekken3_ttt1_moves(q) || !players[q].records || !players[q].lasers){dodges[me].record=0;return 0;}
    uint32_t record=psx_mod_read_word(opponent+TEKKEN3_ACTOR_MOVE),base=players[q].records;
    unsigned type=0;
    if(record>=base && record<base+slots[q].count*56 && !((record-base)%56))
        type=players[q].lasers[(record-base)/56]&0x7f;
    const Tekken3DrBeam *db=tekken3_dr_beam(type);
    if((type<1 || type>3) && !(db && db->dodge)){dodges[me].record=0;return 0;}
    int frame=(int16_t)psx_mod_read_half(opponent+TEKKEN3_ACTOR_FRAME);
    int last=psx_mod_read_byte(record+46);
    if(dodges[me].record!=record || frame<dodges[me].start) {
        dodges[me].record=record;dodges[me].start=frame;dodges[me].dodge=-1;
    }
    if(frame>last+4)return 0;
    if(dodges[me].dodge<0) {
        /* The arcade levels of the Options menu (src/tekken3_difficulty_mod.c)
         * leave the game's value at HARD; the menu's says which: past HARD,
         * ULTRA HARD (T3 arcade), SUPER HARD (TTT1, measured about 9 in 10),
         * ULTRA HARD1, EX SUPER HARD, easiest first. */
        static const unsigned char arcade[]={85,90,93,95};
        unsigned level=psx_mod_read_half(TEKKEN3_CPU_DIFFICULTY),menu=psx_mod_read_byte(TEKKEN3_OPTION_DIFFICULTY);
        unsigned chance=level==0?30:level==1?55:80;
        if(level>=2 && menu>=3)chance=arcade[menu-3<sizeof arcade?menu-3:sizeof arcade-1];
        dodges[me].seed=dodges[me].seed*1103515245u+12345u+psx_mod_read_word(0x800adca0);
        dodges[me].dodge=(dodges[me].seed>>16)%100<chance;
        dodges[me].dir=(dodges[me].seed>>8)&1?0x1000:0x4000;
        dodges[me].start=frame;dodges[me].stepped=-DODGE_GAP;
    }
    if(!dodges[me].dodge)return 0;
    /* Free: its move has no hit window (not an attack) and it stands (head
     * bone above 1100: not down, not crouched, not thrown about). */
    uint32_t own=psx_mod_read_word(self+TEKKEN3_ACTOR_MOVE);
    int attacking=own>=0x80010000 && own<0xa0000000 && psx_mod_read_byte(own+45);
    int free=!attacking && (int32_t)psx_mod_read_word(self+0x908+2*68+4)< -1100;
    *input=0;
    /* Unsigned on purpose: a frame counter gone back under the last step's
     * lets it step again at once, as 24 frames later does. */
    if(free && (unsigned)(frame-dodges[me].stepped)>=(unsigned)DODGE_GAP){*input=dodges[me].dir;dodges[me].stepped=frame;}
    return 1;
}
static int guest_alias_table(uint32_t table) {
    for(unsigned p=0;p<2;p++)if(table && table==players[p].alias_table)return 1;
    return 0;
}
/* Tekken Force loads each enemy and each boss at the same address, and the
 * engine does not refresh the CPU's copy of the table when one replaces the
 * other: the boss's AI kept the previous enemy's table address, now inside
 * the boss's own file. Entry 3 (the stance) of such a table names data that
 * is no record, and the candidate scan of 0x80056764, which follows a
 * record's list of 12-byte entries until its 0xC000 terminator, ran off
 * through memory: a stall of most of a second every few seconds, and the
 * widescreen view dropping to 4:3 each time. A table is sound when its
 * stance record and that record's list are pointers into memory. */
static int memory_pointer(uint32_t a) {return (a>=0x80010000 && a<0x80200000) || (a>=0x9f000000 && a<0x9f400000);}
static int alias_table_sound(uint32_t table) {
    if(!memory_pointer(table))return 0;
    uint32_t record=psx_mod_read_word(table+3*4);
    return memory_pointer(record) && memory_pointer(psx_mod_read_word(record+12));
}
void __wrap_func_80059890(CPUState *cpu) {
    if(cpu->pc==0 || cpu->pc==0x80059890) {
        uint32_t actor=cpu->gpr[4];
        if(actor==TEKKEN3_ACTOR0 || actor==TEKKEN3_ACTOR1)cpu_decided[actor!=TEKKEN3_ACTOR0]=1;
        for(unsigned p=0;p<2;p++) {
            if(actor!=tekken3_actor(p))continue;
            unsigned index=psx_mod_read_byte(actor+0x1886);
            if(index>=2)break;
            uint32_t cached=psx_mod_read_word(CPU_ALIASES+index*4),table=0;
            if(tekken3_ttt1_moves(p) && ready(p))table=players[p].alias_table;
            else {
                uint32_t header=psx_mod_read_word(0x800adc20+p*4),own=0;
                if(header>=0x80010000 && header<0x80200000 && !guest_alias_table(psx_mod_read_word(header+12)))
                    own=psx_mod_read_word(header+12);
                if(guest_alias_table(cached))table=own;
                else if(own && own!=cached && !alias_table_sound(cached) && alias_table_sound(own))table=own;
            }
            if(table && table!=cached) {
                LOG_INFO("P%u CPU alias cache %08X -> %08X (%s)",p+1,cached,table,
                        tekken3_ttt1_moves(p)?"its guest table":alias_table_sound(cached)?"back to its own":"stale, back to its own");
                psx_mod_write_word(CPU_ALIASES+index*4,table);
                psx_mod_write_word(CPU_STATE+index*CPU_STATE_SIZE+12,table);
            }
            break;
        }
    }
    __real_func_80059890(cpu);
}
/* The CPU's candidate scan (0x80056764, a0 = its state) walks the list of
 * its record (state +88) and, past the end of the clip, the list of the
 * record the 0xC000 link leads to: destination -> record through the
 * state's copy of the alias table (+12, read once into the frame at
 * 0x800567CC), 4 bytes a move number. A native's table holds the engine's
 * aliases only. Standing on the other player's guest record (a reaction
 * that record animates: Heihachi's low parry 0x220F against Jin's TTT1
 * 0x2127, a stagger), the links name guest moves (8192 +): the scan read far
 * past the table and followed whatever it found as a list, up to its next
 * 0xC000 - one game frame in some hundred vblanks, the game nearly frozen
 * for a minute (B64, GH#121, GH#125). For that call the scan reads a table
 * of its own aliases with both guests' records at their move numbers, and
 * its stance everywhere else, as a guest's table. */
static uint32_t cpu_mixed_table(uint32_t table) {
    static uint32_t mixed,key[6];
    TEKKEN3_KEEP_HERE("combat.cpu_mixed_table.key",key);
    TEKKEN3_KEEP_BLOCK_HERE("combat.cpu_mixed_table.mixed",mixed);
    /* The native table may be another fighter's at the same address. */
    uint32_t sum=0;
    for(unsigned i=0;i<4023;i++)sum=sum*31+psx_mod_read_word(table+i*4);
    uint32_t now[6]={table,sum,players[0].records,players[1].records,slots[0].generation,slots[1].generation};
    if(!mixed && !(mixed=psx_mod_alloc_guest_memory(ALIAS_ENTRIES*4,16)))return 0;
    if(memcmp(now,key,sizeof now)) {
        uint32_t stance=psx_mod_read_word(table+3*4);
        for(unsigned i=0;i<ALIAS_ENTRIES;i++)psx_mod_write_word(mixed+i*4,i<4023?psx_mod_read_word(table+i*4):stance);
        for(unsigned p=0;p<2;p++)if(slots[p].loaded && players[p].records)
            for(unsigned i=0;i<slots[p].count;i++)psx_mod_write_word(mixed+(slot_base(p)+i)*4,players[p].records+i*56);
        memcpy(key,now,sizeof now);
    }
    return mixed;
}
void __wrap_func_80056764(CPUState *cpu) {
    uint32_t state=cpu->gpr[4],table=0,mixed=0;
    if(cpu->pc==0 || cpu->pc==0x80056764) {
        table=psx_mod_read_word(state+12);
        int owner=record_owner(psx_mod_read_word(state+88));
        if(owner>=0 && !guest_alias_table(table) && alias_table_sound(table) && (mixed=cpu_mixed_table(table)))
            psx_mod_write_word(state+12,mixed);
    }
    __real_func_80056764(cpu);
    if(mixed)psx_mod_write_word(state+12,table);
}
/* 0x8002C580 takes a fighter's inputs of the frame, pressed (a2) and held
 * (a3): the pad's for a player, the CPU's from its decision (0x8002C4C4,
 * which calls 0x80059890 just before). While the CPU answers a laser, its
 * inputs are the side step's: a single frame of up or down pressed, then
 * nothing held (held, it would jump), as its own side steps go. */
void __wrap_func_8002C580(CPUState *cpu) {
    if(cpu->pc==0 || cpu->pc==0x8002c580) {
        uint32_t actor=cpu->gpr[4],input;
        if(actor==TEKKEN3_ACTOR0 || actor==TEKKEN3_ACTOR1) {
            unsigned me=actor!=TEKKEN3_ACTOR0;
            if(cpu_decided[me] && cpu_laser_dodge(actor,&input)){cpu->gpr[6]=input;cpu->gpr[7]=input;}
            cpu_decided[me]=0;
        }
    }
    __real_func_8002C580(cpu);
}
/* The CPU's command synthesis (0x800618C0) looks its inputs up here; the
 * stock lookup knows nothing of a guest's input sequences (0xE000 +, as
 * 0x8002CC28 above): the CPU's guest lost those moves. Only for the guest
 * (or native on its TTT1 moves) that the CPU is playing (0x800AFA5C), from
 * its own pack. Also upstream's
 * v0.1.3 fix for Jun. */
void __wrap_func_8002CD7C(CPUState *cpu) {
    unsigned command=cpu->gpr[4]&0xffff;
    if((cpu->pc==0 || cpu->pc==0x8002cd7c) && command>=0xe000) {
        uint32_t actor=psx_mod_read_word(0x800afa5c);
        for(unsigned p=0;p<2;p++)
            if(actor==tekken3_actor(p) && tekken3_ttt1_moves(p) && players[p].native_base &&
               command<0xe000+slots[p].pattern_count) {
                cpu->gpr[2]=slots[p].patterns[command-0xe000];cpu->pc=cpu->gpr[31];return;
            }
    }
    __real_func_8002CD7C(cpu);
}
/* The face of a fighter on TTT1 moves, each frame of the fight: the
 * expressions its move names, relayed to the face machines (src/tekken3_ttt1_mod.c)
 * and to Jin's Omen mark. face_record / face_frame: the move and frame of the
 * last tick. */
static uint32_t face_record[2];
static unsigned face_frame[2];
static void face_relay(unsigned player) {
    uint32_t actor=tekken3_actor(player),record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);
    unsigned frame=psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME),duration=0;
    /* A face expression property (0x40..0x45, combat_semantics.py) fires once,
     * when the move's frame reaches it, as TTT1's dispatch (800FBF0C: previous
     * frame < its frame <= frame). The game advanced if the move or its frame
     * changed since the last tick: not in a pause. */
    int expression=-1,advanced=record!=face_record[player] || frame!=face_frame[player];
    /* A cinematic holds its record's frame (src/tekken3_cine.c): its
     * own frame advances the face instead, else it stayed on the
     * first blink (eyes shut for the whole scene). */
    static int face_cine[2]={-1,-1};
    TEKKEN3_KEEP_HERE("combat.face.face_cine",face_cine);
    int cine_frame=tekken3_cine_engine_frame();
    if(cine_frame>=0 && cine_frame!=face_cine[player]) advanced=1;
    face_cine[player]=cine_frame;
    unsigned previous=record==face_record[player] && face_frame[player]<=frame?face_frame[player]:0;
    /* B221 (GH#276): a move left before the frame of its own neutral
     * expression (0x41) still ends the expression it started: Law's 1+3
     * (kiai at 30 for 154 frames, neutral at 155) is left at 123 when
     * the KO replay stops, and its kiai held over the win pose. */
    int moved=record!=face_record[player];
    if(advanced && moved && source_record(face_record[player])) {
        uint32_t prop=psx_mod_read_word(face_record[player]+32);
        for(unsigned i=0;prop && i<256;i++,prop+=4) {
            unsigned at=psx_mod_read_half(prop),op=psx_mod_read_half(prop+2);
            if(!at)break;
            if(op>>8==0x41 && at>face_frame[player]){expression=0;duration=op&255;}
        }
    }
    face_record[player]=record;face_frame[player]=frame;
    unsigned flag=0;
    /* TTT1 record +0x24 bits 11 and 22 are bits 18 and 30 of the
     * T3 record (combat_semantics.flags), +4 the same: so also on
     * the engine's own records a guest plays when it is hit
     * (0x801B...: knocked down, Jin's throws). */
    if(advanced && ((record>=0x80000000u && record<0x80200000u) || source_record(record))) {
        uint32_t bits=psx_mod_read_word(record+0x24);
        flag=bits&0x40000?1:(psx_mod_read_word(record+4)&4) && !(bits&0x40000000)?2:0;
    }
    if(advanced && source_record(record)) {
        uint32_t prop=psx_mod_read_word(record+32);
        for(unsigned i=0;i<256;i++,prop+=4) {
            unsigned at=psx_mod_read_half(prop),op=psx_mod_read_half(prop+2);
            if(!at)break;
            if(op>>8>=0x40 && op>>8<=0x45 && previous<at && at<=frame) {
                expression=op>>8==0x40?1:op>>8==0x41?0:(int)(op>>8)-0x40;
                duration=op&255;
            }
        }
    }
    const Tekken3Player *pl=tekken3_player_read(player,TEKKEN3_READ_ACTOR);
    if(tekken3_player_guest_fights(pl)) {
        tekken3_ttt1_face_tick(player,advanced,expression,duration,flag);
        tekken3_ttt1_shine_tick(player);   /* F38: Tetsujin's reflection */
    }
    else if(pl->motion_mode==4) {
        /* A native on its TTT1 model and TTT1 moves: the guests' face machine
         * (B194, tekken3_ttt1_mod.c native_face_tick), then Jin's Omen mark. */
        if(tekken3_ttt1_native_faces(player)) {
            /* B194: the Tekken 3 board's cry with the native's attack cries,
             * unless the move itself names an expression on this frame. */
            unsigned cry_frames=0;
            int cry=advanced && expression<0?tekken3_ttt1_native_face_cry_take(player,&cry_frames):-1;
            if(cry>=0) {expression=cry;duration=cry_frames;}
            tekken3_ttt1_face_tick(player,advanced,expression,duration,flag);
            tekken3_ttt1_native_face_probe(player);
        }
        tekken3_jin_omen_face(player,psx_mod_read_half(actor+TEKKEN3_ACTOR_ID),advanced,expression,duration);
    }
    if(moved)tekken3_ttt1_face_trace(player,tekken3_ttt1_record_index(player,record),frame);
}
void tekken3_ttt1_combat_tick(void) {
    tekken3_ttt1_install_cpu_table();
    tekken3_ttt1_install_cpu_moves();
    tekken3_ttt1_install_force_bosses();
    /* Also with nobody on TTT1 moves: the last call, as the fight loses its
     * guests (tekken3_ttt1_select), gives the engine its tables back. */
    install_tables();
    for(unsigned player=0;player<2;player++) {
        if(actor_on_pack(player)) {
            if(ready(player))switch_moveset(player);
            if(ready(player)) {
                /* A native on its TTT1 moves and Devil Jin keep their own
                 * strong-hit effect (and Devil Jin his Devil face). */
                const Tekken3Player *pl=tekken3_player_read(player,TEKKEN3_READ_ACTOR);
                if(tekken3_player_guest_fights(pl))tekken3_hit_effect_place(player);
                /* The native places no pack: a guest before it in a Team
                 * Battle left the flag set, and its 64 x 64 was then read
                 * from its own slot, which has none (B134, GH#183: Heihachi
                 * in 32 x 32, no PS2 effect either). */
                else if(tekken3_player_on_own_pack(pl))tekken3_hit_effect_leave(player);
                sample_sweeps(player);
                face_relay(player);
            }
            else tekken3_hit_effect_leave(player);
            continue;
        }
        tekken3_hit_effect_leave(player);
        PlayerCombat *p=&players[player];
        if(p->native_base && psx_mod_read_word(0x800adc20+player*4)==p->header)
            psx_mod_write_word(0x800adc20+player*4,p->native_base);
        p->native_base=0;
    }
}
/* For player s, its side of a throw ends with this frame: no throw flag (+0x74), or
 * its next clip already set (+0x1A4), or an automatic entry (0x0010) of its
 * record opening within six frames - the engine's look-ahead starts five
 * frames before the end of the victim's clip when a button is down, and the
 * two fighters run in either order within a frame. P. Jack's 0x309 goes on
 * to his last hit (0x30B) at frame 31, as his victim's lift ends. */
static int pair_ends(unsigned s) {
    uint32_t actor=tekken3_actor(s),record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);
    unsigned frame=psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME);
    if((int16_t)psx_mod_read_half(actor+0x74)<=0 || psx_mod_read_word(actor+0x1a4))return 1;
    uint32_t e=psx_mod_read_word(record+12);
    for(unsigned k=0;k<256;k++,e+=12) {
        unsigned command=psx_mod_read_half(e),window=psx_mod_read_byte(e+9);
        if(command==0x10 && window>=frame && window<=frame+6)return 1;
        if(command==0xc000)break;
    }
    return 0;
}
void __wrap_func_8002D178(CPUState *cpu) {
    unsigned player=cpu->gpr[4]==TEKKEN3_ACTOR1?1:0;
    unsigned id=(uint16_t)cpu->gpr[5];
    if(air_hit_victim && cpu->gpr[31]==0x8002d7e0 && (cpu->pc==0 || cpu->pc==0x8002d178))air_hit_pair_start(cpu->gpr[4]);
    if((cpu->pc==0 || cpu->pc==0x8002d178) && id>=SLOT_BASE && id<SLOT_BASE+2*SLOT_STRIDE) {
        /* A guest move ID names its graph: a reaction row can animate the
         * other fighter, whose own graph may be another guest's or native. */
        unsigned s=(id-SLOT_BASE)/SLOT_STRIDE,index=(id-SLOT_BASE)%SLOT_STRIDE;
        /* A fighter still on the pack player s left at a switch (B147): its
         * moves name that pack's records, kept in the other area. */
        int old=(cpu->gpr[4]==TEKKEN3_ACTOR0 || cpu->gpr[4]==TEKKEN3_ACTOR1) && on_retired(s,cpu->gpr[4]);
        const GuestCombat *pack=old?&retired[s]:&slots[s];
        uint32_t records=old?retired_records[s]:players[s].records;
        unsigned native=pack->loaded && index<pack->count?pack->recovery[index]:0;
        /* Not while the victim still plays one of the guest's unique clips:
         * the throw goes on as a pair. Jack-2's victim clip 809 ends on
         * record 78, the ground state that is also engine alias 0x9C; sent to
         * its own 0x9C, the victim stopped at frame 1 and the thrower (810)
         * at frame 62 of 194, before the laughs. Leaving 78 (get-up), it
         * takes its own moves as before. */
        if(pack->loaded && index<pack->count && records) {
            uint32_t base=records,end=base+pack->count*56;
            uint32_t current=psx_mod_read_word(cpu->gpr[4]+TEKKEN3_ACTOR_MOVE);
            uint32_t thrower=tekken3_actor_word(s,TEKKEN3_ACTOR_MOVE);
            /* Nor while the guest still plays its own side of the throw (a
             * unique clip of its own: Jack-2's 810 lasts 194 frames, past the
             * victim's 78 - leaving it early froze both at frame 122). The
             * throw is known by the guest's throw flag (+0x74 > 0, 1 through
             * all of 810): a record without an engine alias alone also means
             * the guest's stance, and a victim waiting for that - Kuma thrown
             * by Kazuya - got up with the guest's clips and the CPU then
             * played the guest's moves through them. */
            int throwing=(int16_t)tekken3_actor_half(s,0x74)>0;
            int unique_throw=s!=player && throwing && thrower>=base && thrower<end && (thrower-base)%56==0 &&
                             !pack->recovery[(thrower-base)/56];
            int on_guest=current>=base && current<end && (current-base)%56==0;
            /* The end of a victim's clip back on its feet: the engine looks
             * ahead (0x8002DBFC, asking at 0x8002DC00) into the list of the
             * clip it ends on, with the victim's pad, and takes the entry
             * found there, half-turn included. TTT1 (0x800FDB40) reads that
             * alias in the victim's own table: P. Jack's Megaton Punishment
             * lifts it (0x80083380), ends on its dash (0x41), whose list
             * sends it on running (0x0210, no half-turn) or, 1+2 mashed, into
             * its own 1+2 - then the last hit lands from the front, or as a
             * counter (B42). On the guest's dash instead, every entry was
             * refused and the end's half-turn cancelled the clip's 0x7FFF
             * turn: hit from behind, never a counter. Only on a standing
             * record (flags & 0x3000 clear: Jack-2's 809 ends lying on 78),
             * and when the pair ends with this frame (pair_ends): leaving
             * the guest's clips while its throw goes on froze both. */
            int lookahead=s!=player && on_guest && native && cpu->gpr[31]==0x8002dc08 &&
                          !(psx_mod_read_word(base+index*56+4)&0x3000) && pair_ends(s);
            /* The look-ahead reads the list with the victim's directions of
             * the frame (+0x402, set again each frame by 0x8002C580). TTT1's
             * dash takes any direction to 0x3D, flags 0x842, and the last hit
             * launches from the front as with none. A native's T3 dash list
             * differs: back is its back step, guarding from its first frame
             * (0x1052: the guard reaction, the victim left standing and
             * turning), and forward matches nothing, back on the guest's dash
             * (hit from behind). Neutral (5) for this frame, whatever the
             * victim's list; the buttons still count (1+2 mashed: the
             * counter, B42). B68. */
            if(lookahead)psx_mod_write_half(cpu->gpr[4]+0x402,0x200);
            /* A victim's unique clip only holds it while the throw goes on: a
             * plain hit's reaction (Paul's 422, crouched) would have kept the
             * CPU in the attacker's crouch 15 for its 70 frames. */
            if(!lookahead && ((on_guest && !pack->recovery[(current-base)/56] && (throwing || s==player)) || unique_throw))
                native=0;
            /* The other way round: out of the unique clips, on a record with
             * an engine alias, towards one without. Paul's TTT1 moves (native
             * pack, 284 aliases) end a crouched reaction (422) on his crouch
             * 15 (alias 40), which loops with 16 (none): a CPU hit there
             * crouched in Paul's clips until the next hit. It takes its own
             * entry for the record it stands on. Not for a hit's reaction
             * (0x8002EBA4 asks at 0x8002EE70): P. Jack's Megaton Punishment
             * leaves its victim on his dash (record 3, aliases 0x1B / 0x1C)
             * as the last hit lands, and its launch (0x2298..0x229C, no
             * alias) became the victim's own dash, then run - no fall, and
             * 1+2 mashed there started the victim's running moves (B42).
             * Nor at the start of a pair (0x8002D75C asks at 0x8002D7D8): a
             * ground throw takes a victim lying on a record of the pack that
             * is an engine alias too (0x99, the down state a throw of the
             * pack left it on), and its clip of the throw (no alias) became
             * the victim's own down state - 60 frames lying, then its get-up,
             * beside a thrower playing the whole throw alone. */
            else if(!native && s!=player && on_guest && cpu->gpr[31]!=0x8002ee78 && cpu->gpr[31]!=0x8002d7e0)
                native=pack->recovery[(current-base)/56];
            /* A DR reaction's victim, on the pack's records, stays on them over DR's floor
             * (tekken3_dr_ground_record): lying, rolling, rising as DR does, not on its own
             * Tekken 3 down states the records also stand for. Its get-up's end, crouch or
             * stance, is its own again. */
            if(native && s!=player && on_guest && !old && tekken3_dr_ground_record(s,index))native=0;
            /* DR's lying loop (dwKAM_00U: its end goes to itself) waits for the player's way up;
             * Tekken 3's CPU knows none of DR's lying states and lay there for good, then a
             * whole loop (60 frames) before rising. A CPU victim sent to such a loop takes at
             * once one of the ways up its list offers (standing or crouched get-up, roll,
             * rising kick), drawn at random; the attract's demo too (tekken3_context.h: no pad
             * drives either side). Practice's dummy (mode 5) is no CPU: the game
             * presses up for it while its move is a down state (attributes 0x204), which
             * DR's lying records are not; it takes the get-up up gives
             * (command 0x38B0: cOKI_00 face up, Co_UToki face down) and keeps still after it.
             * Not when the pad drives it (its action CONTROLLER, 8: the side is a human's). */
            if(s!=player && on_guest && !old && !native && tekken3_side_padless(tekken3_side(player)) &&
               tekken3_dr_ground_record(s,index)==1) {
                unsigned ups[64],n=0,loop=0,plain=0,practice=tekken3_mode()==TEKKEN3_MODE_PRACTICE,
                         dummy=practice && psx_mod_read_byte(0x800b8bdd)!=8;
                uint32_t target=base+index*56,e=psx_mod_read_word(target+12);
                for(unsigned k=0;k<256;k++,e+=12)
                    if(psx_mod_read_half(e)==0xc000){loop=psx_mod_read_half(e+6)==id;break;}
                e=psx_mod_read_word(target+12);
                for(unsigned k=0;loop && k<256 && n<64;k++,e+=12) {
                    unsigned command=psx_mod_read_half(e),to=psx_mod_read_half(e+6);
                    if(command==0xc000)break;
                    if(to>=SLOT_BASE+s*SLOT_STRIDE && to<SLOT_BASE+s*SLOT_STRIDE+pack->count &&
                       tekken3_dr_ground_record(s,to-SLOT_BASE-s*SLOT_STRIDE)==2) {
                        if(command==0x38b0 && !plain)plain=to;
                        ups[n++]=to;
                    }
                }
                if(practice)n=0;
                if(dummy && plain){id=plain;index=(id-SLOT_BASE)%SLOT_STRIDE;cpu->gpr[5]=id;}
                static unsigned rise_draw=0x2545f491u;
                TEKKEN3_KEEP_HERE("combat.rise.rise_draw",rise_draw);
                if(n) {
                    id=ups[((rise_draw=rise_draw*1103515245u+12345u)>>16)%n];index=(id-SLOT_BASE)%SLOT_STRIDE;
                    cpu->gpr[5]=id;
                }
            }
        }
        if(native && cpu->gpr[4]==tekken3_actor(player) &&
           !(player==s && tekken3_ttt1_moves(player))) {
            /* Another fighter (a throw's victim) left the guest's unique
             * clip for an engine entry - get-up, crouch, stance: it takes
             * its own, from its own table, not the guest's graph. */
            cpu->gpr[5]=native-1;
            if(psx_mod_read_half(cpu->gpr[4]+0x1a0)==id)psx_mod_write_half(cpu->gpr[4]+0x1a0,native-1);
            __real_func_8002D178(cpu);return;
        }
        if(old && index<pack->count) {
            cpu->gpr[2]=records+index*56;cpu->pc=cpu->gpr[31];return;
        }
        if(slots[s].loaded && index<slots[s].count && ready(s)) {
            cpu->gpr[2]=players[s].records+index*56;cpu->pc=cpu->gpr[31];return;
        }
    }
    if((cpu->pc==0 || cpu->pc==0x8002d178) && cpu->gpr[4]==tekken3_actor(player) && ready(player)) {
        const GuestCombat *c=&slots[player];
        static unsigned char reported[2][4023];
        if(id<4023 && id!=3 && !c->native_aliases[id] && !reported[player][id] &&
            psx_mod_read_word(players[player].alias_table+id*4)==players[player].records+c->neutral*56) {
            reported[player][id]=1;LOG_ERROR("%s, unmapped native entry %04X requested by P%u",tekken3_guest_name_for(player),id,player+1);
        }
        if(id==3) {
            cpu->gpr[2]=players[player].records+c->neutral*56;cpu->pc=cpu->gpr[31];return;
        }
    }
    __real_func_8002D178(cpu);
}
/* The cinematic engine's poses (src/tekken3_cine.c): its actors play
 * records whose clip is a sentinel of its own. */
static const uint16_t *pose(uint32_t clip,int frame) {
    const uint16_t *cine=tekken3_cine_clip_pose(clip);
    if(cine)return cine;
    for(unsigned k=0;k<4;k++) {
        const GuestCombat *c=k<2?&slots[k]:&retired[k-2];
        if(!c->loaded || clip<c->guest)continue;
        unsigned index=0;
        while(index<c->count && c->clip_addresses[index]!=clip)index++;
        if(index==c->count)continue;
        unsigned offset=c->clip_offsets[index],n=tekken3_rd32(c->data+offset)&255;
        if((tekken3_rd32(c->data+offset)&0xffffff00)!=0x4a554e00 || tekken3_rd32(c->data+offset+4)!=57 || !n || offset+8+n*114>c->size)return NULL;
        if(frame<0)frame=0;if((unsigned)frame>=n)frame=n-1;
        return (const uint16_t*)(c->data+offset+8+frame*114);
    }
    return NULL;
}
const uint16_t *tekken3_ttt1_decoded_pose(uint32_t input) {
    if(psx_mod_read_word(input+8)!=0x504e554a)return NULL;
    uint32_t clip=psx_mod_read_word(input+12);
    return pose(clip,psx_mod_read_half(input+16));
}
/* The height of the hips in a pack's animation, on its frame (from 0); 0 for a clip that is not a pack's. */
int tekken3_ttt1_pose_height(uint32_t clip,int frame) {
    const uint16_t *p=pose(clip,frame);
    return p?(int16_t)p[1]:0;
}
static int decode_pose(CPUState *cpu,int full) {
    const uint16_t *p=pose(cpu->gpr[4],(int)cpu->gpr[6]);if(!p)return 0;
    uint32_t out=cpu->gpr[5],angle=p[0],table=TEKKEN3_SIN_TABLE+((angle>>3)&0x1ffe);
    int32_t s=(int16_t)psx_mod_read_half(table),c=(int16_t)psx_mod_read_half(table+0x800),distance=(int16_t)p[2];
    if(full)for(unsigned i=0;i<49;i++)psx_mod_write_half(out+i*2,0);
    psx_mod_write_half(out,(uint16_t)((s*distance)>>12));
    psx_mod_write_half(out+2,(uint16_t)-(int16_t)p[1]);
    psx_mod_write_half(out+4,(uint16_t)((c*distance)>>12));
    if(full) {
        psx_mod_write_word(out+8,0x504e554a);
        psx_mod_write_word(out+12,cpu->gpr[4]);
        psx_mod_write_half(out+16,(uint16_t)((int)cpu->gpr[6]<0?0:cpu->gpr[6]));
    }
    cpu->pc=cpu->gpr[31];return 1;
}
void __wrap_func_80038B4C(CPUState *cpu) {
    if((cpu->pc==0 || cpu->pc==0x80038b4c) && decode_pose(cpu,1))return;
    __real_func_80038B4C(cpu);
}
void __wrap_func_800389C0(CPUState *cpu) {
    if((cpu->pc==0 || cpu->pc==0x800389c0) && decode_pose(cpu,0))return;
    __real_func_800389C0(cpu);
}
/* What tekken3_player.c reads of a player here (tekken3_player.h): its pack's
 * slot. Read only. */
void tekken3_combat_player_inputs(unsigned player,Tekken3CombatInputs *in) {
    memset(in,0,sizeof *in);
    if(player>1)return;
    in->loaded=slots[player].loaded!=0;in->v2=slots[player].v2!=0;in->tables=slots[player].tables!=NULL;
    in->attempted=slots[player].attempted!=0;
    in->generation=slots[player].generation;
}
/* A pack's file, for the state that carries what was changed in its bytes since they were read (tekken3_state.h). */
static int pack_file(const void *context,char *path,unsigned size) {
    const GuestCombat *c=(const GuestCombat*)context;
    const char *root=tekken3_ttt1_asset_root();
    if(!root || !c->file[0])return 0;
    return snprintf(path,size,"%s/%s",root,c->file)<(int)size;
}
/* A pack whose file is no longer the one its state was saved with came back without its bytes:
 * dropped, and read again as for a new fighter. */
static void after_state_load(Tekken3StateLoad load) {
    (void)load;
    for(unsigned s=0;s<2;s++) {
        if(slots[s].loaded && !slots[s].data)free_combat(&slots[s]);
        if(retired[s].loaded && !retired[s].data)free_combat(&retired[s]);
    }
}
/* What this module keeps in save states (tekken3_state.h): the packs of moves in place, with the bytes read from their files, where their records and tables are in the mod's memory, the fight's running state. Not the effect packs it reads again, the settings, nor what the renderer was told. */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    tekken3_state_after(after_state_load);
    TEKKEN3_KEEP(combat,face_record); TEKKEN3_KEEP(combat,face_frame); TEKKEN3_KEEP(combat,cpu_decided);
    TEKKEN3_KEEP(combat,slots); TEKKEN3_KEEP(combat,retired); TEKKEN3_KEEP(combat,switching);
    TEKKEN3_KEEP(combat,retired_records); TEKKEN3_KEEP(combat,players); TEKKEN3_KEEP(combat,alias_links);
    TEKKEN3_KEEP(combat,rx_shift); TEKKEN3_KEEP(combat,push_shift); TEKKEN3_KEEP(combat,counter_shift);
    TEKKEN3_KEEP(combat,push_table); TEKKEN3_KEEP(combat,merged_side); TEKKEN3_KEEP(combat,fighter_timer);
    TEKKEN3_KEEP(combat,beams); TEKKEN3_KEEP(combat,sweep); TEKKEN3_KEEP(combat,dodges);
    TEKKEN3_KEEP(combat,air_hit_victim); TEKKEN3_KEEP(combat,air_hit_record);
    TEKKEN3_KEEP_BLOCK(combat,merged_buf[0]); TEKKEN3_KEEP_BLOCK(combat,merged_buf[1]);
    TEKKEN3_KEEP_BLOCK(combat,merged_events);
    for(unsigned s=0;s<2;s++) {
        static const char *const names[2][2][7]={
            {{"combat.slots[0].data","combat.slots[0].tables","combat.slots[0].events","combat.slots[0].hit_effect",
              "combat.slots[0].hfx.data","combat.players[0].lasers","combat.players[0].blades"},
             {"combat.slots[1].data","combat.slots[1].tables","combat.slots[1].events","combat.slots[1].hit_effect",
              "combat.slots[1].hfx.data","combat.players[1].lasers","combat.players[1].blades"}},
            {{"combat.retired[0].data","combat.retired[0].tables","combat.retired[0].events","combat.retired[0].hit_effect",
              "combat.retired[0].hfx.data",NULL,NULL},
             {"combat.retired[1].data","combat.retired[1].tables","combat.retired[1].events","combat.retired[1].hit_effect",
              "combat.retired[1].hfx.data",NULL,NULL}}};
        for(unsigned k=0;k<2;k++) {
            GuestCombat *c=k?&retired[s]:&slots[s];
            tekken3_state_keep_file_buffer(names[k][s][0],&c->data,&c->size,pack_file,c);
            tekken3_state_keep_buffer(names[k][s][1],&c->tables,(const uint32_t*)&c->table_bytes,1);
            tekken3_state_keep_buffer(names[k][s][2],&c->events,(const uint32_t*)&c->event_bytes,1);
            tekken3_state_keep_buffer(names[k][s][3],&c->effect.hit_effect,(const uint32_t*)&c->effect.hit_effect_frames,576);
            tekken3_state_keep_buffer(names[k][s][4],&c->effect.hfx.data,(const uint32_t*)&c->effect.hfx.bytes,1);
        }
        tekken3_state_keep_buffer(names[0][s][5],&players[s].lasers,&slots[s].count,1);
        tekken3_state_keep_buffer(names[0][s][6],&players[s].blades,&slots[s].count,4);
    }
}
