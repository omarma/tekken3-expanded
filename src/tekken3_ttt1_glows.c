/* The effects of the game that follow a grafted model: Yoshimitsu's sword glow on a
 * TTT1 model (B156), the Supercharge's glows on the model's own limbs (B66), red on a
 * Dark Resurrection moveset, and their sparks (B150). */
#include "tekken3_game.h"
#include "tekken3_t3_roster.h"
#include "tekken3_ttt1_mod_internal.h"
#include "tekken3_cine.h"
#include "mod_plugins.h"
#include "tekken3_state.h"

/* Yoshimitsu's sword glow (0x8003172C: actor +0x18 == 4, or Mokujin on
 * his moves) follows the native ID, which an Embu guest keeps: none for a
 * guest. Nor for an actor a cinematic's camera is in or past (its points
 * would project from behind the camera across the screen). */
/* A native on its TTT1 model (F32 E4) keeps the glow, on the cabinet's 4 points in its bone 10
 * (TTT1 80102AF0: 0x80193A44 for Yoshimitsu's costumes, 0x80193A64 for Mokujin's), in place of
 * the PS1 ones (0x8009577C) for the call. The PS1 points turned into the TTT1 bone (basis 2:
 * y -> -z) land on Mokujin's; Yoshimitsu's own blade is shorter at the hilt. */
enum { SWORD_GLOW_POINTS=0x8009577c };
static const int16_t ttt1_sword_points[2][4][3]={
    {{70,0,150},{40,0,500},{40,0,650},{-50,0,950}},      /* Yoshimitsu */
    {{90,0,130},{50,0,550},{30,0,720},{-3,0,950}}};      /* Mokujin on his moves */
/* B156 (GH#203): the glow's colour. Tekken 3 picks it from the PS1 model (sword_glow_prims_init
 * 0x800313C8: model 8 green, 9 red, else orange; the costume slot, the nameplate's), so on his
 * TTT1 model Yoshimitsu took the slot's glow, not the costume's (the clash fix gives the second
 * side the other slot). The cabinet decides it from the costume: only the costumes whose slot
 * gets bit 8 of +0x1268 (set_accessory_flags, TTT1's code at 0x80163554: slots 8, 9, 0x4F) have
 * a glow (sword_glow_init 0x80102AF0, sword_glow_draw), coloured by the slot (8 green, 9 red,
 * 0x4F blue). LP (78, the gold armour) has none; LK (79) blue, RP (8) green, RK (9) red. Its two
 * buffers' colours (dim, bright) on the 10 quads of each of the player's two (sword_glow_prims
 * 0x8009BC88 + 8 * player; Tekken 3's buffer 0 is the bright one), on the corners Tekken 3 lit
 * (the others black). Returns 0 for a costume without a glow. */
