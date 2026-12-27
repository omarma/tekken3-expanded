/* Local, opt-in import probe. Assets are loaded from an explicit private
 * directory and never embedded in or distributed with the executable. */
#include "tekken3_game.h"
#include "tekken3_t3_roster.h"
#include "tekken3_bytes.h"
#include "tekken3_files.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_ttt1_mod_internal.h"
#include "tekken3_native_moves.h"
#include "tekken3_cine.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_ttt1_selector.h"
#include "tekken3_ttt1_voices.h"
#include "gpu_render.h"
#include "gpu.h"
#include "tekken3_ttt1_assets.h"
#include "tekken3_state.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "TTT1 models"
#include "tekken3_log.h"
/* Each player's guest model (GuestModel, tekken3_ttt1_mod_internal.h) and the graft's state. */
GuestModel tekken3_ttt1_models[2];
uint32_t tekken3_ttt1_control;
uint32_t tekken3_ttt1_arena[2];
static unsigned arena_half[2];
static int attempted;
static uint32_t original_header[2][384];
uint32_t tekken3_ttt1_original_base[2];
static int initializing;
uint32_t tekken3_ttt1_guest_skeleton(unsigned player);
static const char *data_prefix(unsigned player) {
    if(player<2 && tekken3_player_read(player,TEKKEN3_READ_FILES)->devil_jin)return "Jin-TTT1";
    int n=tekken3_ttt1_native_model_wanted(player,NULL);
    if(n>=0) {
        static char prefix[2][48];
        snprintf(prefix[player],sizeof prefix[player],"%s-Native-TTT1",tekken3_ttt1_native_models[n].name);
        return prefix[player];
    }
    return tekken3_guest_data_prefix_for(player);
}
const char *tekken3_ttt1_name_for(unsigned player) {
    if(player<2 && tekken3_player_read(player,TEKKEN3_READ_FILES)->devil_jin)return "Devil Jin";
    int n=tekken3_ttt1_native_model_wanted(player,NULL);
    if(n>=0) {
        static char name[2][48];
        snprintf(name[player],sizeof name[player],"%s (TTT1 model)",tekken3_ttt1_native_models[n].name);
        return name[player];
    }
    return tekken3_guest_name_for(player);
}
/* COMPARATIVE TRACE, under the trace topic guest-load (TEKKEN3_GUEST_TRACE=1).
 * Emits a line of IDENTICAL shape for both guests at each step of the
 * loading, so that two runs compare line by line. The `TRACE|` prefix sets
 * these lines apart from the rest of the log. */
static int trace_on=-1;
int tekken3_ttt1_tracing(void) {
    if(trace_on<0) trace_on=tekken3_trace_on(TEKKEN3_TRACE_GUEST_LOAD);
    return trace_on;
}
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
void tekken3_ttt1_select(int enabled) {
    if(!tekken3_ttt1_control)return;
    psx_mod_write_byte(tekken3_ttt1_control,enabled?1:0);
    psx_mod_write_byte(tekken3_ttt1_control+12,enabled?2:0);
    if(!enabled)tekken3_ttt1_combat_tick();
    LOG_AS(INFO, "TTT1 characters", "%s",enabled?"guest in the fight":"no guest in the fight");
}

void tekken3_ttt1_before_init(uint32_t model) {
    initializing++;
    /* Any guest of this player, not only the current one: in a team battle
     * the next member is another guest in the same Jin envelope, which the
     * game does not reload, so the header still points into the previous
     * guest's layout. */
    for(unsigned p=0;p<2;p++)if (model==tekken3_ttt1_original_base[p] && tekken3_ttt1_models[p].memory &&
                                  psx_mod_read_word(model+24)-tekken3_ttt1_models[p].memory<sizeof tekken3_ttt1_models[p].file) {
        for(unsigned i=0;i<384;i++) psx_mod_write_word(model+i*4,original_header[p][i]);
        LOG_INFO("%s, restored stock header before actor initialization",tekken3_ttt1_name_for(p));
    }
}
void tekken3_ttt1_after_init(void) { if(initializing>0) initializing--; }

/* A cinematic may draw a player with other model files than its guest's
 * own, changing from one of its frames on (the engine's `model` steps,
 * src/tekken3_cine.c): Jin, then Devil Jin, in Kazuya's TTT ending; NULL
 * for its own. */
const char *tekken3_ttt1_embu_model(unsigned player) {
    int known;
    const char *engine=tekken3_cine_model(player,&known);
    return known?engine:NULL;
}
const char *tekken3_ttt1_model_prefix(unsigned player) {
    const char *m=player<2?tekken3_ttt1_embu_model(player):NULL;
    return m?m:data_prefix(player);
}
/* Arms the costume's semi-transparent palettes (.semi, read_semi) while the player is
 * drawn by that guest in a fight: the GPU blends their texels by the STP bit. */
static void semi_tick(void) {
    for(unsigned p=0;p<2;p++) {
        int on=tekken3_ttt1_control && psx_mod_read_byte(tekken3_ttt1_control) && guest_player(p);
        for(unsigned i=0;i<4;i++) {
            unsigned w=on && i<tekken3_ttt1_models[p].semi_count?tekken3_ttt1_models[p].semi[i]:0;
            /* rows 504 + 4 * player + row (upload_textures_now) */
            gpu_force_semi_clut(p*4+i,w?(uint16_t)((w&0x3f)|(((w>>6)+504+p*4)<<6)):0);
        }
    }
}
/* Copies the host model into guest memory with its pointers relocated. The
 * area is sized for the largest m->memory, so a switch rewrites it in place. */
