/* TTT1 sounds other than voices. A TTT1 event names a sound by an index
 * into the arcade's sound table (80194CA8, read by 80113C78), and T3 uses
 * the same numbers and the same engine rules (swing, impact, guard,
 * footsteps) with its own samples. This file plays TTT1's samples, from the
 * guest's pack recorded from the arcade driver (tools/ttt1/sfx.py): for the
 * engine's sounds of a guest's own moves, for the sounds of TTT1 event
 * scripts (marked with bit 0x800 of the index by the importer, which T3's
 * own events never set: the Jacks' laugh after their Body Press...), and
 * for the lasers' sound, which TTT1 asks for directly. Mixed on the
 * emulation thread with the voices (tekken3_ttt1_voices.c). */
#include "psx_runtime.h"
#include "mod_plugins.h"
#include "tekken3_ttt1_assets.h"
#include "tekken3_game.h"
#include "tekken3_bytes.h"
#include "tekken3_ttt1_sfx.h"
#include "tekken3_ttt1_voices.h"
#include "tekken3_ttt1_mod.h"
#include "tekken3_ttt1_combat.h"
#include "tekken3_ttt1_roster.h"
#include "tekken3_player.h"
#include "tekken3_state.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "TTT1 sounds"
#include "tekken3_log.h"
#include "tekken3_dr_camera.h"

/* A guest (mode 2) or a native fighter on its TTT1 moves (mode 4),
 * tekken3_ttt1_moves: both play their moves' TTT1 sounds. */
extern void __real_func_80040DF4(CPUState *cpu);
extern void __real_func_800757A8(CPUState *cpu);
extern void __real_func_8008D658(CPUState *cpu);
extern void __real_func_8003CB84(CPUState *cpu);

/* LASER_SOUND: the lasers' sound, which TTT1 asks for outside its table
 * (tools/ttt1/sfx.py RAW). NAME_SOUND: the announcer calling the guest's
 * name (tools/ttt1/sfx.py NAME). */
enum { SFX_MARK=0x800, SFX_INDEXES=0x800, LASER_SOUND=1024, NAME_SOUND=1025, LINE_SOUND=1026, COMMON_SOUND=1100, CHANNELS=8, PACK_MAGIC=0x3153554a /* "JUS1" */ };
typedef struct { const unsigned char *pcm; uint32_t frames; } SfxSample;
typedef struct {
    unsigned generation;
    int attempted,loaded;
    unsigned char *pack;
    unsigned count;
    const unsigned char *entries;
} SfxBank;
/* owner: the player whose request started the sound (2: none); only its own stop drops it.
 * slot: the arcade driver's request slot the sound would hold (SLOT_*, below). */
typedef struct { const unsigned char *pcm; uint32_t frames,pos; unsigned index,age,owner,slot; } SfxChannel;
static SfxBank banks[2];
static SfxChannel channels[CHANNELS];
static unsigned started;

static int in_fight(void) { return psx_mod_read_half(TEKKEN3_SCREEN)==TEKKEN3_SCREEN_FIGHT; }

void tekken3_ttt1_sfx_stop(void) { memset(channels,0,sizeof channels); }

/* <prefix>-sfx.jus: header of eight words (magic, version 1, size, count,
 * rate 44100), then count entries of four words (sound index, offset,
 * frames, driver sound ID) in index order, then mono 16-bit PCM. */
/* any_motion: the announcer's name only needs the guest's identity, not its
 * model in place. */
static int load_bank_for(unsigned p,int any_motion) {
    SfxBank *k=&banks[p];
    unsigned generation=tekken3_guest_moves_generation(p);
    if(k->generation!=generation) {
        for(unsigned c=0;c<CHANNELS;c++)
            if(k->pack && channels[c].pcm>=k->pack && channels[c].pcm<k->pack+tekken3_rd32(k->pack+8))
                memset(&channels[c],0,sizeof channels[c]);
        free(k->pack);memset(k,0,sizeof *k);k->generation=generation;
    }
    /* Not (yet) a guest in the fight: a native after a guest keeps that
     * guest's identity, and a failure cached here would stick to the guest. */
    if(!any_motion && !tekken3_ttt1_moves(p))return 0;
    if(k->attempted)return k->loaded;
    k->attempted=1;
    const char *root=tekken3_ttt1_asset_root();
    if(!root)return 0;
    char path[4096];
    if(snprintf(path,sizeof path,"%s/%s-sfx.jus",root,tekken3_guest_moves_prefix_for(p))>=(int)sizeof path)return 0;
    FILE *f=fopen(path,"rb");
    if(!f){LOG_WARNING("%s, no sound pack",tekken3_guest_name_for(p));return 0;}
    unsigned char head[32];
    if(fread(head,1,sizeof head,f)!=sizeof head){fclose(f);return 0;}
    unsigned size=tekken3_rd32(head+8),count=tekken3_rd32(head+12);
    int ok=tekken3_rd32(head)==PACK_MAGIC && tekken3_rd32(head+4)==1 && tekken3_rd32(head+16)==44100 &&
           size>=32 && size<=64u*1024*1024 && count<=SFX_INDEXES && size>=32+count*16;
    unsigned char *data=ok?malloc(size):NULL;
    if(data) {
        memcpy(data,head,sizeof head);
        ok=fread(data+sizeof head,1,size-sizeof head,f)==size-sizeof head && fgetc(f)==EOF;
    }
    fclose(f);
    uint32_t next=32+count*16;
    for(unsigned i=0;ok && data && i<count;i++) {
        const unsigned char *e=data+32+i*16;
        uint32_t index=tekken3_rd32(e),offset=tekken3_rd32(e+4),frames=tekken3_rd32(e+8);
        if(index>=SFX_INDEXES || (i && index<=tekken3_rd32(e-16)) || offset!=next || !frames || frames>(size-offset)/2)ok=0;
        next+=frames*2;
    }
    if(!data || !ok || next!=size) {
        LOG_ERROR("%s, rejected corrupt or incompatible sound pack",tekken3_guest_name_for(p));
        free(data);return 0;
    }
    k->pack=data;k->count=count;k->entries=data+32;
    LOG_INFO("%s, %u TTT1 sounds",tekken3_guest_name_for(p),count);
    return k->loaded=1;
}
static int load_bank(unsigned p){return load_bank_for(p,0);}
static int lookup(unsigned p,unsigned index,SfxSample *s) {
    const SfxBank *k=&banks[p];
    unsigned lo=0,hi=k->count;
    while(lo<hi) {
        unsigned mid=(lo+hi)/2,at=tekken3_rd32(k->entries+mid*16);
        if(at==index){s->pcm=k->pack+tekken3_rd32(k->entries+mid*16+4);s->frames=tekken3_rd32(k->entries+mid*16+8);return 1;}
        if(at<index)lo=mid+1;else hi=mid;
    }
    return 0;
}
static int find(unsigned p,unsigned index,SfxSample *s) {
    return p<2 && load_bank(p) && lookup(p,index,s);
}
/* B230 (GH#289): TTT1's sfx_play (80113C78) gives each side one request
 * slot for its sounds (0x103 / 0x104) and another for category 7, the
 * impacts (0x105 / 0x106); voices have their own. A request replaces what
 * its slot plays: P.Jack's Dark Greeting whirr (0x188C, ~4.3 s, stopped by
 * its script at frame 45) is cut on the arcade by his fall's sound when he
 * is knocked down, or by his next move's swing, and plays out when he is
 * only staggered. A sound of the table started for a player keeps its slot,
 * and the player's next sound of the same slot, TTT1's sample or T3's, cuts
 * it. Lasers, names and DR lines are outside the table: no slot. A DR pack
 * plays DR's sounds, not the arcade driver's: no slot either (design choice). */
