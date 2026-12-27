/* The TTT1 roster at the start of a fight: arena and music, the attract
 * demo, TEKKEN3_FORCE_FIGHTERS, the strong-hit effect's length and colour. */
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

extern void __real_func_8004F3B0(CPUState*);
/* Strong-hit effect length. At round start (0x8007641C) each player's
 * effect entry (0x800A35C8 + 16 * player) points at a six-byte header in a
 * per-character table, 0x80027950 + ID * 6, whose first halfword is the
 * number of images of its pack (Jin 22, Xiaoyu 30), followed by a colour
 * (R, G, B bytes: Jin's blue, Paul's orange). The table stops after the
 * stock fighters: a guest's header fell in the data that follows, 0 for
 * Jun, so its animation died after one frame, and some other count
 * elsewhere. A guest gets the stock header with its own pack's length (30,
 * 22 for the Mishima, as in TTT1; issue #14: every guest had Jin's 22, and
 * the end of the TTT1 effects was cut) and the colour nearest its palette;
 * Jin's without a pack. */
enum { EFFECT_HEADER=6, EFFECT_STOCK=22 };
static uint32_t effect_header(unsigned row) {
    uint32_t best=TEKKEN3_EFFECT_HEADERS+TEKKEN3_T3_JIN*EFFECT_HEADER;
    unsigned rgb[3],frames=row<2?tekken3_ttt1_hit_effect_frames(row,rgb):0,far=~0u;
    for(unsigned id=0;frames && id<EFFECT_STOCK;id++) {
        uint32_t h=TEKKEN3_EFFECT_HEADERS+id*EFFECT_HEADER;
        if(psx_mod_read_half(h)!=frames)continue;
        unsigned d=0;
        for(unsigned k=0;k<3;k++){int e=(int)psx_mod_read_byte(h+2+k)-(int)rgb[k];d+=(unsigned)(e*e);}
        if(d<far){far=d;best=h;}
    }
    return best;
}
/* A DR character's header of its own (guest memory): no stock header has its
 * lightning's colour, and the nearest one of 22 images was a Mishima's blue,
 * which lit a red-lasered DR character blue (2026-11-01). Its pack's length
 * and its palette's hue at full brightness, as the stock lights are (108, 29,
 * 39 -> 255, 68, 92 for a red pack); 0 without a pack. */
static uint32_t dr_effect_header(unsigned row) {
    static uint32_t own[2];
    TEKKEN3_KEEP_BLOCK_HERE("fight_setup.dr_effect_header.own0",own[0]);
    TEKKEN3_KEEP_BLOCK_HERE("fight_setup.dr_effect_header.own1",own[1]);
    unsigned rgb[3],frames=row<2?tekken3_ttt1_hit_effect_frames(row,rgb):0;
    unsigned top=rgb[0]>rgb[1]?rgb[0]:rgb[1];if(rgb[2]>top)top=rgb[2];
    if(!frames || !top)return 0;
    if(!own[row] && !(own[row]=psx_mod_alloc_guest_memory(8,4)))return 0;
    psx_mod_write_half(own[row],(uint16_t)frames);
    for(unsigned k=0;k<3;k++)psx_mod_write_byte(own[row]+2+k,(uint8_t)(rgb[k]*255/top));
    return own[row];
}
/* The same header read as the fight loads (0x8007619C: a0 the side, a1 the character, a2 its pack): the number of
 * images it sends to the VRAM. A DR character's number falls further past the table, on whatever follows: 256
 * images for number 43, 448 for 47, over the arena's textures. None of the game's: its own pack goes up later. */
extern void __real_func_8007619C(CPUState *cpu);
void __wrap_func_8007619C(CPUState *cpu) {
    if((cpu->pc==0 || cpu->pc==0x8007619cu) && tekken3_dr_character(cpu->gpr[5])>=0) { cpu->pc=cpu->gpr[31]; return; }
    __real_func_8007619C(cpu);
}
void tekken3_roster_effect_headers(void) {
    if(psx_mod_read_half(TEKKEN3_EFFECT_HEADERS+TEKKEN3_T3_JIN*EFFECT_HEADER)!=22)return;
    for(unsigned row=0;row<3;row++) {
        uint32_t at=TEKKEN3_EFFECT_ROWS+row*16,ptr=psx_mod_read_word(at);
        if(ptr<TEKKEN3_EFFECT_HEADERS+GUEST_ID*EFFECT_HEADER || (ptr-TEKKEN3_EFFECT_HEADERS)%EFFECT_HEADER)continue;
        unsigned id=(ptr-TEKKEN3_EFFECT_HEADERS)/EFFECT_HEADER;
        if(tekken3_guest_character(id)<0)continue;
        uint32_t own=tekken3_dr_character(id)>=0?dr_effect_header(row):0;
        psx_mod_write_word(at,own?own:effect_header(row));
    }
}
/* The Embu (state 6) sets the headers itself, Jin's for player 1 and
 * Yoshimitsu's for player 2 (0x8007644C), and loads their packs. The
 * header's colour is the impact's light (0x80039F0C: a GTE point light at
 * the hit for 48 frames), which lit Kunimitsu standing in for Yoshimitsu in
 * his green (issue #29). A guest playing that native's part takes the
 * header and pack it has in a fight. */