enum { SWORD_GLOW_PRIMS=0x8009bc88u };
enum { YOSHIMITSU_ID=4 };
static int sword_glow_costume_colour(unsigned player,unsigned variant) {
    static const uint8_t ttt1[4][2][3]={
        {{0}},                                  /* LP, slot 78: no glow */
        {{0x00,0x10,0x50},{0x00,0x14,0xa0}},    /* LK, slot 79: blue */
        {{0x10,0x28,0x00},{0x20,0x40,0x00}},    /* RP, slot 8: green */
        {{0x40,0x20,0x00},{0x60,0x28,0x00}}};   /* RK, slot 9: red */
    if(variant<1 || variant>3)return 0;
    const uint8_t (*c)[3]=ttt1[variant];
    for(unsigned b=0;b<2;b++) {
        uint32_t prim=psx_mod_read_word(SWORD_GLOW_PRIMS+player*8+b*4);
        if((prim>>24)!=0x80)continue;
        const uint8_t *rgb=c[b^1];
        for(unsigned q=0;q<10;q++,prim+=0x34)
            for(unsigned k=0;k<4;k++) {
                uint32_t at=prim+4+k*12,w=psx_mod_read_word(at);
                if(w&0xffffff)psx_mod_write_word(at,(w&0xff000000)|rgb[0]|(uint32_t)rgb[1]<<8|(uint32_t)rgb[2]<<16);
            }
    }
    return 1;
}
extern void __real_func_8003172C(CPUState *cpu);
void __wrap_func_8003172C(CPUState *cpu) {
    /* The points of the actor that draws, written as it enters and left there: the call may
     * stop at a slice and go on later from a continuation, which reads them then. The PS1
     * points are kept the first time and put back for any other actor. */
    static uint32_t stock[8];
    TEKKEN3_KEEP_HERE("glows.sword.stock",stock);
    static int kept,changed;
    TEKKEN3_KEEP_HERE("glows.sword.changed",changed);
    TEKKEN3_KEEP_HERE("glows.sword.kept",kept);
    /* Not on the cinematic engine's extra actors: the glow's packets are the
     * player's (0x8009BC88), linked twice they would loop. */
    extern int tekken3_cine_actor_drawing;
    if((cpu->pc==0 || cpu->pc==0x8003172c) && tekken3_cine_actor_drawing) { cpu->pc=cpu->gpr[31];return; }
    if(cpu->pc==0 || cpu->pc==0x8003172c) {
        int ttt1=0;
        for(unsigned p=0;p<2;p++)if(cpu->gpr[4]==tekken3_actor(p) && tekken3_ttt1_guest_skeleton(p)) {
            if(tekken3_f32_native_drawn(p) && !tekken3_cine_actor_near(cpu->gpr[4])) {
                ttt1=1;
                if(psx_mod_read_half(cpu->gpr[4]+0x18)==YOSHIMITSU_ID &&
                   !sword_glow_costume_colour(p,tekken3_ttt1_models[p].costume)) { cpu->pc=cpu->gpr[31];return; }
                break;
            }
            cpu->pc=cpu->gpr[31];return;
        }
        if(ttt1) {
            const int16_t (*pt)[3]=ttt1_sword_points[psx_mod_read_half(cpu->gpr[4]+0x18)==TEKKEN3_T3_MOKUJIN];
            if(!kept) { for(unsigned i=0;i<8;i++)stock[i]=psx_mod_read_word(SWORD_GLOW_POINTS+i*4); kept=1; }
            for(unsigned i=0;i<4;i++) {
                psx_mod_write_word(SWORD_GLOW_POINTS+i*8,(uint16_t)pt[i][0]|(uint32_t)(uint16_t)pt[i][1]<<16);
                psx_mod_write_word(SWORD_GLOW_POINTS+i*8+4,(uint16_t)pt[i][2]);
            }
            changed=1;
        } else if(changed) {
            for(unsigned i=0;i<8;i++)psx_mod_write_word(SWORD_GLOW_POINTS+i*4,stock[i]);
            changed=0;
        }
        if(tekken3_cine_actor_near(cpu->gpr[4])) { cpu->pc=cpu->gpr[31];return; }
    }
    __real_func_8003172C(cpu);
}
/* The Supercharge's glows (0x800707F4, an effect on limb 6 or 10) sit on the
 * fist: the hand bone plus a vector of the 21-entry table 0x80025334 + 16 x
 * the actor's ID (+0x18), turned by the hand's matrix. A guest's ID (23 on)
 * read past it, a different stray vector for each guest (B66, GH#123). TTT1
 * does the same (80157650) with its own table, 80023084 + 16 x the fighter's
 * body code: (80, 0, 0) on both hands for every guest's body but Roger and
 * Alex (17: 58), Tetsujin (15) and Unknown (33: 90). On the continuations
 * after the turn (0x800708F0 bone 6, 0x800709B4 bone 10: actor in s0, the
 * turned vector at sp + 0x10), a guest's is replaced by TTT1's, turned as
 * 0x80081FD8 does it (GTE rtv0, sf = 1). The reach comes with the guest's
 * engine data (tekken3_guest_fist_reach). */
extern void __real_func_800707F4(CPUState *cpu);
/* A fighter on a Dark Resurrection moveset (pack prefix <Name>-DR) charges in red, as Tekken 5's ki
 * (review of 2026-11-07: Jin's Power Stance lit Tekken 3's blue fists). The glow
 * (fx_type3_init, the game's code at 0x8006F558) is two textured, additive POLY_FT4 at +0x50 and +0x78,
 * their colour 0x80 0x80 0x80 (the texture as it is, a blue ramp of CLUTs); on entry (a0 = the
 * effect, its limb | player << 15 at +0x40) both take a red one. */
static int dr_moveset(unsigned p) {
    return p<2 && tekken3_player(p)->kept_dr;
}
static const uint8_t DR_KI[3]={0xff,0x30,0x18};
static void dr_ki_tint(uint32_t fx) {
    for(unsigned i=0;i<2;i++)
        for(unsigned c=0;c<3;c++)psx_mod_write_byte(fx+0x50+i*0x28+4+c,DR_KI[c]);
}
/* The glow's small sparks (B150: Jin's Power Stance threw Tekken 3's blue ones around his red
 * fists). fx_type3_follow_limb (0x800707F4) spawns, at the fist, a rising spark (type 4) while the
 * limb is active and a falling one (type 5) at random: fx_alloc puts each at the head of the active
 * list (0x800A0988), fx_type4_init / fx_type5_init give their two POLY_FT4 the colour 0x80 on the
 * glow's blue ramp of CLUTs. They are spawned nowhere else. The recompiled function returns to the
 * dispatcher at each of its calls and comes back here on the continuation, so fx_alloc runs between
 * two calls of this wrapper and the record gets its type in the next one: after each call, the records
 * at the head of the list down to the head the previous call left are the ones just spawned, marked
 * for a DR glow (cleared for a Tekken 3 one). Their step (fx_type4_step 0x80070E08, fx_type5_step
 * 0x80071110: every frame from the first, after the init, before the draw) gives them the glow's
 * red. The light the glow casts on the models (hit_light_set 0x80039F0C with 0x80025330, every other
 * frame or so) takes the red too: the colour is changed when the call goes to hit_light_set and put
 * back on the continuation. */
