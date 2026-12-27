#include "psx_runtime.h"
#include "tekken3_game.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_state.h"
#include <stdio.h>
#include <string.h>
#include <math.h>
#include <stdlib.h>
#include "mod_plugins.h"
#include "gpu.h"
#include "tekken3_ttt1_assets.h"
#include "tekken3_ttt1_ps2_laser.h"
#include "tekken3_ttt1_ps2_weapons.h"
#include "tekken3_cine.h"
#include "tekken3_cine_props.h"
#include "tekken3_bent_quads.h"
#define LOG_MODULE "TTT1 renderer"
#include "tekken3_log.h"

extern void __real_func_80036CAC(CPUState *cpu);

/* Probe TEKKEN3_NATIVE_PROBE=<file>, NATIVE path only.
 *
 * For each call to the native vertex transformer during a fight, it records
 * the arguments, the GTE registers on entry (the matrix the engine really
 * projects with) and, on return, the whole scratchpad and the two permanent
 * caches. This is the ground truth on how the vertex slots are numbered,
 * which reading the code statically could not establish.
 *
 * It records NATIVE_PROBE_CALLS consecutive calls per pair of loaded models
 * (P1, P2), once the fight is set up, then stays silent. */
#define NATIVE_PROBE_CALLS 400u
static FILE *native_probe;
static void native_probe_record(CPUState *cpu, const uint32_t in[4],
                                const uint32_t gte_ctrl[32], const uint32_t gte_data[32],
                                int guest) {
    static int state=-1;
    static uint32_t key, seen, done_keys[8]; static unsigned ndone;
    if(state<0) {
        const char *path=getenv("TEKKEN3_NATIVE_PROBE");
        state=path && *path && (native_probe=fopen(path,"wb"))!=NULL;
    }
    if(!state) return;
    if(tekken3_screen()!=TEKKEN3_SCREEN_FIGHT) { seen=0; return; }
    uint32_t m1=psx_mod_read_word(TEKKEN3_MODELS), m2=psx_mod_read_word(TEKKEN3_MODELS + 4);
    if(!m1 || !m2) return;
    uint32_t k=psx_mod_read_word(m1+80)-m1+(psx_mod_read_word(m2+80)-m2)*65536u;
    for(unsigned i=0;i<ndone;i++) if(done_keys[i]==k) return;
    if(k!=key) { key=k; seen=0; }
    static unsigned skip; if(!skip){const char *e=getenv("TEKKEN3_NATIVE_PROBE_SKIP");skip=e&&*e?(unsigned)atoi(e):600;}
    if(++seen<skip) return;                      /* let the fight start */
    /* PROB: native path; PROG: the guest's arcade renderer (TTT1). */
    uint32_t hdr[8]={guest?0x474F5250u:0x424F5250u, seen, m1, m2, in[0], in[1], in[2], in[3]};
    fwrite(hdr,4,8,native_probe);
    fwrite(gte_ctrl,4,32,native_probe);
    fwrite(gte_data,4,32,native_probe);
    uint32_t buf[256];
    for(unsigned i=0;i<256;i++) buf[i]=psx_mod_read_word(0x1F800000u+i*4);
    fwrite(buf,4,256,native_probe);
    for(unsigned i=0;i<256;i++) buf[i]=psx_mod_read_word(0x8009BD4Cu+i*4);
    fwrite(buf,4,256,native_probe);
    for(unsigned i=0;i<256;i++) buf[i]=psx_mod_read_word(0x8009CD4Cu+i*4);
    fwrite(buf,4,256,native_probe);
    /* The arcade renderer's work area (vertex cache at 8009D550). */
    for(unsigned b=0;b<4;b++) {
        for(unsigned i=0;i<256;i++) buf[i]=psx_mod_read_word(0x8009D000u+b*1024+i*4);
        fwrite(buf,4,256,native_probe);
    }
    if(seen>=skip+NATIVE_PROBE_CALLS) {
        fflush(native_probe);
        /* A RAM + VRAM snapshot of the same fight, next to the probe file:
         * the costume's textures sit there exactly as the game uses them,
         * which the disc's TIMs do not give directly. */
        {
            char path[1024];
            snprintf(path,sizeof path,"%s.%u.ram",getenv("TEKKEN3_NATIVE_PROBE"),ndone);
            FILE *f=fopen(path,"wb");
            if(f) { for(uint32_t a=0;a<0x200000u;a+=4){uint32_t w=psx_mod_read_word(0x80000000u+a);fwrite(&w,4,1,f);} fclose(f); }
            snprintf(path,sizeof path,"%s.%u.vram",getenv("TEKKEN3_NATIVE_PROBE"),ndone);
            f=fopen(path,"wb");
            if(f) { for(int y=0;y<512;y++) for(int x=0;x<1024;x++){uint16_t p=gpu_vram_peek(x,y);fwrite(&p,2,1,f);} fclose(f); }
        }
        if(ndone<8) done_keys[ndone++]=k;
        LOG_INFO("probe: %u calls recorded for P1=%08X P2=%08X",
                NATIVE_PROBE_CALLS,m1,m2);
    }
    (void)cpu;
}


/* The visible laser beam (Devil / Angel). TTT1 draws it with its own effect
 * system; here, right after the guest's head (row 19), the beam computed by
 * the fight (tekken3_laser_beam) is brought into the head's frame, projected
 * with the head's GTE state (the same camera as the model), then emitted as a
 * GPU packet: additive mode, a wide halo then a thin core, as a gradient,
 * linked at the front of the ordering table (double-buffered as the game). */
static void project_beam(const uint32_t *ctrl,uint32_t actor,const int32_t w[3],double out[3]) {
    uint32_t bone=actor+0x8f4+2*68;
    double m[9],d[3],l[3],c[3];
    for(unsigned i=0;i<9;i++) m[i]=(int16_t)psx_mod_read_half(bone+i*2)/4096.0;
    for(unsigned i=0;i<3;i++) d[i]=w[i]-(double)(int32_t)psx_mod_read_word(bone+0x14+i*4);
    for(unsigned i=0;i<3;i++) l[i]=m[i]*d[0]+m[3+i]*d[1]+m[6+i]*d[2];          /* M^T (w - p) */
    int16_t r[9]={(int16_t)ctrl[0],(int16_t)(ctrl[0]>>16),(int16_t)ctrl[1],(int16_t)(ctrl[1]>>16),
                  (int16_t)ctrl[2],(int16_t)(ctrl[2]>>16),(int16_t)ctrl[3],(int16_t)(ctrl[3]>>16),(int16_t)ctrl[4]};
    for(unsigned i=0;i<3;i++) c[i]=(r[i*3]*l[0]+r[i*3+1]*l[1]+r[i*3+2]*l[2])/4096.0+(double)(int32_t)ctrl[5+i];
    double h=(double)(ctrl[26]&0xffff),z=c[2]<1?1:c[2];
    out[0]=(int32_t)ctrl[24]/65536.0+h*c[0]/z; out[1]=(int32_t)ctrl[25]/65536.0+h*c[1]/z; out[2]=c[2];
}
/* Sparks on the floor. The arcade (801171B8) starts one every 8 frames
 * where the beam's tip touches the floor (80118128, a little under the tip);
 * here, an additive burst of six trails that spread and fade out over
 * 8 frames, advanced on each game frame (the actor's frame counter). */
