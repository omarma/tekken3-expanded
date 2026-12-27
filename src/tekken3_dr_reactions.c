/* A Dark Resurrection move's reactions on its victim: DR's own reaction in the air, DR's floor, the body
 * kept where it was as the reaction ends, DR's push on a victim hit in the air. Each reads a file beside the
 * DR pack; the two frame steps are called by the DR camera's hook (src/tekken3_dr_camera.c). */
#include "mod_plugins.h"
#include "psx_runtime.h"
#include "tekken3_game.h"
#include "tekken3_context.h"
#include "tekken3_ttt1_assets.h"
#include "tekken3_dr_reactions.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_player.h"
#include "tekken3_state.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "DR reaction end"
#include "tekken3_log.h"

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
        FILE *f=root && prefix && tekken3_player(p)->kept_dr && snprintf(path,sizeof path,"%s/%s-ground.txt",root,prefix)<(int)sizeof path?fopen(path,"r"):NULL;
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
static struct {int on_reaction,yaw,valid,facing,air_hits,air_hit;uint32_t record;} reaction_ends[2];
static int body_yaw(uint32_t actor) {
    uint32_t a=actor+0x908+12*68,b=actor+0x908+15*68;
    int32_t dx=(int32_t)psx_mod_read_word(b)-(int32_t)psx_mod_read_word(a),dz=(int32_t)psx_mod_read_word(b+8)-(int32_t)psx_mod_read_word(a+8);
    if(!dx && !dz)return 0x7fffffff;
    return (int)lround(atan2((double)dx,(double)dz)*32768.0/M_PI);
}
void tekken3_dr_reaction_end_step(unsigned state) {
    for(unsigned p=0;p<2;p++) {
        if(state==TEKKEN3_SCREEN_FIGHT && (psx_mod_read_word(POSE_BLEND_HOLD) || tekken3_context()->replay)) {
            memset(&reaction_ends[p],0,sizeof reaction_ends[p]);continue;
        }
        uint32_t them=tekken3_actor(p^1);
        const char *prefix=tekken3_guest_moves_prefix_for(p);
        uint32_t record=psx_mod_read_word(them+0x54);
        int index=state==TEKKEN3_SCREEN_FIGHT && prefix && tekken3_player(p)->kept_dr?tekken3_ttt1_record_index(p,record):-1,on=index>=0;
        int yaw=state==TEKKEN3_SCREEN_FIGHT?body_yaw(them):0x7fffffff;
        /* The same on DR's floor (tekken3_dr_ground_record): the victim now stays on the pack's lying
         * states and get-ups, whose animations lie as Tekken 3's do (feet to the attacker), and went
         * from DR's roll to its lying state turning a quarter round at once (Devil Jin's u/f+4 on a native,
         * 2026-11-26). Each change to one keeps the body where it was; the turn to the opponent waits
         * for the pack's end. */
        int floor=on && record!=reaction_ends[p].record && tekken3_dr_ground_record(p,(unsigned)index);
        /* Not a victim that leaves the reaction because it is hit again in the air (2026-12-08): that is
         * a reaction starting, not one ending, and DR starts it on the heading as it stands, the body
         * back at once on the new animation's own yaw. Kept where it was, every juggled victim fell 25 to
         * 45 degrees off the line between the fighters, its legs out of the next hit's way: the victim of
         * a launcher that turns the hips as it lifts (the Mishimas' electric: 31 degrees in 42 frames) fell
         * 32 degrees off it after a second one, and Devil Jin's f,f+3 after two electrics, which catches in
         * DR on the victim's last frame in the air, missed (measured on the bones of both games: the same
         * fall frame for frame, the trunk on the line in DR). The engine counts the hit in the air (+0x94)
         * as it starts the fall: the count goes up on the frame the record changes; the frame before is
         * taken as well. */
        int air_hits=state==TEKKEN3_SCREEN_FIGHT?(int16_t)psx_mod_read_half(them+0x94):0;
        int air_hit=air_hits>reaction_ends[p].air_hits,hit_again=air_hit || reaction_ends[p].air_hit;
        reaction_ends[p].air_hits=air_hits;reaction_ends[p].air_hit=air_hit;
        if(state==TEKKEN3_SCREEN_FIGHT && reaction_ends[p].on_reaction && (!on || floor) &&
           reaction_ends[p].valid && yaw!=0x7fffffff) {
            int jump=(int16_t)(uint16_t)(yaw-reaction_ends[p].yaw);
            if(hit_again) {
                if(jump>=0x0e39 || jump<=-0x0e39)
                    LOG_TRACE(TEKKEN3_TRACE_DR_REACTION_END,"P%u hit again in the air, not turned %d",(p^1)+1,(int)(int16_t)(uint16_t)-jump);
            } else if(jump>=0x0e39 || jump<=-0x0e39) {
                uint16_t turn=(uint16_t)-jump;
                psx_mod_write_half(them+0x2c,(uint16_t)(psx_mod_read_half(them+0x2c)+turn));
                psx_mod_write_half(them+0x0e,(uint16_t)(psx_mod_read_half(them+0x0e)+turn));
                reaction_ends[p].facing=on || tekken3_ttt1_pack_v2(p)?0:90;
                LOG_TRACE(TEKKEN3_TRACE_DR_REACTION_END,"P%u turned %d",(p^1)+1,(int)(int16_t)turn);
            }
            if(!hit_again && !on && !tekken3_ttt1_pack_v2(p))reaction_ends[p].facing=90;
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

/* Each frame: a victim whose hits in the air (+0x94) went up while its opponent hits on a record with an
 * air card, or on an AIRPUSH record (its frame at or past the record's first active, +0x54 -> +0x2D: the
 * previous move's hit can land on the record's first frame), gets that push curve on its arc's speed.
 * Tekken 3 moves a victim in the air by the arc's speed (+0x98) on every frame of the arc
 * (fighter_motion_update, its vertical speed +0x9C up by 6 each frame); DR moves it by the curve on the
 * curve's own frames only, then by the arc alone (2026-12-22, measured in DR: a curve of 1470 over 13
 * frames, then 36 a frame). The curve is played as DR plays it: on the arc's frame f the speed carries
 * the step while f < n plus the curve's f-th value, the previous frame's part taken off. Spread over the
 * whole flight (frames x velocity plus the eight values, over frames + 8, until 2026-12-22), the travel
 * was right only for a flight of frames + 8: half as far again for a short curve in a long flight. The
 * arc's frames are counted on its vertical speed's changes (a frozen arc holds the curve too). The
 * curve stops at its end, when the victim lands, and when the engine sets the arc again (another hit:
 * the arc's speed is not the one written). Not the push curve (+0x106..+0x110): the arc is set twice for
 * a hit, a hook round reaction_air_arc_setup came before the second, and a second hit in the air did not
 * move the victim by it. */
static int16_t air_hits_seen[2];
static struct {int on,frame,part;uint32_t curve;int16_t speed,fall;} air_curve[2];   /* by victim */
/* What curve moves a fighter by on its frame f: the step while f < n, plus the f-th of its eight values. */
static int air_curve_part(uint32_t curve,int f) {
    int part=f<(int16_t)psx_mod_read_half(curve)?(int16_t)psx_mod_read_half(curve+2):0;
    if(f>=0 && f<8)part+=(int16_t)psx_mod_read_half(curve+4+2*f);
    return part;
}
/* The victim's arc speed with the curve's part of frame f in place of the previous frame's. */
static void air_curve_frame(unsigned v,uint32_t them,int f) {
    int part=air_curve_part(air_curve[v].curve,f);
    int16_t speed=(int16_t)((int16_t)psx_mod_read_half(them+0x98)+part-air_curve[v].part);
    psx_mod_write_half(them+0x98,(uint16_t)speed);
    air_curve[v].frame=f;air_curve[v].part=part;air_curve[v].speed=speed;
    air_curve[v].fall=(int16_t)psx_mod_read_half(them+0x9c);
    if(f>=8 && f>=(int16_t)psx_mod_read_half(air_curve[v].curve)) {
        air_curve[v].on=0;
        LOG_TRACE(TEKKEN3_TRACE_DR_REACTION_END,"P%u air push curve played to its end (frame %d)",v+1,f);
    }
}
static void air_curve_stop(unsigned v,const char *why) {
    if(!air_curve[v].on)return;
    air_curve[v].on=0;
    LOG_TRACE(TEKKEN3_TRACE_DR_REACTION_END,"P%u air push curve stopped at frame %d: %s",v+1,air_curve[v].frame,why);
}
/* The end of a fall at a card's own vertical speed (B263). A reaction in the air has a frame to land on, its hold
 * frame (MoveInfo +0x1B): the pose on the floor. Tekken 3 stretches the arc until the animation gets there
 * (reaction_air_arc_setup), and has nothing to do as the victim lands. DR leaves the arc as the card's speed
 * makes it, lands the victim at the height of the hips one frame before the hold frame, and goes to the hold
 * frame at once. Without that a flight shorter than the reaction touched the floor in the middle of its spin,
 * and the hips went back up by the height of that pose (from 45 to 654 in a frame, then 14 more frames of spin
 * and a second fall). Only a fall that ends before the reaction gets there: a longer one is on its hold frame as
 * it lands, and keeps the engine's landing, as does a card with no speed of its own. */
static uint32_t card_fall[2];                 /* by victim: the reaction it falls on, 0 none */
static void card_fall_start(unsigned v,uint32_t them) {
    uint32_t move=psx_mod_read_word(them+TEKKEN3_ACTOR_MOVE);
    int hold=psx_mod_read_byte(move+0x1b),height=hold>1?tekken3_ttt1_pose_height(psx_mod_read_word(move),hold-2):0;
    int frame=(int16_t)psx_mod_read_half(them+TEKKEN3_ACTOR_FRAME),speed=(int16_t)psx_mod_read_half(them+0x9c);
    /* the engine's arc from here to the floor: 6 more a frame, then the move (up is negative) */
    for(int32_t y=(int32_t)psx_mod_read_word(them+4);frame<hold && (speed<=0 || y<0);frame++){speed+=6;y+=speed;}
    if(frame>=hold-1)return;
    card_fall[v]=move;
    if(height>0)psx_mod_write_half(them+0x96,(uint16_t)height);
}
/* The engine has just landed this fighter (fighter_motion_update, its pose not read yet). */
void tekken3_dr_landing(uint32_t actor) {
    unsigned v=actor==tekken3_actor(1);
    uint32_t move=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);
    int from=(int16_t)psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME),hold;
    if((v==0 && actor!=tekken3_actor(0)) || !card_fall[v])return;
    if(move==card_fall[v] && from<(hold=psx_mod_read_byte(move+0x1b))) {
        psx_mod_write_half(actor+TEKKEN3_ACTOR_FRAME,(uint16_t)hold);
        psx_mod_write_half(actor+0x50,(uint16_t)hold);      /* the frame the root is read at */
        LOG_TRACE(TEKKEN3_TRACE_DR_REACTION_END,"P%u lands on frame %d of its reaction, on to frame %d",v+1,from,hold);
    }
    card_fall[v]=0;
}
void tekken3_dr_air_push_step(unsigned state) {
    for(unsigned p=0;p<2;p++) {
        unsigned v=p^1;
        uint32_t me=tekken3_actor(p),them=tekken3_actor(v);
        int16_t hits=(int16_t)psx_mod_read_half(them+0x94);
        /* a card kept at the hit waits for the victim's arc a few frames, no longer */
        int card=air_card_kept[p].age;
        if(card && ++air_card_kept[p].age>5)card=air_card_kept[p].age=0;
        if(state!=TEKKEN3_SCREEN_FIGHT || !psx_mod_read_half(them+0x92)){
            air_curve_stop(v,"down");air_hits_seen[v]=0;card_fall[v]=0;continue;
        }
        if(hits>air_hits_seen[v]){air_curve_stop(v,"hit again");card_fall[v]=0;}
        if(air_curve[v].on) {
            if((int16_t)psx_mod_read_half(them+0x98)!=air_curve[v].speed)air_curve_stop(v,"arc set again");
            else if((int16_t)psx_mod_read_half(them+0x9c)!=air_curve[v].fall)air_curve_frame(v,them,air_curve[v].frame+1);
        }
        if(hits<=air_hits_seen[v])continue;
        air_hits_seen[v]=hits;
        int c;
        if(card) {
            /* The card's vertical speed for the arc the engine has just set up (+0x9C, positive is down);
             * 0 leaves the engine's formula, and a slam already has the engine's 400. */
            air_card_kept[p].age=0;
            if(air_card_kept[p].speed && (int16_t)psx_mod_read_half(them+0x9c)!=air_card_kept[p].speed)
                psx_mod_write_half(them+0x9c,(uint16_t)(int16_t)air_card_kept[p].speed);
            if(air_card_kept[p].speed<0)card_fall_start(v,them);
            c=air_card_kept[p].curve;
        } else {
            c=tekken3_dr_air_push(p);
            uint32_t info=psx_mod_read_word(me+0x54);
            int frame=(int16_t)psx_mod_read_half(me+0x58),first=psx_mod_read_byte(info+0x2d);
            if(!first || frame<first)continue;
        }
        if(c<0)continue;
        if((unsigned)c*2>=0xce8-0x75c)c+=(int)(tekken3_ttt1_push_shift(p)/2);
        uint32_t curve=tekken3_ttt1_push_base()+(uint32_t)c*2;
        int n=(int16_t)psx_mod_read_half(curve),total=n*(int16_t)psx_mod_read_half(curve+2);
        for(unsigned k=0;k<8;k++)total+=(int16_t)psx_mod_read_half(curve+4+2*k);
        if(total<=0)continue;
        air_curve[v].on=1;air_curve[v].curve=curve;air_curve[v].part=0;
        LOG_TRACE(TEKKEN3_TRACE_DR_REACTION_END,"P%u air push curve %d: %d frames at %d, then %d %d %d %d %d %d %d %d",v+1,c,n,
                  (int16_t)psx_mod_read_half(curve+2),(int16_t)psx_mod_read_half(curve+4),(int16_t)psx_mod_read_half(curve+6),
                  (int16_t)psx_mod_read_half(curve+8),(int16_t)psx_mod_read_half(curve+10),(int16_t)psx_mod_read_half(curve+12),
                  (int16_t)psx_mod_read_half(curve+14),(int16_t)psx_mod_read_half(curve+16),(int16_t)psx_mod_read_half(curve+18));
        air_curve_frame(v,them,0);
    }
}
/* What is left of a launcher's push ends as its victim is hit again in the air, for a pack that asks for it
 * (DRV2's bit 2, tools/psp/dr_v2/assemble.py R514: Paul's, 2026-12-24). A push is a number of frames at one
 * speed (+0x106, +0x108). DR takes it off as it sets the arc of a victim hit in the air; Tekken 3
 * (reaction_air_arc_setup) leaves it, and the victim went on away from the attacker under the next hits: up to
 * 320 units after Paul's launcher, past the reach of his palm (4 hits in DR, 3 here). Not for a slam (+0x90 at
 * 1), whose push is its own, set with its arc. The count of the hits in the air (+0x94) is read as the
 * victim's motion starts, after the hit has set everything and before the push moves it. */
static int16_t push_hits_seen[2];
void tekken3_dr_left_push(uint32_t actor) {
    unsigned v=actor==tekken3_actor(1);
    if(!tekken3_ttt1_air_hit_ends_push(v^1))return;
    int16_t hits=(int16_t)psx_mod_read_half(actor+0x94),left=(int16_t)psx_mod_read_half(actor+0x106);
    if(hits>push_hits_seen[v] && left>0 && psx_mod_read_half(actor+0x90)!=1) {
        psx_mod_write_half(actor+0x106,0);
        LOG_TRACE(TEKKEN3_TRACE_DR_REACTION_END,"P%u push ended by hit %d in the air, %d frames at %d left",v+1,hits,left,
                  (int16_t)psx_mod_read_half(actor+0x108));
    }
    push_hits_seen[v]=hits;
}
/* What this module keeps in save states (tekken3_state.h). */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(dr_reactions,air_card_kept); TEKKEN3_KEEP(dr_reactions,reaction_ends);
    TEKKEN3_KEEP(dr_reactions,push_hits_seen);
    TEKKEN3_KEEP(dr_reactions,air_hits_seen); TEKKEN3_KEEP(dr_reactions,air_curve);
    TEKKEN3_KEEP(dr_reactions,card_fall);
    for(unsigned p=0;p<2;p++) {
        tekken3_state_stale(&airs[p].generation);tekken3_state_stale(&grounds[p].generation);
        tekken3_state_stale(&air_pushes[p].generation);
    }
}