static void install_model(unsigned player) {
    GuestModel *m=&tekken3_ttt1_models[player];
    for (unsigned i=0;i<m->size;i+=4) psx_mod_write_word(m->memory+i,tekken3_rd32(m->file+i));
    for (unsigned i=0;i<m->reloc_count;i++) {
        uint32_t r=m->relocation[i];
        psx_mod_write_word(m->memory+r,tekken3_rd32(m->file+r)+m->memory);
    }
    TRACE("T4|control=%08X|guest=%08X|arena0=%08X|arena1=%08X|model_bytes=%u\n",
          tekken3_ttt1_control,m->memory,tekken3_ttt1_arena[0],tekken3_ttt1_arena[1],m->size);
}
static void load_assets(void) {
    /* Only what is not there: a save state of another launch may have brought these blocks. */
    if(!tekken3_ttt1_control)tekken3_ttt1_control=psx_mod_alloc_guest_memory(32,16);
    for(unsigned a=0;a<2;a++)if(!tekken3_ttt1_arena[a])tekken3_ttt1_arena[a]=psx_mod_alloc_gpu_dma_memory(262144,16);
    for(unsigned p=0;p<2;p++)if(!tekken3_ttt1_models[p].memory)
        tekken3_ttt1_models[p].memory=psx_mod_alloc_guest_memory(sizeof tekken3_ttt1_models[p].file,16);
    if (!tekken3_ttt1_control || !tekken3_ttt1_arena[0] || !tekken3_ttt1_arena[1] || !tekken3_ttt1_models[0].memory || !tekken3_ttt1_models[1].memory) { tekken3_ttt1_control=0; return; }
    LOG_AS(INFO, "TTT1 characters", "control=%08X, models at %08X and %08X",tekken3_ttt1_control,tekken3_ttt1_models[0].memory,tekken3_ttt1_models[1].memory);
}
/* A player's guest changed at the selector, or none was read yet: the next
 * fight's Jin envelope of that player is replaced by the new model. A model
 * that fails its checks is reported and never matched; the staged catalogue
 * only holds imports that passed them. */
/* F36 (GH#204): the costume a CPU guest is drawn in, drawn among the costumes it has files for
 * (tekken3_cpu_guest_costume, the CPU COSTUME row); else the game's. Not in a cinematic. */
