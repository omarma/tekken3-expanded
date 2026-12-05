/* A native fighter may fight on its TTT1 moveset (Paul's Turn Thruster...)
 * with its own Tekken 3 cries and name; its model is its TTT1 one when imported
 * (F32 E6, either moves: tekken3_ttt1_mod.c), else its PS1 one. At the character selector of
 * Arcade, VS, Time Attack, Survival, Practice, Tekken Ball and Tekken Force, the
 * MOVESET card under the selector's clock opens on the pick of a native and
 * left / right switch it between its Tekken 3 and Tekken Tag Tournament
 * moves (R1 is the third costume's, F32: turn_keys); the choice
 * holds from the confirmation to the fight. Guests and natives without TTT1
 * moves have no card. Mokujin has one (F43): on TTT1 moves, the fighter he
 * draws at each round lends him its TTT1 moves (mokujin_drawn).
 *
 * The TTT1 moves of the natives are <Name>-TTT1-combat.jmv, -tables.jst,
 * -idle.poses, -sfx.jus in the TTT1 catalogue, listed in natives.txt: one
 * "<T3 character ID> <key> <TTT1 moveset key>" per line
 * (tools/ttt1_stage_roster.py). In the fight, motion mode 4
 * (tekken3_ttt1_mod.c) runs them through the guests' combat adapter. */
#include "tekken3_dr_engine.h"
#include "tekken3_game.h"
#include "tekken3_t3_roster.h"
#include "mod_plugins.h"
#include "psx_runtime.h"
#include "tekken3_ttt1_assets.h"
#include "gpu.h"
#include "memcard.h"
#include "tekken3_outfits.h"
#include "tekken3_moveset_draw.h"
#include "tekken3_game_options.h"
#include "tekken3_stage_select.h"
#include "tekken3_native_moves.h"
#include "tekken3_ttt1_roster.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_dr_content.h"
#include "tekken3_cine.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

enum { ABSENT=22, CHOOSING=1,
       CHOOSING_CPU=3, NATIVES=21 };
/* Pad bits, active low. */
enum { PAD_SELECT=0x0001, PAD_START=0x0008, PAD_RIGHT=0x0020, PAD_LEFT=0x0080,
       PAD_L1=0x0400, PAD_R1=0x0800, PAD_TRIANGLE=0x1000, PAD_CIRCLE=0x2000, PAD_CROSS=0x4000, PAD_SQUARE=0x8000,
       PICK=PAD_START|PAD_TRIANGLE|PAD_CIRCLE|PAD_CROSS|PAD_SQUARE,
       CARD_KEYS=PICK|PAD_SELECT|PAD_LEFT|PAD_RIGHT, INJECT_POLLS=3 };

/* A native's other movesets, one per line of natives.txt: its source (the
 * optional fourth column, "ttt1" without) is a value of the Options menu's
 * CPU MOVESET row and a share of the CPU's draw. Source "dr": Jin's Tekken 5
 * Dark Resurrection moves (tools/dr_setup.py), experimental in
 * 1.5.0 (F34; said by the setup, the mods menu and the release notes, not in
 * the game): read only with the Tekken 5 DR Content mod on; on the card as
 * TEKKEN 5 DR, never in the CPU's RANDOM draw, only when CPU MOVESET names it. */
enum { MAX_ALT=4, MAX_SOURCES=4 };
static char sources[MAX_SOURCES][24];
static unsigned source_count;
static struct { unsigned count;struct { char key[32];unsigned moveset;int source; } alt[MAX_ALT]; } natives[NATIVES];
static int source_of(const char *name) {
    for(unsigned i=0;i<source_count;i++)if(!strcmp(sources[i],name))return (int)i;
    if(source_count>=MAX_SOURCES)return -1;
    snprintf(sources[source_count],sizeof sources[0],"%s",name);
    return (int)source_count++;
}
static int experimental(int source){return source>=0 && (unsigned)source<source_count && !strcmp(sources[source],"dr");}
/* Mokujin (15) has no moves of his own: Tekken 3 draws a stock fighter's at
 * each round's start (0x8004F2DC). On his card's TEKKEN 5 DR choice he
 * draws from the DR movesets instead, never from both: the natives' DR
 * movesets (natives.txt, source dr) and the DR characters' (dr-characters.txt),
 * one share each, by DR's own Mokujin rule (0x0883836C in DR): one DR
 * character never drawn, and one whose share Eddy's moveset splits, either
 * at random (each DR character's engine data, tekken3_dr_mokujin); the hidden fighters in (DR takes them
 * once unlocked, and here they always are). `kin` is the fighter whose
 * Tekken 3 file goes with them. */
