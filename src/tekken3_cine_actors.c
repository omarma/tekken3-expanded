/* Extra actors for the cinematic engine: models drawn besides the two
 * fighters, each with its own pose and place (a .cine's `extra` lines).
 *
 * How the game draws a fighter. Each frame 0x8003A818 runs on each visible
 * actor: motion, then 0x8003A87C, which decodes the clip, solves the skeleton
 * (0x8003AFCC) and draws (0x8003B4F8: shadow 0x80037B28, body 0x80037924,
 * Yoshimitsu's glow 0x8003172C). The solver turns the decoded frame into 18
 * local joint matrices (+0xF74, 0x8003AD10), chains them from the root
 * (+0xF54, copied to +0x8B0) into world matrices (bones at +0x8F4, 68 bytes:
 * world MATRIX, view MATRIX = camera 0x800ADE20 x world, then the parent's
 * world matrix pointer), and runs the tails (bones 18..21, 0x80037CBC). The
 * body is 22 parts (slots +0x4F0, 40 bytes: present, bone matrix, part data
 * in the model, an extra part, then the GPU packets of both frame buffers
 * for each, +0x18..+0x24); 0x80036CAC transforms a part's vertices and links
 * its prebuilt packets in the ordering table (*(*(0x800A8C54)+4), buffer
 * *(0x800ADEFC)).
 *
 * What belongs to the two player slots: the packets come from per-side
 * arenas of 0x7F48 bytes (0x800AE040 / 0x800AE05C, sides 0 and 1; side 2
 * only in Tekken Force, whose third actor shares side 1's textures); the
 * packets' texture page and palettes are fixed by the side (0x80035190:
 * side 0 page 6 = VRAM x 384, palettes row 504; else page 0x16 = x 384,
 * y 256, row 508); textures are only ever sent for sides 0 and 1
 * (0x80035744). The shadow's packets belong to the model (+0x1274). A TTT1
 * guest's packets are in the mod's arena (tekken3_ttt1_guest_packets).
 *
 * An extra actor here is a copy of a fighter's actor (guest memory) whose
 * packets are copied into GPU-addressable memory and its own pointers moved,
 * the shadow's header copied too (its packets are named there): the model
 * data, textures and palettes stay the source's, so an extra actor is a
 * clone of player 1 or 2 (another pose, another place). The packets are
 * rewritten whole each time the actor is drawn (screen positions, depth
 * links), so one copy serves any pose, any place, any frame. Drawing: our
 * pose and place in +0xF54 / +0xF74, the solver with the pause flag
 * 0x80095468 set (it keeps the local matrices given instead of decoding a
 * clip), then 0x8003B4F8 (shadow and body; Yoshimitsu's glow, TTT1 lasers,
 * blades and tails left out: their packets are the player's).
 *
 * Cost (measured 2026-10-13 in a fight, logiciel x1): about 100 000 emulated
 * cycles an actor a frame, a fifth of a PS1 frame; charged to the game, it
 * would drop to 30 frames a second from the second actor. Our calls run
 * outside the emulated time: devices are not serviced meanwhile
 * (psx_in_device_service), the clock goes back where it was. The host pays:
 * TEKKEN3_CINE_STATS=1 logs it (host microseconds for the skeletons and the
 * drawing, actors drawn) every 60 drawn frames. */
#include "psx_runtime.h"
#include "psx_cycles.h"
#include "mod_plugins.h"
#include "tekken3_game.h"
#include "tekken3_cine_actors.h"
#include "tekken3_host_clock.h"
#include "tekken3_state.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "Cine actors"
#include "tekken3_log.h"

enum {
    ARENA_BUF0=0x800ae040, ARENA_BUF1=0x800ae05c,
    SHADOW=0x1274, SHADOW_HEADER=0x60, SHADOW_PACKETS=0x5b8,
    SLOTS=0x4f0, SLOT_SIZE=40, PARTS=22,
    ROOT=0xf54, LOCALS=0xf74,
    PAUSE=0x80095468, SKIP_DRAW=0x800adca4, SCREEN=0x800ae204, PHASE=0x800ae224, MODE=0x800afa88,
    MODELS=0x8009bd28, VIEW=0x800ade20, SINE=0x8001e8c4,
    SOLVE=0x8003afcc, DRAW=0x8003b4f8,
    RETURN=0x80010000,          /* never reached: the nested call stops there */
};
int tekken3_cine_actor_drawing;