enum { SLOT_NONE, SLOT_SOUND, SLOT_IMPACT };
static unsigned slot_of(unsigned p,unsigned index,unsigned group) {
    if(p>1 || !index || index>=LASER_SOUND)return SLOT_NONE;
    return group==7?SLOT_IMPACT:SLOT_SOUND;
}
static int dr_pack(unsigned p){return p<2 && tekken3_player(p)->moves==TEKKEN3_MOVES_DR;}
static void cut_slot(unsigned p,unsigned slot,unsigned command) {
    if(slot==SLOT_NONE)return;
    for(unsigned c=0;c<CHANNELS;c++) {
        if(!channels[c].pcm || channels[c].owner!=p || channels[c].slot!=slot)continue;
        static unsigned said;
        if(said<400){said++;{if(command)LOG_TRACE(TEKKEN3_TRACE_SOUND, "P%u sound %u cut by %04X (same slot)",p+1,channels[c].index,command);
            else LOG_TRACE(TEKKEN3_TRACE_SOUND, "P%u sound %u cut by a hit",p+1,channels[c].index);}}
        memset(&channels[c],0,sizeof channels[c]);
    }
}
static void play_slot(const SfxSample *s,unsigned index,unsigned owner,unsigned slot) {
    /* A free channel, else the one that started first. */
    unsigned pick=0;
    for(unsigned c=0;c<CHANNELS;c++) {
        if(!channels[c].pcm){pick=c;break;}
        if(channels[c].age<channels[pick].age)pick=c;
    }
    channels[pick]=(SfxChannel){s->pcm,s->frames,0,index,++started,owner,slot};
}
static void play(const SfxSample *s,unsigned index,unsigned owner){play_slot(s,index,owner,SLOT_NONE);}

/* A guest in one of its own TTT1 moves (records in guest memory). */
static int guest_move(unsigned p) {
    if(p>1 || !tekken3_ttt1_moves(p))return 0;
    uint32_t record=tekken3_actor_word(p,TEKKEN3_ACTOR_MOVE);
    return record>=0x9f000000u && record<0x9f400000u;
}

/* A TTT1 move that loops on itself with no swing in its sounds list (an
 * idle stance: Yoshimitsu's Flea at rest). Cancel entries are 12 bytes:
 * command, condition, parameter, destination (halfwords); the list ends
 * with its recovery, command 0xC000. */
enum { ACTOR_MOVE_NUMBER=0xa0, CANCEL_END=0xc000, CANCEL_ENTRY=12, CANCEL_MAX=4096 };
static int idle_loop(unsigned p) {
    uint32_t record=tekken3_actor_word(p,TEKKEN3_ACTOR_MOVE);
    uint32_t sounds=psx_mod_read_word(record+28),cancels=psx_mod_read_word(record+12);
    for(unsigned i=0;sounds && i<4;i++) {
        unsigned c=psx_mod_read_half(sounds+i*2);
        if(c==0xffff)break;
        if(c>>12==6)return 0;
    }
    if(!cancels)return 0;
    for(unsigned i=0;i<CANCEL_MAX;i++) {
        uint32_t e=cancels+i*CANCEL_ENTRY;
        if(psx_mod_read_half(e)==CANCEL_END)
            return psx_mod_read_half(e+6)==tekken3_actor_half(p,ACTOR_MOVE_NUMBER);
    }
    return 0;
}

/* 80040DF4(player, event) plays a sound event on T3's sound engine. Every
 * live path ends there: a script or a move's hit list (via 80040DA0, which
 * also records the event for replays: 8003352C, replayed by 80040C20) and
 * the engine's own sounds. */
/* A hit on a metallic fighter: T3's hit handler (80040EA0) answers it with
 * 80041B70 (events 0x705D / 0x7098 / 0x7099, recorded for replays) in place of
 * the limb's impact (80041CB4), when the struck fighter's ID is 16, Gun Jack.
 * TTT1 (801141B0..801141D4, 801148D0) does the same for sound profiles 18,
 * 30 and 35: Gun Jack, Jack-2, P.Jack. A guest has its own ID, so Jack-2 and
 * P.Jack answered with the flesh impact. 80041CB4(attacker) is wrapped to
 * call 80041B70(attacker, victim) when the victim is one of them; the
 * sound it asks for plays TTT1's sample (the victim's pack carries them). */
