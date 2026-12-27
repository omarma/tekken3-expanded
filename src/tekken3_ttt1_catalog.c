/* The TTT1 roster's catalogue: the guests' and the DR characters' entries and
 * engine data, each player's identity (the guest followed, a native on other
 * moves, Devil Jin), costumes, the movesets drawn (Mokujin, Tetsujin, Unknown
 * on L1), guest memory, Panda's and Tiger's faces and Ogre's cutscene. */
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

Tekken3Guest tekken3_roster_guests[2];
/* Two families of extra characters, each with its catalogue in the asset
 * root and its file suffixes: the TTT1 guests (guests.txt,
 * tools/ttt1_stage_roster.py; <Name>-T3-* for the interface, <Name>-TTT1-*
 * for the data) and the Dark Resurrection characters (dr-characters.txt,
 * tools/dr_catalog.py; <Radical>-DR-* for both). A catalogue line: the key,
 * then the TTT1 moveset key, the Tekken 3 fighter whose arena it takes, the
 * grip of its two hands ('-' or absent when unknown), followed by the pose
 * asked for at rest when it is not Jin's fist (O: Unknown's open hand), and, for a DR
 * character, the radical of its files (the key with a capital otherwise:
 * "kunimitsu" -> Kunimitsu). The guests' catalogue is read only when no
 * guest is forced at launch. */
enum { TTT1_FAMILY, DR_FAMILY, FAMILIES };
static const struct { const char *ui,*data,*catalog; } families[FAMILIES]={
    {"-T3","-TTT1","guests.txt"},{"-DR","-DR","dr-characters.txt"}};
enum { CATALOG_MAX=32, NO_MOVESET=32, JUN_MOVESET=28, NO_ARENA=0xff };
typedef struct { char key[32],radical[32]; unsigned moveset,arena; char hands[2],hand_rest; int locked; } CatalogLine;
static CatalogLine catalog[FAMILIES][CATALOG_MAX];
static unsigned catalog_count[FAMILIES];
Tekken3Guest tekken3_roster[ROSTER_MAX];
unsigned tekken3_roster_count,tekken3_roster_dr_count;
static int load_ui(Tekken3Guest *g);
int tekken3_guest_character(unsigned id);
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
    if(!n || n>=sizeof g->key){LOG_ERROR("guest name %s too long",e);return 0;}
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
    g->arena_owner=NO_ARENA;g->ttt_stage=-1;
    if(line){g->moveset=line->moveset;g->arena_owner=line->arena;memcpy(g->hands,line->hands,2);g->hand_rest=line->hand_rest;}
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
        /* Fourth: the grip of its two hands, e.g. FD, then its pose at rest when the
         * catalogue gives one, e.g. --O (see Tekken3Guest). */
        p+=strcspn(p," \t\r\n");p+=strspn(p," \t");
        for(unsigned h=0;h<2;h++)c->hands[h]=(p[h]=='F'||p[h]=='O'||p[h]=='D')?p[h]:0;
        c->hand_rest=(p[0] && p[1] && (p[2]=='F'||p[2]=='O'))?p[2]:0;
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
    if(*count && family==DR_FAMILY)LOG_AS(INFO,"DR characters","%u in %s",*count,path);
    else if(*count)LOG_INFO("%u guests in %s",*count,path);
}
static void read_catalog(void){read_catalog_of(TTT1_FAMILY);}
int tekken3_guest_catalog_mode(void){read_catalog();return catalog_count[TTT1_FAMILY]>0;}
static int roster_index(const char *key) {
    for(unsigned i=0;i<ROSTER_MAX;i++)if(entry_used(i) && !strcmp(tekken3_roster[i].key,key))return (int)i;
    return -1;
}
static unsigned engine_files;    /* guests whose engine data came from their file */
static int engine_load(Tekken3Guest *g);
static void legacy_guest(Tekken3Guest *g);
static void add_guest(const char *key) {
    if(roster_index(key)>=0)return;
    if(tekken3_roster_count>=GUEST_MAX){LOG_WARNING("%s left out, the Tag page holds %u guests",key,(unsigned)GUEST_MAX);return;}
    Tekken3Guest *g=&tekken3_roster[tekken3_roster_count];
    memset(g,0,sizeof *g);
    if(!describe(g,key) || !load_ui(g)){
        LOG_ERROR("%s left out, its interface files failed validation",key);
        free(g->ui);memset(g,0,sizeof *g);return;
    }
    if(!engine_load(g))legacy_guest(g);else engine_files++;
    g->catalog_index=tekken3_roster_count++;
}
/* F36: the costumes guest character `id` has files for, bit c for -arcade-P<c + 1>.3dm (the CPU
 * COSTUME row of GAME OPTION draws among them, tekken3_native_moves.c); 0 for another fighter. */
unsigned tekken3_guest_costume_files(unsigned id) {
    static unsigned char known[GUEST_MAX];
    tekken3_roster_select_guest();
    const char *root=tekken3_ttt1_asset_root();
    if(id<23 || id-23>=tekken3_roster_count || !root)return 0;
    unsigned k=id-23;
    if(!known[k]) {
        known[k]=0x80;
        for(unsigned c=0;c<3;c++) {
            char path[4096];FILE *f;
            if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.3dm",root,tekken3_roster[k].data_prefix,c+1)<(int)sizeof path &&
               (f=fopen(path,"rb"))){fclose(f);known[k]|=(unsigned char)(1u<<c);}
        }
    }
    return known[k]&7u;
}
int tekken3_guest_costumes_any(void) {
    tekken3_roster_select_guest();
    for(unsigned k=0;k<tekken3_roster_count;k++){unsigned m=tekken3_guest_costume_files(23+k);if(m&(m-1))return 1;}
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
    tekken3_roster_select_guest();
    if(type<TEKKEN3_DR_BEAM_FIRST || type-TEKKEN3_DR_BEAM_FIRST>=TEKKEN3_DR_BEAMS)return NULL;
    const Tekken3DrBeam *b=&dr_beam_table[type-TEKKEN3_DR_BEAM_FIRST];
    return b->n?b:NULL;
}
/* "beam <type> <shown> <start> <sound> <n> <n lengths> <n elevations> [<n turns>]" (tools/dr_setup.py
 * engine): the turns from the facing only for a beam that sweeps sideways. */