enum { FX_SPARK_LIGHT=0x80025330u, HIT_LIGHT_SET=0x80039f0cu };
enum { FX_OBJ=0xa0, DR_SPARK_MARKS=128 };
static uint32_t dr_spark_mark[DR_SPARK_MARKS],glow_head;
static uint8_t spark_light[3];static int glow_dr,spark_light_held;
static unsigned dr_spark_slot(uint32_t fx) { return ((fx&0x1fffff)/FX_OBJ)%DR_SPARK_MARKS; }
static void glow_follow_limb(CPUState *cpu);
void __wrap_func_800707F4(CPUState *cpu) {
    if(cpu->pc==0 || cpu->pc==0x800707f4)
        glow_dr=dr_moveset((psx_mod_read_word(cpu->gpr[4]+0x40)>>15)&1);
    if(spark_light_held) {
        for(unsigned c=0;c<3;c++)psx_mod_write_byte(FX_SPARK_LIGHT+c,spark_light[c]);
        spark_light_held=0;
    }
    glow_follow_limb(cpu);
    uint32_t fx=psx_mod_read_word(TEKKEN3_FX_ACTIVE);
    for(unsigned n=0;n<8 && fx!=glow_head && fx!=TEKKEN3_FX_ACTIVE && (fx>>24)==0x80;n++) {
        unsigned type=psx_mod_read_byte(fx+0x0c);
        if((type==4 || type==5) && !psx_mod_read_byte(fx+0x0e))dr_spark_mark[dr_spark_slot(fx)]=glow_dr?fx:0;
        fx=psx_mod_read_word(fx);
    }
    glow_head=psx_mod_read_word(TEKKEN3_FX_ACTIVE);
    if(glow_dr && cpu->pc==HIT_LIGHT_SET && cpu->gpr[5]==FX_SPARK_LIGHT) {
        for(unsigned c=0;c<3;c++) { spark_light[c]=psx_mod_read_byte(FX_SPARK_LIGHT+c); psx_mod_write_byte(FX_SPARK_LIGHT+c,DR_KI[c]); }
        spark_light_held=1;
    }
}
/* The ramp (fx_clut_ramp 0x800A8D00, 16 CLUTs of row 509) goes from white through cyan to blue and
 * black. The glow walks its 8 white ones ((k / 2) & 7), which the red colour turns into the fist's
 * red; the sparks walk all 16 (type 4: counter +0x44, 16 frames; type 5: counter +0x40 / 2, 32
 * frames), and red on cyan or blue is a dark teal. A DR spark walks the 8 white ones over its life,
 * written after the step (which wrote its own CLUT in the polygon of the frame buffer being built). */
