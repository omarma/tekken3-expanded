/* SLUS-00402's opt-in extra roster entry. 21 remains the Force enemies,
 * 22 remains the empty-selection sentinel; Jun owns character ID 23 and
 * model ID 52. Private guest tables extend the stock tables without moving
 * their neighbours. Original disc data is never changed. */
#include "tekken3_dr_engine.h"
#include "tekken3_game.h"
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
#include "tekken3_ttt1_mod.h"
#include "tekken3_dr_content.h"
#include "tekken3_native_moves.h"
#include "tekken3_ttt1_records.h"
#include "tekken3_arcade_stages.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_cine.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <time.h>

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
    /* A DR character's: "locked" in the catalogue (its cell shown darkened, never chosen nor drawn),
     * and what <Radical>-DR-engine.txt gives (dr_engine_load). */
    int locked,hidden_boss,mokujin;            /* mokujin: MOKUJIN_DRAWN, _NEVER or _SHARES */
    uint32_t tint;                /* loading screen colour, RGB; 0: the table's */
    char force[4][32],mokujin_with[32];
} Tekken3Guest;
enum { MOKUJIN_DRAWN, MOKUJIN_NEVER, MOKUJIN_SHARES };
static Tekken3Guest guests[2];
/* Two families of extra characters, each with its catalogue in the asset
 * root and its file suffixes: the TTT1 guests (guests.txt,
 * tools/ttt1_stage_roster.py; <Name>-T3-* for the interface, <Name>-TTT1-*
 * for the data) and the Dark Resurrection characters (dr-characters.txt,
 * tools/dr_catalog.py; <Radical>-DR-* for both). A catalogue line: the key,
 * then the TTT1 moveset key, the Tekken 3 fighter whose arena it takes, the
 * grip of its two hands ('-' or absent when unknown) and, for a DR
 * character, the radical of its files (the key with a capital otherwise:
 * "kunimitsu" -> Kunimitsu). The guests' catalogue is read only when no
 * guest is forced at launch. */
enum { TTT1_FAMILY, DR_FAMILY, FAMILIES };
static const struct { const char *ui,*data,*catalog; } families[FAMILIES]={
    {"-T3","-TTT1","guests.txt"},{"-DR","-DR","dr-characters.txt"}};
enum { CATALOG_MAX=32, NO_MOVESET=32, JUN_MOVESET=28, NO_ARENA=0xff };
typedef struct { char key[32],radical[32]; unsigned moveset,arena; char hands[2]; int locked; } CatalogLine;
static CatalogLine catalog[FAMILIES][CATALOG_MAX];
static unsigned catalog_count[FAMILIES];
/* The Tag page holds 18 cells: 8 x 2, then a ninth column of two (see
 * tag_place), so 18 guests: IDs 23..40. The DR characters have IDs of their
 * own from 41, whatever the number of guests (a design choice):
 * 23 at most, so that an ID stays under 64 (ID * 4 + costume in a byte, the
 * 64-entry tables below). One roster holds both, the guests at 0..17 and
 * the DR characters from GUEST_MAX: roster entry k. */
enum { GUEST_MAX=18, GUEST_ID=23, DR_MAX=23, DR_ID=GUEST_ID+GUEST_MAX, ROSTER_MAX=GUEST_MAX+DR_MAX };
static Tekken3Guest roster[ROSTER_MAX];
static unsigned roster_count,dr_count;
/* Roster entry k's character ID, and whether it holds a character. */
static unsigned entry_id(unsigned k){return k<GUEST_MAX?GUEST_ID+k:DR_ID+k-GUEST_MAX;}
static int entry_used(unsigned k){return k<GUEST_MAX?k<roster_count:k-GUEST_MAX<dr_count;}
/* A character that can be chosen and drawn: not a locked DR character. */
static int entry_playable(unsigned k){return entry_used(k) && !roster[k].locked;}
static int load_ui(Tekken3Guest *g);
int tekken3_guest_character(unsigned id);
static void write_grid_page(void);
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
static unsigned tag_cols(void){return roster_count>TAG_BASE?TAG_BASE_COLS+1:TAG_BASE_COLS;}
static void tag_place(unsigned k,unsigned *col,unsigned *row) {
    if(k<TAG_BASE){*col=k%TAG_BASE_COLS;*row=k/TAG_BASE_COLS;}
    else {*col=TAG_BASE_COLS;*row=k-TAG_BASE;}
}
/* The guest drawn at (col, row) on the Tag page, else -1. */
static int tag_guest_at(unsigned col,unsigned row) {
    for(unsigned k=0;k<roster_count;k++) {
        unsigned c,r;tag_place(k,&c,&r);
        if(c==col && r==row)return (int)k;
    }
    return -1;
}
/* Cells in row `row` of the Tag page: they fill it from column 0. */
static unsigned tag_width(unsigned row) {
    unsigned n=0;
    while(n<tag_cols() && tag_guest_at(n,row)>=0)n++;
    return n;
}
static unsigned team_order[STOCK_GRID_CELLS];
/* Any guest built by tools/ttt1_import.py: its files are named after it
 * ("kunimitsu" -> Kunimitsu-T3-ui.jui, Kunimitsu-TTT1-*), and the name bitmap
 * width comes from its file. Selector text: <Name>-T3-label.txt written by the
 * importer ("P.JACK", "ARMOR KING"), else the upper-case name;
 * TEKKEN3_GUEST_LABEL overrides both. */
/* A DR character the same way, from its radical: <Radical>-DR-ui.jui,
 * <Radical>-DR-combat.jmv. */
static const CatalogLine *catalog_line(unsigned family,const char *key) {
    for(unsigned i=0;i<catalog_count[family];i++)if(!strcmp(catalog[family][i].key,key))return &catalog[family][i];
    return NULL;
}
static int describe_in(Tekken3Guest *g,const char *e,unsigned family) {
    size_t n=strlen(e);
    if(!n || n>=sizeof g->key){fprintf(stderr,"TTT1 characters: guest name %s too long\n",e);return 0;}
    memcpy(g->key,e,n+1);
    for(size_t i=0;i<n;i++){
        char c=e[i];
        char lower=(char)(c>='A' && c<='Z'?c-'A'+'a':c);
        g->prefix[i]=i?lower:(char)(lower>='a' && lower<='z'?lower-'a'+'A':lower);
        g->label[i]=(char)(c>='a' && c<='z'?c-'a'+'A':c);
    }
    g->prefix[n]=g->label[n]=0;
    const CatalogLine *line=catalog_line(family,e);
    if(line && line->radical[0])strcpy(g->prefix,line->radical);
    size_t radical=strlen(g->prefix);
    memcpy(g->data_prefix,g->prefix,radical+1);
    strcat(g->prefix,families[family].ui);strcat(g->data_prefix,families[family].data);
    const char *root=tekken3_ttt1_asset_root(),*l=getenv("TEKKEN3_GUEST_LABEL");
    char path[4096];
    if(root && snprintf(path,sizeof path,"%s/%s-label.txt",root,g->prefix)<(int)sizeof path) {
        FILE *f=fopen(path,"rb");
        if(f){char text[sizeof g->label];size_t k=fread(text,1,sizeof text-1,f);fclose(f);
            while(k && (text[k-1]=='\n' || text[k-1]=='\r'))k--;
            if(k){memcpy(g->label,text,k);g->label[k]=0;}}
    }
    if(l && *l){strncpy(g->label,l,sizeof g->label-1);g->label[sizeof g->label-1]=0;}
    /* The label in ordinary case for the console: "Michelle", "P.Jack". */
    size_t i=0;
    for(;g->label[i] && i<sizeof g->name-1;i++) {
        char c=g->label[i],before=i?g->label[i-1]:0;
        int letter_before=(before>='A' && before<='Z') || (before>='a' && before<='z');
        if(c>='A' && c<='Z' && letter_before)c=(char)(c-'A'+'a');
        else if(c>='a' && c<='z' && !letter_before)c=(char)(c-'a'+'A');
        g->name[i]=c;
    }
    g->name[i]=0;
    g->name_halfwords=0;
    /* TTT1 costumes (tools/ttt1_import.py): -arcade-P1 on punch, -P2 on
     * kick, -P3 on Start for the guests that have a third one. */
    if(root && snprintf(path,sizeof path,"%s/%s-arcade-P3.3dm",root,g->data_prefix)<(int)sizeof path) {
        FILE *f=fopen(path,"rb");
        if(f){g->third_costume=1;fclose(f);}
    }
    g->donor_count=0;g->on_button=0;
    if(root && snprintf(path,sizeof path,"%s/%s-donors.txt",root,g->data_prefix)<(int)sizeof path) {
        FILE *f=fopen(path,"rb");char line[64];
        while(f && g->donor_count<DONOR_MAX && fgets(line,sizeof line,f)) {
            char donor[32];unsigned key;
            if(!strncmp(line,"switch button",13)){g->on_button=1;continue;}
            if(sscanf(line,"%31s %u",donor,&key)!=2 || key>=NO_MOVESET)continue;
            char *prefix=g->donor_prefix[g->donor_count];
            if(snprintf(prefix,sizeof *g->donor_prefix,"%.*s@%s%s",(int)radical,g->prefix,donor,families[family].data)>=(int)sizeof *g->donor_prefix)continue;
            char combat[4096];FILE *c;
            if(snprintf(combat,sizeof combat,"%s/%s-combat.jmv",root,prefix)>=(int)sizeof combat || !(c=fopen(combat,"rb")))continue;
            fclose(c);g->donor_moveset[g->donor_count++]=key;
        }
        if(f)fclose(f);
    }
    /* The catalogue tells the moveset key; Jun's is 28 when launched alone. */
    g->moveset=!strcmp(e,"jun")?JUN_MOVESET:NO_MOVESET;
    g->arena_owner=NO_ARENA;
    if(line){g->moveset=line->moveset;g->arena_owner=line->arena;memcpy(g->hands,line->hands,2);}
    return 1;
}
static int describe(Tekken3Guest *g,const char *e){return describe_in(g,e,TTT1_FAMILY);}
/* A family's catalogue: see above. The DR characters' only while Tekken 5 DR
 * Content is on (src/tekken3_dr_content.c). */
static void read_catalog_of(unsigned family) {
    static int read[FAMILIES];
    if(read[family])return;read[family]=1;
    if(family==DR_FAMILY && !tekken3_dr_content_enabled())return;
    const char *e=getenv("TEKKEN3_GUEST"),*root=tekken3_ttt1_asset_root();
    char path[4096];
    if((family==TTT1_FAMILY && e && *e) || !root ||
       snprintf(path,sizeof path,"%s/%s",root,families[family].catalog)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");if(!f)return;
    char text[128];
    unsigned *count=&catalog_count[family];
    while(*count<CATALOG_MAX && fgets(text,sizeof text,f)) {
        CatalogLine *c=&catalog[family][*count];
        memset(c,0,sizeof *c);
        size_t n=strcspn(text," \t\r\n");
        if(!n || n>=sizeof c->key)continue;
        memcpy(c->key,text,n);
        /* Second column: TTT1 moveset key, '-' or absent when unknown.
         * Third: the Tekken 3 fighter whose arena the guest takes. */
        char *p=text+n,*end=NULL;
        p+=strspn(p," \t");
        unsigned long key=strtoul(p,&end,10);
        c->moveset=end!=p && key<32?(unsigned)key:NO_MOVESET;
        p+=strcspn(p," \t\r\n");p+=strspn(p," \t");
        unsigned long owner=strtoul(p,&end,10);
        c->arena=end!=p && owner<TEKKEN3_T3_FIGHTERS?(unsigned)owner:NO_ARENA;
        /* Fourth: the grip of its two hands, e.g. FD (see Tekken3Guest). */
        p+=strcspn(p," \t\r\n");p+=strspn(p," \t");
        for(unsigned h=0;h<2;h++)c->hands[h]=(p[h]=='F'||p[h]=='O'||p[h]=='D')?p[h]:0;
        /* Fifth: the radical of the files. */
        p+=strcspn(p," \t\r\n");p+=strspn(p," \t");
        size_t r=strcspn(p," \t\r\n");
        if(r<sizeof c->radical)memcpy(c->radical,p,r);
        /* Sixth, a DR character's: "locked", not released (tools/dr_catalog.py). */
        p+=r;p+=strspn(p," \t");
        c->locked=!strncmp(p,"locked",6);
        (*count)++;
    }
    fclose(f);
    if(*count)fprintf(stderr,family==DR_FAMILY?"DR characters: %u in %s\n":"TTT1 characters: %u guests in %s\n",*count,path);
}
static void read_catalog(void){read_catalog_of(TTT1_FAMILY);}
int tekken3_guest_catalog_mode(void){read_catalog();return catalog_count[TTT1_FAMILY]>0;}
static int roster_index(const char *key) {
    for(unsigned i=0;i<ROSTER_MAX;i++)if(entry_used(i) && !strcmp(roster[i].key,key))return (int)i;
    return -1;
}
static void add_guest(const char *key) {
    if(roster_index(key)>=0)return;
    if(roster_count>=GUEST_MAX){fprintf(stderr,"TTT1 characters: %s left out, the Tag page holds %u guests\n",key,(unsigned)GUEST_MAX);return;}
    Tekken3Guest *g=&roster[roster_count];
    memset(g,0,sizeof *g);
    if(!describe(g,key) || !load_ui(g)){
        fprintf(stderr,"TTT1 characters: %s left out, its interface files failed validation\n",key);
        free(g->ui);memset(g,0,sizeof *g);return;
    }
    g->catalog_index=roster_count++;
}
static void select_guest(void);
/* F36: the costumes guest character `id` has files for, bit c for -arcade-P<c + 1>.3dm (the CPU
 * COSTUME row of GAME OPTION draws among them, tekken3_native_moves.c); 0 for another fighter. */
unsigned tekken3_guest_costume_files(unsigned id) {
    static unsigned char known[GUEST_MAX];
    select_guest();
    const char *root=tekken3_ttt1_asset_root();
    if(id<23 || id-23>=roster_count || !root)return 0;
    unsigned k=id-23;
    if(!known[k]) {
        known[k]=0x80;
        for(unsigned c=0;c<3;c++) {
            char path[4096];FILE *f;
            if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.3dm",root,roster[k].data_prefix,c+1)<(int)sizeof path &&
               (f=fopen(path,"rb"))){fclose(f);known[k]|=(unsigned char)(1u<<c);}
        }
    }
    return known[k]&7u;
}
int tekken3_guest_costumes_any(void) {
    select_guest();
    for(unsigned k=0;k<roster_count;k++){unsigned m=tekken3_guest_costume_files(23+k);if(m&(m-1))return 1;}
    return 0;
}
/* A locked DR character's images, darkened: the five palettes of its
 * interface pack at a third of their light, transparent kept transparent. */
static void ui_darken(Tekken3Guest *g) {
    for(unsigned i=0;i<5;i++) {
        unsigned char *p=g->ui+g->ui_offsets[i]+20;
        for(unsigned c=0;c<256;c++) {
            uint16_t v=(uint16_t)(p[c*2]|p[c*2+1]<<8),r=v&31,gr=v>>5&31,b=v>>10&31,d;
            if(!v)continue;
            d=(uint16_t)((v&0x8000)|r/3|(gr/3)<<5|(b/3)<<10);
            if(!(d&0x7fff))d=0x8000;                 /* black, not transparent */
            p[c*2]=(unsigned char)d;p[c*2+1]=(unsigned char)(d>>8);
        }
    }
}
/* The beams of the DR characters' lasers (beam types from DR_BEAM_FIRST), from their
 * <Radical>-DR-engine.txt (src/tekken3_ttt1_combat.c tekken3_dr_beam). */
static Tekken3DrBeam dr_beam_table[TEKKEN3_DR_BEAMS];
const Tekken3DrBeam *tekken3_dr_beam(unsigned type) {
    select_guest();
    if(type<TEKKEN3_DR_BEAM_FIRST || type-TEKKEN3_DR_BEAM_FIRST>=TEKKEN3_DR_BEAMS)return NULL;
    const Tekken3DrBeam *b=&dr_beam_table[type-TEKKEN3_DR_BEAM_FIRST];
    return b->n?b:NULL;
}
/* "beam <type> <shown> <start> <sound> <n> <n lengths> <n elevations>" (tools/dr_setup.py engine). */
static void dr_beam_line(const char *name,char *p) {
    char *end;
    unsigned long v[5];
    for(unsigned i=0;i<5;i++){v[i]=strtoul(p,&end,10);if(end==p)return;p=end;}
    unsigned type=(unsigned)v[0],n=(unsigned)v[4];
    if(type<TEKKEN3_DR_BEAM_FIRST || type-TEKKEN3_DR_BEAM_FIRST>=TEKKEN3_DR_BEAMS || !n || n>4096)return;
    Tekken3DrBeam *b=&dr_beam_table[type-TEKKEN3_DR_BEAM_FIRST];
    uint16_t *len=malloc(n*sizeof *len);int16_t *elev=malloc(n*sizeof *elev);
    if(!len || !elev){free(len);free(elev);return;}
    for(unsigned i=0;i<n;i++){len[i]=(uint16_t)strtoul(p,&end,10);if(end==p)goto bad;p=end;}
    for(unsigned i=0;i<n;i++){elev[i]=(int16_t)strtol(p,&end,10);if(end==p)goto bad;p=end;}
    free((void*)b->len);free((void*)b->elev);
    *b=(Tekken3DrBeam){len,elev,n,(int)v[1],(int)v[2],(int)v[3],b->dodge};
    return;
bad:
    fprintf(stderr,"DR characters: %s, beam %u: %u values expected\n",name,type,n);
    free(len);free(elev);
}
/* What the game reads of a DR character beside its pack, <Radical>-DR-engine.txt (tools/dr_setup.py
 * engine): its loading screen's tint, its Tekken Force bosses, whether it may be the hidden boss of
 * stage 9, its place in Mokujin's DR draw, its lasers' beams and those the CPU side-steps ("dodge <type>").
 * Without the file: none of them. */
