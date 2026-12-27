/* The attract-mode Embu (state 6) with guests and natives on their TTT1 models: the
 * casting of the Embu TTT feature, the graft on the models the Embu loads, and its undoing. */
#include "tekken3_game.h"
#include "tekken3_t3_roster.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_ttt1_mod_internal.h"
#include "tekken3_cine.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_ttt1_assets.h"
#include "tekken3_state.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "TTT1 Embu"
#include "tekken3_log.h"
#include "mod_plugins.h"

/* Attract-mode Embu (state 6) with guests. The launcher's Embu TTT feature
 * (one choice per native of the Embu) or TEKKEN3_EMBU_CAST, which wins, lists
 * native=guest pairs by key, e.g. "hwoarang=baek,jin=kazuya". The Embu keeps
 * its 13 models loaded and activates one per side with 0x80035B28
 * (0x800ADEC8 + 4 * side, relocated in place). The guest's rows are grafted
 * on whichever native model is active, as a fight grafts them on Jin's, and
 * the stock header goes back before the next activation. The Embu's own
 * clips drive the skeleton: no TTT1 motion. */
#define KEY_F(id, NAME, key, files, shown) key,
#define KEY_N(id, NAME, key, shown) key,
static const char *const t3_keys[20]={ TEKKEN3_T3_ROSTER_0_16(KEY_F, KEY_N) TEKKEN3_T3_ROSTER_17_19(KEY_F, KEY_N) };
/* A Tekken 3 native's id by its key (King 3), -1 for anything else. */
int tekken3_t3_key_id(const char *key) {
    for(unsigned i=0;key && i<20;i++)if(!strcmp(key,t3_keys[i]))return (int)i;
    return -1;
}
static int embu_cast[20],embu_parsed;
static char embu_option_cast[512];
/* Activation of the Embu TTT feature: its options become the casting. */
void tekken3_ttt1_activate_embu(void) {
    static const char *const natives[]={"hwoarang","paul","law","nina","xiaoyu","yoshimitsu","lei","jin","eddy","king"};
    size_t n=0;
    embu_option_cast[0]=0;
    for(unsigned i=0;i<sizeof natives/sizeof *natives;i++) {
        char guest[32];
        if(!psx_mod_option_value("tekken3.character.ttt1","ttt1-embu",natives[i],guest,sizeof guest) ||
           !strcmp(guest,"none"))continue;
        int w=snprintf(embu_option_cast+n,sizeof embu_option_cast-n,"%s%s=%s",n?",":"",natives[i],guest);
        if(w<0 || (size_t)w>=sizeof embu_option_cast-n)break;
        n+=(size_t)w;
    }
    embu_parsed=0;
}
/* embu_activated: the Embu itself activated a model on that side since state
 * 6 began. On entering state 6 after a fight (the attract demo fight, Eddy
 * against Lei), the actors still carry the fight's IDs and 0x800ADEC8 still
 * points at the fight's models, in memory the Embu is loading over: a graft
 * there, and the header put back later, wrote over the freshly loaded Embu
 * data (stage textures garbled, sometimes a crash). */
uint32_t tekken3_ttt1_embu_base[2];
static uint32_t embu_header[2][384],embu_seen[2],embu_activated[2];
int tekken3_ttt1_embu_part[2];
/* F32 E5: the side's native on its own TTT1 model (embu_want: its entry in native_models[], -1
 * for a guest or none; embu_variant its model), whatever the Embu (the game's v0, v1, v2, or a
 * native the guests' turn has no guest for). embu_is_native: the graft in place is that. */
int tekken3_ttt1_embu_want[2]={-1,-1};
static int embu_is_native[2];
unsigned tekken3_ttt1_embu_variant[2];
/* B158: the costume the Embu really draws for an actor. The Embu asks for a
 * model number (0x800361EC) and the actor's costume (+0x14) is the first
 * model_map entry with it, but its arg -> loaded model table holds models 0
 * to 44 only: Jack-2 (Gun Jack's costume 2, model 51 in a fight) is stored
 * by the third Embu (variant 2) under model 34, Gun Jack's costume 0 in a
 * fight. +0x14 then says Gun Jack costume 0 and E5 grafted his LP model on
 * the Jack-2 the Embu shows. */
