/* The hands of a model on its Dark Resurrection moves: the poses a DR pack's records ask for
 * (<moves prefix>-hands.bin beside the pack), for the guests' renderer. */
#include "mod_plugins.h"
#include "psx_runtime.h"
#include "tekken3_game.h"
#include "tekken3_ttt1_assets.h"
#include "tekken3_dr_hands.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_state.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* DR's hand poses (design choice, 2026-10-29: a DR stance keeps a half-closed claw, the guests' gauge
 * closed it). <prefix>-hands.bin beside a DR character's pack (tools/psp/dr_pack.py
 * hands()): per pack record the frames where DR sets a hand pose (move properties 0x814A..0x814D), each
 * already the model's own: version 2 its pose index (0 open .. 16 DR's guard claw, tools/psp/dr_pack.py
 * HAND_STEPS), version 1 one of four levels (0 open .. 3 fist), 255 leaving that hand. A pose stays until
 * another record sets one, as in DR (a jab carries none). tekken3_dr_hand gives the pose of hand h (0: row
 * 13) or -1 when the player has no such file (the guests' gauge then); tekken3_dr_hand_indexed says whether
 * it is the table's index (version 2) or a level the closest pose stands for. Levels 0..3 showed the
 * model's poses 0..3 of 16, all nearly open: the stance's claw had straight fingers (2026-11-01).
 * Version 3 goes with a model whose pose table is long: entries 0..3 the four levels of the native gauge,
 * 4..9 the native special poses, 10 + k the k-th DR pose the model stores. Each event is then (frame, table
 * index of hand 0, of hand 1, fade), the fade being DR's own, the low byte of the property's value: the
 * frames the hand takes to reach the pose. tekken3_dr_hand_long says the file is one, tekken3_dr_hand_fade
 * gives the fade of the last request of a hand, the frames of the move played since it and a number that
 * changes with each request. Like the pose, they follow from the record and its frame alone. */
static struct {unsigned generation;int attempted;uint8_t *data;uint32_t size,count,steps;
               int record,frame;uint8_t level[2];
               uint8_t fade[2];unsigned age[2],request[2];} hands[2];
int tekken3_dr_hand(unsigned p,unsigned h) {
    if(p>1 || h>1)return -1;
    unsigned generation=tekken3_guest_moves_generation(p);
    if(hands[p].generation!=generation || !hands[p].attempted) {
        free(hands[p].data);
        memset(&hands[p],0,sizeof hands[p]);
        hands[p].generation=generation;hands[p].attempted=1;hands[p].record=-1;
        hands[p].steps=3;hands[p].level[0]=hands[p].level[1]=3;
        const char *root=tekken3_ttt1_asset_root(),*prefix=tekken3_guest_moves_prefix_for(p);
        char path[4096];
        FILE *f=root && prefix && snprintf(path,sizeof path,"%s/%s-hands.bin",root,prefix)<(int)sizeof path?fopen(path,"rb"):NULL;
        if(f) {
            fseek(f,0,SEEK_END);long n=ftell(f);fseek(f,0,SEEK_SET);
            uint8_t *d=n>=12 && n<(1<<20)?malloc((size_t)n):NULL;
            uint32_t count;
            if(d && fread(d,1,(size_t)n,f)==(size_t)n && !memcmp(d,"JHD1",4) &&
               (memcpy(&count,d+8,4),12+4ull*count<=(uint64_t)n)) {
                hands[p].data=d;hands[p].size=(uint32_t)n;hands[p].count=count;
                uint32_t version;memcpy(&version,d+4,4);
                if(version==2)hands[p].steps=16,hands[p].level[0]=hands[p].level[1]=16;
                if(version==3)hands[p].steps=254;       /* any entry of the table; level 3, the fist, until a request */
            } else free(d);
            fclose(f);
        }
    }
    if(!hands[p].data)return -1;
    uint32_t me=tekken3_actor(p);
    int record=tekken3_ttt1_record_index(p,psx_mod_read_word(me+0x54));
    int frame=(int)psx_mod_read_half(me+0x58);
    if(record!=hands[p].record || frame!=hands[p].frame)                    /* the move went on: so do the fades */
        for(unsigned k=0;k<2;k++)if(hands[p].age[k]<0xffff)hands[p].age[k]++;
    if(record!=hands[p].record || frame<hands[p].frame)hands[p].frame=-1;  /* a new record, or the same again */
    hands[p].record=record;
    if(record>=0 && (uint32_t)record<hands[p].count) {
        uint32_t at;memcpy(&at,hands[p].data+12+4*record,4);
        if(at && at+2<=hands[p].size) {
            uint16_t n;memcpy(&n,hands[p].data+at,2);
            for(uint32_t i=0;i<n && at+2+4*i+4<=hands[p].size;i++) {
                const uint8_t *e=hands[p].data+at+2+4*i;
                if(e[0]>frame || e[0]<=hands[p].frame)continue;      /* not yet, or applied already */
                for(unsigned k=0;k<2;k++) {
                    if(e[1+k]>hands[p].steps)continue;
                    hands[p].level[k]=e[1+k];
                    hands[p].fade[k]=e[3];hands[p].age[k]=(unsigned)(frame-e[0]);hands[p].request[k]++;
                }
            }
        }
    }
    hands[p].frame=frame;
    return hands[p].level[h];
}
int tekken3_dr_hand_indexed(unsigned p) { return p<2 && hands[p].data && hands[p].steps>=16; }
int tekken3_dr_hand_long(unsigned p) { return p<2 && hands[p].data && hands[p].steps==254; }
unsigned tekken3_dr_hand_fade(unsigned p,unsigned h,unsigned *age,unsigned *request) {
    if(p>1 || h>1 || !hands[p].data)return 0;
    *age=hands[p].age[h];*request=hands[p].request[h];
    return hands[p].fade[h];
}
/* The poses are read again from their file after a load, which starts the hands afresh: where the state
 * had them, their fades in progress included, is put back over that. */
static void after_state_load(Tekken3StateLoad load) {
    for(unsigned p=0;p<2;p++) {
        int record=hands[p].record,frame=hands[p].frame;
        uint8_t level[2],fade[2];unsigned age[2],request[2],generation=hands[p].generation;
        memcpy(level,hands[p].level,sizeof level);memcpy(fade,hands[p].fade,sizeof fade);
        memcpy(age,hands[p].age,sizeof age);memcpy(request,hands[p].request,sizeof request);
        hands[p].generation=TEKKEN3_STATE_STALE;
        if(load==TEKKEN3_STATE_NO_VARIABLES)continue;
        (void)tekken3_dr_hand(p,0);
        if(!hands[p].data || hands[p].generation!=generation)continue;
        hands[p].record=record;hands[p].frame=frame;
        memcpy(hands[p].level,level,sizeof level);memcpy(hands[p].fade,fade,sizeof fade);
        memcpy(hands[p].age,age,sizeof age);memcpy(hands[p].request,request,sizeof request);
    }
}
/* What this module keeps in save states (tekken3_state.h): each hand's pose and fade, not the file. */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    static const char *const names[2][7]={
        {"dr_hands.0.generation","dr_hands.0.record","dr_hands.0.frame","dr_hands.0.level","dr_hands.0.fade","dr_hands.0.age","dr_hands.0.request"},
        {"dr_hands.1.generation","dr_hands.1.record","dr_hands.1.frame","dr_hands.1.level","dr_hands.1.fade","dr_hands.1.age","dr_hands.1.request"}};
    for(unsigned p=0;p<2;p++) {
        tekken3_state_keep(names[p][0],&hands[p].generation,sizeof hands[p].generation);
        tekken3_state_keep(names[p][1],&hands[p].record,sizeof hands[p].record);
        tekken3_state_keep(names[p][2],&hands[p].frame,sizeof hands[p].frame);
        tekken3_state_keep(names[p][3],hands[p].level,sizeof hands[p].level);
        tekken3_state_keep(names[p][4],hands[p].fade,sizeof hands[p].fade);
        tekken3_state_keep(names[p][5],hands[p].age,sizeof hands[p].age);
        tekken3_state_keep(names[p][6],hands[p].request,sizeof hands[p].request);
    }
    tekken3_state_after(after_state_load);
}
