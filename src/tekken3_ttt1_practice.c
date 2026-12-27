/* The screens that read a grafted fighter's moves: the command icons, the COMMAND LIST,
 * COMBO TRAINING and ATTACK DATA (Practice). */
#include "tekken3_game.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_ttt1_mod_internal.h"
#include "gpu_render.h"
#include "tekken3_ttt1_assets.h"
#include "mod_memory.h"
#include "tekken3_state.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "Move list"
#include "tekken3_log.h"
#include "mod_plugins.h"

/* As guest_player (tekken3_ttt1_mod_internal.h), and a native's own TTT1
 * model, of the last fight's actor until the next fight's is loaded: the move
 * list, combo training and the command icons follow the fight just played (a
 * design choice, 2026-12-10). */
static int actor_grafted(unsigned player) {
    return player<2 && tekken3_player_read(player,TEKKEN3_READ_ACTOR)->body!=TEKKEN3_BODY_PS1;
}
static int actor_native_model(unsigned player) {
    if(player>1)return 0;
    Tekken3Body body=tekken3_player_read(player,TEKKEN3_READ_ACTOR)->body;
    return body==TEKKEN3_BODY_TTT1_OWN || body==TEKKEN3_BODY_DEVIL_JIN;
}
/* The COMMAND LIST (Start in any fight) and COMBO TRAINING's row of inputs
 * draw their button and arrow icons from a sheet the game keeps in player 1's
 * texture band, VRAM (384..418, 224..255): buttons u 0..39, arrows
 * u 40..119, 4bpp, CLUTs x 768..1023, y 508..510 (COMBO TRAINING's
 * blue arrows read x 848); the Practice menu's QUICK ROLL triangles, up
 * u 120..129 and down u 130..139, v 224..239, CLUT (432, 504), (416, 504)
 * on the highlighted line: the sheet stopped at u 119 and they showed the
 * costume (B89). Every CLUT of rows 504..510 from x 384 (the menus' and the
 * HUD's) is let through: page 6 v 224..255 is this sheet for any of them.
 * Most guest costumes cover
 * it, and COMBO TRAINING shows the row while player 1 fights, so the sheet
 * cannot come back to its place. It is saved before player 1's costumes
 * land, copied to (960, 224), under player 2's moved tiles in the page no
 * fight uses (plan_moves), and the GPU reads the icons there while player 1
 * is a guest: same page row, so v does not move. (896, 288), used before, is
 * no arena's but is the common hit spark's texture (0x800766B4, table
 * 0x800279EC: (896, 256), 64 x 256 texels, CLUT (32, 503)): every hit drew
 * the icons in the spark's red. The spot is also part of the selector's
 * 8bpp icon sheet (page (896, 0), x 896..1023), which the selector does not
 * always reload (Start + Select reset from a fight, back to Arcade): what
 * lies under it is kept and put back as soon as the fight ends. Reserving
 * the area in the
 * costume fold instead costs every guest colours, and Kunimitsu no longer
 * fits at all. */
enum { ICON_X=384, ICON_Y=224, ICON_W=35, ICON_H=32, ICON_NX=MOVE_X0, ICON_NY=MOVE_ICONS_Y };
static uint16_t icon_sheet[ICON_W*ICON_H], icon_costume[ICON_W*ICON_H], icon_under[ICON_W*ICON_H];
static int icon_saved, icon_moved, icon_seen;
static void icon_alias(int on) {
    if(on)psx_mod_gpu_texture_alias(1,ICON_X/64,0,ICON_Y,ICON_W*4-1,ICON_Y+ICON_H-1,384,504,1023,510,
                                    ICON_NX/64,ICON_NY-ICON_Y);
    else psx_mod_gpu_texture_alias(0,0,0,0,0,0,0,0,0,0,0,0);
}
/* The alias is the renderer's and no state holds it: after a load, declared as the loaded game has it. */
static void icon_after_state_load(Tekken3StateLoad load) { (void)load; icon_alias(icon_moved); }
static void icon_release(void) {
    if(!icon_moved)return;
    icon_alias(0);
    gr_vram_transfer_in(ICON_NX,ICON_NY,ICON_W,ICON_H,icon_under);
    icon_moved=0;
}
/* The game puts its sheet back whole (35 x 32) at the modes menu; until then
 * the triangles' part is empty: in the attract (title, demo fights, Embu),
 * where guests fight as player 1 too. The sheet is therefore taken again
 * before each of player 1's costumes whenever the area no longer holds what
 * the last costume left there; a sheet kept from the attract had no
 * triangles (B89). A re-upload in the same fight finds the costume, and
 * keeps the sheet. */
