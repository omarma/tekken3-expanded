/* Readers of a guest's model files in the TTT1 catalogue: the model (relocations,
 * textures) and its costume's .face, .acc, .semi, .beam, .hilt, .stick and .tail.
 * The .jnt is read by tekken3_ttt1_joints.c. */
#include "tekken3_bytes.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_ttt1_mod_internal.h"
#include "tekken3_ttt1_assets.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "TTT1 models"
#include "tekken3_log.h"

/* Reads "<root>/<data prefix>-<suffix>" whatever its length, up to `max`, and
 * returns the byte count. The old form demanded one character's exact size. */
size_t tekken3_ttt1_read_asset(unsigned player, const char *root, const char *suffix, void *data, size_t max) {
    char path[4096];
    if (snprintf(path,sizeof(path),"%s/%s-%s",root,tekken3_ttt1_model_prefix(player),suffix)
        >=(int)sizeof(path)) return 0;
    FILE *f=fopen(path,"rb");
    if (!f) { LOG_WARNING("%s, missing %s",tekken3_ttt1_name_for(player),path); return 0; }
    size_t n=fread(data,1,max,f);
    int complete = fgetc(f)==EOF;          /* else the file exceeds the buffer */
    fclose(f);
    if (!complete) LOG_WARNING("%s, %s exceeds %zu bytes",tekken3_ttt1_name_for(player),path,max);
    return complete ? n : 0;
}
/* Offset in the .tim of the pixels of the w x h image at (x, y), 0 if none. The image may
 * be the top rows of a taller one at the same place and width (B194: Anna's slot 106 shows
 * a 16 x 48 face from 16 x 64 images, tools/ttt1/model/texpack.py _holds_face). */
unsigned tekken3_ttt1_tim_image(const GuestModel *m,unsigned x,unsigned y,unsigned w,unsigned h) {
    for(unsigned o=0;o+8<m->textures_size;) {
        if(tekken3_rd32(m->textures+o)!=16)return 0;
        unsigned flags=tekken3_rd32(m->textures+o+4);o+=8;
        if(flags&8)o+=tekken3_rd32(m->textures+o);
        unsigned n=tekken3_rd32(m->textures+o);
        if(tekken3_rd16h(m->textures+o+4)==x && tekken3_rd16h(m->textures+o+6)==y && tekken3_rd16h(m->textures+o+8)==w &&
           tekken3_rd16h(m->textures+o+10)>=h && o+12+w*h*2<=m->textures_size)return o+12;
        o+=n;
    }
    return 0;
}
/* The costume's face expressions, if it has any (no file: Kunimitsu, the Jacks...),
 * beside the model actually loaded: a cinematic's `model` step brings its own
 * (Jin's in the TTT endings, tools/ttt1_devil_jin.py --eyes). */
