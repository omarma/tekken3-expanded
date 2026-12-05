/* Dark Resurrection's move cameras replayed on a DR moveset.
 * In DR a move's property 0x815f picks a camera of the engine:
 * some heavy punches cut to a close shot at the impact (6), the throws
 * turn round the fighters (82..90, 27). Tekken 3 has nothing like the
 * first and plays its own throw cameras from the move's +0x24 low byte,
 * which a pack's records leave at 0 (the generic throw shot). The cameras
 * were filmed in DR, frame by frame, and written by tools/psp/dr_camera.py
 * as <moves prefix>-camera.txt beside the pack: per pack record, the eye
 * and the target of each frame in the attacker's frame at the start (origin
 * on the floor under him, forward towards the opponent, up, and the side the
 * camera was on), and the projection distance.
 *
 * The camera's key goes through camera_key_apply (0x80064080, a0 the key of
 * camera_keys 0x800A02A8 it applies: eye, pitch, yaw on 18 bits, projection
 * distance), whichever way the fight camera got it (follow, shots, throw
 * tracks, blends): while a track plays, its key replaces the game's, blended
 * at the ends a throw's track asks for (a hit's cut is a cut), and the
 * projection range of camera_work (+0x66 / +0x68, 500 both in a fight) is
 * opened for that call. The side of the track is the side the game's camera
 * is on when it starts: a fighter on the right plays it mirrored. A hit's cut is
 * turned round its pivot to one of DR's three angles, picked by the frame
 * counter (the same frame, the same angle).
 *
 * DR draws a throw's camera among several (Jin's 1+3: three), as Tekken 3
 * draws its own moves' cameras (camera_seq_load: rand() & 0xFFF walks the
 * sequence's cumulative thresholds). A record may have several tracks, each
 * with its threshold (DRCAM 2): the one played is drawn the same way, with
 * the number rand() would give next (its seed 0x800A39B8 read, not stepped:
 * the game's own draws stay as they were).
 *
 * A round's K.O. (round_ko_seen) stops the game's camera where it is until
 * the replay: a track playing then runs to its end and holds its last key,
 * without the blend back into a key the game no longer moves (the throw's
 * K.O. turned the camera into the victim before the replay). The replay's own
 * camera (camera_replay_active, camera_key_apply(1)) plays without tracks:
 * the throw replayed there started its track again.
 *
 * A track starts only in the modes where Tekken 3 plays its own move cameras (cameras_on). Its fight camera
 * (camera_follow_fighters) picks shots in phase 1 only while camera_work +0x1C is set, which camera_reset
 * leaves at 0 in Tekken Ball (7), in Tekken Force (8, whose camera is force_camera_update) and in the attract's
 * demo (6, or demo_mode: camera_view_select). A throw's camera is drawn by camera_seq_load from the move's
 * +0x24 low byte, which gives none in Practice (5); its hit shots (camera_hit_shot_pick) do not go through it.
 * So a throw's track plays in Arcade, VS, Team Battle, Time Attack and Survival (0..4), a hit's cut there and
 * in Practice. */
#include "mod_plugins.h"
#include "psx_runtime.h"
#include "tekken3_game.h"
#include "tekken3_ttt1_assets.h"
#include "tekken3_dr_moves.h"
#include "tekken3_dr_reactions.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_cine.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { CAMERA_KEYS=0x800a02a8u, CAMERA_WORK=0x800a8c70u, ROUND_KO_SEEN=0x80095498u, REPLAY_ACTIVE=0x800a04cdu, RAND_SEED=0x800a39b8u,
       DEMO_MODE=0x800aded4u };
enum { TRACKS_MAX=64, FRAMES_MAX=600 };
/* Tekken 3 plays a move camera of this kind in the current mode (see the top): a throw's in modes 0..4, a hit's
 * in Practice too, none in the attract's demo. */
static int cameras_on(int hit) {
    unsigned mode=tekken3_mode();
    if(psx_mod_read_half(DEMO_MODE))return 0;
    return mode<TEKKEN3_MODE_PRACTICE || (hit && mode==TEKKEN3_MODE_PRACTICE);
}