void tekken3_ttt1_icon_before_upload(unsigned player) {
    if(player!=0)return;
    icon_release();
    static uint16_t now[ICON_W*ICON_H];
    gr_vram_transfer_out(ICON_X,ICON_Y,ICON_W,ICON_H,now);
    if(!icon_seen || memcmp(now,icon_costume,sizeof now))memcpy(icon_sheet,now,sizeof now);
}
void tekken3_ttt1_icon_after_upload(unsigned player) {
    if(player!=0)return;
    gr_vram_transfer_out(ICON_X,ICON_Y,ICON_W,ICON_H,icon_costume);
    icon_seen=1;
    icon_saved=memcmp(icon_sheet,icon_costume,sizeof icon_sheet)!=0;
}
/* Start + Select from the COMMAND LIST changes the state at once, but the list
 * is still drawn for a few frames: letting the alias go then shows the costume
 * under the icons (B02). The alias is kept for this many frames out of the
 * fight (TEKKEN3_ICON_HOLD overrides it); the reset takes ~70 frames to reach
 * the title, long before the selector needs the spot back. */
static unsigned icon_hold(void) {
    static unsigned v=~0u;
    if(v==~0u) {
        const char *e=getenv("TEKKEN3_ICON_HOLD");
        v=e?(unsigned)strtoul(e,NULL,10):8u;
    }
    return v;
}
/* The game is in state 8, phase 1, for a few frames between the selector and
 * the loading screen, and the selector still draws then: the spot is the
 * bottom of Bryan's and Heihachi's icons (u 128 and 160, v 198..255), which
 * showed the command icons after a fight with a guest as player 1 (B84). The
 * sheet goes up once the fight shows (phase 6 on, as moved_tick) and stays
 * for the rest of state 8. */
void tekken3_ttt1_icon_tick(void) {
    static unsigned away;
    TEKKEN3_KEEP_HERE("practice.icon_tick.away",away);
    unsigned state=tekken3_screen();
    int fight=state==8 && (icon_moved || tekken3_phase()>=TEKKEN3_FIGHT_PHASE_READY);
    int on=icon_saved && fight && actor_grafted(0) && tekken3_ttt1_original_base[0];
    if(on || state==8)away=0;
    if(icon_moved && !on && state!=8 && actor_grafted(0) && ++away<=icon_hold())return;
    if(on && !icon_moved) {
        /* Rewritten at each fight: loading screens may use the spot. */
        gr_vram_transfer_out(ICON_NX,ICON_NY,ICON_W,ICON_H,icon_under);
        gr_vram_transfer_in(ICON_NX,ICON_NY,ICON_W,ICON_H,icon_sheet);
        icon_alias(1);
        icon_moved=1;
    } else if(!on)icon_release();
}
/* The COMMAND LIST itself: each player's list is a 0x1A0-byte buffer from
 * 0x800A3628 (one count byte, then "name\0command\0" pairs), filled from the
 * fighter's file, so a guest shows Jin's. tools/ttt1/movelist.py writes the
 * guest's own list, taken from the Tekken wiki, as <prefix>-movelist.bin; it
 * goes into the buffer whenever the buffer holds anything else, in every
 * mode's fights: each one fills the buffer from the fighter's file. */
enum { MOVELIST_BASE=0x800a3628u };
enum { MOVELIST_SIZE=0x1a0 };
static unsigned char movelist[2][MOVELIST_SIZE];
static size_t movelist_size[2];
static char movelist_prefix[2][64];
static int movelist_valid(const unsigned char *d, size_t n) {
    if(n<1 || n>MOVELIST_SIZE)return 0;
    size_t p=1;
    for(unsigned e=0;e<2u*d[0];e++) {
        while(p<n && d[p])p++;
        if(p++>=n)return 0;
    }
    return 1;
}
/* A native fighter on its TTT1 moves (mode 4) shows its TTT1 list too (the
 * last fight's actor, as actor_grafted). */