static struct {
    int used, active, posed, shown;
    unsigned source;
    int arcade;                 /* a TTT1 guest's skeleton (arcade bases) */
    uint32_t actor;             /* our copy of the actor, then of its shadow's header */
    uint32_t packets, capacity; /* GPU-addressable copy of the packets */
    uint32_t model;             /* the source's model header when copied */
    CinePose pose; CinePlace place;
} actors[CINE_ACTORS_MAX];
static struct { uint32_t packets, capacity; } own_blocks[CINE_ACTORS_MAX];  /* the block this launch allocated for each */

static uint32_t source_actor(unsigned p) { return tekken3_actor(p); }
static int in_fight(void) {
    return psx_mod_read_word(SCREEN)==8 && psx_mod_read_half(PHASE)>=6;
}

/* Where a source's packets are, copied whole: a native's in its side's
 * areas (each display buffer, 28 bytes from 0x800AE040, names two a side:
 * +0 / +4 and +0xC / +0x10, laid out by 0x800799B0); a TTT1 guest's in the
 * mod's arena (one block, both buffers); the shadow's two buffers, the
 * model's. Only the areas a present part's packets are in are copied (a
 * guest keeps an absent part the native under it had built: TTT1 Mokujin's
 * part 18, in the side's areas). */
enum { REGIONS=8 };
typedef struct { uint32_t start,size; } Region;
extern int tekken3_ttt1_guest_packets(unsigned player,uint32_t *start,uint32_t *end);
extern uint32_t tekken3_ttt1_guest_skeleton(unsigned player);
static int part_present(uint32_t src,unsigned k) { return psx_mod_read_word(src+SLOTS+k*SLOT_SIZE)!=0; }
/* Packets b of part k (mesh b/2, display buffer b&1) only when that mesh has a
 * bundle: a TTT1 guest's rebuild leaves the pointer of a mesh it lacks as it
 * was, into the other half of its arena or the donor's packets. */
static uint32_t part_packets(uint32_t src,unsigned k,unsigned b) {
    if(!part_present(src,k) || !psx_mod_read_word(src+SLOTS+k*SLOT_SIZE+8+(b/2)*4)) return 0;
    return psx_mod_read_word(src+SLOTS+k*SLOT_SIZE+0x18+b*4);
}
static int used_by_parts(uint32_t src,Region a) {
    for(unsigned k=0;k<PARTS;k++) for(unsigned b=0;b<4;b++) {
        uint32_t q=part_packets(src,k,b);
        if(q && q>=a.start && q<a.start+a.size) return 1;
    }
    return 0;
}
static unsigned regions(unsigned p,Region r[REGIONS]) {
    uint32_t src=source_actor(p),start,end;
    unsigned n=0;
    if(tekken3_ttt1_guest_packets(p,&start,&end) && used_by_parts(src,(Region){start,end-start})) r[n++]=(Region){start,end-start};
    for(uint32_t b=0;b<2;b++) {
        uint32_t t=ARENA_BUF0+b*(ARENA_BUF1-ARENA_BUF0);
        for(uint32_t k=0;k<0x10;k+=0xc) {
            Region a={psx_mod_read_word(t+k+4*p),psx_mod_read_word(t+k+4)-psx_mod_read_word(t+k)};
            if(a.start && a.size && a.size<=0x20000 && used_by_parts(src,a)) r[n++]=a;
        }
    }
    uint32_t shadow=psx_mod_read_word(src+SHADOW);
    for(unsigned b=0;b<2;b++) r[n++]=(Region){shadow?psx_mod_read_word(shadow+b*4):0,SHADOW_PACKETS};
    return n;
}
uint32_t cine_actor_bytes(unsigned source) {
    Region r[REGIONS];
    unsigned n=regions(source,r);
    uint32_t bytes=0;
    for(unsigned i=0;i<n;i++) bytes+=(r[i].size+15)&~15u;
    return bytes;
}
static int region_of(const Region *r,unsigned n,uint32_t v) {
    for(unsigned i=0;i<n;i++) if(r[i].start && v>=r[i].start && v<r[i].start+r[i].size) return (int)i;
    return -1;
}
static void copy_words(uint32_t to,uint32_t from,uint32_t bytes) {
    for(uint32_t i=0;i<bytes;i+=4) psx_mod_write_word(to+i,psx_mod_read_word(from+i));
}

