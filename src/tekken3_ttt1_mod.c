/* Local, opt-in import probe. Assets are loaded from an explicit private
 * directory and never embedded in or distributed with the executable. */
#include "mod_plugins.h"
#include "tekken3_game.h"
#include "tekken3_t3_roster.h"
#include "tekken3_bytes.h"
#include "tekken3_files.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_ttt1_roster.h"
#include "tekken3_native_moves.h"
#include "tekken3_cine.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_ttt1_selector.h"
#include "tekken3_ttt1_voices.h"
#include "psx_runtime.h"
#include "gpu_render.h"
#include "gpu.h"
#include "psx_sha256.h"
#include "psx_sdl.h"
#include "tekken3_ttt1_assets.h"
#include "tekken3_stage_source.h"
#include "tekken3_arcade_stages.h"
#include "tekken3_dr_hands.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

/* Each player's guest model: host copy of its files (sized for the largest
 * guest, the real lengths kept alongside), its guest memory, and its format
 * offsets: first block (word 0 of row 0), to recognise a replaced header, and
 * data start (+16). `generation` and `costume` are the identity and the
 * costume it was read for, `prefix` the files it was read from. */
enum { FACE_MAX=5 };      /* expressions 1..5: bytes 3..7 of TTT1's 0x801945D8 */
enum { HILT_POINTS=16, HILT_QUADS=14, STICK_POINTS=20, STICK_QUADS=18, STICK_WEAPONS=2 };
enum { TAIL_SEGMENTS=4, TAIL_POINTS=96, TAIL_QUADS=80, TAIL_FLOOR=-70 };   /* floor: y = 0, y down; minus the ball's radius */
typedef struct {
    unsigned generation,costume;char prefix[48];
    /* 128 KiB: a TTT1 guest fits in 64, a DR model with wings and clawed hands
     * does not; the mods' memory (4 MiB, 0x9F000000) has the room. */
    unsigned char file[131072];unsigned size;
    uint32_t relocation[512];unsigned reloc_count;
    unsigned char textures[65536];unsigned textures_size;
    uint32_t memory,first_block,payload;
    /* Face expressions of the costume (.face, tools/ttt1_import.py faces()): the
     * image the model shows, (face_x, face_y) in the .tim, and the offsets in
     * `textures` of the pixels of expression 0 (that image) to face_count. */
    unsigned face_x,face_y,face_w,face_h,face_blink,face_count,face_flag[2];
    unsigned face_image[FACE_MAX+1];
    /* Jin's forehead (B196): expression brow_expression also shows the image whose pixels
     * are at brow_image[1] over the shown forehead (brow_x, brow_y), any other expression
     * that forehead's own pixels (brow_image[0]); brow_image[0] 0 for none. */
    unsigned brow_expression,brow_x,brow_y,brow_w,brow_h,brow_image[2];
    /* Tetsujin's and Kinjin's scrolling reflection (F38, tekken3_ttt1_shine_tick):
     * offsets in `textures` of the pixels of its two tiles, 0 for none. */
    unsigned shine_image[2];
    /* Springs of accessory bones 18..21 (.acc, tools/ttt1/accessories.py): the
     * arcade's block of the TTT1 bone drawn on each, none for a rigid bone, and
     * the pitch / yaw weights of its mode 1 bound (0, 0: none). */
    int16_t accessory[4][12];signed char bound[4][2];unsigned char swings[4],accessories_changed;
    /* Palettes drawn semi-transparent (.semi: a Dark Resurrection character's
     * strands), relative to the player's palette rows. */
    uint16_t semi[4];unsigned semi_count;
    /* Hilt of Unknown's blade (.hilt, tools/ttt1/hilt.py): per style (moveset), the
     * T3 hand bone and 16 points in its frame; 14 quads, corners and UVs; 0 styles: none. */
    unsigned hilt_styles,hilt_costume;uint16_t hilt_material;
    struct { uint16_t moveset,bone; int16_t point[HILT_POINTS][3]; } hilt[2];
    unsigned char hilt_corner[HILT_QUADS][4];uint16_t hilt_uv[HILT_QUADS][4];
    /* The weapons TTT1 draws by code for body 15 (.stick, tools/ttt1/stick.py): Mokujin's wooden
     * sword on Yoshimitsu's moves (F32 E5), Tetsujin's and Kinjin's sword and dagger on Yoshimitsu's
     * and Kunimitsu's (B177). Per weapon the T3 bone and moves key, up to 20 points in its frame,
     * up to 18 quads, corners and UVs; 0 weapons: none. */
    unsigned sticks;
    struct Stick { unsigned points,quads,bone,key;uint16_t material;
                   int16_t point[STICK_POINTS][3];unsigned char corner[STICK_QUADS][4];uint16_t uv[STICK_QUADS][4]; } stick[STICK_WEAPONS];
    /* Tetsujin's and Kinjin's tail on Roger's and Alex's moves (.tail, tools/ttt1/tail.py), as Dark
     * Resurrection gives Mokujin one: a chain of segments from a point of the root bone, moved here at
     * every frame (tekken3_ttt1_tail); per segment its length, points in its frame (x along it) and
     * quads. `joint` holds the chain's joints in world units, `last` those of the frame before. */
    struct Tail {
        unsigned segments,bone,key,stiffness,damping,gravity;uint16_t material;int16_t offset[3],rest[3];
        struct TailSegment { unsigned length,points,quads; int16_t point[TAIL_POINTS][3],normal[TAIL_POINTS][3];
                             unsigned char corner[TAIL_QUADS][4];uint16_t uv[TAIL_QUADS][4]; } seg[TAIL_SEGMENTS];
        double joint[TAIL_SEGMENTS+1][3],last[TAIL_SEGMENTS+1][3],frame[TAIL_SEGMENTS][9];
        int live;unsigned parity;
    } tail;
    /* Where the costume's beam leaves its head (.beam, tools/psp/dr_paint/part.py: the gem
     * of a forehead), a point in the frame of the head's bone; has_beam 0: no file. */
    int has_beam;int16_t beam[3];
} GuestModel;
static GuestModel models[2];
static uint32_t control;
static uint32_t arena[2];
static unsigned arena_half[2];
static int attempted;
static uint32_t original_header[2][384], original_base[2];
static int initializing;
/* F32 E4: what a native drawn by its TTT1 model needs of its own (hands, face, sword glow,
 * Supercharge). TEKKEN3_F32_E4=0 leaves it out, for the before / after captures. */
static int e4_on(void) {
    static int on=-1;
    if(on<0) { const char *e=getenv("TEKKEN3_F32_E4"); on=!e || strcmp(e,"0"); }
    return on;
}
int tekken3_f32_e4_on(void) { return e4_on(); }
static int e5_on(void);
unsigned tekken3_ttt1_player_motion_mode(unsigned player);
/* A native drawn by its TTT1 model (not Devil Jin), its model's rows in place: in a fight on its
 * Tekken 3 moves (mode 3), with E5 the Embu's natives and a cinematic's (mode 4 there), and with
 * E6 a fight's on its TTT1 moves (mode 4). What E4 does for it (sword glow, bones 18 / 19, face)
 * follows it there too. */
int tekken3_ttt1_native_model_player(unsigned player);
int tekken3_devil_jin_player(unsigned player);
uint32_t tekken3_ttt1_guest_skeleton(unsigned player);
int tekken3_f32_native_drawn(unsigned player) {
    return player<2 && tekken3_ttt1_native_model_player(player) && !tekken3_devil_jin_player(player) &&
           tekken3_ttt1_guest_skeleton(player) &&
           (tekken3_ttt1_player_motion_mode(player)==3 || e5_on());
}
static int face_variant[2]={-1,-1};     /* expression whose image is in VRAM, -1 unknown */
static struct { unsigned expression,timer; } face_state[2];
uint32_t tekken3_ttt1_guest_skeleton(unsigned player);
/* Easter egg: Jin confirmed with both punch buttons fights with his native
 * moves but is drawn with the converted TTT1 arcade Jin, whose Devil face and
 * tattooed forehead replace the images the model shows
 * (tools/ttt1_devil_jin.py). The selector latches the request; it only takes
 * effect for a player whose actor is Jin (ID 9) in his punch costume. */
enum { DEVIL_JIN_GENERATION=0x4a494e00u };
static int devil_jin[2];
/* A DR character of key deviljin on the DARK RESURRECTION page takes the
 * easter egg's place: the gesture is gone, both punches on Jin pick Jin.
 * Without it, the easter egg stays. */
int tekken3_devil_jin_egg(void) {return tekken3_guest_id("deviljin")<0;}
void tekken3_devil_jin_set(unsigned player,int on) {
    if(on && !tekken3_devil_jin_egg())return;
    if(player>1 || devil_jin[player]==!!on)return;
    devil_jin[player]=!!on;
    fprintf(stderr,"Devil Jin: P%u %s\n",player+1,on?"requested (both punches)":"cleared");
}
int tekken3_devil_jin_requested(unsigned player) {return player<2 && devil_jin[player];}
int tekken3_devil_jin_player(unsigned player) {
    return player<2 && devil_jin[player] &&
        tekken3_actor_half(player,TEKKEN3_ACTOR_ID)==TEKKEN3_T3_JIN &&
        (tekken3_actor_half(player,0x14)&3)==0;
}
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
typedef struct { unsigned id; const char *key,*name; } NativeModel;
#define NATIVE_F(id, NAME, key, files, shown) {id,key,files},
#define NATIVE_N(id, NAME, key, shown)
static const NativeModel native_models[]={ TEKKEN3_T3_ROSTER(NATIVE_F, NATIVE_N) };
enum { NATIVE_MODELS=sizeof native_models/sizeof *native_models, NATIVE_VARIANTS=8,
       NATIVE_MODEL_GENERATION=0x4e415400u };
static int native_model_enabled(unsigned i) {
    static int parsed;static unsigned char on[NATIVE_MODELS];
    if(!parsed) {
        parsed=1;
        const char *e=getenv("TEKKEN3_TTT1_NATIVE_MODELS");
        char list[256];
        int all=!e || !*e || !strcmp(e,"1") || !strcmp(e,"all");
        if(all)fprintf(stderr,"TTT1 native models: every native on its TTT1 model, where imported\n");
        else if(!strcmp(e,"0"))fprintf(stderr,"TTT1 native models: off (TEKKEN3_TTT1_NATIVE_MODELS=0)\n");
        if(all)memset(on,1,sizeof on);
        else if(snprintf(list,sizeof list,",%s,",e)<(int)sizeof list)
            for(unsigned k=0;k<NATIVE_MODELS;k++) {
                char needle[32];snprintf(needle,sizeof needle,",%s,",native_models[k].key);
                on[k]=strstr(list,needle)!=NULL;
                if(on[k])fprintf(stderr,"TTT1 native models: %s on its TTT1 model\n",native_models[k].name);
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
                if(snprintf(path,sizeof path,"%s/%s-Native-TTT1-arcade-P%u.3dm",root,native_models[k].name,w+1)<(int)sizeof path)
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
        if(native_models[i].id!=id || !native_model_enabled(i))continue;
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
        if(native_models[i].id==id)return native_model_enabled(i) && native_variant_present(i,v);
    return 0;
}
/* F32: whether a native picked at a selector is drawn by its TTT1 model, its triangle model
 * (RP) imported: triangle then picks that model, R1 the third costume
 * (tekken3_native_moves.c). */
int tekken3_ttt1_native_rp_model(unsigned id) {
    for(unsigned i=0;i<NATIVE_MODELS;i++)
        if(native_models[i].id==id)return native_model_enabled(i) && native_variant_present(i,2);
    return 0;
}
/* F32 E5: the natives the game shows outside a fight's selection, the Embu's (state 6) and a
 * cinematic's (the engine's scene or `swap`): no button picked them, their costume gives the
 * model (0 square, 1 cross, 2 Start), as for the CPU. TEKKEN3_F32_E5=0 leaves them on their PS1
 * models, for the before / after captures. */
static int e5_on(void) {
    static int on=-1;
    if(on<0) { const char *e=getenv("TEKKEN3_F32_E5"); on=!e || strcmp(e,"0"); }
    return on;
}
/* F32 E6: a native on its TTT1 moves in a fight (mode 4: the MOVESET card's choice, the CPU's
 * draw) is drawn by its TTT1 model too, its TTT1 poses on the model's own bases as in a
 * cinematic. TEKKEN3_F32_E6=0 leaves it on its PS1 model, for the before / after captures. */
static int e6_on(void) {
    static int on=-1;
    if(on<0) { const char *e=getenv("TEKKEN3_F32_E6"); on=!e || strcmp(e,"0"); }
    return on;
}
static int native_model_by_costume(unsigned id,unsigned costume,unsigned *variant) {
    for(unsigned i=0;i<NATIVE_MODELS;i++) {
        if(native_models[i].id!=id || !native_model_enabled(i))continue;
        unsigned v=(costume&3)>=2?4:costume&3;
        if(!native_variant_present(i,v))return -1;
        if(variant)*variant=v;
        return (int)i;
    }
    return -1;
}
/* A cinematic of the engine plays (or loads its scene) and this player's actor is a native: its
 * TTT1 model from its ID and costume (+0x18, +0x14), whatever the fight's selection was. The
 * native plays the scene's poses on its TTT1 moves (mode 4, tekken3_native_moves_force), which
 * on its TTT1 model need no change of basis (tekken3_ttt1_guest_skeleton). */
static int cine_native(unsigned player,unsigned *variant) {
    if(player>1 || !e5_on() || !tekken3_cine_pending() || devil_jin[player])return -1;
    unsigned id=tekken3_actor_half(player,TEKKEN3_ACTOR_ID);
    return id<23?native_model_by_costume(id,tekken3_actor_half(player,0x14),variant):-1;
}
static int embu_native_wanted(unsigned player,unsigned *variant);
static int embu_native_drawn(unsigned player);
/* Wanted: the loading choice (0x800ADD5C, costume 0x800ADD98), which picks
 * the files. In the fight: the actor (ID +0x18, costume +0x14). The Embu
 * and the cinematics: their own natives (E5). */
static int ogre_cutscene(void);
/* Tekken Force (mode 8): its overlay loads each enemy and each boss into
 * player 2's actor itself, the loading choice left at 21 (the soldiers).
 * The actor's native (ID +0x18, costume +0x14) is then the one drawn by its
 * TTT1 model (tekken3_ttt1_native_model_player): read from the choice, its
 * files were never read and the boss wore whatever the slot last held,
 * Kazuya from the boot (B182, GH#236: Law and Kuma as Kazuya). */
static int force_boss(unsigned player) {
    return player==1 && tekken3_mode()==TEKKEN3_MODE_TEKKEN_FORCE && tekken3_screen()==TEKKEN3_SCREEN_FIGHT;
}
static int jin_body(unsigned player);
static int native_model_wanted(unsigned player,unsigned *variant) {
    if(player>1 || jin_body(player))return -1;
    if(e5_on() && tekken3_screen()==TEKKEN3_SCREEN_EMBU)return embu_native_wanted(player,variant);
    if(e5_on() && tekken3_cine_pending())return cine_native(player,variant);
    /* Ogre's cutscene puts Heihachi in the human's actor without a new
     * loading choice: the actor's own native (E5). */
    if((e5_on() && ogre_cutscene()) || force_boss(player))
        return native_model_entry(player,tekken3_actor_half(player,TEKKEN3_ACTOR_ID),
                                  tekken3_actor_half(player,0x14)&3,variant);
    return native_model_entry(player,psx_mod_read_half(TEKKEN3_FIGHTER_IDS+player*2),psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+player*2)&3,variant);
}
/* On its TTT1 moves (the MOVESET card, the CPU's draw: mode 4) too since E6;
 * before, only in a cinematic (E5). */
/* The game's own cutscene before True Ogre (state 8, phases 16 and 17), not the engine's. */
static int ogre_cutscene(void) {
    unsigned phase=tekken3_phase();
    return tekken3_screen()==TEKKEN3_SCREEN_FIGHT && (phase==16 || phase==17) && !tekken3_cine_pending();
}
int tekken3_ttt1_native_model_player(unsigned player) {
    if(player>1 || jin_body(player))return 0;            /* Jin's DR body is his model there */
    if(tekken3_devil_jin_player(player))return 1;
    if(e5_on() && tekken3_screen()==TEKKEN3_SCREEN_EMBU)return embu_native_drawn(player);
    if(e5_on() && tekken3_cine_pending())return cine_native(player,NULL)>=0;
    return (e6_on() || tekken3_native_moves_id(player)>=23) &&
         native_model_entry(player,tekken3_actor_half(player,TEKKEN3_ACTOR_ID),
                            tekken3_actor_half(player,0x14)&3,NULL)>=0;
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
            fprintf(stderr,"Native models: P%u Xiaoyu's win pose, model P%u: as Tekken 3's model 0x%x\n",p+1,variant+1,model);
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
int tekken3_devil_jin_moves(unsigned player) {
    static int available=-1;
    if(available<0) {
        const char *e=getenv("TEKKEN3_DEVIL_JIN_MOVES"),*root=tekken3_ttt1_asset_root();
        char path[4096];FILE *f=NULL;
        if((!e || strcmp(e,"0")) && root &&
           snprintf(path,sizeof path,"%s/DevilJin-TTT1-combat.jmv",root)<(int)sizeof path)f=fopen(path,"rb");
        available=f!=NULL;if(f)fclose(f);
        fprintf(stderr,"Devil Jin: %s\n",available?"TTT1 moves with Devil's grafted (DevilJin-TTT1)":"Jin's native moves");
    }
    return available && player<2 && devil_jin[player] &&
        psx_mod_read_half(TEKKEN3_FIGHTER_IDS+player*2)==TEKKEN3_T3_JIN && psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+player*2)==0;
}
/* Jin on his DR moveset with its own model (Jin-DR-arcade-P1.3dm, when the DR
 * import makes it): drawn like the easter egg, his DR model in his own
 * envelope, with his DR moves (mode 2); he keeps his cries, name and key
 * like Devil Jin. Four costumes: square P1, cross P2, triangle and Start
 * P3, circle P4 (tekken3_native_moves_circle). */
static int jin_body(unsigned player) {
    return player<2 && !devil_jin[player] && tekken3_native_body(player) && tekken3_native_moves_id(player)==TEKKEN3_T3_JIN;
}
int tekken3_jin_body_player(unsigned player) {
    return jin_body(player) && tekken3_actor_half(player,TEKKEN3_ACTOR_ID)==TEKKEN3_T3_JIN;
}
/* Jin drawn with a body not his own that keeps his cries, name and key:
 * Devil Jin (the easter egg) or Jin on his DR moves. */
int tekken3_jin_drawn_player(unsigned player) {
    return tekken3_devil_jin_player(player) || tekken3_jin_body_player(player);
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
static unsigned jin_body_costume(unsigned player) {
    const char *forced=getenv("TEKKEN3_JIN_DR_COSTUME");
    if(forced && *forced>='1' && *forced<='4')return (unsigned)(*forced-'1');
    if(player<2 && body_forced[player])return body_costume[player];
    unsigned c=psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+player*2)&3;
    return c==1 && tekken3_native_moves_circle(player)?3:c>2?0:c;
}
static void jin_body_loading(void) {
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
        fprintf(stderr,"Jin DR body: P%u costume %u, Jin's punch model loaded under it\n",p+1,body_costume[p]+1);
    }
}
static const char *data_prefix(unsigned player) {
    if(player<2 && devil_jin[player])return "Jin-TTT1";
    int n=native_model_wanted(player,NULL);
    if(n>=0) {
        static char prefix[2][48];
        snprintf(prefix[player],sizeof prefix[player],"%s-Native-TTT1",native_models[n].name);
        return prefix[player];
    }
    return tekken3_guest_data_prefix_for(player);
}
static const char *name_for(unsigned player) {
    if(player<2 && devil_jin[player])return "Devil Jin";
    int n=native_model_wanted(player,NULL);
    if(n>=0) {
        static char name[2][48];
        snprintf(name[player],sizeof name[player],"%s (TTT1 model)",native_models[n].name);
        return name[player];
    }
    return tekken3_guest_name_for(player);
}
/* COMPARATIVE TRACE, under TEKKEN3_GUEST_TRACE=1.
 * Emits a line of IDENTICAL shape for both guests at each step of the
 * loading, so that two runs compare line by line. The `TRACE|` prefix sets
 * these lines apart from the rest of the log. */
static int trace_on=-1;
static int tracing(void) {
    if(trace_on<0) trace_on=getenv("TEKKEN3_GUEST_TRACE")?1:0;
    return trace_on;
}
#define TRACE(...) do{ if(tracing()) fprintf(stderr,"TRACE|" __VA_ARGS__); }while(0)
static int disabled_part(unsigned part) {
    static char list[256]; static int read;
    if(!read) { read=1; const char *e=getenv("TEKKEN3_GUEST_DISABLE_PARTS");
                if(e) snprintf(list,sizeof list,",%s,",e); }
    if(!list[0]) return 0;
    char needle[8]; snprintf(needle,sizeof needle,",%u,",part);
    return strstr(list,needle)!=NULL;
}
const char *tekken3_ttt1_asset_root(void) {
    /* TEKKEN3_TTT1_ASSETS, or its former name TEKKEN3_JUN_ASSETS. */
    const char *override=getenv("TEKKEN3_TTT1_ASSETS");
    if(!override || !*override)override=getenv("TEKKEN3_JUN_ASSETS");
    if(override && *override)return override;
    static char path[4096];
    if(!path[0]) {
        const char *base=SDL_GetBasePath();
        if(!base)return NULL;
        /* The TTT1 catalogue staged beside the executable. */
        int n=snprintf(path,sizeof path,"%smods/ttt1",base);
        tekken3_base_path_free(base);
        if(n<0 || n>=(int)sizeof path){path[0]=0;return NULL;}
    }
    return path;
}
static int guest_player(unsigned player) {
    if(tekken3_ttt1_native_model_player(player) || tekken3_jin_body_player(player))return 1;
    return tekken3_ttt1_roster_enabled()?tekken3_guest_character(tekken3_actor_half(player,TEKKEN3_ACTOR_ID))>=0:
        player==0 && psx_mod_read_byte(0x80098106)==9;
}
void tekken3_ttt1_select(int enabled) {
    if(!control)return;
    psx_mod_write_byte(control,enabled?1:0);
    psx_mod_write_byte(control+12,enabled?2:0);
    if(!enabled)tekken3_ttt1_combat_tick();
    fprintf(stderr,"TTT1 characters: %s\n",enabled?"guest in the fight":"no guest in the fight");
}

void tekken3_ttt1_before_init(uint32_t model) {
    initializing++;
    /* Any guest of this player, not only the current one: in a team battle
     * the next member is another guest in the same Jin envelope, which the
     * game does not reload, so the header still points into the previous
     * guest's layout. */
    for(unsigned p=0;p<2;p++)if (model==original_base[p] && models[p].memory &&
                                  psx_mod_read_word(model+24)-models[p].memory<sizeof models[p].file) {
        for(unsigned i=0;i<384;i++) psx_mod_write_word(model+i*4,original_header[p][i]);
        fprintf(stderr,"%s model: restored stock header before actor initialization\n",name_for(p));
    }
}
void tekken3_ttt1_after_init(void) { if(initializing>0) initializing--; }

/* A cinematic may draw a player with other model files than its guest's
 * own, changing from one of its frames on (the engine's `model` steps,
 * src/tekken3_cine.c): Jin, then Devil Jin, in Kazuya's TTT ending; NULL
 * for its own. */
static const char *embu_model(unsigned player) {
    int known;
    const char *engine=tekken3_cine_model(player,&known);
    return known?engine:NULL;
}
static const char *model_prefix(unsigned player) {
    const char *m=player<2?embu_model(player):NULL;
    return m?m:data_prefix(player);
}
/* Reads "<root>/<data prefix>-<suffix>" whatever its length, up to `max`, and
 * returns the byte count. The old form demanded one character's exact size. */
static size_t read_asset(unsigned player, const char *root, const char *suffix, void *data, size_t max) {
    char path[4096];
    if (snprintf(path,sizeof(path),"%s/%s-%s",root,model_prefix(player),suffix)
        >=(int)sizeof(path)) return 0;
    FILE *f=fopen(path,"rb");
    if (!f) { fprintf(stderr,"%s model: missing %s\n",name_for(player),path); return 0; }
    size_t n=fread(data,1,max,f);
    int complete = fgetc(f)==EOF;          /* else the file exceeds the buffer */
    fclose(f);
    if (!complete) fprintf(stderr,"%s model: %s exceeds %zu bytes\n",name_for(player),path,max);
    return complete ? n : 0;
}
static uint16_t half(const unsigned char *p);
/* Offset in the .tim of the pixels of the w x h image at (x, y), 0 if none. The image may
 * be the top rows of a taller one at the same place and width (B194: Anna's slot 106 shows
 * a 16 x 48 face from 16 x 64 images, tools/ttt1/model/texpack.py _holds_face). */
static unsigned tim_image(const GuestModel *m,unsigned x,unsigned y,unsigned w,unsigned h) {
    for(unsigned o=0;o+8<m->textures_size;) {
        if(tekken3_rd32(m->textures+o)!=16)return 0;
        unsigned flags=tekken3_rd32(m->textures+o+4);o+=8;
        if(flags&8)o+=tekken3_rd32(m->textures+o);
        unsigned n=tekken3_rd32(m->textures+o);
        if(half(m->textures+o+4)==x && half(m->textures+o+6)==y && half(m->textures+o+8)==w &&
           half(m->textures+o+10)>=h && o+12+w*h*2<=m->textures_size)return o+12;
        o+=n;
    }
    return 0;
}
/* The costume's face expressions, if it has any (no file: Kunimitsu, the Jacks...),
 * beside the model actually loaded: a cinematic's `model` step brings its own
 * (Jin's in the TTT endings, tools/ttt1_devil_jin.py --eyes). */
