/* The TTT1 roster's pictures: the selector's places, tiles and palettes in
 * VRAM, grey icons, HD tiles and portraits, loading cards, the faces lent to
 * the rankings and the results, the stock fighters' HD faces. */
#include "tekken3_dr_engine.h"
#include "tekken3_game.h"
#include "tekken3_context.h"
#include "tekken3_bytes.h"
#include "tekken3_t3_roster.h"
#include "mod_plugins.h"
#include "psx_runtime.h"
#include "gpu_render.h"
#include "gpu.h"
#include "psx_sha256.h"
#include "tekken3_ttt1_assets.h"
#include "tekken3_ttt1_ui_palette.h"
#include "tekken3_stage_source.h"
#include "tekken3_bgm_select.h"
#include "tekken3_stage_select.h"
#include "tekken3_ttt1_roster.h"
#include "tekken3_ttt1_roster_shared.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_dr_content.h"
#include "tekken3_native_moves.h"
#include "tekken3_ttt1_records.h"
#include "tekken3_arcade_stages.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_cine.h"
#include "tekken3_player.h"
#include "tekken3_state.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <time.h>
#define LOG_MODULE "Stock faces"
#include "tekken3_log.h"

extern void __real_func_8004B928(CPUState*);
extern void __real_func_80031BFC(CPUState*);
extern void __real_func_80052AD0(CPUState*);
/* Tag page tiles and palettes. The areas are saved when first covered and
 * given back when the selector closes, pixel by pixel where they still hold
 * what was uploaded (the fighters' loading may already have replaced some).
 * Two areas of each: the first sixteen guests fill the tiles at (384,16)
 * and the palette rows 480..495; the guests past them take the tiles at
 * (384,144), same texture page, and the rows 498 and 499 (x 0..255). Both
 * measured empty at the selector (2026-09-25); the loading screen keeps
 * 496/497 for its cards and 502/503 for its background.
 * Panda's and Tiger's tiles (alt_faces) follow the extra guests' at
 * (416,144); their palettes have 128 colours, one row each at (384,136),
 * then their grey copies (rows 138, 139). x 384..447 x y 136..201 measured
 * empty at the Team Battle grid and its first FIGHT screen (2026-10-01);
 * the loading cards start at x 448 (ICON_X).
 * The tiles live in places (2026-10-26): places
 * 0..17 are the ones above, one per Tag page cell, guest k in place k; the
 * DR page, which shows instead of the Tag page, puts DR character j in place
 * j. A character of another page that a screen asks for (a team member
 * chosen there, a fighter of the FIGHT screen) takes a free place, or one
 * whose character has not been asked for in the last frames and is not on
 * the page on screen (place_for). At the VS / Team Battle / Ball grid and
 * the FIGHT screens, 16 more places (MORE_*): tiles at (768,0), four by
 * four, measured unused there (x 704..831 y 0..255, 2026-10-26); no 256 x 1
 * palette row is free there, so they have 128 colours, at (896, 256 + n),
 * and their grey copies below (x 896..1023 y 256..479 unused). */
enum { TILE_W=16, TILE_H=58, AREA_W=TAG_BASE_COLS*TILE_W, AREA_H=2*TILE_H,
       EXTRA_Y=144, EXTRA_PALETTE_Y=498, EXTRA_MAX=GUEST_MAX-TAG_BASE,
       ALT_TILE_X=TILE_X+EXTRA_MAX*TILE_W, ALT_PALETTE_X=384, ALT_PALETTE_Y=136, ALT_COLOURS=128,
       MORE_PLACES=16, MORE_COLS=4, MORE_X=768, MORE_Y=0, MORE_PAGE=0x8c,
       MORE_PALETTE_X=896, MORE_PALETTE_Y=256, MORE_COLOURS=128, PLACES=GUEST_MAX+MORE_PLACES };
typedef struct { unsigned x,y,w,h; } VramArea;
static const VramArea tile_areas[3]={{TILE_X,TILE_Y,AREA_W,AREA_H},{TILE_X,EXTRA_Y,(EXTRA_MAX+ALT_FACES)*TILE_W,TILE_H},
                                     {MORE_X,MORE_Y,MORE_COLS*TILE_W,MORE_PLACES/MORE_COLS*TILE_H}};
static const VramArea palette_areas[4]={{0,TILE_PALETTE_Y,256,TAG_BASE},{0,EXTRA_PALETTE_Y,256,EXTRA_MAX},
                                        {ALT_PALETTE_X,ALT_PALETTE_Y,ALT_COLOURS,2*ALT_FACES},
                                        {MORE_PALETTE_X,MORE_PALETTE_Y,MORE_COLOURS,2*MORE_PLACES}};
/* Place p: its tile (x, y in VRAM), the areas holding tile and palette,
 * its palette (x, row; grey: the grey copy of a place past the Tag page's)
 * and texture page. */
static unsigned place_x(unsigned p) {
    return p<TAG_BASE?TILE_X+p%TAG_BASE_COLS*TILE_W:p<GUEST_MAX?TILE_X+(p-TAG_BASE)*TILE_W:MORE_X+(p-GUEST_MAX)%MORE_COLS*TILE_W;
}
static unsigned place_y(unsigned p) {
    return p<TAG_BASE?TILE_Y+p/TAG_BASE_COLS*TILE_H:p<GUEST_MAX?EXTRA_Y:MORE_Y+(p-GUEST_MAX)/MORE_COLS*TILE_H;
}
static unsigned place_tile_area(unsigned p){return p<TAG_BASE?0:p<GUEST_MAX?1:2;}
static unsigned place_palette_area(unsigned p){return p<TAG_BASE?0:p<GUEST_MAX?1:3;}
static unsigned place_palette_x(unsigned p){return p<GUEST_MAX?0:MORE_PALETTE_X;}
static unsigned place_palette_y(unsigned p,int grey) {
    return p<TAG_BASE?TILE_PALETTE_Y+p:p<GUEST_MAX?EXTRA_PALETTE_Y+p-TAG_BASE:MORE_PALETTE_Y+(grey?MORE_PLACES:0)+p-GUEST_MAX;
}
static uint32_t place_page(unsigned p){return p<GUEST_MAX?TILE_PAGE:MORE_PAGE;}
/* The icon word of place p's tile with the palette of row y (its own, or
 * a grey one): u | v << 8 | palette << 16. */
static uint32_t place_uv(unsigned p,unsigned y) {
    return ((uint32_t)((y<<6)|(place_palette_x(p)>>4))<<16)|(place_y(p)<<8)|((place_x(p)-(p<GUEST_MAX?TILE_X:MORE_X))*2);
}
/* Area buffers: the largest is a Tag page area; the places past it fill
 * one exactly (64 x 232). */
static uint16_t tile_pixels[3][AREA_H*AREA_W],tile_backup[3][AREA_H*AREA_W];
/* Palettes share the tiles' buffer size: one helper moves either. */
static uint16_t palette_pixels[4][AREA_H*AREA_W],palette_backup[4][AREA_H*AREA_W];
static int more_active;
int tekken3_roster_tiles_active;
/* Who holds each place (roster entry + 1, 0: free), where each entry is
 * (place + 1, 0: none), when a place's tile was last asked for (in frames
 * of tiles_frame), and whose grey icon borrows its palette row. */
static int place_owner[PLACES],entry_place[ROSTER_MAX],place_grey[PLACES];
static unsigned place_asked[PLACES];
unsigned tekken3_roster_tiles_frame;
/* Palette row lent to entry k's grey icon, 0 if none (grey_palette_row). */
static int grey_row[ROSTER_MAX];
static unsigned grey_rows_used;
static void areas_in(const VramArea *a,uint16_t (*pixels)[AREA_H*AREA_W],unsigned mask) {
    for(unsigned i=0;mask>>i;i++)if(mask>>i&1)gr_vram_transfer_in(a[i].x,a[i].y,a[i].w,a[i].h,pixels[i]);
}
static void areas_out(const VramArea *a,uint16_t (*pixels)[AREA_H*AREA_W],unsigned mask) {
    for(unsigned i=0;mask>>i;i++)if(mask>>i&1)gr_vram_transfer_out(a[i].x,a[i].y,a[i].w,a[i].h,pixels[i]);
}
static int alt_faces_present(void){return tekken3_roster_alt_faces[0].ui || tekken3_roster_alt_faces[1].ui;}
/* Areas in use, a bit each: the second only when there are guests past
 * sixteen, Panda's and Tiger's tiles or DR characters (who may take places
 * 16 and 17); Panda's and Tiger's palettes are the third; the places past
 * the Tag page's once one is taken. */
static unsigned tile_mask(void) {
    return 1u|(tekken3_roster_count>TAG_BASE || alt_faces_present() || tekken3_roster_dr_count?2u:0)|(more_active?4u:0);
}
static unsigned palette_mask(void){return (tile_mask()&3u)|(alt_faces_present()?4u:0)|(more_active?8u:0);}
/* Panda's or Tiger's icon word (a = 0 Panda, 1 Tiger), texture page TILE_PAGE. */
static uint32_t alt_tile_uv(unsigned a,int grey) {
    unsigned y=ALT_PALETTE_Y+(grey?ALT_FACES:0)+a;
    return ((uint32_t)((y<<6)|(ALT_PALETTE_X>>4))<<16)|(EXTRA_Y<<8)|((ALT_TILE_X+a*TILE_W-TILE_X)*2);
}
/* While the tiles are up, whatever the game writes under them (a Team
 * Battle's FIGHT screen loads the next fighters' textures into player 1's
 * band) goes into the backup: the tiles go back on top each frame, and the
 * game's content returns when they are released. */
/* Reading back costs a whole-VRAM glReadPixels on the OpenGL renderer: only
 * areas the runtime saw written since the tiles went back (gr_vram_watch) are
 * read, and only those are uploaded again. Returns the areas to upload. */
static int tile_watch[3]={-1,-1,-1},palette_watch[4]={-1,-1,-1,-1};
/* The selector copies a 2-pixel column (x 0..1, the whole VRAM height,
 * GP0 0x80) every frame, over colours 0 and 1 of the guest palette rows.
 * Those two columns stay out of the watch (they would flag every frame and
 * bring the readback back) and are simply put back each frame; the game
 * rewrites that column itself once the tiles are gone. */