static void read_face(unsigned player,const char *root,unsigned costume) {
    GuestModel *m=&tekken3_ttt1_models[player];
    unsigned char b[4+2*(6+2*FACE_MAX+2+7)];
    char path[4096];
    m->face_count=0;m->face_image[0]=0;m->brow_image[0]=0;
    if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.face",root,tekken3_ttt1_model_prefix(player),costume)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");
    if(!f)return;
    size_t n=fread(b,1,sizeof b,f);fclose(f);
    if(n<16 || memcmp(b,"FACE",4))return;
    unsigned count=tekken3_rd16h(b+14);
    if(count>FACE_MAX || n<16+4*count)return;
    m->face_x=tekken3_rd16h(b+4);m->face_y=tekken3_rd16h(b+6);m->face_w=tekken3_rd16h(b+8);m->face_h=tekken3_rd16h(b+10);m->face_blink=tekken3_rd16h(b+12);
    /* Then the flags' expressions; a file from before them has none (FACE_MAX+1: nothing). */
    for(unsigned k=0;k<2;k++)m->face_flag[k]=n>=16+4*count+2*k+2?tekken3_rd16h(b+16+4*count+2*k):FACE_MAX+1;
    for(unsigned e=0;e<=count;e++) {
        unsigned x=e?tekken3_rd16h(b+16+4*(e-1)):m->face_x,y=e?tekken3_rd16h(b+18+4*(e-1)):m->face_y;
        if(!(m->face_image[e]=tekken3_ttt1_tim_image(m,x,y,m->face_w,m->face_h))) {
            LOG_WARNING("%s, face expression %u image (%u,%u) not in the textures",tekken3_ttt1_name_for(player),e,x,y);
            m->face_image[0]=0;return;
        }
    }
    m->face_count=count;
    /* Then, for Jin only (B196, tools/ttt1_import.py forehead()): the forehead's expression,
     * the shown forehead (x, y), its replacement (x, y), their size. */
    const unsigned char *brow=b+16+4*count+4;
    if(n>=(size_t)(brow-b)+14) {
        m->brow_expression=tekken3_rd16h(brow);m->brow_x=tekken3_rd16h(brow+2);m->brow_y=tekken3_rd16h(brow+4);
        m->brow_w=tekken3_rd16h(brow+10);m->brow_h=tekken3_rd16h(brow+12);
        m->brow_image[0]=tekken3_ttt1_tim_image(m,m->brow_x,m->brow_y,m->brow_w,m->brow_h);
        m->brow_image[1]=tekken3_ttt1_tim_image(m,tekken3_rd16h(brow+6),tekken3_rd16h(brow+8),m->brow_w,m->brow_h);
        if(!m->brow_image[0] || !m->brow_image[1]) {
            LOG_WARNING("%s, forehead images not in the textures",tekken3_ttt1_name_for(player));
            m->brow_image[0]=0;
        }
    }
}
/* The costume's accessory springs: 'ACC1', count, entry size, then per bone
 * 18..21 (18..23 with six entries) the TTT1 bone (0xFFFF: rigid), the mode 1
 * bound's pitch and yaw weights (two signed bytes, 0 before import version 17),
 * and twelve halfwords of block; with six entries, then the bones 22 and 23 hang
 * from (B199, import version 32). No file (an import before F03, Tetsujin, Devil
 * Jin): every accessory is rigid. */
static void read_accessories(unsigned player,const char *root,unsigned costume) {
    GuestModel *m=&tekken3_ttt1_models[player];
    unsigned char b[8+6*28+4];char path[4096];
    memset(m->swings,0,sizeof m->swings);memset(m->bound,0,sizeof m->bound);m->accessories_changed=1;
    if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.acc",root,tekken3_ttt1_model_prefix(player),costume)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");
    if(!f)return;
    size_t n=fread(b,1,sizeof b,f);fclose(f);
    unsigned count=n>=8?tekken3_rd16h(b+4):0;
    if((count!=4 && count!=6) || n<8+count*28 || memcmp(b,"ACC1",4) || tekken3_rd16h(b+6)!=28)return;
    if(count==6 && n<8+6*28+2)count=4;                  /* no parents: bones 22 / 23 stay off */
    for(unsigned i=0;i<count;i++) {
        const unsigned char *e=b+8+i*28;
        if(tekken3_rd16h(e)==0xffff)continue;
        m->swings[i]=1;
        m->bound[i][0]=(signed char)e[2];m->bound[i][1]=(signed char)e[3];
        for(unsigned k=0;k<12;k++)m->accessory[i][k]=(int16_t)tekken3_rd16h(e+4+k*2);
    }
    for(unsigned i=4;i<count;i++) {
        m->own_parent[i-4]=b[8+6*28+i-4];
        if(m->own_parent[i-4]>=22+i-4)m->swings[i]=0;  /* computed after it, or none */
    }
    LOG_INFO("%s, accessory springs on bones %s%s%s%s%s%s",tekken3_ttt1_name_for(player),
            m->swings[0]?"18 ":"",m->swings[1]?"19 ":"",m->swings[2]?"20 ":"",m->swings[3]?"21 ":"",
            m->swings[4]?"22 ":"",m->swings[5]?"23":"");
}
/* The costume's semi-transparent palettes: 'SEM1', count, 0, then per palette
 * its word relative to the player's palette rows ((row << 6) | x / 16). The
 * engine draws a model's polygons opaque; the GPU blends the texels with the
 * STP bit of these palettes (gpu_force_semi_clut, armed in semi_tick while the
 * player is this guest). No file, or TEKKEN3_DR_STRANDS=threshold: opaque. */
