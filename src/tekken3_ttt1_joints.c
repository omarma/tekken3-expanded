/* The joints of a bare body, worked out in the pose drawn: one light on both sides of a joint, and
 * shoulders that follow Dark Resurrection's own skin (<model>.jnt, tools/psp/dr_body/joints.py, which
 * says why and holds the file's layout). The engine draws a fighter as rigid pieces, each lit by its own
 * matrix: before its first piece, the vertices and the normals the file names are written again in the
 * model's memory, from the matrices of this fighter's bones. Its light is then worked out at every frame:
 * the draw loop asks for each fighter's two frames out of four only, and a polygon that turns to the camera
 * in between is drawn with the colours its packet was left with, a bright chip on bare skin for one to three
 * frames. A model without the file is not touched. */
#include "cpu_state.h"
#include "mod_plugins.h"
#include "tekken3_bytes.h"
#include "tekken3_game.h"
#include "tekken3_state.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_ttt1_mod_internal.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "TTT1 models"
#include "tekken3_log.h"

enum { ROWS=21, HELPERS=6, POINTS=512, TERMS=4096, VERTICES=768, NORMALS=512, NORMAL_TERMS=1536, NONE=255 };
enum { HEADER=16, HELPER_BYTES=108, POINT_BYTES=4, TERM_BYTES=10, VERTEX_BYTES=8, NORMAL_BYTES=12, NORMAL_TERM_BYTES=8 };
enum { TOWARDS_ARM, ALONG_ARM, HALF_ARM };                    /* kinds of helper */
/* The calls of the draw loop (0x80037924) for a part and for its second mesh; at both, s3 is the part,
 * s4 the actor. */
enum { PART_DRAWN=0x80037a08u, SECOND_DRAWN=0x80037a38u };

typedef struct {
    unsigned char kind,chest,shoulder,arm,lean,right;
    float frame[9],arm_x[3],arm_z[3],reach[3],up[3],turn[4];
} Helper;
typedef struct { unsigned char source; float weight,at[3]; } Term;      /* source: a row, or ROWS + a helper */
typedef struct { uint32_t offset; unsigned char row; uint16_t point; } Vertex;
typedef struct { uint32_t offset; unsigned char row; uint16_t first,count; } Normal;
typedef struct {
    unsigned helpers,points,vertices,normals;
    Helper helper[HELPERS]; uint16_t first[POINTS],count[POINTS]; Term term[TERMS];
    Vertex vertex[VERTICES]; Normal normal[NORMALS]; Term share[NORMAL_TERMS];
    uint32_t rows;                                            /* rows whose matrices are read */
} Joints;
static Joints joints[2];