static void read_face(unsigned player,const char *root,unsigned costume) {
    GuestModel *m=&models[player];
    unsigned char b[4+2*(6+2*FACE_MAX+2+7)];
    char path[4096];
    m->face_count=0;m->face_image[0]=0;m->brow_image[0]=0;
    if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.face",root,model_prefix(player),costume)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");
    if(!f)return;
    size_t n=fread(b,1,sizeof b,f);fclose(f);
    if(n<16 || memcmp(b,"FACE",4))return;
    unsigned count=half(b+14);
    if(count>FACE_MAX || n<16+4*count)return;
    m->face_x=half(b+4);m->face_y=half(b+6);m->face_w=half(b+8);m->face_h=half(b+10);m->face_blink=half(b+12);
    /* Then the flags' expressions; a file from before them has none (FACE_MAX+1: nothing). */
    for(unsigned k=0;k<2;k++)m->face_flag[k]=n>=16+4*count+2*k+2?half(b+16+4*count+2*k):FACE_MAX+1;
    for(unsigned e=0;e<=count;e++) {
        unsigned x=e?half(b+16+4*(e-1)):m->face_x,y=e?half(b+18+4*(e-1)):m->face_y;
        if(!(m->face_image[e]=tim_image(m,x,y,m->face_w,m->face_h))) {
            fprintf(stderr,"%s model: face expression %u image (%u,%u) not in the textures\n",name_for(player),e,x,y);
            m->face_image[0]=0;return;
        }
    }
    m->face_count=count;
    /* Then, for Jin only (B196, tools/ttt1_import.py forehead()): the forehead's expression,
     * the shown forehead (x, y), its replacement (x, y), their size. */
    const unsigned char *brow=b+16+4*count+4;
    if(n>=(size_t)(brow-b)+14) {
        m->brow_expression=half(brow);m->brow_x=half(brow+2);m->brow_y=half(brow+4);
        m->brow_w=half(brow+10);m->brow_h=half(brow+12);
        m->brow_image[0]=tim_image(m,m->brow_x,m->brow_y,m->brow_w,m->brow_h);
        m->brow_image[1]=tim_image(m,half(brow+6),half(brow+8),m->brow_w,m->brow_h);
        if(!m->brow_image[0] || !m->brow_image[1]) {
            fprintf(stderr,"%s model: forehead images not in the textures\n",name_for(player));
            m->brow_image[0]=0;
        }
    }
}
/* F38: TTT1 gives models 100 and 107 (Tetsujin, Kinjin) a reflection that slides
 * with the camera (set_character_extra_parts 0x801650D8 -> table 0x8019FA4C,
 * draw_scrolling_tiles 0x80167CF8). Two 8-bit tiles of the costume band, in
 * halfwords: (0, 64) 64 x 64 and (64, 64) 32 x 64, which every textured polygon
 * of the body reads. The import keeps both in place; only the scroll is ours. */
typedef struct { unsigned x,y,w,h; } ShineTile;
static const ShineTile shine_tiles[2]={{0,64,64,64},{64,64,32,64}};
static int shine_shown[2]={-1,-1};    /* offsets (dx | dy << 8) in VRAM, -1 unknown */
static void read_shine(unsigned player) {
    GuestModel *m=&models[player];
    m->shine_image[0]=m->shine_image[1]=0;
    const char *prefix=model_prefix(player);
    if(!prefix || strncmp(prefix,"Tetsujin-",9))return;
    for(unsigned i=0;i<2;i++)
        if(!(m->shine_image[i]=tim_image(m,shine_tiles[i].x,shine_tiles[i].y,shine_tiles[i].w,shine_tiles[i].h))) {
            fprintf(stderr,"%s model: reflection tile (%u,%u) not in the textures, no reflection\n",
                    name_for(player),shine_tiles[i].x,shine_tiles[i].y);
            m->shine_image[0]=0;return;
        }
}
/* The costume's accessory springs: 'ACC1', count, entry size, then per bone
 * 18..21 the TTT1 bone (0xFFFF: rigid), the mode 1 bound's pitch and yaw weights
 * (two signed bytes, 0 before import version 17), and twelve halfwords of block.
 * No file (an import before F03, Tetsujin, Devil Jin): every accessory is rigid. */
static void read_accessories(unsigned player,const char *root,unsigned costume) {
    GuestModel *m=&models[player];
    unsigned char b[8+4*28];char path[4096];
    memset(m->swings,0,sizeof m->swings);memset(m->bound,0,sizeof m->bound);m->accessories_changed=1;
    if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.acc",root,model_prefix(player),costume)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");
    if(!f)return;
    size_t n=fread(b,1,sizeof b,f);fclose(f);
    if(n<8+4*28 || memcmp(b,"ACC1",4) || half(b+4)!=4 || half(b+6)!=28)return;
    for(unsigned i=0;i<4;i++) {
        const unsigned char *e=b+8+i*28;
        if(half(e)==0xffff)continue;
        m->swings[i]=1;
        m->bound[i][0]=(signed char)e[2];m->bound[i][1]=(signed char)e[3];
        for(unsigned k=0;k<12;k++)m->accessory[i][k]=(int16_t)half(e+4+k*2);
    }
    fprintf(stderr,"%s model: accessory springs on bones %s%s%s%s\n",name_for(player),
            m->swings[0]?"18 ":"",m->swings[1]?"19 ":"",m->swings[2]?"20 ":"",m->swings[3]?"21":"");
}
/* The costume's semi-transparent palettes: 'SEM1', count, 0, then per palette
 * its word relative to the player's palette rows ((row << 6) | x / 16). The
 * engine draws a model's polygons opaque; the GPU blends the texels with the
 * STP bit of these palettes (gpu_force_semi_clut, armed in semi_tick while the
 * player is this guest). No file, or TEKKEN3_DR_STRANDS=threshold: opaque. */
static void read_semi(unsigned player,const char *root,unsigned costume) {
    GuestModel *m=&models[player];
    unsigned char b[8+2*4];char path[4096];
    m->semi_count=0;
    const char *e=getenv("TEKKEN3_DR_STRANDS");
    if(e && !strcmp(e,"threshold"))return;
    if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.semi",root,model_prefix(player),costume)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");
    if(!f)return;
    size_t n=fread(b,1,sizeof b,f);fclose(f);
    if(n<8 || memcmp(b,"SEM1",4))return;
    unsigned count=half(b+4);
    for(unsigned i=0;i<count && i<4 && 8+2*i+2<=n;i++)m->semi[m->semi_count++]=(uint16_t)half(b+8+2*i);
    fprintf(stderr,"%s model: %u semi-transparent palette(s)\n",name_for(player),m->semi_count);
}
static void semi_tick(void) {
    for(unsigned p=0;p<2;p++) {
        int on=control && psx_mod_read_byte(control) && guest_player(p);
        for(unsigned i=0;i<4;i++) {
            unsigned w=on && i<models[p].semi_count?models[p].semi[i]:0;
            /* rows 504 + 4 * player + row (upload_textures_now) */
            gpu_force_semi_clut(p*4+i,w?(uint16_t)((w&0x3f)|(((w>>6)+504+p*4)<<6)):0);
        }
    }
}
/* The costume's beam origin: 'BEM1', then 3 s16, a point in the frame of the head's bone
 * (model units, the world's). The arcade starts a laser at the head's joint plus a fixed
 * offset in the fighter's yaw, whatever way the head leans (laser_beams,
 * tekken3_ttt1_combat.c): right for its own heads, inside the skull of a head built on
 * other proportions as soon as it tilts (a Dark Resurrection head: the beam left the hair
 * instead of the gem of the forehead). No file (every arcade guest): the arcade's start. */
static void read_beam(unsigned player,const char *root,unsigned costume) {
    GuestModel *m=&models[player];
    unsigned char b[10];char path[4096];
    m->has_beam=0;
    if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.beam",root,model_prefix(player),costume)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");
    if(!f)return;
    size_t n=fread(b,1,sizeof b,f);fclose(f);
    if(n<10 || memcmp(b,"BEM1",4))return;
    for(unsigned i=0;i<3;i++)m->beam[i]=(int16_t)half(b+4+2*i);
    m->has_beam=1;
    fprintf(stderr,"%s model: beam from (%d, %d, %d) of the head\n",name_for(player),m->beam[0],m->beam[1],m->beam[2]);
}
/* That point in the world for the fighter drawn with the costume (the head's bone: its
 * matrix at actor + 0x8F4 + 2 * 68, its position 0x14 further); 0 without one. */
int tekken3_ttt1_beam_start(unsigned player,uint32_t actor,int32_t out[3]) {
    if(player>1 || !control || !models[player].has_beam || !guest_player(player))return 0;
    const GuestModel *m=&models[player];
    uint32_t head=actor+0x8f4+2*68;
    for(unsigned i=0;i<3;i++) {
        int32_t r0=(int16_t)psx_mod_read_half(head+i*6),r1=(int16_t)psx_mod_read_half(head+i*6+2),
                r2=(int16_t)psx_mod_read_half(head+i*6+4);
        out[i]=(int32_t)psx_mod_read_word(head+0x14+i*4)+((r0*m->beam[0]+r1*m->beam[1]+r2*m->beam[2])>>12);
    }
    return 1;
}
/* The costume's blade hilt: 'HLT1', u16 styles (2), u16 quads (14), u16 material,
 * u16 0, per style u16 moveset, u16 T3 bone, 16 x 3 s16 points, then per quad 4
 * corners (bytes) and 4 UVs (u16). No file (anyone but Unknown): no hilt. */
static void read_hilt(unsigned player,const char *root,unsigned costume) {
    GuestModel *m=&models[player];
    enum { STYLE=4+6*HILT_POINTS, QUAD=4+8, SIZE=12+2*STYLE+HILT_QUADS*QUAD };
    unsigned char b[SIZE];char path[4096];
    m->hilt_styles=0;
    if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.hilt",root,model_prefix(player),costume)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");
    if(!f)return;
    size_t n=fread(b,1,sizeof b,f);fclose(f);
    if(n<SIZE || memcmp(b,"HLT1",4) || half(b+4)!=2 || half(b+6)!=HILT_QUADS)return;
    m->hilt_material=half(b+8);
    for(unsigned s=0;s<2;s++) {
        const unsigned char *e=b+12+s*STYLE;
        m->hilt[s].moveset=half(e);m->hilt[s].bone=half(e+2);
        for(unsigned i=0;i<HILT_POINTS*3;i++)m->hilt[s].point[i/3][i%3]=(int16_t)half(e+4+2*i);
    }
    for(unsigned q=0;q<HILT_QUADS;q++) {
        const unsigned char *e=b+12+2*STYLE+q*QUAD;
        for(unsigned k=0;k<4;k++) {
            m->hilt_corner[q][k]=e[k]<HILT_POINTS?e[k]:0;
            m->hilt_uv[q][k]=half(e+4+2*k);
        }
    }
    m->hilt_styles=2;m->hilt_costume=costume;
    fprintf(stderr,"%s model: blade hilt for movesets %u and %u\n",name_for(player),m->hilt[0].moveset,m->hilt[1].moveset);
}
/* Body 15's weapons (F32 E5, B177): one block per weapon, 'STK1', u16 points, quads, material,
 * T3 bone, moves key, 0, the points (s16 x, y, z), then per quad 4 corners (bytes) and 4 UVs
 * (u16). Mokujin's file holds the sword, Tetsujin's the sword then the dagger. No file: none. */
static void read_stick(unsigned player,const char *root,unsigned costume) {
    GuestModel *m=&models[player];
    enum { BLOCK=16+6*STICK_POINTS+12*STICK_QUADS };
    unsigned char b[STICK_WEAPONS*BLOCK];char path[4096];
    m->sticks=0;
    if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.stick",root,model_prefix(player),costume)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");
    if(!f)return;
    size_t n=fread(b,1,sizeof b,f);fclose(f);
    for(size_t at=0;m->sticks<STICK_WEAPONS && at+16<=n;) {
        const unsigned char *h=b+at;
        unsigned points=half(h+4),quads=half(h+6);
        size_t size=16+6*(size_t)points+12*(size_t)quads;
        if(memcmp(h,"STK1",4) || !points || points>STICK_POINTS || !quads || quads>STICK_QUADS || at+size>n)break;
        struct Stick *w=&m->stick[m->sticks];
        w->points=points;w->quads=quads;w->material=half(h+8);w->bone=half(h+10);w->key=half(h+12);
        for(unsigned i=0;i<points*3;i++)w->point[i/3][i%3]=(int16_t)half(h+16+2*i);
        for(unsigned q=0;q<quads;q++) {
            const unsigned char *e=h+16+6*points+12*q;
            for(unsigned k=0;k<4;k++) {
                w->corner[q][k]=e[k]<points?e[k]:0;
                w->uv[q][k]=half(e+4+2*k);
            }
        }
        fprintf(stderr,"%s model: weapon on moves key %u, bone %u, %u quads\n",name_for(player),w->key,w->bone,quads);
        m->sticks++;at+=size;
    }
}
static void material_words(unsigned player,unsigned mat,uint32_t *v,unsigned nv);
int tekken3_f32_native_drawn(unsigned player);
/* The weapon of body 15 for the moves it fights with, as TTT1's fighter_draw has the
 * routine at 0x80103940 draw its quad strip at every frame: Mokujin drawn by his TTT1 model on
 * Yoshimitsu's moves (actor +0x16 = the block's key; T3 would show part 18 of its PS1 model, empty
 * on the TTT1 one), Tetsujin / Kinjin on the drawn donor's TTT1 moveset (4 Yoshimitsu: the sword,
 * 26 Kunimitsu: the dagger; the guest's own key is 23). Bone, point count, points and corners,
 * the GPU words of each quad's corners; returns the quad count, else 0. */
int tekken3_ttt1_stick(unsigned player,unsigned *bone,unsigned *count,const int16_t (**points)[3],
                       const unsigned char (**corners)[4],uint32_t words[][4]) {
    if(player>1)return 0;
    GuestModel *m=&models[player];
    if(!m->sticks)return 0;
    uint32_t actor=tekken3_actor(player);
    unsigned key;
    if(tekken3_ttt1_roster_enabled() && tekken3_guest_character(psx_mod_read_half(actor+0x18))>=0)
        key=tekken3_guest_moveset(player);
    else if(e5_on() && psx_mod_read_half(actor+0x18)==15 && tekken3_f32_native_drawn(player))
        key=psx_mod_read_half(actor+0x16);
    else return 0;
    for(unsigned s=0;s<m->sticks;s++) {
        const struct Stick *w=&m->stick[s];
        if(w->key!=key)continue;
        /* TEKKEN3_STICK_LOG=1 (tools/test_b177_tetsujin_weapons.py): a line when the drawn weapon changes. */
        static int log=-1; static unsigned said[2];
        if(log<0)log=getenv("TEKKEN3_STICK_LOG")!=NULL;
        if(log && said[player]!=key+1) {
            said[player]=key+1;
            fprintf(stderr,"TTT1 characters: P%u body 15 weapon: moves key %u, %u quads\n",player+1,key,w->quads);
        }
        *bone=w->bone;*count=w->points;*points=(const int16_t (*)[3])w->point;
        *corners=(const unsigned char (*)[4])w->corner;
        for(unsigned q=0;q<w->quads;q++) {
            for(unsigned k=0;k<4;k++)words[q][k]=w->uv[q][k];
            material_words(player,w->material,words[q],4);
        }
        return (int)w->quads;
    }
    return 0;
}
/* Tetsujin's tail (tools/ttt1/tail.py): 'TAL1', u16 segments, material, T3 root bone, moves key,
 * s16 root offset (3) and rest direction (3, 4096 = 1) in the root bone's frame, u16 stiffness,
 * damping, gravity, 0; then per segment u16 length, points, quads, 0, the points (s16 x, y, z), per
 * quad 4 corners (bytes) and 4 UVs (u16). No file: no tail (anyone but Tetsujin and Kinjin). */
static void read_tail(unsigned player,const char *root,unsigned costume) {
    struct Tail *t=&models[player].tail;
    unsigned char b[32+TAIL_SEGMENTS*(8+6*TAIL_POINTS+12*TAIL_QUADS)];char path[4096];
    t->segments=0;t->live=0;
    if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.tail",root,model_prefix(player),costume)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");
    if(!f)return;
    size_t n=fread(b,1,sizeof b,f);fclose(f);
    unsigned count=n>=32?half(b+4):0;
    if(n<32 || memcmp(b,"TAL1",4) || !count || count>TAIL_SEGMENTS)return;
    t->material=half(b+6);t->bone=half(b+8);t->key=half(b+10);
    for(unsigned k=0;k<3;k++){t->offset[k]=(int16_t)half(b+12+2*k);t->rest[k]=(int16_t)half(b+18+2*k);}
    t->stiffness=half(b+24);t->damping=half(b+26);t->gravity=half(b+28);
    if(t->bone>=18)return;
    size_t at=32;
    for(unsigned s=0;s<count;s++) {
        struct TailSegment *g=&t->seg[s];
        if(at+8>n)return;
        g->length=half(b+at);g->points=half(b+at+2);g->quads=half(b+at+4);
        size_t size=8+6*(size_t)g->points+12*(size_t)g->quads;
        if(!g->points || g->points>TAIL_POINTS || !g->quads || g->quads>TAIL_QUADS || at+size>n)return;
        for(unsigned i=0;i<g->points*3;i++)g->point[i/3][i%3]=(int16_t)half(b+at+8+2*i);
        for(unsigned q=0;q<g->quads;q++) {
            const unsigned char *e=b+at+8+6*g->points+12*q;
            for(unsigned k=0;k<4;k++){g->corner[q][k]=e[k]<g->points?e[k]:0;g->uv[q][k]=half(e+4+2*k);}
        }
        /* Normals for the body's light: each point the sum of the faces it is a corner of, a face
         * looking where (p1 - p0) x (p2 - p0) points (tools/ttt1/tail.py), weighted by its area. */
        double sum[TAIL_POINTS][3]={{0}};
        for(unsigned q=0;q<g->quads;q++) {
            const unsigned char *c=g->corner[q];
            const int16_t *p0=g->point[c[0]],*p1=g->point[c[1]],*p2=g->point[c[2]],*p3=g->point[c[3]];
            double u[3],w[3],f[3];
            for(unsigned i=0;i<3;i++){u[i]=p3[i]-p0[i];w[i]=p2[i]-p1[i];}  /* diagonals: also for a pole's quad */
            f[0]=u[1]*w[2]-u[2]*w[1];f[1]=u[2]*w[0]-u[0]*w[2];f[2]=u[0]*w[1]-u[1]*w[0];
            double a[3],b[3],o[3];
            for(unsigned i=0;i<3;i++){a[i]=p1[i]-p0[i];b[i]=p2[i]-p0[i];}
            o[0]=a[1]*b[2]-a[2]*b[1];o[1]=a[2]*b[0]-a[0]*b[2];o[2]=a[0]*b[1]-a[1]*b[0];
            if(f[0]*o[0]+f[1]*o[1]+f[2]*o[2]<0)for(unsigned i=0;i<3;i++)f[i]=-f[i];
            for(unsigned k=0;k<4;k++) {
                int again=0;
                for(unsigned e=0;e<k;e++)again|=c[e]==c[k];    /* a pole: once */
                if(!again)for(unsigned i=0;i<3;i++)sum[c[k]][i]+=f[i];
            }
        }
        for(unsigned k=0;k<g->points;k++) {
            double l=sqrt(sum[k][0]*sum[k][0]+sum[k][1]*sum[k][1]+sum[k][2]*sum[k][2]);
            for(unsigned i=0;i<3;i++)g->normal[k][i]=(int16_t)(l>1e-9?lround(sum[k][i]/l*4096):0);
        }
        at+=size;
    }
    t->segments=count;
    fprintf(stderr,"%s model: tail of %u segments on moves key %u, bone %u\n",name_for(player),count,t->key,t->bone);
}
static double tail_norm(double *v) {
    double l=sqrt(v[0]*v[0]+v[1]*v[1]+v[2]*v[2]);
    if(l>1e-9)for(unsigned k=0;k<3;k++)v[k]/=l;
    return l;
}
/* The tail for the moves player fights with: Tetsujin / Kinjin on the drawn donor's TTT1 moveset
 * (Roger's, which Alex shares). Called by the renderer once per drawn frame, `parity` the order
 * table's buffer (it alternates at each new frame): the chain takes one step per new frame unless
 * the game is paused, then each segment gets its frame (rows of the rotation, x along it). Returns
 * the segment count, 0 for no tail. A spring towards the rest direction (carried by the root bone,
 * each segment bent half way back to it from the one before), damping, gravity, fixed lengths, not
 * under the floor (y = 0, y down), as Dark Resurrection's MOP springs move Mokujin's. */
int tekken3_ttt1_tail(unsigned player,unsigned parity) {
    if(player>1)return 0;
    struct Tail *t=&models[player].tail;
    uint32_t actor=tekken3_actor(player);
    if(!t->segments || !tekken3_ttt1_roster_enabled() || tekken3_guest_character(psx_mod_read_half(actor+0x18))<0 ||
       tekken3_guest_moveset(player)!=t->key){t->live=0;return 0;}
    const uint32_t m=actor+0x8f4+t->bone*68;
    double r[9],root[3],rest[3];
    for(unsigned i=0;i<9;i++)r[i]=(int16_t)psx_mod_read_half(m+i*2)/4096.0;
    for(unsigned i=0;i<3;i++) {
        root[i]=(int32_t)psx_mod_read_word(m+0x14+i*4)+r[i*3]*t->offset[0]+r[i*3+1]*t->offset[1]+r[i*3+2]*t->offset[2];
        rest[i]=r[i*3]*t->rest[0]+r[i*3+1]*t->rest[1]+r[i*3+2]*t->rest[2];
    }
    tail_norm(rest);
    double (*j)[3]=t->joint,(*l)[3]=t->last;
    unsigned n=t->segments;
    double far=0;
    for(unsigned s=0;s<n;s++)far+=t->seg[s].length;
    if(t->live) {
        double d[3]={j[1][0]-root[0],j[1][1]-root[1],j[1][2]-root[2]};
        if(tail_norm(d)>far)t->live=0;               /* a jump of the body (round start, throw): rest again */
    }
    if(!t->live) {
        for(unsigned i=0;i<3;i++)j[0][i]=root[i];
        for(unsigned s=0;s<n;s++)for(unsigned i=0;i<3;i++)j[s+1][i]=j[s][i]+rest[i]*t->seg[s].length;
        memcpy(l,j,sizeof t->joint);t->live=1;t->parity=parity;
    }
    int paused=psx_mod_read_word(TEKKEN3_PAUSED) || psx_mod_read_word(TEKKEN3_FIGHT_FREEZE);
    for(unsigned i=0;i<3;i++)j[0][i]=root[i];
    if(parity!=t->parity && !paused) {
        const double damping=t->damping/256.0,stiffness=t->stiffness/256.0,gravity=t->gravity/16.0;
        double dir[3]={rest[0],rest[1],rest[2]};
        for(unsigned s=1;s<=n;s++) {
            double v[3];
            for(unsigned i=0;i<3;i++){v[i]=(j[s][i]-l[s][i])*damping;l[s][i]=j[s][i];j[s][i]+=v[i];}
            j[s][1]+=gravity;
        }
        for(unsigned s=1;s<=n;s++) {
            const double len=t->seg[s-1].length;
            double want[3],d[3];
            for(unsigned i=0;i<3;i++)want[i]=dir[i]+rest[i];
            tail_norm(want);
            for(unsigned i=0;i<3;i++)j[s][i]+=(j[s-1][i]+want[i]*len-j[s][i])*stiffness;
            for(unsigned i=0;i<3;i++)d[i]=j[s][i]-j[s-1][i];
            if(tail_norm(d)<1e-6)for(unsigned i=0;i<3;i++)d[i]=want[i];
            for(unsigned i=0;i<3;i++)j[s][i]=j[s-1][i]+d[i]*len;
            if(j[s][1]>TAIL_FLOOR)j[s][1]=TAIL_FLOOR;
            for(unsigned i=0;i<3;i++)dir[i]=d[i];
        }
    }
    t->parity=parity;
    for(unsigned s=0;s<n;s++) {
        double x[3]={j[s+1][0]-j[s][0],j[s+1][1]-j[s][1],j[s+1][2]-j[s][2]},y[3],z[3];
        const double side[3]={r[0],r[3],r[6]};      /* the root bone's x axis */
        if(tail_norm(x)<1e-6)for(unsigned i=0;i<3;i++)x[i]=rest[i];
        z[0]=x[1]*side[2]-x[2]*side[1];z[1]=x[2]*side[0]-x[0]*side[2];z[2]=x[0]*side[1]-x[1]*side[0];
        if(tail_norm(z)<1e-6){z[0]=0;z[1]=0;z[2]=1;}
        y[0]=z[1]*x[2]-z[2]*x[1];y[1]=z[2]*x[0]-z[0]*x[2];y[2]=z[0]*x[1]-z[1]*x[0];
        for(unsigned i=0;i<3;i++){t->frame[s][i*3]=x[i];t->frame[s][i*3+1]=y[i];t->frame[s][i*3+2]=z[i];}
    }
    /* TEKKEN3_TAIL_LOG=N: the root, the tip, the lowest bone and the root bone's axes every N drawn frames (1: 30). */
    static int log=-1; static unsigned said[2],shown[2];
    if(log<0){const char *e=getenv("TEKKEN3_TAIL_LOG");log=e?(atoi(e)>0?atoi(e):30):0;}
    if(log && !shown[player]){shown[player]=1;fprintf(stderr,"TTT1 characters: P%u body 15 tail: moves key %u, %u segments\n",player+1,t->key,n);}
    if(log && ++said[player]%(unsigned)log==1%(unsigned)log) {
        fprintf(stderr,"tail P%u: root %.0f %.0f %.0f tip %.0f %.0f %.0f lowest bone y",player+1,
                root[0],root[1],root[2],j[n][0],j[n][1],j[n][2]);
        int32_t low=INT32_MIN;
        for(unsigned b=0;b<18;b++){int32_t y=(int32_t)psx_mod_read_word(actor+0x8f4+b*68+0x18);if(y>low)low=y;}
        fprintf(stderr," %d axes x %.2f %.2f %.2f y %.2f %.2f %.2f z %.2f %.2f %.2f",low,
                r[0],r[3],r[6],r[1],r[4],r[7],r[2],r[5],r[8]);
        fprintf(stderr,"\n");
    }
    return (int)n;
}
/* Segment s of player's tail as tekken3_ttt1_tail left it: its rotation (rows), joint, points,
 * corners and the GPU words of each quad's corners; returns the quad count. */
int tekken3_ttt1_tail_segment(unsigned player,unsigned s,double r[9],int32_t at[3],unsigned *count,
                              const int16_t (**points)[3],const unsigned char (**corners)[4],uint32_t words[][4],
                              const int16_t (**normals)[3]) {
    if(player>1)return 0;
    struct Tail *t=&models[player].tail;
    if(s>=t->segments || !t->live)return 0;
    const struct TailSegment *g=&t->seg[s];
    for(unsigned i=0;i<9;i++)r[i]=t->frame[s][i];
    for(unsigned i=0;i<3;i++)at[i]=(int32_t)lround(t->joint[s][i]);
    *count=g->points;*points=(const int16_t (*)[3])g->point;*corners=(const unsigned char (*)[4])g->corner;
    *normals=(const int16_t (*)[3])g->normal;
    for(unsigned q=0;q<g->quads;q++) {
        for(unsigned k=0;k<4;k++)words[q][k]=g->uv[q][k];
        material_words(player,t->material,words[q],4);
    }
    return (int)g->quads;
}
/* The hilt of player's blade for the moveset it fights with (TTT1 0x801042B0,
 * Unknown on Yoshimitsu's or Kunimitsu's moves): its hand bone, points and
 * corners, and the GPU words of each quad's corners (UV with palette or page),
 * else 0. */