enum { PALETTE_COPY_COLS=2 };
static void palette_copy_columns_in(unsigned mask) {
    static uint16_t col[AREA_H*PALETTE_COPY_COLS];
    for(unsigned a=0;mask>>a;a++) {
        if(!(mask>>a&1) || palette_areas[a].x)continue;   /* Panda's and Tiger's, the places past the Tag page's: away from the column */
        unsigned h=palette_areas[a].h;
        for(unsigned y=0;y<h;y++)for(unsigned x=0;x<PALETTE_COPY_COLS;x++)
            col[y*PALETTE_COPY_COLS+x]=palette_pixels[a][y*palette_areas[a].w+x];
        gr_vram_transfer_in(palette_areas[a].x,palette_areas[a].y,PALETTE_COPY_COLS,h,col);
    }
}
static void tiles_watch_clear(unsigned mask,unsigned pmask) {
    for(unsigned a=0;mask>>a;a++)if(mask>>a&1)gr_vram_watch_take(tile_watch[a]);
    for(unsigned a=0;pmask>>a;a++)if(pmask>>a&1)gr_vram_watch_take(palette_watch[a]);
}
/* Tile area a dirty: bit a; palette area a: bit 3 + a. */
static unsigned tiles_merge(void) {
    unsigned mask=tile_mask(),pmask=palette_mask(),dirty=0;
    static uint16_t now[AREA_H*AREA_W];
    for(unsigned a=0;mask>>a;a++)
        if(mask>>a&1 && gr_vram_watch_take(tile_watch[a])) {
            gr_vram_transfer_out(tile_areas[a].x,tile_areas[a].y,tile_areas[a].w,tile_areas[a].h,now);
            for(unsigned i=0;i<tile_areas[a].w*tile_areas[a].h;i++)if(now[i]!=tile_pixels[a][i])tile_backup[a][i]=now[i];
            dirty|=1u<<a;
        }
    for(unsigned a=0;pmask>>a;a++) {
        if(pmask>>a&1 && gr_vram_watch_take(palette_watch[a])) {
            gr_vram_transfer_out(palette_areas[a].x,palette_areas[a].y,palette_areas[a].w,palette_areas[a].h,now);
            for(unsigned i=0;i<palette_areas[a].w*palette_areas[a].h;i++)if(now[i]!=palette_pixels[a][i])palette_backup[a][i]=now[i];
            dirty|=8u<<a;
        }
    }
    return dirty;
}
/* A palette greyed as the stock grey ramp is (see grey_palette_row). */
static void grey_colours(const unsigned char *p,uint16_t *grey,unsigned n) {
    for(unsigned i=0;i<n;i++) {
        unsigned c=p[i*2]|(unsigned)p[i*2+1]<<8,r=c&31,g=(c>>5)&31,b=(c>>10)&31;
        unsigned l=(r*299+g*587+b*114)*77/100000,lb=l?l+1:0;
        grey[i]=(uint16_t)((c&0x8000)|l|l<<5|lb<<10);
        if(c && !grey[i])grey[i]=0x8000;          /* black, not transparent */
    }
}
/* HD tiles in the upper VRAM half while the 32 x 58 tiles are up: slot s
 * (place k of the Tag page, then Panda and Tiger after the 18 places) at x 64 * (s % 16),
 * y 512 + 116 * (s / 16), clear of the strong-hit cells (y 768..959). A
 * cell drawn with the icon word of a place a guest holds (place_uv, alt_tile_uv)
 * takes that guest's HD tile; a place a DR character holds (the DR page), and
 * greyed icons (another palette), keep the 32 x 58 one. The loading
 * screen's cards (state 11) take the HD tile of the player's guest from its
 * slot, in substitute slots HD_SLOTS + player.
 *
 * Between two selectors the strong-hit sparks, the PS2 lasers and Unknown's
 * wolf write there and put theirs back themselves; the stage pack does not,
 * and stays loaded after its fight (the same arena next is not loaded
 * again). So a slot is written over the loaded stage's rectangles only on
 * the selector, the grids and the loading screen (states 9, 10, 11), where
 * no stage draws, and the stage is told to put them back before it draws
 * again (tekken3_stage_high_vram_disturbed); elsewhere such a slot keeps the
 * 32 x 58 tile. A slot is used only once it holds its whole tile.
 *
 * The loading screen is where a portrait chosen on a grid first needs its
 * copy: the grids show no big portrait, so with QUICK SELECT (and in VS,
 * Team Battle, Tekken Ball) the copy is written in state 11. Refused there
 * after any fight (its stage still loaded over (192 p, 768)), the card
 * showed the 126 x 252 portrait (B172, GH#220). */
static void t3_tiles_put(void);                       /* the stock fighters' (B186), below */
static const uint16_t *t3_face_portrait(unsigned id);
static int hd_tiles_on;
void tekken3_ttt1_roster_activate(void){(void)psx_mod_gpu_high_vram_enable();}
static void hd_slot_place(unsigned slot,unsigned *x,unsigned *y){*x=(slot%HD_COLS)*HD_TILE_W;*y=512+(slot/HD_COLS)*HD_TILE_H;}
/* Whether the upper half holds px (w x h) at x, y, after writing it there if
 * it may (see above). */
static int hd_rect_ready(unsigned x,unsigned y,unsigned w,unsigned h,const uint16_t *px) {
    const uint16_t *hi=gpu_high_vram_pixels();
    if(!hi)return 0;
    unsigned r=0;
    while(r<h && !memcmp(hi+(size_t)(y-512+r)*1024+x,px+(size_t)r*w,w*2))r++;
    if(r==h)return 1;
    unsigned state=tekken3_screen();
    int stage=tekken3_stage_high_vram_used((int)x,(int)y,(int)w,(int)h);
    if(stage && state!=TEKKEN3_SCREEN_SELECTOR && state!=TEKKEN3_SCREEN_VS_GRID && state!=TEKKEN3_SCREEN_LOADING)return 0;
    if(!psx_mod_gpu_high_vram_upload((int)x,(int)y,(int)w,(int)h,px))return 0;
    if(stage)tekken3_stage_high_vram_disturbed();
    return 1;
}
static int hd_slot_ready(unsigned slot,const uint16_t *px) {
    unsigned x,y;hd_slot_place(slot,&x,&y);
    return hd_rect_ready(x,y,HD_TILE_W,HD_TILE_H,px);
}
static void hd_tile_put(unsigned slot,const uint16_t *px,uint32_t uv) {
    unsigned x,y;hd_slot_place(slot,&x,&y);
    if(hd_slot_ready(slot,px))psx_mod_gpu_sprite_hd_set(slot,TILE_PAGE,uv,TILE_W*2,TILE_H,x,y,HD_TILE_W,HD_TILE_H);
    else psx_mod_gpu_sprite_hd_clear(slot);
}
static void hd_tiles_put(void) {
    if(!gpu_high_vram_pixels())return;
    for(unsigned p=0;p<GUEST_MAX;p++) {
        int k=place_owner[p]-1;
        if(k>=0 && tekken3_roster[k].hd_tile)hd_tile_put(p,tekken3_roster[k].hd_tile,place_uv(p,place_palette_y(p,0)));
        else psx_mod_gpu_sprite_hd_clear(p);
    }
    for(unsigned a=0;a<ALT_FACES;a++)
        if(tekken3_roster_alt_faces[a].ui && tekken3_roster_alt_faces[a].hd_tile)hd_tile_put(GUEST_MAX+a,tekken3_roster_alt_faces[a].hd_tile,alt_tile_uv(a,0));
    t3_tiles_put();
    hd_tiles_on=1;
}
static void hd_portraits_clear(void);
static void hd_tiles_clear(void) {
    hd_portraits_clear();
    if(!hd_tiles_on)return;
    for(unsigned s=0;s<HD_SLOTS+HD_CARDS+T3_FACE_COUNT+2;s++)psx_mod_gpu_sprite_hd_clear(s);  /* + True Ogre's strips */
    hd_tiles_on=0;
}
/* Where player p's loading card takes its HD tile (x < 0: none), for
 * tekken3_ttt1_roster_high_vram_used. */
static int card_x[2]={-1,-1},card_y[2];
/* Player p's loading card (icon word `uv`, page ICON_PAGE) from g's HD tile, or the 32 x 58 card. */
void tekken3_roster_hd_card_put(unsigned p,const Tekken3Guest *g,uint32_t uv) {
    int slot=-1;
    if(g && g->hd_tile) {
        for(unsigned p=0;p<GUEST_MAX;p++)if(place_owner[p] && tekken3_roster[place_owner[p]-1].hd_tile==g->hd_tile)slot=(int)p;
        for(unsigned a=0;a<ALT_FACES;a++)if(tekken3_roster_alt_faces[a].hd_tile==g->hd_tile)slot=(int)(GUEST_MAX+a);
    }
    unsigned x,y;
    if(slot>=0 && hd_slot_ready((unsigned)slot,g->hd_tile)) {
        hd_slot_place((unsigned)slot,&x,&y);
        psx_mod_gpu_sprite_hd_set(HD_SLOTS+p,ICON_PAGE,uv,TILE_W*2,TILE_H,x,y,HD_TILE_W,HD_TILE_H);
        hd_tiles_on=1;
        if(p<2){card_x[p]=(int)x;card_y[p]=(int)y;}
    } else {
        psx_mod_gpu_sprite_hd_clear(HD_SLOTS+p);
        if(p<2)card_x[p]=-1;
    }
}
/* HD portraits: player p's big portrait (selector, loading screen) is the
 * game's 126 x 252 TIM at texture page 0x9C + p (8 bits, u 2..128), its
 * bands' palettes on row 502 + p, x 256..511, drawn as textured quads in
 * strips (measured 2026-11-01). While the decoder last gave player p a
 * guest's portrait (or Panda's, Tiger's) with an HD copy, the copy goes to
 * the upper half at (192 * p, 768) and those quads take it
 * (psx_mod_gpu_texture_hd_set slot p); a stock portrait clears it. */