typedef struct {
    int record,hit,delay,blend_in,blend_out,frames,pivot[2];
    int threshold;                     /* DRCAM 2: drawn when rand() & 0xFFF <= it, its record's first such (0xFFF: always) */
    int16_t (*key)[7];                 /* eye s u f, target s u f, projection */
} Track;
typedef struct {
    unsigned generation;
    int attempted,count;
    Track tracks[TRACKS_MAX];
} Table;
typedef struct {
    const Track *track;                /* playing (t >= 0) or waiting for its delay (t < 0) */
    int t,side;                        /* side: 0 until the first key decides it */
    double turn[2];                    /* a hit's cut: cos, sin of its angle round the pivot */
    int32_t origin[3],forward[2];      /* forward: x, z, 4096 = 1 */
    int last_record,opponent_hit;
    int ko;                            /* the round's K.O. seen: no blend out, the last key held */
    int fight;                         /* a throw's: the fight camera's place against the fighters, read at its start */
    double fight_u,fight_v;            /* the eye off their midpoint, along the line to the opponent and across it */
    int32_t fight_y,fight_pitch,fight_yaw,fight_proj;   /* yaw against the line's */
    int fight_side;                    /* at the blend out: 1 the thrower on his side of the screen, -1 the sides
                                        * swapped (DR's own camera stays and they cross), 0 not decided yet */
} Play;

static Table tables[2];
static Play plays[2];
static uint32_t last_frame;
static int post_trace;                 /* trace: frames left to print the game's key after a track */
/* A throw's track over: the key it last applied held HOLD frames, then blended into the game's over BLEND. The
 * game kept its own keys on the thrower's side through the track (its key 1, then the throw's end blend from the
 * key 3 it saved) and applied them as the track ended: half a turn at once, then 7 degrees a frame (a DR throw's 1+3,
 * key 1 at 33 degrees against the track's 262; 2026-11-04: Tekken 3 forced the camera back to its first side).
 * Once that blend is over its fight camera follows the fighters' order on screen, DR's then. */
enum {HOLD=40,BLEND=16};
static int hold;static uint32_t hold_frame;static int32_t last_key[6];
/* TEKKEN3_DR_CAMERA_TRACE: both fighters in the track's frame, every 5 frames. */
static int trace=-1;

static void table_free(Table *t) {
    for(int i=0;i<t->count;i++)free(t->tracks[i].key);
    memset(t,0,sizeof *t);
}

/* <prefix>-camera.txt: "DRCAM 1", then per track
 * "track <record> <hit|throw> <delay> <blend in> <blend out> <frames>", a
 * DRCAM 2 track's threshold (0..4095, a record's tracks in order), a
 * hit's pivot (across, forward: the point its cut turns round), and its
 * frames, seven numbers each. Only DR packs have one. */
static const Table *table_for(unsigned p) {
    Table *t=&tables[p];
    unsigned generation=tekken3_guest_moves_generation(p);
    if(t->generation!=generation){table_free(t);t->generation=generation;}
    if(t->attempted)return t->count?t:NULL;
    t->attempted=1;
    const char *root=tekken3_ttt1_asset_root(),*prefix=tekken3_guest_moves_prefix_for(p);
    char path[4096],kind[8];
    if(!root || !prefix || snprintf(path,sizeof path,"%s/%s-camera.txt",root,prefix)>=(int)sizeof path)return NULL;
    FILE *f=fopen(path,"r");
    if(!f)return NULL;
    int version=0;
    if(fscanf(f," DRCAM %d",&version)!=1 || (version!=1 && version!=2)){fclose(f);return NULL;}
    while(t->count<TRACKS_MAX) {
        Track *k=&t->tracks[t->count];
        if(fscanf(f," track %d %7s %d %d %d %d",&k->record,kind,&k->delay,&k->blend_in,&k->blend_out,&k->frames)!=6)break;
        if(k->frames<1 || k->frames>FRAMES_MAX)break;
        k->hit=!strcmp(kind,"hit");
        k->threshold=0xfff;
        if(version>=2 && fscanf(f,"%d",&k->threshold)!=1)break;
        if(k->hit && fscanf(f,"%d %d",&k->pivot[0],&k->pivot[1])!=2)break;
        k->key=calloc((size_t)k->frames,sizeof *k->key);
        int ok=k->key!=NULL;
        for(int i=0;ok && i<k->frames;i++)
            for(int j=0;j<7;j++){int v;if(fscanf(f,"%d",&v)!=1){ok=0;break;}k->key[i][j]=(int16_t)v;}
        if(!ok){free(k->key);k->key=NULL;break;}
        t->count++;
    }
    fclose(f);
    fprintf(stderr,"DR camera: P%u %s, %d tracks\n",p+1,prefix,t->count);
    return t->count?t:NULL;
}
/* The record's track, drawn among its tracks as camera_seq_load draws: rand() & 0xFFF, the first track whose
 * threshold is not below it (the last one when none). */
