/* Natives drawn by their converted TTT1 arcade models (F32), the Devil Jin easter egg
 * and Jin's DR body: which model files a native's fighter gets, and Xiaoyu's win pose
 * on her TTT1 models (B169). */
#include "tekken3_game.h"
#include "tekken3_t3_roster.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_ttt1_mod_internal.h"
#include "tekken3_native_moves.h"
#include "tekken3_cine.h"
#include "tekken3_state.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "Native models"
#include "tekken3_log.h"
#include "mod_plugins.h"

/* Easter egg: Jin confirmed with both punch buttons fights with his native
 * moves but is drawn with the converted TTT1 arcade Jin, whose Devil face and
 * tattooed forehead replace the images the model shows
 * (tools/ttt1_devil_jin.py). The selector latches the request; it only takes
 * effect for a player whose actor is Jin (ID 9) in his punch costume. */
int tekken3_ttt1_devil_jin[2];
/* A DR character of key deviljin on the DARK RESURRECTION page takes the
 * easter egg's place: the gesture is gone, both punches on Jin pick Jin.
 * Without it, the easter egg stays. */
int tekken3_devil_jin_egg(void) {return tekken3_guest_id("deviljin")<0;}
void tekken3_devil_jin_set(unsigned player,int on) {
    if(on && !tekken3_devil_jin_egg())return;
    if(player>1 || tekken3_ttt1_devil_jin[player]==!!on)return;
    tekken3_ttt1_devil_jin[player]=!!on;
    LOG_AS(INFO, "Devil Jin", "P%u %s",player+1,on?"requested (both punches)":"cleared");
}
int tekken3_devil_jin_requested(unsigned player) {return player<2 && tekken3_ttt1_devil_jin[player];}
/* F32: a native on its TTT1 model. Like Devil Jin, the fighter keeps
 * everything of Tekken 3 (moves, mode 3, sounds, voices, hit effects,
 * combos, move list) and is drawn by its converted TTT1 arcade model,
 * grafted on its own PS1 model (stock_envelope). Devil Jin is the case of
 * Jin's punch costume with the egg requested, on his own files (Jin-TTT1).
 * The model follows the button that picked the native, as at the cabinet
 * (tools/data/ttt1_native_models.json): <Name>-Native-TTT1-arcade-P<v + 1>,
 * v the cabinet's variant (0 square LP, 1 cross LK, 2 triangle RP, 3 circle
 * RK, 4 Start; 7 no button, the cabinet's random cell: Xiaoyu's model 85,
 * F37), written by the setup's native-models step
 * (tools/ttt1_native_model.py). A variant without a file (Start for a
 * native with no fifth TTT1 costume) keeps the PS1 model. Gon, Dr. B and
 * the Force soldiers have no TTT1 model.
 * E6: the default, with no setting. The TTT1 import is installed when the
 * catalogue (tekken3_ttt1_asset_root, mods/ttt1) holds a variant's file,
 * read once per variant (native_variant_present): without the import, or
 * with one older than the native-models step (version 16), there is none
 * and the game is the original. TEKKEN3_TTT1_NATIVE_MODELS is for the
 * benches: 0 keeps every native on its PS1 model, a list of keys
 * ("jin,paul") only those natives; unset, "all" or 1, every native. */
