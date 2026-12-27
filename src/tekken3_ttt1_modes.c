/* The TTT1 roster in the game modes: the fighters beaten and the ends of
 * Survival, Time Attack and Tekken Force, the CPU opponents of Arcade, Time
 * Attack and Survival, Team Battle's teams, Tekken Ball's draw. */
#include "tekken3_dr_engine.h"
#include "tekken3_game.h"
#include "tekken3_context.h"
#include "tekken3_bytes.h"
#include "tekken3_t3_roster.h"
#include "mod_plugins.h"
#include "psx_runtime.h"
#include "gpu_render.h"
#include "gpu.h"
#include "psx_sha256.h"
#include "tekken3_ttt1_assets.h"
#include "tekken3_ttt1_ui_palette.h"
#include "tekken3_stage_source.h"
#include "tekken3_bgm_select.h"
#include "tekken3_stage_select.h"
#include "tekken3_ttt1_roster.h"
#include "tekken3_ttt1_roster_shared.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_dr_content.h"
#include "tekken3_native_moves.h"
#include "tekken3_ttt1_records.h"
#include "tekken3_arcade_stages.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_cine.h"
#include "tekken3_player.h"
#include "tekken3_state.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <time.h>
#define LOG_MODULE "TTT1 characters"
#include "tekken3_log.h"

/* Survival's results (state 14) list the fighters beaten by character, ID
 * * 4 with no costume, and a count each. The CPU's fighter of each fight
 * won is noted here (survival_tick): a character beaten only as Panda or
 * Tiger shows that face; beaten in both, it keeps the stock one, the
 * screen having a single cell for the two. */
enum { BEATEN_STOCK=1, BEATEN_ALT=2 };
static uint8_t survival_beaten[23];
const Tekken3Guest *tekken3_roster_survival_face(unsigned id) {
    if(id>=sizeof survival_beaten || survival_beaten[id]!=BEATEN_ALT)return NULL;
    for(unsigned a=0;a<ALT_FACES;a++)if(alt_face_id[a]==id)return alt_face(id,alt_face_costume[a]);
    return NULL;
}
/* The same overlay draws Time Attack's end (state 13 on): TIME ATTACK
 * CLEAR's beaten fighters come from the opponent list (0x800AFB18, 4 bytes
 * per stage: ID, costume, stage), where cpu-guests puts guests, and are
 * drawn from the stock icon sheet by ID. That overlay runs compiled: reads
 * of the mod's memory (0x9F...) come back all ones there, and the Tag page
 * tiles' VRAM holds part of the screen's own picture. So each guest on the
 * list borrows a stock fighter the list does not show, as in the attract
 * rankings: the guest's tile and palette lie over that fighter's icon, and
 * the list names that fighter until the end screens are gone. The run is
 * over, the list only feeds these screens by then. */
enum { TA_LIST=0x800afb18u };
enum { TA_STAGES=10 };
static int ta_beaten_active,sv_beaten_active,fo_beaten_active;
static uint8_t ta_beaten_list[TA_STAGES],ta_beaten_costume[TA_STAGES],ta_beaten_slot[TA_STAGES];
/* The face a list entry shows on its own: a guest's, or Panda's or Tiger's
 * (the CPU fights in a costume too), else none. */