int cine_actor_add(unsigned source) {
    /* Tekken Force draws its third actor's shadow its own way (0x800793B8). */
    if(source>1 || !in_fight() || psx_mod_read_word(MODE)==8) return -1;
    uint32_t src=source_actor(source),shadow=psx_mod_read_word(src+SHADOW);
    Region r[REGIONS];
    unsigned n=regions(source,r);
    for(unsigned i=0;i<n;i++) if(!r[i].start) return -1;
    /* Every packet pointer of the parts must be in them. */
    for(unsigned k=0;k<PARTS;k++) for(unsigned b=0;b<4;b++) {
        uint32_t q=part_packets(src,k,b);
        if(q && region_of(r,n,q)<0) {
            LOG_WARNING("P%u's packets %08X are in no known arena: not copied (part %u buffer %u; regions %08X+%X %08X+%X %08X+%X)",source+1,q,k,b,
                        r[0].start,r[0].size,n>1?r[1].start:0,n>1?r[1].size:0,n>2?r[2].start:0,n>2?r[2].size:0);
            return -1;
        }
    }
    uint32_t bytes=cine_actor_bytes(source);
    int id=-1;
    for(int i=0;i<CINE_ACTORS_MAX && id<0;i++) if(actors[i].used && !actors[i].active && actors[i].capacity>=bytes) id=i;
    for(int i=0;i<CINE_ACTORS_MAX && id<0;i++) if(!actors[i].used) id=i;
    if(id<0) return -1;
    if(!actors[id].used) {
        actors[id].actor=psx_mod_alloc_guest_memory(TEKKEN3_ACTOR_SIZE+4+SHADOW_HEADER,16);
        actors[id].packets=actors[id].actor?psx_mod_alloc_gpu_dma_memory(bytes,16):0;
        actors[id].capacity=bytes;
        if(!actors[id].actor || !actors[id].packets) {
            LOG_WARNING("no memory left for actor %d (%u GPU bytes)",id,bytes);
            return -1;
        }
        actors[id].used=1; own_blocks[id].packets=actors[id].packets; own_blocks[id].capacity=bytes;
    }
    uint32_t a=actors[id].actor,header=a+((TEKKEN3_ACTOR_SIZE+4+15)&~15u),to[REGIONS],at=actors[id].packets;
    copy_words(a,src,TEKKEN3_ACTOR_SIZE);
    for(unsigned i=0;i<n;i++) { to[i]=at; copy_words(at,r[i].start,r[i].size); at+=(r[i].size+15)&~15u; }
    /* The shadow's packets are linked to each other when built and only the
     * first one's tag is written each frame (0x80037B28's fill): the copy's
     * links would go on into the source's own shadow, drawn where the source
     * last was. Ours link to ours. */
    for(unsigned i=n-2;i<n;i++)
        for(uint32_t off=0;off<r[i].size;off+=4) {
            uint32_t w=psx_mod_read_word(to[i]+off),q=0x80000000u|(w&0xffffffu);
            if((w>>24)<=16 && q>=r[i].start && q<r[i].start+r[i].size)
                psx_mod_write_word(to[i]+off,(w&0xff000000u)|((q-r[i].start+to[i])&0xffffffu));
        }
    /* Our own pointers: into the actor (bone matrices, parents), into the
     * packets. The model's stay, but the shadow's header is ours too: it
     * names the shadow's packets. */
    for(uint32_t off=0;off<TEKKEN3_ACTOR_SIZE;off+=4) {
        uint32_t v=psx_mod_read_word(a+off);
        int i=region_of(r,n,v);
        if(v>=src && v<src+TEKKEN3_ACTOR_SIZE) psx_mod_write_word(a+off,v-src+a);
        else if(i>=0) psx_mod_write_word(a+off,v-r[i].start+to[i]);
    }
    if(shadow) {
        copy_words(header,shadow,SHADOW_HEADER);
        for(unsigned b=0;b<2;b++) psx_mod_write_word(header+b*4,to[n-2+b]);
        psx_mod_write_word(a+SHADOW,header);
    }
    actors[id].active=1; actors[id].posed=0; actors[id].shown=1; actors[id].source=source;
    actors[id].arcade=tekken3_ttt1_guest_skeleton(source)!=0;
    actors[id].model=psx_mod_read_word(MODELS+source*4);
    LOG_INFO("actor %d = P%u's model at %08X, %u bytes of packets at %08X",id,source+1,a,bytes,actors[id].packets);
    return id;
}
void cine_actor_remove(int id) {
    if(id>=0 && id<CINE_ACTORS_MAX) actors[id].active=0;
}
void cine_actor_clear(void) {
    for(int i=0;i<CINE_ACTORS_MAX;i++) actors[i].active=0;
}
void cine_actor_set(int id,const CinePose *pose,const CinePlace *place) {
    if(id<0 || id>=CINE_ACTORS_MAX || !actors[id].active) return;
    actors[id].pose=*pose; actors[id].place=*place; actors[id].posed=1;
}
void cine_actor_show(int id,int shown) {
    if(id>=0 && id<CINE_ACTORS_MAX) actors[id].shown=shown;
}