#define SPARKS 4
#define SPARK_LIFE 8
/* Born dead: at zero, four "living" sparks at (0,0,0), between the two
 * fighters, in the first fight after start-up (issue #86); they only age
 * with the actor's frame, which the cinematic engine holds: a star at the
 * bottom of the screen for the whole scene, and streaks across the screen
 * when the camera passed near the origin. */
static struct { int32_t x,y,z; int age; unsigned turn; } sparks[2][SPARKS]={[0 ... 1]={[0 ... SPARKS-1]={.age=SPARK_LIFE}}};
static void tick_sparks(unsigned p,const int32_t *tip) {
    static int last[2]={-1,-1}; static unsigned floor_frames[2];
    TEKKEN3_KEEP_HERE("renderer.sparks.floor_frames",floor_frames);
    TEKKEN3_KEEP_HERE("renderer.sparks.last",last);
    uint32_t actor=tekken3_actor(p);
    int frame=(int)psx_mod_read_half(actor+0x58);
    if(frame==last[p]) return;
    last[p]=frame;
    for(unsigned i=0;i<SPARKS;i++) if(sparks[p][i].age<SPARK_LIFE) sparks[p][i].age++;
    if(!tip) { floor_frames[p]=0; return; }
    if(floor_frames[p]++&7) return;
    for(unsigned i=0;i<SPARKS;i++) if(sparks[p][i].age>=SPARK_LIFE) {
        sparks[p][i].x=tip[0]; sparks[p][i].y=tip[1]; sparks[p][i].z=tip[2];
        sparks[p][i].age=0; sparks[p][i].turn=(unsigned)frame*0x2f1u;
        break;
    }
}
static void draw_sparks(const uint32_t *ctrl,uint32_t ot,unsigned p) {
    static uint32_t bufs[2][2];
    TEKKEN3_KEEP_BLOCKS_HERE("renderer.sparks.bufs",bufs);
    uint32_t *buf=bufs[p];
    enum { BYTES=4+4+SPARKS*6*32 };
    if(!buf[0]) { buf[0]=psx_mod_alloc_gpu_dma_memory(BYTES,16); buf[1]=psx_mod_alloc_gpu_dma_memory(BYTES,16); }
    if(!buf[0] || !buf[1]) return;
    uint32_t actor=tekken3_actor(p);
    uint32_t pkt=buf[(ot>>12)&1],o=pkt+4;
    psx_mod_write_word(o,0xE1000000u|(1u<<5)|(1u<<9)|(1u<<10)); o+=4;     /* additive */
    int any=0;
    #define XY(x,y) ((((uint32_t)(int32_t)(y))&0xffff)<<16|(((uint32_t)(int32_t)(x))&0xffff))
    for(unsigned i=0;i<SPARKS;i++) {
        int t=sparks[p][i].age;
        if(t>=SPARK_LIFE) continue;
        double fade=(SPARK_LIFE-t)/(double)SPARK_LIFE;
        uint32_t hot=(uint32_t)(0x50*fade)<<16|(uint32_t)(0xE0*fade)<<8|(uint32_t)(0xFF*fade);   /* BGR */
        uint32_t cold=(uint32_t)(0x08*fade)<<16|(uint32_t)(0x30*fade)<<8|(uint32_t)(0x70*fade);
        for(unsigned k=0;k<6;k++) {
            double a=(sparks[p][i].turn%360+k*60)*(3.141592653589793/180);
            double r0=20+25.0*t,r1=90+55.0*t,rise=0.6+0.15*(k&1);
            double dx=cos(a),dz=sin(a);
            int32_t w0[3]={(int32_t)(sparks[p][i].x+dx*r0),(int32_t)(sparks[p][i].y-rise*r0),(int32_t)(sparks[p][i].z+dz*r0)};
            int32_t w1[3]={(int32_t)(sparks[p][i].x+dx*r1),(int32_t)(sparks[p][i].y-rise*r1),(int32_t)(sparks[p][i].z+dz*r1)};
            double a2[3],b2[3];
            project_beam(ctrl,actor,w0,a2); project_beam(ctrl,actor,w1,b2);
            if(a2[2]<=0 || b2[2]<=0) continue;
            double ex=b2[0]-a2[0],ey=b2[1]-a2[1],len=sqrt(ex*ex+ey*ey);
            if(len<1) continue;
            double px=-ey/len*2.5,py=ex/len*2.5;
            psx_mod_write_word(o,0x3A000000u|hot);  psx_mod_write_word(o+4,XY(a2[0]+px,a2[1]+py));
            psx_mod_write_word(o+8,hot);            psx_mod_write_word(o+12,XY(a2[0]-px,a2[1]-py));
            psx_mod_write_word(o+16,cold);          psx_mod_write_word(o+20,XY(b2[0]+px*0.3,b2[1]+py*0.3));
            psx_mod_write_word(o+24,cold);          psx_mod_write_word(o+28,XY(b2[0]-px*0.3,b2[1]-py*0.3));
            o+=32; any=1;
        }
    }
    #undef XY
    if(!any) return;
    uint32_t words=(o-pkt-4)/4, slot=ot+4;
    psx_mod_write_word(pkt,(psx_mod_read_word(slot)&0xffffffu)|(words<<24));
    psx_mod_write_word(slot,pkt&0xffffffu);
}
/* The PS2's beam (TTT PS2, measured on PCSX2): the orb
 * at the start, image t on the t-th frame of the active window (t = 0..14),
 * a square of 900 units facing the camera, not faded; then the beam cut into
 * N = floor(length / 500) equal segments (none under 500), each a whole
 * 64 x 32 image, U from the tip (0) to the start (1): from the tip, B[c],
 * then A[c - 2] and A[c] in turn (A[c + 1] for the ninth), c = (t + 3) mod 7
 * (the PS2's frame counter, B6 on t = 3). Each quad faces the camera, centred
 * w / 6 under the beam. Kept from the arcade's: the width (50 + 100 f, a
 * design choice) and the fade on the vertex colour (0x80 x f). All additive,
 * in one packet, the orb first. Returns 0 to draw the arcade's beam. */
