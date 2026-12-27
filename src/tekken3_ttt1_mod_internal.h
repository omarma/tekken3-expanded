/* What the files of the TTT1 characters mod share, and only they: each player's guest model,
 * and the state and steps that one subject reads from another. The interface for the rest of
 * the game is tekken3_ttt1_mod.h. The files: tekken3_ttt1_mod.c (the guest models, the graft
 * and its packets and textures), tekken3_ttt1_native_models.c, _model_files.c, _faces.c,
 * _hands.c, _accessories.c, _practice.c, _embu.c and _glows.c. */
#ifndef TEKKEN3_TTT1_MOD_INTERNAL_H
#define TEKKEN3_TTT1_MOD_INTERNAL_H

#include <stdint.h>
#include <stdio.h>
#include "tekken3_player.h"
#include "tekken3_log.h"


/* Each player's guest model: host copy of its files (sized for the largest
 * guest, the real lengths kept alongside), its guest memory, and its format
 * offsets: first block (word 0 of row 0), to recognise a replaced header, and
 * data start (+16). `generation` and `costume` are the identity and the
 * costume it was read for, `prefix` the files it was read from. */
enum { FACE_MAX=5 };      /* expressions 1..5: bytes 3..7 of TTT1's 0x801945D8 */
enum { HILT_POINTS=16, HILT_QUADS=14, STICK_POINTS=20, STICK_QUADS=18, STICK_WEAPONS=2 };
enum { TAIL_SEGMENTS=4, TAIL_POINTS=96, TAIL_QUADS=80, TAIL_FLOOR=-70 };   /* floor: y = 0, y down; minus the ball's radius */
typedef struct {
    unsigned generation,costume;char prefix[48];
    /* 128 KiB: a TTT1 guest fits in 64, a DR model with wings and clawed hands
     * does not; the mods' memory (4 MiB, 0x9F000000) has the room. */
    unsigned char file[131072];unsigned size;
    uint32_t relocation[512];unsigned reloc_count;
    unsigned char textures[65536];unsigned textures_size;
    uint32_t memory,first_block,payload;
    /* Face expressions of the costume (.face, tools/ttt1_import.py faces()): the
     * image the model shows, (face_x, face_y) in the .tim, and the offsets in
     * `textures` of the pixels of expression 0 (that image) to face_count. */
    unsigned face_x,face_y,face_w,face_h,face_blink,face_count,face_flag[2];
    unsigned face_image[FACE_MAX+1];
    /* Jin's forehead (B196): expression brow_expression also shows the image whose pixels
     * are at brow_image[1] over the shown forehead (brow_x, brow_y), any other expression
     * that forehead's own pixels (brow_image[0]); brow_image[0] 0 for none. */
    unsigned brow_expression,brow_x,brow_y,brow_w,brow_h,brow_image[2];
    /* Tetsujin's and Kinjin's scrolling reflection (F38, tekken3_ttt1_shine_tick):
     * offsets in `textures` of the pixels of its two tiles, 0 for none. */
    unsigned shine_image[2];
    /* Springs of accessory bones 18..23 (.acc, tools/ttt1/accessories.py): the
     * arcade's block of the TTT1 bone drawn on each, none for a rigid bone, and
     * the pitch / yaw weights of its mode 1 bound (0, 0: none). 22 and 23 are
     * second meshes on their own bone (B199, own_bone_mesh()), hanging from
     * bone own_parent[0 / 1]. */
    int16_t accessory[6][12];signed char bound[6][2];unsigned char swings[6],own_parent[2],accessories_changed;
    /* Palettes drawn semi-transparent (.semi: a Dark Resurrection character's
     * strands), relative to the player's palette rows. */
    uint16_t semi[4];unsigned semi_count;
    /* Hilt of Unknown's blade (.hilt, tools/ttt1/hilt.py): per style (moveset), the
     * T3 hand bone and 16 points in its frame; 14 quads, corners and UVs; 0 styles: none. */
    unsigned hilt_styles,hilt_costume;uint16_t hilt_material;
    struct { uint16_t moveset,bone; int16_t point[HILT_POINTS][3]; } hilt[2];
    unsigned char hilt_corner[HILT_QUADS][4];uint16_t hilt_uv[HILT_QUADS][4];
    /* The weapons TTT1 draws by code for body 15 (.stick, tools/ttt1/stick.py): Mokujin's wooden
     * sword on Yoshimitsu's moves (F32 E5), Tetsujin's and Kinjin's sword and dagger on Yoshimitsu's
     * and Kunimitsu's (B177). Per weapon the T3 bone and moves key, up to 20 points in its frame,
     * up to 18 quads, corners and UVs; 0 weapons: none. */
    unsigned sticks;
    struct Stick { unsigned points,quads,bone,key;uint16_t material;
                   int16_t point[STICK_POINTS][3];unsigned char corner[STICK_QUADS][4];uint16_t uv[STICK_QUADS][4]; } stick[STICK_WEAPONS];
    /* Tetsujin's and Kinjin's tail on Roger's and Alex's moves (.tail, tools/ttt1/tail.py), as Dark
     * Resurrection gives Mokujin one: a chain of segments from a point of the root bone, moved here at
     * every frame (tekken3_ttt1_tail); per segment its length, points in its frame (x along it) and
     * quads. `joint` holds the chain's joints in world units, `last` those of the frame before. */
    struct Tail {
        unsigned segments,bone,key,stiffness,damping,gravity;uint16_t material;int16_t offset[3],rest[3];
        struct TailSegment { unsigned length,points,quads; int16_t point[TAIL_POINTS][3],normal[TAIL_POINTS][3];
                             unsigned char corner[TAIL_QUADS][4];uint16_t uv[TAIL_QUADS][4]; } seg[TAIL_SEGMENTS];
        double joint[TAIL_SEGMENTS+1][3],last[TAIL_SEGMENTS+1][3],frame[TAIL_SEGMENTS][9];
        int live;unsigned parity;
    } tail;
    /* Where the costume's beam leaves its head (.beam, tools/psp/dr_paint/part.py: the gem
     * of a forehead), a point in the frame of the head's bone; has_beam 0: no file. */
    int has_beam;int16_t beam[3];
} GuestModel;