/* ---- the file */
static float f32(const unsigned char *b) { uint32_t v=tekken3_rd32(b); float f; memcpy(&f,&v,4); return f; }
static float s16(const unsigned char *b) { return (float)(int16_t)tekken3_rd16h(b); }
static int parse(Joints *j,const unsigned char *b,size_t size,unsigned model) {
    if(size<HEADER || memcmp(b,"JNT1",4))return 0;
    unsigned n[6]; for(unsigned i=0;i<6;i++)n[i]=(unsigned)tekken3_rd16h(b+4+2*i)&0xffffu;
    const unsigned helpers=n[0],points=n[1],terms=n[2],vertices=n[3],normals=n[4],shares=n[5];
    if(helpers>HELPERS || points>POINTS || terms>TERMS || vertices>VERTICES || normals>NORMALS || shares>NORMAL_TERMS ||
       size!=HEADER+(size_t)helpers*HELPER_BYTES+points*POINT_BYTES+terms*TERM_BYTES+vertices*VERTEX_BYTES+
             normals*NORMAL_BYTES+shares*NORMAL_TERM_BYTES)return 0;
    j->rows=0; b+=HEADER;
    #define ROW(r) do { if(!(r) || (r)>=ROWS)return 0; j->rows|=1u<<(r); } while(0)
    for(unsigned i=0;i<helpers;i++,b+=HELPER_BYTES) {
        Helper *h=&j->helper[i]; const unsigned char *f=b+8;
        h->kind=b[0]; h->chest=b[1]; h->shoulder=b[2]; h->arm=b[3]; h->lean=b[4]; h->right=b[5];
        ROW(h->chest); ROW(h->shoulder); ROW(h->arm);
        if(h->kind>HALF_ARM || (h->kind==HALF_ARM && h->lean>=i))return 0;
        for(unsigned k=0;k<9;k++)h->frame[k]=f32(f+4*k);
        for(unsigned k=0;k<3;k++) {
            h->arm_x[k]=f32(f+36+4*k); h->arm_z[k]=f32(f+48+4*k); h->reach[k]=f32(f+60+4*k); h->up[k]=f32(f+72+4*k);
        }
        for(unsigned k=0;k<4;k++)h->turn[k]=f32(f+84+4*k);
    }
    for(unsigned i=0;i<points;i++,b+=POINT_BYTES) {
        j->first[i]=(uint16_t)tekken3_rd16h(b); j->count[i]=(uint16_t)tekken3_rd16h(b+2);
        if((unsigned)j->first[i]+j->count[i]>terms)return 0;
    }
    for(unsigned i=0;i<terms;i++,b+=TERM_BYTES) {
        Term *t=&j->term[i];
        if(b[0]&0x80) { if((b[0]&0x7f)>=helpers)return 0; t->source=(unsigned char)(ROWS+(b[0]&0x7f)); }
        else { ROW(b[0]); t->source=b[0]; }
        t->weight=s16(b+2)/4096.f; for(unsigned k=0;k<3;k++)t->at[k]=s16(b+4+2*k)/16.f;
    }
    for(unsigned i=0;i<vertices;i++,b+=VERTEX_BYTES) {
        Vertex *v=&j->vertex[i]; v->offset=tekken3_rd32(b); v->row=b[4]; v->point=(uint16_t)tekken3_rd16h(b+6);
        ROW(v->row); if((v->offset&1) || model<6 || v->offset>model-6 || v->point>=points)return 0;
    }
    for(unsigned i=0;i<normals;i++,b+=NORMAL_BYTES) {
        Normal *v=&j->normal[i]; v->offset=tekken3_rd32(b); v->row=b[4];
        v->first=(uint16_t)tekken3_rd16h(b+6); v->count=(uint16_t)tekken3_rd16h(b+8);
        ROW(v->row); if((v->offset&1) || model<6 || v->offset>model-6 || (unsigned)v->first+v->count>shares)return 0;
    }
    for(unsigned i=0;i<shares;i++,b+=NORMAL_TERM_BYTES) {
        Term *t=&j->share[i]; ROW(b[0]); t->source=b[0]; for(unsigned k=0;k<3;k++)t->at[k]=s16(b+2+2*k)/4096.f;
    }
    #undef ROW
    j->helpers=helpers; j->points=points; j->vertices=vertices; j->normals=normals;
    return 1;
}
void tekken3_ttt1_read_joints(unsigned player,const char *root,unsigned costume) {
    static unsigned char b[65536]; char path[4096]; Joints *j=&joints[player];
    j->points=j->vertices=j->normals=0;
    if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.jnt",root,tekken3_ttt1_model_prefix(player),costume)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");
    if(!f)return;
    size_t n=fread(b,1,sizeof b,f); fclose(f);
    if(!parse(j,b,n,tekken3_ttt1_models[player].size)) {
        j->points=j->vertices=j->normals=0; LOG_WARNING("%s, joints file refused",tekken3_ttt1_name_for(player)); return;
    }
    LOG_INFO("%s, joints worked out in every pose: %u points, %u normals",tekken3_ttt1_name_for(player),j->points,j->normals);
}

/* ---- small algebra: matrices by rows, their columns the axes */
static void turn(const float *m,const float *v,float *out) {
    float r[3]; for(unsigned i=0;i<3;i++)r[i]=m[i*3]*v[0]+m[i*3+1]*v[1]+m[i*3+2]*v[2];
    memcpy(out,r,sizeof r);
}
static void turn_back(const float *m,const float *v,float *out) {
    float r[3]; for(unsigned i=0;i<3;i++)r[i]=m[i]*v[0]+m[3+i]*v[1]+m[6+i]*v[2];
    memcpy(out,r,sizeof r);
}
static float dot(const float *a,const float *b) { return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]; }
static void cross(const float *a,const float *b,float *out) {
    float r[3]={a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]}; memcpy(out,r,sizeof r);
}
static void unit(float *v) { float n=sqrtf(dot(v,v)); if(n>1e-9f)for(unsigned i=0;i<3;i++)v[i]/=n; }
/* The frame of axis x whose z is the part of `up` square to it. */
static void frame_of(float *x,const float *up,float *out) {
    float y[3],z[3],d; unit(x); d=dot(x,up); for(unsigned i=0;i<3;i++)z[i]=up[i]-x[i]*d;
    unit(z); cross(z,x,y); for(unsigned i=0;i<3;i++){out[i*3]=x[i];out[i*3+1]=y[i];out[i*3+2]=z[i];}
}
/* Dark Resurrection's quaternions: product (0x0896D1FC) and rotation (0x0896D0A0). */
static void quat_product(const float *a,const float *b,float *out) {
    float r[4]; cross(a,b,r); for(unsigned i=0;i<3;i++)r[i]+=b[i]*a[3]+a[i]*b[3];
    r[3]=a[3]*b[3]-dot(a,b); memcpy(out,r,sizeof r);
}
static void quat_matrix(const float *q,float *m) {
    const float x=q[0],y=q[1],z=q[2],w=q[3];
    m[0]=1-2*(y*y+z*z); m[1]=2*(x*y+z*w); m[2]=2*(x*z-y*w);
    m[3]=2*(x*y-z*w); m[4]=1-2*(x*x+z*z); m[5]=2*(y*z+x*w);
    m[6]=2*(x*z+y*w); m[7]=2*(y*z-x*w); m[8]=1-2*(x*x+y*y);
}
static void turned_about(const float *q,const float *axis,float angle,float *out) {
    float s=sinf(angle/2),r[4]={axis[0]*s,axis[1]*s,axis[2]*s,cosf(angle/2)}; quat_product(q,r,out);
}