enum { METAL_HIT_RETURN=0x80041c2c };
extern void __real_func_80041CB4(CPUState *cpu);
extern void func_80041B70(CPUState *cpu);
static int metal_guest(unsigned p) {
    if(p>1 || tekken3_ttt1_player_motion_mode(p)!=2)return 0;
    const char *prefix=tekken3_guest_data_prefix_for(p);
    return prefix && (!strcmp(prefix,"Jack2-TTT1") || !strcmp(prefix,"Pjack-TTT1"));
}
/* B174: Down held at round start, Mokujin's wood and Tetsujin's metal.
 * T3's round start (8002A914) clears mokujin_down_flags (800954A8, one word
 * per player) and, for a fighter whose ID is 15, sets it when Down (0x4000)
 * is held: pad_held 800ADD68 for player 1 (in Tekken Force, mode 8, the pad
 * of force_player_side 800B6BF4), p2_pad_held 800ADD6A for player 2. The
 * hit handler ko_voice_choose (80040EA0) then answers a hit on that fighter
 * with hit_sfx_mokujin (80041C40, table 8001A6F0) and a guard with
 * 0x707A / 0x707B; a hit on Gun Jack (ID 16) with hit_sfx_metal (80041B70:
 * 0x705D, 0x7098 / 0x7099 when hard). TTT1 arcade keeps both tests
 * (80114114, 801141F0) but never writes its flag (80242E7C): the trick is
 * dead there, and Tetsujin (sound profile 17) is in neither list. TTT PS2
 * has it: Down held while the round loads, metal for Tetsujin, wood for
 * Mokujin's other costumes. A guest has its own ID, so T3 never armed it for
 * Tetsujin. Here: the same reading at the same moment for the Tetsujin guest
 * (Kinjin included), and T3's metal (Gun Jack's samples) where T3 gives
 * Mokujin his wood: hits by hit_sfx_metal, guards by 0x705D. */
enum { P2_PAD_HELD=0x800add6au, FORCE_PLAYER_SIDE=0x800b6bf4u,
       GUARD_STRONG_RETURN=0x8004127cu, GUARD_WEAK_RETURN=0x8004129cu, HIT_LIST_RETURN=0x80041364u,
       GUARD_STRONG_RECORD=0x80041270u, GUARD_WEAK_RECORD=0x80041290u, HIT_LIST_RECORD=0x80041358u };
enum { PAD_DOWN=0x4000, METAL_GUARD=0x705d };
static int tetsujin_down[2];
static int tetsujin_guest(unsigned p) {
    if(p>1 || tekken3_ttt1_player_motion_mode(p)!=2)return 0;
    const char *prefix=tekken3_guest_data_prefix_for(p);
    return prefix && !strcmp(prefix,"Tetsujin-TTT1");
}
static int tetsujin_metal(unsigned p){return p<2 && tetsujin_down[p] && tetsujin_guest(p);}
/* TEKKEN3_TETSUJIN_DOWN=<players> (benches, tools/test_b174_tetsujin_metal.py):
 * Down counts as held for those players ("2", "12"); the lite debug server
 * has no pad 2. */
void tekken3_ttt1_sfx_round_start(void) {
    const char *forced=getenv("TEKKEN3_TETSUJIN_DOWN");
    for(unsigned p=0;p<2;p++) {
        tetsujin_down[p]=0;
        if(!tetsujin_guest(p))continue;
        uint32_t pad=P2_PAD_HELD;
        if(!p)pad=tekken3_mode()!=TEKKEN3_MODE_TEKKEN_FORCE || !psx_mod_read_word(FORCE_PLAYER_SIDE)?TEKKEN3_PAD_HELD:P2_PAD_HELD;
        tetsujin_down[p]=(psx_mod_read_half(pad)&PAD_DOWN)!=0 || (forced && strchr(forced,(int)('1'+p)));
        LOG_INFO("P%u Tetsujin round start, Down %s",p+1,
                tetsujin_down[p]?"held: metal sounds":"not held");
    }
}
/* The events kept for the replay: a guard on him is recorded as the metal
 * one; the hit list's own event is dropped when hit_sfx_metal records its
 * own (both from ko_voice_choose, before the sound plays). */
extern void __real_func_8003352C(CPUState *cpu);
void __wrap_func_8003352C(CPUState *cpu) {
    uint32_t ra=cpu->gpr[31];
    unsigned p=cpu->gpr[5]&0xffff,group=(cpu->gpr[6]&0xffff)>>12;
    if((cpu->pc==0 || cpu->pc==0x8003352c) && in_fight() && p<2) {
        if((ra==GUARD_STRONG_RECORD || ra==GUARD_WEAK_RECORD) && tetsujin_metal(p))cpu->gpr[6]=METAL_GUARD;
        else if(ra==HIT_LIST_RECORD && (group==1 || group==7) && tetsujin_metal(p^1)){cpu->pc=ra;return;}
    }
    __real_func_8003352C(cpu);
}
/* B230: a hit interrupts the victim's sound script. 80040EA0 resets it through
 * 80041998 in two places: when the attacker's hit event lands cleanly
 * (return 0x800412AC) and when the fighter is hit this frame (0x800413E0); the
 * third call (0x80041678) is the script's own end. The arcade only drops the
 * script there: a sound it started plays out until the side's next sound
 * replaces it (a stagger alone leaves Dark Greeting's whirr playing 4.3 s).
 * Design choice: a hit on a running script also cuts the sound slot of that
 * fighter and the cry the script started (src/tekken3_ttt1_voices.c), so an
 * interrupted move stops sounding with it. */