static int draw_ps2_laser(const uint32_t *ctrl,uint32_t ot,unsigned p,const int32_t *v,int fade) {
    const Tekken3Ps2LaserImage *img;
    uint32_t pkt;
    int32_t s[3];
    if(!tekken3_ps2_effects_on()) return 0;                 /* off or no pack: nothing called */
    int age=tekken3_laser_age(p,s);
    if(age<0 || !tekken3_ps2_laser_frame(p,(ot>>12)&1,&img,&pkt)) return 0;
    uint32_t actor=tekken3_actor(p),o=pkt+4;
    double h=(double)(ctrl[26]&0xffff);
    enum { MOST=(TEKKEN3_PS2_LASER_PACKET_BYTES-4)/36-1 };              /* segments after the orb */
    #define XY(x,y) ((((uint32_t)(int32_t)lround(y))&0xffff)<<16|(((uint32_t)(int32_t)lround(x))&0xffff))
    #define QUAD(color,m,w,hgt,x0,y0,x1,y1,x2,y2,x3,y3) do { \
        psx_mod_write_word(o,0x2E000000u|(color)); \
        psx_mod_write_word(o+4,XY(x0,y0)); psx_mod_write_word(o+8,(uint32_t)(m).clut<<16|(uint32_t)(m).v<<8|(m).u); \
        psx_mod_write_word(o+12,XY(x1,y1)); psx_mod_write_word(o+16,(uint32_t)(m).tpage<<16|(uint32_t)(m).v<<8|((m).u+(w))); \
        psx_mod_write_word(o+20,XY(x2,y2)); psx_mod_write_word(o+24,(uint32_t)((m).v+(hgt))<<8|(m).u); \
        psx_mod_write_word(o+28,XY(x3,y3)); psx_mod_write_word(o+32,(uint32_t)((m).v+(hgt))<<8|((m).u+(w))); \
        o+=36; } while(0)
    if(age<TEKKEN3_PS2_LASER_ORBS) {
        double c[3];
        project_beam(ctrl,actor,s,c);
        if(c[2]>0) {
            double r=450*h/c[2];
            QUAD(0x808080u,img[age],63,63,c[0]-r,c[1]-r,c[0]+r,c[1]-r,c[0]-r,c[1]+r,c[0]+r,c[1]+r);
        }
    }
    if(v) {
        double dx=v[3]-v[0],dy=v[4]-v[1],dz=v[5]-v[2],length=sqrt(dx*dx+dy*dy+dz*dz);
        int n=(int)(length/500);
        if(n>MOST) n=MOST;
        double f=fade/4096.0,world=50+100*f,drop=world/6;
        unsigned g=(unsigned)(0x80*f);
        uint32_t color=g<<16|g<<8|g;
        int c=(age+3)%7;
        for(int i=0;i<n;i++) {                                    /* i from the tip */
            int32_t tip[3],start[3];
            for(unsigned k=0;k<3;k++) {
                tip[k]=(int32_t)(v[3+k]-(v[3+k]-v[k])*i/(double)n);
                start[k]=(int32_t)(v[3+k]-(v[3+k]-v[k])*(i+1)/(double)n);
            }
            tip[1]+=(int32_t)drop; start[1]+=(int32_t)drop;      /* T3: +y is down */
            double a[3],b[3];
            project_beam(ctrl,actor,tip,a); project_beam(ctrl,actor,start,b);
            if(a[2]<=0 || b[2]<=0) continue;
            double ex=b[0]-a[0],ey=b[1]-a[1],len=sqrt(ex*ex+ey*ey);
            if(len<1) continue;
            double px=-ey/len,py=ex/len,wa=0.5*world*h/a[2],wb=0.5*world*h/b[2];
            int k=i==0?TEKKEN3_PS2_LASER_B+c:TEKKEN3_PS2_LASER_A+(i==8?(c+1)%7:i&1?(c+5)%7:c);
            QUAD(color,img[k],63,31,a[0]-px*wa,a[1]-py*wa,b[0]-px*wb,b[1]-py*wb,
                 a[0]+px*wa,a[1]+py*wa,b[0]+px*wb,b[1]+py*wb);
        }
    }
    #undef QUAD
    #undef XY
    if(o==pkt+4) return 1;
    uint32_t words=(o-pkt-4)/4, slot=ot+4;                                  /* near the front */
    psx_mod_write_word(pkt,(psx_mod_read_word(slot)&0xffffffu)|(words<<24));
    psx_mod_write_word(slot,pkt&0xffffffu);
    return 1;
}
/* A DR character's own laser (tekken3_dr_laser_frame), as DR draws Devil
 * Jin's 1+2 (GE dumps of 2026-10-29): the star, one of 28 images a frame,
 * square on the beam's start, 1200 units wide: beside the head as DR's (its
 * glow is about 1.5 heads; filmed against DR at 720, 1200 and 1440; TEKKEN3_DR_LASER_STAR
 * for the bench, half the side); DR shows it 8
 * frames before the beam, so the beam's first frame takes star 8. The ribbon:
 * equal segments of about 485 units (DR: one each 512 of its units, 2 to 17
 * as the beam grows), each one whole 32 x 16 image, the same image for the
 * whole beam, the next one each frame (the first frame takes image 1), a
 * width in the world, thinner to the tip as DR's, no drop under the line.
 * DR's is 11 pixels of 272 at the head, but the PSP's filtering spreads its
 * two bright rows of 16: WIDTH gives ours the same look beside the head
 * (TEKKEN3_DR_LASER_WIDTH for the bench). Vertex colour 0x80 on the star, 0x80 x the fade on
 * the ribbon; additive, one packet, the star first. 0: not a DR laser. */