/* The base's yaw as the root's rotation: [c 0 -s; 0 1 0; s 0 c]. */
static void yaw_matrix(int32_t yaw,double r[9]) {
    double a=yaw*(6.283185307179586/65536.0),c=cos(a),s=sin(a);
    double m[9]={c,0,-s, 0,1,0, s,0,c};
    memcpy(r,m,sizeof m);
}
static int16_t fx(double v) {
    v=floor(v+0.5);
    return (int16_t)(v>32767?32767:v<-32768?-32768:v);
}
static void read_matrix(uint32_t a,CineMatrix *m) {
    for(unsigned i=0;i<9;i++) m->m[i]=(int16_t)psx_mod_read_half(a+i*2);
    for(unsigned i=0;i<3;i++) m->t[i]=(int32_t)psx_mod_read_word(a+0x14+i*4);
}
static void write_matrix(uint32_t a,const CineMatrix *m) {
    for(unsigned i=0;i<9;i++) psx_mod_write_half(a+i*2,(uint16_t)m->m[i]);
    psx_mod_write_half(a+18,0);
    for(unsigned i=0;i<3;i++) psx_mod_write_word(a+0x14+i*4,(uint32_t)m->t[i]);
}
/* out = R * in (rotation and translation), then + offset. */
static void turn(const double r[9],const CineMatrix *in,const double offset[3],CineMatrix *out) {
    for(unsigned i=0;i<3;i++) for(unsigned j=0;j<3;j++)
        out->m[i*3+j]=fx(r[i*3]*in->m[j]+r[i*3+1]*in->m[3+j]+r[i*3+2]*in->m[6+j]);
    for(unsigned i=0;i<3;i++)
        out->t[i]=(int32_t)floor(r[i*3]*in->t[0]+r[i*3+1]*in->t[1]+r[i*3+2]*in->t[2]+offset[i]+0.5);
}

/* The root of a pose line in polar (angle, height, distance) as the TTT1
 * mod's decoder reads it (src/tekken3_ttt1_combat.c: the sine table
 * 0x8001E8C4), relative to the base. */
static void polar_root(const uint16_t ch[CINE_CHANNELS],int32_t out[3]) {
    uint32_t table=SINE+((ch[0]>>3)&0x1ffe);
    int32_t s=(int16_t)psx_mod_read_half(table),c=(int16_t)psx_mod_read_half(table+0x800),d=(int16_t)ch[2];
    out[0]=(s*d)>>12; out[1]=-(int16_t)ch[1]; out[2]=(c*d)>>12;
}
void cine_actor_root(const uint16_t ch[CINE_CHANNELS],const CinePlace *place,int32_t out[3]) {
    int32_t p[3]; double r[9];
    polar_root(ch,p); yaw_matrix(place->yaw,r);
    const int32_t at[3]={place->x,place->y,place->z};
    for(unsigned i=0;i<3;i++) out[i]=at[i]+(int32_t)lround(r[i*3]*p[0]+r[i*3+1]*p[1]+r[i*3+2]*p[2]);
}

/* A pose in the .cine format: the 18 bones as tekken3_ttt1_channels_to_locals
 * turns them into local matrices, in the source's bases (a native's T3
 * skeleton or a guest's arcade one); the bone lengths stay the model's (the
 * translations of the local matrices, set when the model is installed,
 * 0x80035908), read from `actor`. */
