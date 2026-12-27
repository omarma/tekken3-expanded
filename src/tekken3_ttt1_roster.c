/* SLUS-00402's opt-in extra roster entry. 21 remains the Force enemies,
 * 22 remains the empty-selection sentinel; Jun owns character ID 23 and
 * model ID 52. Private guest tables extend the stock tables without moving
 * their neighbours. Original disc data is never changed. */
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
#define LOG_MODULE "TTT1 characters"
#include "tekken3_log.h"

static void write_grid_page(void);
static unsigned tag_cols(void){return tekken3_roster_count>TAG_BASE?TAG_BASE_COLS+1:TAG_BASE_COLS;}
static void tag_place(unsigned k,unsigned *col,unsigned *row) {
    if(k<TAG_BASE){*col=k%TAG_BASE_COLS;*row=k/TAG_BASE_COLS;}
    else {*col=TAG_BASE_COLS;*row=k-TAG_BASE;}
}
/* The guest drawn at (col, row) on the Tag page, else -1. */
static int tag_guest_at(unsigned col,unsigned row) {
    for(unsigned k=0;k<tekken3_roster_count;k++) {
        unsigned c,r;tag_place(k,&c,&r);
        if(c==col && r==row)return (int)k;
    }
    return -1;
}
/* Cells in row `row` of the Tag page: they fill it from column 0. */
static unsigned tag_width(unsigned row) {
    unsigned n=0;
    while(n<tag_cols() && tag_guest_at(n,row)>=0)n++;
    return n;
}
static unsigned team_order[STOCK_GRID_CELLS];
/* 92 = 23 characters x 4 descriptor entries; each guest adds 4. The selector
 * overlay and the descriptor code test "ID < 22" (0x16): guest IDs pass up to
 * GUEST_ID+roster_count, or with the DR characters up to DR_ID+dr_count (the
 * IDs between, guests not installed, have Jin's descriptors). */
static unsigned id_end(void){return tekken3_roster_dr_count?DR_ID+tekken3_roster_dr_count:GUEST_ID+tekken3_roster_count;}
static unsigned team_bound(void){return id_end();}
static unsigned desc_bound(void){return 4*id_end();}
static unsigned select_bound(void){return id_end();}

/* Tag page grid on the cabinet selector: the stock grid's 35px pitch and
 * rows 62px apart, its columns (tag_cols) centred on the stock ten (x 11 to
 * 358 of 368). An even count lands on the stock slots (x = 11 + 35k), an odd
 * one half a slot off, on 168 + 35k: the 16:9 view knows both (its slot rule
 * and roster_centred_cell). Nine columns used to start on the second slot,
 * 46 px in from the left and 10 from the right (B44). 22 (0x16) is the stock
 * "no neighbour" value; the Tag page never reaches 22 cells. */
enum { GRID_PITCH_X=35, GRID_PITCH_Y=62, GRID_NONE=0x16 };
static unsigned tag_x0(void){return 11+(10-tag_cols())*GRID_PITCH_X/2;}

static uint32_t metadata,model_map,model_sizes,ui_color,body_profiles,desc,name_table,third_costume_table;
uint32_t tekken3_roster_team_table;
Ttt1UiPalette tekken3_roster_loading_palette[2];
/* Rows 496/497 hold arena palettes during the fight (Paul's floor, among
 * others), and the fight's last picture stays on screen for the first
 * frames of state 11: the OpenGL renderer draws it again from VRAM, so a
 * card palette put up then darkens the floor. It goes up when the loading
 * screen first asks for the card, the fight gone. */
int tekken3_roster_loading_card_drawn[2];
uint32_t tekken3_roster_stock_icon_uv,tekken3_roster_stock_icon_page;
/* Selector names. The overlay draws a character's name from the name atlas
 * (texture page 704,0) at u = (ID & 16) * 8, v = (ID & 15) * 16 (0x8010E8B4):
 * two columns of sixteen. 32..38 would wrap onto PAUL..HWOARANG, and the
 * second column has only rows 6..15 free. That computation is replaced by a
 * lookup in name_table[ID]; each player's hovered guest gets row 7 (player 1)
 * or 8 (player 2) of the second column, where its name is uploaded. The
 * table runs past the last ID (63) with the Devil Jin easter egg's two
 * (DEVIL_NAME_ID). */
enum { NAME_X=736, NAME_ROW=7, NAME_TABLE_IDS=66 };
static void patch_name_lookup(void) {
    static const uint32_t stock[5]={0x000310c0,0x30420080,0x3063000f,0x00031b00,0x00431025};
    for(unsigned i=0;i<5;i++)if(psx_mod_read_word(0x8010e8b4+i*4)!=stock[i])return;
    /* sll v1,v1,2 ; lui v0,hi ; addu v0,v0,v1 ; lw v0,lo(v0) ; nop */
    uint32_t hi=(name_table+0x8000)>>16,lo=name_table&0xffff;
    const uint32_t lookup[5]={0x00031880,0x3c020000|hi,0x00431021,0x8c420000|lo,0};
    for(unsigned i=0;i<5;i++)psx_mod_write_code_word(0x8010e8b4+i*4,lookup[i]);
}
static void write_names(void) {
    for(unsigned id=0;id<NAME_TABLE_IDS;id++)
        psx_mod_write_word(name_table+id*4,((id<<3)&0x80)|((id&15)<<12));
    unsigned shown[2]={~0u,~0u};
    for(unsigned p=0;p<2;p++) {
        unsigned id=psx_mod_read_word(TEKKEN3_SELECTOR_BLOCKS+0x1c+p*TEKKEN3_SELECTOR_BLOCK_SIZE);
        int k=tekken3_guest_character(id);
        if(k<0)continue;
        unsigned row=NAME_ROW+p;
        if(p==1 && shown[0]==id)row=NAME_ROW;   /* the same guest: one row */
        else gr_vram_transfer_in(NAME_X,row*16,tekken3_roster[k].name_halfwords,16,tekken3_roster[k].name_pixels);
        psx_mod_write_word(name_table+id*4,0x80|(row<<12));
        shown[p]=id;
    }
}
static int attempted,enabled=-1;
int tekken3_roster_initialized;
extern void __real_func_80052938(CPUState*);
extern void __real_func_80052940(CPUState*);
extern void __real_func_8004B790(CPUState*);
extern void __real_func_80052958(CPUState*);
extern void __real_func_80052990(CPUState*);
extern void __real_func_8006BF20(CPUState*);
extern void __real_func_8003626C(CPUState*);
extern void __real_func_80036294(CPUState*);
extern void __real_func_800362C4(CPUState*);
extern void __real_func_8003F044(CPUState*);

/* TEKKEN3_TTT1_ROSTER=0 (or its former name TEKKEN3_JUN_ROSTER=0) keeps the
 * stock selector. */
static int roster_setting(void) {
    const char *p=getenv("TEKKEN3_TTT1_ROSTER");
    if(!p || !*p)p=getenv("TEKKEN3_JUN_ROSTER");
    return !p || strcmp(p,"0");
}
int tekken3_ttt1_roster_enabled(void) {
    if(enabled<0)enabled=roster_setting();
    return enabled && tekken3_roster_initialized;
}
static void copy_guest(uint32_t dst,uint32_t src,unsigned n) {
    for(unsigned i=0;i<n;i++)psx_mod_write_byte(dst+i,psx_mod_read_byte(src+i));
}
static void indirect(uint32_t address,uint32_t expected) {
    unsigned offset=expected&65535;
    uint32_t target=offset==0x7d40?metadata:offset==0x58c4?model_map:offset==0x5a9c?model_sizes:tekken3_roster_team_table;
    /* A LUI replaces ADDIU without introducing a MIPS load-delay hazard.
     * Each extended table therefore has a 64 KiB aligned guest address. */
    patch(address,expected,0x3c000000u|(expected&0x001f0000u)|(target>>16));
}
static void immediate(uint32_t address,unsigned expected,unsigned replacement) {
    uint32_t op=psx_mod_read_word(address);
    if((op&65535)==expected)patch(address,op,(op&0xffff0000)|replacement);
}
/* Table bounds are rewritten ABSOLUTELY, not incrementally. immediate() only
 * fires when the operand still holds the stock value, so replaying it after a
 * first guest is a silent no-op - the classic way a second character ends up
 * reading past a table with no error at all. This variant accepts anything
 * from the stock value up to the target, and is idempotent at the target. */
static void bound(uint32_t address,unsigned stock,unsigned target) {
    uint32_t op=psx_mod_read_word(address);
    unsigned cur=op&65535;
    if(cur==target || cur<stock || cur>target)return;
    patch(address,op,(op&0xffff0000)|target);
}
/* Loading screen (VS) portrait: 0x8004B790 (ID, costume) points at a word
 * whose low byte is the portrait (0x95: index 21) and whose upper 24 bits
 * are the colour of the gradient drawn behind it (0x80051DB8), BGR as the
 * GPU takes it. The stock words are at 0x800214CC, one per fighter. Each
 * guest gets its own colour; one shared pale tint read as a white
 * background (B46, GH#70). RGB here. */
/* Each character's own, its engine data's (engine_load). */
static uint32_t guest_ui_word(const Tekken3Guest *g) {
    uint32_t rgb=g->tint?g->tint:0xb3d8ea;           /* none given: the old tint */
    return (rgb&0xff)<<24|(rgb&0xff00)<<8|(rgb>>16&0xff)<<8|0x95;
}
/* Roster entry k's descriptor: 12 bytes copied from Jin's, then its label.
 * The Devil Jin easter egg's follows the last (DEVIL_DESC). */
enum { DESC_STRIDE=80, DEVIL_DESC=ROSTER_MAX };
/* After body_profiles' 64 words: eight half-words per roster entry with radii of its own. */
enum { BODY_SPHERES=0x100 };
/* After those: eight half-words per player, the radii of a fight where a fighter's engine data say "bodies". */
enum { BODY_IDS=64, BODY_WIDE=BODY_SPHERES+ROSTER_MAX*16 };
static uint32_t body_stock[BODY_IDS];      /* each character's own radii, what body_profiles holds otherwise */
/* Dark Resurrection keeps the bodies apart with spheres 1.2 times Tekken 3's. On the stock ones a DR attack
 * carries the attacker as far, the opponent is pushed back half as much, and the limb goes through the body:
 * the hit's spark, lit at the end of the limb, came out behind it. In the fights of a character whose data
 * say "bodies", both fighters' radii are that percentage of their own; elbows with a radius of their own
 * ("push") keep it. Stateless: a loaded save state is put right on the next frame. */