enum { POOL_MAX=NATIVES+24 };
typedef struct { const char *key,*source;unsigned moveset,kin; } MokujinMoves;
static MokujinMoves mokujin_eddy;          /* Eddy's, drawn on a shared share half the time */
static int mokujin_has_eddy;
static const char *mokujin_split;          /* the DR character whose share it splits, else NULL */
static unsigned mokujin_pool(MokujinMoves *pool) {
    static const char dr[]="dr";
    unsigned n=0;
    MokujinMoves all[POOL_MAX];
    const char *split=NULL,*with=NULL,*other;
    for(unsigned id=0;id<NATIVES;id++)
        for(unsigned k=0;id!=TEKKEN3_T3_MOKUJIN && k<natives[id].count;k++)
            if(!strcmp(sources[natives[id].alt[k].source],dr) && n<POOL_MAX)
                all[n++]=(MokujinMoves){natives[id].alt[k].key,dr,natives[id].alt[k].moveset,id};
    const char *key;unsigned moveset,kin;
    for(unsigned j=0;tekken3_dr_moveset(j,&key,&moveset,&kin) && n<POOL_MAX;j++)
    {
        int rule=tekken3_dr_mokujin(key,&other);
        if(rule==1)continue;                                        /* never drawn */
        if(rule==2 && !split){split=key;with=other;}                /* drawn, its share split */
        all[n++]=(MokujinMoves){key,NULL,moveset,kin};
    }
    int shared=0;
    for(unsigned i=0;i<n;i++)shared|=split && !strcmp(all[i].key,split);
    unsigned m=0;mokujin_has_eddy=0;mokujin_split=shared?split:NULL;
    for(unsigned i=0;i<n;i++) {
        if(shared && !strcmp(all[i].key,with)){mokujin_eddy=all[i];mokujin_has_eddy=1;continue;}
        if(pool)pool[m]=all[i];
        m++;
    }
    return m;
}
static void read_natives(void) {
    static int read;
    if(read)return;read=1;
    const char *root=tekken3_ttt1_asset_root();
    char path[4096];
    if(!root || snprintf(path,sizeof path,"%s/natives.txt",root)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");if(!f)return;
    char line[96];unsigned count=0;
    while(fgets(line,sizeof line,f)) {
        unsigned id,moveset;char key[32],source[24]="ttt1";
        int fields=sscanf(line,"%u %31s %u %23s",&id,key,&moveset,source);
        if(fields<3 || id>=NATIVES || natives[id].count>=MAX_ALT)continue;
        /* The DR moves only with the Tekken 5 DR Content mod on (src/tekken3_dr_content.c). */
        if(!strcmp(source,"dr") && !tekken3_dr_content_enabled())continue;
        /* The combat file must be there: a line without it is left out. */
        char name[32],tag[24];snprintf(name,sizeof name,"%s",key);snprintf(tag,sizeof tag,"%s",source);
        if(name[0]>='a' && name[0]<='z')name[0]=(char)(name[0]-'a'+'A');
        for(char *c=tag;*c;c++)if(*c>='a' && *c<='z')*c=(char)(*c-'a'+'A');
        char combat[4096];FILE *c;
        if(snprintf(combat,sizeof combat,"%s/%s-%s-combat.jmv",root,name,tag)>=(int)sizeof combat ||
           !(c=fopen(combat,"rb")))continue;
        fclose(c);
        int src=source_of(source);
        if(src<0)continue;
        unsigned at=natives[id].count++;
        snprintf(natives[id].alt[at].key,sizeof natives[id].alt[at].key,"%s",key);
        natives[id].alt[at].moveset=moveset;natives[id].alt[at].source=src;count++;
    }
    fclose(f);
    /* F43 (GH#251): Mokujin, who has no moves of his own, gets a TTT1 choice
     * too once one of his donors has TTT1 moves: the same card, CPU draw and
     * Team Battle toss as a native. Its line names no file: it only says
     * that his round-start draw (mokujin_drawn) puts the donor on its TTT1
     * moves. */
    int ttt1=-1;
    for(unsigned i=0;i<source_count;i++)if(!strcmp(sources[i],"ttt1"))ttt1=(int)i;
    for(unsigned id=0;ttt1>=0 && id<NATIVES && !natives[TEKKEN3_T3_MOKUJIN].count;id++)
        for(unsigned k=0;k<natives[id].count;k++)if(natives[id].alt[k].source==ttt1 && id!=TEKKEN3_T3_MOKUJIN) {
            snprintf(natives[TEKKEN3_T3_MOKUJIN].alt[0].key,sizeof natives[TEKKEN3_T3_MOKUJIN].alt[0].key,"mokujin");
            natives[TEKKEN3_T3_MOKUJIN].alt[0].moveset=0;natives[TEKKEN3_T3_MOKUJIN].alt[0].source=ttt1;
            natives[TEKKEN3_T3_MOKUJIN].count=1;
            break;
        }
    /* His TEKKEN 5 DR choice (tekken3_mokujin_draw), once a DR character is installed: DR's Mokujin
     * draws among DR's fighters, and a native's DR moveset alone is not one. */
    int dr=-1;
    const char *dr_key;unsigned dr_moveset,dr_kin;
    if(tekken3_dr_moveset(0,&dr_key,&dr_moveset,&dr_kin) && mokujin_pool(NULL) &&
       natives[TEKKEN3_T3_MOKUJIN].count<MAX_ALT && (dr=source_of("dr"))>=0) {
        unsigned at=natives[TEKKEN3_T3_MOKUJIN].count++;
        snprintf(natives[TEKKEN3_T3_MOKUJIN].alt[at].key,sizeof natives[TEKKEN3_T3_MOKUJIN].alt[at].key,"mokujin");
        natives[TEKKEN3_T3_MOKUJIN].alt[at].moveset=0;natives[TEKKEN3_T3_MOKUJIN].alt[at].source=dr;count++;
    }
    fprintf(stderr,"Native moves: %u other movesets for native fighters, %u source(s)%s%s\n",count,source_count,
            natives[TEKKEN3_T3_MOKUJIN].count && natives[TEKKEN3_T3_MOKUJIN].alt[0].source==ttt1?", Mokujin's TTT1 draw":"",
            dr>=0?", Mokujin's DR draw":"");
}
int tekken3_native_moves_available(unsigned id) {
    read_natives();
    return id<NATIVES && natives[id].count;
}

/* Arcade, VS, Team Battle (a card for each member picked), Time Attack,
 * Survival, Practice, Tekken Ball, Tekken Force (the Arcade grid; its
 * enemies and bosses keep the game's moves: no draw, cpu_slot()), and the
 * attract's demo fight (B75, GH#130), two CPUs that draw as in Arcade. A
 * cinematic's scene loads in the demo's mode too: it forces its natives'
 * moves itself (tekken3_native_moves_force), nothing is drawn for it. */
static int demo(void){return tekken3_mode()==TEKKEN3_MODE_DEMO && !tekken3_cine_pending();}
static int active(void) {
    unsigned mode=tekken3_mode();
    return mode<=TEKKEN3_MODE_PRACTICE || mode==TEKKEN3_MODE_TEKKEN_BALL || mode==TEKKEN3_MODE_TEKKEN_FORCE || demo();
}
/* Test benches pick natives at the grid without a card:
 * TEKKEN3_NATIVE_MOVES=0 keeps them on T3 moves, =1 puts every native in
 * the fight on its TTT1 moves (the CPU's too), =<source> ("dr") those
 * with moves of that source on them, the others on T3 moves. Unset, the
 * card asks. */
static char bench_source[24];
static int bench(void) {
    static int value=-2;
    if(value==-2) {
        const char *e=getenv("TEKKEN3_NATIVE_MOVES");
        value=e && *e?(*e!='0'):-1;
        if(e && *e && (*e<'0' || *e>'9'))snprintf(bench_source,sizeof bench_source,"%s",e);
    }
    return value;
}
static int bench_alternative(unsigned id) {
    if(id>=NATIVES || !natives[id].count)return -1;
    for(unsigned k=0;bench_source[0] && k<natives[id].count;k++)
        if(!strcmp(sources[natives[id].alt[k].source],bench_source))return (int)k;
    return bench_source[0]?-1:0;
}
/* Each slot's choice, kept from one pick to the next of the same session:
 * 0 Tekken 3's moves, k the native's alternative k - 1 (natives.txt). */
static int want[2];
static int wants(unsigned p){return want[p];}
static const char *moves_name(unsigned id,int k) {
    return k>0 && id<NATIVES && k<=(int)natives[id].count?sources[natives[id].alt[k-1].source]:"T3";
}
/* card[slot]: the button that picked the native while its card is open, 0
 * when closed. inject/injecting: that button, handed to the game for a few
 * polls once the card is taken. hold[pad]: the card's buttons stay away from
 * the game until that pad lets go of them. picked[slot][fighter]: the moves
 * a card was taken with for that fighter (-1 none, 0 its Tekken 3 moves,
 * k its alternative k - 1), one per member of a team, kept from the pick to
 * the fights. */
static uint16_t card[2],injecting[2],hold[2];
static int inject[2];
static signed char picked[2][NATIVES];
/* F32: pick_key[slot][fighter], the button that picked that native (0 square
 * LP, 1 cross LK, 2 triangle RP, 3 circle RK, 4 Start: the cabinet's
 * variants), -1 none. The game keeps the costume only (0 punch, 1 kick, 2
 * third): the TTT1 model of a native tells square from triangle and cross
 * from circle (tools/data/ttt1_native_models.json). */
static signed char pick_key[2][NATIVES];
/* F32 E6: cpu_variant[slot][fighter], the model the CPU COSTUME row drew for that native, plus
 * one (0: none yet), kept for the fight (a Team Battle team's member for the match). */
static unsigned char cpu_variant[2][NATIVES];
/* F36: cpu_guest[slot][fighter], the costume the same row drew for a guest (ID 23..), plus one. */
enum { CPU_GUEST_IDS=64 };
static unsigned char cpu_guest[2][CPU_GUEST_IDS];
/* F37: the cabinet's variant 7, which no button gives: its random cell gives it to Xiaoyu
 * (model 85) one time in six (TTT1's code, 0x8016AEFC, select_apply_costume_button:
 * c == 7 && ai_rand_range(6) == 0). Tekken 3's only random pick of a player is Team Battle's
 * Random fill: a native it places draws it there with that chance (random_variant, the
 * variant plus one, 0 none, kept for the match); the CPU COSTUME draw counts it as one more
 * model. Only natives with the variant's file (Xiaoyu) take part. */
enum { RANDOM_VARIANT=7, RANDOM_ONE_IN=6 };
static unsigned char random_variant[2][NATIVES];
static void forget_picks(void) {
    memset(picked,-1,sizeof picked);memset(pick_key,-1,sizeof pick_key);memset(cpu_variant,0,sizeof cpu_variant);
    memset(random_variant,0,sizeof random_variant);
}

/* The Arcade grid (Arcade, Time Attack, Survival, Practice, Tekken Force): screen 9,
 * player blocks at 0x8011864C + 0x7C * player (state, cursor's fighter). */
static int arcade_grid(void) {
    return tekken3_screen()==TEKKEN3_SCREEN_SELECTOR && psx_mod_read_word(TEKKEN3_SELECTOR_OVERLAY)==TEKKEN3_SELECTOR_OVERLAY_CODE &&
           tekken3_phase()<=1;
}
/* VS BATTLE SELECT: screen 10, a 7 x 3 grid, player blocks at 0x800B8D70 +
 * 172 * player: +0 state (3 choosing, 4 chosen, 12 handicap taken), +8
 * column, +12 row, +56 fighter * 4 + costume once chosen. The fighter
 * under the cursor is the grid table's (cell y * 7 + x). */
enum { VS_BLOCKS=0x800b8d70u };
enum { VS_STRIDE=172, VS_CHOOSING=3, QUICK_CPU=7, TEAM_SIZE=1, TEAM_MEMBERS=2 };
            /* Hwoarang, Dr.B, Bryan, Gon, Gun-Jack, Anna, Eddy */
/* TEKKEN BALL SELECT has the same layout: a human player chooses in state
 * 3, then the ball in 15; the CPU's block stays at 8. With QUICK SELECT
 * (GAME OPTION, 0x80097F10), the modes of the Arcade grid choose on this
 * grid too, mode unchanged: the player who joined in state 3, the other
 * block at 8. Square used to pick there with no card (B58, GH#7). The
 * Practice's dummy (mode 5) waits in state 7 once the player has chosen
 * (11), picked with the player's pad (grid_side_update, the game's
 * code at 0x800529C4): its card as on the Arcade grid (B128). */
static int vs_grid_open(void) {
    unsigned s=psx_mod_read_word(VS_BLOCKS),mode=tekken3_mode();
    if(tekken3_screen()!=TEKKEN3_SCREEN_VS_GRID)return 0;
    unsigned s2=psx_mod_read_word(VS_BLOCKS+VS_STRIDE);
    if(mode==TEKKEN3_MODE_TEKKEN_BALL)return s==3 || s==15 || s2==3 || s2==15;
    if(mode==TEKKEN3_MODE_PRACTICE && (s==QUICK_CPU || s2==QUICK_CPU))return 1;
    if(mode!=TEKKEN3_MODE_VS && mode!=TEKKEN3_MODE_TEAM_BATTLE)return s==3 || s==4 || s2==3 || s2==4;
    return mode==TEKKEN3_MODE_VS && (s==3 || s==4 || s==12);
}
/* TEAM BATTLE SELECT: the same screen and grid; each player sets the team
 * size (state 1), then picks its members (state 2), 10 once the team is
 * full. */
enum { TEAM_FULL=10 };
static int team_grid_open(void) {
    unsigned s=psx_mod_read_word(VS_BLOCKS);
    return tekken3_screen()==TEKKEN3_SCREEN_VS_GRID && tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE && s>=1 && s<=TEAM_FULL;
}
static int grid10_open(void){return vs_grid_open() || team_grid_open();}
static int selector_open(void){return arcade_grid() || grid10_open();}
static unsigned cursor_character(unsigned p) {
    if(!grid10_open())return psx_mod_read_word(TEKKEN3_SELECTOR_BLOCKS+0x1c+p*TEKKEN3_SELECTOR_BLOCK_SIZE);
    /* The grid's own table (tekken3_ttt1_roster.c): its Tag page holds the
     * guests in the same cells. */
    uint32_t block=VS_BLOCKS+p*VS_STRIDE;
    unsigned x=psx_mod_read_word(block+8),y=psx_mod_read_word(block+12);
    return x<7 && y<4?tekken3_ttt1_grid_character(y*7+x):ABSENT;
}
/* Practice: once the player has chosen, the player's pad picks the CPU in
 * the other block, whose state is then 3 (src/tekken3_ttt1_roster.c): player
 * 2's block, or player 1's when player 2 started the Practice. */
static unsigned state(unsigned p){return psx_mod_read_word(TEKKEN3_SELECTOR_BLOCKS+p*TEKKEN3_SELECTOR_BLOCK_SIZE);}
static int confirmed(unsigned p) {
    if(vs_grid_open()) {
        unsigned s=psx_mod_read_word(VS_BLOCKS+p*VS_STRIDE);
        return s!=VS_CHOOSING && s!=QUICK_CPU;
    }
    if(team_grid_open())return psx_mod_read_word(VS_BLOCKS+p*VS_STRIDE)!=2;
    return state(p)!=CHOOSING && state(p)!=CHOOSING_CPU;
}
/* Practice: the player's pad picks the dummy in the other block, state 3 on
 * the Arcade grid, 7 on QUICK SELECT's VS grid; the player is player 2 when
 * player 2 started the Practice, the dummy then in player 1's block (B170). */
static unsigned driven_by(unsigned pad) {
    if(vs_grid_open() && tekken3_mode()==TEKKEN3_MODE_PRACTICE &&
       psx_mod_read_word(VS_BLOCKS+(pad^1)*VS_STRIDE)==QUICK_CPU)return pad^1;
    return !grid10_open() && pad<2 && confirmed(pad) && state(pad^1)==CHOOSING_CPU?pad^1:pad;
}

/* What the MOVESET card shows for slot p: -1 nothing, else the choice
 * (wants). */
static int card_state(unsigned p) {
    if(p>1 || !card[p] || !active() || !selector_open())return -1;
    return wants(p);
}

static void close_cards(void){card[0]=card[1]=0;inject[0]=inject[1]=0;}
/* The button of a pick on the grid, before any card takes the pad (the
 * card hands the same button to the game). Start with Select held leaves
 * the mode; both punches are Devil Jin's request; in Team Battle Start is
 * never a pick. Benches that skip the cards are recorded too. Practice's
 * STAGE band (tekken3_stage_select.c) holds the dummy's pick until a cross
 * or Start takes it: that key is not the pick (F32: the dummy picked with
 * triangle had its cross model). */
static void record_key(unsigned p,uint16_t buttons,uint16_t edges) {
    if(!active() || !selector_open() || tekken3_stage_select_open())return;
    unsigned slot=driven_by(p);
    if(card[slot] || inject[slot]>0 || confirmed(slot))return;
    uint16_t picks=edges&PICK;
    if(team_grid_open() || !(buttons&PAD_SELECT))picks&=(uint16_t)~PAD_START;
    if(!picks || ((uint16_t)~buttons&PAD_SQUARE && (uint16_t)~buttons&PAD_TRIANGLE))return;
    unsigned under=cursor_character(slot);
    if(under>=NATIVES)return;
    uint16_t pick=picks&-picks;
    pick_key[slot][under]=(signed char)(pick==PAD_SQUARE?0:pick==PAD_CROSS?1:pick==PAD_TRIANGLE?2:pick==PAD_CIRCLE?3:4);
}
/* F32, triangle and R1. A native whose third costume is unlocked (its bit
 * in 0x80097EF4) takes that costume on Start or triangle (0x810 at the
 * cabinet selector, 0x8010DAF4, and on the grids, 0x80052DE4): its
 * triangle model (RP) was out of reach. Drawn by its TTT1 model
 * (tekken3_ttt1_native_rp_model), triangle is its RP model (the game gets
 * square, the punch costume) and R1 its third costume (the game gets
 * triangle, as before: in Team Battle, where Start draws a team, the only
 * way to it). A key is taken on its press, under the cursor, and stays
 * taken until it is let go: moving to another fighter with it held changes
 * nothing. Not while the outfit gallery (tekken3_outfits.c), a card or
 * Practice's STAGE band is open, nor once the slot has chosen; square and
 * triangle together are Devil Jin's request, left alone. */
enum { THIRD_COSTUME_KEYS=PAD_R1 };
static uint16_t taken[2];                   /* the raw keys being turned, per pad */
static uint16_t turn_keys(unsigned p,uint16_t buttons,uint16_t edges) {
    uint16_t pressed=(uint16_t)~buttons;
    taken[p]&=pressed;
    uint16_t press=edges&(PAD_TRIANGLE|THIRD_COSTUME_KEYS)&(uint16_t)~taken[p];
    if(press && active() && selector_open() && !tekken3_stage_select_open() && tekken3_outfits_menu_player()!=(int)p) {
        unsigned slot=driven_by(p),under=cursor_character(slot);
        if(!card[slot] && inject[slot]<=0 && !confirmed(slot) && under<NATIVES &&
           (psx_mod_read_word(TEKKEN3_THIRD_COSTUMES)>>under&1) && tekken3_ttt1_native_rp_model(under)) {
            if(pressed&PAD_SQUARE)press&=(uint16_t)~PAD_TRIANGLE;
            if(press&THIRD_COSTUME_KEYS) {
                pick_key[slot][under]=4;
                fprintf(stderr,"Native models: P%u R1, the third costume\n",slot+1);
            } else if(press&PAD_TRIANGLE)
                fprintf(stderr,"Native models: P%u triangle, the RP model\n",slot+1);
            taken[p]|=press;
        }
    }
    if(!taken[p])return buttons;
    uint16_t out=(uint16_t)(buttons|taken[p]);
    if(taken[p]&PAD_TRIANGLE)out&=(uint16_t)~PAD_SQUARE;
    if(taken[p]&THIRD_COSTUME_KEYS)out&=(uint16_t)~PAD_TRIANGLE;
    return out;
}
/* The cabinet's variant for a native of that slot and costume: costume 0
 * square (0) or triangle (2), 1 cross (1) or circle (3), 2 Start (4; R1
 * too, and triangle without a TTT1 model). The CPU's picks, the game's
 * draws: 0, 1, 4. */
static int key_variant(int k,unsigned costume) {
    costume&=3;
    return costume>=2?4:costume==0?(k==2?2:0):(k==3?3:1);
}
/* B154: a TTT1 model and the game's costume must name the same fighter.
 * The name the fight shows (HUD, loading screen) is the game's costume's
 * (descriptor table 0x80097D40, entry ID * 4 + costume, +0 its name), but
 * some TTT1 models of a native are another of Tekken 3's costumes: Eddy's
 * Start is Tiger (TTT1 slot 38, Eddy's costume 2), Kuma's LK and RK are
 * Panda (93, 23: Kuma's costume 1). A model fits a costume when the costume
 * it stands for (LP, RP 0; LK, RK 1; Start 2) has the same name: Law's,
 * Xiaoyu's, Jin's Start keep their own name, any costume takes it; Nina's
 * Start (Anna, costume 2) has no TTT1 model, so she keeps her PS1 one. */
static unsigned variant_costume(unsigned v){return v==4?2:v==1 || v==3?1:0;}
static int same_name(unsigned id,unsigned a,unsigned b) {
    if(a==b || id>=NATIVES)return 1;
    uint32_t da=psx_mod_read_word(TEKKEN3_FIGHTER_RECORDS+(id*4+a)*4),db=psx_mod_read_word(TEKKEN3_FIGHTER_RECORDS+(id*4+b)*4);
    if(da==db)return 1;
    if((da&0xffe00000u)!=0x80000000u || (db&0xffe00000u)!=0x80000000u)return 1;   /* not read: as before */
    uint32_t sa=psx_mod_read_word(da),sb=psx_mod_read_word(db);
    if((sa&0xffe00000u)!=0x80000000u || (sb&0xffe00000u)!=0x80000000u)return 1;
    for(unsigned i=0;i<24;i++) {
        unsigned ca=psx_mod_read_byte(sa+i),cb=psx_mod_read_byte(sb+i);
        if(ca!=cb)return 0;
        if(!ca)return 1;
    }
    return 1;
}
static int variant_fits(unsigned id,unsigned v,unsigned costume) {
    return same_name(id,variant_costume(v),costume&3);
}
/* The same fighter in the same costume on both sides: the game gives the
 * second the other one (costume ^ 1, sel_costume_clash_fix, the
 * game's code at 0x8004E8B4), Jin square against Jin triangle a kick costume.
 * The model follows the key that picked it, unless the other side has that
 * very model: then the game's costume tells them apart. */
static int cpu_drawn_variant(unsigned slot,unsigned id,unsigned costume);
static int t3_costume_variant(unsigned slot,unsigned id,unsigned costume);
/* The model the other side shows for native id, when known without a draw: its key's, or
 * the CPU's draw already made; -1 when its native is another. */
static int known_variant(unsigned slot,unsigned id) {
    if(slot>1 || id>=NATIVES || psx_mod_read_half(TEKKEN3_FIGHTER_IDS+slot*2)!=id)return -1;
    if(pick_key[slot][id]<0 && cpu_variant[slot][id])return cpu_variant[slot][id]-1;
    int t=pick_key[slot][id]<0?t3_costume_variant(slot,id,psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+slot*2)):-1;
    if(t>=0)return t;                            /* B183 */
    if(pick_key[slot][id]<0 && random_variant[slot][id] && variant_fits(id,random_variant[slot][id]-1u,psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+slot*2)))   /* B154's rule too */
        return random_variant[slot][id]-1;
    return key_variant(pick_key[slot][id],psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+slot*2));
}
static int challenged_variant(unsigned slot,unsigned id);
int tekken3_native_model_variant(unsigned slot,unsigned id,unsigned costume) {
    int k=slot<2 && id<NATIVES?pick_key[slot][id]:-1;
    if(k<0) {                                    /* F32 E6: the CPU's TTT draw */
        int t=t3_costume_variant(slot,id,costume);   /* B183: or Tekken 3's costume */
        if(t>=0)return t;
        int d=cpu_drawn_variant(slot,id,costume);
        if(d<0)d=challenged_variant(slot,id);    /* B171 */
        if(d>=0)return d;
        if(slot<2 && id<NATIVES && random_variant[slot][id] && variant_fits(id,random_variant[slot][id]-1u,costume))return random_variant[slot][id]-1;   /* F37 */
    }
    int v=key_variant(k,costume);
    costume&=3;
    if(k<0 || k==4 || costume>=2 || (unsigned)(k==1 || k==3)==costume)return v;
    /* The clash moved this side to the other costume: its key's model only
     * if it still names the fighter the game shows (Kuma's circle against
     * Kuma's cross: Panda's model, but Kuma's costume and name). */
    int o=known_variant(slot^1,id);
    return o<0 || o==k || !variant_fits(id,(unsigned)k,costume)?v:k;
}
/* B188 (GH#242): Anna on her TTT1 models picks as at the cabinet, which has nothing on Start:
 * square red 36, cross blue 37, triangle the zebra 106, circle 111. Her third costume (Tekken 3's
 * zebra, drawn by the PS1 model with its mittens) is no pick then, as for a native without one:
 * while a selector is open, her bit of the third-costume mask (0x80097EF4, bit 18) is hidden from
 * the game's selectors (and the cabinet's table, tekken3_ttt1_roster.c) and from ours (Start, R1,
 * triangle's turn), then given back, so the save keeps it. Without her TTT1 models: the game's. */