static const Tekken3Guest *ta_beaten_face(unsigned i) {
    int k=tekken3_guest_character(ta_beaten_list[i]);
    return k>=0?&tekken3_roster[k]:alt_face(ta_beaten_list[i],ta_beaten_costume[i]);
}
void tekken3_roster_time_attack_beaten(unsigned state) {
    int end=time_attack_end(state) && results_overlay_stock();
    if(!end) {
        if(!ta_beaten_active)return;
        for(unsigned i=0;i<TA_STAGES;i++)if(ta_beaten_slot[i])psx_mod_write_byte(TA_LIST+i*4,ta_beaten_list[i]);
        ta_beaten_active=0;tekken3_roster_faces_held=sv_beaten_active||fo_beaten_active;if(!tekken3_roster_faces_held)tekken3_ranking_faces_restore();
        return;
    }
    if(!ta_beaten_active) {
        int used[GUEST_ID]={0},any=0;
        for(unsigned i=0;i<TA_STAGES;i++) {
            unsigned id=psx_mod_read_byte(TA_LIST+i*4);
            if(id<GUEST_ID)used[id]=1;
            ta_beaten_slot[i]=0;ta_beaten_list[i]=psx_mod_read_byte(TA_LIST+i*4);
            ta_beaten_costume[i]=psx_mod_read_byte(TA_LIST+i*4+1);
            any|=ta_beaten_face(i)!=NULL;
        }
        unsigned player=psx_mod_read_byte(0x800afb14);
        if(player<GUEST_ID)used[player]=1;
        if(!any)return;
        /* From 19 down: the icon routine draws 20 (True Ogre) and 21
         * (Crow / Hawk) its own way. */
        int next=19;
        for(unsigned i=0;i<TA_STAGES;i++) {
            if(!ta_beaten_face(i))continue;
            while(next>=0 && (used[next] || !tekken3_ranking_face_ok((unsigned)next)))next--;
            if(next<0)break;
            used[next]=1;ta_beaten_slot[i]=(uint8_t)(next+1);
            psx_mod_write_byte(TA_LIST+i*4,(uint8_t)next);
        }
        ta_beaten_active=1;tekken3_roster_faces_held=1;
    }
    /* Every frame, as the rankings do: the screen may reload its sheet. */
    for(unsigned i=0;i<TA_STAGES;i++)
        if(ta_beaten_slot[i])tekken3_roster_face_lend(ta_beaten_slot[i]-1u,ta_beaten_face(i));
}
/* SURVIVAL RESULTS (state 14 in Survival, mode 4) shows each fighter beaten
 * with how many times, from the run's counters (0x800AFA88 + 0x60 + 2 * ID,
 * a halfword each), and totals them: it walks IDs 0..21 only, so a guest
 * beaten (its counter past the table) was neither shown nor counted. Each
 * such guest borrows a stock fighter not beaten in the run (counter 0): the
 * guest's count goes in that fighter's counter and the guest's tile over
 * its icon, as on TIME ATTACK CLEAR, until the screen is gone. */
enum { SURVIVAL_COUNTS=TEKKEN3_MODE+0x60 };
static uint8_t sv_lent_to[GUEST_ID];                 /* stock slot -> guest ID + 1 */
static uint16_t sv_guest_wins[ROSTER_MAX];           /* fights won against each roster entry, this run */
void tekken3_roster_survival_guests_beaten(unsigned state) {
    int on=state==TEKKEN3_SCREEN_SURVIVAL_RESULTS && tekken3_mode()==TEKKEN3_MODE_SURVIVAL;
    if(!on) {
        if(!sv_beaten_active)return;
        for(unsigned s=0;s<GUEST_ID;s++)if(sv_lent_to[s]) {
            if(tekken3_mode()==TEKKEN3_MODE_SURVIVAL)psx_mod_write_half(SURVIVAL_COUNTS+s*2,0);
            sv_lent_to[s]=0;
        }
        sv_beaten_active=0;tekken3_roster_faces_held=ta_beaten_active||fo_beaten_active;if(!tekken3_roster_faces_held)tekken3_ranking_faces_restore();
        return;
    }
    if(!sv_beaten_active) {
        memset(sv_lent_to,0,sizeof sv_lent_to);
        int next=19;
        for(unsigned k=0;k<ROSTER_MAX;k++) {
            unsigned n=entry_used(k)?sv_guest_wins[k]:0,id=entry_id(k);
            if(!n)continue;
            while(next>=0 && (psx_mod_read_half(SURVIVAL_COUNTS+next*2) || !tekken3_ranking_face_ok((unsigned)next)))next--;
            if(next<0)break;
            psx_mod_write_half(SURVIVAL_COUNTS+next*2,(uint16_t)n);
            sv_lent_to[next]=(uint8_t)(id+1);next--;
        }
        sv_beaten_active=1;tekken3_roster_faces_held=1;
    }
    for(unsigned s=0;s<GUEST_ID;s++)if(sv_lent_to[s])tekken3_ranking_face(s,sv_lent_to[s]-1u);
}
/* Tekken Force's end (state 15 in mode 8) shows the bosses beaten from the
 * run's list, a byte each, ID * 4 + costume, at 0x800AFAC9 (F02: a guest
 * may be a boss). They are drawn from the stock icon sheet by ID: a guest's
 * came out black, Panda showed Kuma. Each borrows a stock fighter the list
 * does not show, as on TIME ATTACK CLEAR, until the screen is gone. */