/* That player is a guest playing the part whose effect the Embu plays: its
 * own pack is the one in VRAM (TTT Hitspark draws its 64 x 64 then). */
int tekken3_ttt1_embu_effect_guest(unsigned player) {
    static const int owner[2]={TEKKEN3_T3_JIN,TEKKEN3_T3_YOSHIMITSU};
    return player<2 && tekken3_screen()==TEKKEN3_SCREEN_EMBU && tekken3_ttt1_embu_native(player)==owner[player];
}
/* Under a PS2 pack (B131) the entry is that pack's header, which takes ours
 * as the one it replaces. */
void tekken3_roster_embu_effect_headers(unsigned state) {
    for(unsigned row=0;state==TEKKEN3_SCREEN_EMBU && row<2;row++) {
        if(!tekken3_ttt1_embu_effect_guest(row))continue;
        uint32_t at=TEKKEN3_EFFECT_ROWS+row*16,header=effect_header(row);
        if(psx_mod_read_word(at)!=header && !tekken3_ps2_hfx_header_under(row,header))psx_mod_write_word(at,header);
        tekken3_ttt1_embu_hit_effect(row);
    }
}
int tekken3_roster_demo_taken;                 /* the attract demo's fighters taken over (demo_fighters) */
/* SLUS 0x8004F3B0 picks the fight's arena and music (record bytes 10 and
 * 11) from one player's fighter, by mode (jump table 0x800223E8), and stores
 * them at 0x800ADC84 / 0x800AFAA2 and 0x800ADD08 / 0x800AFAA3. Its compiled
 * code keeps the stock record table, so a guest (ID * 4 + costume >= 92)
 * read past its end: a null record, arena 0 (Paul's street) for every
 * guest. The routine leaves through its jump table and finishes elsewhere,
 * so its result is corrected afterwards: here, the player whose fighter
 * decides, found as the routine finds it; roster_tick writes the arena and
 * music of the fighter the guest takes them from (guests.txt, third column;
 * Jin's when none) until the fight begins. Tekken Ball (0x8004F67C) finds
 * the player as Arcade does (the CPU against one player) but sets its own
 * arena (19): only the music is corrected there (B43, GH#91: a guest drawn
 * by the CPU played the selector's theme, 0x01). Tekken Force, measured,
 * already plays the guest's music. */
static int music_only;
int tekken3_roster_arena_pending;
unsigned tekken3_roster_arena_value,tekken3_roster_music_value;
static int arena_player(const CPUState *cpu) {
    uint32_t a=cpu->gpr[4];
    unsigned mode=psx_mod_read_word(a),who=psx_mod_read_byte(a+28),chooser=psx_mod_read_byte(0x800b053e);
    switch(mode) {
    case 1: case 2: case 5: return (int)chooser;                 /* VS, Team Battle, Practice */
    case 8: return -1;                                           /* Tekken Force */
    default:                                                     /* Arcade, Time Attack, Survival, Tekken Ball... */
        return who==1?(int)psx_mod_read_byte(a+31):who==0?0:who==2?(int)chooser:(int)cpu->gpr[5];
    }
}
static void demo_fighters(void);
static void forced_fighters(void);
/* B167 (GH#214): Xiaoyu's and Jin's school uniforms are their TTT1 Start models (slots 39, 40),
 * Tekken 3's third costume, whose records (ID * 4 + 2) fight at the school, arena 7. The CPU
 * COSTUME row draws only the model, the game keeps its punch or kick costume, so its record gave
 * the fighter's own arena. A CPU native drawn in its uniform takes the arena and music of its
 * costume-2 record, as a player who picks the uniform; the STAGES row then decides Tekken 3's
 * school or TTT's (AUTO: one or the other). Only these two: the other natives' costume-2
 * records name another fighter (Nina's Anna, Eddy's Tiger, Ogre's True Ogre), their music too. */