static void anna_third_costume(void) {
    static int hidden;
    int hide=active() && selector_open() && tekken3_ttt1_native_variant_file(TEKKEN3_T3_ANNA,0) &&
             !tekken3_ttt1_native_variant_file(TEKKEN3_T3_ANNA,4);
    uint32_t w=psx_mod_read_word(TEKKEN3_THIRD_COSTUMES);
    if(hide && w>>TEKKEN3_T3_ANNA&1) {
        psx_mod_write_word(TEKKEN3_THIRD_COSTUMES,w&~(1u<<TEKKEN3_T3_ANNA));hidden=1;
        fprintf(stderr,"Native models: Anna's third costume hidden at the selector (her TTT1 models)\n");
    } else if(!hide && hidden) {
        psx_mod_write_word(TEKKEN3_THIRD_COSTUMES,w|1u<<TEKKEN3_T3_ANNA);hidden=0;
        fprintf(stderr,"Native models: Anna's third costume given back\n");
    }
}
uint16_t tekken3_native_moves_input(int player,uint16_t buttons) {
    static uint16_t previous[2]={0xffff,0xffff},raw_previous[2]={0xffff,0xffff};
    if(player<0 || player>1)return buttons;
    if(player==0)anna_third_costume();
    unsigned p=(unsigned)player;
    uint16_t raw_edges=raw_previous[p]&(uint16_t)~buttons;raw_previous[p]=buttons;
    record_key(p,buttons,raw_edges);
    buttons=turn_keys(p,buttons,raw_edges);
    uint16_t edges=previous[p]&(uint16_t)~buttons;previous[p]=buttons;
    if(bench()>=0 || !active() || !selector_open()){close_cards();hold[p]=0;return buttons;}
    unsigned slot=driven_by(p);
    if(inject[slot]>0) {                           /* the pick, as pressed */
        inject[slot]--;
        return (uint16_t)~injecting[slot];
    }
    if(card[slot] && confirmed(slot)) {            /* the clock picked for it */
        unsigned id=cursor_character(slot);
        fprintf(stderr,"Native moves: P%u picked by the clock, %s moves\n",slot+1,moves_name(id,wants(slot)));
        if(id<NATIVES)picked[slot][id]=(signed char)wants(slot);
        card[slot]=0;
    }
    /* Jin confirmed with both punches is Devil Jin (tekken3_ttt1_selector.c,
     * on the raw pad): his own moves, no card; the pick goes to the game. */
    if(card[slot] && tekken3_devil_jin_requested(p)) {
        unsigned id=cursor_character(slot);
        if(id<NATIVES)picked[slot][id]=0;
        injecting[slot]=card[slot];inject[slot]=INJECT_POLLS;card[slot]=0;hold[p]=CARD_KEYS;
        fprintf(stderr,"Native moves: P%u picks Devil Jin, no card\n",slot+1);
        return 0xffff;
    }
    if(card[slot]) {
        unsigned id=cursor_character(slot);
        if(edges&(PAD_LEFT|PAD_RIGHT)) {
            unsigned n=id<NATIVES?natives[id].count+1:2;
            want[slot]=(int)(((unsigned)wants(slot)+(edges&PAD_RIGHT?1:n-1))%n);
            fprintf(stderr,"Native moves: P%u highlights %s moves\n",slot+1,moves_name(id,want[slot]));
        }
        if(edges&(PAD_CROSS|PAD_START)) {
            if(id<NATIVES)picked[slot][id]=(signed char)wants(slot);
            injecting[slot]=card[slot];inject[slot]=INJECT_POLLS;card[slot]=0;hold[p]=CARD_KEYS;
            fprintf(stderr,"Native moves: P%u takes %s moves\n",slot+1,moves_name(id,wants(slot)));
        } else if(edges&(PAD_CIRCLE|PAD_SELECT)) {
            card[slot]=0;hold[p]=CARD_KEYS;
            fprintf(stderr,"Native moves: P%u back to the grid\n",slot+1);
        }
        return 0xffff;                             /* the grid stays still */
    }
    hold[p]&=(uint16_t)~buttons;                   /* held keys, still down */
    /* The STAGE band (tekken3_stage_select.c, after the cards) opened on
     * the card's take: its presses are not a new pick (B128). */
    if(tekken3_stage_select_open())return buttons|hold[p];
    /* Start with Select held leaves the mode: the game's, not a pick. */
    int leaving=!(buttons&PAD_SELECT) && (edges&PAD_START);
    if((uint16_t)~buttons&PAD_SQUARE && (uint16_t)~buttons&PAD_TRIANGLE && tekken3_devil_jin_egg())leaving=1;   /* Devil Jin */
    /* Start picks a costume only for a native with a third costume (its bit
     * in the unlock mask, 0x8010DAE0): the game ignores it for the others,
     * and so does the card. In Team Battle Start is never a pick: the game
     * reads it first (0x80053968) and draws a random team; triangle takes
     * the third costume there. */
    uint16_t picks=edges&PICK;
    unsigned under=cursor_character(slot);
    if(team_grid_open() || (under<NATIVES && !(psx_mod_read_word(TEKKEN3_THIRD_COSTUMES)>>(under&31)&1)))
        picks&=(uint16_t)~PAD_START;
    if(!confirmed(slot) && picks && !leaving && tekken3_native_moves_available(under)) {
        uint16_t pick=picks;
        card[slot]=(uint16_t)(pick&-pick);         /* one button: its costume */
        if(want[slot]>(int)natives[under].count)want[slot]=(int)natives[under].count;
        hold[p]=CARD_KEYS;
        fprintf(stderr,"Native moves: P%u opens the MOVESET card\n",slot+1);
        return 0xffff;
    }
    return buttons|hold[p];
}

