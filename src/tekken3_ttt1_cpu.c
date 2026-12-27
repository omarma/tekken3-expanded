/* The engine tables the TTT1 guests need beside their packs: the CPU's
 * spacing table, its own moves and Tekken Force's boss routes, each copied
 * with rows for the guests. The fight tick (src/tekken3_ttt1_combat.c)
 * installs them. */
#include "tekken3_dr_engine.h"
#include "tekken3_game.h"
#include "tekken3_t3_roster.h"
#include "psx_runtime.h"
#include "mod_plugins.h"
#include "tekken3_ttt1_cpu.h"
#include "tekken3_ttt1_roster.h"
#include "tekken3_state.h"
#include <stdio.h>
#include <string.h>
#define LOG_MODULE "TTT1 characters"
#include "tekken3_log.h"

/* The CPU's spacing table (0x80098260, 12 bytes per character: five distance
 * thresholds) is read at round start (0x800616CC) with the actor's ID (+0x18)
 * of the CPU and of its opponent. It stops at ID 21, so against a guest
 * (23+) the CPU read the next table: thresholds of 0. Copy it with a row
 * for every guest ID. TTT1 gives all the guests its default row, which is
 * Jin's (row 9). */
enum { CPU_TABLE=0x80098260u };
enum { CPU_NATIVE_ROWS=22, CPU_ROWS=64, CPU_ROW=12, CPU_DEFAULT_ROW=9 };
void tekken3_ttt1_install_cpu_table(void) {
    static uint32_t table;
    TEKKEN3_KEEP_BLOCK_HERE("cpu.cpu_table.table",table);
    if(table || psx_mod_read_word(CPU_TABLE+CPU_DEFAULT_ROW*CPU_ROW)!=0x06c00580 ||
       psx_mod_read_word(0x800616cc)!=0x3c04800a || psx_mod_read_word(0x800616d4)!=0x24848260)return;
    if(!(table=psx_mod_alloc_guest_memory(CPU_ROWS*CPU_ROW,16)))return;
    for(unsigned id=0;id<CPU_ROWS;id++) {
        uint32_t from=CPU_TABLE+(id<CPU_NATIVE_ROWS?id:CPU_DEFAULT_ROW)*CPU_ROW;
        for(unsigned i=0;i<CPU_ROW;i+=4)psx_mod_write_word(table+id*CPU_ROW+i,psx_mod_read_word(from+i));
    }
    tekken3_ttt1_patch_base(0x800616cc,0x800616d4,4,table);
}
/* The CPU's own moves (0x80022D14, 16 bytes per move key, actor +0x16): a
 * flag for the parries it may pick, two scripts of pad inputs that answer an
 * attack about to land, a list of counter moves. It stops at key 21 and every
 * guest has key 23: the CPU took a flag of 5 and three stray words as
 * pointers, and pressed what it read there (the game's code) for some eight
 * frames instead of defending itself. A guest gets an empty row, as Tekken 3
 * gives its own characters without such moves (15 for one). TTT1's row for
 * the characters it adds (0x8001F824) also holds a script, d/f for one frame
 * against a low; here a low parry only takes when d/f is still held as the
 * low lands (0 of 17 with one frame, 12 of 14 with nine), so that frame only
 * dropped the guard. The code itself says whether the table is in: a save
 * state of an older build brings the engine's own code back under a table
 * this launch still holds. */
enum { CPU_MOVES=0x80022d14u };
enum { CPU_MOVE_NATIVE_ROWS=22, CPU_MOVE_ROWS=64, CPU_MOVE_ROW=16 };
void tekken3_ttt1_install_cpu_moves(void) {
    static const struct { uint32_t at; unsigned reg; } readers[]={
        {0x8005c3d0,2},{0x8005c780,3},{0x8005c7b8,3},{0x8005d464,3},{0x8005d48c,3},{0x8005f74c,3} };
    enum { READERS=sizeof readers/sizeof *readers };
    static uint32_t table;
    TEKKEN3_KEEP_BLOCK_HERE("cpu.cpu_moves.table",table);
    if(psx_mod_read_word(CPU_MOVES)!=1 || psx_mod_read_word(CPU_MOVES+12)!=0x80022c94)return;
    for(unsigned i=0;i<READERS;i++) {
        unsigned reg=readers[i].reg;
        if(psx_mod_read_word(readers[i].at)!=(0x3c008002u|(reg<<16)) ||
           psx_mod_read_word(readers[i].at+8)!=(0x24002d14u|(reg<<21)|(reg<<16)))return;
    }
    if(!table && !(table=psx_mod_alloc_guest_memory(CPU_MOVE_ROWS*CPU_MOVE_ROW,16)))return;
    for(unsigned key=0;key<CPU_MOVE_ROWS;key++)
        for(unsigned i=0;i<CPU_MOVE_ROW;i+=4)
            psx_mod_write_word(table+key*CPU_MOVE_ROW+i,
                key<CPU_MOVE_NATIVE_ROWS?psx_mod_read_word(CPU_MOVES+key*CPU_MOVE_ROW+i):0);
    for(unsigned i=0;i<READERS;i++)
        tekken3_ttt1_patch_base(readers[i].at,readers[i].at+8,readers[i].reg,table);
}
/* Tekken Force's overlay (0x800B2658) picks each stage's boss from a route:
 * 0x800B6378[selection], selection = character * 4 + costume (actor +0x14),
 * points to {fighter, outfit} per stage (two halfwords, outfit 0xFFFF for
 * the default; Jin's, 0x800B071C: 0, 5, 6, 13). The table stops at
 * character 22: a guest read 0 (Kazuya) or the actor state that follows
 * (higher IDs), then dereferenced it at 0x800B26D4. Copy it with a route
 * per guest ID whenever the overlay is loaded: the guest's own (F02, a
 * design choice; its engine data, tekken3_guest_force_route), else Jin's. A guest boss is actor
 * 1 and loads as a CPU opponent does. A boss missing from the catalogue
 * gives way to Jin's boss of that stage. The overlay's code and routes
 * (0x800B071C..0x800B088B, Jin's first) arrive a few frames before its
 * table, zeros meanwhile: copied then (a guest's fight earlier, the
 * attract's too, keeps this tick running through the load), every native
 * read the route at address 0, Paul four times, and the patched code kept
 * the copy (B112). Only a table whose native entries all point at a route
 * is copied. */