static int draw_dr_laser(const uint32_t *ctrl,uint32_t ot,unsigned p,const int32_t *v,int fade) {
    const Tekken3Ps2LaserImage *img;
    uint32_t pkt;
    int32_t s[3];
    int age=tekken3_laser_age(p,s);
    if(age<0 || !tekken3_dr_laser_frame(p,(ot>>12)&1,&img,&pkt)) return 0;
    enum { LEAD=8, STAR=600, SEGMENT=485, WIDTH=330, MOST=(TEKKEN3_PS2_LASER_PACKET_BYTES-4)/36-1 };
    uint32_t actor=tekken3_actor(p),o=pkt+4;
    double h=(double)(ctrl[26]&0xffff);
    #define XY(x,y) ((((uint32_t)(int32_t)lround(y))&0xffff)<<16|(((uint32_t)(int32_t)lround(x))&0xffff))
    #define QUAD(color,m,w,hgt,x0,y0,x1,y1,x2,y2,x3,y3) do { \
        psx_mod_write_word(o,0x2E000000u|(color)); \
        psx_mod_write_word(o+4,XY(x0,y0)); psx_mod_write_word(o+8,(uint32_t)(m).clut<<16|(uint32_t)(m).v<<8|(m).u); \
        psx_mod_write_word(o+12,XY(x1,y1)); psx_mod_write_word(o+16,(uint32_t)(m).tpage<<16|(uint32_t)(m).v<<8|((m).u+(w))); \
        psx_mod_write_word(o+20,XY(x2,y2)); psx_mod_write_word(o+24,(uint32_t)((m).v+(hgt))<<8|(m).u); \
        psx_mod_write_word(o+28,XY(x3,y3)); psx_mod_write_word(o+32,(uint32_t)((m).v+(hgt))<<8|((m).u+(w))); \
        o+=36; } while(0)
    if(age+LEAD<TEKKEN3_DR_LASER_STARS) {
        static double half=-1;
        if(half<0) { const char *e=getenv("TEKKEN3_DR_LASER_STAR"); half=e && atof(e)>0?atof(e):STAR; }
        double c[3];
        project_beam(ctrl,actor,s,c);
        if(c[2]>0) {
            double r=half*h/c[2];
            QUAD(0x808080u,img[age+LEAD],31,31,c[0]-r,c[1]-r,c[0]+r,c[1]-r,c[0]-r,c[1]+r,c[0]+r,c[1]+r);
        }
    }
    if(v) {
        static double width=-1;
        if(width<0) { const char *e=getenv("TEKKEN3_DR_LASER_WIDTH"); width=e && atof(e)>0?atof(e):WIDTH; }
        unsigned g=(unsigned)(0x80*(fade/4096.0));
        uint32_t color=g<<16|g<<8|g;
        const Tekken3Ps2LaserImage *m=&img[TEKKEN3_DR_LASER_RIBBON+(age+1)%8];
        double dx=v[3]-v[0],dy=v[4]-v[1],dz=v[5]-v[2],length=sqrt(dx*dx+dy*dy+dz*dz);
        int n=(int)(length/SEGMENT);
        if(n<1) n=1;
        if(n>MOST) n=MOST;
        for(int i=0;i<n;i++) {                                    /* i from the start */
            int32_t a3[3],b3[3];
            for(unsigned k=0;k<3;k++) {
                a3[k]=(int32_t)(v[k]+(v[3+k]-v[k])*i/(double)n);
                b3[k]=(int32_t)(v[k]+(v[3+k]-v[k])*(i+1)/(double)n);
            }
            double a[3],b[3];
            project_beam(ctrl,actor,a3,a); project_beam(ctrl,actor,b3,b);
            if(a[2]<=0 || b[2]<=0) continue;
            double ex=b[0]-a[0],ey=b[1]-a[1],len=sqrt(ex*ex+ey*ey);
            if(len<1) continue;
            double px=-ey/len,py=ex/len,wa=0.5*width*h/a[2],wb=0.5*width*h/b[2];
            QUAD(color,*m,31,15,a[0]-px*wa,a[1]-py*wa,b[0]-px*wb,b[1]-py*wb,a[0]+px*wa,a[1]+py*wa,b[0]+px*wb,b[1]+py*wb);
        }
    }
    #undef QUAD
    #undef XY
    if(o==pkt+4) return 1;
    uint32_t words=(o-pkt-4)/4, slot=ot+4;
    psx_mod_write_word(pkt,(psx_mod_read_word(slot)&0xffffffu)|(words<<24));
    psx_mod_write_word(slot,pkt&0xffffffu);
    return 1;
}
static void draw_laser_beam(const uint32_t *ctrl,uint32_t ot,unsigned p) {
    int32_t v[6];
    int fade=0,beam=tekken3_laser_beam(p,v,&fade);
    tick_sparks(p,beam && v[4]==0?v+3:NULL);
    draw_sparks(ctrl,ot,p);
    if(draw_dr_laser(ctrl,ot,p,beam?v:NULL,fade)) return;
    if(draw_ps2_laser(ctrl,ot,p,beam?v:NULL,fade)) return;
    if(!beam) return;
    /* One packet per player and per buffer: both beams can start in the
     * same frame. */
    static uint32_t bufs[2][2];
    TEKKEN3_KEEP_BLOCKS_HERE("renderer.beam.bufs",bufs);
    uint32_t *buf=bufs[p];
    if(!buf[0]) { buf[0]=psx_mod_alloc_gpu_dma_memory(128,16); buf[1]=psx_mod_alloc_gpu_dma_memory(128,16); }
    if(!buf[0] || !buf[1]) return;
    uint32_t actor=tekken3_actor(p);
    double a[3],b[3];
    project_beam(ctrl,actor,v,a); project_beam(ctrl,actor,v+3,b);
    if(a[2]<=0 || b[2]<=0) return;
    double dx=b[0]-a[0],dy=b[1]-a[1],len=sqrt(dx*dx+dy*dy);
    if(len<1) return;
    double px=-dy/len,py=dx/len;
    uint32_t pkt=buf[(ot>>12)&1],o=pkt+4;
    #define XY(x,y) ((((uint32_t)(int32_t)(y))&0xffff)<<16|(((uint32_t)(int32_t)(x))&0xffff))
    psx_mod_write_word(o,0xE1000000u|(1u<<5)|(1u<<9)|(1u<<10)); o+=4;     /* additive */
    /* The arcade's sprite (80124A8C / 80124BDC): an additive textured quad, a band of
     * 16 texels (1 3 5 ... 15 15 ... 3 1) whose palette is a linear grey (8 to 131;
     * modulation /128), tinted by the polygon's colour (255, 255, 0) x fade / 4096.
     * Width: 50 + 100 f world units, divided by the depth. Two gradient quads
     * (edge -> centre -> edge) stand in for the band. */
    double f=fade/4096.0,world=50+100*f,h=(double)(ctrl[26]&0xffff);
    double wa=0.5*world*h/a[2],wb=0.5*world*h/b[2];
    unsigned edge=(unsigned)(255*f*16/128),mid=(unsigned)(255*f*131/128);
    if(edge>255)edge=255;
    if(mid>255)mid=255;
    uint32_t ce=edge<<8|edge,cm=mid<<8|mid;                                /* BGR: blue 0 */
    for(int side=-1;side<=1;side+=2) {
        psx_mod_write_word(o,0x3A000000u|ce);  psx_mod_write_word(o+4,XY(a[0]+side*px*wa,a[1]+side*py*wa));
        psx_mod_write_word(o+8,ce);            psx_mod_write_word(o+12,XY(b[0]+side*px*wb,b[1]+side*py*wb));
        psx_mod_write_word(o+16,cm);           psx_mod_write_word(o+20,XY(a[0],a[1]));
        psx_mod_write_word(o+24,cm);           psx_mod_write_word(o+28,XY(b[0],b[1]));
        o+=32;
    }
    #undef XY
    uint32_t words=(o-pkt-4)/4, slot=ot+4;                                  /* near the front */
    psx_mod_write_word(pkt,(psx_mod_read_word(slot)&0xffffffu)|(words<<24));
    psx_mod_write_word(slot,pkt&0xffffffu);
}

