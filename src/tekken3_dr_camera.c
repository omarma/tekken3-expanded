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
 * at the ends a throw's track asks for (a hit's cut is a cut). The key's
 * projection distance goes through a clamp to the range camera_work +0x66 /
 * +0x68 (500 both in a fight): camera_key_apply calls it last (0x80063C64,
 * which sets it with 0x80081238), a deferred call that runs once this hook
 * has returned. The range is opened for a track's key; put back as the call
 * returned, a DRCAM 1 or 2 track's projection was never applied (the game
 * stayed at 500) and is kept so. From DRCAM 3 the range stays open until the
 * clamp has run (camera_key_apply resumed after it, at 0x80064160), and the
 * track's projection is applied, at the scale of tools/psp/dr_camera.py
 * (PROJECTION_SCALE). As a throw ends the game blends its cameras itself for
 * some frames (camera_key_blend, 0x80064170, key 3): it applies its key, then
 * sets the projection once more with the blend's own (0x80063C64 again, back at
 * 0x800645F0). For a key applied from there the range stays open until that
 * second clamp has run, which brings the game's value to the track's: closed
 * at the first, the zoom fell to 500 for those frames. The side of the track is the side the game's camera
 * is on when it starts: a fighter on the right plays it mirrored. A hit's cut is
 * turned round its pivot to one of DR's three angles, picked by the frame
 * counter (the same frame, the same angle).
 *
 * A throw is not symmetric (the thrower holds with one arm, the victim lands
 * beside the line): mirrored, a close shot looked beside the fighters (400 to
 * 1350 across in 19 takes of two throws). DR keeps a camera for either side of
 * the line (two animations, or two computed shots) and plays the one of the
 * side its camera is on. A DRCAM 3 track gives the side of the line the
 * game's camera is on for it (tools/psp/dr_camera.py: the other side than
 * DR's camera, DR's world being Tekken 3's mirrored across the line): once
 * the game's camera's side is known, the drawn track of that side plays as
 * it was taken; a side with none plays the other side's, mirrored.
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
#include "tekken3_fight_camera.h"
#include "tekken3_ttt1_assets.h"
#include "tekken3_dr_moves.h"
#include "tekken3_dr_reactions.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_cine.h"
#include "tekken3_dr_camera.h"
#include "tekken3_state.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "DR camera"
#include "tekken3_log.h"

/* camera_key_apply's deferred call of the projection clamp, and where camera_key_apply resumes after it. In
 * camera_key_blend: where its call of camera_key_apply returns, and its own call of the clamp after that. */
enum { CLAMP_CALL=0x80063c64u, CLAMP_RETURN=0x80064160u, BLEND_APPLIED=0x800645e8u, BLEND_CLAMP_RETURN=0x800645f0u };
enum { CAMERA_KEYS=0x800a02a8u, CAMERA_WORK=0x800a8c70u, ROUND_KO_SEEN=0x80095498u, REPLAY_ACTIVE=0x800a04cdu, RAND_SEED=0x800a39b8u,
       DEMO_MODE=0x800aded4u };
/* TRACKS_MAX: the most tracks read from a pack's camera file. A drawn throw has a track per variant and per side
 * of the line: one moveset's throws were measured at 432 (2026-12-10). tools/psp/dr_camera.py has the same
 * number and refuses to write a pack beyond it. */