static void body_radii_tick(void) {
    unsigned percent=0,id[2];
    if(!body_profiles || !body_stock[0])return;
    for(unsigned p=0;p<2;p++) {
        id[p]=psx_mod_read_half(tekken3_actor(p)+TEKKEN3_ACTOR_ID);
        int k=tekken3_guest_character(id[p]);
        if(k>=0 && (unsigned)tekken3_roster[k].bodies>percent)percent=(unsigned)tekken3_roster[k].bodies;
    }
    for(unsigned i=0;i<BODY_IDS;i++) {
        uint32_t radii=body_stock[i];
        for(unsigned p=0;percent && radii && p<2;p++) if(id[p]==i) {
            int k=tekken3_guest_character(i);
            uint32_t wide=body_profiles+BODY_WIDE+p*16;
            for(unsigned s=0;s<8;s++) {
                unsigned r=psx_mod_read_half(radii+s*2);
                if(!((s==1 || s==2) && k>=0 && tekken3_roster[k].push))r=r*percent/100;
                psx_mod_write_byte(wide+s*2,(unsigned char)r);psx_mod_write_byte(wide+s*2+1,(unsigned char)(r>>8));
            }
            radii=wide;
            break;
        }
        if(psx_mod_read_word(body_profiles+i*4)!=radii)psx_mod_write_word(body_profiles+i*4,radii);
    }
}
static uint32_t guest_desc(unsigned k){return desc+k*DESC_STRIDE;}
/* The guests' extended descriptor table, and a guest's descriptor for a
 * character ID (0 for a stock fighter). */
uint32_t tekken3_descriptor_table(void){return metadata;}
uint32_t tekken3_guest_descriptor(unsigned id){int k=tekken3_guest_character(id);return k<0?0:guest_desc((unsigned)k);}
static void write_label(unsigned k) {
    const Tekken3Guest *g=&tekken3_roster[k];
    uint32_t d=guest_desc(k);
    unsigned n=(unsigned)strlen(g->label)+1;
    if(n>DESC_STRIDE-12)n=DESC_STRIDE-12;
    copy_host(d+12,(const unsigned char*)g->label,n);
    psx_mod_write_byte(d+DESC_STRIDE-1,0);
    /* Byte 5 = the name's width in PIXELS, not a constant: JUN is 24 px
     * (6 half-words of 4 px) and the stock code hard-coded 24 there, which cut
     * KAZUYA -- 48 px of bitmap -- down to its first three letters. Native
     * names such as YOSHIMITSU fit because the game reads this width and a
     * zero-terminated string, with no fixed bound. */
    psx_mod_write_byte(d+5,(unsigned char)(g->name_halfwords*4));
}
static void initialize(void) {
    if(attempted)return;attempted=1;
    tekken3_roster_select_guest();
    if(!tekken3_roster_count){LOG_WARNING("no guest passed interface validation");return;}
    /* The 64 KiB alignment may take up to 0xFFF0 bytes of the allocation. */
    uint32_t allocation=psx_mod_alloc_guest_memory(0x42000,16);
    if(!allocation){LOG_ERROR("roster allocation failed");return;}
    uint32_t area=(allocation+65535u)&~65535u;
    metadata=area;model_map=area+0x10000;model_sizes=area+0x20000;tekken3_roster_team_table=area+0x30000;
    /* name_table: NAME_TABLE_IDS words (to 0x30908); third_costume_table:
     * THIRD_COSTUME_IDS bytes; ui_color: a word per roster entry (to
     * 0x30A24); desc: ROSTER_MAX + 1 strides (Devil Jin's last) end at
     * 0x31760, under 0x42000 - 0xFFF0. */
    name_table=area+0x30800;third_costume_table=area+0x30940;ui_color=area+0x30980;desc=area+0x30a40;
    tekken3_roster_stock_icon_uv=psx_mod_read_word(TEKKEN3_ICON_TABLE+21*8);
    tekken3_roster_stock_icon_page=psx_mod_read_word(TEKKEN3_ICON_TABLE+21*8+4);
    copy_guest(metadata,TEKKEN3_FIGHTER_RECORDS,92*4);
    copy_guest(model_map,TEKKEN3_MODEL_MAP,92);
    copy_guest(model_sizes,0x80095a9c,52*12);
    copy_guest(model_sizes+52*12,0x80095a9c+18*12,12);
    /* Body separation has its own eight-sphere table, independent of the
     * fourteen damage hurtboxes. The stock table ends at character 21;
     * indexing it with Jun's ID read 0x0000000e as a profile pointer. */
    body_profiles=model_sizes+0x1000;
    copy_guest(body_profiles,0x80096f60,22*4);
    /* IDs between the guests and the DR characters (fewer than 18 guests):
     * Jin's records, never shown. */
    for(unsigned id=GUEST_ID+tekken3_roster_count;tekken3_roster_dr_count && id<DR_ID;id++) {
        psx_mod_write_word(body_profiles+id*4,psx_mod_read_word(0x80096f60+TEKKEN3_T3_JIN*4));
        for(unsigned c=0;c<4;c++) {
            psx_mod_write_word(metadata+(id*4+c)*4,psx_mod_read_word(TEKKEN3_FIGHTER_RECORDS+(TEKKEN3_T3_JIN*4+c)*4));
            psx_mod_write_byte(model_map+id*4+c,psx_mod_read_byte(TEKKEN3_MODEL_MAP+TEKKEN3_T3_JIN*4+c));
        }
    }
    for(unsigned k=0;k<ROSTER_MAX;k++) {
        if(!entry_used(k))continue;
        uint32_t d=guest_desc(k);
        unsigned id=entry_id(k);
        uint32_t spheres=psx_mod_read_word(0x80096f60+TEKKEN3_T3_JIN*4);
        if(tekken3_roster[k].push) {
            /* A guard longer than any stock one: Jin's eight radii, the elbows' (spheres 1 and 2)
             * its own. The game zeroes those two while a move of the fighter is active
             * (0x8003D6B0): the bodies stand further apart, the reach of the moves stays. */
            uint32_t own=body_profiles+BODY_SPHERES+k*16;
            copy_guest(own,spheres,16);
            for(unsigned s=1;s<3;s++) {
                psx_mod_write_byte(own+s*2,(unsigned char)tekken3_roster[k].push);
                psx_mod_write_byte(own+s*2+1,(unsigned char)(tekken3_roster[k].push>>8));
            }
            spheres=own;
        }
        psx_mod_write_word(body_profiles+id*4,spheres);
        copy_guest(d,0x80022274,12);
        /* Word 0 of the descriptor is a POINTER to a zero-terminated string,
         * not a fixed-size field: that is how YOSHIMITSU fits on the
         * screen. */
        psx_mod_write_word(d,d+12);
        psx_mod_write_byte(d+4,(unsigned char)id);psx_mod_write_byte(d+9,(unsigned char)id);
        /* Byte 10 is the arena, byte 11 the music: those of the fighter the
         * catalogue names, read from that fighter's own record, for the
         * readers that follow the extended table (0x8004F3B0 does not; see
         * __wrap_func_8004F3B0). */
        if(tekken3_roster[k].arena_owner<TEKKEN3_T3_FIGHTERS) {
            uint32_t owner=psx_mod_read_word(TEKKEN3_FIGHTER_RECORDS+tekken3_roster[k].arena_owner*16);
            psx_mod_write_byte(d+10,psx_mod_read_byte(owner+10));
            psx_mod_write_byte(d+11,psx_mod_read_byte(owner+11));
        }
        write_label(k);
        for(unsigned c=0;c<4;c++) {
            psx_mod_write_word(metadata+(id*4+c)*4,d);
            psx_mod_write_byte(model_map+id*4+c,GUEST_MODEL);
        }
        psx_mod_write_word(ui_color+k*4,guest_ui_word(&tekken3_roster[k]));
    }
    for(unsigned i=0;i<BODY_IDS;i++)body_stock[i]=psx_mod_read_word(body_profiles+i*4);
    for(unsigned i=0;i<STOCK_GRID_CELLS;i++)team_order[i]=psx_mod_read_byte(TEKKEN3_GRID_CELLS+i*6+4);
    write_grid_page();
    tekken3_roster_alt_faces_load();
    tekken3_roster_initialized=1;
    LOG_INFO("%u guests registered as character 23 to %u / model 52; P1 %s, P2 %s",
            tekken3_roster_count,GUEST_ID+tekken3_roster_count-1,tekken3_roster_guests[0].name,tekken3_roster_guests[1].name);
    for(unsigned j=0;j<tekken3_roster_dr_count;j++)
        LOG_AS(INFO, "DR characters", "%s is character %u / model 52 (%s-*)",tekken3_roster[GUEST_MAX+j].name,DR_ID+j,tekken3_roster[GUEST_MAX+j].data_prefix);
    if(tekken3_roster_dr_count>dr_shown())
        LOG_AS(INFO, "DR characters", "the DR page shows the first %u, %u left off the selector",dr_shown(),tekken3_roster_dr_count-dr_shown());
}

/* The selector's pages, at the cabinet selector (state 9) as at the grid
 * (state 10): the stock fighters, the TTT1 guests' Tag page and, when any
 * is installed, the DR characters' DARK RESURRECTION page
 * (a design choice, 2026-10-26). R2 goes to the next page, L2 back: with
 * two pages either switches, as before the DR page. The DR page shows the
 * first DR_PAGE_MAX of them: two rows of six at the cabinet selector. */