static int draw_alternative(unsigned id);
static int cpu_slot(unsigned p);
/* A native the game drew for a Team Battle team (the player's Random fill,
 * the CPU's team) takes the moves the caller tossed for it, kept for the
 * match like a card's pick; the CPU's members draw theirs as the CPU does
 * (the CPU MOVESET row), once for the match too. Returns 1 when it fights
 * on its TTT1 moves, 0 on Tekken 3's (also when it has no TTT1 moves, or a
 * test bench decides). */
enum { CPU_COSTUME_T3=0, CPU_COSTUME_TTT=1 };
static int cpu_costume_setting(void);
static uint64_t costume_state;
/* F37: a human's native placed by Team Battle's Random fill, as the cabinet's random cell.
 * B169 (GH#215): under CPU COSTUME = TEKKEN TAG TOURNAMENT, its model is drawn as the cabinet's
 * random cell draws the costume button (TTT1's code, 0x8016AEFC, select_apply_costume_button:
 * ai_rand_range(5)), among the models it has files for, each with the same chance, the random
 * cell's own (Xiaoyu's 85) one more, as the CPU's draw; kept for the match. Under TEKKEN 3, the
 * team's costume (Tekken 3's Random), Xiaoyu's 85 one time in six (F37). */
static void random_draw(unsigned slot,unsigned id) {
    random_variant[slot][id]=0;
    if(cpu_slot(slot))return;
    if(cpu_costume_setting()==CPU_COSTUME_TTT) {  /* also seeds costume_state */
        static const unsigned variants[6]={0,1,2,3,4,RANDOM_VARIANT};
        static const char *const keys[8]={"LP","LK","RP","RK","Start","","","random cell's"};
        unsigned have[6],n=0;
        for(unsigned i=0;i<6;i++)if(tekken3_ttt1_native_variant_file(id,variants[i]))have[n++]=variants[i];
        if(!n)return;                            /* no TTT1 model: the game's costume */
        unsigned v=have[tekken3_moveset_draw(n,&costume_state)];
        random_variant[slot][id]=(unsigned char)(v+1);
        fprintf(stderr,"Native models: P%u fighter %u placed by the Random fill draws its %s model among %u (CPU COSTUME)\n",
                slot+1,id,keys[v],n);
        return;
    }
    if(!tekken3_ttt1_native_variant_file(id,RANDOM_VARIANT))return;
    int hit=!tekken3_moveset_draw(RANDOM_ONE_IN,&costume_state);
    if(hit)random_variant[slot][id]=RANDOM_VARIANT+1;
    fprintf(stderr,"Native models: P%u fighter %u placed by the Random fill: %s (1 in %u)\n",slot+1,id,
            hit?"its random cell's model":"its costume's model",(unsigned)RANDOM_ONE_IN);
}
int tekken3_native_moves_assign(unsigned slot,unsigned id,int ttt1) {
    if(slot>1 || id>=NATIVES)return 0;
    random_draw(slot,id);                        /* the model, whatever the moves */
    if(bench()>=0)return bench();
    int alt=cpu_slot(slot)?draw_alternative(id):ttt1 && tekken3_native_moves_available(id)?0:-1;
    picked[slot][id]=(signed char)(alt+1);
    return alt>=0;
}

/* The CPU's moves. In the modes where the CPU has no card (Arcade, Time
 * Attack, Survival, Team Battle, Tekken Ball, the attract's demo; Practice
 * lets the player pick the CPU's, VS has none), a native with other
 * movesets imported draws the ones it fights on, once per fight, each
 * choice with the same chance (its own Tekken 3 moves are one): the Options
 * menu's CPU MOVESET row sets ORIGINAL, one source, or RANDOM.
 * TEKKEN3_CPU_MOVESET (original, random or a source) overrides the menu,
 * TEKKEN3_CPU_MOVESET_SEED fixes the draw (benches). */
enum { OPTIONS=5, CPU_MODES=0x9d };
static uint64_t draw_state;
static int cpu_setting=-2;                 /* -1 original, 0.. a source, -2 not read, RANDOM below */
enum { RANDOM=99 };
static void setting_path(char *out,size_t size) {
    const char *card=NULL;out[0]=0;
    if(memcard_debug_info(0,&card,NULL,NULL,NULL) || !card || !*card)return;
    const char *slash=strrchr(card,'/'),*back=strrchr(card,'\\');
    if(back && (!slash || back>slash))slash=back;
    int n=slash?(int)(slash-card):1;
    snprintf(out,size,"%.*s/ttt1-cpu-moveset.txt",n,slash?card:".");
}
static int parse_setting(const char *word) {
    if(!strcmp(word,"original"))return -1;
    if(!strcmp(word,"random"))return RANDOM;
    for(unsigned i=0;i<source_count;i++)if(!strcmp(word,sources[i]))return (int)i;
    return RANDOM;
}
static const char *setting_word(int value) {
    return value==-1?"original":value==RANDOM?"random":sources[value];
}
static int menu_row=-1;               /* the CPU MOVESET row of GAME OPTION */
static int menu_value(void) {                  /* the menu's byte: 0 original, 1.. sources, then random */
    unsigned v=(unsigned)tekken3_game_options_value(menu_row);
    return v==0?-1:v<=source_count?(int)v-1:RANDOM;
}
static void saved_setting(int store,int *value) {
    char path[4096];setting_path(path,sizeof path);
    if(!path[0])return;
    if(store) {
        FILE *f=fopen(path,"wb");if(!f)return;
        fprintf(f,"%s\n",setting_word(*value));fclose(f);
    } else {
        FILE *f=fopen(path,"rb");char word[32]="";
        if(f){if(fscanf(f,"%31s",word)==1)*value=parse_setting(word);fclose(f);}
    }
}
static int cpu_choice_setting(void) {
    read_natives();
    if(cpu_setting==-2) {
        cpu_setting=RANDOM;
        const char *e=getenv("TEKKEN3_CPU_MOVESET");
        if(e && *e)cpu_setting=parse_setting(e);
        else saved_setting(0,&cpu_setting);
        const char *seed=getenv("TEKKEN3_CPU_MOVESET_SEED");
        tekken3_moveset_seed(&draw_state,seed && *seed?strtoull(seed,NULL,0):(uint64_t)time(NULL)*1000003u+(uint64_t)clock()+(uint64_t)(uintptr_t)&draw_state);
    }
    return cpu_setting;
}
/* The alternative a CPU fighter fights on: -1 its own Tekken 3 moves. */
static int draw_alternative(unsigned id) {
    unsigned n=natives[id].count;
    int setting=cpu_choice_setting();
    if(!n || setting==-1)return -1;
    if(setting!=RANDOM) {
        for(unsigned k=0;k<n;k++)if(natives[id].alt[k].source==setting)return (int)k;
        return -1;
    }
    /* RANDOM: Tekken 3's and the alternatives that are not experimental (F34). */
    unsigned shares=1;
    for(unsigned k=0;k<n;k++)shares+=!experimental(natives[id].alt[k].source);
    unsigned d=(unsigned)tekken3_moveset_draw(shares,&draw_state);
    if(!d)return -1;
    for(unsigned k=0;k<n;k++)if(!experimental(natives[id].alt[k].source) && !--d)return (int)k;
    return -1;
}
/* B190: a side that was human when its fight loaded stays the player's in that fight. During the
 * Continue countdown the game hands the loser's side to the CPU (0x800AE1F8 + 2 * player drops to
 * 0, the game's code at 0x80050428, fight phases 9-12) while the fight is still on screen, and its
 * set-up runs again: the CPU COSTUME draws (F36 for a guest, B167 for a native's model) then
 * re-dressed the player's own fighter in the middle of the fight, its model's memory rewritten
 * under the frame being drawn (GPU halted on a bad GP0 command, or the game stuck in state 0),
 * about two Continues in three with a guest. Recorded on every loading screen (the tick and each
 * call), kept in the fight, dropped on any other screen (a Continue through the selector loads
 * again). A challenger (B171) is the other way round: the CPU's side turning human. */
static unsigned char fight_human[2];
static void note_fight_human(void) {
    unsigned screen=tekken3_screen();
    for(unsigned p=0;p<2;p++)
        if(screen==TEKKEN3_SCREEN_LOADING)fight_human[p]=psx_mod_read_half(TEKKEN3_HUMAN+p*2)!=0;
        else if(screen!=TEKKEN3_SCREEN_FIGHT)fight_human[p]=0;
}
/* The demo's two sides are the CPU's whatever 0x800AE1F8 holds (the menus
 * leave player 2's at 1 there). */
static int cpu_slot(unsigned p) {
    unsigned mode=tekken3_mode();
    if(demo())return 1;
    note_fight_human();
    if(p<2 && fight_human[p])return 0;                  /* B190 */
    return !psx_mod_read_half(TEKKEN3_HUMAN+p*2) && (mode<TEKKEN3_MODE_PRACTICE || mode==TEKKEN3_MODE_TEKKEN_BALL);
}

/* The CPU MOVESET row of GAME OPTION (src/tekken3_game_options.c), RANDOM
 * by default. */
static void options_row(void) {
    read_natives();
    if(!source_count)return;
    if(menu_row<0) {
        static int tried;
        if(tried)return;
        tried=1;
        char label[MAX_SOURCES+2][32];const char *list[MAX_SOURCES+2];unsigned n=0;
        snprintf(label[n++],sizeof label[0],"ORIGINAL");
        for(unsigned i=0;i<source_count;i++) {
            if(!strcmp(sources[i],"ttt1"))snprintf(label[n],sizeof label[0],"TEKKEN TAG TOURNAMENT");
            else if(!strcmp(sources[i],"dr"))snprintf(label[n],sizeof label[0],"TEKKEN 5 DR");
            else {
                snprintf(label[n],sizeof label[0],"%s",sources[i]);
                for(char *c=label[n];*c;c++){if(*c>='a' && *c<='z')*c=(char)(*c-'a'+'A');if(*c=='_')*c=' ';}
            }
            n++;
        }
        snprintf(label[n++],sizeof label[0],"RANDOM");
        for(unsigned i=0;i<n;i++)list[i]=label[i];
        int saved=cpu_choice_setting();
        unsigned value=saved==-1?0:saved==RANDOM?source_count+1:(unsigned)saved+1;
        menu_row=tekken3_game_options_add("CPU MOVESET",list,n,value,source_count+1,CPU_MODES);
        if(menu_row<0)return;
    }
    /* The player's choice, kept beside the memory card. */
    int shown=menu_value();
    if(shown!=cpu_setting && !getenv("TEKKEN3_CPU_MOVESET")){cpu_setting=shown;saved_setting(1,&cpu_setting);}
}