#define NATIVE_F(id, NAME, key, files, shown) {id,key,files},
#define NATIVE_N(id, NAME, key, shown)
const NativeModel tekken3_ttt1_native_models[]={ TEKKEN3_T3_ROSTER(NATIVE_F, NATIVE_N) };
enum { NATIVE_MODELS=sizeof tekken3_ttt1_native_models/sizeof *tekken3_ttt1_native_models, NATIVE_VARIANTS=8 };
static int native_model_enabled(unsigned i) {
    static int parsed;static unsigned char on[NATIVE_MODELS];
    if(!parsed) {
        parsed=1;
        const char *e=getenv("TEKKEN3_TTT1_NATIVE_MODELS");
        char list[256];
        int all=!e || !*e || !strcmp(e,"1") || !strcmp(e,"all");
        if(all)LOG_INFO("every native on its TTT1 model, where imported");
        else if(!strcmp(e,"0"))LOG_INFO("off (TEKKEN3_TTT1_NATIVE_MODELS=0)");
        if(all)memset(on,1,sizeof on);
        else if(snprintf(list,sizeof list,",%s,",e)<(int)sizeof list)
            for(unsigned k=0;k<NATIVE_MODELS;k++) {
                char needle[32];snprintf(needle,sizeof needle,",%s,",tekken3_ttt1_native_models[k].key);
                on[k]=strstr(list,needle)!=NULL;
                if(on[k])LOG_INFO("%s on its TTT1 model",tekken3_ttt1_native_models[k].name);
            }
    }
    return i<NATIVE_MODELS && on[i];
}
/* Whether the variant's model was imported, read once. */
const char *tekken3_ttt1_asset_root(void);
static int native_variant_present(unsigned i,unsigned v) {
    static signed char present[NATIVE_MODELS][NATIVE_VARIANTS];
    static int checked;
    if(!checked) {
        const char *root=tekken3_ttt1_asset_root();
        if(!root || !*root)return 0;
        checked=1;
        for(unsigned k=0;k<NATIVE_MODELS;k++)
            for(unsigned w=0;w<NATIVE_VARIANTS;w++) {
                char path[4096];FILE *f=NULL;
                if(snprintf(path,sizeof path,"%s/%s-Native-TTT1-arcade-P%u.3dm",root,tekken3_ttt1_native_models[k].name,w+1)<(int)sizeof path)
                    f=fopen(path,"rb");
                present[k][w]=f!=NULL;
                if(f)fclose(f);
            }
    }
    return i<NATIVE_MODELS && v<NATIVE_VARIANTS && present[i][v];
}
/* The entry of player's fighter (ID, costume 0..2) drawn by its TTT1 model,
 * -1 if none; *variant its model (the button that picked it). */
static int native_model_entry(unsigned player,unsigned id,unsigned costume,unsigned *variant) {
    for(unsigned i=0;i<NATIVE_MODELS;i++) {
        if(tekken3_ttt1_native_models[i].id!=id || !native_model_enabled(i))continue;
        int v=tekken3_native_model_variant(player,id,costume);
        if(v<0 || !native_variant_present(i,(unsigned)v))return -1;
        if(variant)*variant=(unsigned)v;
        return (int)i;
    }
    return -1;
}
/* F32 E6: whether native `id` is drawn by its TTT1 model in variant v (0 LP .. 4 Start, 7 random), its
 * file imported: the CPU's draw among them (CPU COSTUME, tekken3_native_moves.c). */
int tekken3_ttt1_native_variant_file(unsigned id,unsigned v) {
    for(unsigned i=0;i<NATIVE_MODELS;i++)
        if(tekken3_ttt1_native_models[i].id==id)return native_model_enabled(i) && native_variant_present(i,v);
    return 0;
}
/* F32: whether a native picked at a selector is drawn by its TTT1 model, its triangle model
 * (RP) imported: triangle then picks that model, R1 the third costume
 * (tekken3_native_moves.c). */
int tekken3_ttt1_native_rp_model(unsigned id) {
    for(unsigned i=0;i<NATIVE_MODELS;i++)
        if(tekken3_ttt1_native_models[i].id==id)return native_model_enabled(i) && native_variant_present(i,2);
    return 0;
}
/* F32 E5: the natives the game shows outside a fight's selection, the Embu's (state 6) and a
 * cinematic's (the engine's scene or `swap`): no button picked them, their costume gives the
 * model (0 square, 1 cross, 2 Start), as for the CPU.
 * F32 E6: a native on its TTT1 moves in a fight (mode 4: the MOVESET card's choice, the CPU's
 * draw) is drawn by its TTT1 model too, its TTT1 poses on the model's own bases as in a
 * cinematic. */