/* Unknown's energy blade on Yoshimitsu's and Kunimitsu's movesets.
 * TTT1 (0x80103064, body 0x21 only) draws it with its trail system: four
 * points in the frame of a hand node (hilt x3 then tip), projected, then
 * additive quads on either side of the hilt -> tip line, screen width
 * 1200 / z, colour 0xC04040 on a gradient texture (bright in the middle,
 * black at the edge). The tip grows by 0x20 per frame up to 0x100 (counter
 * 0x80243610 + 2 * player).
 *   Yoshimitsu (moveset 4): node 5 (+0xD98, TTT1 row 20 -> T3 bone 10),
 *     hilt (60, -30, 70), tip z = 20 + counter * 950 / 256;
 *   Kunimitsu (moveset 26): node 3 (+0xC58, TTT1 row 16 -> T3 bone 6),
 *     hilt (60, 30, -80), tip z = -20 - counter * 490 / 256.
 * The TTT1 rows map to T3 bones as the model's do (convert.py: S2T, P2R,
 * PART_BONE), whose bone frames are TTT1's. */
/* The blade's hilt (TTT1 0x801042B0, tools/ttt1/hilt.py): 16 points in the
 * hand's frame, 14 opaque textured quads (0x2C) from Unknown's sheet, back
 * faces culled as in the arcade, each at entry (z0 + z3) / 2 of the ordering
 * table with z = SZ >> 5, the native renderer's rule (0x8003739C): the hilt
 * sorts with the hand that holds it. */
enum { HILT_QUADS=14, HILT_POINTS=16, STICK_QUADS=18, STICK_POINTS=20, MESH_POINTS=96,
       TAIL_SEGMENTS=4, TAIL_QUADS=80 };
/* Points in a frame (rotation rows r, origin t, world units), opaque textured quads: the hilt,
 * Mokujin's sword, Tetsujin's tail. */
/* The colour T3 gives a body vertex of normal n (rows r: local to world), as the fighters' renderer
 * (0x800361A8, NCCT with the stage's light): IR = max(0, light_matrix . n) (0x8009E5A0, world rows:
 * the stage light, the hit light, the light from above), then the GTE's back colour plus its colour
 * matrix times IR, times fighter_rgbc (0x800ADE1C). Back colour and colour matrix: the GTE's own, as
 * the body was just drawn with them. */
static uint32_t body_light(const uint32_t *ctrl,const double r[9],const int16_t n[3]) {
    double w[3],ir[3];
    for(unsigned i=0;i<3;i++) w[i]=(r[i*3]*n[0]+r[i*3+1]*n[1]+r[i*3+2]*n[2])/4096.0;
    for(unsigned j=0;j<3;j++) {
        double d=0;
        for(unsigned k=0;k<3;k++) d+=(int16_t)psx_mod_read_half(TEKKEN3_LIGHT_MATRIX+(j*3+k)*2)*w[k];
        ir[j]=d<0?0:d>32767?32767:d;
    }
    int16_t c[9]={(int16_t)ctrl[16],(int16_t)(ctrl[16]>>16),(int16_t)ctrl[17],(int16_t)(ctrl[17]>>16),
                  (int16_t)ctrl[18],(int16_t)(ctrl[18]>>16),(int16_t)ctrl[19],(int16_t)(ctrl[19]>>16),(int16_t)ctrl[20]};
    uint32_t rgbc=psx_mod_read_word(0x800ade1cu),out=0;
    for(unsigned i=0;i<3;i++) {
        double v=(int32_t)ctrl[13+i]+(c[i*3]*ir[0]+c[i*3+1]*ir[1]+c[i*3+2]*ir[2])/4096.0;
        v=v<0?0:v>32767?32767:v;
        double x=((rgbc>>(8*i))&255)*v/4096.0;
        out|=(uint32_t)(x>255?255:x)<<(8*i);
    }
    return out;
}
/* `normal` given (4096 = 1, one per point): lit as the body, Gouraud quads 0x3C (52 bytes each);
 * NULL: flat 0x2C at 0x808080 (40 bytes each). */