static void dr_beam_line(const char *name,char *p) {
    char *end;
    unsigned long v[5];
    for(unsigned i=0;i<5;i++){v[i]=strtoul(p,&end,10);if(end==p)return;p=end;}
    unsigned type=(unsigned)v[0],n=(unsigned)v[4];
    if(type<TEKKEN3_DR_BEAM_FIRST || type-TEKKEN3_DR_BEAM_FIRST>=TEKKEN3_DR_BEAMS || !n || n>4096)return;
    Tekken3DrBeam *b=&dr_beam_table[type-TEKKEN3_DR_BEAM_FIRST];
    uint16_t *len=malloc(n*sizeof *len);int16_t *elev=malloc(n*sizeof *elev),*az=NULL;
    if(!len || !elev){free(len);free(elev);return;}
    for(unsigned i=0;i<n;i++){len[i]=(uint16_t)strtoul(p,&end,10);if(end==p)goto bad;p=end;}
    for(unsigned i=0;i<n;i++){elev[i]=(int16_t)strtol(p,&end,10);if(end==p)goto bad;p=end;}
    strtol(p,&end,10);
    if(end!=p) {
        if(!(az=malloc(n*sizeof *az)))goto bad;
        for(unsigned i=0;i<n;i++){az[i]=(int16_t)strtol(p,&end,10);if(end==p)goto bad;p=end;}
    }
    free((void*)b->len);free((void*)b->elev);free((void*)b->az);
    *b=(Tekken3DrBeam){len,elev,n,(int)v[1],(int)v[2],(int)v[3],b->dodge,az};
    return;
bad:
    LOG_AS(WARNING, "DR characters", "%s, beam %u: %u values expected",name,type,n);
    free(len);free(elev);free(az);
}
/* What the game reads of a character beside its files, <data prefix>-engine.txt: a DR character's
 * <Radical>-DR-engine.txt (tools/dr_setup.py engine), a TTT1 guest's <Name>-TTT1-engine.txt
 * (tools/ttt1_stage_roster.py engine_text, from tools/data/ttt1_characters.json). Its loading
 * screen's tint, its Tekken Force bosses, whether it may be the hidden boss of stage 9, the reach
 * of its fists' Supercharge glows ("fist_reach <n>"), the TTT stage it fights on whatever its arena
 * ("ttt_stage <n>"), how far its elbows keep the opponent ("push <radius>"), how large the two
 * bodies are to each other in its fights ("bodies <percent>"), its place in Mokujin's
 * DR draw, its lasers' beams and those the CPU side-steps ("dodge <type>"). Without the file: none
 * of them, and 0 returned. */
static int engine_load(Tekken3Guest *g) {
    const char *root=tekken3_ttt1_asset_root();char path[4096];
    if(!root || snprintf(path,sizeof path,"%s/%s-engine.txt",root,g->data_prefix)>=(int)sizeof path)return 0;
    FILE *f=fopen(path,"rb");if(!f)return 0;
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
        else if(n==10 && !strncmp(word,"fist_reach",10))g->fist_reach=(int)strtol(p,NULL,10);
        else if(n==9 && !strncmp(word,"ttt_stage",9)) {
            char *end;long s=strtol(p,&end,10);
            if(end!=p && s>=0 && s<=14)g->ttt_stage=(int)s;       /* TTT stages 0..14 */
        }
        else if(n==4 && !strncmp(word,"push",4)) {
            long r=strtol(p,NULL,10);
            if(r>0 && r<=480)g->push=(int)r;
        }
        else if(n==6 && !strncmp(word,"bodies",6)) {
            long r=strtol(p,NULL,10);
            if(r>=100 && r<=150)g->bodies=(int)r;
        }
        else if(n==4 && !strncmp(word,"beam",4))dr_beam_line(g->key,p);
        else if(n==5 && !strncmp(word,"dodge",5)) {
            unsigned long t=strtoul(p,NULL,10);
            if(t>=TEKKEN3_DR_BEAM_FIRST && t-TEKKEN3_DR_BEAM_FIRST<TEKKEN3_DR_BEAMS)dr_beam_table[t-TEKKEN3_DR_BEAM_FIRST].dodge=1;
        }
    }
    fclose(f);
    return 1;
}
/* A TTT1 catalogue before import version 34 has no <Name>-TTT1-engine.txt: what the game held
 * of each guest in tables of its own until then (the loading screen's tint, B46; the Tekken
 * Force bosses, F02; the hidden bosses; the fist reach of the Supercharge glows, B66; Unknown's
 * TTT stage), frozen. tools/data/ttt1_characters.json has them since, and the update step
 * guest-engine writes their files: a guest or a value is added there, never here. */
