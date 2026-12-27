/* The polygons of a cinematic's actors behind or against the camera
 * (src/tekken3_cine.c), and those of a DR win pose's close shots
 * (src/tekken3_dr_camera.c).
 *
 * A fight's camera never comes near a fighter; a cinematic's does, and goes
 * past one (Roger's TTT ending: from frame ~600 Yoshimitsu is up to 1 500
 * units behind the PS2 camera). The PS2 clips those polygons at its near
 * plane. The PS1 body renderer (0x80036CAC, one call a model part) does not:
 * a vertex behind the camera gets SZ 0 and the GTE's overflowed divide, and
 * its polygons, kept by NCLIP or double-sided, cover the screen.
 *
 * At the end of each part (0x800377F8, its epilogue, reached through the
 * dispatcher), every packet the part linked in the display list (a1 at the
 * call up to a1 at the epilogue, at the head of its OT slot) is checked
 * against the part's projected vertices, still in the scratchpad: screen XY
 * at 0x1F800000, SZ >> 5 at 0x1F8001B8, a word and a half-word a vertex (the
 * indices the polygon loops use, 0x80037368). A packet one of whose corners
 * is a vertex nearer than H / 2 (where the divide overflows, behind the
 * camera included) keeps its place in the list with no words: the GPU skips
 * it. Nothing changes outside cinematics and DR win poses, or when no vertex
 * is that near.
 *
 * A DR win pose's close shots put fists and shoulders nearer than H / 2 (its
 * H: 307..818) where DR draws them whole: while one plays, the view is
 * scaled by k for each part (the GTE's rotation and translation at the
 * call, put back at its epilogue), which projects every vertex to the same point
 * but saturates the divide only nearer than H / 2k. SZ is k times the
 * view's, so the slot the part gave each packet, ((SZa >> 5) + (SZb >> 5) -
 * bias) >> 1, corners 0 and 2 of a triangle, 0 and 3 of a quad (bias: 7
 * bits, signed), is worked back from the corners' scaled SZ and the packet
 * linked again in the slot of the unscaled depth. Polygons past the GPU's
 * size (1023 x 511 pixels) are drawn meanwhile (g_psx_gpu_allow_oversize).
 * TEKKEN3_CINE_NEAR_LOG=1: a line a frame with the packets left out, those
 * past the GPU's size, and the scale. */
#include "mod_plugins.h"
#include "tekken3_game.h"
#include "psx_runtime.h"
#include "tekken3_cine.h"
#include "tekken3_dr_camera.h"
#include "tekken3_bent_quads.h"
#include "tekken3_state.h"
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#define LOG_MODULE "Cine near"
#include "tekken3_log.h"

enum { XY=0x1F800000u, SZ=0x1F8001B8u, VERTS=0x6E, OT_SLOTS=1024, MOVED_MAX=2048 };

static uint32_t start;              /* a1 at the part's call: its first packet */
static unsigned dropped, oversize, frame_of, frame_k;
static int part_k=1;                /* the view's scale for the part being drawn */
static uint32_t saved_view[8];      /* the GTE's rotation and translation under it */

static int log_on(void) { static int l=-1; if(l<0) l=tekken3_trace_on(TEKKEN3_TRACE_CINE_NEAR); return l; }

static int16_t scaled16(uint32_t half, int k) {
    int v=(int16_t)half*k;
    return (int16_t)(v>32767?32767:v<-32768?-32768:v);
}
void tekken3_cine_near_begin(CPUState *cpu, uint32_t packets) {
    start=packets; part_k=1;
    int k=tekken3_cine_engine_active()?1:tekken3_dr_win_close_scale();
    if(k<=1) return;
    for(int i=0;i<8;i++) saved_view[i]=cpu->gte_ctrl[i];
    for(int i=0;i<4;i++)
        gte_write_ctrl(cpu,(uint8_t)i,(uint16_t)scaled16(saved_view[i],k)|(uint32_t)(uint16_t)scaled16(saved_view[i]>>16,k)<<16);
    gte_write_ctrl(cpu,4,(uint16_t)scaled16(saved_view[4],k));
    for(int i=5;i<8;i++) gte_write_ctrl(cpu,(uint8_t)i,(uint32_t)((int32_t)saved_view[i]*k));
    part_k=k;
}
/* The view put back at the part's epilogue: the renderer returns to the
 * dispatcher before its polygons are done, so not on return from the call. */