static unsigned guest_costume(unsigned p) {
    unsigned costume=tekken3_guest_costume(p),id=0;
    if(tekken3_ttt1_embu_model(p))return costume;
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
void tekken3_ttt1_follow_models(void) {
    for(unsigned p=0;p<2;p++) {
        unsigned variant=0;
        /* B211: Devil Jin's files for the fighter they are wanted for (Jin in his punch costume, the
         * request standing), not for whoever takes the side while the request stands: a team's next
         * member, Heihachi in Ogre's cutscene, a cinematic's fighter. */
        int devil=tekken3_player_read(p,TEKKEN3_READ_FILES)->devil_jin;
        int native=devil || jin_body(p)?-1:tekken3_ttt1_native_model_wanted(p,&variant);
        /* A native's costume is its variant: files P<variant + 1>; Jin's DR body its DR costume. */
        unsigned generation=devil?DEVIL_JIN_GENERATION:
                            native>=0?NATIVE_MODEL_GENERATION+(unsigned)native:tekken3_guest_generation(p),
                 costume=devil?0:jin_body(p)?tekken3_ttt1_jin_body_costume(p):native>=0?variant:guest_costume(p);
        if(!tekken3_ttt1_control || (tekken3_ttt1_models[p].generation==generation && tekken3_ttt1_models[p].costume==costume))continue;
        /* A native on its TTT1 moves keeps its own model, but one with a
         * TTT1 model (F32 E5, E6) and Jin on his DR moves with his DR body. */
        if(tekken3_native_moves_id(p)<23 && !jin_body(p) && native<0)continue;
        /* B215: a native on its Tekken 3 moves and its own model, the guest left: no files to read. */
        if(!devil && !jin_body(p) && native<0 && !*tekken3_ttt1_model_prefix(p)){tekken3_ttt1_models[p].generation=generation;continue;}
        /* The same files as the model in place: a native of this player
         * left its TTT1 moves, which moves the generations, not the guest
         * (GH#89: the previous member's guest read again for a native). */
        if(tekken3_ttt1_models[p].first_block && tekken3_ttt1_models[p].costume==costume && !strcmp(tekken3_ttt1_models[p].prefix,tekken3_ttt1_model_prefix(p))) {
            tekken3_ttt1_models[p].generation=generation;continue;
        }
        /* F32 E5: a native changed in an actor the game did not load again
         * through a loading choice (Ogre's cutscene: Heihachi in the human's
         * actor) while its header still holds the previous model's rows: the
         * stock header back first, before those rows' memory is rewritten. */
        if(native>=0 && tekken3_ttt1_original_base[p] && tekken3_ttt1_models[p].first_block &&
           psx_mod_read_word(TEKKEN3_MODELS+p*4)==tekken3_ttt1_original_base[p] &&
           psx_mod_read_word(tekken3_ttt1_original_base[p]+24)==tekken3_ttt1_models[p].memory+tekken3_ttt1_models[p].first_block) {
            for(unsigned i=0;i<384;i++)psx_mod_write_word(tekken3_ttt1_original_base[p]+i*4,original_header[p][i]);
            LOG_INFO("%s, P%u stock header back before another native's files",tekken3_ttt1_name_for(p),p+1);
        }
        tekken3_ttt1_models[p].generation=generation;tekken3_ttt1_models[p].costume=costume;
        /* original_base / original_header stay: they are Jin's stock header,
         * whatever the guest, and before_init needs them to put it back when
         * the game keeps the envelope loaded between two guests. */
        tekken3_ttt1_face_variant[p]=-1;tekken3_ttt1_shine_shown[p]=-1;tekken3_ttt1_face_state[p].expression=tekken3_ttt1_face_state[p].timer=0;
        if(tekken3_ttt1_read_model(p)){install_model(p);snprintf(tekken3_ttt1_models[p].prefix,sizeof tekken3_ttt1_models[p].prefix,"%s",tekken3_ttt1_model_prefix(p));}
        else {tekken3_ttt1_models[p].first_block=0;LOG_ERROR("%s, rejected",tekken3_ttt1_name_for(p));}
    }
}
/* The tiles moved out of the band's last rows (MOVE_X0, tekken3_ttt1_mod_internal.h). */
static MovedTile moved[2][MOVE_MAX];
static unsigned moved_count[2];
static void plan_moves(unsigned player) {
    moved_count[player]=0;
    if(player!=1)return;
    unsigned column_y[2]={MOVE_Y0,MOVE_Y0};
    for(unsigned o=0;o+8<tekken3_ttt1_models[player].textures_size;) {
        if(tekken3_rd32(tekken3_ttt1_models[player].textures+o)!=16)return;
        unsigned flags=tekken3_rd32(tekken3_ttt1_models[player].textures+o+4);o+=8;
        if(flags&8)o+=tekken3_rd32(tekken3_ttt1_models[player].textures+o);
        unsigned n=tekken3_rd32(tekken3_ttt1_models[player].textures+o);
        unsigned x=tekken3_rd16h(tekken3_ttt1_models[player].textures+o+4),y=tekken3_rd16h(tekken3_ttt1_models[player].textures+o+6);
        unsigned w=tekken3_rd16h(tekken3_ttt1_models[player].textures+o+8),h=tekken3_rd16h(tekken3_ttt1_models[player].textures+o+10);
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
        if(!placed)LOG_WARNING("%s, no room to move the tile at (%u,%u) %ux%u off the HUD palettes",
                           tekken3_ttt1_name_for(player),x,y,w,h);
    }
}
const MovedTile *tekken3_ttt1_moved_tile(unsigned player,unsigned bx,unsigned by,unsigned bx1,unsigned by1) {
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
static void upload_textures_now(unsigned player);
void tekken3_ttt1_upload_textures(unsigned player) {
    tekken3_ttt1_face_variant[player]=-1;tekken3_ttt1_shine_shown[player]=-1;
    tekken3_ttt1_icon_before_upload(player);
    if(player==1 && !moved_up)moved_save_under();
    upload_textures_now(player);
    if(player==1)moved_note_written();
    tekken3_ttt1_icon_after_upload(player);
}
/* Player 2's moved tiles again, after a screen put the icon sheet back. */
static void moved_show(void) {
    moved_save_under();
    tekken3_ttt1_shine_shown[1]=-1;    /* the tiles go back as imported: scroll them again */
    for(unsigned o=0;o+8<tekken3_ttt1_models[1].textures_size;) {
        if(tekken3_rd32(tekken3_ttt1_models[1].textures+o)!=16)break;
        unsigned flags=tekken3_rd32(tekken3_ttt1_models[1].textures+o+4);o+=8;
        if(flags&8)o+=tekken3_rd32(tekken3_ttt1_models[1].textures+o);
        unsigned n=tekken3_rd32(tekken3_ttt1_models[1].textures+o);
        unsigned x=tekken3_rd16h(tekken3_ttt1_models[1].textures+o+4),y=tekken3_rd16h(tekken3_ttt1_models[1].textures+o+6);
        unsigned w=tekken3_rd16h(tekken3_ttt1_models[1].textures+o+8),h=tekken3_rd16h(tekken3_ttt1_models[1].textures+o+10);
        const MovedTile *t=x+w>128 || y+h>128 || x/64!=(x+w-1)/64?NULL:
            tekken3_ttt1_moved_tile(1,x%64,y+(x>=64?128:0),x%64+w-1,y+(x>=64?128:0)+h-1);
        if(t)gr_vram_transfer_in(t->nx,t->ny,w,h,(const uint16_t*)(tekken3_ttt1_models[1].textures+o+12));
        o+=n;
    }
    moved_note_written();
}
/* The Embu (state 6) draws player 2's guest from the moved tiles too; no
 * Embu texture reads that page otherwise (only the stage, 512..703, and the
 * costume bands). Hidden there, Kunimitsu, Lee or Kazuya on player 2 lost
 * those tiles (B23). */
static void moved_tick(void) {
    unsigned state=tekken3_screen();
    static unsigned away;
    TEKKEN3_KEEP_HERE("mod.moved_tick.away",away);
    away=state==8 || state==11 || (state==6 && embu_guest_on(1))?0:away+1;
    if(away>=3)tekken3_ttt1_moved_tiles_hide();
    if(!moved_up && moved_count[1] && state==8 && tekken3_phase()>=TEKKEN3_FIGHT_PHASE_READY &&
       !initializing && psx_mod_read_byte(tekken3_ttt1_control) && guest_player(1) && tekken3_ttt1_original_base[1] &&
       psx_mod_read_word(tekken3_ttt1_original_base[1]+24)==tekken3_ttt1_models[1].memory+tekken3_ttt1_models[1].first_block)
        moved_show();
}
static void upload_textures_now(unsigned player) {
    plan_moves(player);
    TRACE("T9start|player=%u|texture_bytes=%u\n",player+1,tekken3_ttt1_models[player].textures_size);
    for (unsigned o=0;o+8<tekken3_ttt1_models[player].textures_size;) {
        if (tekken3_rd32(tekken3_ttt1_models[player].textures+o)!=16) return;
        unsigned flags=tekken3_rd32(tekken3_ttt1_models[player].textures+o+4);o+=8;
        /* The palette precedes its pixels in the stream. Hold it back instead
         * of uploading straight away: a tile we end up skipping must not leave
         * its CLUT behind, or it overwrites the palette another tile is using
         * and the fighter comes out in one flat colour. */
        unsigned clut=0;
        if (flags&8) { clut=o; o+=tekken3_rd32(tekken3_ttt1_models[player].textures+o); }
        unsigned n=tekken3_rd32(tekken3_ttt1_models[player].textures+o);
        unsigned x=tekken3_rd16h(tekken3_ttt1_models[player].textures+o+4), y=tekken3_rd16h(tekken3_ttt1_models[player].textures+o+6);
        unsigned w=tekken3_rd16h(tekken3_ttt1_models[player].textures+o+8), h=tekken3_rd16h(tekken3_ttt1_models[player].textures+o+10);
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
                LOG_WARNING("%s, texture tile at (%u,%u) %ux%u does not "
                        "fit the 128x128 costume fold; skipped to protect the rest",
                        tekken3_ttt1_name_for(player),x,y,w,h);
            }
            TRACE("T9|x=%3u|y=%3u|w=%3u|h=%3u|clut=%u|verdict=skip\n",x,y,w,h,clut?1:0);
            o+=n; continue;
        }
        TRACE("T9|x=%3u|y=%3u|w=%3u|h=%3u|clut=%u|verdict=ok\n",x,y,w,h,clut?1:0);
        if (clut)
            gr_vram_transfer_in(tekken3_rd16h(tekken3_ttt1_models[player].textures+clut+4),504+player*4+tekken3_rd16h(tekken3_ttt1_models[player].textures+clut+6),
                tekken3_rd16h(tekken3_ttt1_models[player].textures+clut+8),tekken3_rd16h(tekken3_ttt1_models[player].textures+clut+10),
                (const uint16_t*)(tekken3_ttt1_models[player].textures+clut+12));
        const MovedTile *t=tekken3_ttt1_moved_tile(player,x%64,y+(x>=64?128:0),x%64+w-1,y+(x>=64?128:0)+h-1);
        if(t)gr_vram_transfer_in(t->nx,t->ny,w,h,(const uint16_t*)(tekken3_ttt1_models[player].textures+o+12));
        else gr_vram_transfer_in(384+(x%64),player*256+y+(x>=64?128:0),
            w,h,(const uint16_t*)(tekken3_ttt1_models[player].textures+o+12));
        o+=n;
    }
}
/* GPU words of a guest's textured corners: each UV (u | v << 8, in the costume
 * band) gets the palette (corner 0) or the page (corner 1) of its material
 * (palette | 0x8000 for 8 bits), in the player's band or on a tile moved off
 * the HUD palettes. */