static const struct {
    const char *key;uint32_t tint;const char *force[4];unsigned char hidden_boss,fist_reach;signed char ttt_stage;
} legacy_guests[]={
    {"kazuya",0x9018d8,{"lee","paul","jin","heihachi"},0,0,-1},
    {"kunimitsu",0xe02030,{"lei","michelle","yoshimitsu","heihachi"},0,0,-1},
    {"michelle",0x20a090,{"kunimitsu","ganryu","kazuya","heihachi"},0,0,-1},
    {"baek",0x3050e0,{"armorking","law","hwoarang","heihachi"},0,0,-1},
    {"armorking",0xd09010,{"bryan","ganryu","king","heihachi"},0,0,-1},
    {"bruce",0x30b030,{"kazuya","bryan","lei","heihachi"},0,0,-1},
    {"jack2",0x708830,{"kazuya","pjack","gunjack","heihachi"},0,0,-1},
    {"lee",0xa060e0,{"wang","jin","kazuya","heihachi"},0,0,-1},
    {"ganryu",0xe07010,{"yoshimitsu","julia","michelle","heihachi"},0,0,-1},
    {"pjack",0x3090d0,{"bryan","jack2","gunjack","heihachi"},0,0,-1},
    {"devil",0x8000c0,{"jun","jin","angel","heihachi"},1,0,-1},
    {"angel",0xe0c860,{"jun","kazuya","devil","heihachi"},1,0,-1},
    {"roger",0xa06020,{"kuma","panda","alex","heihachi"},0,58,-1},
    {"alex",0x40a040,{"kuma","panda","roger","heihachi"},0,58,-1},
    {"tetsujin",0xd8a820,{"tetsujin","tetsujin","tetsujin","tetsujin"},0,90,-1},
    {"jun",0x40c080,{"wang","kazuya","devil","heihachi"},0,0,-1},
    {"wang",0xc09030,{"xiaoyu","jun","kazuya","heihachi"},0,0,-1},
    {"unknown",0x5020a0,{"kazuya","jin","jun","heihachi"},1,90,14},
};
static void legacy_guest(Tekken3Guest *g) {
    for(unsigned i=0;i<sizeof legacy_guests/sizeof *legacy_guests;i++) {
        if(strcmp(legacy_guests[i].key,g->key))continue;
        g->tint=legacy_guests[i].tint;
        for(unsigned s=0;s<4;s++)strcpy(g->force[s],legacy_guests[i].force[s]);
        g->hidden_boss=legacy_guests[i].hidden_boss;g->fist_reach=legacy_guests[i].fist_reach;
        g->ttt_stage=legacy_guests[i].ttt_stage;
        return;
    }
}
/* The DR characters, in their catalogue's order: IDs 41, 42... A key must
 * be its own: every table kept by key (records, cinematics, Force routes)
 * would take a guest's or a native's for it. */
static void add_dr_characters(void) {
    read_catalog_of(DR_FAMILY);
    for(unsigned i=0;i<catalog_count[DR_FAMILY];i++) {
        const char *key=catalog[DR_FAMILY][i].key;
        if(roster_index(key)>=0 || tekken3_t3_key_id(key)>=0){LOG_AS(WARNING, "DR characters", "%s left out, a guest or a native has that key",key);continue;}
        if(tekken3_roster_dr_count>=DR_MAX){LOG_AS(WARNING, "DR characters", "%s left out, %u at most",key,(unsigned)DR_MAX);continue;}
        Tekken3Guest *g=&tekken3_roster[GUEST_MAX+tekken3_roster_dr_count];
        memset(g,0,sizeof *g);
        if(!describe_in(g,key,DR_FAMILY) || !load_ui(g)){
            LOG_AS(ERROR, "DR characters", "%s left out, its interface files failed validation",key);
            free(g->ui);memset(g,0,sizeof *g);continue;
        }
        g->locked=catalog[DR_FAMILY][i].locked;
        if(g->locked)ui_darken(g);else engine_load(g);
        g->catalog_index=GUEST_MAX+tekken3_roster_dr_count++;
    }
}
/* The roster: the catalogue, else the guests forced at launch (TEKKEN3_GUEST,
 * TEKKEN3_GUEST_P2), else Jun. Player 1 starts as TEKKEN3_GUEST or the first
 * guest, player 2 as TEKKEN3_GUEST_P2 or player 1's guest; both then follow
 * the guest cell under their cursor. */
static int set_identity(unsigned player,unsigned index) {
    if(index>=ROSTER_MAX || !entry_used(index))return 0;
    unsigned generation=tekken3_roster_guests[player].generation,moves_generation=tekken3_roster_guests[player].moves_generation;
    tekken3_roster_guests[player]=tekken3_roster[index];
    tekken3_roster_guests[player].generation=generation+1;
    tekken3_roster_guests[player].moves_generation=moves_generation+1;
    return 1;
}
void tekken3_roster_select_guest(void) {
    static int done;
    if(done)return;done=1;
    const char *e=getenv("TEKKEN3_GUEST"),*e2=getenv("TEKKEN3_GUEST_P2");
    if(tekken3_guest_catalog_mode())for(unsigned i=0;i<catalog_count[TTT1_FAMILY];i++)add_guest(catalog[TTT1_FAMILY][i].key);
    if(e && *e)add_guest(e);
    if(e2 && *e2)add_guest(e2);
    if(!tekken3_roster_count)add_guest("jun");
    if(tekken3_roster_count)LOG_INFO("engine data of %u guest(s) from their files, %u from the built-in table%s",
                            engine_files,tekken3_roster_count-engine_files,engine_files<tekken3_roster_count?" (a catalogue before import version 34)":"");
    /* The DR characters need the TTT1 guests (their movesets and models
     * start from TTT1's). */
    if(tekken3_roster_count)add_dr_characters();
    int first=e && *e?roster_index(e):0,second=e2 && *e2?roster_index(e2):-1;
    set_identity(0,first<0?0u:(unsigned)first);
    set_identity(1,second<0?tekken3_roster_guests[0].catalog_index:(unsigned)second);
}
/* A native fighter on its TTT1 moveset (chosen at the selector, tekken3_native_moves.c):
 * its moves, tables, idle stance and move sounds are <Name>-TTT1-*, read
 * through the same identity as a guest's; the model and the cries stay the
 * native's. `native_id` is the character it holds for, NO_NATIVE when off.
 * The two identities of a player move their generations together, so a
 * change either way reloads everything that depends on them. */