static void view_back(CPUState *cpu) {
    if(part_k<=1) return;
    for(int i=0;i<8;i++) gte_write_ctrl(cpu,(uint8_t)i,saved_view[i]);
    part_k=1;
}

/* The corners' XY words of a GP0 polygon packet (tag, then the command). */
static int corners(uint32_t p, uint32_t at[4]) {
    uint32_t cmd=psx_mod_read_word(p+4)>>24;
    if((cmd&0xE0)!=0x20) return 0;
    int gouraud=cmd&0x10, quad=cmd&0x08, textured=cmd&0x04, n=quad?4:3;
    uint32_t o=p+8;
    for(int v=0;v<n;v++) {
        if(v && gouraud) o+=4;
        at[v]=o; o+=4;
        if(textured) o+=4;
    }
    return n;
}

/* The trace: a packet past the GPU's size (a triangle, or either of a quad's
 * two, as psx_gpu_triangle_oversize tests them). */
static int span(int32_t a, int32_t b, int32_t c, int limit) {
    int32_t lo=a<b?a:b, hi=a>b?a:b;
    if(c<lo) lo=c;
    if(c>hi) hi=c;
    return hi-lo>limit;
}
static int too_big(uint32_t p) {
    uint32_t at[4]; int32_t x[4], y[4];
    int n=corners(p,at);
    for(int v=0;v<n;v++) {
        uint32_t xy=psx_mod_read_word(at[v]);
        x[v]=(int32_t)(xy<<21)>>21; y[v]=(int32_t)(xy<<5)>>21;
    }
    if(n<3) return 0;
    if(span(x[0],x[1],x[2],1023) || span(y[0],y[1],y[2],511)) return 1;
    return n==4 && (span(x[2],x[1],x[3],1023) || span(y[2],y[1],y[3],511));
}

/* The part's vertices: screen XY and SZ >> 5 (scaled by k). */
static uint32_t vxy[VERTS]; static uint16_t vsz[VERTS];
static int sz_of(uint32_t xy) {
    for(unsigned i=0;i<VERTS;i++) if(vxy[i]==xy) return vsz[i];
    return -1;
}
/* The slot of a packet the part put in slot s with its view scaled by k. */
static unsigned unscaled_slot(uint32_t p, unsigned s, int k) {
    uint32_t at[4];
    int n=corners(p,at);
    if(n<3) return s/(unsigned)k;
    int a=sz_of(psx_mod_read_word(at[0])), b=sz_of(psx_mod_read_word(at[n==4?3:2]));
    if(a<0 || b<0) return s/(unsigned)k;
    int sum=a+b, bias=0, best=1000;
    for(int t=-64;t<64;t++)
        if((unsigned)(((sum-t)>>1)&0x3FF)==s && abs(t)<best) { best=abs(t); bias=t; }
    if(best==1000) return s/(unsigned)k;
    return (unsigned)(((a/k+b/k-bias)>>1)&0x3FF);
}