extern void __real_func_80041998(CPUState *cpu);
#define RESET_HIT_LANDED 0x800412ACu
#define RESET_HIT_THIS_FRAME 0x800413E0u
#define ACTOR_SOUND_SCRIPT 0x70
void __wrap_func_80041998(CPUState *cpu) {
    uint32_t actor=cpu->gpr[4],ra=cpu->gpr[31];
    unsigned p=(actor-TEKKEN3_ACTOR0)/TEKKEN3_ACTOR_SIZE;
    if((cpu->pc==0 || cpu->pc==0x80041998) && (ra==RESET_HIT_LANDED || ra==RESET_HIT_THIS_FRAME) &&
       in_fight() && p<2 && actor==tekken3_actor(p) && !dr_pack(p) &&
       (int16_t)psx_mod_read_half(actor+ACTOR_SOUND_SCRIPT)!=-1) {
        cut_slot(p,SLOT_SOUND,0);
        tekken3_ttt1_voices_cut_scripted_cry(p);
    }
    __real_func_80041998(cpu);
}
void __wrap_func_80041CB4(CPUState *cpu) {
    uint32_t attacker=cpu->gpr[4];
    unsigned p=(attacker-TEKKEN3_ACTOR0)/TEKKEN3_ACTOR_SIZE;
    if((cpu->pc==0 || cpu->pc==0x80041cb4) && in_fight() && p<2 && attacker==tekken3_actor(p) &&
       (metal_guest(p^1) || tetsujin_metal(p^1))) {
        cpu->gpr[5]=tekken3_actor(p^1);
        cpu->pc=0;
        func_80041B70(cpu);
        return;
    }
    __real_func_80041CB4(cpu);
}
void __wrap_func_80040DF4(CPUState *cpu) {
    unsigned p=cpu->gpr[4]&0xffff,command=cpu->gpr[5]&65535,group=command>>12;
    static int soundlog=-1;
    if(soundlog<0)soundlog=tekken3_trace_on(TEKKEN3_TRACE_SOUND);
    if(soundlog && (cpu->pc==0 || cpu->pc==0x80040df4))
        LOG_TRACE(TEKKEN3_TRACE_SOUND, "P%u event %04X ra=%08X",p+1,command,cpu->gpr[31]);
    if((cpu->pc==0 || cpu->pc==0x80040df4) && (group<2 || group>5) && group<8 && in_fight()) {
        unsigned index=command&(SFX_MARK-1);
        SfxSample s;
        /* B230: this request takes the player's slot (a stop, category 0, is not one). */
        unsigned slot=p<2 && !dr_pack(p)?slot_of(p,index,group):SLOT_NONE;
        if(group)cut_slot(p,slot,command);
        if(command&SFX_MARK) {
            /* Category 0 stops a sound: TTT1 sends it through 801255B0,
             * which rewrites the request slot without its request bit, so
             * the driver drops what that channel plays. Scripts pair them
             * (Jacks' machinery: 0x1891 then 0x0891, 0x188C then 0x008C).
             * Only the sound this player started: two DR characters share
             * their lines' numbers (LINE_SOUND + n), and one's entrance
             * ending stopped the other's line (2026-11-30). */
            if(!group) {
                for(unsigned c=0;c<CHANNELS;c++)
                    if(channels[c].pcm && channels[c].index==index && channels[c].owner==p)
                        memset(&channels[c],0,sizeof channels[c]);
                static unsigned stopped;
                if(stopped<400){stopped++;LOG_TRACE(TEKKEN3_TRACE_SOUND, "P%u stop %04X (index %u)",p+1,command,index);}
                cpu->pc=cpu->gpr[31];return;
            }
            /* A marked TTT1 script sound. A script can make the other
             * fighter sound (a throw's victim): the sound is still in the
             * guest's own pack. */
            /* Two fighters on a DR moveset play their entrances at once,
             * where DR plays them one after the other: their lines would be
             * said over each other, so neither is (design choice,
             * 2026-11-30). */
            if(index>=LINE_SOUND && index<COMMON_SOUND && p<2 && tekken3_dr_entrance(p) && tekken3_dr_entrance(p^1)) {
                static unsigned quiet;
                if(quiet<100){quiet++;LOG_TRACE(TEKKEN3_TRACE_SOUND, "P%u entrance line %04X left out (both on DR)",p+1,command);}
                cpu->pc=cpu->gpr[31];return;
            }
            if(find(p,index,&s) || find(p^1,index,&s)) {
                play_slot(&s,index,p,slot);
                static unsigned logged;
                if(logged<400){logged++;LOG_TRACE(TEKKEN3_TRACE_SOUND, "P%u sound %04X (index %u)",p+1,command,index);}
            }
            cpu->pc=cpu->gpr[31];return;
        }
        /* T3's engine applies TTT1's own rules to a guest's move, with the
         * same numbers (swing 80041B5C, impact 80041F0C, hit list 80041364,
         * guard 8004127C / 8004129C on the defender): TTT1's sample of the
         * same number replaces T3's. The guard sound belongs to the
         * attacker's move. */
        uint32_t ra=cpu->gpr[31];
        /* B174: Tetsujin with Down held. T3's metal plays as for Gun Jack:
         * the answer of hit_sfx_metal, the guard as 0x705D, and an event of
         * the hit list (any but the impacts, which 80041CB4 sends there)
         * becomes hit_sfx_metal(attacker, victim), as T3 does for Gun Jack. */
        if(p<2 && ((ra==METAL_HIT_RETURN && tetsujin_metal(p)) ||
                   ((ra==GUARD_STRONG_RETURN || ra==GUARD_WEAK_RETURN) && tetsujin_metal(p)))) {
            if(ra!=METAL_HIT_RETURN)cpu->gpr[5]=METAL_GUARD;
            static unsigned said;
            if(said<400){said++;LOG_TRACE(TEKKEN3_TRACE_SOUND, "P%u Tetsujin metal %04X (was %04X)",p+1,
                                        (unsigned)cpu->gpr[5]&0xffff,command);}
            __real_func_80040DF4(cpu);return;
        }
        if(p<2 && ra==HIT_LIST_RETURN && (group==1 || group==7) && tetsujin_metal(p^1)) {
            cpu->gpr[4]=tekken3_actor(p);
            cpu->gpr[5]=tekken3_actor(p^1);
            cpu->pc=0;
            func_80041B70(cpu);
            return;
        }
        /* The metallic answer to a hit on Jack-2 / P.Jack (80041B70 above): the
         * victim's own pack holds TTT1's clang. */
        if(ra==METAL_HIT_RETURN && p<2 && metal_guest(p) && find(p,index,&s)) {
            play_slot(&s,index,p,slot);
            static unsigned said;
            if(said<400){said++;LOG_TRACE(TEKKEN3_TRACE_SOUND, "P%u metal hit %04X (TTT1)",p+1,command);}
            cpu->pc=cpu->gpr[31];return;
        }
        /* F35: T3's swing (attack_start_sfx 0x80041B30) is always 0x604A,
         * one frame before the first active one. A DR move names its own
         * (tools/psp/dr_pack.py: DR's whoosh, a punch's or a kick's, as DR
         * plays it), a marked category-6 entry of its record's sounds list,
         * which T3 itself skips. TTT1 moves have none: unchanged. */
        if(command==0x604a && guest_move(p)) {
            uint32_t record=tekken3_actor_word(p,TEKKEN3_ACTOR_MOVE);
            uint32_t list=psx_mod_read_word(record+28);
            for(unsigned i=0;list && i<4;i++) {
                unsigned c=psx_mod_read_half(list+i*2);
                if(c==0xffff)break;
                if((c>>12)==6 && (c&SFX_MARK) && find(p,c&(SFX_MARK-1),&s)) {
                    play(&s,c&(SFX_MARK-1),p);
                    static unsigned said;
                    if(said<400){said++;LOG_TRACE(TEKKEN3_TRACE_SOUND, "P%u swing %04X (DR)",p+1,c);}
                    cpu->pc=cpu->gpr[31];return;
                }
            }
        }
        /* B231 (GH#288), design choice (2026-12-13): no swing for an idle stance that loops
         * on itself. Yoshimitsu's Flea at rest (TTT1 record 0x80053E74) has
         * an active window opening on frame 2 of each 60-frame loop, so the
         * engine swings every second, as TTT1 and T3's own Flea do, while he
         * only sways on his sword. Such a record is told by its recovery (the
         * END entry of its cancel list) naming the move itself and by a
         * sounds list without a swing (category 6), which every TTT1 attack
         * carries, the ones that repeat on themselves too (Xiaoyu's 8461).
         * Entering Flea and every move out of it keep their swing; a replay
         * (80040C20) leaves it out the same way. */
        if(command==0x604a && guest_move(p) && idle_loop(p)) {
            static unsigned said;
            if(said<100){said++;LOG_TRACE(TEKKEN3_TRACE_SOUND, "P%u swing of an idle loop left out",p+1);}
            cpu->pc=cpu->gpr[31];return;
        }
        /* B231: TTT1 plays the swing on the same frame, but draws it
         * (80114F78, table 80011404): 0x6049, 0x6049 or
         * 0x604A by (rand & 0xFF) * 3 >> 8, the short whoosh (0.31 s) two
         * times in three, the long one (0.52 s) once. With T3's fixed 0x604A
         * every swing of a TTT1 move was the long one (measured on the
         * arcade: Yoshimitsu's Flea at rest, one request each 60 frames,
         * driver sounds 0x330 / 0x331). The draw uses its own
         * generator: the game's rand stays untouched. Not reproduced: TTT1's
         * other draw, 0x1083..0x1086 when the swing comes before frame 9 for
         * Nina, Xiaoyu, Julia and Anna (table 800113F8). */
        if(command==0x604a && guest_move(p) && tekken3_player(p)->moves!=TEKKEN3_MOVES_DR) {
            static uint32_t draw=0x2545f491u;
            TEKKEN3_KEEP_HERE("sfx.swing.draw",draw);
            draw=draw*1103515245u+12345u;
            if((((draw>>16)&0xff)*3>>8)<2) {
                SfxSample shorter;
                if(find(p,0x49,&shorter)){command=0x6049;index=0x49;}
            }
        }
        /* Unknown played by the CPU switches under pressure, guarding too. */
        if(ra==0x8004127c || ra==0x8004129c)tekken3_guest_note_guard(p);
        int owner=guest_move(p)?(int)p:
                  ((ra==0x8004127c || ra==0x8004129c) && guest_move(p^1))?(int)(p^1):-1;
        if(owner>=0 && find((unsigned)owner,index,&s)) {
            play_slot(&s,index,p,slot);
            static unsigned logged;
            if(logged<400){logged++;LOG_TRACE(TEKKEN3_TRACE_SOUND, "P%u engine sound %04X (TTT1)",p+1,command);}
            cpu->pc=cpu->gpr[31];return;
        }
    }
    __real_func_80040DF4(cpu);
}