int tekken3_ttt1_native_model_by_costume(unsigned id,unsigned costume,unsigned *variant) {
    for(unsigned i=0;i<NATIVE_MODELS;i++) {
        if(tekken3_ttt1_native_models[i].id!=id || !native_model_enabled(i))continue;
        unsigned v=(costume&3)>=2?4:costume&3;
        if(!native_variant_present(i,v))return -1;
        if(variant)*variant=v;
        return (int)i;
    }
    return -1;
}
/* The native whose TTT1 model files are wanted for the player, -1 if none, and its model: the
 * record's reading of the files (tekken3_player.h). The loading choice (0x800ADD5C, costume
 * 0x800ADD98) picks the files; the Embu and the cinematics have their own natives (E5); Ogre's
 * cutscene puts Heihachi in the human's actor without a new loading choice, and Tekken Force
 * (mode 8) loads each enemy and each boss into player 2's actor itself, the loading choice left
 * at 21 (the soldiers): the actor's native there (B182, GH#236: read from the choice, a boss's
 * files were never read and it wore whatever the slot last held, Kazuya from the boot). */
int tekken3_ttt1_native_model_wanted(unsigned player,unsigned *variant) {
    if(player>1)return -1;
    const Tekken3Player *files=tekken3_player_read(player,TEKKEN3_READ_FILES);
    if(files->body!=TEKKEN3_BODY_TTT1_OWN)return -1;
    for(unsigned i=0;i<NATIVE_MODELS;i++)if(tekken3_ttt1_native_models[i].id==files->id) {
        if(variant)*variant=(unsigned)files->variant;
        return (int)i;
    }
    return -1;
}
/* B169: Xiaoyu in her school uniform never plays win pose 1 (0xD67, her handstand): Tekken 3
 * gives it up for that costume's model 0x26 (fighter_win_pose_start 0x8002D45C in
 * the game's code: one of the three others, vsync % 3), TTT1 for its charno 0x27, the
 * Start model (TTT1's code at 0x800FD268). A Xiaoyu drawn by a TTT1 model (a CPU COSTUME
 * draw, the Random fill's) keeps the game's costume: for that call the game is shown 0x26 when
 * her model is the uniform (variant 4, file P5), her punch costume's model otherwise. */
enum { XIAOYU_ID=7, XIAOYU_UNIFORM_MODEL=0x26, XIAOYU_PUNCH_MODEL=0x0e, XIAOYU_UNIFORM_VARIANT=4 };
extern void __real_func_8002D45C(CPUState *cpu);
void __wrap_func_8002D45C(CPUState *cpu) {
    uint32_t actor=cpu->gpr[4];
    int restore=-1;
    if(cpu->pc==0 || cpu->pc==0x8002d45c) {
        unsigned p=psx_mod_read_half(actor+0x12),variant=0;
        if(p<2 && psx_mod_read_half(actor+0x18)==XIAOYU_ID && tekken3_ttt1_native_model_player(p) &&
           native_model_entry(p,XIAOYU_ID,psx_mod_read_half(actor+0x14)&3,&variant)>=0) {
            unsigned model=variant==XIAOYU_UNIFORM_VARIANT?XIAOYU_UNIFORM_MODEL:XIAOYU_PUNCH_MODEL;
            restore=psx_mod_read_half(actor+0x1c);
            psx_mod_write_half(actor+0x1c,(uint16_t)model);
            LOG_INFO("P%u Xiaoyu's win pose, model P%u: as Tekken 3's model 0x%x",p+1,variant+1,model);
        }
    }
    __real_func_8002D45C(cpu);
    if(restore>=0)psx_mod_write_half(actor+0x1c,(uint16_t)restore);
}
/* His moves: TTT1 Jin's with Devil's grafted on (DevilJin-TTT1-*,
 * tools/ttt1_devil_jin_moves.py), played like a guest's (mode 2) once the
 * pack is staged; TEKKEN3_DEVIL_JIN_MOVES=0 keeps Jin's native moves (mode
 * 3). The loading choice (0x800ADD5C, costume 0x800ADD98) must be Jin in his
 * punch costume, so a request made on another fighter changes nothing. */