enum { TRACKS_MAX=2048, FRAMES_MAX=600 };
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
    int side;                          /* DRCAM 3: the side of the line the game's camera is on for it (1, -1), 0 either */
    int from_hold,from_length;         /* DRCAM 6: the blend starts from the key shown (see From), 0 0: the game's */
    int from_smooth;                   /* 0 in a line, 1 smooth, DRCAM 7: KEEP */
    int release;                       /* DRCAM 4: frames of the blend into the game's key after it, 0: HOLD and BLEND */
    int16_t (*key)[8];                 /* eye s u f, target s u f, projection, DRCAM 5: weight (4096 before) */
} Track;
typedef struct {
    unsigned generation;
    int attempted,count;
    int version;                       /* the file's DRCAM version: from 3, the projection is applied */
    Track tracks[TRACKS_MAX];
} Table;
typedef struct {
    const Track *track;                /* playing (t >= 0) or waiting for its delay (t < 0) */
    int track_no;                      /* its number in the player's table, which a save state keeps in its place */
    int t,side;                        /* side: 0 until the first key decides it */
    double turn[2];                    /* a hit's cut: cos, sin of its angle round the pivot */
    int32_t origin[3],forward[2];      /* forward: x, z, 4096 = 1 */
    int last_record,opponent_hit;
    int ko;                            /* the round's K.O. seen: no blend out, the last key held */
    int fight;                         /* a throw's: the fight camera's place against the fighters, read at its start */
    double fight_u,fight_v;            /* the eye off their midpoint, along the line to the opponent and across it */
    int32_t fight_y,fight_pitch,fight_yaw,fight_proj;   /* yaw against the line's */
    int round_known;                   /* DRCAM 5: round_theta is set */
    double round_theta;                /* the angle round the fighters the fight camera's side is picked by: the shot's
                                        * at full weight, else the one the fight camera was last taken at */
    int32_t base[6];                   /* DRCAM 5, a throw's: the fight camera's key the frame before, base_known: set */
    int base_known;
    int up;                            /* DRCAM 5, a throw's: 0 its shot coming in (base kept), 1 over, 2 base going to the
                                        * fight camera's place by steps */
    double mid[2];                     /* the fighters' midpoint (x, z) base was taken at */
    double way[2];int way_known;       /* the blend's turn round the fighters and its relative yaw, the frame before */
    double off,togo;                   /* DRCAM 5, a throw's blend out: the fight camera's side moved round the fighters
                                        * so far, and still to move (see FLIP) */
    int from;                          /* DRCAM 6: the track starts from from_key */
    int32_t from_key[6];               /* the key shown the frame before its start */
    int kept;double keep,keep_pitch;   /* DRCAM 7, KEEP, set once: the turn of the keys round their target, the pitch */
    int aim_known,aim_t;double aim[2]; /* DRCAM 7: the point looked at, the fighters' midpoint followed (KEEP_FOLLOW) */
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
/* DRCAM 5: a throw's track ends on the fight camera's place (fight_key), the game may still apply the throw's camera
 * (key 1 of camera_keys, or its end blend, key 3) until the thrower's move ends. Until it goes back to its fight
 * camera (key 0) that place is shown, on the side of the fighters picked through the track; on key 0's first frame
 * the key shown the frame before is written instead of the game's own (put across the fighters' line, on its first
 * side): the game goes on from it, keeps that side and turns to its usual angle by itself (63 degrees in some 60
 * frames). At most HAND frames (the longest wait measured was 33 frames over 120 returns); then, as after key 0
 * comes back, the key shown goes to the game's by steps: SETTLE round the fighters (22.5 degrees in 5 frames, DR's
 * fastest turn over 310 of its returns), the distance and height by theirs. A K.O., a replay, a cine or another
 * screen stops both; a new track takes over. */
enum {HAND=60};
/* DRCAM 6: a throw that goes on (a chain's next step, an escape from it). DR's camera then does not start from its
 * fight camera: the other end of its shot's blend is the key it last showed, zoom included, which goes to its fight
 * camera while the new shot comes in (in a line over 60 frames after a filmed shot, 12 steps measured; an escape holds
 * it some 36 frames, then goes back over some 48, smooth). From: a track with from_length takes as the other end of
 * its blend the key shown the frame before it starts, held from_hold frames where it is in the world, then moved to the
 * fight camera's key over from_length frames, round the fighters, linear or smooth. The key shown must be the frame
 * before's, in the fight (a replay, a round, a cine or another screen between: the fight camera's, as without). A track
 * that holds holds DR's shot: it starts only as it takes over from one of this player's, else the record has none (the
 * fight camera would stand still). seen_key: the key camera_key_apply showed last in a fight, its projection as shown
 * (through the range when no track's is applied), whoever gave it; seen_frame: its
 * frame, counted by frames (TEKKEN3_DRAW_BUFFER only alternates).
 * DRCAM 7, KEEP: DR's shot for the moves with no camera of their own looks the way the camera shown looks, its yaw
 * (within 2 degrees through the shot) and its pitch (564 shots: 0.00 degrees off at the median, 1.5 at most), at a
 * point between the fighters, followed with their height too. The track's keys, filmed in one such take, have their
 * eye turned round that point, their target, for the view to keep the yaw and the pitch of the key shown as the
 * track starts (round the fighters' midpoint it lost the thrower once a throw sends the other far). That key is the
 * last track's, or the fight camera's when none was playing (a throw that starts on this shot): it holds a shot of
 * its own, so it needs none before it. With no key shown (a replay, a round before) it takes the game's. DR's
 * distance follows the fighters as one is thrown far: neither over KEEP_ACROSS columns from the middle (90 frames
 * of 10 takes: within 33 on the mean, of 4200 to 6400), which the take's own does for its own angle alone. Its
 * pitch stays as it backs off (30 shots, to a hundredth of a degree), the eye's height following for the view to
 * pass through the same point. The point it looks at is the fighters' hips' midpoint, followed KEEP_FOLLOW / 1024 of
 * the way a frame (11 takes: 16 off on the median, against 44 to 203 for the midpoint itself): the keys' own point is
 * where DR's fighters were, and a throw that starts from the guard may move them elsewhere here. Its height stays the
 * keys'; the view's turn is the keys' too, the fighters turning round do not turn it. A kept track giving way to the
 * next one hands its point on. */
enum {KEEP=2,KEEP_ACROSS=212,KEEP_FOLLOW=82};
static int32_t seen_key[6];static uint32_t frames,seen_frame;static int seen;
static const double SETTLE=4.5*M_PI/180;
/* A throw's blend out: the fight camera's side changes once it is FLIP_OVER round from the shot while the shot is at
 * FLIP_WEIGHT at least, FLIP_STEP a frame at most, the view FLIP_VIEW a frame for it. */
static const double FLIP_OVER=95*M_PI/180,FLIP_STEP=60*M_PI/180,FLIP_VIEW=3*M_PI/180;
enum {FLIP_WEIGHT=3686};          /* the shot at 90 percent at least: early in its blend out */
/* The fight camera's distance to the fighters and its height follow their gap (the game's own fit, see fight_key),
 * set by the game itself each frame: as its key 0 comes back the key shown goes to them by these steps a frame at
 * most (a 3000 move in 50 frames). */
enum {DISTANCE_STEP=60,HEIGHT_STEP=15};
/* The projection likewise (its place 0 keeps a throw camera's while the game holds key 1: the fight camera's own
 * comes from its last frame of key 0; a 124 move in 16 frames). */
enum {PROJECTION_STEP=8};
/* A track with a release (DRCAM 4) holds DR's camera to its end, DR's own return to its fight camera included (a
 * shot that keeps both fighters in frame): the blend into the game's key then starts at once, without HOLD, over its
 * release, as a smoothstep (DR's return's own curve, within 0.005 of the weight measured on a computed shot, 48
 * frames). Others: HOLD, then BLEND, linear. release, length: the ended track's blend and the whole of it; smooth:
 * the curve. held3: the ended track was DRCAM 3 or later, its blended projection applied through the blend (the range
 * opened as for its keys), else the blend's key went to the clamp at 500. */
static int release=BLEND,length=HOLD+BLEND,smooth,held3;
static int hold;static uint32_t hold_frame;static int32_t last_key[6];
/* Trace topic dr-camera (TEKKEN3_DR_CAMERA_TRACE): both fighters in the track's frame, every 5 frames. */
static int trace=-1;
static int traced_weight;              /* trace: the DRCAM 5 weight of the key last applied */
/* DRCAM 5, a throw's: the key camera_key_apply is called with (0 the fight camera, else a shot or the throw's camera)
 * and the one of the call before; hand: frames left of the hand over to the fight camera after a track, 0 none;
 * hand_theta: the angle round the fighters of the key shown the frame before; settle: the key shown is moving to the
 * game's by steps; shown_key: the key shown. */
static unsigned key_now=0,key_before=0;
/* The fight camera as the game last gave it alone (key 0, nothing applied): its pitch, its projection and its yaw
 * against the look at the fighters' midpoint. Its distance and height are the gap's (fight_key). */
static double fight_look;static int32_t fight_pitch,fight_proj;static int fight_known;
static int hand,settle;static int32_t shown_key[6];static double hand_theta;
/* A DRCAM 3 track's projection range, open until the deferred clamp has run (see the top): the range to put back,
 * and for the trace how often it was opened and put back where the clamp returns. */
static int blending;                   /* the key being applied is camera_key_blend's: a second clamp follows */
static int range_open;static uint16_t range_lo,range_hi;static unsigned range_opened,range_closed;
static void range_close(void) {
    psx_mod_write_half(CAMERA_WORK+0x66,range_lo);psx_mod_write_half(CAMERA_WORK+0x68,range_hi);
    range_open=0;
}

static void table_free(Table *t) {
    for(int i=0;i<t->count;i++)free(t->tracks[i].key);
    memset(t,0,sizeof *t);
}

/* <prefix>-camera.txt: "DRCAM 1", then per track
 * "track <record> <hit|throw> <delay> <blend in> <blend out> <frames>", a
 * DRCAM 2 track's threshold (0..4095, a record's tracks in order), a
 * DRCAM 3 track's side (1, -1: the side of the line the game's camera is on
 * for it, the same draw's tracks of both sides with the same threshold; 0
 * either side; a DRCAM 3 file's projections are applied), a DRCAM 4
 * track's release (0..FRAMES_MAX: the frames of its blend into the game's
 * key, smooth and at once, 0 for HOLD and BLEND; read, not used, in DRCAM
 * 5), a hit's pivot (across, forward: the point its cut turns round), and
 * its frames, seven numbers each (DRCAM 5: eight, DR's shot alone and its
 * weight, 0..4096: the key applied is that shot blended at that weight with
 * the game's own key of the frame, as DR blends it with its fight camera;
 * the track ends on its weight, no blend after it). DRCAM 6: after the release
 * "<hold> <length> <smooth>", where the blend's other end starts (see From;
 * 0 0 0: the game's camera). DRCAM 7: <smooth> may be 2 (KEEP), which a
 * reader of DRCAM 6 would take for smooth. Only DR packs have one. */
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
    if(fscanf(f," DRCAM %d",&version)!=1 || version<1 || version>7){fclose(f);return NULL;}
    t->version=version;
    while(t->count<TRACKS_MAX) {
        Track *k=&t->tracks[t->count];
        if(fscanf(f," track %d %7s %d %d %d %d",&k->record,kind,&k->delay,&k->blend_in,&k->blend_out,&k->frames)!=6)break;
        if(k->frames<1 || k->frames>FRAMES_MAX)break;
        k->hit=!strcmp(kind,"hit");
        k->threshold=0xfff;
        if(version>=2 && fscanf(f,"%d",&k->threshold)!=1)break;
        k->side=0;
        if(version>=3 && (fscanf(f,"%d",&k->side)!=1 || k->side<-1 || k->side>1))break;
        k->release=0;
        if(version>=4 && (fscanf(f,"%d",&k->release)!=1 || k->release<0 || k->release>FRAMES_MAX))break;
        k->from_hold=k->from_length=k->from_smooth=0;
        if(version>=6 && (fscanf(f,"%d %d %d",&k->from_hold,&k->from_length,&k->from_smooth)!=3 || k->from_hold<0 ||
                          k->from_length<0 || k->from_hold+k->from_length>k->frames ||
                          (k->from_hold && !k->from_length) || k->from_smooth<0 ||
                          (version>=7 && k->from_smooth>KEEP)))break;
        if(version<7 && k->from_smooth)k->from_smooth=1;
        if(version>=5)k->release=0;     /* read, not used: a DRCAM 5 track ends on the game's key */
        if(k->hit && fscanf(f,"%d %d",&k->pivot[0],&k->pivot[1])!=2)break;
        k->key=calloc((size_t)k->frames,sizeof *k->key);
        int ok=k->key!=NULL;
        for(int i=0;ok && i<k->frames;i++)
            for(int j=0;j<8;j++){int v=4096;if((j<7 || version>=5) && fscanf(f,"%d",&v)!=1){ok=0;break;}
                if(j==7 && (v<0 || v>4096)){ok=0;break;}k->key[i][j]=(int16_t)v;}
        if(!ok){free(k->key);k->key=NULL;break;}
        t->count++;
    }
    char rest[8];
    if(fscanf(f," %7s",rest)==1)       /* the file goes on: say so, the moves after have no camera */
        LOG_WARNING("%s: %d tracks read, the rest ignored (%s)",path,t->count,
                t->count==TRACKS_MAX?"more than the engine reads":"a track it cannot read");
    fclose(f);
    LOG_INFO("P%u %s, %d tracks",p+1,prefix,t->count);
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
    s->from=!k->hit && k->from_length>0 && seen && seen_frame+1==frames;
    if(s->from)memcpy(s->from_key,seen_key,sizeof s->from_key);
    uint32_t me=tekken3_actor(p),them=tekken3_actor(p^1);
    s->aim_known=s->aim_known && s->track && !s->track->hit && s->track->from_smooth==KEEP && !k->hit &&
                 k->from_smooth==KEEP;   /* a kept track giving way to the next one hands its point on */
    s->track=k;s->track_no=(int)(k-tables[p].tracks);s->t=t;s->side=0;s->fight=0;s->fight_side=0;s->up=0;s->way_known=0;s->off=0;s->togo=0;s->kept=0;
    /* DR draws a cut's angle: across, or 60 degrees towards either end of the line. */
    double a=k->hit?((int)(last_frame%3)-1)*M_PI/3:0;
    s->turn[0]=cos(a);s->turn[1]=sin(a);
    s->origin[0]=s32(me+0xf68);s->origin[1]=s32(me+4);s->origin[2]=s32(me+0xf70);
    double dx=s32(them+0xf68)-s->origin[0],dz=s32(them+0xf70)-s->origin[2],d=sqrt(dx*dx+dz*dz);
    if(d<1){facing(me,&dx,&dz);d=1;}           /* paired on one place: his facing (was +z, a camera at random) */
    s->forward[0]=(int32_t)lround(dx/d*4096);s->forward[1]=(int32_t)lround(dz/d*4096);
    LOG_INFO("P%u record %d, %s track (threshold %d)",p+1,k->record,k->hit?"hit":"throw",k->threshold);
    if(s->from && trace>0)LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "from the key shown %d %d %d yaw %d proj %d, held %d, to the fight's in %d",
                                  s->from_key[0],s->from_key[1],s->from_key[2],s->from_key[4],s->from_key[5],k->from_hold,k->from_length);
}
static void trace_yield(unsigned p,const Track *k) {
    LOG_INFO("P%u track of record %d at t %d gives way to record %d's",p+1,plays[p].track->record,
            plays[p].t,k->record);
}
/* The track may start in this mode; the log says so when it may not. */
static int allowed(unsigned p,const Track *k) {
    if(k->from_hold>0 && k->from_smooth!=KEEP && !(plays[p].track && plays[p].t>=0 && seen && seen_frame+1==frames)) {
        LOG_INFO("P%u record %d, no shot to hold",p+1,k->record);
        return 0;
    }
    if(cameras_on(k->hit))return 1;
    LOG_INFO("P%u record %d, %s track off in mode %u",p+1,k->record,k->hit?"hit":"throw",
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
    if(trace<0)trace=tekken3_trace_on(TEKKEN3_TRACE_DR_CAMERA);
    int ko=psx_mod_read_word(ROUND_KO_SEEN)!=0,replay=psx_mod_read_byte(REPLAY_ACTIVE)!=0;
    for(unsigned p=0;p<2;p++) {
        Play *s=&plays[p];
        const Table *t=state==TEKKEN3_SCREEN_FIGHT && !replay && !tekken3_cine_pending()?table_for(p):NULL;
        if(!t){memset(s,0,sizeof *s);s->last_record=-1;continue;}
        uint32_t me=tekken3_actor(p),them=tekken3_actor(p^1);
        int record=tekken3_ttt1_record_index(p,psx_mod_read_word(me+0x54));
        int hit=psx_mod_read_byte(them+0xd0)!=0;
        s->ko=ko;
        if(s->track && ++s->t>=s->track->frames){if(ko)s->t=s->track->frames-1;else{
            if(!s->track->hit && t->version>=5) {   /* DRCAM 5: its last weight 0, the fight camera's key already */
                hold=0;hand=key_now!=0?HAND:0;settle=key_now==0;hand_theta=s->round_theta+s->off+s->togo;
            }
            else if(!s->track->hit){
                smooth=s->track->release>0;release=smooth?s->track->release:BLEND;length=smooth?release:HOLD+BLEND;
                hold=length;held3=t->version>=3;
            }
            s->track=NULL;s->round_known=0;s->base_known=0;post_trace=240;
            if(trace>0)LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "P%u track over; projection range opened %u times, put back after the "
                               "clamp %u",p+1,range_opened,range_closed);
        }}
        if(s->track && s->t>=0 && s->t%5==0 && trace) {
            double fx=s->forward[0]/4096.0,fz=s->forward[1]/4096.0,v[2][2];
            uint32_t who[2]={me,them};
            for(int i=0;i<2;i++){double x=s32(who[i]+0xf68)-s->origin[0],z=s32(who[i]+0xf70)-s->origin[2];
                v[i][0]=s->side*(x*fz-z*fx);v[i][1]=x*fx+z*fz;}
            LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "t %d me %.0f %.0f them %.0f %.0f",s->t,v[0][0],v[0][1],v[1][0],v[1][1]);
        }
        if(!s->track || s->t<0) {
            const Track *k;
            if(record>=0 && record!=s->last_record && (k=find(t,record,0)) && allowed(p,k))start(p,k,0);
            else if(record>=0 && hit && !s->opponent_hit && (k=find(t,record,1)) && allowed(p,k))start(p,k,-k->delay);
        }
        else if(t->version>=3 && record>=0 && record!=s->track->record) {
            /* DRCAM 3 or later: a track playing on past its record (DR's return to its fight camera) gives way to
             * the next record's own track, as DR's new shot takes over from the camera it finds (its blend in from
             * the key applied); the track given way plays no blend after it. A record with no track cuts nothing. */
            const Track *k;
            if(record!=s->last_record && (k=find(t,record,0)) && allowed(p,k)){trace_yield(p,k);start(p,k,0);}
            else if(hit && !s->opponent_hit && (k=find(t,record,1)) && allowed(p,k)){trace_yield(p,k);start(p,k,-k->delay);}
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
static void fight_key(int32_t k[6]);
static int toward(int32_t k[6],const int32_t base[6],double turn);
static double round_angle(const int32_t k[6],double cx,double cz);
static void midpoint(double *cx,double *cz);
static void near_side(int32_t k[6],double theta);
/* k, a fraction f (0..1) of the way from the key a to it, round the fighters' midpoint. */
static void from_blend(int32_t k[6],const int32_t a[6],double f) {
    double cx,cz;midpoint(&cx,&cz);
    double ta=round_angle(a,cx,cz),tk=round_angle(k,cx,cz),th=ta+remainder(tk-ta,2*M_PI)*f;
    double ra=hypot(a[0]-cx,a[2]-cz),rk=hypot(k[0]-cx,k[2]-cz),r=ra+(rk-ra)*f;
    double ya=remainder(a[4]/TURN-ta,2*M_PI),yk=remainder(k[4]/TURN-tk,2*M_PI);
    k[0]=(int32_t)lround(cx-r*sin(th));k[2]=(int32_t)lround(cz+r*cos(th));
    k[1]=a[1]+(int32_t)lround((k[1]-a[1])*f);
    k[3]=lerp_angle(a[3],k[3],(int)lround(f*4096));
    k[4]=(int32_t)lround((th+ya+remainder(yk-ya,2*M_PI)*f)*TURN)&0x3ffff;
    k[5]=a[5]+(int32_t)lround((k[5]-a[5])*f);
}
/* The track's key for this frame, into the game's key k (6 words), blended
 * by the track's ends; the projection distance it needs, 0 for none. */
static int32_t apply(unsigned p,int32_t k[6]) {
    Play *s=&plays[p];
    const Track *t=s->track;
    if(!t || s->t<0)return 0;
    int32_t fx=s->forward[0],fz=s->forward[1];
    if(!s->side) {                      /* the game's camera's side of the forward line */
        const int32_t *on=s->from?s->from_key:k;   /* DRCAM 6: the key shown's */
        int64_t c=(int64_t)(on[0]-s->origin[0])*fz-(int64_t)(on[2]-s->origin[2])*fx;
        s->side=c<0?-1:1;
        /* DRCAM 7, KEEP: never mirrored, the fighters are not: its eye is turned to the view's side anyway */
        if(t->side && t->from_smooth==KEEP)s->side=t->side;
        else if(t->side) {
            /* DRCAM 3: the drawn track (its threshold) for this side, if there is one; else the other side's,
             * mirrored */
            const Table *tb=&tables[p];
            const Track *o=NULL;
            for(int i=0;i<tb->count && !o;i++) {
                const Track *x=&tb->tracks[i];
                if(x->record==t->record && x->hit==t->hit && x->threshold==t->threshold && x->side==s->side &&
                   s->t<x->frames)o=x;
            }
            if(o)s->track=t=o;
            if(trace>0)LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "P%u record %d, camera side %d, track for side %d%s",p+1,t->record,
                               s->side,t->side,t->side==s->side?"":" (mirrored)");
        }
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
    if(!t->hit && t->from_smooth==KEEP) {   /* DRCAM 7: turned to look the way the key shown as it started did */
        if(!s->kept) {
            const int32_t *on=s->from?s->from_key:k;
            s->keep=remainder((on[4]-mine[4])/TURN,2*M_PI);s->keep_pitch=remainder(on[3]/TURN,2*M_PI);s->kept=1;
            if(trace>0)LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "P%u record %d keeps the view's turn, %.1f degrees from its take's"
                               "%s",p+1,t->record,s->keep*180/M_PI,s->from?"":" (the game's key)");
        }
        double yaw=atan2(-dx,dz)+s->keep,r=hypot(hypot(dx,dz),dy)*cos(s->keep_pitch),cx,cz;
        midpoint(&cx,&cz);
        if(!s->aim_known){s->aim[0]=cx;s->aim[1]=cz;s->aim_known=1;s->aim_t=s->t;}
        else if(s->t!=s->aim_t) {
            s->aim[0]+=(cx-s->aim[0])*KEEP_FOLLOW/1024;s->aim[1]+=(cz-s->aim[1])*KEEP_FOLLOW/1024;s->aim_t=s->t;
        }
        tg[0]=s->aim[0];tg[2]=s->aim[1];
        for(unsigned i=0;i<2;i++) {     /* both fighters kept in: the eye goes back for the one farthest across */
            double x=s32(tekken3_actor(i)+0xf68)-tg[0],z=s32(tekken3_actor(i)+0xf70)-tg[2];
            double back=fabs(x*cos(yaw)+z*sin(yaw))*v[6]/KEEP_ACROSS-(z*cos(yaw)-x*sin(yaw));
            if(r<back)r=back;
        }
        mine[0]=(int32_t)lround(tg[0]+r*sin(yaw));mine[2]=(int32_t)lround(tg[2]-r*cos(yaw));
        mine[1]=(int32_t)lround(tg[1]-r*tan(s->keep_pitch));mine[3]=(int32_t)lround(s->keep_pitch*TURN);
        mine[4]=(int32_t)lround(yaw*TURN);
    }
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
        if(trace>0)LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "t %d left %d line %d",s->t,left,line);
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
                if(trace>0)LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "fight side %d (track yaw %d, keep %d, cross %d, start line %d)",
                                   s->fight_side,mine[4],keep,cross,(int)s->fight_yaw);
            }
            double fu=s->fight_u*s->fight_side,fv=s->fight_v*s->fight_side;
            k[0]=(int32_t)lround(mx+fu*ux+fv*uz);k[1]=s->fight_y;
            k[2]=(int32_t)lround(mz+fu*uz-fv*ux);
            k[3]=s->fight_pitch;k[4]=(line+s->fight_yaw+(s->fight_side<0?0x20000:0))&0x3ffff;k[5]=s->fight_proj;
        }
    }
    if(tables[p].version>=5) {
        /* DRCAM 5: the key is DR's shot alone and its weight, DR's own blend with its fight camera; the game's
         * fight camera takes that camera's part (its projection through its range, as the game has it): its key 0
         * live, or while the game applies another key the place it goes back to (fight_key) */
        w=(int)((int64_t)w*v[7]/4096);
        int32_t lo=psx_mod_read_half(CAMERA_WORK+0x66),hi=psx_mod_read_half(CAMERA_WORK+0x68);
        k[5]=k[5]<lo?lo:k[5]>hi?hi:k[5];
        /* Round the fighters, not across them: from their midpoint (live), the eye's angle, its distance and its
         * height blended, the yaw against that angle and the pitch too. DR's fight camera is always on its shot's
         * side of the fighters (at most 83 degrees round from it, measured over 310 returns); the game's may be
         * across them, so its key is taken as it is or half a turn round them, whichever is nearer to where the
         * shot last was at full weight, then to where it was taken the frame before: the game's key goes on from
         * the key applied and may come over to that side by itself. With no full weight yet (a blend in) that is
         * the game's own side; a track giving way to the next one hands its side on. */
        if(!t->hit) {
            /* the fight camera's key: camera_keys 0, which the game keeps following the fighters while it applies the
             * throw's camera (key 1); as it goes back to key 0 it gives a key of its own, not that one: the one of
             * the frame before is kept that frame (the game goes on from the key written) */
            double cx,cz;midpoint(&cx,&cz);
            if(v[7]>=4096)s->up=1;
            else if(!s->up && s->t>0 && v[7]<t->key[s->t-1][7])s->up=2;
            if(key_now!=0 && s->up!=1 && s->base_known) {
                /* The game leaves its fight camera some 19 frames into a throw, its shot hardly there yet: that
                 * camera is kept as it was, moved with the fighters' midpoint, until the shot is at full weight, where
                 * it is not seen: the place the game would give it (fight_key) may be 79 degrees round them, and the
                 * view went there in a frame. A shot never at full weight: kept until its weight falls, then to that
                 * place by steps. */
                if(s->up) {
                    fight_key(k);near_side(k,round_angle(s->base,cx,cz));
                    if(!toward(k,s->base,SETTLE))s->up=1;
                }
                else {
                    memcpy(k,s->base,sizeof s->base);
                    k[0]+=(int32_t)lround(cx-s->mid[0]);k[2]+=(int32_t)lround(cz-s->mid[1]);
                }
            }
            /* Blending out of a shot that was at full weight, the game may go back to its key 0 before the track
             * ends: that key goes on from the one shown (the blend, most of it the shot's), not from its place of
             * the fight; the place the game gives it (fight_key) stays the other end of the blend, as DR's own
             * fight camera, which never turns back as its shot leaves. */
            else if(key_now!=0 || s->up==1)fight_key(k);
            else if(key_before!=0 && s->base_known)memcpy(k,s->base,sizeof s->base);
            else if(s->base_known)toward(k,s->base,SETTLE);
            memcpy(s->base,k,sizeof s->base);s->base_known=1;s->mid[0]=cx;s->mid[1]=cz;
            if(s->from) {               /* DRCAM 6: the key shown as the track started, on its way to that one */
                double x=s->t<t->from_hold?0:(double)(s->t-t->from_hold)/t->from_length,cx,cz;
                midpoint(&cx,&cz);
                if(s->t==0){s->round_theta=round_angle(s->from_key,cx,cz);s->round_known=1;}
                if(x>=1)s->from=0;
                else {
                    near_side(k,s->round_theta);
                    from_blend(k,s->from_key,t->from_smooth?x*x*(3-2*x):x);
                }
            }
        }
        uint32_t me=tekken3_actor(p),them=tekken3_actor(p^1);
        double cx=(s32(me+0xf68)+(double)s32(them+0xf68))/2,cz=(s32(me+0xf70)+(double)s32(them+0xf70))/2;
        double tm=atan2(-(mine[0]-cx),mine[2]-cz),tg=atan2(-(k[0]-cx),k[2]-cz);
        double rg=remainder(k[4]/TURN-tg,2*M_PI);
        if(s->round_known && fabs(remainder(tg-s->round_theta,2*M_PI))>M_PI/2)tg+=M_PI;
        s->round_theta=w>=4096?tm:tg;s->round_known=1;
        /* Blending out of a throw's shot, the fight camera's side is the one nearer the shot of the moment, as DR's
         * (at most 83 degrees round from its shot, over 310 returns): the fighters' line may turn the other way
         * as the shot leaves (the fighters part as DR's mirrored, its place over FLIP_OVER round from the shot). Past
         * FLIP_OVER from the shot, the place goes half a turn round them, through the shot's side, by steps the
         * view follows by FLIP_VIEW a frame at most (the place's weight times its step); only early in the blend out,
         * where the shot is still most of the view (later the half turn adds to the blend's own turn, up to
         * 7 degrees a frame; at weight 0 the shot is no longer seen and the hand over would start half a turn round). */
        if(!t->hit && s->up==1 && w<4096) {
            double end=tg+s->off+s->togo,from=remainder(tm-end,2*M_PI);
            if(fabs(from)>FLIP_OVER && w>=FLIP_WEIGHT) {
                s->togo+=from>0?M_PI:-M_PI;
                if(trace>0)LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "P%u t %d fight side moved round, %.0f degrees from the shot",
                                   p+1,s->t,fabs(from)*180/M_PI);
            }
            double step=FLIP_VIEW/(1-w/4096.0);
            if(step>FLIP_STEP)step=FLIP_STEP;
            if(fabs(s->togo)<=step){s->off+=s->togo;s->togo=0;}
            else{s->off+=s->togo>0?step:-step;s->togo-=s->togo>0?step:-step;}
        }
        tg+=s->off;
        double d=remainder(tm-tg,2*M_PI),dr=remainder(mine[4]/TURN-tm-rg,2*M_PI);
        /* Blending (weight strictly between 0 and full), each turn goes on the way it went the frame before: the
         * shorter way changes side as the shot and the fight camera pass half a turn apart, and the view went half
         * round in a frame. A track's first blended frame, and one after a frame at weight 0 or full, takes the
         * shorter way. */
        if(w>0 && w<4096) {
            double nd=d,nr=dr;
            if(s->way_known) {
                nd=d+2*M_PI*round((s->way[0]-d)/(2*M_PI));nr=dr+2*M_PI*round((s->way[1]-dr)/(2*M_PI));
                if(fabs(nd)>1.5*M_PI)nd=d;
                if(fabs(nr)>1.5*M_PI)nr=dr;
            }
            if(trace>0 && (nd!=d || nr!=dr))
                LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "P%u t %d blend kept on its way: round %.0f degrees (the shorter way %.0f), "
                        "yaw %.0f (%.0f)",p+1,s->t,nd*180/M_PI,d*180/M_PI,nr*180/M_PI,dr*180/M_PI);
            d=nd;dr=nr;s->way[0]=d;s->way[1]=dr;s->way_known=1;
        }
        else s->way_known=0;
        double f=w/4096.0,th=tg+d*f,r=hypot(k[0]-cx,k[2]-cz),rm=hypot(mine[0]-cx,mine[2]-cz);
        r+=(rm-r)*f;
        double rel=rg+dr*f;
        int32_t line[3];                /* trace: the straight blend's eye, how far the one round the fighters is */
        for(int i=0;i<3;i++)line[i]=k[i]+(int32_t)((int64_t)(mine[i]-k[i])*w/4096);
        k[0]=(int32_t)lround(cx-r*sin(th));k[2]=(int32_t)lround(cz+r*cos(th));
        k[1]+=(int32_t)((int64_t)(mine[1]-k[1])*w/4096);
        k[3]=lerp_angle(k[3],mine[3],w);k[4]=(int32_t)lround((th+rel)*TURN)&0x3ffff;
        k[5]+=(mine[5]-k[5])*w/4096;
        traced_weight=w;
        if(trace>0 && s->t%5==0)
            LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "t %d round %.0f degrees, off the straight blend %.0f, eye to the fighters %.0f %.0f",
                    s->t,d*180/M_PI,sqrt(pow(k[0]-line[0],2)+pow(k[1]-line[1],2)+pow(k[2]-line[2],2)),
                    hypot(k[0]-s32(me+0xf68),k[2]-s32(me+0xf70)),hypot(k[0]-s32(them+0xf68),k[2]-s32(them+0xf70)));
    }
    else {
        for(int i=0;i<3;i++)k[i]+=(int32_t)((int64_t)(mine[i]-k[i])*w/4096);
        k[3]=lerp_angle(k[3],mine[3],w);k[4]=lerp_angle(k[4],mine[4],w);
        k[5]+=(mine[5]-k[5])*w/4096;
    }
    if(trace>0 && s->t%5==0) {          /* the key applied, in the track's frame as its keys (a target 1000 away) */
        double ax=(double)s->side*fz/4096,az=-(double)s->side*fx/4096,ux=fx/4096.0,uz=fz/4096.0;
        double px=k[0]-s->origin[0],pz=k[2]-s->origin[2],pi=k[3]/TURN,ya=k[4]/TURN;
        double dx=-sin(ya)*cos(pi),dy=sin(pi),dz=cos(ya)*cos(pi),ea=px*ax+pz*az,ef=px*ux+pz*uz,eu=s->origin[1]-k[1];
        LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "t %d applied %.0f %.0f %.0f %.0f %.0f %.0f %d weight %d",s->t,ea,eu,ef,
                ea+1000*(dx*ax+dz*az),eu-1000*dy,ef+1000*(dx*ux+dz*uz),k[5],w);
    }
    return k[5];
}