static const char *const page_names[PAGES]={"Tekken 3","Tag","Dark Resurrection"};
static int page_step(int from,int step){int n=dr_shown()?PAGES:DR_PAGE;return (from+step+n)%n;}
/* Cells of a guest page, and the roster entry of its cell i. */
static unsigned page_cells(int on){return on==DR_PAGE?dr_shown():on==TAG_PAGE?tekken3_roster_count:0;}
static unsigned page_entry(int on,unsigned i){return on==DR_PAGE?GUEST_MAX+i:i;}
/* Whether cell i of the DR page holds a character that can be chosen (not locked), and the
 * first such cell (0 when none). */
static int dr_open(unsigned i){return i<dr_shown() && !tekken3_roster[GUEST_MAX+i].locked;}
static unsigned dr_first_open(void){for(unsigned i=0;i<dr_shown();i++)if(dr_open(i))return i;return 0;}
static int page;                       /* the cabinet selector's page */
int tekken3_roster_grid_page;         /* the grid's */
/* The page on screen at the cabinet selector or the grid, else STOCK_PAGE. */
int tekken3_roster_page_on_screen(void) {
    unsigned state=tekken3_screen();
    return state==TEKKEN3_SCREEN_SELECTOR?page:state==TEKKEN3_SCREEN_VS_GRID?tekken3_roster_grid_page:STOCK_PAGE;
}
/* The VS / Team Battle / Tekken Ball grid (state 10): each cell's character
 * from team_table (x, y, ID * 4). The stock page has seven columns by three
 * rows; its Tag page puts the guests on rows of six (18 guests: six by
 * three), a design choice once Wang and Unknown came, and so does the DR
 * page. R2 / L2 switch pages, like the cabinet selector's. The game keeps
 * its seven-column cell numbering (y * 7 + x = guest k); the page is drawn
 * and navigated at (k % 6, k / 6). */
enum { VS_TAG_COLS=6 };
enum { GRID_GRADIENTS=0x80022b0cu };
/* Cells past the guests are drawn off screen: the grid draws its 22 cells
 * whatever the page, and an empty one shows a "?" tile. */
static void write_grid_page(void) {
    for(unsigned i=0;i<24;i++) {
        /* Cells past 21 are never drawn on the stock page either; cell 21
         * parks a confirmed player's cursor off screen (grid_switch). */
        unsigned cells=tekken3_roster_grid_page?page_cells(tekken3_roster_grid_page):STOCK_GRID_CELLS;
        int shown=i<cells;
        unsigned id=tekken3_roster_grid_page?(shown?entry_id(page_entry(tekken3_roster_grid_page,i))*4:0x58):(shown?team_order[i]:0x58);
        unsigned cols=tekken3_roster_grid_page?VS_TAG_COLS:GRID_COLS,col=i%cols,row=i/cols;
        /* Centred on the 36px pitch: seven columns from x=57, six 18 pixels
         * further right, as the runtime's 16:9 selector fingerprints expect
         * of those grids. */
        unsigned x0=tekken3_roster_grid_page?75:57;
        psx_mod_write_half(tekken3_roster_team_table+i*6,shown?x0+col*36:0x400);
        psx_mod_write_half(tekken3_roster_team_table+i*6+2,shown?67+row*63:0x400);
        psx_mod_write_half(tekken3_roster_team_table+i*6+4,id);
    }
    /* The narrow gradients on either side of the grid, 32 pixels wide,
     * hug the stock page's seven columns (x 25..57 and 309..341). Their
     * corners are game data (x, y pairs from 0x80022B0C and 0x80022B2C):
     * on the six-column page they come 18 pixels in with the cells, or a
     * strip of background showed between them and the grid (GH#59). */
    for(unsigned side=0;side<2;side++)
        for(unsigned corner=0;corner<4;corner++) {
            unsigned stock=(side?309:25)+(corner&1)*32;
            psx_mod_write_half(GRID_GRADIENTS+side*0x20+corner*4,tekken3_roster_grid_page?(side?stock-18:stock+18):stock);
        }
}
/* The fighter in a cell of the state-10 grid (index y * 7 + x, the
 * cursor's column and row), whatever the page: 22 for none. Without the
 * TTT1 characters, the stock table (0x80022768, the same layout). */
unsigned tekken3_ttt1_grid_character(unsigned cell) {
    if(cell>=22)return 22;
    if(!tekken3_ttt1_roster_enabled() || !tekken3_roster_team_table)return psx_mod_read_byte(TEKKEN3_GRID_CELLS+cell*6+4)/4;
    return psx_mod_read_half(tekken3_roster_team_table+cell*6+4)/4;
}
/* Row count and width of row y on the current grid page, as drawn. */
static unsigned grid_cols(void){return tekken3_roster_grid_page?VS_TAG_COLS:GRID_COLS;}
static unsigned grid_rows(void){return tekken3_roster_grid_page?(page_cells(tekken3_roster_grid_page)+VS_TAG_COLS-1)/VS_TAG_COLS:3;}
/* Switch grid pages. A player who has confirmed (block state 4: VS,
 * Tekken Ball) keeps the choice, but their frame would sit on whatever the
 * other page has in that cell: it goes to cell 21 (0,3), drawn off screen,
 * and comes back when its page returns. So does a player who has also set
 * VS's handicap (state 12). The player blocks are 172 bytes apart from
 * 0x800B8D70: +0 state, +8 x, +12 y. */
static int grid_confirmed_page[2]={-1,-1};
static unsigned grid_confirmed_x[2],grid_confirmed_y[2];
static void grid_availability(void);
static void grid_switch(int step) {
    int from=tekken3_roster_grid_page;
    tekken3_roster_grid_page=page_step(from,step);write_grid_page();grid_availability();tekken3_roster_places_show();
    for(unsigned p=0;p<2;p++) {
        uint32_t b=TEKKEN3_VS_GRID_BLOCKS+p*GRID_BLOCK_STRIDE;
        unsigned st=psx_mod_read_word(b);
        if(st!=GRID_CONFIRMED && st!=GRID_HANDICAP_SET)continue;
        if(grid_confirmed_page[p]<0) {
            grid_confirmed_page[p]=from;
            grid_confirmed_x[p]=psx_mod_read_word(b+8);grid_confirmed_y[p]=psx_mod_read_word(b+12);
        }
        if(grid_confirmed_page[p]==tekken3_roster_grid_page) {
            psx_mod_write_word(b+8,grid_confirmed_x[p]);psx_mod_write_word(b+12,grid_confirmed_y[p]);
            grid_confirmed_page[p]=-1;
        } else {psx_mod_write_word(b+8,0);psx_mod_write_word(b+12,3);}
    }
    /* A player still choosing lands on the DR page's first cell that is not locked. */
    for(unsigned p=0;tekken3_roster_grid_page==DR_PAGE && p<2;p++) {
        uint32_t b=TEKKEN3_VS_GRID_BLOCKS+p*GRID_BLOCK_STRIDE;
        if(psx_mod_read_word(b)!=GRID_CHOOSING)continue;
        unsigned j=dr_first_open();
        psx_mod_write_word(b+8,j%GRID_COLS);psx_mod_write_word(b+12,j/GRID_COLS);
    }
}
/* Each player block's availability mask (+36) has one bit per fighter,
 * bit (ID & 31), cleared when the fighter joins the team. Guests 32..38
 * share bits 0..6 with stock fighters 0..6, so choosing Paul used to lock
 * P.Jack out and the reverse. Each page shows only its own fighters: while
 * the grid is open, give the bits the meaning of the page on screen, from
 * the members chosen so far (+44 count, +56 choices, ID * 4 + costume). The
 * DR characters (41..) share bits 9..20 with Jin..True Ogre: on their page
 * those bits are theirs, always available like the guests. */
static int grid_page_of(unsigned id){return tekken3_dr_character(id)>=0?DR_PAGE:tekken3_guest_character(id)>=0?TAG_PAGE:STOCK_PAGE;}
static void grid_availability(void) {
    uint32_t unlocked=psx_mod_read_word(TEKKEN3_UNLOCKED_FIGHTERS);
    for(unsigned p=0;p<2;p++) {
        uint32_t b=TEKKEN3_VS_GRID_BLOCKS+p*GRID_BLOCK_STRIDE;
        unsigned st=psx_mod_read_word(b),n=psx_mod_read_word(b+44);
        if(st<2 || st>3 || n>8)continue;
        uint32_t mask=unlocked;
        for(unsigned i=0;i<n;i++) {
            unsigned id=psx_mod_read_word(b+56+i*4)>>2;
            if(grid_page_of(id)==tekken3_roster_grid_page)mask&=~(1u<<(id&31));
        }
        if(tekken3_roster_grid_page)
            for(unsigned i=0;i<page_cells(tekken3_roster_grid_page);i++) {
                unsigned id=entry_id(page_entry(tekken3_roster_grid_page,i));int chosen=!entry_playable(page_entry(tekken3_roster_grid_page,i));
                for(unsigned i=0;i<n;i++)if(psx_mod_read_word(b+56+i*4)>>2==id)chosen=1;
                if(chosen)mask&=~(1u<<(id&31));else mask|=1u<<(id&31);
            }
        if(psx_mod_read_word(b+36)!=mask)psx_mod_write_word(b+36,mask);
    }
}
/* While a team's size is being picked (block state 1) the cursor holds
 * x = 0x8080. The grid still draws that cell's frame, y * 7 + x entries into
 * the table: past the stock table it lands off screen, past team_table in
 * zeroed memory, so a frame was drawn at (0, 0), in the border above the
 * picture, where nothing ever clears it (it stayed through the fights).
 * Park that cursor on cell 21, off screen on both pages.
 * Opening the grid does the same for one frame: the game sets the blocks
 * up (state 3) and draws the grid in the same frame, but x and y still hold
 * whatever that memory held before (text, from the modes menu) until the
 * navigation stores the cursor's cell the next frame. That frame's lookup
 * lands anywhere, here on (0, 0) (VS, 2026-09-27). Put such a cursor on
 * cell 0 as the state 10 starts, where the navigation puts it anyway. A
 * confirmed player parked on cell 21 (y = 3) keeps it. */