static void dr_engine_load(Tekken3Guest *g) {
    const char *root=tekken3_ttt1_asset_root();char path[4096];
    if(!root || snprintf(path,sizeof path,"%s/%s-engine.txt",root,g->data_prefix)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");if(!f)return;
    static char line[1<<16];
    while(fgets(line,sizeof line,f)) {
        char *p=line+strcspn(line," \t\r\n"),*word=line;
        size_t n=(size_t)(p-line);
        p+=strspn(p," \t");
        if(n==4 && !strncmp(word,"tint",4))g->tint=(uint32_t)strtoul(p,NULL,16);
        else if(n==5 && !strncmp(word,"force",5))
            for(unsigned s=0;s<4;s++){size_t w=strcspn(p," \t\r\n");
                if(w && w<sizeof g->force[s]){memcpy(g->force[s],p,w);g->force[s][w]=0;}
                p+=w;p+=strspn(p," \t");}
        else if(n==11 && !strncmp(word,"hidden_boss",11))g->hidden_boss=1;
        else if(n==7 && !strncmp(word,"mokujin",7)) {
            if(!strncmp(p,"never",5))g->mokujin=MOKUJIN_NEVER;
            else if(!strncmp(p,"shares",6)) {
                p+=6;p+=strspn(p," \t");size_t w=strcspn(p," \t\r\n");
                if(w && w<sizeof g->mokujin_with){memcpy(g->mokujin_with,p,w);g->mokujin_with[w]=0;g->mokujin=MOKUJIN_SHARES;}
            }
        }
        else if(n==4 && !strncmp(word,"beam",4))dr_beam_line(g->key,p);
        else if(n==5 && !strncmp(word,"dodge",5)) {
            unsigned long t=strtoul(p,NULL,10);
            if(t>=TEKKEN3_DR_BEAM_FIRST && t-TEKKEN3_DR_BEAM_FIRST<TEKKEN3_DR_BEAMS)dr_beam_table[t-TEKKEN3_DR_BEAM_FIRST].dodge=1;
        }
    }
    fclose(f);
}
/* The DR characters, in their catalogue's order: IDs 41, 42... A key must
 * be its own: every table kept by key (records, cinematics, Force routes)
 * would take a guest's or a native's for it. */
static void add_dr_characters(void) {
    read_catalog_of(DR_FAMILY);
    for(unsigned i=0;i<catalog_count[DR_FAMILY];i++) {
        const char *key=catalog[DR_FAMILY][i].key;
        if(roster_index(key)>=0 || tekken3_t3_key_id(key)>=0){fprintf(stderr,"DR characters: %s left out, a guest or a native has that key\n",key);continue;}
        if(dr_count>=DR_MAX){fprintf(stderr,"DR characters: %s left out, %u at most\n",key,(unsigned)DR_MAX);continue;}
        Tekken3Guest *g=&roster[GUEST_MAX+dr_count];
        memset(g,0,sizeof *g);
        if(!describe_in(g,key,DR_FAMILY) || !load_ui(g)){
            fprintf(stderr,"DR characters: %s left out, its interface files failed validation\n",key);
            free(g->ui);memset(g,0,sizeof *g);continue;
        }
        g->locked=catalog[DR_FAMILY][i].locked;
        if(g->locked)ui_darken(g);else dr_engine_load(g);
        g->catalog_index=GUEST_MAX+dr_count++;
    }
}
/* The roster: the catalogue, else the guests forced at launch (TEKKEN3_GUEST,
 * TEKKEN3_GUEST_P2), else Jun. Player 1 starts as TEKKEN3_GUEST or the first
 * guest, player 2 as TEKKEN3_GUEST_P2 or player 1's guest; both then follow
 * the guest cell under their cursor. */
static int set_identity(unsigned player,unsigned index) {
    if(index>=ROSTER_MAX || !entry_used(index))return 0;
    unsigned generation=guests[player].generation,moves_generation=guests[player].moves_generation;
    guests[player]=roster[index];
    guests[player].generation=generation+1;
    guests[player].moves_generation=moves_generation+1;
    return 1;
}
static void select_guest(void) {
    static int done;
    if(done)return;done=1;
    const char *e=getenv("TEKKEN3_GUEST"),*e2=getenv("TEKKEN3_GUEST_P2");
    if(tekken3_guest_catalog_mode())for(unsigned i=0;i<catalog_count[TTT1_FAMILY];i++)add_guest(catalog[TTT1_FAMILY][i].key);
    if(e && *e)add_guest(e);
    if(e2 && *e2)add_guest(e2);
    if(!roster_count)add_guest("jun");
    /* The DR characters need the TTT1 guests (their movesets and models
     * start from TTT1's). */
    if(roster_count)add_dr_characters();
    int first=e && *e?roster_index(e):0,second=e2 && *e2?roster_index(e2):-1;
    set_identity(0,first<0?0u:(unsigned)first);
    set_identity(1,second<0?guests[0].catalog_index:(unsigned)second);
}
/* A native fighter on its TTT1 moveset (chosen at the selector, tekken3_native_moves.c):
 * its moves, tables, idle stance and move sounds are <Name>-TTT1-*, read
 * through the same identity as a guest's; the model and the cries stay the
 * native's. `native_id` is the character it holds for, NO_NATIVE when off.
 * The two identities of a player move their generations together, so a
 * change either way reloads everything that depends on them. */
enum { NO_NATIVE=0xffff };
static Tekken3Guest natives[2];
static unsigned native_id[2]={NO_NATIVE,NO_NATIVE};
/* B163: a native on its TTT1 or DR moves whose actor Ogre's cutscene gives to
 * the stage 9 boss lends its identity until phase 20's reload (below). */
static Tekken3Guest lifted_native[2];
static unsigned lifted_native_id[2]={NO_NATIVE,NO_NATIVE};
/* Devil Jin on his TTT1 moves (tekken3_devil_jin_moves, tekken3_ttt1_mod.c):
 * his moves, tables, idle stance and move sounds are DevilJin-TTT1-*, read
 * through the same identity as a guest's. His model, name plate and cries
 * are the easter egg's and Jin's, found elsewhere. */
static Tekken3Guest devil_moves[2];
static int devil_moves_on[2];
/* A player's three identities (guest, native on TTT1 moves, Devil Jin) move
 * their generations together: a change of any reloads what depends on them. */
static void bump(unsigned player) {
    Tekken3Guest *all[3]={&guests[player],&natives[player],&devil_moves[player]};
    unsigned generation=0,moves=0;
    for(unsigned i=0;i<3;i++) {
        if(all[i]->generation>generation)generation=all[i]->generation;
        if(all[i]->moves_generation>moves)moves=all[i]->moves_generation;
    }
    for(unsigned i=0;i<3;i++){all[i]->generation=generation+1;all[i]->moves_generation=moves+1;}
}
/* source: the natives.txt column, "ttt1" (or NULL) for <Name>-TTT1-*, any
 * other for <Name>-<SOURCE>-* ("dr": Jin-DR-combat.jmv). */
int tekken3_native_moves_set(unsigned player,unsigned id,const char *key,unsigned moveset,const char *source) {
    if(player>1)return 0;
    select_guest();
    lifted_native_id[player]=NO_NATIVE;           /* a choice made again: nothing to give back */
    if(!key) {
        if(native_id[player]==NO_NATIVE)return 1;
        native_id[player]=NO_NATIVE;bump(player);
        fprintf(stderr,"TTT1 characters: P%u back to the native moveset\n",player+1);
        return 1;
    }
    Tekken3Guest g;memset(&g,0,sizeof g);
    /* A DR character's moves (Mokujin's DR draws) are its <Radical>-DR-* pack. */
    read_catalog_of(DR_FAMILY);
    if(!describe_in(&g,key,catalog_line(DR_FAMILY,key)?DR_FAMILY:TTT1_FAMILY))return 0;
    if(source && *source && strcmp(source,"ttt1")) {
        char *dash=strrchr(g.data_prefix,'-');
        size_t at=dash?(size_t)(dash-g.data_prefix):strlen(g.data_prefix),n=strlen(source);
        if(at+1+n>=sizeof g.data_prefix)return 0;
        g.data_prefix[at]='-';
        for(size_t i=0;i<=n;i++){char c=source[i];g.data_prefix[at+1+i]=(char)(c>='a' && c<='z'?c-'a'+'A':c);}
    }
    /* A native's DR moveset may bring its DR body: <Name>-DR-arcade-P1.3dm
     * beside the pack. Without it, its own model. */
    {
        const char *root=tekken3_ttt1_asset_root();char path[4096];FILE *f=NULL;
        if(source && *source && strcmp(source,"ttt1") && root &&
           snprintf(path,sizeof path,"%s/%s-arcade-P1.3dm",root,g.data_prefix)<(int)sizeof path)f=fopen(path,"rb");
        g.body=f!=NULL;if(f)fclose(f);
    }
    if(native_id[player]==id && !strcmp(natives[player].key,key) && !strcmp(natives[player].data_prefix,g.data_prefix))return 1;
    g.moveset=moveset;g.generation=natives[player].generation;g.moves_generation=natives[player].moves_generation;
    natives[player]=g;native_id[player]=id;bump(player);
    fprintf(stderr,"TTT1 characters: P%u %s on the %s moveset (%s, moveset %u)\n",player+1,g.name,
            source && *source?source:"ttt1",g.data_prefix,moveset);
    return 1;
}
unsigned tekken3_native_moves_id(unsigned player){return player<2?native_id[player]:NO_NATIVE;}
/* The native on its other moves is drawn with that moveset's own model. */
int tekken3_native_body(unsigned player){return player<2 && native_id[player]!=NO_NATIVE && natives[player].body;}
static const Tekken3Guest *guest(unsigned player) {
    select_guest();
    if(player>1)player=0;
    int on=tekken3_devil_jin_moves(player)!=0;
    if(on!=devil_moves_on[player]) {
        Tekken3Guest *d=&devil_moves[player];
        if(on) {
            memset(d,0,sizeof *d);
            strcpy(d->key,"deviljin");strcpy(d->prefix,"Jin-T3");strcpy(d->data_prefix,"DevilJin-TTT1");
            strcpy(d->label,"DEVIL JIN");strcpy(d->name,"Devil Jin");
            d->moveset=9;                  /* TTT1 Jin's: the rules his moves test */
        }
        devil_moves_on[player]=on;bump(player);
    }
    if(on)return &devil_moves[player];
    return native_id[player]!=NO_NATIVE?&natives[player]:&guests[player];
}
const char *tekken3_guest_data_prefix_for(unsigned player){return guest(player)->data_prefix;}
const char *tekken3_guest_ui_prefix_for(unsigned player){return guest(player)->prefix;}
const char *tekken3_guest_label_for(unsigned player){return guest(player)->label;}
const char *tekken3_guest_name_for(unsigned player){return guest(player)->name;}
unsigned tekken3_guest_generation(unsigned player){return guest(player)->generation;}
/* Each player's costume, 0 punch, 1 kick, 2 Start, as the game keeps it for
 * any fighter: the team entry's low bits (ID * 4 + costume), copied to
 * 0x800ADD98 + 2 * player for the loading screen and to the actor's +0x14. */
static unsigned costumes[2];
unsigned tekken3_guest_costume(unsigned player){return player<2?costumes[player]:0;}
/* F36: the guest a player's identity is (its character ID in *id) and its costume files; 0 when
 * that identity is a native's or Devil Jin's. */
unsigned tekken3_guest_costume_files_for(unsigned player,unsigned *id) {
    if(player>1 || guest(player)!=&guests[player])return 0;
    *id=23+guests[player].catalog_index;
    return tekken3_guest_costume_files(*id);
}
static void follow_costume(unsigned player,unsigned costume) {
    if(costume>2)costume=0;
    if(costume==costumes[player])return;
    costumes[player]=costume;
    fprintf(stderr,"TTT1 characters: P%u costume %u\n",player+1,costume+1);
}
unsigned tekken3_guest_moveset(unsigned player) {
    const Tekken3Guest *g=guest(player);
    return g->donor?g->donor_moveset[g->donor-1]:g->moveset;
}
/* Combat, tables, idle stance and move sounds: the drawn donor's, else the
 * guest's own. Model, voices and hit effect keep the guest's data prefix. */
const char *tekken3_guest_moves_prefix_for(unsigned player) {
    const Tekken3Guest *g=guest(player);
    return g->donor?g->donor_prefix[g->donor-1]:g->data_prefix;
}
unsigned tekken3_guest_moves_generation(unsigned player){return guest(player)->moves_generation;}
/* Round start, where T3 draws Mokujin's moveset (0x8004F2DC, character 15
 * only) and TTT1 Tetsujin's (0x801293F0, also on each tag entry): a guest
 * with donors draws one of them, repeats allowed, as both games do.
 * TEKKEN3_TETSUJIN_MOVESET=<donor> forces it. Returns 1 when it changed. */
static uint32_t draw_state;
static unsigned draw(unsigned count) {
    if(!draw_state)draw_state=(uint32_t)time(NULL)*2654435761u|1u;
    draw_state^=draw_state<<13;draw_state^=draw_state>>17;draw_state^=draw_state<<5;
    return draw_state%count;
}
/* TEKKEN3_TETSUJIN_MOVESET=<donor>: that donor's index + 1, else 0. */
static unsigned forced_donor(const Tekken3Guest *g) {
    const char *forced=getenv("TEKKEN3_TETSUJIN_MOVESET");
    if(forced && *forced)for(unsigned k=0;k<g->donor_count;k++) {
        const char *d=strchr(g->donor_prefix[k],'@')+1,*f=forced;
        while(*f && (*d|32)==(*f|32)){d++;f++;}
        if(!*f && *d=='-')return k+1;
    }
    return 0;
}
/* TEKKEN3_MOKUJIN_MOVESET=<key> (benches): Mokujin's own draw (0x8004F2DC,
 * actor in a0, moves key written to +0x16) gives that T3 key, Julia's 10 for
 * one. The masks of 0x80097EF0 written from outside lose to the game's own.
 * The routine is sliced at its calls (rand): the key is written once it
 * returns to its caller, where Mokujin on TTT1 moves draws his
 * (tekken3_native_moves_mokujin_drawn, F43). */
extern void __real_func_8004F2DC(CPUState *cpu);
void __wrap_func_8004F2DC(CPUState *cpu) {
    static uint32_t actor,caller;
    if(cpu->pc==0 || cpu->pc==0x8004f2dc){actor=cpu->gpr[4];caller=cpu->gpr[31];}
    __real_func_8004F2DC(cpu);
    if(actor && cpu->pc==caller) {
        const char *forced=getenv("TEKKEN3_MOKUJIN_MOVESET");
        /* On a DR draw (tekken3_mokujin_draw, made just before at the round's start), the fighter
         * whose Tekken 3 file goes with the moves drawn; else his TTT1 draw (F43). */
        int kin=tekken3_mokujin_kin(actor==TEKKEN3_ACTOR0?0:1);
        if(kin>=0)psx_mod_write_half(actor+0x16,(uint16_t)kin);
        else tekken3_native_moves_mokujin_drawn(actor,forced && *forced?atoi(forced):-1);
        actor=0;
    }
}
static void reset_button_donor(unsigned player);
/* Round start. A guest that switches on L1 (Unknown) takes her own moveset
 * back, as TTT1 does at each round, not the one she ended the round on. */
int tekken3_guest_draw_moveset(unsigned player) {
    if(player>1 || tekken3_guest_character(tekken3_actor_half(player,TEKKEN3_ACTOR_ID))<0)return 0;
    select_guest();
    Tekken3Guest *g=&guests[player];
    if(!g->donor_count)return 0;
    if(g->on_button){unsigned before=g->donor;reset_button_donor(player);return g->donor!=before;}
    unsigned pick=draw(g->donor_count),forced=forced_donor(g);
    if(forced)pick=forced-1;
    g->donor=pick+1;g->moves_generation++;
    const char *at=strchr(g->donor_prefix[pick],'@');
    fprintf(stderr,"TTT1 characters: P%u %s draws %.*s at round start (moveset %u)\n",player+1,g->name,
            (int)(strlen(at+1)-5),at+1,g->donor_moveset[pick]);
    return 1;
}
/* Unknown (TTT1: a cancel rule on the Tag button from her neutral moves,
 * 0x800B, bits 7..12 = 35, drawn by 0x80101198): L1 in the fight takes
 * another of her movesets at random, never the one she has. She starts each
 * fight with her own (Jun's, the TTT1 key 28). */
int tekken3_guest_switches_on_button(unsigned player) {
    if(player>1 || tekken3_guest_character(tekken3_actor_half(player,TEKKEN3_ACTOR_ID))<0)return 0;
    return guest(player)->on_button && guest(player)->donor_count>1;
}
int tekken3_guest_switch_moveset(unsigned player) {
    if(!tekken3_guest_switches_on_button(player))return 0;
    Tekken3Guest *g=&guests[player];
    unsigned current=tekken3_guest_moveset(player),others=0;
    for(unsigned k=0;k<g->donor_count;k++)if(g->donor_moveset[k]!=current)others++;
    if(!others)return 0;
    unsigned n=draw(others),pick=0;
    for(unsigned k=0;k<g->donor_count;k++)if(g->donor_moveset[k]!=current && !n--){pick=k;break;}
    g->previous_donor=g->donor;g->donor=pick+1;g->moves_generation++;
    const char *at=strchr(g->donor_prefix[pick],'@');
    fprintf(stderr,"TTT1 characters: P%u %s switches to %.*s (moveset %u)\n",player+1,g->name,
            (int)(strlen(at+1)-5),at+1,g->donor_moveset[pick]);
    return 1;
}
/* The drawn moveset did not load: the one before it again. */
int tekken3_guest_switch_undo(unsigned player) {
    if(!tekken3_guest_switches_on_button(player))return 0;
    Tekken3Guest *g=&guests[player];
    g->donor=g->previous_donor;g->moves_generation++;
    return 1;
}
/* A new fight, and each round, starts on the guest's own moveset, or on the
 * one TEKKEN3_TETSUJIN_MOVESET forces (tools/ttt1/combos.py probes Unknown's). */
static void reset_button_donor(unsigned player) {
    Tekken3Guest *g=&guests[player];
    unsigned start=forced_donor(g);
    if(!g->on_button || g->donor==start)return;
    g->donor=start;g->moves_generation++;
    if(start)fprintf(stderr,"TTT1 characters: P%u %s starts on %s\n",player+1,g->name,g->donor_prefix[start-1]);
    else fprintf(stderr,"TTT1 characters: P%u %s back to her own moveset\n",player+1,g->name);
}
const char *tekken3_guest_data_prefix(void){return tekken3_guest_data_prefix_for(0);}
const char *tekken3_guest_ui_prefix(void){return tekken3_guest_ui_prefix_for(0);}
const char *tekken3_guest_label(void){return tekken3_guest_label_for(0);}
const char *tekken3_guest_name(void){return tekken3_guest_name_for(0);}
/* Guest data that must follow the identity lives in one reserved area per
 * player of the mod memory, emptied when that player's guest changes: the
 * allocator never frees, and one guest's combat data takes up to 333 KiB
 * (Tetsujin) plus its per-player tables. */
enum { POOL_SIZE=0x88000 };
/* A guest that switches moves in the fight (Unknown) loads the new pack
 * while the fighter still plays the old one, whose records and clips the
 * engine keeps pointing at: each player has two areas, used in turn
 * (tekken3_guest_pool_flip), the second allocated on the first switch. */
static uint32_t pool[2][2],pool_used[2];static unsigned pool_side[2];
uint32_t tekken3_guest_pool_alloc(unsigned slot,uint32_t size,uint32_t alignment) {
    if(slot>1)return 0;
    uint32_t *area=&pool[slot][pool_side[slot]];
    if(!*area && !(*area=psx_mod_alloc_guest_memory(POOL_SIZE,16))){
        fprintf(stderr,"TTT1 characters: guest pool allocation failed\n");return 0;
    }
    if(!alignment)alignment=1;
    uint32_t start=(pool_used[slot]+alignment-1)&~(alignment-1);
    if(start>POOL_SIZE || size>POOL_SIZE-start){
        fprintf(stderr,"TTT1 characters: P%u guest pool full (%u + %u of %u bytes)\n",slot+1,start,size,(unsigned)POOL_SIZE);
        return 0;
    }
    pool_used[slot]=start+size;
    for(uint32_t i=0;i<size;i+=4)psx_mod_write_word(*area+start+i,0);
    return *area+start;
}
void tekken3_guest_pool_reset(unsigned slot){if(slot<2)pool_used[slot]=0;}
void tekken3_guest_pool_flip(unsigned slot){if(slot<2){pool_side[slot]^=1;pool_used[slot]=0;}}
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
/* 92 = 23 characters x 4 descriptor entries; each guest adds 4. The selector
 * overlay and the descriptor code test "ID < 22" (0x16): guest IDs pass up to
 * GUEST_ID+roster_count, or with the DR characters up to DR_ID+dr_count (the
 * IDs between, guests not installed, have Jin's descriptors). */
static unsigned id_end(void){return dr_count?DR_ID+dr_count:GUEST_ID+roster_count;}
static unsigned team_bound(void){return id_end();}
static unsigned desc_bound(void){return 4*id_end();}
static unsigned select_bound(void){return id_end();}

/* Tag page grid on the cabinet selector: the stock grid's 35px pitch and
 * rows 62px apart, its columns (tag_cols) centred on the stock ten (x 11 to
 * 358 of 368). An even count lands on the stock slots (x = 11 + 35k), an odd
 * one half a slot off, on 168 + 35k: the 16:9 view knows both (its slot rule
 * and roster_centred_cell). Nine columns used to start on the second slot,
 * 46 px in from the left and 10 from the right (B44). 22 (0x16) is the stock
 * "no neighbour" value; the Tag page never reaches 22 cells. */
enum { GRID_PITCH_X=35, GRID_PITCH_Y=62, GRID_NONE=0x16 };
static unsigned tag_x0(void){return 11+(10-tag_cols())*GRID_PITCH_X/2;}
/* Roster entry k for a character ID (a guest's or a DR character's), else -1. */
int tekken3_guest_character(unsigned id) {
    if(id>=GUEST_ID && id<GUEST_ID+roster_count)return (int)(id-GUEST_ID);
    if(id>=DR_ID && id<DR_ID+dr_count)return (int)(GUEST_MAX+id-DR_ID);
    return -1;
}
/* DR character j (catalogue order) for a character ID, else -1: for what
 * tells the two families apart (the selector's pages, the CPU's draws). */
int tekken3_dr_character(unsigned id) {
    return id>=DR_ID && id<DR_ID+dr_count?(int)(id-DR_ID):-1;
}
/* The moveset of DR character number j, for Mokujin's DR draws (tekken3_native_moves.c):
 * its key, its TTT1 moveset key (the rules its moves test) and the Tekken 3
 * fighter it is kin to (its arena's, else Jin): 0 past the last one. */
int tekken3_dr_moveset(unsigned j,const char **key,unsigned *moveset,unsigned *kin) {
    select_guest();
    for(unsigned i=0;i<dr_count;i++) {
        const Tekken3Guest *g=&roster[GUEST_MAX+i];
        if(g->locked || j--)continue;
        *key=g->key;*moveset=g->moveset;*kin=g->arena_owner<TEKKEN3_T3_FIGHTERS?g->arena_owner:TEKKEN3_T3_JIN;
        return 1;
    }
    return 0;
}
/* A DR character's place in Mokujin's DR draw (its <Radical>-DR-engine.txt): 0 drawn as any,
 * 1 never, 2 one share with the native `with` names (either's moves at random). */
int tekken3_dr_mokujin(const char *key,const char **with) {
    select_guest();
    int k=key?roster_index(key):-1;
    if(k<GUEST_MAX || roster[k].locked)return 0;
    *with=roster[k].mokujin_with;
    return roster[k].mokujin==MOKUJIN_NEVER?1:roster[k].mokujin==MOKUJIN_SHARES?2:0;
}
/* The Tekken Force bosses of DR character j (catalogue order, the playable ones): its key and
 * four boss keys; 0 past the last one. A character without them: its key, no bosses (NULL). */
int tekken3_dr_force_route(unsigned j,const char **key,const char *boss[4]) {
    select_guest();
    for(unsigned i=0;i<dr_count;i++) {
        const Tekken3Guest *g=&roster[GUEST_MAX+i];
        if(g->locked || j--)continue;
        *key=g->key;
        for(unsigned s=0;s<4;s++)boss[s]=g->force[s][0]?g->force[s]:NULL;
        return 1;
    }
    return 0;
}
/* Grip of a guest's hand (0 first, 1 second: rows 13 and 17 of its model): 'F' fist,
 * 'O' open, 'D' follows the attacks, 0 when the engine's own applies. */
char tekken3_guest_hand(unsigned id,unsigned hand) {
    int k=tekken3_guest_character(id);
    return k<0||hand>1?0:roster[k].hands[hand];
}
/* Character ID of a guest key, else -1. The roster is built first (B152):
 * the first tick's follow_models() no longer asks for a guest's generation
 * since natives are on their TTT1 models by default (F32 E6), and the Embu
 * casting, read on that tick, found no guest. */
int tekken3_guest_id(const char *key) {
    select_guest();
    int k=key?roster_index(key):-1;
    return k<0 || roster[k].locked?-1:(int)entry_id((unsigned)k);
}
/* The guest's own sound pack (<root>/<data prefix>-sfx.jus) for a character
 * ID, whose name the cabinet selector says when it is picked
 * (src/tekken3_select_name.c); 0 for a native. */
int tekken3_guest_sfx_pack_path(unsigned id,char *out,size_t size) {
    select_guest();
    int k=tekken3_guest_character(id);
    const char *root=tekken3_ttt1_asset_root();
    return k>=0 && root && snprintf(out,size,"%s/%s-sfx.jus",root,roster[k].data_prefix)<(int)size;
}
/* Guest key (tools/data/ttt1_characters.json) for a character ID, else NULL. */
const char *tekken3_guest_key(unsigned id) {
    int k=tekken3_guest_character(id);
    return k<0?NULL:roster[k].key;
}
/* Imported guests carry no frozen digest: every loader keeps its structural
 * checks and skips only the identity comparison. */
int tekken3_guest_digests_frozen(void){return 0;}

static uint32_t metadata,model_map,model_sizes,team_table,ui_color,body_profiles,desc,name_table,third_costume_table;
static Ttt1UiPalette loading_palette[2];
/* Rows 496/497 hold arena palettes during the fight (Paul's floor, among
 * others), and the fight's last picture stays on screen for the first
 * frames of state 11: the OpenGL renderer draws it again from VRAM, so a
 * card palette put up then darkens the floor. It goes up when the loading
 * screen first asks for the card, the fight gone. */
static int loading_card_drawn[2];
/* The icon word of player p's loading card: u | v << 8 | palette << 16, texture page ICON_PAGE. */
static uint32_t card_uv(unsigned p){return ((uint32_t)((LOADING_PALETTE_Y+p)<<6)<<16)|(ICON_Y<<8)|(p*32);}
static uint32_t stock_icon_uv,stock_icon_page;
/* Selector names. The overlay draws a character's name from the name atlas
 * (texture page 704,0) at u = (ID & 16) * 8, v = (ID & 15) * 16 (0x8010E8B4):
 * two columns of sixteen. 32..38 would wrap onto PAUL..HWOARANG, and the
 * second column has only rows 6..15 free. That computation is replaced by a
 * lookup in name_table[ID]; each player's hovered guest gets row 7 (player 1)
 * or 8 (player 2) of the second column, where its name is uploaded. The
 * table runs past the last ID (63) with the Devil Jin easter egg's two
 * (DEVIL_NAME_ID). */
enum { NAME_X=736, NAME_ROW=7, NAME_TABLE_IDS=66 };
static void patch_name_lookup(void) {
    static const uint32_t stock[5]={0x000310c0,0x30420080,0x3063000f,0x00031b00,0x00431025};
    for(unsigned i=0;i<5;i++)if(psx_mod_read_word(0x8010e8b4+i*4)!=stock[i])return;
    /* sll v1,v1,2 ; lui v0,hi ; addu v0,v0,v1 ; lw v0,lo(v0) ; nop */
    uint32_t hi=(name_table+0x8000)>>16,lo=name_table&0xffff;
    const uint32_t lookup[5]={0x00031880,0x3c020000|hi,0x00431021,0x8c420000|lo,0};
    for(unsigned i=0;i<5;i++)psx_mod_write_code_word(0x8010e8b4+i*4,lookup[i]);
}
static void write_names(void) {
    for(unsigned id=0;id<NAME_TABLE_IDS;id++)
        psx_mod_write_word(name_table+id*4,((id<<3)&0x80)|((id&15)<<12));
    unsigned shown[2]={~0u,~0u};
    for(unsigned p=0;p<2;p++) {
        unsigned id=psx_mod_read_word(TEKKEN3_SELECTOR_BLOCKS+0x1c+p*TEKKEN3_SELECTOR_BLOCK_SIZE);
        int k=tekken3_guest_character(id);
        if(k<0)continue;
        unsigned row=NAME_ROW+p;
        if(p==1 && shown[0]==id)row=NAME_ROW;   /* the same guest: one row */
        else gr_vram_transfer_in(NAME_X,row*16,roster[k].name_halfwords,16,roster[k].name_pixels);
        psx_mod_write_word(name_table+id*4,0x80|(row<<12));
        shown[p]=id;
    }
}
static int initialized,attempted,enabled=-1;
extern void __real_func_80052938(CPUState*);
extern void __real_func_80052940(CPUState*);
extern void __real_func_8004B790(CPUState*);
extern void __real_func_8004B928(CPUState*);
extern void __real_func_80031BFC(CPUState*);
extern void __real_func_80052AD0(CPUState*);
extern void __real_func_80052958(CPUState*);
extern void __real_func_80052990(CPUState*);
extern void __real_func_8006BF20(CPUState*);
extern void __real_func_8003626C(CPUState*);
extern void __real_func_80036294(CPUState*);
extern void __real_func_800362C4(CPUState*);
extern void __real_func_8003F044(CPUState*);
extern void __real_func_8002D1DC(CPUState*);
extern void __real_func_8004F3B0(CPUState*);

/* TEKKEN3_TTT1_ROSTER=0 (or its former name TEKKEN3_JUN_ROSTER=0) keeps the
 * stock selector. */
static int roster_setting(void) {
    const char *p=getenv("TEKKEN3_TTT1_ROSTER");
    if(!p || !*p)p=getenv("TEKKEN3_JUN_ROSTER");
    return !p || strcmp(p,"0");
}
int tekken3_ttt1_roster_enabled(void) {
    if(enabled<0)enabled=roster_setting();
    return enabled && initialized;
}
static void copy_guest(uint32_t dst,uint32_t src,unsigned n) {
    for(unsigned i=0;i<n;i++)psx_mod_write_byte(dst+i,psx_mod_read_byte(src+i));
}
static void copy_host(uint32_t dst,const unsigned char *src,unsigned n) {
    for(unsigned i=0;i<n;i++)psx_mod_write_byte(dst+i,src[i]);
}
static void patch(uint32_t address,uint32_t expected,uint32_t replacement) {
    uint32_t actual=psx_mod_read_word(address);
    if(actual==expected)psx_mod_write_code_word(address,replacement);
}
static void indirect(uint32_t address,uint32_t expected) {
    unsigned offset=expected&65535;
    uint32_t target=offset==0x7d40?metadata:offset==0x58c4?model_map:offset==0x5a9c?model_sizes:team_table;
    /* A LUI replaces ADDIU without introducing a MIPS load-delay hazard.
     * Each extended table therefore has a 64 KiB aligned guest address. */
    patch(address,expected,0x3c000000u|(expected&0x001f0000u)|(target>>16));
}
static void immediate(uint32_t address,unsigned expected,unsigned replacement) {
    uint32_t op=psx_mod_read_word(address);
    if((op&65535)==expected)patch(address,op,(op&0xffff0000)|replacement);
}
/* Table bounds are rewritten ABSOLUTELY, not incrementally. immediate() only
 * fires when the operand still holds the stock value, so replaying it after a
 * first guest is a silent no-op - the classic way a second character ends up
 * reading past a table with no error at all. This variant accepts anything
 * from the stock value up to the target, and is idempotent at the target. */
static void bound(uint32_t address,unsigned stock,unsigned target) {
    uint32_t op=psx_mod_read_word(address);
    unsigned cur=op&65535;
    if(cur==target || cur<stock || cur>target)return;
    patch(address,op,(op&0xffff0000)|target);
}
/* The icon tile's palette, dark to light as the stock ones are. The game
 * greys a chosen or defeated fighter's icon (grid, FIGHT screen, results)
 * with one ramp for all, (256, 501), black at index 0 up to light grey at
 * 255: it gives each pixel the grey of its index, not of its colour. The
 * import ranks a guest's colours light to dark, so its grey came out
 * inverted. Index 0 (transparent) stays; the pixels follow their colours. */
static unsigned colour_luminance(const unsigned char *c) {
    unsigned v=tekken3_rd16h(c);
    return (v&31)*299+(v>>5&31)*587+(v>>10&31)*114;
}
static void icon_palette_dark_to_light(unsigned char *block,unsigned pixel_count) {
    unsigned char *palette=block+20,*pixels=block+544,order[256],to[256],sorted[512];
    unsigned n=1;
    for(unsigned i=0;i<pixel_count;i++)if(pixels[i]>=n)n=pixels[i]+1u;
    for(unsigned i=0;i<n;i++) {                   /* stable insertion sort from 1 */
        unsigned j=i;
        while(j>1 && colour_luminance(palette+order[j-1]*2)>colour_luminance(palette+i*2)){order[j]=order[j-1];j--;}
        order[j]=(unsigned char)i;
    }
    memcpy(sorted,palette,sizeof sorted);
    for(unsigned i=0;i<n;i++){memcpy(sorted+i*2,palette+order[i]*2,2);to[order[i]]=(unsigned char)i;}
    memcpy(palette,sorted,sizeof sorted);
    for(unsigned i=0;i<pixel_count;i++)pixels[i]=to[pixels[i]];
}
/* HD grid tile (F28): <prefix>-tile-hd.bin, 64 x 116 15-bit texels cut from
 * the arcade portrait at the 32 x 58 tile's framing, twice its texels each
 * way (tools/ttt1/ui_art.py, hd_tile). Optional: without it the cell keeps the
 * 32 x 58 tile; with it, above native resolution, the runtime draws the
 * cell from it (hd_tiles_put). */
enum { HD_TILE_W=64, HD_TILE_H=116, HD_PORTRAIT_W=168, HD_PORTRAIT_H=252 };
/* HD portrait (F28): <prefix>-portrait-hd.bin, 168 x 252 15-bit texels, the
 * arcade portrait as the 126 x 252 portrait of the pack is made from it
 * before its width is squeezed and its colours cut to 64 a band. Optional,
 * like the HD tile. */
static uint16_t *hd_file_load(const Tekken3Guest *g,const char *root,const char *suffix,unsigned w,unsigned h) {
    char path[4096];
    if(snprintf(path,sizeof path,"%s/%s-%s",root,g->prefix,suffix)>=(int)sizeof path)return NULL;
    FILE *f=fopen(path,"rb");if(!f)return NULL;
    uint16_t *px=malloc((size_t)w*h*2);
    if(!(px && fread(px,2,(size_t)w*h,f)==(size_t)w*h && fgetc(f)==EOF)) {
        fprintf(stderr,"%s interface: %s is not %u x %u halfwords, not used\n",g->name,path,w,h);
        free(px);px=NULL;
    }
    fclose(f);
    return px;
}
/* The interface pack (<prefix>-ui.jui) alone: portrait, tiles, loading card. */
static int load_ui_pack(Tekken3Guest *g) {
    const char *root=tekken3_ttt1_asset_root();char path[4096];
    g->ui=NULL;g->hd_tile=NULL;g->hd_portrait=NULL;
    if(!root || snprintf(path,sizeof path,"%s/%s-ui.jui",root,g->prefix)>=(int)sizeof path)return 0;
    FILE *f=fopen(path,"rb");if(!f){fprintf(stderr,"%s interface: missing %s\n",g->name,path);return 0;}
    unsigned char h[56];int ok=fread(h,1,sizeof h,f)==sizeof h;
    /* The pack size comes from its own header; the five payload checks
     * below pin the geometry. */
    if(!ok || tekken3_rd32(h)!=0x3149554a || tekken3_rd32(h+4)!=1 || tekken3_rd32(h+8)!=5 ||
       tekken3_rd32(h+12)<56){fclose(f);return 0;}
    g->ui_size=tekken3_rd32(h+12);g->ui=malloc(g->ui_size);if(!g->ui){fclose(f);return 0;}
    memcpy(g->ui,h,sizeof h);ok=fread(g->ui+56,1,g->ui_size-56,f)==g->ui_size-56 && fgetc(f)==EOF;fclose(f);
    for(unsigned i=0;ok && i<5;i++) {
        unsigned o=tekken3_rd32(h+16+i*8),n=tekken3_rd32(h+20+i*8);
        static const unsigned widths[5]={126,32,32,32,32},heights[5]={252,68,58,34,29};
        ok=o>=56 && o<=g->ui_size && n<=g->ui_size-o && n==544+widths[i]*heights[i] &&
           tekken3_rd32(g->ui+o)==16 && tekken3_rd32(g->ui+o+4)==9 && tekken3_rd32(g->ui+o+8)==524 &&
           tekken3_rd16h(g->ui+o+540)==widths[i]/2 && tekken3_rd16h(g->ui+o+542)==heights[i];
        g->ui_offsets[i]=o;g->ui_lengths[i]=n;
    }
    if(!ok){free(g->ui);g->ui=NULL;return 0;}
    icon_palette_dark_to_light(g->ui+g->ui_offsets[2],32*58);
    /* Arcade loading thumbnails have half-height pixels. The PS1's framed
     * team cards use 58 rows, so preserve their aspect ratio. */
    const unsigned char *small=g->ui+g->ui_offsets[4]+544;
    for(unsigned y=0;y<58;y++)memcpy(g->loading_pixels+y*16,small+(y/2)*32,32);
    g->hd_tile=hd_file_load(g,root,"tile-hd.bin",HD_TILE_W,HD_TILE_H);
    g->hd_portrait=hd_file_load(g,root,"portrait-hd.bin",HD_PORTRAIT_W,HD_PORTRAIT_H);
    return 1;
}
static int load_ui(Tekken3Guest *g) {
    const char *root=tekken3_ttt1_asset_root();char path[4096];
    if(!load_ui_pack(g))return 0;
    if(snprintf(path,sizeof path,"%s/%s-name.4bpp",root,g->prefix)>=(int)sizeof path)return 0;
    FILE *f=fopen(path,"rb");if(!f){fprintf(stderr,"%s interface: missing %s\n",g->name,path);free(g->ui);g->ui=NULL;return 0;}
    /* 16 rows of 4bpp, so the width is size / 32. */
    long size=(fseek(f,0,SEEK_END)==0)?ftell(f):-1;rewind(f);
    if(size<=0 || size%32 || size/32<1 || size/32>NAME_MAX_HALFWORDS){
        fprintf(stderr,"%s interface: name bitmap of %ld bytes, at most %u halfwords wide\n",g->name,size,(unsigned)NAME_MAX_HALFWORDS);
        fclose(f);free(g->ui);g->ui=NULL;return 0;
    }
    g->name_halfwords=(unsigned)(size/32);
    unsigned name_bytes=g->name_halfwords*16*2;   /* halfwords x 16 rows */
    int ok=fread(g->name_pixels,1,name_bytes,f)==name_bytes && fgetc(f)==EOF;fclose(f);
    if(!ok){free(g->ui);g->ui=NULL;return 0;}
    return 1;
}
/* Panda (Kuma, ID 11, kick costume) and Tiger (Eddy, ID 8, third costume):
 * the PS1 game only changes their name, and keeps Kuma's and Eddy's faces.
 * TTT1's loading portraits give them their own (tools/ttt1_panda_tiger.py,
 * Panda-T3-ui.jui and Tiger-T3-ui.jui, the guests' pack format). They show
 * once the costume is confirmed, like the name: the cell under the cursor
 * stays Kuma's or Eddy's. */
enum { ALT_FACES=2 };
static Tekken3Guest alt_faces[ALT_FACES];
static const unsigned alt_face_id[ALT_FACES]={11,8},alt_face_costume[ALT_FACES]={1,2};
static void alt_faces_load(void) {
    static int loaded;
    if(loaded)return;loaded=1;
    static const char *const prefix[ALT_FACES]={"Panda-T3","Tiger-T3"};
    for(unsigned i=0;i<ALT_FACES;i++) {
        Tekken3Guest *g=&alt_faces[i];
        strcpy(g->prefix,prefix[i]);strcpy(g->name,i?"Tiger":"Panda");
        if(!load_ui_pack(g))fprintf(stderr,"TTT1 characters: no %s portrait, %s keeps that of %s\n",g->name,g->name,i?"Eddy":"Kuma");
    }
}
/* The face for character `id` in `costume` (0 punch, 1 kick, 2 Start), or NULL. */
static const Tekken3Guest *alt_face(unsigned id,unsigned costume) {
    for(unsigned i=0;i<ALT_FACES;i++)
        if(alt_faces[i].ui && id==alt_face_id[i] && costume==alt_face_costume[i])return &alt_faces[i];
    return NULL;
}
static int alt_face_character(unsigned id){return id==alt_face_id[0] || id==alt_face_id[1];}
/* Survival's results (state 14) list the fighters beaten by character, ID
 * * 4 with no costume, and a count each. The CPU's fighter of each fight
 * won is noted here (survival_tick): a character beaten only as Panda or
 * Tiger shows that face; beaten in both, it keeps the stock one, the
 * screen having a single cell for the two. */
enum { BEATEN_STOCK=1, BEATEN_ALT=2 };
static uint8_t survival_beaten[23];
static int survival_end(unsigned state) {
    return state==TEKKEN3_SCREEN_SURVIVAL_RESULTS && tekken3_mode()==TEKKEN3_MODE_SURVIVAL;
}
static const Tekken3Guest *survival_face(unsigned id) {
    if(id>=sizeof survival_beaten || survival_beaten[id]!=BEATEN_ALT)return NULL;
    for(unsigned a=0;a<ALT_FACES;a++)if(alt_face_id[a]==id)return alt_face(id,alt_face_costume[a]);
    return NULL;
}
/* Loading screen (VS) portrait: 0x8004B790 (ID, costume) points at a word
 * whose low byte is the portrait (0x95: index 21) and whose upper 24 bits
 * are the colour of the gradient drawn behind it (0x80051DB8), BGR as the
 * GPU takes it. The stock words are at 0x800214CC, one per fighter. Each
 * guest gets its own colour; one shared pale tint read as a white
 * background (B46, GH#70). RGB here. */
static const struct { const char *key; uint32_t rgb; } guest_tints[]={
    {"kazuya",0x9018d8},{"kunimitsu",0xe02030},{"michelle",0x20a090},{"baek",0x3050e0},
    {"armorking",0xd09010},{"bruce",0x30b030},{"jack2",0x708830},{"lee",0xa060e0},
    {"ganryu",0xe07010},{"pjack",0x3090d0},{"devil",0x8000c0},{"angel",0xe0c860},
    {"roger",0xa06020},{"alex",0x40a040},{"tetsujin",0xd8a820},{"jun",0x40c080},
    {"wang",0xc09030},{"unknown",0x5020a0},
};
/* A DR character's own: its <Radical>-DR-engine.txt (dr_engine_load). */
static uint32_t guest_ui_word(const Tekken3Guest *g) {
    uint32_t rgb=g->tint?g->tint:0xb3d8ea;           /* a guest not listed: the old tint */
    for(unsigned i=0;i<sizeof guest_tints/sizeof guest_tints[0];i++)
        if(!strcmp(guest_tints[i].key,g->key))rgb=guest_tints[i].rgb;
    return (rgb&0xff)<<24|(rgb&0xff00)<<8|(rgb>>16&0xff)<<8|0x95;
}
/* Roster entry k's descriptor: 12 bytes copied from Jin's, then its label.
 * The Devil Jin easter egg's follows the last (DEVIL_DESC). */
enum { DESC_STRIDE=80, DEVIL_DESC=ROSTER_MAX };
static uint32_t guest_desc(unsigned k){return desc+k*DESC_STRIDE;}
/* The guests' extended descriptor table, and a guest's descriptor for a
 * character ID (0 for a stock fighter). */
uint32_t tekken3_descriptor_table(void){return metadata;}
uint32_t tekken3_guest_descriptor(unsigned id){int k=tekken3_guest_character(id);return k<0?0:guest_desc((unsigned)k);}
static void write_label(unsigned k) {
    const Tekken3Guest *g=&roster[k];
    uint32_t d=guest_desc(k);
    unsigned n=(unsigned)strlen(g->label)+1;
    if(n>DESC_STRIDE-12)n=DESC_STRIDE-12;
    copy_host(d+12,(const unsigned char*)g->label,n);
    psx_mod_write_byte(d+DESC_STRIDE-1,0);
    /* Byte 5 = the name's width in PIXELS, not a constant: JUN is 24 px
     * (6 half-words of 4 px) and the stock code hard-coded 24 there, which cut
     * KAZUYA -- 48 px of bitmap -- down to its first three letters. Native
     * names such as YOSHIMITSU fit because the game reads this width and a
     * zero-terminated string, with no fixed bound. */
    psx_mod_write_byte(d+5,(unsigned char)(g->name_halfwords*4));
}
static unsigned dr_shown(void);
static void initialize(void) {
    if(attempted)return;attempted=1;
    select_guest();
    if(!roster_count){fprintf(stderr,"TTT1 characters: no guest passed interface validation\n");return;}
    /* The 64 KiB alignment may take up to 0xFFF0 bytes of the allocation. */
    uint32_t allocation=psx_mod_alloc_guest_memory(0x42000,16);
    if(!allocation){fprintf(stderr,"TTT1 characters: roster allocation failed\n");return;}
    uint32_t area=(allocation+65535u)&~65535u;
    metadata=area;model_map=area+0x10000;model_sizes=area+0x20000;team_table=area+0x30000;
    /* name_table: NAME_TABLE_IDS words (to 0x30908); third_costume_table:
     * THIRD_COSTUME_IDS bytes; ui_color: a word per roster entry (to
     * 0x30A24); desc: ROSTER_MAX + 1 strides (Devil Jin's last) end at
     * 0x31760, under 0x42000 - 0xFFF0. */
    name_table=area+0x30800;third_costume_table=area+0x30940;ui_color=area+0x30980;desc=area+0x30a40;
    stock_icon_uv=psx_mod_read_word(0x8002152c+21*8);
    stock_icon_page=psx_mod_read_word(0x8002152c+21*8+4);
    copy_guest(metadata,TEKKEN3_FIGHTER_RECORDS,92*4);
    copy_guest(model_map,0x800958c4,92);
    copy_guest(model_sizes,0x80095a9c,52*12);
    copy_guest(model_sizes+52*12,0x80095a9c+18*12,12);
    /* Body separation has its own eight-sphere table, independent of the
     * fourteen damage hurtboxes. The stock table ends at character 21;
     * indexing it with Jun's ID read 0x0000000e as a profile pointer. */
    body_profiles=model_sizes+0x1000;
    copy_guest(body_profiles,0x80096f60,22*4);
    /* IDs between the guests and the DR characters (fewer than 18 guests):
     * Jin's records, never shown. */
    for(unsigned id=GUEST_ID+roster_count;dr_count && id<DR_ID;id++) {
        psx_mod_write_word(body_profiles+id*4,psx_mod_read_word(0x80096f60+TEKKEN3_T3_JIN*4));
        for(unsigned c=0;c<4;c++) {
            psx_mod_write_word(metadata+(id*4+c)*4,psx_mod_read_word(TEKKEN3_FIGHTER_RECORDS+(TEKKEN3_T3_JIN*4+c)*4));
            psx_mod_write_byte(model_map+id*4+c,psx_mod_read_byte(0x800958c4+TEKKEN3_T3_JIN*4+c));
        }
    }
    for(unsigned k=0;k<ROSTER_MAX;k++) {
        if(!entry_used(k))continue;
        uint32_t d=guest_desc(k);
        unsigned id=entry_id(k);
        psx_mod_write_word(body_profiles+id*4,psx_mod_read_word(0x80096f60+TEKKEN3_T3_JIN*4));
        copy_guest(d,0x80022274,12);
        /* Word 0 of the descriptor is a POINTER to a zero-terminated string,
         * not a fixed-size field: that is how YOSHIMITSU fits on the
         * screen. */
        psx_mod_write_word(d,d+12);
        psx_mod_write_byte(d+4,(unsigned char)id);psx_mod_write_byte(d+9,(unsigned char)id);
        /* Byte 10 is the arena, byte 11 the music: those of the fighter the
         * catalogue names, read from that fighter's own record, for the
         * readers that follow the extended table (0x8004F3B0 does not; see
         * __wrap_func_8004F3B0). */
        if(roster[k].arena_owner<TEKKEN3_T3_FIGHTERS) {
            uint32_t owner=psx_mod_read_word(TEKKEN3_FIGHTER_RECORDS+roster[k].arena_owner*16);
            psx_mod_write_byte(d+10,psx_mod_read_byte(owner+10));
            psx_mod_write_byte(d+11,psx_mod_read_byte(owner+11));
        }
        write_label(k);
        for(unsigned c=0;c<4;c++) {
            psx_mod_write_word(metadata+(id*4+c)*4,d);
            psx_mod_write_byte(model_map+id*4+c,GUEST_MODEL);
        }
        psx_mod_write_word(ui_color+k*4,guest_ui_word(&roster[k]));
    }
    for(unsigned i=0;i<STOCK_GRID_CELLS;i++)team_order[i]=psx_mod_read_byte(0x80022768+i*6+4);
    write_grid_page();
    alt_faces_load();
    initialized=1;
    fprintf(stderr,"TTT1 characters: %u guests registered as character 23 to %u / model 52; P1 %s, P2 %s\n",
            roster_count,GUEST_ID+roster_count-1,guests[0].name,guests[1].name);
    for(unsigned j=0;j<dr_count;j++)
        fprintf(stderr,"DR characters: %s is character %u / model 52 (%s-*)\n",roster[GUEST_MAX+j].name,DR_ID+j,roster[GUEST_MAX+j].data_prefix);
    if(dr_count>dr_shown())
        fprintf(stderr,"DR characters: the DR page shows the first %u, %u left off the selector\n",dr_shown(),dr_count-dr_shown());
}

/* The selector's pages, at the cabinet selector (state 9) as at the grid
 * (state 10): the stock fighters, the TTT1 guests' Tag page and, when any
 * is installed, the DR characters' DARK RESURRECTION page
 * (a design choice, 2026-10-26). R2 goes to the next page, L2 back: with
 * two pages either switches, as before the DR page. The DR page shows the
 * first DR_PAGE_MAX of them: two rows of six at the cabinet selector. */
enum { STOCK_PAGE, TAG_PAGE, DR_PAGE, PAGES, DR_PAGE_COLS=6, DR_PAGE_MAX=12 };
static const char *const page_names[PAGES]={"Tekken 3","Tag","Dark Resurrection"};
static unsigned dr_shown(void){return dr_count<DR_PAGE_MAX?dr_count:DR_PAGE_MAX;}
static int page_step(int from,int step){int n=dr_shown()?PAGES:DR_PAGE;return (from+step+n)%n;}
/* Cells of a guest page, and the roster entry of its cell i. */
static unsigned page_cells(int on){return on==DR_PAGE?dr_shown():on==TAG_PAGE?roster_count:0;}
static unsigned page_entry(int on,unsigned i){return on==DR_PAGE?GUEST_MAX+i:i;}
/* Whether cell i of the DR page holds a character that can be chosen (not locked), and the
 * first such cell (0 when none). */
static int dr_open(unsigned i){return i<dr_shown() && !roster[GUEST_MAX+i].locked;}
static unsigned dr_first_open(void){for(unsigned i=0;i<dr_shown();i++)if(dr_open(i))return i;return 0;}
/* Whether roster entry k is a cell of page `on`. */
static int entry_on_page(int on,unsigned k) {
    return on==TAG_PAGE?k<roster_count:on==DR_PAGE && k>=GUEST_MAX && k-GUEST_MAX<dr_shown();
}
static int page,grid_page;              /* the cabinet selector's page, the grid's */
/* The page on screen at the cabinet selector or the grid, else STOCK_PAGE. */
static int page_on_screen(void) {
    unsigned state=tekken3_screen();
    return state==TEKKEN3_SCREEN_SELECTOR?page:state==TEKKEN3_SCREEN_VS_GRID?grid_page:STOCK_PAGE;
}
/* The VS / Team Battle / Tekken Ball grid (state 10): each cell's character
 * from team_table (x, y, ID * 4). The stock page has seven columns by three
 * rows; its Tag page puts the guests on rows of six (18 guests: six by
 * three), a design choice once Wang and Unknown came, and so does the DR
 * page. R2 / L2 switch pages, like the cabinet selector's. The game keeps
 * its seven-column cell numbering (y * 7 + x = guest k); the page is drawn
 * and navigated at (k % 6, k / 6). */
enum { VS_TAG_COLS=6 };
enum { GRID_GRADIENTS=0x80022b0cu };
/* Cells past the guests are drawn off screen: the grid draws its 22 cells
 * whatever the page, and an empty one shows a "?" tile. */
static void write_grid_page(void) {
    for(unsigned i=0;i<24;i++) {
        /* Cells past 21 are never drawn on the stock page either; cell 21
         * parks a confirmed player's cursor off screen (grid_switch). */
        unsigned cells=grid_page?page_cells(grid_page):STOCK_GRID_CELLS;
        int shown=i<cells;
        unsigned id=grid_page?(shown?entry_id(page_entry(grid_page,i))*4:0x58):(shown?team_order[i]:0x58);
        unsigned cols=grid_page?VS_TAG_COLS:GRID_COLS,col=i%cols,row=i/cols;
        /* Centred on the 36px pitch: seven columns from x=57, six 18 pixels
         * further right, as the runtime's 16:9 selector fingerprints expect
         * of those grids. */
        unsigned x0=grid_page?75:57;
        psx_mod_write_half(team_table+i*6,shown?x0+col*36:0x400);
        psx_mod_write_half(team_table+i*6+2,shown?67+row*63:0x400);
        psx_mod_write_half(team_table+i*6+4,id);
    }
    /* The narrow gradients on either side of the grid, 32 pixels wide,
     * hug the stock page's seven columns (x 25..57 and 309..341). Their
     * corners are game data (x, y pairs from 0x80022B0C and 0x80022B2C):
     * on the six-column page they come 18 pixels in with the cells, or a
     * strip of background showed between them and the grid (GH#59). */
    for(unsigned side=0;side<2;side++)
        for(unsigned corner=0;corner<4;corner++) {
            unsigned stock=(side?309:25)+(corner&1)*32;
            psx_mod_write_half(GRID_GRADIENTS+side*0x20+corner*4,grid_page?(side?stock-18:stock+18):stock);
        }
}
/* The fighter in a cell of the state-10 grid (index y * 7 + x, the
 * cursor's column and row), whatever the page: 22 for none. Without the
 * TTT1 characters, the stock table (0x80022768, the same layout). */
unsigned tekken3_ttt1_grid_character(unsigned cell) {
    if(cell>=22)return 22;
    if(!tekken3_ttt1_roster_enabled() || !team_table)return psx_mod_read_byte(0x80022768+cell*6+4)/4;
    return psx_mod_read_half(team_table+cell*6+4)/4;
}
/* Row count and width of row y on the current grid page, as drawn. */
static unsigned grid_cols(void){return grid_page?VS_TAG_COLS:GRID_COLS;}
static unsigned grid_rows(void){return grid_page?(page_cells(grid_page)+VS_TAG_COLS-1)/VS_TAG_COLS:3;}
/* Switch grid pages. A player who has confirmed (block state 4: VS,
 * Tekken Ball) keeps the choice, but their frame would sit on whatever the
 * other page has in that cell: it goes to cell 21 (0,3), drawn off screen,
 * and comes back when its page returns. So does a player who has also set
 * VS's handicap (state 12). The player blocks are 172 bytes apart from
 * 0x800B8D70: +0 state, +8 x, +12 y. */
enum { GRID_BLOCK=0x800b8d70u };
enum { GRID_BLOCK_STRIDE=172, GRID_CHOOSING=3, GRID_CONFIRMED=4, GRID_HANDICAP_SET=12 };
static int grid_confirmed_page[2]={-1,-1};
static unsigned grid_confirmed_x[2],grid_confirmed_y[2];
static void grid_availability(void);
static void places_show(void);
static void grid_switch(int step) {
    int from=grid_page;
    grid_page=page_step(from,step);write_grid_page();grid_availability();places_show();
    for(unsigned p=0;p<2;p++) {
        uint32_t b=GRID_BLOCK+p*GRID_BLOCK_STRIDE;
        unsigned st=psx_mod_read_word(b);
        if(st!=GRID_CONFIRMED && st!=GRID_HANDICAP_SET)continue;
        if(grid_confirmed_page[p]<0) {
            grid_confirmed_page[p]=from;
            grid_confirmed_x[p]=psx_mod_read_word(b+8);grid_confirmed_y[p]=psx_mod_read_word(b+12);
        }
        if(grid_confirmed_page[p]==grid_page) {
            psx_mod_write_word(b+8,grid_confirmed_x[p]);psx_mod_write_word(b+12,grid_confirmed_y[p]);
            grid_confirmed_page[p]=-1;
        } else {psx_mod_write_word(b+8,0);psx_mod_write_word(b+12,3);}
    }
    /* A player still choosing lands on the DR page's first cell that is not locked. */
    for(unsigned p=0;grid_page==DR_PAGE && p<2;p++) {
        uint32_t b=GRID_BLOCK+p*GRID_BLOCK_STRIDE;
        if(psx_mod_read_word(b)!=GRID_CHOOSING)continue;
        unsigned j=dr_first_open();
        psx_mod_write_word(b+8,j%GRID_COLS);psx_mod_write_word(b+12,j/GRID_COLS);
    }
}
/* Each player block's availability mask (+36) has one bit per fighter,
 * bit (ID & 31), cleared when the fighter joins the team. Guests 32..38
 * share bits 0..6 with stock fighters 0..6, so choosing Paul used to lock
 * P.Jack out and the reverse. Each page shows only its own fighters: while
 * the grid is open, give the bits the meaning of the page on screen, from
 * the members chosen so far (+44 count, +56 choices, ID * 4 + costume). The
 * DR characters (41..) share bits 9..20 with Jin..True Ogre: on their page
 * those bits are theirs, always available like the guests. */
static int grid_page_of(unsigned id){return tekken3_dr_character(id)>=0?DR_PAGE:tekken3_guest_character(id)>=0?TAG_PAGE:STOCK_PAGE;}
static void grid_availability(void) {
    uint32_t unlocked=psx_mod_read_word(TEKKEN3_UNLOCKED_FIGHTERS);
    for(unsigned p=0;p<2;p++) {
        uint32_t b=GRID_BLOCK+p*GRID_BLOCK_STRIDE;
        unsigned st=psx_mod_read_word(b),n=psx_mod_read_word(b+44);
        if(st<2 || st>3 || n>8)continue;
        uint32_t mask=unlocked;
        for(unsigned i=0;i<n;i++) {
            unsigned id=psx_mod_read_word(b+56+i*4)>>2;
            if(grid_page_of(id)==grid_page)mask&=~(1u<<(id&31));
        }
        if(grid_page)
            for(unsigned i=0;i<page_cells(grid_page);i++) {
                unsigned id=entry_id(page_entry(grid_page,i));int chosen=!entry_playable(page_entry(grid_page,i));
                for(unsigned i=0;i<n;i++)if(psx_mod_read_word(b+56+i*4)>>2==id)chosen=1;
                if(chosen)mask&=~(1u<<(id&31));else mask|=1u<<(id&31);
            }
        if(psx_mod_read_word(b+36)!=mask)psx_mod_write_word(b+36,mask);
    }
}
/* While a team's size is being picked (block state 1) the cursor holds
 * x = 0x8080. The grid still draws that cell's frame, y * 7 + x entries into
 * the table: past the stock table it lands off screen, past team_table in
 * zeroed memory, so a frame was drawn at (0, 0), in the border above the
 * picture, where nothing ever clears it (it stayed through the fights).
 * Park that cursor on cell 21, off screen on both pages.
 * Opening the grid does the same for one frame: the game sets the blocks
 * up (state 3) and draws the grid in the same frame, but x and y still hold
 * whatever that memory held before (text, from the modes menu) until the
 * navigation stores the cursor's cell the next frame. That frame's lookup
 * lands anywhere, here on (0, 0) (VS, 2026-09-27). Put such a cursor on
 * cell 0 as the state 10 starts, where the navigation puts it anyway. A
 * confirmed player parked on cell 21 (y = 3) keeps it. */
static void grid_park_prompt_cursor(void) {
    for(unsigned p=0;p<2;p++) {
        uint32_t b=GRID_BLOCK+p*GRID_BLOCK_STRIDE;
        unsigned st=psx_mod_read_word(b);
        if(st==GRID_CONFIRMED || st==GRID_HANDICAP_SET)continue;
        if(psx_mod_read_word(b+8)<GRID_COLS && psx_mod_read_word(b+12)<3)continue;
        if(st==1)psx_mod_write_word(b+8,21);
        else {psx_mod_write_word(b+8,0);psx_mod_write_word(b+12,0);}
    }
}
static unsigned grid_width(unsigned y) {
    unsigned cells=grid_page?page_cells(grid_page):STOCK_GRID_CELLS,left=cells-y*grid_cols();
    return left>grid_cols()?grid_cols():left;
}
/* Availability bits. The game shifts by the ID modulo 32: guests 32..38
 * land on stock fighters 0..6, which are always available. */
static uint32_t guest_bits(void) {
    uint32_t bits=0;
    for(unsigned k=0;k<roster_count && GUEST_ID+k<32;k++)bits|=1u<<(GUEST_ID+k);
    return bits;
}
static void patch_tables(void) {
    patch(0x8003ec64,0x3c038009,0x3c030000|(body_profiles>>16));
    patch(0x8003ec68,0x24636f60,0x34630000|(body_profiles&65535));
    static const uint32_t descriptors[]={0x8004efd8,0x8004f008,0x8004f29c,0x8004f374,0x8004f478,0x8004f580,0x8004f5e4,0x8004f648,0x8004f70c};
    for(unsigned i=0;i<sizeof descriptors/sizeof *descriptors;i++)
        indirect(descriptors[i],descriptors[i]==0x8004f648?0x24427d40:0x24637d40);
    indirect(0x8003618c,0x244258c4);indirect(0x800361c4,0x246358c4);
    indirect(0x800361f8,0x244658c4);indirect(0x8003623c,0x246358c4);
    bound(0x800361b0,0x5c,desc_bound());bound(0x80036214,0x5c,desc_bound());
    bound(0x80036228,0x5c,desc_bound());
    /* The ID clamp behind actor+0x16 lets 23 through; __wrap_func_8002D1DC
     * hands it 23 for every guest. */
    bound(0x8002d1e8,21,24);
    indirect(0x800363a0,0x26315a9c);
    for(uint32_t a=0x8004efb0;a<0x8004f750;a+=4) {
        uint32_t w=psx_mod_read_word(a),op=w>>26;
        unsigned imm=w&65535;
        if(op==10 || op==11) {
            if(imm==0x5d)patch(a,w,(w&0xffff0000)|desc_bound());
            else if(imm==0x16)patch(a,w,(w&0xffff0000)|select_bound());
        }
    }
    /* OPTION MODE (state 5) is the one screen that counts the set bits of this
     * word: RECORDS sizes its CHARACTER USAGE list with a population count
     * and sorts that many {ID, games} pairs from a stack array of 22, copying
     * as many IDs back; with the guests' bits (23..31) the count passed 22
     * and the overrun ended the game at PC 0 (B01). The screen never offers a
     * guest, so the bits are taken off there and put back outside it. */
    {
        uint32_t word=psx_mod_read_word(TEKKEN3_UNLOCKED_FIGHTERS),bits=guest_bits();
        word=tekken3_screen()==TEKKEN3_SCREEN_OPTIONS?word&~bits:word|bits;
        if(word!=psx_mod_read_word(TEKKEN3_UNLOCKED_FIGHTERS))psx_mod_write_word(TEKKEN3_UNLOCKED_FIGHTERS,word);
    }
    /* Every reference to the grid table is redirected to team_table, whose
     * characters follow the page. The grid itself stays the stock one:
     * seven columns, index y * 7 + x. */
    static const uint32_t positions[]={0x80052e24,0x800531b4,0x800532d0,0x800533a4,0x800534d0,0x800535d0,0x80053704,0x8005427c,0x80054414,0x8005449c,0x80054858,0x80054d10,0x80054e6c};
    for(unsigned i=0;i<sizeof positions/sizeof *positions;i++) {
        uint32_t w=psx_mod_read_word(positions[i]);
        if(w>>26==9 && (w&65535)==0x2768)indirect(positions[i],w);
    }
    /* Existing generated entry supplies a small host navigation helper.
     * RA distinguishes this call from real descriptor lookups. */
    patch(0x80053c08,0x3c02800b,0x0c014a4e);patch(0x80053c0c,0x2442df00,0);
    patch(0x8005387c,0x3c02800b,0x0c014a4e);patch(0x80053880,0x2442df00,0);
    patch(0x80052de4,0x27bdffe0,0x08014a50);patch(0x80052de8,0xafb10014,0);
    for(uint32_t a=0x80052de4;a<0x80054ee0;a+=4) {
        uint32_t w=psx_mod_read_word(a),op=w>>26;
        if((op==10 || op==11) && (w&65535)==0x58)patch(a,w,(w&0xffff0000)|team_bound()*4);
    }
}
/* Tag page tiles and palettes. The areas are saved when first covered and
 * given back when the selector closes, pixel by pixel where they still hold
 * what was uploaded (the fighters' loading may already have replaced some).
 * Two areas of each: the first sixteen guests fill the tiles at (384,16)
 * and the palette rows 480..495; the guests past them take the tiles at
 * (384,144), same texture page, and the rows 498 and 499 (x 0..255). Both
 * measured empty at the selector (2026-09-25); the loading screen keeps
 * 496/497 for its cards and 502/503 for its background.
 * Panda's and Tiger's tiles (alt_faces) follow the extra guests' at
 * (416,144); their palettes have 128 colours, one row each at (384,136),
 * then their grey copies (rows 138, 139). x 384..447 x y 136..201 measured
 * empty at the Team Battle grid and its first FIGHT screen (2026-10-01);
 * the loading cards start at x 448 (ICON_X).
 * The tiles live in places (2026-10-26): places
 * 0..17 are the ones above, one per Tag page cell, guest k in place k; the
 * DR page, which shows instead of the Tag page, puts DR character j in place
 * j. A character of another page that a screen asks for (a team member
 * chosen there, a fighter of the FIGHT screen) takes a free place, or one
 * whose character has not been asked for in the last frames and is not on
 * the page on screen (place_for). At the VS / Team Battle / Ball grid and
 * the FIGHT screens, 16 more places (MORE_*): tiles at (768,0), four by
 * four, measured unused there (x 704..831 y 0..255, 2026-10-26); no 256 x 1
 * palette row is free there, so they have 128 colours, at (896, 256 + n),
 * and their grey copies below (x 896..1023 y 256..479 unused). */
enum { TILE_W=16, TILE_H=58, AREA_W=TAG_BASE_COLS*TILE_W, AREA_H=2*TILE_H,
       EXTRA_Y=144, EXTRA_PALETTE_Y=498, EXTRA_MAX=GUEST_MAX-TAG_BASE,
       ALT_TILE_X=TILE_X+EXTRA_MAX*TILE_W, ALT_PALETTE_X=384, ALT_PALETTE_Y=136, ALT_COLOURS=128,
       MORE_PLACES=16, MORE_COLS=4, MORE_X=768, MORE_Y=0, MORE_PAGE=0x8c,
       MORE_PALETTE_X=896, MORE_PALETTE_Y=256, MORE_COLOURS=128, PLACES=GUEST_MAX+MORE_PLACES };
typedef struct { unsigned x,y,w,h; } VramArea;
static const VramArea tile_areas[3]={{TILE_X,TILE_Y,AREA_W,AREA_H},{TILE_X,EXTRA_Y,(EXTRA_MAX+ALT_FACES)*TILE_W,TILE_H},
                                     {MORE_X,MORE_Y,MORE_COLS*TILE_W,MORE_PLACES/MORE_COLS*TILE_H}};
static const VramArea palette_areas[4]={{0,TILE_PALETTE_Y,256,TAG_BASE},{0,EXTRA_PALETTE_Y,256,EXTRA_MAX},
                                        {ALT_PALETTE_X,ALT_PALETTE_Y,ALT_COLOURS,2*ALT_FACES},
                                        {MORE_PALETTE_X,MORE_PALETTE_Y,MORE_COLOURS,2*MORE_PLACES}};
/* Place p: its tile (x, y in VRAM), the areas holding tile and palette,
 * its palette (x, row; grey: the grey copy of a place past the Tag page's)
 * and texture page. */
static unsigned place_x(unsigned p) {
    return p<TAG_BASE?TILE_X+p%TAG_BASE_COLS*TILE_W:p<GUEST_MAX?TILE_X+(p-TAG_BASE)*TILE_W:MORE_X+(p-GUEST_MAX)%MORE_COLS*TILE_W;
}
static unsigned place_y(unsigned p) {
    return p<TAG_BASE?TILE_Y+p/TAG_BASE_COLS*TILE_H:p<GUEST_MAX?EXTRA_Y:MORE_Y+(p-GUEST_MAX)/MORE_COLS*TILE_H;
}
static unsigned place_tile_area(unsigned p){return p<TAG_BASE?0:p<GUEST_MAX?1:2;}
static unsigned place_palette_area(unsigned p){return p<TAG_BASE?0:p<GUEST_MAX?1:3;}
static unsigned place_palette_x(unsigned p){return p<GUEST_MAX?0:MORE_PALETTE_X;}
static unsigned place_palette_y(unsigned p,int grey) {
    return p<TAG_BASE?TILE_PALETTE_Y+p:p<GUEST_MAX?EXTRA_PALETTE_Y+p-TAG_BASE:MORE_PALETTE_Y+(grey?MORE_PLACES:0)+p-GUEST_MAX;
}
static uint32_t place_page(unsigned p){return p<GUEST_MAX?TILE_PAGE:MORE_PAGE;}
/* The icon word of place p's tile with the palette of row y (its own, or
 * a grey one): u | v << 8 | palette << 16. */
static uint32_t place_uv(unsigned p,unsigned y) {
    return ((uint32_t)((y<<6)|(place_palette_x(p)>>4))<<16)|(place_y(p)<<8)|((place_x(p)-(p<GUEST_MAX?TILE_X:MORE_X))*2);
}
/* Area buffers: the largest is a Tag page area; the places past it fill
 * one exactly (64 x 232). */
static uint16_t tile_pixels[3][AREA_H*AREA_W],tile_backup[3][AREA_H*AREA_W];
/* Palettes share the tiles' buffer size: one helper moves either. */
static uint16_t palette_pixels[4][AREA_H*AREA_W],palette_backup[4][AREA_H*AREA_W];
static int tiles_active,more_active;
/* Who holds each place (roster entry + 1, 0: free), where each entry is
 * (place + 1, 0: none), when a place's tile was last asked for (in frames
 * of tiles_frame), and whose grey icon borrows its palette row. */
static int place_owner[PLACES],entry_place[ROSTER_MAX],place_grey[PLACES];
static unsigned place_asked[PLACES],tiles_frame;
/* Palette row lent to entry k's grey icon, 0 if none (grey_palette_row). */
static int grey_row[ROSTER_MAX];
static unsigned grey_rows_used;
static void areas_in(const VramArea *a,uint16_t (*pixels)[AREA_H*AREA_W],unsigned mask) {
    for(unsigned i=0;mask>>i;i++)if(mask>>i&1)gr_vram_transfer_in(a[i].x,a[i].y,a[i].w,a[i].h,pixels[i]);
}
static void areas_out(const VramArea *a,uint16_t (*pixels)[AREA_H*AREA_W],unsigned mask) {
    for(unsigned i=0;mask>>i;i++)if(mask>>i&1)gr_vram_transfer_out(a[i].x,a[i].y,a[i].w,a[i].h,pixels[i]);
}
static int alt_faces_present(void){return alt_faces[0].ui || alt_faces[1].ui;}
/* Areas in use, a bit each: the second only when there are guests past
 * sixteen, Panda's and Tiger's tiles or DR characters (who may take places
 * 16 and 17); Panda's and Tiger's palettes are the third; the places past
 * the Tag page's once one is taken. */
static unsigned tile_mask(void) {
    return 1u|(roster_count>TAG_BASE || alt_faces_present() || dr_count?2u:0)|(more_active?4u:0);
}
static unsigned palette_mask(void){return (tile_mask()&3u)|(alt_faces_present()?4u:0)|(more_active?8u:0);}
/* Panda's or Tiger's icon word (a = 0 Panda, 1 Tiger), texture page TILE_PAGE. */
static uint32_t alt_tile_uv(unsigned a,int grey) {
    unsigned y=ALT_PALETTE_Y+(grey?ALT_FACES:0)+a;
    return ((uint32_t)((y<<6)|(ALT_PALETTE_X>>4))<<16)|(EXTRA_Y<<8)|((ALT_TILE_X+a*TILE_W-TILE_X)*2);
}
/* While the tiles are up, whatever the game writes under them (a Team
 * Battle's FIGHT screen loads the next fighters' textures into player 1's
 * band) goes into the backup: the tiles go back on top each frame, and the
 * game's content returns when they are released. */
/* Reading back costs a whole-VRAM glReadPixels on the OpenGL renderer: only
 * areas the runtime saw written since the tiles went back (gr_vram_watch) are
 * read, and only those are uploaded again. Returns the areas to upload. */
static int tile_watch[3]={-1,-1,-1},palette_watch[4]={-1,-1,-1,-1};
/* The selector copies a 2-pixel column (x 0..1, the whole VRAM height,
 * GP0 0x80) every frame, over colours 0 and 1 of the guest palette rows.
 * Those two columns stay out of the watch (they would flag every frame and
 * bring the readback back) and are simply put back each frame; the game
 * rewrites that column itself once the tiles are gone. */
enum { PALETTE_COPY_COLS=2 };
static void palette_copy_columns_in(unsigned mask) {
    static uint16_t col[AREA_H*PALETTE_COPY_COLS];
    for(unsigned a=0;mask>>a;a++) {
        if(!(mask>>a&1) || palette_areas[a].x)continue;   /* Panda's and Tiger's, the places past the Tag page's: away from the column */
        unsigned h=palette_areas[a].h;
        for(unsigned y=0;y<h;y++)for(unsigned x=0;x<PALETTE_COPY_COLS;x++)
            col[y*PALETTE_COPY_COLS+x]=palette_pixels[a][y*palette_areas[a].w+x];
        gr_vram_transfer_in(palette_areas[a].x,palette_areas[a].y,PALETTE_COPY_COLS,h,col);
    }
}
static void tiles_watch_clear(unsigned mask,unsigned pmask) {
    for(unsigned a=0;mask>>a;a++)if(mask>>a&1)gr_vram_watch_take(tile_watch[a]);
    for(unsigned a=0;pmask>>a;a++)if(pmask>>a&1)gr_vram_watch_take(palette_watch[a]);
}
/* Tile area a dirty: bit a; palette area a: bit 3 + a. */
static unsigned tiles_merge(void) {
    unsigned mask=tile_mask(),pmask=palette_mask(),dirty=0;
    static uint16_t now[AREA_H*AREA_W];
    for(unsigned a=0;mask>>a;a++)
        if(mask>>a&1 && gr_vram_watch_take(tile_watch[a])) {
            gr_vram_transfer_out(tile_areas[a].x,tile_areas[a].y,tile_areas[a].w,tile_areas[a].h,now);
            for(unsigned i=0;i<tile_areas[a].w*tile_areas[a].h;i++)if(now[i]!=tile_pixels[a][i])tile_backup[a][i]=now[i];
            dirty|=1u<<a;
        }
    for(unsigned a=0;pmask>>a;a++) {
        if(pmask>>a&1 && gr_vram_watch_take(palette_watch[a])) {
            gr_vram_transfer_out(palette_areas[a].x,palette_areas[a].y,palette_areas[a].w,palette_areas[a].h,now);
            for(unsigned i=0;i<palette_areas[a].w*palette_areas[a].h;i++)if(now[i]!=palette_pixels[a][i])palette_backup[a][i]=now[i];
            dirty|=8u<<a;
        }
    }
    return dirty;
}
/* A palette greyed as the stock grey ramp is (see grey_palette_row). */
static void grey_colours(const unsigned char *p,uint16_t *grey,unsigned n) {
    for(unsigned i=0;i<n;i++) {
        unsigned c=p[i*2]|(unsigned)p[i*2+1]<<8,r=c&31,g=(c>>5)&31,b=(c>>10)&31;
        unsigned l=(r*299+g*587+b*114)*77/100000,lb=l?l+1:0;
        grey[i]=(uint16_t)((c&0x8000)|l|l<<5|lb<<10);
        if(c && !grey[i])grey[i]=0x8000;          /* black, not transparent */
    }
}
/* HD tiles in the upper VRAM half while the 32 x 58 tiles are up: slot s
 * (place k of the Tag page, then Panda and Tiger after the 18 places) at x 64 * (s % 16),
 * y 512 + 116 * (s / 16), clear of the strong-hit cells (y 768..959). A
 * cell drawn with the icon word of a place a guest holds (place_uv, alt_tile_uv)
 * takes that guest's HD tile; a place a DR character holds (the DR page), and
 * greyed icons (another palette), keep the 32 x 58 one. The loading
 * screen's cards (state 11) take the HD tile of the player's guest from its
 * slot, in substitute slots HD_SLOTS + player.
 *
 * Between two selectors the strong-hit sparks, the PS2 lasers and Unknown's
 * wolf write there and put theirs back themselves; the stage pack does not,
 * and stays loaded after its fight (the same arena next is not loaded
 * again). So a slot is written over the loaded stage's rectangles only on
 * the selector, the grids and the loading screen (states 9, 10, 11), where
 * no stage draws, and the stage is told to put them back before it draws
 * again (tekken3_stage_high_vram_disturbed); elsewhere such a slot keeps the
 * 32 x 58 tile. A slot is used only once it holds its whole tile.
 *
 * The loading screen is where a portrait chosen on a grid first needs its
 * copy: the grids show no big portrait, so with QUICK SELECT (and in VS,
 * Team Battle, Tekken Ball) the copy is written in state 11. Refused there
 * after any fight (its stage still loaded over (192 p, 768)), the card
 * showed the 126 x 252 portrait (B172, GH#220). */
enum { HD_SLOTS=GUEST_MAX+ALT_FACES, HD_COLS=16, HD_CARDS=2, T3_FACE_COUNT=21 };
static void t3_tiles_put(void);                       /* the stock fighters' (B186), below */
static const uint16_t *t3_face_portrait(unsigned id);
static int hd_tiles_on;
void tekken3_ttt1_roster_activate(void){(void)psx_mod_gpu_high_vram_enable();}
static void hd_slot_place(unsigned slot,unsigned *x,unsigned *y){*x=(slot%HD_COLS)*HD_TILE_W;*y=512+(slot/HD_COLS)*HD_TILE_H;}
/* Whether the upper half holds px (w x h) at x, y, after writing it there if
 * it may (see above). */
static int hd_rect_ready(unsigned x,unsigned y,unsigned w,unsigned h,const uint16_t *px) {
    const uint16_t *hi=gpu_high_vram_pixels();
    if(!hi)return 0;
    unsigned r=0;
    while(r<h && !memcmp(hi+(size_t)(y-512+r)*1024+x,px+(size_t)r*w,w*2))r++;
    if(r==h)return 1;
    unsigned state=tekken3_screen();
    int stage=tekken3_stage_high_vram_used((int)x,(int)y,(int)w,(int)h);
    if(stage && state!=TEKKEN3_SCREEN_SELECTOR && state!=TEKKEN3_SCREEN_VS_GRID && state!=TEKKEN3_SCREEN_LOADING)return 0;
    if(!psx_mod_gpu_high_vram_upload((int)x,(int)y,(int)w,(int)h,px))return 0;
    if(stage)tekken3_stage_high_vram_disturbed();
    return 1;
}
static int hd_slot_ready(unsigned slot,const uint16_t *px) {
    unsigned x,y;hd_slot_place(slot,&x,&y);
    return hd_rect_ready(x,y,HD_TILE_W,HD_TILE_H,px);
}
static void hd_tile_put(unsigned slot,const uint16_t *px,uint32_t uv) {
    unsigned x,y;hd_slot_place(slot,&x,&y);
    if(hd_slot_ready(slot,px))psx_mod_gpu_sprite_hd_set(slot,TILE_PAGE,uv,TILE_W*2,TILE_H,x,y,HD_TILE_W,HD_TILE_H);
    else psx_mod_gpu_sprite_hd_clear(slot);
}
static void hd_tiles_put(void) {
    if(!gpu_high_vram_pixels())return;
    for(unsigned p=0;p<GUEST_MAX;p++) {
        int k=place_owner[p]-1;
        if(k>=0 && roster[k].hd_tile)hd_tile_put(p,roster[k].hd_tile,place_uv(p,place_palette_y(p,0)));
        else psx_mod_gpu_sprite_hd_clear(p);
    }
    for(unsigned a=0;a<ALT_FACES;a++)
        if(alt_faces[a].ui && alt_faces[a].hd_tile)hd_tile_put(GUEST_MAX+a,alt_faces[a].hd_tile,alt_tile_uv(a,0));
    t3_tiles_put();
    hd_tiles_on=1;
}
static void hd_portraits_clear(void);
static void hd_tiles_clear(void) {
    hd_portraits_clear();
    if(!hd_tiles_on)return;
    for(unsigned s=0;s<HD_SLOTS+HD_CARDS+T3_FACE_COUNT+2;s++)psx_mod_gpu_sprite_hd_clear(s);  /* + True Ogre's strips */
    hd_tiles_on=0;
}
/* Where player p's loading card takes its HD tile (x < 0: none), for
 * tekken3_ttt1_roster_high_vram_used. */
static int card_x[2]={-1,-1},card_y[2];
/* Player p's loading card (icon word `uv`, page ICON_PAGE) from g's HD tile, or the 32 x 58 card. */
static void hd_card_put(unsigned p,const Tekken3Guest *g,uint32_t uv) {
    int slot=-1;
    if(g && g->hd_tile) {
        for(unsigned p=0;p<GUEST_MAX;p++)if(place_owner[p] && roster[place_owner[p]-1].hd_tile==g->hd_tile)slot=(int)p;
        for(unsigned a=0;a<ALT_FACES;a++)if(alt_faces[a].hd_tile==g->hd_tile)slot=(int)(GUEST_MAX+a);
    }
    unsigned x,y;
    if(slot>=0 && hd_slot_ready((unsigned)slot,g->hd_tile)) {
        hd_slot_place((unsigned)slot,&x,&y);
        psx_mod_gpu_sprite_hd_set(HD_SLOTS+p,ICON_PAGE,uv,TILE_W*2,TILE_H,x,y,HD_TILE_W,HD_TILE_H);
        hd_tiles_on=1;
        if(p<2){card_x[p]=(int)x;card_y[p]=(int)y;}
    } else {
        psx_mod_gpu_sprite_hd_clear(HD_SLOTS+p);
        if(p<2)card_x[p]=-1;
    }
}
/* HD portraits: player p's big portrait (selector, loading screen) is the
 * game's 126 x 252 TIM at texture page 0x9C + p (8 bits, u 2..128), its
 * bands' palettes on row 502 + p, x 256..511, drawn as textured quads in
 * strips (measured 2026-11-01). While the decoder last gave player p a
 * guest's portrait (or Panda's, Tiger's) with an HD copy, the copy goes to
 * the upper half at (192 * p, 768) and those quads take it
 * (psx_mod_gpu_texture_hd_set slot p); a stock portrait clears it. */
static const uint16_t *portrait_face[2];
static void hd_portrait_put(unsigned p) {
    const uint16_t *px=portrait_face[p];
    unsigned x=192*p,y=768;
    if(px && hd_rect_ready(x,y,HD_PORTRAIT_W,HD_PORTRAIT_H,px))
        psx_mod_gpu_texture_hd_set(p,0x9c+p,502+p,256,512,2,0,126,252,x,y,HD_PORTRAIT_W,HD_PORTRAIT_H);
    else psx_mod_gpu_texture_hd_clear(p);
}
static void hd_portrait_pixels(int p,const uint16_t *px) {
    if(p<0 || p>1)return;
    portrait_face[p]=px;
    if(gpu_high_vram_pixels())hd_portrait_put((unsigned)p);
}
static void hd_portrait_face(int p,const Tekken3Guest *g){hd_portrait_pixels(p,g?g->hd_portrait:NULL);}
static void hd_portraits_tick(void) {
    if(!gpu_high_vram_pixels())return;
    for(unsigned p=0;p<2;p++)if(portrait_face[p])hd_portrait_put(p);
}
static void hd_portraits_clear(void) {
    for(unsigned p=0;p<2;p++) {
        if(portrait_face[p])psx_mod_gpu_texture_hd_clear(p);
        portrait_face[p]=NULL;
    }
}
/* Entry k's tile in 128 colours, for the places past the Tag page's (a
 * design choice, 2026-10-26): the colours its pixels use, the two closest
 * merged into the more used one until 128 are left, transparency (0) kept
 * apart; the pixels follow. The tiles use 88 to 169 colours. Made once. */
static uint16_t reduced_palette[ROSTER_MAX][MORE_COLOURS];
static unsigned char reduced_pixels[ROSTER_MAX][TILE_W*2*TILE_H];
static unsigned char reduced_made[ROSTER_MAX];
static void reduce_colours(unsigned k) {
    if(reduced_made[k])return;
    const unsigned char *p=roster[k].ui+roster[k].ui_offsets[2];
    uint16_t colour[256];unsigned count[256]={0},n=0;
    int slot[256],to[256];               /* palette index -> colour; colour -> the one it merged into */
    for(unsigned i=0;i<256;i++){slot[i]=-1;to[i]=(int)i;}
    for(unsigned i=0;i<TILE_W*2*TILE_H;i++) {
        unsigned c=p[544+i];
        if(slot[c]<0) {
            uint16_t v=(uint16_t)(p[20+c*2]|p[21+c*2]<<8);
            unsigned j=0;
            while(j<n && colour[j]!=v)j++;
            if(j==n)colour[n++]=v;
            slot[c]=(int)j;
        }
        count[slot[c]]++;
    }
    for(unsigned left=n;left>MORE_COLOURS;left--) {
        unsigned best=~0u;int a=-1,b=-1;
        for(unsigned i=0;i<n;i++)for(unsigned j=i+1;j<n;j++) {
            if(to[i]!=(int)i || to[j]!=(int)j || !colour[i] || !colour[j])continue;
            int dr=(colour[i]&31)-(colour[j]&31),dg=(colour[i]>>5&31)-(colour[j]>>5&31),db=(colour[i]>>10&31)-(colour[j]>>10&31);
            unsigned d=(unsigned)(3*dr*dr+4*dg*dg+2*db*db);
            if(d<best){best=d;a=(int)i;b=(int)j;}
        }
        if(a<0)break;
        if(count[a]<count[b]){int t=a;a=b;b=t;}
        count[a]+=count[b];
        for(unsigned i=0;i<n;i++)if(to[i]==b)to[i]=a;
    }
    unsigned out[256]={0},m=0;
    for(unsigned i=0;i<n;i++)if(to[i]==(int)i && m<MORE_COLOURS){out[i]=m;reduced_palette[k][m++]=colour[i];}
    for(unsigned i=m;i<MORE_COLOURS;i++)reduced_palette[k][i]=0;
    for(unsigned i=0;i<TILE_W*2*TILE_H;i++)reduced_pixels[k][i]=(unsigned char)out[to[slot[p[544+i]]]];
    reduced_made[k]=1;
}
/* Place p's tile and palette (and grey copy past the Tag page's) into the
 * area buffers, from its owner. */
static void place_fill(unsigned p) {
    int k=place_owner[p]-1;
    if(k<0 || !roster[k].ui)return;
    const unsigned char *src=roster[k].ui+roster[k].ui_offsets[2],*pixels=src+544;
    const VramArea *t=&tile_areas[place_tile_area(p)],*pa=&palette_areas[place_palette_area(p)];
    uint16_t *row=&palette_pixels[place_palette_area(p)][(place_palette_y(p,0)-pa->y)*pa->w+place_palette_x(p)-pa->x];
    if(p<GUEST_MAX)memcpy(row,src+20,512);
    else {
        reduce_colours((unsigned)k);pixels=reduced_pixels[k];
        memcpy(row,reduced_palette[k],MORE_COLOURS*2);
        grey_colours((const unsigned char*)reduced_palette[k],row+MORE_PLACES*pa->w,MORE_COLOURS);
    }
    uint16_t *tile=tile_pixels[place_tile_area(p)];
    for(unsigned y=0;y<TILE_H;y++)
        memcpy(&tile[(place_y(p)-t->y+y)*t->w+place_x(p)-t->x],pixels+y*TILE_W*2,TILE_W*2);
}
/* Place p from the buffers to VRAM: its tile and palette rows only, so that
 * nothing the game wrote around them since the last merge is lost. */
static void place_upload(unsigned p) {
    static uint16_t rect[TILE_W*TILE_H];
    const VramArea *t=&tile_areas[place_tile_area(p)],*pa=&palette_areas[place_palette_area(p)];
    for(unsigned y=0;y<TILE_H;y++)
        memcpy(&rect[y*TILE_W],&tile_pixels[place_tile_area(p)][(place_y(p)-t->y+y)*t->w+place_x(p)-t->x],TILE_W*2);
    gr_vram_transfer_in(place_x(p),place_y(p),TILE_W,TILE_H,rect);
    for(int grey=0;grey<=(p>=GUEST_MAX);grey++) {
        unsigned y=place_palette_y(p,grey);
        gr_vram_transfer_in(place_palette_x(p),y,p<GUEST_MAX?256:MORE_COLOURS,1,
                            &palette_pixels[place_palette_area(p)][(y-pa->y)*pa->w+place_palette_x(p)-pa->x]);
    }
}
/* The places past the Tag page's come up with the first one taken: their
 * VRAM is saved as the other areas' is when the tiles go up. */
static void more_up(void) {
    if(more_active)return;
    gr_vram_transfer_out(tile_areas[2].x,tile_areas[2].y,tile_areas[2].w,tile_areas[2].h,tile_backup[2]);
    gr_vram_transfer_out(palette_areas[3].x,palette_areas[3].y,palette_areas[3].w,palette_areas[3].h,palette_backup[3]);
    memcpy(tile_pixels[2],tile_backup[2],sizeof tile_pixels[2]);memcpy(palette_pixels[3],palette_backup[3],sizeof palette_pixels[3]);
    gr_vram_watch_take(tile_watch[2]);gr_vram_watch_take(palette_watch[3]);
    more_active=1;
}
/* Place p to entry k: what p held and where k was are let go. */
static void place_set(unsigned p,unsigned k) {
    if(place_owner[p])entry_place[place_owner[p]-1]=0;
    if(entry_place[k])place_owner[entry_place[k]-1]=0;
    place_owner[p]=(int)k+1;entry_place[k]=(int)p+1;place_asked[p]=tiles_frame;
    if(p>=GUEST_MAX && tiles_active)more_up();
    place_fill(p);
    if(tiles_active)place_upload(p);
}
/* Places 0.. go to the characters of the DR page while it is on screen,
 * else to the Tag page's, as before the DR page: guest k in place k. */
static void places_show(void) {
    int dr=page_on_screen()==DR_PAGE;
    for(unsigned p=0;p<GUEST_MAX;p++) {
        unsigned k=dr?GUEST_MAX+p:p;
        if(entry_on_page(dr?DR_PAGE:TAG_PAGE,k) && place_owner[p]!=(int)k+1)place_set(p,k);
    }
}
/* The place of entry k, for a tile a screen asks for: the one it holds,
 * else a free one, else the one asked for longest ago, if not in the last
 * frames, whose character is not on the page on screen and lends no grey
 * icon its palette row. The places past the Tag page's only at the grid and
 * the FIGHT screens, where they were measured unused. -1: none ("?"). */
static int team_screen(unsigned state);
static int place_for(unsigned k) {
    if(entry_place[k]){place_asked[entry_place[k]-1]=tiles_frame;return entry_place[k]-1;}
    if(!tiles_active || !entry_used(k) || !roster[k].ui)return -1;
    unsigned state=tekken3_screen(),limit=state==TEKKEN3_SCREEN_VS_GRID || team_screen(state)?PLACES:GUEST_MAX;
    int on=page_on_screen(),best=-1,oldest=-1;
    for(unsigned p=0;p<limit && best<0;p++)
        if(!place_owner[p] && (p>=GUEST_MAX || tile_mask()>>place_tile_area(p)&1))best=(int)p;
    for(unsigned p=0;p<limit;p++) {
        int o=place_owner[p]-1;
        if(o<0 || place_grey[p] || entry_on_page(on,(unsigned)o) || tiles_frame-place_asked[p]<3)continue;
        if(oldest<0 || place_asked[p]<place_asked[oldest])oldest=(int)p;
    }
    if(best<0)best=oldest;
    if(best<0)return -1;
    place_set((unsigned)best,k);
    return best;
}
static void tiles_upload(void) {
    hd_tiles_put();
    hd_portraits_tick();
    for(unsigned a=0;a<3;a++)if(tile_watch[a]<0)
        tile_watch[a]=gr_vram_watch(tile_areas[a].x,tile_areas[a].y,tile_areas[a].w,tile_areas[a].h);
    for(unsigned a=0;a<4;a++)if(palette_watch[a]<0) {
        unsigned skip=palette_areas[a].x?0:PALETTE_COPY_COLS;
        palette_watch[a]=gr_vram_watch(palette_areas[a].x+skip,palette_areas[a].y,palette_areas[a].w-skip,palette_areas[a].h);
    }
    tiles_frame++;
    if(!tiles_active) {
        for(unsigned k=0;k<ROSTER_MAX;k++)grey_row[k]=entry_place[k]=0;
        for(unsigned p=0;p<PLACES;p++)place_owner[p]=place_grey[p]=0;
        grey_rows_used=0;more_active=0;
        areas_out(tile_areas,tile_backup,tile_mask());areas_out(palette_areas,palette_backup,palette_mask());
        memcpy(tile_pixels,tile_backup,sizeof tile_pixels);memcpy(palette_pixels,palette_backup,sizeof palette_pixels);
        places_show();
        for(unsigned a=0;a<ALT_FACES;a++) {
            if(!alt_faces[a].ui)continue;
            const unsigned char *p=alt_faces[a].ui+alt_faces[a].ui_offsets[2];
            unsigned x=ALT_TILE_X+a*TILE_W-tile_areas[1].x,w=tile_areas[1].w;
            memcpy(&palette_pixels[2][a*ALT_COLOURS],p+20,ALT_COLOURS*2);
            grey_colours(p+20,&palette_pixels[2][(ALT_FACES+a)*ALT_COLOURS],ALT_COLOURS);
            for(unsigned y=0;y<TILE_H;y++)
                memcpy(&tile_pixels[1][y*w+x],p+544+y*TILE_W*2,TILE_W*2);
        }
        tiles_active=1;
    } else {
        unsigned dirty=tiles_merge(),mask=tile_mask(),pmask=palette_mask();
        for(unsigned a=0;mask>>a;a++)
            if(dirty&1u<<a)gr_vram_transfer_in(tile_areas[a].x,tile_areas[a].y,tile_areas[a].w,tile_areas[a].h,tile_pixels[a]);
        for(unsigned a=0;pmask>>a;a++)
            if(dirty&8u<<a)gr_vram_transfer_in(palette_areas[a].x,palette_areas[a].y,palette_areas[a].w,palette_areas[a].h,palette_pixels[a]);
        palette_copy_columns_in(pmask);
        tiles_watch_clear(mask,pmask);
        return;
    }
    areas_in(tile_areas,tile_pixels,tile_mask());areas_in(palette_areas,palette_pixels,palette_mask());
    tiles_watch_clear(tile_mask(),palette_mask());
}
/* A defeated team member's icon (Team Battle's FIGHT screen and results):
 * the icon routine's flag 0x20 swaps its palette for the stock grey ramp
 * (256, 501), which follows the order of the stock palettes, not a guest's:
 * a guest came out black. Its icon keeps its own palette, greyed as the
 * ramp is (about 0.77 of the luminance, blue one step up), in the palette
 * row of a place whose character is in neither team and not drawn (the
 * tiles' rows are all taken outside the Team screens), and the flag goes.
 * None free: the colours stay. A place past the Tag page's has its own grey
 * copy. */
static int team_member(unsigned k) {
    for(unsigned p=0;p<2;p++)for(unsigned i=0;i<8;i++)
        if((psx_mod_read_byte(0x800afae1+13*p+i)>>2)==entry_id(k))return 1;
    return 0;
}
static void palette_row_set(unsigned y,const uint16_t *colours) {
    for(unsigned a=0;a<2;a++)
        if(tile_mask()>>a&1 && y>=palette_areas[a].y && y<palette_areas[a].y+palette_areas[a].h)
            memcpy(&palette_pixels[a][(y-palette_areas[a].y)*256],colours,512);
    gr_vram_transfer_in(0,y,256,1,colours);
}
static int grey_palette_row(unsigned k) {
    if(grey_row[k])return grey_row[k];
    int own=entry_place[k]-1;
    if(own<0)return 0;
    if(own>=GUEST_MAX)return grey_row[k]=(int)place_palette_y((unsigned)own,1);
    for(unsigned f=0;f<GUEST_MAX;f++) {
        int o=place_owner[f]-1;
        if((int)f==own || place_grey[f] || !(tile_mask()>>place_tile_area(f)&1))continue;
        if(o>=0 && (team_member((unsigned)o) || tiles_frame-place_asked[f]<3))continue;
        unsigned y=place_palette_y(f,0);
        uint16_t grey[256];
        grey_colours(roster[k].ui+roster[k].ui_offsets[2]+20,grey,256);
        palette_row_set(y,grey);
        place_grey[f]=(int)k+1;grey_row[k]=(int)y;grey_rows_used=1;
        return (int)y;
    }
    return 0;
}
/* Back to each place's own colours in the rows lent (the grid shows them),
 * or to what the game had there for a free place. */
static void grey_rows_release(void) {
    if(!grey_rows_used)return;
    for(unsigned k=0;k<ROSTER_MAX;k++)grey_row[k]=0;
    for(unsigned f=0;f<GUEST_MAX;f++) {
        if(!place_grey[f])continue;
        place_grey[f]=0;
        if(!tiles_active)continue;
        int o=place_owner[f]-1;unsigned y=place_palette_y(f,0),a=place_palette_area(f);
        palette_row_set(y,o>=0?(const uint16_t*)(roster[o].ui+roster[o].ui_offsets[2]+20):&palette_backup[a][(y-palette_areas[a].y)*256]);
    }
    grey_rows_used=0;
}
/* Time Attack's end: TIME ATTACK CLEAR and YOUR TIME (state 13), then the
 * name entry (16). Their icons of the player and of the fighters beaten are
 * the stock sheet's, by ID: a guest's comes from its Tag page tile, put up
 * at the first such icon (as on Team Battle's loading screen) and kept
 * until the end. */
static int time_attack_end(unsigned state) {
    return (state==13 || state==TEKKEN3_SCREEN_NAME_ENTRY) && tekken3_mode()==TEKKEN3_MODE_TIME_ATTACK;
}
/* Team Battle's FIGHT screen (FIGHT 1, 2...: the teams lined up): a few
 * frames of state 11, then state 8 before the fight's own phases (phase 3
 * there, 6 and on once the fighters show). */
static int team_screen(unsigned state) {
    return tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE &&
        (state==TEKKEN3_SCREEN_LOADING || (state==TEKKEN3_SCREEN_FIGHT && tekken3_phase()<TEKKEN3_FIGHT_PHASE_READY));
}
/* The tiles' areas are the runtime's while they are up: player 2's strong-hit
 * pack (x 496, tekken3_ttt1_combat.c) under Panda's and Tiger's palettes
 * waits for tiles_release, which hands it back. */
int tekken3_ttt1_tiles_up(void){return tiles_active;}
static void tiles_release(void) {
    hd_tiles_clear();
    if(!tiles_active)return;
    tiles_merge();
    areas_in(tile_areas,tile_backup,tile_mask());areas_in(palette_areas,palette_backup,palette_mask());
    tiles_active=more_active=0;
}
/* The attract CHARACTERS ranking lists a guest under a stock fighter's slot
 * (tekken3_ttt1_records.c) and draws that slot's icon: 8bpp, 32 x 58, at the
 * page, u, v and palette of the game's icon table (0x8002152C + 8 * slot;
 * page (896, 0), palette (256, 480 + ID) for the stock fighters). While the
 * ranking is up, the guest's Tag page tile and palette take that icon's
 * place in VRAM; the stock icon comes back after. */
enum { RANKING_FACE_SLOTS=22 };
static uint16_t face_backup[RANKING_FACE_SLOTS][TILE_H*TILE_W],face_palette_backup[RANKING_FACE_SLOTS][256];
static int face_lent[RANKING_FACE_SLOTS];
static int icon_place(unsigned slot,unsigned *x,unsigned *y,unsigned *cx,unsigned *cy) {
    uint32_t w=psx_mod_read_word(0x8002152c+slot*8),page=psx_mod_read_word(0x8002152c+slot*8+4)&0xffff;
    if(((page>>7)&3)!=1)return 0;
    *x=(page&15)*64+(w&255)/2;*y=((page>>4)&1)*256+((w>>8)&255);
    *cx=((w>>16)&63)*16;*cy=(w>>22)&511;
    return *x+TILE_W<=1024 && *y+TILE_H<=512 && *cx+256<=1024;
}
/* A slot can lend its icon only if no other stock icon shares any of its
 * rows: True Ogre's (20, v 0) and Paul's (0, v 24) overlap on the sheet,
 * and the lower half of a guest put there showed Paul. */
int tekken3_ranking_face_ok(unsigned slot) {
    unsigned x,y,cx,cy;
    if(slot>=RANKING_FACE_SLOTS || !icon_place(slot,&x,&y,&cx,&cy))return 0;
    for(unsigned o=0;o<RANKING_FACE_SLOTS;o++) {
        unsigned ox,oy,ocx,ocy;
        if(o==slot || !icon_place(o,&ox,&oy,&ocx,&ocy))continue;
        if(ox<x+TILE_W && x<ox+TILE_W && oy<y+TILE_H && y<oy+TILE_H)return 0;
        if(ocx==cx && ocy==cy)return 0;
    }
    return 1;
}
/* Face g's tile and palette over stock icon `slot`. */
static void face_lend(unsigned slot,const Tekken3Guest *g) {
    unsigned x,y,cx,cy;
    if(!g || !g->ui || slot>=RANKING_FACE_SLOTS || !icon_place(slot,&x,&y,&cx,&cy))return;
    if(!face_lent[slot]) {
        gr_vram_transfer_out(x,y,TILE_W,TILE_H,face_backup[slot]);
        gr_vram_transfer_out(cx,cy,256,1,face_palette_backup[slot]);
        face_lent[slot]=1;
    }
    const unsigned char *p=g->ui+g->ui_offsets[2];
    gr_vram_transfer_in(x,y,TILE_W,TILE_H,(const uint16_t*)(p+544));
    gr_vram_transfer_in(cx,cy,256,1,(const uint16_t*)(p+20));
}
void tekken3_ranking_face(unsigned slot,unsigned id) {
    int k=tekken3_guest_character(id);
    if(k>=0)face_lend(slot,&roster[k]);
}
/* Set while Time Attack's end screens lend icons (time_attack_beaten). */
static int faces_held;
void tekken3_ranking_faces_restore(void) {
    if(faces_held)return;
    for(unsigned slot=0;slot<RANKING_FACE_SLOTS;slot++) {
        unsigned x,y,cx,cy;
        if(!face_lent[slot])continue;
        face_lent[slot]=0;
        if(!icon_place(slot,&x,&y,&cx,&cy))continue;
        gr_vram_transfer_in(x,y,TILE_W,TILE_H,face_backup[slot]);
        gr_vram_transfer_in(cx,cy,256,1,face_palette_backup[slot]);
    }
}
/* The stock fighters' HD faces (B186, GH#239). Beside the guests' HD tiles
 * (F28) the stock 32 x 58 tiles showed their texels. Tekken 3's arcade
 * selector holds each face in its 168 x 252 portrait about twice as fine as
 * its 44 x 58 tile: the setup cuts the HD tile from the portrait at the
 * tile's framing, over the tile's own background, and keeps the portrait
 * (tools/arcade_stages/faces.py, beside the arcade stage packs:
 * face-NN-tile-hd.bin 64 x 116, face-NN-portrait-hd.bin 168 x 252, NN the
 * ID). Without them (no tekken3.zip), and for Gon, Anna and Dr. B (absent
 * from the arcade, or drawn otherwise there), the tile is the stock one
 * doubled here from VRAM (Lanczos 3, then a light unsharp mask), and the
 * portrait stays the stock one. IDs 0..20; the icon table's 21 is rewritten
 * for each guest's cell. A lent icon (face_lend) keeps its
 * 32 x 58 tile.
 *
 * True Ogre (20) is no 32 x 58 sprite: his tile lies over the top of
 * Paul's, as three 32 x 24 strips side by side (u 128, 160, 192, v 0), drawn
 * one under the other, 24, 24 and 10 rows high (measured on the Team Battle
 * grid, gpu_frame_dump). Each strip takes its rows of his HD tile.
 *
 * Upper-half places: after the guests' 20, the rest of their second row
 * (12), then a row at y 768 from x 384 (9), right of the portraits' copies
 * (x 0..359). Substitute slots T3_SPRITE0 + ID, True Ogre's second and
 * third strips after the 21. */
enum { T3_FACES=T3_FACE_COUNT, T3_SPRITE0=HD_SLOTS+HD_CARDS };
typedef struct {
    uint16_t *tile,*portrait;                   /* the setup's files, or NULL */
    uint16_t smooth[HD_TILE_W*HD_TILE_H];       /* the stock tile doubled */
    uint16_t source[TILE_W*TILE_H+256];         /* ... from these texels and palette */
    int smooth_ok;
} T3Face;
static T3Face t3_faces[T3_FACES];
static int t3_faces_loaded;
static uint16_t *t3_face_file(unsigned id,const char *what,unsigned w,unsigned h) {
    char path[4096];const char *dir=tekken3_arcade_stages_dir();
    if(!dir || snprintf(path,sizeof path,"%s/face-%02u-%s-hd.bin",dir,id,what)>=(int)sizeof path)return NULL;
    FILE *f=fopen(path,"rb");if(!f)return NULL;
    uint16_t *px=malloc((size_t)w*h*2);
    if(!(px && fread(px,2,(size_t)w*h,f)==(size_t)w*h && fgetc(f)==EOF)) {
        fprintf(stderr,"stock faces: %s is not %u x %u halfwords, not used\n",path,w,h);
        free(px);px=NULL;
    }
    fclose(f);
    return px;
}
static void t3_faces_load(void) {
    if(t3_faces_loaded)return;
    t3_faces_loaded=1;
    unsigned tiles=0,portraits=0;
    for(unsigned id=0;id<T3_FACES;id++) {
        t3_faces[id].tile=t3_face_file(id,"tile",HD_TILE_W,HD_TILE_H);
        t3_faces[id].portrait=t3_face_file(id,"portrait",HD_PORTRAIT_W,HD_PORTRAIT_H);
        tiles+=t3_faces[id].tile!=NULL;portraits+=t3_faces[id].portrait!=NULL;
    }
    fprintf(stderr,"stock faces: %u arcade HD tiles, %u arcade portraits (%s); the other tiles doubled from the PS1's\n",
            tiles,portraits,tekken3_arcade_stages_dir());
}
static float lanczos3(float x) {
    if(x>-1e-6f && x<1e-6f)return 1.f;
    if(x<=-3.f || x>=3.f)return 0.f;
    float a=3.14159265f*x;
    return 3.f*sinf(a)*sinf(a/3.f)/(a*a);
}
/* n RGB samples (stride ss floats) to m (stride ds), Lanczos 3, edges clamped. */
static void resample3(const float *s,int n,int ss,float *d,int m,int ds) {
    float scale=(float)n/(float)m;
    for(int j=0;j<m;j++) {
        float c=((float)j+.5f)*scale-.5f,acc[3]={0,0,0},wsum=0;
        int lo=(int)floorf(c)-2;
        for(int i=lo;i<lo+6;i++) {
            float w=lanczos3((float)i-c);
            int k=i<0?0:i>=n?n-1:i;
            for(int ch=0;ch<3;ch++)acc[ch]+=w*s[k*ss+ch];
            wsum+=w;
        }
        for(int ch=0;ch<3;ch++)d[j*ds+ch]=acc[ch]/wsum;
    }
}
/* The stock tile (8 bits, 32 x 58, then its palette) doubled to 64 x 116
 * 15-bit texels: Lanczos 3 both ways, then u + 0.6 (u - gauss(u, 1)). */
static void t3_smooth(const uint16_t *src,uint16_t *out) {
    enum { SW=TILE_W*2, SH=TILE_H, DW=HD_TILE_W, DH=HD_TILE_H };
    static float a[SH][SW][3],b[SH][DW][3],u[DH][DW][3],t[DH][DW][3];
    const uint16_t *pal=src+TILE_W*TILE_H;
    for(int y=0;y<SH;y++)for(int x=0;x<SW;x++) {
        uint16_t c=pal[(src[y*TILE_W+x/2]>>((x&1)*8))&255];
        a[y][x][0]=(float)(c&31)*255.f/31.f;a[y][x][1]=(float)((c>>5)&31)*255.f/31.f;a[y][x][2]=(float)((c>>10)&31)*255.f/31.f;
    }
    for(int y=0;y<SH;y++)resample3(&a[y][0][0],SW,3,&b[y][0][0],DW,3);
    for(int x=0;x<DW;x++)resample3(&b[0][x][0],SH,DW*3,&u[0][x][0],DH,DW*3);
    float g[7],gs=0;
    for(int i=0;i<7;i++){g[i]=expf(-(float)((i-3)*(i-3))/2.f);gs+=g[i];}
    for(int y=0;y<DH;y++)for(int x=0;x<DW;x++)for(int ch=0;ch<3;ch++) {
        float s=0;
        for(int i=0;i<7;i++){int k=x+i-3;k=k<0?0:k>=DW?DW-1:k;s+=g[i]*u[y][k][ch];}
        t[y][x][ch]=s/gs;
    }
    for(int y=0;y<DH;y++)for(int x=0;x<DW;x++) {
        unsigned v=0;
        for(int ch=0;ch<3;ch++) {
            float s=0;
            for(int i=0;i<7;i++){int k=y+i-3;k=k<0?0:k>=DH?DH-1:k;s+=g[i]*t[k][x][ch];}
            float o=u[y][x][ch]+.6f*(u[y][x][ch]-s/gs);
            o=o<0?0:o>255?255:o;
            v|=(unsigned)((o*31.f+127.f)/255.f)<<(5*ch);
        }
        out[y*DW+x]=(uint16_t)(v?v:0x8000);
    }
}
enum { OGRE_STRIPS=3, OGRE_STRIP_H=24 };
static const unsigned ogre_strip_rows[OGRE_STRIPS]={24,24,10};
/* ID's HD tile: the setup's, else the stock tile in VRAM doubled (again
 * only when its texels or palette changed); NULL if its icon is not an 8-bit
 * one in the lower half. */
static const uint16_t *t3_face_tile(unsigned id) {
    T3Face *f=&t3_faces[id];
    if(f->tile)return f->tile;
    unsigned x,y,cx,cy;
    const uint16_t *vram=gpu_get_vram();
    if(!vram || !icon_place(id,&x,&y,&cx,&cy))return NULL;
    uint16_t src[TILE_W*TILE_H+256];
    for(unsigned r=0;r<TILE_H;r++) {
        unsigned sx=x,sy=y+r;
        if(id==TEKKEN3_T3_TRUE_OGRE){sx=x+(r/OGRE_STRIP_H)*TILE_W;sy=y+r%OGRE_STRIP_H;}  /* his three strips */
        memcpy(src+r*TILE_W,vram+(size_t)sy*1024+sx,TILE_W*2);
    }
    memcpy(src+TILE_W*TILE_H,vram+(size_t)cy*1024+cx,512);
    if(!f->smooth_ok || memcmp(src,f->source,sizeof src)) {
        memcpy(f->source,src,sizeof src);
        t3_smooth(src,f->smooth);
        f->smooth_ok=1;
    }
    return f->smooth;
}
static void t3_place(unsigned id,unsigned *x,unsigned *y) {
    unsigned q=HD_SLOTS+id;
    if(q<2*HD_COLS){hd_slot_place(q,x,y);return;}
    q-=2*HD_COLS;*x=384+(q%10)*HD_TILE_W;*y=768+(q/10)*HD_TILE_H;
}
/* The loading screen (state 11, then 8 before the fight): only the players'
 * portraits and cards draw from the upper half there. */
static int roster_loading(void) {
    unsigned state=tekken3_screen();
    return state==TEKKEN3_SCREEN_LOADING || (state==TEKKEN3_SCREEN_FIGHT && tekken3_phase()<TEKKEN3_FIGHT_PHASE_READY);
}
static int rect_hit(int x,int y,int w,int h,int rx,int ry,int rw,int rh) {
    return x<rx+rw && rx<x+w && y<ry+rh && ry<y+h;
}
/* What tekken3_ttt1_roster_high_vram_used reports, to see it change: 0 nothing,
 * 1 the selector's whole set, else the loading screen's pieces. */
int tekken3_ttt1_roster_high_vram_mode(void) {
    if(!tiles_active && !portrait_face[0] && !portrait_face[1])return 0;
    if(!roster_loading())return 1;
    return 2|(card_x[0]>=0)<<2|(card_x[1]>=0)<<3|(portrait_face[0]!=0)<<4|(portrait_face[1]!=0)<<5|
           (int)(psx_mod_read_half(TEKKEN3_FIGHTER_IDS)&63)<<6|(int)(psx_mod_read_half(TEKKEN3_FIGHTER_IDS+2)&63)<<12|
           team_screen(tekken3_screen())<<18;
}
/* The upper half this file takes while its tiles or portraits are up: on the
 * selectors, the 2 x 16 tile slots, the two portraits, the stock tiles past
 * the slots; on the loading screen, the players' portraits, their guests'
 * card tiles and their stock fighters' tiles (the arcade HUD keeps clear of
 * them, src/tekken3_arcade_hud.c); nothing otherwise (in fights the others
 * write there and put theirs back). */
int tekken3_ttt1_roster_high_vram_used(int x,int y,int w,int h) {
    if(!tiles_active && !portrait_face[0] && !portrait_face[1])return 0;
    if(roster_loading()) {
        for(unsigned p=0;p<2;p++) {
            if(portrait_face[p] && rect_hit(x,y,w,h,192*(int)p,768,HD_PORTRAIT_W,HD_PORTRAIT_H))return 1;
            if(card_x[p]>=0 && rect_hit(x,y,w,h,card_x[p],card_y[p],HD_TILE_W,HD_TILE_H))return 1;
            unsigned id=psx_mod_read_half(TEKKEN3_FIGHTER_IDS+2*p),tx,ty;
            if(id<T3_FACES) {
                t3_place(id,&tx,&ty);
                if(rect_hit(x,y,w,h,(int)tx,(int)ty,HD_TILE_W,HD_TILE_H))return 1;
            }
        }
        /* Team Battle's FIGHT screen lines both teams up: every member's
         * icon (the team entries at 0x800AFAE1, 13 bytes a team, ID * 4 +
         * costume) draws its HD tile, and the alternative faces' too. */
        if(team_screen(tekken3_screen())) {
            unsigned tx,ty;
            for(unsigned a=0;a<ALT_FACES;a++) {
                hd_slot_place(GUEST_MAX+a,&tx,&ty);
                if(rect_hit(x,y,w,h,(int)tx,(int)ty,HD_TILE_W,HD_TILE_H))return 1;
            }
            for(unsigned p=0;p<2;p++)for(unsigned i=0;i<8;i++) {
                unsigned id=psx_mod_read_byte(0x800afae1+13*p+i)>>2;
                if(id<T3_FACES)t3_place(id,&tx,&ty);
                else if(id>=GUEST_ID && id<GUEST_ID+roster_count)hd_slot_place(id-GUEST_ID,&tx,&ty);
                else continue;
                if(rect_hit(x,y,w,h,(int)tx,(int)ty,HD_TILE_W,HD_TILE_H))return 1;
            }
        }
        return 0;
    }
    static const int r[3][4]={ {0,512,HD_COLS*HD_TILE_W,2*HD_TILE_H},
                               {0,768,192+HD_PORTRAIT_W,HD_PORTRAIT_H},
                               {384,768,10*HD_TILE_W,((T3_FACES+HD_SLOTS-2*HD_COLS+9)/10)*HD_TILE_H} };
    for(unsigned i=0;i<3;i++)
        if(x<r[i][0]+r[i][2] && r[i][0]<x+w && y<r[i][1]+r[i][3] && r[i][1]<y+h)return 1;
    return 0;
}
static void t3_tiles_put(void) {
    t3_faces_load();
    for(unsigned id=0;id<T3_FACES;id++) {
        unsigned slot=T3_SPRITE0+id,x,y;
        const uint16_t *px=id<RANKING_FACE_SLOTS && face_lent[id]?NULL:t3_face_tile(id);
        uint32_t uv=psx_mod_read_word(0x8002152c+id*8),page=psx_mod_read_word(0x8002152c+id*8+4)&0xffff;
        t3_place(id,&x,&y);
        int ready=px && hd_rect_ready(x,y,HD_TILE_W,HD_TILE_H,px);
        if(id==TEKKEN3_T3_TRUE_OGRE) {
            for(unsigned k=0;k<OGRE_STRIPS;k++) {
                unsigned s=k?T3_SPRITE0+T3_FACES+k-1:slot;
                if(ready)psx_mod_gpu_sprite_hd_set(s,page,uv+k*TILE_W*2,TILE_W*2,ogre_strip_rows[k],
                                                   x,y+k*OGRE_STRIP_H*2,HD_TILE_W,ogre_strip_rows[k]*2);
                else psx_mod_gpu_sprite_hd_clear(s);
            }
        } else if(ready)psx_mod_gpu_sprite_hd_set(slot,page,uv,TILE_W*2,TILE_H,x,y,HD_TILE_W,HD_TILE_H);
        else psx_mod_gpu_sprite_hd_clear(slot);
    }
}
/* For the arcade HUD (src/tekken3_arcade_hud.c), which puts the stock
 * fighters' HD tiles on the rankings' icons: ID's 64 x 116 tile, NULL if
 * none or while its icon is lent to a guest. */
const uint16_t *tekken3_ttt1_stock_face_hd(unsigned id) {
    if(id>=T3_FACES || (id<RANKING_FACE_SLOTS && face_lent[id]))return NULL;
    t3_faces_load();
    return t3_face_tile(id);
}
/* ID's arcade portrait, or NULL (the stock one stays). */
static const uint16_t *t3_face_portrait(unsigned id) {
    t3_faces_load();
    return id<T3_FACES?t3_faces[id].portrait:NULL;
}
/* The stock icons' palettes (a 256 x 1 row each, (256, 480 + slot)) are
 * crossed by player 1's texture band (x 384..447): a guest's costume writes
 * over their entries 184..191 in the fight. The selector reloads them when a
 * mode opens it, not when Practice's PLAYER SELECT comes back to it from the
 * fight, and the stock icons showed spots. They are saved on a selector that
 * the game has just set up, and put back when it reopens after a fight. */
static uint16_t icon_palettes[RANKING_FACE_SLOTS][256];
static int icon_palettes_saved;
static void icon_palettes_move(int save) {
    for(unsigned slot=0;slot<21;slot++) {
        unsigned x,y,cx,cy;
        if(!icon_place(slot,&x,&y,&cx,&cy))continue;
        if(save)gr_vram_transfer_out(cx,cy,256,1,icon_palettes[slot]);
        else gr_vram_transfer_in(cx,cy,256,1,icon_palettes[slot]);
    }
    if(save)icon_palettes_saved=1;
}
/* A player's identity follows the guest character they point at: the cell
 * under the cursor, then the confirmed choice, then the actor. */
static void follow(unsigned player,unsigned id) {
    int k=tekken3_guest_character(id);
    if(k<0 || (unsigned)k==guests[player].catalog_index)return;
    set_identity(player,(unsigned)k);
    fprintf(stderr,"TTT1 characters: P%u guest is now %s (%d/%u)\n",player+1,guests[player].name,k+1,roster_count+dr_count);
}
/* The attract-mode Embu casts guests without a selector. */
void tekken3_guest_follow(unsigned player,unsigned id,unsigned costume) {
    if(player>1)return;
    follow(player,id);follow_costume(player,costume);
}
static int selector_open(void) {
    return tekken3_screen()==TEKKEN3_SCREEN_SELECTOR && psx_mod_read_word(TEKKEN3_SELECTOR_OVERLAY)==TEKKEN3_SELECTOR_OVERLAY_CODE &&
           tekken3_phase()<=1;
}
/* The cabinet selector's state per player (player 2's block follows player
 * 1's by 0x7C): the cursor's cell, and the character under it (22 while the
 * player has not joined). The byte at 0x80098106 + player is no use here: it
 * reads 21 for every character without an icon of its own. */
static unsigned cursor_cell(int player){return psx_mod_read_word(TEKKEN3_SELECTOR_BLOCKS+4+(unsigned)player*TEKKEN3_SELECTOR_BLOCK_SIZE);}
static unsigned cursor_character(int player){return psx_mod_read_word(TEKKEN3_SELECTOR_BLOCKS+0x1c+(unsigned)player*TEKKEN3_SELECTOR_BLOCK_SIZE);}

/* The pages share the selector: the stock grid (STOCK_PAGE), saved as the
 * game built it, the Tag page, the guests, and the DR page. The grid is one
 * for both players, so the page is too. */
enum { GRID=0x801296c8u, GRID_COUNT=0x80118648u, CELL_IDS=0x800b9018u };
enum { GRID_BYTES=22*12 };
static int stock_saved;
/* The page the selector last closed on: it reopens there after a fight. The
 * game keeps each cursor's cell index, so the cursor comes back to the same
 * guest. */
static int closed_page,reopened;
static unsigned char stock_grid[GRID_BYTES],stock_ids[22];
/* The overlay's availability word, one bit per fighter, bit (ID & 31), as
 * the game set it: the DR characters' bits are those of Jin..True Ogre
 * (locked on a new memory card), set on their page and given back on the
 * others. */
enum { CABINET_AVAILABLE=0x80118644 };
static uint32_t stock_available;
/* 21 with every fighter unlocked, fewer on a locked roster (10 on a new
 * memory card): the game's own count, given back with its page. */
static unsigned stock_count;
/* The strip under the portraits is laid out for one row of cells or two:
 * building the grid, the overlay sets TWO_ROWS (1 when the second row has
 * a fighter) and copies the matching 48-byte layout of its table LAYOUTS
 * to LAYOUT (cells' y, drawing area, frame height). A locked roster has one
 * row, set 33 px lower: the Tag page's second row fell off the screen, under
 * a one-row strip (B58). Each page takes its own layout. */
enum { TWO_ROWS=0x8011862cu, LAYOUT=0x80118744u, LAYOUTS=0x801102dcu };
enum { LAYOUT_BYTES=48 };
static unsigned stock_two_rows;
static void lay_out(unsigned two_rows) {
    if(psx_mod_read_word(TWO_ROWS)==two_rows)return;
    psx_mod_write_word(TWO_ROWS,two_rows);
    for(unsigned i=0;i<LAYOUT_BYTES;i++)psx_mod_write_byte(LAYOUT+i,psx_mod_read_byte(LAYOUTS+two_rows*LAYOUT_BYTES+i));
}
static uint32_t dr_bits(void) {
    uint32_t bits=0;
    for(unsigned j=0;j<dr_shown();j++)bits|=1u<<((DR_ID+j)&31);
    return bits;
}
static void cabinet_available(uint32_t set) {
    uint32_t w=psx_mod_read_word(CABINET_AVAILABLE),d=dr_bits();
    w=(w&~d)|(stock_available&d)|set;
    if(w!=psx_mod_read_word(CABINET_AVAILABLE))psx_mod_write_word(CABINET_AVAILABLE,w);
}
static void write_tag_page(void) {
    for(unsigned k=0;k<roster_count;k++) {
        uint32_t n=GRID+k*12;
        unsigned col,row;tag_place(k,&col,&row);
        /* A row may be short; left/right wrap inside it. */
        unsigned width=tag_width(row);
        int above=row?tag_guest_at(col,row-1):-1,below=tag_guest_at(col,row+1);
        psx_mod_write_byte(n,(unsigned char)k);
        psx_mod_write_byte(n+1,above>=0?(unsigned char)above:GRID_NONE);
        psx_mod_write_byte(n+2,below>=0?(unsigned char)below:GRID_NONE);
        psx_mod_write_byte(n+3,(unsigned char)tag_guest_at((col+width-1)%width,row));
        psx_mod_write_byte(n+4,(unsigned char)tag_guest_at((col+1)%width,row));
        psx_mod_write_byte(n+5,1);
        psx_mod_write_half(n+6,GUEST_ID+k);
        psx_mod_write_half(n+8,tag_x0()+GRID_PITCH_X*col);
        psx_mod_write_half(n+10,row*GRID_PITCH_Y);
        psx_mod_write_byte(CELL_IDS+k,(unsigned char)(GUEST_ID+k));
    }
    /* The selector draws its 22 entries whatever the count: the rest are
     * made like the stock grid's locked Gon cell (unavailable, at 0,0). */
    for(unsigned k=roster_count;k<22;k++) {
        uint32_t n=GRID+k*12;
        psx_mod_write_byte(n,(unsigned char)k);
        for(unsigned i=1;i<5;i++)psx_mod_write_byte(n+i,GRID_NONE);
        psx_mod_write_byte(n+5,0);
        psx_mod_write_half(n+8,0);psx_mod_write_half(n+10,0);
    }
    psx_mod_write_word(GRID_COUNT,roster_count);
    cabinet_available(guest_bits());
    lay_out(tag_guest_at(0,1)>=0);
}
/* The DR page: rows of six, each centred on the stock ten slots as the Tag
 * page's columns are (tag_x0: an even count on the stock slots, an odd one
 * half a slot off, both known to the 16:9 view). Up and down go to the cell
 * of the other row nearest in x. */
static unsigned dr_width(unsigned row) {
    unsigned n=dr_shown(),first=row*DR_PAGE_COLS;
    return n<=first?0:n-first<DR_PAGE_COLS?n-first:DR_PAGE_COLS;
}
static unsigned dr_x(unsigned j) {
    unsigned row=j/DR_PAGE_COLS;
    return 11+(10-dr_width(row))*GRID_PITCH_X/2+GRID_PITCH_X*(j%DR_PAGE_COLS);
}
/* The cell of a row nearest in x that is not locked, GRID_NONE when none. */
static unsigned dr_nearest(unsigned row,unsigned x) {
    unsigned best=GRID_NONE,distance=~0u;
    for(unsigned c=0;c<dr_width(row);c++) {
        unsigned j=row*DR_PAGE_COLS+c,d=dr_x(j)>x?dr_x(j)-x:x-dr_x(j);
        if(dr_open(j) && d<distance){distance=d;best=j;}
    }
    return best;
}
/* The next open cell in the row of cell j, step 1 or -1, wrapping round the row; j itself when there is no other.
 * A locked cell is shown (darkened) but no link leads to it: the cursor never lands there. */
static unsigned dr_along(unsigned j,int step) {
    unsigned row=j/DR_PAGE_COLS,first=row*DR_PAGE_COLS,width=dr_width(row),col=j%DR_PAGE_COLS;
    for(unsigned i=1;i<width;i++) {
        unsigned c=first+(unsigned)(((int)col+step*(int)i+2*(int)width)%(int)width);
        if(dr_open(c))return c;
    }
    return j;
}
static void write_dr_page(void) {
    unsigned n=dr_shown();
    for(unsigned j=0;j<n;j++) {
        uint32_t c=GRID+j*12;
        unsigned row=j/DR_PAGE_COLS;
        psx_mod_write_byte(c,(unsigned char)j);
        psx_mod_write_byte(c+1,(unsigned char)(row?dr_nearest(row-1,dr_x(j)):GRID_NONE));
        psx_mod_write_byte(c+2,(unsigned char)dr_nearest(row+1,dr_x(j)));
        psx_mod_write_byte(c+3,(unsigned char)dr_along(j,-1));
        psx_mod_write_byte(c+4,(unsigned char)dr_along(j,1));
        psx_mod_write_byte(c+5,1);
        psx_mod_write_half(c+6,DR_ID+j);
        psx_mod_write_half(c+8,dr_x(j));
        psx_mod_write_half(c+10,row*GRID_PITCH_Y);
        psx_mod_write_byte(CELL_IDS+j,(unsigned char)(DR_ID+j));
    }
    for(unsigned j=n;j<22;j++) {
        uint32_t c=GRID+j*12;
        psx_mod_write_byte(c,(unsigned char)j);
        for(unsigned i=1;i<5;i++)psx_mod_write_byte(c+i,GRID_NONE);
        psx_mod_write_byte(c+5,0);
        psx_mod_write_half(c+8,0);psx_mod_write_half(c+10,0);
    }
    psx_mod_write_word(GRID_COUNT,n);
    cabinet_available(dr_bits());
    /* Two rows' strip even for one row of characters: the one-row layout
     * draws its cells 32 x 68, from the stock icons' taller set, and the
     * DR characters' tiles came out black there. */
    lay_out(1);
}
static void write_stock_page(void) {
    copy_host(GRID,stock_grid,GRID_BYTES);copy_host(CELL_IDS,stock_ids,sizeof stock_ids);
    psx_mod_write_word(GRID_COUNT,stock_count);
    cabinet_available(0);
    lay_out(stock_two_rows);
}
static void write_page(void) {
    if(page==TAG_PAGE)write_tag_page();else if(page==DR_PAGE)write_dr_page();else write_stock_page();
}

/* R2 / L2, either player: the next page, the one before.
 * L1 stays with the outfit gallery at the selector; in a fight it switches
 * Unknown's moveset (tekken3_guest_switch_request). */
enum { PAD_L2=0x0100, PAD_R2=0x0200, PAD_L1=0x0400, ABSENT=22 };
/* L1 pressed in a fight by a player whose guest switches on it: frames left
 * for the switch to happen, which it does once the fighter is in stance
 * (tools: tekken3_ttt1_combat_tick). The game never sees that L1. A
 * quarter of a second: an L1 pressed as a move ends is kept for the stance. */
enum { SWITCH_WINDOW=15 };
static unsigned switch_request[2];
/* T3's KO replay (0x80031D0C) does not play the fight again: it writes back
 * each frame's record and clips (+0x54, +0x187C, +0x1880), recorded over the
 * last 300 frames, and those name her packs in guest memory. A switch while
 * it played (the fight's state and phase are still 8) loaded a pack over the
 * area the first replayed frames name: she changed style in the replay
 * (B137, GH#187). State 0x8009BCA8: 7 recording, 1..6 the replay, 0 or 8
 * none. No switch then, from the CPU or L1. */
enum { REPLAY_FIRST=1, REPLAY_LAST=6 };
static int replay_playing(void) {
    uint32_t state=psx_mod_read_word(TEKKEN3_REPLAY_STATE);
    return state>=REPLAY_FIRST && state<=REPLAY_LAST;
}
/* The round is decided (B147, GH#198): round_end_flags (0x800ADE78, set each
 * frame by 0x8003E474 from the two lives and the clock; the game's
 * code at 0x8003D6B0) has time out (1), a K.O. (2), a double K.O. (4), perfect
 * (8) or great (0x10); 0x20 alone is equal lives. The K.O. fall and the
 * replay that follows play her moves of the round: a switch there sent the
 * fallen opponent into the new pack, then into the replay. No switch from
 * then on, as the player asked (TTT1 takes no Tag after a K.O. either). */
enum { ROUND_END_FLAGS=0x800ade78u };
enum { ROUND_DECIDED=0x1f };
static int round_decided(void) {return (psx_mod_read_half(ROUND_END_FLAGS)&ROUND_DECIDED)!=0;}
int tekken3_guest_switch_request(unsigned player) {
    if(player<2 && (replay_playing() || round_decided()))switch_request[player]=0;
    if(player>1 || !switch_request[player])return 0;
    switch_request[player]--;
    return 1;
}
void tekken3_guest_switch_done(unsigned player){if(player<2)switch_request[player]=0;}
/* Unknown played by the CPU. TTT1's CPU (0x80142AC8, its code from 0x8013E780)
 * is armed when it takes its defensive branch against an attack
 * (0x80141880), then, while her current move carries the switch cancel
 * (stance, walks, crouch, dashes, side steps), switches with a chance of 1
 * in 4 at each decision; the switch disarms it. Measured at the Arcade
 * final (F14, MAME): one switch every ~750 frames under attack, none
 * against an idle player. Here: armed = she lost life
 * or guarded (tekken3_guest_note_guard) in the last PRESSURE frames; past
 * MIN_GAP frames since her last switch, each frame she can switch
 * (tekken3_ttt1_switch_ready) does it with a chance of 1 / CHANCE, at once.
 * Before F14 a request waited up to 120 frames for her stance and came
 * once every ~1,300 frames.
 * TEKKEN3_UNKNOWN_CPU_SWITCH="min_gap,chance,pressure" overrides. */
enum { CPU_WINDOW=4 };
static unsigned cpu_min_gap=600,cpu_hazard=4,cpu_pressure=300;
static unsigned fight_frame,pressure_until[2],last_switch[2],last_life[2];
static int cpu_player(unsigned p){return psx_mod_read_half(TEKKEN3_HUMAN+p*2)==0;}
/* Unknown's regeneration, as TTT1's final boss (0x8016A4E4, a team of
 * Unknown alone, flag +0x3DD): each frame her life (+0x3D0) gains max / 6000
 * up to a recoverable ceiling (+0x3D4, her red bar) that each hit lowers by
 * 0.6 times its damage, so she gets back 40 % of what she took; none while
 * her move has guard bits (+0xC2 = attrs & 0x18). Measured at the Arcade
 * final: 1.95 points a second (195 life). Here, for a CPU Unknown in Arcade
 * only (a design choice): the same 1.95 points a second (195 << 16 / 6000
 * a frame) on T3's 130, up to the same 40 % of each hit, not while her
 * move's guard bits (actor +0x66 = attrs & 0x18) are set. The life bar draws
 * life / maximum: it fills again as for Yoshimitsu's healing, whose move
 * property (type 13) takes damage away in the same routine. That routine
 * (fighter_damage_apply, 0x8004439C) runs once a played frame for each
 * fighter, not in the pause nor the replay: the regeneration runs at its
 * entry. TTT1's other rule, no K.O. while the red bar is left, is not kept:
 * T3 has no red bar to show it. TEKKEN3_UNKNOWN_REGEN="units a frame,
 * recoverable %" overrides (0 turns it off). */
enum { REGEN_RATE=(195<<16)/6000, REGEN_SHARE=40 };
static unsigned regen_rate=REGEN_RATE,regen_share=REGEN_SHARE;
/* T3's life stays in whole points (life << 16): its K.O. is a life of
 * exactly 0 once the damage is taken (fighter_damage_apply), and a fraction
 * left over would keep her standing at 0. The fraction gathers here, and
 * whole points go to her life. */
static int regen_track[2];static int32_t regen_last[2],regen_ceiling[2],regen_fraction[2];
extern void __real_func_8004439C(CPUState *cpu);
void __wrap_func_8004439C(CPUState *cpu) {
    if(cpu->pc==0 || cpu->pc==0x8004439c) {
        static int configured;
        if(!configured) {
            configured=1;
            const char *e=getenv("TEKKEN3_UNKNOWN_REGEN");
            unsigned a,b;
            if(e && sscanf(e,"%u,%u",&a,&b)==2 && b<=100){regen_rate=a;regen_share=b;}
        }
        uint32_t actor=cpu->gpr[4];
        unsigned p=actor==TEKKEN3_ACTOR0?0:actor==TEKKEN3_ACTOR1?1:2;
        if(p<2 && regen_rate && tekken3_mode()==TEKKEN3_MODE_ARCADE &&
           tekken3_guest_switches_on_button(p) && cpu_player(p)) {
            int32_t life=(int32_t)psx_mod_read_word(actor+0x3f4),max=(int32_t)psx_mod_read_word(actor+0x3f8);
            if(!regen_track[p] || life>regen_last[p]){regen_track[p]=1;regen_ceiling[p]=life;regen_fraction[p]=0;}
            else if(life<regen_last[p])
                regen_ceiling[p]-=(int32_t)((int64_t)(regen_last[p]-life)*(100-regen_share)/100);
            if(regen_ceiling[p]<life)regen_ceiling[p]=life;
            if(regen_ceiling[p]>max)regen_ceiling[p]=max;
            if(life>0 && life+0x10000<=regen_ceiling[p] && !(psx_mod_read_half(actor+0x66)&0x18)) {
                regen_fraction[p]+=(int32_t)regen_rate;
                if(regen_fraction[p]>=0x10000) {
                    regen_fraction[p]-=0x10000;life+=0x10000;
                    psx_mod_write_word(actor+0x3f4,(uint32_t)life);
                }
            }
            regen_last[p]=life;
        }
    }
    __real_func_8004439C(cpu);
}
void tekken3_guest_note_guard(unsigned defender) {
    if(defender<2)pressure_until[defender]=fight_frame+cpu_pressure;
}
static void cpu_switch_tick(void) {
    static int configured;
    if(!configured) {
        configured=1;
        const char *e=getenv("TEKKEN3_UNKNOWN_CPU_SWITCH");
        unsigned a,b,c;
        if(e && sscanf(e,"%u,%u,%u",&a,&b,&c)==3 && b){cpu_min_gap=a;cpu_hazard=b;cpu_pressure=c;}
    }
    fight_frame++;
    int fighting=tekken3_screen()==TEKKEN3_SCREEN_FIGHT && tekken3_phase()>=TEKKEN3_FIGHT_PHASE_READY;
    for(unsigned p=0;p<2;p++) {
        uint32_t actor=tekken3_actor(p);
        unsigned life=psx_mod_read_half(actor+0x3f6);
        if(!fighting || !tekken3_guest_switches_on_button(p) || !cpu_player(p)) {
            last_life[p]=life;last_switch[p]=fight_frame;pressure_until[p]=0;
            if(!fighting)regen_track[p]=0;     /* between rounds: a new ceiling */
            continue;
        }
        if(life<last_life[p])pressure_until[p]=fight_frame+cpu_pressure;
        last_life[p]=life;
        if(switch_request[p] || replay_playing() || round_decided() || fight_frame>=pressure_until[p] ||
           fight_frame-last_switch[p]<cpu_min_gap)continue;
        if(!tekken3_ttt1_switch_ready(p) || draw(cpu_hazard))continue;
        switch_request[p]=CPU_WINDOW;last_switch[p]=fight_frame;pressure_until[p]=0;
        fprintf(stderr,"TTT1 characters: P%u %s (CPU) switches under pressure\n",p+1,guest(p)->name);
    }
}
/* A player who has already confirmed keeps their choice (the character is
 * stored apart from the cell), but their frame would sit on whatever the
 * other page has in that cell. Their cursor goes to HIDDEN_CELL, drawn off
 * screen, and comes back to its cell when their page returns. */
enum { CHOOSING=1, CHOOSING_CPU=3, HIDDEN_CELL=21, OFF_SCREEN=0x200, NO_CHARACTER=0xff };
enum { SHOWN_CHARACTER=TEKKEN3_SELECTOR_BLOCKS+0x14, GRID_REDRAW=0x80118634u };
static int confirmed_page[2]={-1,-1};
static unsigned confirmed_cell[2];
/* Practice: once player 1 has chosen, player 1's pad picks the CPU in player
 * 2's block, whose state is then 3, not 1 (measured). */
static int confirmed(int p) {
    unsigned state=psx_mod_read_word(TEKKEN3_SELECTOR_BLOCKS+(unsigned)p*TEKKEN3_SELECTOR_BLOCK_SIZE);
    return state!=CHOOSING && state!=CHOOSING_CPU;
}
static void hide_hidden_cell(void) {
    uint32_t n=GRID+HIDDEN_CELL*12;
    psx_mod_write_byte(n+5,0);psx_mod_write_half(n+8,OFF_SCREEN);psx_mod_write_half(n+10,OFF_SCREEN);
}
static void show_page(int target) {
    int from=page;
    page=target;
    write_page();
    places_show();
    hide_hidden_cell();
    for(int p=0;p<2;p++) {
        if(cursor_character(p)>=select_bound() || cursor_character(p)==ABSENT || !confirmed(p))continue;
        uint32_t cell=TEKKEN3_SELECTOR_BLOCKS+4+(unsigned)p*TEKKEN3_SELECTOR_BLOCK_SIZE;
        if(confirmed_page[p]<0){confirmed_page[p]=from;confirmed_cell[p]=psx_mod_read_word(cell);}
        if(confirmed_page[p]==page){psx_mod_write_word(cell,confirmed_cell[p]);confirmed_page[p]=-1;}
        else psx_mod_write_word(cell,HIDDEN_CELL);
    }
    for(int p=0;p<2;p++) {
        if(confirmed(p))continue;
        /* Joined players only: 22 is "not joined", and right after the
         * overlay loads the block still holds unrelated values. */
        if(cursor_character(p)>=select_bound() || cursor_character(p)==ABSENT)continue;
        /* A new page starts on its first cell (Xiaoyu, Kazuya): the cells
         * of the two pages do not line up. The DR page's first that is not
         * locked. */
        psx_mod_write_word(TEKKEN3_SELECTOR_BLOCKS+4+(unsigned)p*TEKKEN3_SELECTOR_BLOCK_SIZE,page==DR_PAGE?dr_first_open():0);
        /* The selector reloads the big portrait, the name and the tile when
         * the character under the cursor (+0x1C) differs from the one it
         * shows (+0x14), which it then copies. Make them differ, with no
         * cursor move and so no cursor sound. */
        psx_mod_write_word(SHOWN_CHARACTER+(unsigned)p*TEKKEN3_SELECTOR_BLOCK_SIZE,NO_CHARACTER);
    }
    /* The grid's row is drawn under a drawing area that stops at y 305:
     * the screen keeps the cells it last drew there unclipped, which the
     * overlay does for two frames after a cursor move (this counter). In
     * 4:3 the old page stayed until the next move (GH#97); 16:9 redraws
     * the cells every frame and hid it. */
    psx_mod_write_word(GRID_REDRAW,2);
    fprintf(stderr,"TTT1 characters: %s page\n",page_names[page]);
}
uint16_t tekken3_guest_selector_input(int player,uint16_t buttons) {
    static uint16_t previous[2]={0xffff,0xffff};
    if(player<0 || player>1 || !tekken3_ttt1_roster_enabled())return buttons;
    uint16_t edges=previous[player]&(uint16_t)~buttons;previous[player]=buttons;
    if(tekken3_screen()==TEKKEN3_SCREEN_FIGHT && tekken3_guest_switches_on_button((unsigned)player)) {
        if((edges&PAD_L1) && tekken3_phase()>=TEKKEN3_FIGHT_PHASE_READY && !replay_playing() && !round_decided())
            switch_request[player]=SWITCH_WINDOW;
        return buttons|PAD_L1;
    }
    if(tekken3_screen()==TEKKEN3_SCREEN_VS_GRID) {
        if(edges&(PAD_R2|PAD_L2)) {
            grid_switch(edges&PAD_R2?1:-1);
            fprintf(stderr,"TTT1 characters: %s grid page\n",page_names[grid_page]);
        }
        return buttons|PAD_L2|PAD_R2;
    }
    if(!selector_open())return buttons;
    if((edges&(PAD_R2|PAD_L2)) && stock_saved)show_page(page_step(page,edges&PAD_R2?1:-1));
    return buttons|PAD_L2|PAD_R2;
}
/* The page on screen, for the CHARACTER SELECT card
 * (tekken3_native_moves.c): 0 the Tekken 3 page, 1 the Tag page, 2 the DR
 * page, -1 where R2 / L2 switch nothing. */
int tekken3_ttt1_selector_page(void) {
    if(!tekken3_ttt1_roster_enabled())return -1;
    if(tekken3_screen()==TEKKEN3_SCREEN_VS_GRID)return grid_page;
    return selector_open() && stock_saved?page:-1;
}
/* The third costume at the cabinet selector: the overlay's handler
 * (0x8010DAB8) tests bit(ID & 31) of 0x80097EF4, the stock unlock mask, and
 * while that bit is set takes Start or triangle (0x810, at 0x8010DAF4) for
 * costume 3, else punch or kick; Start alone is then refused. A guest does
 * as a native: triangle and Start give its third TTT1 costume, or, without
 * one, triangle the first and Start nothing (GH#92). The bit cannot say so:
 * IDs of 32 and above share a stock fighter's (Devil, 33, Law's), and the
 * Unlock All Characters mod raises Xiaoyu's and Eddy's, Wang's (39) and
 * Unknown's (40), every frame: they took a third costume that is their
 * first again (GH#90). The handler reads a byte per ID instead, the stock
 * bit for the natives, the guest's own third costume for the guests. */
enum { THIRD_COSTUME_IDS=64 };
static void patch_third_costume_lookup(void) {
    static const uint32_t stock[8]={0x3c028009,0x24030001,0xafbf001c,0xafb20018,
                                    0x8e04001c,0x8c427ef4,0x00831804,0x00431024};
    uint32_t flags=psx_mod_read_word(TEKKEN3_THIRD_COSTUMES);
    for(unsigned id=0;id<THIRD_COSTUME_IDS;id++) {
        int k=tekken3_guest_character(id);
        psx_mod_write_byte(third_costume_table+id,k>=0?roster[k].third_costume:flags>>(id&31)&1);
    }
    for(unsigned i=0;i<8;i++)if(psx_mod_read_word(0x8010dacc+i*4)!=stock[i])return;
    /* lw a0,0x1c(s0) ; lui v0,hi ; sw ra ; addu v0,v0,a0 ; lbu v0,lo(v0) ;
     * sw s2 ; li v1,1 ; sllv v1,v1,a0: the same registers out, no load
     * used by the next instruction. */
    uint32_t hi=(third_costume_table+0x8000)>>16,lo=third_costume_table&0xffff;
    const uint32_t lookup[8]={0x8e04001c,0x3c020000|hi,0xafbf001c,0x00441021,
                              0x90420000|lo,0xafb20018,0x24030001,0x00831804};
    for(unsigned i=0;i<8;i++)psx_mod_write_code_word(0x8010dacc+i*4,lookup[i]);
}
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
enum { EFFECT_HEADERS=0x80027950u, EFFECT_ROWS=0x800a35c8u };
enum { EFFECT_HEADER=6, EFFECT_STOCK=22 };
static uint32_t effect_header(unsigned row) {
    uint32_t best=EFFECT_HEADERS+TEKKEN3_T3_JIN*EFFECT_HEADER;
    unsigned rgb[3],frames=row<2?tekken3_ttt1_hit_effect_frames(row,rgb):0,far=~0u;
    for(unsigned id=0;frames && id<EFFECT_STOCK;id++) {
        uint32_t h=EFFECT_HEADERS+id*EFFECT_HEADER;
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
    unsigned rgb[3],frames=row<2?tekken3_ttt1_hit_effect_frames(row,rgb):0;
    unsigned top=rgb[0]>rgb[1]?rgb[0]:rgb[1];if(rgb[2]>top)top=rgb[2];
    if(!frames || !top)return 0;
    if(!own[row] && !(own[row]=psx_mod_alloc_guest_memory(8,4)))return 0;
    psx_mod_write_half(own[row],(uint16_t)frames);
    for(unsigned k=0;k<3;k++)psx_mod_write_byte(own[row]+2+k,(uint8_t)(rgb[k]*255/top));
    return own[row];
}
static void effect_headers(void) {
    if(psx_mod_read_half(EFFECT_HEADERS+TEKKEN3_T3_JIN*EFFECT_HEADER)!=22)return;
    for(unsigned row=0;row<3;row++) {
        uint32_t at=EFFECT_ROWS+row*16,ptr=psx_mod_read_word(at);
        if(ptr<EFFECT_HEADERS+GUEST_ID*EFFECT_HEADER || (ptr-EFFECT_HEADERS)%EFFECT_HEADER)continue;
        unsigned id=(ptr-EFFECT_HEADERS)/EFFECT_HEADER;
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
static void embu_effect_headers(unsigned state) {
    for(unsigned row=0;state==TEKKEN3_SCREEN_EMBU && row<2;row++) {
        if(!tekken3_ttt1_embu_effect_guest(row))continue;
        uint32_t at=EFFECT_ROWS+row*16,header=effect_header(row);
        if(psx_mod_read_word(at)!=header && !tekken3_ps2_hfx_header_under(row,header))psx_mod_write_word(at,header);
        tekken3_ttt1_embu_hit_effect(row);
    }
}
/* TEAM BATTLE RESULTS history (overlay loaded in state 12): each fight's
 * two fighters are read from the team lists and clamped to 88, "?"
 * (0x800EE368 / 0x800EE374); the icon routine (0x800F0CFC) then takes IDs
 * of 22 and above down its several-strip "?" path (0x800F0E50) and reads a
 * 22-entry icon table at 0x800B9158 (lui 0x800C + addiu -0x6EA8; 8 bytes:
 * u | v << 8 | palette << 16, then the texture page),
 * each icon a 32 x 58 tile drawn at half size. Let the guests through: no
 * clamp, only 22 itself on the "?" path, and a copy of the table extended
 * with each guest's Tag page tile, which state 12 keeps in VRAM.
 * The routine gets ID * 4 + costume (s4) and looks up ID: the copy has an
 * entry per costume instead (sll v1,s4,3), so that Panda and Tiger get
 * their tiles, and a second table follows with each entry's defeated
 * (flag 0x20) icon, read in place of the stock grey ramp's palette
 * (0x7D50, kept for all but Panda and Tiger, whose palettes have grey
 * copies of their own). */
static uint32_t results_icons;
static int results_overlay_stock(void) {
    return psx_mod_read_word(0x800ee368)==0x24060058 && psx_mod_read_word(0x800ee374)==0x24120058 &&
        psx_mod_read_word(0x800f0e50)==0x28820016 && psx_mod_read_word(0x800f0e1c)==0x3c02800c &&
        psx_mod_read_word(0x800f0e20)==0x24429158;
}
static int results_overlay_patched(void) {
    return results_icons && psx_mod_read_word(0x800f0e1c)==(0x3c020000|(results_icons>>16));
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
    return k>=0?&roster[k]:alt_face(ta_beaten_list[i],ta_beaten_costume[i]);
}
static void time_attack_beaten(unsigned state) {
    int end=time_attack_end(state) && results_overlay_stock();
    if(!end) {
        if(!ta_beaten_active)return;
        for(unsigned i=0;i<TA_STAGES;i++)if(ta_beaten_slot[i])psx_mod_write_byte(TA_LIST+i*4,ta_beaten_list[i]);
        ta_beaten_active=0;faces_held=sv_beaten_active||fo_beaten_active;if(!faces_held)tekken3_ranking_faces_restore();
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
        ta_beaten_active=1;faces_held=1;
    }
    /* Every frame, as the rankings do: the screen may reload its sheet. */
    for(unsigned i=0;i<TA_STAGES;i++)
        if(ta_beaten_slot[i])face_lend(ta_beaten_slot[i]-1u,ta_beaten_face(i));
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
static void survival_guests_beaten(unsigned state) {
    int on=state==TEKKEN3_SCREEN_SURVIVAL_RESULTS && tekken3_mode()==TEKKEN3_MODE_SURVIVAL;
    if(!on) {
        if(!sv_beaten_active)return;
        for(unsigned s=0;s<GUEST_ID;s++)if(sv_lent_to[s]) {
            if(tekken3_mode()==TEKKEN3_MODE_SURVIVAL)psx_mod_write_half(SURVIVAL_COUNTS+s*2,0);
            sv_lent_to[s]=0;
        }
        sv_beaten_active=0;faces_held=ta_beaten_active||fo_beaten_active;if(!faces_held)tekken3_ranking_faces_restore();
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
        sv_beaten_active=1;faces_held=1;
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
    return k>=0?&roster[k]:alt_face(id,fo_beaten[i]&3);
}
static void force_bosses_beaten(unsigned state) {
    int on=state==FORCE_END_STATE && tekken3_mode()==TEKKEN3_MODE_TEKKEN_FORCE;
    if(!on) {
        if(!fo_beaten_active)return;
        for(unsigned i=0;i<FORCE_BOSSES;i++)if(fo_slot[i])psx_mod_write_byte(FORCE_BEATEN+i,fo_beaten[i]);
        fo_beaten_active=0;faces_held=ta_beaten_active||sv_beaten_active;if(!faces_held)tekken3_ranking_faces_restore();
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
        fo_beaten_active=1;faces_held=1;
    }
    for(unsigned i=0;i<FORCE_BOSSES;i++)if(fo_slot[i])face_lend(fo_slot[i]-1u,fo_beaten_face(i));
}
static void results_history_patch(void) {
    if(tekken3_mode()!=TEKKEN3_MODE_TEAM_BATTLE || !roster_count)return;
    int stock=results_overlay_stock(),patched=results_overlay_patched();
    if(!stock && !patched)return;
    enum { RESULT_ICONS=DR_ID+DR_MAX, RESULT_ENTRIES=RESULT_ICONS*4, GREY_TABLE=RESULT_ENTRIES*8,
           GREY_RAMP=0x7d50 };
    if(!results_icons && !(results_icons=psx_mod_alloc_guest_memory(2*GREY_TABLE,16)))return;
    /* The screen came up with the places given to the Tag page's guests
     * (tiles_upload): a DR member had none, and showed "?". Each member of
     * either team asks for its place every frame: a DR member takes one of a
     * guest in neither team, and the members' places are never the oldest. */
    for(unsigned p=0;p<2;p++) {
        unsigned size=psx_mod_read_byte(0x800afae1+13*p+12);
        for(unsigned i=0;i<size && i<8;i++) {
            int k=tekken3_guest_character(psx_mod_read_byte(0x800afae1+13*p+i)>>2);
            if(k>=0)place_for((unsigned)k);
        }
    }
    /* The overlay's table is its own copy of the game's icon table
     * (0x8002152C), filled after the overlay loads: take the stock table,
     * with entry 21 as it was before __wrap_func_8004B928 borrowed it. */
    for(unsigned v=0;v<RESULT_ENTRIES;v++) {
        /* 0x59 (22 * 4 + 1) reads ID 23's entry (0x800F0E0C). */
        unsigned id=v==0x59?GUEST_ID:v>>2;
        uint32_t uv,page,grey=0;
        const Tekken3Guest *alt=alt_face(id,v&3);
        if(alt){unsigned a=(unsigned)(alt-alt_faces);uv=alt_tile_uv(a,0);grey=alt_tile_uv(a,1);page=TILE_PAGE;}
        else if(id>=GUEST_ID){
            /* The place the character holds (place_for gave it one when the
             * screen drew it), else "?". */
            int k=tekken3_guest_character(id),pl=k>=0?entry_place[k]-1:-1;
            uv=pl>=0?place_uv((unsigned)pl,place_palette_y((unsigned)pl,0)):stock_icon_uv;
            page=pl>=0?place_page((unsigned)pl):stock_icon_page;
            if(pl>=GUEST_MAX)grey=place_uv((unsigned)pl,place_palette_y((unsigned)pl,1));
        }
        else if(id==21){uv=stock_icon_uv;page=stock_icon_page;}
        else {uv=psx_mod_read_word(0x8002152c+id*8);page=psx_mod_read_word(0x8002152c+id*8+4);}
        uint32_t e=results_icons+v*8;
        psx_mod_write_word(e,uv);psx_mod_write_word(e+4,page);
        psx_mod_write_word(e+GREY_TABLE,grey?grey:(uv&0xffff)|(uint32_t)GREY_RAMP<<16);
        psx_mod_write_word(e+GREY_TABLE+4,page);
    }
    patch(0x800ee368,0x24060058,0);                 /* no "?" clamp for player 1 */
    patch(0x800ee374,0x24120058,0);                 /* nor for player 2 */
    patch(0x800f0e50,0x28820016,0x38820016);        /* slti -> xori: only 22 is "?" */
    patch(0x800f0e24,0x000418c0,0x001418c0);        /* sll v1,a0,3 -> sll v1,s4,3 */
    /* andi v0,s3,0x20; lw s4,0(v1); then: beq v0,zero,+4; lhu s3,4(v1);
     * lw s4,GREY_TABLE(v1); nop; nop (was lui v0,0x7D50; or s4,v1,v0). */
    if(psx_mod_read_word(0x800f0e44)==0x0062a025) {
        patch(0x800f0e34,0x94730004,0x10400004);
        patch(0x800f0e38,0x10400003,0x94730004);
        patch(0x800f0e3c,0x3283ffff,0x8c740000|GREY_TABLE);
        patch(0x800f0e40,0x3c027d50,0);
        patch(0x800f0e44,0x0062a025,0);
    }
    patch(0x800f0e1c,0x3c02800c,0x3c020000|(results_icons>>16));
    patch(0x800f0e20,0x24429158,0x34420000|(results_icons&65535));
}
/* Devil Jin easter egg (tekken3_ttt1_mod.c): while a player has asked for
 * it, Jin's punch-costume descriptor (entry 9 * 4 of the table the game reads
 * through metadata) becomes a copy named DEVIL JIN, with the width of its
 * name bitmap (Jin-T3-devil-name.4bpp, tools/ttt1_devil_jin.py), and the
 * bitmap replaces Jin's name above that player's life bar. */
enum { JIN_PUNCH_ENTRY=TEKKEN3_T3_JIN*4 };
static uint16_t devil_name[NAME_MAX_HALFWORDS*16];
static unsigned devil_name_halfwords;
static uint32_t devil_desc,jin_desc_stock;
static void devil_jin_load(void) {
    static int read;
    if(read)return;read=1;
    const char *root=tekken3_ttt1_asset_root();char path[4096];
    if(!root || snprintf(path,sizeof path,"%s/Jin-T3-devil-name.4bpp",root)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");if(!f)return;
    long size=(fseek(f,0,SEEK_END)==0)?ftell(f):-1;rewind(f);
    if(size>0 && size%32==0 && size/32<=NAME_MAX_HALFWORDS &&
       fread(devil_name,1,(size_t)size,f)==(size_t)size)devil_name_halfwords=(unsigned)(size/32);
    fclose(f);
    if(!devil_name_halfwords)return;
    jin_desc_stock=psx_mod_read_word(metadata+JIN_PUNCH_ENTRY*4);
    devil_desc=guest_desc(DEVIL_DESC);
    for(unsigned i=0;i<12;i++)psx_mod_write_byte(devil_desc+i,psx_mod_read_byte(jin_desc_stock+i));
    copy_host(devil_desc+12,(const unsigned char*)"DEVIL JIN",10);
    /* +0 points at the name string the stage loading screen spells in its
     * chrome letters: Jin's copy still pointed at "JIN". */
    psx_mod_write_word(devil_desc,devil_desc+12);
    psx_mod_write_byte(devil_desc+5,(unsigned char)(devil_name_halfwords*4));
}
static void devil_jin_name(unsigned state) {
    devil_jin_load();
    if(!devil_name_halfwords)return;
    int wanted=tekken3_devil_jin_requested(0) || tekken3_devil_jin_requested(1);
    uint32_t entry=metadata+JIN_PUNCH_ENTRY*4,target=wanted?devil_desc:jin_desc_stock;
    if(psx_mod_read_word(entry)!=target)psx_mod_write_word(entry,target);
    if(state==TEKKEN3_SCREEN_FIGHT)for(unsigned p=0;p<2;p++)
        if(tekken3_devil_jin_player(p))gr_vram_transfer_in(464,p*256,devil_name_halfwords,16,devil_name);
}
/* At the selector the name switches as soon as the request is made, as
 * Eddy's does to TIGER on Start. The overlay draws each player's name from
 * that player's block: atlas index at 0x80118674 and width in pixels at
 * 0x80118678 (+0x7C for player 2); Start on Eddy turns P1's 8 (EDDY, 33)
 * into 21 (TIGER, 37) and leaves P2 alone. The requesting player gets index
 * DEVIL_NAME_ID + p, pointed at his row of the atlas (free, since he is on
 * Jin), so a second Jin keeps his own name. Past every character ID: 40
 * and 41 used to be, Unknown's and the first DR character's. */
enum { SELECTOR_NAME_ID=TEKKEN3_SELECTOR_BLOCKS+0x28 };
enum { DEVIL_NAME_ID=64 };
static void devil_jin_selector_name(void) {
    if(!devil_name_halfwords)return;
    for(unsigned p=0;p<2;p++) {
        if(!tekken3_devil_jin_requested(p) || psx_mod_read_word(TEKKEN3_SELECTOR_BLOCKS+0x1c+p*TEKKEN3_SELECTOR_BLOCK_SIZE)!=JIN_PUNCH_ENTRY/4)continue;
        unsigned row=NAME_ROW+p,id=DEVIL_NAME_ID+p;
        gr_vram_transfer_in(NAME_X,row*16,devil_name_halfwords,16,devil_name);
        psx_mod_write_word(name_table+id*4,0x80|(row<<12));
        psx_mod_write_word(SELECTOR_NAME_ID+p*TEKKEN3_SELECTOR_BLOCK_SIZE,id);
        psx_mod_write_word(SELECTOR_NAME_ID+4+p*TEKKEN3_SELECTOR_BLOCK_SIZE,devil_name_halfwords*4);
    }
}
/* The selector loads the big portrait when the character under the cursor
 * differs from the one shown (+0x14): once a player confirms Panda or
 * Tiger, or cancels them, mark it as none so the portrait loads again,
 * through the decoder (__wrap_func_80031BFC). */
static int alt_face_shown[2];
static void alt_face_selector(void) {
    for(unsigned p=0;p<2;p++) {
        uint32_t block=TEKKEN3_SELECTOR_BLOCKS+p*TEKKEN3_SELECTOR_BLOCK_SIZE;
        int want=confirmed((int)p) && alt_face(cursor_character((int)p),psx_mod_read_word(block+0x20));
        if(want==alt_face_shown[p])continue;
        alt_face_shown[p]=want;
        psx_mod_write_word(SHOWN_CHARACTER+p*TEKKEN3_SELECTOR_BLOCK_SIZE,NO_CHARACTER);
    }
}
/* The loading screen's card of player p: their guest's, or Panda's or
 * Tiger's for the costume they fight in; NULL for any other fighter. */
static const Tekken3Guest *card_face(unsigned p) {
    unsigned id=psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2);
    if(tekken3_guest_character(id)>=0)return &guests[p];
    return alt_face(id,psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+p*2));
}
static void loading_card_palette(unsigned p) {
    const Tekken3Guest *g=card_face(p);
    if(!g)return;
    ttt1_ui_palette_upload(&loading_palette[p],LOADING_PALETTE_Y+p,(const uint16_t*)(g->ui+g->ui_offsets[4]+20));
}
static void arena_tick(unsigned state);
static void opponents_tick(unsigned state);
static int lift_player=-1;            /* Ogre's cutscene lifts a guest on this side (below) */
static void team_tick(unsigned state);
static void portraits_tick(unsigned state);
/* The CPU's fighter of the current Survival fight (ID * 4 + costume), noted
 * as beaten when the next fight loads. A new run starts at the selector. */
static void survival_tick(unsigned state) {
    static int current=-1;
    if(tekken3_mode()!=TEKKEN3_MODE_SURVIVAL){current=-1;return;}
    /* The wins above the health bars (0x800AFACC) is the sum of the counters
     * of IDs 0..21, set when a fight is won (0x800B16A8): a guest's win goes
     * in a counter past the table and is left out. The bottom line and the
     * ranking read the stage count (0x800AFAAC), which is right. */
    if(psx_mod_read_word(0x800afacc)!=psx_mod_read_word(0x800afaac))psx_mod_write_word(0x800afacc,psx_mod_read_word(0x800afaac));
    if(state==TEKKEN3_SCREEN_SELECTOR){memset(survival_beaten,0,sizeof survival_beaten);memset(sv_guest_wins,0,sizeof sv_guest_wins);current=-1;return;}
    if(state==TEKKEN3_SCREEN_FIGHT && tekken3_phase()>=TEKKEN3_FIGHT_PHASE_READY) {
        for(unsigned p=0;p<2;p++)if(!psx_mod_read_half(TEKKEN3_HUMAN+p*2))
            current=(int)(psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2)*4+(psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+p*2)&3));
    } else if(state==TEKKEN3_SCREEN_LOADING && current>=0) {
        unsigned id=(unsigned)current>>2;
        if(id<sizeof survival_beaten)survival_beaten[id]|=alt_face(id,(unsigned)current&3)?BEATEN_ALT:BEATEN_STOCK;
        else if(tekken3_guest_character(id)>=0)sv_guest_wins[tekken3_guest_character(id)]++;
        current=-1;
    }
}
static int demo_taken;                 /* the attract demo's fighters taken over (demo_fighters) */
void tekken3_ttt1_roster_tick(void) {
    if(enabled<0)enabled=roster_setting();
    if(!enabled)return;
    if(!initialized)initialize();if(!initialized)return;
    patch_tables();
    unsigned state=tekken3_screen();
    arena_tick(state);
    if(state!=TEKKEN3_SCREEN_FIGHT && state!=TEKKEN3_SCREEN_LOADING && state!=1)demo_taken=0;
    cpu_switch_tick();
    opponents_tick(state);
    if(state!=TEKKEN3_SCREEN_FIGHT)lift_player=-1;
    team_tick(state);
    portraits_tick(state);
    devil_jin_name(state);
    int cabinet=state==TEKKEN3_SCREEN_SELECTOR && psx_mod_read_word(TEKKEN3_SELECTOR_OVERLAY)==TEKKEN3_SELECTOR_OVERLAY_CODE;
    tekken3_ranking_tick();
    static int was_cabinet;
    /* A fight since the modes menu (Practice's PLAYER SELECT goes 8, 1, 9;
     * a new mode 4, 9): the selector did not reload its palettes. */
    static unsigned cabinet_frames;
    static int fought,from_fight;
    if(state==TEKKEN3_SCREEN_FIGHT)fought=1;
    if(state==TEKKEN3_SCREEN_MENU)fought=0;
    if(!was_cabinet && cabinet){from_fight=fought;cabinet_frames=0;}
    if(cabinet && ++cabinet_frames==10) {
        if(from_fight && icon_palettes_saved)icon_palettes_move(0);
        else if(!from_fight)icon_palettes_move(1);
    }
    if(was_cabinet && !cabinet)closed_page=page;
    was_cabinet=cabinet;
    if(!cabinet){page=STOCK_PAGE;stock_saved=reopened=0;confirmed_page[0]=confirmed_page[1]=-1;alt_face_shown[0]=alt_face_shown[1]=0;}
    /* Reopening on the Tag page is for coming back to the selector from a
     * fight (Practice's player select, a continue), not for a new mode. */
    if(state==TEKKEN3_SCREEN_MENU)closed_page=STOCK_PAGE;
    /* Confirming passes through one frame of state 8, then the loading (11),
     * and all that while the 16:9 view keeps showing the selector's
     * composition: its tiles must still be there. */
    static unsigned away;
    away=(cabinet || state==TEKKEN3_SCREEN_VS_GRID || state==TEKKEN3_SCREEN_LOADING || team_screen(state) ||
          (state==TEKKEN3_SCREEN_RESULTS && tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE) || time_attack_end(state) ||
          (survival_end(state) && tiles_active))?0:away+1;
    survival_tick(state);
    if(away>=3)tiles_release();
    if(state==TEKKEN3_SCREEN_VS_GRID){grid_availability();grid_park_prompt_cursor();grey_rows_release();}
    if(state!=TEKKEN3_SCREEN_VS_GRID){
        if(grid_page){grid_page=0;write_grid_page();}
        grid_confirmed_page[0]=grid_confirmed_page[1]=-1;
    }
    for(unsigned p=0;p<2;p++)if(state!=TEKKEN3_SCREEN_LOADING) {
        ttt1_ui_palette_release(&loading_palette[p],LOADING_PALETTE_Y+p);
        loading_card_drawn[p]=0;
        psx_mod_gpu_sprite_hd_clear(HD_SLOTS+p);
    }
    if(cabinet) {
        /* The overlay's "ID < 22" tests and its availability mask. Not the
         * two at 0x8010D9B4 and 0x8010DA30: as the selector opens, they let
         * a player's last fighter look for its cell, and 22 (none yet) is
         * the ID of every hidden cell of a locked roster: the cursor started
         * on the first one, empty (B58, GH#7). Stock, 22 takes the default
         * cell; a guest found no cell in the stock page either. */
        immediate(0x8010d5f0,0x1f,(0x1fffffu|guest_bits())>>16);
        immediate(0x8010db38,23,select_bound());
        immediate(0x8010dc0c,22,select_bound());immediate(0x8010f7b0,22,select_bound());
        /* Phase 1: the overlay has built its grid, as many cells as the
         * roster has unlocked fighters. */
        if(!stock_saved && tekken3_phase()==1) {
            for(unsigned i=0;i<GRID_BYTES;i++)stock_grid[i]=psx_mod_read_byte(GRID+i);
            for(unsigned i=0;i<sizeof stock_ids;i++)stock_ids[i]=psx_mod_read_byte(CELL_IDS+i);
            stock_count=psx_mod_read_word(GRID_COUNT);
            stock_two_rows=psx_mod_read_word(TWO_ROWS);
            stock_available=psx_mod_read_word(CABINET_AVAILABLE);
            stock_saved=1;
        }
        /* Reopen the Tag page once the selector has settled: choosing
         * phase, player 1's cursor on a real character, for 15 frames. */
        static unsigned settled;
        if(!stock_saved || reopened || tekken3_phase()!=1 ||
           cursor_character(0)>=select_bound() || cursor_character(0)==ABSENT)settled=0;
        else if(++settled>=15) {
            reopened=1;
            if(closed_page!=page && (closed_page!=DR_PAGE || dr_shown()))show_page(closed_page);
        }
        if(page!=STOCK_PAGE && tekken3_phase()<=1){write_page();hide_hidden_cell();}
        for(unsigned p=0;p<2;p++)follow(p,cursor_character((int)p));
        patch_name_lookup();
        write_names();
        devil_jin_selector_name();
        alt_face_selector();
    }
    if(cabinet)patch_third_costume_lookup();
    if(cabinet || state==TEKKEN3_SCREEN_VS_GRID)tiles_upload();
    /* A Team Battle's FIGHT screens (state 11 for a few frames, then state 8
     * before phase 6) line up the teams again, but the tiles went back at
     * the fight: they go up again when the screen first asks for a guest's
     * icon (__wrap_func_8004B928). Not as the screen starts: the fight's
     * last picture is still on screen then, drawn with player 1's texture
     * band and the arena palettes of rows 480.. that the tiles take. The
     * screen loads the next fighters into that band meanwhile: the tiles go
     * back on top each frame, and tiles_release returns the game's content. */
    else if(state==TEKKEN3_SCREEN_RESULTS && tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE && !tiles_active)tiles_upload();
    else if(team_screen(state) && tiles_active)tiles_upload();
    /* Elsewhere (Team Battle's RESULTS, Time Attack's and Survival's end)
     * the tiles stay up with no upload: the frames still count, or no place
     * would ever be old enough for place_for to give it to a DR character
     * (the Tag page's guests hold them all), and it showed "?". */
    else if(tiles_active)tiles_frame++;
    time_attack_beaten(state);
    survival_guests_beaten(state);
    force_bosses_beaten(state);
    if(state==TEKKEN3_SCREEN_RESULTS && tiles_active)results_history_patch();
    if(state==TEKKEN3_SCREEN_FIGHT)effect_headers();
    embu_effect_headers(state);
    if(state==TEKKEN3_SCREEN_LOADING)hd_portraits_tick();
    if(state==TEKKEN3_SCREEN_LOADING) {
        /* Arcade loading thumbnails have half-height pixels. The PS1's framed
         * team cards use 58 rows, so preserve their aspect ratio. One card
         * per player who chose a guest: player 1's at ICON_X, player 2's
         * beside it. */
        for(unsigned p=0;p<2;p++) {
            unsigned id=psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2);
            if(tekken3_guest_character(id)<0) {
                const Tekken3Guest *alt=card_face(p);
                if(!alt)continue;
                if(loading_card_drawn[p])loading_card_palette(p);
                gr_vram_transfer_in(ICON_X+p*16,ICON_Y,16,58,alt->loading_pixels);
                hd_card_put(p,alt,card_uv(p));
                continue;
            }
            follow(p,id);
            follow_costume(p,psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+p*2));
            reset_button_donor(p);
            const Tekken3Guest *g=&guests[p];
            if(loading_card_drawn[p])loading_card_palette(p);
            gr_vram_transfer_in(ICON_X+p*16,ICON_Y,16,58,g->loading_pixels);
            hd_card_put(p,g,card_uv(p));
        }
    }
    /* Selection identity: the actor carries its guest's own ID. */
    if(state==TEKKEN3_SCREEN_FIGHT) {
        static int selected=-1;int wanted=0;
        for(unsigned p=0;p<2;p++) {
            unsigned id=tekken3_actor_half(p,TEKKEN3_ACTOR_ID);
            if(id==native_id[p]){wanted=1;continue;}
            if(tekken3_guest_character(id)<0)continue;
            /* The loading screen already chose from 0x800ADD5C. In a team
             * battle the actor still carries the previous member for the
             * first frames of the next round: follow it only once the
             * round runs. */
            if(tekken3_phase()>=TEKKEN3_FIGHT_PHASE_READY) {
                follow(p,id);
                follow_costume(p,tekken3_actor_half(p,0x14)&3);
            }
            wanted=1;gr_vram_transfer_in(464,p*256,guests[p].name_halfwords,16,guests[p].name_pixels);
        }
        for(unsigned p=0;p<2;p++)if(tekken3_ttt1_native_model_player(p) || tekken3_jin_drawn_player(p))wanted=1;   /* Devil Jin, F32, Jin's DR body */
        if(wanted!=selected){tekken3_ttt1_select(wanted);selected=wanted;}
    }
}

void __wrap_func_80052938(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->gpr[31]==0x80053c10 || cpu->gpr[31]==0x80053884)) {
        int primary=cpu->gpr[31]==0x80053884;
        unsigned b=psx_mod_read_half(0x800adf00+cpu->gpr[primary?19:20]*2);
        unsigned state=cpu->gpr[16];int x=psx_mod_read_word(state+8),y=psx_mod_read_word(state+12);
        /* The player block holds the game's seven-column cell; move on the
         * page as drawn, then store the game's cell back. */
        if(grid_page && x>=0 && y>=0){int k=y*GRID_COLS+x;x=k%VS_TAG_COLS;y=k/VS_TAG_COLS;}
        int rows=(int)grid_rows();
        if(y<0 || y>=rows)y=0;if(x<0 || x>=(int)grid_width((unsigned)y))x=0;
        int dx=((b>>13)&1)-((b>>15)&1),dy=((b>>14)&1)-((b>>12)&1);
        int ox=x,oy=y;
        if(dx){int n=(int)grid_width((unsigned)y);x=(x+dx+n)%n;}
        else {y+=dy;if(y<0)y=0;if(y>=rows)y=rows-1;if(x>=(int)grid_width((unsigned)y))x=(int)grid_width((unsigned)y)-1;}
        /* The DR page's locked cells are shown, never landed on: along the row the next
         * open one, up or down the open one of that row nearest in x, else no move. */
        if(grid_page==DR_PAGE && !dr_open((unsigned)(y*VS_TAG_COLS+x))) {
            int n=(int)grid_width((unsigned)y),best=-1;
            if(dx){for(int i=1;i<n && best<0;i++){int c=(x+dx*i+n*i)%n;if(dr_open((unsigned)(y*VS_TAG_COLS+c)))best=c;}}
            else for(int c=0;c<n;c++)
                if(dr_open((unsigned)(y*VS_TAG_COLS+c)) && (best<0 || abs(c-x)<abs(best-x)))best=c;
            if(best>=0 && (best!=ox || y!=oy))x=best;else{x=ox;y=oy;}
        }
        if(grid_page){int k=y*VS_TAG_COLS+x;x=k%GRID_COLS;y=k/GRID_COLS;}
        cpu->gpr[17]=x;cpu->gpr[primary?18:19]=y;cpu->pc=primary?0x80053910:0x80053c9c;return;
    }
    __real_func_80052938(cpu);
}
void __wrap_func_80052940(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->gpr[31]==0x80053a1c || cpu->gpr[31]==0x80053d90)) {
        uint32_t root=cpu->gpr[4],state=cpu->gpr[5],input=cpu->gpr[6];
        unsigned x=psx_mod_read_word(state+8),y=psx_mod_read_word(state+12),n=psx_mod_read_word(state+44);
        unsigned cell=y*GRID_COLS+x;
        unsigned id=grid_page && cell<page_cells(grid_page)?entry_id(page_entry(grid_page,cell)):0;
        /* Every grid mode (VS 1, Team Battle 2, Tekken Ball 7): the native
         * path rejects IDs of 22 and above with a compiled-in bound
         * (0x80052EB0) that a code patch does not reach. */
        /* Punch or kick, like any fighter; Start or triangle (0x810) for a
         * third costume, as for the natives (in Team Battle the game takes
         * Start first, 0x80053968, a random team). Without a third costume,
         * triangle gives the first and Start nothing, as for a native whose
         * third is locked: the native path tested the bit of the stock
         * fighter the guest's ID shares, and Devil, Wang, Unknown took a
         * third costume that is their first again (GH#90). */
        int third=id && (input&0x810) && roster[tekken3_guest_character(id)].third_costume;
        if(id && !(input&0xf0) && !third){cpu->gpr[2]=1;cpu->pc=cpu->gpr[31];return;}
        cpu->gpr[29]-=32;psx_mod_write_word(cpu->gpr[29]+20,cpu->gpr[17]);
        if(id && ((input&0xf0) || third) && n<8 &&
           (psx_mod_read_word(state+36)&(1u<<(id&31)))) {
            /* Append the guest to the real native choice array;
             * continue through the game's availability, sound and completion
             * code with the same saved-register layout as its prologue. */
            psx_mod_write_word(cpu->gpr[29]+16,cpu->gpr[16]);
            psx_mod_write_word(cpu->gpr[29]+24,cpu->gpr[18]);
            psx_mod_write_word(cpu->gpr[29]+28,cpu->gpr[31]);
            cpu->gpr[17]=root;cpu->gpr[16]=state;cpu->gpr[18]=n;
            cpu->gpr[6]=id*4+(third?2:!!(input&0x60));
            psx_mod_write_word(state+56+n*4,cpu->gpr[6]);
            cpu->pc=0x80052f98;return;
        }
        cpu->pc=0x80052dec;return;
    }
    __real_func_80052940(cpu);
}
void __wrap_func_8004B790(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x8004b790) && tekken3_guest_character(cpu->gpr[4])>=0) {
        cpu->gpr[2]=ui_color+(uint32_t)tekken3_guest_character(cpu->gpr[4])*4;cpu->pc=cpu->gpr[31];return;
    }
    __real_func_8004B790(cpu);
}
void __wrap_func_8004B928(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x8004b928)) {
        /* Player 2's moved tiles lie over the stock icons (mod.c). */
        if(tekken3_screen()!=TEKKEN3_SCREEN_FIGHT || tekken3_phase()<TEKKEN3_FIGHT_PHASE_READY)tekken3_ttt1_moved_tiles_hide();
        uint32_t slot=cpu->gpr[29]+16;
        /* The grid's per-player small portrait (call returning to
         * 0x8005431C) turns any ID of 22 and above into 88, "?", with a
         * bound compiled into the recompiled code. Take the ID from the
         * player's cell instead: x at s1-28, y at s1-24. */
        /* The same call draws every member of the team panel (s0 = member,
         * s1 = player block + 36: availability mask, then +8 the count
         * chosen). Chosen members keep their own ID. In Team Battle the
         * others, the one being chosen included, stay "?" until the choice
         * is confirmed, as on the stock page; elsewhere the member being
         * chosen shows the cell under the cursor while it is still free. */
        if(cpu->gpr[31]==0x8005431c && cpu->gpr[16]<psx_mod_read_word(cpu->gpr[17]+8) &&
           cpu->gpr[16]<8) {
            /* A member already chosen: its ID came clamped to 88 like any ID
             * of 22 and above. The choices follow at +56 of the block. */
            unsigned member=psx_mod_read_word(cpu->gpr[17]+20+cpu->gpr[16]*4);
            if(tekken3_guest_character(member>>2)>=0)psx_mod_write_word(slot,member&~3u);
        } else if(cpu->gpr[31]==0x8005431c && grid_page && tekken3_mode()!=TEKKEN3_MODE_TEAM_BATTLE &&
           cpu->gpr[16]==psx_mod_read_word(cpu->gpr[17]+8)) {
            /* Only for a player choosing (block state 3, at s1-36): one
             * who has not joined (8) keeps "?", whatever cell the block
             * holds (GH#59: player 2's "?" became Kazuya, cell 0). */
            unsigned x=psx_mod_read_word(cpu->gpr[17]-28),y=psx_mod_read_word(cpu->gpr[17]-24);
            if(psx_mod_read_word(cpu->gpr[17]-36)==GRID_CHOOSING && x<GRID_COLS && y<3) {
                unsigned cell_id=psx_mod_read_byte(team_table+(y*GRID_COLS+x)*6+4);
                if(tekken3_guest_character(cell_id>>2)>=0 &&
                   (psx_mod_read_word(cpu->gpr[17])&(1u<<((cell_id>>2)&31))))
                    psx_mod_write_word(slot,cell_id);
            }
        }
        /* Team Battle's FIGHT screen (overlay call returning to 0x800B33D0)
         * lines up each team's other members, starting after the fighter on
         * stage and wrapping round: those still to fight, then the defeated
         * (checked, flags 0x68). s1 is the sprite's rank in the screen's
         * list: player 1's members from 0, three other sprites, then player
         * 2's (10..16 for teams of eight, 6..8 for teams of four). A guest's
         * ID comes clamped to 88 ("?"), like a CPU member still to fight.
         * Teams: 13 bytes from 0x800AFAE1 per player, ID * 4 + costume, +8
         * the member on stage, +12 the size. The game shows a player's whole
         * team but only the CPU's defeated members, the others "?": a guest
         * shows under the same rule. */
        if(cpu->gpr[31]==0x800b33d0 && tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE &&
           psx_mod_read_word(slot)==88) {
            unsigned size1=psx_mod_read_byte(0x800afae1+12);
            if(!size1 || size1>8)size1=8;
            unsigned s1=cpu->gpr[17],p=s1>=size1+2,j=p?s1-(size1+2):s1;
            uint32_t team=0x800afae1+13*p;
            unsigned size=psx_mod_read_byte(team+12),stage=psx_mod_read_byte(team+8);
            if(!size || size>8)size=8;
            unsigned m=(stage+1+j)%size;
            /* A player's own picks (team + 10 of them) show; the places the game
             * drew for the Random fill stay "?" until fought, like the stock
             * fighters drawn there. */
            unsigned picked=psx_mod_read_half(TEKKEN3_HUMAN+p*2)?psx_mod_read_byte(team+10):0;
            if(j+1<size && (m<picked || m<stage)) {
                unsigned member=psx_mod_read_byte(team+m);
                if(tekken3_guest_character(member>>2)>=0)psx_mod_write_word(slot,member&~3u);
            }
        }
        /* TEAM BATTLE RESULTS (state 12, overlay call returning to
         * 0x800EE150): s5 is the team list, s0 the member. */
        if(cpu->gpr[31]==0x800ee150 && psx_mod_read_word(slot)==88 &&
           (cpu->gpr[21]==0x800afae1 || cpu->gpr[21]==0x800afaee) && cpu->gpr[16]<8) {
            unsigned member=psx_mod_read_byte(cpu->gpr[21]+cpu->gpr[16]);
            if(tekken3_guest_character(member>>2)>=0)psx_mod_write_word(slot,member&~3u);
        }
        unsigned id=psx_mod_read_word(slot)>>2,costume=psx_mod_read_word(slot)&3;
        int k=tekken3_guest_character(id);
        /* Panda, Tiger: the icon is asked for with the costume (ID * 4 +
         * costume: the team panel, the FIGHT screen). Not in the attract
         * rankings, which list a character, not a costume. */
        const Tekken3Guest *alt=k<0 && tekken3_screen()!=TEKKEN3_SCREEN_RANKING?alt_face(id,costume):NULL;
        if(k<0 && !alt && cpu->gpr[31]==0x800f0420 && survival_end(tekken3_screen()))alt=survival_face(id);
        /* The attract rankings (state 17): the guest's face lies over the
         * icon of a stock fighter they do not list (tekken3_ttt1_records.c). */
        if(k>=0 && tekken3_screen()==TEKKEN3_SCREEN_RANKING) {
            int lent=tekken3_ranking_guest_slot(id);
            if(lent>=0){psx_mod_write_word(slot,(uint32_t)lent*4);k=-1;id=(unsigned)lent;}
        }
        if(k>=0) {
            /* Borrow icon slot 21: the Tag page tile of guest k, or on the
             * loading screen the card of the player who chose it. */
            uint32_t uv,tpage=ICON_PAGE;
            if((team_screen(tekken3_screen()) ||
                time_attack_end(tekken3_screen())) && !tiles_active)
                tiles_upload();
            /* Team Battle's FIGHT screen lines up the team's members: the
             * Tag page tiles are still in VRAM there (tiles_release waits). */
            int team_loading=(team_screen(tekken3_screen()) || tekken3_screen()==TEKKEN3_SCREEN_RESULTS) &&
                tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE && tiles_active;
            if(tekken3_screen()==TEKKEN3_SCREEN_LOADING && !team_loading) {
                unsigned p=psx_mod_read_half(TEKKEN3_FIGHTER_IDS)==id?0:1;
                if(!loading_card_drawn[p]){loading_card_drawn[p]=1;loading_card_palette(p);}
                uv=card_uv(p);
            } else {
                /* The place of its tile; none free: "?". With the tiles
                 * down, a guest's place as before the places came: k. */
                int pl=place_for((unsigned)k);
                if(pl<0 && !tiles_active && k<GUEST_MAX)pl=k;
                if(pl<0)uv=0;
                else {
                    uv=place_uv((unsigned)pl,place_palette_y((unsigned)pl,0));
                    tpage=place_page((unsigned)pl);
                    uint32_t flags=psx_mod_read_word(cpu->gpr[29]+20);
                    int grey=team_loading && (flags&0x20)?grey_palette_row((unsigned)k):0;
                    if(grey) {
                        uv=place_uv((unsigned)pl,(unsigned)grey);
                        psx_mod_write_word(cpu->gpr[29]+20,flags&~0x20u);
                    }
                }
            }
            if(!uv)psx_mod_write_word(slot,88);               /* "?" */
            else {
                psx_mod_write_word(slot,21*4);
                psx_mod_write_word(0x8002152c+21*8,uv);
                psx_mod_write_half(0x8002152c+21*8+4,tpage);
            }
        } else if(alt) {
            /* Slot 21 as for a guest: Panda's or Tiger's tile beside the
             * guests' (tiles_upload), greyed in its own palette row for a
             * defeated member; on the loading screen, the player's card. */
            unsigned a=(unsigned)(alt-alt_faces),state=tekken3_screen();
            if((team_screen(state) || time_attack_end(state) || survival_end(state)) && !tiles_active)tiles_upload();
            int team_loading=(team_screen(state) || state==TEKKEN3_SCREEN_RESULTS) && tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE && tiles_active;
            uint32_t uv=0,tpage=TILE_PAGE;
            if(state==TEKKEN3_SCREEN_LOADING && !team_loading) {
                unsigned p=psx_mod_read_half(TEKKEN3_FIGHTER_IDS)==id && psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES)==costume?0:1;
                if(card_face(p)==alt) {
                    if(!loading_card_drawn[p]){loading_card_drawn[p]=1;loading_card_palette(p);}
                    uv=card_uv(p);
                    tpage=ICON_PAGE;
                }
            } else if(tiles_active) {
                uint32_t flags=psx_mod_read_word(cpu->gpr[29]+20);
                int grey=team_loading && (flags&0x20);
                if(grey)psx_mod_write_word(cpu->gpr[29]+20,flags&~0x20u);
                uv=alt_tile_uv(a,grey);
            }
            if(uv) {
                psx_mod_write_word(slot,21*4);
                psx_mod_write_word(0x8002152c+21*8,uv);
                psx_mod_write_half(0x8002152c+21*8+4,tpage);
            }
        } else if(id==21) {
            psx_mod_write_word(0x8002152c+21*8,stock_icon_uv);
            psx_mod_write_word(0x8002152c+21*8+4,stock_icon_page);
        }
    }
    __real_func_8004B928(cpu);
}
/* The player whose portrait the decoder makes: selector, s0 = the player's
 * block; loading screen, s4 = the player. -1 for another caller. */