/* The key's eye round the fighters' midpoint (cx, cz), as apply measures it. */
static double round_angle(const int32_t k[6],double cx,double cz){return atan2(-(k[0]-cx),k[2]-cz);}
static void midpoint(double *cx,double *cz) {
    *cx=(s32(TEKKEN3_ACTOR0+0xf68)+(double)s32(TEKKEN3_ACTOR1+0xf68))/2;
    *cz=(s32(TEKKEN3_ACTOR0+0xf70)+(double)s32(TEKKEN3_ACTOR1+0xf70))/2;
}
/* Where the game's fight camera goes back to after a throw: camera_keys 0 is not it while the throw's camera plays (it
 * stays where the throw found it, or follows; 4000 to 6300 from the fighters), and as the game leaves the throw's key
 * for its end blend (key 3) or for the fight camera it puts it across the fighters' line, at its distance and height
 * of the fight (5517 and -1112 in a stage), and goes on from there. That place, across the line one way (the other
 * is half a turn round, see near_side), at the distance and height the game fits to the fighters' gap, the pitch and
 * the yaw against the midpoint the fight camera last had; camera_keys 0 as it is when none was seen yet.
 * The fit is the game's camera routine's (0x80064E10), the view square to the fighters' line: both bodies and FIT_SIDE
 * beyond each within FIT_WIDTH columns, at the focal the wider fight framing option gives it (500 becomes 376 in 16:9,
 * it stays 500 in 4:3 or with the option off), FIT_NEAREST at least; the eye FIT_HEIGHT above the floor and 60 columns
 * more at that distance. Checked on 186 of the game's own keys: within 30, the height within 3. */