static int native_ttt1(unsigned player){return player<2 && tekken3_player_read(player,TEKKEN3_READ_ACTOR)->motion_mode==4;}
void tekken3_ttt1_movelist_tick(unsigned player) {
    /* Devil Jin fights with Jin's native list; a native on its TTT1 moves
     * (mode 4) shows its TTT1 list. */
    if(tekken3_screen()!=TEKKEN3_SCREEN_FIGHT)return;
    if(!native_ttt1(player) && (!actor_grafted(player) || actor_native_model(player) || !tekken3_ttt1_original_base[player]))return;
    /* The list of the moves in use: a donor's (Unknown's switch), else the
     * guest's own. */
    const char *prefix=tekken3_guest_moves_prefix_for(player);
    if(strcmp(prefix,movelist_prefix[player])) {
        snprintf(movelist_prefix[player],sizeof movelist_prefix[player],"%s",prefix);
        const char *root=tekken3_ttt1_asset_root();
        char path[4096];FILE *f=NULL;
        if(root && snprintf(path,sizeof path,"%s/%s-movelist.bin",root,prefix)<(int)sizeof path)f=fopen(path,"rb");
        if(f) {
            movelist_size[player]=fread(movelist[player],1,MOVELIST_SIZE,f);
            if(fgetc(f)!=EOF)movelist_size[player]=0;
            fclose(f);
        } else movelist_size[player]=root?tekken3_ttt1_read_asset(player,root,"movelist.bin",movelist[player],MOVELIST_SIZE):0;
        if(movelist_size[player] && !movelist_valid(movelist[player],movelist_size[player])) {
            LOG_ERROR("%s, move list rejected",tekken3_ttt1_name_for(player));
            movelist_size[player]=0;
        } else if(movelist_size[player])
            LOG_INFO("%s, move list of %u entries",tekken3_ttt1_name_for(player),movelist[player][0]);
    }
    if(!movelist_size[player])return;
    uint32_t base=MOVELIST_BASE+player*MOVELIST_SIZE;
    size_t i=0;
    while(i<movelist_size[player] && psx_mod_read_byte(base+(uint32_t)i)==movelist[player][i])i++;
    if(i==movelist_size[player])return;
    for(i=0;i<movelist_size[player];i++)psx_mod_write_byte(base+(uint32_t)i,movelist[player][i]);
}
/* COMBO TRAINING (Practice). The Practice overlay keeps each character's
 * combos in a table at 0x800B25F8: 8 bytes per move-set key (first combo,
 * count), 20 keys, read through actor +0x16. A combo is 12 bytes: its inputs
 * (buttons, directions, frames; the demo plays them), the expected list
 * (halfword count, then move numbers, compared with actor +0xA0 as the player
 * attacks), the input count and the list's halfword count. Every guest has
 * key 23, past the table's end: the count read there is negative and the mode
 * stays shut.
 * tools/ttt1/combos.py writes <prefix>-combos.bin (u16 count; per combo u16
 * inputs, u16 moves, the inputs, the moves as guest graph indices). The table
 * is copied to guest memory with key 23 holding the combos of the COMBO
 * PLAYER's guest (Practice block +0x7B), moves rebased on that player's
 * graph, and the overlay's five readers are pointed at the copy. */
enum { COMBO_TABLE=0x800b25f8u };
enum { COMBO_STOCK_KEYS=20, COMBO_KEYS=24, COMBO_GUEST_KEY=23,
       COMBO_MAX=9, COMBO_INPUTS=50, COMBO_MOVES=48, COMBO_FILE=4096,
       COMBO_MEMORY=COMBO_KEYS*8+COMBO_MAX*12+COMBO_MAX*(COMBO_INPUTS*4+(COMBO_MOVES+1)*2+4) };
static const uint32_t combo_site[5][2]={{0x800b7954,0x800b7958},{0x800b79c8,0x800b79d0},
    {0x800b7b1c,0x800b7b24},{0x800b7b3c,0x800b7b40},{0x800b7fbc,0x800b7fc4}};