static void read_semi(unsigned player,const char *root,unsigned costume) {
    GuestModel *m=&tekken3_ttt1_models[player];
    unsigned char b[8+2*4];char path[4096];
    m->semi_count=0;
    const char *e=getenv("TEKKEN3_DR_STRANDS");
    if(e && !strcmp(e,"threshold"))return;
    if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.semi",root,tekken3_ttt1_model_prefix(player),costume)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");
    if(!f)return;
    size_t n=fread(b,1,sizeof b,f);fclose(f);
    if(n<8 || memcmp(b,"SEM1",4))return;
    unsigned count=tekken3_rd16h(b+4);
    for(unsigned i=0;i<count && i<4 && 8+2*i+2<=n;i++)m->semi[m->semi_count++]=(uint16_t)tekken3_rd16h(b+8+2*i);
    LOG_INFO("%s, %u semi-transparent palette(s)",tekken3_ttt1_name_for(player),m->semi_count);
}
/* The costume's beam origin: 'BEM1', then 3 s16, a point in the frame of the head's bone
 * (model units, the world's). The arcade starts a laser at the head's joint plus a fixed
 * offset in the fighter's yaw, whatever way the head leans (laser_beams,
 * tekken3_ttt1_combat.c): right for its own heads, inside the skull of a head built on
 * other proportions as soon as it tilts (a Dark Resurrection head: the beam left the hair
 * instead of the gem of the forehead). No file (every arcade guest): the arcade's start. */
static void read_beam(unsigned player,const char *root,unsigned costume) {
    GuestModel *m=&tekken3_ttt1_models[player];
    unsigned char b[10];char path[4096];
    m->has_beam=0;
    if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.beam",root,tekken3_ttt1_model_prefix(player),costume)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");
    if(!f)return;
    size_t n=fread(b,1,sizeof b,f);fclose(f);
    if(n<10 || memcmp(b,"BEM1",4))return;
    for(unsigned i=0;i<3;i++)m->beam[i]=(int16_t)tekken3_rd16h(b+4+2*i);
    m->has_beam=1;
    LOG_INFO("%s, beam from (%d, %d, %d) of the head",tekken3_ttt1_name_for(player),m->beam[0],m->beam[1],m->beam[2]);
}
/* The costume's blade hilt: 'HLT1', u16 styles (2), u16 quads (14), u16 material,
 * u16 0, per style u16 moveset, u16 T3 bone, 16 x 3 s16 points, then per quad 4
 * corners (bytes) and 4 UVs (u16). No file (anyone but Unknown): no hilt. */
static void read_hilt(unsigned player,const char *root,unsigned costume) {
    GuestModel *m=&tekken3_ttt1_models[player];
    enum { STYLE=4+6*HILT_POINTS, QUAD=4+8, SIZE=12+2*STYLE+HILT_QUADS*QUAD };
    unsigned char b[SIZE];char path[4096];
    m->hilt_styles=0;
    if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.hilt",root,tekken3_ttt1_model_prefix(player),costume)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");
    if(!f)return;
    size_t n=fread(b,1,sizeof b,f);fclose(f);
    if(n<SIZE || memcmp(b,"HLT1",4) || tekken3_rd16h(b+4)!=2 || tekken3_rd16h(b+6)!=HILT_QUADS)return;
    m->hilt_material=tekken3_rd16h(b+8);
    for(unsigned s=0;s<2;s++) {
        const unsigned char *e=b+12+s*STYLE;
        m->hilt[s].moveset=tekken3_rd16h(e);m->hilt[s].bone=tekken3_rd16h(e+2);
        for(unsigned i=0;i<HILT_POINTS*3;i++)m->hilt[s].point[i/3][i%3]=(int16_t)tekken3_rd16h(e+4+2*i);
    }
    for(unsigned q=0;q<HILT_QUADS;q++) {
        const unsigned char *e=b+12+2*STYLE+q*QUAD;
        for(unsigned k=0;k<4;k++) {
            m->hilt_corner[q][k]=e[k]<HILT_POINTS?e[k]:0;
            m->hilt_uv[q][k]=tekken3_rd16h(e+4+2*k);
        }
    }
    m->hilt_styles=2;m->hilt_costume=costume;
    LOG_INFO("%s, blade hilt for movesets %u and %u",tekken3_ttt1_name_for(player),m->hilt[0].moveset,m->hilt[1].moveset);
}
/* Body 15's weapons (F32 E5, B177): one block per weapon, 'STK1', u16 points, quads, material,
 * T3 bone, moves key, 0, the points (s16 x, y, z), then per quad 4 corners (bytes) and 4 UVs
 * (u16). Mokujin's file holds the sword, Tetsujin's the sword then the dagger. No file: none. */
