/* What the grafted models draw and swing beyond the PS1 skeleton: the beam's origin,
 * body 15's weapons, Tetsujin's tail, Unknown's blade hilt, and the accessory springs
 * (TTT1's solver, the pieces on their own bones of B199). */
#include "tekken3_game.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_ttt1_mod_internal.h"
#include "tekken3_cine.h"
#include "tekken3_ttt1_assets.h"
#include "tekken3_arcade_stages.h"
#include "tekken3_state.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "TTT1 models"
#include "tekken3_log.h"
#include "mod_plugins.h"

/* The costume's beam origin (read_beam) in the world for the fighter drawn with the
 * costume (the head's bone: its matrix at actor + 0x8F4 + 2 * 68, its position 0x14
 * further); 0 without one. */
int tekken3_ttt1_beam_start(unsigned player,uint32_t actor,int32_t out[3]) {
    if(player>1 || !tekken3_ttt1_control || !tekken3_ttt1_models[player].has_beam || !guest_player(player))return 0;
    const GuestModel *m=&tekken3_ttt1_models[player];
    uint32_t head=actor+0x8f4+2*68;
    for(unsigned i=0;i<3;i++) {
        int32_t r0=(int16_t)psx_mod_read_half(head+i*6),r1=(int16_t)psx_mod_read_half(head+i*6+2),
                r2=(int16_t)psx_mod_read_half(head+i*6+4);
        out[i]=(int32_t)psx_mod_read_word(head+0x14+i*4)+((r0*m->beam[0]+r1*m->beam[1]+r2*m->beam[2])>>12);
    }
    return 1;
}
/* The weapon of body 15 for the moves it fights with, as TTT1's fighter_draw has the
 * routine at 0x80103940 draw its quad strip at every frame: Mokujin drawn by his TTT1 model on
 * Yoshimitsu's moves (actor +0x16 = the block's key; T3 would show part 18 of its PS1 model, empty
 * on the TTT1 one), Tetsujin / Kinjin on the drawn donor's TTT1 moveset (4 Yoshimitsu: the sword,
 * 26 Kunimitsu: the dagger; the guest's own key is 23). Bone, point count, points and corners,
 * the GPU words of each quad's corners; returns the quad count, else 0. */
int tekken3_ttt1_stick(unsigned player,unsigned *bone,unsigned *count,const int16_t (**points)[3],
                       const unsigned char (**corners)[4],uint32_t words[][4]) {
    if(player>1)return 0;
    GuestModel *m=&tekken3_ttt1_models[player];
    if(!m->sticks)return 0;
    uint32_t actor=tekken3_actor(player);
    unsigned key;
    if(tekken3_ttt1_roster_enabled() && tekken3_guest_character(psx_mod_read_half(actor+0x18))>=0)
        key=tekken3_guest_moveset(player);
    else if(psx_mod_read_half(actor+0x18)==15 && tekken3_f32_native_drawn(player))
        key=psx_mod_read_half(actor+0x16);
    else return 0;
    for(unsigned s=0;s<m->sticks;s++) {
        const struct Stick *w=&m->stick[s];
        if(w->key!=key)continue;
        /* Trace topic stick (tools/test_b177_tetsujin_weapons.py): a line when the drawn weapon changes. */
        static int log=-1; static unsigned said[2];
        if(log<0)log=tekken3_trace_on(TEKKEN3_TRACE_STICK);
        if(log && said[player]!=key+1) {
            said[player]=key+1;
            LOG_TRACE(TEKKEN3_TRACE_STICK, "P%u body 15 weapon: moves key %u, %u quads",player+1,key,w->quads);
        }
        *bone=w->bone;*count=w->points;*points=(const int16_t (*)[3])w->point;
        *corners=(const unsigned char (*)[4])w->corner;
        for(unsigned q=0;q<w->quads;q++) {
            for(unsigned k=0;k<4;k++)words[q][k]=w->uv[q][k];
            tekken3_ttt1_material_words(player,w->material,words[q],4);
        }
        return (int)w->quads;
    }
    return 0;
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
    struct Tail *t=&tekken3_ttt1_models[player].tail;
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
    /* Trace topic tail: the root, the tip, the lowest bone and the root bone's axes every N drawn frames,
     * N from TEKKEN3_TAIL_LOG (30 without it, or with 0). */
    static int log=-1; static unsigned said[2],shown[2];
    if(log<0){const char *e=getenv("TEKKEN3_TAIL_LOG");log=!tekken3_trace_on(TEKKEN3_TRACE_TAIL)?0:e && atoi(e)>0?atoi(e):30;}
    if(log && !shown[player]){shown[player]=1;LOG_TRACE(TEKKEN3_TRACE_TAIL, "P%u body 15 tail: moves key %u, %u segments",player+1,t->key,n);}
    if(log && ++said[player]%(unsigned)log==1%(unsigned)log) {
        int32_t low=INT32_MIN;
        for(unsigned b=0;b<18;b++){int32_t y=(int32_t)psx_mod_read_word(actor+0x8f4+b*68+0x18);if(y>low)low=y;}
        LOG_TRACE(TEKKEN3_TRACE_TAIL, "tail P%u: root %.0f %.0f %.0f tip %.0f %.0f %.0f lowest bone y %d axes x %.2f %.2f %.2f "
                  "y %.2f %.2f %.2f z %.2f %.2f %.2f",player+1,root[0],root[1],root[2],j[n][0],j[n][1],j[n][2],low,
                  r[0],r[3],r[6],r[1],r[4],r[7],r[2],r[5],r[8]);
    }
    return (int)n;
}
/* Segment s of player's tail as tekken3_ttt1_tail left it: its rotation (rows), joint, points,
 * corners and the GPU words of each quad's corners; returns the quad count. */