int tekken3_ttt1_hilt(unsigned player,unsigned moveset,unsigned *bone,const int16_t (**points)[3],
                      const unsigned char (**corners)[4],uint32_t words[][4]) {
    if(player>1)return 0;
    GuestModel *m=&models[player];
    for(unsigned s=0;s<m->hilt_styles;s++) {
        if(m->hilt[s].moveset!=moveset)continue;
        *bone=m->hilt[s].bone;*points=(const int16_t (*)[3])m->hilt[s].point;
        *corners=(const unsigned char (*)[4])m->hilt_corner;
        for(unsigned q=0;q<HILT_QUADS;q++) {
            for(unsigned k=0;k<4;k++)words[q][k]=m->hilt_uv[q][k];
            material_words(player,m->hilt_material,words[q],4);
        }
        return HILT_QUADS;
    }
    return 0;
}
/* The costume (1, 2) whose hilt player's model loaded, 0 without one (anyone
 * but Unknown): Unknown's PS2 weapons of that costume (src/tekken3_ttt1_ps2_weapons.c). */
unsigned tekken3_ttt1_hilt_costume(unsigned player) {
    return player<2 && models[player].hilt_styles ? models[player].hilt_costume : 0;
}
/* The hand that holds the blade (0 the first, rows 13 / 14, bone 6; 1 the second,
 * rows 17 / 18, bone 10), which TTT1 closes on the hilt (0x80103064 asks the fist
 * of the hand that 0x801042B0 draws in), else -1. */
static int hilt_hand(unsigned player) {
    if(player>1 || !tekken3_guest_switches_on_button(player))return -1;
    GuestModel *m=&models[player];
    for(unsigned s=0;s<m->hilt_styles;s++)
        if(m->hilt[s].moveset==tekken3_guest_moveset(player))return m->hilt[s].bone==10?1:0;
    return -1;
}
/* Reads and checks a player's guest model, relocations and textures into
 * the host buffers. Returns 0 and leaves the buffers unusable on failure. */
static int read_model(unsigned player) {
    GuestModel *m=&models[player];
    const char *root=tekken3_ttt1_asset_root();
    if (!root || !*root) return 0;
    size_t reloc_bytes;
    /* The chosen costume's files, else costume 1's: a costume the importer
     * could not convert has none. */
    char model[32],relocs[32],textures[32];
    unsigned costume=m->costume+1;
    snprintf(model,sizeof model,"arcade-P%u.3dm",costume);
    FILE *probe=NULL;char path[4096];
    if(costume>1 && (snprintf(path,sizeof path,"%s/%s-%s",root,model_prefix(player),model)>=(int)sizeof path ||
                     !(probe=fopen(path,"rb")))) {
        fprintf(stderr,"%s model: no costume %u, costume 1 instead\n",name_for(player),costume);
        costume=1;snprintf(model,sizeof model,"arcade-P1.3dm");
    }
    if(probe)fclose(probe);
    snprintf(relocs,sizeof relocs,"arcade-P%u.relocs",costume);
    snprintf(textures,sizeof textures,"arcade-P%u.tim",costume);
    if (!(m->size=read_asset(player,root,model,m->file,sizeof(m->file))) ||
        !(reloc_bytes=read_asset(player,root,relocs,m->relocation,sizeof(m->relocation))) ||
        !(m->textures_size=read_asset(player,root,textures,m->textures,sizeof(m->textures)))) return 0;
    if (m->size%4 || reloc_bytes%4) return 0;
    m->reloc_count=(unsigned)(reloc_bytes/4);
    read_face(player,root,costume);
    read_shine(player);
    read_accessories(player,root,costume);
    read_semi(player,root,costume);
    read_beam(player,root,costume);
    read_hilt(player,root,costume);
    read_stick(player,root,costume);
    read_tail(player,root,costume);
    /* PS1 model converted by tools/ttt1_import.py: 27 rows. */
    if (tekken3_rd32(m->file)!=27 || tekken3_rd32(m->file+8)!=0x4b4d4433 || tekken3_rd32(m->file+16)!=0x5f8) return 0;
    m->first_block=tekken3_rd32(m->file+24); m->payload=tekken3_rd32(m->file+16);
    fprintf(stderr,"%s model: costume %u, %u B, m->textures %u B, %u relocations\n",
            name_for(player),costume,m->size,m->textures_size,m->reloc_count);
    TRACE("T1|model_bytes=%u|texture_bytes=%u|m->reloc_count=%u\n",
          m->size,m->textures_size,m->reloc_count);
    TRACE("T2|rows=%u|scale=%u|magic=%08X|word4=%08X\n",
          tekken3_rd32(m->file),tekken3_rd32(m->file+4),tekken3_rd32(m->file+8),tekken3_rd32(m->file+16));
    if(tracing()) for(unsigned r=0;r<30;r++) {
        const unsigned char *p=m->file+16+r*56;
        TRACE("T2row|row=%2u|w0=%08X|w1=%08X|w2=%08X|w3=%08X|w4=%08X|w5=%08X|"
              "w6=%08X|w7=%08X|w8=%08X|w9=%08X|w10=%08X|w11=%08X|w12=%08X|w13=%08X\n",
              r,tekken3_rd32(p),tekken3_rd32(p+4),tekken3_rd32(p+8),tekken3_rd32(p+12),tekken3_rd32(p+16),tekken3_rd32(p+20),tekken3_rd32(p+24),
              tekken3_rd32(p+28),tekken3_rd32(p+32),tekken3_rd32(p+36),tekken3_rd32(p+40),tekken3_rd32(p+44),tekken3_rd32(p+48),tekken3_rd32(p+52));
    }
    if(tracing()) {
        unsigned lo=0xffffffff,hi=0;
        for(unsigned i=0;i<m->reloc_count;i++){ if(m->relocation[i]<lo)lo=m->relocation[i];
                                             if(m->relocation[i]>hi)hi=m->relocation[i]; }
        TRACE("T3|reloc_count=%u|reloc_lo=%u|reloc_hi=%u\n",m->reloc_count,lo,hi);
    }
    for (unsigned i=0;i<m->reloc_count;i++) {
        uint32_t r=m->relocation[i];
        if ((r&3) || r>m->size-4 || tekken3_rd32(m->file+r)>=m->size) return 0;
    }
    return 1;
}
/* Copies the host model into guest memory with its pointers relocated. The
 * area is sized for the largest m->memory, so a switch rewrites it in place. */
static void install_model(unsigned player) {
    GuestModel *m=&models[player];
    for (unsigned i=0;i<m->size;i+=4) psx_mod_write_word(m->memory+i,tekken3_rd32(m->file+i));
    for (unsigned i=0;i<m->reloc_count;i++) {
        uint32_t r=m->relocation[i];
        psx_mod_write_word(m->memory+r,tekken3_rd32(m->file+r)+m->memory);
    }
    TRACE("T4|control=%08X|guest=%08X|arena0=%08X|arena1=%08X|model_bytes=%u\n",
          control,m->memory,arena[0],arena[1],m->size);
}
static void load_assets(void) {
    control=psx_mod_alloc_guest_memory(32,16);
    arena[0]=psx_mod_alloc_gpu_dma_memory(262144,16);
    arena[1]=psx_mod_alloc_gpu_dma_memory(262144,16);
    for(unsigned p=0;p<2;p++)models[p].memory=psx_mod_alloc_guest_memory(sizeof models[p].file,16);
    if (!control || !arena[0] || !arena[1] || !models[0].memory || !models[1].memory) { control=0; return; }
    fprintf(stderr,"TTT1 characters: control=%08X, models at %08X and %08X\n",control,models[0].memory,models[1].memory);
}
/* A player's guest changed at the selector, or none was read yet: the next
 * fight's Jin envelope of that player is replaced by the new model. A model
 * that fails its checks is reported and never matched; the staged catalogue
 * only holds imports that passed them. */
/* F36 (GH#204): the costume a CPU guest is drawn in, drawn among the costumes it has files for
 * (tekken3_cpu_guest_costume, the CPU COSTUME row); else the game's. Not in a cinematic. */
static unsigned guest_costume(unsigned p) {
    unsigned costume=tekken3_guest_costume(p),id=0;
    if(embu_model(p))return costume;
    /* The guest the player's identity follows (src/tekken3_ttt1_roster.c): the actor or the
     * loading choice may still hold the previous fighter for a few frames. */
    unsigned have=tekken3_guest_costume_files_for(p,&id);
    /* That guest is the fight's: the loading choice, or in the fight the actor (a Team Battle
     * member); not the previous fight's guest the identity keeps until the next one. */
    if(!have || (psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2)!=id &&
                 (tekken3_screen()!=TEKKEN3_SCREEN_FIGHT || tekken3_actor_half(p,TEKKEN3_ACTOR_ID)!=id)))return costume;
    int drawn=tekken3_cpu_guest_costume(p,id,have);
    return drawn<0?costume:(unsigned)drawn;
}
static void follow_models(void) {
    for(unsigned p=0;p<2;p++) {
        unsigned variant=0;
        int native=devil_jin[p] || jin_body(p)?-1:native_model_wanted(p,&variant);
        /* A native's costume is its variant: files P<variant + 1>; Jin's DR body its DR costume. */
        unsigned generation=devil_jin[p]?DEVIL_JIN_GENERATION:
                            native>=0?NATIVE_MODEL_GENERATION+(unsigned)native:tekken3_guest_generation(p),
                 costume=devil_jin[p]?0:jin_body(p)?jin_body_costume(p):native>=0?variant:guest_costume(p);
        if(!control || (models[p].generation==generation && models[p].costume==costume))continue;
        /* A native on its TTT1 moves keeps its own model, but the Embu's and
         * a cinematic's natives (F32 E5), since E6 one with a TTT1 model, and
         * Jin on his DR moves with his DR body. */
        if(tekken3_native_moves_id(p)<23 && !jin_body(p) &&
           !(native>=0 && (e6_on() || (e5_on() && (tekken3_screen()==TEKKEN3_SCREEN_EMBU || tekken3_cine_pending())))))continue;
        /* The same files as the model in place: a native of this player
         * left its TTT1 moves, which moves the generations, not the guest
         * (GH#89: the previous member's guest read again for a native). */
        if(models[p].first_block && models[p].costume==costume && !strcmp(models[p].prefix,model_prefix(p))) {
            models[p].generation=generation;continue;
        }
        /* F32 E5: a native changed in an actor the game did not load again
         * through a loading choice (Ogre's cutscene: Heihachi in the human's
         * actor) while its header still holds the previous model's rows: the
         * stock header back first, before those rows' memory is rewritten. */
        if(e5_on() && native>=0 && original_base[p] && models[p].first_block &&
           psx_mod_read_word(0x8009bd28u+p*4)==original_base[p] &&
           psx_mod_read_word(original_base[p]+24)==models[p].memory+models[p].first_block) {
            for(unsigned i=0;i<384;i++)psx_mod_write_word(original_base[p]+i*4,original_header[p][i]);
            fprintf(stderr,"%s model: P%u stock header back before another native's files\n",name_for(p),p+1);
        }
        models[p].generation=generation;models[p].costume=costume;
        /* original_base / original_header stay: they are Jin's stock header,
         * whatever the guest, and before_init needs them to put it back when
         * the game keeps the envelope loaded between two guests. */
        face_variant[p]=-1;shine_shown[p]=-1;face_state[p].expression=face_state[p].timer=0;
        if(read_model(p)){install_model(p);snprintf(models[p].prefix,sizeof models[p].prefix,"%s",model_prefix(p));}
        else {models[p].first_block=0;fprintf(stderr,"%s model: rejected\n",name_for(p));}
    }
}
/* Motion modes: 0 native, 1 neutral-only reference, 2 guest (its model in
 * Jin's envelope, its TTT1 moves), 4 native fighter on its TTT1 moves (its
 * own model and skeleton: tekken3_native_moves.c). */
static int native_moves_player(unsigned player) {
    unsigned id=tekken3_native_moves_id(player);
    /* Ogre's cutscene (state 8, phases 16 and 17) plays his T3 move
     * numbers: on his TTT1 alias table they fell to his stance, and he
     * stood in guard while Heihachi was lifted. */
    unsigned phase=tekken3_phase();
    /* Not on a cinematic of the engine, which holds phase 17 (a TTT
     * ending): its natives (King beside Armor King) play their poses
     * through the TTT1 decoder there. */
    if(tekken3_screen()==TEKKEN3_SCREEN_FIGHT && (phase==16 || phase==17) && !tekken3_cine_pending())return 0;
    return id<23 && tekken3_actor_half(player,TEKKEN3_ACTOR_ID)==id && !tekken3_jin_body_player(player);
}
unsigned tekken3_ttt1_player_motion_mode(unsigned player) {
    if(player<2 && control && psx_mod_read_byte(control)==1 && !initializing && native_moves_player(player))
        return 4;
    return player<2 && control && models[player].first_block && original_base[player] &&
        psx_mod_read_byte(control)==1 && !initializing && guest_player(player) &&
        psx_mod_read_word(0x8009bd28u+player*4)==original_base[player] &&
        psx_mod_read_word(original_base[player]+24)==models[player].memory+models[player].first_block
        ? (tekken3_devil_jin_player(player)?(tekken3_devil_jin_moves(player)?2u:3u):
           tekken3_jin_body_player(player)?2u:tekken3_ttt1_native_model_player(player)?3u:psx_mod_read_byte(control+12)) : 0;
}
unsigned tekken3_ttt1_motion_mode(void) {return tekken3_ttt1_player_motion_mode(0);}
static uint16_t half(const unsigned char *p) { return p[0] | (uint16_t)p[1]<<8; }
/* Player 2's band is VRAM rows 256..511, and its last rows hold palettes
 * at x 384..447: the HUD's in 504..511 (the round markers read theirs at
 * (400,508)), the loading screen's portraits' (502 for player 1, 503 for
 * player 2, x 256..511; kept from stage to stage, player 1's portrait lost
 * colours after a fight against a guest: a magenta band on Jin's face) and,
 * above them, the selector icons' (256, 480 + ID), which no screen reloads:
 * overwritten, the VS grid showed its portraits speckled after a fight.
 * Tiles of player 2 that reach band rows 224..255 therefore move to
 * x 960..1023, rows 0..255, a texture page that no arena reads or writes
 * during a fight (tools/ttt1_fight_vram_usage.py, the 15 arenas from round
 * intro to K.O.; Practice, Tekken Ball, Tekken Force too); every costume
 * fits. make_packets_native() points their faces there. x 800..863, used
 * before, is read by the arenas: the tiles spoiled their scenery.
 * Two 32-wide columns in the one page; both stop at row 224, where player
 * 1's command icons go (icon_tick: 35 wide, into the second column, B89);
 * every costume still fits (the second column's tallest, 176 rows). */
enum { BAND_ROWS=224, MOVE_X0=960, MOVE_Y0=0, MOVE_ICONS_Y=224, MOVE_MAX=32 };
typedef struct { unsigned bx,by,w,h,nx,ny,side; } MovedTile;     /* side: width taken beside it */
static MovedTile moved[2][MOVE_MAX];
static unsigned moved_count[2];
static void plan_moves(unsigned player) {
    moved_count[player]=0;
    if(player!=1)return;
    unsigned column_y[2]={MOVE_Y0,MOVE_Y0};
    for(unsigned o=0;o+8<models[player].textures_size;) {
        if(tekken3_rd32(models[player].textures+o)!=16)return;
        unsigned flags=tekken3_rd32(models[player].textures+o+4);o+=8;
        if(flags&8)o+=tekken3_rd32(models[player].textures+o);
        unsigned n=tekken3_rd32(models[player].textures+o);
        unsigned x=half(models[player].textures+o+4),y=half(models[player].textures+o+6);
        unsigned w=half(models[player].textures+o+8),h=half(models[player].textures+o+10);
        o+=n;
        if(x+w>128 || y+h>128 || x/64!=(x+w-1)/64)continue;
        unsigned by=y+(x>=64?128:0);
        if(by+h<=BAND_ROWS)continue;
        /* Shelf per column: tiles stack downwards; a column is 32 wide. */
        int placed=0;
        for(unsigned c=0;c<2 && !placed;c++) {
            if(w>32 || column_y[c]+h>MOVE_ICONS_Y || moved_count[player]>=MOVE_MAX)continue;
            moved[player][moved_count[player]++]=(MovedTile){x%64,by,w,h,MOVE_X0+c*32,column_y[c],0};
            column_y[c]+=h;placed=1;
        }
        /* A narrow tile with no room below (Paul's punch models, F32: two
         * 4 x 48 strips): beside a moved tile at least as tall, in the
         * column's width left of it. No guest gets here. */
        for(unsigned i=0;i<moved_count[player] && !placed && moved_count[player]<MOVE_MAX;i++) {
            MovedTile *t=&moved[player][i];
            unsigned column=MOVE_X0+(t->nx-MOVE_X0)/32*32,x0=t->nx+t->w+t->side;
            if(t->h<h || x0+w>column+32)continue;
            moved[player][moved_count[player]++]=(MovedTile){x%64,by,w,h,x0,t->ny,0};
            t->side+=w;placed=1;
        }
        if(!placed)fprintf(stderr,"%s model: no room to move the tile at (%u,%u) %ux%u off the HUD palettes\n",
                           name_for(player),x,y,w,h);
    }
}
static const MovedTile *moved_tile(unsigned player,unsigned bx,unsigned by,unsigned bx1,unsigned by1) {
    for(unsigned i=0;i<moved_count[player];i++) {
        const MovedTile *t=&moved[player][i];
        if(bx>=t->bx && bx1<t->bx+t->w && by>=t->by && by1<t->by+t->h)return t;
    }
    return NULL;
}
/* That page is free during a fight only: it is also the right half of the
 * selector's 8bpp icon sheet (page (896, 0)), where the stock fighters 0..15
 * and 20 have their icons (x 960..1023, y 0..255). Arcade's selector reloads
 * the sheet, but a Team Battle loads it once at the grid, then draws its
 * icons on every FIGHT screen, on the results and back on the grid: each
 * guest of the CPU's team left its tiles over them, worse fight after fight.
 * What lies under the two columns is kept when the tiles first go up, and
 * put back as soon as a screen other than the fight shows (a first icon
 * asked for, tekken3_ttt1_moved_tiles_hide, or three frames outside the
 * fight and loading states), except where something else wrote since. The
 * tiles go up again when the fight shows (state 8, phase 6 on). */
typedef struct { unsigned x,y,w,h; } MoveArea;
static const MoveArea move_areas[2]={{MOVE_X0,MOVE_Y0,32,MOVE_ICONS_Y-MOVE_Y0},{MOVE_X0+32,MOVE_Y0,32,MOVE_ICONS_Y-MOVE_Y0}};
static uint16_t move_under[2][32*256],move_written[2][32*256];
static int moved_up;
static void moved_save_under(void) {
    for(unsigned a=0;a<2;a++)gr_vram_transfer_out(move_areas[a].x,move_areas[a].y,move_areas[a].w,move_areas[a].h,move_under[a]);
}
static void moved_note_written(void) {
    for(unsigned a=0;a<2;a++)gr_vram_transfer_out(move_areas[a].x,move_areas[a].y,move_areas[a].w,move_areas[a].h,move_written[a]);
    moved_up=1;
}
void tekken3_ttt1_moved_tiles_hide(void) {
    if(!moved_up)return;
    static uint16_t now[32*256];
    for(unsigned a=0;a<2;a++) {
        gr_vram_transfer_out(move_areas[a].x,move_areas[a].y,move_areas[a].w,move_areas[a].h,now);
        for(unsigned i=0;i<move_areas[a].w*move_areas[a].h;i++)if(now[i]==move_written[a][i])now[i]=move_under[a][i];
        gr_vram_transfer_in(move_areas[a].x,move_areas[a].y,move_areas[a].w,move_areas[a].h,now);
    }
    moved_up=0;
}
/* The COMMAND LIST (Start in any fight) and COMBO TRAINING's row of inputs
 * draw their button and arrow icons from a sheet the game keeps in player 1's
 * texture band, VRAM (384..418, 224..255): buttons u 0..39, arrows
 * u 40..119, 4bpp, CLUTs x 768..1023, y 508..510 (COMBO TRAINING's
 * blue arrows read x 848); the Practice menu's QUICK ROLL triangles, up
 * u 120..129 and down u 130..139, v 224..239, CLUT (432, 504), (416, 504)
 * on the highlighted line: the sheet stopped at u 119 and they showed the
 * costume (B89). Every CLUT of rows 504..510 from x 384 (the menus' and the
 * HUD's) is let through: page 6 v 224..255 is this sheet for any of them.
 * Most guest costumes cover
 * it, and COMBO TRAINING shows the row while player 1 fights, so the sheet
 * cannot come back to its place. It is saved before player 1's costumes
 * land, copied to (960, 224), under player 2's moved tiles in the page no
 * fight uses (plan_moves), and the GPU reads the icons there while player 1
 * is a guest: same page row, so v does not move. (896, 288), used before, is
 * no arena's but is the common hit spark's texture (0x800766B4, table
 * 0x800279EC: (896, 256), 64 x 256 texels, CLUT (32, 503)): every hit drew
 * the icons in the spark's red. The spot is also part of the selector's
 * 8bpp icon sheet (page (896, 0), x 896..1023), which the selector does not
 * always reload (Start + Select reset from a fight, back to Arcade): what
 * lies under it is kept and put back as soon as the fight ends. Reserving
 * the area in the
 * costume fold instead costs every guest colours, and Kunimitsu no longer
 * fits at all. */
enum { ICON_X=384, ICON_Y=224, ICON_W=35, ICON_H=32, ICON_NX=MOVE_X0, ICON_NY=MOVE_ICONS_Y };
static uint16_t icon_sheet[ICON_W*ICON_H], icon_costume[ICON_W*ICON_H], icon_under[ICON_W*ICON_H];
static int icon_saved, icon_moved, icon_seen;
static void icon_release(void) {
    if(!icon_moved)return;
    psx_mod_gpu_texture_alias(0,0,0,0,0,0,0,0,0,0,0,0);
    gr_vram_transfer_in(ICON_NX,ICON_NY,ICON_W,ICON_H,icon_under);
    icon_moved=0;
}
/* The game puts its sheet back whole (35 x 32) at the modes menu; until then
 * the triangles' part is empty: in the attract (title, demo fights, Embu),
 * where guests fight as player 1 too. The sheet is therefore taken again
 * before each of player 1's costumes whenever the area no longer holds what
 * the last costume left there; a sheet kept from the attract had no
 * triangles (B89). A re-upload in the same fight finds the costume, and
 * keeps the sheet. */
static void icon_before_upload(unsigned player) {
    if(player!=0)return;
    icon_release();
    static uint16_t now[ICON_W*ICON_H];
    gr_vram_transfer_out(ICON_X,ICON_Y,ICON_W,ICON_H,now);
    if(!icon_seen || memcmp(now,icon_costume,sizeof now))memcpy(icon_sheet,now,sizeof now);
}
static void icon_after_upload(unsigned player) {
    if(player!=0)return;
    gr_vram_transfer_out(ICON_X,ICON_Y,ICON_W,ICON_H,icon_costume);
    icon_seen=1;
    icon_saved=memcmp(icon_sheet,icon_costume,sizeof icon_sheet)!=0;
}
/* Start + Select from the COMMAND LIST changes the state at once, but the list
 * is still drawn for a few frames: letting the alias go then shows the costume
 * under the icons (B02). The alias is kept for this many frames out of the
 * fight (TEKKEN3_ICON_HOLD overrides it); the reset takes ~70 frames to reach
 * the title, long before the selector needs the spot back. */
static unsigned icon_hold(void) {
    static unsigned v=~0u;
    if(v==~0u) {
        const char *e=getenv("TEKKEN3_ICON_HOLD");
        v=e?(unsigned)strtoul(e,NULL,10):8u;
    }
    return v;
}
/* The game is in state 8, phase 1, for a few frames between the selector and
 * the loading screen, and the selector still draws then: the spot is the
 * bottom of Bryan's and Heihachi's icons (u 128 and 160, v 198..255), which
 * showed the command icons after a fight with a guest as player 1 (B84). The
 * sheet goes up once the fight shows (phase 6 on, as moved_tick) and stays
 * for the rest of state 8. */
static void icon_tick(void) {
    static unsigned away;
    unsigned state=tekken3_screen();
    int fight=state==8 && (icon_moved || tekken3_phase()>=TEKKEN3_FIGHT_PHASE_READY);
    int on=icon_saved && fight && guest_player(0) && original_base[0];
    if(on || state==8)away=0;
    if(icon_moved && !on && state!=8 && guest_player(0) && ++away<=icon_hold())return;
    if(on && !icon_moved) {
        /* Rewritten at each fight: loading screens may use the spot. */
        gr_vram_transfer_out(ICON_NX,ICON_NY,ICON_W,ICON_H,icon_under);
        gr_vram_transfer_in(ICON_NX,ICON_NY,ICON_W,ICON_H,icon_sheet);
        psx_mod_gpu_texture_alias(1,ICON_X/64,0,ICON_Y,ICON_W*4-1,ICON_Y+ICON_H-1,384,504,1023,510,
                                  ICON_NX/64,ICON_NY-ICON_Y);
        icon_moved=1;
    } else if(!on)icon_release();
}
/* The COMMAND LIST itself: each player's list is a 0x1A0-byte buffer from
 * 0x800A3628 (one count byte, then "name\0command\0" pairs), filled from the
 * fighter's file, so a guest shows Jin's. tools/ttt1/movelist.py writes the
 * guest's own list, taken from the Tekken wiki, as <prefix>-movelist.bin; it
 * goes into the buffer whenever the buffer holds anything else, in every
 * mode's fights: each one fills the buffer from the fighter's file. */