/* Player 2's band is VRAM rows 256..511, and its last rows hold palettes
 * at x 384..447: the HUD's in 504..511 (the round markers read theirs at
 * (400,508)), the loading screen's portraits' (502 for player 1, 503 for
 * player 2, x 256..511; kept from stage to stage, player 1's portrait lost
 * colours after a fight against a guest: a magenta band on Jin's face) and,
 * above them, the selector icons' (256, 480 + ID), which no screen reloads:
 * overwritten, the VS grid showed its portraits speckled after a fight.
 * Tiles of player 2 that reach band rows 224..255 therefore move to
 * x 960..1023, rows 0..255, a texture page that no arena reads or writes
 * during a fight (tools/ttt1_fight_vram_usage.py, the 15 arenas from round
 * intro to K.O.; Practice, Tekken Ball, Tekken Force too); every costume
 * fits. make_packets_native() points their faces there. x 800..863, used
 * before, is read by the arenas: the tiles spoiled their scenery.
 * Two 32-wide columns in the one page; both stop at row 224, where player
 * 1's command icons go (icon_tick: 35 wide, into the second column, B89);
 * every costume still fits (the second column's tallest, 176 rows). */
enum { BAND_ROWS=224, MOVE_X0=960, MOVE_Y0=0, MOVE_ICONS_Y=224, MOVE_MAX=32 };
typedef struct { unsigned bx,by,w,h,nx,ny,side; } MovedTile;     /* side: width taken beside it */

/* The engine's own face expressions (0x800343C0, actor +4750/+4752) index
 * 0x800959CC by the actor's model: four bytes per model, byte 3 = -1 for no
 * expression. The stock table stops at model 51, so a guest's model 52 reads
 * the next table and queues a VRAM copy from nonsense - 36 x 4 pixels of
 * player 1's band landed at (44, 1), in the border above the fight. Guests
 * change expression through tekken3_ttt1_face_tick(), so drop the engine's queued
 * copy (0x800293BC) when it comes from that routine for a model past the
 * table: from both its paths, 0x80034478 and 0x800342DC (the latter queued
 * its copy at x 1068, y -32767: the strip at (44, 1) above the fight, the
 * rankings and SURVIVAL RESULTS). */
enum { FACE_TABLE_MODELS=52 };

/* The model generations of Devil Jin and of a native's TTT1 model (follow_models). */
enum { DEVIL_JIN_GENERATION=0x4a494e00u };
enum { NATIVE_MODEL_GENERATION=0x4e415400u };

/* A "TRACE|" line, without a module: tools/kazuya/recon/trace_diff.py compares them. */
#define TRACE(...) LOG_TRACE_AS(TEKKEN3_TRACE_GUEST_LOAD, NULL, "TRACE|" __VA_ARGS__)

