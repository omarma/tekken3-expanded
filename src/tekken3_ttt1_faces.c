/* Faces of the grafted models: TTT1's face expressions, Tetsujin's and Kinjin's scrolling
 * reflection (F38), and the natives' faces and cries on their TTT1 models (B194, B213). */
#include "tekken3_game.h"
#include "tekken3_bytes.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_ttt1_mod_internal.h"
#include "tekken3_cine.h"
#include "tekken3_ttt1_combat.h"
#include "gpu_render.h"
#include "tekken3_state.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "TTT1 faces"
#include "tekken3_log.h"
#include "mod_plugins.h"

int tekken3_ttt1_face_variant[2]={-1,-1};     /* expression whose image is in VRAM, -1 unknown */
FaceState tekken3_ttt1_face_state[2];
/* F38: TTT1 gives models 100 and 107 (Tetsujin, Kinjin) a reflection that slides
 * with the camera (set_character_extra_parts 0x801650D8 -> table 0x8019FA4C,
 * draw_scrolling_tiles 0x80167CF8). Two 8-bit tiles of the costume band, in
 * halfwords: (0, 64) 64 x 64 and (64, 64) 32 x 64, which every textured polygon
 * of the body reads. The import keeps both in place; only the scroll is ours. */
typedef struct { unsigned x,y,w,h; } ShineTile;
static const ShineTile shine_tiles[2]={{0,64,64,64},{64,64,32,64}};
int tekken3_ttt1_shine_shown[2]={-1,-1};    /* offsets (dx | dy << 8) in VRAM, -1 unknown */
void tekken3_ttt1_read_shine(unsigned player) {
    GuestModel *m=&tekken3_ttt1_models[player];
    m->shine_image[0]=m->shine_image[1]=0;
    const char *prefix=tekken3_ttt1_model_prefix(player);
    if(!prefix || strncmp(prefix,"Tetsujin-",9))return;
    for(unsigned i=0;i<2;i++)
        if(!(m->shine_image[i]=tekken3_ttt1_tim_image(m,shine_tiles[i].x,shine_tiles[i].y,shine_tiles[i].w,shine_tiles[i].h))) {
            LOG_AS(WARNING, "TTT1 models", "%s, reflection tile (%u,%u) not in the textures, no reflection",
                    tekken3_ttt1_name_for(player),shine_tiles[i].x,shine_tiles[i].y);
            m->shine_image[0]=0;return;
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
    tekken3_ttt1_face_state[player].timer=duration;
    /* An expression the costume lacks changes nothing, as 80104CE0. */
    if(expression<=tekken3_ttt1_models[player].face_count)tekken3_ttt1_face_state[player].expression=expression;
}
/* Puts the .tim pixels at `image` (w x h halfwords) over the costume band's image at
 * (x, y), where the band lies in VRAM (folded at x 64, a tile moved off the HUD's
 * palettes included); 0 if that image cannot be in the band. */
static int band_image_put(unsigned player,unsigned x,unsigned y,unsigned w,unsigned h,unsigned image) {
    if(x+w>128 || y+h>128 || x/64!=(x+w-1)/64)return 0;
    unsigned by=y+(x>=64?128:0);
    const MovedTile *t=tekken3_ttt1_moved_tile(player,x%64,by,x%64+w-1,by+h-1);
    gr_vram_transfer_in(t?t->nx+x%64-t->bx:384+x%64,t?t->ny+by-t->by:player*256+by,w,h,
                        (const uint16_t*)(tekken3_ttt1_models[player].textures+image));
    return 1;
}
void tekken3_ttt1_face_tick(unsigned player,int advanced,int expression,unsigned duration,unsigned flag) {
    GuestModel *m=&tekken3_ttt1_models[player];
    if(player>1 || !tekken3_ttt1_control || !m->face_image[0])return;
    /* A cinematic's `eyes` and `face` (src/tekken3_cine.c): closed is the
     * costume's blink image, held; open the plain face, or 0x100 + n its
     * expression n (Lee's smile, 3), without blinking. */
    int eyes=tekken3_cine_eyes(player);
    if(eyes>=0) {
        unsigned e=eyes>=0x100?(unsigned)eyes-0x100:eyes?m->face_blink:0;
        tekken3_ttt1_face_state[player].expression=e<=m->face_count?e:0; tekken3_ttt1_face_state[player].timer=0; advanced=0;
    }
    if(advanced) {
        static uint32_t seed=0x3039;
        TEKKEN3_KEEP_HERE("faces.tick.seed",seed);
        if(expression>=0)face_set(player,(unsigned)expression,duration);
        if((flag==1 || flag==2) && m->face_flag[flag-1]<=FACE_MAX)face_set(player,m->face_flag[flag-1],2);
        if(tekken3_ttt1_face_state[player].timer)tekken3_ttt1_face_state[player].timer--;
        else if(tekken3_ttt1_face_state[player].expression) {
            seed=seed*0x41c64e6d+0x3039;
            face_set(player,0,((seed>>16)&0xfe)|1);
        } else face_set(player,m->face_blink,3);
    }
    unsigned e=tekken3_ttt1_face_state[player].expression;
    if(tekken3_ttt1_face_variant[player]==(int)e)return;
    if(!band_image_put(player,m->face_x,m->face_y,m->face_w,m->face_h,m->face_image[e]))return;
    /* B196: Jin's forehead follows, as in 80104C64 (the Omen's Devil mark). */
    if(m->brow_image[0])
        band_image_put(player,m->brow_x,m->brow_y,m->brow_w,m->brow_h,m->brow_image[e==m->brow_expression]);
    tekken3_ttt1_face_variant[player]=(int)e;
    LOG_TRACE(TEKKEN3_TRACE_FACES, "P%u expression %u",player+1,e);
}
/* F38: each frame TTT1 copies the tile back over itself from a spare copy,
 * turned by dx = ((-yaw >> 6) & 63) * w / 64 halfwords (stage camera +4: one
 * camera turn slides it one tile width) and dy = ((u8)root >> 2) * h / 64 rows
 * (fighter +0x22: the second channel of the animation's root offset, which is
 * the T3 actor's +0x26). Same camera struct in T3 (0x800A85C0, yaw at +4). The
 * spare copy is the .tim's own pixels; the result goes where the face tick
 * would write that tile (moved off the HUD palettes or not). */
void tekken3_ttt1_shine_tick(unsigned player) {
    GuestModel *m=&tekken3_ttt1_models[player];
    if(player>1 || !tekken3_ttt1_control || !m->shine_image[0])return;
    int32_t yaw=(int32_t)psx_mod_read_word(0x800a85c4u);
    unsigned root=tekken3_actor_byte(player,0x26);
    unsigned a=(unsigned)(-yaw>>6)&63,b=root>>2;
    if(tekken3_ttt1_shine_shown[player]==(int)(a|b<<8))return;
    static uint16_t buffer[64*64];
    for(unsigned i=0;i<2;i++) {
        const ShineTile *s=&shine_tiles[i];
        unsigned dx=(a*s->w/64)&63,dy=b*s->h/64;
        const unsigned char *src=m->textures+m->shine_image[i];
        for(unsigned y=0;y<s->h;y++)
            for(unsigned x=0;x<s->w;x++)
                buffer[y*s->w+x]=tekken3_rd16h(src+2*(((y+dy)%s->h)*s->w+(x+dx)%s->w));
        unsigned by=s->y+(s->x>=64?128:0);
        const MovedTile *t=tekken3_ttt1_moved_tile(player,s->x%64,by,s->x%64+s->w-1,by+s->h-1);
        gr_vram_transfer_in(t?t->nx:384+s->x%64,t?t->ny:player*256+by,s->w,s->h,buffer);
    }
    tekken3_ttt1_shine_shown[player]=(int)(a|b<<8);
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
 * moves (mode 4) the combat tick drives it, the moves' expression properties included. */
enum { FACE_CODE_FIRST=0x80033d0cu, FACE_CODE_END=0x80034844u };
static int native_face_ready(unsigned player) {
    return tekken3_ttt1_native_model_player(player) && !tekken3_devil_jin_player(player) &&
           tekken3_ttt1_guest_skeleton(player) && tekken3_ttt1_models[player].face_image[0];
}
/* For tekken3_ttt1_combat.c: a native on its TTT1 model whose face it drives on TTT1 moves. */
int tekken3_ttt1_native_faces(unsigned player) {return player<2 && native_face_ready(player);}
/* Tekken 3's board also shows a cry (0x801A1C74, called by its move sound routine 0x801A104C):
 * when Paul, Law, Hwoarang or Xiaoyu shouts an attack cry (voice group 2, 0x2000 + n: the move's
 * own cry on its first frame, or the cry drawn at an attack's start), the face takes expression
 * 3 (Hwoarang: 5) for a time set by the cry. TTT1 dropped it (its voice routine no longer calls
 * the face). The PS1's twin of that routine is 80040EA0, which plays those two cries through
 * 80040C90 from 800410E8 and 800417F8; tekken3_ttt1_voices.c passes them here.
 * On TTT1 moves (mode 4, a design choice: TTT1 itself has no cry) the attack cries are mostly
 * in the moves' sound scripts (80041588), and 80040C90 gets the native's own cry index
 * (native_cry): the same table gives its face and time. tekken3_ttt1_combat.c takes it.
 * B213 (design choice, 2026-12-06: the same faces whatever the moves): a script's cry shows the
 * face on Tekken 3 moves too, where the board's routine shows none; and on DR moves, whose cries
 * are the DR voice bank's (tekken3_ttt1_voices.c), other voices than the board's, the face holds
 * for the time the cry sounds (tekken3_ttt1_native_face_bank_cry). */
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
    if(player>1 || command>>12!=2 || !tekken3_ttt1_native_faces(player) ||
       (return_address!=CRY_MOVE_RETURN && return_address!=CRY_DRAWN_RETURN && return_address!=CRY_SCRIPT_RETURN))return;
    unsigned n=command&0xfff;
    for(unsigned i=0;i<sizeof face_cries/sizeof *face_cries;i++)
        if(face_cries[i].character==character && n<9 && face_cries[i].frames[n]) {
            face_cry[player]=face_cries[i].expression;face_cry_frames[player]=face_cries[i].frames[n];
            LOG_TRACE(TEKKEN3_TRACE_HAND_PROBE, "native P%u cry %04X -> expression %u for %u frames",player+1,command,
                        face_cries[i].expression,face_cries[i].frames[n]);
        }
}
/* An attack cry of the native's voice bank (its DR moves), `frames` long. */
void tekken3_ttt1_native_face_bank_cry(unsigned player,unsigned character,unsigned command,unsigned frames) {
    if(player>1 || !frames || !tekken3_ttt1_native_faces(player))return;
    for(unsigned i=0;i<sizeof face_cries/sizeof *face_cries;i++)
        if(face_cries[i].character==character) {
            face_cry[player]=face_cries[i].expression;face_cry_frames[player]=frames;
            LOG_TRACE(TEKKEN3_TRACE_HAND_PROBE, "native P%u cry %04X -> expression %u for %u frames (voice bank)",player+1,command,
                        face_cries[i].expression,frames);
        }
}
/* For tekken3_ttt1_combat.c on TTT1 moves: the cry kept since the last tick, -1 if none. */
int tekken3_ttt1_native_face_cry_take(unsigned player,unsigned *frames) {
    if(player>1 || face_cry[player]<0)return -1;
    int e=face_cry[player];face_cry[player]=-1;*frames=face_cry_frames[player];
    return e;
}
void tekken3_ttt1_native_face_tick(unsigned player) {
    if(!native_face_ready(player))return;
    const uint32_t actor=tekken3_actor(player);
    static int probe=-1,was[2]={-1,-1};
    if(probe<0)probe=tekken3_trace_on(TEKKEN3_TRACE_HAND_PROBE);
    if(tekken3_ttt1_player_motion_mode(player)==4)return;     /* tekken3_ttt1_combat.c */
    /* The game advanced if the record or its frame changed (not in a pause); a cinematic holds
     * its record's frame and advances its own. */
    static uint32_t last_record[2];
    TEKKEN3_KEEP_HERE("faces.native.last_record",last_record);
    static unsigned last_frame[2];
    TEKKEN3_KEEP_HERE("faces.native.last_frame",last_frame);
    static int last_cine[2]={-1,-1};
    TEKKEN3_KEEP_HERE("faces.native.last_cine",last_cine);
    uint32_t record=psx_mod_read_word(actor+0x54);
    unsigned frame=psx_mod_read_half(actor+0x58);
    int advanced=record!=last_record[player] || frame!=last_frame[player];
    int cine=tekken3_cine_engine_frame();
    if(cine>=0 && cine!=last_cine[player])advanced=1;
    last_record[player]=record;last_frame[player]=frame;last_cine[player]=cine;
    unsigned flag=0;
    /* B213: hit by a player on a pack (a guest, a native on its TTT1 or DR moves), the fighter
     * plays that pack's reaction records, in the mod's memory: same layout, same two flags. */
    if(advanced && ((record>=0x80000000u && record<0x80200000u) || tekken3_ttt1_pack_record(record))) {
        uint32_t bits=psx_mod_read_word(record+0x24);
        flag=bits&0x40000?1:(psx_mod_read_word(record+4)&4) && !(bits&0x40000000)?2:0;
    }
    int cry=advanced?face_cry[player]:-1;
    if(advanced)face_cry[player]=-1;
    tekken3_ttt1_face_tick(player,advanced,cry,cry>=0?face_cry_frames[player]:0,flag);
    if(probe && was[player]!=(int)tekken3_ttt1_face_state[player].expression)
        LOG_TRACE(TEKKEN3_TRACE_HAND_PROBE, "native P%u expression %u",player+1,tekken3_ttt1_face_state[player].expression);
    was[player]=(int)tekken3_ttt1_face_state[player].expression;
}
/* Trace "faces" (tools/test_b221_throw_ko_face.py): the expression a fighter on a pack shows each
 * time its move changes (record: its index in the pack, -1 for another), with the replay state. */
void tekken3_ttt1_face_trace(unsigned player,int record,unsigned frame) {
    if(player>1)return;
    LOG_TRACE(TEKKEN3_TRACE_FACES, "P%u move record %d frame %u expression %u replay %u",player+1,record,frame,
              tekken3_ttt1_face_state[player].expression,psx_mod_read_word(TEKKEN3_REPLAY_STATE));
}
/* B221 (GH#276): the face back to neutral as each round starts, the replay's
 * recording (0x8009BCA8 = 7) starting again: the round's intro, also after the
 * loading screen of the next fight. The face machine only runs while a
 * fighter's move advances, and its state stayed with the model, so the
 * expression running when the last round ended came back with the next one
 * (Law's win pose cry, 42 of its 70 frames, over the next intro). TTT1 clears
 * both fighters' faces as each round starts (round_start_step 80166440 calls
 * fighter_face_hands_reset 801654EC: expression and timer 0). */
void tekken3_ttt1_face_round_start(void) {
    static uint32_t last;
    uint32_t replay=psx_mod_read_word(TEKKEN3_REPLAY_STATE);
    if(replay==7 && last!=7) {
        for(unsigned p=0;p<2;p++)tekken3_ttt1_face_state[p].expression=tekken3_ttt1_face_state[p].timer=0;
        LOG_TRACE(TEKKEN3_TRACE_FACES, "round start, faces neutral");
    }
    last=replay;
}
/* Trace topic hand-probe: a native's face on TTT1 moves, logged as native_face_tick does
 * (tekken3_ttt1_combat.c calls it after its face tick). */
void tekken3_ttt1_native_face_probe(unsigned player) {
    static int probe=-1,was[2]={-1,-1};
    if(probe<0)probe=tekken3_trace_on(TEKKEN3_TRACE_HAND_PROBE);
    if(!probe || player>1)return;
    if(was[player]!=(int)tekken3_ttt1_face_state[player].expression)
        LOG_TRACE(TEKKEN3_TRACE_HAND_PROBE, "native P%u expression %u (TTT1 moves)",player+1,tekken3_ttt1_face_state[player].expression);
    was[player]=(int)tekken3_ttt1_face_state[player].expression;
}
extern void __real_func_800293BC(CPUState *cpu);
void __wrap_func_800293BC(CPUState *cpu) {
    if((cpu->pc==0 || cpu->pc==0x800293bc) && cpu->gpr[31]>=FACE_CODE_FIRST && cpu->gpr[31]<FACE_CODE_END &&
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
/* What this module keeps in save states (tekken3_state.h). */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(faces,tekken3_ttt1_face_variant); TEKKEN3_KEEP(faces,tekken3_ttt1_face_state);
    TEKKEN3_KEEP(faces,tekken3_ttt1_shine_shown); TEKKEN3_KEEP(faces,face_cry);
    TEKKEN3_KEEP(faces,face_cry_frames);
}