enum { FORCE_END_STATE=15, FORCE_BOSSES=4 };
enum { FORCE_BEATEN=0x800afac9u };
static uint8_t fo_beaten[FORCE_BOSSES],fo_slot[FORCE_BOSSES];
static const Tekken3Guest *fo_beaten_face(unsigned i) {
    unsigned id=fo_beaten[i]>>2;int k=tekken3_guest_character(id);
    return k>=0?&tekken3_roster[k]:alt_face(id,fo_beaten[i]&3);
}
void tekken3_roster_force_bosses_beaten(unsigned state) {
    int on=state==FORCE_END_STATE && tekken3_mode()==TEKKEN3_MODE_TEKKEN_FORCE;
    if(!on) {
        if(!fo_beaten_active)return;
        for(unsigned i=0;i<FORCE_BOSSES;i++)if(fo_slot[i])psx_mod_write_byte(FORCE_BEATEN+i,fo_beaten[i]);
        fo_beaten_active=0;tekken3_roster_faces_held=ta_beaten_active||sv_beaten_active;if(!tekken3_roster_faces_held)tekken3_ranking_faces_restore();
        return;
    }
    if(!fo_beaten_active) {
        int used[GUEST_ID]={0},any=0;
        for(unsigned i=0;i<FORCE_BOSSES;i++) {
            fo_slot[i]=0;fo_beaten[i]=psx_mod_read_byte(FORCE_BEATEN+i);
            if(fo_beaten[i]>>2<GUEST_ID)used[fo_beaten[i]>>2]=1;
            any|=fo_beaten_face(i)!=NULL;
        }
        unsigned player=psx_mod_read_half(TEKKEN3_FIGHTER_IDS);
        if(player<GUEST_ID)used[player]=1;
        if(!any)return;
        int next=19;                                 /* 20 and 21 have icons of their own */
        for(unsigned i=0;i<FORCE_BOSSES;i++) {
            if(!fo_beaten_face(i))continue;
            while(next>=0 && (used[next] || !tekken3_ranking_face_ok((unsigned)next)))next--;
            if(next<0)break;
            used[next]=1;fo_slot[i]=(uint8_t)(next+1);
            psx_mod_write_byte(FORCE_BEATEN+i,(uint8_t)(next*4));
        }
        fo_beaten_active=1;tekken3_roster_faces_held=1;
    }
    for(unsigned i=0;i<FORCE_BOSSES;i++)if(fo_slot[i])tekken3_roster_face_lend(fo_slot[i]-1u,fo_beaten_face(i));
}
/* The CPU's fighter of the current Survival fight (ID * 4 + costume), noted
 * as beaten when the next fight loads. A new run starts at the selector. */
void tekken3_roster_survival_tick(unsigned state) {
    static int current=-1;
    TEKKEN3_KEEP_HERE("modes.lift.current",current);
    if(tekken3_mode()!=TEKKEN3_MODE_SURVIVAL){current=-1;return;}
    /* The wins above the health bars (0x800AFACC) is the sum of the counters
     * of IDs 0..21, set when a fight is won (0x800B16A8): a guest's win goes
     * in a counter past the table and is left out. The bottom line and the
     * ranking read the stage count (0x800AFAAC), which is right. */
    if(psx_mod_read_word(0x800afacc)!=psx_mod_read_word(TEKKEN3_MODE_PROGRESS))psx_mod_write_word(0x800afacc,psx_mod_read_word(TEKKEN3_MODE_PROGRESS));
    if(state==TEKKEN3_SCREEN_SELECTOR){memset(survival_beaten,0,sizeof survival_beaten);memset(sv_guest_wins,0,sizeof sv_guest_wins);current=-1;return;}
    if(state==TEKKEN3_SCREEN_FIGHT && tekken3_phase()>=TEKKEN3_FIGHT_PHASE_READY) {
        for(unsigned p=0;p<2;p++)if(tekken3_side(p)==TEKKEN3_SIDE_CPU)
            current=(int)(psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2)*4+(psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+p*2)&3));
    } else if(state==TEKKEN3_SCREEN_LOADING && current>=0) {
        unsigned id=(unsigned)current>>2;
        if(id<sizeof survival_beaten)survival_beaten[id]|=alt_face(id,(unsigned)current&3)?BEATEN_ALT:BEATEN_STOCK;
        else if(tekken3_guest_character(id)>=0)sv_guest_wins[tekken3_guest_character(id)]++;
        current=-1;
    }
}
/* Guests as the CPU's opponents in Arcade and Time Attack (design choice,
 * 2026-09-25). 0x800B1FCC draws the ten stock
 * opponents at the player's validation into 0x800AFB18 (4 bytes: fighter,
 * costume, stage number): stages 1-4 among the first
 * ten fighters, 5-8 among the rest, 9 Heihachi (Jin for a Heihachi player),
 * 10 Ogre. Its masks are 32-bit words and stop at ID 21, so the list is
 * rewritten afterwards, once per list, while the loading screen shows
 * stage 1: 1 or 2 extras (guests and DR characters together, one draw for
 * all: a design choice, 2026-10-26) take the place of drawn fighters at
 * stages 5-8, and one game in BOSS_ONE_IN, Devil, Angel, Unknown or a DR
 * hidden boss (its engine data: hidden_boss) replaces the stage 9 boss. Never the player's own fighter. TEKKEN3_CPU_GUESTS="min,max,boss"
 * overrides (0,0,0: no guest), "min,max,boss,key" names that boss (tests). */