enum { MOVELIST_BASE=0x800a3628u };
enum { MOVELIST_SIZE=0x1a0 };
static unsigned char movelist[2][MOVELIST_SIZE];
static size_t movelist_size[2];
static char movelist_prefix[2][64];
static int movelist_valid(const unsigned char *d, size_t n) {
    if(n<1 || n>MOVELIST_SIZE)return 0;
    size_t p=1;
    for(unsigned e=0;e<2u*d[0];e++) {
        while(p<n && d[p])p++;
        if(p++>=n)return 0;
    }
    return 1;
}
/* A native fighter on its TTT1 moves (mode 4) shows its TTT1 list too. */
static int native_ttt1(unsigned player){return tekken3_ttt1_player_motion_mode(player)==4;}
static void movelist_tick(unsigned player) {
    /* Devil Jin fights with Jin's native list; a native on its TTT1 moves
     * (mode 4) shows its TTT1 list. */
    if(tekken3_screen()!=TEKKEN3_SCREEN_FIGHT)return;
    if(!native_ttt1(player) && (!guest_player(player) || tekken3_ttt1_native_model_player(player) || !original_base[player]))return;
    /* The list of the moves in use: a donor's (Unknown's switch), else the
     * guest's own. */
    const char *prefix=tekken3_guest_moves_prefix_for(player);
    if(strcmp(prefix,movelist_prefix[player])) {
        snprintf(movelist_prefix[player],sizeof movelist_prefix[player],"%s",prefix);
        const char *root=tekken3_ttt1_asset_root();
        char path[4096];FILE *f=NULL;
        if(root && snprintf(path,sizeof path,"%s/%s-movelist.bin",root,prefix)<(int)sizeof path)f=fopen(path,"rb");
        if(f) {
            movelist_size[player]=fread(movelist[player],1,MOVELIST_SIZE,f);
            if(fgetc(f)!=EOF)movelist_size[player]=0;
            fclose(f);
        } else movelist_size[player]=root?read_asset(player,root,"movelist.bin",movelist[player],MOVELIST_SIZE):0;
        if(movelist_size[player] && !movelist_valid(movelist[player],movelist_size[player])) {
            fprintf(stderr,"%s: move list rejected\n",name_for(player));
            movelist_size[player]=0;
        } else if(movelist_size[player])
            fprintf(stderr,"%s: move list of %u entries\n",name_for(player),movelist[player][0]);
    }
    if(!movelist_size[player])return;
    uint32_t base=MOVELIST_BASE+player*MOVELIST_SIZE;
    size_t i=0;
    while(i<movelist_size[player] && psx_mod_read_byte(base+(uint32_t)i)==movelist[player][i])i++;
    if(i==movelist_size[player])return;
    for(i=0;i<movelist_size[player];i++)psx_mod_write_byte(base+(uint32_t)i,movelist[player][i]);
}
/* COMBO TRAINING (Practice). The Practice overlay keeps each character's
 * combos in a table at 0x800B25F8: 8 bytes per move-set key (first combo,
 * count), 20 keys, read through actor +0x16. A combo is 12 bytes: its inputs
 * (buttons, directions, frames; the demo plays them), the expected list
 * (halfword count, then move numbers, compared with actor +0xA0 as the player
 * attacks), the input count and the list's halfword count. Every guest has
 * key 23, past the table's end: the count read there is negative and the mode
 * stays shut.
 * tools/ttt1/combos.py writes <prefix>-combos.bin (u16 count; per combo u16
 * inputs, u16 moves, the inputs, the moves as guest graph indices). The table
 * is copied to guest memory with key 23 holding the combos of the COMBO
 * PLAYER's guest (Practice block +0x7B), moves rebased on that player's
 * graph, and the overlay's five readers are pointed at the copy. */
enum { COMBO_TABLE=0x800b25f8u };
enum { COMBO_STOCK_KEYS=20, COMBO_KEYS=24, COMBO_GUEST_KEY=23,
       COMBO_MAX=7, COMBO_INPUTS=50, COMBO_MOVES=48, COMBO_FILE=4096,
       COMBO_MEMORY=COMBO_KEYS*8+COMBO_MAX*12+COMBO_MAX*(COMBO_INPUTS*4+(COMBO_MOVES+1)*2+4) };
static const uint32_t combo_site[5][2]={{0x800b7954,0x800b7958},{0x800b79c8,0x800b79d0},
    {0x800b7b1c,0x800b7b24},{0x800b7b3c,0x800b7b40},{0x800b7fbc,0x800b7fc4}};
static unsigned char combo_file[2][COMBO_FILE];
static size_t combo_size[2];
static char combo_prefix[2][64];
static unsigned combo_generation[2];
static uint32_t combo_memory;
static int combos_valid(const unsigned char *d, size_t n) {
    if(n<2)return 0;
    unsigned count=d[0]|d[1]<<8;
    size_t p=2;
    if(count>COMBO_MAX)return 0;
    for(unsigned c=0;c<count;c++) {
        if(p+4>n)return 0;
        unsigned inputs=d[p]|d[p+1]<<8,moves=d[p+2]|d[p+3]<<8;
        if(!inputs || inputs>COMBO_INPUTS || !moves || moves>COMBO_MOVES)return 0;
        p+=4+inputs*4+moves*2;
    }
    return p==n;
}
/* The overlay's readers form the table's address with lui + addiu. */
static int combo_sites(uint32_t table) {
    for(unsigned i=0;i<5;i++) {
        uint32_t lui=psx_mod_read_word(combo_site[i][0]),add=psx_mod_read_word(combo_site[i][1]);
        if((lui&0xffe0ffff)!=(0x3c000000|((table+0x8000)>>16)) || (add&0xfc00ffff)!=(0x24000000|(table&0xffff)) ||
           (lui>>16&31)!=(add>>21&31))return 0;
    }
    return 1;
}
static void combo_point(uint32_t table) {
    for(unsigned i=0;i<5;i++) {
        uint32_t lui=psx_mod_read_word(combo_site[i][0]),add=psx_mod_read_word(combo_site[i][1]);
        psx_mod_write_code_word(combo_site[i][0],(lui&0xffff0000)|((table+0x8000)>>16));
        psx_mod_write_code_word(combo_site[i][1],(add&0xffff0000)|(table&0xffff));
    }
}
/* The combos of the moves in use, as Mokujin's follow the character T3 draws
 * for him: a donor's (Tetsujin's draw, Unknown's switch) from
 * <Guest>@<Donor>-combos.bin, else the guest's own. */
static void combo_load(unsigned player) {
    /* Devil Jin fights with Jin's native combos. */
    const char *prefix=(guest_player(player) && !tekken3_ttt1_native_model_player(player)) || native_ttt1(player)?
        tekken3_guest_moves_prefix_for(player):"";
    if(!strcmp(prefix,combo_prefix[player]))return;
    snprintf(combo_prefix[player],sizeof combo_prefix[player],"%s",prefix);
    combo_generation[player]++;
    const char *root=tekken3_ttt1_asset_root();
    char path[4096];FILE *f=NULL;
    combo_size[player]=0;
    if(*prefix && root && snprintf(path,sizeof path,"%s/%s-combos.bin",root,prefix)<(int)sizeof path &&
       (f=fopen(path,"rb"))) {
        combo_size[player]=fread(combo_file[player],1,COMBO_FILE,f);
        if(fgetc(f)!=EOF)combo_size[player]=0;
        fclose(f);
    } else if(*prefix && root)combo_size[player]=read_asset(player,root,"combos.bin",combo_file[player],COMBO_FILE);
    if(combo_size[player] && !combos_valid(combo_file[player],combo_size[player])) {
        fprintf(stderr,"%s: training combos rejected\n",tekken3_guest_name_for(player));
        combo_size[player]=0;
    } else if(combo_size[player])
        fprintf(stderr,"%s: %u training combos (%s)\n",tekken3_guest_name_for(player),combo_file[player][0],prefix);
}
/* The combos of `player`'s guest go under key 23, the one every guest
 * fights with; a native on its TTT1 moves keeps its own key, so its TTT1
 * combos go under that one, the others back to the overlay's own. */
static unsigned combo_key=COMBO_GUEST_KEY;
static void combo_install(int player) {
    uint32_t records=combo_memory+COMBO_KEYS*8,data=records+COMBO_MAX*12;
    for(unsigned i=0;i<COMBO_STOCK_KEYS*2;i++)
        psx_mod_write_word(combo_memory+i*4,psx_mod_read_word(COMBO_TABLE+i*4));
    combo_key=COMBO_GUEST_KEY;
    if(player>=0 && native_ttt1((unsigned)player)) {
        unsigned key=tekken3_actor_half((unsigned)player,TEKKEN3_ACTOR_MOVES);
        if(key<COMBO_STOCK_KEYS)combo_key=key;
    }
    unsigned count=0;
    if(player>=0 && combo_size[player]) {
        const unsigned char *d=combo_file[player];
        unsigned base=8192+(unsigned)player*4096;
        size_t p=2;
        count=d[0]|d[1]<<8;
        for(unsigned c=0;c<count;c++) {
            unsigned inputs=d[p]|d[p+1]<<8,moves=d[p+2]|d[p+3]<<8;
            uint32_t in=data,list=data+inputs*4;
            p+=4;
            for(unsigned i=0;i<inputs*4;i++)psx_mod_write_byte(in+i,d[p+i]);
            p+=inputs*4;
            psx_mod_write_half(list,(uint16_t)moves);
            for(unsigned i=0;i<moves;i++,p+=2)psx_mod_write_half(list+2+i*2,(uint16_t)(base+(d[p]|d[p+1]<<8)));
            psx_mod_write_word(records+c*12,in);
            psx_mod_write_word(records+c*12+4,list);
            psx_mod_write_word(records+c*12+8,inputs|(moves+1)<<16);
            data=(list+2+moves*2+3)&~3u;
        }
    }
    if(combo_key!=COMBO_GUEST_KEY) {                 /* key 23: none */
        psx_mod_write_word(combo_memory+COMBO_GUEST_KEY*8,records);
        psx_mod_write_word(combo_memory+COMBO_GUEST_KEY*8+4,0);
    }
    psx_mod_write_word(combo_memory+combo_key*8,records);
    psx_mod_write_word(combo_memory+combo_key*8+4,count);
}
/* The overlay shows a combo from copies: its inputs at 0x800B8C10 (the demo
 * and the icon row; last index at 0x800B8D48 + 4 * player), the demo cursor
 * at 0x800B8CD8, the log of the moves at 0x800B8CE0. It fills them when the
 * menu changes the combo number (0x800B515C: 0x800B744C, 0x800B7C24,
 * 0x800B7994; 50 inputs, 50 logged moves), never when the table changes. Do what it does there, for the
 * same number (Practice block +0x7C) in the new table, while COMBO TRAINING
 * is the mode (block +0x77 = 2). */
enum { COMBO_INPUT_COPY=0x800b8c10u, COMBO_LAST_INPUT=0x800b8d48u, COMBO_DELAY=0x800b8b4cu,
       COMBO_CURSOR=0x800b8cd8u, COMBO_LOG=0x800b8ce0u };
enum { COMBO_LOG_SIZE=50 };
static void combo_reshow(uint32_t block,unsigned player) {
    if(psx_mod_read_byte(block+0x77)!=2)return;
    uint32_t key=combo_memory+combo_key*8;
    unsigned count=psx_mod_read_word(key+4),number=psx_mod_read_byte(block+0x7c);
    if(count && number>=count)psx_mod_write_byte(block+0x7c,(uint8_t)(number=count-1));
    /* 0x800B744C */
    for(unsigned i=0;i<COMBO_LOG_SIZE;i++)
        psx_mod_write_word(COMBO_INPUT_COPY+i*4,psx_mod_read_word(COMBO_INPUT_COPY+i*4)&0x80000000u);
    psx_mod_write_word(COMBO_LAST_INPUT+player*4,0);
    psx_mod_write_word(COMBO_DELAY+player*4,30);
    /* 0x800B7C24, the last input index being 0 */
    psx_mod_write_word(COMBO_CURSOR,0);
    psx_mod_write_word(COMBO_CURSOR+4,psx_mod_read_word(COMBO_INPUT_COPY));
    psx_mod_write_word(COMBO_LOG,0);
    for(unsigned i=0;i<COMBO_LOG_SIZE;i++)psx_mod_write_half(COMBO_LOG+4+i*2,0);
    /* 0x800B7994 */
    unsigned inputs=0;
    if(count) {
        uint32_t record=psx_mod_read_word(key)+number*12,in=psx_mod_read_word(record);
        inputs=psx_mod_read_half(record+8);
        if(inputs>COMBO_LOG_SIZE)inputs=COMBO_LOG_SIZE;
        for(unsigned i=0;i<inputs;i++)psx_mod_write_word(COMBO_INPUT_COPY+i*4,psx_mod_read_word(in+i*4));
        if(inputs)psx_mod_write_word(COMBO_LAST_INPUT+player*4,inputs-1);
    }
    fprintf(stderr,"%s: COMBO TRAINING shows combo %u of the new moves\n",tekken3_guest_name_for(player),number+1);
}
static void combo_tick(void) {
    static int shown=-2;
    static unsigned shown_generation;
    if(tekken3_screen()!=TEKKEN3_SCREEN_FIGHT || psx_mod_read_byte(TEKKEN3_MODE)!=TEKKEN3_MODE_PRACTICE)return;
    if(!combo_memory && !(combo_memory=psx_mod_alloc_guest_memory(COMBO_MEMORY,16)))return;
    for(unsigned p=0;p<2;p++)combo_load(p);
    if(combo_sites(COMBO_TABLE)) {
        /* The overlay was (re)loaded: copy its table, keys 20..23 empty. */
        for(unsigned i=0;i<COMBO_STOCK_KEYS*2;i++)
            psx_mod_write_word(combo_memory+i*4,psx_mod_read_word(COMBO_TABLE+i*4));
        for(unsigned k=COMBO_STOCK_KEYS;k<COMBO_KEYS;k++) {
            psx_mod_write_word(combo_memory+k*8,combo_memory+COMBO_KEYS*8);
            psx_mod_write_word(combo_memory+k*8+4,0);
        }
        combo_point(combo_memory);
        shown=-2;
    } else if(!combo_sites(combo_memory))return;
    uint32_t block=psx_mod_read_word(0x800b8a2c);
    int player=-1;
    if(block>=0x80000000u && block<0x80200000u) {
        unsigned p=psx_mod_read_byte(block+0x7b)&1;
        if((guest_player(p) && !tekken3_ttt1_native_model_player(p)) || native_ttt1(p))player=(int)p;
    }
    unsigned generation=player>=0?combo_generation[player]:0;
    if(player!=shown || generation!=shown_generation) {
        combo_install(player);
        /* The same guest drew other moves (Unknown's switch, Tetsujin's
         * round): the combo on screen belongs to the old ones. */
        if(player>=0 && player==shown && block>=0x80000000u && block<0x80200000u)combo_reshow(block,(unsigned)player);
        shown=player;shown_generation=generation;
    }
}
/* ATTACK DATA (Practice): the label over a hit is drawn from the attacker's
 * hit code (actor +0x64, record +0x08), looked up among eight exact values
 * at 0x800B6598 (0x412 HIGH; 0x217, 0x31F, 0x51F MID; 0x10F LOW; 0x607,
 * 0x706 "!"; 0x800 none); any other code falls on HIGH. Guarding reads the
 * code's bits instead (0x80044AEC: victim +0x66, 0x10 standing guard, 0x08
 * crouching guard, against the code): TTT1's Air Inferno, 0x907, has
 * neither and cannot be guarded, yet showed HIGH. The lookup is replaced by
 * the same bits, which give the stock label for the eight codes: no posture
 * hit (bits 0..2) none, no guard bit "!", 0x08 alone LOW, both MID, 0x10
 * alone MID when it hits crouching (bit 0), else HIGH. Same registers out:
 * a0 x, v1 y, a3 code, a2 label (4: none), then back to 0x800B6648. */
enum { LABEL_SITE=0x800b6598u };
enum { LABEL_WORDS=19 };
static const uint32_t label_stock[LABEL_WORDS]={
    0x94640004,0x84670000,0x94630006,0x10e20028,0x00003021,0x28e20413,0x1040000e,0x24020217,0x10e2001e,
    0x28e20218,0x10400005,0x2402010f,0x10e20018,0x24020004,0x0802d993,0x00000000,0x2402031f,0x10e20015,
    0x24020004};
static const uint32_t label_bits[LABEL_WORDS]={
    0x94640004,   /* lhu  a0, 4(v1)          x */
    0x84670000,   /* lh   a3, 0(v1)          code */
    0x94630006,   /* lhu  v1, 6(v1)          y */
    0x30e20007,   /* andi v0, a3, 7          postures hit */
    0x1040000b,   /* beqz v0, none */
    0x30e20018,   /*  andi v0, a3, 0x18      guards that block it */
    0x1040000a,   /* beqz v0, done */
    0x24060003,   /*  li  a2, 3              "!" */
    0x24060008,   /* li   a2, 8 */
    0x10460007,   /* beq  v0, a2, done */
    0x24060002,   /*  li  a2, 2              LOW */
    0x24060018,   /* li   a2, 0x18 */
    0x10460004,   /* beq  v0, a2, done */
    0x24060001,   /*  li  a2, 1              MID */
    0x0802d977,   /* j    done */
    0x30e60001,   /*  andi a2, a3, 1         MID if it hits crouching, else HIGH */
    0x24060004,   /* none: li a2, 4 */
    0x0802d992,   /* done: j 0x800B6648 */
    0x00000000};
static void attack_label_tick(void) {
    if(tekken3_screen()!=TEKKEN3_SCREEN_FIGHT || psx_mod_read_byte(TEKKEN3_MODE)!=TEKKEN3_MODE_PRACTICE)return;
    for(unsigned i=0;i<LABEL_WORDS;i++)
        if(psx_mod_read_word(LABEL_SITE+i*4)!=label_stock[i])return;   /* patched, or not this overlay */
    for(unsigned i=0;i<LABEL_WORDS;i++)psx_mod_write_code_word(LABEL_SITE+i*4,label_bits[i]);
}
static void upload_textures_now(unsigned player);
static void upload_textures(unsigned player) {
    face_variant[player]=-1;shine_shown[player]=-1;
    icon_before_upload(player);
    if(player==1 && !moved_up)moved_save_under();
    upload_textures_now(player);
    if(player==1)moved_note_written();
    icon_after_upload(player);
}
/* Player 2's moved tiles again, after a screen put the icon sheet back. */
static void moved_show(void) {
    moved_save_under();
    shine_shown[1]=-1;    /* the tiles go back as imported: scroll them again */
    for(unsigned o=0;o+8<models[1].textures_size;) {
        if(tekken3_rd32(models[1].textures+o)!=16)break;
        unsigned flags=tekken3_rd32(models[1].textures+o+4);o+=8;
        if(flags&8)o+=tekken3_rd32(models[1].textures+o);
        unsigned n=tekken3_rd32(models[1].textures+o);
        unsigned x=half(models[1].textures+o+4),y=half(models[1].textures+o+6);
        unsigned w=half(models[1].textures+o+8),h=half(models[1].textures+o+10);
        const MovedTile *t=x+w>128 || y+h>128 || x/64!=(x+w-1)/64?NULL:
            moved_tile(1,x%64,y+(x>=64?128:0),x%64+w-1,y+(x>=64?128:0)+h-1);
        if(t)gr_vram_transfer_in(t->nx,t->ny,w,h,(const uint16_t*)(models[1].textures+o+12));
        o+=n;
    }
    moved_note_written();
}
/* The Embu (state 6) draws player 2's guest from the moved tiles too; no
 * Embu texture reads that page otherwise (only the stage, 512..703, and the
 * costume bands). Hidden there, Kunimitsu, Lee or Kazuya on player 2 lost
 * those tiles (B23). */
static int embu_guest_on(unsigned player);
static void moved_tick(void) {
    unsigned state=tekken3_screen();
    static unsigned away;
    away=state==8 || state==11 || (state==6 && embu_guest_on(1))?0:away+1;
    if(away>=3)tekken3_ttt1_moved_tiles_hide();
    if(!moved_up && moved_count[1] && state==8 && tekken3_phase()>=TEKKEN3_FIGHT_PHASE_READY &&
       !initializing && psx_mod_read_byte(control) && guest_player(1) && original_base[1] &&
       psx_mod_read_word(original_base[1]+24)==models[1].memory+models[1].first_block)
        moved_show();
}
static void upload_textures_now(unsigned player) {
    plan_moves(player);
    TRACE("T9start|player=%u|texture_bytes=%u\n",player+1,models[player].textures_size);
    for (unsigned o=0;o+8<models[player].textures_size;) {
        if (tekken3_rd32(models[player].textures+o)!=16) return;
        unsigned flags=tekken3_rd32(models[player].textures+o+4);o+=8;
        /* The palette precedes its pixels in the stream. Hold it back instead
         * of uploading straight away: a tile we end up skipping must not leave
         * its CLUT behind, or it overwrites the palette another tile is using
         * and the fighter comes out in one flat colour. */
        unsigned clut=0;
        if (flags&8) { clut=o; o+=tekken3_rd32(models[player].textures+o); }
        unsigned n=tekken3_rd32(models[player].textures+o);
        unsigned x=half(models[player].textures+o+4), y=half(models[player].textures+o+6);
        unsigned w=half(models[player].textures+o+8), h=half(models[player].textures+o+10);
        /* The donor's 128x128 texture space is FOLDED into a 64x256 VRAM band
         * per player: x 0..63 goes to y+0, x 64..127 to y+128. 128x128 and
         * 64x256 are both 16384 halfwords, so the fold is exactly full - there
         * is no room for a third band. A tile past x=128 would alias onto the
         * second band and shred the textures already there, which is what a
         * Kazuya fight looked like: blue garbage instead of a fighter.
         *
         * Skipping such a tile costs that patch of skin and nothing else.
         * Kazuya loses his toes and a cloth fringe; giving them a real home
         * needs either a repack of the donor atlas with its UVs rewritten, or
         * a separate VRAM allocation. */
        if (x+w>128 || y+h>128 || x/64!=(x+w-1)/64) {
            static int warned;
            if(!warned) {
                warned=1;
                fprintf(stderr,"%s model: texture tile at (%u,%u) %ux%u does not "
                        "fit the 128x128 costume fold; skipped to protect the rest\n",
                        name_for(player),x,y,w,h);
            }
            TRACE("T9|x=%3u|y=%3u|w=%3u|h=%3u|clut=%u|verdict=skip\n",x,y,w,h,clut?1:0);
            o+=n; continue;
        }
        TRACE("T9|x=%3u|y=%3u|w=%3u|h=%3u|clut=%u|verdict=ok\n",x,y,w,h,clut?1:0);
        if (clut)
            gr_vram_transfer_in(half(models[player].textures+clut+4),504+player*4+half(models[player].textures+clut+6),
                half(models[player].textures+clut+8),half(models[player].textures+clut+10),
                (const uint16_t*)(models[player].textures+clut+12));
        const MovedTile *t=moved_tile(player,x%64,y+(x>=64?128:0),x%64+w-1,y+(x>=64?128:0)+h-1);
        if(t)gr_vram_transfer_in(t->nx,t->ny,w,h,(const uint16_t*)(models[player].textures+o+12));
        else gr_vram_transfer_in(384+(x%64),player*256+y+(x>=64?128:0),
            w,h,(const uint16_t*)(models[player].textures+o+12));
        o+=n;
    }
}
/* Face expressions, as TTT1's 80104C64: expression e copies its image over the one
 * the model shows (0 puts that one back) and holds `duration` frames; then
 * 80105978 goes back to neutral for 1..255 frames at random, and to the costume's
 * blink expression (0x801949C0) for 3. TTT1's copies its images in VRAM; the
 * guest's are in the .tim. A move's properties start an expression
 * (tekken3_ttt1_combat.c); `advanced` is 0 when the game did not (pause).
 * `flag` 1 or 2: the move's record carries flag A or B (80105904: TTT1 record
 * +0x24 & 0x800, else +4 & 4 without +0x24 bit 22), which holds the costume's
 * expression for it (0x80194A40 / 0x80194AC0: eyes shut) 2 frames, every frame.
 * TEKKEN3_FACE_TRACE: a line on stderr each time the image shown changes. */
static void face_set(unsigned player,unsigned expression,unsigned duration) {
    face_state[player].timer=duration;
    /* An expression the costume lacks changes nothing, as 80104CE0. */
    if(expression<=models[player].face_count)face_state[player].expression=expression;
}
/* Puts the .tim pixels at `image` (w x h halfwords) over the costume band's image at
 * (x, y), where the band lies in VRAM (folded at x 64, a tile moved off the HUD's
 * palettes included); 0 if that image cannot be in the band. */
static int band_image_put(unsigned player,unsigned x,unsigned y,unsigned w,unsigned h,unsigned image) {
    if(x+w>128 || y+h>128 || x/64!=(x+w-1)/64)return 0;
    unsigned by=y+(x>=64?128:0);
    const MovedTile *t=moved_tile(player,x%64,by,x%64+w-1,by+h-1);
    gr_vram_transfer_in(t?t->nx+x%64-t->bx:384+x%64,t?t->ny+by-t->by:player*256+by,w,h,
                        (const uint16_t*)(models[player].textures+image));
    return 1;
}
void tekken3_ttt1_face_tick(unsigned player,int advanced,int expression,unsigned duration,unsigned flag) {
    GuestModel *m=&models[player];
    if(player>1 || !control || !m->face_image[0])return;
    /* A cinematic's `eyes` and `face` (src/tekken3_cine.c): closed is the
     * costume's blink image, held; open the plain face, or 0x100 + n its
     * expression n (Lee's smile, 3), without blinking. */
    int eyes=tekken3_cine_eyes(player);
    if(eyes>=0) {
        unsigned e=eyes>=0x100?(unsigned)eyes-0x100:eyes?m->face_blink:0;
        face_state[player].expression=e<=m->face_count?e:0; face_state[player].timer=0; advanced=0;
    }
    if(advanced) {
        static uint32_t seed=0x3039;
        if(expression>=0)face_set(player,(unsigned)expression,duration);
        if((flag==1 || flag==2) && m->face_flag[flag-1]<=FACE_MAX)face_set(player,m->face_flag[flag-1],2);
        if(face_state[player].timer)face_state[player].timer--;
        else if(face_state[player].expression) {
            seed=seed*0x41c64e6d+0x3039;
            face_set(player,0,((seed>>16)&0xfe)|1);
        } else face_set(player,m->face_blink,3);
    }
    unsigned e=face_state[player].expression;
    if(face_variant[player]==(int)e)return;
    if(!band_image_put(player,m->face_x,m->face_y,m->face_w,m->face_h,m->face_image[e]))return;
    /* B196: Jin's forehead follows, as in 80104C64 (the Omen's Devil mark). */
    if(m->brow_image[0])
        band_image_put(player,m->brow_x,m->brow_y,m->brow_w,m->brow_h,m->brow_image[e==m->brow_expression]);
    face_variant[player]=(int)e;
    { static int trace=-1; if(trace<0)trace=getenv("TEKKEN3_FACE_TRACE")!=NULL;
      if(trace)fprintf(stderr,"face P%u expression %u\n",player+1,e); }
}
/* F38: each frame TTT1 copies the tile back over itself from a spare copy,
 * turned by dx = ((-yaw >> 6) & 63) * w / 64 halfwords (stage camera +4: one
 * camera turn slides it one tile width) and dy = ((u8)root >> 2) * h / 64 rows
 * (fighter +0x22: the second channel of the animation's root offset, which is
 * the T3 actor's +0x26). Same camera struct in T3 (0x800A85C0, yaw at +4). The
 * spare copy is the .tim's own pixels; the result goes where the face tick
 * would write that tile (moved off the HUD palettes or not). */