/* The three bones Dark Resurrection adds to a shoulder, from the rows' matrices: 0x089C9764 (from the
 * chest towards the arm), 0x089C99C4 (a fixed turn brought onto the arm's axis, by the other way round
 * past the square), 0x089C9CF0 (half way down the arm, between the arm and the one before). */
static void helper_matrix(const Helper *h,const float (*R)[9],const float (*O)[3],float (*T)[9],float *out) {
    const float *arm=R[h->arm]; float x[3],up[3];
    if(h->kind==TOWARDS_ARM) {
        turn(R[h->chest],h->reach,x); for(unsigned i=0;i<3;i++)x[i]+=O[h->arm][i]-O[h->shoulder][i];
        turn(R[h->chest],h->up,up); frame_of(x,up,out); return;
    }
    turn(arm,h->arm_x,x);
    if(h->kind==HALF_ARM) {
        turn(arm,h->arm_z,up); for(unsigned i=0;i<3;i++)up[i]+=T[h->lean][i*3+2];
        frame_of(x,up,out); return;
    }
    float F[9],M[9],a[3],first[3],third[3],axis[3],q[4];
    for(unsigned i=0;i<3;i++)for(unsigned k=0;k<3;k++)
        F[i*3+k]=R[h->shoulder][i*3]*h->frame[k]+R[h->shoulder][i*3+1]*h->frame[3+k]+R[h->shoulder][i*3+2]*h->frame[6+k];
    turn_back(F,x,a); unit(a); quat_matrix(h->turn,M);
    for(unsigned i=0;i<3;i++){first[i]=M[i*3];third[i]=M[i*3+2];}
    float d=dot(first,a); if(d>1)d=1; if(d<-1)d=-1;
    cross(a,first,axis); unit(axis); turned_about(h->turn,axis,acosf(d),q);
    if(d<0) {
        const float half_turn[4]={0,0,1,0}; float b[4],e=dot(a,third),t;
        turned_about(h->turn,axis,-acosf(-d),b); quat_product(half_turn,b,b);
        t=(h->right?-e:e)*1.8849131f+1.8849131f; if(t>1)t=1;
        if(t>1e-5f) { float s=(dot(b,q)+b[3]*q[3]>=0?1.f:-1.f)*(1-t); for(unsigned i=0;i<4;i++)q[i]=b[i]*s+q[i]*t; }
        else memcpy(q,b,sizeof q);
        float n=sqrtf(dot(q,q)+q[3]*q[3]); if(n>1e-9f)for(unsigned i=0;i<4;i++)q[i]/=n;
    }
    quat_matrix(q,M);
    for(unsigned i=0;i<3;i++)for(unsigned k=0;k<3;k++)out[i*3+k]=F[i*3]*M[k]+F[i*3+1]*M[3+k]+F[i*3+2]*M[6+k];
}

static uint16_t half(float v) { return (uint16_t)(int16_t)(v>32767?32767:v<-32768?-32768:lrintf(v)); }
/* Writes the fighter's joints for the pose its bones hold (actor + 0x8F4). Origins are counted from the
 * chest's, which keeps the floats exact far from the middle of the stage. */