enum {FIT_NEAREST=5517,FIT_SIDE=150,FIT_WIDTH=280,FIT_HEIGHT=450,FIT_RISE=60};
static void fight_key(int32_t k[6]) {
    for(int i=0;i<6;i++)k[i]=s32(CAMERA_KEYS+i*4);
    if(!fight_known)return;
    double cx,cz;midpoint(&cx,&cz);
    double dx=s32(TEKKEN3_ACTOR1+0xf68)-(double)s32(TEKKEN3_ACTOR0+0xf68),dz=s32(TEKKEN3_ACTOR1+0xf70)-(double)s32(TEKKEN3_ACTOR0+0xf70);
    double th=atan2(-dx,dz)+M_PI/2;
    double r=tekken3_fight_camera_fit((uint32_t)fight_proj)*(hypot(dx,dz)+2*FIT_SIDE)/FIT_WIDTH;
    if(r<FIT_NEAREST)r=FIT_NEAREST;
    k[0]=(int32_t)lround(cx-r*sin(th));k[2]=(int32_t)lround(cz+r*cos(th));
    k[1]=(int32_t)lround(-FIT_HEIGHT-FIT_RISE*r/fight_proj);
    k[3]=fight_pitch;k[5]=fight_proj;k[4]=(int32_t)lround((th+M_PI+fight_look)*TURN)&0x3ffff;
}
/* The key, or the same half a turn round the fighters, whichever is nearer to the angle theta (round_angle's). */
static void near_side(int32_t k[6],double theta) {
    double cx,cz;midpoint(&cx,&cz);
    if(fabs(remainder(round_angle(k,cx,cz)-theta,2*M_PI))<=M_PI/2)return;
    k[0]=(int32_t)lround(2*cx-k[0]);k[2]=(int32_t)lround(2*cz-k[2]);k[4]=(k[4]+0x20000)&0x3ffff;
}
/* The key k with its angle round the fighters' midpoint (turn: SETTLE, its yaw turned with it, 0: kept), its
 * distance to it, its height and its projection moved from base's by the steps at most; 1 when that held it back. */