/* F32 E6, the CPU COSTUME row of GAME OPTION: which model a CPU native is drawn by, for a
 * native on its TTT1 model. TEKKEN 3: its costume's (0 LP, 1 LK, 2 Start), the game's draw
 * (Arcade and Time Attack: every opponent in the player's punch or kick costume, Survival one
 * of the two). TEKKEN TAG TOURNAMENT (the default): one of its imported models, LP, LK, RP,
 * RK, Start, each with the same chance, as the cabinet's CPU (vs_teams_randomize, TTT1's
 * code at 0x8016AEFC: ai_rand_range(5) a member); only what is drawn changes, the game keeps
 * its costume. Not the one the other side shows of the same native, when known. Drawn once a
 * fight (a Continue keeps it, a Team Battle member keeps it for the match), in the modes where
 * the CPU has no card. TEKKEN3_CPU_COSTUME (tekken3 or ttt) overrides the menu (benches), the
 * draw follows TEKKEN3_CPU_MOVESET_SEED. The player's choice is kept beside the memory card. */
static int costume_setting=-1,costume_row=-1;
/* A new fight's loading screen (not a Continue's: the same fight again) forgets the draws, but
 * in Team Battle, where they hold for the match (forget_picks at the grid). Whichever comes
 * first on that screen does it, the tick or a draw. */
static int continuing,costume_fight_seen;
/* B167: the fight's set-up (0x8004F3B0, as the previous fight or the selector ends, before the
 * loading screen) has made the new fight's forgetting already: its loading keeps the draws. */
static int fight_set_up;
static void costume_new_fight(void) {
    if(!costume_fight_seen || tekken3_screen()!=TEKKEN3_SCREEN_LOADING)return;
    costume_fight_seen=0;
    if(!continuing && tekken3_mode()!=TEKKEN3_MODE_TEAM_BATTLE){memset(cpu_variant,0,sizeof cpu_variant);memset(cpu_guest,0,sizeof cpu_guest);}
}
static void costume_path(char *out,size_t size) {
    char moves[4096];setting_path(moves,sizeof moves);out[0]=0;
    char *slash=strrchr(moves,'/');
    if(slash)snprintf(out,size,"%.*s/ttt1-cpu-costume.txt",(int)(slash-moves),moves);
}
static int cpu_costume_setting(void) {
    if(costume_setting<0) {
        costume_setting=CPU_COSTUME_TTT;
        const char *e=getenv("TEKKEN3_CPU_COSTUME");
        if(e && *e)costume_setting=strcmp(e,"tekken3")?CPU_COSTUME_TTT:CPU_COSTUME_T3;
        else {
            char path[4096],word[32]="";costume_path(path,sizeof path);
            FILE *f=path[0]?fopen(path,"rb"):NULL;
            if(f){if(fscanf(f,"%31s",word)==1 && !strcmp(word,"tekken3"))costume_setting=CPU_COSTUME_T3;fclose(f);}
        }
        const char *seed=getenv("TEKKEN3_CPU_MOVESET_SEED");
        tekken3_moveset_seed(&costume_state,seed && *seed?strtoull(seed,NULL,0)^0x434f5354u:
                             (uint64_t)time(NULL)*2654435761u+(uint64_t)clock()+(uint64_t)(uintptr_t)&costume_state);
    }
    return costume_setting;
}
static int cpu_draw(unsigned slot,unsigned id,unsigned costume,int set_up) {
    /* Only for a fight, from its loading screen on: the menus forget the picks every frame, a
     * selector reads the CPU's loading choice before it is the fight's, and the end of a fight
     * the next opponent's (drawn at its loading screen; a Team Battle member in the fight, once
     * its actor is that fighter). Or at the fight's set-up (set_up, B167), where the CPU's
     * choice is the fight's. */
    unsigned screen=tekken3_screen();
    if(slot>1 || id>=NATIVES || (!set_up && screen!=TEKKEN3_SCREEN_LOADING && screen!=TEKKEN3_SCREEN_FIGHT) || !active() || !cpu_slot(slot) ||
       cpu_costume_setting()!=CPU_COSTUME_TTT)return -1;
    costume_new_fight();
    if(cpu_variant[slot][id] && variant_fits(id,cpu_variant[slot][id]-1u,costume))return cpu_variant[slot][id]-1;
    if(!set_up && screen==TEKKEN3_SCREEN_FIGHT && tekken3_actor_half(slot,TEKKEN3_ACTOR_ID)!=id)return -1;
    /* Only the models that name the fighter of the game's costume (B154):
     * Eddy's Start (Tiger) for Tiger alone, Kuma's LK and RK for Panda. */
    static const unsigned variants[6]={0,1,2,3,4,RANDOM_VARIANT};   /* F37: and the random cell's */
    unsigned have[6],n=0;
    int avoid=known_variant(slot^1,id);
    for(unsigned i=0;i<6;i++) {
        unsigned v=variants[i];
        if((int)v!=avoid && variant_fits(id,v,costume) && tekken3_ttt1_native_variant_file(id,v))have[n++]=v;
    }
    if(!n && avoid>=0 && variant_fits(id,(unsigned)avoid,costume) && tekken3_ttt1_native_variant_file(id,(unsigned)avoid))
        have[n++]=(unsigned)avoid;
    if(!n)return -1;                             /* no TTT1 model: the game's costume */
    unsigned v=have[tekken3_moveset_draw(n,&costume_state)];
    cpu_variant[slot][id]=(unsigned char)(v+1);
    static const char *const keys[8]={"LP","LK","RP","RK","Start","","","random cell's"};
    fprintf(stderr,"Native models: CPU P%u fighter %u draws its %s model among %u (CPU COSTUME)\n",slot+1,id,keys[v],n);
    return (int)v;
}
static int cpu_drawn_variant(unsigned slot,unsigned id,unsigned costume){return cpu_draw(slot,id,costume,0);}
/* B183 (GH#237): under CPU COSTUME = TEKKEN 3 a CPU native wears Tekken 3's costume drawn by the
 * TTT1 model of that very costume, never one of the costumes TTT added (those are TEKKEN TAG
 * TOURNAMENT's draw). TTT1 keeps Tekken 3's costumes in its first slots (0..41) and adds its own
 * from 70 on (tools/data/ttt1_native_models.json, sheets of tools/ttt1/model/native_sheet.py):
 * the punch costume is RP, the kick costume RK, the third Start (Law's, Xiaoyu's and Jin's
 * school uniforms, Eddy's Tiger); Anna's and Mokujin's are LP and LK (their RP / RK are TTT's;
 * Anna's RP 106 is Tekken 3's zebra, her third, which B188 hides at the selectors).
 * -1: no such model (Nina's Anna, Mokujin's third), the costume's model as before.
 * B188, a special rule (design choice): a CPU Anna wears Tekken 3's costume under TEKKEN TAG TOURNAMENT
 * too (red in the punch costume, blue in the kick one, the zebra in the third), no TTT draw. */
static int t3_costume_variant(unsigned slot,unsigned id,unsigned costume) {
    if(slot>1 || id>=NATIVES || !active() || !cpu_slot(slot) ||
       (cpu_costume_setting()!=CPU_COSTUME_T3 && id!=TEKKEN3_T3_ANNA))return -1;
    costume&=3;
    unsigned v=costume>=2?4:id==TEKKEN3_T3_ANNA || id==TEKKEN3_T3_MOKUJIN?costume:costume+2;
    if(costume>=2 && id==TEKKEN3_T3_MOKUJIN)return -1;
    if(!variant_fits(id,v,costume) || !tekken3_ttt1_native_variant_file(id,v))return -1;
    return (int)v;
}
/* B167 (GH#214): 0x8004F3B0 sets each fight up (its arena, from the deciding fighter's record)
 * as the previous fight or the selector ends, before the loading screen. The new fight's draws
 * start there (not a Continue's, nor a Team Battle member's: kept), so that the arena and the
 * model come from the same draw: tekken3_cpu_native_variant, the model of the CPU's native `id`
 * in `slot` wearing the game's `costume` (B154's rule), drawn now if not yet; -1 when there is no draw (a player, CPU COSTUME TEKKEN 3, no
 * TTT1 model). */
void tekken3_cpu_costume_fight_set_up(void) {
    if(!continuing && tekken3_mode()!=TEKKEN3_MODE_TEAM_BATTLE){memset(cpu_variant,0,sizeof cpu_variant);memset(cpu_guest,0,sizeof cpu_guest);}
    costume_fight_seen=0;fight_set_up=1;
}
int tekken3_cpu_native_variant(unsigned slot,unsigned id,unsigned costume) {
    return cpu_draw(slot,id,costume,1);
}
/* F36 (GH#204): a CPU guest under TEKKEN TAG TOURNAMENT draws its costume among those it has
 * files for (`have`: bit 0 P1, bit 1 P2, bit 2 P3), each with the same chance, as a native its
 * model, with the same timing and memory; only its model's files change, the game keeps its
 * costume (tekken3_ttt1_mod.c). -1: the game's costume. */
int tekken3_cpu_guest_costume(unsigned slot,unsigned id,unsigned have) {
    unsigned screen=tekken3_screen();
    if(slot>1 || id<NATIVES || id>=CPU_GUEST_IDS || (screen!=TEKKEN3_SCREEN_LOADING && screen!=TEKKEN3_SCREEN_FIGHT) || !active() ||
       !cpu_slot(slot) || cpu_costume_setting()!=CPU_COSTUME_TTT)return -1;
    costume_new_fight();
    if(cpu_guest[slot][id])return cpu_guest[slot][id]-1;
    if(screen==TEKKEN3_SCREEN_FIGHT && tekken3_actor_half(slot,TEKKEN3_ACTOR_ID)!=id)return -1;
    unsigned list[3],n=0;
    for(unsigned c=0;c<3;c++)if(have>>c&1)list[n++]=c;
    if(n<2)return -1;                            /* one costume: nothing to draw */
    unsigned c=list[tekken3_moveset_draw(n,&costume_state)];
    cpu_guest[slot][id]=(unsigned char)(c+1);
    fprintf(stderr,"Guest models: CPU P%u fighter %u draws its costume %u among %u (CPU COSTUME)\n",slot+1,id,c+1,n);
    return (int)c;
}
/* B171 (GH#219): a challenger (Start on the other pad during an Arcade fight; Time Attack and
 * Survival take none) makes the CPU's side human at once (0x800AE1F8 + 2 * slot), on the frame "A NEW
 * CHALLENGER ENTERS!!" shows, while the fight goes on until the selector: the CPU's draw no
 * longer applied there (cpu_slot), and its native swapped to its costume's model. The draw made
 * for the fighter in the fight holds until the selector forgets it (forget_picks), through the
 * fade to it (screen 1, where the game clears the actors). */