static void part_end(CPUState *cpu, int f) {
    uint32_t end=cpu->gpr[5], ot=cpu->gpr[6], from=start;
    int k=part_k;
    view_back(cpu);
    start=0;
    if(!from || end<=from || end-from>0x10000u) return;
    if((unsigned)f!=frame_of) {
        if(log_on() && (dropped || oversize || frame_k>1))
            LOG_TRACE(TEKKEN3_TRACE_CINE_NEAR, "frame %u, %u packets behind the camera left out, %u past the GPU's size drawn, view x%u",
                      frame_of,dropped,oversize,frame_k);
        frame_of=(unsigned)f; dropped=0; oversize=0; frame_k=1;
    }
    if((unsigned)k>frame_k) frame_k=(unsigned)k;
    /* The part's near vertices, by their screen XY. */
    uint32_t h=cpu->gte_ctrl[26]&0xFFFFu, cut=h/2;
    uint32_t near_xy[VERTS]; unsigned nn=0;
    for(unsigned i=0;i<VERTS;i++) {
        vxy[i]=psx_mod_read_word(XY+4*i); vsz[i]=psx_mod_read_half(SZ+2*i);
        if(((uint32_t)vsz[i]<<5)<cut) near_xy[nn++]=vxy[i];
    }
    if(!nn && !log_on() && k<=1) return;
    from&=0x00FFFFFFu; end&=0x00FFFFFFu;
    static uint32_t moved[MOVED_MAX]; static uint16_t moved_slot[MOVED_MAX];
    unsigned nm=0;
    for(unsigned s=0;s<OT_SLOTS;s++) {
        uint32_t p=psx_mod_read_word(ot+4*s)&0x00FFFFFFu;
        for(unsigned j=0;j<512 && p>=from && p<end;j++) {
            uint32_t tag=psx_mod_read_word(0x80000000u|p), at[4];
            int n=corners(0x80000000u|p,at), hit=0;
            for(int v=0;v<n && !hit;v++) {
                uint32_t xy=psx_mod_read_word(at[v]);
                for(unsigned q=0;q<nn;q++) if(near_xy[q]==xy) { hit=1; break; }
            }
            if(hit && tag>>24) { psx_mod_write_word(0x80000000u|p,tag&0x00FFFFFFu); tag&=0x00FFFFFFu; dropped++; }
            else if(log_on() && tag>>24 && too_big(0x80000000u|p)) oversize++;
            if(k>1 && nm<MOVED_MAX) { moved[nm]=p; moved_slot[nm++]=(uint16_t)unscaled_slot(0x80000000u|p,s,k); }
            p=tag&0x00FFFFFFu;
        }
        /* the part's packets out of the slot, which goes on with what was there before them */
        if(k>1) {
            uint32_t head=psx_mod_read_word(ot+4*s);
            psx_mod_write_word(ot+4*s,(head&0xFF000000u)|p);
        }
    }
    /* linked again at the head of their own slots, last first: each slot keeps their order */
    for(unsigned i=nm;i-->0;) {
        uint32_t slot=ot+4*moved_slot[i], q=0x80000000u|moved[i];
        uint32_t head=psx_mod_read_word(slot);
        psx_mod_write_word(q,(psx_mod_read_word(q)&0xFF000000u)|(head&0x00FFFFFFu));
        psx_mod_write_word(slot,(head&0xFF000000u)|moved[i]);
    }
}

/* An actor some of whose bones are nearer the cinematic's camera than
 * NEAR_UNITS (behind it: negative), along its line of sight. What is drawn
 * from points of its own, not by the body renderer, is left out for such an
 * actor: Yoshimitsu's sword glow (0x8003172C, src/tekken3_ttt1_glows.c).
 * TEKKEN3_CINE_NEAR_LOG=1: its nearest bone every 30
 * frames. The bones' world
 * matrices: actor +0x8F4, 68 bytes each, position at +0x14. */
int tekken3_cine_actor_near(uint32_t actor) {
    enum { BONES=22, NEAR_UNITS=200 };
    int16_t eye[3],target[3];
    if(!tekken3_cine_engine_active() || !tekken3_cine_camera(eye,target)) return 0;
    double d[3],len=0;
    for(int k=0;k<3;k++) { d[k]=target[k]-eye[k]; len+=d[k]*d[k]; }
    if(len<1) return 0;
    len=sqrt(len);
    double nearest=1e9;
    for(unsigned b=0;b<BONES;b++) {
        uint32_t m=actor+TEKKEN3_ACTOR_BONES+b*TEKKEN3_BONE_SIZE;
        double z=0;
        for(int k=0;k<3;k++) z+=((int32_t)psx_mod_read_word(m+0x14+4*k)-eye[k])*d[k]/len;
        if(z<nearest) nearest=z;
    }
    if(log_on()) {
        static int last=-1; int f=tekken3_cine_engine_frame();
        if(f!=last && f%30==0) { last=f; LOG_TRACE(TEKKEN3_TRACE_CINE_NEAR, "frame %d, actor %08X nearest bone %.0f",f,actor,nearest); }
    }
    return nearest<NEAR_UNITS;
}

extern void __real_func_800377F8(CPUState *cpu);
void __wrap_func_800377F8(CPUState *cpu) {
    int win=-1, entry=cpu->pc==0 || cpu->pc==0x800377f8u;
    int filtered=entry && (tekken3_cine_engine_active() || (win=tekken3_dr_win_close_shot())>=0 || part_k>1);
    if(entry) tekken3_bent_quads_find(cpu,filtered?(cpu->gte_ctrl[26]&0xFFFFu)/2:0,part_k);
    if(filtered) part_end(cpu,win>=0?win:tekken3_cine_engine_frame());
    else start=0;
    if(entry) tekken3_bent_quads_link(cpu);
    __real_func_800377F8(cpu);
}
/* What this module keeps in save states (tekken3_state.h): the part being drawn, and the view under its scale. */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(cine_near,start); TEKKEN3_KEEP(cine_near,part_k); TEKKEN3_KEEP(cine_near,saved_view);
}