static int toward(int32_t k[6],const int32_t base[6],double turn) {
    double cx,cz;midpoint(&cx,&cz);
    double rb=hypot(base[0]-cx,base[2]-cz),rk=hypot(k[0]-cx,k[2]-cz),th=round_angle(k,cx,cz);
    /* within half a turn: the side the key is on is near_side's business, not a turn */
    double d=turn>0?remainder(th-round_angle(base,cx,cz),M_PI):0,over=fabs(d)>turn?d-(d<0?-turn:turn):0;
    if(over!=0){th-=over;k[4]=(int32_t)lround(k[4]-over*TURN)&0x3ffff;}
    double r=rk>rb+DISTANCE_STEP?rb+DISTANCE_STEP:rk<rb-DISTANCE_STEP?rb-DISTANCE_STEP:rk;
    int32_t y=k[1]>base[1]+HEIGHT_STEP?base[1]+HEIGHT_STEP:k[1]<base[1]-HEIGHT_STEP?base[1]-HEIGHT_STEP:k[1];
    int32_t p=k[5]>base[5]+PROJECTION_STEP?base[5]+PROJECTION_STEP:k[5]<base[5]-PROJECTION_STEP?base[5]-PROJECTION_STEP:k[5];
    int held=r!=rk || y!=k[1] || p!=k[5] || over!=0;
    k[0]=(int32_t)lround(cx-r*sin(th));k[2]=(int32_t)lround(cz+r*cos(th));k[1]=y;k[5]=p;
    return held;
}
/* The key shown one step at most from shown_key towards the game's k: SETTLE round the fighters, the rest (distance,
 * height, pitch, yaw against the angle round them, projection) by the same part. Over once within the step. */
static int settle_step(int32_t k[6]) {
    double cx,cz;midpoint(&cx,&cz);
    double ts=round_angle(shown_key,cx,cz),tk=round_angle(k,cx,cz),d=remainder(tk-ts,2*M_PI);
    if(fabs(d)<=SETTLE)return toward(k,shown_key,0);   /* the angle there: the distance and height by their steps */
    double f=SETTLE/fabs(d),th=ts+d*f;
    double rs=hypot(shown_key[0]-cx,shown_key[2]-cz),rk=hypot(k[0]-cx,k[2]-cz),r=rs+(rk-rs)*f;
    double ys=remainder(shown_key[4]/TURN-ts,2*M_PI),yk=remainder(k[4]/TURN-tk,2*M_PI);
    double yaw=th+ys+remainder(yk-ys,2*M_PI)*f;
    k[0]=(int32_t)lround(cx-r*sin(th));k[2]=(int32_t)lround(cz+r*cos(th));
    k[1]=shown_key[1]+(int32_t)lround((k[1]-shown_key[1])*f);
    k[3]=lerp_angle(shown_key[3],k[3],(int)lround(f*4096));
    k[4]=(int32_t)lround(yaw*TURN)&0x3ffff;
    k[5]=shown_key[5]+(int32_t)lround((k[5]-shown_key[5])*f);
    return 1;
}

/* ------------------------------------------------------------------------------------------------------------
 * DR's win pose cameras (tools/psp/dr_v2/win_cameras.py, <prefix>-win-camera.txt): in DR each win pose starts an
 * animated shot of its own, the camera of its ceremony, cut to at the pose's first frame and held to its end. The
 * game shows a win pose under the round's end camera (camera_end_scene_update: shot A or B, both through
 * camera_apply_scaled 0x8004610C, never camera_key_apply), which a DR pose now replaces: while a fighter on a DR
 * moveset plays a win pose whose record the file lists (tekken3_dr_win_posing), the scene camera given to
 * camera_apply_scaled is the pose's key of the frame, placed at the winner as the pose started (his place on the
 * floor, his facing: DR's shot is in the frame of the winner's spot, which the pose moves from), and the projection is the key's. The
 * game's shot is left as it was (its words put back once the copy is made): it goes on from its own place after the
 * pose. The K.O.'s slow motion and its replay stay the game's (DR's are no character's own). Wherever a DR win pose
 * plays, every mode: the camera goes with the pose.
 * "DRWIN 2", then per record "pose <record> <offset> <frames> <paired>" and a line per frame: eye (across, up,
 * forward), target, projection distance. Paired: 1 on the first record of a pose that takes the loser with it
 * (tekken3_dr_win_pair). */
enum { WIN_POSES_MAX=16 };
typedef struct { int record,offset,frames,paired; int16_t (*key)[7]; } WinPose;
typedef struct { unsigned generation; int attempted,count; WinPose poses[WIN_POSES_MAX]; } WinTable;
typedef struct { int on,first,last; int32_t origin[3]; double fx,fz; } WinPlay;   /* first record, last pose frame */
static WinTable win_tables[2];
static WinPlay win_plays[2];
static uint32_t win_saved[9],win_scene;static int win_written;   /* the scene camera's words under the key written */
static uint32_t win_h;static int win_h_set;           /* the projection before the first key: put back after */
/* A win pose's shots come as near the bodies as DR's (a fist, a knee in front of the lens), which a fight's camera
 * never does. Near the camera a polygon spans more than the PS1 GPU draws (1023 x 511 pixels: rejected whole), and
 * one with a corner behind the camera would cross the screen once drawn: while a DR win pose key is the camera,
 * the first are drawn (g_psx_gpu_allow_oversize) and the second left out (src/tekken3_cine_near.c), as in a
 * cinematic's close shots. Taken back when a scene camera is copied with no win pose key (win_off), or once the
 * bodies have been drawn for WIN_CLOSE_PARTS parts (~8 frames) with no key written (the game left the round's
 * end). */
