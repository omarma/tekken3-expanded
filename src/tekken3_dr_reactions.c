/* A Dark Resurrection move's reactions on its victim: DR's own reaction in the air, DR's floor, the body
 * kept where it was as the reaction ends, DR's push on a victim hit in the air. Each reads a file beside the
 * DR pack; the two frame steps are called by the DR camera's hook (src/tekken3_dr_camera.c). */
#include "mod_plugins.h"
#include "psx_runtime.h"
#include "tekken3_game.h"
#include "tekken3_ttt1_assets.h"
#include "tekken3_dr_reactions.h"
#include "tekken3_ttt1_combat.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* DR's own reactions on a victim in the air (review of 2026-10-31): <prefix>-air.txt beside
 * a DR pack (tools/psp/dr_pack.py AIR_OWN), lines "attack reaction", both records of the pack. DR gives a
 * victim hit in the air its own reaction by condition 289 (a spinning launcher's 2nd hit: aDw_ym_y01L, the
 * falling victim spun up), Tekken 3 its computed fall (reaction_air 0x8002EE94: face up). The juggles'
 * common falls are left to Tekken 3; the file names the spinning lifts only. tekken3_dr_air_reaction gives
 * the reaction record of player p's current record, -1 when it has none. */
static struct {unsigned generation;int attempted;unsigned count;uint16_t attack[64],reaction[64];} airs[2];
/* A pack that carries its air cards: the card of the record that hits says the reaction, and is kept for
 * the arc (tekken3_dr_air_push_step): by then the attacker may have left the record (a follow-up taken on the hit). */
static struct {int age,speed,curve;} air_card_kept[2];
int tekken3_dr_air_reaction(unsigned p) {
    if(p>1)return -1;
    int card_reaction,card_speed,card_curve;
    if(tekken3_ttt1_air_card(p,&card_reaction,&card_speed,&card_curve)) {
        air_card_kept[p].age=1;air_card_kept[p].speed=card_speed;air_card_kept[p].curve=card_curve;
        return card_reaction;
    }
    air_card_kept[p].age=0;
    unsigned generation=tekken3_guest_moves_generation(p);
    if(airs[p].generation!=generation || !airs[p].attempted) {
        memset(&airs[p],0,sizeof airs[p]);
        airs[p].generation=generation;airs[p].attempted=1;
        const char *root=tekken3_ttt1_asset_root(),*prefix=tekken3_guest_moves_prefix_for(p);
        char path[4096];
        FILE *f=root && prefix && snprintf(path,sizeof path,"%s/%s-air.txt",root,prefix)<(int)sizeof path?fopen(path,"r"):NULL;
        if(f) {
            unsigned a,r;
            while(airs[p].count<64 && fscanf(f,"%u %u",&a,&r)==2 && a<4096 && r<4096) {
                airs[p].attack[airs[p].count]=(uint16_t)a;airs[p].reaction[airs[p].count++]=(uint16_t)r;
            }
            fclose(f);
        }
    }
    int record=tekken3_ttt1_record_index(p,tekken3_actor_word(p,TEKKEN3_ACTOR_MOVE));
    for(unsigned i=0;record>=0 && i<airs[p].count;i++)if(airs[p].attack[i]==(unsigned)record)return airs[p].reaction[i];
    return -1;
}

/* DR's floor on a DR reaction's victim (design choice, 2026-11-25: a DR move's reaction is DR's to the end):
 * <prefix>-ground.txt beside a DR pack (tools/psp/dr_pack.py GROUND_MOVES), one record of the pack a line,
 * its lying states, rolls, get-ups, ukemi and deaths. These are Tekken 3's down states too (engine
 * aliases), which sent a victim on its own moves to its own floor as DR's reaction ended (Devil Jin's u/f+4:
 * DR's roll, then Tekken 3's lying state turned the body a quarter round, feet to him, and its get-up).
 * A line's second number is 2 on a way up (get-up, roll, rising kick: RISE_MOVES), which a CPU victim takes
 * at the end of DR's lying loop. tekken3_dr_ground_record gives record's kind (an index of player p's pack):
 * 0 none, 1 on the floor, 2 a way up; the victim stays on the pack's record (src/tekken3_ttt1_combat.c,
 * __wrap_func_8002D178). */