enum { START_VARIANT=4, UNIFORM_COSTUME=2 };
static int uniform_arena(int p,unsigned *music) {
    if(p!=0 && p!=1)return -1;
    unsigned id=psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2),costume=psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+p*2)&3;
    if((id!=TEKKEN3_T3_XIAOYU && id!=TEKKEN3_T3_JIN) || costume>=UNIFORM_COSTUME ||
       tekken3_cpu_native_variant((unsigned)p,id,costume)!=START_VARIANT)return -1;
    uint32_t record=psx_mod_read_word(TEKKEN3_FIGHTER_RECORDS+(id*4+UNIFORM_COSTUME)*4);
    if(record>>24!=0x80)return -1;
    *music=psx_mod_read_byte(record+11);
    return psx_mod_read_byte(record+10);
}
void __wrap_func_8004F3B0(CPUState *cpu) {
    /* The roster's correction with TTT1 Characters on; the fight's stage with
     * it, or with TTT Stages alone (natives only, TTT Stages S7). */
    int guests=tekken3_ttt1_roster_enabled();
    /* BGM SELECT's RANDOM: the fight's version (src/tekken3_bgm_select.c). */
    int entry=cpu->pc==0 || cpu->pc==0x8004f3b0;
    if(entry)tekken3_bgm_select_fight();
    /* The STAGE line of VS and Practice (F18, src/tekken3_stage_select.c):
     * the fight's stage, before the source is decided. */
    if(entry)tekken3_stage_select_fight(psx_mod_read_word(cpu->gpr[4]));
    unsigned uniform_music=0;
    if(entry)tekken3_cpu_costume_fight_set_up();
    int uniform=entry?uniform_arena(arena_player(cpu),&uniform_music):-1;
    if(entry && (guests || tekken3_arcade_stages_source_ready(TEKKEN3_STAGE_TTT))) {
        /* The attract's demo fight; a cinematic's scene loads in its mode
         * too, on the game's stage. */
        unsigned mode=psx_mod_read_word(cpu->gpr[4]);
        int scene=mode==TEKKEN3_MODE_DEMO && tekken3_cine_pending();
        if(guests && mode==TEKKEN3_MODE_DEMO && !scene && tekken3_screen()==TEKKEN3_SCREEN_FIGHT)demo_fighters();
        if(guests && mode!=TEKKEN3_MODE_DEMO)forced_fighters();
        int p=arena_player(cpu),k=guests && (p==0 || p==1)?tekken3_guest_character(psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2)):-1;
        if(guests){tekken3_roster_arena_pending=k>=0;music_only=psx_mod_read_word(cpu->gpr[4])==7;}
        if(k>=0) {
            unsigned owner=tekken3_roster[k].arena_owner<TEKKEN3_T3_FIGHTERS?tekken3_roster[k].arena_owner:TEKKEN3_T3_JIN;
            uint32_t record=psx_mod_read_word(TEKKEN3_FIGHTER_RECORDS+owner*16);
            tekken3_roster_arena_value=psx_mod_read_byte(record+10);tekken3_roster_music_value=psx_mod_read_byte(record+11);
            /* The STAGE line's arena and, on Tekken 3's stages, its music. */
            if(tekken3_stage_select_arena()>=0)tekken3_roster_arena_value=(unsigned)tekken3_stage_select_arena();
            if(tekken3_stage_select_music()>=0)tekken3_roster_music_value=(unsigned)tekken3_stage_select_music();
        }
        /* The fight's stage (src/tekken3_stage_source.c), from the arena of
         * the guest's model fighter or of the native's record (fighter * 4 +
         * costume, 0x800ADD98 + 2 * player). */
        int arena=-1;
        if(k>=0)arena=(int)tekken3_roster_arena_value;
        else if(p==0 || p==1) {
            unsigned id=psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2),costume=psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+p*2)&3;
            uint32_t record=id<23?psx_mod_read_word(TEKKEN3_FIGHTER_RECORDS+(id*4+costume)*4):0;   /* 23 records: Tiger is 22 */
            if(record>>24==0x80)arena=psx_mod_read_byte(record+10);
            if(uniform>=0)arena=uniform;             /* B167: the school */
        }
        tekken3_stage_source_decide(scene?~0u:mode,p,k>=0?tekken3_roster[k].key:NULL,k>=0?tekken3_roster[k].ttt_stage:-1,arena);
        /* Gon's arena (Roger's, Alex's) given a TTT stage: that stage's (B122). */
        if(k>=0 && tekken3_stage_source_load_arena()>=0)tekken3_roster_arena_value=(unsigned)tekken3_stage_source_load_arena();
    }
    __real_func_8004F3B0(cpu);
    /* B167: the uniform's arena and music, written as a guest's until the fight (arena_tick);
     * Tekken Ball keeps its own arena. */
    if(uniform>=0) {
        unsigned mode=psx_mod_read_word(cpu->gpr[4]);
        tekken3_roster_arena_value=(unsigned)uniform;tekken3_roster_music_value=uniform_music;music_only=mode==TEKKEN3_MODE_TEKKEN_BALL;tekken3_roster_arena_pending=1;
        if(!music_only){psx_mod_write_half(TEKKEN3_ARENA,(uint16_t)tekken3_roster_arena_value);psx_mod_write_byte(TEKKEN3_ARENA_COPY,(uint8_t)tekken3_roster_arena_value);}
        psx_mod_write_half(TEKKEN3_MUSIC,(uint16_t)tekken3_roster_music_value);psx_mod_write_byte(TEKKEN3_MUSIC_COPY,(uint8_t)tekken3_roster_music_value);
        LOG_INFO("CPU P%d: %s in the school uniform (TTT Start model): arena %d (B167)",
                arena_player(cpu)+1,tekken3_roster_fighter_name(psx_mod_read_half(TEKKEN3_FIGHTER_IDS+arena_player(cpu)*2)),uniform);
    }
    /* Again every VBlank until the fight (tekken3_stage_select.c's tick). */
    if(entry && tekken3_stage_select_arena()>=0) {
        psx_mod_write_half(TEKKEN3_ARENA,(uint16_t)tekken3_stage_select_arena());
        psx_mod_write_byte(TEKKEN3_ARENA_COPY,(uint8_t)tekken3_stage_select_arena());
    }
    if(entry && tekken3_stage_source_load_arena()>=0) {
        psx_mod_write_half(TEKKEN3_ARENA,(uint16_t)tekken3_stage_source_load_arena());
        psx_mod_write_byte(TEKKEN3_ARENA_COPY,(uint8_t)tekken3_stage_source_load_arena());
    }
    if(entry && tekken3_stage_select_music()>=0) {
        psx_mod_write_half(TEKKEN3_MUSIC,(uint16_t)tekken3_stage_select_music());
        psx_mod_write_byte(TEKKEN3_MUSIC_COPY,(uint8_t)tekken3_stage_select_music());
    }
}
/* The attract's demo fight (mode 6; B75, GH#130). The menus' overlay picks
 * its fighters as it sets the mode up (menu_demo_pick_chars, 0x800DAF30;
 * the Embu's overlay has a copy, 0x800D302C): the 14 stock fighters of a
 * list (Law, Eddy, Paul, King, Lei, Xiaoyu, Hwoarang, Jin, Yoshimitsu, Nina,
 * Heihachi, Julia, Bryan, Anna) that are unlocked, player 1 the one after an
 * index kept on the card, player 2 another one drawn; both in the costume
 * that bit 9 of the games played gives. The guests and DR characters (not
 * the hidden bosses) join that list at the same odds (design choice, 2026-10-22):
 * as the fight's set-up asks for its arena (0x8004F3B0, player 1's), player
 * 1 is the next of the mod's own turn over the whole list, natives and
 * guests in turn (the game's first pick starts it; kept for the session, not
 * on the card), player 2 another
 * one drawn from it. The costume stays the game's. Once per demo.
 * TEKKEN3_ATTRACT_DEMO="p1[,p2]" (keys, tekken3_t3_key_id or guests; the
 * benches): p1 starts the turn, p2 is player 2 in every demo. */