static const uint16_t *portrait_face[2];
static void hd_portrait_put(unsigned p) {
    const uint16_t *px=portrait_face[p];
    unsigned x=192*p,y=768;
    if(px && hd_rect_ready(x,y,HD_PORTRAIT_W,HD_PORTRAIT_H,px))
        psx_mod_gpu_texture_hd_set(p,0x9c+p,502+p,256,512,2,0,126,252,x,y,HD_PORTRAIT_W,HD_PORTRAIT_H);
    else psx_mod_gpu_texture_hd_clear(p);
}
static void hd_portrait_pixels(int p,const uint16_t *px) {
    if(p<0 || p>1)return;
    portrait_face[p]=px;
    if(gpu_high_vram_pixels())hd_portrait_put((unsigned)p);
}
static void hd_portrait_face(int p,const Tekken3Guest *g){hd_portrait_pixels(p,g?g->hd_portrait:NULL);}
void tekken3_roster_hd_portraits_tick(void) {
    if(!gpu_high_vram_pixels())return;
    for(unsigned p=0;p<2;p++)if(portrait_face[p])hd_portrait_put(p);
}
static void hd_portraits_clear(void) {
    for(unsigned p=0;p<2;p++) {
        if(portrait_face[p])psx_mod_gpu_texture_hd_clear(p);
        portrait_face[p]=NULL;
    }
}
/* Entry k's tile in 128 colours, for the places past the Tag page's (a
 * design choice, 2026-10-26): the colours its pixels use, the two closest
 * merged into the more used one until 128 are left, transparency (0) kept
 * apart; the pixels follow. The tiles use 88 to 169 colours. Made once. */
static uint16_t reduced_palette[ROSTER_MAX][MORE_COLOURS];
static unsigned char reduced_pixels[ROSTER_MAX][TILE_W*2*TILE_H];
static unsigned char reduced_made[ROSTER_MAX];
static void reduce_colours(unsigned k) {
    if(reduced_made[k])return;
    const unsigned char *p=tekken3_roster[k].ui+tekken3_roster[k].ui_offsets[2];
    uint16_t colour[256];unsigned count[256]={0},n=0;
    int slot[256],to[256];               /* palette index -> colour; colour -> the one it merged into */
    for(unsigned i=0;i<256;i++){slot[i]=-1;to[i]=(int)i;}
    for(unsigned i=0;i<TILE_W*2*TILE_H;i++) {
        unsigned c=p[544+i];
        if(slot[c]<0) {
            uint16_t v=(uint16_t)(p[20+c*2]|p[21+c*2]<<8);
            unsigned j=0;
            while(j<n && colour[j]!=v)j++;
            if(j==n)colour[n++]=v;
            slot[c]=(int)j;
        }
        count[slot[c]]++;
    }
    for(unsigned left=n;left>MORE_COLOURS;left--) {
        unsigned best=~0u;int a=-1,b=-1;
        for(unsigned i=0;i<n;i++)for(unsigned j=i+1;j<n;j++) {
            if(to[i]!=(int)i || to[j]!=(int)j || !colour[i] || !colour[j])continue;
            int dr=(colour[i]&31)-(colour[j]&31),dg=(colour[i]>>5&31)-(colour[j]>>5&31),db=(colour[i]>>10&31)-(colour[j]>>10&31);
            unsigned d=(unsigned)(3*dr*dr+4*dg*dg+2*db*db);
            if(d<best){best=d;a=(int)i;b=(int)j;}
        }
        if(a<0)break;
        if(count[a]<count[b]){int t=a;a=b;b=t;}
        count[a]+=count[b];
        for(unsigned i=0;i<n;i++)if(to[i]==b)to[i]=a;
    }
    unsigned out[256]={0},m=0;
    for(unsigned i=0;i<n;i++)if(to[i]==(int)i && m<MORE_COLOURS){out[i]=m;reduced_palette[k][m++]=colour[i];}
    for(unsigned i=m;i<MORE_COLOURS;i++)reduced_palette[k][i]=0;
    for(unsigned i=0;i<TILE_W*2*TILE_H;i++)reduced_pixels[k][i]=(unsigned char)out[to[slot[p[544+i]]]];
    reduced_made[k]=1;
}
/* Place p's tile and palette (and grey copy past the Tag page's) into the
 * area buffers, from its owner. */
static void place_fill(unsigned p) {
    int k=place_owner[p]-1;
    if(k<0 || !tekken3_roster[k].ui)return;
    const unsigned char *src=tekken3_roster[k].ui+tekken3_roster[k].ui_offsets[2],*pixels=src+544;
    const VramArea *t=&tile_areas[place_tile_area(p)],*pa=&palette_areas[place_palette_area(p)];
    uint16_t *row=&palette_pixels[place_palette_area(p)][(place_palette_y(p,0)-pa->y)*pa->w+place_palette_x(p)-pa->x];
    if(p<GUEST_MAX)memcpy(row,src+20,512);
    else {
        reduce_colours((unsigned)k);pixels=reduced_pixels[k];
        memcpy(row,reduced_palette[k],MORE_COLOURS*2);
        grey_colours((const unsigned char*)reduced_palette[k],row+MORE_PLACES*pa->w,MORE_COLOURS);
    }
    uint16_t *tile=tile_pixels[place_tile_area(p)];
    for(unsigned y=0;y<TILE_H;y++)
        memcpy(&tile[(place_y(p)-t->y+y)*t->w+place_x(p)-t->x],pixels+y*TILE_W*2,TILE_W*2);
}
/* Place p from the buffers to VRAM: its tile and palette rows only, so that
 * nothing the game wrote around them since the last merge is lost. */
static void place_upload(unsigned p) {
    static uint16_t rect[TILE_W*TILE_H];
    const VramArea *t=&tile_areas[place_tile_area(p)],*pa=&palette_areas[place_palette_area(p)];
    for(unsigned y=0;y<TILE_H;y++)
        memcpy(&rect[y*TILE_W],&tile_pixels[place_tile_area(p)][(place_y(p)-t->y+y)*t->w+place_x(p)-t->x],TILE_W*2);
    gr_vram_transfer_in(place_x(p),place_y(p),TILE_W,TILE_H,rect);
    for(int grey=0;grey<=(p>=GUEST_MAX);grey++) {
        unsigned y=place_palette_y(p,grey);
        gr_vram_transfer_in(place_palette_x(p),y,p<GUEST_MAX?256:MORE_COLOURS,1,
                            &palette_pixels[place_palette_area(p)][(y-pa->y)*pa->w+place_palette_x(p)-pa->x]);
    }
}
/* The places past the Tag page's come up with the first one taken: their
 * VRAM is saved as the other areas' is when the tiles go up. */
static void more_up(void) {
    if(more_active)return;
    gr_vram_transfer_out(tile_areas[2].x,tile_areas[2].y,tile_areas[2].w,tile_areas[2].h,tile_backup[2]);
    gr_vram_transfer_out(palette_areas[3].x,palette_areas[3].y,palette_areas[3].w,palette_areas[3].h,palette_backup[3]);
    memcpy(tile_pixels[2],tile_backup[2],sizeof tile_pixels[2]);memcpy(palette_pixels[3],palette_backup[3],sizeof palette_pixels[3]);
    gr_vram_watch_take(tile_watch[2]);gr_vram_watch_take(palette_watch[3]);
    more_active=1;
}
/* Place p to entry k: what p held and where k was are let go. */
static void place_set(unsigned p,unsigned k) {
    if(place_owner[p])entry_place[place_owner[p]-1]=0;
    if(entry_place[k])place_owner[entry_place[k]-1]=0;
    place_owner[p]=(int)k+1;entry_place[k]=(int)p+1;place_asked[p]=tekken3_roster_tiles_frame;
    if(p>=GUEST_MAX && tekken3_roster_tiles_active)more_up();
    place_fill(p);
    if(tekken3_roster_tiles_active)place_upload(p);
}
/* Places 0.. go to the characters of the DR page while it is on screen,
 * else to the Tag page's, as before the DR page: guest k in place k. */
void tekken3_roster_places_show(void) {
    int dr=tekken3_roster_page_on_screen()==DR_PAGE;
    for(unsigned p=0;p<GUEST_MAX;p++) {
        unsigned k=dr?GUEST_MAX+p:p;
        if(entry_on_page(dr?DR_PAGE:TAG_PAGE,k) && place_owner[p]!=(int)k+1)place_set(p,k);
    }
}
/* The place of entry k, for a tile a screen asks for: the one it holds,
 * else a free one, else the one asked for longest ago, if not in the last
 * frames, whose character is not on the page on screen and lends no grey
 * icon its palette row. The places past the Tag page's only at the grid and
 * the FIGHT screens, where they were measured unused. -1: none ("?"). */