enum { NO_NATIVE=0xffff };
static Tekken3Guest natives[2];
unsigned tekken3_roster_native_id[2]={NO_NATIVE,NO_NATIVE};
/* B163: a native on its TTT1 or DR moves whose actor Ogre's cutscene gives to
 * the stage 9 boss lends its identity until phase 20's reload (below). */
static Tekken3Guest lifted_native[2];
static unsigned lifted_native_id[2]={NO_NATIVE,NO_NATIVE};
/* Devil Jin on his TTT1 moves (tekken3_devil_jin_moves, tekken3_ttt1_mod.c):
 * his moves, tables, idle stance and move sounds are DevilJin-TTT1-*, read
 * through the same identity as a guest's. His model, name plate and cries
 * are the easter egg's and Jin's, found elsewhere. */
#define DEVIL_MOVES_FILES "DevilJin-TTT1"
enum { DEVIL_MOVESET=9 };                  /* TTT1 Jin's: the rules his moves test */
static Tekken3Guest devil_moves[2];
static int devil_moves_on[2];
/* A player's three identities (guest, native on TTT1 moves, Devil Jin) move
 * their generations together: a change of any reloads what depends on them. */
static void bump(unsigned player) {
    Tekken3Guest *all[3]={&tekken3_roster_guests[player],&natives[player],&devil_moves[player]};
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
    tekken3_roster_select_guest();
    lifted_native_id[player]=NO_NATIVE;           /* a choice made again: nothing to give back */
    if(!key) {
        if(tekken3_roster_native_id[player]==NO_NATIVE)return 1;
        tekken3_roster_native_id[player]=NO_NATIVE;bump(player);
        LOG_INFO("P%u back to the native moveset",player+1);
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
    if(tekken3_roster_native_id[player]==id && !strcmp(natives[player].key,key) && !strcmp(natives[player].data_prefix,g.data_prefix))return 1;
    g.moveset=moveset;g.generation=natives[player].generation;g.moves_generation=natives[player].moves_generation;
    natives[player]=g;tekken3_roster_native_id[player]=id;bump(player);
    LOG_INFO("P%u %s on the %s moveset (%s, moveset %u)",player+1,g.name,
            source && *source?source:"ttt1",g.data_prefix,moveset);
    return 1;
}
unsigned tekken3_native_moves_id(unsigned player) {
    return player<2?tekken3_roster_native_id[player]:NO_NATIVE;
}
/* The native on its other moves is drawn with that moveset's own model. */
int tekken3_native_body(unsigned player){return player<2 && tekken3_roster_native_id[player]!=NO_NATIVE && natives[player].body;}
static const Tekken3Guest *guest(unsigned player) {
    tekken3_roster_select_guest();
    if(player>1)player=0;
    int on=tekken3_devil_jin_moves(player)!=0;
    if(on!=devil_moves_on[player]) {
        Tekken3Guest *d=&devil_moves[player];
        if(on) {
            memset(d,0,sizeof *d);
            strcpy(d->key,"deviljin");strcpy(d->prefix,"Jin-T3");strcpy(d->data_prefix,DEVIL_MOVES_FILES);
            strcpy(d->label,"DEVIL JIN");strcpy(d->name,"Devil Jin");
            d->moveset=DEVIL_MOVESET;
        }
        devil_moves_on[player]=on;bump(player);
    }
    if(on)return &devil_moves[player];
    return tekken3_roster_native_id[player]!=NO_NATIVE?&natives[player]:&tekken3_roster_guests[player];
}
const char *tekken3_guest_data_prefix_for(unsigned player) {
    return guest(player)->data_prefix;
}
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
    if(player>1 || guest(player)!=&tekken3_roster_guests[player] || !tekken3_roster_guests[player].key[0])return 0;
    *id=23+tekken3_roster_guests[player].catalog_index;
    return tekken3_guest_costume_files(*id);
}
void tekken3_roster_follow_costume(unsigned player,unsigned costume) {
    if(costume>2)costume=0;
    if(costume==costumes[player])return;
    costumes[player]=costume;
    LOG_INFO("P%u costume %u",player+1,costume+1);
}
unsigned tekken3_guest_moveset(unsigned player) {
    (void)guest(player);               /* Devil Jin's moves followed, as each of the roster's questions does */
    return tekken3_player(player)->kept_key;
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
unsigned tekken3_roster_draw(unsigned count) {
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
    TEKKEN3_KEEP_HERE("roster.mokujin_draw.actor",actor);
    TEKKEN3_KEEP_HERE("roster.mokujin_draw.caller",caller);
    if(cpu->pc==0 || cpu->pc==0x8004f2dc){actor=cpu->gpr[4];caller=cpu->gpr[31];}
    __real_func_8004F2DC(cpu);
    if(actor && cpu->pc==caller) {
        const char *forced=getenv("TEKKEN3_MOKUJIN_MOVESET");
        tekken3_native_moves_mokujin_drawn(actor,forced && *forced?atoi(forced):-1);   /* his TTT1 draw (F43) */
        actor=0;
    }
}
/* Round start. A guest that switches on L1 (Unknown) takes her own moveset
 * back, as TTT1 does at each round, not the one she ended the round on. */
int tekken3_guest_draw_moveset(unsigned player) {
    if(player>1 || tekken3_guest_character(tekken3_actor_half(player,TEKKEN3_ACTOR_ID))<0)return 0;
    tekken3_roster_select_guest();
    Tekken3Guest *g=&tekken3_roster_guests[player];
    if(!g->donor_count)return 0;
    if(g->on_button){unsigned before=g->donor;tekken3_roster_reset_button_donor(player);return g->donor!=before;}
    unsigned pick=tekken3_roster_draw(g->donor_count),forced=forced_donor(g);
    if(forced)pick=forced-1;
    g->donor=pick+1;g->moves_generation++;
    const char *at=strchr(g->donor_prefix[pick],'@');
    LOG_INFO("P%u %s draws %.*s at round start (moveset %u)",player+1,g->name,
            (int)(strlen(at+1)-5),at+1,g->donor_moveset[pick]);
    return 1;
}
/* Unknown (TTT1: a cancel rule on the Tag button from her neutral moves,
 * 0x800B, bits 7..12 = 35, drawn by 0x80101198): L1 in the fight takes
 * another of her movesets at random, never the one she has. She starts each
 * fight with her own (Jun's, the TTT1 key 28). */
int tekken3_guest_switches_on_button(unsigned player) {
    if(player>1)return 0;
    const Tekken3Player *pl=tekken3_player_read(player,TEKKEN3_READ_ACTOR);
    if(!tekken3_player_from_catalogue(pl))return 0;
    (void)guest(player);               /* Devil Jin's moves followed, as each of the roster's questions does */
    return pl->kept_switches;
}
int tekken3_guest_switch_moveset(unsigned player) {
    if(!tekken3_guest_switches_on_button(player))return 0;
    Tekken3Guest *g=&tekken3_roster_guests[player];
    unsigned current=tekken3_guest_moveset(player),others=0;
    for(unsigned k=0;k<g->donor_count;k++)if(g->donor_moveset[k]!=current)others++;
    if(!others)return 0;
    unsigned n=tekken3_roster_draw(others),pick=0;
    for(unsigned k=0;k<g->donor_count;k++)if(g->donor_moveset[k]!=current && !n--){pick=k;break;}
    g->previous_donor=g->donor;g->donor=pick+1;g->moves_generation++;
    const char *at=strchr(g->donor_prefix[pick],'@');
    LOG_INFO("P%u %s switches to %.*s (moveset %u)",player+1,g->name,
            (int)(strlen(at+1)-5),at+1,g->donor_moveset[pick]);
    return 1;
}
/* The drawn moveset did not load: the one before it again. */
int tekken3_guest_switch_undo(unsigned player) {
    if(!tekken3_guest_switches_on_button(player))return 0;
    Tekken3Guest *g=&tekken3_roster_guests[player];
    g->donor=g->previous_donor;g->moves_generation++;
    return 1;
}
/* A new fight, and each round, starts on the guest's own moveset, or on the
 * one TEKKEN3_TETSUJIN_MOVESET forces (tools/ttt1/combos.py probes Unknown's). */
void tekken3_roster_reset_button_donor(unsigned player) {
    Tekken3Guest *g=&tekken3_roster_guests[player];
    unsigned start=forced_donor(g);
    if(!g->on_button || g->donor==start)return;
    g->donor=start;g->moves_generation++;
    if(start)LOG_INFO("P%u %s starts on %s",player+1,g->name,g->donor_prefix[start-1]);
    else LOG_INFO("P%u %s back to her own moveset",player+1,g->name);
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
        LOG_ERROR("guest pool allocation failed");return 0;
    }
    if(!alignment)alignment=1;
    uint32_t start=(pool_used[slot]+alignment-1)&~(alignment-1);
    if(start>POOL_SIZE || size>POOL_SIZE-start){
        LOG_ERROR("P%u guest pool full (%u + %u of %u bytes)",slot+1,start,size,(unsigned)POOL_SIZE);
        return 0;
    }
    pool_used[slot]=start+size;
    for(uint32_t i=0;i<size;i+=4)psx_mod_write_word(*area+start+i,0);
    return *area+start;
}
void tekken3_guest_pool_reset(unsigned slot){if(slot<2)pool_used[slot]=0;}
void tekken3_guest_pool_flip(unsigned slot){if(slot<2){pool_side[slot]^=1;pool_used[slot]=0;}}
/* Roster entry k for a character ID (a guest's or a DR character's), else -1. */
int tekken3_guest_character(unsigned id) {
    if(id>=GUEST_ID && id<GUEST_ID+tekken3_roster_count)return (int)(id-GUEST_ID);
    if(id>=DR_ID && id<DR_ID+tekken3_roster_dr_count)return (int)(GUEST_MAX+id-DR_ID);
    return -1;
}
/* DR character j (catalogue order) for a character ID, else -1: for what
 * tells the two families apart (the selector's pages, the CPU's draws). */