enum { OPPONENT_COUNT=10 };
static unsigned guests_min=1,guests_max=2,boss_one_in=4;
static char boss_key[32];
/* Mokujin (15) is the one stock fighter the game's own draws leave out of
 * Time Attack, Survival, Tekken Ball and the CPU's Team Battle team: they
 * may swap a drawn fighter for him as for a guest (pool entry NO_GUEST),
 * once he is unlocked (bit 15 of the available fighters, 0x80097EF0). */
enum { NO_GUEST=0xff };
static int mokujin_unlocked(void){return (psx_mod_read_word(TEKKEN3_UNLOCKED_FIGHTERS)>>TEKKEN3_T3_MOKUJIN&1)!=0;}
void tekken3_roster_opponents_tick(unsigned state) {
    static unsigned char written[OPPONENT_COUNT*4];
    TEKKEN3_KEEP_HERE("modes.opponents.written",written);
    static int configured;
    if(!configured) {
        configured=1;
        const char *e=getenv("TEKKEN3_CPU_GUESTS");
        unsigned a,b,c;
        if(e && sscanf(e,"%u,%u,%u,%31s",&a,&b,&c,boss_key)>=3 && a<=b && b<=4){guests_min=a;guests_max=b;boss_one_in=c;}
    }
    unsigned mode=tekken3_mode();
    if(state!=TEKKEN3_SCREEN_LOADING || (mode!=TEKKEN3_MODE_ARCADE && mode!=TEKKEN3_MODE_TIME_ATTACK) || psx_mod_read_word(TEKKEN3_MODE_PROGRESS)!=0)return;
    unsigned char list[OPPONENT_COUNT*4];
    for(unsigned i=0;i<sizeof list;i++)list[i]=psx_mod_read_byte(OPPONENTS+i);
    if(list[9*4]!=14 || !memcmp(list,written,sizeof list))return;      /* not built yet, or ours */
    unsigned human=tekken3_side(0)==TEKKEN3_SIDE_HUMAN?0:1,player=psx_mod_read_half(TEKKEN3_FIGHTER_IDS+human*2);
    unsigned pool[ROSTER_MAX+1],bosses[ROSTER_MAX],n=0,nb=0;
    for(unsigned k=0;k<ROSTER_MAX;k++) {
        if(!entry_playable(k) || entry_id(k)==player)continue;
        if(hidden_boss(k))bosses[nb++]=k;else pool[n++]=k;
    }
    if(mode==TEKKEN3_MODE_TIME_ATTACK && player!=TEKKEN3_T3_MOKUJIN && mokujin_unlocked())pool[n++]=NO_GUEST;   /* Arcade's own draw has him */
    unsigned count=guests_max>guests_min?guests_min+tekken3_roster_draw(guests_max-guests_min+1):guests_min,extras=n;
    unsigned stages[4]={4,5,6,7};
    for(unsigned i=0;i<count && n;i++) {
        unsigned s=i+tekken3_roster_draw(4-i),tmp=stages[i];stages[i]=stages[s];stages[s]=tmp;   /* a stage not yet taken */
        unsigned g=tekken3_roster_draw(n),k=pool[g];pool[g]=pool[--n];                             /* a guest not yet taken */
        unsigned id=k==NO_GUEST?TEKKEN3_T3_MOKUJIN:entry_id(k);
        list[stages[i]*4]=(unsigned char)id;
        LOG_INFO("%s is the CPU's stage %u opponent (%u extras)",tekken3_roster_fighter_name(id),stages[i]+1,extras);
    }
    if(nb && boss_one_in && !tekken3_roster_draw(boss_one_in)) {
        unsigned k=bosses[tekken3_roster_draw(nb)];
        for(unsigned i=0;i<nb;i++)if(!strcmp(tekken3_roster[bosses[i]].key,boss_key))k=bosses[i];
        list[8*4]=(unsigned char)entry_id(k);
        LOG_INFO("%s replaces the stage 9 boss (%u bosses)",tekken3_roster[k].name,nb);
    }
    for(unsigned i=0;i<sizeof list;i++)psx_mod_write_byte(OPPONENTS+i,list[i]);
    memcpy(written,list,sizeof list);
}
/* Guests in Survival. After each win 0x800B0B84 draws the next opponent
 * (0x800B26D0: a pool that widens with the stage number, +0x24: the first
 * ten under 7, everyone but Ogre and True Ogre under 17, then everyone; the
 * last four opponents left out), stores it in the CPU's
 * choice (0x800ADD5C + 2 * player) and calls 0x8004F0E4, whose return
 * address there is 0x800B0C00: before that call, a guest may take the drawn
 * fighter's place, as the unlocked fighters come in, from 7 wins, one fight
 * in GUEST_ONE_IN, and Devil, Angel, Unknown or a DR hidden boss with Ogre, from
 * 17, one fight in BOSS_ONE_IN; guests and DR characters in one pool. Never
 * the player's fighter nor one of the last four extras. TEKKEN3_SURVIVAL_GUESTS="guest,boss" overrides (0 = never). */