static int place_for(unsigned k) {
    if(entry_place[k]){place_asked[entry_place[k]-1]=tekken3_roster_tiles_frame;return entry_place[k]-1;}
    if(!tekken3_roster_tiles_active || !entry_used(k) || !tekken3_roster[k].ui)return -1;
    unsigned state=tekken3_screen(),limit=state==TEKKEN3_SCREEN_VS_GRID || team_screen(state)?PLACES:GUEST_MAX;
    int on=tekken3_roster_page_on_screen(),best=-1,oldest=-1;
    for(unsigned p=0;p<limit && best<0;p++)
        if(!place_owner[p] && (p>=GUEST_MAX || tile_mask()>>place_tile_area(p)&1))best=(int)p;
    for(unsigned p=0;p<limit;p++) {
        int o=place_owner[p]-1;
        if(o<0 || place_grey[p] || entry_on_page(on,(unsigned)o) || tekken3_roster_tiles_frame-place_asked[p]<3)continue;
        if(oldest<0 || place_asked[p]<place_asked[oldest])oldest=(int)p;
    }
    if(best<0)best=oldest;
    if(best<0)return -1;
    place_set((unsigned)best,k);
    return best;
}
void tekken3_roster_tiles_upload(void) {
    hd_tiles_put();
    tekken3_roster_hd_portraits_tick();
    for(unsigned a=0;a<3;a++)if(tile_watch[a]<0)
        tile_watch[a]=gr_vram_watch(tile_areas[a].x,tile_areas[a].y,tile_areas[a].w,tile_areas[a].h);
    for(unsigned a=0;a<4;a++)if(palette_watch[a]<0) {
        unsigned skip=palette_areas[a].x?0:PALETTE_COPY_COLS;
        palette_watch[a]=gr_vram_watch(palette_areas[a].x+skip,palette_areas[a].y,palette_areas[a].w-skip,palette_areas[a].h);
    }
    tekken3_roster_tiles_frame++;
    if(!tekken3_roster_tiles_active) {
        for(unsigned k=0;k<ROSTER_MAX;k++)grey_row[k]=entry_place[k]=0;
        for(unsigned p=0;p<PLACES;p++)place_owner[p]=place_grey[p]=0;
        grey_rows_used=0;more_active=0;
        areas_out(tile_areas,tile_backup,tile_mask());areas_out(palette_areas,palette_backup,palette_mask());
        memcpy(tile_pixels,tile_backup,sizeof tile_pixels);memcpy(palette_pixels,palette_backup,sizeof palette_pixels);
        tekken3_roster_places_show();
        for(unsigned a=0;a<ALT_FACES;a++) {
            if(!tekken3_roster_alt_faces[a].ui)continue;
            const unsigned char *p=tekken3_roster_alt_faces[a].ui+tekken3_roster_alt_faces[a].ui_offsets[2];
            unsigned x=ALT_TILE_X+a*TILE_W-tile_areas[1].x,w=tile_areas[1].w;
            memcpy(&palette_pixels[2][a*ALT_COLOURS],p+20,ALT_COLOURS*2);
            grey_colours(p+20,&palette_pixels[2][(ALT_FACES+a)*ALT_COLOURS],ALT_COLOURS);
            for(unsigned y=0;y<TILE_H;y++)
                memcpy(&tile_pixels[1][y*w+x],p+544+y*TILE_W*2,TILE_W*2);
        }
        tekken3_roster_tiles_active=1;
    } else {
        unsigned dirty=tiles_merge(),mask=tile_mask(),pmask=palette_mask();
        for(unsigned a=0;mask>>a;a++)
            if(dirty&1u<<a)gr_vram_transfer_in(tile_areas[a].x,tile_areas[a].y,tile_areas[a].w,tile_areas[a].h,tile_pixels[a]);
        for(unsigned a=0;pmask>>a;a++)
            if(dirty&8u<<a)gr_vram_transfer_in(palette_areas[a].x,palette_areas[a].y,palette_areas[a].w,palette_areas[a].h,palette_pixels[a]);
        palette_copy_columns_in(pmask);
        tiles_watch_clear(mask,pmask);
        return;
    }
    areas_in(tile_areas,tile_pixels,tile_mask());areas_in(palette_areas,palette_pixels,palette_mask());
    tiles_watch_clear(tile_mask(),palette_mask());
}
/* A defeated team member's icon (Team Battle's FIGHT screen and results):
 * the icon routine's flag 0x20 swaps its palette for the stock grey ramp
 * (256, 501), which follows the order of the stock palettes, not a guest's:
 * a guest came out black. Its icon keeps its own palette, greyed as the
 * ramp is (about 0.77 of the luminance, blue one step up), in the palette
 * row of a place whose character is in neither team and not drawn (the
 * tiles' rows are all taken outside the Team screens), and the flag goes.
 * None free: the colours stay. A place past the Tag page's has its own grey
 * copy. */
static int team_member(unsigned k) {
    for(unsigned p=0;p<2;p++)for(unsigned i=0;i<8;i++)
        if((psx_mod_read_byte(0x800afae1+13*p+i)>>2)==entry_id(k))return 1;
    return 0;
}
static void palette_row_set(unsigned y,const uint16_t *colours) {
    for(unsigned a=0;a<2;a++)
        if(tile_mask()>>a&1 && y>=palette_areas[a].y && y<palette_areas[a].y+palette_areas[a].h)
            memcpy(&palette_pixels[a][(y-palette_areas[a].y)*256],colours,512);
    gr_vram_transfer_in(0,y,256,1,colours);
}
static int grey_palette_row(unsigned k) {
    if(grey_row[k])return grey_row[k];
    int own=entry_place[k]-1;
    if(own<0)return 0;
    if(own>=GUEST_MAX)return grey_row[k]=(int)place_palette_y((unsigned)own,1);
    for(unsigned f=0;f<GUEST_MAX;f++) {
        int o=place_owner[f]-1;
        if((int)f==own || place_grey[f] || !(tile_mask()>>place_tile_area(f)&1))continue;
        if(o>=0 && (team_member((unsigned)o) || tekken3_roster_tiles_frame-place_asked[f]<3))continue;
        unsigned y=place_palette_y(f,0);
        uint16_t grey[256];
        grey_colours(tekken3_roster[k].ui+tekken3_roster[k].ui_offsets[2]+20,grey,256);
        palette_row_set(y,grey);
        place_grey[f]=(int)k+1;grey_row[k]=(int)y;grey_rows_used=1;
        return (int)y;
    }
    return 0;
}
/* Back to each place's own colours in the rows lent (the grid shows them),
 * or to what the game had there for a free place. */
void tekken3_roster_grey_rows_release(void) {
    if(!grey_rows_used)return;
    for(unsigned k=0;k<ROSTER_MAX;k++)grey_row[k]=0;
    for(unsigned f=0;f<GUEST_MAX;f++) {
        if(!place_grey[f])continue;
        place_grey[f]=0;
        if(!tekken3_roster_tiles_active)continue;
        int o=place_owner[f]-1;unsigned y=place_palette_y(f,0),a=place_palette_area(f);
        palette_row_set(y,o>=0?(const uint16_t*)(tekken3_roster[o].ui+tekken3_roster[o].ui_offsets[2]+20):&palette_backup[a][(y-palette_areas[a].y)*256]);
    }
    grey_rows_used=0;
}
/* The tiles' areas are the runtime's while they are up: player 2's strong-hit
 * pack (x 496, tekken3_ttt1_combat.c) under Panda's and Tiger's palettes
 * waits for tiles_release, which hands it back. */
int tekken3_ttt1_tiles_up(void){return tekken3_roster_tiles_active;}
void tekken3_roster_tiles_release(void) {
    hd_tiles_clear();
    if(!tekken3_roster_tiles_active)return;
    tiles_merge();
    areas_in(tile_areas,tile_backup,tile_mask());areas_in(palette_areas,palette_backup,palette_mask());
    tekken3_roster_tiles_active=more_active=0;
}
/* The attract CHARACTERS ranking lists a guest under a stock fighter's slot
 * (tekken3_ttt1_records.c) and draws that slot's icon: 8bpp, 32 x 58, at the
 * page, u, v and palette of the game's icon table (0x8002152C + 8 * slot;
 * page (896, 0), palette (256, 480 + ID) for the stock fighters). While the
 * ranking is up, the guest's Tag page tile and palette take that icon's
 * place in VRAM; the stock icon comes back after. */
enum { RANKING_FACE_SLOTS=22 };
static uint16_t face_backup[RANKING_FACE_SLOTS][TILE_H*TILE_W],face_palette_backup[RANKING_FACE_SLOTS][256];
static int face_lent[RANKING_FACE_SLOTS];
static int icon_place(unsigned slot,unsigned *x,unsigned *y,unsigned *cx,unsigned *cy) {
    uint32_t w=psx_mod_read_word(TEKKEN3_ICON_TABLE+slot*8),page=psx_mod_read_word(TEKKEN3_ICON_TABLE+slot*8+4)&0xffff;
    if(((page>>7)&3)!=1)return 0;
    *x=(page&15)*64+(w&255)/2;*y=((page>>4)&1)*256+((w>>8)&255);
    *cx=((w>>16)&63)*16;*cy=(w>>22)&511;
    return *x+TILE_W<=1024 && *y+TILE_H<=512 && *cx+256<=1024;
}
/* A slot can lend its icon only if no other stock icon shares any of its
 * rows: True Ogre's (20, v 0) and Paul's (0, v 24) overlap on the sheet,
 * and the lower half of a guest put there showed Paul. */
int tekken3_ranking_face_ok(unsigned slot) {
    unsigned x,y,cx,cy;
    if(slot>=RANKING_FACE_SLOTS || !icon_place(slot,&x,&y,&cx,&cy))return 0;
    for(unsigned o=0;o<RANKING_FACE_SLOTS;o++) {
        unsigned ox,oy,ocx,ocy;
        if(o==slot || !icon_place(o,&ox,&oy,&ocx,&ocy))continue;
        if(ox<x+TILE_W && x<ox+TILE_W && oy<y+TILE_H && y<oy+TILE_H)return 0;
        if(ocx==cx && ocy==cy)return 0;
    }
    return 1;
}
/* Face g's tile and palette over stock icon `slot`. */
void tekken3_roster_face_lend(unsigned slot,const Tekken3Guest *g) {
    unsigned x,y,cx,cy;
    if(!g || !g->ui || slot>=RANKING_FACE_SLOTS || !icon_place(slot,&x,&y,&cx,&cy))return;
    if(!face_lent[slot]) {
        gr_vram_transfer_out(x,y,TILE_W,TILE_H,face_backup[slot]);
        gr_vram_transfer_out(cx,cy,256,1,face_palette_backup[slot]);
        face_lent[slot]=1;
    }
    const unsigned char *p=g->ui+g->ui_offsets[2];
    gr_vram_transfer_in(x,y,TILE_W,TILE_H,(const uint16_t*)(p+544));
    gr_vram_transfer_in(cx,cy,256,1,(const uint16_t*)(p+20));
}
void tekken3_ranking_face(unsigned slot,unsigned id) {
    int k=tekken3_guest_character(id);
    if(k>=0)tekken3_roster_face_lend(slot,&tekken3_roster[k]);
}
/* Set while Time Attack's end screens lend icons (time_attack_beaten). */
int tekken3_roster_faces_held;
void tekken3_ranking_faces_restore(void) {
    if(tekken3_roster_faces_held)return;
    for(unsigned slot=0;slot<RANKING_FACE_SLOTS;slot++) {
        unsigned x,y,cx,cy;
        if(!face_lent[slot])continue;
        face_lent[slot]=0;
        if(!icon_place(slot,&x,&y,&cx,&cy))continue;
        gr_vram_transfer_in(x,y,TILE_W,TILE_H,face_backup[slot]);
        gr_vram_transfer_in(cx,cy,256,1,face_palette_backup[slot]);
    }
}
/* The stock fighters' HD faces (B186, GH#239). Beside the guests' HD tiles
 * (F28) the stock 32 x 58 tiles showed their texels. Tekken 3's arcade
 * selector holds each face in its 168 x 252 portrait about twice as fine as
 * its 44 x 58 tile: the setup cuts the HD tile from the portrait at the
 * tile's framing, over the tile's own background, and keeps the portrait
 * (tools/arcade_stages/faces.py, beside the arcade stage packs:
 * face-NN-tile-hd.bin 64 x 116, face-NN-portrait-hd.bin 168 x 252, NN the
 * ID). Without them (no tekken3.zip), and for Gon, Anna and Dr. B (absent
 * from the arcade, or drawn otherwise there), the tile is the stock one
 * doubled here from VRAM (Lanczos 3, then a light unsharp mask), and the
 * portrait stays the stock one. IDs 0..20; the icon table's 21 is rewritten
 * for each guest's cell. A lent icon (face_lend) keeps its
 * 32 x 58 tile.
 *
 * True Ogre (20) is no 32 x 58 sprite: his tile lies over the top of
 * Paul's, as three 32 x 24 strips side by side (u 128, 160, 192, v 0), drawn
 * one under the other, 24, 24 and 10 rows high (measured on the Team Battle
 * grid, gpu_frame_dump). Each strip takes its rows of his HD tile.
 *
 * Upper-half places: after the guests' 20, the rest of their second row
 * (12), then a row at y 768 from x 384 (9), right of the portraits' copies
 * (x 0..359). Substitute slots T3_SPRITE0 + ID, True Ogre's second and
 * third strips after the 21. */