void tekken3_ttt1_shine_tick(unsigned player) {
    GuestModel *m=&models[player];
    if(player>1 || !control || !m->shine_image[0])return;
    static int off=-1;
    if(off<0) { const char *e=getenv("TEKKEN3_F38_SHINE"); off=e && !strcmp(e,"0"); }
    if(off)return;
    int32_t yaw=(int32_t)psx_mod_read_word(0x800a85c4u);
    unsigned root=tekken3_actor_byte(player,0x26);
    unsigned a=(unsigned)(-yaw>>6)&63,b=root>>2;
    if(shine_shown[player]==(int)(a|b<<8))return;
    static uint16_t buffer[64*64];
    for(unsigned i=0;i<2;i++) {
        const ShineTile *s=&shine_tiles[i];
        unsigned dx=(a*s->w/64)&63,dy=b*s->h/64;
        const unsigned char *src=m->textures+m->shine_image[i];
        for(unsigned y=0;y<s->h;y++)
            for(unsigned x=0;x<s->w;x++)
                buffer[y*s->w+x]=half(src+2*(((y+dy)%s->h)*s->w+(x+dx)%s->w));
        unsigned by=s->y+(s->x>=64?128:0);
        const MovedTile *t=moved_tile(player,s->x%64,by,s->x%64+s->w-1,by+s->h-1);
        gr_vram_transfer_in(t?t->nx:384+s->x%64,t?t->ny:player*256+by,s->w,s->h,buffer);
    }
    shine_shown[player]=(int)(a|b<<8);
}
/* GPU words of a guest's textured corners: each UV (u | v << 8, in the costume
 * band) gets the palette (corner 0) or the page (corner 1) of its material
 * (palette | 0x8000 for 8 bits), in the player's band or on a tile moved off
 * the HUD palettes. */
static void material_words(unsigned player,unsigned mat,uint32_t *v,unsigned nv) {
    unsigned bx0=255,by0=255,bx1=0,by1=0,shift=mat&0x8000?1:2;  /* pixels per halfword: 2 (8bpp) or 4 */
    for(unsigned j=0;j<nv;j++) {
        unsigned bx=(v[j]&255)>>shift,by=v[j]>>8;
        if(bx<bx0)bx0=bx;if(bx>bx1)bx1=bx;if(by<by0)by0=by;if(by>by1)by1=by;
    }
    unsigned tpage=(mat&0x8000?0x86u:0x06u)+player*16;
    const MovedTile *t=moved_count[player]?moved_tile(player,bx0,by0,bx1,by1):NULL;
    if(t) {
        /* Same place inside the tile, in its new page. */
        for(unsigned j=0;j<nv;j++) {
            unsigned u=v[j]&255,row=v[j]>>8;
            unsigned nu=u-(t->bx<<shift)+((t->nx&63)<<shift),nv_=row-t->by+t->ny;
            v[j]=(nv_<<8)|nu;
        }
        tpage=(t->nx>>6)|(mat&0x8000?0x80u:0);
    }
    v[0]|=(0x7e00u+(mat&0x7fff)+player*256)<<16;
    if(nv>1)v[1]|=tpage<<16;
}
/* Template packets for the NATIVE renderer, from the PS1 texture block (word 2):
 * u16 offset of the UV table, u16 materials (palette | 0x8000 if 8-bit),
 * UVs already folded into the costume band. The engine writes the vertices,
 * colours and command itself; the model only supplies UV, palette and page. */
static uint32_t make_packets_native(uint32_t bundle,uint32_t out,unsigned player) {
    uint32_t m=psx_mod_read_word(bundle+16);
    uint32_t uv=m+psx_mod_read_half(m);
    uint32_t src=uv+psx_mod_read_half(uv);
    static const unsigned size[4]={32,40,40,52};
    static const unsigned opcode[4]={0x24,0x2c,0x34,0x3c};
    static const unsigned voff[4][4]={{12,20,28,0},{12,20,28,36},{12,24,36,0},{12,24,36,48}};
    for(unsigned kind=0;kind<4;kind++) {
        unsigned count=psx_mod_read_byte(src++),nv=(kind&1)?4:3;
        for(unsigned i=0;i<count;i++) {
            unsigned mat=psx_mod_read_half(m+2+psx_mod_read_byte(src++)*2);
            for(unsigned j=0;j<size[kind];j+=4) psx_mod_write_word(out+j,0);
            psx_mod_write_word(out+4,(opcode[kind]<<24)|0x808080);
            if(kind>=2) {
                psx_mod_write_word(out+16,0x808080);psx_mod_write_word(out+28,0x808080);
                if(nv==4) psx_mod_write_word(out+40,0x808080);
            }
            uint32_t v[4];
            for(unsigned j=0;j<nv;j++)v[j]=psx_mod_read_half(uv+2+psx_mod_read_byte(src++)*2);
            material_words(player,mat,v,nv);
            for(unsigned j=0;j<nv;j++)psx_mod_write_word(out+voff[kind][j],v[j]);
            out+=size[kind];
        }
    }
    return out;
}
static int32_t mul12(int32_t a,int32_t b) { return (a*b)>>12; }
static void accessory_rotation(uint32_t destination,uint32_t row) {
    int32_t s[3],c[3];
    for(unsigned i=0;i<3;i++) {
        unsigned angle=psx_mod_read_word(row+28+i*4);
        uint32_t table=TEKKEN3_SIN_TABLE+((angle>>3)&0x1ffe);
        s[i]=(int16_t)psx_mod_read_half(table);
        c[i]=(int16_t)psx_mod_read_half(table+0x800);
    }
    int32_t a=mul12(c[0],c[2]),b=mul12(c[0],s[2]);
    int32_t d=mul12(s[0],c[2]),e=mul12(s[0],s[2]);
    int32_t matrix[9]={mul12(c[1],c[2]),mul12(d,s[1])-b,e+mul12(a,s[1]),
        mul12(c[1],s[2]),a+mul12(e,s[1]),mul12(b,s[1])-d,
        -s[1],mul12(s[0],c[1]),mul12(c[0],c[1])};
    for(unsigned i=0;i<9;i++) psx_mod_write_half(destination+i*2,(uint16_t)matrix[i]);
}
/* The engine's own face expressions (0x800343C0, actor +4750/+4752) index
 * 0x800959CC by the actor's model: four bytes per model, byte 3 = -1 for no
 * expression. The stock table stops at model 51, so a guest's model 52 reads
 * the next table and queues a VRAM copy from nonsense - 36 x 4 pixels of
 * player 1's band landed at (44, 1), in the border above the fight. Guests
 * change expression through tekken3_ttt1_face_tick(), so drop the engine's queued
 * copy (0x800293BC) when it comes from that routine for a model past the
 * table: from both its paths, 0x80034478 and 0x800342DC (the latter queued
 * its copy at x 1068, y -32767: the strip at (44, 1) above the fight, the
 * rankings and SURVIVAL RESULTS). */
enum { FACE_TABLE_MODELS=52 };
/* Wings. Row 1 of a model (torso) may carry a table of poses (row word 13) that the engine
 * plays as wings: True Ogre's flap, a state machine in the per-fighter part update
 * (0x80034970) that runs only when the fighter's character is 20. The state lives in the
 * actor: +0x128A the trigger (set from the airborne flag, 0x80040784), +0x128B the position,
 * +0x128C the table (0: 0x80095888, poses 0..16 two steps a frame while airborne, falling a step
 * a frame otherwise; 1: 0x8009589C, 16..39), +0x128D the first-step flag. TTT1's Devil and Angel
 * flap the same way (one flap a jump, pose 1 to 36 in about 45 frames, back from 16 in 17,
 * measured on the arcade by tools/ttt1_hands.lua), and their model has the 37 poses, but a
 * guest's character is 23 and over, so the machine never ran. Run it after the engine's own
 * update for a guest whose row 1 has the table; the last pose repeats where the tables go past it.
 * Replays (B53): the KO replay plays back recorded fighters (0x8009BCA8 = 7 while recording, 1
 * during the replay; 0x8009BCB8 the frame recorded, a ring of 300; 0x8009BCBC the frame played, in
 * half frames: the replay runs at half speed), but not the airborne trigger: the machine sat at
 * rest and the wings froze through the slow motion. Keep the pose index of each recorded frame on
 * a tape of our own and play it back with the replay, leaving the machine's state untouched. */
enum { WING_TABLE_A=0x80095888u, WING_TABLE_B=0x8009589cu };
enum { WING_LAST=0xff };
enum { REPLAY_RECORDING=7, REPLAY_PLAYING=1, REPLAY_FRAMES=300 };
enum { REPLAY_RECORDED=0x8009bcb8u, REPLAY_PLAYED=0x8009bcbcu };
static uint8_t wing_tape[2][REPLAY_FRAMES];
static void wings_step(uint32_t actor,unsigned player);
static void wings_step(uint32_t actor,unsigned player) {
    uint32_t model=psx_mod_read_word(0x8009bd28+player*4);
    if(model<0x80000000u || model>=0x80200000u)return;
    /* The wings are the row whose table has the most poses (Angel's and Devil's: row 1; Devil
     * Jin's grafted ones: row 21): the hands' tables have 4 (17 before the remap). */
    uint32_t slot=0,table=0;
    unsigned poses=0;
    for(unsigned r=0;r<27;r++) {
        if(r==13 || r==17)continue;
        uint32_t row=model+24+56*r,tab=psx_mod_read_word(row+52);
        /* a guest's model data lives in the mods' memory (0x9F000000...), not in the game's RAM */
        if(!(tab>=0x80000000u && tab<0x80200000u) && !(tab>=0x9f000000u && tab<0x9f400000u))continue;
        unsigned n=1;                       /* leading distinct entries: the table then repeats pose 0 */
        uint32_t first=psx_mod_read_word(tab);
        while(n<47 && psx_mod_read_word(tab+n*4)!=first)n++;
        if(n>=24 && n>poses){poses=n;slot=row+48;table=tab;}
    }
    if(!poses)return;
    /* A cinematic's wing poses (src/tekken3_cine.c, "wings"): the pose itself, the machine left alone. */
    int cine_pose=tekken3_cine_wings(player);
    if(cine_pose>=0) {
        unsigned index=(unsigned)cine_pose<poses?(unsigned)cine_pose:poses-1;
        uint32_t pose=psx_mod_read_word(table+index*4);
        if(pose)psx_mod_write_word(slot,pose);
        return;
    }
    const uint32_t mode=psx_mod_read_word(TEKKEN3_REPLAY_STATE);
    if(mode==REPLAY_PLAYING) {
        unsigned index=wing_tape[player][(psx_mod_read_word(REPLAY_PLAYED)>>1)%REPLAY_FRAMES];
        if(index>=poses)index=poses-1;
        uint32_t pose=psx_mod_read_word(table+index*4);
        if(pose)psx_mod_write_word(slot,pose);
        return;
    }
    uint8_t flag=psx_mod_read_byte(actor+0x128a),pos=psx_mod_read_byte(actor+0x128b),
            state=psx_mod_read_byte(actor+0x128c),first_step=psx_mod_read_byte(actor+0x128d);
    if(state==0) {
        if(flag) {
            pos+=2;
            if(psx_mod_read_byte(WING_TABLE_A+pos)==WING_LAST){state=1;pos=0;first_step=1;}
        } else if(pos)pos--;
    } else if(state==1) {
        unsigned step=first_step?2:1;
        first_step=0;
        pos+=step;
        if(psx_mod_read_byte(WING_TABLE_B+pos)==WING_LAST) {
            if(flag)pos=0;
            else{pos=16;state=0;}
        }
    }
    psx_mod_write_byte(actor+0x128b,pos);psx_mod_write_byte(actor+0x128c,state);
    psx_mod_write_byte(actor+0x128d,first_step);
    unsigned index=psx_mod_read_byte((state?WING_TABLE_B:WING_TABLE_A)+pos);
    if(mode==REPLAY_RECORDING)
        wing_tape[player][psx_mod_read_word(REPLAY_RECORDED)%REPLAY_FRAMES]=(uint8_t)index;
    if(index>=poses)index=poses-1;
    uint32_t pose=psx_mod_read_word(table+index*4);
    if(pose)psx_mod_write_word(slot,pose);
}
/* Hand poses. Each frame the engine picks a pose index for each hand and calls
 * 0x80034844(slot, index, actor), which stores table[index] in the hand row's
 * position pointer (row word 12; word 13 is the table). Indices 0..3 run from open
 * hand to fist (tools/ttt1/model/convert.py hand_steps) and come from a gauge per
 * hand (actor +0x127C, +0x127E) that the move scripts and the stance rules drive; a
 * guest's model (52) gets one fixed stance from them, but each TTT1 character has
 * its own: a fist or an open hand kept, or a hand that closes on the attacks (the
 * guests.txt hands column, measured on the arcade by tools/ttt1_hands.lua). */
static void wings_step(uint32_t actor,unsigned player);
extern void __real_func_80034844(CPUState *cpu);
static unsigned hand_index(int16_t gauge) {
    if(gauge>=513)return (unsigned)(gauge-509);
    unsigned i=(unsigned)(gauge>>7);
    return i?i-1:0;
}
/* A cinematic asks for how closed a hand is (0 open .. 3 fist, src/tekken3_cine.c "hand"),
 * not for an index: the order of a table's first four poses is the model's own (Baek's
 * TTT1 table closes over 0..2 and its last pose is the most open; the natives measured
 * run from open to fist). Each pose is a position list: +4 its group count g, g bytes
 * (padded to 4), then the groups, each a vertex count and x y z pad halfwords around the
 * hand bone; the first group that has vertices is the hand's (later ones are not all
 * vertex lists: Kunimitsu's). The further its vertices from the bone on average, the more
 * open the hand. The pose whose closure (0 the table's most open .. 1 its tightest) is
 * nearest the level's is the one shown; measured once per table. */
static unsigned hand_epoch;         /* another model in place (a cinematic's `swap`): measured again */
static unsigned hand_pose(uint32_t table,int level) {
    static struct { uint32_t table; float closure[4]; int ok; } seen[16];
    static unsigned next,epoch;
    if(epoch!=hand_epoch) { epoch=hand_epoch; memset(seen,0,sizeof seen); }
    unsigned k=0;
    while(k<16 && seen[k].table!=table)k++;
    if(k==16) {
        k=next++%16; seen[k].table=table; seen[k].ok=1;
        float mean[4],lo=1e9f,hi=-1e9f;
        unsigned groups=0,count=0;
        for(int i=0;i<4;i++) {
            uint32_t p=psx_mod_read_word(table+4*i),n=0;
            groups=p?psx_mod_read_word(p+4):0;
            if(!groups || groups>16) { seen[k].ok=0; break; }
            p+=8+((groups+3)&~3u);
            double sum=0;
            for(unsigned g=0;g<groups;g++) {
                uint32_t c=psx_mod_read_word(p); p+=4;
                if(c>1024) { n=0; break; }
                for(uint32_t v=0;v<c;v++,p+=8) {
                    double x=(int16_t)psx_mod_read_half(p),y=(int16_t)psx_mod_read_half(p+2),z=(int16_t)psx_mod_read_half(p+4);
                    sum+=sqrt(x*x+y*y+z*z);
                }
                n+=c;
                if(n)break;        /* the hand's own vertices; later groups are not all vertex lists */
            }
            if(!n) { seen[k].ok=0; break; }
            count=n;
            mean[i]=(float)(sum/n); if(mean[i]<lo)lo=mean[i]; if(mean[i]>hi)hi=mean[i];
        }
        if(seen[k].ok && hi>lo) for(int i=0;i<4;i++)seen[k].closure[i]=(hi-mean[i])/(hi-lo);
        else seen[k].ok=0;
        if(seen[k].ok)
            fprintf(stderr,"Cine hand: table %08x (%u groups, %u vertices) closures %.2f %.2f %.2f %.2f\n",table,
                    groups,count,seen[k].closure[0],seen[k].closure[1],seen[k].closure[2],seen[k].closure[3]);
        else fprintf(stderr,"Cine hand: table %08x not measured, the level as the index\n",table);
    }
    if(!seen[k].ok)return (unsigned)level;
    unsigned best=0; float want=level/3.0f;
    for(unsigned i=1;i<4;i++) if(fabsf(seen[k].closure[i]-want)<fabsf(seen[k].closure[best]-want))best=i;
    return best;
}
/* A long pose table (a model built with one list per hand pose its DR moves ask for, <prefix>-hands.bin
 * version 3): entries 0..3 the native gauge's levels, 4..9 the native special poses, 10 + k the model's
 * k-th DR pose. The engine reads table[index] without a bound, so the table's length is taken from the
 * model itself: its entries are the relocated words that follow each other from its start. */
static unsigned hand_table_length(unsigned player,uint32_t table) {
    static struct { uint32_t table; unsigned generation,length; } seen[2][2];
    const GuestModel *m=&models[player];
    if(table<m->memory || table>=m->memory+m->size)return 0;
    unsigned k=seen[player][0].table==table?0:1;
    if(seen[player][k].table!=table || seen[player][k].generation!=m->generation) {
        unsigned n=0;
        for(;;n++) {
            uint32_t at=table-m->memory+4*n;
            unsigned i=0;
            while(i<m->reloc_count && m->relocation[i]!=at)i++;
            if(i==m->reloc_count)break;
        }
        seen[player][k].table=table;seen[player][k].generation=m->generation;seen[player][k].length=n;
    }
    return seen[player][k].length;
}
/* Where a position list keeps its own vertices (x y z pad halfwords each) and how long it is: head,
 * the two borrow groups (count, bytes padded to 4), the vertices, five groups of 9-bit fields three to
 * a word and one of 2-bit fields sixteen to a word (tools/ttt1/model/convert.py convert_positions). */
enum { FADE_LIST=1024, FADE_VERTICES=120 };
static int hand_list(uint32_t at,uint32_t *vertices,unsigned *count,unsigned *size) {
    uint32_t q=at+4;
    for(int g=0;g<2;g++) {
        uint32_t n=psx_mod_read_word(q);
        if(n>255)return 0;
        q+=4+((n+3)&~3u);
    }
    uint32_t n=psx_mod_read_word(q);
    if(!n || n>FADE_VERTICES)return 0;
    *vertices=q+4;*count=n;q+=4+8*n;
    for(int g=0;g<6;g++) {
        uint32_t c=psx_mod_read_word(q);
        if(c>255)return 0;
        q+=4+4*(g<5?(c+2)/3:(c+15)/16);
    }
    *size=q-at;
    return *size<=FADE_LIST;
}
/* DR blends a hand from the pose it had to the pose a move asks for over the frames the move gives
 * (1 to 50, most often 1, 15 or 20); TTT1 does the same offline with the 15 lists it stores between the
 * open hand and the fist. With one list per pose, the frames in between are made here: a list of the
 * model's own layout per player and hand, in the mods' memory, whose vertices go straight from where the
 * hand was when the pose was asked for to the list asked for; the row points at it while the fade lasts.
 * Called after the engine stored table[index] in the row. TEKKEN3_DR_HAND_FADE=0: the poses, no fade.
 * TEKKEN3_DR_HAND_TRACE: each call on stderr, with the furthest a coordinate went since the last one. */
typedef struct { uint32_t table,target; unsigned generation,request,count; int placed,fading;
                 int16_t from[FADE_VERTICES][3],now[FADE_VERTICES][3]; } HandFade;
static HandFade hand_fades[2][2];
static void hand_fade_reset(unsigned player,unsigned hand) {
    hand_fades[player][hand].placed=hand_fades[player][hand].fading=0;
    hand_fades[player][hand].target=0;
}
static void hand_fade(unsigned player,unsigned hand,uint32_t slot,uint32_t table,unsigned entry) {
    static uint32_t memory;
    static int off=-1,trace;
    if(off<0) { const char *e=getenv("TEKKEN3_DR_HAND_FADE"); off=e && !atoi(e); trace=getenv("TEKKEN3_DR_HAND_TRACE")!=NULL; }
    HandFade *f=&hand_fades[player][hand];
    uint32_t target=psx_mod_read_word(slot),vertices;
    unsigned age=0,request=0,count,size,length=tekken3_dr_hand_fade(player,hand,&age,&request);
    if(!target || !hand_list(target,&vertices,&count,&size)) { hand_fade_reset(player,hand); return; }
    if(f->table!=table || f->count!=count || f->generation!=models[player].generation) {
        hand_fade_reset(player,hand);          /* another model: its first pose comes as it is */
        f->table=table;f->count=count;f->generation=models[player].generation;
    }
    if(request!=f->request) {            /* another pose asked for: from the hand as it is now */
        f->request=request;
        f->fading=f->placed;
        if(f->fading)memcpy(f->from,f->now,sizeof f->from);
    }
    int moved=0,fading=f->fading && !off && age+1<length && (memory || (memory=psx_mod_alloc_guest_memory(4*FADE_LIST,16)));
    uint32_t list=memory+(player*2+hand)*FADE_LIST;
    if(fading && f->target!=target)for(unsigned i=0;i<size;i+=4)psx_mod_write_word(list+i,psx_mod_read_word(target+i));
    for(unsigned i=0;i<count;i++)for(unsigned k=0;k<3;k++) {
        int v=(int16_t)psx_mod_read_half(vertices+8*i+2*k);
        if(fading) {
            int a=f->from[i][k],d=(v-a)*(int)(age+1);
            v=a+(d>=0?d+(int)length/2:d-(int)length/2)/(int)length;
            psx_mod_write_half(list+(vertices-target)+8*i+2*k,(uint16_t)v);
        }
        if(f->placed && abs(v-f->now[i][k])>moved)moved=abs(v-f->now[i][k]);
        f->now[i][k]=(int16_t)v;
    }
    if(fading)psx_mod_write_word(slot,list);
    else f->fading=0;
    if(trace)fprintf(stderr,"DR hand: P%u hand %u entry %u request %u frame %u of %u %s moved %d\n",player+1,hand,entry,
                     request,age+1,length,fading?"fading":f->placed?"placed":"first",moved);
    f->target=target;f->placed=1;
}
void __wrap_func_80034844(CPUState *cpu) {
    uint32_t actor=cpu->gpr[6],slot=cpu->gpr[4];
    int wings=0,fade=-1;
    unsigned fade_player=0,fade_entry=0;
    if(actor==TEKKEN3_ACTOR0 || actor==TEKKEN3_ACTOR1) {
        unsigned player=actor!=TEKKEN3_ACTOR0;
        uint32_t model=psx_mod_read_word(0x8009bd28+player*4);
        /* The Embu's active model (0x800ADEC8 + 4 * side; 0x8009BD28 is 0 in state 6) for its
         * natives on their TTT1 models (F32 E5). */
        if(e5_on() && tekken3_screen()==TEKKEN3_SCREEN_EMBU && embu_native_drawn(player))
            model=psx_mod_read_word(0x800adec8+player*4);
        int hand=slot==model+24+56*13+48?0:slot==model+24+56*17+48?1:-1;
        int guest=psx_mod_read_half(actor+0x1c)>=FACE_TABLE_MODELS;
        if(hand>=0 && guest) {
            char grip=tekken3_guest_hand(psx_mod_read_half(actor+0x18),(unsigned)hand);
            if(grip=='F')cpu->gpr[5]=3;
            else if(grip=='O')cpu->gpr[5]=0;
            else if(grip=='D' && hand==0)   /* the other hand's gauge: this one follows the attacks too */
                cpu->gpr[5]=hand_index((int16_t)psx_mod_read_half(actor+0x127e));
            if(hilt_hand(player)==hand)cpu->gpr[5]=3;
        }
        /* F32 E4: a native on its TTT1 model. Kuma (11) and True Ogre (20) have their hand pose
         * elsewhere (0x80034970: Kuma's first hand is part 17, rows 18 and 19; True Ogre's one hand
         * part 19): on their TTT1 models the table is on row 19 / 21, outside the rows the converter
         * turns into Tekken 3's four steps (convert.py hand_steps): the cabinet's 17 poses, open to
         * fist, of which 0..3 barely close. Steps 0..3 take poses 0, 5, 11, 16 as hand_steps does.
         * True Ogre's wings (row 1): 37 poses, the T3 machine's tables go up to 39; past the last
         * the table goes back to pose 0 (wings folded for 3 frames): the last pose instead.
         * Law (1) and Lei (2) have a fifth PS1 pose (index 4: Law's guard, an open hand with the
         * fingers bent; measured between steps 1 and 2 of Lei's), which the converted table makes
         * pose 0, the flat open hand: step 1 instead. */
        if(e4_on() && tekken3_ttt1_native_model_player(player) && !tekken3_devil_jin_player(player) &&
           slot>=model+24+48 && (slot-model-24-48)%56==0) {
            unsigned id=psx_mod_read_half(actor+0x18),r=(slot-model-24-48)/56,n=cpu->gpr[5];
            uint32_t table=psx_mod_read_word(slot+4);
            if(table && n<4 && ((id==11 && r==19) || (id==20 && r==21)))cpu->gpr[5]=(n*16+1)/3;
            else if(table && n==4 && (id==1 || id==2) && (r==13 || r==17))cpu->gpr[5]=1;
            else if(table && id==20 && r==1 && n>0 && n<64) {
                uint32_t rest=psx_mod_read_word(table);
                while(n>0 && psx_mod_read_word(table+n*4)==rest)n--;
                cpu->gpr[5]=n;
            }
        }
        /* F32 E4 probe: the rows and pose indices the engine asks of a native on its TTT1 model. */
        static int probe=-1;
        if(probe<0)probe=getenv("TEKKEN3_F32_HAND_PROBE")!=NULL;
        if(probe && slot>=model+24+48 && (tekken3_ttt1_native_model_player(player) || !guest)) {
            static uint8_t seen[2][32][64];
            static uint32_t described[2][32];
            unsigned r=(slot-model-24-48)/56,n=cpu->gpr[5];
            int ttt1=tekken3_ttt1_native_model_player(player);
            uint32_t tab=psx_mod_read_word(slot+4);
            if((slot-model-24-48)%56==0 && r<32 && n<64 && !seen[player][r][n]) {
                seen[player][r][n]=1;
                fprintf(stderr,"F32 hand probe: P%u %s id %u row %u index %u table %08x entry %08x\n",player+1,
                        ttt1?"ttt1":"ps1",psx_mod_read_half(actor+0x18),r,n,tab,tab?psx_mod_read_word(tab+n*4):0);
            }
            /* The table once: each of its first 24 entries as the first index with the same pose. */
            if((slot-model-24-48)%56==0 && r<32 && tab && described[player][r]!=tab) {
                described[player][r]=tab;
                char line[320];int o=0;
                for(unsigned i=0;i<24 && o<200;i++) {
                    uint32_t e=psx_mod_read_word(tab+i*4);unsigned k=0;
                    while(k<i && psx_mod_read_word(tab+k*4)!=e)k++;
                    o+=snprintf(line+o,sizeof line-o," %u",k);
                }
                /* and the mean distance of the first group's vertices to the bone, entries 0..5
                 * (hand_pose's measure: the larger, the more open) */
                for(unsigned i=0;i<6 && o<240;i++) {
                    uint32_t p=psx_mod_read_word(tab+i*4),g=p?psx_mod_read_word(p+4):0;double sum=0;unsigned n=0;
                    if(g && g<=16) {
                        p+=8+((g+3)&~3u);
                        for(unsigned k=0;k<g && !n;k++) {
                            uint32_t c=psx_mod_read_word(p);p+=4;if(c>1024)break;
                            for(uint32_t v=0;v<c;v++,p+=8) {
                                double x=(int16_t)psx_mod_read_half(p),y=(int16_t)psx_mod_read_half(p+2),z=(int16_t)psx_mod_read_half(p+4);
                                sum+=sqrt(x*x+y*y+z*z);
                            }
                            n+=c;
                        }
                    }
                    o+=snprintf(line+o,sizeof line-o," %s%.0f",i?"":"| ",n?sum/n:-1.0);
                }
                fprintf(stderr,"F32 hand table: P%u %s id %u row %u:%s\n",player+1,ttt1?"ttt1":"ps1",
                        psx_mod_read_half(actor+0x18),r,line);
            }
        }
        /* A cinematic's hand steps (src/tekken3_cine.c, "hand"), on a hand with poses; else a DR
         * character's own, move by move (src/tekken3_dr_hands.c, <prefix>-hands.bin). */
        int step=hand>=0?tekken3_cine_hand(player,(unsigned)hand):-1,indexed=0,table_long=0;
        /* Jin on his DR moves with his DR body: his model has DR's hand poses too. */
        if(step<0 && hand>=0 && (guest || tekken3_jin_body_player(player))) {
            step=tekken3_dr_hand(player,(unsigned)hand);
            indexed=step>=0 && tekken3_dr_hand_indexed(player);   /* the model's pose itself, 0..16 */
        }
        uint32_t table=psx_mod_read_word(slot+4);
        if(indexed && tekken3_dr_hand_long(player)) {
            /* A long table: the index as it is, when the model has that entry (else the native gauge). */
            table_long=table && (unsigned)step<hand_table_length(player,table);
            if(!table_long)step=-1;
        }
        /* The PS1 converter keeps four hand levels (tools/ttt1/model/convert.py hand_steps: 0 open,
         * 3 the fist = pose 16, then pose 0 again): a pose index 0..16 past 3 drew the open hand
         * (Jin's DR guard, 2026-11-07; a DR stance claw since the 1.4.1 merge). Such a
         * table (its entry 4 is entry 0) takes the level nearest the pose. */
        else if(indexed && table && step>3 && psx_mod_read_word(table+16)==psx_mod_read_word(table))
            step=(step*3+8)/16;
        if(step>=0 && table)cpu->gpr[5]=indexed?(unsigned)step:hand_pose(table,step);
        if(table_long)fade=hand,fade_player=player,fade_entry=(unsigned)step;
        else if(hand>=0)hand_fade_reset(player,(unsigned)hand);
        /* once a frame for each guest and for Devil Jin: the engine updates the hands every frame,
         * and this leaf is not resumed from a continuation as the part update (0x80034970) is */
        wings=hand==1 && (guest || tekken3_devil_jin_player(player)) &&
              !psx_mod_read_word(TEKKEN3_PAUSED) && !psx_mod_read_word(TEKKEN3_FIGHT_FREEZE);
    }
    __real_func_80034844(cpu);
    if(fade>=0)hand_fade(fade_player,(unsigned)fade,slot,psx_mod_read_word(slot+4),fade_entry);
    if(wings)wings_step(actor,actor!=TEKKEN3_ACTOR0);
}
/* A native on its TTT1 model (F32 E4): Tekken 3's face is only open or shut (actor +0x1290,
 * 0x80034100 blinks at random and holds it shut on the moves that say so), copied from the PS1
 * band, which the TTT1 textures replaced. Every copy from those routines is dropped (the band's
 * player from its y: +0x100 for player 2).
 * B194 (GH#248): the arcade boards run one face machine for their own cast, Tekken 3's
 * (0x80193F90, table 0x801FE370) as TTT1's (80105978): a record with flag A (a hit reaction,
 * T3 record +0x24 bit 18) holds the costume's flag A expression (pain, open mouth), flag B
 * (+4 & 4 without bit 30) its flag B one (eyes shut), otherwise neutral and a random blink. The
 * PS1 kept two of these images and showed eyes shut for both flags. So a native on its TTT1
 * model runs the guests' machine (tekken3_ttt1_face_tick) with the .face of its costume; on TTT1
 * moves (mode 4) the combat tick drives it, the moves' expression properties included.
 * TEKKEN3_B194_FACES=0: the eyes only, as before (bench captures). */