int tekken3_dr_character(unsigned id) {
    return id>=DR_ID && id<DR_ID+tekken3_roster_dr_count?(int)(id-DR_ID):-1;
}
/* The Tekken Force bosses of playable character j (the guests, then the DR characters, roster
 * order), its engine data's: its key and four boss keys; 0 past the last one. A character without
 * them: its key, no bosses (NULL). */
int tekken3_guest_force_route(unsigned j,const char **key,const char *boss[4]) {
    tekken3_roster_select_guest();
    for(unsigned k=0;k<ROSTER_MAX;k++) {
        const Tekken3Guest *g=&tekken3_roster[k];
        if(!entry_playable(k) || j--)continue;
        *key=g->key;
        for(unsigned s=0;s<4;s++)boss[s]=g->force[s][0]?g->force[s]:NULL;
        return 1;
    }
    return 0;
}
/* The offset of the Supercharge glows on character id's hand bone, its engine data's (TTT1's
 * table 0x80023084 by body code): 80 when none is given. */
int tekken3_guest_fist_reach(unsigned id) {
    int k=tekken3_guest_character(id);
    return k<0 || !tekken3_roster[k].fist_reach?80:tekken3_roster[k].fist_reach;
}
/* Grip of a guest's hand (0 first, 1 second: rows 13 and 17 of its model): 'F' fist,
 * 'O' open, 'D' follows the attacks, 0 when the engine's own applies. */