/* 800757A8(player) is T3's announcer calling a fighter's name (Practice at
 * the start of the stage, and its two other callers 8003DC68 / 8003E0E4): it
 * keys on program 0, note 60 of the fighter's own voice bank, whose last
 * sample is the name. A guest is loaded through Jin's bank, so the announcer
 * said "Jin Kazama"; its pack carries the name TTT1's announcer gives it
 * when it is picked. It returns 0 once the name is playing, 1 when there is
 * none (actor+0x14 == 0x22, Eddy's third costume); a guest without a name
 * in its pack stays silent too (Tetsujin before import 23: TTT1 splices its
 * name from three samples, tools/ttt1/sfx.py NAME_RAW). */
/* Set by each name call, cleared once "wins" may follow (8008D658 below);
 * name_guest: the name plays in our mixer, voice 1 keeps what it had. */
static unsigned name_wait;
static int name_guest;
void __wrap_func_800757A8(CPUState *cpu) {
    unsigned p=cpu->gpr[4];
    if(cpu->pc==0 || cpu->pc==0x800757a8){name_wait=1;name_guest=0;}
    /* A native on its TTT1 moves and Devil Jin keep T3's call of their name. */
    if((cpu->pc==0 || cpu->pc==0x800757a8) && p<2 && tekken3_ttt1_player_motion_mode(p)!=4 &&
       !tekken3_devil_jin_player(p) &&
       tekken3_guest_character(tekken3_actor_half(p,TEKKEN3_ACTOR_ID))>=0) {
        SfxSample s;
        int found=load_bank_for(p,1) && lookup(p,NAME_SOUND,&s);
        if(found){play(&s,NAME_SOUND,2);name_guest=1;}
        LOG_INFO("%s, P%u announced name%s",tekken3_guest_name_for(p),p+1,found?"":" (none in its pack)");
        cpu->gpr[2]=!found;
        cpu->pc=cpu->gpr[31];return;
    }
    __real_func_800757A8(cpu);
}