extern int g_psx_gpu_allow_oversize;     /* psxrecomp/runtime/include/gpu_primitive_reject.h */
enum { WIN_CLOSE_PARTS=400 };
static int win_close,win_close_frame;static unsigned win_close_parts;
static void win_close_set(int on) {
    if(on){win_close=1;win_close_parts=0;g_psx_gpu_allow_oversize=1;return;}
    if(!win_close)return;
    win_close=0;
    if(!tekken3_cine_engine_active())g_psx_gpu_allow_oversize=0;   /* a cinematic's own, otherwise */
}
int tekken3_dr_win_close_shot(void) {
    if(win_close && ++win_close_parts>WIN_CLOSE_PARTS)win_close_set(0);
    return win_close?win_close_frame:-1;
}
/* The view's scale while the bodies are drawn under a win pose key (src/tekken3_cine_near.c): the GTE's divide
 * saturates once a vertex is nearer than H / 2 (a magnification of 2), and a DR close shot's H (307..818) puts
 * fists and shoulders nearer. Scaled by k, a vertex is projected to the same point but saturates only nearer than
 * H / 2k. k aims that limit at WIN_NEAR_UNITS, below the nearest bone less a limb's reach, and stays within what
 * the GTE holds: the rotation in 4.12, SZ under 65 535 and the view's X and Y under 32 767 for every bone of both
 * fighters, with a body's reach around them. The game's camera puts the picture's shape (its 480 lines) in the
 * rotation's Y row: 7121 there for 4096 in the two others, so k goes to 4 (28 484), no further. Past it the row
 * is clipped at 32 767 and the bodies come out flattened (k 7: Paul's head two thirds of its height on a long
 * neck in his Win B). */
enum { WIN_NEAR_UNITS=60, WIN_REACH=300, WIN_ROW_Y=7121, WIN_K_MAX=32767/WIN_ROW_Y };
static int win_k=1;static double win_zmin,win_zmax,win_rmax;   /* trace: what k came from */
static void win_scale_for(const double ex[3],const double tg[3],int h) {
    double d[3],len=0;
    for(int i=0;i<3;i++){d[i]=tg[i]-ex[i];len+=d[i]*d[i];}
    win_k=1;
    if(len<1 || h<=0)return;
    len=sqrt(len);
    for(int i=0;i<3;i++)d[i]/=len;
    double zmin=1e9,zmax=0,rmax=0;
    for(unsigned p=0;p<2;p++)
        for(unsigned b=0;b<22;b++) {
            uint32_t m=tekken3_actor(p)+TEKKEN3_ACTOR_BONES+b*TEKKEN3_BONE_SIZE;
            double v[3],z=0,r=0;
            for(int i=0;i<3;i++){v[i]=s32(m+0x14+4*i)-ex[i];z+=v[i]*d[i];}
            for(int i=0;i<3;i++){double o=v[i]-z*d[i];r+=o*o;}
            r=sqrt(r);
            if(z<zmin)zmin=z;
            if(z>zmax)zmax=z;
            if(r>rmax)rmax=r;
        }
    double near=zmin-WIN_REACH/2;
    if(near<WIN_NEAR_UNITS)near=WIN_NEAR_UNITS;
    int k=(int)ceil(h/(2*near));
    int cap=WIN_K_MAX;
    if(zmax+WIN_REACH>0 && 65000/(zmax+WIN_REACH)<cap)cap=(int)(65000/(zmax+WIN_REACH));
    double wide=(rmax+WIN_REACH)*WIN_ROW_Y/4096;
    if(32000/wide<cap)cap=(int)(32000/wide);
    if(k>cap)k=cap;
    win_k=k<1?1:k;
    win_zmin=zmin;win_zmax=zmax;win_rmax=rmax;
}
int tekken3_dr_win_close_scale(void) { return win_close?win_k:1; }
static void win_table_free(WinTable *t) {
    for(int i=0;i<t->count;i++)free(t->poses[i].key);
    memset(t,0,sizeof *t);
}
static const WinTable *win_table_for(unsigned p) {
    WinTable *t=&win_tables[p];
    unsigned generation=tekken3_guest_moves_generation(p);
    if(t->generation!=generation){win_table_free(t);t->generation=generation;}
    if(t->attempted)return t->count?t:NULL;
    t->attempted=1;
    const char *root=tekken3_ttt1_asset_root(),*prefix=tekken3_guest_moves_prefix_for(p);
    char path[4096];
    if(!root || !prefix || snprintf(path,sizeof path,"%s/%s-win-camera.txt",root,prefix)>=(int)sizeof path)return NULL;
    FILE *f=fopen(path,"r");
    if(!f)return NULL;
    int version=0;
    if(fscanf(f," DRWIN %d",&version)!=1 || version!=2){fclose(f);return NULL;}
    while(t->count<WIN_POSES_MAX) {
        WinPose *w=&t->poses[t->count];
        if(fscanf(f," pose %d %d %d %d",&w->record,&w->offset,&w->frames,&w->paired)!=4 || w->frames<1 ||
           w->frames>255 || w->offset<0)break;
        w->key=calloc((size_t)w->frames,sizeof *w->key);
        int ok=w->key!=NULL;
        for(int i=0;ok && i<w->frames;i++)
            for(int j=0;j<7;j++){int v;if(fscanf(f,"%d",&v)!=1){ok=0;break;}w->key[i][j]=(int16_t)v;}
        if(!ok){free(w->key);w->key=NULL;break;}
        t->count++;
    }
    fclose(f);
    LOG_INFO("P%u %s, %d win pose records",p+1,prefix,t->count);
    return t->count?t:NULL;
}
/* The projection back as it was before the first key of a win pose (the game's next camera_key_apply sets its own
 * anyway). */
static void win_off(CPUState *cpu) {
    if(win_h_set){gte_write_ctrl(cpu,26,win_h);win_h_set=0;}
    win_close_set(0);
}
int tekken3_dr_win_scene_begin(CPUState *cpu,uint32_t scene) {
    if(win_written)tekken3_dr_win_scene_end(win_scene);   /* the last copy never seen back: its words put back now */
    /* REPLAY_ACTIVE stays set through the whole round's end, the win pose included: not a test here (a replay
     * plays the fight's records, never a win pose) */
    if(tekken3_screen()!=TEKKEN3_SCREEN_FIGHT || tekken3_cine_pending()) {
        memset(win_plays,0,sizeof win_plays);win_off(cpu);return 0;
    }
    for(unsigned p=0;p<2;p++) {
        WinPlay *s=&win_plays[p];
        const WinTable *t=tekken3_dr_win_posing(p)?win_table_for(p):NULL;
        const WinPose *w=NULL;
        uint32_t me=tekken3_actor(p);
        if(t) {
            int record=tekken3_ttt1_record_index(p,psx_mod_read_word(me+TEKKEN3_ACTOR_MOVE));
            for(int i=0;i<t->count && !w;i++)if(t->poses[i].record==record)w=&t->poses[i];
        }
        if(!w){s->on=0;continue;}
        int frame=(int16_t)psx_mod_read_half(me+TEKKEN3_ACTOR_FRAME);
        if(frame<0)frame=0;
        if(frame>=w->frames)frame=w->frames-1;
        /* a new pose: another pose's first record, or its frame back before the last one seen. This function is
         * not called through a fight, so the last pose's play is still on when the next match's win pose starts
         * (2026-12-19: every win pose after a match's first was placed where that first winner stood) */
        if(s->on && ((w->offset==0 && w->record!=s->first) || w->offset+frame<s->last))s->on=0;
        if(!s->on) {                    /* the pose starts: DR's shot is in the winner's frame of that moment */
            s->on=1;s->first=w->record;
            /* the fighter's place (+0 .. +8), which a win pose leaves where it is, as DR's winner stands on its spot
             * (the body, +0xF68, can be 600 away as a pose starts, and walks with it) */
            s->origin[0]=s32(me);s->origin[1]=s32(me+4);s->origin[2]=s32(me+8);
            facing(me,&s->fx,&s->fz);
            LOG_INFO("P%u win pose record %d at (%d, %d), DR's camera",p+1,w->record,s->origin[0],s->origin[2]);
        }
        s->last=w->offset+frame;
        const int16_t *v=w->key[frame];
        double sx=s->fz,sz=-s->fx,ex[3],tg[3];
        for(int i=0;i<2;i++) {
            double *o=i?tg:ex,a=v[3*i],f=v[3*i+2];
            o[0]=s->origin[0]+a*sx+f*s->fx;
            o[1]=s->origin[1]-v[3*i+1];
            o[2]=s->origin[2]+a*sz+f*s->fz;
        }
        double dx=tg[0]-ex[0],dy=tg[1]-ex[1],dz=tg[2]-ex[2];
        for(int i=0;i<9;i++)win_saved[i]=psx_mod_read_word(scene+i*4);
        win_scene=scene;
        psx_mod_write_word(scene,(uint32_t)(int32_t)lround(atan2(dy,sqrt(dx*dx+dz*dz))*TURN));
        psx_mod_write_word(scene+4,(uint32_t)(int32_t)lround(atan2(-dx,dz)*TURN));
        psx_mod_write_word(scene+8,0);
        for(int i=0;i<3;i++)psx_mod_write_word(scene+20+i*4,(uint32_t)(int32_t)lround(ex[i]));
        if(!win_h_set){win_h=cpu->gte_ctrl[26]&0xffff;win_h_set=1;}
        gte_write_ctrl(cpu,26,(uint32_t)(uint16_t)v[6]);
        win_written=1;
        win_close_set(1);win_close_frame=w->offset+frame;
        win_scale_for(ex,tg,(uint16_t)v[6]);
        if(trace>0)LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "P%u win record %d frame %d eye %.0f %.0f %.0f target %.0f %.0f %.0f proj %d"
                           " view x%d (bones %.0f..%.0f deep, %.0f off the axis)",
                           p+1,w->record,frame,ex[0],ex[1],ex[2],tg[0],tg[1],tg[2],v[6],win_k,win_zmin,win_zmax,win_rmax);
        return 1;
    }
    win_off(cpu);
    return 0;
}
/* DR's paired win pose: Devil Jin's Dj_Win_D_n lifts the loser, who plays Dj_Win_D_y, the move the pose's row names
 * in its first cell, then lies on its back. DR's ceremony puts the two on the same spot, facing the same way, and
 * plays both moves from the same frame. The game starts a win pose alone: on the pose's first frames the loser is
 * given the row's move as a held victim is by fighter_partner_move_start (0x8002D75C): the move to start (+0x1A0,
 * the record +0x1A4), frame counters 1, transition 0x22 (transition_resolve keeps it), the thrower's flag +0x19C.
 * Written here, not called: a game function called inside a hook may give the hand back to the scheduler half way
 * (the mod only ever tail-calls them). The game's own fighter_move_advance takes the move on the next frame, from
 * its first frame; then, once, the loser is put on the winner's frame (2 behind: started frames into the pose,
 * taken a frame later). Transition 0x22 turns the victim half round and anchors it where its body is (+0xF68), so
 * the body is first put on the winner's place and its facing half a turn from the winner's. The round's end leaves
 * the winner alone in play (fighter_in_play_only_set: the loser's +0xC3 cleared, neither moved nor drawn): the
 * loser is put back in play. Called on each frame of the round's end pose (tekken3_ttt1_sfx.c); out of it, never:
 * tekken3_dr_win_pair_reset forgets the pose there, or a fighter winning twice in a row with this pose would lift
 * the loser the first time only. */