char tekken3_guest_hand(unsigned id,unsigned hand) {
    int k=tekken3_guest_character(id);
    return k<0||hand>1?0:tekken3_roster[k].hands[hand];
}
/* The hand pose a guest's model asks for at rest (B223): 'O' open, 'F' fist, 0 when the
 * catalogue does not say (Jin's model's, a fist, as TTT1 gives every guest but Unknown and
 * Ganryu: its table by model, 0x80194458). */
char tekken3_guest_hand_rest(unsigned id) {
    int k=tekken3_guest_character(id);
    return k<0?0:tekken3_roster[k].hand_rest;
}
/* Character ID of a guest key, else -1. The roster is built first (B152):
 * the first tick's follow_models() no longer asks for a guest's generation
 * since natives are on their TTT1 models by default (F32 E6), and the Embu
 * casting, read on that tick, found no guest. */
int tekken3_guest_id(const char *key) {
    tekken3_roster_select_guest();
    int k=key?roster_index(key):-1;
    return k<0 || tekken3_roster[k].locked?-1:(int)entry_id((unsigned)k);
}
/* The guest's own sound pack (<root>/<data prefix>-sfx.jus) for a character
 * ID, whose name the cabinet selector says when it is picked
 * (src/tekken3_select_name.c); 0 for a native. */
int tekken3_guest_sfx_pack_path(unsigned id,char *out,size_t size) {
    tekken3_roster_select_guest();
    int k=tekken3_guest_character(id);
    const char *root=tekken3_ttt1_asset_root();
    return k>=0 && root && snprintf(out,size,"%s/%s-sfx.jus",root,tekken3_roster[k].data_prefix)<(int)size;
}
/* Guest key (tools/data/ttt1_characters.json) for a character ID, else NULL. */
const char *tekken3_guest_key(unsigned id) {
    int k=tekken3_guest_character(id);
    return k<0?NULL:tekken3_roster[k].key;
}
/* Imported guests carry no frozen digest: every loader keeps its structural
 * checks and skips only the identity comparison. */