static void draw_quad_mesh_at(const uint32_t *ctrl,uint32_t ot,unsigned p,const double r[9],const int32_t t[3],
                              const int16_t (*point)[3],unsigned points,const unsigned char (*corner)[4],
                              uint32_t (*words)[4],unsigned quads,uint32_t *buf,const int16_t (*normal)[3]) {
    const unsigned size=normal?52:40;
    if(!buf[0]) { buf[0]=psx_mod_alloc_gpu_dma_memory(quads*size,16); buf[1]=psx_mod_alloc_gpu_dma_memory(quads*size,16); }
    if(!buf[0] || !buf[1] || points>MESH_POINTS) return;
    uint32_t actor=tekken3_actor(p);
    double s[MESH_POINTS][3]; uint32_t lit[MESH_POINTS];
    for(unsigned k=0;k<points;k++) {
        const int16_t *l=point[k]; int32_t w[3];
        for(unsigned i=0;i<3;i++)
            w[i]=t[i]+(int32_t)(r[i*3]*l[0]+r[i*3+1]*l[1]+r[i*3+2]*l[2]);
        project_beam(ctrl,actor,w,s[k]);
        if(normal) lit[k]=body_light(ctrl,r,normal[k]);
    }
    uint32_t pkt=buf[(ot>>12)&1];
    for(unsigned q=0;q<quads;q++,pkt+=size) {
        const double *a=s[corner[q][0]],*b=s[corner[q][1]],*c=s[corner[q][2]],*d=s[corner[q][3]];
        if(a[2]<=0 || b[2]<=0 || c[2]<=0 || d[2]<=0) continue;
        int32_t x[4]={(int32_t)a[0],(int32_t)b[0],(int32_t)c[0],(int32_t)d[0]};
        int32_t y[4]={(int32_t)a[1],(int32_t)b[1],(int32_t)c[1],(int32_t)d[1]};
        /* le test de 0x801042B0 : (p2 - p0) x (p1 - p2) > 0 */
        if((int64_t)(x[2]-x[0])*(y[1]-y[2])-(int64_t)(y[2]-y[0])*(x[1]-x[2])<=0) continue;
        unsigned z=((((unsigned)a[2]>>5)+((unsigned)d[2]>>5))>>1)&0x3ff;
        if(normal) {
            for(unsigned k=0;k<4;k++) {
                psx_mod_write_word(pkt+4+k*12,(k?0:0x3C000000u)|lit[corner[q][k]]);
                psx_mod_write_word(pkt+8+k*12,((uint32_t)y[k]&0xffff)<<16|((uint32_t)x[k]&0xffff));
                psx_mod_write_word(pkt+12+k*12,words[q][k]);
            }
        } else {
            psx_mod_write_word(pkt+4,0x2C000000u|0x808080u);
            for(unsigned k=0;k<4;k++) {
                psx_mod_write_word(pkt+8+k*8,((uint32_t)y[k]&0xffff)<<16|((uint32_t)x[k]&0xffff));
                psx_mod_write_word(pkt+12+k*8,words[q][k]);
            }
        }
        uint32_t slot=ot+z*4;
        psx_mod_write_word(pkt,(psx_mod_read_word(slot)&0xffffffu)|((normal?12u:9u)<<24));
        psx_mod_write_word(slot,pkt&0xffffffu);
    }
}
/* Points in a bone's frame. */
static void draw_quad_mesh(const uint32_t *ctrl,uint32_t ot,unsigned p,unsigned bone,const int16_t (*point)[3],
                           unsigned points,const unsigned char (*corner)[4],uint32_t (*words)[4],unsigned quads,
                           uint32_t *buf) {
    uint32_t m=tekken3_actor(p)+TEKKEN3_ACTOR_BONES+bone*TEKKEN3_BONE_SIZE;
    double r[9]; int32_t t[3];
    for(unsigned i=0;i<9;i++) r[i]=(int16_t)psx_mod_read_half(m+i*2)/4096.0;
    for(unsigned i=0;i<3;i++) t[i]=(int32_t)psx_mod_read_word(m+0x14+i*4);
    draw_quad_mesh_at(ctrl,ot,p,r,t,point,points,corner,words,quads,buf,NULL);
}
/* Tetsujin's and Kinjin's tail on Roger's and Alex's moves (tools/ttt1/tail.py): the mod moves the
 * chain (one step per new frame: the order table's buffer alternates) and gives each segment's
 * frame; drawn after the head like the weapons. */
static void draw_tail(const uint32_t *ctrl,uint32_t ot,unsigned p) {
    int n=tekken3_ttt1_tail(p,(ot>>12)&1);
    static uint32_t bufs[2][TAIL_SEGMENTS][2];
    TEKKEN3_KEEP_BLOCKS_HERE("renderer.tail.bufs",bufs);
    static int flat=-1;    /* TEKKEN3_TAIL_FLAT=1: unlit at 0x808080, as before (benches: the before) */
    if(flat<0) { const char *e=getenv("TEKKEN3_TAIL_FLAT"); flat=e && *e=='1'; }
    for(int s=0;s<n && s<TAIL_SEGMENTS;s++) {
        double r[9]; int32_t t[3]; unsigned count; const int16_t (*point)[3]; const unsigned char (*corner)[4];
        const int16_t (*normal)[3];
        uint32_t words[TAIL_QUADS][4];
        int quads=tekken3_ttt1_tail_segment(p,(unsigned)s,r,t,&count,&point,&corner,words,&normal);
        if(quads<=0 || quads>TAIL_QUADS) continue;
        uint32_t *buf=bufs[p][s];
        if(!buf[0]) { buf[0]=psx_mod_alloc_gpu_dma_memory(TAIL_QUADS*52,16); buf[1]=psx_mod_alloc_gpu_dma_memory(TAIL_QUADS*52,16); }
        draw_quad_mesh_at(ctrl,ot,p,r,t,point,count,corner,words,(unsigned)quads,buf,flat?NULL:normal);
    }
}
static void draw_hilt(const uint32_t *ctrl,uint32_t ot,unsigned p,unsigned moveset) {
    unsigned bone; const int16_t (*point)[3]; const unsigned char (*corner)[4]; uint32_t words[HILT_QUADS][4];
    if(tekken3_ttt1_hilt(p,moveset,&bone,&point,&corner,words)!=HILT_QUADS) return;
    static uint32_t bufs[2][2];
    TEKKEN3_KEEP_BLOCKS_HERE("renderer.hilt.bufs",bufs);
    draw_quad_mesh(ctrl,ot,p,bone,point,HILT_POINTS,corner,words,HILT_QUADS,bufs[p]);
}
/* Body 15's weapon, on its TTT1 model (tools/ttt1/stick.py): Mokujin's wooden sword on Yoshimitsu's
 * moves (F32 E5), Tetsujin's and Kinjin's sword and dagger on Yoshimitsu's and Kunimitsu's (B177).
 * TTT1 0x80193BC4 / 0x80193E3C as the routine at 0x80103940 draws the sword, 0x80193C64 /
 * 0x80193F14 as the one at 0x80103E18 draws the dagger, the hilt's way. */
static void draw_stick(const uint32_t *ctrl,uint32_t ot,unsigned p) {
    unsigned bone,count; const int16_t (*point)[3]; const unsigned char (*corner)[4]; uint32_t words[STICK_QUADS][4];
    int quads=tekken3_ttt1_stick(p,&bone,&count,&point,&corner,words);
    if(quads<=0 || quads>STICK_QUADS || count>MESH_POINTS) return;
    static uint32_t bufs[2][2];
    TEKKEN3_KEEP_BLOCKS_HERE("renderer.stick.bufs",bufs);
    draw_quad_mesh(ctrl,ot,p,bone,point,count,corner,words,(unsigned)quads,bufs[p]);
}

/* Unknown's own PS2 weapon under PS2 EFFECTS: the
 * katana or the dagger of TTT PS2 in place of the energy blade and its hilt
 * (src/tekken3_ttt1_ps2_weapons.c), points in the frame of the hand bone like
 * the hilt's. Both faces drawn (the rebuilt rings have no outside), each
 * polygon at the table entry of its corners' mean SZ >> 5, the hilt's rule;
 * the additive pass (the purple glow, ABR 1) linked first, so that at one
 * entry it is drawn after the opaque polygon under it. 0: not drawn. */