void tekken3_ttt1_material_words(unsigned player,unsigned mat,uint32_t *v,unsigned nv) {
    unsigned bx0=255,by0=255,bx1=0,by1=0,shift=mat&0x8000?1:2;  /* pixels per halfword: 2 (8bpp) or 4 */
    for(unsigned j=0;j<nv;j++) {
        unsigned bx=(v[j]&255)>>shift,by=v[j]>>8;
        if(bx<bx0)bx0=bx;if(bx>bx1)bx1=bx;if(by<by0)by0=by;if(by>by1)by1=by;
    }
    unsigned tpage=(mat&0x8000?0x86u:0x06u)+player*16;
    const MovedTile *t=moved_count[player]?tekken3_ttt1_moved_tile(player,bx0,by0,bx1,by1):NULL;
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
 * colours and command itself; the model only supplies UV, palette and page.
 * Returns the end of the packets, or 0 when they do not fit before `limit`. */
static uint32_t make_packets_native(uint32_t bundle,uint32_t out,uint32_t limit,unsigned player) {
    uint32_t m=psx_mod_read_word(bundle+16);
    uint32_t uv=m+psx_mod_read_half(m);
    uint32_t src=uv+psx_mod_read_half(uv);
    static const unsigned size[4]={32,40,40,52};
    static const unsigned opcode[4]={0x24,0x2c,0x34,0x3c};
    static const unsigned voff[4][4]={{12,20,28,0},{12,20,28,36},{12,24,36,0},{12,24,36,48}};
    for(unsigned kind=0;kind<4;kind++) {
        unsigned count=psx_mod_read_byte(src++),nv=(kind&1)?4:3;
        if(count*size[kind]>limit-out)return 0;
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
            tekken3_ttt1_material_words(player,mat,v,nv);
            for(unsigned j=0;j<nv;j++)psx_mod_write_word(out+voff[kind][j],v[j]);
            out+=size[kind];
        }
    }
    return out;
}
/* The packets of a player's last rebuild, [start, end): the cinematic
 * engine's extra actors copy them (src/tekken3_cine_actors.c). */