static void grid_park_prompt_cursor(void) {
    for(unsigned p=0;p<2;p++) {
        uint32_t b=TEKKEN3_VS_GRID_BLOCKS+p*GRID_BLOCK_STRIDE;
        unsigned st=psx_mod_read_word(b);
        if(st==GRID_CONFIRMED || st==GRID_HANDICAP_SET)continue;
        if(psx_mod_read_word(b+8)<GRID_COLS && psx_mod_read_word(b+12)<3)continue;
        if(st==1)psx_mod_write_word(b+8,21);
        else {psx_mod_write_word(b+8,0);psx_mod_write_word(b+12,0);}
    }
}
static unsigned grid_width(unsigned y) {
    unsigned cells=tekken3_roster_grid_page?page_cells(tekken3_roster_grid_page):STOCK_GRID_CELLS,left=cells-y*grid_cols();
    return left>grid_cols()?grid_cols():left;
}
/* Availability bits. The game shifts by the ID modulo 32: guests 32..38
 * land on stock fighters 0..6, which are always available. */
static uint32_t guest_bits(void) {
    uint32_t bits=0;
    for(unsigned k=0;k<tekken3_roster_count && GUEST_ID+k<32;k++)bits|=1u<<(GUEST_ID+k);
    return bits;
}
static void patch_tables(void) {
    patch(0x8003ec64,0x3c038009,0x3c030000|(body_profiles>>16));
    patch(0x8003ec68,0x24636f60,0x34630000|(body_profiles&65535));
    static const uint32_t descriptors[]={0x8004efd8,0x8004f008,0x8004f29c,0x8004f374,0x8004f478,0x8004f580,0x8004f5e4,0x8004f648,0x8004f70c};
    for(unsigned i=0;i<sizeof descriptors/sizeof *descriptors;i++)
        indirect(descriptors[i],descriptors[i]==0x8004f648?0x24427d40:0x24637d40);
    indirect(0x8003618c,0x244258c4);indirect(0x800361c4,0x246358c4);
    indirect(0x800361f8,0x244658c4);indirect(0x8003623c,0x246358c4);
    bound(0x800361b0,0x5c,desc_bound());bound(0x80036214,0x5c,desc_bound());
    bound(0x80036228,0x5c,desc_bound());
    /* The ID clamp behind actor+0x16 lets 23 through; __wrap_func_8002D1DC
     * hands it 23 for every guest. */
    bound(0x8002d1e8,21,24);
    indirect(0x800363a0,0x26315a9c);
    for(uint32_t a=0x8004efb0;a<0x8004f750;a+=4) {
        uint32_t w=psx_mod_read_word(a),op=w>>26;
        unsigned imm=w&65535;
        if(op==10 || op==11) {
            if(imm==0x5d)patch(a,w,(w&0xffff0000)|desc_bound());
            else if(imm==0x16)patch(a,w,(w&0xffff0000)|select_bound());
        }
    }
    /* OPTION MODE (state 5) is the one screen that counts the set bits of this
     * word: RECORDS sizes its CHARACTER USAGE list with a population count
     * and sorts that many {ID, games} pairs from a stack array of 22, copying
     * as many IDs back; with the guests' bits (23..31) the count passed 22
     * and the overrun ended the game at PC 0 (B01). The screen never offers a
     * guest, so the bits are taken off there and put back outside it. */
    {
        uint32_t word=psx_mod_read_word(TEKKEN3_UNLOCKED_FIGHTERS),bits=guest_bits();
        word=tekken3_screen()==TEKKEN3_SCREEN_OPTIONS?word&~bits:word|bits;
        if(word!=psx_mod_read_word(TEKKEN3_UNLOCKED_FIGHTERS))psx_mod_write_word(TEKKEN3_UNLOCKED_FIGHTERS,word);
    }
    /* Every reference to the grid table is redirected to team_table, whose
     * characters follow the page. The grid itself stays the stock one:
     * seven columns, index y * 7 + x. */
    static const uint32_t positions[]={0x80052e24,0x800531b4,0x800532d0,0x800533a4,0x800534d0,0x800535d0,0x80053704,0x8005427c,0x80054414,0x8005449c,0x80054858,0x80054d10,0x80054e6c};
    for(unsigned i=0;i<sizeof positions/sizeof *positions;i++) {
        uint32_t w=psx_mod_read_word(positions[i]);
        if(w>>26==9 && (w&65535)==0x2768)indirect(positions[i],w);
    }
    /* Existing generated entry supplies a small host navigation helper.
     * RA distinguishes this call from real descriptor lookups. */
    patch(0x80053c08,0x3c02800b,0x0c014a4e);patch(0x80053c0c,0x2442df00,0);
    patch(0x8005387c,0x3c02800b,0x0c014a4e);patch(0x80053880,0x2442df00,0);
    patch(0x80052de4,0x27bdffe0,0x08014a50);patch(0x80052de8,0xafb10014,0);
    for(uint32_t a=0x80052de4;a<0x80054ee0;a+=4) {
        uint32_t w=psx_mod_read_word(a),op=w>>26;
        if((op==10 || op==11) && (w&65535)==0x58)patch(a,w,(w&0xffff0000)|team_bound()*4);
    }
    /* The team grid's label under the cursor (sel_grid_labels_draw) codes a
     * cell this side already took as 0x59 (SELECTED) and a locked one as 0x58
     * (NO ENTRY), then names the cell when the code is under the bound above.
     * With the bound raised to the roster, both codes passed for character 22:
     * an empty name over its bar, or OGRE (B224, GH#283). Those codes move
     * just past the bound: the bound itself (NO ENTRY, and the test that picks
     * it) and the bound + 1 (SELECTED). */
    {
        unsigned b=psx_mod_read_word(0x800548b4)&65535;
        if(b!=0x58 && b<0x7fff) {
            patch(0x80054898,0x24050058,0x24050000|b);         /* addiu a1, zero, NO ENTRY */
            patch(0x80054894,0x24050059,0x24050000|(b+1));     /* addiu a1, zero, SELECTED */
            patch(0x800548c0,0x24020058,0x24020000|b);         /* addiu v0, zero, NO ENTRY */
        }
    }
}
/* The portraits' selector (the cabinet's grid), before the choice is taken:
 * the pages live there alone. */
static int selector_open(void){return tekken3_context()->selector==TEKKEN3_SELECTOR_PORTRAITS;}
/* The cabinet selector's state per player (player 2's block follows player
 * 1's by 0x7C): the cursor's cell, and the character under it (22 while the
 * player has not joined). The byte at 0x80098106 + player is no use here: it
 * reads 21 for every character without an icon of its own. */
static unsigned cursor_cell(int player){return psx_mod_read_word(TEKKEN3_SELECTOR_BLOCKS+4+(unsigned)player*TEKKEN3_SELECTOR_BLOCK_SIZE);}
static unsigned cursor_character(int player){return psx_mod_read_word(TEKKEN3_SELECTOR_BLOCKS+0x1c+(unsigned)player*TEKKEN3_SELECTOR_BLOCK_SIZE);}

/* The pages share the selector: the stock grid (STOCK_PAGE), saved as the
 * game built it, the Tag page, the guests, and the DR page. The grid is one
 * for both players, so the page is too. */
enum { GRID=0x801296c8u, GRID_COUNT=0x80118648u, CELL_IDS=0x800b9018u };
enum { GRID_BYTES=22*12 };
static int stock_saved;
/* The page the selector last closed on: it reopens there after a fight. The
 * game keeps each cursor's cell index, so the cursor comes back to the same
 * guest. */
static int closed_page,reopened;
static unsigned char stock_grid[GRID_BYTES],stock_ids[22];
/* The overlay's availability word, one bit per fighter, bit (ID & 31), as
 * the game set it: the DR characters' bits are those of Jin..True Ogre
 * (locked on a new memory card), set on their page and given back on the
 * others. */
enum { CABINET_AVAILABLE=0x80118644 };
static uint32_t stock_available;
/* 21 with every fighter unlocked, fewer on a locked roster (10 on a new
 * memory card): the game's own count, given back with its page. */
static unsigned stock_count;
/* The strip under the portraits is laid out for one row of cells or two:
 * building the grid, the overlay sets TWO_ROWS (1 when the second row has
 * a fighter) and copies the matching 48-byte layout of its table LAYOUTS
 * to LAYOUT (cells' y, drawing area, frame height). A locked roster has one
 * row, set 33 px lower: the Tag page's second row fell off the screen, under
 * a one-row strip (B58). Each page takes its own layout. */
enum { TWO_ROWS=0x8011862cu, LAYOUT=0x80118744u, LAYOUTS=0x801102dcu };
enum { LAYOUT_BYTES=48 };
static unsigned stock_two_rows;
static void lay_out(unsigned two_rows) {
    if(psx_mod_read_word(TWO_ROWS)==two_rows)return;
    psx_mod_write_word(TWO_ROWS,two_rows);
    for(unsigned i=0;i<LAYOUT_BYTES;i++)psx_mod_write_byte(LAYOUT+i,psx_mod_read_byte(LAYOUTS+two_rows*LAYOUT_BYTES+i));
}
static uint32_t dr_bits(void) {
    uint32_t bits=0;
    for(unsigned j=0;j<dr_shown();j++)bits|=1u<<((DR_ID+j)&31);
    return bits;
}
static void cabinet_available(uint32_t set) {
    uint32_t w=psx_mod_read_word(CABINET_AVAILABLE),d=dr_bits();
    w=(w&~d)|(stock_available&d)|set;
    if(w!=psx_mod_read_word(CABINET_AVAILABLE))psx_mod_write_word(CABINET_AVAILABLE,w);
}
static void write_tag_page(void) {
    for(unsigned k=0;k<tekken3_roster_count;k++) {
        uint32_t n=GRID+k*12;
        unsigned col,row;tag_place(k,&col,&row);
        /* A row may be short; left/right wrap inside it. */
        unsigned width=tag_width(row);
        int above=row?tag_guest_at(col,row-1):-1,below=tag_guest_at(col,row+1);
        psx_mod_write_byte(n,(unsigned char)k);
        psx_mod_write_byte(n+1,above>=0?(unsigned char)above:GRID_NONE);
        psx_mod_write_byte(n+2,below>=0?(unsigned char)below:GRID_NONE);
        psx_mod_write_byte(n+3,(unsigned char)tag_guest_at((col+width-1)%width,row));
        psx_mod_write_byte(n+4,(unsigned char)tag_guest_at((col+1)%width,row));
        psx_mod_write_byte(n+5,1);
        psx_mod_write_half(n+6,GUEST_ID+k);
        psx_mod_write_half(n+8,tag_x0()+GRID_PITCH_X*col);
        psx_mod_write_half(n+10,row*GRID_PITCH_Y);
        psx_mod_write_byte(CELL_IDS+k,(unsigned char)(GUEST_ID+k));
    }
    /* The selector draws its 22 entries whatever the count: the rest are
     * made like the stock grid's locked Gon cell (unavailable, at 0,0). */
    for(unsigned k=tekken3_roster_count;k<22;k++) {
        uint32_t n=GRID+k*12;
        psx_mod_write_byte(n,(unsigned char)k);
        for(unsigned i=1;i<5;i++)psx_mod_write_byte(n+i,GRID_NONE);
        psx_mod_write_byte(n+5,0);
        psx_mod_write_half(n+8,0);psx_mod_write_half(n+10,0);
    }
    psx_mod_write_word(GRID_COUNT,tekken3_roster_count);
    cabinet_available(guest_bits());
    lay_out(tag_guest_at(0,1)>=0);
}
/* The DR page: rows of six, each centred on the stock ten slots as the Tag
 * page's columns are (tag_x0: an even count on the stock slots, an odd one
 * half a slot off, both known to the 16:9 view). Up and down go to the cell
 * of the other row nearest in x. */