enum { T3_FACES=T3_FACE_COUNT, T3_SPRITE0=HD_SLOTS+HD_CARDS };
typedef struct {
    uint16_t *tile,*portrait;                   /* the setup's files, or NULL */
    uint16_t smooth[HD_TILE_W*HD_TILE_H];       /* the stock tile doubled */
    uint16_t source[TILE_W*TILE_H+256];         /* ... from these texels and palette */
    int smooth_ok;
} T3Face;
static T3Face t3_faces[T3_FACES];
static int t3_faces_loaded;
static uint16_t *t3_face_file(unsigned id,const char *what,unsigned w,unsigned h) {
    char path[4096];const char *dir=tekken3_arcade_stages_dir();
    if(!dir || snprintf(path,sizeof path,"%s/face-%02u-%s-hd.bin",dir,id,what)>=(int)sizeof path)return NULL;
    FILE *f=fopen(path,"rb");if(!f)return NULL;
    uint16_t *px=malloc((size_t)w*h*2);
    if(!(px && fread(px,2,(size_t)w*h,f)==(size_t)w*h && fgetc(f)==EOF)) {
        LOG_WARNING("%s is not %u x %u halfwords, not used",path,w,h);
        free(px);px=NULL;
    }
    fclose(f);
    return px;
}
static void t3_faces_load(void) {
    if(t3_faces_loaded)return;
    t3_faces_loaded=1;
    unsigned tiles=0,portraits=0;
    for(unsigned id=0;id<T3_FACES;id++) {
        t3_faces[id].tile=t3_face_file(id,"tile",HD_TILE_W,HD_TILE_H);
        t3_faces[id].portrait=t3_face_file(id,"portrait",HD_PORTRAIT_W,HD_PORTRAIT_H);
        tiles+=t3_faces[id].tile!=NULL;portraits+=t3_faces[id].portrait!=NULL;
    }
    LOG_INFO("%u arcade HD tiles, %u arcade portraits (%s); the other tiles doubled from the PS1's",
            tiles,portraits,tekken3_arcade_stages_dir());
}
static float lanczos3(float x) {
    if(x>-1e-6f && x<1e-6f)return 1.f;
    if(x<=-3.f || x>=3.f)return 0.f;
    float a=3.14159265f*x;
    return 3.f*sinf(a)*sinf(a/3.f)/(a*a);
}
/* n RGB samples (stride ss floats) to m (stride ds), Lanczos 3, edges clamped. */
static void resample3(const float *s,int n,int ss,float *d,int m,int ds) {
    float scale=(float)n/(float)m;
    for(int j=0;j<m;j++) {
        float c=((float)j+.5f)*scale-.5f,acc[3]={0,0,0},wsum=0;
        int lo=(int)floorf(c)-2;
        for(int i=lo;i<lo+6;i++) {
            float w=lanczos3((float)i-c);
            int k=i<0?0:i>=n?n-1:i;
            for(int ch=0;ch<3;ch++)acc[ch]+=w*s[k*ss+ch];
            wsum+=w;
        }
        for(int ch=0;ch<3;ch++)d[j*ds+ch]=acc[ch]/wsum;
    }
}
/* The stock tile (8 bits, 32 x 58, then its palette) doubled to 64 x 116
 * 15-bit texels: Lanczos 3 both ways, then u + 0.6 (u - gauss(u, 1)). */
static void t3_smooth(const uint16_t *src,uint16_t *out) {
    enum { SW=TILE_W*2, SH=TILE_H, DW=HD_TILE_W, DH=HD_TILE_H };
    static float a[SH][SW][3],b[SH][DW][3],u[DH][DW][3],t[DH][DW][3];
    const uint16_t *pal=src+TILE_W*TILE_H;
    for(int y=0;y<SH;y++)for(int x=0;x<SW;x++) {
        uint16_t c=pal[(src[y*TILE_W+x/2]>>((x&1)*8))&255];
        a[y][x][0]=(float)(c&31)*255.f/31.f;a[y][x][1]=(float)((c>>5)&31)*255.f/31.f;a[y][x][2]=(float)((c>>10)&31)*255.f/31.f;
    }
    for(int y=0;y<SH;y++)resample3(&a[y][0][0],SW,3,&b[y][0][0],DW,3);
    for(int x=0;x<DW;x++)resample3(&b[0][x][0],SH,DW*3,&u[0][x][0],DH,DW*3);
    float g[7],gs=0;
    for(int i=0;i<7;i++){g[i]=expf(-(float)((i-3)*(i-3))/2.f);gs+=g[i];}
    for(int y=0;y<DH;y++)for(int x=0;x<DW;x++)for(int ch=0;ch<3;ch++) {
        float s=0;
        for(int i=0;i<7;i++){int k=x+i-3;k=k<0?0:k>=DW?DW-1:k;s+=g[i]*u[y][k][ch];}
        t[y][x][ch]=s/gs;
    }
    for(int y=0;y<DH;y++)for(int x=0;x<DW;x++) {
        unsigned v=0;
        for(int ch=0;ch<3;ch++) {
            float s=0;
            for(int i=0;i<7;i++){int k=y+i-3;k=k<0?0:k>=DH?DH-1:k;s+=g[i]*t[k][x][ch];}
            float o=u[y][x][ch]+.6f*(u[y][x][ch]-s/gs);
            o=o<0?0:o>255?255:o;
            v|=(unsigned)((o*31.f+127.f)/255.f)<<(5*ch);
        }
        out[y*DW+x]=(uint16_t)(v?v:0x8000);
    }
}
enum { OGRE_STRIPS=3, OGRE_STRIP_H=24 };
static const unsigned ogre_strip_rows[OGRE_STRIPS]={24,24,10};
/* ID's HD tile: the setup's, else the stock tile in VRAM doubled (again
 * only when its texels or palette changed); NULL if its icon is not an 8-bit
 * one in the lower half. */
static const uint16_t *t3_face_tile(unsigned id) {
    T3Face *f=&t3_faces[id];
    if(f->tile)return f->tile;
    unsigned x,y,cx,cy;
    const uint16_t *vram=gpu_get_vram();
    if(!vram || !icon_place(id,&x,&y,&cx,&cy))return NULL;
    uint16_t src[TILE_W*TILE_H+256];
    for(unsigned r=0;r<TILE_H;r++) {
        unsigned sx=x,sy=y+r;
        if(id==TEKKEN3_T3_TRUE_OGRE){sx=x+(r/OGRE_STRIP_H)*TILE_W;sy=y+r%OGRE_STRIP_H;}  /* his three strips */
        memcpy(src+r*TILE_W,vram+(size_t)sy*1024+sx,TILE_W*2);
    }
    memcpy(src+TILE_W*TILE_H,vram+(size_t)cy*1024+cx,512);
    if(!f->smooth_ok || memcmp(src,f->source,sizeof src)) {
        memcpy(f->source,src,sizeof src);
        t3_smooth(src,f->smooth);
        f->smooth_ok=1;
    }
    return f->smooth;
}
static void t3_place(unsigned id,unsigned *x,unsigned *y) {
    unsigned q=HD_SLOTS+id;
    if(q<2*HD_COLS){hd_slot_place(q,x,y);return;}
    q-=2*HD_COLS;*x=384+(q%10)*HD_TILE_W;*y=768+(q/10)*HD_TILE_H;
}
/* The loading screen (state 11, then 8 before the fight): only the players'
 * portraits and cards draw from the upper half there. */
static int roster_loading(void) {
    unsigned state=tekken3_screen();
    return state==TEKKEN3_SCREEN_LOADING || (state==TEKKEN3_SCREEN_FIGHT && tekken3_phase()<TEKKEN3_FIGHT_PHASE_READY);
}
static int rect_hit(int x,int y,int w,int h,int rx,int ry,int rw,int rh) {
    return x<rx+rw && rx<x+w && y<ry+rh && ry<y+h;
}
/* What tekken3_ttt1_roster_high_vram_used reports, to see it change: 0 nothing,
 * 1 the selector's whole set, else the loading screen's pieces. */