extern void tekken3_ttt1_channels_to_locals(const uint16_t *p,int native,int16_t out[18][9]);
static void channels_pose(uint32_t actor,int native,const uint16_t ch[CINE_CHANNELS],CinePose *out) {
    memset(&out->root,0,sizeof out->root);
    out->root.m[0]=out->root.m[4]=out->root.m[8]=4096;
    polar_root(ch,out->root.t);
    int16_t locals[CINE_BONES][9];
    tekken3_ttt1_channels_to_locals(ch,native,locals);
    for(unsigned b=0;b<CINE_BONES;b++) {
        read_matrix(actor+LOCALS+b*32,&out->local[b]);
        memcpy(out->local[b].m,locals[b],sizeof locals[b]);
    }
}
int cine_actor_pose_from_channels(unsigned source,const uint16_t ch[CINE_CHANNELS],CinePose *out) {
    if(source>1 || !in_fight()) return 0;
    channels_pose(source_actor(source),!tekken3_ttt1_guest_skeleton(source),ch,out);
    return 1;
}
void cine_actor_set_channels(int id,const uint16_t ch[CINE_CHANNELS],const CinePlace *place) {
    if(id<0 || id>=CINE_ACTORS_MAX || !actors[id].active) return;
    channels_pose(actors[id].actor,!actors[id].arcade,ch,&actors[id].pose);
    actors[id].place=*place; actors[id].posed=1;
}

/* The fighters' view (camera 0x800ADE20: view = R . world / 4096 + t) and
 * the GTE's projection (H, the screen offsets OFX / OFY: the screen's
 * centre, so its half size): the sphere is out when it lies wholly behind
 * the eye or beyond a side of the screen (half again as wide, for True
 * Widescreen's margins). */
int cine_actor_in_view(const struct CPUState *cpu,const int32_t c[3],int32_t radius,int32_t *depth) {
    CineMatrix v; read_matrix(VIEW,&v);
    double p[3];
    for(unsigned i=0;i<3;i++) p[i]=(v.m[i*3]*(double)c[0]+v.m[i*3+1]*(double)c[1]+v.m[i*3+2]*(double)c[2])/4096.0+v.t[i];
    if(depth) *depth=(int32_t)p[2];
    if(p[2]+radius<=0) return 0;
    /* The screen's half sides (OFX, OFY), half again as wide (True
     * Widescreen's margins); a sphere is out when its centre is further than
     * its radius beyond a side's plane. */
    double h=(double)(cpu->gte_ctrl[26]&0xffff),w=fabs((int32_t)cpu->gte_ctrl[24]/65536.0)*1.5,
           ht=fabs((int32_t)cpu->gte_ctrl[25]/65536.0)*1.05;
    if(h<=0 || w<=0 || ht<=0) return 1;
    if((fabs(p[0])*h-w*p[2])/sqrt(h*h+w*w)>radius) return 0;
    if((fabs(p[1])*h-ht*p[2])/sqrt(h*h+ht*ht)>radius) return 0;
    return 1;
}

/* A routine of the game, called from here; it returns into us. */
static void call(CPUState *cpu,uint32_t fn,uint32_t a0) {
    cpu->gpr[4]=a0; cpu->gpr[31]=RETURN; cpu->pc=0;
    psx_dispatch_call(cpu,fn,RETURN);
}

/* TEKKEN3_CINE_STATS=1: every 60 drawn frames, actors drawn a frame and the
 * host's microseconds a frame, skeletons (the solver) and drawing apart. */
static struct { unsigned frames,actors; uint64_t solve,draw; } stats;
static uint64_t host_micros(void) { return tekken3_host_ns()/1000u; }
static int stats_on(void) {
    static int on=-1;
    if(on<0) on=getenv("TEKKEN3_CINE_STATS")!=NULL;
    return on;
}