static struct {unsigned generation;int attempted;unsigned char on[4096];} grounds[2];
int tekken3_dr_ground_record(unsigned p,unsigned record) {
    if(p>1 || record>=4096)return 0;
    unsigned generation=tekken3_guest_moves_generation(p);
    if(grounds[p].generation!=generation || !grounds[p].attempted) {
        memset(&grounds[p],0,sizeof grounds[p]);
        grounds[p].generation=generation;grounds[p].attempted=1;
        const char *root=tekken3_ttt1_asset_root(),*prefix=tekken3_guest_moves_prefix_for(p);
        char path[4096];
        FILE *f=root && prefix && strstr(prefix,"-DR") && snprintf(path,sizeof path,"%s/%s-ground.txt",root,prefix)<(int)sizeof path?fopen(path,"r"):NULL;
        if(f) {
            unsigned r,kind;
            while(fscanf(f,"%u %u",&r,&kind)==2)if(r<4096 && kind>=1 && kind<=2)grounds[p].on[r]=(unsigned char)kind;
            fclose(f);
        }
    }
    return grounds[p].on[record];
}

/* A victim leaving a DR pack's reaction for one of Tekken 3's own states keeps its body where it was
 * (2026-10-31). DR turns the fighter by its reaction's last yaw at that change (Jin's WS+3:
 * sDm_ROL00LD ends with the body a quarter turn from the fighter's facing, DR's heading went -137 to
 * 133 at dwDWN_00U); Tekken 3's lying state is drawn on the facing as it was, and Jin, lying, turned
 * 94 degrees at once as he started to get up (hips -90 to 176, measured on the bones). The body's
 * yaw is read on the bones (+0x908 + 68 * bone: hips 12 and 15) each frame; at the change, the facing
 * (+0x2C, +0x0E) turns by the jump, 20 degrees or more, then to Tekken 3's own aim (below).
 * Not across a round's start: these steps run in fights only, and the victim left on a DR death or
 * reaction as the last round or fight ended was seen leaving it on the next one's first frame, its intro
 * a big jump from the lying body: turned away, then back to the opponent (the opponents
 * spinning in their intro after Jin DR knocked the last one out, B185). round_start (0x8002A1DC, anim_blend_reset)
 * and the K.O. replay's start and end hold the pose blends for 20 frames (pose_blend_hold): no reaction
 * is left then, the state is cleared. Nor during the K.O. replay (0x8009BCA8 at 1..6): it writes each
 * recorded frame's record back, the victim seemed to leave a DR reaction at each cut and was turned half
 * round by it (Devil Jin's laser K.O., 2026-11-25). */