int tekken3_ttt1_tail_segment(unsigned player,unsigned s,double r[9],int32_t at[3],unsigned *count,
                              const int16_t (**points)[3],const unsigned char (**corners)[4],uint32_t words[][4],
                              const int16_t (**normals)[3]) {
    if(player>1)return 0;
    struct Tail *t=&tekken3_ttt1_models[player].tail;
    if(s>=t->segments || !t->live)return 0;
    const struct TailSegment *g=&t->seg[s];
    for(unsigned i=0;i<9;i++)r[i]=t->frame[s][i];
    for(unsigned i=0;i<3;i++)at[i]=(int32_t)lround(t->joint[s][i]);
    *count=g->points;*points=(const int16_t (*)[3])g->point;*corners=(const unsigned char (*)[4])g->corner;
    *normals=(const int16_t (*)[3])g->normal;
    for(unsigned q=0;q<g->quads;q++) {
        for(unsigned k=0;k<4;k++)words[q][k]=g->uv[q][k];
        tekken3_ttt1_material_words(player,t->material,words[q],4);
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
    GuestModel *m=&tekken3_ttt1_models[player];
    for(unsigned s=0;s<m->hilt_styles;s++) {
        if(m->hilt[s].moveset!=moveset)continue;
        *bone=m->hilt[s].bone;*points=(const int16_t (*)[3])m->hilt[s].point;
        *corners=(const unsigned char (*)[4])m->hilt_corner;
        for(unsigned q=0;q<HILT_QUADS;q++) {
            for(unsigned k=0;k<4;k++)words[q][k]=m->hilt_uv[q][k];
            tekken3_ttt1_material_words(player,m->hilt_material,words[q],4);
        }
        return HILT_QUADS;
    }
    return 0;
}
/* The costume (1, 2) whose hilt player's model loaded, 0 without one (anyone
 * but Unknown): Unknown's PS2 weapons of that costume (src/tekken3_ttt1_ps2_weapons.c). */
unsigned tekken3_ttt1_hilt_costume(unsigned player) {
    return player<2 && tekken3_ttt1_models[player].hilt_styles ? tekken3_ttt1_models[player].hilt_costume : 0;
}
/* The hand that holds the blade (0 the first, rows 13 / 14, bone 6; 1 the second,
 * rows 17 / 18, bone 10), which TTT1 closes on the hilt (0x80103064 asks the fist
 * of the hand that 0x801042B0 draws in), else -1. */
int tekken3_ttt1_hilt_hand(unsigned player) {
    if(player>1 || !tekken3_guest_switches_on_button(player))return -1;
    GuestModel *m=&tekken3_ttt1_models[player];
    for(unsigned s=0;s<m->hilt_styles;s++)
        if(m->hilt[s].moveset==tekken3_guest_moveset(player))return m->hilt[s].bone==10?1:0;
    return -1;
}
static int32_t mul12(int32_t a,int32_t b) { return (a*b)>>12; }
void tekken3_ttt1_accessory_rotation(uint32_t destination,uint32_t row) {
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
    TEKKEN3_KEEP_BLOCK_HERE("accessories.swing_block.blocks",blocks);
    GuestModel *m=&tekken3_ttt1_models[player];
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
static int32_t accessory_tip[2][6][3];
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
    const signed char *w=tekken3_ttt1_models[player].bound[i];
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
/* B199: pieces the arcade swings beyond the four accessory parts PS1 draws (18..21). The converter
 * puts them on rows 25 / 26, second meshes drawn right after a host part (rebuild_packets), but on
 * their own bone, 22 / 23, which T3 neither solves nor composes (its loops stop at 22: 0x8003B4B8,
 * 0x80037A5C); baked into the host's bone instead, they turned with it, around its joint (Heihachi's
 * left back coat panel with the right one, into his thigh; Xiaoyu's school skirt). Once a frame,
 * after the engine's accessory solver ran (extra_tick), the first of them drawn solves both with the
 * arcade's spring, then composes each as the bone loop does: 0x8003B5C0, world = parent x local,
 * written to its record; 0x8003B71C, view = camera (0x800ADE20) x world, record +32. Before each is
 * drawn the GTE gets what the draw loop loads for a part (0x800379A0..0x800379E0): light matrix
 * 0x8009E5A0 x world, rotation and translation of the view. TEKKEN3_B199=0: their spring is off, they
 * keep their rest pose under their parent. */
unsigned char tekken3_ttt1_extra_tick[2];
static int own_bones_off(void) {
    static int off=-1;
    if(off<0){const char *e=getenv("TEKKEN3_B199");off=e && !strcmp(e,"0");}
    return off;
}
static int32_t ir16(int64_t v) { return v<-0x8000?-0x8000:v>0x7fff?0x7fff:(int32_t)v; }
static void compose(uint32_t a,uint32_t b,uint32_t out,int view) {
    int32_t A[9],B[9],M[9];int64_t t[3];
    read_matrix(a,A);read_matrix(b,B);
    for(unsigned i=0;i<3;i++)for(unsigned j=0;j<3;j++)
        M[i*3+j]=ir16(((int64_t)A[i*3]*B[j]+(int64_t)A[i*3+1]*B[3+j]+(int64_t)A[i*3+2]*B[6+j])>>12);
    for(unsigned i=0;i<3;i++) {
        int64_t lo[3],hi[3],sum=0,high=0;
        for(unsigned k=0;k<3;k++) {
            int32_t x=(int32_t)psx_mod_read_word(b+0x14+k*4);
            if(!view){lo[k]=(int16_t)x;hi[k]=0;}           /* 0x8003B5C0: the local offset as 16 bits */
            else {uint32_t u=x<0?0u-(uint32_t)x:(uint32_t)x;lo[k]=u&0x7fff;hi[k]=u>>15;if(x<0){lo[k]=-lo[k];hi[k]=-hi[k];}}
        }
        for(unsigned k=0;k<3;k++){sum+=(int64_t)A[i*3+k]*lo[k];high+=(int64_t)A[i*3+k]*hi[k];}
        t[i]=(int32_t)((uint32_t)(sum>>12)+(uint32_t)high*8u+psx_mod_read_word(a+0x14+i*4));
    }
    for(unsigned k=0;k<8;k++)psx_mod_write_half(out+k*2,(uint16_t)M[k]);
    psx_mod_write_word(out+16,(uint32_t)M[8]);
    for(unsigned k=0;k<3;k++)psx_mod_write_word(out+0x14+k*4,(uint32_t)t[k]);
}
static void extra_bones(unsigned p,uint32_t actor,uint32_t skeleton) {
    for(unsigned bone=22;bone<=23;bone++) {
        const unsigned i=bone-18;
        if(!tekken3_ttt1_models[p].swings[i])continue;
        const uint32_t record=actor+0x8f4+bone*68,row=skeleton+24+(bone+3)*56;
        for(unsigned k=0;k<3;k++)
            psx_mod_write_half(actor+0x129e + i*8+k*2,(uint16_t)psx_mod_read_word(row+28+k*4));
        if(!own_bones_off())solve_accessory(actor,p,bone,tekken3_ttt1_models[p].accessory[i]);
        compose(psx_mod_read_word(record+0x40),actor+0xf74+bone*32,record,0);
        compose(0x800ade20,record,record+32,1);
    }
}
void tekken3_ttt1_own_bone_mesh(CPUState *cpu) {
    const uint32_t bundle=cpu->gpr[4],s1=cpu->gpr[17];             /* actor + 40 * part (0x80037A30) */
    for(unsigned p=0;p<2;p++) {
        const uint32_t actor=tekken3_actor(p),skeleton=tekken3_ttt1_guest_skeleton(p);
        if(s1<actor || s1>=actor+24*40 || !skeleton)continue;
        for(unsigned bone=22;bone<=23;bone++) {
            if(bundle!=skeleton+16+(bone+3)*56 || !tekken3_ttt1_models[p].swings[bone-18])continue;
            if(tekken3_ttt1_extra_tick[p]){tekken3_ttt1_extra_tick[p]=0;extra_bones(p,actor,skeleton);}
            const uint32_t record=actor+0x8f4+bone*68;
            int32_t L[9],W[9],M[9];read_matrix(TEKKEN3_LIGHT_MATRIX,L);read_matrix(record,W);
            for(unsigned r=0;r<3;r++)for(unsigned c=0;c<3;c++)
                M[r*3+c]=ir16(((int64_t)L[r*3]*W[c]+(int64_t)L[r*3+1]*W[3+c]+(int64_t)L[r*3+2]*W[6+c])>>12);
            for(unsigned k=0;k<4;k++)gte_write_ctrl(cpu,8+k,((uint32_t)M[k*2]&0xffff)|((uint32_t)M[k*2+1]<<16));
            gte_write_ctrl(cpu,12,(uint32_t)M[8]);
            for(unsigned k=0;k<5;k++)gte_write_ctrl(cpu,k,psx_mod_read_word(record+32+k*4));
            for(unsigned k=0;k<3;k++)gte_write_ctrl(cpu,5+k,psx_mod_read_word(record+32+0x14+k*4));
            return;
        }
    }
}
extern void __real_func_80037CBC(CPUState *cpu);
void __wrap_func_80037CBC(CPUState *cpu) {
    /* The native accessory solver initializes its angles from Jin's empty
     * accessory slots and overwrites our matrices on the next frame: a guest's
     * accessory bones take their own rest rotation, and those the arcade swings
     * (swing_block above) their own parameters before the solver runs. */
    if(cpu->pc==0 || cpu->pc==0x80037cbc) {
        uint32_t actor=cpu->gpr[4];unsigned bone=cpu->gpr[5];
        for(unsigned p=0;p<2;p++) if(actor==tekken3_actor(p) &&
                bone>=18 && bone<=23 &&
                tekken3_ttt1_guest_skeleton(p)) {
            const uint32_t skeleton=tekken3_ttt1_guest_skeleton(p);
            unsigned row=psx_mod_read_byte(TEKKEN3_PART_ROW+bone);
            tekken3_ttt1_extra_tick[p]=1;                         /* bones 22 / 23 follow (own_bone_mesh, B199) */
            /* One-off diagnostic: is the native accessory solver really
             * redirected for this guest, and on which bones? */
            if(tekken3_trace_on(TEKKEN3_TRACE_ACCESSORIES)) {
                static int said[2][32];
                if(bone<32 && !said[p][bone]) { said[p][bone]=1;
                    uint32_t r=skeleton+24+row*56;
                    LOG_TRACE(TEKKEN3_TRACE_ACCESSORIES, "%s, accessory P%u bone %u -> row %u; "
                            "angles %08X %08X %08X",tekken3_ttt1_name_for(p),p+1,bone,row,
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
                solve_accessory(actor,p,bone,tekken3_ttt1_models[p].accessory[i]);
                cpu->pc=cpu->gpr[31];return;
            }
            tekken3_ttt1_accessory_rotation(actor+0xf74+bone*32,skeleton+24+row*56);
            cpu->pc=cpu->gpr[31];return;
        }
    }
    __real_func_80037CBC(cpu);
}
/* What this module keeps in save states (tekken3_state.h). */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(accessories,accessory_tip); TEKKEN3_KEEP(accessories,tekken3_ttt1_extra_tick);
}