static const Track *find(const Table *t,int record,int hit) {
    uint32_t seed=psx_mod_read_word(RAND_SEED)*0x41c64e6du+0x3039u;
    int r=(int)((seed>>16)&0xfff);
    const Track *last=NULL;
    for(int i=0;i<t->count;i++) {
        const Track *k=&t->tracks[i];
        if(k->record!=record || k->hit!=hit)continue;
        if(k->threshold>=r)return k;
        last=k;
    }
    return last;
}
static int32_t s32(uint32_t a){return (int32_t)psx_mod_read_word(a);}
/* A fighter's facing as a unit vector (x, z): his heading, actor +0x2C (+0x2A, the angle to the opponent, is
 * atan2(dx, dz) in 1/65536 of a turn, the same way). For a paired throw, whose thrower Tekken 3 puts on his
 * victim's very place as it starts (a DR throw's 1+3: both at 2583, 757), so that their line is no direction. */
static void facing(uint32_t me,double *x,double *z) {
    double h=psx_mod_read_half(me+0x2c)*(2*M_PI/65536.0);
    *x=sin(h);*z=cos(h);
}

static void start(unsigned p,const Track *k,int t) {
    Play *s=&plays[p];
    uint32_t me=tekken3_actor(p),them=tekken3_actor(p^1);
    s->track=k;s->t=t;s->side=0;s->fight=0;s->fight_side=0;
    /* DR draws a cut's angle: across, or 60 degrees towards either end of the line. */
    double a=k->hit?((int)(last_frame%3)-1)*M_PI/3:0;
    s->turn[0]=cos(a);s->turn[1]=sin(a);
    s->origin[0]=s32(me+0xf68);s->origin[1]=s32(me+4);s->origin[2]=s32(me+0xf70);
    double dx=s32(them+0xf68)-s->origin[0],dz=s32(them+0xf70)-s->origin[2],d=sqrt(dx*dx+dz*dz);
    if(d<1){facing(me,&dx,&dz);d=1;}           /* paired on one place: his facing (was +z, a camera at random) */
    s->forward[0]=(int32_t)lround(dx/d*4096);s->forward[1]=(int32_t)lround(dz/d*4096);
    fprintf(stderr,"DR camera: P%u record %d, %s track (threshold %d)\n",p+1,k->record,k->hit?"hit":"throw",k->threshold);
}
/* The track may start in this mode; the log says so when it may not. */
static int allowed(unsigned p,const Track *k) {
    if(cameras_on(k->hit))return 1;
    fprintf(stderr,"DR camera: P%u record %d, %s track off in mode %u\n",p+1,k->record,k->hit?"hit":"throw",
            (unsigned)tekken3_mode());
    return 0;
}
/* One game frame: a throw's track starts as its record does, a hit's once
 * the opponent is hit in its record and the delay has passed.
 * The hook's first call of a frame is also the frame clock of what else a DR move does (the reach and the
 * attributes of src/tekken3_dr_moves.c, the reactions of src/tekken3_dr_reactions.c) and of the TTT1 timer:
 * their steps run here, in this order, before the tracks. */