static uint32_t packets_start[2],packets_end[2];
int tekken3_ttt1_guest_packets(unsigned player,uint32_t *start,uint32_t *end) {
    if(player>1 || !packets_end[player]) return 0;
    *start=packets_start[player]; *end=packets_end[player];
    return 1;
}
void tekken3_ttt1_rebuild_packets(uint32_t base,unsigned player) {
    plan_moves(player);
    const uint32_t actor=tekken3_actor(player);
    /* The arena's two halves in turn: a rebuild while the game is drawing
     * (the Embu changes guests mid-scene) must not rewrite packets that the
     * frame being drawn still links. A guest takes about 70 KB. */
    const uint32_t start=tekken3_ttt1_arena[player]+arena_half[player]*131072;
    arena_half[player]^=1;
    const uint32_t limit=start+131072;
    uint32_t next=start;
    unsigned dropped=0;
    if(tekken3_ttt1_tracing()) { static int once; if(!once){ once=1;
        for(unsigned i=0;i<24;i++) {
            uint32_t pt=actor+0x4f0+i*40;
            TRACE("T6|part=%2u|row=%2u|bone=%2u|word0=%08X|bundle0=%08X|bundle1=%08X|mat=%08X\n",
                  i,psx_mod_read_byte(TEKKEN3_PART_ROW+i),psx_mod_read_byte(TEKKEN3_PART_BONE+i),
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
            unsigned row=psx_mod_read_byte(TEKKEN3_PART_ROW+i);
            unsigned bone=psx_mod_read_byte(TEKKEN3_PART_BONE+i);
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
                LOG_INFO("%s, WIRING part %u -> row %u "
                    "(bone %u)",tekken3_ttt1_name_for(player),i,row,bone);}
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
        unsigned row=psx_mod_read_byte(TEKKEN3_PART_ROW+i),bone=psx_mod_read_byte(TEKKEN3_PART_BONE+i);
        uint32_t part=actor+0x4f0+i*40, r=base+24+row*56;
        if(!psx_mod_read_word(r+40) || !psx_mod_read_word(r+4)) { psx_mod_write_word(part,0); continue; }
        unsigned pp=psx_mod_read_word(r+24)&0xff;
        psx_mod_write_word(part,2);
        psx_mod_write_word(part+4,actor+TEKKEN3_ACTOR_BONES+bone*TEKKEN3_BONE_SIZE);
        psx_mod_write_word(part+8,base+16+row*56);
        psx_mod_write_word(part+12,0);
        psx_mod_write_word(actor+TEKKEN3_ACTOR_BONES+bone*TEKKEN3_BONE_SIZE+64,psx_mod_read_word(actor+0x4f0+pp*40+4));
        tekken3_ttt1_accessory_rotation(actor+0xf74+bone*32,r);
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
        if(tekken3_ttt1_models[player].swings[row-21]) {         /* B199: its own bone, 22 / 23, under its parent */
            const unsigned bone=row-3;
            const uint32_t local=actor+0xf74+bone*32;
            psx_mod_write_word(actor+0x8f4+bone*68+64,actor+0x8f4+tekken3_ttt1_models[player].own_parent[bone-22]*68);
            tekken3_ttt1_accessory_rotation(local,r);
            for(unsigned k=0;k<3;k++)psx_mod_write_word(local+0x14+k*4,psx_mod_read_word(r+12+k*4));
            psx_mod_write_half(actor+0x1360+(bone-18)*2,0);   /* first frame: the rest pose */
            tekken3_ttt1_extra_tick[player]=1;
        }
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
            unsigned brow=psx_mod_read_byte(TEKKEN3_PART_ROW+i);
            unsigned bbone=psx_mod_read_byte(TEKKEN3_PART_BONE+i);
            uint32_t bpos=actor+0xf88+bbone*32;
            psx_mod_write_word(bpos,   psx_mod_read_word(base+24+brow*56+12));
            psx_mod_write_word(bpos+4, psx_mod_read_word(base+24+brow*56+16));
            psx_mod_write_word(bpos+8, psx_mod_read_word(base+24+brow*56+20));
            TRACE("T7|part=%2u|bone=%2u|row=%2u|x=%08X|y=%08X|z=%08X\n",
                  i,bbone,brow,psx_mod_read_word(bpos),psx_mod_read_word(bpos+4),
                  psx_mod_read_word(bpos+8));
        }
        if(!psx_mod_read_word(part)) continue;
        unsigned produced=0,fits=1;
        const uint32_t part_start=next;
        for(unsigned mesh=0;mesh<2 && fits;mesh++) {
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
                next=make_packets_native(bundle,next,limit,player);
                if(!next) { fits=0; break; }
                if(next!=before)produced++;
                TRACE("T8|part=%2u|mesh=%u|frame=%u|bundle=%08X|m=%08X|bytes=%u|"
                      "from=%08X|to=%08X\n",i,mesh,frame,bundle,
                      psx_mod_read_word(bundle+16),next-before,before,next);
                psx_mod_write_word(part+24+mesh*8+frame*4,next==before?0:before);
            }
        }
        /* No room left in this half: the part is not drawn. What follows is the
         * other half, or another effect's packets. */
        if(!fits || (!produced && limit-next<4*32)) { next=part_start; psx_mod_write_word(part,0); dropped++; continue; }
        /* A part whose meshes yield no primitive at all must be switched OFF,
         * not merely given a null packet pointer: the engine keeps drawing an
         * enabled part, and whatever pointer it finds - the stale one from the
         * native donor, or the next part's block - puts the display list into
         * the middle of somebody else's packets. Jun never has an empty part;
         * Kazuya's part 1 is empty. */
        /* The bone's position is copied BEFORE any disabling: the bones are
         * frames of reference for the other parts, and a bone left at zero
         * stretches the meshes attached to it. */
        unsigned row=psx_mod_read_byte(TEKKEN3_PART_ROW+i),bone=psx_mod_read_byte(TEKKEN3_PART_BONE+i);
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
            LOG_WARNING("%s, part %u without primitives, disabled "
                    "(bone %u kept)",tekken3_ttt1_name_for(player),i,bone);
        }
    }
    TRACE("T8total|player=%u|bytes=%u\n",player+1,next-start);
    LOG_INFO("%s, P%u prepared %u packet bytes",tekken3_ttt1_name_for(player),player+1,next-start);
    packets_start[player]=start; packets_end[player]=next;
    if(dropped)LOG_ERROR("%s, P%u packets overflow half the arena, %u part(s) not drawn",tekken3_ttt1_name_for(player),player+1,dropped);
    tekken3_ttt1_upload_textures(player);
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
        LOG_INFO("%s, P%u stock model at %08X, rows 1 / 19 at +%X / +%X",tekken3_ttt1_name_for(player),player+1,base,
                psx_mod_read_word(base+24+56)-base,psx_mod_read_word(base+24+19*56)-base);
    }
    return 1;
}
/* The actor's drawn parts (0x80035CE8) point at rows of this model. A Tekken
 * Force boss is loaded over several frames into an actor that was an enemy:
 * until its parts are set up again they still point at the enemy's model,
 * which the load overwrites. */