static void solve(const Joints *j,uint32_t memory,uint32_t actor) {
    static unsigned char bone_of[ROWS]; static int known;
    float R[ROWS+HELPERS][9],O[ROWS][3]; uint32_t from[3]={0,0,0}; int first=1;
    if(!known) {
        memset(bone_of,NONE,sizeof bone_of);
        for(unsigned part=0;part<24;part++) {
            unsigned r=psx_mod_read_byte(TEKKEN3_PART_ROW+part);
            if(r<ROWS)bone_of[r]=psx_mod_read_byte(TEKKEN3_PART_BONE+part);
        }
        bone_of[2]=bone_of[1]; bone_of[4]=bone_of[3]; bone_of[20]=bone_of[19];       /* second meshes */
        known=1;
    }
    for(unsigned r=1;r<ROWS;r++) {
        if(!(j->rows>>r&1))continue;
        const uint32_t a=actor+TEKKEN3_ACTOR_BONES+bone_of[r]*TEKKEN3_BONE_SIZE;
        for(unsigned k=0;k<9;k++)R[r][k]=(float)(int16_t)psx_mod_read_half(a+k*2)/4096.f;
        for(unsigned k=0;k<3;k++) { uint32_t v=psx_mod_read_word(a+0x14+k*4); if(first)from[k]=v; O[r][k]=(float)(int32_t)(v-from[k]); }
        first=0;
    }
    for(unsigned i=0;i<j->helpers;i++)
        helper_matrix(&j->helper[i],(const float (*)[9])R,(const float (*)[3])O,R+ROWS,R[ROWS+i]);
    float at[POINTS][3];
    for(unsigned i=0;i<j->points;i++) {
        float p[3]={0,0,0};
        for(unsigned k=j->first[i],e=k+j->count[i];k<e;k++) {
            const Term *t=&j->term[k]; float v[3]; turn(R[t->source],t->at,v);
            for(unsigned c=0;c<3;c++)p[c]+=v[c]+(t->source<ROWS?t->weight*O[t->source][c]:0);
        }
        memcpy(at[i],p,sizeof p);
    }
    for(unsigned i=0;i<j->vertices;i++) {
        const Vertex *v=&j->vertex[i]; float p[3];
        for(unsigned c=0;c<3;c++)p[c]=at[v->point][c]-O[v->row][c];
        turn_back(R[v->row],p,p); for(unsigned c=0;c<3;c++)psx_mod_write_half(memory+v->offset+c*2,half(p[c]));
    }
    for(unsigned i=0;i<j->normals;i++) {
        const Normal *v=&j->normal[i]; float n[3]={0,0,0};
        for(unsigned k=0;k<v->count;k++) { float t[3]; turn(R[j->share[v->first+k].source],j->share[v->first+k].at,t); for(unsigned c=0;c<3;c++)n[c]+=t[c]; }
        if(dot(n,n)<1e-6f)continue;
        unit(n); turn_back(R[v->row],n,n); for(unsigned c=0;c<3;c++)psx_mod_write_half(memory+v->offset+c*2,half(n[c]*4096));
    }
}
/* Before a part is drawn: at a fighter's first, its joints. The model is told by where the row's vertices
 * are, so a mirror match (one model for two), the Embu and a cinematic's extra actor are served alike:
 * each is written for, then drawn, before the next. Every part of that actor, second meshes included, has its
 * light asked for (a3). TEKKEN3_JOINTS=0 leaves the model as it was built, and its light as the game has it. */
void tekken3_ttt1_joints_before_part(CPUState *cpu) {
    static uint32_t last_actor,lit; static unsigned last_part; static int off=-1;
    if(cpu->gpr[31]==SECOND_DRAWN) { if(lit && cpu->gpr[20]==lit)cpu->gpr[7]=1; return; }
    if(cpu->gpr[31]!=PART_DRAWN) return;
    if((!joints[0].vertices && !joints[1].vertices && !joints[0].normals && !joints[1].normals)) { lit=0; return; }
    if(off<0) { const char *e=getenv("TEKKEN3_JOINTS"); off=e && !strcmp(e,"0"); }
    const uint32_t actor=cpu->gpr[20]; const unsigned part=cpu->gpr[19];
    const int begins=actor!=last_actor || part<=last_part;
    last_actor=actor; last_part=part;
    if(off)return;
    if(!begins) { if(actor==lit)cpu->gpr[7]=1; return; }
    lit=0;
    const uint32_t where=psx_mod_read_word(cpu->gpr[4]+8);
    for(unsigned p=0;p<2;p++) {
        const GuestModel *m=&tekken3_ttt1_models[p];
        if((!joints[p].vertices && !joints[p].normals) || where<m->memory || where>=m->memory+m->size)continue;
        solve(&joints[p],m->memory,actor); lit=actor; cpu->gpr[7]=1; return;
    }
}
/* What this module keeps in save states (tekken3_state.h): the files of the models in place. Another launch
 * has those of its own fight, or none. */
PSX_MOD_CONSTRUCTOR(keep_in_states) { TEKKEN3_KEEP(joints,joints); }
