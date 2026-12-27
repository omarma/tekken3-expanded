/* What a Dark Resurrection move changes of the fight while it plays: the reach of its hits (the opponent's
 * hit spheres, <moves prefix>-reach.txt beside the pack) and the attributes it changes on the way (the pack's
 * ATTR fragment). Both are frame steps, called by the DR camera's hook (src/tekken3_dr_camera.c). */
#include "mod_plugins.h"
#include "psx_runtime.h"
#include "tekken3_game.h"
#include "tekken3_ttt1_assets.h"
#include "tekken3_dr_moves.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_state.h"
#include <stdio.h>

/* The reach of a DR moveset's hits (design choice, 2026-10-28): <prefix>-reach.txt beside the
 * pack, one number. Tekken 3's capsule is a bare segment between two joints and only the victim's 14 hit
 * spheres (+0x20C, 20 bytes: radius +0x0C, its square +0x10, set once by fighter_hurt_radii_init) have a
 * size; DR's hits land wider (1, 2, 4's 2 passed 340 from the victim's chest sphere, radius 300, where DR's
 * lands). While a player is on one of his DR pack's records, his opponent's spheres are that much wider,
 * set again each frame (the recompiled hit test, attack_capsules_test, runs in pieces: a wrap round it
 * put the radii back before the spheres were tested), and their own sizes back otherwise. */
static struct {unsigned generation;int attempted,reach;} reaches[2];
static struct {int applied;uint16_t base[14];} widened[2];
static int reach_for(unsigned p) {
    unsigned generation=tekken3_guest_moves_generation(p);
    if(reaches[p].generation!=generation || !reaches[p].attempted) {
        reaches[p].generation=generation;reaches[p].attempted=1;reaches[p].reach=0;
        const char *root=tekken3_ttt1_asset_root(),*prefix=tekken3_guest_moves_prefix_for(p);
        char path[4096];
        FILE *f=root && prefix && snprintf(path,sizeof path,"%s/%s-reach.txt",root,prefix)<(int)sizeof path?fopen(path,"r"):NULL;
        if(f){if(fscanf(f,"%d",&reaches[p].reach)!=1 || reaches[p].reach<0 || reaches[p].reach>300)reaches[p].reach=0;fclose(f);}
    }
    return reaches[p].reach;
}
void tekken3_dr_reach_step(unsigned state) {
    for(unsigned p=0;p<2;p++) {
        uint32_t me=tekken3_actor(p),them=tekken3_actor(p^1);
        int reach=state==TEKKEN3_SCREEN_FIGHT && tekken3_ttt1_record_index(p,psx_mod_read_word(me+0x54))>=0?reach_for(p):0;
        int was=widened[p^1].applied;
        if(reach==was)continue;
        for(int i=0;i<14;i++) {
            uint32_t at=them+0x20c+i*20;
            uint16_t r=psx_mod_read_half(at+0xc);
            if(!was)widened[p^1].base[i]=r;                   /* the sizes the game gave */
            int base=widened[p^1].base[i],v=base?base+reach:0;
            psx_mod_write_half(at+0xc,(uint16_t)v);psx_mod_write_word(at+0x10,(uint32_t)(v*v));
        }
        widened[p^1].applied=reach;
    }
}

/* Attributes changed during a move (the pack's ATTR fragment): once the record's frame reaches the
 * change, the fighter's attributes are the new ones, with what the engine derives from them when a move
 * starts (its guard bits +0x66, its window kind +0x69). Written once a change, as the engine does at
 * a move's start: what the engine changes in them afterwards stays. */
void tekken3_dr_attribute_step(unsigned state) {
    for(unsigned p=0;p<2 && state==TEKKEN3_SCREEN_FIGHT;p++) {
        uint32_t me=tekken3_actor(p),record=psx_mod_read_word(me+0x54),attributes;unsigned from;
        int frame=(int16_t)psx_mod_read_half(me+0x58);
        static uint32_t done_record[2];static unsigned done_from[2];static int done_frame[2];
        TEKKEN3_KEEP_HERE("dr_moves.step.done_frame",done_frame);
        TEKKEN3_KEEP_HERE("dr_moves.step.done_from",done_from);
        TEKKEN3_KEEP_HERE("dr_moves.step.done_record",done_record);
        if(!tekken3_ttt1_attribute_change(p,&attributes,&from)){done_record[p]=0;continue;}
        /* the same change of the same record, the record not started again since */
        if(done_record[p]==record && done_from[p]==from && frame>=done_frame[p]){done_frame[p]=frame;continue;}
        done_record[p]=record;done_from[p]=from;done_frame[p]=frame;
        psx_mod_write_word(me+0x60,attributes);
        psx_mod_write_half(me+0x66,(uint16_t)(attributes&0x18));
        psx_mod_write_byte(me+0x69,(uint8_t)((attributes>>11)&0x1f));
    }
}
/* What this module keeps in save states (tekken3_state.h). */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(dr_moves,widened);
    for(unsigned p=0;p<2;p++)tekken3_state_stale(&reaches[p].generation);
}