static unsigned char combo_file[2][COMBO_FILE];
static size_t combo_size[2];
static char combo_prefix[2][64];
static unsigned combo_generation[2];
static uint32_t combo_memory;
static int combos_valid(const unsigned char *d, size_t n) {
    if(n<2)return 0;
    unsigned count=d[0]|d[1]<<8;
    size_t p=2;
    if(count>COMBO_MAX)return 0;
    for(unsigned c=0;c<count;c++) {
        if(p+4>n)return 0;
        unsigned inputs=d[p]|d[p+1]<<8,moves=d[p+2]|d[p+3]<<8;
        if(!inputs || inputs>COMBO_INPUTS || !moves || moves>COMBO_MOVES)return 0;
        p+=4+inputs*4+moves*2;
    }
    return p==n;
}
/* The overlay's readers form the table's address with lui + addiu: the
 * address all five agree on, else 0 (not this overlay). */
static uint32_t combo_sites(void) {
    uint32_t table=0;
    for(unsigned i=0;i<5;i++) {
        uint32_t lui=psx_mod_read_word(combo_site[i][0]),add=psx_mod_read_word(combo_site[i][1]);
        if((lui&0xffe00000)!=0x3c000000 || (add&0xfc000000)!=0x24000000 || (lui>>16&31)!=(add>>21&31))return 0;
        uint32_t t=(lui<<16)+(uint32_t)(int16_t)(add&0xffff);
        if(i && t!=table)return 0;
        table=t;
    }
    return table;
}
static void combo_point(uint32_t table) {
    for(unsigned i=0;i<5;i++) {
        uint32_t lui=psx_mod_read_word(combo_site[i][0]),add=psx_mod_read_word(combo_site[i][1]);
        psx_mod_write_code_word(combo_site[i][0],(lui&0xffff0000)|((table+0x8000)>>16));
        psx_mod_write_code_word(combo_site[i][1],(add&0xffff0000)|(table&0xffff));
    }
}
/* The combos of the moves in use, as Mokujin's follow the character T3 draws
 * for him: a donor's (Tetsujin's draw, Unknown's switch) from
 * <Guest>@<Donor>-combos.bin, else the guest's own. */
static void combo_load(unsigned player) {
    /* Devil Jin fights with Jin's native combos. */
    const char *prefix=(actor_grafted(player) && !actor_native_model(player)) || native_ttt1(player)?
        tekken3_guest_moves_prefix_for(player):"";
    if(!strcmp(prefix,combo_prefix[player]))return;
    snprintf(combo_prefix[player],sizeof combo_prefix[player],"%s",prefix);
    combo_generation[player]++;
    const char *root=tekken3_ttt1_asset_root();
    char path[4096];FILE *f=NULL;
    combo_size[player]=0;
    if(*prefix && root && snprintf(path,sizeof path,"%s/%s-combos.bin",root,prefix)<(int)sizeof path &&
       (f=fopen(path,"rb"))) {
        combo_size[player]=fread(combo_file[player],1,COMBO_FILE,f);
        if(fgetc(f)!=EOF)combo_size[player]=0;
        fclose(f);
    } else if(*prefix && root)combo_size[player]=tekken3_ttt1_read_asset(player,root,"combos.bin",combo_file[player],COMBO_FILE);
    if(combo_size[player] && !combos_valid(combo_file[player],combo_size[player])) {
        LOG_ERROR("%s, training combos rejected",tekken3_guest_name_for(player));
        combo_size[player]=0;
    } else if(combo_size[player])
        LOG_INFO("%s, %u training combos (%s)",tekken3_guest_name_for(player),combo_file[player][0],prefix);
}
/* The combos of `player`'s guest go under key 23, the one every guest
 * fights with; a native on its TTT1 moves keeps its own key, so its TTT1
 * combos go under that one, the others back to the overlay's own. */