enum { EYES_CLOSED=0x1290 };
enum { FACE_CODE_FIRST=0x80033d0cu, FACE_CODE_END=0x80034844u };
static int b194_faces(void) {
    static int on=-1;
    if(on<0) { const char *e=getenv("TEKKEN3_B194_FACES"); on=!(e && !strcmp(e,"0")); }
    return on;
}
static int native_face_ready(unsigned player) {
    return e4_on() && tekken3_ttt1_native_model_player(player) && !tekken3_devil_jin_player(player) &&
           (e5_on()?tekken3_ttt1_guest_skeleton(player):original_base[player]) && models[player].face_image[0];
}
/* For tekken3_ttt1_combat.c: a native on its TTT1 model whose face it drives on TTT1 moves. */
int tekken3_ttt1_native_faces(unsigned player) {return player<2 && b194_faces() && native_face_ready(player);}
/* Tekken 3's board also shows a cry (0x801A1C74, called by its move sound routine 0x801A104C):
 * when Paul, Law, Hwoarang or Xiaoyu shouts an attack cry (voice group 2, 0x2000 + n: the move's
 * own cry on its first frame, or the cry drawn at an attack's start), the face takes expression
 * 3 (Hwoarang: 5) for a time set by the cry. TTT1 dropped it (its voice routine no longer calls
 * the face). The PS1's twin of that routine is 80040EA0, which plays those two cries through
 * 80040C90 from 800410E8 and 800417F8; tekken3_ttt1_voices.c passes them here.
 * On TTT1 moves (mode 4, a design choice: TTT1 itself has no cry) the attack cries are mostly
 * in the moves' sound scripts (80041588), and 80040C90 gets the native's own cry index
 * (native_cry): the same table gives its face and time. tekken3_ttt1_combat.c takes it.
 * TEKKEN3_B194_CRIES=0: no cry. */
enum { CRY_MOVE_RETURN=0x800410f0, CRY_DRAWN_RETURN=0x80041800, CRY_SCRIPT_RETURN=0x80041590 };
static const struct { uint8_t character, expression, frames[9]; } face_cries[] = {
    {0, 3, {35, 90, 20, 40, 15, 120, 50, 60, 0}},          /* Paul */
    {1, 3, {15, 40, 15, 15, 15, 70, 50, 60, 0}},           /* Law */
    {6, 5, {20, 20, 20, 20, 20, 20, 30, 40, 80}},          /* Hwoarang */
    {7, 3, {20, 20, 50, 20, 15, 15, 50, 45, 0}},           /* Xiaoyu */
};
static int face_cry[2]={-1,-1};
static unsigned face_cry_frames[2];
void tekken3_ttt1_native_face_cry(unsigned player,unsigned character,unsigned command,uint32_t return_address) {
    static int on=-1;
    if(on<0) { const char *e=getenv("TEKKEN3_B194_CRIES"); on=!(e && !strcmp(e,"0")); }
    int ttt1_moves=player<2 && tekken3_ttt1_player_motion_mode(player)==4;
    if(!on || player>1 || command>>12!=2 || !tekken3_ttt1_native_faces(player) ||
       (return_address!=CRY_MOVE_RETURN && return_address!=CRY_DRAWN_RETURN &&
        !(ttt1_moves && return_address==CRY_SCRIPT_RETURN)))return;
    unsigned n=command&0xfff;
    for(unsigned i=0;i<sizeof face_cries/sizeof *face_cries;i++)
        if(face_cries[i].character==character && n<9 && face_cries[i].frames[n]) {
            face_cry[player]=face_cries[i].expression;face_cry_frames[player]=face_cries[i].frames[n];
            if(getenv("TEKKEN3_F32_HAND_PROBE"))
                fprintf(stderr,"B194 face: P%u cry %04X -> expression %u for %u frames\n",player+1,command,
                        face_cries[i].expression,face_cries[i].frames[n]);
        }
}
/* For tekken3_ttt1_combat.c on TTT1 moves: the cry kept since the last tick, -1 if none. */
int tekken3_ttt1_native_face_cry_take(unsigned player,unsigned *frames) {
    if(player>1 || face_cry[player]<0)return -1;
    int e=face_cry[player];face_cry[player]=-1;*frames=face_cry_frames[player];
    return e;
}
static void native_face_tick(unsigned player) {
    GuestModel *m=&models[player];
    if(!native_face_ready(player))return;
    const uint32_t actor=tekken3_actor(player);
    static int probe=-1,was[2]={-1,-1};
    if(probe<0)probe=getenv("TEKKEN3_F32_HAND_PROBE")!=NULL;
    if(!b194_faces()) {
        int closed=psx_mod_read_byte(actor+EYES_CLOSED)!=0;
        if(probe && was[player]!=closed)fprintf(stderr,"F32 face: P%u %s\n",player+1,closed?"shut":"open");
        was[player]=closed;
        face_state[player].expression=closed && m->face_blink<=m->face_count?m->face_blink:0;
        face_state[player].timer=0;
        tekken3_ttt1_face_tick(player,0,-1,0,0);
        return;
    }
    if(tekken3_ttt1_player_motion_mode(player)==4)return;     /* tekken3_ttt1_combat.c */
    /* The game advanced if the record or its frame changed (not in a pause); a cinematic holds
     * its record's frame and advances its own. */
    static uint32_t last_record[2];
    static unsigned last_frame[2];
    static int last_cine[2]={-1,-1};
    uint32_t record=psx_mod_read_word(actor+0x54);
    unsigned frame=psx_mod_read_half(actor+0x58);
    int advanced=record!=last_record[player] || frame!=last_frame[player];
    int cine=tekken3_cine_engine_frame();
    if(cine>=0 && cine!=last_cine[player])advanced=1;
    last_record[player]=record;last_frame[player]=frame;last_cine[player]=cine;
    unsigned flag=0;
    if(advanced && record>=0x80000000u && record<0x80200000u) {
        uint32_t bits=psx_mod_read_word(record+0x24);
        flag=bits&0x40000?1:(psx_mod_read_word(record+4)&4) && !(bits&0x40000000)?2:0;
    }
    int cry=advanced?face_cry[player]:-1;
    if(advanced)face_cry[player]=-1;
    tekken3_ttt1_face_tick(player,advanced,cry,cry>=0?face_cry_frames[player]:0,flag);
    if(probe && was[player]!=(int)face_state[player].expression)
        fprintf(stderr,"B194 face: P%u expression %u\n",player+1,face_state[player].expression);
    was[player]=(int)face_state[player].expression;
}
/* TEKKEN3_F32_HAND_PROBE: a native's face on TTT1 moves, logged as native_face_tick does
 * (tekken3_ttt1_combat.c calls it after its face tick). */
void tekken3_ttt1_native_face_probe(unsigned player) {
    static int probe=-1,was[2]={-1,-1};
    if(probe<0)probe=getenv("TEKKEN3_F32_HAND_PROBE")!=NULL;
    if(!probe || player>1)return;
    if(was[player]!=(int)face_state[player].expression)
        fprintf(stderr,"B194 face: P%u expression %u (TTT1 moves)\n",player+1,face_state[player].expression);
    was[player]=(int)face_state[player].expression;
}
extern void __real_func_800293BC(CPUState *cpu);
void __wrap_func_800293BC(CPUState *cpu) {
    if(e4_on() && (cpu->pc==0 || cpu->pc==0x800293bc) && cpu->gpr[31]>=FACE_CODE_FIRST && cpu->gpr[31]<FACE_CODE_END &&
       tekken3_ttt1_native_model_player((int16_t)cpu->gpr[6]>=256) &&
       !tekken3_devil_jin_player((int16_t)cpu->gpr[6]>=256)) {
        cpu->gpr[2]=0;cpu->pc=cpu->gpr[31];return;
    }
    if((cpu->pc==0 || cpu->pc==0x800293bc) &&
       (cpu->gpr[31]==0x80034478 || cpu->gpr[31]==0x800342dc)) {
        uint32_t actor=cpu->gpr[16];
        if((actor==TEKKEN3_ACTOR0 || actor==TEKKEN3_ACTOR1) &&
           (psx_mod_read_half(actor+0x1c)>=FACE_TABLE_MODELS ||
            tekken3_ttt1_native_model_player(actor!=TEKKEN3_ACTOR0) || tekken3_jin_body_player(actor!=TEKKEN3_ACTOR0))) {
            /* Jin's DR body too: the copy put T3 Jin's face images over its texture page. */
            cpu->gpr[2]=0;cpu->pc=cpu->gpr[31];return;
        }
    }
    __real_func_800293BC(cpu);
}
/* Tails, ears, loincloth, hair (B31). The native solver 0x80037CBC swings an accessory bone like a
 * spring. Its parameters are a 16-byte block per model and bone (table 0x8009623C, six bones 18..23
 * from model * 24), copied at load by 0x80037C58 to actor +0x136C + 4 * (bone - 18), with the bone's
 * rest angles at +0x129E + 8 * (bone - 18) (row words 7..9) and a first-frame flag at +0x1360 +
 * 2 * (bone - 18). King's tail (model 6) is three such bones. TTT1 keeps the table (0x8019D674 by
 * model slot, loaded by 0x801648E0, solved by 0x80163B68) with the same fields from +2 on; its +0
 * is a switch where T3 has an axis convention (table 0x80095D20), 1 for King's tail, which makes
 * Roger's tail follow the arcade's (term by term correlation 0.8 to 0.98). A guest's model is 52,
 * past the end of the T3 table, so its accessory bones were kept rigid below: the bones the arcade
 * swings get the arcade's block and the native solver runs. The blocks and the bone they go on come
 * from the arcade's table at import (F03, .acc, read_accessories()): the converter may put a TTT1
 * bone on another PS1 bone, or bake it into another part (rigid). +0 is set to 1, and the collision
 * mode (+12, 2 in TTT1 only) to 0: T3 reads mode 1 with its own tables. */
static uint32_t swing_block(unsigned player,unsigned bone) {
    static uint32_t blocks;              /* 2 players x 4 bones x 16 bytes */
    GuestModel *m=&models[player];
    if(bone<18 || bone>21 || !m->swings[bone-18])return 0;
    if(!blocks && !(blocks=psx_mod_alloc_guest_memory(2*4*16,16)))return 0;
    if(m->accessories_changed) {
        m->accessories_changed=0;
        for(unsigned i=0;i<4;i++)for(unsigned k=0;k<8;k++)
            psx_mod_write_half(blocks+(player*4+i)*16+k*2,(uint16_t)(k==0?1:k==6?0:m->accessory[i][k]));
    }
    return blocks+(player*4+bone-18)*16;
}
/* TTT1's accessory solver (0x80163B68) ported for the guests (F03): T3's (0x80037CBC) with what
 * TTT1 adds. Both aim the bone, from its rest rotation, at its tip: the bone's x axis scaled by +8
 * (length) in world space, on the floor at most (y >= 0), seen from the joint in the rest frame,
 * normalized, mixed with gravity in the air (+4 / +6 against a pull to the rest direction), as two
 * angles (atan2(-z, x), atan2(y, |xz|)). TTT1 adds: (1) the tip is smoothed over +2 frames (actor
 * +0x126C); (2) collision mode 2 (0x801642B8): the tip stays outside a cylinder of radius +22 around
 * the x axis of bone +14 through (0, +18, +20) in its frame (Michelle's braids, Ganryu's apron...);
 * (3) no sideways pull, where T3 adds +10 / 16 on x and z, but on King's stage the wind's (B126,
 * tekken3_ttt_stage_wind). The solver writes the bone's local rotation; the engine (0x8003B418) composes it. */
enum { ACC_LENGTH=4,ACC_SMOOTH=1,ACC_PULL=2,ACC_DAMP=3,ACC_GRAVITY=5,ACC_MODE=6,ACC_BONE=7,ACC_Y=9,ACC_Z=10,ACC_RADIUS=11,
       ACC_AIMED=3,ACC_AIM_DISTANCE=9 };
static int32_t accessory_tip[2][4][3];
static void read_matrix(uint32_t a,int32_t *m) { for(unsigned k=0;k<9;k++)m[k]=(int16_t)psx_mod_read_half(a+k*2); }
static void read_vector(uint32_t a,int64_t *v) { for(unsigned k=0;k<3;k++)v[k]=(int32_t)psx_mod_read_word(a+k*4); }
static void multiply(const int32_t *a,const int32_t *b,int32_t *o) {
    for(unsigned i=0;i<3;i++)for(unsigned j=0;j<3;j++)
        o[i*3+j]=(int32_t)(((int64_t)a[i*3]*b[j]+(int64_t)a[i*3+1]*b[3+j]+(int64_t)a[i*3+2]*b[6+j])>>12);
}
static void apply(const int32_t *m,const int64_t *v,int64_t *o) {
    int64_t r[3];
    for(unsigned i=0;i<3;i++)r[i]=(m[i*3]*v[0]+m[i*3+1]*v[1]+m[i*3+2]*v[2])>>12;
    memcpy(o,r,sizeof r);
}
static void rotation(int32_t x,int32_t y,int32_t z,int32_t *out) {     /* 0x8003A338 */
    int32_t s[3],c[3],angle[3]={x,y,z};
    for(unsigned i=0;i<3;i++) {
        uint32_t table=TEKKEN3_SIN_TABLE+(((uint32_t)angle[i]>>3)&0x1ffe);
        s[i]=(int16_t)psx_mod_read_half(table);c[i]=(int16_t)psx_mod_read_half(table+0x800);
    }
    int32_t a=mul12(c[0],c[2]),b=mul12(c[0],s[2]),d=mul12(s[0],c[2]),e=mul12(s[0],s[2]);
    int32_t m[9]={mul12(c[1],c[2]),mul12(d,s[1])-b,e+mul12(a,s[1]),mul12(c[1],s[2]),a+mul12(e,s[1]),
                  mul12(b,s[1])-d,-s[1],mul12(s[0],c[1]),mul12(c[0],c[1])};
    memcpy(out,m,sizeof m);
}
static int32_t lo32(int64_t a,int64_t b) { return (int32_t)(uint32_t)((uint64_t)a*(uint64_t)b); }
static int32_t sra12(int32_t x) { return (x<0?x+0xfff:x)>>12; }
static int32_t angle4096(double y,double x) { return (int32_t)lround(atan2(y,x)*2048.0/3.14159265358979323846); }
/* Mode 1 (accessory_bound_target, 0x80164160): the direction, in the rest frame, from the joint to
 * the point +16..+20 of bone +14 (Heihachi's coat tail: a point of his thigh), as yaw and pitch. */
static void bound_direction(uint32_t actor,const int16_t *k,const int64_t *joint,const int32_t *inverse,
                            int32_t *yaw,int32_t *pitch) {
    const uint32_t other=actor+0x8f4+k[ACC_BONE]*68;
    int32_t m[9];int64_t p[3]={k[ACC_BONE+1],k[ACC_Y],k[ACC_Z]},t[3];
    read_matrix(other,m);apply(m,p,p);read_vector(other+0x14,t);
    for(unsigned n=0;n<3;n++)p[n]+=t[n]-joint[n];
    apply(inverse,p,p);
    *yaw=angle4096(-(double)p[2],(double)p[0]);
    *pitch=angle4096((double)p[1],sqrt((double)p[0]*p[0]+(double)p[2]*p[2]));
}
/* Mode 3 (the .acc's, tools/ttt1/accessories.py AIMED): the arcade aims one bone by hand, the front
 * panel of Anna's LP and LK dresses (0x80163B68 for model slots 0x24 / 0x25 and its second bone,
 * accessory_target_dir_compute 0x8016470C). After the spring, the bone points at the point +18 units
 * from the joint of bone +14 towards the joint of bone +16, seen from its own joint in the rest frame
 * (nothing changes when those joints are closer than +18 units); then its yaw is at least 0x1000 and
 * its pitch is turned back by 0x4000 when that point is behind. TEKKEN3_B195=0: the spring alone, as before. */
