/* The half of a fighter's quad the body renderer drops with the whole quad.
 *
 * The PS1 body renderer (0x80036CAC, one call a model part) keeps or drops a
 * quad on three of its four corners, 0, 1 and 3, read on whole pixels (NCLIP
 * at 0 or less: dropped, unless the polygon is two-sided). The GPU then draws
 * it as two triangles, (0, 1, 2) and (1, 2, 3). When the quad is bent, or
 * when its three tested corners fall on one line of pixels, it goes although
 * one of its triangles faces the camera: the stage or the far side of the
 * body is seen through the fighter, for a frame or for as long as the pose
 * holds. The original models have it as well as the TTT1 and DR ones. A
 * triangle has no such fault: what is tested is what is drawn.
 *
 * At the end of each part (0x800377F8, its epilogue, hooked by
 * src/tekken3_cine_near.c), the part's quads are read again. The renderer
 * keeps a packet's room for a quad it drops, with its texture words already
 * there. A one-sided quad left out of the display list one of whose triangles
 * faces the camera, by the same test on the same pixels, gets the words the
 * renderer writes (tag, colours when lit, positions), its other triangle
 * closed on one of its own corners, and goes in the list where the renderer
 * would have put it: the slot of its corners 0 and 3, after the part's later
 * packets and before its earlier ones. The packets the renderer linked are
 * not touched, so a part with no such quad is drawn as before.
 *
 * TEKKEN3_BENT_QUADS=0: the original's test alone. TEKKEN3_TRACE=bent-quads:
 * a line for each half put back. */
#include "mod_plugins.h"
#include "psx_runtime.h"
#include "tekken3_bent_quads.h"
#include "tekken3_state.h"
#include <stdlib.h>
#define LOG_MODULE "Bent quads"
#include "tekken3_log.h"

/* The scratchpad's tables: a vertex's screen XY, its SZ >> 5, its colour (the
 * colour indices of the polygon words start one word early). */
enum { XY=0x1F800000u, SZ=0x1F8001B8u, COLOUR=0x1F800290u, VERTEX=0x1FC, OT_MASK=0x3FF,
       FOUND_MAX=512, CHAIN_MAX=4096 };
/* The polygon lists of a part in order, one count each: words in the list, words in the packet. */
static const struct { unsigned list, packet; } kinds[4]={{2,8},{2,10},{2,10},{3,13}};
enum { FT3, FT4, GT3, GT4 };

static struct { uint32_t row, packets, ot, lit; int on; } part;
static struct { uint32_t packet; uint16_t slot; } found[FOUND_MAX];
static unsigned found_n;

static int enabled(void) {
    static int on=-1;
    if(on<0) { const char *e=getenv("TEKKEN3_BENT_QUADS"); on=!(e && e[0]=='0'); }
    return on;
}

void tekken3_bent_quads_begin(CPUState *cpu) {
    part.row=cpu->gpr[4]; part.packets=cpu->gpr[5]; part.ot=cpu->gpr[6]; part.lit=cpu->gpr[7];
    part.on=enabled();
}

/* NCLIP on the 11 bits the GPU reads of each coordinate (nclip_gpu_coords in game.toml). */
static int32_t side(uint32_t a, uint32_t b, uint32_t c) {
    #define X(w) ((int32_t)((w)<<21)>>21)
    #define Y(w) ((int32_t)((w)<<5)>>21)
    return X(a)*(Y(b)-Y(c))+X(b)*(Y(c)-Y(a))+X(c)*(Y(a)-Y(b));
    #undef X
    #undef Y
}

static uint32_t physical(uint32_t address) { return address&0x00FFFFFFu; }

/* The list of the part in a slot: 1 when the renderer linked the packet. */
static int linked(uint32_t slot, uint32_t packet, uint32_t from, uint32_t end) {
    uint32_t p=physical(psx_mod_read_word(slot));
    for(unsigned n=0;n<CHAIN_MAX && p>=from && p<end;n++) {
        if(p==packet) return 1;
        p=physical(psx_mod_read_word(0x80000000u|p));
    }
    return 0;
}

/* A vertex's position in the packet, with its sub-pixel point when that option is on (as an LW and an SW of the
 * renderer carry it: precision_funcs in game.toml). */
static void position(uint32_t to, unsigned vertex) {
    enum { T0=8 };
    uint32_t from=XY+vertex, xy=psx_mod_read_word(from);
    psx_mod_write_word(to,xy);
    if(!g_gte_precision_tracking) return;
    gte_precision_cpu_lw(T0,from);
    gte_precision_cpu_sw(to,T0,xy);
    gte_precision_cpu_drop(T0);
}

static uint32_t colour(uint32_t index) { return psx_mod_read_word(COLOUR+index); }