static unsigned dr_width(unsigned row) {
    unsigned n=dr_shown(),first=row*DR_PAGE_COLS;
    return n<=first?0:n-first<DR_PAGE_COLS?n-first:DR_PAGE_COLS;
}
static unsigned dr_x(unsigned j) {
    unsigned row=j/DR_PAGE_COLS;
    return 11+(10-dr_width(row))*GRID_PITCH_X/2+GRID_PITCH_X*(j%DR_PAGE_COLS);
}
/* The cell of a row nearest in x that is not locked, GRID_NONE when none. */
static unsigned dr_nearest(unsigned row,unsigned x) {
    unsigned best=GRID_NONE,distance=~0u;
    for(unsigned c=0;c<dr_width(row);c++) {
        unsigned j=row*DR_PAGE_COLS+c,d=dr_x(j)>x?dr_x(j)-x:x-dr_x(j);
        if(dr_open(j) && d<distance){distance=d;best=j;}
    }
    return best;
}
/* The next open cell in the row of cell j, step 1 or -1, wrapping round the row; j itself when there is no other.
 * A locked cell is shown (darkened) but no link leads to it: the cursor never lands there. */
static unsigned dr_along(unsigned j,int step) {
    unsigned row=j/DR_PAGE_COLS,first=row*DR_PAGE_COLS,width=dr_width(row),col=j%DR_PAGE_COLS;
    for(unsigned i=1;i<width;i++) {
        unsigned c=first+(unsigned)(((int)col+step*(int)i+2*(int)width)%(int)width);
        if(dr_open(c))return c;
    }
    return j;
}
static void write_dr_page(void) {
    unsigned n=dr_shown();
    for(unsigned j=0;j<n;j++) {
        uint32_t c=GRID+j*12;
        unsigned row=j/DR_PAGE_COLS;
        psx_mod_write_byte(c,(unsigned char)j);
        psx_mod_write_byte(c+1,(unsigned char)(row?dr_nearest(row-1,dr_x(j)):GRID_NONE));
        psx_mod_write_byte(c+2,(unsigned char)dr_nearest(row+1,dr_x(j)));
        psx_mod_write_byte(c+3,(unsigned char)dr_along(j,-1));
        psx_mod_write_byte(c+4,(unsigned char)dr_along(j,1));
        psx_mod_write_byte(c+5,1);
        psx_mod_write_half(c+6,DR_ID+j);
        psx_mod_write_half(c+8,dr_x(j));
        psx_mod_write_half(c+10,row*GRID_PITCH_Y);
        psx_mod_write_byte(CELL_IDS+j,(unsigned char)(DR_ID+j));
    }
    for(unsigned j=n;j<22;j++) {
        uint32_t c=GRID+j*12;
        psx_mod_write_byte(c,(unsigned char)j);
        for(unsigned i=1;i<5;i++)psx_mod_write_byte(c+i,GRID_NONE);
        psx_mod_write_byte(c+5,0);
        psx_mod_write_half(c+8,0);psx_mod_write_half(c+10,0);
    }
    psx_mod_write_word(GRID_COUNT,n);
    cabinet_available(dr_bits());
    /* Two rows' strip even for one row of characters: the one-row layout
     * draws its cells 32 x 68, from the stock icons' taller set, and the
     * DR characters' tiles came out black there. */
    lay_out(1);
}
static void write_stock_page(void) {
    copy_host(GRID,stock_grid,GRID_BYTES);copy_host(CELL_IDS,stock_ids,sizeof stock_ids);
    psx_mod_write_word(GRID_COUNT,stock_count);
    cabinet_available(0);
    lay_out(stock_two_rows);
}
static void write_page(void) {
    if(page==TAG_PAGE)write_tag_page();else if(page==DR_PAGE)write_dr_page();else write_stock_page();
}

enum { SHOWN_CHARACTER=TEKKEN3_SELECTOR_BLOCKS+0x14, GRID_REDRAW=0x80118634u };
static int confirmed_page[2]={-1,-1};
static unsigned confirmed_cell[2];
/* Practice: once player 1 has chosen, player 1's pad picks the CPU in player
 * 2's block, whose state is then 3, not 1 (measured). */
static int confirmed(int p) {
    unsigned state=psx_mod_read_word(TEKKEN3_SELECTOR_BLOCKS+(unsigned)p*TEKKEN3_SELECTOR_BLOCK_SIZE);
    return state!=CHOOSING && state!=CHOOSING_CPU;
}
static void hide_hidden_cell(void) {
    uint32_t n=GRID+HIDDEN_CELL*12;
    psx_mod_write_byte(n+5,0);psx_mod_write_half(n+8,OFF_SCREEN);psx_mod_write_half(n+10,OFF_SCREEN);
}
static void show_page(int target) {
    int from=page;
    page=target;
    write_page();
    tekken3_roster_places_show();
    hide_hidden_cell();
    for(int p=0;p<2;p++) {
        if(cursor_character(p)>=select_bound() || cursor_character(p)==ABSENT || !confirmed(p))continue;
        uint32_t cell=TEKKEN3_SELECTOR_BLOCKS+4+(unsigned)p*TEKKEN3_SELECTOR_BLOCK_SIZE;
        if(confirmed_page[p]<0){confirmed_page[p]=from;confirmed_cell[p]=psx_mod_read_word(cell);}
        if(confirmed_page[p]==page){psx_mod_write_word(cell,confirmed_cell[p]);confirmed_page[p]=-1;}
        else psx_mod_write_word(cell,HIDDEN_CELL);
    }
    for(int p=0;p<2;p++) {
        if(confirmed(p))continue;
        /* Joined players only: 22 is "not joined", and right after the
         * overlay loads the block still holds unrelated values. */
        if(cursor_character(p)>=select_bound() || cursor_character(p)==ABSENT)continue;
        /* A new page starts on its first cell (Xiaoyu, Kazuya): the cells
         * of the two pages do not line up. The DR page's first that is not
         * locked. */
        psx_mod_write_word(TEKKEN3_SELECTOR_BLOCKS+4+(unsigned)p*TEKKEN3_SELECTOR_BLOCK_SIZE,page==DR_PAGE?dr_first_open():0);
        /* The selector reloads the big portrait, the name and the tile when
         * the character under the cursor (+0x1C) differs from the one it
         * shows (+0x14), which it then copies. Make them differ, with no
         * cursor move and so no cursor sound. */
        psx_mod_write_word(SHOWN_CHARACTER+(unsigned)p*TEKKEN3_SELECTOR_BLOCK_SIZE,NO_CHARACTER);
    }
    /* The grid's row is drawn under a drawing area that stops at y 305:
     * the screen keeps the cells it last drew there unclipped, which the
     * overlay does for two frames after a cursor move (this counter). In
     * 4:3 the old page stayed until the next move (GH#97); 16:9 redraws
     * the cells every frame and hid it. */
    psx_mod_write_word(GRID_REDRAW,2);
    LOG_INFO("%s page",page_names[page]);
}
uint16_t tekken3_guest_selector_input(int player,uint16_t buttons) {
    static uint16_t previous[2]={0xffff,0xffff};
    TEKKEN3_KEEP_HERE("roster.confirm.previous",previous);
    if(player<0 || player>1 || !tekken3_ttt1_roster_enabled())return buttons;
    uint16_t edges=previous[player]&(uint16_t)~buttons;previous[player]=buttons;
    if(tekken3_screen()==TEKKEN3_SCREEN_FIGHT && tekken3_guest_switches_on_button((unsigned)player)) {
        if((edges&PAD_L1) && tekken3_phase()>=TEKKEN3_FIGHT_PHASE_READY && !replay_playing() && !round_decided())
            tekken3_roster_switch_request[player]=SWITCH_WINDOW;
        return buttons|PAD_L1;
    }
    if(tekken3_screen()==TEKKEN3_SCREEN_VS_GRID) {
        if(edges&(PAD_R2|PAD_L2)) {
            grid_switch(edges&PAD_R2?1:-1);
            LOG_INFO("%s grid page",page_names[tekken3_roster_grid_page]);
        }
        return buttons|PAD_L2|PAD_R2;
    }
    if(!selector_open())return buttons;
    if((edges&(PAD_R2|PAD_L2)) && stock_saved)show_page(page_step(page,edges&PAD_R2?1:-1));
    return buttons|PAD_L2|PAD_R2;
}
/* The page on screen, for the CHARACTER SELECT card
 * (tekken3_native_moves.c): 0 the Tekken 3 page, 1 the Tag page, 2 the DR
 * page, -1 where R2 / L2 switch nothing. */