enum { FX_CLUT_RAMP=0x800a8d00, FX_OT_BUFFER=TEKKEN3_DRAW_BUFFER };
static uint32_t dr_spark(CPUState *cpu,uint32_t entry) {
    if(cpu->pc!=0 && cpu->pc!=entry)return 0;
    uint32_t fx=cpu->gpr[4];
    if(dr_spark_mark[dr_spark_slot(fx)]!=fx)return 0;
    unsigned type=psx_mod_read_byte(fx+0x0c);
    if(type!=4 && type!=5) { dr_spark_mark[dr_spark_slot(fx)]=0; return 0; }
    return fx;
}
static void dr_spark_ramp(uint32_t fx,unsigned type) {
    if(psx_mod_read_byte(fx+0x0c)!=type)return;
    int32_t n=(int32_t)psx_mod_read_word(fx+(type==4?0x44:0x40)),life=type==4?16:32;
    if(n<0 || n>=life)return;                         /* fx_end has freed it */
    dr_ki_tint(fx);
    uint16_t clut=psx_mod_read_half(FX_CLUT_RAMP+(uint32_t)(n*8/life)*4);
    psx_mod_write_half(fx+psx_mod_read_word(FX_OT_BUFFER)*0x28+0x5e,clut);
}
extern void __real_func_80070E08(CPUState *cpu);
void __wrap_func_80070E08(CPUState *cpu) {
    uint32_t fx=dr_spark(cpu,0x80070e08);
    __real_func_80070E08(cpu);
    if(fx)dr_spark_ramp(fx,4);
}
extern void __real_func_80071110(CPUState *cpu);
void __wrap_func_80071110(CPUState *cpu) {
    uint32_t fx=dr_spark(cpu,0x80071110);
    __real_func_80071110(cpu);
    if(fx)dr_spark_ramp(fx,5);
}
static void glow_follow_limb(CPUState *cpu) {
    if(cpu->pc==0 || cpu->pc==0x800707f4) {
        uint32_t fx=cpu->gpr[4];
        if(glow_dr)dr_ki_tint(fx);
    }
    /* True Ogre's bone 6 glow takes its own branch: bone 19's matrix (actor +0xE00), turned
     * vector on the continuation 0x80070950. TTT1 (80157650): (300, 0, 25) on bone 19 and
     * (350, 0, 0) on bone 10, where T3 has (300, 0, -300) and (180, 0, 300). */
    if((cpu->pc==0x80070950 || cpu->pc==0x800709b4) &&
       (cpu->gpr[16]==TEKKEN3_ACTOR0 || cpu->gpr[16]==TEKKEN3_ACTOR1) && psx_mod_read_half(cpu->gpr[16]+TEKKEN3_ACTOR_ID)==TEKKEN3_T3_TRUE_OGRE &&
       tekken3_ttt1_native_model_player(cpu->gpr[16]!=TEKKEN3_ACTOR0)) {
        int bone10=cpu->pc==0x800709b4;
        const int32_t v[3]={bone10?350:300,0,bone10?0:25};
        uint32_t m=cpu->gpr[16]+0x8f4+(bone10?10:19)*68;
        for(unsigned i=0;i<3;i++) {
            int32_t r=0;
            for(unsigned j=0;j<3;j++)r+=(int16_t)psx_mod_read_half(m+(i*3+j)*2)*v[j];
            psx_mod_write_word(cpu->gpr[29]+0x10+i*4,(uint32_t)(r>>12));
        }
        __real_func_800707F4(cpu);
        return;
    }
    if(cpu->pc==0x800708f0 || cpu->pc==0x800709b4) {
        uint32_t actor=cpu->gpr[16];
        const char *key=actor==TEKKEN3_ACTOR0 || actor==TEKKEN3_ACTOR1?tekken3_guest_key(psx_mod_read_half(actor+TEKKEN3_ACTOR_ID)):NULL;
        if(key) {
            uint32_t m=actor+0x8f4+(cpu->pc==0x800708f0?6:10)*68;
            int32_t reach=tekken3_guest_fist_reach(psx_mod_read_half(actor+TEKKEN3_ACTOR_ID));
            for(unsigned i=0;i<3;i++)
                psx_mod_write_word(cpu->gpr[29]+0x10+i*4,(uint32_t)((int16_t)psx_mod_read_half(m+i*6)*reach>>12));
        }
        /* A native on its TTT1 model (F32 E4): the T3 and TTT1 tables agree (x only, bones 6 and 10
         * keep x in basis 2), but for Kuma: T3 (280, 0, 0), TTT1 (140, -/+50, 80) on bone 6 / 10. */
        else if((actor==TEKKEN3_ACTOR0 || actor==TEKKEN3_ACTOR1) && psx_mod_read_half(actor+TEKKEN3_ACTOR_ID)==TEKKEN3_T3_KUMA &&
                tekken3_ttt1_native_model_player(actor!=TEKKEN3_ACTOR0)) {
            int bone10=cpu->pc==0x800709b4;
            const int32_t v[3]={140,bone10?50:-50,80};
            uint32_t m=actor+0x8f4+(bone10?10:6)*68;
            for(unsigned i=0;i<3;i++) {
                int32_t r=0;
                for(unsigned j=0;j<3;j++)r+=(int16_t)psx_mod_read_half(m+(i*3+j)*2)*v[j];
                psx_mod_write_word(cpu->gpr[29]+0x10+i*4,(uint32_t)(r>>12));
            }
        }
    }
    __real_func_800707F4(cpu);
}
/* What this module keeps in save states (tekken3_state.h). */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    TEKKEN3_KEEP(glows,dr_spark_mark); TEKKEN3_KEEP(glows,glow_head); TEKKEN3_KEEP(glows,spark_light);
    TEKKEN3_KEEP(glows,glow_dr); TEKKEN3_KEEP(glows,spark_light_held);
}