static void step(void) {
    unsigned state=tekken3_screen();
    tekken3_dr_reach_step(state);
    tekken3_dr_reaction_end_step(state);
    tekken3_dr_air_push_step(state);
    tekken3_dr_attribute_step(state);
    tekken3_ttt1_timer_step(state);
    if(trace<0)trace=getenv("TEKKEN3_DR_CAMERA_TRACE")!=NULL;
    int ko=psx_mod_read_word(ROUND_KO_SEEN)!=0,replay=psx_mod_read_byte(REPLAY_ACTIVE)!=0;
    for(unsigned p=0;p<2;p++) {
        Play *s=&plays[p];
        const Table *t=state==TEKKEN3_SCREEN_FIGHT && !replay && !tekken3_cine_pending()?table_for(p):NULL;
        if(!t){memset(s,0,sizeof *s);s->last_record=-1;continue;}
        uint32_t me=tekken3_actor(p),them=tekken3_actor(p^1);
        int record=tekken3_ttt1_record_index(p,psx_mod_read_word(me+0x54));
        int hit=psx_mod_read_byte(them+0xd0)!=0;
        s->ko=ko;
        if(s->track && ++s->t>=s->track->frames){if(ko)s->t=s->track->frames-1;else{if(!s->track->hit)hold=HOLD+BLEND;s->track=NULL;post_trace=60;}}
        if(s->track && s->t>=0 && s->t%5==0 && trace) {
            double fx=s->forward[0]/4096.0,fz=s->forward[1]/4096.0,v[2][2];
            uint32_t who[2]={me,them};
            for(int i=0;i<2;i++){double x=s32(who[i]+0xf68)-s->origin[0],z=s32(who[i]+0xf70)-s->origin[2];
                v[i][0]=s->side*(x*fz-z*fx);v[i][1]=x*fx+z*fz;}
            fprintf(stderr,"DR camera: t %d me %.0f %.0f them %.0f %.0f\n",s->t,v[0][0],v[0][1],v[1][0],v[1][1]);
        }
        if(!s->track || s->t<0) {
            const Track *k;
            if(record>=0 && record!=s->last_record && (k=find(t,record,0)) && allowed(p,k))start(p,k,0);
            else if(record>=0 && hit && !s->opponent_hit && (k=find(t,record,1)) && allowed(p,k))start(p,k,-k->delay);
        }
        s->last_record=record;s->opponent_hit=hit;
    }
}

static const double TURN=262144.0/(2*M_PI);   /* 18-bit angles */
static int32_t lerp_angle(int32_t a,int32_t b,int w) {
    int32_t d=(b-a)&0x3ffff;
    if(d&0x20000)d|=~0x3ffff;
    return a+(int32_t)((int64_t)d*w/4096);
}
/* The track's key for this frame, into the game's key k (6 words), blended
 * by the track's ends; the projection distance it needs, 0 for none. */