static int portrait_player(const CPUState *cpu) {
    if(cpu->gpr[31]==0x8010e574) {
        uint32_t b=cpu->gpr[16]-TEKKEN3_SELECTOR_BLOCKS;
        return b==0?0:b==TEKKEN3_SELECTOR_BLOCK_SIZE?1:-1;
    }
    return cpu->gpr[31]==0x8004c814 && cpu->gpr[20]<2?(int)cpu->gpr[20]:-1;
}
void __wrap_func_80031BFC(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x80031bfc) &&
       ((cpu->gpr[31]==0x8010e574 && tekken3_guest_character(psx_mod_read_word(cpu->gpr[16]+0x1c))>=0) ||
        (cpu->gpr[31]==0x8004c814 && cpu->gpr[20]<2 &&
         tekken3_guest_character(psx_mod_read_half(TEKKEN3_FIGHTER_IDS+cpu->gpr[20]*2))>=0))) {
        /* Selector: the guest of the cell. Loading screen: the player's choice. */
        unsigned id=cpu->gpr[31]==0x8004c814?psx_mod_read_half(TEKKEN3_FIGHTER_IDS+cpu->gpr[20]*2):
                    psx_mod_read_word(cpu->gpr[16]+0x1c);
        const Tekken3Guest *g=&roster[tekken3_guest_character(id)];
        copy_host(cpu->gpr[5],g->ui+g->ui_offsets[0],g->ui_lengths[0]);
        hd_portrait_face(portrait_player(cpu),g);
        cpu->gpr[2]=g->ui_lengths[0];cpu->pc=cpu->gpr[31];return;
    }
    /* Panda, Tiger: the stock portrait (Kuma's, Eddy's) was read and goes
     * through the decoder; the confirmed costume's face comes out instead.
     * Selector: s0 is the player block (+0 state, +0x1C character, +0x20
     * costume); loading screen: s4 is the player. */
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x80031bfc)) {
        const Tekken3Guest *g=NULL;
        if(cpu->gpr[31]==0x8010e574) {
            unsigned state=psx_mod_read_word(cpu->gpr[16]);
            if(state!=CHOOSING && state!=CHOOSING_CPU)
                g=alt_face(psx_mod_read_word(cpu->gpr[16]+0x1c),psx_mod_read_word(cpu->gpr[16]+0x20));
        } else if(cpu->gpr[31]==0x8004c814 && cpu->gpr[20]<2)
            g=alt_face(psx_mod_read_half(TEKKEN3_FIGHTER_IDS+cpu->gpr[20]*2),psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+cpu->gpr[20]*2));
        if(g) {
            copy_host(cpu->gpr[5],g->ui+g->ui_offsets[0],g->ui_lengths[0]);
            hd_portrait_face(portrait_player(cpu),g);
            cpu->gpr[2]=g->ui_lengths[0];cpu->pc=cpu->gpr[31];return;
        }
    }
    /* A stock portrait: the fighter's arcade one if the setup made it (B186). */
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x80031bfc)) {
        int p=portrait_player(cpu);
        unsigned id=cpu->gpr[31]==0x8010e574?psx_mod_read_word(cpu->gpr[16]+0x1c):
                    p>=0?psx_mod_read_half(TEKKEN3_FIGHTER_IDS+(unsigned)p*2):0xffff;
        hd_portrait_pixels(p,t3_face_portrait(id));
    }
    __real_func_80031BFC(cpu);
}
/* Loading-screen portrait is the same native banded TIM. */
void __wrap_func_80052AD0(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x80052ad0) &&
       cpu->gpr[31]==0x80052770 && cpu->gpr[20]<2 &&
       tekken3_guest_character(psx_mod_read_half(TEKKEN3_FIGHTER_IDS+cpu->gpr[20]*2))>=0) {
        /* The loader expects compressed input. Its decoder wrapper supplies
         * the validated TIM; never feed a raw TIM into the native LZ decoder. */
        psx_mod_write_byte(cpu->gpr[4],0);
        cpu->gpr[2]=0;cpu->pc=cpu->gpr[31];return;
    }
    __real_func_80052AD0(cpu);
}
void __wrap_func_80052958(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x80052958) && tekken3_guest_character(cpu->gpr[5])>=0)cpu->gpr[5]=9;
    __real_func_80052958(cpu);
}
void __wrap_func_80052990(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x80052990) && tekken3_guest_character(cpu->gpr[5])>=0)cpu->gpr[5]=9;
    __real_func_80052990(cpu);
}
void __wrap_func_8006BF20(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x8006bf20) && cpu->gpr[4]>=303 && cpu->gpr[4]<=306)
        cpu->gpr[4]-=(GUEST_MODEL-18)*4;
    /* A cinematic's character change: the file served from the kept ones (src/tekken3_cine_swap.c). */
    if((cpu->pc==0 || cpu->pc==0x8006bf20) && tekken3_cine_swap_read(cpu))return;
    __real_func_8006BF20(cpu);
}
void __wrap_func_8003626C(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x8003626c) && cpu->gpr[4]==GUEST_MODEL)cpu->gpr[4]=18;
    __real_func_8003626C(cpu);
}
void __wrap_func_80036294(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x80036294) && psx_mod_read_half(cpu->gpr[4]+28)==GUEST_MODEL) {
        cpu->gpr[2]=psx_mod_read_byte(0x80095950+18);cpu->pc=cpu->gpr[31];return;
    }
    __real_func_80036294(cpu);
}
void __wrap_func_800362C4(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x800362c4) && psx_mod_read_half(cpu->gpr[4]+28)==GUEST_MODEL) {
        cpu->gpr[2]=psx_mod_read_byte(0x80095984+18);cpu->pc=cpu->gpr[31];return;
    }
    __real_func_800362C4(cpu);
}
void __wrap_func_8003F044(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x8003f044) &&
       tekken3_guest_character(psx_mod_read_half(cpu->gpr[4]+24))>=0) {
        /* TTT1's Jun radius profile (80194C20[28] -> 800112DC) is byte-for-
         * byte identical to SLUS-00402's standard human profile. The stock
         * lookup has only 22 entries and ID 23 otherwise reads a null pointer. */
        uint32_t profile=psx_mod_read_word(0x80096ff0+TEKKEN3_T3_JIN*4);
        for(unsigned i=0;i<14;i++) {
            unsigned radius=psx_mod_read_half(profile+i*2);
            psx_mod_write_half(cpu->gpr[4]+0x218+i*20,radius);
            psx_mod_write_word(cpu->gpr[4]+0x21c+i*20,radius*radius);
        }
        cpu->pc=cpu->gpr[31];return;
    }
    __real_func_8003F044(cpu);
}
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
enum { MUSIC=0x800add08, MUSIC_COPY=0x800afaa3 };
static int arena_pending,music_only;
static unsigned arena_value,music_value;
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
static const char *fighter_name(unsigned id);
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
        if(guests){arena_pending=k>=0;music_only=psx_mod_read_word(cpu->gpr[4])==7;}
        if(k>=0) {
            unsigned owner=roster[k].arena_owner<TEKKEN3_T3_FIGHTERS?roster[k].arena_owner:TEKKEN3_T3_JIN;
            uint32_t record=psx_mod_read_word(TEKKEN3_FIGHTER_RECORDS+owner*16);
            arena_value=psx_mod_read_byte(record+10);music_value=psx_mod_read_byte(record+11);
            /* The STAGE line's arena and, on Tekken 3's stages, its music. */
            if(tekken3_stage_select_arena()>=0)arena_value=(unsigned)tekken3_stage_select_arena();
            if(tekken3_stage_select_music()>=0)music_value=(unsigned)tekken3_stage_select_music();
        }
        /* The fight's stage (src/tekken3_stage_source.c), from the arena of
         * the guest's model fighter or of the native's record (fighter * 4 +
         * costume, 0x800ADD98 + 2 * player). */
        int arena=-1;
        if(k>=0)arena=(int)arena_value;
        else if(p==0 || p==1) {
            unsigned id=psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2),costume=psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+p*2)&3;
            uint32_t record=id<23?psx_mod_read_word(TEKKEN3_FIGHTER_RECORDS+(id*4+costume)*4):0;   /* 23 records: Tiger is 22 */
            if(record>>24==0x80)arena=psx_mod_read_byte(record+10);
            if(uniform>=0)arena=uniform;             /* B167: the school */
        }
        tekken3_stage_source_decide(scene?~0u:mode,p,k>=0?roster[k].key:NULL,arena);
        /* Gon's arena (Roger's, Alex's) given a TTT stage: that stage's (B122). */
        if(k>=0 && tekken3_stage_source_load_arena()>=0)arena_value=(unsigned)tekken3_stage_source_load_arena();
    }
    __real_func_8004F3B0(cpu);
    /* B167: the uniform's arena and music, written as a guest's until the fight (arena_tick);
     * Tekken Ball keeps its own arena. */
    if(uniform>=0) {
        unsigned mode=psx_mod_read_word(cpu->gpr[4]);
        arena_value=(unsigned)uniform;music_value=uniform_music;music_only=mode==TEKKEN3_MODE_TEKKEN_BALL;arena_pending=1;
        if(!music_only){psx_mod_write_half(TEKKEN3_ARENA,(uint16_t)arena_value);psx_mod_write_byte(TEKKEN3_ARENA_COPY,(uint8_t)arena_value);}
        psx_mod_write_half(MUSIC,(uint16_t)music_value);psx_mod_write_byte(MUSIC_COPY,(uint8_t)music_value);
        fprintf(stderr,"TTT1 characters: CPU P%d: %s in the school uniform (TTT Start model): arena %d (B167)\n",
                arena_player(cpu)+1,fighter_name(psx_mod_read_half(TEKKEN3_FIGHTER_IDS+arena_player(cpu)*2)),uniform);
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
        psx_mod_write_half(MUSIC,(uint16_t)tekken3_stage_select_music());
        psx_mod_write_byte(MUSIC_COPY,(uint8_t)tekken3_stage_select_music());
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
enum { OPPONENTS=0x800afb18u, STAGE_INDEX=0x800afaacu };
enum { OPPONENT_COUNT=10 };
static unsigned guests_min=1,guests_max=2,boss_one_in=4;
static char boss_key[32];
static int hidden_boss(unsigned k) {
    const char *n=roster[k].key;
    return !strcmp(n,"devil") || !strcmp(n,"angel") || !strcmp(n,"unknown") || roster[k].hidden_boss;
}
/* Mokujin (15) is the one stock fighter the game's own draws leave out of
 * Time Attack, Survival, Tekken Ball and the CPU's Team Battle team: they
 * may swap a drawn fighter for him as for a guest (pool entry NO_GUEST),
 * once he is unlocked (bit 15 of the available fighters, 0x80097EF0). */
enum { NO_GUEST=0xff };
static int mokujin_unlocked(void){return (psx_mod_read_word(TEKKEN3_UNLOCKED_FIGHTERS)>>TEKKEN3_T3_MOKUJIN&1)!=0;}
static const char *fighter_name(unsigned id) {
#define SHOWN_F(id, NAME, key, files, shown) shown,
#define SHOWN_N(id, NAME, key, shown) shown,
    static const char *stock[TEKKEN3_T3_FIGHTERS]={ TEKKEN3_T3_ROSTER(SHOWN_F, SHOWN_N) };
    int k=tekken3_guest_character(id);
    return k>=0?roster[k].name:id<TEKKEN3_T3_FIGHTERS?stock[id]:"?";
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
            if(*k && strcmp(k,"-") && forced[p]<0)fprintf(stderr,"TTT1 characters: TEKKEN3_FORCE_FIGHTERS: no fighter %s\n",k);
        }
    }
    for(unsigned p=0;p<2;p++) {
        if(forced[p]<0 || psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2)==(unsigned)forced[p])continue;
        psx_mod_write_half(TEKKEN3_FIGHTER_IDS+p*2,(uint16_t)forced[p]);
        fprintf(stderr,"TTT1 characters: P%u forced to %s (TEKKEN3_FORCE_FIGHTERS)\n",p+1,fighter_name((unsigned)forced[p]));
    }
}
static void demo_fighters(void) {
    if(demo_taken)return;
    demo_taken=1;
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
    unsigned other=draw(n-1);
    if(other>=(unsigned)demo_turn)other++;
    for(unsigned i=0;i<n;i++)if((int)list[i]==forced[1] && i!=(unsigned)demo_turn)other=i;
    psx_mod_write_half(TEKKEN3_FIGHTER_IDS,(uint16_t)list[demo_turn]);
    psx_mod_write_half(TEKKEN3_FIGHTER_IDS+2,(uint16_t)list[other]);
    fprintf(stderr,"TTT1 characters: attract demo, %s against %s (%u fighters)\n",fighter_name(list[demo_turn]),
            fighter_name(list[other]),n);
}
static void opponents_tick(unsigned state) {
    static unsigned char written[OPPONENT_COUNT*4];
    static int configured;
    if(!configured) {
        configured=1;
        const char *e=getenv("TEKKEN3_CPU_GUESTS");
        unsigned a,b,c;
        if(e && sscanf(e,"%u,%u,%u,%31s",&a,&b,&c,boss_key)>=3 && a<=b && b<=4){guests_min=a;guests_max=b;boss_one_in=c;}
    }
    unsigned mode=tekken3_mode();
    if(state!=TEKKEN3_SCREEN_LOADING || (mode!=TEKKEN3_MODE_ARCADE && mode!=TEKKEN3_MODE_TIME_ATTACK) || psx_mod_read_word(STAGE_INDEX)!=0)return;
    unsigned char list[OPPONENT_COUNT*4];
    for(unsigned i=0;i<sizeof list;i++)list[i]=psx_mod_read_byte(OPPONENTS+i);
    if(list[9*4]!=14 || !memcmp(list,written,sizeof list))return;      /* not built yet, or ours */
    unsigned human=psx_mod_read_half(TEKKEN3_HUMAN)?0:1,player=psx_mod_read_half(TEKKEN3_FIGHTER_IDS+human*2);
    unsigned pool[ROSTER_MAX+1],bosses[ROSTER_MAX],n=0,nb=0;
    for(unsigned k=0;k<ROSTER_MAX;k++) {
        if(!entry_playable(k) || entry_id(k)==player)continue;
        if(hidden_boss(k))bosses[nb++]=k;else pool[n++]=k;
    }
    if(mode==TEKKEN3_MODE_TIME_ATTACK && player!=TEKKEN3_T3_MOKUJIN && mokujin_unlocked())pool[n++]=NO_GUEST;   /* Arcade's own draw has him */
    unsigned count=guests_max>guests_min?guests_min+draw(guests_max-guests_min+1):guests_min,extras=n;
    unsigned stages[4]={4,5,6,7};
    for(unsigned i=0;i<count && n;i++) {
        unsigned s=i+draw(4-i),tmp=stages[i];stages[i]=stages[s];stages[s]=tmp;   /* a stage not yet taken */
        unsigned g=draw(n),k=pool[g];pool[g]=pool[--n];                             /* a guest not yet taken */
        unsigned id=k==NO_GUEST?TEKKEN3_T3_MOKUJIN:entry_id(k);
        list[stages[i]*4]=(unsigned char)id;
        fprintf(stderr,"TTT1 characters: %s is the CPU's stage %u opponent (%u extras)\n",fighter_name(id),stages[i]+1,extras);
    }
    if(nb && boss_one_in && !draw(boss_one_in)) {
        unsigned k=bosses[draw(nb)];
        for(unsigned i=0;i<nb;i++)if(!strcmp(roster[bosses[i]].key,boss_key))k=bosses[i];
        list[8*4]=(unsigned char)entry_id(k);
        fprintf(stderr,"TTT1 characters: %s replaces the stage 9 boss (%u bosses)\n",roster[k].name,nb);
    }
    for(unsigned i=0;i<sizeof list;i++)psx_mod_write_byte(OPPONENTS+i,list[i]);
    memcpy(written,list,sizeof list);
}
/* Ogre's cutscene lifts the stage 9 boss (F07). Its setup (phase 16, the
 * Arcade overlay's 0x800B3CA0, interpreted) turns the human's actor into the
 * one Ogre lifts: 0x800361EC(actor, model), model 26 / 27 Heihachi (Jin's
 * 18 / 19 for a Heihachi player: the stage 9 boss either way), the costume
 * from 0x800AFA88 + 0xB1; then ID and move key from +0x14 / 4, the files
 * wanted (0x8006C618), the model's files read (0x80036310) and built
 * (0x80035CE8), both models marked loaded (0x8006C63C). Its script plays
 * Ogre's moves 2227 (Ogre) and 2228 (the one lifted). 0x800361EC's page is
 * patched (patch_tables), so the overlay's call to it is interpreted and
 * never reaches a wrapper: a guest the mod drew in Heihachi's place
 * (opponent list entry 9) takes the actor at the next call, 0x8006C618 at
 * 0x800B3E1C (player 1) or 0x800B3EFC (player 2): its descriptor entry and
 * ID, model 52 (the files of the guest the player now follows), Heihachi's
 * move key kept; grafted once both models are marked loaded. Phase 20
 * reloads the player's own fighter (0x8002A40C): the identity goes back
 * first. */