int tekken3_ttt1_selector_page(void) {
    if(!tekken3_ttt1_roster_enabled())return -1;
    if(tekken3_screen()==TEKKEN3_SCREEN_VS_GRID)return tekken3_roster_grid_page;
    return selector_open() && stock_saved?page:-1;
}
/* The third costume at the cabinet selector: the overlay's handler
 * (0x8010DAB8) tests bit(ID & 31) of 0x80097EF4, the stock unlock mask, and
 * while that bit is set takes Start or triangle (0x810, at 0x8010DAF4) for
 * costume 3, else punch or kick; Start alone is then refused. A guest does
 * as a native: triangle and Start give its third TTT1 costume, or, without
 * one, triangle the first and Start nothing (GH#92). The bit cannot say so:
 * IDs of 32 and above share a stock fighter's (Devil, 33, Law's), and the
 * Unlock All Characters mod raises Xiaoyu's and Eddy's, Wang's (39) and
 * Unknown's (40), every frame: they took a third costume that is their
 * first again (GH#90). The handler reads a byte per ID instead, the stock
 * bit for the natives, the guest's own third costume for the guests. */
enum { THIRD_COSTUME_IDS=64 };
static void patch_third_costume_lookup(void) {
    static const uint32_t stock[8]={0x3c028009,0x24030001,0xafbf001c,0xafb20018,
                                    0x8e04001c,0x8c427ef4,0x00831804,0x00431024};
    uint32_t flags=psx_mod_read_word(TEKKEN3_THIRD_COSTUMES);
    for(unsigned id=0;id<THIRD_COSTUME_IDS;id++) {
        int k=tekken3_guest_character(id);
        psx_mod_write_byte(third_costume_table+id,k>=0?tekken3_roster[k].third_costume:flags>>(id&31)&1);
    }
    for(unsigned i=0;i<8;i++)if(psx_mod_read_word(0x8010dacc+i*4)!=stock[i])return;
    /* lw a0,0x1c(s0) ; lui v0,hi ; sw ra ; addu v0,v0,a0 ; lbu v0,lo(v0) ;
     * sw s2 ; li v1,1 ; sllv v1,v1,a0: the same registers out, no load
     * used by the next instruction. */
    uint32_t hi=(third_costume_table+0x8000)>>16,lo=third_costume_table&0xffff;
    const uint32_t lookup[8]={0x8e04001c,0x3c020000|hi,0xafbf001c,0x00441021,
                              0x90420000|lo,0xafb20018,0x24030001,0x00831804};
    for(unsigned i=0;i<8;i++)psx_mod_write_code_word(0x8010dacc+i*4,lookup[i]);
}
/* Devil Jin easter egg (tekken3_ttt1_mod.c): while a player has asked for
 * it, Jin's punch-costume descriptor (entry 9 * 4 of the table the game reads
 * through metadata) becomes a copy named DEVIL JIN, with the width of its
 * name bitmap (Jin-T3-devil-name.4bpp, tools/ttt1_devil_jin.py), and the
 * bitmap replaces Jin's name above that player's life bar. */
enum { JIN_PUNCH_ENTRY=TEKKEN3_T3_JIN*4 };
static uint16_t devil_name[NAME_MAX_HALFWORDS*16];
static unsigned devil_name_halfwords;
static uint32_t devil_desc,jin_desc_stock;
static void devil_jin_load(void) {
    static int read;
    if(read)return;read=1;
    const char *root=tekken3_ttt1_asset_root();char path[4096];
    if(!root || snprintf(path,sizeof path,"%s/Jin-T3-devil-name.4bpp",root)>=(int)sizeof path)return;
    FILE *f=fopen(path,"rb");if(!f)return;
    long size=(fseek(f,0,SEEK_END)==0)?ftell(f):-1;rewind(f);
    if(size>0 && size%32==0 && size/32<=NAME_MAX_HALFWORDS &&
       fread(devil_name,1,(size_t)size,f)==(size_t)size)devil_name_halfwords=(unsigned)(size/32);
    fclose(f);
    if(!devil_name_halfwords)return;
    jin_desc_stock=psx_mod_read_word(metadata+JIN_PUNCH_ENTRY*4);
    devil_desc=guest_desc(DEVIL_DESC);
    for(unsigned i=0;i<12;i++)psx_mod_write_byte(devil_desc+i,psx_mod_read_byte(jin_desc_stock+i));
    copy_host(devil_desc+12,(const unsigned char*)"DEVIL JIN",10);
    /* +0 points at the name string the stage loading screen spells in its
     * chrome letters: Jin's copy still pointed at "JIN". */
    psx_mod_write_word(devil_desc,devil_desc+12);
    psx_mod_write_byte(devil_desc+5,(unsigned char)(devil_name_halfwords*4));
}
static void devil_jin_name(unsigned state) {
    devil_jin_load();
    if(!devil_name_halfwords)return;
    int wanted=tekken3_devil_jin_requested(0) || tekken3_devil_jin_requested(1);
    uint32_t entry=metadata+JIN_PUNCH_ENTRY*4,target=wanted?devil_desc:jin_desc_stock;
    if(psx_mod_read_word(entry)!=target)psx_mod_write_word(entry,target);
    if(state==TEKKEN3_SCREEN_FIGHT)for(unsigned p=0;p<2;p++)
        if(tekken3_player_read(p,TEKKEN3_READ_ACTOR)->devil_jin)       /* the fight's actor, from its first phase */
            gr_vram_transfer_in(464,p*256,devil_name_halfwords,16,devil_name);
}
/* At the selector the name switches as soon as the request is made, as
 * Eddy's does to TIGER on Start. The overlay draws each player's name from
 * that player's block: atlas index at 0x80118674 and width in pixels at
 * 0x80118678 (+0x7C for player 2); Start on Eddy turns P1's 8 (EDDY, 33)
 * into 21 (TIGER, 37) and leaves P2 alone. The requesting player gets index
 * DEVIL_NAME_ID + p, pointed at his row of the atlas (free, since he is on
 * Jin), so a second Jin keeps his own name. Past every character ID: 40
 * and 41 used to be, Unknown's and the first DR character's. */
enum { SELECTOR_NAME_ID=TEKKEN3_SELECTOR_BLOCKS+0x28 };
enum { DEVIL_NAME_ID=64 };
static void devil_jin_selector_name(void) {
    if(!devil_name_halfwords)return;
    for(unsigned p=0;p<2;p++) {
        if(!tekken3_devil_jin_requested(p) || psx_mod_read_word(TEKKEN3_SELECTOR_BLOCKS+0x1c+p*TEKKEN3_SELECTOR_BLOCK_SIZE)!=JIN_PUNCH_ENTRY/4)continue;
        unsigned row=NAME_ROW+p,id=DEVIL_NAME_ID+p;
        gr_vram_transfer_in(NAME_X,row*16,devil_name_halfwords,16,devil_name);
        psx_mod_write_word(name_table+id*4,0x80|(row<<12));
        psx_mod_write_word(SELECTOR_NAME_ID+p*TEKKEN3_SELECTOR_BLOCK_SIZE,id);
        psx_mod_write_word(SELECTOR_NAME_ID+4+p*TEKKEN3_SELECTOR_BLOCK_SIZE,devil_name_halfwords*4);
    }
}
/* The selector loads the big portrait when the character under the cursor
 * differs from the one shown (+0x14): once a player confirms Panda or
 * Tiger, or cancels them, mark it as none so the portrait loads again,
 * through the decoder (__wrap_func_80031BFC). */