static int challenged_variant(unsigned slot,unsigned id) {
    unsigned screen=tekken3_screen();
    if(slot>1 || id>=NATIVES || !cpu_variant[slot][id] || cpu_slot(slot) || !active() ||
       (screen!=TEKKEN3_SCREEN_FIGHT && screen!=1) || (screen==TEKKEN3_SCREEN_FIGHT && tekken3_actor_half(slot,TEKKEN3_ACTOR_ID)!=id))return -1;
    return cpu_variant[slot][id]-1;
}
static void costume_options_row(void) {
    if(costume_row<0) {
        static int tried;
        if(tried)return;
        tried=1;
        int any=0;
        for(unsigned id=0;id<NATIVES && !any;id++)
            for(unsigned v=0;v<5 && !any;v++)any=tekken3_ttt1_native_variant_file(id,v);
        if(!any)any=tekken3_guest_costumes_any();    /* F36: a guest with two costumes or more */
        if(!any)return;                          /* no TTT1 model: no row */
        static const char *const labels[2]={"TEKKEN 3","TEKKEN TAG TOURNAMENT"};
        costume_row=tekken3_game_options_add("CPU COSTUME",labels,2,(unsigned)cpu_costume_setting(),CPU_COSTUME_TTT,CPU_MODES);
        if(costume_row<0)return;
    }
    int shown=tekken3_game_options_value(costume_row);
    if(shown>=0 && shown!=costume_setting && !getenv("TEKKEN3_CPU_COSTUME")) {
        costume_setting=shown;
        char path[4096];costume_path(path,sizeof path);
        FILE *f=path[0]?fopen(path,"wb"):NULL;
        if(f){fprintf(f,"%s\n",shown==CPU_COSTUME_T3?"tekken3":"ttt");fclose(f);}
    }
}

/* The moves a player fights on, chosen for character `id`: a slot whose
 * card was taken for this fighter fights on the moves it chose, a CPU slot
 * on the moves it drew (once per fighter it loads; a Team Battle member on
 * its team's draw, kept for the match: GH#89, each new member drew again
 * and fought on other moves than its team's); any other (a guest) keeps
 * its own. */
static int drawn_id[2]={-1,-1},drawn_alt[2],chosen_id[2]={-1,-1};
/* F43: Mokujin's choice for the fight, 1 TTT1 (mokujin_drawn), 0 Tekken 3's draw. */
static int mokujin_ttt[2];
static int mokujin_dr[2],mokujin_kin[2]={-1,-1};
/* Round start (0x8002A914, before Tekken 3's own draw): Mokujin on his DR
 * choice draws a DR moveset, repeats allowed, and fights on it (mode 4,
 * his own model). TEKKEN3_MOKUJIN_DR=<key> forces one (benches). Returns 1
 * when his moves changed. */
int tekken3_mokujin_draw(unsigned p) {
    if(p>1 || !mokujin_dr[p] || tekken3_actor_half(p,TEKKEN3_ACTOR_ID)!=TEKKEN3_T3_MOKUJIN)return 0;
    MokujinMoves pool[POOL_MAX];
    unsigned n=mokujin_pool(pool),k;
    if(!n)return 0;
    cpu_choice_setting();                   /* seeds the draw */
    k=(unsigned)tekken3_moveset_draw(n,&draw_state);
    const char *forced=getenv("TEKKEN3_MOKUJIN_DR");
    int eddy=forced && mokujin_has_eddy && !strcmp(forced,"eddy");
    const char *split=mokujin_split;
    for(unsigned i=0;forced && *forced && i<n;i++)if(!strcmp(pool[i].key,eddy && split?split:forced))k=i;
    if(mokujin_has_eddy && split && !strcmp(pool[k].key,split) && (forced && *forced?eddy:tekken3_moveset_draw(2,&draw_state)))
        pool[k]=mokujin_eddy;               /* that share: Eddy's moves half the time, as DR */
    mokujin_kin[p]=(int)pool[k].kin;
    fprintf(stderr,"Native moves: P%u Mokujin draws %s's DR moves at round start (%u choices)\n",p+1,pool[k].key,n);
    return tekken3_native_moves_set(p,TEKKEN3_T3_MOKUJIN,pool[k].key,pool[k].moveset,pool[k].source);
}
int tekken3_mokujin_kin(unsigned p){return p<2 && mokujin_dr[p]?mokujin_kin[p]:-1;}
static void choose(unsigned p,unsigned id) {
    read_natives();                         /* before any card opened: the CPU's draw, a bench */
    int alt=-1;
    if(bench()>=0)alt=bench()?bench_alternative(id):-1;
    else if(id<NATIVES && cpu_slot(p) && tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE &&
            picked[p][id]>=0 && picked[p][id]<=(int)natives[id].count)alt=picked[p][id]-1;
    else if(id<NATIVES && cpu_slot(p)) {
        if(drawn_id[p]!=(int)id) {
            drawn_id[p]=(int)id;drawn_alt[p]=draw_alternative(id);
            if(natives[id].count)
                fprintf(stderr,"Native moves: CPU P%u fighter %u draws %u choice(s) -> %s\n",p+1,id,natives[id].count+1,
                        drawn_alt[p]<0?"T3":sources[natives[id].alt[drawn_alt[p]].source]);
        }
        alt=drawn_alt[p];
    } else if(id<NATIVES && picked[p][id]>=1 && picked[p][id]<=(int)natives[id].count)alt=picked[p][id]-1;
    if(tekken3_devil_jin_requested(p))alt=-1;      /* his own moves */
    /* Mokujin's moves come with each round's draw: among TTT1 moves (F43, mokujin_drawn) or, on his
     * TEKKEN 5 DR choice, among the DR movesets (tekken3_mokujin_draw). */
    int ttt=id==TEKKEN3_T3_MOKUJIN && active() && alt>=0 && !strcmp(sources[natives[id].alt[alt].source],"ttt1");
    if(ttt && !mokujin_ttt[p])fprintf(stderr,"Native moves: P%u Mokujin draws among TTT1 moves\n",p+1);
    mokujin_ttt[p]=ttt;
    mokujin_dr[p]=id==TEKKEN3_T3_MOKUJIN && active() && alt>=0 && !ttt;mokujin_kin[p]=-1;
    if(id==TEKKEN3_T3_MOKUJIN)alt=-1;
    if(active() && alt>=0)
        tekken3_native_moves_set(p,id,natives[id].alt[alt].key,natives[id].alt[alt].moveset,sources[natives[id].alt[alt].source]);
    else tekken3_native_moves_set(p,0,NULL,0,NULL);
    chosen_id[p]=(int)id;
}
/* 1 when the fighter player p fights with was taken with circle (kick
 * costume, second button), 0 otherwise (the CPU, a draw, cross). */
int tekken3_native_moves_circle(unsigned p) {
    return p<2 && chosen_id[p]>=0 && chosen_id[p]<NATIVES && pick_key[p][chosen_id[p]]==3;
}
/* A fighter reloaded in the fight, without a loading screen (0x8002A40C:
 * True Ogre after Ogre's cutscene): the choice made for the one it replaces
 * is made again for it, before its moves load. */
/* A cinematic's native (a TTT ending: King beside Armor King) plays its
 * poses through the TTT1 decoder, on its TTT1 moves (mode 4), whatever the
 * fight chose for it: forced as its scene loads (src/tekken3_cine_scene.c). */
int tekken3_native_moves_force(unsigned p,unsigned id) {
    read_natives();
    if(p>1 || id==TEKKEN3_T3_MOKUJIN || !tekken3_native_moves_available(id))return 0;
    chosen_id[p]=(int)id;                   /* the reload's choice, not made again */
    return tekken3_native_moves_set(p,id,natives[id].alt[0].key,natives[id].alt[0].moveset,sources[natives[id].alt[0].source]);
}
void tekken3_native_moves_reload(unsigned p,unsigned id) {
    if(p>1 || (int)id==chosen_id[p])return;
    drawn_id[p]=-1;
    choose(p,id);
}
/* F43 (GH#251): Mokujin's round-start draw (0x8004F2DC, actor in a0), called
 * once it has returned. Tekken 3 draws a stock fighter among the unlocked
 * ones of mask 0x13FFF (Paul .. Heihachi, Gun Jack), each with the same
 * chance, and gives Mokujin its moves key (actor +0x16, byte 9 of the
 * fighter's record at 0x80097D40 + 16 * ID), from which the round loads that
 * fighter's moves file. Mokujin on TTT1 moves draws among the same fighters
 * and Anna (design choice, 2026-11-20: the cabinet's Tetsujin draws her too),
 * those with TTT1 moves, each with the same chance: the key of the one drawn,
 * whose file the round still loads (the reactions stay Tekken 3's), and that
 * fighter's TTT1 moves on Mokujin's own model (mode 4), which the combat
 * adapter builds as the round puts the fighters in their stance. A new draw
 * each round, repeats allowed, as in both games. forced >= 0: that moves key
 * (TEKKEN3_MOKUJIN_MOVESET, benches), on either moves. */
enum { MOKUJIN_POOL=0x13fff, ANNA_BIT=1u<<18 };
static int fighter_key(unsigned id) {
    uint32_t record=psx_mod_read_word(TEKKEN3_FIGHTER_RECORDS+id*16);
    return (record&0xffe00000u)==0x80000000u?(int)psx_mod_read_byte(record+9):-1;
}
static int ttt1_alternative(unsigned id) {
    for(unsigned k=0;id<NATIVES && id!=TEKKEN3_T3_MOKUJIN && k<natives[id].count;k++)
        if(!strcmp(sources[natives[id].alt[k].source],"ttt1"))return (int)k;
    return -1;
}
void tekken3_native_moves_mokujin_drawn(uint32_t actor,int forced) {
    if(forced>=0)psx_mod_write_half(actor+0x16,(uint16_t)forced);
    int p=actor==TEKKEN3_ACTOR0?0:actor==TEKKEN3_ACTOR1?1:-1;
    if(p<0 || psx_mod_read_half(actor+TEKKEN3_ACTOR_ID)!=TEKKEN3_T3_MOKUJIN)return;
    read_natives();
    unsigned id=NATIVES,n=0;
    if(mokujin_ttt[p] && active()) {
        if(forced>=0) {
            for(unsigned i=0;i<NATIVES && id==NATIVES;i++)if(ttt1_alternative(i)>=0 && fighter_key(i)==forced)id=i;
        } else {
            unsigned pool[NATIVES];
            uint32_t mask=psx_mod_read_word(TEKKEN3_UNLOCKED_FIGHTERS)&(MOKUJIN_POOL|ANNA_BIT);
            for(unsigned i=0;i<NATIVES;i++)if(mask>>i&1 && ttt1_alternative(i)>=0 && fighter_key(i)>=0)pool[n++]=i;
            cpu_choice_setting();                      /* seeds draw_state */
            if(n)id=pool[tekken3_moveset_draw(n,&draw_state)];
        }
    }
    if(id>=NATIVES) {
        if(mokujin_ttt[p])fprintf(stderr,"Native moves: P%u Mokujin, no TTT1 moves for key %u: Tekken 3's\n",
                                  p+1,psx_mod_read_half(actor+0x16));
        tekken3_native_moves_set((unsigned)p,0,NULL,0,NULL);
        return;
    }
    int k=ttt1_alternative(id);
    psx_mod_write_half(actor+0x16,(uint16_t)fighter_key(id));
    tekken3_native_moves_set((unsigned)p,TEKKEN3_T3_MOKUJIN,natives[id].alt[k].key,natives[id].alt[k].moveset,"ttt1");
    fprintf(stderr,"Native moves: P%u Mokujin draws fighter %u (key %d) among %u, on its TTT1 moves\n",
            p+1,id,fighter_key(id),forced>=0?1u:n);
}
/* Phase 20's reload (0x8002A40C: P1 in a0, P1's costume in a2, P2 in a3,
 * P2's costume at sp+20): the moves each fighter fights on, chosen again
 * for a new one (the TTT1 moveset the CPU drew for Ogre would stay on True
 * Ogre: Ogre's model with its textures). The player Ogre's cutscene made
 * the stage 9 boss (a guest) is followed as the fighter it reloads
 * (src/tekken3_ttt1_roster.c). */