enum { ACTOR_IN_PLAY=0xc3, ACTOR_ROT2=0x2c, ACTOR_BODY=0xf68, ACTOR_MOVE_FRAME=0x198, ACTOR_TRANSITION=0x19a,
       ACTOR_FLAG_HI=0x19c, ACTOR_FLAG_LO=0x19e, ACTOR_NEXT=0x1a0, ACTOR_QUEUED=0x1a4, ROWS_HI=0x8002d7ac,
       ROWS_LO=0x8002d7b4, PAIR_TRANSITION=0x22, PAIR_START_BY=3 };
static int pair_started[2];static uint32_t pair_victim[2];   /* 1: started, 2: on the winner's frame */
void tekken3_dr_win_pair_reset(void) { pair_started[0]=pair_started[1]=0; }
void tekken3_dr_win_pair(CPUState *cpu) {
    (void)cpu;
    for(unsigned p=0;p<2;p++) {
        const WinTable *t=tekken3_dr_win_posing(p)?win_table_for(p):NULL;
        const WinPose *w=NULL;
        uint32_t me=tekken3_actor(p),loser=tekken3_actor(p^1),move=psx_mod_read_word(me+TEKKEN3_ACTOR_MOVE);
        if(t) {
            int record=tekken3_ttt1_record_index(p,move);
            for(int i=0;i<t->count && !w;i++)if(t->poses[i].record==record)w=&t->poses[i];
        }
        if(!w){pair_started[p]=0;continue;}
        int frame=(int16_t)psx_mod_read_half(me+TEKKEN3_ACTOR_FRAME);
        if(pair_started[p]==1 && psx_mod_read_word(loser+TEKKEN3_ACTOR_MOVE)==pair_victim[p]) {
            pair_started[p]=2;
            int behind=frame-(int16_t)psx_mod_read_half(loser+TEKKEN3_ACTOR_FRAME);
            if(behind>0 && behind<=PAIR_START_BY+1) {
                psx_mod_write_half(loser+TEKKEN3_ACTOR_FRAME,(uint16_t)frame);
                psx_mod_write_half(loser+ACTOR_MOVE_FRAME,(uint16_t)frame);
            }
            LOG_INFO("P%u win record %d frame %d: P%u on it, %d frames behind",p+1,w->record,frame,(p^1)+1,behind);
        }
        if(!w->paired || pair_started[p] || frame>PAIR_START_BY)continue;
        pair_started[p]=1;
        /* The row as the game reads it (its base patched to the merged tables): +0x32 of the record, kind 0. */
        unsigned ref=psx_mod_read_half(move+0x32);
        uint32_t rows=((psx_mod_read_word(ROWS_HI)&0xffff)<<16)+(uint32_t)(int32_t)(int16_t)psx_mod_read_word(ROWS_LO);
        unsigned id=ref>>12?0:psx_mod_read_half(rows+ref*42);
        uint32_t victim=tekken3_ttt1_pack_move_record(id);
        if(!victim){LOG_INFO("P%u win record %d: no victim move (row %u, %04x)",p+1,w->record,ref,id);continue;}
        psx_mod_write_word(loser+ACTOR_BODY,psx_mod_read_word(me));
        psx_mod_write_word(loser+ACTOR_BODY+8,psx_mod_read_word(me+8));
        psx_mod_write_half(loser+ACTOR_ROT2,(uint16_t)(psx_mod_read_half(me+ACTOR_ROT2)+0x8000));
        psx_mod_write_byte(loser+ACTOR_IN_PLAY,1);
        psx_mod_write_half(loser+ACTOR_NEXT,(uint16_t)id);
        psx_mod_write_word(loser+ACTOR_QUEUED,victim);pair_victim[p]=victim;
        psx_mod_write_half(loser+TEKKEN3_ACTOR_FRAME,1);
        psx_mod_write_half(loser+ACTOR_MOVE_FRAME,1);
        psx_mod_write_half(loser+ACTOR_TRANSITION,PAIR_TRANSITION);
        psx_mod_write_half(loser+ACTOR_FLAG_HI,psx_mod_read_half(me+ACTOR_FLAG_HI));
        psx_mod_write_half(me+ACTOR_FLAG_HI,0);
        psx_mod_write_half(loser+ACTOR_FLAG_LO,0);
        LOG_INFO("P%u win record %d frame %d: P%u taken with it (record %d)",p+1,w->record,frame,(p^1)+1,
                 tekken3_ttt1_record_index(p,victim));
    }
}
void tekken3_dr_win_scene_end(uint32_t scene) {
    if(!win_written || scene!=win_scene)return;
    for(int i=0;i<9;i++)psx_mod_write_word(scene+i*4,win_saved[i]);
    win_written=0;
}