int tekken3_ttt1_roster_high_vram_mode(void) {
    if(!tekken3_roster_tiles_active && !portrait_face[0] && !portrait_face[1])return 0;
    if(!roster_loading())return 1;
    return 2|(card_x[0]>=0)<<2|(card_x[1]>=0)<<3|(portrait_face[0]!=0)<<4|(portrait_face[1]!=0)<<5|
           (int)(psx_mod_read_half(TEKKEN3_FIGHTER_IDS)&63)<<6|(int)(psx_mod_read_half(TEKKEN3_FIGHTER_IDS+2)&63)<<12|
           team_screen(tekken3_screen())<<18;
}
/* The upper half this file takes while its tiles or portraits are up: on the
 * selectors, the 2 x 16 tile slots, the two portraits, the stock tiles past
 * the slots; on the loading screen, the players' portraits, their guests'
 * card tiles and their stock fighters' tiles (the arcade HUD keeps clear of
 * them, src/tekken3_arcade_hud.c); nothing otherwise (in fights the others
 * write there and put theirs back). */
int tekken3_ttt1_roster_high_vram_used(int x,int y,int w,int h) {
    if(!tekken3_roster_tiles_active && !portrait_face[0] && !portrait_face[1])return 0;
    if(roster_loading()) {
        for(unsigned p=0;p<2;p++) {
            if(portrait_face[p] && rect_hit(x,y,w,h,192*(int)p,768,HD_PORTRAIT_W,HD_PORTRAIT_H))return 1;
            if(card_x[p]>=0 && rect_hit(x,y,w,h,card_x[p],card_y[p],HD_TILE_W,HD_TILE_H))return 1;
            unsigned id=psx_mod_read_half(TEKKEN3_FIGHTER_IDS+2*p),tx,ty;
            if(id<T3_FACES) {
                t3_place(id,&tx,&ty);
                if(rect_hit(x,y,w,h,(int)tx,(int)ty,HD_TILE_W,HD_TILE_H))return 1;
            }
        }
        /* Team Battle's FIGHT screen lines both teams up: every member's
         * icon (the team entries at 0x800AFAE1, 13 bytes a team, ID * 4 +
         * costume) draws its HD tile, and the alternative faces' too. */
        if(team_screen(tekken3_screen())) {
            unsigned tx,ty;
            for(unsigned a=0;a<ALT_FACES;a++) {
                hd_slot_place(GUEST_MAX+a,&tx,&ty);
                if(rect_hit(x,y,w,h,(int)tx,(int)ty,HD_TILE_W,HD_TILE_H))return 1;
            }
            for(unsigned p=0;p<2;p++)for(unsigned i=0;i<8;i++) {
                unsigned id=psx_mod_read_byte(0x800afae1+13*p+i)>>2;
                if(id<T3_FACES)t3_place(id,&tx,&ty);
                else if(id>=GUEST_ID && id<GUEST_ID+tekken3_roster_count)hd_slot_place(id-GUEST_ID,&tx,&ty);
                else continue;
                if(rect_hit(x,y,w,h,(int)tx,(int)ty,HD_TILE_W,HD_TILE_H))return 1;
            }
        }
        return 0;
    }
    static const int r[3][4]={ {0,512,HD_COLS*HD_TILE_W,2*HD_TILE_H},
                               {0,768,192+HD_PORTRAIT_W,HD_PORTRAIT_H},
                               {384,768,10*HD_TILE_W,((T3_FACES+HD_SLOTS-2*HD_COLS+9)/10)*HD_TILE_H} };
    for(unsigned i=0;i<3;i++)
        if(x<r[i][0]+r[i][2] && r[i][0]<x+w && y<r[i][1]+r[i][3] && r[i][1]<y+h)return 1;
    return 0;
}
static void t3_tiles_put(void) {
    t3_faces_load();
    for(unsigned id=0;id<T3_FACES;id++) {
        unsigned slot=T3_SPRITE0+id,x,y;
        const uint16_t *px=id<RANKING_FACE_SLOTS && face_lent[id]?NULL:t3_face_tile(id);
        uint32_t uv=psx_mod_read_word(TEKKEN3_ICON_TABLE+id*8),page=psx_mod_read_word(TEKKEN3_ICON_TABLE+id*8+4)&0xffff;
        t3_place(id,&x,&y);
        int ready=px && hd_rect_ready(x,y,HD_TILE_W,HD_TILE_H,px);
        if(id==TEKKEN3_T3_TRUE_OGRE) {
            for(unsigned k=0;k<OGRE_STRIPS;k++) {
                unsigned s=k?T3_SPRITE0+T3_FACES+k-1:slot;
                if(ready)psx_mod_gpu_sprite_hd_set(s,page,uv+k*TILE_W*2,TILE_W*2,ogre_strip_rows[k],
                                                   x,y+k*OGRE_STRIP_H*2,HD_TILE_W,ogre_strip_rows[k]*2);
                else psx_mod_gpu_sprite_hd_clear(s);
            }
        } else if(ready)psx_mod_gpu_sprite_hd_set(slot,page,uv,TILE_W*2,TILE_H,x,y,HD_TILE_W,HD_TILE_H);
        else psx_mod_gpu_sprite_hd_clear(slot);
    }
}
/* For the arcade HUD (src/tekken3_arcade_hud.c), which puts the stock
 * fighters' HD tiles on the rankings' icons: ID's 64 x 116 tile, NULL if
 * none or while its icon is lent to a guest. */
const uint16_t *tekken3_ttt1_stock_face_hd(unsigned id) {
    if(id>=T3_FACES || (id<RANKING_FACE_SLOTS && face_lent[id]))return NULL;
    t3_faces_load();
    return t3_face_tile(id);
}
/* ID's arcade portrait, or NULL (the stock one stays). */
static const uint16_t *t3_face_portrait(unsigned id) {
    t3_faces_load();
    return id<T3_FACES?t3_faces[id].portrait:NULL;
}
/* The stock icons' palettes (a 256 x 1 row each, (256, 480 + slot)) are
 * crossed by player 1's texture band (x 384..447): a guest's costume writes
 * over their entries 184..191 in the fight. The selector reloads them when a
 * mode opens it, not when Practice's PLAYER SELECT comes back to it from the
 * fight, and the stock icons showed spots. They are saved on a selector that
 * the game has just set up, and put back when it reopens after a fight. */
static uint16_t icon_palettes[RANKING_FACE_SLOTS][256];
int tekken3_roster_icon_palettes_saved;
void tekken3_roster_icon_palettes_move(int save) {
    for(unsigned slot=0;slot<21;slot++) {
        unsigned x,y,cx,cy;
        if(!icon_place(slot,&x,&y,&cx,&cy))continue;
        if(save)gr_vram_transfer_out(cx,cy,256,1,icon_palettes[slot]);
        else gr_vram_transfer_in(cx,cy,256,1,icon_palettes[slot]);
    }
    if(save)tekken3_roster_icon_palettes_saved=1;
}
/* TEAM BATTLE RESULTS history (overlay loaded in state 12): each fight's
 * two fighters are read from the team lists and clamped to 88, "?"
 * (0x800EE368 / 0x800EE374); the icon routine (0x800F0CFC) then takes IDs
 * of 22 and above down its several-strip "?" path (0x800F0E50) and reads a
 * 22-entry icon table at 0x800B9158 (lui 0x800C + addiu -0x6EA8; 8 bytes:
 * u | v << 8 | palette << 16, then the texture page),
 * each icon a 32 x 58 tile drawn at half size. Let the guests through: no
 * clamp, only 22 itself on the "?" path, and a copy of the table extended
 * with each guest's Tag page tile, which state 12 keeps in VRAM.
 * The routine gets ID * 4 + costume (s4) and looks up ID: the copy has an
 * entry per costume instead (sll v1,s4,3), so that Panda and Tiger get
 * their tiles, and a second table follows with each entry's defeated
 * (flag 0x20) icon, read in place of the stock grey ramp's palette
 * (0x7D50, kept for all but Panda and Tiger, whose palettes have grey
 * copies of their own). */