extern void __real_func_8002A40C(CPUState *cpu);
void __wrap_func_8002A40C(CPUState *cpu) {
    if(cpu->pc==0 || cpu->pc==0x8002a40c) {
        tekken3_ogre_lift_reload(cpu->gpr[4]&0xffff,cpu->gpr[6]&3,cpu->gpr[7]&0xffff,psx_mod_read_word(cpu->gpr[29]+20)&3);
        tekken3_native_moves_reload(0,cpu->gpr[4]&0xffff);
        tekken3_native_moves_reload(1,cpu->gpr[7]&0xffff);
    }
    __real_func_8002A40C(cpu);
}

/* The loading screen names the fighters (0x800ADD5C + 2 * player). */
void tekken3_native_moves_tick(void) {
    unsigned screen=tekken3_screen();
    note_fight_human();                                 /* B190 */
    /* A new visit of a selector starts without picks. */
    static int was_open;
    int open=selector_open();
    /* A guest's costume holds through a Continue's selector (CHARACTER CHANGE AT CONTINUE: YES). */
    if(open && !was_open){forget_picks();if(!continuing)memset(cpu_guest,0,sizeof cpu_guest);}
    was_open=open;
    /* The CPU draws once per fight. A Continue is the same fight again: the
     * game hands the loser's side to the CPU during the countdown
     * (0x800AE1F8 + 2 * player drops to 0 in the fight), then goes to the
     * loading screen, straight (CHARACTER CHANGE AT CONTINUE: NO) or through
     * screen 1 and the selector (YES), and the CPU keeps the moves it drew
     * for that opponent. Any other screen (Game Over's ranking, the intro,
     * the menu) ends the match. */
    static int loading_seen;
    static uint16_t was_human[2];
    if(screen!=TEKKEN3_SCREEN_FIGHT && screen!=TEKKEN3_SCREEN_LOADING && screen!=TEKKEN3_SCREEN_SELECTOR && screen!=1){continuing=0;was_human[0]=was_human[1]=0;}
    if(screen==TEKKEN3_SCREEN_FIGHT && !fight_set_up)costume_fight_seen=1;
    costume_new_fight();
    if(screen==TEKKEN3_SCREEN_FIGHT)
        for(unsigned p=0;p<2;p++) {
            uint16_t human=psx_mod_read_half(TEKKEN3_HUMAN+p*2);
            if(was_human[p] && !human)continuing=1;
            was_human[p]=human;
        }
    if(screen==TEKKEN3_SCREEN_LOADING)fight_set_up=0;
    if(screen==TEKKEN3_SCREEN_LOADING && !loading_seen) {
        if(!continuing)drawn_id[0]=drawn_id[1]=-1;
        continuing=0;
    }
    loading_seen=screen==TEKKEN3_SCREEN_LOADING;
    if(screen==OPTIONS){options_row();costume_options_row();}
    if(screen==TEKKEN3_SCREEN_MENU) {
        for(unsigned p=0;p<2;p++){want[p]=0;mokujin_ttt[p]=0;mokujin_dr[p]=0;tekken3_native_moves_set(p,0,NULL,0,NULL);chosen_id[p]=-1;}
        forget_picks();memset(cpu_guest,0,sizeof cpu_guest);
        close_cards();
        return;
    }
    /* The Embu (state 6) after the attract's demo fight grafts its cast's
     * guests on its own models: a native the demo put on its TTT1 moves
     * stayed that player's identity there, its name and files in place of
     * the cast guest's (B75). */
    if(screen==TEKKEN3_SCREEN_EMBU)
        for(unsigned p=0;p<2;p++){tekken3_native_moves_set(p,0,NULL,0,NULL);chosen_id[p]=-1;}
    if(screen!=TEKKEN3_SCREEN_LOADING)return;
    for(unsigned p=0;p<2;p++)choose(p,psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2));
}

/* The MOVESET card, drawn by the game's GPU over the top of the portrait
 * of the player who chooses: a dark band, MOVESET small, then TEKKEN 3,
 * TEKKEN TAG / TOURNAMENT or TEKKEN 5 DR in the selector's own title font (the letters of
 * PRACTICE!), between two arrows that sway, all in the colour of that
 * player's cursor frame.
 *
 * The title font: page (832,0) 4 bpp, palette (336,505), cells of 14 x 24
 * from u 172, six to a row: 1..9, A..Z, !. The game draws it every 13 px.
 * Its letters run from (248,168,0) down to darker oranges with a dark
 * outline: a sprite's colour multiplies them (128 = as is), which tints the
 * letters and keeps the outline. The cursor frames' palettes (row 498):
 * player 1 red (512,498) from (248,136,96) to (232,0,0), player 2 yellow
 * (528,498) from (248,232,96) to (232,144,0), the CPU chosen in Practice
 * green (656,498) from (144,232,120) to (48,152,16). */
enum { FONT_PAGE=832/64, FONT_CLUT=(505<<6)|(336/16), FONT_U=172, GLYPH_W=14, GLYPH_H=24,
       ADVANCE=13, CARD_TOP=24, VS_CARD_TOP=392, TEAM_CARD_TOP=345, CARD_H=56, CARD_W=136, OUTLINE=0x101010, PACKET_WORDS=255 };
/* The middle of each portrait (33..159, 209..335). In native 16:9 the
 * Arcade grid's own packets get a wide layout that takes the portraits to
 * the edges by the reveal (half the growth) per side; ours are only
 * centred, so they move by that much themselves. */
static int portrait_x(unsigned p) {
    /* VS BATTLE SELECT keeps its 4:3 layout in 16:9, centred like ours. */
    if(vs_grid_open())return p?283:86;             /* under the small portraits */
    /* Team Battle: over the player's team panel (13..155, 213..355), which
     * the 16:9 layout takes to the edges like the Arcade grid's portraits. */
    if(team_grid_open()) {
        int reveal=ws_native_wide_active()?ws_nw_extra()/2:0;
        return p?284+reveal:84-reveal;
    }
    int reveal=ws_native_wide_active()?ws_nw_extra()/2:0;
    return p?272+reveal:96-reveal;
}
typedef struct { uint32_t tint,arrow; } Colours;   /* 0xBBGGRR */
static const Colours colours[3]={
    {0x00317c,0x3040f0},                           /* player 1: (240,64,48) */
    {0x009880,0x38c8f8},                           /* player 2: (248,200,56) */
    {0x009236,0x48c068}};                          /* the CPU: (104,192,72) */
static int glyph(char c) {
    if(c>='1' && c<='9')return c-'1';
    if(c>='A' && c<='Z')return 9+c-'A';
    return c=='!'?35:-1;
}
static uint32_t xy(int x,int y){return ((uint32_t)(y&0xffff)<<16)|(uint32_t)(x&0xffff);}
/* u is 8 bits: the last column's right edge (256) stops at 255. */
static uint32_t uv(int i,int du,int dv) {
    int u=FONT_U+i%6*GLYPH_W+du;
    return (uint32_t)(u>255?255:u)|(uint32_t)(i/6*GLYPH_H+dv)<<8;
}

/* A card's primitives, in as many linked packets as they need (a packet
 * holds 255 words at most). Each primitive asks room() for its words. */
typedef struct { uint32_t head,at,end;unsigned words; } Packet;
static void begin(Packet *k,uint32_t base,uint32_t bytes){k->head=base;k->at=base+4;k->end=base+bytes;k->words=0;}
static void room(Packet *k,unsigned n) {
    if(k->words+n<=PACKET_WORDS || k->at+4+n*4>k->end)return;
    psx_mod_write_word(k->head,(uint32_t)k->words<<24|(k->at&0xffffff));
    k->head=k->at;k->at+=4;k->words=0;
}
static void put(Packet *k,uint32_t word){if(k->at<k->end){psx_mod_write_word(k->at,word);k->at+=4;k->words++;}}
static uint32_t finish(Packet *k,uint32_t base,uint32_t link) {
    psx_mod_write_word(k->head,(uint32_t)k->words<<24|link);
    return base&0xffffff;
}
/* A line of the font centred on cx, scaled by num/den, tinted, in the
 * title's orange palette or (WHITE_CLUT) the white one of the VS names. */
enum { WHITE_CLUT=(505<<6)|(352/16) };
static void text_in(Packet *k,const char *s,int cx,int y,int num,int den,uint32_t tint,uint32_t clut) {
    int n=(int)strlen(s),advance=ADVANCE*num/den,w=GLYPH_W*num/den,h=GLYPH_H*num/den;
    int x=cx-(n*advance+(w-advance))/2;
    for(;*s;s++,x+=advance) {
        int i=glyph(*s);
        if(i<0)continue;
        room(k,9);
        put(k,0x2c000000|tint);                    /* textured quad, tinted */
        put(k,xy(x,y));put(k,uv(i,0,0)|clut<<16);
        put(k,xy(x+w,y));put(k,uv(i,GLYPH_W,0)|(uint32_t)FONT_PAGE<<16);
        put(k,xy(x,y+h));put(k,uv(i,0,GLYPH_H));
        put(k,xy(x+w,y+h));put(k,uv(i,GLYPH_W,GLYPH_H));
    }
}
static void text(Packet *k,const char *s,int cx,int y,int num,int den,uint32_t tint) {
    text_in(k,s,cx,y,num,den,tint,FONT_CLUT);
}
static void triangle(Packet *k,uint32_t colour,int x0,int y0,int x1,int y1,int x2,int y2) {
    room(k,4);put(k,0x20000000|colour);put(k,xy(x0,y0));put(k,xy(x1,y1));put(k,xy(x2,y2));
}
/* An arrow, its tip at x pointing left (dir>0) or right (dir<0), outlined. */
static void arrow(Packet *k,int x,int y,int dir,uint32_t colour) {
    triangle(k,OUTLINE,x-2*dir,y,x+10*dir,y-9,x+10*dir,y+9);
    triangle(k,colour,x,y,x+8*dir,y-6,x+8*dir,y+6);
}
static void card_packet(Packet *k,unsigned p,int choice,unsigned frame) {
    const char *source=moves_name(cursor_character(p),choice);
    const Colours *c=&colours[!grid10_open() && state(p)==CHOOSING_CPU?2:p];
    /* VS: under the small portrait (y 325..385). */
    int cx=portrait_x(p),top=vs_grid_open()?VS_CARD_TOP:team_grid_open()?TEAM_CARD_TOP:CARD_TOP;
    room(k,4);
    put(k,0xe1000600|FONT_PAGE);                   /* semi-transparency B/2 + F/2 */
    put(k,0x62000000);put(k,xy(cx-CARD_W/2,top));put(k,xy(CARD_W,CARD_H));
    int t=(int)(frame%60),sway=(t<30?t:60-t)/8;    /* out and back once a second */
    arrow(k,cx-CARD_W/2+4-sway,top+36,1,c->arrow);
    arrow(k,cx+CARD_W/2-4+sway,top+36,-1,c->arrow);
    text(k,"MOVESET",cx,top+4,1,2,c->tint);
    if(!strcmp(source,"ttt1")){text(k,"TEKKEN TAG",cx,top+18,3,4,c->tint);text(k,"TOURNAMENT",cx,top+36,3,4,c->tint);}
    else if(!strcmp(source,"dr"))text(k,"TEKKEN 5 DR",cx,top+27,3,4,c->tint);   /* its chosen name: one line */
    else if(!strcmp(source,"T3"))text(k,"TEKKEN 3",cx,top+27,3,4,c->tint);
    else {
        char label[24];snprintf(label,sizeof label,"%s",source);
        for(char *s=label;*s;s++)if(*s>='a' && *s<='z')*s=(char)(*s-'a'+'A');
        text(k,label,cx,top+27,3,4,c->tint);
    }
}