static int parts_of_model(uint32_t base,unsigned player) {
    for(unsigned i=1;i<22;i++) {
        const uint32_t part=tekken3_actor(player)+0x4f0+i*40;
        if(psx_mod_read_word(part) && psx_mod_read_word(part+8)!=base+16+psx_mod_read_byte(TEKKEN3_PART_ROW+i)*56)return 0;
    }
    return 1;
}
static void player_tick(unsigned player) {
    if (!guest_player(player)) return;
    /* Early fight substates still use fighter VRAM as a loading scratchpad.
     * Wait for the native actor/stage initialization before installing donor
     * packets and textures, otherwise a later MoveImage copies them on screen. */
    if(tekken3_screen()!=TEKKEN3_SCREEN_FIGHT || tekken3_phase()<TEKKEN3_FIGHT_PHASE_READY)return;
    uint32_t base=psx_mod_read_word(TEKKEN3_MODELS+player*4);
    if (base<0x80100000 || base>0x801f8000 ||
        psx_mod_read_word(base)!=27 || psx_mod_read_word(base+8)!=0x4b4d4433) return;
    if (psx_mod_read_word(base+24)==tekken3_ttt1_models[player].memory+tekken3_ttt1_models[player].first_block) {
        /* Mirror matches may share a model header, but GPU packets and VRAM
         * pages belong to the individual actor. */
        if(tekken3_ttt1_original_base[player]!=base) {
            tekken3_ttt1_original_base[player]=base;
            memcpy(original_header[player],original_header[1-player],sizeof original_header[player]);
        }
        uint32_t packet=tekken3_actor_word(player,0x4f0+40+24);
        if(packet && (packet<tekken3_ttt1_arena[player] || packet>=tekken3_ttt1_arena[player]+262144))tekken3_ttt1_rebuild_packets(base,player);
        return;
    }
    /* F32 mirror: one header for both actors, which the other player has
     * already grafted with the same files (the same native, the same
     * button). This actor draws it with its own packets and band. */
    unsigned other=1-player;
    if(tekken3_ttt1_native_model_player(player) && !tekken3_devil_jin_player(player) &&
       tekken3_ttt1_models[other].first_block && tekken3_ttt1_models[player].first_block &&
       psx_mod_read_word(TEKKEN3_MODELS+other*4)==base &&
       psx_mod_read_word(base+24)==tekken3_ttt1_models[other].memory+tekken3_ttt1_models[other].first_block &&
       tekken3_ttt1_models[player].costume==tekken3_ttt1_models[other].costume && !strcmp(tekken3_ttt1_models[player].prefix,tekken3_ttt1_models[other].prefix)) {
        uint32_t packet=tekken3_actor_word(player,0x4f0+40+24);
        if(tekken3_ttt1_original_base[player]!=base) {
            tekken3_ttt1_original_base[player]=base;
            memcpy(original_header[player],original_header[other],sizeof original_header[player]);
            LOG_INFO("%s, P%u shares P%u's grafted header at %08X",tekken3_ttt1_name_for(player),player+1,other+1,base);
            tekken3_ttt1_rebuild_packets(base,player);
        } else if(packet && (packet<tekken3_ttt1_arena[player] || packet>=tekken3_ttt1_arena[player]+262144))tekken3_ttt1_rebuild_packets(base,player);
        return;
    }
    if(!stock_envelope(base,player) || !parts_of_model(base,player))return;
    /* A Jin mirror may share one model header between both actors: replacing
     * it would redraw the plain Jin too. */
    if((tekken3_ttt1_native_model_player(player) || tekken3_jin_body_player(player)) && !guest_player(1-player) &&
       psx_mod_read_word(TEKKEN3_MODELS+(1-player)*4)==base) {
        static int said;
        if(!said){said=1;LOG_INFO("%s, P%u shares its model header with the other player, left as is",tekken3_ttt1_name_for(player),player+1);}
        return;
    }
    tekken3_ttt1_original_base[player]=base;
    for(unsigned i=0;i<384;i++) original_header[player][i]=psx_mod_read_word(base+i*4);
    psx_mod_write_word(base+16,tekken3_ttt1_models[player].memory+tekken3_ttt1_models[player].payload);
    for (unsigned i=0;i<27;i++)
        for (unsigned j=0;j<56;j+=4)
            psx_mod_write_word(base+24+i*56+j,psx_mod_read_word(tekken3_ttt1_models[player].memory+24+i*56+j));
    if(tekken3_ttt1_tracing()) for(unsigned i=0;i<27;i++) {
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
        LOG_INFO("%s, blanked native mesh slots 24..26 (experiment)",tekken3_ttt1_name_for(player));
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
        LOG_INFO("%s, blanked words 0 and 1 of slots 24..26",tekken3_ttt1_name_for(player));
    }
    tekken3_ttt1_rebuild_packets(base,player);
    psx_mod_write_word(tekken3_ttt1_control+4,base);
    psx_mod_write_word(tekken3_ttt1_control+8,psx_mod_read_word(tekken3_ttt1_control+8)+1);
    LOG_INFO("%s, P%u model header replaced at %08X",tekken3_ttt1_name_for(player),player+1,base);
}
/* A cinematic changed this player's character (src/tekken3_cine.c, `swap`)
 * and the game has just loaded its files, in the middle of a frame: a guest
 * is grafted now, not at the next tick, or the frame would draw stock Jin.
 * Its model read again (tekken3_guest_follow moved its generation); a graft
 * of the guest before it on the same Jin envelope (no file changed, the
 * loader left it) gives the stock header back first. */