static uint32_t ball_choice;                      /* Tekken Ball: s1 + 0x70 of a draw just made */
enum { BALL_SWAP_RETURN=0x800b4848 };
static void ball_swap(unsigned player);
enum { SURVIVAL_DRAW_RETURN=0x800b0c00u };
enum { SURVIVAL_GUESTS_FROM=7, SURVIVAL_BOSSES_FROM=17 };
static unsigned survival_guest_one_in=4,survival_boss_one_in=8;
extern void __real_func_8004F0E4(CPUState*);
void __wrap_func_8004F0E4(CPUState *cpu) {
    static int recent[4]={-1,-1,-1,-1},configured;
    TEKKEN3_KEEP_HERE("modes.survival.recent",recent);
    static unsigned next_recent;
    TEKKEN3_KEEP_HERE("modes.survival.next_recent",next_recent);
    if(!configured) {
        configured=1;
        const char *e=getenv("TEKKEN3_SURVIVAL_GUESTS");
        unsigned a,b;
        if(e && sscanf(e,"%u,%u",&a,&b)==2){survival_guest_one_in=a;survival_boss_one_in=b;}
    }
    unsigned player=cpu->gpr[4];
    /* Tekken Ball: the draw just made (__wrap_func_8004CE54) was stored in
     * the CPU's choice, and 0x8004F0E4 follows it (return 0x800B4848) in the
     * same frame, before any loading: see ball_swap. */
    if((cpu->pc==0 || cpu->pc==0x8004f0e4) && player<2 && cpu->gpr[31]==BALL_SWAP_RETURN &&
       ball_choice && tekken3_mode()==TEKKEN3_MODE_TEKKEN_BALL && tekken3_ttt1_roster_enabled())
        ball_swap(player);
    if((cpu->pc==0 || cpu->pc==0x8004f0e4) && player<2 && cpu->gpr[31]==SURVIVAL_DRAW_RETURN &&
       tekken3_mode()==TEKKEN3_MODE_SURVIVAL && tekken3_ttt1_roster_enabled() && tekken3_roster_count) {
        unsigned stage=psx_mod_read_word(TEKKEN3_MODE_PROGRESS),mine=psx_mod_read_half(TEKKEN3_FIGHTER_IDS+(player^1)*2);
        unsigned pool[ROSTER_MAX+1],n=0;
        int boss=stage>=SURVIVAL_BOSSES_FROM && survival_boss_one_in && !tekken3_roster_draw(survival_boss_one_in);
        int guest=!boss && stage>=SURVIVAL_GUESTS_FROM && survival_guest_one_in && !tekken3_roster_draw(survival_guest_one_in);
        for(unsigned k=0;k<ROSTER_MAX && (boss || guest);k++) {
            int seen=0;
            for(unsigned r=0;r<4;r++)if(recent[r]==(int)k)seen=1;
            if(entry_playable(k) && entry_id(k)!=mine && !seen && hidden_boss(k)==boss)pool[n++]=k;
        }
        if(guest && mine!=TEKKEN3_T3_MOKUJIN && mokujin_unlocked()) {
            int seen=0;
            for(unsigned r=0;r<4;r++)if(recent[r]==(int)NO_GUEST)seen=1;
            if(!seen)pool[n++]=NO_GUEST;
        }
        if(n) {
            unsigned k=pool[tekken3_roster_draw(n)],id=k==NO_GUEST?TEKKEN3_T3_MOKUJIN:entry_id(k);
            psx_mod_write_half(TEKKEN3_FIGHTER_IDS+player*2,(uint16_t)id);
            recent[next_recent++%4]=(int)k;
            LOG_INFO("%s is the CPU's Survival opponent (stage %u, %u %s)",tekken3_roster_fighter_name(id),stage+1,n,
                    boss?"bosses":"extras");
        }
    }
    __real_func_8004F0E4(cpu);
}
/* Team Battle teams. 0x800B0808 builds both teams when the grid is left
 * (0x800B225C fills the places nobody picked): at 0x800AFA88 + 89 + 13 *
 * player, bytes 0..7 the members (ID * 4 + costume, 88 empty), +10 how many
 * the player picked by hand, +11 costume, +12 size. A CPU team picks
 * nothing; a human's Start with an incomplete team (the Random fill) leaves
 * the rest to the game, whose pool is the stock fighters but Mokujin (mask
 * 0x1F7FFF) and, in the CPU's case, never a guest. Right after 0x800B0808
 * returns, before the loading screen copies the first members to the
 * fighters (0x800ADD5C), this takes over the places the game filled:
 *  - a human's Random fill redraws each place over everything, guests and
 *    DR characters (all of them, the hidden bosses too) and Mokujin included, in
 *    proportion to the stock fighters left, so a place is as likely to be
 *    a guest as any one fighter is;
 *  - the CPU's team keeps its stock fighters, each place having a chance
 *    of 1 / TEAM_ONE_IN to be a guest or DR character (not Devil, Angel,
 *    Unknown) or Mokujin, at most TEAM_MAX such places; and, drawn first and
 *    apart from that cap, 1 / TEAM_BOSS_ONE_IN to be Devil, Angel or Unknown,
 *    one of them at most per team (B125, GH#173, design choice, 2026-10-28:
 *    some half of the CPU's 8-member teams have one, as Tekken 3 leaves
 *    Heihachi, Ogre and True Ogre in its draw).
 * No fighter is twice in either team; the costume stays. Every native left
 * in a filled place (the CPU's, a Random fill's) tosses its moves, Tekken 3,
 * TTT1 or DR, one share each (B229), kept for the match (tekken3_native_moves_assign). Mokujin is
 * subject to his unlock. TEKKEN3_TEAM_GUESTS="one_in,max[,boss_one_in]" sets
 * the CPU's rates (max 0 = no guest, boss_one_in 0 = no boss).
 * TEKKEN3_TEAM_FILL_NATIVE=<id> (benches, F37) makes a human's first filled
 * place that native, never redrawn (tools/test_f37_xiaoyu_random.py). */