extern void __real_func_80064080(CPUState *cpu);
extern void __real_func_80064170(CPUState *cpu);
static int32_t was[6];static unsigned was_n=~0u;   /* trace: the key last applied */
/* The last clamp of the key has run: the range put back; the trace gives the projection the GTE holds from here. */
static void clamped(const CPUState *cpu) {
    if(range_open){range_close();range_closed++;}
    if(trace>0)LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "projection set, frame %u key %u gte %u%s",last_frame,key_now,
                         (unsigned)(cpu->gte_ctrl[26]&0xffff),blending?" blend":"");
}
void __wrap_func_80064170(CPUState *cpu) {
    if(cpu->pc==BLEND_CLAMP_RETURN && blending){clamped(cpu);blending=0;}
    __real_func_80064170(cpu);
}
void __wrap_func_80064080(CPUState *cpu) {
    if(cpu->pc!=0 && cpu->pc!=0x80064080) {
        if(cpu->pc==CLAMP_RETURN && !blending)clamped(cpu);   /* the deferred clamp has run */
        __real_func_80064080(cpu);return;
    }
    blending=cpu->gpr[31]==BLEND_APPLIED;
    if(range_open) {                    /* never seen: the clamp did not come back here */
        range_close();
        LOG_WARNING("projection range still open at the next key, put back");
    }
    win_h_set=0;                        /* the projection is the key's from here (a win pose's was the scene's) */
    uint32_t frame=psx_mod_read_word(TEKKEN3_DRAW_BUFFER);
    if(frame!=last_frame){last_frame=frame;frames++;step();}
    unsigned n=cpu->gpr[4];
    int32_t key[6],raw[6]={0},slot0[6],proj=0;
    for(int i=0;i<6;i++)slot0[i]=s32(CAMERA_KEYS+i*4);
    int applied=0;                      /* a DRCAM 3 track's key: its projection is applied */
    uint32_t at=CAMERA_KEYS+n*24;
    if(n<5) {
        for(int i=0;i<6;i++)raw[i]=key[i]=s32(at+i*4);
        if(trace>0 && psx_mod_read_word(ROUND_KO_SEEN))
            LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "KO frame %u key %u %s replay %d track %d t %d",frame,n,
                    was_n==n && !memcmp(was,key,sizeof was)?"same":"new",psx_mod_read_byte(REPLAY_ACTIVE),
                    plays[0].track?plays[0].track->record:-1,plays[0].t);
        key_before=key_now;key_now=n;
        for(unsigned p=0;p<2 && !proj;p++)                    /* one camera: player 1's first */
            if((proj=apply(p,key))!=0)applied=tables[p].version>=3;
        /* a track's key, either player's (one that ends this frame set them in step, above): what follows it is its own */
        if(proj) {
            if((hand>0 || settle) && trace>0)LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "a track takes over, hand over %d settle %d dropped",hand,settle);
            hand=0;settle=0;
        }
    }
    if(n<5 && !proj && (hand>0 || settle)) {
        /* the hand over and the settle stop on a K.O., a replay, a cine or another screen (a track's key: above) */
        if(psx_mod_read_word(ROUND_KO_SEEN) || psx_mod_read_byte(REPLAY_ACTIVE) || tekken3_cine_pending() ||
           tekken3_screen()!=TEKKEN3_SCREEN_FIGHT){
            if(hand>0 && trace>0)LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "hand over stopped, %d frames left",hand);
            hand=0;settle=0;
        }
        else if(hand>0) {
            if(frame!=hold_frame){hold_frame=frame;hand--;}
            if(n!=0){fight_key(key);near_side(key,hand_theta);}
            else memcpy(key,shown_key,sizeof key);   /* the key of its own the game gives then: the one shown before */
            double cx,cz;midpoint(&cx,&cz);hand_theta=round_angle(key,cx,cz);
            if(n==0){hand=0;settle=1;if(trace>0)LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "fight camera back, its key written");}
            else if(!hand){settle=1;if(trace>0)LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "hand over not met, settling");}
            int32_t lo=psx_mod_read_half(CAMERA_WORK+0x66),hi=psx_mod_read_half(CAMERA_WORK+0x68);
            key[5]=key[5]<lo?lo:key[5]>hi?hi:key[5];
            proj=key[5];applied=1;
        }
        else if(settle_step(key)){proj=key[5];applied=1;}
        else settle=0;
    }
    if(n<5 && proj)memcpy(shown_key,key,sizeof shown_key);
    if(n==0 && !proj) {
        double cx,cz;midpoint(&cx,&cz);
        fight_pitch=key[3];fight_proj=key[5];fight_known=fight_proj>0;
        fight_look=remainder(key[4]/TURN-round_angle(key,cx,cz)-M_PI,2*M_PI);
    }
    if(n<5){memcpy(was,key,sizeof was);was_n=n;}
    if(!proj && trace>0 && post_trace>0 && n<5){post_trace--;LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "after, frame %u key %u eye %d %d %d yaw %d head %d %d",frame,n,key[0],key[1],key[2],key[4],(int16_t)psx_mod_read_half(TEKKEN3_ACTOR0+0x1278),(int16_t)psx_mod_read_half(TEKKEN3_ACTOR1+0x1278));}
    if(!proj && hold>0 && n<5) {
        if(frame!=hold_frame){hold_frame=frame;hold--;}
        int w=hold>=release?4096:hold*4096/release;  /* the track's key's weight */
        if(smooth)w=(int)((int64_t)w*w*(3*4096-2*w)/(4096*4096));
        for(int i=0;i<3;i++)key[i]+=(int32_t)((int64_t)(last_key[i]-key[i])*w/4096);
        key[3]=lerp_angle(key[3],last_key[3],w);key[4]=lerp_angle(key[4],last_key[4],w);
        if(held3) {                     /* the game's projection is its key's through the range (500 in a fight) */
            int32_t lo=psx_mod_read_half(CAMERA_WORK+0x66),hi=psx_mod_read_half(CAMERA_WORK+0x68);
            key[5]=key[5]<lo?lo:key[5]>hi?hi:key[5];
        }
        key[5]+=(last_key[5]-key[5])*w/4096;
        proj=key[5];applied=held3;
    }
    if(n<5) {                           /* the key shown, for a track that starts from it (DRCAM 6) */
        seen=tekken3_screen()==TEKKEN3_SCREEN_FIGHT && !psx_mod_read_byte(REPLAY_ACTIVE) && !tekken3_cine_pending();
        seen_frame=frames;memcpy(seen_key,key,sizeof seen_key);
        if(!applied) {
            int32_t lo=psx_mod_read_half(CAMERA_WORK+0x66),hi=psx_mod_read_half(CAMERA_WORK+0x68);
            seen_key[5]=key[5]<lo?lo:key[5]>hi?hi:key[5];
        }
    }
    if(trace>0 && n<5) {                /* every frame, the world's: the key shown, the game's own, the fighters */
        const Play *s=plays[0].track?&plays[0]:&plays[1];
        LOG_TRACE(TEKKEN3_TRACE_DR_CAMERA, "view %u key %u record %d t %d weight %d eye %d %d %d pitch %d yaw %d game %d %d yaw %d "
                       "p1 %d %d p2 %d %d slot0 %d %d %d pitch %d yaw %d proj %d shown proj %d",frame,n,s->track?s->track->record:-1,s->track?s->t:-1,proj?traced_weight:0,
                key[0],key[1],key[2],key[3],key[4],raw[0],raw[2],raw[4],s32(TEKKEN3_ACTOR0+0xf68),
                s32(TEKKEN3_ACTOR0+0xf70),s32(TEKKEN3_ACTOR1+0xf68),s32(TEKKEN3_ACTOR1+0xf70),slot0[0],slot0[1],slot0[2],slot0[3],slot0[4],slot0[5],seen_key[5]);
    }
    if(!proj){__real_func_80064080(cpu);return;}
    for(int i=0;i<6;i++)psx_mod_write_word(at+i*4,(uint32_t)key[i]);
    if(hold<=0 || hold>length-1)memcpy(last_key,key,sizeof last_key);
    uint32_t lo=psx_mod_read_half(CAMERA_WORK+0x66),hi=psx_mod_read_half(CAMERA_WORK+0x68);
    psx_mod_write_half(CAMERA_WORK+0x66,(uint16_t)proj);psx_mod_write_half(CAMERA_WORK+0x68,(uint16_t)proj);
    __real_func_80064080(cpu);
    if(applied && cpu->pc==CLAMP_CALL) {  /* put back once the last clamp has run (clamped) */
        range_open=1;range_lo=(uint16_t)lo;range_hi=(uint16_t)hi;range_opened++;
        return;
    }
    psx_mod_write_half(CAMERA_WORK+0x66,(uint16_t)lo);psx_mod_write_half(CAMERA_WORK+0x68,(uint16_t)hi);
}
/* The tracks are read again after a load: a shot in progress goes on with its own, found by its number. A close
 * shot's oversize polygons are the renderer's to know. */
static void after_state_load(Tekken3StateLoad load) {
    for(unsigned p=0;p<2;p++) {
        int no=plays[p].track?plays[p].track_no:-1;
        const Table *t;
        tables[p].generation=win_tables[p].generation=TEKKEN3_STATE_STALE;
        plays[p].track=NULL;
        if(load==TEKKEN3_STATE_NO_VARIABLES || no<0)continue;
        if((t=table_for(p))!=NULL && no<t->count)plays[p].track=&t->tracks[no];
    }
    if(!tekken3_cine_engine_active())g_psx_gpu_allow_oversize=win_close;
}
/* What this module keeps in save states (tekken3_state.h): the shots in progress, the key shown and the fight
 * camera's, the win pose's shot, the game's words under a key. */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(dr_camera,plays); TEKKEN3_KEEP(dr_camera,last_frame); TEKKEN3_KEEP(dr_camera,hold);
    TEKKEN3_KEEP(dr_camera,hold_frame); TEKKEN3_KEEP(dr_camera,last_key); TEKKEN3_KEEP(dr_camera,was);
    TEKKEN3_KEEP(dr_camera,was_n); TEKKEN3_KEEP(dr_camera,seen_key); TEKKEN3_KEEP(dr_camera,frames);
    TEKKEN3_KEEP(dr_camera,seen_frame); TEKKEN3_KEEP(dr_camera,seen); TEKKEN3_KEEP(dr_camera,release);
    TEKKEN3_KEEP(dr_camera,length); TEKKEN3_KEEP(dr_camera,smooth); TEKKEN3_KEEP(dr_camera,held3);
    TEKKEN3_KEEP(dr_camera,key_now); TEKKEN3_KEEP(dr_camera,key_before); TEKKEN3_KEEP(dr_camera,fight_look);
    TEKKEN3_KEEP(dr_camera,fight_pitch); TEKKEN3_KEEP(dr_camera,fight_proj);
    TEKKEN3_KEEP(dr_camera,fight_known); TEKKEN3_KEEP(dr_camera,hand); TEKKEN3_KEEP(dr_camera,settle);
    TEKKEN3_KEEP(dr_camera,shown_key); TEKKEN3_KEEP(dr_camera,hand_theta); TEKKEN3_KEEP(dr_camera,blending);
    TEKKEN3_KEEP(dr_camera,range_open); TEKKEN3_KEEP(dr_camera,range_lo); TEKKEN3_KEEP(dr_camera,range_hi);
    TEKKEN3_KEEP(dr_camera,win_plays); TEKKEN3_KEEP(dr_camera,win_saved); TEKKEN3_KEEP(dr_camera,win_scene);
    TEKKEN3_KEEP(dr_camera,win_written); TEKKEN3_KEEP(dr_camera,win_h); TEKKEN3_KEEP(dr_camera,win_h_set);
    TEKKEN3_KEEP(dr_camera,win_close); TEKKEN3_KEEP(dr_camera,win_close_frame);
    TEKKEN3_KEEP(dr_camera,win_close_parts); TEKKEN3_KEEP(dr_camera,win_k);
    TEKKEN3_KEEP(dr_camera,pair_started); TEKKEN3_KEEP(dr_camera,pair_victim);
    tekken3_state_after(after_state_load);
}