enum { LIFT_WANT_P1=0x800b3e24u, LIFT_WANT_P2=0x800b3f04u, LIFT_LOADED=0x800b3f64u };
enum { LIFT_WANT_CALL=0x0c01b186, LIFT_LOADED_CALL=0x0c01b18f };   /* words of code: they fit an int */
static int lift_site(uint32_t back,uint32_t call) {
    return psx_mod_read_word(back-8)==call && tekken3_screen()==TEKKEN3_SCREEN_FIGHT &&
           tekken3_phase()==TEKKEN3_FIGHT_PHASE_OGRE_SCENE && initialized && tekken3_ttt1_roster_enabled();
}
extern void __real_func_8006C618(CPUState *cpu);
void __wrap_func_8006C618(CPUState *cpu) {
    uint32_t back=cpu->gpr[31];
    if((cpu->pc==0 || cpu->pc==0x8006c618) && (back==LIFT_WANT_P1 || back==LIFT_WANT_P2) && lift_site(back,LIFT_WANT_CALL)) {
        unsigned player=back==LIFT_WANT_P2,id=psx_mod_read_byte(OPPONENTS+8*4),costume=psx_mod_read_byte(OPPONENTS+8*4+1)&3;
        uint32_t actor=tekken3_actor(player);
        int k=tekken3_guest_character(id);
        /* B163: the player's own identity as a native on its TTT1 or DR moves
         * came before the boss's: a guest boss read the player's files (Ogre
         * lifted Hwoarang in Devil's place). Lent until phase 20's reload. */
        if(native_id[player]!=NO_NATIVE) {
            lifted_native[player]=natives[player];lifted_native_id[player]=native_id[player];
            native_id[player]=NO_NATIVE;bump(player);
            fprintf(stderr,"TTT1 characters: Ogre's cutscene, P%u leaves %s until the reload\n",player+1,natives[player].data_prefix);
        }
        if(k<0)fprintf(stderr,"TTT1 characters: Ogre's cutscene lifts %s (P%u)\n",fighter_name(psx_mod_read_half(actor+TEKKEN3_ACTOR_ID)),player+1);
        else {
            psx_mod_write_half(actor+0x14,(uint16_t)(id*4+costume));
            psx_mod_write_half(actor+0x18,(uint16_t)id);
            psx_mod_write_half(actor+0x1c,GUEST_MODEL);
            if(!player)cpu->gpr[5]=cpu->gpr[6]=GUEST_MODEL;   /* player 1's model, wanted on both lines */
            follow(player,id);follow_costume(player,costume);
            lift_player=(int)player;
            fprintf(stderr,"TTT1 characters: Ogre's cutscene lifts %s, the stage 9 boss (P%u)\n",roster[k].name,player+1);
        }
    }
    __real_func_8006C618(cpu);
}
extern void __real_func_8006C63C(CPUState *cpu);
void __wrap_func_8006C63C(CPUState *cpu) {
    uint32_t back=cpu->gpr[31];
    int graft=(cpu->pc==0 || cpu->pc==0x8006c63c) && back==LIFT_LOADED && lift_player>=0 && lift_site(back,LIFT_LOADED_CALL);
    __real_func_8006C63C(cpu);
    if(graft && cpu->pc==back)tekken3_ttt1_guest_now((unsigned)lift_player);
}
/* Phase 20's reload (src/tekken3_embu_scenes.c): the player's own fighter. */
void tekken3_ogre_lift_reload(unsigned p1,unsigned c1,unsigned p2,unsigned c2) {
    /* B163: the native's moves back before the reload loads them (the choice
     * stays made: tekken3_native_moves_reload does not make it again). */
    for(unsigned p=0;p<2;p++)
        if(lifted_native_id[p]!=NO_NATIVE && lifted_native_id[p]==(p?p2:p1)) {
            natives[p]=lifted_native[p];native_id[p]=lifted_native_id[p];bump(p);
            fprintf(stderr,"TTT1 characters: Ogre's cutscene over, P%u back on %s\n",p+1,natives[p].data_prefix);
        }
    lifted_native_id[0]=lifted_native_id[1]=NO_NATIVE;
    if(lift_player<0)return;
    unsigned id=lift_player?p2:p1;
    follow((unsigned)lift_player,id);follow_costume((unsigned)lift_player,(lift_player?c2:c1)&3);
    fprintf(stderr,"TTT1 characters: Ogre's cutscene over, P%d back to %s\n",lift_player+1,fighter_name(id));
    lift_player=-1;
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
/* The loading screen reloads a player's portrait only when the one asked
 * for (a byte per player, 0x800B8D5A + player) differs from the one held
 * (0x80098106 + player; the selector's cursor byte). Every guest asks for
 * 21, the stock "guest" portrait, and 21 is also what the byte holds for a
 * player 2 who never joined the grid, or after an earlier guest: the load
 * was skipped and the CPU's guest showed a silhouette (Tekken Ball), or the
 * previous guest's face. Outside the selector and the grid, a guest's held
 * portrait is marked as none (0xFF), so it always reloads, from the guest's
 * own files (__wrap_func_80031BFC). */
enum { HELD_PORTRAIT=0x80098106u };
enum { GUEST_PORTRAIT=21, NO_PORTRAIT=0xff };
static void portrait_reload(unsigned player) {
    if(psx_mod_read_byte(HELD_PORTRAIT+player)==GUEST_PORTRAIT)psx_mod_write_byte(HELD_PORTRAIT+player,NO_PORTRAIT);
}
static void portraits_tick(unsigned state) {
    if(state==TEKKEN3_SCREEN_SELECTOR || state==TEKKEN3_SCREEN_VS_GRID)return;
    for(unsigned p=0;p<2;p++) {
        unsigned id=psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2);
        if(tekken3_guest_character(id)>=0)portrait_reload(p);
        /* Kuma and Panda, Eddy and Tiger ask for the same portrait: always
         * reload theirs, so the costume's face comes out (alt_face). Not
         * during the loading screen itself, which would load it again. */
        else if(state!=TEKKEN3_SCREEN_LOADING && alt_face_character(id))psx_mod_write_byte(HELD_PORTRAIT+p,NO_PORTRAIT);
    }
}
enum { SURVIVAL_DRAW_RETURN=0x800b0c00u };
enum { SURVIVAL_GUESTS_FROM=7, SURVIVAL_BOSSES_FROM=17 };
static unsigned survival_guest_one_in=4,survival_boss_one_in=8;
extern void __real_func_8004F0E4(CPUState*);
void __wrap_func_8004F0E4(CPUState *cpu) {
    static int recent[4]={-1,-1,-1,-1},configured;
    static unsigned next_recent;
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
       tekken3_mode()==TEKKEN3_MODE_SURVIVAL && tekken3_ttt1_roster_enabled() && roster_count) {
        unsigned stage=psx_mod_read_word(STAGE_INDEX),mine=psx_mod_read_half(TEKKEN3_FIGHTER_IDS+(player^1)*2);
        unsigned pool[ROSTER_MAX+1],n=0;
        int boss=stage>=SURVIVAL_BOSSES_FROM && survival_boss_one_in && !draw(survival_boss_one_in);
        int guest=!boss && stage>=SURVIVAL_GUESTS_FROM && survival_guest_one_in && !draw(survival_guest_one_in);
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
            unsigned k=pool[draw(n)],id=k==NO_GUEST?TEKKEN3_T3_MOKUJIN:entry_id(k);
            psx_mod_write_half(TEKKEN3_FIGHTER_IDS+player*2,(uint16_t)id);
            recent[next_recent++%4]=(int)k;
            fprintf(stderr,"TTT1 characters: %s is the CPU's Survival opponent (stage %u, %u %s)\n",fighter_name(id),stage+1,n,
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
 * in a filled place (the CPU's, a Random fill's) tosses its moves, Tekken 3
 * or TTT1, kept for the match (tekken3_native_moves_assign). Mokujin is
 * subject to his unlock. TEKKEN3_TEAM_GUESTS="one_in,max[,boss_one_in]" sets
 * the CPU's rates (max 0 = no guest, boss_one_in 0 = no boss).
 * TEKKEN3_TEAM_FILL_NATIVE=<id> (benches, F37) makes a human's first filled
 * place that native, never redrawn (tools/test_f37_xiaoyu_random.py). */
enum { TEAMS=TEKKEN3_MODE+89 };
enum { TEAM_STRIDE=13, TEAM_EMPTY=88, RANDOM_FILL_POOL=0x1f7fff };
static unsigned team_one_in=4,team_max=2,team_boss_one_in=12;
static void team_tick(unsigned state) {
    static unsigned char written[2][8];
    static int built;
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
        int human=psx_mod_read_half(TEKKEN3_HUMAN+p*2)!=0;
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
                fprintf(stderr,"TTT1 characters: fighter %u placed by TEKKEN3_TEAM_FILL_NATIVE in P%u's team (member %u)\n",id,p+1,i+1);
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
            int swap,boss=!human && nb && !boss_in && team_boss_one_in && !draw(team_boss_one_in);
            if(human)swap=n && draw(n+stock_left)<n;
            else swap=boss || (n && placed<team_max && !draw(team_one_in));
            if(!swap)continue;
            unsigned k=boss?bosses[draw(nb)]:extras[draw(n)],id=k==NO_GUEST?TEKKEN3_T3_MOKUJIN:entry_id(k);
            members[i]=(unsigned char)(id*4+(members[i]&3));
            psx_mod_write_byte(team+i,members[i]);
            if(boss)boss_in=1;else placed++;
            /* The loading screen has copied the first member already. */
            if(i==0){psx_mod_write_half(TEKKEN3_FIGHTER_IDS+p*2,(uint16_t)id);psx_mod_write_half(TEKKEN3_FIGHTER_COSTUMES+p*2,(uint16_t)(members[i]&3));first_swapped[p]=1;}
            fprintf(stderr,"TTT1 characters: %s joins %s P%u's team (member %u)\n",fighter_name(id),
                    human?"Random fill, ":"the CPU's team, ",p+1,i+1);
        }
        for(unsigned i=chosen;i<size;i++) {
            unsigned id=members[i]>>2;
            if(members[i]==TEAM_EMPTY || id>=TEKKEN3_T3_FIGHTERS)continue;
            if(tekken3_native_moves_assign(p,id,(int)draw(2)))
                fprintf(stderr,"Native moves: P%u's %s fights on TTT1 moves (toss)\n",p+1,fighter_name(id));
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
            unsigned owner=k<0?first:roster[k].arena_owner<TEKKEN3_T3_FIGHTERS?roster[k].arena_owner:TEKKEN3_T3_JIN;
            uint32_t record=psx_mod_read_word(TEKKEN3_FIGHTER_RECORDS+owner*16);
            arena_value=psx_mod_read_byte(record+10);music_value=psx_mod_read_byte(record+11);arena_pending=1;
            /* The fight's stage was decided for the member replaced: again
             * for this one (B122; B118 saw TTT's stage decided, then the
             * game's drawn on the new member's arena). Gon's arena (Roger's,
             * Alex's) given a TTT stage: that stage's. */
            if(first_swapped[chooser])
                tekken3_stage_source_decide(TEKKEN3_MODE_TEAM_BATTLE,(int)chooser,k>=0?roster[k].key:NULL,(int)arena_value);
            if(tekken3_stage_source_load_arena()>=0)arena_value=(unsigned)tekken3_stage_source_load_arena();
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
    if(!ball_one_in || (drawn>>2)>=TEKKEN3_T3_FIGHTERS || draw(ball_one_in))return;
    unsigned pool[ROSTER_MAX+1],n=0;
    for(unsigned k=0;k<ROSTER_MAX;k++)if(entry_playable(k) && entry_id(k)!=mine && !hidden_boss(k))pool[n++]=k;
    if(mine!=TEKKEN3_T3_MOKUJIN && mokujin_unlocked())pool[n++]=NO_GUEST;
    if(!n)return;
    unsigned k=pool[draw(n)],id=k==NO_GUEST?TEKKEN3_T3_MOKUJIN:entry_id(k);
    psx_mod_write_word(slot,id*4+(drawn&3));
    psx_mod_write_half(TEKKEN3_FIGHTER_IDS+player*2,(uint16_t)id);
    portrait_reload(player);
    fprintf(stderr,"TTT1 characters: %s is the CPU's Tekken Ball opponent (%u extras)\n",fighter_name(id),n);
}
static void arena_tick(unsigned state) {
    if(!arena_pending)return;
    if(state==TEKKEN3_SCREEN_FIGHT){arena_pending=0;return;}
    if(!music_only){psx_mod_write_half(TEKKEN3_ARENA,(uint16_t)arena_value);psx_mod_write_byte(TEKKEN3_ARENA_COPY,(uint8_t)arena_value);}
    psx_mod_write_half(MUSIC,(uint16_t)music_value);psx_mod_write_byte(MUSIC_COPY,(uint8_t)music_value);
}
/* SLUS 0x8002D1DC clamps a character ID to the stock range for actor+0x16,
 * the key of the shared move headers and hit rules: "v0 = a0; if a0 >= 24
 * (21 in stock) v0 = 20". Every guest must keep 23 there, the key the guest
 * tables were built and verified with. The function's entry is not reached
 * through this wrapper, but its "return 20" block (0x8002D1F4) is, with the
 * original ID still in v0. */
void __wrap_func_8002D1DC(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled()) {
        if((cpu->pc==0 || cpu->pc==0x8002d1dc) && tekken3_guest_character((uint16_t)cpu->gpr[4])>=0)
            cpu->gpr[4]=GUEST_ID;
        else if(cpu->pc==0x8002d1f4 && tekken3_guest_character((uint16_t)cpu->gpr[2])>=0) {
            cpu->gpr[2]=GUEST_ID;cpu->pc=cpu->gpr[31];return;
        }
    }
    __real_func_8002D1DC(cpu);
}