/* A Team Battle winner is announced as "<name> wins": 8003E0E4 calls the
 * name (800757A8, voice 1), then 8006F1D4 starts a task (80074494) that
 * waits while SpuGetKeyStatus(voice 1) (8008D658, a0 = 2, returning to
 * 800744AC) gives 1, keyed on with its envelope up, then says "wins"
 * (0x86DA) on the same voice. The emulated SPU only moves the envelope
 * when it renders, between frames: the task's first check still read 0
 * and got 3, "wins" came at once and cut a native's name. A guest's name
 * plays in our mixer, not on voice 1: "wins" came over it, or never came
 * while voice 1 still played the K.O.'s sound. The task now hears voice 1
 * busy while a guest's name plays and free after it, and reads a native's
 * 3 as still starting for the few frames before its envelope is up. */
/* SURVIVAL RESULTS (state 14) announces the player's fighter the same way,
 * from 80075864 (returning to 800758B4), which says "wins" once voice 1 is
 * free: a guest's name now plays there too and waits the same, and so
 * does a native's. */
enum { WINS_TASK_RETURN=0x800744acu, RESULTS_WINS_RETURN=0x800758b4u };
enum { NAME_START_CHECKS=4 };
/* Frames seen by the round's end (8003CB84 below), the last one on which
 * the task checked voice 1, and the frames "wins" still plays. */
static unsigned round_frames,wins_checked,wins_left;
static int wins_task;
enum { WINS_FRAMES=45 };
void __wrap_func_8008D658(CPUState *cpu) {
    if((cpu->pc==0 || cpu->pc==0x8008d658) && cpu->gpr[31]==RESULTS_WINS_RETURN && cpu->gpr[4]==2 && name_wait && name_guest) {
        cpu->gpr[2]=0;
        for(unsigned c=0;c<CHANNELS;c++)
            if(channels[c].pcm && channels[c].index==NAME_SOUND && channels[c].pos<channels[c].frames)cpu->gpr[2]=1;
        static unsigned checks;
        checks++;
        if(!cpu->gpr[2]){name_wait=0;LOG_AS(INFO, "SURVIVAL RESULTS", "guest's name over after %u checks, \"wins\" may follow",checks);checks=0;}
        cpu->pc=cpu->gpr[31];return;
    }
    /* A native's name (on its T3 or TTT1 moves) plays on voice 1: its only
     * check, the frame after the name, read 3 and "wins" came 16 frames in,
     * over "Gun-" (B82). A 3 reads as still starting, as for the Team
     * Battle task, until the envelope is up (name_wait past the checks). */
    if((cpu->pc==0 || cpu->pc==0x8008d658) && cpu->gpr[31]==RESULTS_WINS_RETURN && cpu->gpr[4]==2 && name_wait) {
        static unsigned checks;
        __real_func_8008D658(cpu);
        checks++;
        if(cpu->gpr[2]==3 && name_wait<=NAME_START_CHECKS){name_wait++;cpu->gpr[2]=1;}
        else if(cpu->gpr[2]==1)name_wait=NAME_START_CHECKS+1;
        else {name_wait=0;LOG_AS(INFO, "SURVIVAL RESULTS", "native's name over after %u checks, \"wins\" may follow",checks);checks=0;}
        return;
    }
    if((cpu->pc==0 || cpu->pc==0x8008d658) && cpu->gpr[31]==WINS_TASK_RETURN && cpu->gpr[4]==2) {
        if(name_wait && name_guest) {
            cpu->gpr[2]=0;
            for(unsigned c=0;c<CHANNELS;c++)
                if(channels[c].pcm && channels[c].index==NAME_SOUND && channels[c].pos<channels[c].frames)cpu->gpr[2]=1;
            if(!cpu->gpr[2])name_wait=0;
            cpu->pc=cpu->gpr[31];
        } else {
            __real_func_8008D658(cpu);
            if(name_wait) {
                if(cpu->gpr[2]==3 && name_wait<=NAME_START_CHECKS){name_wait++;cpu->gpr[2]=1;}
                else name_wait=0;
            }
        }
        wins_task=1;wins_checked=round_frames;
        if(cpu->gpr[2]!=1)wins_left=WINS_FRAMES;       /* the task says "wins" now */
        return;
    }
    __real_func_8008D658(cpu);
}

/* 8003CB84 runs the end of a round (sub-state 0x80096F2C, frames in
 * 0x80096F30). In sub-state 6 the winner holds its pose and is announced,
 * then the game moves on: to the next round ~190 frames
 * after the name, but to the next fight's loading ~60 frames after it,
 * which clears the task list. A name longer than that (Wang, Bruce, Lee,
 * Baek, Michelle, Jun, some natives) lost its "wins", and a guest's name
 * was cut where our mixer stops outside the fight. The frame on which the
 * game would move on (below, as 8003D27C..8003D3A4 decide it) is skipped
 * while the task waits or "wins" plays: the poses hold, for 150 frames at
 * most. 8002AE58, its caller, reads its result from memory, not from v0. */
enum { ROUND_END=0x80096f2cu, ROUND_END_FRAMES=0x80096f30u, ROUND_KIND=0x8009546cu,
       POSE_OVER=0x8009e5f8u };
enum { ROUND_END_POSE=6, HOLD_MAX=150 };
/* A fighter is done when down (actor+72 <= 0) or at the end of its pose
 * (its frame at its animation's length - 1), flags 0x8009E5F8 + 4 * p. */
