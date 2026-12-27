/* Wings and hands of the grafted models: wing poses and their replay, hand poses, Dark
 * Resurrection's hand blends and the cinematics' hand shapes (hook 0x80034844). */
#include "tekken3_game.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_ttt1_mod_internal.h"
#include "tekken3_cine.h"
#include "tekken3_dr_hands.h"
#include "tekken3_state.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "TTT1 hands"
#include "tekken3_log.h"
#include "mod_plugins.h"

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
 * while the recorded frames play; 0x8009BCB8 the frame recorded, a ring of 300; 0x8009BCBC the frame played, in
 * half frames: the replay runs at half speed), but not the airborne trigger: the machine sat at
 * rest and the wings froze through the slow motion. Keep the pose index of each recorded frame on
 * a tape of our own and play it back while they play (state 1 alone: the win pose after the
 * replay, state 5, is live), leaving the machine's state untouched. */
enum { WING_TABLE_A=0x80095888u, WING_TABLE_B=0x8009589cu };
enum { WING_LAST=0xff };
enum { REPLAY_RECORDING=7, REPLAY_PLAYING=1, REPLAY_FRAMES=300 };
enum { REPLAY_RECORDED=0x8009bcb8u, REPLAY_PLAYED=0x8009bcbcu };
static uint8_t wing_tape[2][REPLAY_FRAMES];
static void wings_step(uint32_t actor,unsigned player);
static void wings_step(uint32_t actor,unsigned player) {
    uint32_t model=psx_mod_read_word(TEKKEN3_MODELS+player*4);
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
unsigned tekken3_ttt1_hand_epoch;         /* another model in place (a cinematic's `swap`): measured again */
static unsigned hand_pose(uint32_t table,int level) {
    static struct { uint32_t table; float closure[4]; int ok; } seen[16];
    TEKKEN3_KEEP_HERE("hands.hand_pose.seen",seen);
    static unsigned next,epoch;
    TEKKEN3_KEEP_HERE("hands.hand_pose.epoch",epoch);
    TEKKEN3_KEEP_HERE("hands.hand_pose.next",next);
    if(epoch!=tekken3_ttt1_hand_epoch) { epoch=tekken3_ttt1_hand_epoch; memset(seen,0,sizeof seen); }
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
            LOG_AS(INFO, "Cine hand", "table %08x (%u groups, %u vertices) closures %.2f %.2f %.2f %.2f",table,
                    groups,count,seen[k].closure[0],seen[k].closure[1],seen[k].closure[2],seen[k].closure[3]);
        else LOG_AS(WARNING, "Cine hand", "table %08x not measured, the level as the index",table);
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
    TEKKEN3_KEEP_HERE("hands.hand_table_length.seen",seen);
    const GuestModel *m=&tekken3_ttt1_models[player];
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
enum { FADE_LIST=1024, FADE_VERTICES=TEKKEN3_DR_HAND_VERTICES };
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
typedef struct { uint32_t table,target,listed; unsigned generation,request,count; int placed,fading;
                 int16_t from[FADE_VERTICES][3],now[FADE_VERTICES][3]; } HandFade;
static HandFade hand_fades[2][2];
static void hand_fade_reset(unsigned player,unsigned hand) {
    hand_fades[player][hand].placed=hand_fades[player][hand].fading=0;
    hand_fades[player][hand].target=hand_fades[player][hand].listed=0;
}
static void hand_fade(unsigned player,unsigned hand,uint32_t slot,uint32_t table,unsigned entry) {
    static uint32_t memory;
    TEKKEN3_KEEP_BLOCK_HERE("hands.hand_fade.memory",memory);
    static int off=-1,trace;
    if(off<0) { const char *e=getenv("TEKKEN3_DR_HAND_FADE"); off=e && !atoi(e); trace=tekken3_trace_on(TEKKEN3_TRACE_DR_HANDS); }
    HandFade *f=&hand_fades[player][hand];
    uint32_t target=psx_mod_read_word(slot),vertices;
    unsigned age=0,request=0,count,size,length=tekken3_dr_hand_fade(player,hand,&age,&request);
    if(!target || !hand_list(target,&vertices,&count,&size)) { hand_fade_reset(player,hand); return; }
    if(f->table!=table || f->count!=count || f->generation!=tekken3_ttt1_models[player].generation) {
        hand_fade_reset(player,hand);          /* another model: its first pose comes as it is */
        f->table=table;f->count=count;f->generation=tekken3_ttt1_models[player].generation;
    }
    if(request!=f->request) {            /* another pose asked for: from the hand as it is now */
        f->request=request; f->listed=0;
        f->fading=f->placed;
        if(f->fading)memcpy(f->from,f->now,sizeof f->from);
    }
    int moved=0,fading=f->fading && !off && age+1<length && (memory || (memory=psx_mod_alloc_guest_memory(4*FADE_LIST,16)));
    uint32_t list=memory+(player*2+hand)*FADE_LIST;
    if(fading && f->listed!=target) {     /* the pose may be the one already shown: its list is not in the copy for all that */
        for(unsigned i=0;i<size;i+=4)psx_mod_write_word(list+i,psx_mod_read_word(target+i));
        f->listed=target;
    }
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
    if(trace)LOG_TRACE_AS(TEKKEN3_TRACE_DR_HANDS, "DR hands", "P%u hand %u entry %u request %u frame %u of %u %s moved %d",player+1,hand,entry,
                     request,age+1,length,fading?"fading":f->placed?"placed":"first",moved);
    f->target=target;f->placed=1;
}
/* A cinematic's hand shape (src/tekken3_cine.c, `hand-shapes`): a vertex list made for this model's
 * hand, of a form its pose table does not have (fingers apart, one finger out). Shown as the fade's
 * lists are: a copy of the list the engine just stored in the row (its borrows and its groups as they
 * are), in the mods' memory, with the shape's vertices; the row points at it for this frame. Only on
 * a list of as many vertices as the shape (another model in place: the step's level stays). */
static void hand_shape(unsigned player,unsigned hand,uint32_t slot,const int16_t (*shape)[3],unsigned want) {
    static uint32_t memory;
    TEKKEN3_KEEP_BLOCK_HERE("hands.hand_shape.memory",memory);
    unsigned count,size;
    uint32_t target=psx_mod_read_word(slot),vertices;
    if(!shape || !target || !hand_list(target,&vertices,&count,&size) || count!=want)return;
    if(!memory && !(memory=psx_mod_alloc_guest_memory(4*FADE_LIST,16)))return;
    uint32_t list=memory+(player*2+hand)*FADE_LIST;
    if(target!=list)for(unsigned i=0;i<size;i+=4)psx_mod_write_word(list+i,psx_mod_read_word(target+i));
    for(unsigned i=0;i<count;i++)for(unsigned k=0;k<3;k++)
        psx_mod_write_half(list+(vertices-target)+8*i+2*k,(uint16_t)shape[i][k]);
    psx_mod_write_word(slot,list);
}
/* DR's fingers on a model's hand while a DR move has them (src/tekken3_dr_hand_shapes.c), shown as a
 * cinematic's shape is; on a model built with DR's hands, over its table's pose and its fade. */
static void hand_dr_shape(unsigned player,unsigned hand,uint32_t slot,int dr_model) {
    int16_t own[FADE_VERTICES][3];
    unsigned count,size;
    uint32_t target=psx_mod_read_word(slot),vertices;
    if(!target || !hand_list(target,&vertices,&count,&size))return;
    for(unsigned i=0;i<count;i++)for(unsigned k=0;k<3;k++)own[i][k]=(int16_t)psx_mod_read_half(vertices+8*i+2*k);
    hand_shape(player,hand,slot,tekken3_dr_hand_shape(player,hand,dr_model,(const int16_t (*)[3])own,count),count);
}
void __wrap_func_80034844(CPUState *cpu) {
    uint32_t actor=cpu->gpr[6],slot=cpu->gpr[4];
    int wings=0,fade=-1,shaped=-1,fingers=-1;
    unsigned fade_player=0,fade_entry=0;
    if(actor==TEKKEN3_ACTOR0 || actor==TEKKEN3_ACTOR1) {
        unsigned player=actor!=TEKKEN3_ACTOR0;
        uint32_t model=psx_mod_read_word(TEKKEN3_MODELS+player*4);
        /* The Embu's active model (0x800ADEC8 + 4 * side; 0x8009BD28 is 0 in state 6) for its
         * natives on their TTT1 models (F32 E5). */
        if(tekken3_screen()==TEKKEN3_SCREEN_EMBU && tekken3_ttt1_embu_native_drawn(player))
            model=psx_mod_read_word(TEKKEN3_EMBU_MODELS+player*4);
        int hand=slot==model+24+56*13+48?0:slot==model+24+56*17+48?1:-1;
        int guest=psx_mod_read_half(actor+0x1c)>=FACE_TABLE_MODELS;
        if(hand>=0 && guest) {
            char grip=tekken3_guest_hand(psx_mod_read_half(actor+0x18),(unsigned)hand);
            if(grip=='F')cpu->gpr[5]=3;
            else if(grip=='O')cpu->gpr[5]=0;
            else if(grip=='D' && hand==0)   /* the other hand's gauge: this one follows the attacks too */
                cpu->gpr[5]=hand_index((int16_t)psx_mod_read_half(actor+0x127e));
            if(tekken3_ttt1_hilt_hand(player)==hand)cpu->gpr[5]=3;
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
        if(tekken3_ttt1_native_model_player(player) && !tekken3_devil_jin_player(player) &&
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
        if(probe<0)probe=tekken3_trace_on(TEKKEN3_TRACE_HAND_PROBE);
        if(probe && slot>=model+24+48 && (tekken3_ttt1_native_model_player(player) || !guest)) {
            static uint8_t seen[2][32][64];
            static uint32_t described[2][32];
            unsigned r=(slot-model-24-48)/56,n=cpu->gpr[5];
            int ttt1=tekken3_ttt1_native_model_player(player);
            uint32_t tab=psx_mod_read_word(slot+4);
            if((slot-model-24-48)%56==0 && r<32 && n<64 && !seen[player][r][n]) {
                seen[player][r][n]=1;
                LOG_TRACE(TEKKEN3_TRACE_HAND_PROBE, "probe P%u %s id %u row %u index %u table %08x entry %08x",player+1,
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
                LOG_TRACE(TEKKEN3_TRACE_HAND_PROBE, "table P%u %s id %u row %u:%s",player+1,ttt1?"ttt1":"ps1",
                        psx_mod_read_half(actor+0x18),r,line);
            }
        }
        /* A cinematic's hand steps (src/tekken3_cine.c, "hand"), on a hand with poses; else a DR
         * character's own, move by move (src/tekken3_dr_hands.c, <prefix>-hands.bin). */
        int step=hand>=0?tekken3_cine_hand(player,(unsigned)hand):-1,indexed=0,table_long=0;
        if(step>=0)shaped=hand;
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
        if(hand>=0 && shaped<0 && tekken3_screen()!=TEKKEN3_SCREEN_EMBU &&
           (table_long || tekken3_ttt1_native_model_player(player)))fingers=hand;
        /* once a frame for each guest and for Devil Jin: the engine updates the hands every frame,
         * and this leaf is not resumed from a continuation as the part update (0x80034970) is */
        wings=hand==1 && (guest || tekken3_devil_jin_player(player)) &&
              !psx_mod_read_word(TEKKEN3_PAUSED) && !psx_mod_read_word(TEKKEN3_FIGHT_FREEZE);
    }
    __real_func_80034844(cpu);
    if(fade>=0)hand_fade(fade_player,(unsigned)fade,slot,psx_mod_read_word(slot+4),fade_entry);
    if(shaped>=0) {
        unsigned count=0;
        const int16_t (*shape)[3]=tekken3_cine_hand_shape(actor!=TEKKEN3_ACTOR0,(unsigned)shaped,&count);
        hand_shape(actor!=TEKKEN3_ACTOR0,(unsigned)shaped,slot,shape,count);
    }
    if(fingers>=0)hand_dr_shape(actor!=TEKKEN3_ACTOR0,(unsigned)fingers,slot,fade>=0);
    if(wings)wings_step(actor,actor!=TEKKEN3_ACTOR0);
}
/* What this module keeps in save states (tekken3_state.h). */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(hands,wing_tape); TEKKEN3_KEEP(hands,hand_fades);
    TEKKEN3_KEEP(hands,tekken3_ttt1_hand_epoch);
}