static unsigned embu_costume(uint32_t actor) {
    unsigned raw=psx_mod_read_half(actor+0x14);
    if(raw==16*4 && psx_mod_read_byte(TEKKEN3_EMBU_VARIANT)==2 && psx_mod_read_half(actor+0x1c)==34)return 16*4+2;
    return raw;
}
int tekken3_ttt1_embu_native_drawn(unsigned player) {
    return player<2 && tekken3_ttt1_embu_base[player] && embu_is_native[player] &&
           tekken3_ttt1_embu_base[player]==psx_mod_read_word(TEKKEN3_EMBU_MODELS+player*4);
}
static void embu_parse(void) {
    if(embu_parsed)return;
    embu_parsed=1;
    for(unsigned i=0;i<20;i++)embu_cast[i]=-1;
    const char *e=getenv("TEKKEN3_EMBU_CAST");
    if(!e || !*e)e=embu_option_cast;
    char list[512];
    if(!e || snprintf(list,sizeof list,"%s",e)>=(int)sizeof list)return;
    for(char *pair=strtok(list,",");pair;pair=strtok(NULL,",")) {
        char *guest=strchr(pair,'=');
        if(!guest)continue;
        *guest++=0;
        int id=tekken3_guest_id(guest);
        for(unsigned i=0;i<20;i++)if(!strcmp(pair,t3_keys[i])) {
            embu_cast[i]=id;
            LOG_INFO("%s plays %s%s",guest,pair,id<0?" (unknown guest, ignored)":"");
        }
    }
}
static void embu_restore(unsigned player) {
    if(!tekken3_ttt1_embu_base[player])return;
    for(unsigned i=0;i<384;i++)psx_mod_write_word(tekken3_ttt1_embu_base[player]+i*4,embu_header[player][i]);
    LOG_INFO("P%u stock header back at %08X",player+1,tekken3_ttt1_embu_base[player]);
    tekken3_ttt1_embu_base[player]=0;embu_is_native[player]=0;
}
/* The native whose part the guest on that side plays, -1 without one. Not
 * the actor's ID: a new part sets it a frame before its model goes active,
 * while the previous guest is still grafted. */
int tekken3_ttt1_embu_native(unsigned player) {
    return player<2 && tekken3_screen()==TEKKEN3_SCREEN_EMBU && tekken3_ttt1_embu_base[player] && !embu_is_native[player] &&
           tekken3_ttt1_embu_base[player]==psx_mod_read_word(TEKKEN3_EMBU_MODELS+player*4)?tekken3_ttt1_embu_part[player]:-1;
}
extern void __real_func_80035B28(CPUState *cpu);
void __wrap_func_80035B28(CPUState *cpu) {
    unsigned side=2;
    if((cpu->pc==0 || cpu->pc==0x80035b28) && tekken3_screen()==TEKKEN3_SCREEN_EMBU) {
        side=psx_mod_read_byte(cpu->gpr[4]+0x1e);
        if(side<2)embu_restore(side);
    }
    __real_func_80035B28(cpu);
    if(side<2)embu_activated[side]=1;
}
/* A casting with a guest in it, the guests' models there: the Embus'
 * rotation has the guests' turn. */