static const unsigned char demo_natives[]={1,8,0,3,2,7,6,9,4,5,13,10,12,18};
static int demo_turn=-1;
static int key_id(const char *key){int id=tekken3_t3_key_id(key);return id>=0?id:tekken3_guest_id(key);}
/* TEKKEN3_FORCE_FIGHTERS="p1[,p2]" (keys, tekken3_t3_key_id or the
 * roster's: "testdr", "jun", "paul"; tests): the fight's fighters, whatever
 * was chosen, written as its set-up asks for the arena, before the loading
 * screen reads them; "-" keeps a player's choice, the costume stays. Every
 * fight but the attract's demo. The way to fight a DR character until its
 * selector page comes (C2 S2). */
static void forced_fighters(void) {
    static int forced[2]={-1,-1},parsed;
    if(!parsed) {
        parsed=1;
        const char *e=getenv("TEKKEN3_FORCE_FIGHTERS");
        char a[32]="",b[32]="";
        if(!e || sscanf(e,"%31[^,],%31s",a,b)<1)return;
        forced[0]=key_id(a);forced[1]=key_id(b);
        for(unsigned p=0;p<2;p++) {
            const char *k=p?b:a;
            if(*k && strcmp(k,"-") && forced[p]<0)LOG_WARNING("TEKKEN3_FORCE_FIGHTERS: no fighter %s",k);
        }
    }
    for(unsigned p=0;p<2;p++) {
        if(forced[p]<0 || psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2)==(unsigned)forced[p])continue;
        psx_mod_write_half(TEKKEN3_FIGHTER_IDS+p*2,(uint16_t)forced[p]);
        LOG_INFO("P%u forced to %s (TEKKEN3_FORCE_FIGHTERS)",p+1,tekken3_roster_fighter_name((unsigned)forced[p]));
    }
}
static void demo_fighters(void) {
    if(tekken3_roster_demo_taken)return;
    tekken3_roster_demo_taken=1;
    static int forced[2]={-1,-1},parsed;
    if(!parsed) {
        parsed=1;
        const char *e=getenv("TEKKEN3_ATTRACT_DEMO");
        char a[32]="",b[32]="";
        if(e && sscanf(e,"%31[^,],%31s",a,b)>=1){forced[0]=key_id(a);forced[1]=key_id(b);}
    }
    /* Natives and guests in turn: player 1 is a guest one demo in two, not
     * after all the natives. */
    unsigned natives_on[sizeof demo_natives],guests_on[ROSTER_MAX],nn=0,ng=0;
    uint32_t unlocked=psx_mod_read_word(TEKKEN3_UNLOCKED_FIGHTERS);
    for(unsigned i=0;i<sizeof demo_natives;i++)if(unlocked>>demo_natives[i]&1)natives_on[nn++]=demo_natives[i];
    for(unsigned k=0;k<ROSTER_MAX;k++)if(entry_playable(k) && !hidden_boss(k))guests_on[ng++]=entry_id(k);
    unsigned list[sizeof demo_natives+ROSTER_MAX],n=0;
    for(unsigned i=0;i<nn || i<ng;i++) {
        if(i<nn)list[n++]=natives_on[i];
        if(i<ng)list[n++]=guests_on[i];
    }
    if(n<2)return;
    if(demo_turn<0) {
        unsigned first=forced[0]>=0?(unsigned)forced[0]:psx_mod_read_half(TEKKEN3_FIGHTER_IDS);
        demo_turn=0;
        for(unsigned i=0;i<n;i++)if(list[i]==first)demo_turn=(int)i;
    } else demo_turn=(demo_turn+1)%(int)n;
    unsigned other=tekken3_roster_draw(n-1);
    if(other>=(unsigned)demo_turn)other++;
    for(unsigned i=0;i<n;i++)if((int)list[i]==forced[1] && i!=(unsigned)demo_turn)other=i;
    psx_mod_write_half(TEKKEN3_FIGHTER_IDS,(uint16_t)list[demo_turn]);
    psx_mod_write_half(TEKKEN3_FIGHTER_IDS+2,(uint16_t)list[other]);
    LOG_INFO("attract demo, %s against %s (%u fighters)",tekken3_roster_fighter_name(list[demo_turn]),
            tekken3_roster_fighter_name(list[other]),n);
}
void tekken3_roster_arena_tick(unsigned state) {
    if(!tekken3_roster_arena_pending)return;
    if(state==TEKKEN3_SCREEN_FIGHT){tekken3_roster_arena_pending=0;return;}
    if(!music_only){psx_mod_write_half(TEKKEN3_ARENA,(uint16_t)tekken3_roster_arena_value);psx_mod_write_byte(TEKKEN3_ARENA_COPY,(uint8_t)tekken3_roster_arena_value);}
    psx_mod_write_half(TEKKEN3_MUSIC,(uint16_t)tekken3_roster_music_value);psx_mod_write_byte(TEKKEN3_MUSIC_COPY,(uint8_t)tekken3_roster_music_value);
}
/* What this module keeps in save states (tekken3_state.h). */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(fight_setup,music_only); TEKKEN3_KEEP(fight_setup,demo_turn);
    TEKKEN3_KEEP(fight_setup,tekken3_roster_demo_taken);
    TEKKEN3_KEEP(fight_setup,tekken3_roster_arena_pending);
    TEKKEN3_KEEP(fight_setup,tekken3_roster_arena_value);
    TEKKEN3_KEEP(fight_setup,tekken3_roster_music_value);
}