enum { TEAMS=TEKKEN3_MODE+89 };
enum { TEAM_STRIDE=13, TEAM_EMPTY=88, RANDOM_FILL_POOL=0x1f7fff };
static unsigned team_one_in=4,team_max=2,team_boss_one_in=12;
void tekken3_roster_team_tick(unsigned state) {
    static unsigned char written[2][8];
    TEKKEN3_KEEP_HERE("modes.team.written",written);
    static int built;
    TEKKEN3_KEEP_HERE("modes.team.built",built);
    static int configured;
    if(!configured) {
        configured=1;
        const char *e=getenv("TEKKEN3_TEAM_GUESTS");
        unsigned a,b,c;
        int got=e?sscanf(e,"%u,%u,%u",&a,&b,&c):0;
        if(got>=2 && a){team_one_in=a;team_max=b;}
        if(got==3)team_boss_one_in=c;
    }
    if(state==TEKKEN3_SCREEN_VS_GRID){built=0;return;}
    if(state!=TEKKEN3_SCREEN_LOADING || tekken3_mode()!=TEKKEN3_MODE_TEAM_BATTLE || !tekken3_ttt1_roster_enabled())return;
    if(built){
        int same=1;
        for(unsigned p=0;p<2;p++)for(unsigned i=0;i<8;i++)if(psx_mod_read_byte(TEAMS+p*TEAM_STRIDE+i)!=written[p][i])same=0;
        if(same)return;
    }
    int first_swapped[2]={0,0};
    for(unsigned p=0;p<2;p++) {
        int human=tekken3_side(p)==TEKKEN3_SIDE_HUMAN;
        uint32_t team=TEAMS+p*TEAM_STRIDE;
        unsigned size=psx_mod_read_byte(team+12),chosen=human?psx_mod_read_byte(team+10):0;
        if(size<1 || size>8 || chosen>=size)continue;                    /* nothing left to the game */
        unsigned char members[8];
        for(unsigned i=0;i<8;i++)members[i]=psx_mod_read_byte(team+i);
        unsigned placed=0;
        int boss_in=0;
        for(unsigned i=chosen;i<size;i++) {
            if(members[i]==TEAM_EMPTY)continue;
            const char *forced=human && i==chosen?getenv("TEKKEN3_TEAM_FILL_NATIVE"):NULL;
            if(forced && *forced && (unsigned)atoi(forced)<TEKKEN3_T3_FIGHTERS) {
                unsigned id=(unsigned)atoi(forced);
                members[i]=(unsigned char)(id*4+(members[i]&3));
                psx_mod_write_byte(team+i,members[i]);
                if(i==0){psx_mod_write_half(TEKKEN3_FIGHTER_IDS+p*2,(uint16_t)id);psx_mod_write_half(TEKKEN3_FIGHTER_COSTUMES+p*2,(uint16_t)(members[i]&3));first_swapped[p]=1;}
                LOG_INFO("fighter %u placed by TEKKEN3_TEAM_FILL_NATIVE in P%u's team (member %u)",id,p+1,i+1);
                continue;
            }
            /* Who is in either team, this place left out. */
            unsigned stock_taken=0;
            unsigned char guest_taken[ROSTER_MAX]={0};
            for(unsigned q=0;q<2;q++)for(unsigned j=0;j<8;j++) {
                uint32_t b=TEAMS+q*TEAM_STRIDE;
                unsigned m=(q==p && j==i)?TEAM_EMPTY:q==p?members[j]:psx_mod_read_byte(b+j);
                if(m==TEAM_EMPTY)continue;
                int g=tekken3_guest_character(m>>2);
                if(g>=0)guest_taken[g]=1;else if((m>>2)<32)stock_taken|=1u<<(m>>2);
            }
            unsigned extras[ROSTER_MAX+1],bosses[ROSTER_MAX],n=0,nb=0;
            for(unsigned k=0;k<ROSTER_MAX;k++)
                if(!entry_playable(k) || guest_taken[k])continue;
                else if(!human && hidden_boss(k))bosses[nb++]=k;
                else extras[n++]=k;
            if(!(stock_taken>>TEKKEN3_T3_MOKUJIN&1) && mokujin_unlocked())extras[n++]=NO_GUEST;
            unsigned stock_left=0;
            for(uint32_t pool=psx_mod_read_word(TEKKEN3_UNLOCKED_FIGHTERS)&RANDOM_FILL_POOL&~stock_taken;pool;pool&=pool-1)stock_left++;
            int swap,boss=!human && nb && !boss_in && team_boss_one_in && !tekken3_roster_draw(team_boss_one_in);
            if(human)swap=n && tekken3_roster_draw(n+stock_left)<n;
            else swap=boss || (n && placed<team_max && !tekken3_roster_draw(team_one_in));
            if(!swap)continue;
            unsigned k=boss?bosses[tekken3_roster_draw(nb)]:extras[tekken3_roster_draw(n)],id=k==NO_GUEST?TEKKEN3_T3_MOKUJIN:entry_id(k);
            members[i]=(unsigned char)(id*4+(members[i]&3));
            psx_mod_write_byte(team+i,members[i]);
            if(boss)boss_in=1;else placed++;
            /* The loading screen has copied the first member already. */
            if(i==0){psx_mod_write_half(TEKKEN3_FIGHTER_IDS+p*2,(uint16_t)id);psx_mod_write_half(TEKKEN3_FIGHTER_COSTUMES+p*2,(uint16_t)(members[i]&3));first_swapped[p]=1;}
            LOG_INFO("%s joins %s P%u's team (member %u)",tekken3_roster_fighter_name(id),
                    human?"Random fill, ":"the CPU's team, ",p+1,i+1);
        }
        for(unsigned i=chosen;i<size;i++) {
            unsigned id=members[i]>>2;
            if(members[i]==TEAM_EMPTY || id>=TEKKEN3_T3_FIGHTERS)continue;
            const char *source=tekken3_native_moves_assign(p,id,tekken3_roster_draw(tekken3_native_moves_choices(id)));
            if(source)LOG_AS(INFO, "Native moves", "P%u's %s fights on %s moves (toss)",p+1,tekken3_roster_fighter_name(id),
                                 strcmp(source,"ttt1")?strcmp(source,"dr")?source:"DR":"TTT1");
        }
    }
    /* The arena was picked as the loading screen opened, from the first
     * member of the player who decides (0x800B053E, arena_player) before
     * the places above were redrawn (GH#67: a guest first, the arena of
     * the native it replaced): the first member's arena again, a guest's
     * from the fighter its catalogue line names. */
    unsigned chooser=psx_mod_read_byte(0x800b053e);
    if(chooser<2) {
        unsigned first=psx_mod_read_byte(TEAMS+chooser*TEAM_STRIDE)>>2;
        int k=tekken3_guest_character(first);
        if(k>=0 || first==TEKKEN3_T3_MOKUJIN) {
            unsigned owner=k<0?first:tekken3_roster[k].arena_owner<TEKKEN3_T3_FIGHTERS?tekken3_roster[k].arena_owner:TEKKEN3_T3_JIN;
            uint32_t record=psx_mod_read_word(TEKKEN3_FIGHTER_RECORDS+owner*16);
            tekken3_roster_arena_value=psx_mod_read_byte(record+10);tekken3_roster_music_value=psx_mod_read_byte(record+11);tekken3_roster_arena_pending=1;
            /* The fight's stage was decided for the member replaced: again
             * for this one (B122; B118 saw TTT's stage decided, then the
             * game's drawn on the new member's arena). Gon's arena (Roger's,
             * Alex's) given a TTT stage: that stage's. */
            if(first_swapped[chooser])
                tekken3_stage_source_decide(TEKKEN3_MODE_TEAM_BATTLE,(int)chooser,k>=0?tekken3_roster[k].key:NULL,k>=0?tekken3_roster[k].ttt_stage:-1,(int)tekken3_roster_arena_value);
            if(tekken3_stage_source_load_arena()>=0)tekken3_roster_arena_value=(unsigned)tekken3_stage_source_load_arena();
        }
    }
    for(unsigned p=0;p<2;p++)for(unsigned i=0;i<8;i++)written[p][i]=psx_mod_read_byte(TEAMS+p*TEAM_STRIDE+i);
    built=1;
}
/* Guests as the CPU's Tekken Ball opponent. The grid overlay draws it
 * (0x800B4DC8): Gon, and nobody else, on a save's very
 * first match, then a rotation among the stock fighters, whose draw calls
 * 0x8004CE54 (return address 0x800B4EBC, s1 = the overlay's structure) and
 * stores ID * 4 + costume at s1 + 0x70, copies it to the CPU's choice and
 * calls 0x8004F0E4 (return 0x800B4848), all in one frame, before any
 * loading: there a guest or DR character takes that fighter's place one match in
 * BALL_ONE_IN, costume kept, in time for the loading screen's portrait.
 * Gon's first match does not draw, so is never touched; never
 * the player's fighter, nor a hidden boss (the game leaves Ogre
 * and True Ogre out too). The arena does not follow the fighter here.
 * TEKKEN3_BALL_GUESTS="one_in" overrides (0 = never). */
