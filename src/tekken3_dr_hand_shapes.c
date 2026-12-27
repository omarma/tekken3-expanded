/* DR's finger movements on a fighter's hands (<moves prefix>-hands-P<n>.bin beside the DR pack, one
 * file per model of the character, tools/psp/dr_v2/hand_shapes.py). */
#include "mod_plugins.h"
#include "psx_runtime.h"
#include "tekken3_game.h"
#include "tekken3_dr_hands.h"
#include "tekken3_ttt1_assets.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_ttt1_mod_internal.h"
#include "tekken3_state.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "DR hand shapes"
#include "tekken3_log.h"

/* A TTT1 model's hand has 17 vertex lists, from the open hand to the fist, and the game's gauge shows four
 * of them; DR moves every finger on its own. The file holds vertex lists made for this very model (its hand's
 * own vertices, in its own order, carried by DR's fingers) and, for some records of the pack, which list each
 * hand shows from which frame on: DR's movement frame by frame, its blends included. A record the file has
 * nothing for keeps the game's gauge.
 * A model built with DR's hands has a list for each of DR's fixed poses (its long table, tekken3_dr_hands.c); its
 * file holds the hand animations, and between them the table goes on.
 *
 * Layout (little endian): "JHS1", u32 version 1 (made for a TTT1 model) or 2 (for one with DR's hands), u32 record count n, u32 vertices of a hand (0 and 1), u32
 * lists of each hand, u32 offset of each hand's lists (3 s16 a vertex), zeros to 40, n u32 offsets (0: none),
 * at each a u16 event count, a u16 blend in frames from the hand shown before, then (u16 frame, u16 list of
 * hand 0, u16 list of hand 1) in the order of the frames. */
enum { HEAD=40, VERTICES=TEKKEN3_DR_HAND_VERTICES, SIZE_MAX_FILE=4<<20, LEAVE=8 };   /* LEAVE: frames back to the gauge's hand */
typedef struct { unsigned generation,costume; int attempted; char prefix[48];
                 uint8_t *data; uint32_t size,version,records,vertices[2],lists[2],at[2]; } ShapeFile;
typedef struct { int placed,in,record,frame; unsigned count,age,length;
                 int16_t from[VERTICES][3],now[VERTICES][3]; } ShownHand;
static ShapeFile files[2];
static ShownHand shown[2][2];

static uint32_t word_at(const ShapeFile *f,uint32_t at) { uint32_t w; memcpy(&w,f->data+at,4); return w; }
static unsigned half_at(const ShapeFile *f,uint32_t at) { uint16_t w; memcpy(&w,f->data+at,2); return w; }

/* Every offset and list number checked once, so that nothing is checked again while the file plays. */
static int sound(const ShapeFile *f) {
    if(f->records>65536 || HEAD+4ull*f->records>f->size)return 0;
    for(unsigned h=0;h<2;h++)
        if(!f->vertices[h] || f->vertices[h]>VERTICES || !f->lists[h] || f->lists[h]>65535 ||
           f->at[h]+6ull*f->vertices[h]*f->lists[h]>f->size)return 0;
    for(uint32_t r=0;r<f->records;r++) {
        uint32_t at=word_at(f,HEAD+4*r);
        if(!at)continue;
        if(at+4ull>f->size)return 0;
        unsigned n=half_at(f,at);
        if(!n || at+4ull+6ull*n>f->size)return 0;
        for(unsigned i=0;i<n;i++)
            for(unsigned h=0;h<2;h++)if(half_at(f,at+4+6*i+2+2*h)>=f->lists[h])return 0;
    }
    return 1;
}
/* The file of the player's pack of moves for the model that draws them; NULL without one. */
static const ShapeFile *shape_file(unsigned p) {
    ShapeFile *f=&files[p];
    unsigned generation=tekken3_guest_moves_generation(p);
    const char *model=tekken3_ttt1_models[p].prefix;
    unsigned costume=tekken3_ttt1_models[p].costume;          /* the model's file: P<costume + 1> */
    if(f->attempted && f->generation==generation && f->costume==costume && !strcmp(f->prefix,model))return f->data?f:NULL;
    free(f->data);
    memset(f,0,sizeof *f);
    memset(shown[p],0,sizeof shown[p]);
    f->attempted=1; f->generation=generation; f->costume=costume; snprintf(f->prefix,sizeof f->prefix,"%s",model);
    const char *root=tekken3_ttt1_asset_root(),*moves=tekken3_guest_moves_prefix_for(p);
    char path[4096];
    if(!root || !moves || snprintf(path,sizeof path,"%s/%s-hands-P%u.bin",root,moves,costume+1)>=(int)sizeof path)return NULL;
    FILE *in=fopen(path,"rb");
    if(!in)return NULL;
    fseek(in,0,SEEK_END); long n=ftell(in); fseek(in,0,SEEK_SET);
    f->data=n>=HEAD && n<=SIZE_MAX_FILE?malloc((size_t)n):NULL;
    if(f->data && fread(f->data,1,(size_t)n,in)==(size_t)n && !memcmp(f->data,"JHS1",4) && (word_at(f,4)==1 || word_at(f,4)==2)) {
        f->size=(uint32_t)n; f->version=word_at(f,4); f->records=word_at(f,8);
        for(unsigned h=0;h<2;h++) { f->vertices[h]=word_at(f,12+4*h); f->lists[h]=word_at(f,20+4*h); f->at[h]=word_at(f,28+4*h); }
    }
    fclose(in);
    if(!f->size || !sound(f)) {
        LOG_WARNING("%s: not a hand shape file, the game's hands stay",path);
        free(f->data); f->data=NULL; f->size=0;
        return NULL;
    }
    LOG_INFO("P%u %s: DR's fingers on %s P%u, %u and %u lists",p+1,moves,model,costume+1,f->lists[0],f->lists[1]);
    return f;
}
/* Hand h of player p this frame: its vertices, or NULL for the hand the game shows. own: the vertices of the
 * list the game just chose, count of them; dr_model: the model has DR's hands (a long table). Called once a frame for each hand; a frame of the move that lasts
 * (a pause, a freeze) moves nothing. */