static uint32_t last_us; static unsigned last_drawn;
uint32_t cine_actors_last_cost(unsigned *drawn) { if(drawn) *drawn=last_drawn; return last_us; }
void cine_actors_draw(CPUState *cpu) {
    last_us=0; last_drawn=0;
    /* A frame the game does not draw (it is late: 0x800ADCA4 set, the
     * fighters skip 0x8003B4F8) keeps the ordering table of the last one,
     * not cleared: linked again, our packets would link to themselves and
     * stop the GPU's walk, everything nearer gone with them. */
    if(psx_mod_read_word(SKIP_DRAW)) return;
    int any=0;
    for(int i=0;i<CINE_ACTORS_MAX;i++) {
        if(!actors[i].active) continue;
        /* The source's model went (new fighter): ours with it. */
        if(psx_mod_read_word(MODELS+actors[i].source*4)!=actors[i].model) {
            LOG_INFO("actor %d dropped, P%u's model changed",i,actors[i].source+1);
            actors[i].active=0; continue;
        }
        any|=actors[i].posed && actors[i].shown;
    }
    if(!any) return;
    /* Free of emulated time unless TEKKEN3_CINE_CYCLES=real. */
    static int real_cycles=-1;
    if(real_cycles<0) { const char *e=getenv("TEKKEN3_CINE_CYCLES"); real_cycles=e && !strcmp(e,"real"); }
    int service=psx_in_device_service;
    uint64_t cycles0=0;
    if(!real_cycles) { psx_cyc_batch_flush(); cycles0=psx_cycle_count; psx_in_device_service=1; }
    CPUState saved=*cpu;
    uint32_t scratch[256];
    for(unsigned i=0;i<256;i++) scratch[i]=psx_mod_read_word(0x1f800000+i*4);
    uint32_t pause=psx_mod_read_word(PAUSE);
    psx_mod_write_word(PAUSE,1);
    uint64_t solve=0,draw=0; unsigned drawn=0;
    int timed=stats_on();
    uint64_t start=host_micros();
    for(int i=0;i<CINE_ACTORS_MAX;i++) {
        if(!actors[i].active || !actors[i].posed || !actors[i].shown) continue;
        uint32_t a=actors[i].actor;
        double r[9],at[3]={actors[i].place.x,actors[i].place.y,actors[i].place.z};
        yaw_matrix(actors[i].place.yaw,r);
        CineMatrix root;
        turn(r,&actors[i].pose.root,at,&root);
        uint64_t t0=timed?host_micros():0;
        write_matrix(a+ROOT,&root);
        for(unsigned b=0;b<CINE_BONES;b++) write_matrix(a+LOCALS+b*32,&actors[i].pose.local[b]);
        psx_mod_write_word(a,(uint32_t)actors[i].place.x);
        psx_mod_write_word(a+4,(uint32_t)actors[i].place.y);
        psx_mod_write_word(a+8,(uint32_t)actors[i].place.z);
        psx_mod_write_half(a+0x0e,(uint16_t)actors[i].place.yaw);
        call(cpu,SOLVE,a);
        uint64_t t1=timed?host_micros():0;
        tekken3_cine_actor_drawing=1;
        call(cpu,DRAW,a);
        tekken3_cine_actor_drawing=0;
        if(timed) { uint64_t t2=host_micros(); solve+=t1-t0; draw+=t2-t1; }
        drawn++;
    }
    psx_mod_write_word(PAUSE,pause);
    for(unsigned i=0;i<256;i++) psx_mod_write_word(0x1f800000+i*4,scratch[i]);
    *cpu=saved;                 /* registers, GTE, and the GTE / divider deadlines */
    if(!real_cycles) { psx_cyc_batch_flush(); psx_cycle_count=cycles0; psx_in_device_service=service; }
    last_us=(uint32_t)(host_micros()-start); last_drawn=drawn;
    if(timed) {
        stats.frames++; stats.actors+=drawn; stats.solve+=solve; stats.draw+=draw;
        if(stats.frames>=60) {
            LOG_INFO("stats: %.1f actors a frame, %.0f us skeletons + %.0f us drawing a frame (%.0f us an actor)",
                     (double)stats.actors/stats.frames,(double)stats.solve/stats.frames,(double)stats.draw/stats.frames,
                     stats.actors?(double)(stats.solve+stats.draw)/stats.actors:0.0);
            memset(&stats,0,sizeof stats);
        }
    }
}
/* The blocks are the state's after a load, or this launch's own when the state had none. The actors of a
 * cinematic that another launch was playing are not: its scene lives in host memory. */
static void after_state_load(Tekken3StateLoad load) {
    if(load==TEKKEN3_STATE_NO_VARIABLES) return;
    for(int i=0;i<CINE_ACTORS_MAX;i++) {
        actors[i].used=actors[i].actor && actors[i].packets;
        if(own_blocks[i].packets && own_blocks[i].packets==actors[i].packets) actors[i].capacity=own_blocks[i].capacity;
        if(!actors[i].used || load==TEKKEN3_STATE_OTHER_LAUNCH) actors[i].active=0;
    }
}
/* The blocks of the mod memory this module holds, which follow a loaded state (tekken3_state.h). A cinematic in progress is not kept. */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    tekken3_state_after(after_state_load);
    for(int i=0;i<CINE_ACTORS_MAX;i++) {
        static char names[CINE_ACTORS_MAX][3][32];
        static const char *const words[3]={"actor","packets","capacity"};
        for(int k=0;k<3;k++) snprintf(names[i][k],sizeof names[i][k],"cine_actors.%d.%s",i,words[k]);
        tekken3_state_keep_block(names[i][0],&actors[i].actor); tekken3_state_keep_block(names[i][1],&actors[i].packets);
        tekken3_state_keep(names[i][2],&actors[i].capacity,sizeof actors[i].capacity);
    }
}