/* The CHARACTER SELECT card: the page on screen, TEKKEN 3 or TEKKEN TAG
 * TOURNAMENT, between the triggers that switch it, L2 and R2, drawn like
 * the COMMAND LIST's buttons (dark, a light grey rim, white label). Centred:
 * at the top of the Arcade grid (under the MOVESET cards while one is open
 * over a portrait), at the bottom of VS BATTLE SELECT and the other grids of
 * its kind (Team Battle, Tekken Ball), where the MOVESET cards take that
 * room: none while one is open. Shown while a player still browses the
 * grid; gone once all have chosen, and for the player whose MOVESET card is
 * open. */
enum { PAGE_W=224, PAGE_H=38, PAGE_TOP=22, PAGE_UNDER_CARDS=CARD_TOP+CARD_H+4, PAGE_GRID_TOP=428, CENTRE_X=184,
       RIM=0xc8c8c8, BUTTON=0x202020, TRIGGER_W=22, TRIGGER_H=20 };
static void flat(Packet *k,uint32_t colour,int x,int y,int w,int h) {
    room(k,3);put(k,0x60000000|colour);put(k,xy(x,y));put(k,xy(w,h));
}
/* A trigger as on the pad: an arch on straight sides, flat at the base,
 * its name low on it. Rows of the arch, then the sides in one piece. */
static void arch(Packet *k,uint32_t colour,int cx,int y,int r,int h) {
    for(int j=0;j<r;j++) {
        int d=r-j,half=0;
        while((half+1)*(half+1)<=r*r-d*d)half++;
        if(half)flat(k,colour,cx-half,y+j,2*half,1);
    }
    flat(k,colour,cx-r,y+r,2*r,h-r);
}
static void trigger(Packet *k,int x,int y,const char *label) {
    int cx=x+TRIGGER_W/2,r=TRIGGER_W/2;
    arch(k,RIM,cx,y,r,TRIGGER_H);
    arch(k,BUTTON,cx,y+1,r-1,TRIGGER_H-2);
    text_in(k,label,cx,y+TRIGGER_H-13,1,2,0x808080,WHITE_CLUT);
}
/* A player still browsing the grid. On the Arcade grid, only once its
 * portrait shows (0x80118660, 22 before): the TEKKEN 3 logo that comes
 * first is a loading screen, and a card drawn over it held it there. */
static int browsing(unsigned p) {
    if(card[p])return 0;
    /* Team Battle: the team size in state 1, then the members in state 2;
     * R2 / L2 switch the page in both. */
    if(tekken3_screen()==TEKKEN3_SCREEN_VS_GRID) {
        unsigned state=psx_mod_read_word(VS_BLOCKS+p*VS_STRIDE);
        return tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE?state==TEAM_SIZE || state==TEAM_MEMBERS:state==VS_CHOOSING;
    }
    return arcade_grid() && cursor_character(p)!=ABSENT && !confirmed(p) &&
           psx_mod_read_word(TEKKEN3_SELECTOR_BLOCKS+0x14+p*TEKKEN3_SELECTOR_BLOCK_SIZE)!=ABSENT;
}
static int page_state(void) {
    int page=tekken3_ttt1_selector_page();
    if(tekken3_screen()==TEKKEN3_SCREEN_VS_GRID && (card[0] || card[1]))return -1;
    return page>=0 && (browsing(0) || browsing(1))?page:-1;
}
static void page_packet(Packet *k,int page) {
    int grid=tekken3_screen()==TEKKEN3_SCREEN_VS_GRID,cards=card_state(0)>=0 || card_state(1)>=0;
    /* VS: a player who has chosen sets the handicap on a LIFE bar at the
     * bottom; the card goes up to the title while the other one browses. */
    int handicap=vs_grid_open() && tekken3_mode()==TEKKEN3_MODE_VS && (psx_mod_read_word(VS_BLOCKS)!=VS_CHOOSING ||
                                    psx_mod_read_word(VS_BLOCKS+VS_STRIDE)!=VS_CHOOSING);
    /* Team Battle: while a player sets the team size, its panel takes the
     * bottom: the card goes up to the title too. */
    if(grid && tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE &&
       (psx_mod_read_word(VS_BLOCKS)==TEAM_SIZE || psx_mod_read_word(VS_BLOCKS+VS_STRIDE)==TEAM_SIZE))handicap=1;
    int top=grid && !handicap?PAGE_GRID_TOP:grid || !cards?PAGE_TOP:PAGE_UNDER_CARDS,left=CENTRE_X-PAGE_W/2;
    room(k,4);
    put(k,0xe1000600|FONT_PAGE);                   /* semi-transparency B/2 + F/2 */
    put(k,0x62000000);put(k,xy(left,top));put(k,xy(PAGE_W,PAGE_H));
    text_in(k,"CHARACTER SELECT",CENTRE_X,top+3,1,2,0x808080,WHITE_CLUT);
    static const char *const titles[]={"TEKKEN 3","TEKKEN TAG TOURNAMENT","DARK RESURRECTION"};
    text(k,titles[page<3?page:0],CENTRE_X,top+19,3,5,0x808080);
    trigger(k,left+6,top+PAGE_H-TRIGGER_H-2,"L2");
    trigger(k,left+PAGE_W-6-TRIGGER_W,top+PAGE_H-TRIGGER_H-2,"R2");
}

/* The STAGE SELECT band (F18, src/tekken3_stage_select.c), only while the
 * stage can be changed: a dark band as wide as the CHARACTER SELECT card,
 * STAGE SELECT on top (design choice, 2026-10-27: what the band is for), the
 * label (GAME, or the game) small and white, the value under it. VS BATTLE
 * SELECT: under the names, over the whole score (its digits and DRAW, y 335
 * to 380), three times darker, as TTT's PS2 SCENE line takes the middle. The
 * Practice grid: under the clock, over the bottom of the portraits (the gap
 * between them is 48 px wide), down to the name plates (y 287). The arrows
 * sway in the colour of the player who changes it; in VS both do, player 1's
 * red on the left, player 2's yellow on the right (B127). */
enum { STAGE_VS_TOP=299, STAGE_VS_H=82, STAGE_PRACTICE_TOP=240, STAGE_PRACTICE_H=46, STAGE_BAND_W=PAGE_W };
static void stage_packet(Packet *k,int kind,const char *label,const char *name,int arrows,unsigned frame) {
    int t=(int)(frame%60),sway=(t<30?t:60-t)/8,vs=kind==1,top=vs?STAGE_VS_TOP:STAGE_PRACTICE_TOP;
    int h=vs?STAGE_VS_H:STAGE_PRACTICE_H,gap=(h-12-12-14)/4,value=top+3*gap+24;
    int left=CENTRE_X-STAGE_BAND_W/2,half=STAGE_BAND_W/2-6,y=value+7;
    room(k,10);
    put(k,0xe1000600|FONT_PAGE);                   /* semi-transparency B/2 + F/2 */
    for(int layer=0;layer<1+2*vs;layer++){put(k,0x62000000);put(k,xy(left,top));put(k,xy(STAGE_BAND_W,h));}
    text(k,"STAGE SELECT",CENTRE_X,top+gap,1,2,0x808080);
    text_in(k,label,CENTRE_X,top+2*gap+12,1,2,0x808080,WHITE_CLUT);
    text(k,name,CENTRE_X,value,3,5,0x808080);
    if(arrows<0 || arrows>3)return;
    arrow(k,CENTRE_X-half-sway,y,1,colours[arrows==3?0:arrows].arrow);
    arrow(k,CENTRE_X+half+sway,y,-1,colours[arrows==3?1:arrows].arrow);
}

/* 8007E0B8 hands the GPU the display list (a0) of a frame. With a card
 * open, the cards are linked after its last packet: drawn over the rest,
 * in the drawing area the list leaves. The selector keeps packets from one
 * frame to the next, in lists that take turns, so that link can outlive
 * the card: it is cut in the lists of the next frames once no card is open.
 * Two buffers, one per list in flight. */
extern void __real_func_8007E0B8(CPUState *cpu);
enum { CARD_BYTES=1024*4, BUFFER_BYTES=4*CARD_BYTES };
static uint32_t buffers[2];
static int ours(uint32_t at) {
    return buffers[0] && ((at>=buffers[0] && at<buffers[0]+BUFFER_BYTES) ||
                          (at>=buffers[1] && at<buffers[1]+BUFFER_BYTES));
}
/* The packet whose link ends the game's part of the list. */
static uint32_t list_tail(uint32_t at) {
    uint32_t tail=0;
    for(unsigned n=0;n<16384 && !ours(at);n++) {
        tail=at;
        uint32_t next=psx_mod_read_word(at)&0xffffff;
        if(next==0xffffff)break;
        at=next|0x80000000;
    }
    return tail;
}
void __wrap_func_8007E0B8(CPUState *cpu) {
    static unsigned flip,frame,linked;
    int state[2]={card_state(0),card_state(1)},page=page_state(),options=tekken3_game_options_scrolls();
    const char *stage_label=NULL,*stage_name=NULL;
    int stage_arrows=-1,stage=tekken3_stage_select_line(&stage_label,&stage_name,&stage_arrows);
    int open=state[0]>=0 || state[1]>=0 || page>=0 || options || stage;
    if((cpu->pc==0 || cpu->pc==0x8007e0b8) && (open || linked)) {
        if(!buffers[0])
            for(unsigned b=0;b<2;b++)buffers[b]=psx_mod_alloc_gpu_dma_memory(BUFFER_BYTES,16);
        uint32_t tail=buffers[0] && buffers[1]?list_tail(cpu->gpr[4]|0x80000000):0;
        if(tail) {
            uint32_t link=0xffffff,base=buffers[flip^=1];
            if(options)                                /* GAME OPTION's arrows */
                link=tekken3_game_options_arrows(base+2*CARD_BYTES,CARD_BYTES,link,frame);
            if(stage) {                                /* the STAGE line */
                uint32_t pkt=base+3*CARD_BYTES;
                Packet k;begin(&k,pkt,CARD_BYTES);
                stage_packet(&k,stage,stage_label,stage_name,stage_arrows,frame);
                link=finish(&k,pkt,link);
            }
            if(page>=0) {                              /* drawn last */
                uint32_t pkt=base+2*CARD_BYTES;
                Packet k;begin(&k,pkt,CARD_BYTES);
                page_packet(&k,page);
                link=finish(&k,pkt,link);
            }
            for(int p=1;open && p>=0;p--) {            /* built last to first */
                if(state[p]<0)continue;
                uint32_t pkt=base+(uint32_t)p*CARD_BYTES;
                Packet k;begin(&k,pkt,CARD_BYTES);
                card_packet(&k,(unsigned)p,state[p],frame);
                link=finish(&k,pkt,link);
            }
            psx_mod_write_word(tail,(psx_mod_read_word(tail)&0xff000000)|link);
            linked=open?8:linked-1;frame++;
        }
    }
    __real_func_8007E0B8(cpu);
}