void tekken3_ttt1_guest_now(unsigned player) {
    if(player>1 || !tekken3_ttt1_control)return;
    tekken3_ttt1_hand_epoch++;
    /* Followed again whatever its generation: the guest tick may have read
     * it during the load, with the segment before (a preload's real reads
     * last ~30 frames), and the same files are not read twice anyway. */
    tekken3_ttt1_models[player].generation=~0u;
    tekken3_ttt1_follow_models();
    if(!guest_player(player))return;
    uint32_t base=psx_mod_read_word(TEKKEN3_MODELS+player*4);
    if(base==tekken3_ttt1_original_base[player] && psx_mod_read_word(base+24)!=base+0x620)
        for(unsigned i=0;i<384;i++)psx_mod_write_word(base+i*4,original_header[player][i]);
    psx_mod_write_byte(tekken3_ttt1_control,1); psx_mod_write_byte(tekken3_ttt1_control+12,2);   /* a guest in the fight (tekken3_ttt1_select) */
    player_tick(player);
}
/* The player's actor is drawn with its guest's rows (src/tekken3_ttt1_wolf.c). */
int tekken3_ttt1_guest_grafted(unsigned player) {
    if(player>1 || !tekken3_ttt1_control || !tekken3_ttt1_models[player].first_block || !guest_player(player))return 0;
    uint32_t base=psx_mod_read_word(TEKKEN3_MODELS+player*4);
    return base>=0x80100000 && base<=0x801f8000 &&
        psx_mod_read_word(base+24)==tekken3_ttt1_models[player].memory+tekken3_ttt1_models[player].first_block;
}
/* The model whose rows carry a player's guest skeleton, the fight's Jin
 * envelope or the Embu's active model; 0 for a native actor. Native poses
 * are converted to the guest's bone bases while it is set. */