static uint32_t results_icons;
static int results_overlay_patched(void) {
    return results_icons && psx_mod_read_word(0x800f0e1c)==(0x3c020000|(results_icons>>16));
}
void tekken3_roster_results_history_patch(void) {
    if(tekken3_mode()!=TEKKEN3_MODE_TEAM_BATTLE || !tekken3_roster_count)return;
    int stock=results_overlay_stock(),patched=results_overlay_patched();
    if(!stock && !patched)return;
    enum { RESULT_ICONS=DR_ID+DR_MAX, RESULT_ENTRIES=RESULT_ICONS*4, GREY_TABLE=RESULT_ENTRIES*8,
           GREY_RAMP=0x7d50 };
    if(!results_icons && !(results_icons=psx_mod_alloc_guest_memory(2*GREY_TABLE,16)))return;
    /* The screen came up with the places given to the Tag page's guests
     * (tiles_upload): a DR member had none, and showed "?". Each member of
     * either team asks for its place every frame: a DR member takes one of a
     * guest in neither team, and the members' places are never the oldest. */
    for(unsigned p=0;p<2;p++) {
        unsigned size=psx_mod_read_byte(0x800afae1+13*p+12);
        for(unsigned i=0;i<size && i<8;i++) {
            int k=tekken3_guest_character(psx_mod_read_byte(0x800afae1+13*p+i)>>2);
            if(k>=0)place_for((unsigned)k);
        }
    }
    /* The overlay's table is its own copy of the game's icon table
     * (0x8002152C), filled after the overlay loads: take the stock table,
     * with entry 21 as it was before __wrap_func_8004B928 borrowed it. */
    for(unsigned v=0;v<RESULT_ENTRIES;v++) {
        /* 0x59 (22 * 4 + 1) reads ID 23's entry (0x800F0E0C). */
        unsigned id=v==0x59?GUEST_ID:v>>2;
        uint32_t uv,page,grey=0;
        const Tekken3Guest *alt=alt_face(id,v&3);
        if(alt){unsigned a=(unsigned)(alt-tekken3_roster_alt_faces);uv=alt_tile_uv(a,0);grey=alt_tile_uv(a,1);page=TILE_PAGE;}
        else if(id>=GUEST_ID){
            /* The place the character holds (place_for gave it one when the
             * screen drew it), else "?". */
            int k=tekken3_guest_character(id),pl=k>=0?entry_place[k]-1:-1;
            uv=pl>=0?place_uv((unsigned)pl,place_palette_y((unsigned)pl,0)):tekken3_roster_stock_icon_uv;
            page=pl>=0?place_page((unsigned)pl):tekken3_roster_stock_icon_page;
            if(pl>=GUEST_MAX)grey=place_uv((unsigned)pl,place_palette_y((unsigned)pl,1));
        }
        else if(id==21){uv=tekken3_roster_stock_icon_uv;page=tekken3_roster_stock_icon_page;}
        else {uv=psx_mod_read_word(TEKKEN3_ICON_TABLE+id*8);page=psx_mod_read_word(TEKKEN3_ICON_TABLE+id*8+4);}
        uint32_t e=results_icons+v*8;
        psx_mod_write_word(e,uv);psx_mod_write_word(e+4,page);
        psx_mod_write_word(e+GREY_TABLE,grey?grey:(uv&0xffff)|(uint32_t)GREY_RAMP<<16);
        psx_mod_write_word(e+GREY_TABLE+4,page);
    }
    patch(0x800ee368,0x24060058,0);                 /* no "?" clamp for player 1 */
    patch(0x800ee374,0x24120058,0);                 /* nor for player 2 */
    patch(0x800f0e50,0x28820016,0x38820016);        /* slti -> xori: only 22 is "?" */
    patch(0x800f0e24,0x000418c0,0x001418c0);        /* sll v1,a0,3 -> sll v1,s4,3 */
    /* andi v0,s3,0x20; lw s4,0(v1); then: beq v0,zero,+4; lhu s3,4(v1);
     * lw s4,GREY_TABLE(v1); nop; nop (was lui v0,0x7D50; or s4,v1,v0). */
    if(psx_mod_read_word(0x800f0e44)==0x0062a025) {
        patch(0x800f0e34,0x94730004,0x10400004);
        patch(0x800f0e38,0x10400003,0x94730004);
        patch(0x800f0e3c,0x3283ffff,0x8c740000|GREY_TABLE);
        patch(0x800f0e40,0x3c027d50,0);
        patch(0x800f0e44,0x0062a025,0);
    }
    patch(0x800f0e1c,0x3c02800c,0x3c020000|(results_icons>>16));
    patch(0x800f0e20,0x24429158,0x34420000|(results_icons&65535));
}
void tekken3_roster_loading_card_palette(unsigned p) {
    const Tekken3Guest *g=card_face(p);
    if(!g)return;
    ttt1_ui_palette_upload(&tekken3_roster_loading_palette[p],LOADING_PALETTE_Y+p,(const uint16_t*)(g->ui+g->ui_offsets[4]+20));
}
void __wrap_func_8004B928(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x8004b928)) {
        /* Player 2's moved tiles lie over the stock icons (mod.c). */
        if(tekken3_screen()!=TEKKEN3_SCREEN_FIGHT || tekken3_phase()<TEKKEN3_FIGHT_PHASE_READY)tekken3_ttt1_moved_tiles_hide();
        uint32_t slot=cpu->gpr[29]+16;
        /* The grid's per-player small portrait (call returning to
         * 0x8005431C) turns any ID of 22 and above into 88, "?", with a
         * bound compiled into the recompiled code. Take the ID from the
         * player's cell instead: x at s1-28, y at s1-24. */
        /* The same call draws every member of the team panel (s0 = member,
         * s1 = player block + 36: availability mask, then +8 the count
         * chosen). Chosen members keep their own ID. In Team Battle the
         * others, the one being chosen included, stay "?" until the choice
         * is confirmed, as on the stock page; elsewhere the member being
         * chosen shows the cell under the cursor while it is still free. */
        if(cpu->gpr[31]==0x8005431c && cpu->gpr[16]<psx_mod_read_word(cpu->gpr[17]+8) &&
           cpu->gpr[16]<8) {
            /* A member already chosen: its ID came clamped to 88 like any ID
             * of 22 and above. The choices follow at +56 of the block. */
            unsigned member=psx_mod_read_word(cpu->gpr[17]+20+cpu->gpr[16]*4);
            if(tekken3_guest_character(member>>2)>=0)psx_mod_write_word(slot,member&~3u);
        } else if(cpu->gpr[31]==0x8005431c && tekken3_roster_grid_page && tekken3_mode()!=TEKKEN3_MODE_TEAM_BATTLE &&
           cpu->gpr[16]==psx_mod_read_word(cpu->gpr[17]+8)) {
            /* Only for a player choosing (block state 3, at s1-36): one
             * who has not joined (8) keeps "?", whatever cell the block
             * holds (GH#59: player 2's "?" became Kazuya, cell 0). */
            unsigned x=psx_mod_read_word(cpu->gpr[17]-28),y=psx_mod_read_word(cpu->gpr[17]-24);
            if(psx_mod_read_word(cpu->gpr[17]-36)==GRID_CHOOSING && x<GRID_COLS && y<3) {
                unsigned cell_id=psx_mod_read_byte(tekken3_roster_team_table+(y*GRID_COLS+x)*6+4);
                if(tekken3_guest_character(cell_id>>2)>=0 &&
                   (psx_mod_read_word(cpu->gpr[17])&(1u<<((cell_id>>2)&31))))
                    psx_mod_write_word(slot,cell_id);
            }
        }
        /* Team Battle's FIGHT screen (overlay call returning to 0x800B33D0)
         * lines up each team's other members, starting after the fighter on
         * stage and wrapping round: those still to fight, then the defeated
         * (checked, flags 0x68). s1 is the sprite's rank in the screen's
         * list: player 1's members from 0, three other sprites, then player
         * 2's (10..16 for teams of eight, 6..8 for teams of four). A guest's
         * ID comes clamped to 88 ("?"), like a CPU member still to fight.
         * Teams: 13 bytes from 0x800AFAE1 per player, ID * 4 + costume, +8
         * the member on stage, +12 the size. The game shows a player's whole
         * team but only the CPU's defeated members, the others "?": a guest
         * shows under the same rule. */
        if(cpu->gpr[31]==0x800b33d0 && tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE &&
           psx_mod_read_word(slot)==88) {
            unsigned size1=psx_mod_read_byte(0x800afae1+12);
            if(!size1 || size1>8)size1=8;
            unsigned s1=cpu->gpr[17],p=s1>=size1+2,j=p?s1-(size1+2):s1;
            uint32_t team=0x800afae1+13*p;
            unsigned size=psx_mod_read_byte(team+12),stage=psx_mod_read_byte(team+8);
            if(!size || size>8)size=8;
            unsigned m=(stage+1+j)%size;
            /* A player's own picks (team + 10 of them) show; the places the game
             * drew for the Random fill stay "?" until fought, like the stock
             * fighters drawn there. */
            unsigned picked=tekken3_side(p)==TEKKEN3_SIDE_HUMAN?psx_mod_read_byte(team+10):0;
            if(j+1<size && (m<picked || m<stage)) {
                unsigned member=psx_mod_read_byte(team+m);
                if(tekken3_guest_character(member>>2)>=0)psx_mod_write_word(slot,member&~3u);
            }
        }
        /* TEAM BATTLE RESULTS (state 12, overlay call returning to
         * 0x800EE150): s5 is the team list, s0 the member. */
        if(cpu->gpr[31]==0x800ee150 && psx_mod_read_word(slot)==88 &&
           (cpu->gpr[21]==0x800afae1 || cpu->gpr[21]==0x800afaee) && cpu->gpr[16]<8) {
            unsigned member=psx_mod_read_byte(cpu->gpr[21]+cpu->gpr[16]);
            if(tekken3_guest_character(member>>2)>=0)psx_mod_write_word(slot,member&~3u);
        }
        unsigned id=psx_mod_read_word(slot)>>2,costume=psx_mod_read_word(slot)&3;
        int k=tekken3_guest_character(id);
        /* Panda, Tiger: the icon is asked for with the costume (ID * 4 +
         * costume: the team panel, the FIGHT screen). Not in the attract
         * rankings, which list a character, not a costume. */
        const Tekken3Guest *alt=k<0 && tekken3_screen()!=TEKKEN3_SCREEN_RANKING?alt_face(id,costume):NULL;
        if(k<0 && !alt && cpu->gpr[31]==0x800f0420 && survival_end(tekken3_screen()))alt=tekken3_roster_survival_face(id);
        /* The attract rankings (state 17): the guest's face lies over the
         * icon of a stock fighter they do not list (tekken3_ttt1_records.c). */
        if(k>=0 && tekken3_screen()==TEKKEN3_SCREEN_RANKING) {
            int lent=tekken3_ranking_guest_slot(id);
            if(lent>=0){psx_mod_write_word(slot,(uint32_t)lent*4);k=-1;id=(unsigned)lent;}
        }
        if(k>=0) {
            /* Borrow icon slot 21: the Tag page tile of guest k, or on the
             * loading screen the card of the player who chose it. */
            uint32_t uv,tpage=ICON_PAGE;
            if((team_screen(tekken3_screen()) ||
                time_attack_end(tekken3_screen())) && !tekken3_roster_tiles_active)
                tekken3_roster_tiles_upload();
            /* Team Battle's FIGHT screen lines up the team's members: the
             * Tag page tiles are still in VRAM there (tiles_release waits). */
            int team_loading=(team_screen(tekken3_screen()) || tekken3_screen()==TEKKEN3_SCREEN_RESULTS) &&
                tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE && tekken3_roster_tiles_active;
            if(tekken3_screen()==TEKKEN3_SCREEN_LOADING && !team_loading) {
                unsigned p=psx_mod_read_half(TEKKEN3_FIGHTER_IDS)==id?0:1;
                if(!tekken3_roster_loading_card_drawn[p]){tekken3_roster_loading_card_drawn[p]=1;tekken3_roster_loading_card_palette(p);}
                uv=card_uv(p);
            } else {
                /* The place of its tile; none free: "?". With the tiles
                 * down, a guest's place as before the places came: k. */
                int pl=place_for((unsigned)k);
                if(pl<0 && !tekken3_roster_tiles_active && k<GUEST_MAX)pl=k;
                if(pl<0)uv=0;
                else {
                    uv=place_uv((unsigned)pl,place_palette_y((unsigned)pl,0));
                    tpage=place_page((unsigned)pl);
                    uint32_t flags=psx_mod_read_word(cpu->gpr[29]+20);
                    int grey=team_loading && (flags&0x20)?grey_palette_row((unsigned)k):0;
                    if(grey) {
                        uv=place_uv((unsigned)pl,(unsigned)grey);
                        psx_mod_write_word(cpu->gpr[29]+20,flags&~0x20u);
                    }
                }
            }
            if(!uv)psx_mod_write_word(slot,88);               /* "?" */
            else {
                psx_mod_write_word(slot,21*4);
                psx_mod_write_word(TEKKEN3_ICON_TABLE+21*8,uv);
                psx_mod_write_half(TEKKEN3_ICON_TABLE+21*8+4,tpage);
            }
        } else if(alt) {
            /* Slot 21 as for a guest: Panda's or Tiger's tile beside the
             * guests' (tiles_upload), greyed in its own palette row for a
             * defeated member; on the loading screen, the player's card. */
            unsigned a=(unsigned)(alt-tekken3_roster_alt_faces),state=tekken3_screen();
            if((team_screen(state) || time_attack_end(state) || survival_end(state)) && !tekken3_roster_tiles_active)tekken3_roster_tiles_upload();
            int team_loading=(team_screen(state) || state==TEKKEN3_SCREEN_RESULTS) && tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE && tekken3_roster_tiles_active;
            uint32_t uv=0,tpage=TILE_PAGE;
            if(state==TEKKEN3_SCREEN_LOADING && !team_loading) {
                unsigned p=psx_mod_read_half(TEKKEN3_FIGHTER_IDS)==id && psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES)==costume?0:1;
                if(card_face(p)==alt) {
                    if(!tekken3_roster_loading_card_drawn[p]){tekken3_roster_loading_card_drawn[p]=1;tekken3_roster_loading_card_palette(p);}
                    uv=card_uv(p);
                    tpage=ICON_PAGE;
                }
            } else if(tekken3_roster_tiles_active) {
                uint32_t flags=psx_mod_read_word(cpu->gpr[29]+20);
                int grey=team_loading && (flags&0x20);
                if(grey)psx_mod_write_word(cpu->gpr[29]+20,flags&~0x20u);
                uv=alt_tile_uv(a,grey);
            }
            if(uv) {
                psx_mod_write_word(slot,21*4);
                psx_mod_write_word(TEKKEN3_ICON_TABLE+21*8,uv);
                psx_mod_write_half(TEKKEN3_ICON_TABLE+21*8+4,tpage);
            }
        } else if(id==21) {
            psx_mod_write_word(TEKKEN3_ICON_TABLE+21*8,tekken3_roster_stock_icon_uv);
            psx_mod_write_word(TEKKEN3_ICON_TABLE+21*8+4,tekken3_roster_stock_icon_page);
        }
    }
    __real_func_8004B928(cpu);
}
/* The player whose portrait the decoder makes: selector, s0 = the player's
 * block; loading screen, s4 = the player. -1 for another caller. */