const int16_t (*tekken3_dr_hand_shape(unsigned p,unsigned h,int dr_model,const int16_t (*own)[3],unsigned count))[3] {
    if(p>1 || h>1)return NULL;
    const ShapeFile *f=shape_file(p);
    ShownHand *s=&shown[p][h];
    if(!f || count!=f->vertices[h] || f->version!=(dr_model?2u:1u)) { s->placed=0; return NULL; }
    uint32_t me=tekken3_actor(p);
    int record=tekken3_ttt1_record_index(p,psx_mod_read_word(me+0x54)),frame=(int)psx_mod_read_half(me+0x58);
    const uint8_t *list=NULL;
    unsigned enter=1;
    uint32_t at=record>=0 && (uint32_t)record<f->records?word_at(f,HEAD+4*(uint32_t)record):0;
    if(at) {
        unsigned n=half_at(f,at),i=0;
        while(i+1<n && half_at(f,at+4+6*(i+1))<=(unsigned)frame)i++;
        list=f->data+f->at[h]+6u*f->vertices[h]*half_at(f,at+4+6*i+2+2*h);
        enter=half_at(f,at+2);
    }
    int in=list!=NULL;
    if(!s->placed || s->count!=count)s->age=s->length=0;
    else if(in!=s->in || (in && record!=s->record)) {      /* from the hand as it is now */
        memcpy(s->from,s->now,count*sizeof s->from[0]);
        s->age=0; s->length=in?enter:LEAVE;
    } else if((record!=s->record || frame!=s->frame) && s->age<s->length)s->age++;
    int blending=s->age+1<s->length;
    for(unsigned i=0;i<count;i++)for(unsigned k=0;k<3;k++) {
        int16_t v;
        if(in)memcpy(&v,list+6*i+2*k,2);
        else v=own[i][k];
        if(blending)v=(int16_t)(s->from[i][k]+(v-s->from[i][k])*(int)(s->age+1)/(int)s->length);
        s->now[i][k]=v;
    }
    LOG_TRACE_AS(TEKKEN3_TRACE_DR_HANDS,"DR hands","P%u hand %u record %d frame %d %s%s",p+1,h,record,frame,
                 in?"DR's fingers":"the game's",blending?", blending":"");
    s->placed=1; s->in=in; s->record=record; s->frame=frame; s->count=count;
    return in || blending?(const int16_t (*)[3])s->now:NULL;
}
/* Save states (tekken3_state.h): the hands as shown. The file is read again after a load, for the loaded
 * game's fighter, which clears them: put back over that. */
static void after_state_load(Tekken3StateLoad load) {
    static ShownHand state[2];
    for(unsigned p=0;p<2;p++) {
        memcpy(state,shown[p],sizeof state);
        files[p].attempted=0;
        if(load==TEKKEN3_STATE_NO_VARIABLES)continue;
        (void)shape_file(p);
        memcpy(shown[p],state,sizeof state);
    }
}
PSX_MOD_CONSTRUCTOR(keep_in_states) { TEKKEN3_KEEP(dr_hand_shapes,shown); tekken3_state_after(after_state_load); }