enum { BALL_DRAW_RETURN=0x800b4ebcu };
enum { BALL_CHOICE=0x70 };
static unsigned ball_one_in=4;
extern void __real_func_8004CE54(CPUState*);
void __wrap_func_8004CE54(CPUState *cpu) {
    if((cpu->pc==0 || cpu->pc==0x8004ce54) && cpu->gpr[31]==BALL_DRAW_RETURN &&
       tekken3_mode()==TEKKEN3_MODE_TEKKEN_BALL)ball_choice=cpu->gpr[17]+BALL_CHOICE;
    __real_func_8004CE54(cpu);
}
static void ball_swap(unsigned player) {
    static int configured;
    if(!configured) {
        configured=1;
        const char *e=getenv("TEKKEN3_BALL_GUESTS");
        unsigned a;
        if(e && sscanf(e,"%u",&a)==1)ball_one_in=a;
    }
    uint32_t slot=ball_choice;ball_choice=0;
    unsigned drawn=psx_mod_read_word(slot),mine=psx_mod_read_half(TEKKEN3_FIGHTER_IDS+(player^1)*2);
    if(!ball_one_in || (drawn>>2)>=TEKKEN3_T3_FIGHTERS || tekken3_roster_draw(ball_one_in))return;
    unsigned pool[ROSTER_MAX+1],n=0;
    for(unsigned k=0;k<ROSTER_MAX;k++)if(entry_playable(k) && entry_id(k)!=mine && !hidden_boss(k))pool[n++]=k;
    if(mine!=TEKKEN3_T3_MOKUJIN && mokujin_unlocked())pool[n++]=NO_GUEST;
    if(!n)return;
    unsigned k=pool[tekken3_roster_draw(n)],id=k==NO_GUEST?TEKKEN3_T3_MOKUJIN:entry_id(k);
    psx_mod_write_word(slot,id*4+(drawn&3));
    psx_mod_write_half(TEKKEN3_FIGHTER_IDS+player*2,(uint16_t)id);
    tekken3_roster_portrait_reload(player);
    LOG_INFO("%s is the CPU's Tekken Ball opponent (%u extras)",tekken3_roster_fighter_name(id),n);
}
/* What this module keeps in save states (tekken3_state.h): the progress of the modes. Not the settings. */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(modes,survival_beaten); TEKKEN3_KEEP(modes,ta_beaten_active);
    TEKKEN3_KEEP(modes,sv_beaten_active); TEKKEN3_KEEP(modes,fo_beaten_active);
    TEKKEN3_KEEP(modes,ta_beaten_list); TEKKEN3_KEEP(modes,ta_beaten_costume);
    TEKKEN3_KEEP(modes,ta_beaten_slot); TEKKEN3_KEEP(modes,sv_lent_to); TEKKEN3_KEEP(modes,sv_guest_wins);
    TEKKEN3_KEEP(modes,fo_beaten); TEKKEN3_KEEP(modes,fo_slot); TEKKEN3_KEEP(modes,ball_choice);
}