int tekken3_ttt1_embu_cast_active(void) {
    if(!tekken3_ttt1_control)return 0;
    embu_parse();
    for(unsigned i=0;i<20;i++)if(embu_cast[i]>=0)return 1;
    return 0;
}
void tekken3_ttt1_embu_tick(void) {
    tekken3_cine_hooks_tick();
    /* The lightning pack and light of a cinematic. */
    int cine=tekken3_cine_frame()>=0;
    if(cine)tekken3_ttt1_embu_effects();
    tekken3_ttt1_embu_light(cine);
    embu_parse();
    /* A cinematic draws the fight's guests themselves: only their textures
     * change. */
    if(tekken3_screen()==TEKKEN3_SCREEN_FIGHT)
        for(unsigned p=0;p<2;p++) {
            static const char *shown[2];
            const char *model=tekken3_ttt1_embu_model(p);
            /* Not on a native: a cinematic's `swap` may have made this
             * player one (the Embu's Jin, between his model steps as
             * Devil), its own textures in the band. */
            if(model==shown[p] || !tekken3_ttt1_models[p].first_block || !guest_player(p)) continue;
            shown[p]=model;
            char tim[32];size_t n;
            snprintf(tim,sizeof tim,"arcade-P%u.tim",tekken3_ttt1_models[p].costume+1);
            if((n=tekken3_ttt1_read_asset(p,tekken3_ttt1_asset_root(),tim,tekken3_ttt1_models[p].textures,sizeof tekken3_ttt1_models[p].textures))) {
                tekken3_ttt1_models[p].textures_size=n;tekken3_ttt1_read_shine(p);tekken3_ttt1_upload_textures(p);   /* F38: offsets in these textures */
                LOG_INFO("P%u textures of %s",p+1,model?model:"its guest");
            }
        }
    if(tekken3_screen()!=TEKKEN3_SCREEN_EMBU) {
        tekken3_ttt1_embu_base[0]=tekken3_ttt1_embu_base[1]=embu_seen[0]=embu_seen[1]=0;   /* the Embu's models are gone */
        embu_activated[0]=embu_activated[1]=0;
        tekken3_ttt1_embu_want[0]=tekken3_ttt1_embu_want[1]=-1;embu_is_native[0]=embu_is_native[1]=0;
        return;
    }
    /* Only the guests' turn of the Embus' rotation (variant 0, B104,
     * src/tekken3_cine_trigger.c): T3's variants 0, 1 and 2 (the unlocked
     * roster) are the game's own. */
    /* F32 E5: a native the Embu shows (any of its variants, or the guests'
     * turn without a guest for it) on its TTT1 model, by its costume, grafted
     * the same way; not while a Devil Jin request stands (his files would be
     * read for the side). */
    int guests=tekken3_embu_guests_turn();
    for(unsigned p=0;p<2;p++) {
        if(!embu_activated[p])continue;
        const uint32_t actor=tekken3_actor(p);
        unsigned native=psx_mod_read_half(actor+0x14)>>2,variant=0;
        int id=guests && native<20?embu_cast[native]:-1;
        int own=id<0?tekken3_ttt1_native_model_by_costume(native,embu_costume(actor),&variant):-1;
        uint32_t base=psx_mod_read_word(TEKKEN3_EMBU_MODELS+p*4);
        if((id<0 && own<0) || base<0x80100000 || base>0x801f8000 || psx_mod_read_word(base)!=27 ||
           psx_mod_read_word(base+8)!=0x4b4d4433 || psx_mod_read_word(base+24)<0x80000000)continue;
        if(tekken3_ttt1_embu_base[p]==base) {
            uint32_t packet=psx_mod_read_word(actor+0x4f0+40+24);
            if(packet && (packet<tekken3_ttt1_arena[p] || packet>=tekken3_ttt1_arena[p]+262144))tekken3_ttt1_rebuild_packets(base,p);
            continue;
        }
        /* Graft once the activation has settled: same model two ticks running. */
        if(embu_seen[p]!=base){embu_seen[p]=base;continue;}
        tekken3_ttt1_embu_want[p]=own;tekken3_ttt1_embu_variant[p]=variant;
        if(id>=0)tekken3_guest_follow(p,(unsigned)id,0);
        tekken3_ttt1_follow_models();
        if(!tekken3_ttt1_models[p].first_block)continue;
        for(unsigned i=0;i<384;i++)embu_header[p][i]=psx_mod_read_word(base+i*4);
        psx_mod_write_word(base+16,tekken3_ttt1_models[p].memory+tekken3_ttt1_models[p].payload);
        for(unsigned i=0;i<27;i++)
            for(unsigned j=0;j<56;j+=4)
                psx_mod_write_word(base+24+i*56+j,psx_mod_read_word(tekken3_ttt1_models[p].memory+24+i*56+j));
        tekken3_ttt1_embu_base[p]=base;tekken3_ttt1_embu_part[p]=(int)native;embu_is_native[p]=own>=0;
        tekken3_ttt1_rebuild_packets(base,p);
        LOG_INFO("P%u %s on %s's model at %08X",p+1,own>=0?tekken3_ttt1_name_for(p):tekken3_guest_name_for(p),
                native<20?t3_keys[native]:"a native",base);
    }
}
/* What this module keeps in save states (tekken3_state.h). */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(embu,tekken3_ttt1_embu_base); TEKKEN3_KEEP(embu,embu_header); TEKKEN3_KEEP(embu,embu_seen);
    TEKKEN3_KEEP(embu,embu_activated); TEKKEN3_KEEP(embu,tekken3_ttt1_embu_part);
    TEKKEN3_KEEP(embu,tekken3_ttt1_embu_want); TEKKEN3_KEEP(embu,embu_is_native);
    TEKKEN3_KEEP(embu,tekken3_ttt1_embu_variant);
}
