/* The strong-hit effects in the fight, the Embu and the cutscenes: a TTT1
 * guest's own 32 x 32 pack, TTT Hitspark (every fighter's effect in 64 x 64,
 * in the upper VRAM half), PS2 EFFECTS, the common sparks, mists and
 * knockdown smoke. What they read of a guest's pack comes from
 * src/tekken3_ttt1_combat.c (tekken3_ttt1_guest_hit_effect,
 * tekken3_ttt1_pack_loaded). */
#include "tekken3_game.h"
#include "tekken3_bytes.h"
#include "tekken3_t3_roster.h"
#include "psx_runtime.h"
#include "mod_plugins.h"
#include "tekken3_ttt1_assets.h"
#include "gpu_render.h"
#include "gpu.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_hit_effects.h"
#include "tekken3_ttt1_roster.h"
#include "tekken3_cine.h"
#include "tekken3_arcade_stages.h"
#include "tekken3_ttt1_ps2_laser.h"
#include "tekken3_player.h"
#include "tekken3_state.h"
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#define LOG_MODULE "TTT Hitspark"
#include "tekken3_log.h"

/* A 64 x 64 strong-hit effect pack (TTT Hitspark, below). */
typedef Tekken3Hfx Hfx;
/* Strong-hit effect. Each fighter's file carries a pack of 4-bit TIMs
 * (16-colour palette, 32 x 32 image) that the fight loader places in VRAM:
 * frame k in column 368/376 (player 1) or 496/504 (player 2), row 32*(k/2),
 * palette at (16*player, 503). A guest is loaded through Jin, so it would
 * show Jin's lightning; its own pack, converted from TTT1 by the importer,
 * is written over it whenever the loader has put Jin's back. */