static int aim_off(void) {
    static int off=-1;
    if(off<0){const char *e=getenv("TEKKEN3_B195");off=e && !strcmp(e,"0");}
    return off;
}
static void aim_between(uint32_t actor,uint32_t record,const int16_t *k,const int32_t *inverse,int64_t *v) {
    int64_t from[3],to[3],own[3],d[3],p[3];
    read_vector(actor+0x8f4+k[ACC_BONE]*68+0x14,from);read_vector(actor+0x8f4+k[ACC_BONE+1]*68+0x14,to);
    read_vector(record+0x14,own);
    for(unsigned n=0;n<3;n++)d[n]=to[n]-from[n];
    int32_t square=(int32_t)(uint32_t)(d[0]*d[0]+d[1]*d[1]+d[2]*d[2]);
    if(square<=(int32_t)k[ACC_AIM_DISTANCE]*k[ACC_AIM_DISTANCE]-1)return;     /* 0x18FFF for 0x140 */
    int64_t length=(int64_t)sqrt((double)square);
    if(!length)length=1;
    for(unsigned n=0;n<3;n++)p[n]=d[n]*k[ACC_AIM_DISTANCE]/length+from[n]-own[n];
    apply(inverse,p,v);
}
static void solve_accessory(uint32_t actor,unsigned player,unsigned bone,const int16_t *k) {
    const unsigned i=bone-18;
    const uint32_t out=actor+0xf74+bone*32,record=actor+TEKKEN3_ACTOR_BONES+bone*TEKKEN3_BONE_SIZE,parent=psx_mod_read_word(record+0x40);
    if(psx_mod_read_word(TEKKEN3_PAUSED) || psx_mod_read_word(TEKKEN3_FIGHT_FREEZE))return;     /* paused: as T3 */
    int32_t rest[9],world_parent[9],world_rest[9],inverse[9],world[9],turn[9],local[9];
    rotation((int16_t)psx_mod_read_half(actor+0x129e + i*8),(int16_t)psx_mod_read_half(actor+0x12a0+i*8),
             (int16_t)psx_mod_read_half(actor+0x12a2+i*8),rest);
    if(!psx_mod_read_half(actor+0x1360+i*2)) {                    /* first frame: the rest pose */
        psx_mod_write_half(actor+0x1360+i*2,1);
        for(unsigned n=0;n<9;n++)psx_mod_write_half(out+n*2,(uint16_t)rest[n]);
        accessory_tip[player][i][0]=INT32_MIN;
        return;
    }
    read_matrix(parent,world_parent);multiply(world_parent,rest,world_rest);
    for(unsigned r=0;r<3;r++)for(unsigned c=0;c<3;c++)inverse[r*3+c]=world_rest[c*3+r];
    read_matrix(record,world);
    int64_t tip[3]={k[ACC_LENGTH],0,0},joint[3],offset[3],t[3];
    apply(world,tip,tip);read_vector(record+0x14,t);for(unsigned n=0;n<3;n++)tip[n]+=t[n];
    int32_t *smooth=accessory_tip[player][i];
    if(smooth[0]==INT32_MIN)for(unsigned n=0;n<3;n++)smooth[n]=(int32_t)tip[n];
    if(k[ACC_SMOOTH]>1)for(unsigned n=0;n<3;n++)
        tip[n]=smooth[n]=(int32_t)(((int64_t)smooth[n]*(k[ACC_SMOOTH]-1)+tip[n])/k[ACC_SMOOTH]);
    for(unsigned n=0;n<3;n++)offset[n]=(int16_t)psx_mod_read_half(out+0x14+n*4);
    apply(world_parent,offset,joint);read_vector(parent+0x14,t);for(unsigned n=0;n<3;n++)joint[n]+=t[n];
    int air=tip[1]<0;
    if(!air)tip[1]=0;
    int64_t d[3]={tip[0]-joint[0],tip[1]-joint[1],tip[2]-joint[2]},g[3]={0,0,0},v[3];
    apply(inverse,d,d);
    double length=sqrt((double)d[0]*d[0]+(double)d[1]*d[1]+(double)d[2]*d[2]);
    for(unsigned n=0;n<3;n++)d[n]=length>0?(int64_t)(d[n]*4096.0/length):0;
    if(air) {
        int64_t pull[3]={0,(0x100-k[ACC_GRAVITY])<<4,0};
        int wind[2];
        if(tekken3_ttt_stage_wind(wind)) {        /* B126: stage 11's wind, sideways */
            pull[0]=(int16_t)(wind[0]*k[ACC_GRAVITY]/256);pull[2]=(int16_t)(wind[1]*k[ACC_GRAVITY]/256);
        }
        apply(inverse,pull,g);
    }
    for(unsigned n=0;n<3;n++)v[n]=(d[n]*k[ACC_PULL]+g[n]*k[ACC_DAMP])/256;
    v[0]+=(0x100-k[ACC_PULL]-k[ACC_DAMP])<<4;
    if(k[ACC_MODE]==2 && k[ACC_BONE]<18) {                       /* 0x801642B8 */
        const uint32_t other=actor+0x8f4+k[ACC_BONE]*68;
        int32_t m[9];read_matrix(other,m);
        int64_t c0[3]={0,(int64_t)k[ACC_Y]<<12,(int64_t)k[ACC_Z]<<12},c1[3]={4096,c0[1],c0[2]},a[3],b[3],q[3],e[3];
        apply(m,c0,c0);apply(m,c1,c1);read_vector(other+0x14,t);
        for(unsigned n=0;n<3;n++){c0[n]+=(t[n]-joint[n])*4096;c1[n]+=(t[n]-joint[n])*4096;}
        apply(inverse,c0,c0);apply(inverse,c1,c1);
        /* In 32 bits as the arcade (mflo, addu): A.B overflows for a far tip. */
        for(unsigned n=0;n<3;n++){a[n]=(int32_t)((uint32_t)c0[n]-lo32(v[n],k[ACC_LENGTH]));b[n]=(int32_t)((uint32_t)c1[n]-(uint32_t)c0[n]);}
        int64_t along=sra12((int32_t)((uint32_t)lo32(a[0],b[0])+(uint32_t)lo32(a[1],b[1])+(uint32_t)lo32(a[2],b[2]))),distance2;
        uint32_t sum=0;
        for(unsigned n=0;n<3;n++){q[n]=sra12((int32_t)((uint32_t)c0[n]-(uint32_t)sra12(lo32(b[n],along))));
                                  e[n]=sra12(lo32(v[n],k[ACC_LENGTH]))-q[n];sum+=(uint32_t)lo32(e[n],e[n]);}
        distance2=(int32_t)sum;
        int64_t radius=k[ACC_RADIUS];
        if(distance2<lo32(radius,radius)) {
            int64_t distance=(int64_t)sqrt((double)distance2);
            if(!distance)distance=1;
            for(unsigned n=0;n<3;n++)v[n]=e[n]*radius/distance+q[n];
        }
    }
    const int aimed=k[ACC_MODE]==ACC_AIMED && k[ACC_BONE]<18 && k[ACC_BONE+1]<18;
    if(aimed && !aim_off())aim_between(actor,record,k,inverse,v);
    int32_t yaw=angle4096(-(double)v[2],(double)v[0]);
    int32_t pitch=angle4096((double)v[1],sqrt((double)v[0]*v[0]+(double)v[2]*v[2]));
    const signed char *w=models[player].bound[i];
    if(k[ACC_MODE]==1 && k[ACC_BONE]<18 && (w[0] || w[1])) {      /* 0x80163B68, mode 1 */
        int32_t bound_yaw,bound_pitch;
        bound_direction(actor,k,joint,inverse,&bound_yaw,&bound_pitch);
        if(w[1]*yaw+w[0]*pitch > w[1]*bound_yaw+w[0]*bound_pitch){yaw=bound_yaw;pitch=bound_pitch;}
    }
    yaw<<=4;pitch<<=4;
    if(aimed && !aim_off()) {                                     /* 0x80163B68, Anna's panel */
        if(v[0]<0)pitch-=0x4000;
        if((int16_t)yaw<0x1000)yaw=0x1000;
    }
    rotation(0,yaw,pitch,turn);
    multiply(rest,turn,local);
    for(unsigned n=0;n<9;n++)psx_mod_write_half(out+n*2,(uint16_t)local[n]);
}
extern void __real_func_80037CBC(CPUState *cpu);
void __wrap_func_80037CBC(CPUState *cpu) {
    /* The native accessory solver initializes its angles from Jin's empty
     * accessory slots and overwrites our matrices on the next frame: a guest's
     * accessory bones take their own rest rotation, and those the arcade swings
     * (swing_block above) their own parameters before the solver runs. */
    if(cpu->pc==0 || cpu->pc==0x80037cbc) {
        uint32_t actor=cpu->gpr[4];unsigned bone=cpu->gpr[5];
        for(unsigned p=0;p<2;p++) if(actor==0x800a9228+p*0x188c &&
                bone>=18 && bone<=23 &&
                tekken3_ttt1_guest_skeleton(p)) {
            const uint32_t skeleton=tekken3_ttt1_guest_skeleton(p);
            unsigned row=psx_mod_read_byte(0x8001a05c+bone);
            /* One-off diagnostic: is the native accessory solver really
             * redirected for this guest, and on which bones? */
            if(getenv("TEKKEN3_GUEST_ACC")) {
                static int said[2][32];
                if(bone<32 && !said[p][bone]) { said[p][bone]=1;
                    uint32_t r=skeleton+24+row*56;
                    fprintf(stderr,"%s model: accessory P%u bone %u -> row %u; "
                            "angles %08X %08X %08X\n",name_for(p),p+1,bone,row,
                            psx_mod_read_word(r+28),psx_mod_read_word(r+32),psx_mod_read_word(r+36)); }
            }
            uint32_t block=swing_block(p,bone);
            if(block) {
                unsigned i=bone-18;
                if(psx_mod_read_word(actor+0x136c+i*4)!=block) {
                    psx_mod_write_word(actor+0x136c+i*4,block);
                    psx_mod_write_half(actor+0x1360+i*2,0);       /* first frame: the rest pose */
                }
                for(unsigned k=0;k<3;k++)
                    psx_mod_write_half(actor+0x129e + i*8+k*2,(uint16_t)psx_mod_read_word(skeleton+24+row*56+28+k*4));
                /* TEKKEN3_ACCESSORIES=native: T3's solver on the arcade's blocks (no
                 * smoothing, collision or sideways pull), for comparison. */
                static int native=-1;
                if(native<0){const char *e=getenv("TEKKEN3_ACCESSORIES");native=e && !strcmp(e,"native");}
                if(native)break;
                solve_accessory(actor,p,bone,models[p].accessory[i]);
                cpu->pc=cpu->gpr[31];return;
            }
            accessory_rotation(actor+0xf74+bone*32,skeleton+24+row*56);
            cpu->pc=cpu->gpr[31];return;
        }
    }
    __real_func_80037CBC(cpu);
}
static void rebuild_packets(uint32_t base,unsigned player) {
    plan_moves(player);
    const uint32_t actor=tekken3_actor(player);
    /* The arena's two halves in turn: a rebuild while the game is drawing
     * (the Embu changes guests mid-scene) must not rewrite packets that the
     * frame being drawn still links. A guest takes about 70 KB. */
    const uint32_t start=arena[player]+arena_half[player]*131072;
    arena_half[player]^=1;
    uint32_t next=start;
    if(tracing()) { static int once; if(!once){ once=1;
        for(unsigned i=0;i<24;i++) {
            uint32_t pt=actor+0x4f0+i*40;
            TRACE("T6|part=%2u|row=%2u|bone=%2u|word0=%08X|bundle0=%08X|bundle1=%08X|mat=%08X\n",
                  i,psx_mod_read_byte(0x8001a05c+i),psx_mod_read_byte(0x8001a074+i),
                  psx_mod_read_word(pt),psx_mod_read_word(pt+8),psx_mod_read_word(pt+12),
                  psx_mod_read_word(pt+4));
        } } }
    /* NATURAL WIRING, under TEKKEN3_GUEST_WIRE=1.
     *
     * The native tables (0x8001a05c part->row, 0x8001a074 part->bone, read
     * in SLUS_004.02) give each part ITS row:
     *   part    0  1  2  3  4 ... 18 19 20 21 22 23
     *   row     0  1  3  5  6 ... 21 22 23 24 25 26
     * The native game only wires a slot if the DONOR has geometry there.
     * Jin is empty at rows 21, 24, 25 and 26, so parts 18, 21, 22 and 23
     * stay unplugged -- whereas Kazuya has 71, 4, 50 and 9 primitives
     * there. Each part is plugged back onto ITS own row; this is not an
     * arbitrary graft but the intended pairing restored.
     *
     * And it is not only a matter of missing geometry: a slot that is filled
     * but has NO packets is drawn by the engine through the donor's stale
     * pointers -- which the comment of TEKKEN3_GUEST_TRIM_TAIL assumed
     * without having checked it.
     *
     * [V] BUT the wiring does NOT remove the artefacts: measured at 297 then
     * 362 over-stretched primitives, and they show up again when stepping
     * through every frame. It adds geometry (+5000 bytes of packets) and
     * breaks nothing, but it stays OPT-IN until it is known whether it brings
     * anything. */
    if(getenv("TEKKEN3_GUEST_WIRE")) {
        unsigned wired=0;
        for(unsigned i=1;i<24;i++) {
            uint32_t part=actor+0x4f0+i*40;
            if(psx_mod_read_word(part)) continue;            /* already active */
            unsigned row=psx_mod_read_byte(0x8001a05c+i);
            unsigned bone=psx_mod_read_byte(0x8001a074+i);
            /* The bundle is base+16+slot*56; the slot's data, however, are
             * written at base+24+slot*56 (an offset of 8). The mesh that
             * make_packets reads is therefore at bundle+16 = base+24+slot*56+8,
             * i.e. WORD 2 of the copied slot. */
            uint32_t rowaddr=base+16+row*56;
            if(!psx_mod_read_word(base+24+row*56+8)) continue;  /* empty slot */
            /* The part is DISABLED (word 0 null) because Jin has nothing at
             * this row, but the guest's mesh is there. Arm it. */
            psx_mod_write_word(part,2);
            psx_mod_write_word(part+4,actor+TEKKEN3_ACTOR_BONES+bone*TEKKEN3_BONE_SIZE);
            psx_mod_write_word(part+8,rowaddr);
            psx_mod_write_word(part+12,0);
            wired++;
            static int said[24];
            if(!said[i]){said[i]=1;
                fprintf(stderr,"%s model: WIRING part %u -> row %u "
                    "(bone %u)\n",name_for(player),i,row,bone);}
        }
        (void)wired;
    }
    /* Second meshes: row 2 (upper body) and row 4 (pelvis), like row 20
     * for the head, are drawn with their part. */
    static const unsigned second[3][2]={{1,2},{2,4},{17,20}};
    for(unsigned k=0;k<3;k++) {
        uint32_t part=actor+0x4f0+second[k][0]*40;
        uint32_t r=base+24+second[k][1]*56;
        psx_mod_write_word(part+12,(psx_mod_read_word(r+40) && psx_mod_read_word(r+4))?
                           base+16+second[k][1]*56:0);
    }
    /* Accessory bones 18..23 (rows 21..26): attached to the matrix of
     * their parent part (word 6), rest rotation (words 7..9). The engine
     * only draws parts 0..21 (0x80037A5C): parts 22 and 23 stay off, their
     * rows become second meshes (below). */
    for(unsigned i=22;i<=23;i++) psx_mod_write_word(actor+0x4f0+i*40,0);
    for(unsigned i=18;i<=21;i++) {
        unsigned row=psx_mod_read_byte(0x8001a05c+i),bone=psx_mod_read_byte(0x8001a074+i);
        uint32_t part=actor+0x4f0+i*40, r=base+24+row*56;
        if(!psx_mod_read_word(r+40) || !psx_mod_read_word(r+4)) { psx_mod_write_word(part,0); continue; }
        unsigned pp=psx_mod_read_word(r+24)&0xff;
        psx_mod_write_word(part,2);
        psx_mod_write_word(part+4,actor+TEKKEN3_ACTOR_BONES+bone*TEKKEN3_BONE_SIZE);
        psx_mod_write_word(part+8,base+16+row*56);
        psx_mod_write_word(part+12,0);
        psx_mod_write_word(actor+TEKKEN3_ACTOR_BONES+bone*TEKKEN3_BONE_SIZE+64,psx_mod_read_word(actor+0x4f0+pp*40+4));
        accessory_rotation(actor+0xf74+bone*32,r);
    }
    /* Rows 25 and 26: beyond the parts 0..21 the engine draws
     * (0x80037A5C). The converter puts there pieces whose rigid bone is
     * baked into the vertices; they are drawn as the second mesh of their
     * parent part (word 6), right after it. After the accessory loop, which
     * resets their second mesh to zero: the parent part can itself be an
     * accessory (Armor King's cape: 24 -> 25 -> 26). */
    for(unsigned row=25;row<=26;row++) {
        uint32_t r=base+24+row*56;
        if(!psx_mod_read_word(r+40) || !psx_mod_read_word(r+4)) continue;
        unsigned pp=psx_mod_read_word(r+24)&0xff;
        if(pp<1 || pp>21 || psx_mod_read_word(actor+0x4f0+pp*40+12)) continue;
        psx_mod_write_word(actor+0x4f0+pp*40+12,base+16+row*56);
    }
    for(unsigned i=1;i<24;i++) {
        uint32_t part=actor+0x4f0+i*40;
        /* The bone's position is copied FOR EVERY part, disabled or not.
         * A part without primitives is disabled (word 0 zero) from the first
         * frame, and this `continue` then skipped it entirely -- position
         * copy included. Yet the bone remains a frame of reference for the
         * parts attached to it, as the comment further down already says:
         * a bone left at zero stretches the child meshes. On Kazuya part 1
         * is disabled on every run, so bone 1 was positioned only once. */
        {
            unsigned brow=psx_mod_read_byte(0x8001a05c+i);
            unsigned bbone=psx_mod_read_byte(0x8001a074+i);
            uint32_t bpos=actor+0xf88+bbone*32;
            psx_mod_write_word(bpos,   psx_mod_read_word(base+24+brow*56+12));
            psx_mod_write_word(bpos+4, psx_mod_read_word(base+24+brow*56+16));
            psx_mod_write_word(bpos+8, psx_mod_read_word(base+24+brow*56+20));
            TRACE("T7|part=%2u|bone=%2u|row=%2u|x=%08X|y=%08X|z=%08X\n",
                  i,bbone,brow,psx_mod_read_word(bpos),psx_mod_read_word(bpos+4),
                  psx_mod_read_word(bpos+8));
        }
        if(!psx_mod_read_word(part)) continue;
        unsigned produced=0;
        for(unsigned mesh=0;mesh<2;mesh++) {
            uint32_t bundle=psx_mod_read_word(part+8+mesh*4);
            if(!bundle) continue;
            for(unsigned frame=0;frame<2;frame++) {
                /* A mesh whose primitive stream is empty produces a ZERO-length
                 * packet block. Pointing the part at it would alias the next
                 * block, so two frame slots - and then two parts - would share
                 * storage and the display list would run into whatever follows.
                 * Jun never hits this: every active part of hers has primitives.
                 * Kazuya's donor row 1 has counts [0,0,0,0]. */
                uint32_t before=next;
                next=make_packets_native(bundle,next,player);
                if(next!=before)produced++;
                TRACE("T8|part=%2u|mesh=%u|frame=%u|bundle=%08X|m=%08X|bytes=%u|"
                      "from=%08X|to=%08X\n",i,mesh,frame,bundle,
                      psx_mod_read_word(bundle+16),next-before,before,next);
                psx_mod_write_word(part+24+mesh*8+frame*4,next==before?0:before);
            }
        }
        /* A part whose meshes yield no primitive at all must be switched OFF,
         * not merely given a null packet pointer: the engine keeps drawing an
         * enabled part, and whatever pointer it finds - the stale one from the
         * native donor, or the next part's block - puts the display list into
         * the middle of somebody else's packets. Jun never has an empty part;
         * Kazuya's part 1 is empty. */
        /* The bone's position is copied BEFORE any disabling: the bones are
         * frames of reference for the other parts, and a bone left at zero
         * stretches the meshes attached to it. */
        unsigned row=psx_mod_read_byte(0x8001a05c+i),bone=psx_mod_read_byte(0x8001a074+i);
        uint32_t pos=actor+0xf88+bone*32;
        psx_mod_write_word(pos,psx_mod_read_word(base+24+row*56+12));
        psx_mod_write_word(pos+4,psx_mod_read_word(base+24+row*56+16));
        psx_mod_write_word(pos+8,psx_mod_read_word(base+24+row*56+20));
        /* Bisection: TEKKEN3_GUEST_DISABLE_PARTS=2,6,20 disables those parts
         * at build time, without touching the model. Removing rows at export
         * breaks the engine's walk (words 12 and 13 hold the end-of-block
         * pointers), so this is where a part has to be isolated, not in
         * prepare_kazuya_import.py. */
        if(!disabled_part(i)) { /* nothing */ } else produced=0;
        /* A disabled piece is no longer walked by the engine at all, so its
         * vertex block is never transformed. The neighbouring pieces that
         * rely on it then read a blank cell -- (0,0) -- or the neighbour's.
         * Under TEKKEN3_GUEST_KEEP_EMPTY the piece stays armed and gets a
         * block of its own, unlinked from the display list (the link's head
         * byte at zero): nothing is drawn, but the engine gets through. */
        if(!produced && !getenv("TEKKEN3_GUEST_DROP_EMPTY")) {
            for(unsigned mesh=0;mesh<2;mesh++) {
                if(!psx_mod_read_word(part+8+mesh*4)) continue;
                for(unsigned frame=0;frame<2;frame++) {
                    for(unsigned j=0;j<32;j+=4) psx_mod_write_word(next+j,0);
                    psx_mod_write_word(part+24+mesh*8+frame*4,next);
                    next+=32;
                }
            }
            TRACE("T8keep|part=%2u|reserve=%08X\n",i,next);
            produced=1;
        }
        if(!produced) {
            psx_mod_write_word(part,0);
            fprintf(stderr,"%s model: part %u without primitives, disabled "
                    "(bone %u kept)\n",name_for(player),i,bone);
        }
    }
    TRACE("T8total|player=%u|bytes=%u\n",player+1,next-start);
    fprintf(stderr,"%s model: P%u prepared %u packet bytes\n",name_for(player),player+1,next-start);
    if(next-start>131072)fprintf(stderr,"%s model: P%u packets overflow half the arena\n",name_for(player),player+1);
    upload_textures(player);
}
/* The stock PS1 model the game loaded for the player, not grafted yet: 27
 * rows from base + 16, 56 bytes each, whose mesh pointers (word 2) all fall
 * in the model's own data, the first right after the header (+0x620). A
 * guest goes in Jin's punch-costume envelope only, recognised by three of
 * its rows. A native on its TTT1 model (F32) goes in its own model, which the
 * actor's ID and costume already name: any stock model qualifies. */
enum { STOCK_DATA=0x620, STOCK_SPAN=0x40000 };
static const uint32_t jin_punch_rows[3][2]={{0,STOCK_DATA},{1,0x98c},{19,0x5714}};
static int stock_envelope(uint32_t base,unsigned player) {
    if(psx_mod_read_word(base+24)!=base+STOCK_DATA)return 0;
    if(!tekken3_ttt1_native_model_player(player) || tekken3_devil_jin_player(player)) {
        for(unsigned i=0;i<3;i++)
            if(psx_mod_read_word(base+24+jin_punch_rows[i][0]*56)!=base+jin_punch_rows[i][1])return 0;
        return 1;
    }
    for(unsigned r=0;r<27;r++) {
        uint32_t mesh=psx_mod_read_word(base+24+r*56);
        if(mesh && (mesh<base+STOCK_DATA || mesh>=base+STOCK_SPAN || (mesh&3)))return 0;
    }
    static uint32_t said[2];
    if(said[player]!=base) {
        said[player]=base;
        fprintf(stderr,"%s model: P%u stock model at %08X, rows 1 / 19 at +%X / +%X\n",name_for(player),player+1,base,
                psx_mod_read_word(base+24+56)-base,psx_mod_read_word(base+24+19*56)-base);
    }
    return 1;
}
static void player_tick(unsigned player) {
    if (!guest_player(player)) return;
    /* Early fight substates still use fighter VRAM as a loading scratchpad.
     * Wait for the native actor/stage initialization before installing donor
     * packets and textures, otherwise a later MoveImage copies them on screen. */
    if(tekken3_screen()!=TEKKEN3_SCREEN_FIGHT || tekken3_phase()<TEKKEN3_FIGHT_PHASE_READY)return;
    uint32_t base=psx_mod_read_word(0x8009bd28u+player*4);
    if (base<0x80100000 || base>0x801f8000 ||
        psx_mod_read_word(base)!=27 || psx_mod_read_word(base+8)!=0x4b4d4433) return;
    if (psx_mod_read_word(base+24)==models[player].memory+models[player].first_block) {
        /* Mirror matches may share a model header, but GPU packets and VRAM
         * pages belong to the individual actor. */
        if(original_base[player]!=base) {
            original_base[player]=base;
            memcpy(original_header[player],original_header[1-player],sizeof original_header[player]);
        }
        uint32_t packet=tekken3_actor_word(player,0x4f0+40+24);
        if(packet && (packet<arena[player] || packet>=arena[player]+262144))rebuild_packets(base,player);
        return;
    }
    /* F32 mirror: one header for both actors, which the other player has
     * already grafted with the same files (the same native, the same
     * button). This actor draws it with its own packets and band. */
    unsigned other=1-player;
    if(tekken3_ttt1_native_model_player(player) && !tekken3_devil_jin_player(player) &&
       models[other].first_block && models[player].first_block &&
       psx_mod_read_word(0x8009bd28u+other*4)==base &&
       psx_mod_read_word(base+24)==models[other].memory+models[other].first_block &&
       models[player].costume==models[other].costume && !strcmp(models[player].prefix,models[other].prefix)) {
        uint32_t packet=tekken3_actor_word(player,0x4f0+40+24);
        if(original_base[player]!=base) {
            original_base[player]=base;
            memcpy(original_header[player],original_header[other],sizeof original_header[player]);
            fprintf(stderr,"%s model: P%u shares P%u's grafted header at %08X\n",name_for(player),player+1,other+1,base);
            rebuild_packets(base,player);
        } else if(packet && (packet<arena[player] || packet>=arena[player]+262144))rebuild_packets(base,player);
        return;
    }
    if(!stock_envelope(base,player))return;
    /* A Jin mirror may share one model header between both actors: replacing
     * it would redraw the plain Jin too. */
    if((tekken3_ttt1_native_model_player(player) || tekken3_jin_body_player(player)) && !guest_player(1-player) &&
       psx_mod_read_word(0x8009bd28u+(1-player)*4)==base) {
        static int said;
        if(!said){said=1;fprintf(stderr,"%s: P%u shares its model header with the other player, left as is\n",name_for(player),player+1);}
        return;
    }
    original_base[player]=base;
    for(unsigned i=0;i<384;i++) original_header[player][i]=psx_mod_read_word(base+i*4);
    psx_mod_write_word(base+16,models[player].memory+models[player].payload);
    for (unsigned i=0;i<27;i++)
        for (unsigned j=0;j<56;j+=4)
            psx_mod_write_word(base+24+i*56+j,psx_mod_read_word(models[player].memory+24+i*56+j));
    if(tracing()) for(unsigned i=0;i<27;i++) {
        uint32_t s=base+24+i*56;
        TRACE("T5|slot=%2u|m0=%08X|m1=%08X|m2=%08X|pos=%08X,%08X,%08X\n",
              i,psx_mod_read_word(s),psx_mod_read_word(s+4),psx_mod_read_word(s+8),
              psx_mod_read_word(s+12),psx_mod_read_word(s+16),psx_mod_read_word(s+20));
    }
    /* EXPERIMENT (TEKKEN3_GUEST_TRIM_TAIL=1): rebuild_packets only walks native
     * parts 1..23, so a donor mesh landing in slot 24+ never gets packets of
     * its own - and the engine may still draw it through Jin's stale pointers.
     * Jun never hits this (her rows 26..29 are empty); Kazuya does. Blanking
     * those slots tells us whether they are the source of the stray geometry. */
    if (getenv("TEKKEN3_GUEST_TRIM_TAIL")) {
        for (unsigned i=24;i<27;i++) {
            psx_mod_write_word(base+24+i*56,0);
            psx_mod_write_word(base+24+i*56+4,0);
            psx_mod_write_word(base+24+i*56+8,0);
        }
        fprintf(stderr,"%s model: blanked native mesh slots 24..26 (experiment)\n",name_for(player));
    }
    /* TEKKEN3_GUEST_TRIM_HEAD=1: also blanks words 0 and 1 of the same
     * slots. The loop above only touches words 2, 3 and 4, and the copy of
     * the guest's rows also starts at word 2 -- so words 0 and 1 of these
     * slots keep Jin's STALE values, which nothing overwrites. Word 0 is the
     * pointer to the vertex stream the renderer reads (`lw $24,0($4)` at
     * 8010DCD0). It is the only place where a dead pointer survived
     * everything else that was tried. */
    if (getenv("TEKKEN3_GUEST_TRIM_HEAD")) {
        for (unsigned i=24;i<27;i++) {
            psx_mod_write_word(base+16+i*56,0);
            psx_mod_write_word(base+16+i*56+4,0);
        }
        fprintf(stderr,"%s model: blanked words 0 and 1 of slots 24..26\n",name_for(player));
    }
    rebuild_packets(base,player);
    psx_mod_write_word(control+4,base);
    psx_mod_write_word(control+8,psx_mod_read_word(control+8)+1);
    fprintf(stderr,"%s model: P%u model header replaced at %08X\n",name_for(player),player+1,base);
}
/* A cinematic changed this player's character (src/tekken3_cine.c, `swap`)
 * and the game has just loaded its files, in the middle of a frame: a guest
 * is grafted now, not at the next tick, or the frame would draw stock Jin.
 * Its model read again (tekken3_guest_follow moved its generation); a graft
 * of the guest before it on the same Jin envelope (no file changed, the
 * loader left it) gives the stock header back first. */