static int pose_over(unsigned p) {
    uint32_t actor=tekken3_actor(p);
    return psx_mod_read_word(POSE_OVER+p*4) || (int16_t)psx_mod_read_half(actor+72)<=0 ||
           (int16_t)psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME)>=
           (int)psx_mod_read_byte(psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE)+24)-1;
}
/* Sub-state 6 ends after 75 frames (kind 2), after 60 (kinds 6 and 7, the
 * fight's last round; 240 in mode 7), once both fighters are done (kind 5
 * only), and in any kind when its timeout (0x80096F38, 300 frames, lowered
 * each frame) runs out; Start too (the game's code at 0x8003CAF0, case 6:
 * the other kinds have no rule of their own). The frame count is raised
 * before the test. */
enum { ROUND_END_TIMEOUT=0x80096f38 };
static int round_end_moves_on(void) {
    unsigned kind=psx_mod_read_word(ROUND_KIND),next=psx_mod_read_word(ROUND_END_FRAMES)+1;
    if((int32_t)psx_mod_read_word(ROUND_END_TIMEOUT)<=1)return 1;
    if(kind==2)return next==75;
    if(kind==6 || kind==7)return next==(tekken3_mode()==TEKKEN3_MODE_TEKKEN_BALL?240u:60u);
    return kind==5 && pose_over(0) && pose_over(1);
}
/* A DR character's win pose is played whole (tools/psp/dr_pack.py CEREMONY_WHOLE: a win pose of
 * 404 frames on two records, its line to the end): the frame the game would move on is skipped while
 * it goes on, in the fight's last round too (60 frames otherwise), POSE_HOLD_MAX frames at most. Near
 * its end the game moves on (its timeout set to run out): the screen cut a few frames after the pose's
 * last frame, and the stance it went to showed (2026-10-30). */
enum { POSE_HOLD_MAX=420 };
/* B225 (GH#284): in Team Battle (kind 5) the round's end moves on once each fighter is down or on
 * the last frame of its win pose (8003D27C..8003D3A4, flags POSE_OVER). That frame is the one the
 * "wins" hold above skips: the winner's pose then went on to the move its end names (the stance,
 * TTT1 and T3 records alike) and the game waited for the stance's last frame, up to a second of
 * guard on screen. Now the winner, on the last frame of the record its win pose started (actor +0xA0
 * in 0xD67..0xD6A; the move its end names is queued after this function, on the same frame, and
 * taken on the next one), stays there: its impact freeze (actor +0x76) is kept up, so
 * fighter_move_advance steps neither its frame nor its move, and it counts as done. The game moves on
 * when "wins" ends, on the pose's last frame. A DR pack's pose keeps its own rule above. */
/* Sub-state 6 writes 2 there on each frame it runs: the pose blender (anim_blend_update 8003C258) leaves
 * the fighters' poses alone. On a frame the "wins" hold skips, it is written here: unwritten, the blender
 * mixed the kept pose towards the stance its end names, a different pose on each frame (B225). */
enum { POSE_BLEND_HOLD=0x800a8d6cu };
enum { ACTOR_END_POSE=0x48, ACTOR_MOVE_NO=0xa0, ACTOR_HIT_FREEZE=0x76, WIN_POSE_FIRST=0xd67, WIN_POSE_LAST=0xd6a };
/* R652: the knock-out of a fighter on a DR moveset lasts as in DR. Sub-state 2 shows the fall for 90 frames
 * after the blow, then the replay starts; DR shows 120 (measured on a round of DR). DR's falls take 80 frames
 * and go on to a clip of 70, the beaten fighter face down holding his belly, of which 90 frames left ten. The
 * count of the frames is held KO_MORE frames before its last ones, once per round's end; Tekken Ball and
 * Tekken Force have an end of their own. */
enum { ROUND_END_KO=2, KO_HELD_AT=88, KO_MORE=30, ACTOR_LIFE=0x3f4 };
static int dr_knocked_out(unsigned p) {
    return tekken3_ttt1_moves(p) && tekken3_player(p)->kept_dr && (int32_t)tekken3_actor_word(p,ACTOR_LIFE)<=0;
}
static void dr_knock_out_hold(void) {
    static unsigned more;
    TEKKEN3_KEEP_HERE("sfx.knock_out.more",more);
    unsigned mode=tekken3_mode();
    if(psx_mod_read_word(ROUND_END)!=ROUND_END_KO){more=0;return;}
    if(more>=KO_MORE || psx_mod_read_word(ROUND_END_FRAMES)!=KO_HELD_AT)return;
    if(mode==TEKKEN3_MODE_TEKKEN_BALL || mode==TEKKEN3_MODE_TEKKEN_FORCE)return;
    if(!dr_knocked_out(0) && !dr_knocked_out(1))return;
    more++;psx_mod_write_word(ROUND_END_FRAMES,KO_HELD_AT-1);
}
static void win_pose_keep(unsigned p,uint32_t *pose,int *kept) {
    uint32_t actor=tekken3_actor(p),record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);
    unsigned alias=psx_mod_read_half(actor+ACTOR_MOVE_NO);
    if((int16_t)psx_mod_read_half(actor+ACTOR_END_POSE)<=0 || tekken3_dr_win_posing(p))return;
    if(alias>=WIN_POSE_FIRST && alias<=WIN_POSE_LAST)*pose=record;
    if(!*pose || record!=*pose ||
       (int16_t)psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME)<(int)psx_mod_read_byte(record+24)-1)return;
    psx_mod_write_half(actor+ACTOR_HIT_FREEZE,2);
    psx_mod_write_word(POSE_OVER+p*4,1);
    if(!*kept)LOG_AS(INFO, "Team Battle", "P%u's win pose kept on its last frame %u (move 0x%x)",
                      p+1,psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME),alias);
    *kept=1;
}
void __wrap_func_8003CB84(CPUState *cpu) {
    static unsigned held,posed;
    static uint32_t pose[2];
    static int kept[2];
    TEKKEN3_KEEP_HERE("sfx.round_end.held",held); TEKKEN3_KEEP_HERE("sfx.round_end.posed",posed);
    TEKKEN3_KEEP_HERE("sfx.round_end.pose",pose); TEKKEN3_KEEP_HERE("sfx.round_end.kept",kept);
    if(cpu->pc==0 || cpu->pc==0x8003cb84) {
        dr_knock_out_hold();
        if(psx_mod_read_word(ROUND_END)!=ROUND_END_POSE) {
            posed=0;pose[0]=pose[1]=0;kept[0]=kept[1]=0;
            tekken3_dr_win_pair_reset();
        }
        else if(tekken3_mode()==TEKKEN3_MODE_TEAM_BATTLE && psx_mod_read_word(ROUND_KIND)==5)
            for(unsigned p=0;p<2;p++)win_pose_keep(p,&pose[p],&kept[p]);
        if(psx_mod_read_word(ROUND_END)==ROUND_END_POSE) {
            tekken3_dr_win_pair(cpu);   /* a DR win pose that takes the loser with it (Devil Jin lifting it) */
            int a=tekken3_dr_win_posing(0),b=tekken3_dr_win_posing(1);
            if((a==1 || b==1) && round_end_moves_on() && posed<POSE_HOLD_MAX) {
                posed++;
                cpu->pc=cpu->gpr[31];return;
            }
            if((a==2 || b==2) && a!=1 && b!=1 && (int32_t)psx_mod_read_word(ROUND_END_TIMEOUT)>1)
                psx_mod_write_word(ROUND_END_TIMEOUT,1);
        }
        round_frames++;
        int waiting=wins_task && round_frames-wins_checked<=2;
        if(!waiting)wins_task=0;
        if(wins_left && !waiting)wins_left--;
        if(!waiting && !wins_left)held=0;
        else if(psx_mod_read_word(ROUND_END)==ROUND_END_POSE && round_end_moves_on() && held<HOLD_MAX) {
            if(!held++)LOG_AS(INFO, "Round's end", "held while \"wins\" plays (P1 move 0x%x frame %u, P2 move 0x%x frame %u)",
                               psx_mod_read_half(tekken3_actor(0)+ACTOR_MOVE_NO),psx_mod_read_half(tekken3_actor(0)+TEKKEN3_ACTOR_FRAME),
                               psx_mod_read_half(tekken3_actor(1)+ACTOR_MOVE_NO),psx_mod_read_half(tekken3_actor(1)+TEKKEN3_ACTOR_FRAME));
            psx_mod_write_word(POSE_BLEND_HOLD,2);
            cpu->pc=cpu->gpr[31];return;
        }
    }
    __real_func_8003CB84(cpu);
}