static int draw_ps2_weapon(const uint32_t *ctrl,uint32_t ot,unsigned p,unsigned moveset) {
    const Tekken3Ps2Weapon *wp;
    uint32_t pkt;
    if(!tekken3_ps2_effects_on() || !tekken3_ps2_weapon_frame(p,moveset,(ot>>12)&1,&wp,&pkt)) return 0;
    uint32_t actor=tekken3_actor(p),m=actor+TEKKEN3_ACTOR_BONES+wp->bone*TEKKEN3_BONE_SIZE;
    double r[9],s[TEKKEN3_PS2_WEAPON_POINTS][3];
    for(unsigned i=0;i<9;i++) r[i]=(int16_t)psx_mod_read_half(m+i*2)/4096.0;
    for(unsigned k=0;k<wp->points;k++) {
        const int16_t *l=wp->point[k]; int32_t w[3];
        for(unsigned i=0;i<3;i++)
            w[i]=(int32_t)psx_mod_read_word(m+0x14+i*4)+(int32_t)(r[i*3]*l[0]+r[i*3+1]*l[1]+r[i*3+2]*l[2]);
        project_beam(ctrl,actor,w,s[k]);
    }
    uint32_t o=pkt;
    for(unsigned pass=0;pass<2;pass++)
        for(unsigned q=0;q<wp->polygons;q++) {
            const Tekken3Ps2WeaponPolygon *g=&wp->polygon[q];
            if(g->additive!=(pass==0)) continue;
            unsigned n=g->corners,zsum=0; int behind=0;
            for(unsigned k=0;k<n;k++) {
                const double *c=s[g->point[k]];
                if(c[2]<=0) behind=1; else zsum+=(unsigned)c[2]>>5;
            }
            if(behind) continue;
            unsigned z=(zsum/n)&0x3ff;
            psx_mod_write_word(o+4,(n==4?0x2C000000u:0x24000000u)|(g->additive?0x02000000u:0)|0x808080u);
            for(unsigned k=0;k<n;k++) {
                const double *c=s[g->point[k]];
                psx_mod_write_word(o+8+k*8,((uint32_t)(int32_t)c[1]&0xffff)<<16|((uint32_t)(int32_t)c[0]&0xffff));
                psx_mod_write_word(o+12+k*8,g->uv[k]);
            }
            uint32_t slot=ot+z*4,words=1+2*n;
            psx_mod_write_word(o,(psx_mod_read_word(slot)&0xffffffu)|(words<<24));
            psx_mod_write_word(slot,o&0xffffffu);
            o+=40;
        }
    return 1;
}

static void draw_blade(const uint32_t *ctrl,uint32_t ot,unsigned p) {
    static unsigned grow[2],last[2];
    TEKKEN3_KEEP_HERE("renderer.blade.grow",grow);
    TEKKEN3_KEEP_HERE("renderer.blade.last",last);
    unsigned moveset=tekken3_guest_switches_on_button(p)?tekken3_guest_moveset(p):0;
    if(moveset!=last[p]) { last[p]=moveset; grow[p]=0; }
    if(moveset!=4 && moveset!=26) return;
    if(draw_ps2_weapon(ctrl,ot,p,moveset)) return;
    draw_hilt(ctrl,ot,p,moveset);
    if(grow[p]<0x100) grow[p]+=0x20;
    int yoshimitsu=moveset==4;
    unsigned bone=yoshimitsu?10:6;
    double hilt[3]={60,yoshimitsu?-30:30,yoshimitsu?70:-80},tip[3]={hilt[0],hilt[1],
        yoshimitsu?20+grow[p]*950/256.0:-20-grow[p]*490/256.0};
    static uint32_t bufs[2][2];
    TEKKEN3_KEEP_BLOCKS_HERE("renderer.blade.bufs",bufs);
    uint32_t *buf=bufs[p];
    if(!buf[0]) { buf[0]=psx_mod_alloc_gpu_dma_memory(160,16); buf[1]=psx_mod_alloc_gpu_dma_memory(160,16); }
    if(!buf[0] || !buf[1]) return;
    uint32_t actor=tekken3_actor(p),m=actor+TEKKEN3_ACTOR_BONES+bone*TEKKEN3_BONE_SIZE;
    double r[9];int32_t w[2][3];
    for(unsigned i=0;i<9;i++) r[i]=(int16_t)psx_mod_read_half(m+i*2)/4096.0;
    for(unsigned k=0;k<2;k++) {
        const double *l=k?tip:hilt;
        for(unsigned i=0;i<3;i++)
            w[k][i]=(int32_t)psx_mod_read_word(m+0x14+i*4)+(int32_t)(r[i*3]*l[0]+r[i*3+1]*l[1]+r[i*3+2]*l[2]);
    }
    double a[3],b[3];
    project_beam(ctrl,actor,w[0],a); project_beam(ctrl,actor,w[1],b);
    if(a[2]<=0 || b[2]<=0) return;
    double dx=b[0]-a[0],dy=b[1]-a[1],len=sqrt(dx*dx+dy*dy);
    if(len<1) return;
    dx/=len; dy/=len;
    /* Half width: 60 units at the hilt's depth (TTT1: about 7.5 pixels
     * for a blade of 900 units at 105 pixels). */
    double h=(double)(ctrl[26]&0xffff),half=h*60/a[2];
    if(half<1) half=1;
    double px=-dy*half,py=dx*half;
    uint32_t pkt=buf[(ot>>12)&1],o=pkt+4;
    #define XY(x,y) ((((uint32_t)(int32_t)(y))&0xffff)<<16|(((uint32_t)(int32_t)(x))&0xffff))
    psx_mod_write_word(o,0xE1000000u|(1u<<5)|(1u<<9)|(1u<<10)); o+=4;     /* additive */
    const uint32_t core=0xFF8080u,edge=0;                                     /* BGR: 2 x 0xC04040 */
    for(int side=-1;side<=1;side+=2) {
        /* rounded end behind the hilt, then the blade up to the tip */
        double ex=px*side,ey=py*side;
        psx_mod_write_word(o,0x3A000000u|core); psx_mod_write_word(o+4,XY(a[0]-dx*half,a[1]-dy*half));
        psx_mod_write_word(o+8,edge);            psx_mod_write_word(o+12,XY(a[0]-dx*half+ex,a[1]-dy*half+ey));
        psx_mod_write_word(o+16,core);           psx_mod_write_word(o+20,XY(a[0],a[1]));
        psx_mod_write_word(o+24,edge);           psx_mod_write_word(o+28,XY(a[0]+ex,a[1]+ey));
        o+=32;
        psx_mod_write_word(o,0x3A000000u|core); psx_mod_write_word(o+4,XY(a[0],a[1]));
        psx_mod_write_word(o+8,edge);            psx_mod_write_word(o+12,XY(a[0]+ex,a[1]+ey));
        psx_mod_write_word(o+16,core);           psx_mod_write_word(o+20,XY(b[0],b[1]));
        psx_mod_write_word(o+24,edge);           psx_mod_write_word(o+28,XY(b[0]+ex,b[1]+ey));
        o+=32;
    }
    #undef XY
    uint32_t words=(o-pkt-4)/4, slot=ot+4;
    psx_mod_write_word(pkt,(psx_mod_read_word(slot)&0xffffffu)|(words<<24));
    psx_mod_write_word(slot,pkt&0xffffffu);
}