static unsigned combo_key=COMBO_GUEST_KEY;
static void combo_install(int player) {
    uint32_t records=combo_memory+COMBO_KEYS*8,data=records+COMBO_MAX*12;
    for(unsigned i=0;i<COMBO_STOCK_KEYS*2;i++)
        psx_mod_write_word(combo_memory+i*4,psx_mod_read_word(COMBO_TABLE+i*4));
    combo_key=COMBO_GUEST_KEY;
    if(player>=0 && native_ttt1((unsigned)player)) {
        unsigned key=tekken3_actor_half((unsigned)player,TEKKEN3_ACTOR_MOVES);
        if(key<COMBO_STOCK_KEYS)combo_key=key;
    }
    unsigned count=0;
    if(player>=0 && combo_size[player]) {
        const unsigned char *d=combo_file[player];
        unsigned base=8192+(unsigned)player*4096;
        size_t p=2;
        count=d[0]|d[1]<<8;
        for(unsigned c=0;c<count;c++) {
            unsigned inputs=d[p]|d[p+1]<<8,moves=d[p+2]|d[p+3]<<8;
            uint32_t in=data,list=data+inputs*4;
            p+=4;
            for(unsigned i=0;i<inputs*4;i++)psx_mod_write_byte(in+i,d[p+i]);
            p+=inputs*4;
            psx_mod_write_half(list,(uint16_t)moves);
            for(unsigned i=0;i<moves;i++,p+=2)psx_mod_write_half(list+2+i*2,(uint16_t)(base+(d[p]|d[p+1]<<8)));
            psx_mod_write_word(records+c*12,in);
            psx_mod_write_word(records+c*12+4,list);
            psx_mod_write_word(records+c*12+8,inputs|(moves+1)<<16);
            data=(list+2+moves*2+3)&~3u;
        }
    }
    if(combo_key!=COMBO_GUEST_KEY) {                 /* key 23: none */
        psx_mod_write_word(combo_memory+COMBO_GUEST_KEY*8,records);
        psx_mod_write_word(combo_memory+COMBO_GUEST_KEY*8+4,0);
    }
    psx_mod_write_word(combo_memory+combo_key*8,records);
    psx_mod_write_word(combo_memory+combo_key*8+4,count);
}
/* The overlay shows a combo from copies: its inputs at 0x800B8C10 (the demo
 * and the icon row; last index at 0x800B8D48 + 4 * player), the demo cursor
 * at 0x800B8CD8, the log of the moves at 0x800B8CE0. It fills them when the
 * menu changes the combo number (0x800B515C: 0x800B744C, 0x800B7C24,
 * 0x800B7994; 50 inputs, 50 logged moves), or the COMBO PLAYER, in that
 * very frame: from the table as it was for the other player, whose combos
 * were still under key 23 or under a native's own key (B249, GH#296). Never
 * when the table changes. Do what it does there, for the same number
 * (Practice block +0x7C) in the new table, under the move key of the COMBO
 * PLAYER, while COMBO TRAINING is the mode (block +0x77 = 2) and MODE SELECT
 * is closed (+0x75 = 0): its OK line fills the copies itself. */
enum { COMBO_INPUT_COPY=0x800b8c10u, COMBO_LAST_INPUT=0x800b8d48u, COMBO_DELAY=0x800b8b4cu,
       COMBO_CURSOR=0x800b8cd8u, COMBO_LOG=0x800b8ce0u };