/* The guest models, their files and their graft (tekken3_ttt1_mod.c). */
extern GuestModel tekken3_ttt1_models[2];
extern uint32_t tekken3_ttt1_control;
extern uint32_t tekken3_ttt1_arena[2];
extern uint32_t tekken3_ttt1_original_base[2];
/* The place's fighter is drawn by files the mod grafts: a guest's or a DR
 * character's, a native's TTT1 model, Devil Jin, Jin's DR body. */
static inline int guest_player(unsigned player) {
    return player<2 && tekken3_player(player)->body!=TEKKEN3_BODY_PS1;
}
const char *tekken3_ttt1_name_for(unsigned player);
const char *tekken3_ttt1_model_prefix(unsigned player);
const char *tekken3_ttt1_embu_model(unsigned player);
int tekken3_ttt1_tracing(void);
void tekken3_ttt1_follow_models(void);
void tekken3_ttt1_read_joints(unsigned player,const char *root,unsigned costume);
void tekken3_ttt1_rebuild_packets(uint32_t base,unsigned player);
void tekken3_ttt1_upload_textures(unsigned player);
void tekken3_ttt1_material_words(unsigned player,unsigned mat,uint32_t *v,unsigned nv);
const MovedTile *tekken3_ttt1_moved_tile(unsigned player,unsigned bx,unsigned by,unsigned bx1,unsigned by1);

/* Natives on their TTT1 models, Devil Jin, Jin's DR body. */
typedef struct { unsigned id; const char *key,*name; } NativeModel;
extern int tekken3_ttt1_devil_jin[2];
extern const NativeModel tekken3_ttt1_native_models[];
/* Jin on his DR moveset with its own model (Jin-DR-arcade-P1.3dm, when the DR
 * import makes it): drawn like the easter egg, his DR model in his own
 * envelope, with his DR moves (mode 2); he keeps his cries, name and key
 * like Devil Jin. Four costumes: square P1, cross P2, triangle and Start
 * P3, circle P4 (tekken3_native_moves_circle). */
static inline int jin_body(unsigned player) {
    return player<2 && tekken3_player(player)->moves_body;
}
int tekken3_ttt1_native_model_wanted(unsigned player,unsigned *variant);
unsigned tekken3_ttt1_jin_body_costume(unsigned player);
void tekken3_ttt1_jin_body_loading(void);
int tekken3_ttt1_devil_jin_moves_installed(void);
int tekken3_ttt1_native_model_by_costume(unsigned id,unsigned costume,unsigned *variant);

/* The model's files. */
int tekken3_ttt1_read_model(unsigned player);
size_t tekken3_ttt1_read_asset(unsigned player, const char *root, const char *suffix, void *data, size_t max);
unsigned tekken3_ttt1_tim_image(const GuestModel *m,unsigned x,unsigned y,unsigned w,unsigned h);

/* Faces and reflections. */
extern int tekken3_ttt1_face_variant[2];
typedef struct { unsigned expression,timer; } FaceState;
extern FaceState tekken3_ttt1_face_state[2];
extern int tekken3_ttt1_shine_shown[2];
void tekken3_ttt1_read_shine(unsigned player);
void tekken3_ttt1_native_face_tick(unsigned player);

/* Command icons, COMMAND LIST, COMBO TRAINING, ATTACK DATA. */
void tekken3_ttt1_icon_tick(void);
void tekken3_ttt1_movelist_tick(unsigned player);
void tekken3_ttt1_combo_tick(void);
void tekken3_ttt1_attack_label_tick(void);
void tekken3_ttt1_icon_before_upload(unsigned player);
void tekken3_ttt1_icon_after_upload(unsigned player);

/* Wings and hands. */
extern unsigned tekken3_ttt1_hand_epoch;

/* Weapons, tail, hilt and accessory springs. */
extern unsigned char tekken3_ttt1_extra_tick[2];
void tekken3_ttt1_accessory_rotation(uint32_t destination,uint32_t row);
int tekken3_ttt1_hilt_hand(unsigned player);

/* The Embu. */
extern uint32_t tekken3_ttt1_embu_base[2];
extern int tekken3_ttt1_embu_part[2];
extern int tekken3_ttt1_embu_want[2];
extern unsigned tekken3_ttt1_embu_variant[2];
static inline int embu_guest_on(unsigned player){return player<2 && tekken3_ttt1_embu_base[player];}
void tekken3_ttt1_embu_tick(void);
void tekken3_ttt1_activate_embu(void);
int tekken3_ttt1_embu_native_drawn(unsigned player);

#endif