void tekken3_ttt1_guest_now(unsigned player) {
    if(player>1 || !control)return;
    hand_epoch++;
    /* Followed again whatever its generation: the guest tick may have read
     * it during the load, with the segment before (a preload's real reads
     * last ~30 frames), and the same files are not read twice anyway. */
    models[player].generation=~0u;
    follow_models();
    if(!guest_player(player))return;
    uint32_t base=psx_mod_read_word(0x8009bd28u+player*4);
    if(base==original_base[player] && psx_mod_read_word(base+24)!=base+0x620)
        for(unsigned i=0;i<384;i++)psx_mod_write_word(base+i*4,original_header[player][i]);
    psx_mod_write_byte(control,1); psx_mod_write_byte(control+12,2);   /* a guest in the fight (tekken3_ttt1_select) */
    player_tick(player);
}
/* The player's actor is drawn with its guest's rows (src/tekken3_ttt1_wolf.c). */
int tekken3_ttt1_guest_grafted(unsigned player) {
    if(player>1 || !control || !models[player].first_block || !guest_player(player))return 0;
    uint32_t base=psx_mod_read_word(0x8009bd28u+player*4);
    return base>=0x80100000 && base<=0x801f8000 &&
        psx_mod_read_word(base+24)==models[player].memory+models[player].first_block;
}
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
static void activate_embu(void) {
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
static uint32_t embu_base[2],embu_header[2][384],embu_seen[2],embu_activated[2];
static int embu_native[2];
/* F32 E5: the side's native on its own TTT1 model (embu_want: its entry in native_models[], -1
 * for a guest or none; embu_variant its model), whatever the Embu (the game's v0, v1, v2, or a
 * native the guests' turn has no guest for). embu_is_native: the graft in place is that. */
static int embu_want[2]={-1,-1},embu_is_native[2];
static unsigned embu_variant[2];
/* B158: the costume the Embu really draws for an actor. The Embu asks for a
 * model number (0x800361EC) and the actor's costume (+0x14) is the first
 * model_map entry with it, but its arg -> loaded model table holds models 0
 * to 44 only: Jack-2 (Gun Jack's costume 2, model 51 in a fight) is stored
 * by the third Embu (variant 2) under model 34, Gun Jack's costume 0 in a
 * fight. +0x14 then says Gun Jack costume 0 and E5 grafted his LP model on
 * the Jack-2 the Embu shows. */
static unsigned embu_costume(uint32_t actor) {
    unsigned raw=psx_mod_read_half(actor+0x14);
    if(raw==16*4 && psx_mod_read_byte(0x80097f20)==2 && psx_mod_read_half(actor+0x1c)==34)return 16*4+2;
    return raw;
}
static int embu_native_wanted(unsigned player,unsigned *variant) {
    if(player>1 || embu_want[player]<0)return -1;
    if(variant)*variant=embu_variant[player];
    return embu_want[player];
}
static int embu_native_drawn(unsigned player) {
    return player<2 && embu_base[player] && embu_is_native[player] &&
           embu_base[player]==psx_mod_read_word(0x800adec8+player*4);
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
            fprintf(stderr,"TTT1 Embu: %s plays %s%s\n",guest,pair,id<0?" (unknown guest, ignored)":"");
        }
    }
}
static void embu_restore(unsigned player) {
    if(!embu_base[player])return;
    for(unsigned i=0;i<384;i++)psx_mod_write_word(embu_base[player]+i*4,embu_header[player][i]);
    fprintf(stderr,"TTT1 Embu: P%u stock header back at %08X\n",player+1,embu_base[player]);
    embu_base[player]=0;embu_is_native[player]=0;
}
static int embu_guest_on(unsigned player){return player<2 && embu_base[player];}
/* The native whose part the guest on that side plays, -1 without one. Not
 * the actor's ID: a new part sets it a frame before its model goes active,
 * while the previous guest is still grafted. */
int tekken3_ttt1_embu_native(unsigned player) {
    return player<2 && tekken3_screen()==TEKKEN3_SCREEN_EMBU && embu_base[player] && !embu_is_native[player] &&
           embu_base[player]==psx_mod_read_word(0x800adec8+player*4)?embu_native[player]:-1;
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
/* The model whose rows carry a player's guest skeleton, the fight's Jin
 * envelope or the Embu's active model; 0 for a native actor. Native poses
 * are converted to the guest's bone bases while it is set. */
uint32_t tekken3_ttt1_guest_skeleton(unsigned player) {
    if(player>1)return 0;
    /* A native fighter on its TTT1 moves (mode 4) keeps its own bases, but a
     * cinematic's native grafted with its TTT1 model (F32 E5), and since E6
     * any native grafted with it: its TTT1 poses go on it as they are. */
    unsigned mode=tekken3_ttt1_player_motion_mode(player);
    if(mode==4 && original_base[player] &&
       (e6_on()?tekken3_ttt1_native_model_player(player):cine_native(player,NULL)>=0) && models[player].first_block &&
       psx_mod_read_word(0x8009bd28u+player*4)==original_base[player] &&
       psx_mod_read_word(original_base[player]+24)==models[player].memory+models[player].first_block)
        return original_base[player];
    if(mode)return mode!=4?original_base[player]:0;
    return tekken3_screen()==TEKKEN3_SCREEN_EMBU && embu_base[player]==psx_mod_read_word(0x800adec8+player*4)?embu_base[player]:0;
}
/* Yoshimitsu's sword glow (0x8003172C: actor +0x18 == 4, or Mokujin on
 * his moves) follows the native ID, which an Embu guest keeps: none for a
 * guest. Nor for an actor a cinematic's camera is in or past (its points
 * would project from behind the camera across the screen). */
/* A native on its TTT1 model (F32 E4) keeps the glow, on the cabinet's 4 points in its bone 10
 * (TTT1 80102AF0: 0x80193A44 for Yoshimitsu's costumes, 0x80193A64 for Mokujin's), in place of
 * the PS1 ones (0x8009577C) for the call. The PS1 points turned into the TTT1 bone (basis 2:
 * y -> -z) land on Mokujin's; Yoshimitsu's own blade is shorter at the hilt. */
enum { SWORD_GLOW_POINTS=0x8009577c };
static const int16_t ttt1_sword_points[2][4][3]={
    {{70,0,150},{40,0,500},{40,0,650},{-50,0,950}},      /* Yoshimitsu */
    {{90,0,130},{50,0,550},{30,0,720},{-3,0,950}}};      /* Mokujin on his moves */
/* B156 (GH#203): the glow's colour. Tekken 3 picks it from the PS1 model (sword_glow_prims_init
 * 0x800313C8: model 8 green, 9 red, else orange; the costume slot, the nameplate's), so on his
 * TTT1 model Yoshimitsu took the slot's glow, not the costume's (the clash fix gives the second
 * side the other slot). The cabinet decides it from the costume: only the costumes whose slot
 * gets bit 8 of +0x1268 (set_accessory_flags, TTT1's code at 0x80163554: slots 8, 9, 0x4F) have
 * a glow (sword_glow_init 0x80102AF0, sword_glow_draw), coloured by the slot (8 green, 9 red,
 * 0x4F blue). LP (78, the gold armour) has none; LK (79) blue, RP (8) green, RK (9) red. Its two
 * buffers' colours (dim, bright) on the 10 quads of each of the player's two (sword_glow_prims
 * 0x8009BC88 + 8 * player; Tekken 3's buffer 0 is the bright one), on the corners Tekken 3 lit
 * (the others black). Returns 0 for a costume without a glow. TEKKEN3_B156=0 keeps the slot's. */
enum { SWORD_GLOW_PRIMS=0x8009bc88u };
enum { YOSHIMITSU_ID=4 };
static int b156_on(void) {
    static int on=-1;
    if(on<0) { const char *e=getenv("TEKKEN3_B156"); on=!e || strcmp(e,"0"); }
    return on;
}
static int sword_glow_costume_colour(unsigned player,unsigned variant) {
    static const uint8_t ttt1[4][2][3]={
        {{0}},                                  /* LP, slot 78: no glow */
        {{0x00,0x10,0x50},{0x00,0x14,0xa0}},    /* LK, slot 79: blue */
        {{0x10,0x28,0x00},{0x20,0x40,0x00}},    /* RP, slot 8: green */
        {{0x40,0x20,0x00},{0x60,0x28,0x00}}};   /* RK, slot 9: red */
    if(variant<1 || variant>3)return 0;
    const uint8_t (*c)[3]=ttt1[variant];
    for(unsigned b=0;b<2;b++) {
        uint32_t prim=psx_mod_read_word(SWORD_GLOW_PRIMS+player*8+b*4);
        if((prim>>24)!=0x80)continue;
        const uint8_t *rgb=c[b^1];
        for(unsigned q=0;q<10;q++,prim+=0x34)
            for(unsigned k=0;k<4;k++) {
                uint32_t at=prim+4+k*12,w=psx_mod_read_word(at);
                if(w&0xffffff)psx_mod_write_word(at,(w&0xff000000)|rgb[0]|(uint32_t)rgb[1]<<8|(uint32_t)rgb[2]<<16);
            }
    }
    return 1;
}
extern void __real_func_8003172C(CPUState *cpu);
void __wrap_func_8003172C(CPUState *cpu) {
    /* The points of the actor that draws, written as it enters and left there: the call may
     * stop at a slice and go on later from a continuation, which reads them then. The PS1
     * points are kept the first time and put back for any other actor. */
    static uint32_t stock[8];
    static int kept,changed;
    if(cpu->pc==0 || cpu->pc==0x8003172c) {
        int ttt1=0;
        for(unsigned p=0;p<2;p++)if(cpu->gpr[4]==tekken3_actor(p) && tekken3_ttt1_guest_skeleton(p)) {
            if(e4_on() && tekken3_f32_native_drawn(p) && !tekken3_cine_actor_near(cpu->gpr[4])) {
                ttt1=1;
                if(b156_on() && psx_mod_read_half(cpu->gpr[4]+0x18)==YOSHIMITSU_ID &&
                   !sword_glow_costume_colour(p,models[p].costume)) { cpu->pc=cpu->gpr[31];return; }
                break;
            }
            cpu->pc=cpu->gpr[31];return;
        }
        if(ttt1) {
            const int16_t (*pt)[3]=ttt1_sword_points[psx_mod_read_half(cpu->gpr[4]+0x18)==TEKKEN3_T3_MOKUJIN];
            if(!kept) { for(unsigned i=0;i<8;i++)stock[i]=psx_mod_read_word(SWORD_GLOW_POINTS+i*4); kept=1; }
            for(unsigned i=0;i<4;i++) {
                psx_mod_write_word(SWORD_GLOW_POINTS+i*8,(uint16_t)pt[i][0]|(uint32_t)(uint16_t)pt[i][1]<<16);
                psx_mod_write_word(SWORD_GLOW_POINTS+i*8+4,(uint16_t)pt[i][2]);
            }
            changed=1;
        } else if(changed) {
            for(unsigned i=0;i<8;i++)psx_mod_write_word(SWORD_GLOW_POINTS+i*4,stock[i]);
            changed=0;
        }
        if(tekken3_cine_actor_near(cpu->gpr[4])) { cpu->pc=cpu->gpr[31];return; }
    }
    __real_func_8003172C(cpu);
}
/* The Supercharge's glows (0x800707F4, an effect on limb 6 or 10) sit on the
 * fist: the hand bone plus a vector of the 21-entry table 0x80025334 + 16 x
 * the actor's ID (+0x18), turned by the hand's matrix. A guest's ID (23 on)
 * read past it, a different stray vector for each guest (B66, GH#123). TTT1
 * does the same (80157650) with its own table, 80023084 + 16 x the fighter's
 * body code: (80, 0, 0) on both hands for every guest's body but Roger and
 * Alex (17: 58), Tetsujin (15) and Unknown (33: 90). On the continuations
 * after the turn (0x800708F0 bone 6, 0x800709B4 bone 10: actor in s0, the
 * turned vector at sp + 0x10), a guest's is replaced by TTT1's, turned as
 * 0x80081FD8 does it (GTE rtv0, sf = 1). */
static int guest_fist_reach(const char *key) {
    static const struct {const char *key;int reach;} reach[]={
        {"roger",58},{"alex",58},{"tetsujin",90},{"unknown",90}};
    for(unsigned i=0;i<sizeof reach/sizeof *reach;i++)if(!strcmp(reach[i].key,key))return reach[i].reach;
    return 80;
}
extern void __real_func_800707F4(CPUState *cpu);
/* A fighter on a Dark Resurrection moveset (pack prefix <Name>-DR) charges in red, as Tekken 5's ki
 * (review of 2026-11-07: Jin's Power Stance lit Tekken 3's blue fists). The glow
 * (fx_type3_init, the game's code at 0x8006F558) is two textured, additive POLY_FT4 at +0x50 and +0x78,
 * their colour 0x80 0x80 0x80 (the texture as it is, a blue ramp of CLUTs); on entry (a0 = the
 * effect, its limb | player << 15 at +0x40) both take a red one. */
static int dr_moveset(unsigned p) {
    const char *prefix=p<2?tekken3_guest_moves_prefix_for(p):NULL;
    size_t n=prefix?strlen(prefix):0;
    return n>3 && !strcmp(prefix+n-3,"-DR");
}
static const uint8_t DR_KI[3]={0xff,0x30,0x18};
static void dr_ki_tint(uint32_t fx) {
    for(unsigned i=0;i<2;i++)
        for(unsigned c=0;c<3;c++)psx_mod_write_byte(fx+0x50+i*0x28+4+c,DR_KI[c]);
}
/* The glow's small sparks (B150: Jin's Power Stance threw Tekken 3's blue ones around his red
 * fists). fx_type3_follow_limb (0x800707F4) spawns, at the fist, a rising spark (type 4) while the
 * limb is active and a falling one (type 5) at random: fx_alloc puts each at the head of the active
 * list (0x800A0988), fx_type4_init / fx_type5_init give their two POLY_FT4 the colour 0x80 on the
 * glow's blue ramp of CLUTs. They are spawned nowhere else. The recompiled function returns to the
 * dispatcher at each of its calls and comes back here on the continuation, so fx_alloc runs between
 * two calls of this wrapper and the record gets its type in the next one: after each call, the records
 * at the head of the list down to the head the previous call left are the ones just spawned, marked
 * for a DR glow (cleared for a Tekken 3 one). Their step (fx_type4_step 0x80070E08, fx_type5_step
 * 0x80071110: every frame from the first, after the init, before the draw) gives them the glow's
 * red. The light the glow casts on the models (hit_light_set 0x80039F0C with 0x80025330, every other
 * frame or so) takes the red too: the colour is changed when the call goes to hit_light_set and put
 * back on the continuation. TEKKEN3_B150=0 leaves both out (the before / after captures). */
enum { FX_ACTIVE_HEAD=0x800a0988u, FX_SPARK_LIGHT=0x80025330u, HIT_LIGHT_SET=0x80039f0cu };
enum { FX_OBJ=0xa0, DR_SPARK_MARKS=128 };
static uint32_t dr_spark_mark[DR_SPARK_MARKS],glow_head;
static uint8_t spark_light[3];static int glow_dr,spark_light_held;
static int b150_on(void) {
    static int on=-1;
    if(on<0) { const char *e=getenv("TEKKEN3_B150"); on=!e || strcmp(e,"0"); }
    return on;
}
static unsigned dr_spark_slot(uint32_t fx) { return ((fx&0x1fffff)/FX_OBJ)%DR_SPARK_MARKS; }
static void glow_follow_limb(CPUState *cpu);
void __wrap_func_800707F4(CPUState *cpu) {
    if(cpu->pc==0 || cpu->pc==0x800707f4)
        glow_dr=dr_moveset((psx_mod_read_word(cpu->gpr[4]+0x40)>>15)&1);
    if(!b150_on()) { glow_follow_limb(cpu); return; }
    if(spark_light_held) {
        for(unsigned c=0;c<3;c++)psx_mod_write_byte(FX_SPARK_LIGHT+c,spark_light[c]);
        spark_light_held=0;
    }
    glow_follow_limb(cpu);
    uint32_t fx=psx_mod_read_word(FX_ACTIVE_HEAD);
    for(unsigned n=0;n<8 && fx!=glow_head && fx!=FX_ACTIVE_HEAD && (fx>>24)==0x80;n++) {
        unsigned type=psx_mod_read_byte(fx+0x0c);
        if((type==4 || type==5) && !psx_mod_read_byte(fx+0x0e))dr_spark_mark[dr_spark_slot(fx)]=glow_dr?fx:0;
        fx=psx_mod_read_word(fx);
    }
    glow_head=psx_mod_read_word(FX_ACTIVE_HEAD);
    if(glow_dr && cpu->pc==HIT_LIGHT_SET && cpu->gpr[5]==FX_SPARK_LIGHT) {
        for(unsigned c=0;c<3;c++) { spark_light[c]=psx_mod_read_byte(FX_SPARK_LIGHT+c); psx_mod_write_byte(FX_SPARK_LIGHT+c,DR_KI[c]); }
        spark_light_held=1;
    }
}
/* The ramp (fx_clut_ramp 0x800A8D00, 16 CLUTs of row 509) goes from white through cyan to blue and
 * black. The glow walks its 8 white ones ((k / 2) & 7), which the red colour turns into the fist's
 * red; the sparks walk all 16 (type 4: counter +0x44, 16 frames; type 5: counter +0x40 / 2, 32
 * frames), and red on cyan or blue is a dark teal. A DR spark walks the 8 white ones over its life,
 * written after the step (which wrote its own CLUT in the polygon of the frame buffer being built). */
enum { FX_CLUT_RAMP=0x800a8d00, FX_OT_BUFFER=TEKKEN3_DRAW_BUFFER };
static uint32_t dr_spark(CPUState *cpu,uint32_t entry) {
    if(cpu->pc!=0 && cpu->pc!=entry)return 0;
    uint32_t fx=cpu->gpr[4];
    if(dr_spark_mark[dr_spark_slot(fx)]!=fx)return 0;
    unsigned type=psx_mod_read_byte(fx+0x0c);
    if(type!=4 && type!=5) { dr_spark_mark[dr_spark_slot(fx)]=0; return 0; }
    return fx;
}
static void dr_spark_ramp(uint32_t fx,unsigned type) {
    if(psx_mod_read_byte(fx+0x0c)!=type)return;
    int32_t n=(int32_t)psx_mod_read_word(fx+(type==4?0x44:0x40)),life=type==4?16:32;
    if(n<0 || n>=life)return;                         /* fx_end has freed it */
    dr_ki_tint(fx);
    uint16_t clut=psx_mod_read_half(FX_CLUT_RAMP+(uint32_t)(n*8/life)*4);
    psx_mod_write_half(fx+psx_mod_read_word(FX_OT_BUFFER)*0x28+0x5e,clut);
}
extern void __real_func_80070E08(CPUState *cpu);
void __wrap_func_80070E08(CPUState *cpu) {
    uint32_t fx=dr_spark(cpu,0x80070e08);
    __real_func_80070E08(cpu);
    if(fx)dr_spark_ramp(fx,4);
}
extern void __real_func_80071110(CPUState *cpu);
void __wrap_func_80071110(CPUState *cpu) {
    uint32_t fx=dr_spark(cpu,0x80071110);
    __real_func_80071110(cpu);
    if(fx)dr_spark_ramp(fx,5);
}
static void glow_follow_limb(CPUState *cpu) {
    if(cpu->pc==0 || cpu->pc==0x800707f4) {
        uint32_t fx=cpu->gpr[4];
        if(glow_dr)dr_ki_tint(fx);
    }
    /* True Ogre's bone 6 glow takes its own branch: bone 19's matrix (actor +0xE00), turned
     * vector on the continuation 0x80070950. TTT1 (80157650): (300, 0, 25) on bone 19 and
     * (350, 0, 0) on bone 10, where T3 has (300, 0, -300) and (180, 0, 300). */
    if(e4_on() && (cpu->pc==0x80070950 || cpu->pc==0x800709b4) &&
       (cpu->gpr[16]==TEKKEN3_ACTOR0 || cpu->gpr[16]==TEKKEN3_ACTOR1) && psx_mod_read_half(cpu->gpr[16]+TEKKEN3_ACTOR_ID)==TEKKEN3_T3_TRUE_OGRE &&
       tekken3_ttt1_native_model_player(cpu->gpr[16]!=TEKKEN3_ACTOR0)) {
        int bone10=cpu->pc==0x800709b4;
        const int32_t v[3]={bone10?350:300,0,bone10?0:25};
        uint32_t m=cpu->gpr[16]+0x8f4+(bone10?10:19)*68;
        for(unsigned i=0;i<3;i++) {
            int32_t r=0;
            for(unsigned j=0;j<3;j++)r+=(int16_t)psx_mod_read_half(m+(i*3+j)*2)*v[j];
            psx_mod_write_word(cpu->gpr[29]+0x10+i*4,(uint32_t)(r>>12));
        }
        __real_func_800707F4(cpu);
        return;
    }
    if(cpu->pc==0x800708f0 || cpu->pc==0x800709b4) {
        uint32_t actor=cpu->gpr[16];
        const char *key=actor==TEKKEN3_ACTOR0 || actor==TEKKEN3_ACTOR1?tekken3_guest_key(psx_mod_read_half(actor+TEKKEN3_ACTOR_ID)):NULL;
        if(key) {
            uint32_t m=actor+0x8f4+(cpu->pc==0x800708f0?6:10)*68;
            int32_t reach=guest_fist_reach(key);
            for(unsigned i=0;i<3;i++)
                psx_mod_write_word(cpu->gpr[29]+0x10+i*4,(uint32_t)((int16_t)psx_mod_read_half(m+i*6)*reach>>12));
        }
        /* A native on its TTT1 model (F32 E4): the T3 and TTT1 tables agree (x only, bones 6 and 10
         * keep x in basis 2), but for Kuma: T3 (280, 0, 0), TTT1 (140, -/+50, 80) on bone 6 / 10. */
        else if(e4_on() && (actor==TEKKEN3_ACTOR0 || actor==TEKKEN3_ACTOR1) && psx_mod_read_half(actor+TEKKEN3_ACTOR_ID)==TEKKEN3_T3_KUMA &&
                tekken3_ttt1_native_model_player(actor!=TEKKEN3_ACTOR0)) {
            int bone10=cpu->pc==0x800709b4;
            const int32_t v[3]={140,bone10?50:-50,80};
            uint32_t m=actor+0x8f4+(bone10?10:6)*68;
            for(unsigned i=0;i<3;i++) {
                int32_t r=0;
                for(unsigned j=0;j<3;j++)r+=(int16_t)psx_mod_read_half(m+(i*3+j)*2)*v[j];
                psx_mod_write_word(cpu->gpr[29]+0x10+i*4,(uint32_t)(r>>12));
            }
        }
    }
    __real_func_800707F4(cpu);
}
/* A casting with a guest in it, the guests' models there: the Embus'
 * rotation has the guests' turn. */
int tekken3_ttt1_embu_cast_active(void) {
    if(!control)return 0;
    embu_parse();
    for(unsigned i=0;i<20;i++)if(embu_cast[i]>=0)return 1;
    return 0;
}
static void embu_tick(void) {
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
            const char *model=embu_model(p);
            /* Not on a native: a cinematic's `swap` may have made this
             * player one (the Embu's Jin, between his model steps as
             * Devil), its own textures in the band. */
            if(model==shown[p] || !models[p].first_block || !guest_player(p)) continue;
            shown[p]=model;
            char tim[32];size_t n;
            snprintf(tim,sizeof tim,"arcade-P%u.tim",models[p].costume+1);
            if((n=read_asset(p,tekken3_ttt1_asset_root(),tim,models[p].textures,sizeof models[p].textures))) {
                models[p].textures_size=n;read_shine(p);upload_textures(p);   /* F38: offsets in these textures */
                fprintf(stderr,"TTT1 cinematic: P%u textures of %s\n",p+1,model?model:"its guest");
            }
        }
    if(tekken3_screen()!=TEKKEN3_SCREEN_EMBU) {
        embu_base[0]=embu_base[1]=embu_seen[0]=embu_seen[1]=0;   /* the Embu's models are gone */
        embu_activated[0]=embu_activated[1]=0;
        embu_want[0]=embu_want[1]=-1;embu_is_native[0]=embu_is_native[1]=0;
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
    if(!guests && !e5_on())return;
    for(unsigned p=0;p<2;p++) {
        if(!embu_activated[p])continue;
        const uint32_t actor=tekken3_actor(p);
        unsigned native=psx_mod_read_half(actor+0x14)>>2,variant=0;
        int id=guests && native<20?embu_cast[native]:-1;
        int own=id<0 && e5_on() && !devil_jin[p]?native_model_by_costume(native,embu_costume(actor),&variant):-1;
        uint32_t base=psx_mod_read_word(0x800adec8+p*4);
        if((id<0 && own<0) || base<0x80100000 || base>0x801f8000 || psx_mod_read_word(base)!=27 ||
           psx_mod_read_word(base+8)!=0x4b4d4433 || psx_mod_read_word(base+24)<0x80000000)continue;
        if(embu_base[p]==base) {
            uint32_t packet=psx_mod_read_word(actor+0x4f0+40+24);
            if(packet && (packet<arena[p] || packet>=arena[p]+262144))rebuild_packets(base,p);
            continue;
        }
        /* Graft once the activation has settled: same model two ticks running. */
        if(embu_seen[p]!=base){embu_seen[p]=base;continue;}
        embu_want[p]=own;embu_variant[p]=variant;
        if(id>=0)tekken3_guest_follow(p,(unsigned)id,0);
        follow_models();
        if(!models[p].first_block)continue;
        for(unsigned i=0;i<384;i++)embu_header[p][i]=psx_mod_read_word(base+i*4);
        psx_mod_write_word(base+16,models[p].memory+models[p].payload);
        for(unsigned i=0;i<27;i++)
            for(unsigned j=0;j<56;j+=4)
                psx_mod_write_word(base+24+i*56+j,psx_mod_read_word(models[p].memory+24+i*56+j));
        embu_base[p]=base;embu_native[p]=(int)native;embu_is_native[p]=own>=0;
        rebuild_packets(base,p);
        fprintf(stderr,"TTT1 Embu: P%u %s on %s's model at %08X\n",p+1,own>=0?name_for(p):tekken3_guest_name_for(p),
                native<20?t3_keys[native]:"a native",base);
    }
}
static void guest_tick(void) {
    if (!psx_mod_game_started()) return;
    if (!attempted) { attempted=1; load_assets(); }
    if (!control) return;
    /* The loading screen names each player's fighter and costume: the
     * request only stands for Jin in his punch costume. */
    if(tekken3_screen()==TEKKEN3_SCREEN_LOADING)
        for(unsigned p=0;p<2;p++)
            if(devil_jin[p] && (psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2)!=TEKKEN3_T3_JIN ||
                                (psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+p*2)&3)!=0))
                tekken3_devil_jin_set(p,0);
    jin_body_loading();
    follow_models();
    embu_tick();
    tekken3_ttt1_selector_tick();
    tekken3_ttt1_voices_tick();
    /* Before the return below: a reset leaves the fight with the flag down,
     * and the selector's icons must come back all the same. */
    icon_tick();
    moved_tick();
    semi_tick();
    attack_label_tick();      /* natives' fights too */
    tekken3_ttt1_ball_sword_tick();
    /* The Embu's natives on their TTT1 models blink too (F32 E5): no fight flag there. */
    if(e5_on() && tekken3_screen()==TEKKEN3_SCREEN_EMBU)for(unsigned player=0;player<2;player++)native_face_tick(player);
    if (initializing || !psx_mod_read_byte(control)) return;
    for(unsigned player=0;player<2;player++)player_tick(player);
    for(unsigned player=0;player<2;player++)movelist_tick(player);
    combo_tick();
    tekken3_ttt1_combat_tick();
    for(unsigned player=0;player<2;player++)native_face_tick(player);
}
PSX_MOD_CONSTRUCTOR(register_ttt1_characters) {
    (void)psx_mod_register_vblank_plugin("tekken3.ttt1-characters",guest_tick);
    (void)psx_mod_register_activation_plugin("tekken3.ttt1-embu",activate_embu);
}