enum { COMBO_LOG_SIZE=50 };
static void combo_reshow(uint32_t block,unsigned player) {
    if(psx_mod_read_byte(block+0x77)!=2 || psx_mod_read_byte(block+0x75))return;
    unsigned moves=tekken3_actor_half(player,TEKKEN3_ACTOR_MOVES);
    if(moves>=COMBO_KEYS)return;
    uint32_t key=combo_memory+moves*8;
    unsigned count=psx_mod_read_word(key+4),number=psx_mod_read_byte(block+0x7c);
    if(count && number>=count)psx_mod_write_byte(block+0x7c,(uint8_t)(number=count-1));
    /* 0x800B744C */
    for(unsigned i=0;i<COMBO_LOG_SIZE;i++)
        psx_mod_write_word(COMBO_INPUT_COPY+i*4,psx_mod_read_word(COMBO_INPUT_COPY+i*4)&0x80000000u);
    psx_mod_write_word(COMBO_LAST_INPUT+player*4,0);
    psx_mod_write_word(COMBO_DELAY+player*4,30);
    /* 0x800B7C24, the last input index being 0 */
    psx_mod_write_word(COMBO_CURSOR,0);
    psx_mod_write_word(COMBO_CURSOR+4,psx_mod_read_word(COMBO_INPUT_COPY));
    psx_mod_write_word(COMBO_LOG,0);
    for(unsigned i=0;i<COMBO_LOG_SIZE;i++)psx_mod_write_half(COMBO_LOG+4+i*2,0);
    /* 0x800B7994 */
    unsigned inputs=0;
    if(count) {
        uint32_t record=psx_mod_read_word(key)+number*12,in=psx_mod_read_word(record);
        inputs=psx_mod_read_half(record+8);
        if(inputs>COMBO_LOG_SIZE)inputs=COMBO_LOG_SIZE;
        for(unsigned i=0;i<inputs;i++)psx_mod_write_word(COMBO_INPUT_COPY+i*4,psx_mod_read_word(in+i*4));
        if(inputs)psx_mod_write_word(COMBO_LAST_INPUT+player*4,inputs-1);
    }
    LOG_INFO("P%u, COMBO TRAINING shows combo %u of %u",player+1,count?number+1:0,count);
}
void tekken3_ttt1_combo_tick(void) {
    static int shown=-2;
    TEKKEN3_KEEP_HERE("practice.combo_tick.shown",shown);
    static unsigned shown_generation;
    TEKKEN3_KEEP_HERE("practice.combo_tick.shown_generation",shown_generation);
    if(tekken3_screen()!=TEKKEN3_SCREEN_FIGHT || psx_mod_read_byte(TEKKEN3_MODE)!=TEKKEN3_MODE_PRACTICE)return;
    if(!combo_memory && !(combo_memory=psx_mod_alloc_guest_memory(COMBO_MEMORY,16)))return;
    for(unsigned p=0;p<2;p++)combo_load(p);
    uint32_t table=combo_sites();
    /* A save state keeps the overlay as it was patched, and the mod's guest
     * memory, but the copy is allocated anew in each run: loaded in another
     * run, the readers point at that run's copy (the stock keys), never
     * matched again, and no guest's combos were ever installed. Such a
     * table, in the mod's memory, is taken as a fresh overlay. */
    int stale=table && table!=combo_memory && table-PSX_MOD_GUEST_MEMORY_BASE<PSX_MOD_GUEST_MEMORY_SIZE;
    if(table==COMBO_TABLE || stale) {
        /* The overlay was (re)loaded: copy its table, keys 20..23 empty. */
        for(unsigned i=0;i<COMBO_STOCK_KEYS*2;i++)
            psx_mod_write_word(combo_memory+i*4,psx_mod_read_word(COMBO_TABLE+i*4));
        for(unsigned k=COMBO_STOCK_KEYS;k<COMBO_KEYS;k++) {
            psx_mod_write_word(combo_memory+k*8,combo_memory+COMBO_KEYS*8);
            psx_mod_write_word(combo_memory+k*8+4,0);
        }
        combo_point(combo_memory);
        if(stale)LOG_INFO("COMBO TRAINING: the table of a save state's run (%08x) moved to this run's",table);
        shown=-2;
    } else if(table!=combo_memory)return;
    uint32_t block=psx_mod_read_word(TEKKEN3_PRACTICE_BLOCK_PTR);
    int player=-1,practice=block>=0x80000000u && block<0x80200000u;
    unsigned combo_player=practice?psx_mod_read_byte(block+0x7b)&1:0;
    if(practice && ((actor_grafted(combo_player) && !actor_native_model(combo_player)) || native_ttt1(combo_player)))
        player=(int)combo_player;
    unsigned generation=player>=0?combo_generation[player]:0;
    if(player!=shown || generation!=shown_generation) {
        combo_install(player);
        /* The combo on screen belongs to the old ones: the same guest drew
         * other moves (Unknown's switch, Tetsujin's round), or the menu
         * changed the COMBO PLAYER, to a fighter on Tekken 3's moves too. */
        if(practice)combo_reshow(block,combo_player);
        shown=player;shown_generation=generation;
    }
}
/* ATTACK DATA (Practice): the label over a hit is drawn from the attacker's
 * hit code (actor +0x64, record +0x08), looked up among eight exact values
 * at 0x800B6598 (0x412 HIGH; 0x217, 0x31F, 0x51F MID; 0x10F LOW; 0x607,
 * 0x706 "!"; 0x800 none); any other code falls on HIGH. Guarding reads the
 * code's bits instead (0x80044AEC: victim +0x66, 0x10 standing guard, 0x08
 * crouching guard, against the code): TTT1's Air Inferno, 0x907, has
 * neither and cannot be guarded, yet showed HIGH. The lookup is replaced by
 * the same bits, which give the stock label for the eight codes: no posture
 * hit (bits 0..2) none, no guard bit "!", 0x08 alone LOW, both MID, 0x10
 * alone MID when it hits crouching (bit 0), else HIGH. Same registers out:
 * a0 x, v1 y, a3 code, a2 label (4: none), then back to 0x800B6648. */