enum { FORCE_TABLE=0x800b6378u, FORCE_JIN_ROUTE=0x800b071cu, FORCE_ROUTES_END=0x800b088cu,
       NO_BOSS=0xffffffffu };      /* not an address: the word of no boss, unsigned as they are */
enum { FORCE_NATIVE=92, FORCE_ENTRIES=64*4, FORCE_DEFAULT=9, FORCE_STAGES=4 };
/* A route for each playable character, guests and DR characters: 18 + 23 at most. */
enum { ROUTES=18+23 };
/* {fighter, outfit} of a boss, NO_BOSS when it is not in the catalogue. */
static uint32_t force_boss(const char *key) {
#define STOCK_KEY_F(id, NAME, key, files, shown) key,
#define STOCK_KEY_N(id, NAME, key, shown) key,
    static const char *stock[]={ TEKKEN3_T3_ROSTER_0_16(STOCK_KEY_F, STOCK_KEY_N) };
    if(!strcmp(key,"panda"))return TEKKEN3_T3_KUMA|1u<<16;                    /* Kuma's second outfit */
    for(unsigned i=0;i<sizeof stock/sizeof *stock;i++)if(!strcmp(stock[i],key))return i|0xffffu<<16;
    int id=tekken3_guest_id(key);
    return id<0?NO_BOSS:(uint32_t)id|0xffffu<<16;
}
void tekken3_ttt1_install_force_bosses(void) {
    static uint32_t table,routes;
    TEKKEN3_KEEP_BLOCK_HERE("cpu.force_bosses.routes",routes);
    TEKKEN3_KEEP_BLOCK_HERE("cpu.force_bosses.table",table);
    if(psx_mod_read_word(0x800b2658)!=0x27bdffb8 || psx_mod_read_word(0x800b26d4)!=0x84720002 ||
       psx_mod_read_word(0x800b2694)!=0x3c05800b || psx_mod_read_word(0x800b2698)!=0x24a56378)return;
    for(unsigned i=0;i<FORCE_NATIVE;i++) {
        uint32_t route=psx_mod_read_word(FORCE_TABLE+i*4);
        if(route<FORCE_JIN_ROUTE || route>=FORCE_ROUTES_END || (route-FORCE_JIN_ROUTE)%16)return;
    }
    if(!table && !(table=psx_mod_alloc_guest_memory(FORCE_ENTRIES*4,16)))return;
    if(!routes && !(routes=psx_mod_alloc_guest_memory(ROUTES*FORCE_STAGES*4,16)))return;
    for(unsigned i=0;i<FORCE_ENTRIES;i++)
        psx_mod_write_word(table+i*4,psx_mod_read_word(FORCE_TABLE+(i<FORCE_NATIVE?i:FORCE_DEFAULT*4+i%4)*4));
    for(unsigned r=0;r<ROUTES;r++) {
        const char *key,*boss_key[FORCE_STAGES];
        if(!tekken3_guest_force_route(r,&key,boss_key))break;
        if(!boss_key[0])continue;
        int id=tekken3_guest_id(key);
        if(id<0)continue;
        uint32_t route=routes+r*FORCE_STAGES*4;
        for(unsigned s=0;s<FORCE_STAGES;s++) {
            uint32_t boss=boss_key[s]?force_boss(boss_key[s]):NO_BOSS;
            psx_mod_write_word(route+s*4,boss!=NO_BOSS?boss:psx_mod_read_word(FORCE_JIN_ROUTE+s*4));
        }
        for(unsigned c=0;c<4;c++)psx_mod_write_word(table+((unsigned)id*4+c)*4,route);
    }
    tekken3_ttt1_patch_base(0x800b2694,0x800b2698,5,table);
    LOG_INFO("Tekken Force boss routes extended, each guest its own");
}