static int alt_face_shown[2];
static void alt_face_selector(void) {
    for(unsigned p=0;p<2;p++) {
        uint32_t block=TEKKEN3_SELECTOR_BLOCKS+p*TEKKEN3_SELECTOR_BLOCK_SIZE;
        int want=confirmed((int)p) && alt_face(cursor_character((int)p),psx_mod_read_word(block+0x20));
        if(want==alt_face_shown[p])continue;
        alt_face_shown[p]=want;
        psx_mod_write_word(SHOWN_CHARACTER+p*TEKKEN3_SELECTOR_BLOCK_SIZE,NO_CHARACTER);
    }
}
void tekken3_ttt1_roster_tick(void) {
    if(enabled<0)enabled=roster_setting();
    if(!enabled)return;
    if(!tekken3_roster_initialized)initialize();if(!tekken3_roster_initialized)return;
    patch_tables();
    body_radii_tick();
    unsigned state=tekken3_screen();
    tekken3_roster_arena_tick(state);
    if(state!=TEKKEN3_SCREEN_FIGHT && state!=TEKKEN3_SCREEN_LOADING && state!=1)tekken3_roster_demo_taken=0;
    tekken3_roster_cpu_switch_tick();
    tekken3_roster_opponents_tick(state);
    if(state!=TEKKEN3_SCREEN_FIGHT)tekken3_roster_lift_player=-1;
    tekken3_roster_team_tick(state);
    tekken3_roster_portraits_tick(state);
    devil_jin_name(state);
    int cabinet=state==TEKKEN3_SCREEN_SELECTOR && psx_mod_read_word(TEKKEN3_SELECTOR_OVERLAY)==TEKKEN3_SELECTOR_OVERLAY_CODE;
    tekken3_ranking_tick();
    static int was_cabinet;
    TEKKEN3_KEEP_HERE("roster.tick.was_cabinet",was_cabinet);
    /* A fight since the modes menu (Practice's PLAYER SELECT goes 8, 1, 9;
     * a new mode 4, 9): the selector did not reload its palettes. */
    static unsigned cabinet_frames;
    TEKKEN3_KEEP_HERE("roster.tick.cabinet_frames",cabinet_frames);
    static int fought,from_fight;
    TEKKEN3_KEEP_HERE("roster.tick.fought",fought);
    TEKKEN3_KEEP_HERE("roster.tick.from_fight",from_fight);
    if(state==TEKKEN3_SCREEN_FIGHT)fought=1;
    if(state==TEKKEN3_SCREEN_MENU)fought=0;
    if(!was_cabinet && cabinet){from_fight=fought;cabinet_frames=0;}
    if(cabinet && ++cabinet_frames==10) {
        if(from_fight && tekken3_roster_icon_palettes_saved)tekken3_roster_icon_palettes_move(0);
        else if(!from_fight)tekken3_roster_icon_palettes_move(1);
    }
    if(was_cabinet && !cabinet)closed_page=page;
    was_cabinet=cabinet;
    if(!cabinet){page=STOCK_PAGE;stock_saved=reopened=0;confirmed_page[0]=confirmed_page[1]=-1;alt_face_shown[0]=alt_face_shown[1]=0;}
    /* Reopening on the Tag page is for coming back to the selector from a
     * fight (Practice's player select, a continue), not for a new mode. */
    if(state==TEKKEN3_SCREEN_MENU)closed_page=STOCK_PAGE;
    /* Confirming passes through one frame of state 8, then the loading (11),
     * and all that while the 16:9 view keeps showing the selector's
     * composition: its tiles must still be there. */
    static unsigned away;
    TEKKEN3_KEEP_HERE("roster.tick.away",away);
    away=(cabinet || state==TEKKEN3_SCREEN_VS_GRID || state==TEKKEN3_SCREEN_LOADING || team_screen(state) ||
          (state==TEKKEN3_SCREEN_RESULTS && tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE) || time_attack_end(state) ||
          (survival_end(state) && tekken3_roster_tiles_active))?0:away+1;
    tekken3_roster_survival_tick(state);
    if(away>=3)tekken3_roster_tiles_release();
    if(state==TEKKEN3_SCREEN_VS_GRID){grid_availability();grid_park_prompt_cursor();tekken3_roster_grey_rows_release();}
    if(state!=TEKKEN3_SCREEN_VS_GRID){
        if(tekken3_roster_grid_page){tekken3_roster_grid_page=0;write_grid_page();}
        grid_confirmed_page[0]=grid_confirmed_page[1]=-1;
    }
    for(unsigned p=0;p<2;p++)if(state!=TEKKEN3_SCREEN_LOADING) {
        ttt1_ui_palette_release(&tekken3_roster_loading_palette[p],LOADING_PALETTE_Y+p);
        tekken3_roster_loading_card_drawn[p]=0;
        psx_mod_gpu_sprite_hd_clear(HD_SLOTS+p);
    }
    if(cabinet) {
        /* The overlay's "ID < 22" tests and its availability mask. Not the
         * two at 0x8010D9B4 and 0x8010DA30: as the selector opens, they let
         * a player's last fighter look for its cell, and 22 (none yet) is
         * the ID of every hidden cell of a locked roster: the cursor started
         * on the first one, empty (B58, GH#7). Stock, 22 takes the default
         * cell; a guest found no cell in the stock page either. */
        immediate(0x8010d5f0,0x1f,(0x1fffffu|guest_bits())>>16);
        immediate(0x8010db38,23,select_bound());
        immediate(0x8010dc0c,22,select_bound());immediate(0x8010f7b0,22,select_bound());
        /* Phase 1: the overlay has built its grid, as many cells as the
         * roster has unlocked fighters. */
        if(!stock_saved && tekken3_phase()==1) {
            for(unsigned i=0;i<GRID_BYTES;i++)stock_grid[i]=psx_mod_read_byte(GRID+i);
            for(unsigned i=0;i<sizeof stock_ids;i++)stock_ids[i]=psx_mod_read_byte(CELL_IDS+i);
            stock_count=psx_mod_read_word(GRID_COUNT);
            stock_two_rows=psx_mod_read_word(TWO_ROWS);
            stock_available=psx_mod_read_word(CABINET_AVAILABLE);
            stock_saved=1;
        }
        /* Reopen the Tag page once the selector has settled: choosing
         * phase, player 1's cursor on a real character, for 15 frames. */
        static unsigned settled;
        TEKKEN3_KEEP_HERE("roster.tick.settled",settled);
        if(!stock_saved || reopened || tekken3_phase()!=1 ||
           cursor_character(0)>=select_bound() || cursor_character(0)==ABSENT)settled=0;
        else if(++settled>=15) {
            reopened=1;
            if(closed_page!=page && (closed_page!=DR_PAGE || dr_shown()))show_page(closed_page);
        }
        if(page!=STOCK_PAGE && tekken3_phase()<=1){write_page();hide_hidden_cell();}
        for(unsigned p=0;p<2;p++)tekken3_roster_follow(p,cursor_character((int)p));
        patch_name_lookup();
        write_names();
        devil_jin_selector_name();
        alt_face_selector();
    }
    if(cabinet)patch_third_costume_lookup();
    if(cabinet || state==TEKKEN3_SCREEN_VS_GRID)tekken3_roster_tiles_upload();
    /* A Team Battle's FIGHT screens (state 11 for a few frames, then state 8
     * before phase 6) line up the teams again, but the tiles went back at
     * the fight: they go up again when the screen first asks for a guest's
     * icon (__wrap_func_8004B928). Not as the screen starts: the fight's
     * last picture is still on screen then, drawn with player 1's texture
     * band and the arena palettes of rows 480.. that the tiles take. The
     * screen loads the next fighters into that band meanwhile: the tiles go
     * back on top each frame, and tiles_release returns the game's content. */
    else if(state==TEKKEN3_SCREEN_RESULTS && tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE && !tekken3_roster_tiles_active)tekken3_roster_tiles_upload();
    else if(team_screen(state) && tekken3_roster_tiles_active)tekken3_roster_tiles_upload();
    /* Elsewhere (Team Battle's RESULTS, Time Attack's and Survival's end)
     * the tiles stay up with no upload: the frames still count, or no place
     * would ever be old enough for place_for to give it to a DR character
     * (the Tag page's guests hold them all), and it showed "?". */
    else if(tekken3_roster_tiles_active)tekken3_roster_tiles_frame++;
    tekken3_roster_time_attack_beaten(state);
    tekken3_roster_survival_guests_beaten(state);
    tekken3_roster_force_bosses_beaten(state);
    if(state==TEKKEN3_SCREEN_RESULTS && tekken3_roster_tiles_active)tekken3_roster_results_history_patch();
    if(state==TEKKEN3_SCREEN_FIGHT)tekken3_roster_effect_headers();
    tekken3_roster_embu_effect_headers(state);
    if(state==TEKKEN3_SCREEN_LOADING)tekken3_roster_hd_portraits_tick();
    if(state==TEKKEN3_SCREEN_LOADING) {
        /* Arcade loading thumbnails have half-height pixels. The PS1's framed
         * team cards use 58 rows, so preserve their aspect ratio. One card
         * per player who chose a guest: player 1's at ICON_X, player 2's
         * beside it. */
        for(unsigned p=0;p<2;p++) {
            unsigned id=psx_mod_read_half(TEKKEN3_FIGHTER_IDS+p*2);
            if(tekken3_guest_character(id)<0) {
                tekken3_roster_follow(p,id);
                const Tekken3Guest *alt=card_face(p);
                if(!alt)continue;
                if(tekken3_roster_loading_card_drawn[p])tekken3_roster_loading_card_palette(p);
                gr_vram_transfer_in(ICON_X+p*16,ICON_Y,16,58,alt->loading_pixels);
                tekken3_roster_hd_card_put(p,alt,card_uv(p));
                continue;
            }
            tekken3_roster_follow(p,id);
            tekken3_roster_follow_costume(p,psx_mod_read_half(TEKKEN3_FIGHTER_COSTUMES+p*2));
            tekken3_roster_reset_button_donor(p);
            const Tekken3Guest *g=&tekken3_roster_guests[p];
            if(tekken3_roster_loading_card_drawn[p])tekken3_roster_loading_card_palette(p);
            gr_vram_transfer_in(ICON_X+p*16,ICON_Y,16,58,g->loading_pixels);
            tekken3_roster_hd_card_put(p,g,card_uv(p));
        }
    }
    /* Selection identity: the actor carries its guest's own ID. */
    if(state==TEKKEN3_SCREEN_FIGHT) {
        static int selected=-1;int wanted=0;
        TEKKEN3_KEEP_HERE("roster.tick.selected",selected);
        for(unsigned p=0;p<2;p++) {
            unsigned id=tekken3_actor_half(p,TEKKEN3_ACTOR_ID);
            if(id==tekken3_roster_native_id[p]){wanted=1;continue;}
            if(tekken3_guest_character(id)<0)continue;
            /* The loading screen already chose from 0x800ADD5C. In a team
             * battle the actor still carries the previous member for the
             * first frames of the next round: follow it only once the
             * round runs. */
            if(tekken3_phase()>=TEKKEN3_FIGHT_PHASE_READY) {
                tekken3_roster_follow(p,id);
                tekken3_roster_follow_costume(p,tekken3_actor_half(p,0x14)&3);
            }
            wanted=1;gr_vram_transfer_in(464,p*256,tekken3_roster_guests[p].name_halfwords,16,tekken3_roster_guests[p].name_pixels);
        }
        /* Devil Jin, F32, Jin's DR body: the last fight's actor until the next
         * fight's is loaded, so that the selection does not change while the
         * game loads (a design choice, 2026-12-10). */
        for(unsigned p=0;p<2;p++) {
            const Tekken3Player *a=tekken3_player_read(p,TEKKEN3_READ_ACTOR);
            if(a->body==TEKKEN3_BODY_TTT1_OWN || a->body==TEKKEN3_BODY_DEVIL_JIN || a->devil_jin || a->body==TEKKEN3_BODY_DR_OWN)
                wanted=1;
        }
        if(wanted!=selected){tekken3_ttt1_select(wanted);selected=wanted;}
    }
}