enum { LABEL_SITE=0x800b6598u };
enum { LABEL_WORDS=19 };
static const uint32_t label_stock[LABEL_WORDS]={
    0x94640004,0x84670000,0x94630006,0x10e20028,0x00003021,0x28e20413,0x1040000e,0x24020217,0x10e2001e,
    0x28e20218,0x10400005,0x2402010f,0x10e20018,0x24020004,0x0802d993,0x00000000,0x2402031f,0x10e20015,
    0x24020004};
static const uint32_t label_bits[LABEL_WORDS]={
    0x94640004,   /* lhu  a0, 4(v1)          x */
    0x84670000,   /* lh   a3, 0(v1)          code */
    0x94630006,   /* lhu  v1, 6(v1)          y */
    0x30e20007,   /* andi v0, a3, 7          postures hit */
    0x1040000b,   /* beqz v0, none */
    0x30e20018,   /*  andi v0, a3, 0x18      guards that block it */
    0x1040000a,   /* beqz v0, done */
    0x24060003,   /*  li  a2, 3              "!" */
    0x24060008,   /* li   a2, 8 */
    0x10460007,   /* beq  v0, a2, done */
    0x24060002,   /*  li  a2, 2              LOW */
    0x24060018,   /* li   a2, 0x18 */
    0x10460004,   /* beq  v0, a2, done */
    0x24060001,   /*  li  a2, 1              MID */
    0x0802d977,   /* j    done */
    0x30e60001,   /*  andi a2, a3, 1         MID if it hits crouching, else HIGH */
    0x24060004,   /* none: li a2, 4 */
    0x0802d992,   /* done: j 0x800B6648 */
    0x00000000};
void tekken3_ttt1_attack_label_tick(void) {
    if(tekken3_screen()!=TEKKEN3_SCREEN_FIGHT || psx_mod_read_byte(TEKKEN3_MODE)!=TEKKEN3_MODE_PRACTICE)return;
    for(unsigned i=0;i<LABEL_WORDS;i++)
        if(psx_mod_read_word(LABEL_SITE+i*4)!=label_stock[i])return;   /* patched, or not this overlay */
    for(unsigned i=0;i<LABEL_WORDS;i++)psx_mod_write_code_word(LABEL_SITE+i*4,label_bits[i]);
}
/* What this module keeps in save states (tekken3_state.h). */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(practice,icon_sheet); TEKKEN3_KEEP(practice,icon_costume); TEKKEN3_KEEP(practice,icon_under);
    TEKKEN3_KEEP(practice,icon_saved); TEKKEN3_KEEP(practice,icon_moved); TEKKEN3_KEEP(practice,icon_seen);
    TEKKEN3_KEEP(practice,movelist); TEKKEN3_KEEP(practice,movelist_size);
    TEKKEN3_KEEP(practice,movelist_prefix); TEKKEN3_KEEP(practice,combo_file);
    TEKKEN3_KEEP(practice,combo_size); TEKKEN3_KEEP(practice,combo_prefix);
    TEKKEN3_KEEP(practice,combo_generation); TEKKEN3_KEEP(practice,combo_key);
    TEKKEN3_KEEP_BLOCK(practice,combo_memory);
    tekken3_state_after(icon_after_state_load);
}