enum { POSE_BLEND_HOLD=0x800a8d6cu };
enum { REPLAY_FIRST=1, REPLAY_LAST=6 };
static struct {int on_reaction,yaw,valid,facing;uint32_t record;} reaction_ends[2];
static int body_yaw(uint32_t actor) {
    uint32_t a=actor+0x908+12*68,b=actor+0x908+15*68;
    int32_t dx=(int32_t)psx_mod_read_word(b)-(int32_t)psx_mod_read_word(a),dz=(int32_t)psx_mod_read_word(b+8)-(int32_t)psx_mod_read_word(a+8);
    if(!dx && !dz)return 0x7fffffff;
    return (int)lround(atan2((double)dx,(double)dz)*32768.0/M_PI);
}
void tekken3_dr_reaction_end_step(unsigned state) {
    for(unsigned p=0;p<2;p++) {
        uint32_t replay=psx_mod_read_word(TEKKEN3_REPLAY_STATE);
        if(state==TEKKEN3_SCREEN_FIGHT && (psx_mod_read_word(POSE_BLEND_HOLD) || (replay>=REPLAY_FIRST && replay<=REPLAY_LAST))) {
            memset(&reaction_ends[p],0,sizeof reaction_ends[p]);continue;
        }
        uint32_t them=tekken3_actor(p^1);
        const char *prefix=tekken3_guest_moves_prefix_for(p);
        uint32_t record=psx_mod_read_word(them+0x54);
        int index=state==TEKKEN3_SCREEN_FIGHT && prefix && strstr(prefix,"-DR")?tekken3_ttt1_record_index(p,record):-1,on=index>=0;
        int yaw=state==TEKKEN3_SCREEN_FIGHT?body_yaw(them):0x7fffffff;
        /* The same on DR's floor (tekken3_dr_ground_record): the victim now stays on the pack's lying
         * states and get-ups, whose animations lie as Tekken 3's do (feet to the attacker), and went
         * from DR's roll to its lying state turning a quarter round at once (Devil Jin's u/f+4 on a native,
         * 2026-11-26). Each change to one keeps the body where it was; the turn to the opponent waits
         * for the pack's end. */
        int floor=on && record!=reaction_ends[p].record && tekken3_dr_ground_record(p,(unsigned)index);
        if(state==TEKKEN3_SCREEN_FIGHT && reaction_ends[p].on_reaction && (!on || floor) &&
           reaction_ends[p].valid && yaw!=0x7fffffff) {
            int jump=(int16_t)(uint16_t)(yaw-reaction_ends[p].yaw);
            if(jump>=0x0e39 || jump<=-0x0e39) {
                uint16_t turn=(uint16_t)-jump;
                psx_mod_write_half(them+0x2c,(uint16_t)(psx_mod_read_half(them+0x2c)+turn));
                psx_mod_write_half(them+0x0e,(uint16_t)(psx_mod_read_half(them+0x0e)+turn));
                reaction_ends[p].facing=on || tekken3_ttt1_pack_v2(p)?0:90;
                if(getenv("TEKKEN3_DR_REACTION_END_LOG"))fprintf(stderr,"DR reaction end: P%u turned %d\n",(p^1)+1,(int)(int16_t)turn);
            }
            if(!on && !tekken3_ttt1_pack_v2(p))reaction_ends[p].facing=90;
        }
        /* Then the facing goes to Tekken 3's own aim (+0x34), the short way: the opponent standing, the
         * opposite of him lying (a lying fighter faces away from him: the natives' get-ups after
         * Devil Jin's u/f+4 turn their facing half round as they rise, 0x80 on the change, or flip the body
         * over in the clip). Lying a quarter turn and more from him, Tekken 3 stood Jin up with his back to
         * him (2026-10-31): the turn is to the aim, not to the line. Turning to the opponent instead (by
         * the back, more than a quarter turn off) spun the victim 200 degrees and more on the floor and in
         * the air as a native's back handspring rose (2026-11-25). Until the facing is on the aim, 90 frames
         * at most, or a reaction again; the aim is read each frame and never written. */
        if(on || state!=TEKKEN3_SCREEN_FIGHT)reaction_ends[p].facing=0;
        if(reaction_ends[p].facing>0) {
            int off=(int16_t)(uint16_t)(psx_mod_read_half(them+0x2c)-psx_mod_read_half(them+0x34));
            if(off<0x16c && off>-0x16c)reaction_ends[p].facing=0;
            else {
                int step=off>0?-(off<0x500?off:0x500):(-off<0x500?-off:0x500);
                uint16_t rot=(uint16_t)(psx_mod_read_half(them+0x2c)+step);
                psx_mod_write_half(them+0x2c,rot);psx_mod_write_half(them+0x0e,rot);
                reaction_ends[p].facing--;
            }
        }
        reaction_ends[p].on_reaction=on;reaction_ends[p].yaw=yaw;reaction_ends[p].valid=yaw!=0x7fffffff;
        reaction_ends[p].record=record;
    }
}

/* DR's push on a victim hit in the air (2026-10-31): <prefix>-airpush.txt beside a DR pack
 * (tools/psp/dr_pack.py AIR_PUSH), lines "attack curve", the curve an index (halfwords) of the pack's
 * pushback table. Tekken 3 moves a victim hit in the air by its arc's horizontal speed (+0x98, set by
 * reaction_air_arc_setup from the damage and the hits taken), DR adds its hit entry's condition 289 push
 * (a DR launcher's last hit: 35 frames at 30, then 150 ... 30; the victim flew 3150 after it in DR,
 * 1170 in Tekken 3). tekken3_dr_air_push gives the curve of player p's current record, -1 when it has none. */
static struct {unsigned generation;int attempted;unsigned count;uint16_t attack[64],curve[64];} air_pushes[2];
/* The card just read by tekken3_dr_air_reaction sends the victim down: the engine's slam (its reaction
 * category 1: the arc at 400 a frame, the reaction entered where its fall ends, the camera's shake). */