/* The lasers' own sound: 80116EA4 asks for it when the beam starts
 * (80116F8C), on the frame the move's active window opens (record+45, frame
 * actor+0x58, as for the beam), whatever the beam type. */
void tekken3_ttt1_sfx_tick(void) {
    static uint32_t last_record[2];
    TEKKEN3_KEEP_HERE("sfx.tick.last_record",last_record);
    static unsigned last_frame[2];
    TEKKEN3_KEEP_HERE("sfx.tick.last_frame",last_frame);
    if(!in_fight())return;
    for(unsigned p=0;p<2;p++) {
        if(!guest_move(p))continue;
        uint32_t actor=tekken3_actor(p),record=psx_mod_read_word(actor+TEKKEN3_ACTOR_MOVE);
        unsigned frame=psx_mod_read_half(actor+TEKKEN3_ACTOR_FRAME);
        if(record==last_record[p] && frame==last_frame[p])continue;
        last_record[p]=record;last_frame[p]=frame;
        unsigned start=(unsigned)tekken3_ttt1_laser_record(p,record);
        SfxSample s;
        if(start && frame==start && find(p,LASER_SOUND,&s)) {
            play(&s,LASER_SOUND,p);
            static unsigned said;
            if(said<100){said++;LOG_TRACE(TEKKEN3_TRACE_SOUND, "P%u laser sound",p+1);}
        }
    }
}

/* Called by the voices' spu_render wrapper: out is the stereo output about
 * to be queued; gain as for the voices (host SFX volume, 0..100). */
void tekken3_ttt1_sfx_mix(int16_t *out,int frames,int audible,const int16_t main_volume[2],int gain) {
    /* SURVIVAL RESULTS (state 14) announces the fighter: a guest's name. */
    if(!in_fight() && psx_mod_read_half(TEKKEN3_SCREEN)!=TEKKEN3_SCREEN_SURVIVAL_RESULTS){tekken3_ttt1_sfx_stop();return;}
    static int boost=-1;
    if(boost<0) {
        const char *v=getenv("TEKKEN3_TTT1_SFX_VOLUME");
        boost=v?atoi(v):200;
        if(boost<0)boost=0;
        if(boost>800)boost=800;
    }
    for(unsigned c=0;c<CHANNELS;c++) {
        SfxChannel *ch=&channels[c];
        if(!ch->pcm)continue;
        for(int f=0;f<frames && ch->pos<ch->frames;f++,ch->pos++) {
            const unsigned char *q=ch->pcm+ch->pos*2;
            int32_t value=(int16_t)(q[0]|(unsigned)q[1]<<8);
            /* The pack holds the arcade driver's level relative to the
             * voices; against T3's own sounds it plays quiet, so it gets a
             * boost (TEKKEN3_TTT1_SFX_VOLUME, percent, default 200). */
            value=value*gain/100*boost/100;
            if(!audible)value=0;
            for(unsigned k=0;k<2;k++) {
                int32_t mixed=(int32_t)out[f*2+k]+value*main_volume[k]/32768;
                out[f*2+k]=(int16_t)(mixed>32767?32767:mixed< -32768?-32768:mixed);
            }
        }
        if(ch->pos>=ch->frames)memset(ch,0,sizeof *ch);
    }
}
/* What this module keeps in save states (tekken3_state.h). */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(sfx,tetsujin_down); TEKKEN3_KEEP(sfx,name_wait); TEKKEN3_KEEP(sfx,name_guest);
    TEKKEN3_KEEP(sfx,round_frames); TEKKEN3_KEEP(sfx,wins_checked); TEKKEN3_KEEP(sfx,wins_left);
    TEKKEN3_KEEP(sfx,wins_task);
    for(unsigned p=0;p<2;p++)tekken3_state_stale(&banks[p].generation);
}