int tekken3_ttt1_devil_jin_moves_installed(void) {
    static int available=-1;
    if(available<0) {
        const char *e=getenv("TEKKEN3_DEVIL_JIN_MOVES"),*root=tekken3_ttt1_asset_root();
        char path[4096];FILE *f=NULL;
        if((!e || strcmp(e,"0")) && root &&
           snprintf(path,sizeof path,"%s/DevilJin-TTT1-combat.jmv",root)<(int)sizeof path)f=fopen(path,"rb");
        available=f!=NULL;if(f)fclose(f);
        LOG_AS(INFO, "Devil Jin", "%s",available?"TTT1 moves with Devil's grafted (DevilJin-TTT1)":"Jin's native moves");
    }
    return available;
}
/* The DR body replaces Jin's punch-costume envelope only (install_header): on
 * the loading screen, the costume the game is about to load for Jin is read
 * once (0x800ADD98 + 2 * player: kick 1, Start / triangle 2, circle from the
 * card) and set back to punch, as a guest always loads Jin's punch model;
 * body_costume keeps the choice for the DR files. A Continue loads again with
 * punch written there: the choice stands until a selector is open again.
 * TEKKEN3_JIN_DR_COSTUME=1..4 forces it (test benches pick without the card). */
static unsigned body_costume[2];
static int body_latched[2],body_forced[2];
unsigned tekken3_ttt1_jin_body_costume(unsigned player) {
    const char *forced=getenv("TEKKEN3_JIN_DR_COSTUME");
    if(forced && *forced>='1' && *forced<='4')return (unsigned)(*forced-'1');
    if(player<2 && body_forced[player])return body_costume[player];
    unsigned c=psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+player*2)&3;
    return c==1 && tekken3_native_moves_circle(player)?3:c>2?0:c;
}
void tekken3_ttt1_jin_body_loading(void) {
    unsigned screen=tekken3_screen();
    for(unsigned p=0;p<2;p++) {
        if(screen==9 || screen==10){body_forced[p]=0;body_latched[p]=0;continue;}
        if(screen!=11){body_latched[p]=0;continue;}
        if(body_latched[p] || !jin_body(p) || psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2)!=TEKKEN3_T3_JIN)continue;
        body_latched[p]=1;
        uint16_t c=psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+p*2);
        if(!body_forced[p] || (c&3)) {
            body_costume[p]=(c&3)==1 && tekken3_native_moves_circle(p)?3:(c&3)>2?0:(c&3);
            body_forced[p]=1;
        }
        if(c&3)psx_mod_write_half(TEKKEN3_FIGHTER_COSTUMES+p*2,(uint16_t)(c&~3u));
        LOG_INFO("P%u costume %u, Jin's punch model loaded under it",p+1,body_costume[p]+1);
    }
}
/* A native's TTT1 model for tekken3_player.c: its variant, -1 without one, by the fight's rule
 * (the button that picked the native, the CPU's draw) or by its costume (the Embu's and the
 * cinematics' rule), but a cinematic's own choice first (`0/P3`, tekken3_cine_look: Kuma's
 * brown bear and second panda, which no costume gives); and the name in its files, NULL for a native without a TTT1 model. */
int tekken3_ttt1_native_model_of(unsigned player,unsigned id,unsigned costume,int by_costume) {
    unsigned variant=0;
    int look=by_costume?tekken3_cine_look(player):-1;
    if(look>=0 && tekken3_ttt1_native_variant_file(id,(unsigned)look))return look;
    int n=by_costume?tekken3_ttt1_native_model_by_costume(id,costume,&variant):native_model_entry(player,id,costume&3,&variant);
    return n<0?-1:(int)variant;
}
const char *tekken3_ttt1_native_model_name(unsigned id) {
    for(unsigned i=0;i<NATIVE_MODELS;i++)if(tekken3_ttt1_native_models[i].id==id)return tekken3_ttt1_native_models[i].name;
    return NULL;
}
/* What this module keeps in save states (tekken3_state.h). */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(native_models,tekken3_ttt1_devil_jin); TEKKEN3_KEEP(native_models,body_costume);
    TEKKEN3_KEEP(native_models,body_latched); TEKKEN3_KEEP(native_models,body_forced);
}