int tekken3_dr_air_slam(unsigned p) { return p<2 && air_card_kept[p].age==1 && air_card_kept[p].speed>0; }
int tekken3_dr_air_push(unsigned p) {
    if(p>1)return -1;
    unsigned generation=tekken3_guest_moves_generation(p);
    if(air_pushes[p].generation!=generation || !air_pushes[p].attempted) {
        memset(&air_pushes[p],0,sizeof air_pushes[p]);
        air_pushes[p].generation=generation;air_pushes[p].attempted=1;
        const char *root=tekken3_ttt1_asset_root(),*prefix=tekken3_guest_moves_prefix_for(p);
        char path[4096];
        FILE *f=root && prefix && snprintf(path,sizeof path,"%s/%s-airpush.txt",root,prefix)<(int)sizeof path?fopen(path,"r"):NULL;
        if(f) {
            unsigned a,c;
            while(air_pushes[p].count<64 && fscanf(f,"%u %u",&a,&c)==2 && a<4096 && c<0x8000) {
                air_pushes[p].attack[air_pushes[p].count]=(uint16_t)a;air_pushes[p].curve[air_pushes[p].count++]=(uint16_t)c;
            }
            fclose(f);
        }
    }
    int record=tekken3_ttt1_record_index(p,tekken3_actor_word(p,TEKKEN3_ACTOR_MOVE));
    for(unsigned i=0;record>=0 && i<air_pushes[p].count;i++)if(air_pushes[p].attack[i]==(unsigned)record)return air_pushes[p].curve[i];
    return -1;
}

/* Each frame: a victim whose hits in the air (+0x94) went up while its opponent hits on an AIRPUSH
 * record (its frame at or past the record's first active, +0x54 -> +0x2D: the previous move's hit
 * can land on the record's first frame) gets that push on its arc's speed, spread over the curve's
 * frames (frames x velocity plus eight steps, over frames + 8). Not the push curve (+0x106..+0x110):
 * the arc is set twice for a hit, a hook round reaction_air_arc_setup came before the second, and a
 * second hit in the air did not move the victim by it. */
static int16_t air_hits_seen[2];
void tekken3_dr_air_push_step(unsigned state) {
    for(unsigned p=0;p<2;p++) {
        uint32_t me=tekken3_actor(p),them=tekken3_actor(p^1);
        int16_t hits=(int16_t)psx_mod_read_half(them+0x94);
        /* a card kept at the hit waits for the victim's arc a few frames, no longer */
        int card=air_card_kept[p].age;
        if(card && ++air_card_kept[p].age>5)card=air_card_kept[p].age=0;
        if(state!=TEKKEN3_SCREEN_FIGHT || !psx_mod_read_half(them+0x92)){air_hits_seen[p^1]=0;continue;}
        if(hits<=air_hits_seen[p^1])continue;
        air_hits_seen[p^1]=hits;
        int v;
        if(card) {
            /* The card's vertical speed for the arc the engine has just set up (+0x9C, positive is down);
             * 0 leaves the engine's formula, and a slam already has the engine's 400. */
            air_card_kept[p].age=0;
            if(air_card_kept[p].speed && (int16_t)psx_mod_read_half(them+0x9c)!=air_card_kept[p].speed)
                psx_mod_write_half(them+0x9c,(uint16_t)(int16_t)air_card_kept[p].speed);
            v=air_card_kept[p].curve;
        } else {
            v=tekken3_dr_air_push(p);
            uint32_t info=psx_mod_read_word(me+0x54);
            int frame=(int16_t)psx_mod_read_half(me+0x58),first=psx_mod_read_byte(info+0x2d);
            if(!first || frame<first)continue;
        }
        if(v<0)continue;
        if((unsigned)v*2>=0xce8-0x75c)v+=(int)(tekken3_ttt1_push_shift(p)/2);
        uint32_t curve=tekken3_ttt1_push_base()+(uint32_t)v*2;
        int n=(int16_t)psx_mod_read_half(curve),total=n*(int16_t)psx_mod_read_half(curve+2);
        for(unsigned k=0;k<8;k++)total+=(int16_t)psx_mod_read_half(curve+4+2*k);
        if(n+8<=0 || total<=0)continue;
        psx_mod_write_half(them+0x98,(uint16_t)((int16_t)psx_mod_read_half(them+0x98)+total/(n+8)));
    }
}