/* A quad: its list words at `list`, its packet's room at `packet`. */
static void quad(uint32_t list, uint32_t packet, int gouraud, uint32_t from, uint32_t end, uint32_t cut, int scale) {
    uint32_t w=psx_mod_read_word(list), w1=psx_mod_read_word(list+4);
    if(w1&0x01000000u) return;                                   /* two-sided: always drawn */
    unsigned v[4]={w&VERTEX,(w>>7)&VERTEX,(w>>14)&VERTEX,w>>23};
    uint32_t xy[4];
    for(int i=0;i<4;i++) xy[i]=psx_mod_read_word(XY+v[i]);
    int first=side(xy[0],xy[1],xy[2])>0, second=side(xy[1],xy[3],xy[2])>0;
    if((!first && !second) || side(xy[0],xy[1],xy[3])>0) return;
    int near=psx_mod_read_half(SZ+(v[0]>>1)), far=psx_mod_read_half(SZ+(v[3]>>1)), bias=(int32_t)w1>>25;
    if(linked(part.ot+4*(((unsigned)(near+far-bias)>>1)&OT_MASK),physical(packet),from,end)) return;
    for(int i=0;i<4;i++) if((uint32_t)psx_mod_read_half(SZ+(v[i]>>1))<<5<cut) return;
    if(found_n==FOUND_MAX) return;
    if(!first) v[0]=v[1];                                        /* the triangle that faces away, closed */
    if(!second) v[3]=v[2];
    if(part.lit) {
        psx_mod_write_word(packet+4,colour(w1&VERTEX)+(gouraud?0x3C000000u:0x2C000000u));
        if(gouraud) {
            uint32_t w2=psx_mod_read_word(list+8);
            psx_mod_write_word(packet+16,colour(w2&VERTEX));
            psx_mod_write_word(packet+28,colour((w2>>7)&VERTEX));
            psx_mod_write_word(packet+40,colour(w2>>16));
        }
    }
    for(int i=0;i<4;i++) position(packet+8+(gouraud?12:8)*(unsigned)i,v[i]);
    psx_mod_write_word(packet,gouraud?0x0C000000u:0x09000000u);
    found[found_n].packet=physical(packet);
    found[found_n++].slot=(uint16_t)(((unsigned)(near/scale+far/scale-bias)>>1)&OT_MASK);
    LOG_TRACE(TEKKEN3_TRACE_BENT_QUADS,"row %08X packet %06X %s, %s, %d,%d %d,%d %d,%d %d,%d",part.row,physical(packet),
              gouraud?"GT4":"FT4",first&&second?"both":first?"first":"second",
              (int16_t)xy[0],(int)xy[0]>>16,(int16_t)xy[1],(int)xy[1]>>16,(int16_t)xy[2],(int)xy[2]>>16,(int16_t)xy[3],(int)xy[3]>>16);
}

void tekken3_bent_quads_find(CPUState *cpu, uint32_t cut, int scale) {
    found_n=0;
    if(!part.on) return;
    part.on=0;
    uint32_t end=cpu->gpr[5], list=psx_mod_read_word(part.row+12);
    if(end<=part.packets || end-part.packets>0x10000u || !list) return;
    /* The lists walked once for the packets' room: what the renderer went through, or nothing is done. */
    uint32_t at=list, room=0;
    for(int k=FT3;k<=GT4;k++) {
        uint32_t n=psx_mod_read_word(at);
        if(n>0x1000u) return;
        at+=4+4*n*kinds[k].list; room+=4*n*kinds[k].packet;
    }
    if(room!=end-part.packets) return;
    uint32_t packet=part.packets, from=physical(part.packets), to=physical(end);
    for(int k=FT3;k<=GT4;k++) {
        uint32_t n=psx_mod_read_word(list);
        list+=4;
        for(;n;n--,list+=4*kinds[k].list,packet+=4*kinds[k].packet)
            if(k==FT4 || k==GT4) quad(list,packet,k==GT4,from,to,cut,scale<1?1:scale);
    }
}

void tekken3_bent_quads_link(CPUState *cpu) {
    uint32_t from=physical(part.packets), end=physical(cpu->gpr[5]);
    for(unsigned i=0;i<found_n;i++) {
        uint32_t packet=found[i].packet, before=part.ot+4*found[i].slot;
        for(unsigned n=0;n<CHAIN_MAX;n++) {
            uint32_t p=physical(psx_mod_read_word(before));
            if(p<=packet || p<from || p>=end) break;
            before=0x80000000u|p;
        }
        uint32_t tag=psx_mod_read_word(before), own=0x80000000u|packet;
        psx_mod_write_word(own,(psx_mod_read_word(own)&0xFF000000u)|physical(tag));
        psx_mod_write_word(before,(tag&0xFF000000u)|packet);
    }
    found_n=0;
}
/* What this module keeps in save states (tekken3_state.h): the part being drawn. */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(bent_quads,part);
}