int tekken3_guest_digests_frozen(void){return 0;}
extern void __real_func_8002D1DC(CPUState*);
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
        LOG_WARNING("%s, %s is not %u x %u halfwords, not used",g->name,path,w,h);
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
    FILE *f=fopen(path,"rb");if(!f){LOG_WARNING("%s, missing %s",g->name,path);return 0;}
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
    FILE *f=fopen(path,"rb");if(!f){LOG_WARNING("%s, missing %s",g->name,path);free(g->ui);g->ui=NULL;return 0;}
    /* 16 rows of 4bpp, so the width is size / 32. */
    long size=(fseek(f,0,SEEK_END)==0)?ftell(f):-1;rewind(f);
    if(size<=0 || size%32 || size/32<1 || size/32>NAME_MAX_HALFWORDS){
        LOG_INFO("%s, name bitmap of %ld bytes, at most %u halfwords wide",g->name,size,(unsigned)NAME_MAX_HALFWORDS);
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
Tekken3Guest tekken3_roster_alt_faces[ALT_FACES];
void tekken3_roster_alt_faces_load(void) {
    static int loaded;
    if(loaded)return;loaded=1;
    static const char *const prefix[ALT_FACES]={"Panda-T3","Tiger-T3"};
    for(unsigned i=0;i<ALT_FACES;i++) {
        Tekken3Guest *g=&tekken3_roster_alt_faces[i];
        strcpy(g->prefix,prefix[i]);strcpy(g->name,i?"Tiger":"Panda");
        if(!load_ui_pack(g))LOG_WARNING("no %s portrait, %s keeps that of %s",g->name,g->name,i?"Eddy":"Kuma");
    }
}
/* A player's identity follows the guest character they point at: the cell
 * under the cursor, then the confirmed choice, then the actor. */
/* B215: and it is left when they point at a native (IDs 0..21), so that no question about that
 * native is answered with the guest pointed at before: Paul on his Tekken 3 moves charged in a DR
 * moveset's red once the cursor had rested on a DR character. Not on the stock selector without a
 * catalogue, where the guest stands in Jin's cell. */
static void leave(unsigned player) {
    Tekken3Guest *g=&tekken3_roster_guests[player];
    if(!g->key[0] || !tekken3_guest_catalog_mode())return;
    unsigned generation=g->generation,moves_generation=g->moves_generation;
    LOG_INFO("P%u no longer %s",player+1,g->name);
    memset(g,0,sizeof *g);
    g->generation=generation+1;g->moves_generation=moves_generation+1;
}
void tekken3_roster_follow(unsigned player,unsigned id) {
    int k=tekken3_guest_character(id);
    if(k<0){if(id<GUEST_ID-1)leave(player);return;}     /* 22: nobody there */
    if(tekken3_roster_guests[player].key[0] && (unsigned)k==tekken3_roster_guests[player].catalog_index)return;
    set_identity(player,(unsigned)k);
    LOG_INFO("P%u guest is now %s (%d/%u)",player+1,tekken3_roster_guests[player].name,k+1,tekken3_roster_count+tekken3_roster_dr_count);
}
/* The attract-mode Embu casts guests without a selector. */
void tekken3_guest_follow(unsigned player,unsigned id,unsigned costume) {
    if(player>1)return;
    tekken3_roster_follow(player,id);tekken3_roster_follow_costume(player,costume);
}
unsigned tekken3_roster_switch_request[2];
int tekken3_guest_switch_request(unsigned player) {
    if(player<2 && (replay_playing() || round_decided()))tekken3_roster_switch_request[player]=0;
    if(player>1 || !tekken3_roster_switch_request[player])return 0;
    tekken3_roster_switch_request[player]--;
    return 1;
}
void tekken3_guest_switch_done(unsigned player){if(player<2)tekken3_roster_switch_request[player]=0;}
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
/* No pad drives her (tekken3_context.h): the CPU, the attract's demo, Practice's
 * dummy unless pad 2 drives it. */
static int cpu_player(unsigned p){return tekken3_side_padless(tekken3_side(p));}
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
void tekken3_roster_cpu_switch_tick(void) {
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
        if(tekken3_roster_switch_request[p] || replay_playing() || round_decided() || fight_frame>=pressure_until[p] ||
           fight_frame-last_switch[p]<cpu_min_gap)continue;
        if(!tekken3_ttt1_switch_ready(p) || tekken3_roster_draw(cpu_hazard))continue;
        tekken3_roster_switch_request[p]=CPU_WINDOW;last_switch[p]=fight_frame;pressure_until[p]=0;
        LOG_INFO("P%u %s (CPU) switches under pressure",p+1,guest(p)->name);
    }
}
int tekken3_roster_lift_player=-1;            /* Ogre's cutscene lifts a guest on this side (below) */
const char *tekken3_roster_fighter_name(unsigned id) {
#define SHOWN_F(id, NAME, key, files, shown) shown,
#define SHOWN_N(id, NAME, key, shown) shown,
    static const char *stock[TEKKEN3_T3_FIGHTERS]={ TEKKEN3_T3_ROSTER(SHOWN_F, SHOWN_N) };
    int k=tekken3_guest_character(id);
    return k>=0?tekken3_roster[k].name:id<TEKKEN3_T3_FIGHTERS?stock[id]:"?";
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
           tekken3_phase()==TEKKEN3_FIGHT_PHASE_OGRE_SCENE && tekken3_roster_initialized && tekken3_ttt1_roster_enabled();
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
        if(tekken3_roster_native_id[player]!=NO_NATIVE) {
            lifted_native[player]=natives[player];lifted_native_id[player]=tekken3_roster_native_id[player];
            tekken3_roster_native_id[player]=NO_NATIVE;bump(player);
            LOG_INFO("Ogre's cutscene, P%u leaves %s until the reload",player+1,natives[player].data_prefix);
        }
        if(k<0)LOG_INFO("Ogre's cutscene lifts %s (P%u)",tekken3_roster_fighter_name(psx_mod_read_half(actor+TEKKEN3_ACTOR_ID)),player+1);
        else {
            psx_mod_write_half(actor+0x14,(uint16_t)(id*4+costume));
            psx_mod_write_half(actor+0x18,(uint16_t)id);
            psx_mod_write_half(actor+0x1c,GUEST_MODEL);
            if(!player)cpu->gpr[5]=cpu->gpr[6]=GUEST_MODEL;   /* player 1's model, wanted on both lines */
            tekken3_roster_follow(player,id);tekken3_roster_follow_costume(player,costume);
            tekken3_roster_lift_player=(int)player;
            LOG_INFO("Ogre's cutscene lifts %s, the stage 9 boss (P%u)",tekken3_roster[k].name,player+1);
        }
    }
    __real_func_8006C618(cpu);
}
extern void __real_func_8006C63C(CPUState *cpu);
void __wrap_func_8006C63C(CPUState *cpu) {
    uint32_t back=cpu->gpr[31];
    int graft=(cpu->pc==0 || cpu->pc==0x8006c63c) && back==LIFT_LOADED && tekken3_roster_lift_player>=0 && lift_site(back,LIFT_LOADED_CALL);
    __real_func_8006C63C(cpu);
    if(graft && cpu->pc==back)tekken3_ttt1_guest_now((unsigned)tekken3_roster_lift_player);
}
/* Phase 20's reload (src/tekken3_embu_scenes.c): the player's own fighter. */
void tekken3_ogre_lift_reload(unsigned p1,unsigned c1,unsigned p2,unsigned c2) {
    /* B163: the native's moves back before the reload loads them (the choice
     * stays made: tekken3_native_moves_reload does not make it again). */
    for(unsigned p=0;p<2;p++)
        if(lifted_native_id[p]!=NO_NATIVE && lifted_native_id[p]==(p?p2:p1)) {
            natives[p]=lifted_native[p];tekken3_roster_native_id[p]=lifted_native_id[p];bump(p);
            LOG_INFO("Ogre's cutscene over, P%u back on %s",p+1,natives[p].data_prefix);
        }
    lifted_native_id[0]=lifted_native_id[1]=NO_NATIVE;
    if(tekken3_roster_lift_player<0)return;
    unsigned id=tekken3_roster_lift_player?p2:p1;
    tekken3_roster_follow((unsigned)tekken3_roster_lift_player,id);tekken3_roster_follow_costume((unsigned)tekken3_roster_lift_player,(tekken3_roster_lift_player?c2:c1)&3);
    LOG_INFO("Ogre's cutscene over, P%d back to %s",tekken3_roster_lift_player+1,tekken3_roster_fighter_name(id));
    tekken3_roster_lift_player=-1;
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
/* What tekken3_player.c reads of a player here (tekken3_player.h): its three
 * records (the guest, a native's other moves, Devil Jin's moves) and which
 * one the roster answers for, and the catalogue's files of the place's
 * fighter `id`. Read only: no record is chosen nor moved here. */
void tekken3_roster_player_inputs(unsigned player,unsigned id,Tekken3RosterInputs *in) {
    memset(in,0,sizeof *in);
    in->native_id=NO_NATIVE;in->guest_index=-1;
    in->guest_files=in->native_files=in->guest_moves=in->native_moves=in->devil_moves=in->id_files="";
    if(player>1)return;
    const Tekken3Guest *g=&tekken3_roster_guests[player],*n=&natives[player],*d=&devil_moves[player];
    in->roster=tekken3_ttt1_roster_enabled()!=0;
    in->identity=devil_moves_on[player]?2:tekken3_roster_native_id[player]!=NO_NATIVE?1:0;
    in->native_id=(uint16_t)tekken3_roster_native_id[player];
    in->native_body=tekken3_roster_native_id[player]!=NO_NATIVE && n->body;
    in->on_button=g->on_button!=0;
    in->donor_count=(uint8_t)g->donor_count;
    in->native_switches=n->on_button && n->donor_count>1;
    in->guest_index=g->key[0]?(int16_t)g->catalog_index:-1;
    in->guest_key=g->donor?g->donor_moveset[g->donor-1]:g->moveset;
    in->native_key=n->donor?n->donor_moveset[n->donor-1]:n->moveset;
    /* Devil Jin's record is filled when a question first finds his moves on (guest()): its
     * moves' key and files are these, whenever it is read. */
    in->devil_key=DEVIL_MOVESET;
    in->guest_files=g->data_prefix;in->native_files=n->data_prefix;
    in->guest_moves=g->donor?g->donor_prefix[g->donor-1]:g->data_prefix;
    in->native_moves=n->donor?n->donor_prefix[n->donor-1]:n->data_prefix;
    in->devil_moves=DEVIL_MOVES_FILES;
    int k=tekken3_guest_character(id);
    if(k>=0 && entry_used((unsigned)k))in->id_files=tekken3_roster[k].data_prefix;
    const Tekken3Guest *on=in->identity==2?d:in->identity==1?n:g;
    in->generation=on->generation;in->moves_generation=on->moves_generation;
}
/* A player's identity is a copy of its catalogue entry, and the interface pack it points at stays the
 * catalogue's: after a load the pointers are this launch's, found by the entry's key. An identity with none
 * (a native's moves) keeps none. */
static void interface_back(Tekken3Guest *g) {
    if(!g->ui)return;
    int k=roster_index(g->key);
    if(k<0)LOG_WARNING("%s of the loaded state is no longer in the catalogue, the first guest's portraits",g->key);
    const Tekken3Guest *own=&tekken3_roster[k<0?0:k];
    g->ui=own->ui;g->hd_tile=own->hd_tile;g->hd_portrait=own->hd_portrait;g->ui_size=own->ui_size;
    memcpy(g->ui_offsets,own->ui_offsets,sizeof g->ui_offsets);memcpy(g->ui_lengths,own->ui_lengths,sizeof g->ui_lengths);
}
static void after_state_load(Tekken3StateLoad load) {
    if(load==TEKKEN3_STATE_NO_VARIABLES)return;
    for(unsigned p=0;p<2;p++) {
        interface_back(&tekken3_roster_guests[p]);interface_back(&natives[p]);
        interface_back(&lifted_native[p]);interface_back(&devil_moves[p]);
    }
}
/* What this module keeps in save states (tekken3_state.h): who each player is. Not the catalogue read from the files, nor the settings. */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(roster,tekken3_roster_guests); TEKKEN3_KEEP(roster,natives);
    TEKKEN3_KEEP(roster,tekken3_roster_native_id); TEKKEN3_KEEP(roster,lifted_native);
    TEKKEN3_KEEP(roster,lifted_native_id); TEKKEN3_KEEP(roster,devil_moves);
    TEKKEN3_KEEP(roster,devil_moves_on); TEKKEN3_KEEP(roster,costumes); TEKKEN3_KEEP(roster,draw_state);
    TEKKEN3_KEEP(roster,pool_used); TEKKEN3_KEEP(roster,pool_side);
    TEKKEN3_KEEP(roster,tekken3_roster_switch_request); TEKKEN3_KEEP(roster,fight_frame);
    TEKKEN3_KEEP(roster,pressure_until); TEKKEN3_KEEP(roster,last_switch); TEKKEN3_KEEP(roster,last_life);
    TEKKEN3_KEEP(roster,regen_track); TEKKEN3_KEEP(roster,regen_last); TEKKEN3_KEEP(roster,regen_ceiling);
    TEKKEN3_KEEP(roster,regen_fraction); TEKKEN3_KEEP(roster,tekken3_roster_lift_player);
    TEKKEN3_KEEP_BLOCK(roster,pool[0][0]); TEKKEN3_KEEP_BLOCK(roster,pool[0][1]);
    TEKKEN3_KEEP_BLOCK(roster,pool[1][0]); TEKKEN3_KEEP_BLOCK(roster,pool[1][1]);
    tekken3_state_after(after_state_load);
}