uint32_t tekken3_ttt1_guest_skeleton(unsigned player) {
    if(player>1)return 0;
    /* A native fighter on its TTT1 moves (mode 4) keeps its own bases, but a
     * native grafted with its TTT1 model (F32 E5, E6): its TTT1 poses go
     * on it as they are. */
    unsigned mode=tekken3_ttt1_player_motion_mode(player);
    if(mode==4 && tekken3_ttt1_original_base[player] &&
       tekken3_ttt1_native_model_player(player) && tekken3_ttt1_models[player].first_block &&
       psx_mod_read_word(TEKKEN3_MODELS+player*4)==tekken3_ttt1_original_base[player] &&
       psx_mod_read_word(tekken3_ttt1_original_base[player]+24)==tekken3_ttt1_models[player].memory+tekken3_ttt1_models[player].first_block)
        return tekken3_ttt1_original_base[player];
    if(mode)return mode!=4?tekken3_ttt1_original_base[player]:0;
    return tekken3_screen()==TEKKEN3_SCREEN_EMBU && tekken3_ttt1_embu_base[player]==psx_mod_read_word(TEKKEN3_EMBU_MODELS+player*4)?tekken3_ttt1_embu_base[player]:0;
}
static void guest_tick(void) {
    if (!psx_mod_game_started()) { tekken3_state_startup(0); return; }
    if (!attempted) { attempted=1; load_assets(); }
    if (!tekken3_ttt1_control) { tekken3_state_startup(1); return; }
    tekken3_ttt1_face_round_start();
    /* The loading screen names each player's fighter and costume: the
     * request only stands for Jin in his punch costume. */
    if(tekken3_screen()==TEKKEN3_SCREEN_LOADING)
        for(unsigned p=0;p<2;p++)
            if(tekken3_ttt1_devil_jin[p] && (psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2)!=TEKKEN3_T3_JIN ||
                                (psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+p*2)&3)!=0))
                tekken3_devil_jin_set(p,0);
    tekken3_ttt1_jin_body_loading();
    tekken3_ttt1_follow_models();
    tekken3_ttt1_embu_tick();
    tekken3_ttt1_selector_tick();
    tekken3_ttt1_voices_tick();
    /* Before the return below: a reset leaves the fight with the flag down,
     * and the selector's icons must come back all the same. */
    tekken3_ttt1_icon_tick();
    moved_tick();
    semi_tick();
    tekken3_ttt1_attack_label_tick();      /* natives' fights too */
    tekken3_ttt1_ball_sword_tick();
    /* The Embu's natives on their TTT1 models blink too (F32 E5): no fight flag there. */
    if(tekken3_screen()==TEKKEN3_SCREEN_EMBU)for(unsigned player=0;player<2;player++)tekken3_ttt1_native_face_tick(player);
    tekken3_state_startup(1);      /* the roster and the catalogues are up: a state may load */
    if (initializing || !psx_mod_read_byte(tekken3_ttt1_control)) return;
    for(unsigned player=0;player<2;player++)player_tick(player);
    for(unsigned player=0;player<2;player++)tekken3_ttt1_movelist_tick(player);
    tekken3_ttt1_combo_tick();
    tekken3_ttt1_combat_tick();
    for(unsigned player=0;player<2;player++)tekken3_ttt1_native_face_tick(player);
}
PSX_MOD_CONSTRUCTOR(register_ttt1_characters) {
    (void)psx_mod_register_vblank_plugin("tekken3.ttt1-characters",guest_tick);
    (void)psx_mod_register_activation_plugin("tekken3.ttt1-embu",tekken3_ttt1_activate_embu);
}
/* What tekken3_player.c reads of a player here (tekken3_player.h): the flag
 * block, the graft, Devil Jin's request, the Embu's side. Read only. */
void tekken3_mod_player_inputs(unsigned player,Tekken3ModInputs *in) {
    memset(in,0,sizeof *in);
    in->embu_cast=in->embu_part=in->embu_want=in->embu_variant=-1;
    in->model_files="";
    if(player>1)return;
    in->control=tekken3_ttt1_control!=0;
    if(tekken3_ttt1_control){in->fight_flag=psx_mod_read_byte(tekken3_ttt1_control);in->guest_mode=psx_mod_read_byte(tekken3_ttt1_control+12);}
    in->initializing=initializing!=0;
    in->devil_jin=tekken3_ttt1_devil_jin[player]!=0;
    in->devil_jin_moves=tekken3_ttt1_devil_jin_moves_installed()!=0;
    if(tekken3_ttt1_models[player].first_block) {
        uint32_t rows=tekken3_ttt1_models[player].memory+tekken3_ttt1_models[player].first_block,base=psx_mod_read_word(TEKKEN3_MODELS+player*4);
        in->envelope_rows=tekken3_ttt1_original_base[player] && base==tekken3_ttt1_original_base[player] && psx_mod_read_word(base+24)==rows;
        in->actor_rows=base>=0x80100000 && base<=0x801f8000 && psx_mod_read_word(base+24)==rows;
        in->model_files=tekken3_ttt1_models[player].prefix;
    }
    in->embu_native=tekken3_ttt1_embu_native_drawn(player)!=0;
    in->embu_cast=(int8_t)tekken3_ttt1_embu_native(player);
    if(tekken3_ttt1_embu_base[player])in->embu_part=(int8_t)tekken3_ttt1_embu_part[player];
    if(tekken3_ttt1_embu_want[player]>=0) {
        in->embu_want=(int8_t)tekken3_ttt1_native_models[tekken3_ttt1_embu_want[player]].id;in->embu_variant=(int8_t)tekken3_ttt1_embu_variant[player];
    }
}
/* What this module keeps in save states (tekken3_state.h): the models in place and the graft, and what it moved in video memory. */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(mod,tekken3_ttt1_models); TEKKEN3_KEEP(mod,arena_half); TEKKEN3_KEEP(mod,original_header);
    TEKKEN3_KEEP(mod,tekken3_ttt1_original_base); TEKKEN3_KEEP(mod,initializing); TEKKEN3_KEEP(mod,moved);
    TEKKEN3_KEEP(mod,moved_count); TEKKEN3_KEEP(mod,move_under); TEKKEN3_KEEP(mod,move_written);
    TEKKEN3_KEEP(mod,moved_up); TEKKEN3_KEEP(mod,packets_start); TEKKEN3_KEEP(mod,packets_end);
    TEKKEN3_KEEP_BLOCK(mod,tekken3_ttt1_control); TEKKEN3_KEEP_BLOCK(mod,tekken3_ttt1_arena[0]);
    TEKKEN3_KEEP_BLOCK(mod,tekken3_ttt1_arena[1]); TEKKEN3_KEEP_BLOCK(mod,tekken3_ttt1_models[0].memory);
    TEKKEN3_KEEP_BLOCK(mod,tekken3_ttt1_models[1].memory);
}