static int portrait_player(const CPUState *cpu) {
    if(cpu->gpr[31]==0x8010e574) {
        uint32_t b=cpu->gpr[16]-TEKKEN3_SELECTOR_BLOCKS;
        return b==0?0:b==TEKKEN3_SELECTOR_BLOCK_SIZE?1:-1;
    }
    return cpu->gpr[31]==0x8004c814 && cpu->gpr[20]<2?(int)cpu->gpr[20]:-1;
}
void __wrap_func_80031BFC(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x80031bfc) &&
       ((cpu->gpr[31]==0x8010e574 && tekken3_guest_character(psx_mod_read_word(cpu->gpr[16]+0x1c))>=0) ||
        (cpu->gpr[31]==0x8004c814 && cpu->gpr[20]<2 &&
         tekken3_guest_character(psx_mod_read_half(TEKKEN3_FIGHTER_IDS+cpu->gpr[20]*2))>=0))) {
        /* Selector: the guest of the cell. Loading screen: the player's choice. */
        unsigned id=cpu->gpr[31]==0x8004c814?psx_mod_read_half(TEKKEN3_FIGHTER_IDS+cpu->gpr[20]*2):
                    psx_mod_read_word(cpu->gpr[16]+0x1c);
        const Tekken3Guest *g=&tekken3_roster[tekken3_guest_character(id)];
        copy_host(cpu->gpr[5],g->ui+g->ui_offsets[0],g->ui_lengths[0]);
        hd_portrait_face(portrait_player(cpu),g);
        cpu->gpr[2]=g->ui_lengths[0];cpu->pc=cpu->gpr[31];return;
    }
    /* Panda, Tiger: the stock portrait (Kuma's, Eddy's) was read and goes
     * through the decoder; the confirmed costume's face comes out instead.
     * Selector: s0 is the player block (+0 state, +0x1C character, +0x20
     * costume); loading screen: s4 is the player. */
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x80031bfc)) {
        const Tekken3Guest *g=NULL;
        if(cpu->gpr[31]==0x8010e574) {
            unsigned state=psx_mod_read_word(cpu->gpr[16]);
            if(state!=CHOOSING && state!=CHOOSING_CPU)
                g=alt_face(psx_mod_read_word(cpu->gpr[16]+0x1c),psx_mod_read_word(cpu->gpr[16]+0x20));
        } else if(cpu->gpr[31]==0x8004c814 && cpu->gpr[20]<2)
            g=alt_face(psx_mod_read_half(TEKKEN3_FIGHTER_IDS+cpu->gpr[20]*2),psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+cpu->gpr[20]*2));
        if(g) {
            copy_host(cpu->gpr[5],g->ui+g->ui_offsets[0],g->ui_lengths[0]);
            hd_portrait_face(portrait_player(cpu),g);
            cpu->gpr[2]=g->ui_lengths[0];cpu->pc=cpu->gpr[31];return;
        }
    }
    /* A stock portrait: the fighter's arcade one if the setup made it (B186). */
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x80031bfc)) {
        int p=portrait_player(cpu);
        unsigned id=cpu->gpr[31]==0x8010e574?psx_mod_read_word(cpu->gpr[16]+0x1c):
                    p>=0?psx_mod_read_half(TEKKEN3_FIGHTER_IDS+(unsigned)p*2):0xffff;
        hd_portrait_pixels(p,t3_face_portrait(id));
    }
    __real_func_80031BFC(cpu);
}
/* Loading-screen portrait is the same native banded TIM. */
void __wrap_func_80052AD0(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x80052ad0) &&
       cpu->gpr[31]==0x80052770 && cpu->gpr[20]<2 &&
       tekken3_guest_character(psx_mod_read_half(TEKKEN3_FIGHTER_IDS+cpu->gpr[20]*2))>=0) {
        /* The loader expects compressed input. Its decoder wrapper supplies
         * the validated TIM; never feed a raw TIM into the native LZ decoder. */
        psx_mod_write_byte(cpu->gpr[4],0);
        cpu->gpr[2]=0;cpu->pc=cpu->gpr[31];return;
    }
    __real_func_80052AD0(cpu);
}
/* The loading screen reloads a player's portrait only when the one asked
 * for (a byte per player, 0x800B8D5A + player) differs from the one held
 * (0x80098106 + player; the selector's cursor byte). Every guest asks for
 * 21, the stock "guest" portrait, and 21 is also what the byte holds for a
 * player 2 who never joined the grid, or after an earlier guest: the load
 * was skipped and the CPU's guest showed a silhouette (Tekken Ball), or the
 * previous guest's face. Outside the selector and the grid, a guest's held
 * portrait is marked as none (0xFF), so it always reloads, from the guest's
 * own files (__wrap_func_80031BFC). */
enum { HELD_PORTRAIT=0x80098106u };
enum { GUEST_PORTRAIT=21, NO_PORTRAIT=0xff };
void tekken3_roster_portrait_reload(unsigned player) {
    if(psx_mod_read_byte(HELD_PORTRAIT+player)==GUEST_PORTRAIT)psx_mod_write_byte(HELD_PORTRAIT+player,NO_PORTRAIT);
}
void tekken3_roster_portraits_tick(unsigned state) {
    if(state==TEKKEN3_SCREEN_SELECTOR || state==TEKKEN3_SCREEN_VS_GRID)return;
    for(unsigned p=0;p<2;p++) {
        unsigned id=psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2);
        if(tekken3_guest_character(id)>=0)tekken3_roster_portrait_reload(p);
        /* Kuma and Panda, Eddy and Tiger ask for the same portrait: always
         * reload theirs, so the costume's face comes out (alt_face). Not
         * during the loading screen itself, which would load it again. */
        else if(state!=TEKKEN3_SCREEN_LOADING && alt_face_character(id))psx_mod_write_byte(HELD_PORTRAIT+p,NO_PORTRAIT);
    }
}
/* What this module keeps in save states (tekken3_state.h): what the pages drew over in video memory, and which cells hold what. */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(tiles,tile_pixels); TEKKEN3_KEEP(tiles,tile_backup); TEKKEN3_KEEP(tiles,palette_pixels);
    TEKKEN3_KEEP(tiles,palette_backup); TEKKEN3_KEEP(tiles,tekken3_roster_tiles_active);
    TEKKEN3_KEEP(tiles,more_active); TEKKEN3_KEEP(tiles,place_owner); TEKKEN3_KEEP(tiles,entry_place);
    TEKKEN3_KEEP(tiles,place_grey); TEKKEN3_KEEP(tiles,place_asked);
    TEKKEN3_KEEP(tiles,tekken3_roster_tiles_frame); TEKKEN3_KEEP(tiles,grey_row);
    TEKKEN3_KEEP(tiles,grey_rows_used); TEKKEN3_KEEP(tiles,card_x); TEKKEN3_KEEP(tiles,card_y);
    TEKKEN3_KEEP(tiles,face_backup); TEKKEN3_KEEP(tiles,face_palette_backup); TEKKEN3_KEEP(tiles,face_lent);
    TEKKEN3_KEEP(tiles,tekken3_roster_faces_held); TEKKEN3_KEEP(tiles,icon_palettes);
    TEKKEN3_KEEP(tiles,tekken3_roster_icon_palettes_saved); TEKKEN3_KEEP_BLOCK(tiles,results_icons);
}