static int32_t apply(unsigned p,int32_t k[6]) {
    Play *s=&plays[p];
    const Track *t=s->track;
    if(!t || s->t<0)return 0;
    int32_t fx=s->forward[0],fz=s->forward[1];
    if(!s->side) {                      /* the game's camera's side of the forward line */
        int64_t c=(int64_t)(k[0]-s->origin[0])*fz-(int64_t)(k[2]-s->origin[2])*fx;
        s->side=c<0?-1:1;
    }
    const int16_t *v=t->key[s->t];
    double sx=(double)s->side*fz/4096,sz=-(double)s->side*fx/4096,ex[3],tg[3];
    for(int i=0;i<2;i++) {
        double *o=i?tg:ex,a=v[3*i],f=v[3*i+2];
        if(t->hit) {
            double x=a-t->pivot[0],z=f-t->pivot[1];
            a=t->pivot[0]+x*s->turn[0]-z*s->turn[1];f=t->pivot[1]+x*s->turn[1]+z*s->turn[0];
        }
        o[0]=s->origin[0]+a*sx+f*fx/4096.0;
        o[1]=s->origin[1]-v[3*i+1];
        o[2]=s->origin[2]+a*sz+f*fz/4096.0;
    }
    double dx=tg[0]-ex[0],dy=tg[1]-ex[1],dz=tg[2]-ex[2];
    int32_t mine[6]={(int32_t)lround(ex[0]),(int32_t)lround(ex[1]),(int32_t)lround(ex[2]),
                     (int32_t)lround(atan2(dy,sqrt(dx*dx+dz*dz))*TURN),(int32_t)lround(atan2(-dx,dz)*TURN),v[6]};
    int w=4096;
    if(t->blend_in>0 && s->t<t->blend_in)w=(s->t+1)*4096/(t->blend_in+1);
    int left=s->ko?t->frames:t->frames-1-s->t;
    if(t->blend_out>0 && left<t->blend_out){int o=(left+1)*4096/(t->blend_out+1);if(o<w)w=o;}
    /* A throw's track blends back into the fight camera: its place against the fighters as the throw
     * starts (the game's key is still the fight's then), the eye off their midpoint along the line
     * from the thrower and across it, its height, pitch, yaw against the line's and projection, put
     * where the fighters are at the end, on the same side of the line (the thrower kept on his side
     * of the screen). The game's key of those frames was no target: the game's camera goes on from
     * the key applied (camera_keys, the track's), and after the track it turned back to the fight's
     * angle for some 40 frames more (38 degrees after 2+4, slow to come back to the usual
     * angle); it now goes on from the fight's own place, 4 to 7 degrees off. This also
     * replaces the half turn put in when the fighters swapped places (1+3 passes behind the victim). */
    if(!t->hit) {
        uint32_t me=tekken3_actor(p),them=tekken3_actor(p^1);
        double px=s32(me+0xf68),pz=s32(me+0xf70),jx=s32(them+0xf68),jz=s32(them+0xf70);
        double lx=jx-px,lz=jz-pz,ld=sqrt(lx*lx+lz*lz),ux=ld>1?lx/ld:0,uz=ld>1?lz/ld:1,mx=(px+jx)/2,mz=(pz+jz)/2;
        if(ld<=1 && s->t==0){facing(me,&ux,&uz);ld=2;}   /* paired on one place as the throw starts: his facing */
        int32_t line=(int32_t)lround(atan2(-ux,uz)*TURN);
        if(s->t==0 && ld>1) {
            double ex=k[0]-mx,ez=k[2]-mz;
            s->fight_u=ex*ux+ez*uz;s->fight_v=ex*uz-ez*ux;
            s->fight_y=k[1];s->fight_pitch=k[3];s->fight_proj=k[5];
            s->fight_yaw=(k[4]-line)&0x3ffff;
            s->fight=1;
        }
        if(trace>0)fprintf(stderr,"DR camera: t %d left %d line %d\n",s->t,left,line);
        if(t->blend_out>0 && left<t->blend_out && s->fight && ld>1) {
            /* The side the fight camera comes back on: the one nearer the track's own at its first blended frame.
             * A throw crossing the fighters over (a DR throw's 1+3 and 2+4, about 100 to 120 degrees round, DR's
             * camera staying where it was) came back on the thrower's side and swung half round as it blended
             * (2026-11-04: Tekken 3 forced the camera back to its first side). */
            if(!s->fight_side) {
                int32_t keep=(line+s->fight_yaw)&0x3ffff,cross=(keep+0x20000)&0x3ffff;
                int32_t dk=(mine[4]-keep)&0x3ffff,dc=(mine[4]-cross)&0x3ffff;
                if(dk&0x20000)dk=0x40000-dk;
                if(dc&0x20000)dc=0x40000-dc;
                s->fight_side=dc<dk?-1:1;
                if(trace>0)fprintf(stderr,"DR camera: fight side %d (track yaw %d, keep %d, cross %d, start line %d)\n",
                                   s->fight_side,mine[4],keep,cross,(int)s->fight_yaw);
            }
            double fu=s->fight_u*s->fight_side,fv=s->fight_v*s->fight_side;
            k[0]=(int32_t)lround(mx+fu*ux+fv*uz);k[1]=s->fight_y;
            k[2]=(int32_t)lround(mz+fu*uz-fv*ux);
            k[3]=s->fight_pitch;k[4]=(line+s->fight_yaw+(s->fight_side<0?0x20000:0))&0x3ffff;k[5]=s->fight_proj;
        }
    }
    for(int i=0;i<3;i++)k[i]+=(int32_t)((int64_t)(mine[i]-k[i])*w/4096);
    k[3]=lerp_angle(k[3],mine[3],w);k[4]=lerp_angle(k[4],mine[4],w);
    k[5]+=(mine[5]-k[5])*w/4096;
    return k[5];
}