void __wrap_func_80036CAC(CPUState *cpu) {
    if(cpu->pc==0 || cpu->pc==0x80036cacu) {
        tekken3_ttt1_own_bone_mesh(cpu);          /* a second mesh on bone 22 / 23 */
        tekken3_ttt1_joints_before_part(cpu);     /* the joints of a bare body, in the pose drawn */
    }
    {
        uint32_t in[4]={cpu->gpr[4],cpu->gpr[5],cpu->gpr[6],cpu->gpr[7]}, pc0=cpu->pc, ra=cpu->gpr[31], actor=cpu->gpr[17];
        uint32_t ctrl[32], data[32];
        memcpy(ctrl,cpu->gte_ctrl,sizeof ctrl); memcpy(data,cpu->gte_data,sizeof data);
        /* Trace topic native (TEKKEN3_GUEST_NATIVE_LOG=1): logs each part of the guest's native
         * model on entry to and exit from the native renderer (first calls
         * only). An entry without an exit points at the part that hangs. */
        static int nlog=-1; static unsigned nlogged;
        if(nlog<0) nlog=tekken3_trace_on(TEKKEN3_TRACE_NATIVE);
        uint32_t m1=psx_mod_read_word(TEKKEN3_MODELS), m2=psx_mod_read_word(TEKKEN3_MODELS + 4);
        int mine=nlog && nlogged<400 && m1 && in[0]>=m1 && in[0]<m1+27*56+24;
        if(mine) LOG_TRACE(TEKKEN3_TRACE_NATIVE, "enter row %u (a0=%08X)",(in[0]-m1-16)/56,in[0]);
        /* A cinematic drops, at the end of the part, its packets behind the
         * camera (src/tekken3_cine_near.c): they start at a1. */
        if(pc0==0 || pc0==0x80036cacu) {
            tekken3_bent_quads_begin(cpu);
            tekken3_cine_near_begin(cpu,in[1]);
        }
        __real_func_80036CAC(cpu);
        /* After the head (row 19): the beam and blade of the player drawn. Its
         * two calls (0x80037A00, 0x80037A30) read the row and the packets in
         * the actor in s1; in a mirror match, both players share the model
         * header (m1 == m2) and only s1 says which one is drawn. */
        int who=actor==TEKKEN3_ACTOR0?0:actor==TEKKEN3_ACTOR1?1:-1;
        extern int tekken3_cine_actor_drawing;      /* the cinematic engine's extra actor: not a fighter */
        for(unsigned p=0;p<2 && !tekken3_cine_actor_drawing;p++) {
            uint32_t m=p?m2:m1;
            if(!m || in[0]!=m+16+19*56 || (who>=0?(unsigned)who!=p:(p && m2==m1))) continue;
            draw_laser_beam(ctrl,in[2],p); draw_blade(ctrl,in[2],p); draw_stick(ctrl,in[2],p); draw_tail(ctrl,in[2],p);
            tekken3_cine_props_actor(p,ctrl,in[2]);     /* a cinematic's prop in its hand or set down (`prop`) */
        }
        /* The Embu (state 6): 0x8009BD28 is 0, its active models at 0x800ADEC8 + 4 * side. */
        if(tekken3_screen()==TEKKEN3_SCREEN_EMBU)
            for(unsigned p=0;p<2;p++) {
                uint32_t m=psx_mod_read_word(TEKKEN3_EMBU_MODELS+p*4);
                if(m && in[0]==m+16+19*56 && (who<0 || (unsigned)who==p)) { draw_stick(ctrl,in[2],p); draw_tail(ctrl,in[2],p); }
            }
        if(mine) { nlogged++; LOG_TRACE(TEKKEN3_TRACE_NATIVE, "exit row %u pc=%08X",(in[0]-m1-16)/56,cpu->pc); }
        {
            static unsigned said;
            if(said<3 && getenv("TEKKEN3_NATIVE_PROBE")) { said++;
                LOG_INFO("probe: call a0=%08X pc entry=%08X ra=%08X pc exit=%08X",
                        in[0],pc0,ra,cpu->pc); }
        }
        native_probe_record(cpu,in,ctrl,data,0);
    }
}

extern void __real_func_80035BC0(CPUState *cpu);
void __wrap_func_80035BC0(CPUState *cpu) {
    static uint32_t return_pc;
    TEKKEN3_KEEP_HERE("renderer.slice1.return_pc",return_pc);
    if(cpu->pc==0 || cpu->pc==0x80035bc0) {
        return_pc=cpu->gpr[31];
        tekken3_ttt1_before_init(cpu->gpr[6]);
    }
    __real_func_80035BC0(cpu);
    if(cpu->pc==return_pc) tekken3_ttt1_after_init();
}

extern void __real_func_80035190(CPUState *cpu);
void __wrap_func_80035190(CPUState *cpu) {
    static uint32_t return_pc;
    TEKKEN3_KEEP_HERE("renderer.slice2.return_pc",return_pc);
    if(cpu->pc==0 || cpu->pc==0x80035190) {
        return_pc=cpu->gpr[31];
        tekken3_ttt1_before_init(cpu->gpr[4]);
    }
    __real_func_80035190(cpu);
    if(cpu->pc==return_pc) tekken3_ttt1_after_init();
}

extern void __real_func_80035CE8(CPUState *cpu);
void __wrap_func_80035CE8(CPUState *cpu) {
    static uint32_t return_pc;
    TEKKEN3_KEEP_HERE("renderer.slice3.return_pc",return_pc);
    if(cpu->pc==0 || cpu->pc==0x80035ce8) {
        return_pc=cpu->gpr[31];
        tekken3_ttt1_before_init(cpu->gpr[5]);
    }
    __real_func_80035CE8(cpu);
    if(cpu->pc==return_pc) tekken3_ttt1_after_init();
}
/* What this module keeps in save states (tekken3_state.h). */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(renderer,sparks);
}