static void read_stick(unsigned player,const char *root,unsigned costume) {
    GuestModel *m=&tekken3_ttt1_models[player];
    enum { BLOCK=16+6*STICK_POINTS+12*STICK_QUADS };
    unsigned char b[STICK_WEAPONS*BLOCK];char path[4096];
    m->sticks=0;
    if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.stick",root,tekken3_ttt1_model_prefix(player),costume)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");
    if(!f)return;
    size_t n=fread(b,1,sizeof b,f);fclose(f);
    for(size_t at=0;m->sticks<STICK_WEAPONS && at+16<=n;) {
        const unsigned char *h=b+at;
        unsigned points=tekken3_rd16h(h+4),quads=tekken3_rd16h(h+6);
        size_t size=16+6*(size_t)points+12*(size_t)quads;
        if(memcmp(h,"STK1",4) || !points || points>STICK_POINTS || !quads || quads>STICK_QUADS || at+size>n)break;
        struct Stick *w=&m->stick[m->sticks];
        w->points=points;w->quads=quads;w->material=tekken3_rd16h(h+8);w->bone=tekken3_rd16h(h+10);w->key=tekken3_rd16h(h+12);
        for(unsigned i=0;i<points*3;i++)w->point[i/3][i%3]=(int16_t)tekken3_rd16h(h+16+2*i);
        for(unsigned q=0;q<quads;q++) {
            const unsigned char *e=h+16+6*points+12*q;
            for(unsigned k=0;k<4;k++) {
                w->corner[q][k]=e[k]<points?e[k]:0;
                w->uv[q][k]=tekken3_rd16h(e+4+2*k);
            }
        }
        LOG_INFO("%s, weapon on moves key %u, bone %u, %u quads",tekken3_ttt1_name_for(player),w->key,w->bone,quads);
        m->sticks++;at+=size;
    }
}
/* Tetsujin's tail (tools/ttt1/tail.py): 'TAL1', u16 segments, material, T3 root bone, moves key,
 * s16 root offset (3) and rest direction (3, 4096 = 1) in the root bone's frame, u16 stiffness,
 * damping, gravity, 0; then per segment u16 length, points, quads, 0, the points (s16 x, y, z), per
 * quad 4 corners (bytes) and 4 UVs (u16). No file: no tail (anyone but Tetsujin and Kinjin). */