extern void __real_func_80064080(CPUState *cpu);
static int32_t was[6];static unsigned was_n=~0u;   /* trace: the key last applied */
void __wrap_func_80064080(CPUState *cpu) {
    if(cpu->pc!=0 && cpu->pc!=0x80064080){__real_func_80064080(cpu);return;}
    uint32_t frame=psx_mod_read_word(TEKKEN3_DRAW_BUFFER);
    if(frame!=last_frame){last_frame=frame;step();}
    unsigned n=cpu->gpr[4];
    int32_t key[6],proj=0;
    uint32_t at=CAMERA_KEYS+n*24;
    if(n<5) {
        for(int i=0;i<6;i++)key[i]=s32(at+i*4);
        if(trace>0 && psx_mod_read_word(ROUND_KO_SEEN))
            fprintf(stderr,"DR camera: KO frame %u key %u %s replay %d track %d t %d\n",frame,n,
                    was_n==n && !memcmp(was,key,sizeof was)?"same":"new",psx_mod_read_byte(REPLAY_ACTIVE),
                    plays[0].track?plays[0].track->record:-1,plays[0].t);
        for(unsigned p=0;p<2 && !proj;p++)proj=apply(p,key);   /* one camera: player 1's first */
    }
    if(n<5){memcpy(was,key,sizeof was);was_n=n;}
    if(!proj && trace>0 && post_trace>0 && n<5){post_trace--;fprintf(stderr,"DR camera: after, frame %u key %u eye %d %d %d yaw %d head %d %d\n",frame,n,key[0],key[1],key[2],key[4],(int16_t)psx_mod_read_half(TEKKEN3_ACTOR0+0x1278),(int16_t)psx_mod_read_half(TEKKEN3_ACTOR1+0x1278));}
    if(!proj && hold>0 && n<5) {
        if(frame!=hold_frame){hold_frame=frame;hold--;}
        int w=hold>=BLEND?4096:hold*4096/BLEND;      /* the track's key's weight */
        for(int i=0;i<3;i++)key[i]+=(int32_t)((int64_t)(last_key[i]-key[i])*w/4096);
        key[3]=lerp_angle(key[3],last_key[3],w);key[4]=lerp_angle(key[4],last_key[4],w);
        key[5]+=(last_key[5]-key[5])*w/4096;
        proj=key[5];
    }
    if(!proj){__real_func_80064080(cpu);return;}
    for(int i=0;i<6;i++)psx_mod_write_word(at+i*4,(uint32_t)key[i]);
    if(hold<=0 || hold>HOLD+BLEND-1)memcpy(last_key,key,sizeof last_key);
    uint32_t lo=psx_mod_read_half(CAMERA_WORK+0x66),hi=psx_mod_read_half(CAMERA_WORK+0x68);
    psx_mod_write_half(CAMERA_WORK+0x66,(uint16_t)proj);psx_mod_write_half(CAMERA_WORK+0x68,(uint16_t)proj);
    __real_func_80064080(cpu);
    psx_mod_write_half(CAMERA_WORK+0x66,(uint16_t)lo);psx_mod_write_half(CAMERA_WORK+0x68,(uint16_t)hi);
}