static void load_hit_effect_64(unsigned s,const char *root);
static void load_hit_effect(unsigned s) {
    Tekken3GuestHitEffect *c=tekken3_ttt1_guest_hit_effect(s,1);
    if(c->hit_effect_attempted)return;
    c->hit_effect_attempted=1;
    const char *root=tekken3_ttt1_asset_root();
    if(!root)return;
    char path[4096];
    if(snprintf(path,sizeof path,"%s/%s-hiteffect.tim",root,tekken3_guest_data_prefix_for(s))>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");if(!f)return;
    unsigned char *p=malloc(32*576);
    size_t n=p?fread(p,1,32*576,f):0;fclose(f);
    if(!p || !n || n%576){free(p);return;}
    for(size_t o=0;o<n;o+=576)
        if(tekken3_rd32(p+o)!=0x10 || tekken3_rd32(p+o+4)!=8 || tekken3_rd32(p+o+8)!=44 || tekken3_rd32(p+o+16)!=0x10010 ||
           tekken3_rd32(p+o+52)!=524 || tekken3_rd32(p+o+60)!=0x200008){free(p);return;}
    c->hit_effect=p;c->hit_effect_frames=(unsigned)(n/576);
    LOG_INFO("%s, strong-hit effect, %u frames",tekken3_guest_name_for(s),c->hit_effect_frames);
    load_hit_effect_64(s,root);
}
/* The pack of player s for the effect header (tekken3_ttt1_roster.c): its number
 * of images, 0 without one, and its palette's mean colour, 8 bits a channel. */
/* A cinematic's own pack (`effect`, src/tekken3_cine.c) is the one in VRAM
 * while it plays (tekken3_hit_effect_place): the header follows it, not the guest's
 * pack (the Embu's Devil Jin, a `swap` to the guest Devil: Devil's purple
 * light on Jin's red lightning). */
static unsigned char *embu_effect_pack[2];static unsigned embu_effect_frames[2];
static const char *embu_effect_file(unsigned player);
unsigned tekken3_ttt1_hit_effect_frames(unsigned s,unsigned rgb[3]) {
    if(s>1)return 0;
    load_hit_effect(s);
    const Tekken3GuestHitEffect *c=tekken3_ttt1_guest_hit_effect(s,0);
    const unsigned char *pack=c->hit_effect;unsigned frames=c->hit_effect_frames;
    const char *own=embu_effect_file(s);
    if(own && *own && tekken3_cine_frame()>=0 && embu_effect_pack[s]){pack=embu_effect_pack[s];frames=embu_effect_frames[s];}
    if(!pack)return 0;
    unsigned n=0;
    rgb[0]=rgb[1]=rgb[2]=0;
    for(unsigned i=1;i<16;i++) {
        unsigned v=(pack[20+2*i]|pack[21+2*i]<<8)&0x7fff;
        if(!v)continue;
        rgb[0]+=(v&31)<<3;rgb[1]+=(v>>5&31)<<3;rgb[2]+=(v>>10&31)<<3;n++;
    }
    for(unsigned k=0;n && k<3;k++)rgb[k]/=n;
    return frames;
}
/* No VRAM readback: on the OpenGL renderer each one waits for the GPU to
 * finish the frame (a second of 20-27 ms frames at every round start with
 * 3x supersampling when this checked for 60 frames). The runtime flags any
 * write over the pack or its palette row (gr_vram_watch): the pack goes up
 * on entering the fight and again after anything wrote there (the loader
 * putting Jin's back), never otherwise. The palette watch leaves out colours
 * 0..1 of the row: the game copies a 2-pixel column (x 0..1, the whole VRAM
 * height, GP0 0x80) every frame in Tekken Force as in the selectors, which
 * flagged player 1's palette every frame and sent the whole pack (23 rects)
 * to the GPU on each one. */
static int hit_effect_in_fight[2];
/* Player's pack is to go up again when it next is placed: the fight tick,
 * for a player off its guest's moves. */
void tekken3_hit_effect_leave(unsigned player) { hit_effect_in_fight[player]=0; }
static int hit_effect_watch[2][2]={{-1,-1},{-1,-1}};
/* A cinematic's lightning pack: the engine's (src/tekken3_cine.c, `effect`). */
static const char *embu_effect_file(unsigned player) { return tekken3_cine_effect(player); }
void tekken3_hit_effect_place(unsigned player) {
    /* A cinematic's own pack (`effect`) holds the slot while it plays:
     * Jin's red lightning, not the guest's own. */
    const char *own=embu_effect_file(player);
    if(own && *own && tekken3_cine_frame()>=0)return;
    load_hit_effect(player);
    const Tekken3GuestHitEffect *c=tekken3_ttt1_guest_hit_effect(player,0);
    if(!c->hit_effect)return;
    /* Team Battle's FIGHT screen: the fighter still loaded keeps placing its
     * pack, but player 2's (x 496..511) lies under the end of Panda's and
     * Tiger's 128-colour palettes (384..511, rows 136..139). Each frame the
     * tiles went back, the pack over them, and the pack won: speckled tile.
     * The tiles' backup keeps the pack and returns it when they go. */
    if(tekken3_ttt1_tiles_up())return;
    unsigned x=player?496:368,frames=c->hit_effect_frames<32?c->hit_effect_frames:32;
    /* A video (24-bit display) shows VRAM x 0..383: player 1's pack (x
     * 368..383) at its right edge, a grey column with noise (the intro after
     * the TTT Embu, its Devil Jin still loaded: the pack went back each time
     * the video wrote there). Not placed while one plays, its rectangle black
     * once as it starts (as the video's borders: the Embu's own pack lay
     * there too); placed again after. An upload of black, not a fill: OpenGL
     * shows a 24-bit display from the CPU copy of VRAM, which a fill misses. */
    static int in_video[2];
    TEKKEN3_KEEP_HERE("hit_effects.place.in_video",in_video);
    static const uint16_t black[16*32*16];
    if(gpu_display_is_depth24()) {
        if(!in_video[player]) { gr_vram_transfer_in((int)x,0,16,32*(int)((frames+1)/2),black); in_video[player]=1; hit_effect_in_fight[player]=0; }
        return;
    }
    in_video[player]=0;
    int *w=hit_effect_watch[player];
    if(w[0]<0) {
        w[0]=gr_vram_watch(x,0,16,32*((frames+1)/2));
        w[1]=gr_vram_watch(16*player+2,503,14,1);   /* not colours 0..1: see below */
    }
    int written=gr_vram_watch_take(w[0]) | gr_vram_watch_take(w[1]);
    if(hit_effect_in_fight[player] && !written)return;
    hit_effect_in_fight[player]=1;
    for(unsigned k=0;k<frames;k++)
        gr_vram_transfer_in(x+8*(k&1),32*(k>>1),8,32,(const uint16_t*)(c->hit_effect+k*576+64));
    gr_vram_transfer_in(16*player,503,16,1,(const uint16_t*)(c->hit_effect+20));
    gr_vram_watch_take(w[0]);gr_vram_watch_take(w[1]);   /* our own upload */
}
/* TTT Hitspark (F12, GH#112): every fighter's strong-hit effect at TTT1's
 * 64 x 64. The guests' come with their import (<Name>-TTT1-hiteffect64.hfx),
 * Tekken 3's own cast's are read from TTT1 too (tools/ttt1_hitspark.py; Gon
 * and Dr. B, who are not in it, take Heihachi's: the 22-image packs of the
 * disc are all the same, F22), all in the catalogue
 * (tools/ttt1/hit_effect.py, hfx_pack: 'HFX6', version, images, side 64,
 * palettes 1 or one per image, flags, then the palettes and the 4-bit
 * images). They lie in the upper VRAM half (System 12 bits, mod_plugins.h),
 * in cells of 16 x 64 halfwords that no stage pack and not Unknown's wolf
 * use: y 768..959, x 544..1023 (all 28 Arcade Stages and TTT Stages files
 * measured, 73 free cells; tools/arcade_stages/pack.py keeps them free).
 * Player 1 takes row 768 and (544, 896), player 2 row 832, both palettes
 * the cell (560, 896); up to 36 images a player (F13), the rest of row 896.
 * TTT1's common sparks too (a landed hit's spray, a throw, a guard, the
 * knockdown smoke) and the poison mist, below.
 *
 * The game still draws its 32 x 32 sprite: fx_sprites_update (0x80076E70,
 * from 0x8007745C and the replay's 0x80077524) links one POLY_FT4 a living
 * sprite into the ordering table. Once it has, a copy in our packet memory
 * takes its place in the list, at the same place, size and colour (the same
 * size on screen: a design choice over twice the size, 2026-10-23),
 * reading the 64 x 64 image of the frame the game drew (read back from its
 * texture page and UV: frame k at 368/496 + 8 (k % 2), 32 (k / 2)). The
 * pack is the one whose 32 x 32 is in VRAM: the guest's once placed, a
 * cinematic's own `effect` (Jin's red lightning: Jin's), else the native's
 * of the fighter's ID, Devil Jin's being Jin's red lightning (a design
 * choice). It replaces the former Jin red lightning mod. The game's memory
 * is not written, only the link to its quad; without the mod, a .hfx, or on
 * a renderer without the upper half (Vulkan), the 32 x 32 plays as before.
 * The half is made at activation (before the renderer starts) for a roster
 * at import version 10 or later only. */
enum { HFX_MAX=36, HFX_SIDE=64, HFX_IMAGE=HFX_SIDE*HFX_SIDE/2, HFX_PAL_X=560, HFX_PAL_Y=896,
       HFX_PALETTE_FADE=1, HFX_BLENDED=2 /* opaque and half-transparent texels, not light (hfx_swap) */,
       HFX_LAYERS=4 /* several layers, in a file beside it (read_hfl) */, HFX_VERSION=10 /* TTT1_IMPORT_VERSION that brings the packs */ };
enum { FX_PRIMS=0x800a34c8u };
enum { FX_SPRITE=64, FX_PRIM=40 };
static struct { int on,tried; uint32_t packets; const unsigned char *placed[2]; } hfx;
/* The strong-hit effects play to their end while TTT Hitspark is on (B139, __wrap_func_80076884). */
static int full_strong_hits=-1;
/* Tekken 3's cast by ID (tools/ttt1_hitspark.py NATIVES): Gon (17) and Dr. B
 * (19) have none of their own, Heihachi's is theirs (native_hfx). */
#define HFX_NAME_F(id, NAME, key, files, shown) files,
#define HFX_NAME_N(id, NAME, key, shown) NULL,
static const char *const hfx_native_names[]={ TEKKEN3_T3_ROSTER_0_16(HFX_NAME_F, HFX_NAME_N)
    TEKKEN3_T3_ROSTER_17_19(HFX_NAME_F, HFX_NAME_N) TEKKEN3_T3_ROSTER_20(HFX_NAME_F, HFX_NAME_N) };
enum { HFX_NATIVES=sizeof hfx_native_names/sizeof *hfx_native_names };
static Hfx hfx_natives[HFX_NATIVES];static int hfx_native_tried[HFX_NATIVES];
static void hfx_cell(unsigned p,unsigned k,unsigned *x,unsigned *y) {
    if(k>=30) { *x=(p?672:576)+16*(k-30); *y=896; return; }
    if(p) { *x=544+16*k; *y=832; return; }
    if(k==29) { *x=544; *y=896; return; }
    *x=k<2?544+16*k:592+16*(k-2); *y=768;
}
static void hit_effect_64_activate(void) {
    const char *e=getenv("TEKKEN3_HIT_EFFECT_64"),*root=tekken3_ttt1_asset_root();
    if(full_strong_hits<0)full_strong_hits=1;
    if(e && !strcmp(e,"0")) { LOG_INFO("off (TEKKEN3_HIT_EFFECT_64=0)"); return; }
    if(!root)return;
    char path[4096];int version=0;
    if(snprintf(path,sizeof path,"%s/import-version.txt",root)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");
    if(f) { if(fscanf(f,"%d",&version)!=1)version=0; fclose(f); }
    if(version<HFX_VERSION) {
        LOG_INFO("off (TTT1 catalogue at import version %d, needs %d)",version,HFX_VERSION);
        return;
    }
    hfx.on=psx_mod_gpu_high_vram_enable();
    LOG_INFO("%s",hfx.on?"on, upper VRAM half made":"off: no upper VRAM half");
}
PSX_MOD_CONSTRUCTOR(register_ttt_hitspark) {
    (void)psx_mod_register_activation_plugin("tekken3.ttt-hitspark",hit_effect_64_activate);
}
/* <root>/<prefix>-hiteffect64.hfx, checked whole. */
static int read_hfx(const char *root,const char *prefix,const char *who,Hfx *out) {
    char path[4096];
    if(!root || snprintf(path,sizeof path,"%s/%s-hiteffect64.hfx",root,prefix)>=(int)sizeof path)return 0;
    FILE *f=fopen(path,"rb");
    if(!f) { LOG_WARNING("no %s, the strong-hit effect of %s stays 32 x 32",path,who); return 0; }
    enum { MOST=16+32*HFX_MAX+HFX_MAX*HFX_IMAGE };
    unsigned char *p=malloc(MOST+1);
    size_t n=p?fread(p,1,MOST+1,f):0;fclose(f);
    unsigned images=n>=16?p[6]|p[7]<<8:0,palettes=n>=16?p[10]|p[11]<<8:0;
    if(!p || n<16 || memcmp(p,"HFX6",4) || (p[4]|p[5]<<8)!=1 || (p[8]|p[9]<<8)!=HFX_SIDE ||
       !images || images>HFX_MAX || (palettes!=1 && palettes!=images) ||
       n!=16+32u*palettes+(size_t)images*HFX_IMAGE) {
        LOG_WARNING("%s is not a 64 x 64 effect pack, that of %s stays 32 x 32",path,who);
        free(p); return 0;
    }
    out->data=p;out->images=images;out->palettes=palettes;out->flags=p[12]|p[13]<<8;out->bytes=(unsigned)n;
    LOG_INFO("%s, %u images, %u palette(s)",who,images,palettes);
    return 1;
}
static void guest_layers(unsigned s,const char *root,const char *prefix);
static void load_hit_effect_64(unsigned s,const char *root) {
    char prefix[256];
    if(!hfx.on || snprintf(prefix,sizeof prefix,"%s",tekken3_guest_data_prefix_for(s))>=(int)sizeof prefix)return;
    read_hfx(root,prefix,tekken3_guest_name_for(s),&tekken3_ttt1_guest_hit_effect(s,0)->hfx);
    guest_layers(s,root,prefix);
}
static const Hfx *native_hfx(unsigned id) {
    if(id==17 || id==19)id=13;            /* Gon and Dr. B: their T3 pack is Heihachi's, byte for byte */
    if(id>=HFX_NATIVES || !hfx_native_names[id])return NULL;
    if(!hfx_native_tried[id]) {
        char prefix[64];
        hfx_native_tried[id]=1;
        snprintf(prefix,sizeof prefix,"%s-TTT1",hfx_native_names[id]);
        read_hfx(tekken3_ttt1_asset_root(),prefix,hfx_native_names[id],&hfx_natives[id]);
    }
    return hfx_natives[id].data?&hfx_natives[id]:NULL;
}
/* A cinematic's own pack, <Name>-TTT1-hiteffect.tim: that native's ID, -1 none. */
static int cine_native(const char *file) {
    const char *base=file,*end;
    for(const char *c=file;*c;c++)if(*c=='/' || *c=='\\')base=c+1;
    if(!(end=strstr(base,"-TTT1-hiteffect")))return -1;
    for(unsigned id=0;id<HFX_NATIVES;id++)
        if(hfx_native_names[id] && strlen(hfx_native_names[id])==(size_t)(end-base) &&
           !strncmp(base,hfx_native_names[id],(size_t)(end-base)))return (int)id;
    return -1;
}
static const Hfx *cine_hfx(const char *file) {
    int id=cine_native(file);
    return id<0?NULL:native_hfx((unsigned)id);
}
/* PS2 EFFECTS (src/tekken3_ttt1_ps2_laser.c): the
 * Mishima's TTT PS2 strong-hit effects instead of TTT1's, read on the
 * player's PS2 disc (tools/ps2/ttt_hitspark_ps2.py): Jin and Heihachi (the
 * natives, IDs 9 and 13), Kazuya, Devil and Angel (the guests); not Devil
 * Jin (later, a design choice). And Unknown's own (F33: her ghostly face,
 * whatever style she copies: her data prefix stays Unknown-TTT1). Lei's and
 * Mokujin's (the natives, IDs 2 and 15) and Ganryu's (the guest) too (F48):
 * Mokujin's leaves and Ganryu's rocks are not light, their pack is blended
 * (HFX_BLENDED). At most
 * 32 images for the Mishima (the conversion's choice), Unknown's 34, Lei's
 * and Mokujin's 35: past
 * the game's 2 x 16 cells the frame is the sprite's age (fighter_frame);
 * their length goes to the player's effect
 * entry (ps2_hfx_lengths). In a fight (state 8) and in the Embus (B131,
 * GH#176): Tekken 3's (state 6), whose player 1 plays Jin's part, the native
 * or the guest cast in it (Kazuya), and the TTT Embu (a cinematic in state
 * 8), whose `effect` is Jin's. The endings keep their own TTT1 pack. */
/* At most 35: past 32, the palettes go in the last image cell (hfx_palette_at). */
enum { PS2_HFX_MOST=HFX_MAX-1 };
static const char *const ps2_hfx_names[]={"Jin","Heihachi","Kazuya","Devil","Angel","Unknown","Ganryu","Lei","Mokujin",
    "Paul","Law","King","Yoshimitsu","Nina","Hwoarang","Xiaoyu","Eddy","Julia","Kuma","Panda","Bryan","Ogre","Gunjack",
    "Anna","Trueogre","Roger","Alex","Jack2","Pjack","Michelle","Wang","Lee","Armorking","Kunimitsu","Jun","Bruce","Baek",
    "Tetsujin"};
enum { PS2_HFX=sizeof ps2_hfx_names/sizeof *ps2_hfx_names };
static int ps2_hfx_named(const char *name,size_t n) {
    for(int k=0;k<PS2_HFX;k++)if(strlen(ps2_hfx_names[k])==n && !strncmp(name,ps2_hfx_names[k],n))return k;
    return -1;
}
/* The pack of a Tekken 3 fighter's ID, by its files' name (Panda: Kuma's second outfit); -1 none. */
static int ps2_hfx_native(int id,unsigned costume) {
    if(id==TEKKEN3_T3_KUMA && costume==1)return ps2_hfx_named("Panda",5);
    if(id<0 || id>=HFX_NATIVES || !hfx_native_names[id])return -1;
    return ps2_hfx_named(hfx_native_names[id],strlen(hfx_native_names[id]));
}
static Hfx ps2_hfx[PS2_HFX];static int ps2_hfx_tried[PS2_HFX];
/* An effect of several layers (F48): on the PS2 most fighters' strong-hit
 * effect is an animation and tens of particles around it, or particles only
 * (Xiaoyu, Eddy), each a square that faces the camera. <Name>-PS2-hitlayers.hfl
 * beside the pack (tools/ps2/ttt_hitspark_ps2.py composed_files; the pack's
 * flag HFX_LAYERS): 'HFL1', u16 version 1, layers, frames of the longest, 0;
 * a layer: u16 frames, u16 its turn, then 10 bytes a frame: s16 x, y, z from
 * the hit (y up, z the way the blow goes, the game's units), u16 the square's
 * side, u8 its light (128: the image as it is, 255 twice as bright), u8 its
 * image in the pack (HFL_NO_IMAGE: nothing that frame). Every layer starts
 * with the effect. The turn (0 in the PS2 files: the square upright) is the
 * square's turn on the screen, HFL_TURN_ANY: a turn drawn at random each
 * time the effect starts, kept to its end (DR draws its own strong-hit effect
 * on several squares so turned: Devil Jin's lightning on three,
 * tools/psp/dr_v2/effects.py). A Dark Resurrection pack of moves has its
 * <prefix>-hitlayers.hfl beside its pack in the same format. */
enum { HFL_KEY=10, HFL_NO_IMAGE=0xff, LAYER_MOST=128, HFL_BYTES=16+LAYER_MOST*(4+64*HFL_KEY), HFL_TURN_ANY=0xffff };
typedef struct { const unsigned char *keys; unsigned frames,turn; } HflLayer;
typedef struct { unsigned char *data; unsigned layers,length; HflLayer layer[LAYER_MOST]; } Hfl;
static Hfl ps2_hfl[PS2_HFX];
/* A pack of moves' layers (moves_hfx_for), and the pack they go with. */
static Hfl moves_hfl[2];static const Hfx *moves_hfl_pack[2];
static int read_hfl(const char *root,const char *name,const char *suffix,unsigned images,Hfl *out) {
    char path[4096];
    if(!root || snprintf(path,sizeof path,"%s/%s%s",root,name,suffix)>=(int)sizeof path)return 0;
    FILE *f=fopen(path,"rb");
    unsigned char *p=f?malloc(HFL_BYTES+1):NULL;
    size_t n=p?fread(p,1,HFL_BYTES+1,f):0,at=12;
    if(f)fclose(f);
    unsigned layers=n>=12?p[6]|p[7]<<8:0,length=n>=12?p[8]|p[9]<<8:0;
    int good=p && n>=12 && n<=HFL_BYTES && !memcmp(p,"HFL1",4) && (p[4]|p[5]<<8)==1 && layers && layers<=LAYER_MOST && length;
    for(unsigned l=0;good && l<layers;l++) {
        unsigned frames=at+4<=n?p[at]|p[at+1]<<8:0;
        good=frames && frames<=length && at+4+(size_t)frames*HFL_KEY<=n;
        for(unsigned t=0;good && t<frames;t++) {
            unsigned image=p[at+4+t*HFL_KEY+9];
            good=image<images || image==HFL_NO_IMAGE;
        }
        out->layer[l]=(HflLayer){p+at+4,frames,at+4<=n?p[at+2]|p[at+3]<<8:0};
        at+=4+(size_t)frames*HFL_KEY;
    }
    if(!good || at!=n) {
        LOG_AS(WARNING, "PS2 effects", "no layers of %s (%s), the pack is not played",name,path);
        free(p); memset(out,0,sizeof *out); return 0;
    }
    out->data=p;out->layers=layers;out->length=length;
    LOG_AS(INFO, "PS2 effects", "%s, %u layers over %u frames",name,layers,length);
    return 1;
}
/* The PS2 effects play without their points (GH#299, a design choice, 2026-12-25): on the PS2 most of them scatter
 * where the blow lands or fly back from it, which reads as a fault beside Tekken 3's own sparks. A point is a layer
 * of one image all along, less than half as wide as the effect's widest animation. An effect made of flying pieces
 * only keeps them all: Xiaoyu's and Eddy's have no animation, Alex's and Roger's nothing else, and Jun's one image
 * is her wide flash. The effect lasts as long as what stays. */
static void drop_points(Hfl *h) {
    unsigned wide[LAYER_MOST],images[LAYER_MOST],widest=0,kept=0,length=0;
    for(unsigned l=0;l<h->layers;l++) {
        unsigned first=HFL_NO_IMAGE;
        wide[l]=images[l]=0;
        for(unsigned t=0;t<h->layer[l].frames;t++) {
            const unsigned char *key=h->layer[l].keys+t*HFL_KEY;
            unsigned side=key[6]|key[7]<<8;
            if(key[9]==HFL_NO_IMAGE || !side || !key[8])continue;
            if(side>wide[l])wide[l]=side;
            if(first==HFL_NO_IMAGE) { first=key[9];images[l]=1; }
            else if(key[9]!=first)images[l]=2;
        }
        if(images[l]>1 && wide[l]>widest)widest=wide[l];
    }
    if(!widest)return;
    for(unsigned l=0;l<h->layers;l++) {
        if(images[l]<2 && 2*wide[l]<widest)continue;
        if(h->layer[l].frames>length)length=h->layer[l].frames;
        h->layer[kept++]=h->layer[l];
    }
    h->layers=kept;h->length=length;
}
/* A guest's own pack of several layers (a DR character's, <prefix>-hitlayers.hfl beside its pack): read with the
 * pack; without them the pack is not played. */
static Hfl guest_hfl[2];static const Hfx *guest_hfl_pack[2];
static void guest_layers(unsigned s,const char *root,const char *prefix) {
    if(s>1)return;
    Hfx *h=&tekken3_ttt1_guest_hit_effect(s,0)->hfx;
    free(guest_hfl[s].data);memset(&guest_hfl[s],0,sizeof guest_hfl[s]);guest_hfl_pack[s]=NULL;
    if(!h->data || !(h->flags&HFX_LAYERS))return;
    if(read_hfl(root,prefix,"-hitlayers.hfl",h->images,&guest_hfl[s]))guest_hfl_pack[s]=h;
    else { free(h->data);memset(h,0,sizeof *h); }
}
/* The layers of a pack, NULL for an effect of one animation. */
static const Hfl *hfx_layers(const Hfx *h) {
    for(unsigned k=0;k<PS2_HFX;k++)if(h==&ps2_hfx[k])return ps2_hfl[k].data?&ps2_hfl[k]:NULL;
    for(unsigned p=0;p<2;p++)if(h && h==moves_hfl_pack[p])return moves_hfl[p].data?&moves_hfl[p]:NULL;
    for(unsigned p=0;p<2;p++)if(h && h==guest_hfl_pack[p])return guest_hfl[p].data?&guest_hfl[p]:NULL;
    return NULL;
}
/* The frames an effect lasts: its layers', else one an image. */
static unsigned hfx_frames(const Hfx *h) {
    const Hfl *l=hfx_layers(h);
    return l?l->length:h->images;
}
/* The light a PS2 pack casts on the models (B132, GH#180): the colour of
 * its pixels, each image in its own palette, summed over the pack, the
 * strongest channel at 255 like Tekken 3's lights (Angel's gold, Jin's
 * red). The pack has none of its own; the header's it replaced was the
 * TTT1 effect's, Tekken 3's blue for every Mishima. */
static uint8_t ps2_hfx_rgb[PS2_HFX][3];static int ps2_hfx_lit[PS2_HFX];
static int hfx_light(const Hfx *h,uint8_t rgb[3]) {
    const unsigned char *palettes=h->data+16,*pixels=palettes+32*h->palettes;
    uint64_t sum[3]={0,0,0},top=0;
    for(unsigned k=0;k<h->images;k++) {
        const unsigned char *pal=palettes+32*(h->palettes==h->images?k:0);
        for(unsigned i=0;i<2*HFX_IMAGE;i++) {
            unsigned c=pixels[k*HFX_IMAGE+i/2]>>4*(i&1)&15,v=pal[2*c]|pal[2*c+1]<<8;
            sum[0]+=(v&31)<<3;sum[1]+=(v>>5&31)<<3;sum[2]+=(v>>10&31)<<3;
        }
    }
    for(unsigned c=0;c<3;c++)if(sum[c]>top)top=sum[c];
    if(!top)return 0;
    for(unsigned c=0;c<3;c++)rgb[c]=(uint8_t)(sum[c]*255/top);
    return 1;
}
static void ps2_hfx_light(unsigned which) {
    if(!(ps2_hfx_lit[which]=hfx_light(&ps2_hfx[which],ps2_hfx_rgb[which])))return;
    LOG_AS(INFO, "PS2 effects", "%s, light %u, %u, %u",ps2_hfx_names[which],
            ps2_hfx_rgb[which][0],ps2_hfx_rgb[which][1],ps2_hfx_rgb[which][2]);
}
/* Devil Jin keeps his own effects. A native on its TTT1 model (F32) has the PS2 pack of its ID,
 * as on its PS1 model: E1 had left Jin and Heihachi without it, unseen while the TTT1 models
 * were optional, every Jin and Heihachi once they were the default (E6). */
static const Hfx *ps2_hfx_for(unsigned p) {
    unsigned state=tekken3_screen();
    if(!hfx.on || (state!=TEKKEN3_SCREEN_FIGHT && state!=TEKKEN3_SCREEN_EMBU) || !tekken3_ps2_effects_on() || tekken3_jin_drawn_player(p))return NULL;
    int which=-1;
    const char *own=embu_effect_file(p);
    if(own && *own && tekken3_cine_frame()>=0) {
        which=ps2_hfx_native(tekken3_cine_trigger_embu()?cine_native(own):-1,0);
    } else if(state==TEKKEN3_SCREEN_EMBU?tekken3_ttt1_embu_effect_guest(p):hit_effect_in_fight[p]) {
        const char *prefix=tekken3_guest_data_prefix_for(p);
        size_t n=prefix?strlen(prefix):0;
        if(n>5 && !strcmp(prefix+n-5,"-TTT1"))which=ps2_hfx_named(prefix,n-5);
    } else {
        which=ps2_hfx_native((int)tekken3_actor_half(p,TEKKEN3_ACTOR_ID),tekken3_actor_half(p,TEKKEN3_ACTOR_COSTUME));
    }
    if(which<0)return NULL;
    if(!ps2_hfx_tried[which]) {
        char prefix[32];
        ps2_hfx_tried[which]=1;
        snprintf(prefix,sizeof prefix,"%s-PS2",ps2_hfx_names[which]);
        Hfx *h=&ps2_hfx[which];
        if(read_hfx(tekken3_ps2_effects_dir(),prefix,ps2_hfx_names[which],h) && (h->images>PS2_HFX_MOST || h->palettes!=h->images)) {
            LOG_AS(INFO, "PS2 effects", "the pack of %s has %u images (%u most), TTT1's stays",ps2_hfx_names[which],
                    h->images,PS2_HFX_MOST);
            free(h->data);memset(h,0,sizeof *h);
        }
        if(h->data && (h->flags&HFX_LAYERS)) {
            if(read_hfl(tekken3_ps2_effects_dir(),ps2_hfx_names[which],"-PS2-hitlayers.hfl",h->images,&ps2_hfl[which])) {
                unsigned all=ps2_hfl[which].layers;
                drop_points(&ps2_hfl[which]);
                LOG_AS(INFO, "PS2 effects", "%s, %u points left out, %u frames",ps2_hfx_names[which],
                       all-ps2_hfl[which].layers,ps2_hfl[which].length);
            }
            else { free(h->data);memset(h,0,sizeof *h); }
        }
        if(h->data)ps2_hfx_light((unsigned)which);
    }
    return ps2_hfx[which].data?&ps2_hfx[which]:NULL;
}
/* A pack of moves that brings its fighter's strong-hit effect: a Dark
 * Resurrection moveset shows DR's own images, not TTT1's (a design choice,
 * 2026-11-28; tools/psp/dr_v2/effects.py). <moves prefix>-hiteffect64.hfx
 * beside the pack, for a native on that pack in a fight (mode 4, or Jin on
 * his DR body: the effect follows the moves, not the model; a guest's
 * effect follows its data prefix, a TTT1 pack of moves has none of its
 * own). Played as a PS2 pack is, and ahead of it: in place of the native's
 * TTT1 effect, at its own length (the player's effect entry,
 * ps2_hfx_lengths), casting the light of its colours. Without the file,
 * nothing changes. */
typedef struct { Hfx pack; char prefix[64]; uint8_t rgb[3]; int lit; } MovesHfx;
static MovesHfx moves_hfx[2];
static const Hfx *moves_hfx_for(unsigned p) {
    if(!hfx.on || p>1 || tekken3_screen()!=TEKKEN3_SCREEN_FIGHT ||
       !tekken3_player_on_own_pack(tekken3_player(p)) || !tekken3_ttt1_pack_loaded(p))
        return NULL;
    const char *prefix=tekken3_guest_moves_prefix_for(p),*root=tekken3_ttt1_asset_root();
    size_t n=prefix?strlen(prefix):0;
    MovesHfx *m=&moves_hfx[p];
    if(!root || n<6 || n>=sizeof m->prefix || !strcmp(prefix+n-5,"-TTT1"))return NULL;
    if(strcmp(m->prefix,prefix)) {
        char path[4096];
        free(m->pack.data);memset(m,0,sizeof *m);memcpy(m->prefix,prefix,n+1);
        free(moves_hfl[p].data);memset(&moves_hfl[p],0,sizeof moves_hfl[p]);moves_hfl_pack[p]=NULL;
        FILE *f=snprintf(path,sizeof path,"%s/%s-hiteffect64.hfx",root,prefix)<(int)sizeof path?fopen(path,"rb"):NULL;
        if(!f)return NULL;
        fclose(f);
        Hfx *h=&m->pack;
        if(read_hfx(root,prefix,prefix,h) && h->images>PS2_HFX_MOST && h->palettes==h->images) {
            LOG_INFO("the pack of %s has %u images (%u most), the fighter's own stays",prefix,
                    h->images,PS2_HFX_MOST);
            free(h->data);memset(h,0,sizeof *h);
        }
        if(h->data && (h->flags&HFX_LAYERS)) {
            if(read_hfl(root,prefix,"-hitlayers.hfl",h->images,&moves_hfl[p]))moves_hfl_pack[p]=h;
            else { free(h->data);memset(h,0,sizeof *h); }
        }
        if(h->data && (m->lit=hfx_light(h,m->rgb)))
            LOG_INFO("%s, light %u, %u, %u",prefix,m->rgb[0],m->rgb[1],m->rgb[2]);
    }
    return m->pack.data?&m->pack:NULL;
}
/* The pack played in place of the fighter's own: its moves', else PS2 EFFECTS'. */
static const Hfx *own_hfx_for(unsigned p) {
    const Hfx *h=moves_hfx_for(p);
    return h?h:ps2_hfx_for(p);
}
/* The player's effect entry (0x800A35C8 + 16 * player, set at each round
 * from the 6-byte headers at 0x80027950: frames, then the light's RGB):
 * while a PS2 pack plays, our own header, its length and its light (the
 * pack's, else the header's it replaces); the entry given back once the
 * pack is no longer the player's. Every frame before the effects are
 * stepped. */
static uint32_t ps2_hfx_ours[2],ps2_hfx_replaced[2];
static const Hfx *ps2_hfx_playing[2];
static void ps2_hfx_header_light(unsigned p) {
    const Hfx *h=ps2_hfx_playing[p];
    if(!h)return;
    int moves=h==&moves_hfx[p].pack;
    const uint8_t *rgb=moves?moves_hfx[p].rgb:ps2_hfx_rgb[h-ps2_hfx];
    if(!(moves?moves_hfx[p].lit:ps2_hfx_lit[h-ps2_hfx]))return;
    for(unsigned k=0;k<3;k++)
        if(psx_mod_read_byte(ps2_hfx_ours[p]+2+k)!=rgb[k])psx_mod_write_byte(ps2_hfx_ours[p]+2+k,rgb[k]);
}
static void ps2_hfx_lengths(void) {
    uint32_t *ours=ps2_hfx_ours,*replaced=ps2_hfx_replaced;
    for(unsigned p=0;p<2;p++) {
        uint32_t at=TEKKEN3_EFFECT_ROWS+p*16,now=psx_mod_read_word(at);
        const Hfx *h=ps2_hfx_playing[p]=own_hfx_for(p);
        if(!h) {
            if(ours[p] && now==ours[p])psx_mod_write_word(at,replaced[p]);
            continue;
        }
        if(!ours[p] && !(ours[p]=psx_mod_alloc_guest_memory(8,4))) {
            LOG_AS(WARNING, "PS2 effects", "no guest memory for P%u's effect header, TTT1's length stays",p+1);
            continue;
        }
        if(now!=ours[p]) {
            replaced[p]=now;
            for(unsigned k=2;k<6;k++)psx_mod_write_byte(ours[p]+k,psx_mod_read_byte(now+k));
            psx_mod_write_word(at,ours[p]);
        }
        /* The pack can change under it: the Embu's guest is known a few frames in. */
        if(psx_mod_read_half(ours[p])!=hfx_frames(h))psx_mod_write_half(ours[p],(uint16_t)hfx_frames(h));
        ps2_hfx_header_light(p);
    }
}
/* The Embu sets a guest's header every frame (tekken3_ttt1_roster.c,
 * embu_effect_headers), the game spawning an effect in between: under a
 * PS2 pack it becomes the header ours replaces, the length and the light
 * left ours (its light only for a pack without one). 1 if player p's
 * entry holds ours. */
int tekken3_ps2_hfx_header_under(unsigned p,uint32_t header) {
    uint32_t ours=p<2?ps2_hfx_ours[p]:0;
    if(!ours || psx_mod_read_word(TEKKEN3_EFFECT_ROWS+p*16)!=ours)return 0;
    ps2_hfx_replaced[p]=header;
    for(unsigned k=2;k<6;k++)psx_mod_write_byte(ours+k,psx_mod_read_byte(header+k));
    ps2_hfx_header_light(p);
    return 1;
}
/* The 64 x 64 of the 32 x 32 now in player p's VRAM rectangle. An Embu
 * guest in Jin's or Yoshimitsu's part has its own there, whatever
 * hit_effect_in_fight says: the fight tick clears that for a player off TTT1
 * moves, which an Embu guest is, once a fight with a guest has left the
 * TTT1 characters on (Kunimitsu drew Yoshimitsu's 64 x 64, Kazuya Jin's red
 * lightning: GH#29 again, B115). */
static const Hfx *hit_effect_64_pack(unsigned p) {
    if(tekken3_ttt1_tiles_up())return NULL;
    const Hfx *ps2=own_hfx_for(p);
    if(ps2)return ps2;
    const char *own=embu_effect_file(p);
    if(own && *own && tekken3_cine_frame()>=0)return cine_hfx(own);
    const Hfx *guest=&tekken3_ttt1_guest_hit_effect(p,0)->hfx;
    if(hit_effect_in_fight[p] || tekken3_ttt1_embu_effect_guest(p))return guest->data?guest:NULL;
    return native_hfx(tekken3_actor_half(p,TEKKEN3_ACTOR_ID));
}
/* A pack in its cells (image k at cells[k], palette p at row pal_y + p of
 * column pal_x), unless the upper half already holds it (it is in save
 * states: one taken before F12, or with another fighter, is caught). */
typedef struct { uint16_t x,y; } HfxCell;
/* Palette k of a pack at (pal_x, pal_y + k), 32 rows a player in the cell
 * (560, 896); past them (a PS2 pack longer than the game's 2 x 16 cells,
 * Unknown's 34 images, F33) in the first rows of the player's last image
 * cell (HFX_MAX - 1), which such a pack never fills (PS2_HFX_MOST). */
enum { HFX_PAL_ROWS=32 };
static void hfx_palette_at(const HfxCell *cells,unsigned pal_x,unsigned pal_y,unsigned k,unsigned *x,unsigned *y) {
    if(k<HFX_PAL_ROWS) { *x=pal_x;*y=pal_y+k; return; }
    *x=cells[HFX_MAX-1].x;*y=cells[HFX_MAX-1].y+k-HFX_PAL_ROWS;
}
static void place_hfx(const Hfx *h,const HfxCell *cells,unsigned pal_x,unsigned pal_y,
                      const unsigned char **placed,const char *who) {
    const uint16_t *hi=gpu_high_vram_pixels();
    const unsigned char *pal=h->data+16,*img=pal+32*h->palettes;
    int same=hi!=NULL;
    unsigned px,py;
    for(unsigned k=0;same && k<h->palettes;k++) {
        hfx_palette_at(cells,pal_x,pal_y,k,&px,&py);
        same=!memcmp(hi+(size_t)(py-512)*1024+px,pal+32*k,32);
    }
    for(unsigned k=0;same && k<h->images;k++)
        for(unsigned row=0;same && row<HFX_SIDE;row++)
            same=!memcmp(hi+(size_t)(cells[k].y-512+row)*1024+cells[k].x,img+k*HFX_IMAGE+row*32,32);
    if(same)return;
    for(unsigned k=0;k<h->palettes;k++) {
        hfx_palette_at(cells,pal_x,pal_y,k,&px,&py);
        psx_mod_gpu_high_vram_upload((int)px,(int)py,16,1,(const uint16_t*)(pal+32*k));
    }
    for(unsigned k=0;k<h->images;k++)
        psx_mod_gpu_high_vram_upload(cells[k].x,cells[k].y,16,HFX_SIDE,(const uint16_t*)(img+k*HFX_IMAGE));
    if(*placed!=h->data)
        LOG_INFO("%s, %u images in the upper VRAM half",who,h->images);
    *placed=h->data;
}
static HfxCell hfx_player_cells[2][HFX_MAX];
static const HfxCell *player_cells(unsigned p) {
    if(!hfx_player_cells[0][0].x)
        for(unsigned q=0;q<2;q++)for(unsigned k=0;k<HFX_MAX;k++) {
            unsigned x,y;hfx_cell(q,k,&x,&y);
            hfx_player_cells[q][k]=(HfxCell){(uint16_t)x,(uint16_t)y};
        }
    return hfx_player_cells[p];
}
/* TTT1's common sparks (tools/ttt1_hitspark.py COMMON), in place of the
 * boxes of T3's set 2 (fighter_tim_vram_table 0x800279EC + 2 * 48: each its
 * palette x and first image), each at its TTT1 length (a design choice):
 *   0 a landed hit's spray ((896, 256), every landed hit: 0x80076C28), row 28;
 *   1 a throw's pink spark ((920, 352), move property 9 and "no attack"
 *     hits, 0x800448E0), row 29 (F22);
 *   2 a guarded hit's sparks ((896, 448), 0x800448E0), row 30;
 *   3 the knockdown smoke ((968, 288), property 10, and the six puffs of
 *     fx_scatter at each fall, below), row 33 (F22).
 * The poison mist (decor effect type 10, below) takes TTT1's: the smoke's
 * images in a palette of its own (Mist-TTT1-hiteffect64.hfx); Dr. B's
 * Doctor Breath, not in TTT1, the smoke's images in a yellow-green made from
 * the smoke's palette (smoke_breath_palette, B146).
 * Their cells in the upper half are placed with each stage pack, around it
 * (tekken3_stage_high_vram_used), outside the F12 cells and Unknown's wolf:
 * the smoke's 30 images stay in theirs (the puffs and the mist share them);
 * the spray, the throw and the guard are written image by image into a cell
 * a sprite and a frame buffer (6: what one buffer drew is not written while
 * the other is built; the renderers read the half at the next draw); one
 * cell of palettes. 37 cells, of the 75 free with the fullest stage (TTT 14;
 * F12 kept the spray's and the guard's 61 images in place). T3 plays 27, 21,
 * 25 and 27 images (box k's header 0x800279D4 + 6 k), but 0x8007641C points
 * the guard's entry (0x800A3600) at box 1's header: while ours can be drawn,
 * box 1's header is the throw's and the guard's entry goes to box 2's, read
 * by no one else. Their own lengths otherwise. */
enum { SPARK_BOXES=4, SPARK_SMOKE=3, SMOKE_FRAMES=30, MIST_FRAMES=21, MIST_ROW=SPARK_BOXES, BREATH_ROW=SPARK_BOXES+1,
       SPARK_CELLS=2*3+SMOKE_FRAMES+1 };
enum { SPARK_HEADER=0x800279d4u, GUARD_ENTRY=0x800a3600u };
static const struct { const char *name; unsigned clut_x,vram_x,vram_y,stock; } hfx_sparks[SPARK_BOXES]={
    {"Spark",32,896,256,27},{"Throw",48,920,352,21},{"Guard",64,896,448,25},{"Smoke",80,968,288,27}};
static struct {
    Hfx pack[SPARK_BOXES],mist; int tried,ready; unsigned generation;
    HfxCell stream[2][3],smoke[SMOKE_FRAMES],pal; const unsigned char *placed;
    unsigned char mist_image[MIST_FRAMES];      /* the smoke's image of each of the mist's */
} sparks={.ready=-1};
static const uint16_t hfx_taken[][4]={{544,768,32,64},{592,768,432,64},{544,832,480,64},{544,896,224,64},
                                      {640,512,384,256} /* Unknown's wolf */};
static int spark_cell_free(int x,int y) {
    for(unsigned i=0;i<sizeof hfx_taken/sizeof *hfx_taken;i++) {
        const uint16_t *r=hfx_taken[i];
        if(x<r[0]+r[2] && r[0]<x+16 && y<r[1]+r[3] && r[1]<y+HFX_SIDE)return 0;
    }
    return !tekken3_stage_high_vram_used(x,y,16,HFX_SIDE);
}
static int sparks_ready(void) {
    unsigned g=tekken3_stage_high_vram_generation();
    if(sparks.ready>=0 && g==sparks.generation)return sparks.ready;
    sparks.generation=g;sparks.ready=0;sparks.placed=NULL;
    HfxCell got[SPARK_CELLS];unsigned n=0;
    for(int page=512;page<1024;page+=256)
        for(int x=0;x<1024;x+=16)
            for(int y=page;y<page+256;y+=HFX_SIDE)
                if(n<SPARK_CELLS && spark_cell_free(x,y))got[n++]=(HfxCell){(uint16_t)x,(uint16_t)y};
    if(n<SPARK_CELLS) {
        LOG_INFO("%u free cells beside this stage, the common sparks stay 32 x 32",n);
        return 0;
    }
    memcpy(sparks.stream,got,sizeof sparks.stream);
    memcpy(sparks.smoke,got+6,sizeof sparks.smoke);
    sparks.pal=got[SPARK_CELLS-1];
    return sparks.ready=1;
}
static const HfxCell *spark_cell(unsigned k) {
    return k<6?&sparks.stream[k/3][k%3]:k<6+SMOKE_FRAMES?&sparks.smoke[k-6]:&sparks.pal;
}
/* For other users of the upper half (the PS2 lasers of Devil and Angel): whether
 * rectangle x, y, w, h overlaps what TTT Hitspark takes there while it is on,
 * its fixed cells and the common sparks' 37 cells around the loaded stage
 * (placed now for this stage if they were not yet). Unknown's wolf (x
 * 640..1023, y 512..767) is never ours. Call it again when
 * tekken3_stage_high_vram_generation() changes. */
int tekken3_hit_effect_high_vram_used(int x,int y,int w,int h) {
    if(!hfx.on)return 0;
    for(unsigned i=0;i<4;i++) {                         /* hfx_taken without the wolf */
        const uint16_t *r=hfx_taken[i];
        if(x<r[0]+r[2] && r[0]<x+w && y<r[1]+r[3] && r[1]<y+h)return 1;
    }
    if(sparks_ready()!=1)return 0;
    for(unsigned k=0;k<SPARK_CELLS;k++) {
        const HfxCell *c=spark_cell(k);
        if(x<c->x+16 && c->x<x+w && y<c->y+HFX_SIDE && c->y<y+h)return 1;
    }
    return 0;
}
/* The pack of box s, when ours can be drawn. */
static const Hfx *spark_pack(unsigned s) {
    return sparks.ready==1 && sparks.pack[s].data?&sparks.pack[s]:NULL;
}
/* Once a frame, before any spark is made: the packs, their cells, T3's lengths. */
static void sparks_tick(void) {
    if(!sparks.tried) {
        sparks.tried=1;
        static const unsigned frames[SPARK_BOXES]={30,28,30,SMOKE_FRAMES};
        for(unsigned s=0;s<SPARK_BOXES;s++) {
            char prefix[32];snprintf(prefix,sizeof prefix,"%s-TTT1",hfx_sparks[s].name);
            if(read_hfx(tekken3_ttt1_asset_root(),prefix,hfx_sparks[s].name,&sparks.pack[s]) &&
               (sparks.pack[s].images!=frames[s] || sparks.pack[s].palettes!=1)) {
                LOG_WARNING("%s has %u images (%u wanted), it stays 32 x 32",hfx_sparks[s].name,
                        sparks.pack[s].images,frames[s]);
                free(sparks.pack[s].data);memset(&sparks.pack[s],0,sizeof sparks.pack[s]);
            }
        }
        /* The mist's images are the smoke's: each found there, or no mist. */
        const Hfx *smoke=&sparks.pack[SPARK_SMOKE],*mist=&sparks.mist;
        if(smoke->data && read_hfx(tekken3_ttt1_asset_root(),"Mist-TTT1","Mist",&sparks.mist)) {
            unsigned found=0;
            if(mist->images==MIST_FRAMES && mist->palettes==1)
                for(unsigned k=0;k<MIST_FRAMES;k++)
                    for(unsigned j=0;j<SMOKE_FRAMES;j++)
                        if(!memcmp(mist->data+48+k*HFX_IMAGE,smoke->data+48+j*HFX_IMAGE,HFX_IMAGE)) {
                            sparks.mist_image[k]=(unsigned char)j;found++;break;
                        }
            if(found!=MIST_FRAMES) {
                LOG_WARNING("the mist's images are not the smoke's, it stays 32 x 32");
                free(sparks.mist.data);memset(&sparks.mist,0,sizeof sparks.mist);
            }
        }
    }
    int ready=psx_mod_gpu_high_vram_ready() && sparks_ready();
    int ours[SPARK_BOXES];
    for(unsigned s=0;s<SPARK_BOXES;s++)ours[s]=ready && sparks.pack[s].data;
    for(unsigned s=0;s<SPARK_BOXES;s++) {
        unsigned want=ours[s]?sparks.pack[s].images:hfx_sparks[s].stock;
        if(s==2 && !ours[2] && ours[1])want=21;         /* the guard's own length, off box 1's header */
        uint32_t header=SPARK_HEADER+6*s;
        if(psx_mod_read_half(header)!=want)psx_mod_write_half(header,(uint16_t)want);
    }
    uint32_t entry=ours[1] || ours[2]?SPARK_HEADER+12:SPARK_HEADER+6;
    if(psx_mod_read_word(GUARD_ENTRY)!=entry)psx_mod_write_word(GUARD_ENTRY,entry);
}
/* Dr. B's Doctor Breath (B146): T3 draws its cloud (type 10, link 1) with
 * CLUT (96, 503), its grey smoke's (80, 503) turned yellow-green: red and
 * green the grey plus 3, blue far below, rising to the top shades (14, 14, 2)
 * ... (27, 27, 20). TTT1 made its purple mist the same way from its own
 * smoke (green dropped). TTT1 has no Dr. B: his colour, made from TTT1's
 * smoke palette with T3's blue curve, red = green = the grey L (5 bits), blue
 * 0 to L 12, (L - 12) x 7/8 to L 24, then 3 a step (L 28: 28, 28, 22). The
 * transparent entries and the semi-transparency bit stay. */
static void smoke_breath_palette(const uint16_t *smoke,uint16_t *out) {
    for(unsigned i=0;i<16;i++) {
        unsigned c=smoke[i],l=c&31,b=l>24?10+3*(l-24):l>12?(l-12)*7/8:0;
        if(b>l)b=l;
        out[i]=(c&0x7fff)?(uint16_t)((c&0x8000)|b<<10|l<<5|l):(uint16_t)c;
    }
}
/* The smoke's images and every palette in their cells, unless already there. */
static void sparks_place(void) {
    const Hfx *smoke=spark_pack(SPARK_SMOKE);
    if(smoke)place_hfx(smoke,sparks.smoke,sparks.pal.x,sparks.pal.y+SPARK_SMOKE,&sparks.placed,"Smoke");
    const uint16_t *hi=gpu_high_vram_pixels();
    uint16_t breath[16];
    for(unsigned s=0;s<=BREATH_ROW;s++) {
        const Hfx *h=s<SPARK_BOXES?spark_pack(s):s==MIST_ROW?(sparks.ready==1 && sparks.mist.data?&sparks.mist:NULL):smoke;
        if(!h || !hi)continue;
        const uint16_t *pal=(const uint16_t*)(h->data+16);
        if(s==BREATH_ROW) { smoke_breath_palette(pal,breath);pal=breath; }
        const uint16_t *row=hi+(size_t)(sparks.pal.y-512+s)*1024+sparks.pal.x;
        if(memcmp(row,pal,32))psx_mod_gpu_high_vram_upload(sparks.pal.x,sparks.pal.y+s,16,1,pal);
    }
}
/* Image k of pack h in cell c, unless it is there already. */
static void spark_stream(const HfxCell *c,const Hfx *h,unsigned k) {
    const uint16_t *hi=gpu_high_vram_pixels();
    const unsigned char *img=h->data+16+32*h->palettes+(size_t)k*HFX_IMAGE;
    if(!hi)return;
    for(unsigned row=0;row<HFX_SIDE;row++)
        if(memcmp(hi+(size_t)(c->y-512+row)*1024+c->x,img+row*32,32)) {
            psx_mod_gpu_high_vram_upload(c->x,c->y,16,HFX_SIDE,(const uint16_t*)img);
            return;
        }
}
/* Our packets, a frame buffer each: the three hit sprites, the 18 puffs, the mists, the ball's effects, then the
 * squares of the three hit sprites' layers (LAYER_MOST each). */
enum { SCATTER=0x8009e850u };
enum { SCATTER_SLOT=0x370, SCATTER_PUFFS=18, MIST_MOST=16, BALL_MOST=2,
       HFX_SWAPS=3+SCATTER_PUFFS+MIST_MOST+BALL_MOST, HFX_QUADS=HFX_SWAPS+3*LAYER_MOST };
static int hit_effect_64_packets(void) {
    /* The block is the state's after a load (tekken3_state.h): asked for when there is none, once if refused. */
    if(hfx.packets)return 1;
    if(hfx.tried)return 0;
    uint32_t a=psx_mod_alloc_gpu_dma_memory(2*HFX_QUADS*FX_PRIM,16);
    if(!a || !psx_mod_gpu_high_vram_source(a,2*HFX_QUADS*FX_PRIM)) {
        hfx.tried=1;
        LOG_WARNING("no packet memory, the strong-hit effects stay 32 x 32");
        return 0;
    }
    hfx.packets=a;
    return 1;
}
/* A quad the game linked, and what ours reads instead: the cell, the palette
 * (column, row), our packet's slot, and the pack's flags (it fades by its
 * palettes; it is blended). */
typedef struct { uint32_t prim; const HfxCell *cell; unsigned pal_x,pal_y,slot,flags;
                 const Hfl *layers; unsigned age,player; /* an effect of several layers: its frame, its fighter */
                 uint32_t seed; /* and the draw its turned layers take their turns from */
                 const int16_t *blow; /* the blow it was drawn for, on the ground (hfx_blows) */ } HfxSwap;
/* A layered effect's squares for one frame, written in our packets from `o`
 * and linked one to the next, the last one keeping the game's link; their
 * count (one at least: with nothing to show, a point). The PS2 program draws
 * each layer as a square facing the camera, at the hit plus the layer's
 * offset turned to the blow (blow_axes), its light added to the scene (128:
 * the image as it is, up to twice as bright); the file gives the square's
 * side and the offset in the fighters' units. Here the hit is where the game put its own sprite: that
 * quad's centre, and its size gives the scale of that depth (the game's
 * sprite is HIT_SPRITE_WIDE units wide and as high, fx_sprites_update); the
 * offset goes through the view's rotation (its rows made one long). The game's blending and its
 * flip stay; each square reads its image's cell and palette. */
#define HIT_SPRITE_WIDE (32*0x2e0b/500.0)
static double layer_scale(void) {
    static double scale;
    if(scale==0) {
        const char *e=getenv("TEKKEN3_PS2_LAYER_SCALE");     /* benches: the squares' size, 1 the PS2's */
        scale=e && atof(e)>0?atof(e):1;
    }
    return scale;
}
static int hfx_trace(void);
/* The turn of a layer for a draw (HFL_TURN_ANY), in 65536ths of a turn: the same for the effect's whole life. */
static unsigned layer_turn(uint32_t seed,unsigned l) {
    uint32_t h=(seed+0x9e3779b9u*(l+1))*0x85ebca6bu;
    h^=h>>13;h*=0xc2b2ae35u;h^=h>>16;
    return h&0xffff;
}
/* The ground axes of a layer's offset: z ahead, x to its side. The PS2 program (0x3A2B38, then 0x345978) turns the
 * offsets by the yaw of the hit record's vector, which the game computes too: the way the striking limb went, kept
 * from the spawn (hfx_blows) - not the line between the fighters, 40 to 90 degrees off it for a rising or a round
 * blow. Its x is ahead's quarter turn (-z, x). The line stands in for a blow without a ground direction. The squares
 * of a Dark Resurrection pack keep the line and the other side. */
static void blow_axes(const HfxSwap *s,double ahead[2],double side[2]) {
    unsigned p=s->player;
    int own=s->layers==&moves_hfl[p];
    double x=own?0:s->blow[0],z=own?0:s->blow[1];
    if(x==0 && z==0) {
        uint32_t mine=tekken3_actor(p)+TEKKEN3_ACTOR_BONES+0x14,other=tekken3_actor(!p)+TEKKEN3_ACTOR_BONES+0x14;
        x=(double)(int32_t)psx_mod_read_word(other)-(double)(int32_t)psx_mod_read_word(mine);
        z=(double)(int32_t)psx_mod_read_word(other+8)-(double)(int32_t)psx_mod_read_word(mine+8);
    }
    double far=sqrt(x*x+z*z);
    if(far<1) { x=1;z=0; } else { x/=far;z/=far; }
    ahead[0]=x;ahead[1]=z;
    side[0]=own?z:-z;side[1]=own?-x:x;
}
static unsigned layer_quads(const HfxSwap *s,uint32_t o) {
    uint32_t prim=s->prim;
    unsigned p=s->player,count=0;
    int x0=(int16_t)psx_mod_read_half(prim+8),y0=(int16_t)psx_mod_read_half(prim+10);
    int x3=(int16_t)psx_mod_read_half(prim+32),y3=(int16_t)psx_mod_read_half(prim+34);
    double cx=(x0+x3)/2.0,cy=(y0+y3)/2.0,kx=(x3-x0)/HIT_SPRITE_WIDE,ky=(y3-y0)/HIT_SPRITE_WIDE,r[3][3],norm[3];
    for(unsigned i=0;i<3;i++) {
        /* Its directions only: the game's matrix also stretches the picture's height, which ky already holds. */
        for(unsigned k=0;k<3;k++)r[i][k]=(int16_t)psx_mod_read_half(TEKKEN3_WORLD_VIEW+6*i+2*k)/4096.0;
        norm[i]=sqrt(r[i][0]*r[i][0]+r[i][1]*r[i][1]+r[i][2]*r[i][2]);
        if(norm[i]>0)for(unsigned k=0;k<3;k++)r[i][k]/=norm[i];
    }
    double ahead[2],right[2];
    blow_axes(s,ahead,right);
    unsigned tpage=psx_mod_read_half(prim+22),flip=psx_mod_read_byte(prim+12)>psx_mod_read_byte(prim+20);
    uint32_t code=psx_mod_read_word(prim+4)&0xff000000u,next=psx_mod_read_word(prim)&0xffffff;
    const HfxCell *cells=player_cells(p);
    for(unsigned l=0;l<s->layers->layers && count<LAYER_MOST;l++) {
        const HflLayer *layer=&s->layers->layer[l];
        if(s->age>=layer->frames)continue;
        const unsigned char *key=layer->keys+s->age*HFL_KEY;
        unsigned side=key[6]|key[7]<<8,light=key[8],image=key[9];
        if(image==HFL_NO_IMAGE || !side || !light)continue;
        double lx=(int16_t)(key[0]|key[1]<<8),ly=(int16_t)(key[2]|key[3]<<8),lz=(int16_t)(key[4]|key[5]<<8);
        double wx=ahead[0]*lz+right[0]*lx,wy=-ly,wz=ahead[1]*lz+right[1]*lx;
        double x=cx+kx*(r[0][0]*wx+r[0][1]*wy+r[0][2]*wz),y=cy+ky*(r[1][0]*wx+r[1][1]*wy+r[1][2]*wz);
        double half_w=fabs(kx)*side*layer_scale()/2,half_h=fabs(ky)*side*layer_scale()/2;
        if(half_w>511)half_w=511;
        if(half_h>255)half_h=255;
        int left=(int)floor(x-half_w+0.5),right=(int)floor(x+half_w+0.5),top=(int)floor(y-half_h+0.5),bottom=(int)floor(y+half_h+0.5);
        if(right<=left || bottom<=top || left<-1024 || right>1023 || top<-1024 || bottom>1023)continue;
        /* The corners: upright, else turned about the centre (in the square's own measure, then to pixels). */
        int cxs[4]={left,right,left,right},cys[4]={top,top,bottom,bottom};
        if(layer->turn) {
            double a=(layer->turn==HFL_TURN_ANY?layer_turn(s->seed,l):layer->turn)*(6.283185307179586/65536.0);
            double c=cos(a),sn=sin(a),hx=side*layer_scale()/2;
            int out=0;
            for(unsigned v=0;v<4;v++) {
                double ux=v&1?hx:-hx,uy=v&2?hx:-hx;
                cxs[v]=(int)floor(x+fabs(kx)*(ux*c-uy*sn)+0.5);cys[v]=(int)floor(y+fabs(ky)*(ux*sn+uy*c)+0.5);
                out|=cxs[v]<-1024 || cxs[v]>1023 || cys[v]<-1024 || cys[v]>1023;
            }
            if(out)continue;
        }
        uint32_t q=o+count*FX_PRIM;
        unsigned pal_x,pal_y,u=(cells[image].x%64)*4,v=cells[image].y%256,ul=flip?u+63:u,ur=flip?u:u+63;
        hfx_palette_at(cells,HFX_PAL_X,HFX_PAL_Y+32*p,image,&pal_x,&pal_y);
        unsigned clut=0x8000u|(pal_y-512)<<6|pal_x>>4;
        unsigned page=0x800u|(cells[image].y>=768?0x10u:0)|(tpage&0x60)|cells[image].x/64;
        psx_mod_write_word(q+4,code|light<<16|light<<8|light);
        psx_mod_write_word(q+8,(uint32_t)(uint16_t)cys[0]<<16|(uint16_t)cxs[0]);
        psx_mod_write_word(q+12,clut<<16|v<<8|ul);
        psx_mod_write_word(q+16,(uint32_t)(uint16_t)cys[1]<<16|(uint16_t)cxs[1]);
        psx_mod_write_word(q+20,page<<16|v<<8|ur);
        psx_mod_write_word(q+24,(uint32_t)(uint16_t)cys[2]<<16|(uint16_t)cxs[2]);
        psx_mod_write_word(q+28,(v+63)<<8|ul);
        psx_mod_write_word(q+32,(uint32_t)(uint16_t)cys[3]<<16|(uint16_t)cxs[3]);
        psx_mod_write_word(q+36,(v+63)<<8|ur);
        count++;
    }
    if(!count) {
        for(unsigned w=1;w<10;w++)psx_mod_write_word(o+4*w,psx_mod_read_word(prim+4*w));
        for(unsigned w=4;w<10;w+=2)psx_mod_write_word(o+4*w,psx_mod_read_word(prim+8));
        count=1;
    }
    for(unsigned k=0;k<count;k++)
        psx_mod_write_word(o+k*FX_PRIM,9u<<24|(k+1<count?(o+(k+1)*FX_PRIM)&0xffffff:next));
    if(hfx_trace())LOG_TRACE(TEKKEN3_TRACE_HITSPARK, "layers of P%u frame %u: %u squares at (%.1f, %.1f), %.4f x %.4f pixels a unit, the view's rows %.3f %.3f %.3f long, blow (%d, %d), ahead (%.3f, %.3f), side (%.3f, %.3f)",
                           p+1,s->age,count,cx,cy,kx,ky,norm[0],norm[1],norm[2],s->blow[0],s->blow[1],ahead[0],ahead[1],right[0],right[1]);
    return count;
}
/* Each quad's place in the ordering table (one walk from its last tag), then
 * a copy in our packet memory takes it: same place, size and colour, the
 * game's blending, the upper half's cell and palette. A quad linked right
 * after another of the list hangs from that one's copy. A blended pack
 * (HFX_BLENDED: Mokujin's leaves, Ganryu's rocks) is not added to the scene
 * as light is: the GPU's half-and-half mode, which draws the texels without
 * the STP bit opaque and averages the others with what is behind. */
static void hfx_swap(const HfxSwap *s,unsigned n,unsigned buffer,int trace) {
    uint32_t before[HFX_SWAPS]={0},ours[HFX_SWAPS]={0},last[HFX_SWAPS]={0};
    unsigned left=n;
    uint32_t at=psx_mod_read_word(psx_mod_read_word(TEKKEN3_OT)+0x10)&0xffffff;
    for(unsigned g=0;left && g<0x10000 && at!=0xffffff && at;g++) {
        uint32_t next=psx_mod_read_word(0x80000000u|at)&0xffffff;
        for(unsigned k=0;k<n;k++)
            if(!before[k] && next==(s[k].prim&0xffffff)) { before[k]=0x80000000u|at; left--; }
        at=next;
    }
    for(unsigned k=0;k<n;k++) {
        if(trace)LOG_TRACE(TEKKEN3_TRACE_HITSPARK, "quad %08X slot %u, %s",s[k].prim,s[k].slot,
                         before[k]?"replaced":"not found in the ordering table");
        if(!before[k])continue;
        uint32_t prim=s[k].prim,o=ours[k]=last[k]=hfx.packets+(buffer*HFX_QUADS+s[k].slot)*FX_PRIM;
        if(s[k].layers) {
            /* The squares of its layers in the quad's place (the hit sprites only: slots 0 to 2). */
            o=ours[k]=hfx.packets+(buffer*HFX_QUADS+HFX_SWAPS+s[k].slot%3*LAYER_MOST)*FX_PRIM;
            last[k]=o+(layer_quads(&s[k],o)-1)*FX_PRIM;
            continue;
        }
        unsigned tpage=psx_mod_read_half(prim+22),u0=psx_mod_read_byte(prim+12),u1=psx_mod_read_byte(prim+20);
        for(unsigned w=1;w<10;w++)psx_mod_write_word(o+4*w,psx_mod_read_word(prim+4*w));
        psx_mod_write_word(o,9u<<24|(psx_mod_read_word(prim)&0xffffff));
        const HfxCell *cell=s[k].cell;
        unsigned u=(cell->x%64)*4,v=cell->y%256,flip=u0>u1;
        unsigned clut=0x8000u|(s[k].pal_y-512)<<6|s[k].pal_x>>4;
        unsigned blend=s[k].flags&HFX_BLENDED?0:tpage&0x60;
        unsigned page=0x800u|(cell->y>=768?0x10u:0)|blend|cell->x/64;  /* upper half, the game's blending or half and half */
        unsigned ul=flip?u+63:u,ur=flip?u:u+63;
        psx_mod_write_word(o+12,clut<<16|v<<8|ul);
        psx_mod_write_word(o+20,page<<16|v<<8|ur);
        psx_mod_write_half(o+28,(uint16_t)((v+63)<<8|ul));
        psx_mod_write_half(o+36,(uint16_t)((v+63)<<8|ur));
        if(s[k].flags&HFX_PALETTE_FADE)psx_mod_write_word(o+4,(psx_mod_read_word(prim+4)&0xff000000u)|0x808080);
    }
    for(unsigned k=0;k<n;k++) {
        if(!before[k])continue;
        uint32_t link=before[k];
        for(unsigned j=0;j<n;j++)if(before[j] && s[j].prim==link)link=last[j];
        psx_mod_write_word(link,(psx_mod_read_word(link)&0xff000000u)|(ours[k]&0xffffff));
    }
}
/* Each sprite's life as fx_sprites_update starts: it draws the living ones,
 * then steps them (the last image drawn, its life is already 0). */
static int16_t hfx_lives[3];
/* Each sprite's draw: a new one each time its life starts again (the turns of a turned layer). */
static uint32_t hfx_seeds[3],hfx_draws;
/* The blow each sprite was spawned for: the x and z of its hit record's vector (dir_x, dir_z), the way the striking
 * limb went. Kept from the spawn, a later contact of the same move writes the record again. */
static int16_t hfx_blows[3][2];
static void hit_effect_64_lives(void) {
    if(!hfx.on)return;
    for(unsigned i=0;i<3;i++) {
        int16_t life=(int16_t)psx_mod_read_half(TEKKEN3_FX_SPRITES+i*FX_SPRITE+2);
        if(life>0 && (hfx_lives[i]<=0 || life<hfx_lives[i]))hfx_seeds[i]=++hfx_draws*0x27d4eb2du^i;
        hfx_lives[i]=life;
    }
    sparks_tick();
    ps2_hfx_lengths();
}
static int hfx_trace(void) {
    static int trace=-1;
    if(trace<0)trace=tekken3_trace_on(TEKKEN3_TRACE_HITSPARK);
    return trace;
}
/* The mists (decor effects of type 10, made by fx_special_25 for Nina's and
 * Yoshimitsu's limb 25) that fx_update_draw linked this frame, before the hit
 * sprites in every loop of the game (0x8002AE58): image = the effect's
 * frame (+0x48, 0..20, 0x80072D5C), from the smoke's cells; the mist's
 * palette, or for limb 28's (+0x4C set: Dr. B's Doctor Breath, T3's
 * yellow-green (96, 503)) the breath's (B146; the smoke's grey before). */
static unsigned mists_64(HfxSwap *s,unsigned buffer) {
    if(sparks.ready!=1 || !sparks.mist.data || !spark_pack(SPARK_SMOKE))return 0;
    unsigned n=0;
    uint32_t e=psx_mod_read_word(TEKKEN3_FX_ACTIVE+4);
    for(unsigned g=0;g<0x50 && e && e!=TEKKEN3_FX_ACTIVE && n<MIST_MOST;g++,e=psx_mod_read_word(e+4)) {
        int32_t frame=(int32_t)psx_mod_read_word(e+0x48);
        if(psx_mod_read_byte(e+0xc)!=10 || !(psx_mod_read_byte(e+0xd)&0x40) || frame<0 || frame>=MIST_FRAMES)continue;
        unsigned row=psx_mod_read_word(e+0x4c)?BREATH_ROW:MIST_ROW;
        s[n]=(HfxSwap){e+0x50+buffer*FX_PRIM,&sparks.smoke[sparks.mist_image[frame]],sparks.pal.x,sparks.pal.y+row,
                       3+SCATTER_PUFFS+n,0};
        n++;
    }
    return n;
}
/* Image k of player p's pack for a quad drawn from its 32 x 32 rectangle (x
 * base, 368 or 496): the frame from the quad's texture page and UV. */
/* The frame from the game's UV (2 x 16 cells, then cell 0 again); past them,
 * a sprite's age (life, 1 at frame 0: the PS2 packs of more than 32 images,
 * Unknown's 34, F33; an effect of several layers lasts its longest layer, its
 * pack's last image past the others). life 0: none known (the ball's loop). */
static const Hfx *fighter_frame(unsigned p,unsigned base,uint32_t prim,int life,unsigned *k) {
    const Hfx *h=hit_effect_64_pack(p);
    if(h && life>2*16 && (unsigned)life<=hfx_frames(h)) { *k=(unsigned)life<=h->images?(unsigned)life-1:h->images-1; return h; }
    unsigned tpage=psx_mod_read_half(prim+22),u0=psx_mod_read_byte(prim+12),u1=psx_mod_read_byte(prim+20);
    unsigned x=(tpage&15)*64+(u0<u1?u0:u1)/4,y=(tpage>>4&1)*256+psx_mod_read_byte(prim+13);
    if(!h || x<base || x-base>8 || (x-base)%8 || y%32)return NULL;
    *k=2*(y/32)+(x-base)/8;
    if(*k>=h->images)*k=h->images-1;
    return h;
}
/* Tekken Ball (B133, GH#179): a hit that charges the ball loops 12 frames of
 * the hitter's strong-hit effect on it (ovl3 ball_fx15_spawn: a decor effect
 * of type 15, link 0 at +0x4C; fx_type15_anim, frames 9 to 20 of the
 * rectangle at +0x44, palette row 503), on its POLY_FT4 at +0x50 + 40 *
 * buffer that fx_update_draw linked with the mists. The loop stays the
 * game's; each frame drawn from that player's 64 x 64 pack, PS2's under PS2
 * EFFECTS, as its fighter's own. */
static unsigned ball_64(HfxSwap *s,unsigned buffer,unsigned slot) {
    unsigned n=0;
    uint32_t e=psx_mod_read_word(TEKKEN3_FX_ACTIVE+4);
    for(unsigned g=0;g<0x50 && e && e!=TEKKEN3_FX_ACTIVE && n<BALL_MOST;g++,e=psx_mod_read_word(e+4)) {
        uint32_t prim=e+0x50+buffer*FX_PRIM;
        unsigned base=psx_mod_read_half(e+0x44),p=base==496,k;
        if(psx_mod_read_byte(e+0xc)!=15 || psx_mod_read_byte(e+0xe)!=1 || psx_mod_read_word(e+0x4c) ||
           (base!=368 && base!=496) || psx_mod_read_half(prim+14)>>6!=503)continue;
        const Hfx *h=fighter_frame(p,base,prim,0,&k);
        if(!h)continue;
        place_hfx(h,player_cells(p),HFX_PAL_X,HFX_PAL_Y+32*p,&hfx.placed[p],p?"P2":"P1");
        unsigned px,py;
        hfx_palette_at(player_cells(p),HFX_PAL_X,HFX_PAL_Y+32*p,h->palettes>1?k:0,&px,&py);
        s[n]=(HfxSwap){prim,player_cells(p)+k,px,py,slot+n,h->flags};
        n++;
    }
    return n;
}
static void hit_effect_64(void) {
    if(!hfx.on || psx_mod_read_word(TEKKEN3_DRAW_SKIP) || !psx_mod_gpu_high_vram_ready())return;
    unsigned buffer=psx_mod_read_word(TEKKEN3_DRAW_BUFFER)&1,n=0;
    int trace=hfx_trace();
    HfxSwap s[3+MIST_MOST+BALL_MOST];
    for(unsigned i=0;i<3;i++) {
        uint32_t fx=TEKKEN3_FX_SPRITES+i*FX_SPRITE,prim=FX_PRIMS+(buffer*3+i)*FX_PRIM;
        if(trace && hfx_lives[i]>0)
            LOG_TRACE(TEKKEN3_TRACE_HITSPARK, "sprite %u life %d clut row %u base %u tpage %04X uv %u,%u / %u",i,hfx_lives[i],
                    psx_mod_read_half(fx+0x22),psx_mod_read_half(fx+0x14),psx_mod_read_half(prim+22),psx_mod_read_byte(prim+12),
                    psx_mod_read_byte(prim+13),psx_mod_read_byte(prim+20));
        if(hfx_lives[i]<=0 || psx_mod_read_half(fx+0x22)!=503)continue;
        unsigned base=psx_mod_read_half(fx+0x14);
        const Hfx *h=NULL;const HfxCell *cell=NULL;unsigned pal_x=0,pal_y=0,k;
        if(base==368 || base==496) {
            /* A fighter's effect: the frame the game drew, from its texture page and UV. */
            unsigned p=base==496;
            if(!(h=fighter_frame(p,base,prim,hfx_lives[i],&k)))continue;
            cell=player_cells(p)+k;
            hfx_palette_at(player_cells(p),HFX_PAL_X,HFX_PAL_Y+32*p,h->palettes>1?k:0,&pal_x,&pal_y);
            place_hfx(h,player_cells(p),HFX_PAL_X,HFX_PAL_Y+32*p,&hfx.placed[p],p?"P2":"P1");
            if(trace)LOG_TRACE(TEKKEN3_TRACE_HITSPARK, "sprite %u life %d P%u image %u of %u, cell (%u, %u), palette (%u, %u)",
                             i,hfx_lives[i],p+1,k+1,h->images,cell->x,cell->y,pal_x,pal_y);
        } else {
            /* A common spark: its image is its age. */
            unsigned b=0,clut_x=psx_mod_read_half(fx+0x20),vram_y=psx_mod_read_half(fx+0x16);
            while(b<SPARK_BOXES && (hfx_sparks[b].clut_x!=clut_x || hfx_sparks[b].vram_x!=base || hfx_sparks[b].vram_y!=vram_y))b++;
            if(b==SPARK_BOXES || !(h=spark_pack(b)))continue;
            k=(unsigned)hfx_lives[i]-1;
            if(k>=h->images)k=h->images-1;
            sparks_place();
            if(b==SPARK_SMOKE)cell=&sparks.smoke[k];
            else spark_stream(cell=&sparks.stream[buffer][i],h,k);
            pal_x=sparks.pal.x;pal_y=sparks.pal.y+b;
        }
        s[n++]=(HfxSwap){prim,cell,pal_x,pal_y,i,h->flags,base==368 || base==496?hfx_layers(h):NULL,
                         (unsigned)hfx_lives[i]-1,base==496,hfx_seeds[i],hfx_blows[i]};
    }
    unsigned m=mists_64(s+n,buffer);
    if(m)sparks_place();
    m+=ball_64(s+n+m,buffer,3+SCATTER_PUFFS+MIST_MOST);
    if(n+m && hit_effect_64_packets())hfx_swap(s,n+m,buffer,trace);
}
/* hit_fx_update (0x8007745C: a pause, a replay's fx_replay_update) and
 * hit_fx_update_rec (0x80077524: a fight): entered (pc 0 or the entry, the
 * dispatch's), then back from fx_sprites_update, the quads linked
 * (continuation 0x800774A8 / 0x80077570). */
extern void __real_func_8007745C(CPUState *cpu);
extern void __real_func_80077524(CPUState *cpu);
void __wrap_func_8007745C(CPUState *cpu) {
    uint32_t at=cpu->pc;
    if(!at || at==0x8007745cu)hit_effect_64_lives();
    __real_func_8007745C(cpu);
    if(at==0x800774a8u)hit_effect_64();
}
void __wrap_func_80077524(CPUState *cpu) {
    uint32_t at=cpu->pc;
    if(!at || at==0x80077524u)hit_effect_64_lives();
    __real_func_80077524(cpu);
    if(at==0x80077570u)hit_effect_64();
}
/* Strong-hit effects played to their end (B139, GH#66): hit_fx_spawn
 * (0x80076884) takes the three hit sprites in turn (hit_fx_next 0x800A35B8),
 * as TTT1 does (0x80120420): a spark of the move's timed properties (Gun
 * Jack's Piston Gun Assault: nine, the third six frames after the hit) lands
 * on a strong-hit effect still playing and ends it, in the arcade too. While
 * TTT Hitspark is on, a sprite spawn (a1 without 0x80) skips the slots of the
 * fighters' effects still alive (base 368 / 496, palette row 503) and the
 * sprites spawned this frame (life 1: not stepped yet) while another slot is
 * free of them. A strong hit spawns two in a row (hit_impact 0x80076C28:
 * the common spark, then the attacker's effect): with two of the fighter's
 * timed effects still alive (property 6, DR's 0x8019 on a bone: King's 1+4,
 * the effects of frames 28 and 38 at the hit of 52), the attacker's took the
 * slot of the spark just spawned, and the hit lost its spark. With every
 * slot so kept, the spawn takes the effect nearest its end (life_max at
 * +4), never a sprite of this frame. TEKKEN3_FULL_STRONG_HITS=0|1 overrides
 * it (benches). */
PSX_MOD_CONSTRUCTOR(register_full_strong_hits) {
    const char *e=getenv("TEKKEN3_FULL_STRONG_HITS");
    if(e && *e)full_strong_hits=*e!='0';
}
enum { HIT_FX_NEXT=0x800a35b8, HIT_DIR_X=0x10 /* a hit record's vector: s16 x, y, z */ };
static int strong_effect_alive(unsigned i) {
    uint32_t fx=TEKKEN3_FX_SPRITES+i*FX_SPRITE;
    unsigned base=psx_mod_read_half(fx+0x14);
    return (int16_t)psx_mod_read_half(fx+2)>0 && (base==368 || base==496) && psx_mod_read_half(fx+0x22)==503;
}
static int spawned_this_frame(unsigned i) {
    return (int16_t)psx_mod_read_half(TEKKEN3_FX_SPRITES+i*FX_SPRITE+2)==1;
}
static int slot_kept(unsigned i) { return strong_effect_alive(i) || spawned_this_frame(i); }
extern void __real_func_80076884(CPUState *cpu);
void __wrap_func_80076884(CPUState *cpu) {
    uint32_t at=cpu->pc;
    if(full_strong_hits>0 && (!at || at==0x80076884u) && !(cpu->gpr[5]&0x80)) {
        unsigned k=psx_mod_read_half(HIT_FX_NEXT)%3,take=k;
        if(slot_kept(k)) {
            for(unsigned d=1;d<3 && take==k;d++)
                if(!slot_kept((k+d)%3))take=(k+d)%3;
            if(take==k) {
                /* Every slot kept: the strong effect nearest its end, never a sprite of this frame. */
                int best=INT_MAX;
                for(unsigned d=0;d<3;d++) {
                    unsigned i=(k+d)%3;
                    uint32_t fx=TEKKEN3_FX_SPRITES+i*FX_SPRITE;
                    int rest=(int16_t)psx_mod_read_half(fx+4)-(int16_t)psx_mod_read_half(fx+2);
                    if(!spawned_this_frame(i) && rest<best){best=rest;take=i;}
                }
            }
            if(take!=k) {
                LOG_INFO("slot %u keeps its %s, slot %u taken",k,
                         spawned_this_frame(k)?"sprite of this frame":"strong-hit effect",take);
                psx_mod_write_half(HIT_FX_NEXT,(uint16_t)take);
            }
        }
    }
    if((!at || at==0x80076884u) && !(cpu->gpr[5]&0x80)) {
        unsigned k=psx_mod_read_half(HIT_FX_NEXT)%3;
        for(unsigned i=0;i<2;i++)hfx_blows[k][i]=(int16_t)psx_mod_read_half(cpu->gpr[6]+HIT_DIR_X+4*i);
    }
    __real_func_80076884(cpu);
}
/* The knockdown smoke (F22): fx_scatter, three slots of six puffs at
 * 0x8009E850 (0x370 bytes: the sprites at +0x10, 64 bytes each, a POLY_FT4
 * each per frame buffer at +0x190 + 0xF0 buffer), box 3's sprites, started
 * one every other frame and linked at slot 1 of the ordering table by
 * fx_scatter_update (0x8004AA90), from fx_scatter_tick (0x8004AC24: a pause,
 * a replay) and fx_scatter_advance (0x8004ACB4: a fight). Each puff from the
 * smoke's cells. The image drawn, from the lives before and after: a puff
 * started there is drawn at 1 and stepped. */
static int16_t scatter_lives[SCATTER_PUFFS];
static void scatter_64_lives(void) {
    if(!hfx.on)return;
    for(unsigned j=0;j<SCATTER_PUFFS;j++)
        scatter_lives[j]=(int16_t)psx_mod_read_half(SCATTER+j/6*SCATTER_SLOT+0x10+j%6*FX_SPRITE+2);
}
static void scatter_64(void) {
    const Hfx *h=hfx.on?spark_pack(SPARK_SMOKE):NULL;
    if(!h || psx_mod_read_word(TEKKEN3_DRAW_SKIP) || !psx_mod_gpu_high_vram_ready())return;
    unsigned buffer=psx_mod_read_word(TEKKEN3_DRAW_BUFFER)&1,n=0;
    HfxSwap s[SCATTER_PUFFS];
    for(unsigned j=0;j<SCATTER_PUFFS;j++) {
        uint32_t slot=SCATTER+j/6*SCATTER_SLOT,fx=slot+0x10+j%6*FX_SPRITE;
        int life=(int16_t)psx_mod_read_half(fx+2),before=scatter_lives[j];
        int k=life>0?(life==before?life-1:life-2):before-1;
        if(k<0 || psx_mod_read_half(fx+0x20)!=hfx_sparks[SPARK_SMOKE].clut_x || psx_mod_read_half(fx+0x22)!=503 ||
           psx_mod_read_half(fx+0x14)!=hfx_sparks[SPARK_SMOKE].vram_x || psx_mod_read_half(fx+0x16)!=hfx_sparks[SPARK_SMOKE].vram_y)
            continue;
        if((unsigned)k>=h->images)k=(int)h->images-1;
        s[n++]=(HfxSwap){slot+0x190+buffer*0xf0+j%6*FX_PRIM,&sparks.smoke[k],sparks.pal.x,sparks.pal.y+SPARK_SMOKE,3+j,0};
    }
    if(!n || !hit_effect_64_packets())return;
    sparks_place();
    hfx_swap(s,n,buffer,hfx_trace());
}
extern void __real_func_8004AC24(CPUState *cpu);
extern void __real_func_8004ACB4(CPUState *cpu);
void __wrap_func_8004AC24(CPUState *cpu) {
    uint32_t at=cpu->pc;
    if(!at || at==0x8004ac24u)scatter_64_lives();
    __real_func_8004AC24(cpu);
    if(at==0x8004ac48u)scatter_64();
}
void __wrap_func_8004ACB4(CPUState *cpu) {
    uint32_t at=cpu->pc;
    if(!at || at==0x8004acb4u)scatter_64_lives();
    __real_func_8004ACB4(cpu);
    if(at==0x8004acd4u)scatter_64();
}
/* A cinematic does not run the fight's effect placing: a pack of the same
 * format is written there instead (its `effect`: a file, absolute or under
 * the TTT1 asset root): Jin's red TTT1 lightning for his transformation in
 * Kazuya's TTT ending, which the lightning aura (timed property 6) draws
 * with. */
static unsigned char *embu_effect_pack[2];static unsigned embu_effect_frames[2];static int embu_effect_tried[2];
/* Another cinematic (src/tekken3_cine.c, as one starts and ends): read again. */
void tekken3_ttt1_embu_effects_reset(void) {
    for(unsigned p=0;p<2;p++){free(embu_effect_pack[p]);embu_effect_pack[p]=NULL;embu_effect_tried[p]=0;}
}
void tekken3_ttt1_embu_effects(void) {
    unsigned char **pack=embu_effect_pack;unsigned *frames=embu_effect_frames;int *tried=embu_effect_tried;
    for(unsigned p=0;p<2;p++) {
        if(!tried[p]) {
            tried[p]=1;
            const char *e=embu_effect_file(p),*root=tekken3_ttt1_asset_root();
            char path[4096];
            if(!e || !*e)continue;
            /* Absolute on Windows too (C:\..., the TTT Cinematics' $DIR). */
            if(e[0]=='/' || e[0]=='\\' || (e[0] && e[1]==':'))snprintf(path,sizeof path,"%s",e);
            else if(!root || snprintf(path,sizeof path,"%s/%s",root,e)>=(int)sizeof path)continue;
            FILE *f=fopen(path,"rb");if(!f){LOG_AS(WARNING, "TTT1 Embu", "no effect pack %s",path);continue;}
            unsigned char *b=malloc(32*576);size_t n=b?fread(b,1,32*576,f):0;fclose(f);
            if(!b || !n || n%576){free(b);continue;}
            pack[p]=b;frames[p]=(unsigned)(n/576);
            LOG_AS(INFO, "TTT1 Embu", "P%u effect pack %s, %u frames",p+1,path,frames[p]);
        }
        if(!pack[p])continue;
        unsigned x=p?496:368;
        uint16_t row[16],pal[16];
        gr_vram_transfer_out(x,0,8,1,row);
        gr_vram_transfer_out(16*p,503,16,1,pal);
        if(!memcmp(row,pack[p]+64,16) && !memcmp(pal,pack[p]+20,32))continue;
        for(unsigned k=0;k<frames[p] && k<32;k++)
            gr_vram_transfer_in(x+8*(k&1),32*(k>>1),8,32,(const uint16_t*)(pack[p]+k*576+64));
        gr_vram_transfer_in(16*p,503,16,1,(const uint16_t*)(pack[p]+20));
    }
}
/* The strong-hit light's colour (header of 6 bytes per character at
 * 0x80027950: frames, then RGB): the Embu keeps its natives' IDs, so its
 * guests light up in their colours (Hwoarang's cyan on skin reads green).
 * A cinematic's `light` RRGGBB gives every character that colour while it
 * plays, the stock colours back as soon as it ends. */
void tekken3_ttt1_embu_light(int embu) {
    enum { HEADER=6, IDS=22 };
    static unsigned char saved[IDS][3];static int lit;
    TEKKEN3_KEEP_HERE("hit_effects.embu_light.lit",lit);
    TEKKEN3_KEEP_HERE("hit_effects.embu_light.saved",saved);
    int want=tekken3_cine_light();                              /* -2: none */
    if(want<0)embu=0;
    if(embu && !lit) {
        for(unsigned id=0;id<IDS;id++)for(unsigned k=0;k<3;k++) {
            saved[id][k]=psx_mod_read_byte(TEKKEN3_EFFECT_HEADERS+id*HEADER+2+k);
            psx_mod_write_byte(TEKKEN3_EFFECT_HEADERS+id*HEADER+2+k,(unsigned char)(want>>(16-8*k)));
        }
        lit=1;LOG_AS(INFO, "TTT1 Embu", "strong-hit light %06X",want);
    } else if(!embu && lit) {
        for(unsigned id=0;id<IDS;id++)for(unsigned k=0;k<3;k++)psx_mod_write_byte(TEKKEN3_EFFECT_HEADERS+id*HEADER+2+k,saved[id][k]);
        lit=0;LOG_AS(INFO, "TTT1 Embu", "strong-hit light back to stock");
    }
}
/* A guest standing in for the native whose effect the Embu plays
 * (tekken3_ttt1_roster.c, embu_effect_headers). */
void tekken3_ttt1_embu_hit_effect(unsigned player) {
    if(player<2)tekken3_hit_effect_place(player);
}
/* A pack of several layers comes back with its fighter's moves; its layers are read again from their file. */
static void after_state_load(Tekken3StateLoad load) {
    const char *root=tekken3_ttt1_asset_root();
    if(load==TEKKEN3_STATE_NO_VARIABLES || !root)return;
    for(unsigned s=0;s<2;s++) {
        char prefix[256];
        if(snprintf(prefix,sizeof prefix,"%s",tekken3_guest_data_prefix_for(s))<(int)sizeof prefix)guest_layers(s,root,prefix);
    }
}
/* What this module keeps in save states (tekken3_state.h): what it wrote in the game's effect entries and headers, and the lives and draws of the effects in flight. Not the packs, which it reads from their files. */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(hit_effects,hit_effect_in_fight); TEKKEN3_KEEP(hit_effects,ps2_hfx_replaced);
    TEKKEN3_KEEP(hit_effects,hfx_player_cells); TEKKEN3_KEEP(hit_effects,hfx_lives);
    TEKKEN3_KEEP(hit_effects,hfx_seeds); TEKKEN3_KEEP(hit_effects,hfx_draws); TEKKEN3_KEEP(hit_effects,hfx_blows);
    TEKKEN3_KEEP(hit_effects,scatter_lives); TEKKEN3_KEEP_BLOCK(hit_effects,ps2_hfx_ours[0]);
    TEKKEN3_KEEP_BLOCK(hit_effects,ps2_hfx_ours[1]); TEKKEN3_KEEP_BLOCK(hit_effects,hfx.packets);
    tekken3_state_after(after_state_load);
}