void __wrap_func_80052938(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->gpr[31]==0x80053c10 || cpu->gpr[31]==0x80053884)) {
        int primary=cpu->gpr[31]==0x80053884;
        unsigned b=psx_mod_read_half(TEKKEN3_PAD_REPEAT+cpu->gpr[primary?19:20]*2);
        unsigned state=cpu->gpr[16];int x=psx_mod_read_word(state+8),y=psx_mod_read_word(state+12);
        /* The player block holds the game's seven-column cell; move on the
         * page as drawn, then store the game's cell back. */
        if(tekken3_roster_grid_page && x>=0 && y>=0){int k=y*GRID_COLS+x;x=k%VS_TAG_COLS;y=k/VS_TAG_COLS;}
        int rows=(int)grid_rows();
        if(y<0 || y>=rows)y=0;if(x<0 || x>=(int)grid_width((unsigned)y))x=0;
        int dx=((b>>13)&1)-((b>>15)&1),dy=((b>>14)&1)-((b>>12)&1);
        int ox=x,oy=y;
        if(dx){int n=(int)grid_width((unsigned)y);x=(x+dx+n)%n;}
        else {y+=dy;if(y<0)y=0;if(y>=rows)y=rows-1;if(x>=(int)grid_width((unsigned)y))x=(int)grid_width((unsigned)y)-1;}
        /* The DR page's locked cells are shown, never landed on: along the row the next
         * open one, up or down the open one of that row nearest in x, else no move. */
        if(tekken3_roster_grid_page==DR_PAGE && !dr_open((unsigned)(y*VS_TAG_COLS+x))) {
            int n=(int)grid_width((unsigned)y),best=-1;
            if(dx){for(int i=1;i<n && best<0;i++){int c=(x+dx*i+n*i)%n;if(dr_open((unsigned)(y*VS_TAG_COLS+c)))best=c;}}
            else for(int c=0;c<n;c++)
                if(dr_open((unsigned)(y*VS_TAG_COLS+c)) && (best<0 || abs(c-x)<abs(best-x)))best=c;
            if(best>=0 && (best!=ox || y!=oy))x=best;else{x=ox;y=oy;}
        }
        if(tekken3_roster_grid_page){int k=y*VS_TAG_COLS+x;x=k%GRID_COLS;y=k/GRID_COLS;}
        cpu->gpr[17]=x;cpu->gpr[primary?18:19]=y;cpu->pc=primary?0x80053910:0x80053c9c;return;
    }
    __real_func_80052938(cpu);
}
void __wrap_func_80052940(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->gpr[31]==0x80053a1c || cpu->gpr[31]==0x80053d90)) {
        uint32_t root=cpu->gpr[4],state=cpu->gpr[5],input=cpu->gpr[6];
        unsigned x=psx_mod_read_word(state+8),y=psx_mod_read_word(state+12),n=psx_mod_read_word(state+44);
        unsigned cell=y*GRID_COLS+x;
        unsigned id=tekken3_roster_grid_page && cell<page_cells(tekken3_roster_grid_page)?entry_id(page_entry(tekken3_roster_grid_page,cell)):0;
        /* Every grid mode (VS 1, Team Battle 2, Tekken Ball 7): the native
         * path rejects IDs of 22 and above with a compiled-in bound
         * (0x80052EB0) that a code patch does not reach. */
        /* Punch or kick, like any fighter; Start or triangle (0x810) for a
         * third costume, as for the natives (in Team Battle the game takes
         * Start first, 0x80053968, a random team). Without a third costume,
         * triangle gives the first and Start nothing, as for a native whose
         * third is locked: the native path tested the bit of the stock
         * fighter the guest's ID shares, and Devil, Wang, Unknown took a
         * third costume that is their first again (GH#90). */
        int third=id && (input&0x810) && tekken3_roster[tekken3_guest_character(id)].third_costume;
        if(id && !(input&0xf0) && !third){cpu->gpr[2]=1;cpu->pc=cpu->gpr[31];return;}
        cpu->gpr[29]-=32;psx_mod_write_word(cpu->gpr[29]+20,cpu->gpr[17]);
        if(id && ((input&0xf0) || third) && n<8 &&
           (psx_mod_read_word(state+36)&(1u<<(id&31)))) {
            /* Append the guest to the real native choice array;
             * continue through the game's availability, sound and completion
             * code with the same saved-register layout as its prologue. */
            psx_mod_write_word(cpu->gpr[29]+16,cpu->gpr[16]);
            psx_mod_write_word(cpu->gpr[29]+24,cpu->gpr[18]);
            psx_mod_write_word(cpu->gpr[29]+28,cpu->gpr[31]);
            cpu->gpr[17]=root;cpu->gpr[16]=state;cpu->gpr[18]=n;
            cpu->gpr[6]=id*4+(third?2:!!(input&0x60));
            psx_mod_write_word(state+56+n*4,cpu->gpr[6]);
            cpu->pc=0x80052f98;return;
        }
        cpu->pc=0x80052dec;return;
    }
    __real_func_80052940(cpu);
}
void __wrap_func_8004B790(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x8004b790) && tekken3_guest_character(cpu->gpr[4])>=0) {
        cpu->gpr[2]=ui_color+(uint32_t)tekken3_guest_character(cpu->gpr[4])*4;cpu->pc=cpu->gpr[31];return;
    }
    __real_func_8004B790(cpu);
}
void __wrap_func_80052958(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x80052958) && tekken3_guest_character(cpu->gpr[5])>=0)cpu->gpr[5]=9;
    __real_func_80052958(cpu);
}
void __wrap_func_80052990(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x80052990) && tekken3_guest_character(cpu->gpr[5])>=0)cpu->gpr[5]=9;
    __real_func_80052990(cpu);
}
void __wrap_func_8006BF20(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x8006bf20) && cpu->gpr[4]>=303 && cpu->gpr[4]<=306)
        cpu->gpr[4]-=(GUEST_MODEL-18)*4;
    /* A cinematic's character change: the file served from the kept ones (src/tekken3_cine_swap.c). */
    if((cpu->pc==0 || cpu->pc==0x8006bf20) && tekken3_cine_swap_read(cpu))return;
    __real_func_8006BF20(cpu);
}
void __wrap_func_8003626C(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x8003626c) && cpu->gpr[4]==GUEST_MODEL)cpu->gpr[4]=18;
    __real_func_8003626C(cpu);
}
/* The hand pose a model asks for at rest (0x80036294, model_hand_poses[model]: 0 open, 1 fist):
 * asked each frame a new move starts without damage and before a hit (0x8003D6B0), and by the
 * moves' own "model's pose" command. A guest's (model 52) is the catalogue's when it gives one
 * (Unknown: open, B223, GH#282; TTT1's table by model, 0x80194458), else Jin's model's. */
void __wrap_func_80036294(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x80036294) && psx_mod_read_half(cpu->gpr[4]+28)==GUEST_MODEL) {
        char rest=tekken3_guest_hand_rest(psx_mod_read_half(cpu->gpr[4]+24));
        cpu->gpr[2]=rest=='O'?0:rest=='F'?1:psx_mod_read_byte(TEKKEN3_MODEL_HAND_POSES+18);cpu->pc=cpu->gpr[31];return;
    }
    __real_func_80036294(cpu);
}
void __wrap_func_800362C4(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x800362c4) && psx_mod_read_half(cpu->gpr[4]+28)==GUEST_MODEL) {
        cpu->gpr[2]=psx_mod_read_byte(0x80095984+18);cpu->pc=cpu->gpr[31];return;
    }
    __real_func_800362C4(cpu);
}
void __wrap_func_8003F044(CPUState *cpu) {
    if(tekken3_ttt1_roster_enabled() && (cpu->pc==0 || cpu->pc==0x8003f044) &&
       tekken3_guest_character(psx_mod_read_half(cpu->gpr[4]+24))>=0) {
        /* TTT1's Jun radius profile (80194C20[28] -> 800112DC) is byte-for-
         * byte identical to SLUS-00402's standard human profile. The stock
         * lookup has only 22 entries and ID 23 otherwise reads a null pointer. */
        uint32_t profile=psx_mod_read_word(0x80096ff0+TEKKEN3_T3_JIN*4);
        for(unsigned i=0;i<14;i++) {
            unsigned radius=psx_mod_read_half(profile+i*2);
            psx_mod_write_half(cpu->gpr[4]+0x218+i*20,radius);
            psx_mod_write_word(cpu->gpr[4]+0x21c+i*20,radius*radius);
        }
        cpu->pc=cpu->gpr[31];return;
    }
    __real_func_8003F044(cpu);
}
/* What this module keeps in save states (tekken3_state.h): the tables it lent the game, the selector's pages, the words of the game it replaced. */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(roster,metadata); TEKKEN3_KEEP(roster,model_map); TEKKEN3_KEEP(roster,model_sizes);
    TEKKEN3_KEEP(roster,ui_color); TEKKEN3_KEEP(roster,body_profiles); TEKKEN3_KEEP(roster,body_stock);
    TEKKEN3_KEEP(roster,desc);
    TEKKEN3_KEEP(roster,name_table); TEKKEN3_KEEP(roster,third_costume_table);
    TEKKEN3_KEEP(roster,tekken3_roster_team_table); TEKKEN3_KEEP(roster,tekken3_roster_loading_palette);
    TEKKEN3_KEEP(roster,tekken3_roster_loading_card_drawn); TEKKEN3_KEEP(roster,tekken3_roster_stock_icon_uv);
    TEKKEN3_KEEP(roster,tekken3_roster_stock_icon_page); TEKKEN3_KEEP(roster,page);
    TEKKEN3_KEEP(roster,tekken3_roster_grid_page); TEKKEN3_KEEP(roster,grid_confirmed_page);
    TEKKEN3_KEEP(roster,grid_confirmed_x); TEKKEN3_KEEP(roster,grid_confirmed_y);
    TEKKEN3_KEEP(roster,stock_saved); TEKKEN3_KEEP(roster,closed_page); TEKKEN3_KEEP(roster,reopened);
    TEKKEN3_KEEP(roster,stock_grid); TEKKEN3_KEEP(roster,stock_ids); TEKKEN3_KEEP(roster,stock_available);
    TEKKEN3_KEEP(roster,stock_count); TEKKEN3_KEEP(roster,stock_two_rows);
    TEKKEN3_KEEP(roster,confirmed_page); TEKKEN3_KEEP(roster,confirmed_cell); TEKKEN3_KEEP(roster,devil_desc);
    TEKKEN3_KEEP(roster,jin_desc_stock); TEKKEN3_KEEP(roster,alt_face_shown);
}