static void read_tail(unsigned player,const char *root,unsigned costume) {
    struct Tail *t=&tekken3_ttt1_models[player].tail;
    unsigned char b[32+TAIL_SEGMENTS*(8+6*TAIL_POINTS+12*TAIL_QUADS)];char path[4096];
    t->segments=0;t->live=0;
    if(snprintf(path,sizeof path,"%s/%s-arcade-P%u.tail",root,tekken3_ttt1_model_prefix(player),costume)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");
    if(!f)return;
    size_t n=fread(b,1,sizeof b,f);fclose(f);
    unsigned count=n>=32?tekken3_rd16h(b+4):0;
    if(n<32 || memcmp(b,"TAL1",4) || !count || count>TAIL_SEGMENTS)return;
    t->material=tekken3_rd16h(b+6);t->bone=tekken3_rd16h(b+8);t->key=tekken3_rd16h(b+10);
    for(unsigned k=0;k<3;k++){t->offset[k]=(int16_t)tekken3_rd16h(b+12+2*k);t->rest[k]=(int16_t)tekken3_rd16h(b+18+2*k);}
    t->stiffness=tekken3_rd16h(b+24);t->damping=tekken3_rd16h(b+26);t->gravity=tekken3_rd16h(b+28);
    if(t->bone>=18)return;
    size_t at=32;
    for(unsigned s=0;s<count;s++) {
        struct TailSegment *g=&t->seg[s];
        if(at+8>n)return;
        g->length=tekken3_rd16h(b+at);g->points=tekken3_rd16h(b+at+2);g->quads=tekken3_rd16h(b+at+4);
        size_t size=8+6*(size_t)g->points+12*(size_t)g->quads;
        if(!g->points || g->points>TAIL_POINTS || !g->quads || g->quads>TAIL_QUADS || at+size>n)return;
        for(unsigned i=0;i<g->points*3;i++)g->point[i/3][i%3]=(int16_t)tekken3_rd16h(b+at+8+2*i);
        for(unsigned q=0;q<g->quads;q++) {
            const unsigned char *e=b+at+8+6*g->points+12*q;
            for(unsigned k=0;k<4;k++){g->corner[q][k]=e[k]<g->points?e[k]:0;g->uv[q][k]=tekken3_rd16h(e+4+2*k);}
        }
        /* Normals for the body's light: each point the sum of the faces it is a corner of, a face
         * looking where (p1 - p0) x (p2 - p0) points (tools/ttt1/tail.py), weighted by its area. */
        double sum[TAIL_POINTS][3]={{0}};
        for(unsigned q=0;q<g->quads;q++) {
            const unsigned char *c=g->corner[q];
            const int16_t *p0=g->point[c[0]],*p1=g->point[c[1]],*p2=g->point[c[2]],*p3=g->point[c[3]];
            double u[3],w[3],f[3];
            for(unsigned i=0;i<3;i++){u[i]=p3[i]-p0[i];w[i]=p2[i]-p1[i];}  /* diagonals: also for a pole's quad */
            f[0]=u[1]*w[2]-u[2]*w[1];f[1]=u[2]*w[0]-u[0]*w[2];f[2]=u[0]*w[1]-u[1]*w[0];
            double a[3],b[3],o[3];
            for(unsigned i=0;i<3;i++){a[i]=p1[i]-p0[i];b[i]=p2[i]-p0[i];}
            o[0]=a[1]*b[2]-a[2]*b[1];o[1]=a[2]*b[0]-a[0]*b[2];o[2]=a[0]*b[1]-a[1]*b[0];
            if(f[0]*o[0]+f[1]*o[1]+f[2]*o[2]<0)for(unsigned i=0;i<3;i++)f[i]=-f[i];
            for(unsigned k=0;k<4;k++) {
                int again=0;
                for(unsigned e=0;e<k;e++)again|=c[e]==c[k];    /* a pole: once */
                if(!again)for(unsigned i=0;i<3;i++)sum[c[k]][i]+=f[i];
            }
        }
        for(unsigned k=0;k<g->points;k++) {
            double l=sqrt(sum[k][0]*sum[k][0]+sum[k][1]*sum[k][1]+sum[k][2]*sum[k][2]);
            for(unsigned i=0;i<3;i++)g->normal[k][i]=(int16_t)(l>1e-9?lround(sum[k][i]/l*4096):0);
        }
        at+=size;
    }
    t->segments=count;
    LOG_INFO("%s, tail of %u segments on moves key %u, bone %u",tekken3_ttt1_name_for(player),count,t->key,t->bone);
}
/* Reads and checks a player's guest model, relocations and textures into
 * the host buffers. Returns 0 and leaves the buffers unusable on failure. */
int tekken3_ttt1_read_model(unsigned player) {
    GuestModel *m=&tekken3_ttt1_models[player];
    const char *root=tekken3_ttt1_asset_root();
    if (!root || !*root) return 0;
    size_t reloc_bytes;
    /* The chosen costume's files, else costume 1's: a costume the importer
     * could not convert has none. */
    char model[32],relocs[32],textures[32];
    unsigned costume=m->costume+1;
    snprintf(model,sizeof model,"arcade-P%u.3dm",costume);
    FILE *probe=NULL;char path[4096];
    if(costume>1 && (snprintf(path,sizeof path,"%s/%s-%s",root,tekken3_ttt1_model_prefix(player),model)>=(int)sizeof path ||
                     !(probe=fopen(path,"rb")))) {
        LOG_WARNING("%s, no costume %u, costume 1 instead",tekken3_ttt1_name_for(player),costume);
        costume=1;snprintf(model,sizeof model,"arcade-P1.3dm");
    }
    if(probe)fclose(probe);
    snprintf(relocs,sizeof relocs,"arcade-P%u.relocs",costume);
    snprintf(textures,sizeof textures,"arcade-P%u.tim",costume);
    if (!(m->size=tekken3_ttt1_read_asset(player,root,model,m->file,sizeof(m->file))) ||
        !(reloc_bytes=tekken3_ttt1_read_asset(player,root,relocs,m->relocation,sizeof(m->relocation))) ||
        !(m->textures_size=tekken3_ttt1_read_asset(player,root,textures,m->textures,sizeof(m->textures)))) return 0;
    if (m->size%4 || reloc_bytes%4) return 0;
    m->reloc_count=(unsigned)(reloc_bytes/4);
    read_face(player,root,costume);
    tekken3_ttt1_read_shine(player);
    read_accessories(player,root,costume);
    read_semi(player,root,costume);
    read_beam(player,root,costume);
    read_hilt(player,root,costume);
    read_stick(player,root,costume);
    read_tail(player,root,costume);
    tekken3_ttt1_read_joints(player,root,costume);
    /* PS1 model converted by tools/ttt1_import.py: 27 rows. */
    if (tekken3_rd32(m->file)!=27 || tekken3_rd32(m->file+8)!=0x4b4d4433 || tekken3_rd32(m->file+16)!=0x5f8) return 0;
    m->first_block=tekken3_rd32(m->file+24); m->payload=tekken3_rd32(m->file+16);
    LOG_INFO("%s, costume %u, %u B, m->textures %u B, %u relocations",
            tekken3_ttt1_name_for(player),costume,m->size,m->textures_size,m->reloc_count);
    TRACE("T1|model_bytes=%u|texture_bytes=%u|m->reloc_count=%u\n",
          m->size,m->textures_size,m->reloc_count);
    TRACE("T2|rows=%u|scale=%u|magic=%08X|word4=%08X\n",
          tekken3_rd32(m->file),tekken3_rd32(m->file+4),tekken3_rd32(m->file+8),tekken3_rd32(m->file+16));
    if(tekken3_ttt1_tracing()) for(unsigned r=0;r<30;r++) {
        const unsigned char *p=m->file+16+r*56;
        TRACE("T2row|row=%2u|w0=%08X|w1=%08X|w2=%08X|w3=%08X|w4=%08X|w5=%08X|"
              "w6=%08X|w7=%08X|w8=%08X|w9=%08X|w10=%08X|w11=%08X|w12=%08X|w13=%08X\n",
              r,tekken3_rd32(p),tekken3_rd32(p+4),tekken3_rd32(p+8),tekken3_rd32(p+12),tekken3_rd32(p+16),tekken3_rd32(p+20),tekken3_rd32(p+24),
              tekken3_rd32(p+28),tekken3_rd32(p+32),tekken3_rd32(p+36),tekken3_rd32(p+40),tekken3_rd32(p+44),tekken3_rd32(p+48),tekken3_rd32(p+52));
    }
    if(tekken3_ttt1_tracing()) {
        unsigned lo=0xffffffff,hi=0;
        for(unsigned i=0;i<m->reloc_count;i++){ if(m->relocation[i]<lo)lo=m->relocation[i];
                                             if(m->relocation[i]>hi)hi=m->relocation[i]; }
        TRACE("T3|reloc_count=%u|reloc_lo=%u|reloc_hi=%u\n",m->reloc_count,lo,hi);
    }
    for (unsigned i=0;i<m->reloc_count;i++) {
        uint32_t r=m->relocation[i];
        if ((r&3) || r>m->size-4 || tekken3_rd32(m->file+r)>=m->size) return 0;
    }
    return 1;
}
