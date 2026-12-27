/* gpu.c — PS1 GPU hardware simulation (Phase 3, Step 1).
 *
 * Implements:
 *   - GPUSTAT register with correct bit semantics
 *   - GP1 commands 00h-08h (reset, display config)
 *   - VRAM storage (1024x512 x 16-bit)
 *   - GP0 command write — ABORTS (not yet implemented)
 *   - GPUREAD — returns last latched value
 *
 * Reference: nocash PSX specs, DuckStation src/core/gpu.cpp
 */

#include "gpu.h"
#include "mod_memory.h"
#include "gpu_primitive_reject.h"
#include "gpu_sw_renderer.h"
#include "gpu_vram_dirty.h"
#include "gpu_render.h"
#include "gte_precision_diag.h"
#include "text_xlate.h"
#include "crash_trace.h"
#include "debug_server.h"
#include "cpu_state.h"
#include "event_ring.h"
#include "color_lut.h"
#include "mod_runtime.h"
#include "sio.h"
#include "ws_cull_detect.h"
#include "ws_aspect_cone_math.h"
#include "ws_ui_group.h"
#include "widescreen_hud_packet.h"
#include "widescreen_2d_edge_fill.h"
#include "widescreen_layer_classifier.h"
#include "tekken3_selector_layout.h"
#include "tekken3_force_background.h"
#include "tekken3_ball_background.h"
#include "tekken3_outfits.h"
#include "native_wide_margin_policy.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern uint16_t psx_read_half(uint32_t addr);
extern uint8_t  psx_read_byte(uint32_t addr);
extern uint32_t psx_read_word(uint32_t addr);

/* ---- VRAM ---- */
int g_psx_gpu_allow_oversize = 0;
static uint16_t vram[1024 * 512];

/* ---- GP0 state machine ---- */

typedef enum {
    GP0_IDLE,
    GP0_COLLECTING,
    GP0_VRAM_WRITE,
    GP0_POLYLINE_MONO,    /* collecting mono polyline vertices */
    GP0_POLYLINE_SHADED   /* collecting shaded polyline color+vertex pairs */
} Gp0State;

static Gp0State gp0_state;
static uint64_t gp0_write_count;
static uint64_t gp0_nop_count, gp0_fill_count, gp0_draw_count, gp0_env_count, gp0_copy_count;
static uint32_t gp0_cmd_buf[16];   /* max fixed-length command is 12 words */
static int      gp0_words_collected;
static int      gp0_words_needed;
static uint32_t gp0_next_source_addr = 0xFFFFFFFFu;
static uint32_t gp0_cmd_source_addr  = 0xFFFFFFFFu;
static uint16_t gp0_ot_rank = 0xFFFFu;

/* ---- Widescreen proportion correction --------------------------------------
 * Active only when [video] aspect_ratio != 4:3 AND the game's [widescreen]
 * block opts in (see config_loader.h). Two mechanisms, both driven from the
 * game.toml so nothing here is game-specific:
 *
 *  1. Tagged character/billboard prims. The recompiler emits a
 *     psx_ws_sprite_tag(cpu) call at the entry of each configured
 *     sprite-tag function ($a0 = prim pointer, scratchpad holds the prim's
 *     GTE-projected anchor). The game computes the prim's screen-pixel
 *     offsets/widths itself — which our GTE X-squash never sees — so tagged
 *     prims get every X re-squashed around their own anchor at execution
 *     time, restoring correct proportions on the stretched present.
 *
 *  2. Untagged textured rects (SPRT family). These never went through the
 *     GTE at all (HUD, menus — pure screen space), so they're squashed
 *     around the display centre, presenting at native proportions.
 *     Untextured TILEs are never touched: full-screen fades/flashes must
 *     keep covering the whole frame.
 *
 * The tag table is keyed by the prim's guest address (the DMA linked-list
 * walk reports each word's source address) and stamped with the frame
 * counter, so stale entries age out without an explicit clear. */
static int32_t  ws_xnum = 1, ws_xden = 1;   /* X squash factor; 1/1 = off */
static uint32_t ws_anchor_addr = 0;          /* scratchpad addr of anchor SXY */
static int      ws_hud_sprt = 0;             /* edge-anchor untagged HUD SPRTs */
static int      ws_auto_ui_squash;
static int      ws_auto_ui_dense;
static uint64_t ws_auto_ui_candidate_count;
static uint64_t ws_auto_ui_transform_count;
#define WS_UI_PREPASS_MAX 2048u
typedef struct {
    WsUiGroupItem group;
    uint32_t src_addr;
    uint16_t ot_rank;
} WsUiPrepassItem;
static WsUiPrepassItem ws_ui_prepass[WS_UI_PREPASS_MAX];
static uint32_t ws_ui_prepass_count;
static uint16_t ws_ui_prepass_rank = 0xFFFFu;

/* Tekken 3's selector is an authored 2D scene, not a camera. The read-only DMA
 * prepass fingerprints its alternating packet arena and records complete
 * packet bounds. The execution path then selects one rigid sidecar delta per
 * command; guest coordinates/canonical VRAM are never rewritten. */
#define T3_SELECTOR_PREPASS_MAX 1024u
typedef struct T3SelectorPrepassItem {
    Tekken3SelectorPacket packet;
} T3SelectorPrepassItem;
static T3SelectorPrepassItem t3_selector_prepass[T3_SELECTOR_PREPASS_MAX];
static uint32_t t3_selector_prepass_count;
static Tekken3SelectorFrame t3_selector_frame;
static Tekken3SelectorFrame t3_selector_session_frame;
static Tekken3LoadingFrame t3_loading_frame;
static Tekken3ForceReveal t3_force_reveals[36];
static size_t t3_force_reveal_count;
/* The last Force background frame's cells, for the debug server: a later
 * list without the plane resets the live set. */
static Tekken3ForceReveal t3_force_shown[36];
static size_t t3_force_shown_count;
int gpu_ws_force_reveals(int *xyf, int max) {
    int n = 0;
    for (size_t i = 0; i < t3_force_shown_count && n < max; i++, n++) {
        xyf[3*n] = t3_force_shown[i].x; xyf[3*n+1] = t3_force_shown[i].y;
        xyf[3*n+2] = t3_force_shown[i].filler && psx_read_word(0x800B6BB0u) == 3;
    }
    return n;
}
static int t3_force_background_active;
static int t3_retained_gameplay;
int gpu_tekken3_selector_active(void) {
    return t3_selector_session_frame.active &&
           t3_selector_session_frame.layout_kind == 0;
}
/* Current command may be canonically outside Tekken's retained lower draw
 * area but still needs its exact selector-only sidecar copy. */
static int t3_selector_sidecar_unclipped;

static void t3_selector_forget_frame(void) {
    memset(&t3_selector_frame, 0, sizeof(t3_selector_frame));
    memset(&t3_selector_session_frame, 0, sizeof(t3_selector_session_frame));
}

/* Wide-aspect mode: 0 = off (4:3 identity), 1 = squash (legacy hack — compress
 * a wider FOV into the 320 frame, present stretched), 2 = native-wide (render
 * the wider FOV into an actually wider frame and present 1:1; the GTE is NOT
 * squashed — the frame is widened via draw_offset/draw_area and the display
 * read). ws_cfg_num/den hold the configured aspect that drives the wide extent
 * in native-wide mode. */
static int      ws_mode    = 0;
static int      ws_cfg_num = 4, ws_cfg_den = 3;
static void ws_nw_sync_target(void);

#define WS_TAG_BUCKETS 4096                  /* power of two */
#define WS_TAG_PROBES  8
#define WS_FMV_HYSTERESIS 30                 /* frames a colour MDEC decode pins 4:3 */
typedef struct { uint32_t key; uint32_t stamp; int32_t anchor_x; } WsTag;
static WsTag    ws_tags[WS_TAG_BUCKETS];
static uint32_t ws_last_tag_stamp = (uint32_t)-1000; /* frame of newest tag */
static uint32_t ws_last_3d_stamp  = (uint32_t)-1000; /* frame of newest shaded prim (diagnostic) */
extern uint64_t s_frame_count;               /* defined in debug_server.c */
extern int      mdec_recently_active(uint32_t within_frames);  /* mdec.c */

static int ws_configured(void) { return ws_xnum != ws_xden; }

/* Any wide mode engaged (squash or native-wide). Drives the FMV/menu 4:3
 * pillarbox + the game-vs-2D detector, which both modes share. */
static int ws_engaged(void) { return ws_mode != 0; }

/* Forward decls: defined later but used by psx_ws_backdrop_x above them. */
static int32_t ws_scale_about(int32_t x, int32_t ax);
static int32_t ws_disp_w(void);
static int32_t ws_disp_h(void);
static void ws_clear_all_reveal_margins(void);
static void parse_vertex(uint32_t word, int32_t* x, int32_t* y);
extern int gte_precision_load_word(uint32_t addr, uint32_t packed,
                                   int32_t *x16, int32_t *y16, uint16_t *z,
                                   uint8_t *derived);

/* Gameplay vs full-2D screen. Character/billboard prims tag (psx_ws_sprite_tag)
 * within the last couple of frames => the actor render funnel is running =>
 * gameplay. A menu/title/save screen draws no tagged prims. The 2-frame window
 * makes this frame-stable regardless of per-prim ordering within a frame. */
/* Full-2D widescreen ([widescreen] full_2d). A pure 2D sprite game (e.g. MMX6)
 * never emits the sprite-tag hook the 3D gameplay detector keys on, so every
 * in-game frame would be misclassified as a "full-2D menu" and pillarboxed 4:3.
 * When this is set, treat every in-game frame as gameplay so native-wide engages
 * and the 2D scene presents widescreen. Set once from game.toml at widescreen-
 * engage (gpu_ws_set_full_2d); PSX_WS_FORCE_2D=1 forces it on for testing. */
static int ws_full_2d = 0;
static int ws_nw_2d_edge_fill = 0;
void gpu_ws_set_full_2d(int on) { ws_full_2d = on ? 1 : 0; }
void gpu_ws_set_nw_2d_edge_fill(int on) {
    ws_nw_2d_edge_fill = on ? 1 : 0;
}
void gpu_ws_set_auto_ui_squash(int on) {
    ws_auto_ui_squash = on ? 1 : 0;
    ws_ui_prepass_count = 0;
    ws_ui_prepass_rank = 0xFFFFu;
    ws_auto_ui_dense = 0;
    ws_auto_ui_candidate_count = 0;
    ws_auto_ui_transform_count = 0;
}
static int ws_clear_reveal = 0;
static int ws_nw_full_mirror = 0;
static int g_mmx6_void_sides = 0;
static uint32_t g_mmx6_void_generation = 1;
void gpu_ws_set_clear_reveal(int on) { ws_clear_reveal = on ? 1 : 0; }
/* Keep the full-mirror sidecar's pixels between gameplay frames, as PSX VRAM
 * does. A title that never clears its 3D framebuffer relies on that history
 * wherever a frame lacks polygon coverage (Tekken 3 while the fight camera
 * pulls back); clearing the sidecar shows those gaps as black holes. */
static int ws_nw_world_history = 0;
void gpu_ws_set_nw_world_history(int on) { ws_nw_world_history = on ? 1 : 0; }

/* Letterbox fill. A game that leaves black rows above and below its picture
 * by clipping its drawing area (Tekken 3: rows 20..467 of a 480-line screen)
 * still submits the geometry those rows would show. While enabled, a drawing
 * area set to exactly [top, bottom] is widened to [0, full_bottom]; any other
 * area is used as given. Rendering only: no guest state changes.
 *
 * The game never draws those rows itself, so on the console they keep what
 * they held before (black). When the fill stops, the rows it drew are cleared
 * to black again (VRAM and the native-wide surface), over the columns of
 * every drawing area it widened: otherwise the next scene shows the last
 * filled frame in its bands until a filled scene draws over them again. The
 * clear waits for the guest's next write to VRAM (a primitive, a fill, an
 * upload or a copy): the picture on screen when the fill stops keeps its
 * bands until the game writes again, and the first frame it draws after
 * that starts from black ones. */
static int letterbox_fill_on;
static int letterbox_release_pending;
static uint32_t letterbox_top, letterbox_bottom, letterbox_full_bottom;
/* Columns [x0, x1] of the drawing areas widened since the fill started. */
static uint32_t letterbox_x0 = UINT32_MAX, letterbox_x1;
static void letterbox_release(void);
void gpu_set_letterbox_fill(int on, uint32_t top, uint32_t bottom, uint32_t full_bottom) {
    const int was_on = letterbox_fill_on;
    on = on && top < bottom && bottom < full_bottom && full_bottom < 512u;
    if (was_on && !on) letterbox_release_pending = 1;
    else if (on && letterbox_release_pending) letterbox_release();
    letterbox_fill_on = on;
    letterbox_top = top; letterbox_bottom = bottom; letterbox_full_bottom = full_bottom;
}
void gpu_ws_set_nw_full_mirror(int on) { ws_nw_full_mirror = on ? 1 : 0; }
int gpu_ws_nw_background_history_enabled(void) {
    return ws_clear_reveal && ws_nw_full_mirror;
}

/* GTE-activity gameplay detector ([widescreen] gte_game_mode) — the generic
 * 3D-title analog of the sprite-tag stamp. A fully-3D game (e.g. Ape Escape)
 * has no per-prim tag helper to hook, but every gameplay frame projects a
 * meaningful number of vertices through RTPS/RTPT, while a full-2D screen
 * (save/options/memory-card) projects none (or a token few). gte.cpp notes
 * every projection here; when a frame accumulates >= the threshold the frame
 * is stamped as gameplay, with the same 2-frame hysteresis the tag path uses.
 * Off unless the game opts in, so existing titles are untouched. */
static int      ws_gte_game_mode_cfg = 0;
static uint32_t ws_gte_frame = (uint32_t)-1;
static uint32_t ws_gte_count = 0;
static uint32_t ws_last_gte_stamp = (uint32_t)-1000;
static uint32_t ws_last_any_gte_stamp = (uint32_t)-1000;
#define WS_GAMEPLAY_STATE_VALUES_MAX 16
static uint32_t ws_gameplay_state_addr = 0;
static uint32_t ws_gameplay_state_values[WS_GAMEPLAY_STATE_VALUES_MAX];
static int ws_gameplay_state_value_count = 0;
/* Any frame that projects a handful of vertices is "3D" (a low threshold so a
 * sparse close-up cutscene frame still counts — the flicker was frames dipping
 * below a high 16-vert bar and pillarboxing for a frame or two). */
#define WS_GTE_GAME_MODE_MIN_VERTS 3u
/* STICKY: stay in native-wide for ~0.75s after the last 3D frame, so brief
 * low-poly frames in a real-time 3D cutscene never flip to a 4:3 pillarbox (the
 * intro-cutscene flicker). Only a genuine full-2D screen — no GTE projection for
 * this many consecutive frames (save/options/memory-card) — reverts to 4:3. */
#define WS_GTE_GAME_MODE_HYSTERESIS 45u
void gpu_ws_set_gte_game_mode(int on) { ws_gte_game_mode_cfg = on ? 1 : 0; }
void gpu_ws_set_gameplay_state_gate(uint32_t addr,
                                    const uint32_t *values, int nvalues) {
    if (nvalues < 0) nvalues = 0;
    if (nvalues > WS_GAMEPLAY_STATE_VALUES_MAX)
        nvalues = WS_GAMEPLAY_STATE_VALUES_MAX;
    ws_gameplay_state_addr = addr;
    ws_gameplay_state_value_count = nvalues;
    for (int i = 0; i < nvalues; i++)
        ws_gameplay_state_values[i] = values[i];
}

static int ws_gameplay_state_matches(void) {
    if (!ws_gameplay_state_addr || ws_gameplay_state_value_count == 0)
        return -1;
    uint32_t state = psx_read_word(ws_gameplay_state_addr);
    for (int i = 0; i < ws_gameplay_state_value_count; i++)
        if (state == ws_gameplay_state_values[i]) return 1;
    return 0;
}

/* World-scale 3D signal for the 2D-only-scene classifier (sprite-tag titles).
 * Shaded-prim presence proved to be a FALSE world signal: task-clear /
 * new-task title cards are gouraud-shaded screen-space tiles animated over
 * many consecutive frames, which defeated both the shaded test and its
 * sustained guard (room re-stretched whenever a card played). Projection
 * volume can't be fooled that way: a real 3D world projects hundreds of
 * verts per frame through RTPS/RTPT, a room interior projects only its
 * character anchors (a handful), and screen-space overlays project ZERO.
 * Sustained rule as elsewhere: 2+ consecutive frames over threshold, so an
 * isolated projection burst can't flip a 2D scene wide. */
#define WS_WORLD3D_MIN_VERTS 48u
static uint32_t ws_gte_prev_verts     = 0;  /* final count of last completed frame */
static uint32_t ws_last_world3d_stamp = (uint32_t)-1000;
static uint32_t ws_sust_world3d_stamp = (uint32_t)-1000;

/* Natural-overhang world signal — the classifier's actual input. GTE volume
 * above proved to be a SECOND false world signal: the task-found/task-clear
 * jingle projects world-scale vert counts inside a room (stamped world3d at
 * ≥48 while the room idles at 4). What can't be faked is CONTENT: a real 3D
 * scene always submits polygons whose raw vertex X extent crosses outside
 * the canonical display window (that overhang is the very content native-
 * wide reveals — the working outdoor reveal proves it exists), while rooms,
 * dialogs, HUDs and jingle popups compose everything inside it. Polygons
 * only (sprites/rects slide in from edges routinely — the task icon enters
 * from the right edge), ≥3 prims per frame, sustained 2+ consecutive
 * frames. Counted at gp0_execute_command via prim_sx_extent (raw SX,
 * pre-draw_offset, so our native-wide offset injection can't feed back). */
/* Depth qualifier: only polys crossing DEEP past the canonical edge count.
 * Census-measured (SCUS-94236): outdoor terrain = 55/frame at >=24px (depths
 * to 128px); the task-jingle sparkles poke <=20px and its sliding icon is a
 * single prim at 34px — so >=24px depth + >=4 prims excludes every observed
 * screen-edge effect with ~14x headroom to the real world's count. */
#define WS_OVERHANG_DEEP_PX   24
#define WS_OVERHANG_MIN_PRIMS 4u
static uint32_t ws_ovh_frame      = (uint32_t)-1;
static uint32_t ws_ovh_count      = 0;
static uint32_t ws_ovh_prev       = 0;  /* final count of last completed frame */
static uint32_t ws_last_ovh_stamp = (uint32_t)-1000;
static uint32_t ws_sust_ovh_stamp = (uint32_t)-1000;

void psx_ws_note_gte_project(int nverts) {
    uint32_t f = (uint32_t)s_frame_count;
    if (f != ws_gte_frame) {
        if (f == ws_gte_frame + 1u) ws_gte_prev_verts = ws_gte_count;
        else                        ws_gte_prev_verts = 0;
        ws_gte_frame = f; ws_gte_count = 0;
    }
    if (nverts <= 0) return;
    ws_gte_count += (uint32_t)nverts;
    ws_last_any_gte_stamp = f;
    if (ws_gte_game_mode_cfg && ws_gte_count >= WS_GTE_GAME_MODE_MIN_VERTS)
        ws_last_gte_stamp = f;
    if (ws_gte_count >= WS_WORLD3D_MIN_VERTS && ws_last_world3d_stamp != f) {
        if (f == ws_last_world3d_stamp + 1u) ws_sust_world3d_stamp = f;
        ws_last_world3d_stamp = f;
    }
}

/* Full-2D tile-engine mode (MMX6): config [widescreen] full_2d, or the PSX_WS_FORCE_2D
 * test override. Distinct from ws_game_mode (which also fires on the 3D sprite-tag path,
 * e.g. Tomba) — only true full-2D games get the BG tile-budget reveal cap. */
static int ws_full_2d_mode(void) {
    static int env = -1;
    if (env < 0) { const char *e = getenv("PSX_WS_FORCE_2D"); env = (e && e[0] == '1') ? 1 : 0; }
    return ws_full_2d || env;
}
static int ws_game_mode(void) {
    int state_match = ws_gameplay_state_matches();
    if (state_match >= 0) return state_match;
    if (ws_full_2d_mode()) return 1;
    if (ws_gte_game_mode_cfg &&
        (uint32_t)s_frame_count - ws_last_gte_stamp <= WS_GTE_GAME_MODE_HYSTERESIS) return 1;
    return (uint32_t)s_frame_count - ws_last_tag_stamp <= 2;
}

/* True when the current frame is presented at native 4:3 (NOT stretched), so
 * ALL squash must be suppressed and the content rendered pixel-native:
 *   - FMV video (24-bit, or streamed 15-bit colour MDEC), and
 *   - full-2D screens (menus/title/save — no character billboards this frame).
 * Coupling squash to this exact predicate keeps content and present in lock-
 * step: we squash IFF we stretch. Per-prim center-squash mangles composite 2D
 * UI (dialog boxes built from tiled cap/middle pieces), so such screens get
 * zero squash + a 4:3 pillarbox instead. The FMV check is cached per frame;
 * game_mode is a cheap live check. */
/* 2D-only gameplay scenes (sprite-tag titles). A room interior or a sky-only
 * fall is gameplay-classified (the character prims tag every frame) but has
 * no world-scale GTE projection — there is no 3D world and nothing beyond
 * the canonical frame to reveal, so wide presents can only stretch flat art
 * (the backdrop stretch fires wholesale because the background phase never
 * ends). Present those scenes native 4:3 instead: the canonical buffer is
 * always faithful. The signal is natural polygon OVERHANG past the canonical
 * window (ws_sust_ovh_stamp) — content that would actually be revealed.
 * Shaded-prim presence and GTE projection volume both proved to be false
 * world signals (title-card letter tiles; the task-jingle's GTE effect) —
 * see the overhang block for the full lineage. Scoped to the tag-classified
 * (2.5D) mechanism: full-2D titles (MMX6) are 2D-only by definition and
 * genuinely reveal more, and GTE-detector titles (Ape) already classify 2D
 * screens by projection count. The hysteresis rides out 1-2 frame gaps; a
 * real scene change crosses it in ~0.1 s. */
#define WS_2D_SCENE_HYSTERESIS 6u
static int ws_2d_only_scene(void) {
    if (ws_full_2d_mode() || ws_gte_game_mode_cfg) return 0;
    return (uint32_t)s_frame_count - ws_sust_ovh_stamp > WS_2D_SCENE_HYSTERESIS;
}

static uint32_t s_ws_fmv_frame_cache = 0xFFFFFFFFu;
static int      s_ws_fmv_cached = 0;

static int t3_retained_gameplay_active(void) {
    if (!t3_retained_gameplay) return 0;
    GpuDisplayInfo di;
    gpu_get_display_info(&di);
    t3_retained_gameplay = tekken3_gameplay_retain(t3_retained_gameplay,
        ws_mode == 2 && ws_nw_full_mirror && ws_clear_reveal, 0, 0, 0,
        (int32_t)di.width, (int32_t)di.height,
        di.depth24 || mdec_recently_active(WS_FMV_HYSTERESIS));
    return t3_retained_gameplay;
}

int gpu_ws_present_native_43(void) {
    if (!ws_engaged()) return 0;
    /* Tekken 3's selector is a deliberately complete 2D sidecar scene.  Its
     * packet fingerprint is stronger than the generic gameplay detector, so
     * let it opt into native-wide even when ordinary 2D menus are configured
     * to stay on the inexpensive canonical 4:3 path. */
    if (t3_loading_frame.active || t3_selector_session_frame.active) return 0;
    /* Check retained scanout only on the quiet path. Active gameplay keeps
     * its existing cheap per-primitive mode check and cached movie test. */
    if (!ws_game_mode() || ws_2d_only_scene())
        return t3_retained_gameplay_active() ? 0 : 1;
    uint32_t f = (uint32_t)s_frame_count;
    if (f != s_ws_fmv_frame_cache) {
        s_ws_fmv_frame_cache = f;
        GpuDisplayInfo di; gpu_get_display_info(&di);
        s_ws_fmv_cached = di.depth24 || mdec_recently_active(WS_FMV_HYSTERESIS);
    }
    return s_ws_fmv_cached;
}

/* Squash applies only when configured AND the frame is being stretched. */
static int ws_active(void) { return ws_configured() && !gpu_ws_present_native_43(); }

/* ----- Native-wide (mode 2) ------------------------------------------------
 * Render the wider FOV into an actually wider frame instead of squashing it.
 * Engaged on game frames only (FMV/menu frames pillarbox 4:3 like squash). The
 * frame grows symmetrically: each side by OFFSET display-pixels, total by
 * EXTRA = 2*OFFSET. OFFSET = round(W*(3*num-4*den)/(8*den)) where W is the live
 * display width — derived from the aspect so it generalises past 16:9 and
 * tracks display-mode changes; EXTRA is forced even so OFFSET is integral
 * (e.g. W=320 @ 16:9 -> OFFSET=53, EXTRA=106, frame 320 -> 426). The shift is
 * applied via the GPU draw_offset (so 3D and 2D move together and stay
 * aligned), the draw-area widens by EXTRA so the shifted content is not clipped
 * on the right, and the present widens the display read by EXTRA. 0 when
 * native-wide is inactive (4:3 / boot / squash mode / FMV / full-2D). */
int ws_native_wide_active(void) {
    return ws_mode == 2 && !gpu_ws_present_native_43();
}
/* Cull/spawn setup often runs while a scene is loading, before the first GTE
 * frame can classify it as gameplay.  Keep that pre-render setup aware of the
 * configured native-wide viewport; presentation itself remains gated by
 * ws_native_wide_active(). */
static int ws_native_wide_configured(void) {
    return ws_mode == 2 && ws_cfg_num * 3 > ws_cfg_den * 4;
}
static int ws_nw_configured_offset(void) {
    if (!ws_native_wide_configured()) return 0;
    int numr = 3 * ws_cfg_num - 4 * ws_cfg_den;
    int w = (int)ws_disp_w();
    return (w * numr + 4 * ws_cfg_den) / (8 * ws_cfg_den);
}
static int ws_nw_offset(void) {
    if (!ws_native_wide_active()) return 0;
    return ws_nw_configured_offset();
}
int ws_nw_extra(void) { return 2 * ws_nw_offset(); }

int gpu_ws_nw_2d_edge_fill_active(void) {
    if (!ws_nw_2d_edge_fill) return 0;
    GpuDisplayInfo di;
    gpu_get_display_info(&di);
    uint32_t age = (uint32_t)s_frame_count - ws_last_any_gte_stamp;
    return psx_ws_2d_edge_fill_allowed(
        1, ws_native_wide_active(), di.depth24,
        mdec_recently_active(WS_FMV_HYSTERESIS), age);
}

/* Per-side X cull margin in screen/world units (the game's draw classifier
 * works in objX-camX where 1 unit ~= 1 native-4:3 screen pixel). The squash
 * shows a half-view of 160/s pixels (s = squash factor = ws_xnum/ws_xden), so
 * the visible edge moves out by 160*(1/s - 1) = 160*(xden-xnum)/xnum. Widening
 * the cull window by this restores the original off-screen margin at the new
 * edge. 0 whenever squash is inactive (4:3/boot/menu/FMV) → original cull. */
/* Diagnostic override (8C): when >= 0, psx_ws_x_margin() returns this value
 * unconditionally so a probe can sweep the cull margin live (0 = force 4:3
 * cull while still stretching; large = over-draw) at a fixed camera position.
 * -1 = normal computed margin. */
static int ws_margin_override = -1;
static int ws_cull_guard_pixels = 0;
static int ws_background_guard_pixels = 0;
static int ws_activation_guard_pixels = 0;
void gpu_ws_set_margin_override(int v) { ws_margin_override = v; }
void gpu_ws_set_cull_guard_pixels(int pixels) {
    if (pixels < 0) pixels = 0;
    if (pixels > 256) pixels = 256;
    ws_cull_guard_pixels = pixels;
}
void gpu_ws_set_activation_guard_pixels(int pixels) {
    if (pixels < 0) pixels = 0;
    if (pixels > 256) pixels = 256;
    ws_activation_guard_pixels = pixels;
}

#define WS_EXPLICIT_CULL_SITES_MAX 64
static uint32_t ws_explicit_bias_sites[WS_EXPLICIT_CULL_SITES_MAX];
static uint32_t ws_explicit_slti_sites[WS_EXPLICIT_CULL_SITES_MAX];
static uint32_t ws_explicit_range_sites[WS_EXPLICIT_CULL_SITES_MAX];
static int ws_explicit_bias_n = 0;
static int ws_explicit_slti_n = 0;
static int ws_explicit_range_n = 0;
void gpu_ws_set_explicit_cull_sites(const uint32_t *bias, int nbias,
                                    const uint32_t *slti, int nslti,
                                    const uint32_t *range, int nrange) {
    if (nbias < 0) nbias = 0;
    if (nslti < 0) nslti = 0;
    if (nrange < 0) nrange = 0;
    if (nbias > WS_EXPLICIT_CULL_SITES_MAX) nbias = WS_EXPLICIT_CULL_SITES_MAX;
    if (nslti > WS_EXPLICIT_CULL_SITES_MAX) nslti = WS_EXPLICIT_CULL_SITES_MAX;
    if (nrange > WS_EXPLICIT_CULL_SITES_MAX) nrange = WS_EXPLICIT_CULL_SITES_MAX;
    ws_explicit_bias_n = nbias;
    ws_explicit_slti_n = nslti;
    ws_explicit_range_n = nrange;
    for (int i = 0; i < nbias; i++) ws_explicit_bias_sites[i] = bias[i] & 0x1FFFFFFFu;
    for (int i = 0; i < nslti; i++) ws_explicit_slti_sites[i] = slti[i] & 0x1FFFFFFFu;
    for (int i = 0; i < nrange; i++) ws_explicit_range_sites[i] = range[i] & 0x1FFFFFFFu;
}
static int ws_explicit_site(const uint32_t *sites, int n, uint32_t pc) {
    uint32_t p = pc & 0x1FFFFFFFu;
    for (int i = 0; i < n; i++) if (sites[i] == p) return 1;
    return 0;
}
int psx_ws_is_cull_bias_site(uint32_t pc) {
    return ws_explicit_site(ws_explicit_bias_sites, ws_explicit_bias_n, pc);
}
int psx_ws_is_cull_slti_site(uint32_t pc) {
    return ws_explicit_site(ws_explicit_slti_sites, ws_explicit_slti_n, pc);
}
static uint32_t ws_explicit_slti_lower_sites[WS_EXPLICIT_CULL_SITES_MAX];
static int ws_explicit_slti_lower_n = 0;
void gpu_ws_set_slti_lower_cull_sites(const uint32_t *sites, int nsites) {
    if (nsites < 0) nsites = 0;
    if (nsites > WS_EXPLICIT_CULL_SITES_MAX)
        nsites = WS_EXPLICIT_CULL_SITES_MAX;
    ws_explicit_slti_lower_n = nsites;
    for (int i = 0; i < nsites; i++)
        ws_explicit_slti_lower_sites[i] = sites[i] & 0x1FFFFFFFu;
}
int psx_ws_is_cull_slti_lower_site(uint32_t pc) {
    return ws_explicit_site(ws_explicit_slti_lower_sites,
                            ws_explicit_slti_lower_n, pc);
}
static uint32_t ws_explicit_negsub_sites[WS_EXPLICIT_CULL_SITES_MAX];
static int ws_explicit_negsub_n = 0;
void gpu_ws_set_negsub_cull_sites(const uint32_t *sites, int nsites) {
    if (nsites < 0) nsites = 0;
    if (nsites > WS_EXPLICIT_CULL_SITES_MAX) nsites = WS_EXPLICIT_CULL_SITES_MAX;
    ws_explicit_negsub_n = nsites;
    for (int i = 0; i < nsites; i++)
        ws_explicit_negsub_sites[i] = sites[i] & 0x1FFFFFFFu;
}
int psx_ws_is_cull_negsub_site(uint32_t pc) {
    return ws_explicit_site(ws_explicit_negsub_sites, ws_explicit_negsub_n, pc);
}
static uint32_t ws_explicit_vxrange_sites[WS_EXPLICIT_CULL_SITES_MAX];
static int ws_explicit_vxrange_n = 0;
void gpu_ws_set_vxrange_cull_sites(const uint32_t *sites, int nsites) {
    if (nsites < 0) nsites = 0;
    if (nsites > WS_EXPLICIT_CULL_SITES_MAX) nsites = WS_EXPLICIT_CULL_SITES_MAX;
    ws_explicit_vxrange_n = nsites;
    for (int i = 0; i < nsites; i++)
        ws_explicit_vxrange_sites[i] = sites[i] & 0x1FFFFFFFu;
}
int psx_ws_is_cull_vxrange_site(uint32_t pc) {
    return ws_explicit_site(ws_explicit_vxrange_sites, ws_explicit_vxrange_n, pc);
}
static uint32_t ws_explicit_depth_sites[WS_EXPLICIT_CULL_SITES_MAX];
static int ws_explicit_depth_n = 0;
void gpu_ws_set_depth_cull_sites(const uint32_t *sites, int nsites) {
    if (nsites < 0) nsites = 0;
    if (nsites > WS_EXPLICIT_CULL_SITES_MAX) nsites = WS_EXPLICIT_CULL_SITES_MAX;
    ws_explicit_depth_n = nsites;
    for (int i = 0; i < nsites; i++)
        ws_explicit_depth_sites[i] = sites[i] & 0x1FFFFFFFu;
}
int psx_ws_is_cull_depth_site(uint32_t pc) {
    return ws_explicit_site(ws_explicit_depth_sites, ws_explicit_depth_n, pc);
}
int32_t psx_ws_depth_bound(int32_t imm) {
    if (psx_ws_x_margin() <= 0) return imm;
    int64_t numerator = (int64_t)imm * 3 * ws_cfg_num;
    int64_t denominator = 4 * ws_cfg_den;
    if (denominator <= 0) return imm;
    int64_t result = numerator >= 0
        ? (numerator + denominator / 2) / denominator
        : -((-numerator + denominator / 2) / denominator);
    return (int32_t)result;
}
int psx_ws_is_cull_range_site(uint32_t pc) {
    return ws_explicit_site(ws_explicit_range_sites, ws_explicit_range_n, pc);
}
static uint32_t ws_explicit_plane_nx_sites[WS_EXPLICIT_CULL_SITES_MAX];
static int ws_explicit_plane_nx_n = 0;
void gpu_ws_set_plane_nx_sites(const uint32_t *sites, int nsites) {
    if (nsites < 0) nsites = 0;
    if (nsites > WS_EXPLICIT_CULL_SITES_MAX) nsites = WS_EXPLICIT_CULL_SITES_MAX;
    ws_explicit_plane_nx_n = nsites;
    for (int i = 0; i < nsites; i++)
        ws_explicit_plane_nx_sites[i] = sites[i] & 0x1FFFFFFFu;
}
int psx_ws_is_cull_plane_nx_site(uint32_t pc) {
    return ws_explicit_site(ws_explicit_plane_nx_sites, ws_explicit_plane_nx_n, pc);
}
/* Side frustum-plane normal-X scale ([widescreen.cull] plane_nx_sites). The
 * plane half-angle goes as atan(nz/nx), so widening the cone by the aspect
 * ratio means scaling nx by the INVERSE factor (4*den)/(3*num):
 * atan(nz/(nx*4*den/(3*num))) == atan((3*num)/(4*den)*tan(theta)). Identity
 * at 4:3 (margin 0). */
int32_t psx_ws_plane_nx(int32_t nx) {
    if (psx_ws_x_margin() <= 0) return nx;
    int64_t numerator = (int64_t)nx * 4 * ws_cfg_den;
    int64_t denominator = 3 * ws_cfg_num;
    if (denominator <= 0) return nx;
    int64_t result = numerator >= 0
        ? (numerator + denominator / 2) / denominator
        : -((-numerator + denominator / 2) / denominator);
    return (int32_t)result;
}

static uint32_t ws_explicit_xclip_load_sites[WS_EXPLICIT_CULL_SITES_MAX];
static int ws_explicit_xclip_load_n = 0;
void gpu_ws_set_xclip_load_sites(const uint32_t *sites, int nsites) {
    if (nsites < 0) nsites = 0;
    if (nsites > WS_EXPLICIT_CULL_SITES_MAX) nsites = WS_EXPLICIT_CULL_SITES_MAX;
    ws_explicit_xclip_load_n = nsites;
    for (int i = 0; i < nsites; i++)
        ws_explicit_xclip_load_sites[i] = sites[i] & 0x1FFFFFFFu;
}
int psx_ws_is_cull_xclip_load_site(uint32_t pc) {
    return ws_explicit_site(ws_explicit_xclip_load_sites, ws_explicit_xclip_load_n, pc);
}
/* Per-primitive X-reject bound ([widescreen.cull] xclip_load_sites). While
 * the margins are revealed the reject is disabled (INT32_MAX passes every
 * ANDI-masked u16 screen X, including wrapped off-left coords at 655xx); the
 * wide-surface scissor clips the overflow. Vanilla loaded value at 4:3. */
uint32_t psx_ws_xclip_bound(uint32_t vanilla) {
    return psx_ws_x_margin() > 0 ? 0x7FFFFFFFu : vanilla;
}

typedef struct {
    uint32_t address;
    uint32_t expected;
    uint32_t result;
} WsCullKeepSite;
static WsCullKeepSite ws_cull_keep_sites[WS_EXPLICIT_CULL_SITES_MAX];
static int ws_cull_keep_n = 0;
void gpu_ws_set_cull_keep_sites(const uint32_t *addresses,
                                const uint32_t *expected,
                                const uint32_t *results, int nsites) {
    if (nsites < 0) nsites = 0;
    if (nsites > WS_EXPLICIT_CULL_SITES_MAX) nsites = WS_EXPLICIT_CULL_SITES_MAX;
    ws_cull_keep_n = nsites;
    for (int i = 0; i < nsites; i++) {
        ws_cull_keep_sites[i].address = addresses[i] & 0x1FFFFFFFu;
        ws_cull_keep_sites[i].expected = expected[i];
        ws_cull_keep_sites[i].result = results[i] ? 1u : 0u;
    }
}
uint32_t psx_ws_cull_keep_result(uint32_t vanilla, uint32_t forced) {
    return psx_ws_x_margin() > 0 ? (forced ? 1u : 0u) : vanilla;
}
int psx_ws_cull_keep_site(uint32_t pc, uint32_t instr, uint32_t vanilla,
                          uint32_t *out) {
    const uint32_t phys = pc & 0x1FFFFFFFu;
    for (int i = 0; i < ws_cull_keep_n; i++) {
        const WsCullKeepSite *site = &ws_cull_keep_sites[i];
        if (site->address != phys || site->expected != instr) continue;
        if (out) *out = psx_ws_cull_keep_result(vanilla, site->result);
        return 1;
    }
    return 0;
}

typedef struct {
    uint32_t address;
    uint32_t expected;
    uint32_t full_angle;
} WsAngleSite;
static WsAngleSite ws_angle_sites[WS_EXPLICIT_CULL_SITES_MAX];
static int ws_angle_n = 0;
static uint64_t ws_angle_calls = 0;
static uint64_t ws_angle_43_identity = 0;
static uint32_t ws_angle_max_vanilla = 0;
static uint32_t ws_angle_max_widened = 0;

void gpu_ws_set_angle_sites(const uint32_t *addresses,
                            const uint32_t *expected, const uint32_t *full_angles, int nsites) {
    if (nsites < 0) nsites = 0;
    if (nsites > WS_EXPLICIT_CULL_SITES_MAX)
        nsites = WS_EXPLICIT_CULL_SITES_MAX;
    ws_angle_n = nsites;
    for (int i = 0; i < nsites; i++) {
        ws_angle_sites[i].address = addresses[i] & 0x1FFFFFFFu;
        ws_angle_sites[i].expected = expected[i];
        ws_angle_sites[i].full_angle = full_angles ? full_angles[i] : 0u;
    }
    ws_angle_calls = 0;
    ws_angle_43_identity = 0;
    ws_angle_max_vanilla = 0;
    ws_angle_max_widened = 0;
}

uint32_t psx_ws_angle_widen(uint32_t vanilla) {
    ws_angle_calls++;
    const int margin = psx_ws_x_margin();
    if (margin <= 0) {
        ws_angle_43_identity++;
        return vanilla;
    }
    const uint32_t widened =
        psx_ws_widen_angle_q12(vanilla, margin);
    if (vanilla > ws_angle_max_vanilla)
        ws_angle_max_vanilla = vanilla;
    if (widened > ws_angle_max_widened)
        ws_angle_max_widened = widened;
    return widened;
}

uint32_t psx_ws_full_angle_widen(uint32_t vanilla) {
    ws_angle_calls++;
    const int margin = psx_ws_x_margin();
    if (margin <= 0) {
        ws_angle_43_identity++;
        return vanilla;
    }
    const uint32_t widened =
        psx_ws_widen_full_angle_q12(vanilla, margin, ws_disp_w());
    if (vanilla > ws_angle_max_vanilla)
        ws_angle_max_vanilla = vanilla;
    if (widened > ws_angle_max_widened)
        ws_angle_max_widened = widened;
    return widened;
}

int psx_ws_angle_site(uint32_t pc, uint32_t instr, uint32_t *out) {
    const uint32_t phys = pc & 0x1FFFFFFFu;
    for (int i = 0; i < ws_angle_n; i++) {
        const WsAngleSite *site = &ws_angle_sites[i];
        if (site->address != phys || site->expected != instr) continue;
        if (out)
            *out = (site->full_angle ? psx_ws_full_angle_widen : psx_ws_angle_widen)(
                (uint32_t)(int32_t)(int16_t)(instr & 0xFFFFu));
        return 1;
    }
    return 0;
}

typedef struct {
    uint32_t address;
    uint32_t expected;
    uint32_t cosine_threshold;
    uint8_t object_reg;
    uint8_t x_reg;
    uint8_t z_reg;
    uint8_t y_reg;
    uint8_t queue_guard;
    uint64_t calls;
    uint64_t identity_43;
    uint64_t vanilla_keep;
    uint64_t visible_keep;
    uint64_t guard_keep;
    uint64_t hysteresis_keep;
    uint64_t outside_reject;
    uint64_t queue_reject;
} WsAspectConeSite;

typedef struct {
    uint32_t site;
    uint32_t object;
    uint32_t last_seen_frame;
    uint8_t active;
} WsAspectConeState;

#define WS_ASPECT_CONE_STATE_CAP 512
static WsAspectConeSite ws_aspect_cone_sites[WS_EXPLICIT_CULL_SITES_MAX];
static int ws_aspect_cone_n = 0;
static uint32_t ws_aspect_cone_forward_addr = 0;
static uint32_t ws_aspect_cone_object_type_offset = 0;
static uint32_t ws_aspect_cone_hysteresis_pixels = 0;
static uint32_t ws_aspect_cone_queue_reserve = 0;
static uint32_t ws_aspect_cone_queue_count_addrs[3];
static uint32_t ws_aspect_cone_queue_capacities[3];
static uint32_t ws_aspect_cone_queue_type_masks[3];
static WsAspectConeState ws_aspect_cone_state[WS_ASPECT_CONE_STATE_CAP];
static int ws_aspect_cone_wide_latched = 0;
static uint64_t ws_aspect_cone_calls = 0;
static uint64_t ws_aspect_cone_43_identity = 0;
static uint64_t ws_aspect_cone_vanilla_keep = 0;
static uint64_t ws_aspect_cone_visible_keep = 0;
static uint64_t ws_aspect_cone_guard_keep = 0;
static uint64_t ws_aspect_cone_hysteresis_keep = 0;
static uint64_t ws_aspect_cone_outside_reject = 0;
static uint64_t ws_aspect_cone_queue_reject = 0;
static uint32_t ws_aspect_cone_queue_highwater[3];

void gpu_ws_set_aspect_cone(const uint32_t *addresses,
                            const uint32_t *expected,
                            const uint32_t *cosine_thresholds,
                            const uint32_t *object_regs,
                            const uint32_t *x_regs,
                            const uint32_t *z_regs,
                            const uint32_t *y_regs,
                            const uint32_t *queue_guards,
                            int nsites,
                            uint32_t forward_addr,
                            uint32_t object_type_offset,
                            uint32_t hysteresis_pixels,
                            uint32_t queue_reserve,
                            const uint32_t queue_count_addrs[3],
                            const uint32_t queue_capacities[3],
                            const uint32_t queue_type_masks[3]) {
    if (nsites < 0) nsites = 0;
    if (nsites > WS_EXPLICIT_CULL_SITES_MAX)
        nsites = WS_EXPLICIT_CULL_SITES_MAX;
    ws_aspect_cone_n = nsites;
    memset(ws_aspect_cone_sites, 0, sizeof(ws_aspect_cone_sites));
    for (int i = 0; i < nsites; i++) {
        ws_aspect_cone_sites[i].address = addresses[i] & 0x1FFFFFFFu;
        ws_aspect_cone_sites[i].expected = expected[i];
        ws_aspect_cone_sites[i].cosine_threshold =
            cosine_thresholds ? cosine_thresholds[i] : 0;
        ws_aspect_cone_sites[i].object_reg =
            (uint8_t)(object_regs ? object_regs[i] & 31u : 0u);
        ws_aspect_cone_sites[i].x_reg =
            (uint8_t)(x_regs ? x_regs[i] & 31u : 0u);
        ws_aspect_cone_sites[i].z_reg =
            (uint8_t)(z_regs ? z_regs[i] & 31u : 0u);
        ws_aspect_cone_sites[i].y_reg =
            (uint8_t)(y_regs ? y_regs[i] & 31u : 0u);
        ws_aspect_cone_sites[i].queue_guard =
            (uint8_t)(!queue_guards || queue_guards[i] != 0);
    }
    ws_aspect_cone_forward_addr = forward_addr;
    ws_aspect_cone_object_type_offset = object_type_offset;
    ws_aspect_cone_hysteresis_pixels = hysteresis_pixels;
    ws_aspect_cone_queue_reserve = queue_reserve;
    for (int i = 0; i < 3; i++) {
        ws_aspect_cone_queue_count_addrs[i] =
            queue_count_addrs ? queue_count_addrs[i] : 0;
        ws_aspect_cone_queue_capacities[i] =
            queue_capacities ? queue_capacities[i] : 0;
        ws_aspect_cone_queue_type_masks[i] =
            queue_type_masks ? queue_type_masks[i] : 0;
    }
    memset(ws_aspect_cone_state, 0, sizeof(ws_aspect_cone_state));
    ws_aspect_cone_wide_latched = 0;
    ws_aspect_cone_calls = 0;
    ws_aspect_cone_43_identity = 0;
    ws_aspect_cone_vanilla_keep = 0;
    ws_aspect_cone_visible_keep = 0;
    ws_aspect_cone_guard_keep = 0;
    ws_aspect_cone_hysteresis_keep = 0;
    ws_aspect_cone_outside_reject = 0;
    ws_aspect_cone_queue_reject = 0;
    memset(ws_aspect_cone_queue_highwater, 0,
           sizeof(ws_aspect_cone_queue_highwater));
}

static WsAspectConeSite *ws_aspect_cone_find(uint32_t address,
                                             uint32_t expected) {
    const uint32_t phys = address & 0x1FFFFFFFu;
    for (int i = 0; i < ws_aspect_cone_n; i++) {
        WsAspectConeSite *site = &ws_aspect_cone_sites[i];
        if (site->address == phys &&
            (expected == 0 || site->expected == expected))
            return site;
    }
    return NULL;
}

static WsAspectConeState *ws_aspect_cone_object_state(uint32_t site,
                                                       uint32_t object) {
    const uint32_t now = (uint32_t)s_frame_count;
    uint32_t slot = (((object >> 2) * 2654435761u) ^
                     ((site >> 2) * 2246822519u)) &
                    (WS_ASPECT_CONE_STATE_CAP - 1u);
    WsAspectConeState *oldest = NULL;
    for (uint32_t probe = 0; probe < 8; probe++) {
        WsAspectConeState *entry =
            &ws_aspect_cone_state[(slot + probe) &
                                  (WS_ASPECT_CONE_STATE_CAP - 1u)];
        if (entry->site == site && entry->object == object) {
            entry->last_seen_frame = now;
            return entry;
        }
        if (entry->object == 0 || now - entry->last_seen_frame > 120u) {
            entry->site = site;
            entry->object = object;
            entry->last_seen_frame = now;
            entry->active = 0;
            return entry;
        }
        if (!oldest ||
            entry->last_seen_frame < oldest->last_seen_frame)
            oldest = entry;
    }
    oldest->site = site;
    oldest->object = object;
    oldest->last_seen_frame = now;
    oldest->active = 0;
    return oldest;
}

static int ws_aspect_cone_queue_has_guard_room(uint32_t object) {
    if (object == 0) return 0;
    const uint8_t type =
        psx_read_byte(object + ws_aspect_cone_object_type_offset);
    if (type >= 32) return 1;
    const uint32_t bit = 1u << type;
    for (int i = 0; i < 3; i++) {
        if ((ws_aspect_cone_queue_type_masks[i] & bit) == 0) continue;
        const uint32_t cap = ws_aspect_cone_queue_capacities[i];
        const uint32_t reserve = ws_aspect_cone_queue_reserve;
        if (cap == 0 || ws_aspect_cone_queue_count_addrs[i] == 0)
            return 1;
        const uint32_t count =
            psx_read_half(ws_aspect_cone_queue_count_addrs[i]);
        return count < ((cap > reserve) ? cap - reserve : 0u);
    }
    return 1;
}

static void ws_aspect_cone_sample_queues(void) {
    /* The game clears each queue at frame start and appends as candidates are
     * accepted. Sample throughout the producer loop so the high-water mark
     * sees the final occupancy rather than only the first zero count. */
    for (int i = 0; i < 3; i++) {
        if (ws_aspect_cone_queue_count_addrs[i] == 0) continue;
        const uint32_t count =
            psx_read_half(ws_aspect_cone_queue_count_addrs[i]);
        if (count > ws_aspect_cone_queue_highwater[i])
            ws_aspect_cone_queue_highwater[i] = count;
    }
}

uint32_t psx_ws_aspect_cone_result(uint32_t site_address, uint32_t vanilla,
                                   uint32_t object, int32_t x, int32_t z,
                                   int32_t y) {
    WsAspectConeSite *site = ws_aspect_cone_find(site_address, 0);
    if (!site) return vanilla;

    ws_aspect_cone_calls++;
    site->calls++;
    const int total_margin = psx_ws_x_margin();
    if (total_margin <= 0) {
        ws_aspect_cone_43_identity++;
        site->identity_43++;
        if (ws_aspect_cone_wide_latched) {
            memset(ws_aspect_cone_state, 0, sizeof(ws_aspect_cone_state));
            ws_aspect_cone_wide_latched = 0;
        }
        return vanilla;
    }
    ws_aspect_cone_wide_latched = 1;
    ws_aspect_cone_sample_queues();

    WsAspectConeState *state =
        ws_aspect_cone_object_state(site->address, object);
    /* The guarded Tomba sites are signed reject predicates: zero falls
     * through to model participation, while one branches to rejection. */
    if (!vanilla) {
        state->active = 1;
        ws_aspect_cone_vanilla_keep++;
        site->vanilla_keep++;
        return 0;
    }

    const int visible_margin =
        (total_margin > ws_cull_guard_pixels)
            ? total_margin - ws_cull_guard_pixels : 0;
    const int32_t fx =
        (int16_t)psx_read_half(ws_aspect_cone_forward_addr + 0u);
    const int32_t fz =
        (int16_t)psx_read_half(ws_aspect_cone_forward_addr + 2u);
    const int32_t fy =
        (int16_t)psx_read_half(ws_aspect_cone_forward_addr + 4u);
    const uint32_t threshold = site->cosine_threshold;

    const int in_visible =
        psx_ws_aspect_cone_contains(x, z, y, fx, fz, fy, threshold,
                                    visible_margin);
    const int in_guard =
        !in_visible && psx_ws_aspect_cone_contains(
            x, z, y, fx, fz, fy, threshold, total_margin);
    const int in_hysteresis =
        !in_visible && !in_guard && state->active &&
        psx_ws_aspect_cone_contains(
            x, z, y, fx, fz, fy, threshold,
            total_margin + (int)ws_aspect_cone_hysteresis_pixels);

    if (!in_visible && !in_guard && !in_hysteresis) {
        state->active = 0;
        ws_aspect_cone_outside_reject++;
        site->outside_reject++;
        return 1;
    }
    if (!in_visible && site->queue_guard &&
        !ws_aspect_cone_queue_has_guard_room(object)) {
        state->active = 0;
        ws_aspect_cone_queue_reject++;
        site->queue_reject++;
        return 1;
    }
    state->active = 1;
    if (in_visible) {
        ws_aspect_cone_visible_keep++;
        site->visible_keep++;
    } else if (in_guard) {
        ws_aspect_cone_guard_keep++;
        site->guard_keep++;
    } else {
        ws_aspect_cone_hysteresis_keep++;
        site->hysteresis_keep++;
    }
    return 0;
}

int psx_ws_aspect_cone_site(CPUState *cpu, uint32_t pc, uint32_t instr,
                            uint32_t vanilla, uint32_t *out) {
    const WsAspectConeSite *site = ws_aspect_cone_find(pc, instr);
    if (!site) return 0;
    if (out) {
        *out = psx_ws_aspect_cone_result(
            pc, vanilla, cpu->gpr[site->object_reg],
            (int32_t)(int16_t)cpu->gpr[site->x_reg],
            (int32_t)(int16_t)cpu->gpr[site->z_reg],
            (int32_t)(int16_t)cpu->gpr[site->y_reg]);
    }
    return 1;
}

int psx_ws_x_margin(void) {
    if (ws_margin_override >= 0) return ws_margin_override;
    /* Native-wide: widen the world-space draw cull by the per-side reveal
     * (== the centering OFFSET in screen px) so the game SUBMITS the geometry
     * that previously fell outside the 4:3 cull window; the wide compositor then
     * rasterizes it into the revealed margins. Same recompiler emit sites as the
     * squash path ([widescreen.cull]); 0 at 4:3 so the cull stays byte-identical. */
    /* Unlike rendering/presentation, do not wait for game-mode detection here.
     * Tomba 2 builds its terrain-cell and actor spawn lists during scene load;
     * returning zero until the first 3D frame permanently bakes a 4:3 frustum
     * into those lists. */
    if (ws_native_wide_configured())
        return ws_nw_configured_offset() + ws_cull_guard_pixels;
    if (!ws_active()) return 0;
    return (160 * (ws_xden - ws_xnum) + ws_xnum / 2) / ws_xnum
           + ws_cull_guard_pixels;
}

int psx_ws_activation_margin(void) {
    const int margin = psx_ws_x_margin();
    return margin > 0 ? margin + ws_activation_guard_pixels : 0;
}
void gpu_ws_set_background_guard_pixels(int pixels) {
    if (pixels < 0) pixels = 0;
    if (pixels > 32768) pixels = 32768;
    ws_background_guard_pixels = pixels;
}

uint32_t psx_ws_shell_source_index(uint32_t index, uint32_t base_cols,
                                   uint32_t wide_cols) {
    if (psx_ws_x_margin() <= 0 || base_cols == 0u || wide_cols <= base_cols)
        return index;

    const uint32_t border = (wide_cols - base_cols) / 2u;
    const uint32_t row = index / wide_cols;
    const uint32_t col = index % wide_cols;

    /* Wrap the newly prepended/appended border across the stock finite grid.
     * For 6->8 this maps each axis [0..7] to [5,0,1,2,3,4,5,0]. The world
     * coordinates remain [-35..35]; only the descriptor lookup is remapped,
     * so every added cell is real geometry backed by an existing valid tile. */
    const uint32_t source_row =
        (row + base_cols - (border % base_cols)) % base_cols;
    const uint32_t source_col =
        (col + base_cols - (border % base_cols)) % base_cols;
    return source_row * base_cols + source_col;
}

int32_t psx_ws_player_x_bound(int32_t vanilla)
{
    const int margin = psx_ws_x_margin();
    if (margin <= 0) return vanilla;
    return (int32_t)(((int64_t)vanilla * (320 + 2 * margin)) / 320);
}

#define WS_SIGNED_BOUND_MAX 64
static uint32_t ws_signed_bound_addr[WS_SIGNED_BOUND_MAX];
static uint32_t ws_signed_bound_expected[WS_SIGNED_BOUND_MAX];
static int ws_signed_bound_count = 0;
void gpu_ws_set_signed_x_bound_sites(const uint32_t *addresses,
                                     const uint32_t *expected, int count) {
    if (count < 0) count = 0;
    if (count > WS_SIGNED_BOUND_MAX) count = WS_SIGNED_BOUND_MAX;
    ws_signed_bound_count = count;
    for (int i = 0; i < count; i++) {
        ws_signed_bound_addr[i] = addresses[i] & 0x1FFFFFFFu;
        ws_signed_bound_expected[i] = expected[i];
    }
}
int psx_ws_is_signed_x_bound_site(uint32_t pc, uint32_t instr) {
    const uint32_t phys = pc & 0x1FFFFFFFu;
    for (int i = 0; i < ws_signed_bound_count; i++)
        if (ws_signed_bound_addr[i] == phys && ws_signed_bound_expected[i] == instr)
            return 1;
    return 0;
}

/* ---- Capcom 2D background tile-loop widen ([widescreen.bg2d]) --------------
 * Mega Man X5/X6 use a pure-2D sprite engine that renders only a 4:3 (320px) field
 * of view — there is no overscan to "reveal." Its per-layer background renderer
 * (FUN_800270d0) draws `count` 16px tile columns × 16 rows from a start tile
 * column / start screen-x derived from the camera scroll. To produce a TRUE
 * wider FOV we widen that loop so it draws extra columns on BOTH sides of the
 * 320 view, filling the 16:9 reveal margins with real adjacent stage. The three
 * helpers below are hooked at the renderer's count / start-col / start-x
 * instructions by the recompiler (gen-time). They are IDENTITY unless native-
 * wide is engaged on a ~320 screen, so 4:3 (and the engine's own 512 hi-res
 * mode, which already draws 33 columns) stay byte-identical.
 *
 * LEFT = per-side reveal in whole 16px tile columns = ceil(nw_offset / 16). The
 * loop start moves LEFT columns earlier (tile col -LEFT in the 64-col ring,
 * screen-x -LEFT*16) and the count grows by 2*LEFT, so existing columns keep
 * their screen positions (stay aligned with objects/player) while new columns
 * are prepended left and appended right. The 64-column tile ring (mask 0x3f) is
 * far wider than the visible window, so the prepended columns fetch the correct
 * already-streamed adjacent tiles. */
static uint32_t g_bg2d_layer_base = 0x800971F8u;
static uint32_t g_bg2d_ring_base = 0x800A21B8u;
static uint32_t g_bg2d_map_size_addr = 0x800CD338u;
static uint32_t g_bg2d_layer_stride_addr = 0x8008EC10u;
static uint32_t g_bg2d_ring_cols = 64;
static uint32_t g_bg2d_layer_count = 3;
static uint32_t g_bg2d_layer_struct_stride = 0x54;
static uint32_t g_bg2d_packet_cap = 1000;
static int g_bg2d_native_cols = 21;
static int g_bg2d_parent_links = 1;

void gpu_ws_bg2d_configure(uint32_t layer_base, uint32_t ring_base,
                           uint32_t map_size_addr, uint32_t layer_stride_addr,
                           uint32_t ring_cols, uint32_t layer_count,
                           uint32_t layer_struct_stride, uint32_t packet_cap) {
    g_bg2d_layer_base = layer_base;
    g_bg2d_ring_base = ring_base;
    g_bg2d_map_size_addr = map_size_addr;
    g_bg2d_layer_stride_addr = layer_stride_addr;
    g_bg2d_ring_cols = ring_cols;
    g_bg2d_layer_count = layer_count;
    g_bg2d_layer_struct_stride = layer_struct_stride;
    g_bg2d_packet_cap = packet_cap;
}

void gpu_ws_bg2d_set_parent_links(int on) {
    g_bg2d_parent_links = on ? 1 : 0;
}

static int ws_bg2d_left_cols(void) {
    if (!ws_native_wide_active()) return 0;
    /* Only the ~320 gameplay mode; the engine's 512 hi-res mode (title) draws
     * its own 33 columns and centres itself — never double-shift it. */
    if (ws_disp_w() > 384) return 0;
    int off = ws_nw_offset();           /* per-side reveal in screen px */
    if (off <= 0) return 0;
    return (off + 15) / 16;             /* ceil to whole tile columns */
}
/* Column count: base + both-side reveal. */
static void mmx6_bg_refill_tick(void);   /* defined below (ring-freshness fix) */
int psx_ws_bg2d_cols(int base) {
    g_bg2d_native_cols = base;
    mmx6_bg_refill_tick();
    return base + 2 * ws_bg2d_left_cols();
}
/* Start tile column: refill before the first column is consumed, then begin LEFT
 * earlier in the ring. The count hook retains the same tick for layouts that load
 * their loop bound before calculating the starting column. */
int psx_ws_bg2d_startcol(int col, unsigned mask) {
    mmx6_bg_refill_tick();
    return (col - ws_bg2d_left_cols()) & (int)mask;
}
/* Start screen-x: LEFT*16 further left. */
int psx_ws_bg2d_startx(int x)        { return x - ws_bg2d_left_cols() * 16; }

/* Tile-RING STREAMER widen (same [widescreen.bg2d], FUN_800273e4). The renderer
 * above now draws LEFT extra columns each side, but the engine's 64-column tile
 * ring is only refreshed at its leading edge: the streamer re-streams ONE column
 * per side per frame at world-X scrollX-16 (left) and scrollX+16+width (right),
 * so the columns the widened renderer reaches are never populated (they show
 * empty=black or stale=old tiles, the "stale margins"). Push the streamed left/
 * right edge out by LEFT*16 so the ring stays valid across the widened window as
 * the camera scrolls (the incremental streamer fills each newly-leading column).
 * Identity (no extra streaming) at 4:3 / 512 hi-res, so the ring is byte-identical
 * there. The 64-col ring has ample slack (visible ~21 cols) for ±LEFT more. */
int psx_ws_bg2d_stream_left(int x)  { return x - ws_bg2d_left_cols() * 16; }
int psx_ws_bg2d_stream_right(int x) { return x + ws_bg2d_left_cols() * 16; }
int psx_ws_bg2d_undercap(int counter, int native_cap) {
    int cap = ws_bg2d_left_cols() > 0 ? (int)g_bg2d_packet_cap : native_cap;
    return counter < cap;
}

/* NOT MMX6-only, and NOT dead -- see the survey note on the declarations in
 * runtime/include/gpu.h. Live generated code in CrashBash, MegaManX5 and Tsumu
 * calls these, and seven repos call psx_ws_mmx6_bg_undercap below. The mmx6 in
 * the name is historical; the recompiler emits these names for any title with
 * a [widescreen.bg2d] block. Renaming means touching code_generator.cpp, which
 * rolls the overlay cache tag for every game. */
int psx_ws_mmx6_bg_cols(int base)       { return psx_ws_bg2d_cols(base); }
int psx_ws_mmx6_bg_startcol(int col)    { return psx_ws_bg2d_startcol(col, 0x3fu); }
int psx_ws_mmx6_bg_startx(int x)        { return psx_ws_bg2d_startx(x); }
int psx_ws_mmx6_bg_stream_left(int x)   { return psx_ws_bg2d_stream_left(x); }
int psx_ws_mmx6_bg_stream_right(int x)  { return psx_ws_bg2d_stream_right(x); }

/* Called at entry to MMX6's full tile-ring initializer (FUN_800269F4). The
 * independent layers invoke it only when stage/background data is dirty; gate
 * by frame because up to three layers initialize together. This is the exact
 * point where pixels retained from the old stage cease to be meaningful. */
void psx_ws_mmx6_bg_stage_init(void) {
    static uint32_t last_frame = 0xFFFFFFFFu;
    uint32_t frame = (uint32_t)s_frame_count;
    if (!ws_clear_reveal || ws_mode != 2 || frame == last_frame) return;
    last_frame = frame;
    g_mmx6_void_generation++;
    ws_clear_all_reveal_margins();
}

/* Retired packet-buffer relocation hooks. These symbols remain part of the
 * generated-code ABI; their bodies preserve the committed guest-widen path. */
int psx_ws_mmx6_bg_bufbase(int addr) {
    return addr;
}

int psx_ws_mmx6_bg_undercap(int counter) {
    return psx_ws_bg2d_undercap(counter, 1000);
}

/* ===== MMX6 BG tile-ring freshness fix ([widescreen.bg2d]) ================== *
 * The widened renderer (FUN_800270d0) draws LEFT extra tile columns on each side of
 * the 320 view, but the engine's streamer (FUN_800273e4 -> FUN_800274a0) only
 * refreshes ONE column per side per frame at the leading edge. On scene entry or
 * fast horizontal scroll the inner reveal columns therefore hold STALE tiles from a
 * previous scroll position (different scrollY) -> real-but-misplaced tiles spilling
 * up-and-left (the "staircase"). 4:3 is unaffected (it draws only the 21 columns the
 * engine keeps streamed). Fix: before the renderer draws, re-stream EVERY tile column
 * of the widened window for all 3 layers, so the render window and the ring-refresh
 * window are the same window. This is a faithful clone of FUN_800274a0's inner
 * metatile->ring fill, MINUS the scrollX wrap-bookkeeping writes (those drive the
 * engine's own incremental streamer; perturbing them would desync its leading edge).
 * Off-map columns fill tile 0 (the renderer skips them) = the engine's own void; at a
 * horizontal map-loop seam (engine early-return) we skip the column. Gated on
 * native-wide + ~320 mode, so 4:3 and the 512 hi-res title stay byte-identical. */
extern void psx_write_half(uint32_t addr, uint16_t val);

static void bg2d_clear_column(int layer, int ringcol, int worldY) {
    int rows = 0x12;
    if (worldY < 0) { worldY = 0; rows = 0x11; }
    int wrapY = worldY - (((worldY < 0) ? worldY + 0x1ff : worldY) >> 9) * 0x200;
    int ringrow = ((wrapY < 0) ? wrapY + 0xf : wrapY) >> 4;
    uint32_t ringbase = g_bg2d_ring_base
                      + (uint32_t)layer * (g_bg2d_ring_cols * 64u);
    for (int i = 0; i < rows; i++) {
        uint32_t cell = ringbase
                      + (uint32_t)((ringcol & (int)(g_bg2d_ring_cols - 1u)) * 2)
                      + (uint32_t)((ringrow & 0x1f) * (int)(g_bg2d_ring_cols * 2u));
        psx_write_half(cell, 0);
        ringrow = (ringrow + 1) & 0x1f;
    }
}

/* Faithful clone of FUN_800274a0's inner fill: stream one tile column at guest pixel
 * (worldX, worldY) of `layer` into the 64x32 ring. Compares mirror the engine's sltu
 * (UNSIGNED). When write!=0 the tiles are written to the ring; when write==0 they are
 * compared against the live ring (validation), counting *cmp_total / *cmp_bad. Returns
 * 1 if the column was streamed, 0 if skipped (map-loop seam early-return). */
static int bg2d_fill_column(int layer, int worldX, int worldY, int scrollX, int write,
                             int *cmp_total, int *cmp_bad) {
    /* The guest column streamer returns immediately for negative world X. Do
     * not wrap it into the far edge of the map, which produces repeated blocks
     * in the left reveal near a level boundary. */
    if (worldX < 0) return 0;
    uint32_t lbase = g_bg2d_layer_base + (uint32_t)layer * g_bg2d_layer_struct_stride;
    int rows = 0x12;
    if (worldY < 0) { worldY = 0; rows = 0x11; }
    int32_t metaCol = ((worldX < 0) ? worldX + 0xff : worldX) >> 8;     /* t1 */
    int32_t metaRow = ((worldY < 0) ? worldY + 0xff : worldY) >> 8;     /* t4 */
    int worldPeriod = (int)g_bg2d_ring_cols * 16;
    int worldShift = 0;
    for (int n = worldPeriod; n > 1; n >>= 1) worldShift++;
    int wrapX = worldX
              - (((worldX < 0) ? worldX + worldPeriod - 1 : worldX) >> worldShift)
                * worldPeriod;
    int colsh = ((wrapX < 0) ? wrapX + 0xf : wrapX) >> 4;               /* t7 = wrapX>>4 */
    int ringcol = colsh & (int)(g_bg2d_ring_cols - 1u);
    int tcolInMeta = colsh & 0xf;                                       /* s0 = t7 & 0xf */
    int wrapY = worldY - (((worldY < 0) ? worldY + 0x1ff : worldY) >> 9) * 0x200;
    int ringrow = ((wrapY < 0) ? wrapY + 0xf : wrapY) >> 4;             /* a2 */
    int trowInMeta = ringrow & 0xf;                                     /* t3 */

    int mapLeft  = psx_read_byte(lbase + 0x4d);
    int mapRight = psx_read_byte(lbase + 0x4e);
    /* C integer division toward zero makes worldX -255..-1 resolve to metatile
     * column 0 below. The native 4:3 streamer never requests those coordinates,
     * but the widened left window does at a stage starting on mapLeft. Treat
     * them as finite-map void before the engine's loop/wrap bookkeeping. */
    if (worldX < mapLeft * 0x100)
        return 2;
    if ((uint32_t)metaCol < (uint32_t)mapLeft) {
        metaCol = metaCol + 1 + (mapRight - mapLeft);
        if (scrollX <= (mapLeft - 1) * 0x100) {
            /* The native renderer never sees this column, so the engine leaves
             * its ring slot alone. Report finite-map void to the DMA-start
             * cleanup without mutating ring slots canonical draws can alias. */
            return 2;   /* finite-map void, not merely a normal streamed column */
        }
    }
    if ((uint32_t)mapRight < (uint32_t)metaCol) {
        metaCol = (metaCol - 1 - mapRight) + mapLeft;
        if ((mapRight + 1) * 0x100 <= scrollX) {
            return 2;
        }
    }
    int mapW = psx_read_byte(g_bg2d_map_size_addr);
    uint32_t mapBase  = psx_read_word(0x1F800004u);
    uint32_t metaBase = psx_read_word(0x1F800008u);
    if (mapBase == 0 || metaBase == 0 || mapW <= 0) return 0;
    int layerStride = (uint16_t)psx_read_half(g_bg2d_layer_stride_addr);

    /*
     * The Capcom streamer has no map-height field or vertical bounds check.
     * After normalizing negative worldY to zero it indexes rows as
     *   layer*stride + mapW*metaRow + metaCol
     * directly. Treating map_size_addr+1 as a guessed height rejects every
     * MMX4 column because that adjacent byte is zero.
     */
    int metaIdx = psx_read_byte(
        mapBase + (uint32_t)(layer * layerStride + mapW * metaRow + metaCol));

    uint32_t ringbase = g_bg2d_ring_base
                      + (uint32_t)layer * (g_bg2d_ring_cols * 64u);
    for (int i = 0; i < rows; i++) {
        uint32_t cell = ringbase + (uint32_t)(ringcol * 2)
                      + (uint32_t)((ringrow & 0x1f) * (int)(g_bg2d_ring_cols * 2u));
        uint16_t tile = psx_read_half(metaBase + (uint32_t)metaIdx * 0x200u
                                      + (uint32_t)(trowInMeta * 0x20) + (uint32_t)(tcolInMeta * 2));
        if (write) {
            psx_write_half(cell, tile);
        } else if (cmp_total) {
            (*cmp_total)++;
            if (psx_read_half(cell) != tile && cmp_bad) (*cmp_bad)++;
        }
        ringrow = (ringrow + 1) & 0x1f;
        if (++trowInMeta == 0x10) {
            trowInMeta = 0;
            metaRow++;
            metaIdx = psx_read_byte(
                mapBase +
                (uint32_t)(layer * layerStride + mapW * metaRow + metaCol));
        }
    }
    return 1;
}

static int  g_mmx6_freshfix   = 1;   /* re-stream the widened window each frame (the fix) */
static long g_mmx6_refill_cols = 0;  /* columns streamed in the last refill (diag) */
static uint32_t g_mmx6_refill_frame = 0xFFFFFFFFu;  /* frame of the last refill (once/frame) */
void gpu_ws_mmx6_set_freshfix(int on) { g_mmx6_freshfix = on ? 1 : 0; }
int  gpu_ws_mmx6_freshfix_get(void)   { return g_mmx6_freshfix; }
long gpu_ws_mmx6_refill_cols(void)    { return g_mmx6_refill_cols; }

/* Re-stream every tile column of the widened window for every BG layer. Independent
 * layers use their own scroll; parent-linked layers use the same combined scroll
 * that the renderer uses to index their ring. The guest's incremental streamer
 * skips linked layers because their native 4:3 window is prefilled, but the newly
 * revealed columns still need to be populated here. worldY = scrollY - 0x10 mirrors
 * the driver. ci spans the renderer's widened span [-LEFT, 20+LEFT].
 * No-op at 4:3 / 512 hi-res (left==0). Idempotent over the native columns the engine
 * already streamed correctly, so re-streaming them is harmless. */
void psx_ws_mmx6_bg_refill_all(void) {
    if (!g_mmx6_freshfix) return;
    if (!ws_native_wide_active() || ws_disp_w() > 384) return;
    int left = ws_bg2d_left_cols();
    if (left <= 0) return;
    g_mmx6_refill_cols = 0;
    for (uint32_t layer = 0; layer < g_bg2d_layer_count; layer++) {
        uint32_t lbase = g_bg2d_layer_base + layer * g_bg2d_layer_struct_stride;
        int sx = (int16_t)psx_read_half(lbase + 0xa);
        int sy = (int16_t)psx_read_half(lbase + 0xe);
        int8_t parent = (int8_t)psx_read_byte(lbase + 0x52);
        if (g_bg2d_parent_links &&
            parent >= 0 && (uint32_t)(uint8_t)parent < g_bg2d_layer_count) {
            uint32_t pbase = g_bg2d_layer_base
                           + (uint32_t)(uint8_t)parent * g_bg2d_layer_struct_stride;
            sx += (int16_t)psx_read_half(pbase + 0xa);
            sy += (int16_t)psx_read_half(pbase + 0xe);
        }
        int sxr = sx;
        if (sxr < 0) sxr += 0xf;
        int start_col = sxr >> 4;
        for (int ci = -left; ci < g_bg2d_native_cols + left; ci++) {
            int world_x = sx + ci * 16;
            if (world_x < 0) {
                bg2d_clear_column((int)layer, start_col + ci, sy - 0x10);
                continue;
            }
            if (bg2d_fill_column((int)layer, world_x, sy - 0x10,
                                 sx, 1, NULL, NULL))
                g_mmx6_refill_cols++;
        }
    }
}

/* Trigger the once-per-frame widened-window refill. Both renderer setup hooks call
 * this so differing instruction order between games still refreshes the ring before
 * the first widened column is consumed. */
static void mmx6_bg_refill_tick(void) {
    uint32_t f = (uint32_t)s_frame_count;
    if (f == g_mmx6_refill_frame) return;
    g_mmx6_refill_frame = f;
    psx_ws_mmx6_bg_refill_all();
}

/* Validation harness (debug mmx6_freshfix {validate:1}): for the NATIVE 21 columns —
 * which the engine streams correctly — run the clone in compare-only mode against the
 * live ring. Proves the clone is byte-exact before the refill (which overwrites the
 * ring) is trusted. Returns total cells compared; *bad = mismatches. */
int gpu_ws_mmx6_validate(int *bad_out) {
    int total = 0, bad = 0;
    for (uint32_t layer = 0; layer < g_bg2d_layer_count; layer++) {
        uint32_t lbase = g_bg2d_layer_base + layer * g_bg2d_layer_struct_stride;
        int sx = (int16_t)psx_read_half(lbase + 0xa);
        int sy = (int16_t)psx_read_half(lbase + 0xe);
        int8_t parent = (int8_t)psx_read_byte(lbase + 0x52);
        if (g_bg2d_parent_links &&
            parent >= 0 && (uint32_t)(uint8_t)parent < g_bg2d_layer_count) {
            uint32_t pbase = g_bg2d_layer_base
                           + (uint32_t)(uint8_t)parent * g_bg2d_layer_struct_stride;
            sx += (int16_t)psx_read_half(pbase + 0xa);
            sy += (int16_t)psx_read_half(pbase + 0xe);
        }
        for (int ci = 0; ci < g_bg2d_native_cols; ci++)
            bg2d_fill_column((int)layer, sx + ci * 16, sy - 0x10,
                             sx, 0, &total, &bad);
    }
    if (bad_out) *bad_out = bad;
    return total;
}

/* Shared render-funnel screen-X cull widening ([widescreen.cull] auto_screen_x),
 * called identically by the gcc emit and the interpreter so every
 * overlay execution path widens the same way. sx = the GTE screen-X as loaded by
 * the guest's lhu (low 16 bits significant); imm = the original bound (0x140 /
 * 0x141). Returns the sltiu verdict (1 = on-screen/keep). Sign-extends sx and
 * shifts by +margin so BOTH 16:9 margins pass; at 4:3 margin==0 so it reduces
 * bit-for-bit to the vanilla `(uint16)sx < imm`. */
int psx_ws_cull_sltiu(uint32_t sx, uint32_t imm) {
    int m = psx_ws_x_margin();
    return ((uint32_t)((int32_t)(int16_t)(uint16_t)sx + m)
            < (uint32_t)((int32_t)imm + 2 * m)) ? 1 : 0;
}

/* Signed right-edge widen for the min/max funnel idiom (`slti v, minSX, W`):
 * the paired LEFT edge is a separate bltz (psx_ws_cull_bltz below), so this
 * bound moves out by ONE margin only. Operand is an already sign-extended /
 * computed 32-bit screen X. Identity at margin 0 (4:3). */
int psx_ws_cull_slti(uint32_t sx, uint32_t imm) {
    return ((int32_t)sx < (int32_t)imm + psx_ws_x_margin()) ? 1 : 0;
}

/* Signed fixed lower-bound widen (`slti v, x, -W`): move the reject edge left
 * by one live reveal margin. The encoded immediate must be sign-extended. */
int psx_ws_cull_slti_lower(uint32_t sx, uint32_t imm) {
    int32_t bound = (int32_t)(int16_t)(uint16_t)imm;
    return ((int32_t)sx < bound - psx_ws_x_margin()) ? 1 : 0;
}

/* Signed left-edge widen for the funnel's `bltz maxSX, reject`: reject only
 * when the prim ends left of the REVEALED edge (maxSX < -margin). Returns the
 * branch predicate. Identity at margin 0 (4:3). */
int psx_ws_cull_bltz(uint32_t v) {
    return ((int32_t)v < -psx_ws_x_margin()) ? 1 : 0;
}

int psx_ws_background_cull_margin(void) {
    const int margin = psx_ws_x_margin();
    return margin > 0 ? margin + ws_background_guard_pixels : 0;
}

int psx_ws_background_cull_bltz(uint32_t v) {
    return ((int32_t)v < -psx_ws_background_cull_margin()) ? 1 : 0;
}
int psx_ws_cull_vxrange(uint32_t x, uint32_t imm) {
    int32_t margin = psx_ws_x_margin();
    uint32_t bound = (uint32_t)(int32_t)(int16_t)(uint16_t)imm;
    return (((x + (uint32_t)margin) & 0xFFFFu) <
            (bound + 2u * (uint32_t)margin)) ? 1 : 0;
}

/* ---- Cull signature configuration ([widescreen.cull] screen_w_imms /
 * screen_h_imms). The width/height immediates are per-game (Tomba: 0x140/0x141
 * + 0xE0/0xF1 on a 320 display; Ape Escape: 0x181 + 0xF1 on 368). Defaults
 * keep the original Tomba signature so existing configs are unchanged. The
 * sets are consulted by the shared detector on every backend (interp;
 * the recompiler reads the same config at gen time). */
static uint32_t ws_cull_w_imms[8] = { 0x140, 0x141 };
static int      ws_cull_w_n = 2;
static uint32_t ws_cull_h_imms[8] = { 0xE0, 0xF1 };
static int      ws_cull_h_n = 2;
void gpu_ws_set_cull_imms(const uint32_t *w, int nw, const uint32_t *h, int nh) {
    if (w && nw > 0) {
        if (nw > 8) nw = 8;
        for (int i = 0; i < nw; i++) ws_cull_w_imms[i] = w[i];
        ws_cull_w_n = nw;
    }
    if (h && nh > 0) {
        if (nh > 8) nh = 8;
        for (int i = 0; i < nh; i++) ws_cull_h_imms[i] = h[i];
        ws_cull_h_n = nh;
    }
}
int psx_ws_is_cull_w_imm(uint32_t imm) {
    return psx_ws_cull_imm_in(imm, ws_cull_w_imms, ws_cull_w_n);
}

/* ---- Runtime gates for the pattern-scanned widescreen hooks. The interp
 * derives widen sites by scanning live code; that derivation must honor
 * the SAME per-game [widescreen.cull] opt-ins the recompiler emit does. These
 * default OFF: a title that never opted in must never have its code
 * pattern-scanned and rewritten (an ungated backdrop false positive rewrites a
 * live GPR = wild-jump fatal — the exact class this gate closes). Set from
 * game.toml at startup (main.cpp). */
static int ws_auto_cull_on_cfg = 0;
static int ws_auto_backdrop_on_cfg = 0;
void gpu_ws_set_auto_hooks(int cull_on, int backdrop_on) {
    ws_auto_cull_on_cfg     = cull_on ? 1 : 0;
    ws_auto_backdrop_on_cfg = backdrop_on ? 1 : 0;
}
int psx_ws_auto_cull_on(void) { return ws_auto_cull_on_cfg; }

/* Detect the GTE screen-extent trivial-reject signature in a run of
 * instruction words: at least one width compare AND one height compare
 * (slti or sltiu, immediates from the configured sets). Lets the
 * interpreter gate the cull-widening to real render funnels (a lone width
 * compare elsewhere must stay vanilla). Same shared scan the recompiler's
 * func_has_screen_extent_cull uses (ws_cull_detect.h). */
int psx_ws_func_has_screen_cull(const uint32_t *words, int n) {
    return psx_ws_cull_scan(words, n, ws_cull_w_imms, ws_cull_w_n,
                            ws_cull_h_imms, ws_cull_h_n);
}

/* Classify words[idx] as an X left-edge reject bltz (shared structural
 * detector, runtime imm sets). Caller qualifies the window first. */
int psx_ws_cull_bltz_at(const uint32_t *words, int n, int idx) {
    return psx_ws_cull_bltz_here(words, n, idx, ws_cull_w_imms, ws_cull_w_n);
}

/* Widescreen backdrop screen-X correction ([widescreen.backdrop] x_sites).
 * The parallax 2D backdrop layer (ocean/cloud/mountain/grass — overlay actor
 * handlers e.g. 0x801216BC) computes its screen-X in pure integer math
 * (screenX = (worldX - camX) >> parallax) and NEVER goes through the GTE, so
 * the GTE X-squash (gte_set_display_aspect) that gives 3D the wider 16:9 FOV
 * does not touch it. The recompiler emits this on each handler's final
 * screenX store so the backdrop is squashed by the SAME factor around the
 * screen centre: a far piece whose 4:3 screenX sat past the 320px edge (and
 * was GPU-clipped → the blue void / half-rectangles at the edges) is pulled
 * in to cover the revealed FOV. Identity at 4:3 / boot / FMV / full-2D (the
 * exact ws_active() predicate the GTE squash uses), so one build serves both.
 * In native-wide mode there is nothing to squash (the 4:3 frame is presented
 * with side reveal instead), so the same sites are STRETCHED about the screen
 * centre by (disp_w + nw_extra) / disp_w: a 4:3-authored backdrop then covers
 * the widened frame instead of leaving unpainted margins (Xenogears battle
 * mountain panels — pre-calculated POLY_FT4 screen coords stored by main-EXE
 * `sh` sites, wtrace-evidenced).
 * x is the int16 screenX the handler was about to store. */
int psx_ws_backdrop_x(int x) {
    if (ws_native_wide_active()) {
        int32_t W = (int32_t)ws_disp_w();
        int32_t extra = ws_nw_extra();
        int32_t cx = W / 2;
        int32_t d = (int16_t)x - cx;
        return (int)(cx + (d * (W + extra) + (d >= 0 ? W / 2 : -W / 2)) / W);
    }
    if (!ws_active()) return (int16_t)x;
    int32_t cx = ws_disp_w() / 2;                 /* screen centre (=160 @ 320) */
    return ws_scale_about((int16_t)x, cx);
}

/* Backdrop PRELOAD predicate + value substitution ([widescreen.cull]
 * auto_backdrop). The recompiler/interp detect each scrolling-backdrop
 * column-window generator (see ws_backdrop_detect.h) and route its window START
 * and END bounds through psx_ws_backdrop_value(). When native-wide is engaged we
 * WIDEN the camera-tracked window by the 16:9 reveal: the START (left) bound
 * moves left by `margin`, the END (right) bound moves right by `margin`, where
 * margin is the per-side reveal in COLUMNS. The window of window_cols columns
 * spans (at least) the full display width, so reveal_cols = window_cols *
 * reveal_px / display_px = window_cols * nw_offset / disp_w (+slack). This draws
 * ONLY the now-visible columns (no whole-row overdraw, no fixed cap), and the
 * generator's own low/high clamps still bound it at the level edges. Gated on
 * native-wide only (NOT squash: that path uses psx_ws_backdrop_x()). Returns
 * `orig` unchanged at 4:3 / squash / boot / FMV, so 4:3 stays byte-identical. */
int psx_ws_backdrop_preload(void) {
    return ws_auto_backdrop_on_cfg && ws_native_wide_active();
}

/* Live-tunable widen amount (set via the `ws_backdrop_margin` debug command):
 *   <0  => WHOLE-ROW preload: START->0, END->extent-1 (max generous)
 *    0  => identity: no widening, native-wide still on (A/B the effect)
 *   >0  => widen the camera-tracked window by N columns each side (bounded)
 * Default is a safe-but-generous bounded value; dialed live while debugging so
 * the widen strategy can be tuned without a rebuild. */
int g_ws_bd_margin = 0;   /* column preload proven irrelevant to the void; default off */
/* Set to 1 by the interpreter around its psx_ws_backdrop_value call so the value
 * function does NOT also ring-note: the interp records a richer entry (live
 * extent / camera / DL count). Native cache-DLL calls leave it 0, so the value
 * function notes them itself -- that is how the ring sees native execution. */
int g_ws_bd_from_interp = 0;

uint32_t psx_ws_backdrop_value(uint32_t orig, int is_end, int window_cols) {
    if (!psx_ws_backdrop_preload()) return orig;   /* 4:3 -> byte-identical */
    if (window_cols < 0) window_cols = -window_cols;
    int      m   = g_ws_bd_margin;
    int      from_interp = g_ws_bd_from_interp;
    g_ws_bd_from_interp = 0;                        /* consume one-shot flag */
    uint32_t finalv;
    if (m < 0) {
        /* Whole-row: the generator's shared clamps (START<0 -> 0; END>=extent ->
         * extent-1) pin the loop to [0, extent-1]. Bounded because `extent` is a
         * byte and the DL count is a byte (row <= 255 cols). */
        enum { WS_BD_END_SENTINEL = 0x7FFF };
        finalv = is_end ? (uint32_t)WS_BD_END_SENTINEL : 0u;
    } else if (m == 0) {
        finalv = orig;                              /* effect off (still recorded) */
    } else {
        finalv = is_end ? (orig + (uint32_t)m) : (orig - (uint32_t)m);
    }
    /* Single chokepoint for every path (interp hook, native cache-DLL via the
     * overlay callback). The interp records its own richer entry, so skip
     * here when it set the flag; native-DLL calls (flag 0) are recorded here with
     * pc/extent/camera = 0 -- which is how the ring sees native execution. */
    if (!from_interp)
        psx_ws_backdrop_ring_note(0u, is_end ? 2 /*WS_BD_END*/ : 1 /*WS_BD_START*/,
                                  window_cols, orig, finalv, 0, 0, 0, 0u, 0u);
    return finalv;
}

/* ---- auto_backdrop diagnostic ring (always-on; see BACKDROP_PRELOAD.md) -----
 * Every backdrop-window rewrite (interp or native) is recorded here so the live
 * tile-row extent, the camera-tracked bounds, and exactly WHICH of a scene's
 * windows fire can be read back via the `ws_backdrop_ring` debug command --
 * query the ring for the window of interest, never pause/step. The recorder is
 * fed by the interpreter (which has the live CPU state: s7=extent, the DL count,
 * and the scratchpad camera-X) at the rewrite site. */
typedef struct {
    uint32_t frame, pc, orig, finalv, base, dl;
    int      kind, wcols, extent, camx, count;
} WsBdRingEnt;
#define WS_BD_RING_CAP 512
static WsBdRingEnt s_bd_ring[WS_BD_RING_CAP];
static uint32_t    s_bd_ring_seq = 0;

void psx_ws_backdrop_ring_note(uint32_t pc, int kind, int wcols, uint32_t orig,
                               uint32_t finalv, int extent, int camx, int count,
                               uint32_t base, uint32_t dl) {
    WsBdRingEnt *e = &s_bd_ring[s_bd_ring_seq & (WS_BD_RING_CAP - 1)];
    e->frame  = (uint32_t)s_frame_count; e->pc = pc; e->kind = kind; e->wcols = wcols;
    e->orig   = orig; e->finalv = finalv; e->extent = extent; e->camx = camx; e->count = count;
    e->base   = base; e->dl = dl;
    s_bd_ring_seq++;
}

int psx_ws_backdrop_ring_json(char *buf, int cap) {
    int n = (int)(s_bd_ring_seq < WS_BD_RING_CAP ? s_bd_ring_seq : WS_BD_RING_CAP);
    uint32_t start = s_bd_ring_seq - (uint32_t)n;
    int off = snprintf(buf, (size_t)cap, "\"seq\":%u,\"n\":%d,\"ents\":[", s_bd_ring_seq, n);
    for (int i = 0; i < n && off < cap - 200; i++) {
        WsBdRingEnt *e = &s_bd_ring[(start + (uint32_t)i) & (WS_BD_RING_CAP - 1)];
        off += snprintf(buf + off, (size_t)(cap - off),
            "%s{\"f\":%u,\"pc\":\"%08x\",\"k\":%d,\"wc\":%d,\"o\":%d,\"fin\":%d,\"ext\":%d,\"cam\":%d,\"cnt\":%d,\"base\":\"%08x\",\"dl\":\"%08x\"}",
            i ? "," : "", e->frame, e->pc, e->kind, e->wcols,
            (int)(int16_t)e->orig, (int)(int16_t)e->finalv, e->extent, e->camx, e->count,
            e->base, e->dl);
    }
    off += snprintf(buf + off, (size_t)(cap - off), "]");
    return off;
}

/* Backdrop store-site registry. The [widescreen.backdrop] x_sites are emitted
 * into native cache-DLL code by the recompiler, but overlay code very often
 * runs INTERPRETED (no DLL loaded), where the emit can't reach. So the runtime
 * also registers the same site PCs here and the dirty-RAM interpreter applies
 * psx_ws_backdrop_x() at those `sh` PCs — same transform, both paths. Tiny set;
 * a linear scan per matching SH is negligible. */
#define WS_BACKDROP_SITES_MAX 16
static uint32_t ws_backdrop_sites[WS_BACKDROP_SITES_MAX];
static int      ws_backdrop_site_n = 0;

void psx_ws_set_backdrop_sites(const uint32_t* pcs, int n) {
    ws_backdrop_site_n = 0;
    if (!pcs) return;
    for (int i = 0; i < n && ws_backdrop_site_n < WS_BACKDROP_SITES_MAX; i++)
        ws_backdrop_sites[ws_backdrop_site_n++] = pcs[i] & 0x1FFFFFFFu;
}

int psx_ws_is_backdrop_site(uint32_t pc) {
    if (!ws_backdrop_site_n) return 0;
    pc &= 0x1FFFFFFFu;
    for (int i = 0; i < ws_backdrop_site_n; i++)
        if (ws_backdrop_sites[i] == pc) return 1;
    return 0;
}

/* Snapshot live widescreen state for the TCP gpu_state diagnostic. Mirrors
 * the predicates above so a probe can see, mid-gameplay, whether the squash
 * and the cull-margin are actually engaged (8C). */
void gpu_ws_get_debug(GpuWsDebug* out) {
    if (!out) return;
    out->configured        = ws_configured();
    out->active            = ws_active();
    out->game_mode         = ws_game_mode();
    out->present_native_43 = gpu_ws_present_native_43();
    out->x_margin          = psx_ws_x_margin();
    out->activation_margin = psx_ws_activation_margin();
    out->xnum              = ws_xnum;
    out->xden              = ws_xden;
    out->mode              = ws_mode;
    out->nw_extra          = ws_nw_extra();
    out->cur_frame         = s_frame_count;
    out->last_tag_frame    = ws_last_tag_stamp;
    out->last_3d_frame     = ws_last_3d_stamp;
    out->gte_verts         = ws_gte_prev_verts;
    out->last_world3d_frame = ws_sust_world3d_stamp;
    out->ovh_prims         = ws_ovh_prev;
    out->last_ovh_frame    = ws_sust_ovh_stamp;
    out->auto_ui_squash    = ws_auto_ui_squash;
    out->auto_ui_dense     = ws_auto_ui_dense;
    out->auto_ui_ot_rank   =
        ws_ui_prepass_rank != 0xFFFFu ? ws_ui_prepass_rank : UINT32_MAX;
    out->auto_ui_candidates = ws_auto_ui_candidate_count;
    out->auto_ui_transforms = ws_auto_ui_transform_count;
    out->aspect_cone_calls = ws_aspect_cone_calls;
    out->aspect_cone_43_identity = ws_aspect_cone_43_identity;
    out->aspect_cone_vanilla_keep = ws_aspect_cone_vanilla_keep;
    out->aspect_cone_visible_keep = ws_aspect_cone_visible_keep;
    out->aspect_cone_guard_keep = ws_aspect_cone_guard_keep;
    out->aspect_cone_hysteresis_keep =
        ws_aspect_cone_hysteresis_keep;
    out->aspect_cone_outside_reject =
        ws_aspect_cone_outside_reject;
    out->aspect_cone_queue_reject = ws_aspect_cone_queue_reject;
    for (int i = 0; i < 3; i++)
        out->aspect_cone_queue_highwater[i] =
            ws_aspect_cone_queue_highwater[i];
    out->angle_calls = ws_angle_calls;
    out->angle_43_identity = ws_angle_43_identity;
    out->angle_max_vanilla = ws_angle_max_vanilla;
    out->angle_max_widened = ws_angle_max_widened;
}

int gpu_ws_get_aspect_cone_site_debug(
    uint32_t address, GpuWsAspectConeSiteDebug* out) {
    WsAspectConeSite *site = ws_aspect_cone_find(address, 0);
    if (!site || !out) return 0;
    out->address = site->address | 0x80000000u;
    out->calls = site->calls;
    out->identity_43 = site->identity_43;
    out->vanilla_keep = site->vanilla_keep;
    out->visible_keep = site->visible_keep;
    out->guard_keep = site->guard_keep;
    out->hysteresis_keep = site->hysteresis_keep;
    out->outside_reject = site->outside_reject;
    out->queue_reject = site->queue_reject;
    return 1;
}

void gpu_ws_configure(int aspect_num, int aspect_den,
                      uint32_t sprite_anchor_addr, int hud_sprt_squash, int mode) {
    ws_cfg_num = aspect_num > 0 ? aspect_num : 4;
    ws_cfg_den = aspect_den > 0 ? aspect_den : 3;
    ws_mode    = mode;
    if (mode == 1) {
        /* Squash factor = (4*den)/(3*num) — the same factor the GTE applies. */
        int32_t n = 4 * ws_cfg_den, d = 3 * ws_cfg_num;
        int32_t a = n, b = d;
        while (b) { int32_t t = a % b; a = b; b = t; }
        ws_xnum = n / a;
        ws_xden = d / a;
    } else {
        /* Native-wide (2) and off (0): the GTE is NOT squashed. */
        ws_xnum = ws_xden = 1;
    }
    ws_anchor_addr = sprite_anchor_addr;
    ws_hud_sprt    = hud_sprt_squash;
    /* Adaptive view can change mode/extent without the guest reissuing E3/E4
     * immediately. Keep the active mirror target and its scissor in lockstep
     * with the new live aspect instead of waiting for another draw-env packet. */
    ws_nw_sync_target();
}

/* Called from generated code at the entry of each [widescreen]
 * sprite_tag_funcs function: record prim pointer ($a0) -> projected anchor.
 * Gated on ws_configured (NOT ws_active): ws_active depends on game_mode which
 * THIS function sets, so gating it on ws_active would never let gameplay
 * start (the first character of a frame would be suppressed forever). */
void psx_ws_sprite_tag(CPUState* cpu) {
    if (!ws_engaged() || !ws_anchor_addr) return;
    uint32_t key = cpu->gpr[4] & 0x1FFFFCu;
    if (!key) return;
    uint32_t sxy = cpu->read_word(ws_anchor_addr);
    int32_t  ax  = (int32_t)(int16_t)(sxy & 0xFFFFu);
    uint32_t now = (uint32_t)s_frame_count;
    uint32_t idx = (key >> 2) & (WS_TAG_BUCKETS - 1);
    uint32_t victim = idx;
    for (int i = 0; i < WS_TAG_PROBES; i++) {
        uint32_t j = (idx + i) & (WS_TAG_BUCKETS - 1);
        WsTag *t = &ws_tags[j];
        if (t->key == key || t->key == 0) { victim = j; break; }
        if (now - t->stamp > 2) victim = j;  /* stale — reusable */
    }
    ws_tags[victim].key      = key;
    ws_tags[victim].stamp    = now;
    ws_tags[victim].anchor_x = ax;
    ws_last_tag_stamp = now;
}

/* Look up the executing GP0 command's prim in the tag table. The command's
 * first word lives at prim+4 (the PsyQ P_TAG header precedes it), but accept
 * a direct hit too in case a tag site passes the colour-word address. */
static int ws_tagged_anchor(int32_t *out_ax) {
    if (!ws_active() || gp0_cmd_source_addr == 0xFFFFFFFFu) return 0;
    uint32_t now = (uint32_t)s_frame_count;
    for (int variant = 0; variant < 2; variant++) {
        uint32_t key = (gp0_cmd_source_addr - (variant ? 0u : 4u)) & 0x1FFFFCu;
        uint32_t idx = (key >> 2) & (WS_TAG_BUCKETS - 1);
        for (int i = 0; i < WS_TAG_PROBES; i++) {
            WsTag *t = &ws_tags[(idx + i) & (WS_TAG_BUCKETS - 1)];
            if (t->key == key && now - t->stamp <= 2) {
                *out_ax = t->anchor_x;
                return 1;
            }
        }
    }
    return 0;
}

/* Native-wide-compatible "is the current GP0 prim sprite-tagged?" — same ws_tags
 * lookup as ws_tagged_anchor but gated on ws_engaged() (squash OR native-wide)
 * instead of ws_active() (squash only). Used by the GL native-wide 2D-backdrop
 * stretch to EXCLUDE foreground sprites: characters / Tomba / HUD are tagged by
 * psx_ws_sprite_tag (their prim ptr -> ws_tags), the 2D backdrop tiles are not.
 * Reads the live gp0_cmd_source_addr (the source addr of the prim being drawn). */
/* Flower-field backdrop data-structure address range — set by the dirty-RAM
 * interpreter when the backdrop generator (overlay 0x80116808) runs; its tile
 * packets live in [lo, hi]. The GL native-wide 2D-stretch gate matches the prim
 * being drawn (gp0_cmd_source_addr) against this to PRECISELY identify the
 * flower-field tiles — the 3D rock/foreground is untagged AND has narrow prims,
 * so tag/narrow heuristics alone mis-stretch and tear it. */
uint32_t g_ws_backdrop_lo = 0, g_ws_backdrop_hi = 0;
typedef struct {
    uint32_t key, stamp;
    uint32_t sig[4];
} WsBackgroundPacketTag;
#define WS_BACKGROUND_PACKET_TAGS 2048
static WsBackgroundPacketTag ws_background_packet_tags[WS_BACKGROUND_PACKET_TAGS];

void psx_ws_background_packet_tag(uint32_t addr) {
    if (!ws_engaged()) return;
    uint32_t now = (uint32_t)s_frame_count;
    uint32_t key = addr & 0x1FFFFCu;
    if (!key) return;
    uint32_t idx = (key >> 2) & (WS_BACKGROUND_PACKET_TAGS - 1);
    ws_background_packet_tags[idx].key = key;
    ws_background_packet_tags[idx].stamp = now;
    /* Packet memory is pooled and reused by later actor draws. Address alone
     * therefore is not provenance: after reuse it made Eddy/Lee look like the
     * backdrop. Fingerprint the completed GP0 command behind the packet tag so
     * only the exact mesh produced by this call can match at execution time. */
    for (int i = 0; i < 4; i++)
        ws_background_packet_tags[idx].sig[i] = psx_read_word(addr + 4u + (uint32_t)i * 4u);
}

static int ws_background_packet_is_tagged(void) {
    if (!ws_engaged() || gp0_cmd_source_addr == 0xFFFFFFFFu) return 0;
    /* func_8006CC28 is a shared mesh-packet emitter, not a backdrop-only
     * routine: Tekken calls it for fighters as well.  The jungle trace keeps
     * its FT4/FT3/F4 backdrop in the first OT nodes (ranks 9 and 11), while
     * fighter meshes start much later (rank 54+).  Require the proven early
     * background layer here so pooled actor packets can never enter the
     * retained background sidecar. */
    if (gp0_ot_rank == 0xFFFFu || gp0_ot_rank > 16u) return 0;
    uint32_t now = (uint32_t)s_frame_count;
    for (int variant = 0; variant < 2; variant++) {
        uint32_t key = (gp0_cmd_source_addr - (variant ? 0u : 4u)) & 0x1FFFFCu;
        uint32_t idx = (key >> 2) & (WS_BACKGROUND_PACKET_TAGS - 1);
        WsBackgroundPacketTag *t = &ws_background_packet_tags[idx];
        if (t->key == key && now - t->stamp <= 2 &&
            t->sig[0] == gp0_cmd_buf[0] &&
            t->sig[1] == gp0_cmd_buf[1] &&
            t->sig[2] == gp0_cmd_buf[2] &&
            t->sig[3] == gp0_cmd_buf[3])
            return 1;
    }
    return 0;
}

/* Tekken 3's separately projected stage backdrop is intentionally submitted
 * far outside the canonical viewport so native-wide can reveal it.  That is
 * safe until the gameplay camera pulls through one of the finite backdrop
 * faces: the PS1 GTE then clamps vertices to both Screen-X saturation rails
 * (-1024 and +1023).  The stock 4:3 all-left/all-right tests cannot reject a
 * polygon spanning both rails, and the wide edge expansion turns it into the
 * characteristic screen-high repeated-texture smear.
 *
 * Packet provenance is essential here.  Applying this test to arbitrary GTE
 * geometry could remove legitimate large floor/world polygons.  The three
 * packet-tag sites in func_8006CC28 identify only Tekken's FT4, FT3 and F4
 * background packets, so reject just those impossible both-rail projections.
 * A valid off-screen backdrop may touch either rail by itself and is retained.
 */
static int ws_background_packet_projection_overflow(uint8_t opcode) {
    if (!ws_background_packet_is_tagged()) return 0;

    int indices[4];
    int count = 0;
    if (opcode >= 0x2Cu && opcode <= 0x2Fu) {       /* FT4 */
        indices[0] = 1; indices[1] = 3;
        indices[2] = 5; indices[3] = 7;
        count = 4;
    } else if (opcode >= 0x24u && opcode <= 0x27u) { /* FT3 */
        indices[0] = 1; indices[1] = 3; indices[2] = 5;
        count = 3;
    } else if (opcode >= 0x28u && opcode <= 0x2Bu) { /* F4 */
        indices[0] = 1; indices[1] = 2;
        indices[2] = 3; indices[3] = 4;
        count = 4;
    } else {
        return 0;
    }

    int hit_left_rail = 0;
    int hit_right_rail = 0;
    for (int i = 0; i < count; i++) {
        int32_t x, y;
        parse_vertex(gp0_cmd_buf[indices[i]], &x, &y);
        (void)y;
        if (x <= -1024) hit_left_rail = 1;
        if (x >=  1023) hit_right_rail = 1;
    }
    return hit_left_rail && hit_right_rail;
}
static int ws_nw_phase_backdrop = 0;
void gpu_ws_set_nw_phase_backdrop(int on) { ws_nw_phase_backdrop = on ? 1 : 0; }
static int ws_nw_ui_stretch_min_ot = 0;
void gpu_ws_set_nw_ui_stretch_min_ot(int min_ot) {
    ws_nw_ui_stretch_min_ot = min_ot > 0 ? min_ot : 0;
}
static int ws_nw_textured_edges = 0;
int g_ws_tex_edge_pct = 0;
void gpu_ws_set_nw_textured_edges(int on, int scale_pct) {
    ws_nw_textured_edges = on ? 1 : 0;
    g_ws_tex_edge_pct = scale_pct;
}
/* diag: per-frame min/max of the prim source addrs the GL gate sees */
uint32_t g_bdg_src_lo = 0xFFFFFFFFu, g_bdg_src_hi = 0;
static uint32_t bdg_src_frame = 0xFFFFFFFFu;

/* ---- prim<->pixel correlation debug gate (ws_dbg_stretch command) ------------
 * To identify WHICH drawn prims constitute the native-wide 2D-backdrop void layer
 * (vs Tomba/HUD/3D), this lets a probe stretch an exact SELECTABLE prim set and
 * screenshot the result. When g_dbg_mode != 0 the GL stretch gate uses this
 * instead of the flower-struct range. Modes (buffer/frame-independent except 1):
 *   1 OT-range   : gp0_cmd_source_addr in [g_dbg_lo,g_dbg_hi]
 *   2 clut       : textured prim whose clut == g_dbg_clut
 *   3 tpage      : textured prim whose tpage == (g_dbg_clut & 0x1FF)
 *   4 tagged     : prim is sprite-tagged (psx_ws_prim_is_tagged)
 *   5 untag-tex  : textured AND not sprite-tagged
 *   6 all-tex    : every textured prim (sanity: should fill void + distort 3D)
 *   7 all        : every primitive (coarse correlation sanity check)
 *   8 all-flat   : every untextured primitive
 * Counters (per-frame, snapshotted by the present hook) report how many prims
 * matched and how many of those were sprite-tagged. */
int      g_dbg_mode = 0;
uint32_t g_dbg_lo = 0, g_dbg_hi = 0;
uint16_t g_dbg_clut = 0;
int      g_dbg_match_n = 0, g_dbg_match_tagged = 0;        /* snapshot (reported) */
static int s_dbg_match_n = 0, s_dbg_match_tagged = 0;      /* accumulate per frame */
int psx_ws_prim_is_tagged(void);   /* defined below */

static int dbg_gate_match(void) {
    uint32_t op   = (gp0_cmd_buf[0] >> 24) & 0xFFu;
    uint16_t clut = (uint16_t)(gp0_cmd_buf[2] >> 16);
    uint32_t a    = gp0_cmd_source_addr & 0x1FFFFFFFu;
    int textured  = ((op >= 0x20 && op <= 0x3F) && (op & 0x04)) || (op >= 0x64 && op <= 0x67);
    int tagged    = psx_ws_prim_is_tagged();
    int m = 0;
    switch (g_dbg_mode) {
        case 1: m = (g_dbg_hi > g_dbg_lo && a >= g_dbg_lo && a <= g_dbg_hi); break;
        case 2: m = (textured && clut == g_dbg_clut); break;
        case 3: m = (textured && ((uint16_t)(gp0_cmd_buf[4] >> 16) & 0x1FF) == (g_dbg_clut & 0x1FF)); break;
        case 4: m = tagged; break;
        case 5: m = (textured && !tagged); break;
        case 6: m = textured; break;
        case 7: m = 1; break;
        case 8: m = !textured; break;
        default: m = 0; break;
    }
    if (m) { s_dbg_match_n++; if (tagged) s_dbg_match_tagged++; }
    return m;
}

/* Called by the present hook each frame to publish the dbg match counters. */
void psx_ws_dbg_gate_frame_snapshot(void) {
    g_dbg_match_n = s_dbg_match_n; g_dbg_match_tagged = s_dbg_match_tagged;
    s_dbg_match_n = 0; s_dbg_match_tagged = 0;
}

/* Background-phase latch for the native-wide 2D-backdrop stretch. The far 2D
 * backdrop (a sprite-tagged tile grid: sky gradient + flower-ball field) draws
 * FIRST each frame, before the GTE 3D world. Once a shaded/gouraud prim (the 3D
 * world's signature -- the backdrop is sprites/flat) is drawn, the backdrop phase
 * is over: later TAGGED prims (HUD, characters) must NOT be stretched. Latched
 * per-frame at GP0 decode (ws_bg_phase_note, sees every prim in draw order). */
static uint32_t s_bg_phase_frame = 0xFFFFFFFFu;
static int      s_bg_phase_over  = 0;
void ws_bg_phase_note(uint32_t op) {
    uint32_t f = (uint32_t)s_frame_count;
    if (f != s_bg_phase_frame) { s_bg_phase_frame = f; s_bg_phase_over = 0; }
    if (op >= 0x30u && op <= 0x3Fu) {
        s_bg_phase_over = 1;   /* shaded = 3D world (within-frame draw order) */
        ws_last_3d_stamp = f;  /* diagnostic only — see ws_2d_only_scene() for
                                  why shaded prims are NOT the scene classifier */
    }
}
static int ws_bg_phase_over(void) {
    uint32_t f = (uint32_t)s_frame_count;
    if (f != s_bg_phase_frame) { s_bg_phase_frame = f; s_bg_phase_over = 0; }
    return s_bg_phase_over;
}

static int ws_nw_backdrop_current_quad(void);

int psx_ws_prim_in_backdrop(void) {
    if (gp0_cmd_source_addr != 0xFFFFFFFFu) {
        uint32_t f = (uint32_t)s_frame_count;
        if (f != bdg_src_frame) { bdg_src_frame = f; g_bdg_src_lo = 0xFFFFFFFFu; g_bdg_src_hi = 0; }
        if (gp0_cmd_source_addr < g_bdg_src_lo) g_bdg_src_lo = gp0_cmd_source_addr;
        if (gp0_cmd_source_addr > g_bdg_src_hi) g_bdg_src_hi = gp0_cmd_source_addr;
    }
    if (g_dbg_mode != 0) return dbg_gate_match();   /* correlation override */
    /* Tagged stage faces already use the widened guest projection/cull.
     * A second, edge-only screen-space expansion breaks shared vertices as
     * they cross the 4:3 boundary during rotation. Keep their projected X. */
    if (ws_background_packet_is_tagged()) return 0;
    /* Strict full-frame quad path ([widescreen] nw_backdrop).  Unlike the
     * historical implementation, this only classifies the current command;
     * the GL/SW wide mirror applies the scale while the canonical draw remains
     * byte-identical.  Complete GTE-projected world/fighter geometry cannot
     * match the provenance-first backdrop policy. */
    if (ws_nw_backdrop_current_quad()) return 1;
    if (ws_nw_textured_edges) {
        uint32_t op = (gp0_cmd_buf[0] >> 24) & 0xFFu;
        if (op >= 0x20u && op <= 0x3Fu && (op & 0x04u))
            return 2; /* GL gate: expand only vertices beyond canonical edges */
    }
    if (ws_nw_phase_backdrop && !ws_bg_phase_over()) return 1;
    /* Tekken 3 submits its complete practice/battle UI as a final rectangle/
     * sprite layer (OT 77 in the jungle trace; the 3D world ends at OT 68).
     * Stretch only that proven front layer in the synthetic wide target. The
     * canonical framebuffer, GTE camera, fighters, and polygonal stage remain
     * untouched. */
    if (ws_nw_ui_stretch_min_ot > 0 && ws_bg_phase_over() &&
        gp0_ot_rank >= (uint16_t)ws_nw_ui_stretch_min_ot) {
        uint32_t op = (gp0_cmd_buf[0] >> 24) & 0xFFu;
        if (op >= 0x60u && op <= 0x7Fu) return 1;
    }
    /* Real gate: stretch the 2D backdrop = sprite-tagged prims drawn in the
     * background phase (before the 3D world). Fills the native-wide void for both
     * the flower grid and the sky band; HUD/characters (tagged but post-3D) and the
     * GTE world (untagged) are excluded. */
    if (ws_bg_phase_over()) return 0;
    return psx_ws_prim_is_tagged();
}

int psx_ws_prim_is_tagged(void) {
    if (!ws_engaged() || gp0_cmd_source_addr == 0xFFFFFFFFu) return 0;
    uint32_t now = (uint32_t)s_frame_count;
    for (int variant = 0; variant < 2; variant++) {
        uint32_t key = (gp0_cmd_source_addr - (variant ? 0u : 4u)) & 0x1FFFFCu;
        uint32_t idx = (key >> 2) & (WS_TAG_BUCKETS - 1);
        for (int i = 0; i < WS_TAG_PROBES; i++) {
            WsTag *t = &ws_tags[(idx + i) & (WS_TAG_BUCKETS - 1)];
            if (t->key == key && now - t->stamp <= 2) return 1;
        }
    }
    return 0;
}

/* Squash x around pivot ax by ws_xnum/ws_xden, round to nearest. */
static int32_t ws_scale_about(int32_t x, int32_t ax) {
    int32_t d = x - ax;
    int32_t s = (d * ws_xnum + (d >= 0 ? ws_xden / 2 : -ws_xden / 2)) / ws_xden;
    return ax + s;
}

/* Squash a width; never below 1px so nothing vanishes. */
static int32_t ws_scale_len(int32_t w) {
    int32_t s = (w * ws_xnum + ws_xden / 2) / ws_xden;
    return s < 1 ? 1 : s;
}

/* Horizontal display width in drawing space (e.g. 320). */
static int32_t ws_disp_w(void) {
    GpuDisplayInfo di;
    gpu_get_display_info(&di);
    return di.width ? (int32_t)di.width : 320;
}

static int32_t ws_disp_h(void) {
    GpuDisplayInfo di;
    gpu_get_display_info(&di);
    return di.height ? (int32_t)di.height : 240;
}

/* Full-screen fades and environmental filters are authored as 320x240 TILEs.
 * In native-wide mode, grow only primitives that cover the complete native
 * display; ordinary world-space rectangles remain untouched. */
static void ws_expand_fullscreen_rect(int32_t *x, int32_t y, int *w, int h) {
    if (!ws_native_wide_active()) return;
    int W = (int)ws_disp_w(), H = (int)ws_disp_h();
    if (*x <= 0 && *x + *w >= W && y <= 0 && y + h >= H) {
        int off = ws_nw_offset();
        *x -= off;
        *w += 2 * off;
    }
}

/* In-game HUD pivot for an untagged screen-space SPRT spanning [x, x+w).
 * Only reached during gameplay (ws_active true). HUD elements are sparse and
 * corner-anchored, so pivot by thirds: outer-third elements anchor to their
 * screen edge (keeping the wide-screen corner position at native proportions),
 * the middle third to centre. A composite (counter box + digits) sits inside
 * one zone, so its pieces share a pivot and stay aligned. (Full-2D menu
 * screens never reach here — they get zero squash + 4:3 pillarbox instead.) */
static int32_t ws_hud_pivot(int32_t x, int32_t w) {
    int32_t W = ws_disp_w();
    int32_t cx = 2 * x + w;            /* 2*centre, avoids losing the half */
    if (3 * cx < 2 * W) return 0;
    if (3 * cx > 4 * W) return W;
    return W / 2;
}

/* Automatic UI correction is deliberately tied to draw provenance, not to
 * primitive size or "does this look 2D?" guesses. Ape's ordering table submits
 * HUD/font/icon packets in the final layer, after every depth-sorted world
 * bucket. A read-only prepass finds that final rank and complete spatial groups
 * before the list streams through GP0. This excludes CPU-built characters (the
 * source of the old squashed-Spike regression) even when their packets are
 * axis-aligned, and gives animated glyphs a shared anchor on their first frame. */
static int ws_auto_ui_anchor(int32_t *out_anchor) {
    if (!ws_auto_ui_squash || !ws_active() ||
        gp0_cmd_source_addr == 0xFFFFFFFFu)
        return 0;
    uint32_t src = gp0_cmd_source_addr & 0x1FFFFCu;
    for (uint32_t i = 0; i < ws_ui_prepass_count; i++) {
        if (ws_ui_prepass[i].src_addr != src) continue;
        if (out_anchor) *out_anchor = ws_ui_prepass[i].group.anchor;
        ws_auto_ui_candidate_count++;
        return 1;
    }
    return 0;
}

static uint32_t ws_auto_ui_group_key_words(const uint32_t *words,
                                           uint32_t op,
                                           int32_t y, int32_t h) {
    uint32_t clut = words[2] >> 16;
    uint32_t tpage = 0;
    if (op >= 0x20u && op <= 0x3Fu && (op & 0x04u)) {
        int tp_index = (op & 0x10u) ? 5 : 4;
        tpage = (words[tp_index] >> 16) & 0x1FFu;
    }
    int32_t centre_y = y + h / 2;
    uint32_t band = (uint32_t)(centre_y < 0 ? 0 : centre_y / 24) & 0x1Fu;
    uint32_t family = op < 0x60u ? 1u : 2u;
    uint32_t key = (clut * 2654435761u) ^ (tpage << 11) ^
                   (band << 3) ^ family;
    return key ? key : 1u;
}

static int ws_axis_aligned_quad(const int32_t vx[4], const int32_t vy[4]) {
    int32_t min_x = vx[0], max_x = vx[0], min_y = vy[0], max_y = vy[0];
    for (int i = 1; i < 4; i++) {
        if (vx[i] < min_x) min_x = vx[i];
        if (vx[i] > max_x) max_x = vx[i];
        if (vy[i] < min_y) min_y = vy[i];
        if (vy[i] > max_y) max_y = vy[i];
    }
    unsigned corners = 0;
    for (int i = 0; i < 4; i++) {
        if      (vx[i] == min_x && vy[i] == min_y) corners |= 1u;
        else if (vx[i] == max_x && vy[i] == min_y) corners |= 2u;
        else if (vx[i] == min_x && vy[i] == max_y) corners |= 4u;
        else if (vx[i] == max_x && vy[i] == max_y) corners |= 8u;
        else return 0;
    }
    return corners == 15u;
}

static int ws_auto_ui_transform_quad(int32_t vx[4], const int32_t vy[4]) {
    if (psx_ws_prim_is_tagged() || !ws_axis_aligned_quad(vx, vy))
        return 0;

    int32_t min_x = vx[0], max_x = vx[0], min_y = vy[0], max_y = vy[0];
    for (int i = 1; i < 4; i++) {
        if (vx[i] < min_x) min_x = vx[i];
        if (vx[i] > max_x) max_x = vx[i];
        if (vy[i] < min_y) min_y = vy[i];
        if (vy[i] > max_y) max_y = vy[i];
    }
    int32_t width = max_x - min_x, height = max_y - min_y;
    int32_t W = ws_disp_w(), H = ws_disp_h();
    if ((min_x <= 0 && max_x >= W && min_y <= 0 && max_y >= H) ||
        (width > W / 2 && height > H / 4))
        return 0;

    int32_t anchor;
    if (!ws_auto_ui_anchor(&anchor)) return 0;
    for (int i = 0; i < 4; i++) vx[i] = ws_scale_about(vx[i], anchor);
    ws_auto_ui_transform_count++;
    return 1;
}

static int ws_auto_ui_transform_rect(int32_t *x, int32_t y, int *w, int h) {
    if (!x || !w || *w <= 0 || psx_ws_prim_is_tagged())
        return 0;
    int32_t W = ws_disp_w(), H = ws_disp_h();
    if ((*x <= 0 && *x + *w >= W && y <= 0 && y + h >= H) ||
        (*w > W / 2 && h > H / 4))
        return 0;
    int32_t anchor;
    if (!ws_auto_ui_anchor(&anchor)) return 0;
    *x = ws_scale_about(*x, anchor);
    *w = (int)ws_scale_len(*w);
    ws_auto_ui_transform_count++;
    return 1;
}

/* Shared transform for fixed-size textured sprites (8x8 / 16x16 / 1x1 dot):
 * squash *x0 in place (around the tagged anchor, else the HUD pivot) and
 * return the squashed draw width, or 0 = no change. */
static int ws_sprt_fixed_transform(int32_t *x0, int32_t y0, int w) {
    if (!ws_active()) return 0;
    int32_t ax;
    if (ws_tagged_anchor(&ax)) {
        *x0 = ws_scale_about(*x0, ax);
        return (int)ws_scale_len(w);
    }
    int auto_w = w;
    if (ws_auto_ui_transform_rect(x0, y0, &auto_w, w))
        return auto_w;
    if (ws_hud_sprt) {
        *x0 = ws_scale_about(*x0, ws_hud_pivot(*x0, w));
        return (int)ws_scale_len(w);
    }
    return 0;
}

/* ---- Native-wide HUD corner re-anchoring ([widescreen] nw_hud_corners) ------
 * In native-wide the whole frame is composited into a wider surface centred by
 * ws_nw_offset() per side (the reveal). Screen-space 2D HUD (drawn with fixed
 * rect/sprite GP0 commands, never through the GTE — a 3D title's world is all
 * polygons) therefore lands inset from the true wide edges by exactly the
 * reveal. This pushes an outer-third HUD primitive the rest of the way to its
 * wide corner with an additive thirds shift: left third −offset, right third
 * +offset, middle unchanged (matches the squash-path ws_hud_pivot geometry, but
 * as a translate since native-wide does not squash). Composite pieces in one
 * zone share a shift and stay aligned. Configured command-source ranges let
 * pure-2D games opt in only their HUD packet arenas (including alternate-frame
 * buffers), leaving world primitives untouched. Identity unless native-wide is
 * engaged AND the game opts in, so
 * 4:3 and non-opted titles are byte-identical.
 * Returns the signed x delta to add to the prim's x before draw_offset. */
static int ws_nw_hud_corners = 0;
static int ws_nw_hud_tag_rects = 0;   /* rects shift even when tagged (A/B) */
static uint32_t ws_nw_left_hud_packet_lo = 0;
static uint32_t ws_nw_left_hud_packet_hi = 0;
static uint32_t ws_nw_hud_packet2_lo = 0;
static uint32_t ws_nw_hud_packet2_hi = 0;
void gpu_ws_set_nw_hud_corners(int on) { ws_nw_hud_corners = on ? 1 : 0; }
void gpu_ws_set_nw_hud_tag_rects(int on) { ws_nw_hud_tag_rects = on ? 1 : 0; }
void gpu_ws_set_nw_left_hud_packet_range(uint32_t lo, uint32_t hi) {
    ws_nw_left_hud_packet_lo = lo & 0x1FFFFFFFu;
    ws_nw_left_hud_packet_hi = hi & 0x1FFFFFFFu;
}
void gpu_ws_set_nw_hud_packet2_range(uint32_t lo, uint32_t hi) {
    ws_nw_hud_packet2_lo = lo & 0x1FFFFFFFu;
    ws_nw_hud_packet2_hi = hi & 0x1FFFFFFFu;
}
static int ws_nw_hud_packet(void) {
    return psx_ws_hud_packet_range_match(
        ws_native_wide_active(), gp0_cmd_source_addr,
        ws_nw_left_hud_packet_lo, ws_nw_left_hud_packet_hi,
        ws_nw_hud_packet2_lo, ws_nw_hud_packet2_hi);
}
static int32_t ws_nw_hud_shift(int32_t x, int32_t w) {
    if (!ws_native_wide_active()) return 0;
    int32_t off = ws_nw_offset();
    if (off <= 0) return 0;
    if (!ws_nw_hud_packet() && !ws_nw_hud_corners) return 0;
    /* Sprite-tag titles (anchor configured): HUD ≡ UNTAGGED rect-family prims
     * — the same discriminator the squash path's hud_sprt_squash used. Tagged
     * prims are character billboards positioned from their GTE anchor; they
     * must never re-anchor. (Poly/line sites are excluded wholesale for tag
     * titles in ws_nw_hud_shift_vertices — their polys are the world.)
     * ws_nw_hud_tag_rects (TCP ws_hud_mode) lifts the exclusion for rects,
     * for live A/B: some HUD composites (Tomba's AP counter) render through
     * the tagged sprite funnel and stay inset without it. */
    if (ws_anchor_addr && !ws_nw_hud_tag_rects && psx_ws_prim_is_tagged()) return 0;
    int32_t W  = ws_disp_w();
    int32_t cx = 2 * x + w;            /* 2*centre, avoids losing the half */
    if (3 * cx < 2 * W) return -off;   /* left third  -> pull to left edge  */
    if (3 * cx > 4 * W) return  off;   /* right third -> push to right edge */
    return 0;                          /* middle third -> stay centred      */
}

/* Re-anchor every X coordinate of a HUD polygon as one rigid composite. The
 * command-source filter above is what makes this safe for pure-2D titles: only
 * the game's dedicated HUD packet arena reaches here, never world polygons. */
static void ws_nw_hud_shift_vertices(int32_t *vx, int count) {
    if (count <= 0) return;
    /* Sprite-tag titles: polygon/line prims are the GTE world and the tagged
     * character billboards, never HUD — only the rect-family sites (which
     * call ws_nw_hud_shift directly, with the untagged filter) re-anchor. */
    if (ws_anchor_addr) return;
    int32_t lo = vx[0], hi = vx[0];
    for (int i = 1; i < count; i++) {
        if (vx[i] < lo) lo = vx[i];
        if (vx[i] > hi) hi = vx[i];
    }
    int32_t d = ws_nw_hud_shift(lo, hi - lo);
    if (d) for (int i = 0; i < count; i++) vx[i] += d;
}

/* ---- Native-wide full-frame 2D backdrop stretch ([widescreen] nw_backdrop) ---
 * A screen-space background plane (sky gradient / backdrop image) is drawn as an
 * axis-aligned quad covering the whole 4:3 framebuffer [0,W]x[0,H]. It is NOT
 * GTE-projected, so native-wide leaves it at its 4:3 span, composited centred =
 * black bars in the revealed side margins (the pillarboxed sky). Detect exactly
 * that shape — a 4-vertex quad whose corners form a rectangle spanning ~the full
 * display width from ~the left edge — and stretch its X vertices about the
 * display centre by the wide ratio so it fills the wider frame; the texture/UV
 * (or gradient) simply stretches horizontally (invisible on a sky). GTE-drawn
 * world quads are excluded by exact RAM provenance before shape is considered.
 * This helper is classification-only: the canonical vertices never change;
 * GL/SW apply the scale exclusively to their synthetic wide target. */
static int ws_nw_backdrop = 0;
void gpu_ws_set_nw_backdrop(int on) { ws_nw_backdrop = on ? 1 : 0; }
int gpu_ws_nw_backdrop_enabled(void) { return ws_nw_backdrop; }
static int ws_nw_flat_backdrop = 0;
void gpu_ws_set_nw_flat_backdrop(int on) { ws_nw_flat_backdrop = on ? 1 : 0; }
int gpu_ws_nw_flat_backdrop_enabled(void) { return ws_nw_flat_backdrop; }
static int ws_nw_backdrop_quad(const int32_t *vx, const int32_t *vy,
                               uint32_t op, const int *word_indices) {
    if (!ws_nw_backdrop || !ws_native_wide_active()) return 0;
    if (ws_nw_extra() <= 0 || !vx || !vy || !word_indices) return 0;
    int32_t W = ws_disp_w();
    int32_t minx = vx[0], maxx = vx[0], miny = vy[0], maxy = vy[0];
    for (int i = 1; i < 4; i++) {
        if (vx[i] < minx) minx = vx[i];
        if (vx[i] > maxx) maxx = vx[i];
        if (vy[i] < miny) miny = vy[i];
        if (vy[i] > maxy) maxy = vy[i];
    }
    if (!ws_axis_aligned_quad(vx, vy)) return 0;

    /* Exact GTE-to-DMA provenance owns world classification.  Fail closed if
     * every quad position is a live SWC2 projection store: neither a fighter
     * nor a stage mesh may become a screen-space backdrop based on shape. */
    uint8_t gte_mask = 0;
    if (gp0_cmd_source_addr != 0xFFFFFFFFu) {
        for (int i = 0; i < 4; i++) {
            int wi = word_indices[i];
            uint32_t addr = (gp0_cmd_source_addr + (uint32_t)wi * 4u) & 0x1FFFFCu;
            if (gte_precision_load_word(addr, gp0_cmd_buf[wi], NULL, NULL, NULL, NULL))
                gte_mask |= (uint8_t)(1u << i);
        }
    }

    PsxWsPrimitiveEvidence e;
    memset(&e, 0, sizeof(e));
    e.opcode = (uint8_t)op;
    e.vertex_count = 4;
    e.gte_position_mask = gte_mask;
    e.sprite_tagged = (uint8_t)(psx_ws_prim_is_tagged() ? 1 : 0);
    e.axis_aligned = 1;
    e.scene_has_3d = 1;
    e.world_seen_before = 0;
    e.ot_rank = gp0_ot_rank;
    e.front_ot_rank = UINT16_MAX;
    e.min_x = minx;
    e.min_y = miny;
    e.max_x = maxx;
    e.max_y = maxy;
    e.display_width = W;
    e.display_height = ws_disp_h();
    return psx_ws_is_opaque_backdrop_band(&e);
}

static int ws_nw_backdrop_current_quad(void) {
    uint32_t op = (gp0_cmd_buf[0] >> 24) & 0xFFu;
    int wi[4];
    if (op >= 0x28u && op <= 0x2Fu) {
        wi[0] = 1; wi[1] = (op & 0x04u) ? 3 : 2;
        wi[2] = (op & 0x04u) ? 5 : 3; wi[3] = (op & 0x04u) ? 7 : 4;
    } else if (op >= 0x38u && op <= 0x3Fu) {
        wi[0] = 1; wi[1] = (op & 0x04u) ? 4 : 3;
        wi[2] = (op & 0x04u) ? 7 : 5; wi[3] = (op & 0x04u) ? 10 : 7;
    } else {
        return 0;
    }
    int32_t vx[4], vy[4];
    for (int i = 0; i < 4; i++) parse_vertex(gp0_cmd_buf[wi[i]], &vx[i], &vy[i]);
    return ws_nw_backdrop_quad(vx, vy, op, wi);
}

/* Polyline state */
static uint16_t polyline_color;       /* mono polyline: current color */
static int32_t  polyline_prev_x, polyline_prev_y;  /* previous vertex */
static uint16_t polyline_prev_c;      /* shaded polyline: previous color */
static int      polyline_semi_trans;  /* semi-transparency flag from command word */
static int      polyline_has_prev;    /* have we seen at least one vertex? */

/* VRAM write transfer state (CPU→VRAM, command 0xA0) */
static uint16_t vram_write_x, vram_write_y;   /* start coords */
static uint16_t vram_write_w, vram_write_h;   /* dimensions */
static uint16_t vram_write_col, vram_write_row; /* current offset */
static uint32_t vram_write_remaining;          /* words remaining */
/* Stage one complete GP0(A0) transfer so renderer backends receive one bulk
 * rectangle instead of hundreds of thousands of single-pixel callbacks. The
 * CPU-visible transfer remains ordered because GP0 accepts no next command
 * until this payload is complete. Maximum PS1 transfer = full VRAM (1 MiB). */
static uint16_t vram_write_pixels[1024 * 512];

/* Depth24 CPU→VRAM upload span (halfwords, exclusive end). See
 * gpu_depth24_rgb_limit — declared early so gpu_reset_state can clear it. */
static uint32_t s_d24_upload_x1 = 0;
static int      s_d24_present_hold = 0; /* vblanks to skip Swap after GP1(07h) */
static uint32_t s_d24_prev_disp_h = 0;  /* last GP1(07h) band height */
static void depth24_note_upload(uint32_t x, uint32_t w);

static void gp0_commit_cpu_to_vram(void) {
    for (uint32_t row = 0; row < vram_write_h; row++)
        for (uint32_t col = 0; col < vram_write_w; col++)
            vram_write_pixels[row * vram_write_w + col] =
                vram[((vram_write_y + row) & 511u) * 1024u +
                     ((vram_write_x + col) & 1023u)];
    gr_vram_transfer_in(vram_write_x, vram_write_y,
                        vram_write_w, vram_write_h, vram_write_pixels);
    depth24_note_upload(vram_write_x, vram_write_w);
    gp0_state = GP0_IDLE;
    vram_write_remaining = 0;
    text_xlate_vram_upload(vram_write_x, vram_write_y,
                           vram_write_w, vram_write_h);
}

/* VRAM read transfer state (VRAM→CPU, command 0xC0) */
static int      vram_read_active;
static uint16_t vram_read_x, vram_read_y;
static uint16_t vram_read_w, vram_read_h;
static uint16_t vram_read_col, vram_read_row;

/* ---- GPU internal state ---- */

/* Texture page / draw mode (set by GP0(E1h), reflected in GPUSTAT bits 0-10) */
static uint32_t texpage_x;         /* bits 0-3: texture page X base (N*64) */
static uint32_t texpage_y;         /* bit 4: texture page Y base (0 or 256) */
static uint32_t semi_transparency; /* bits 5-6 */
static uint32_t texpage_colors;    /* bits 7-8: 4bit/8bit/15bit */
static uint32_t dither_enabled;    /* bit 9 */
static uint32_t draw_to_display;   /* bit 10: drawing to display area allowed */
static uint32_t set_mask_bit;      /* bit 11 */
static uint32_t check_mask_bit;    /* bit 12 */
static uint32_t interlace_field;   /* bit 13 */
static uint32_t reverse_flag;      /* bit 14 */
static uint32_t texture_disable;   /* bit 15 */

/* Draw area (set by GP0(E3h)/GP0(E4h)) */
static uint32_t draw_area_left, draw_area_top;
static uint32_t draw_area_right, draw_area_bottom;

/* Draw offset (set by GP0(E5h)) */
static int32_t draw_offset_x, draw_offset_y;
/* Instrumentation: per-vblank range/count of GP0(E5) draw-offset-Y sets. If a
 * single frame sets offsets in BOTH the top (y<128) and bottom (y>=128) buffer
 * bands, the game is drawing different parts of the scene into different display
 * buffers in the same frame (candidate root of a character-in-one-buffer
 * strobe). Snapshotted each vblank into the *_last copies, exposed via debug. */
int32_t  g_doff_min_this = 0x7fffffff, g_doff_max_this = -0x7fffffff;
uint32_t g_doff_cnt_this = 0;
int32_t  g_doff_min_last = 0, g_doff_max_last = 0;
uint32_t g_doff_cnt_last = 0;

/* Texture window raw value (set by GP0(E2h), readback via GP1(10h)) */
static uint32_t texture_window_value;

/* Display mode (set by GP1(08h), reflected in GPUSTAT bits 16-22) */
static uint32_t hres2;            /* bit 16: horizontal resolution 2 (368 mode) */
static uint32_t hres1;            /* bits 17-18: horizontal resolution 1 */
static uint32_t vres;             /* bit 19: vertical resolution (0=240, 1=480) */
static uint32_t video_mode;       /* bit 20: 0=NTSC, 1=PAL */
static uint32_t display_depth;    /* bit 21: 0=15bit, 1=24bit */
static uint32_t vertical_interlace; /* bit 22 */

/* Display enable (set by GP1(03h)) */
static uint32_t display_disabled; /* bit 23: 0=enabled, 1=disabled */

/* IRQ1 (set by GP0(1Fh), acked by GP1(02h)) */
static uint32_t irq1_flag;       /* bit 24 */

/* DMA direction (set by GP1(04h)) */
static uint32_t dma_direction;   /* bits 29-30 in GPUSTAT */

/* LCF (even/odd line in interlace, toggles per vblank) */
static uint32_t lcf;             /* bit 31 */

/* I_STAT — defined in memory.c; declared early so gpu_read_gpustat can
 * raise the VBLANK bit when a synthetic vblank fires from a tight
 * BIOS-shell GPUSTAT poll loop, without going through the
 * vblank-callback path (which would call SDL_Delay/Sleep). */
extern uint32_t i_stat;
/* Central IRQ-raise choke point (interrupts.c) — also records the device ring. */
extern void psx_irq_raise(uint32_t bit, uint32_t detail);

/* Display area start (GP1(05h)) */
static uint32_t display_area_x;
static uint32_t display_area_y;

/* ----- Native-wide compositor driving (see runtime/src/gpu_sw_renderer.c) ----
 * The renderer keeps a separate wide surface per framebuffer; we tell it which
 * back buffer each draw targets and present from the displayed buffer's surface.
 * A "framebuffer base" is a VRAM x-origin the display has scanned out from — we
 * learn that set from GP1(05h) so the mirror only engages for real display
 * buffers (not offscreen texture builds). Generic: no per-game constants. */
#define WS_FB_BASES 4
static uint32_t ws_fb_base[WS_FB_BASES];
static int ws_fb_world_mode[WS_FB_BASES];
static uint32_t ws_fb_margin_frame[WS_FB_BASES] = {
    UINT32_MAX, UINT32_MAX, UINT32_MAX, UINT32_MAX
};
static int      ws_fb_n = 0;
static void ws_note_display_base(uint32_t bx) {
    for (int i = 0; i < ws_fb_n; i++) if (ws_fb_base[i] == bx) return;
    if (ws_fb_n < WS_FB_BASES) {
        ws_fb_base[ws_fb_n] = bx;
        ws_fb_world_mode[ws_fb_n] = 0;
        ws_fb_margin_frame[ws_fb_n] = UINT32_MAX;
        ws_fb_n++;
        return;
    }
    for (int i = 1; i < WS_FB_BASES; i++) {
        ws_fb_base[i - 1] = ws_fb_base[i];
        ws_fb_world_mode[i - 1] = ws_fb_world_mode[i];
        ws_fb_margin_frame[i - 1] = ws_fb_margin_frame[i];
    }
    ws_fb_base[WS_FB_BASES - 1] = bx;
    ws_fb_world_mode[WS_FB_BASES - 1] = 0;
    ws_fb_margin_frame[WS_FB_BASES - 1] = UINT32_MAX;
}
static int ws_is_fb_base(uint32_t bx) {
    for (int i = 0; i < ws_fb_n; i++) if (ws_fb_base[i] == bx) return 1;
    return 0;
}

/* A CPU upload / nontrivial VRAM copy can replace the canonical picture
 * without drawing its sidecar. Texture-only uploads and self-copies do not
 * end a retained gameplay image. Wrapped destinations conservatively end it. */
static void t3_note_framebuffer_write(uint32_t x, uint32_t y,
                                      uint32_t w, uint32_t h) {
    if (!t3_retained_gameplay || !w || !h) return;
    if (x + w > 1024u || y + h > 512u) {
        t3_retained_gameplay = 0;
        return;
    }
    if (y >= 480u) return;
    for (int i = 0; i < ws_fb_n; i++) {
        if (x < ws_fb_base[i] + 368u && x + w > ws_fb_base[i]) {
            t3_retained_gameplay = 0;
            return;
        }
    }
}
/* Point the renderer's wide mirror at the current back buffer (draw_area_left)
 * when native-wide is active and that buffer is a known display buffer; else
 * disable mirroring for this draw. Called when the draw env changes. */
static void ws_nw_sync_target(void) {
    if (!ws_native_wide_active()) { gr_wide_disable_target(); return; }
    gr_wide_configure((int)ws_disp_w() + ws_nw_extra(), ws_nw_offset());
    uint32_t base = draw_area_left;
    /* Main-menu text scrolls inside x=48..367, y=316..431. E3 narrows
     * the existing framebuffer clip; it does not select a buffer at x=48.
     * Keep the proven menu on its original target and retain its Y clip. */
    if (t3_selector_session_frame.active &&
        t3_selector_session_frame.layout_kind == 1 &&
        base == 48u && draw_area_right == 367u)
        base = 0;
    /* Selector and loading frames also clip single cells (the grid's cursor
     * frame, a defeated member's check mark). The cursor frame is
     * drawn with the draw area narrowed to its cell. That area still lies
     * inside the displayed buffer, so draw it into that buffer's sidecar
     * (without its X clip) instead of dropping it from the 16:9 view. */
    if ((t3_selector_frame.active || t3_selector_session_frame.active ||
         t3_loading_frame.active) &&
        !ws_is_fb_base(base)) {
        for (int i = 0; i < ws_fb_n; i++)
            if (base > ws_fb_base[i] && draw_area_right < ws_fb_base[i] + ws_disp_w())
                base = ws_fb_base[i];
    }
    if (ws_is_fb_base(base)) gr_wide_set_target((int)base);
    else                     gr_wide_disable_target();
}

static void ws_clear_all_reveal_margins(void) {
    for (int i = 0; i < ws_fb_n; i++)
        gr_wide_clear_margins((int)ws_fb_base[i], 0, 512, 0, 3);
}

/* Set by the linked-list prepass: this frame's list submits polygons under an
 * empty draw area (E4 above E3). Tekken 3's COMMAND LIST keeps the paused
 * stage in the framebuffer that way, submitting the stage clipped away, then
 * draws only its panels and icons: clearing the sidecar rows for them leaves
 * the list over black. */
static int ws_prepass_retains = 0;
static uint32_t ws_prepass_frame = 0xFFFFFFFFu;

static void ws_refresh_current_reveal_margins(void) {
    /* Most PSX 3D stages retain chunks of their backdrop in the framebuffer
     * and redraw them only when the camera exposes a new strip.  Clearing the
     * host-owned columns every frame turns that normal retention into visible
     * 4:3 popping.  Trail-prevention therefore remains an explicit per-title
     * opt-in instead of silently destroying persistent stage pixels. */
    if (!ws_clear_reveal || !ws_native_wide_active()) return;
    /* Full-sidecar frames may redraw only a strip (Tekken's pause menu).
     * Wait until the first primitive has the final E3/E4 environment, and
     * preserve pixels outside that guest-authored update region. */
    if (draw_area_right < draw_area_left || draw_area_bottom < draw_area_top ||
        draw_area_top >= 512u) return;
    uint32_t base = draw_area_left;
    for (int i = 0; i < ws_fb_n; i++) {
        if (ws_fb_base[i] != base) continue;
        if (!psx_ws_margin_refresh_once((uint32_t)s_frame_count,
                                        &ws_fb_margin_frame[i]))
            return;
        const int world_mode = ws_game_mode();
        const int world_entry = world_mode && !ws_fb_world_mode[i];
        ws_fb_world_mode[i] = world_mode;
        /* Compose an authoritative sidecar from the current camera frame.
         * Screen-space background history retains the old view's silhouettes
         * wherever the new view has no polygon coverage. */
        if (ws_nw_full_mirror && world_entry)
            /* Gameplay cannot retain the previous menu's artwork, including
             * rows outside its letterboxed draw area. Later partial updates
             * (pause) preserve the current stage below their clip region. */
            gr_wide_clear((int)base, 0, 512, 0);
        else if (ws_nw_full_mirror && world_mode && ws_nw_world_history)
            ;
        else if (ws_nw_full_mirror && ws_prepass_retains &&
                 ws_prepass_frame == (uint32_t)s_frame_count)
            /* The stage is retained, not redrawn (the command list): keep
             * the sidecar's copy of it under the new draws. */
            ;
        else if (ws_nw_full_mirror)
            gr_wide_clear((int)base, (int)draw_area_top,
                (int)(draw_area_bottom < 512u ? draw_area_bottom + 1u : 512u) -
                    (int)draw_area_top, 0);
        else
            gr_wide_clear_margins((int)base, 0, 512, 0, 3);
        return;
    }
}

/* A native-wide sidecar is host-owned and is not automatically redrawn like
 * the guest's canonical framebuffer. Refresh its synthetic columns once per
 * active back buffer and frame, before this list submits any margin geometry. */
/* Only a linked-list DMA names the guest address of the packet each GP0 word
 * comes from; the upper VRAM half (see psx_mod_gpu_high_vram_source) trusts
 * that address inside the walk only. */
static int s_hivram_in_list;

void gpu_ws_begin_linked_list(void) {
    gp0_ot_rank = 0xFFFFu;
    s_hivram_in_list = 1;
    ws_nw_sync_target();
    if (!ws_nw_full_mirror) ws_refresh_current_reveal_margins();
}

void gpu_set_gp0_linked_list_node(uint32_t addr, uint32_t word_count) {
    (void)addr;
    if (word_count == 0) {
        gp0_ot_rank = gp0_ot_rank == 0xFFFFu ? 0u
                                             : (uint16_t)(gp0_ot_rank + 1u);
    }
}

void gpu_ws_end_linked_list(void) {
    gp0_ot_rank = 0xFFFFu;
    s_hivram_in_list = 0;
}


/* Horizontal display range (GP1(06h)) */
static uint32_t h_display_x1;
static uint32_t h_display_x2;

/* Vertical display range (GP1(07h)) */
static uint32_t v_display_y1;
static uint32_t v_display_y2;

/* GPUREAD latch (GP1(10h) get-info result, or VRAM read data) */
static uint32_t gpuread_latch;

/* C0 (VRAM→CPU) capture slot — forward declaration for gpu_read_gpuread */
#define C0_HISTORY_CAP_FWD 32
static struct C0HistEntry {
    uint16_t x, y, w, h;
    uint32_t func_addr, sp_val, s1_val;
    uint32_t first_words[4];
    int read_count;
} c0_history_fwd[C0_HISTORY_CAP_FWD];
static int c0_history_count_fwd = 0;
static int c0_capture_slot_fwd = -1;

/* Vblank presentation callback */
static gpu_vblank_cb vblank_callback;

/* Shaded quad vertex capture (Phase 4.5 debug) — forward declarations
 * so gpu_vblank_tick can reference sq_cap_armed. */
#define SQ_CAP_MAX 32
static GpuSqCapEntry sq_cap_buf[SQ_CAP_MAX];
static int sq_cap_count;
static int sq_cap_armed;

/* GPUSTAT poll counter: in v4, recompiled code runs as native C without
 * per-instruction stepping. The BIOS contains tight VSYNC wait loops that
 * poll GPUSTAT bit 31 (LCF) waiting for it to toggle. LCF only changes
 * via gpu_vblank_tick(), which normally fires from psx_check_interrupts()
 * at dispatch boundaries. A polling loop within a single recompiled
 * function would spin forever.
 *
 * Fix: count GPUSTAT reads and trigger a vblank when the BIOS has polled
 * enough times, approximating the real hardware timing where the field
 * flips every ~33,868 GPU clocks (one NTSC frame). */
#define GPUSTAT_POLL_VBLANK_THRESHOLD 1000
static uint32_t gpustat_poll_count;
uint64_t g_pollhack_vblank_count = 0;  /* instrumentation: poll-fallback VBlank IRQ count */

/* ---- Initialization ---- */

static void gpu_reset_state(int clear_vram) {
    t3_retained_gameplay = 0;
    t3_selector_forget_frame();
    memset(&t3_loading_frame, 0, sizeof(t3_loading_frame));
    t3_force_reveal_count = 0;
    t3_force_background_active = 0;
    if (clear_vram) {
        memset(vram, 0, sizeof(vram));
        gpu_vram_dirty_mark_all();
    }
    gr_init(vram);

    /* Reset GP0 state machine (+ leftover cmd/xfer crumbs that survive in
     * gpu_snapshot and fork av digests on rematch). */
    gp0_state = GP0_IDLE;
    gp0_words_collected = 0;
    gp0_words_needed = 0;
    memset(gp0_cmd_buf, 0, sizeof(gp0_cmd_buf));
    gp0_next_source_addr = 0xFFFFFFFFu;
    gp0_cmd_source_addr = 0xFFFFFFFFu;
    ws_fb_n = 0;
    memset(ws_fb_base, 0, sizeof(ws_fb_base));
    for (int i = 0; i < WS_FB_BASES; i++)
        ws_fb_margin_frame[i] = UINT32_MAX;
    polyline_color = 0;
    polyline_prev_x = polyline_prev_y = 0;
    polyline_prev_c = 0;
    polyline_semi_trans = 0;
    polyline_has_prev = 0;
    vram_write_x = vram_write_y = 0;
    vram_write_w = vram_write_h = 0;
    vram_write_col = vram_write_row = 0;
    vram_write_remaining = 0;
    vram_read_active = 0;
    vram_read_x = vram_read_y = 0;
    vram_read_w = vram_read_h = 0;
    vram_read_col = vram_read_row = 0;

    /* Reset all state to power-on defaults */
    texpage_x = 0;
    texpage_y = 0;
    semi_transparency = 0;
    texpage_colors = 0;
    dither_enabled = 0;
    draw_to_display = 0;
    set_mask_bit = 0;
    check_mask_bit = 0;
    interlace_field = 0;
    reverse_flag = 0;
    texture_disable = 0;

    draw_area_left = 0;
    draw_area_top = 0;
    draw_area_right = 0;
    draw_area_bottom = 0;
    draw_offset_x = 0;
    draw_offset_y = 0;
    texture_window_value = 0;

    hres2 = 0;
    hres1 = 0;
    vres = 0;
    video_mode = 0;
    display_depth = 0;
    vertical_interlace = 0;

    display_disabled = 1;  /* display is OFF after reset */
    irq1_flag = 0;
    dma_direction = 0;
    lcf = 0;

    display_area_x = 0;
    display_area_y = 0;
    h_display_x1 = 0x200;
    h_display_x2 = 0xC00;
    v_display_y1 = 0x010;
    v_display_y2 = 0x100;

    gpuread_latch = 0;
    gpustat_poll_count = 0;
    s_ws_fmv_frame_cache = 0xFFFFFFFFu;
    s_ws_fmv_cached = 0;
    s_d24_upload_x1 = 0;
    s_d24_present_hold = 0;
    s_d24_prev_disp_h = 0;
}

void gpu_init(void) {
    gpu_reset_state(1);
}

/* ---- GPUSTAT read (0x1F801814) ---- */

uint32_t gpu_read_gpustat(void) {
    /* Advance vblank when polled enough times from within a single function.
     * This handles BIOS VSYNC wait loops that poll LCF in tight loops.
     *
     * IMPORTANT: only update emulation state here (LCF + I_STAT). Do NOT
     * fire the vblank callback — that calls sdl_vblank_present, which
     * runs SDL_RenderPresent and SDL_Delay (Sleep). Entering Sleep from
     * an MMIO-read code path means recompiled MIPS code spends real wall
     * time inside Sleep — wrong context, hard to reason about, and
     * accumulates host stack frames inside the recompiled call tree.
     * The callback fires from the proper VBLANK trigger in
     * psx_check_interrupts (cycle-paced). */
    gpustat_poll_count++;
    if (gpustat_poll_count >= GPUSTAT_POLL_VBLANK_THRESHOLD) {
        gpustat_poll_count = 0;
        /* The recompiled BIOS + game carry per-block interrupt checks
         * (psx_check_interrupts_at) and per-block cycle charging, so tight
         * LCF/VSync poll loops DO advance guest cycles and let the ONE
         * cycle-paced VBlank authority (interrupts.c) fire on schedule. The old
         * "spin forever" premise that justified raising VBlank+LCF from a raw
         * GPUSTAT read-count is stale — and it injected ~38 fake VBlanks/s
         * (measured on Crash Bash), delivering ~96/s to the game instead of 60,
         * over-advancing the game's VSync frame counter and jittering animation
         * (character strobe). Firing is now OFF by default; PSX_POLLHACK_VBLANK=1
         * restores the legacy behavior for A/B. */
        static int poll_fire = -1;
        if (poll_fire < 0) {
            const char* e = getenv("PSX_POLLHACK_VBLANK");
            poll_fire = (e && e[0] == '1') ? 1 : 0;
        }
        if (poll_fire) {
            g_pollhack_vblank_count++;   /* count only when actually firing */
            lcf ^= 1;
            psx_irq_raise(0, 0); /* IRQ_VBLANK (GPUSTAT-poll fallback path) */
            /* DEQUEUE: VBlank fired via the GPUSTAT-poll fallback path (distinct
             * from the cycle-paced VBlank in psx_check_interrupts). */
            event_ring_record_aux(EV_DEQ, (uint8_t)SRC_VBLANK, 0xFFFFFFFFu);
        }
    }

    uint32_t stat = 0;

    stat |= (texpage_x & 0xF);
    stat |= (texpage_y & 1) << 4;
    stat |= (semi_transparency & 3) << 5;
    stat |= (texpage_colors & 3) << 7;
    stat |= (dither_enabled & 1) << 9;
    stat |= (draw_to_display & 1) << 10;
    stat |= (set_mask_bit & 1) << 11;
    stat |= (check_mask_bit & 1) << 12;
    stat |= (interlace_field & 1) << 13;
    stat |= (reverse_flag & 1) << 14;
    stat |= (texture_disable & 1) << 15;
    stat |= (hres2 & 1) << 16;
    stat |= (hres1 & 3) << 17;
    stat |= (vres & 1) << 19;
    stat |= (video_mode & 1) << 20;
    stat |= (display_depth & 1) << 21;
    stat |= (vertical_interlace & 1) << 22;
    stat |= (display_disabled & 1) << 23;
    stat |= (irq1_flag & 1) << 24;

    /* Bit 25: DMA request — depends on DMA direction.
     * Direction 0: always 0
     * Direction 1: FIFO not full (always 1 for now — we process instantly)
     * Direction 2: same as bit 28 (ready to receive DMA block)
     * Direction 3: same as bit 27 (ready to send VRAM to CPU)
     */
    switch (dma_direction) {
        case 0: break; /* bit 25 = 0 */
        case 1: stat |= (1u << 25); break;
        case 2: stat |= (1u << 25); break; /* mirrors ready-to-receive */
        case 3: stat |= (1u << 25); break; /* mirrors ready-to-send */
    }

    /* Bit 26: ready to receive cmd word — 1 when not busy */
    stat |= (1u << 26);

    /* Bit 27: ready to send VRAM to CPU — 1 when VRAM read is active */
    if (vram_read_active)
        stat |= (1u << 27);

    /* Bit 28: ready to receive DMA block — 1 when not busy */
    stat |= (1u << 28);

    /* Bits 29-30: DMA direction */
    stat |= (dma_direction & 3) << 29;

    /* Bit 31: LCF — drawing even/odd lines in interlace mode */
    stat |= (lcf & 1) << 31;

    return stat;
}

/* ---- GPUREAD (0x1F801810 read) ---- */

uint32_t gpu_read_gpuread(void) {
    if (!vram_read_active)
        return gpuread_latch;

    /* Read two 16-bit pixels from VRAM and pack into one 32-bit word.
     * Routed through the renderer facade: under the GL backend the GPU-side
     * framebuffer is authoritative and must be synced down before the CPU
     * array is read (no-op cost on the software backend). */
    uint32_t value = 0;
    for (int i = 0; i < 2; i++) {
        uint16_t rx = (vram_read_x + vram_read_col) % 1024;
        uint16_t ry = (vram_read_y + vram_read_row) % 512;
        value |= (uint32_t)gr_vram_read((int)rx, (int)ry) << (i * 16);

        if (++vram_read_col == vram_read_w) {
            vram_read_col = 0;
            if (++vram_read_row == vram_read_h) {
                /* Transfer complete */
                vram_read_active = 0;
                break;
            }
        }
    }

    /* Capture first words for C0 debug */
    if (c0_capture_slot_fwd >= 0 && c0_capture_slot_fwd < C0_HISTORY_CAP_FWD) {
        int rc = c0_history_fwd[c0_capture_slot_fwd].read_count++;
        if (rc < 4)
            c0_history_fwd[c0_capture_slot_fwd].first_words[rc] = value;
        if (!vram_read_active)
            c0_capture_slot_fwd = -1;  /* transfer complete */
    }

    gpuread_latch = value;
    return value;
}

/* ---- GP0 command helpers ---- */

/* Convert 24-bit RGB888 to 16-bit RGB555 (PS1 VRAM format) */
static uint16_t rgb888_to_rgb555(uint32_t color24) {
    uint32_t r = (color24 >>  0) & 0xFF;
    uint32_t g = (color24 >>  8) & 0xFF;
    uint32_t b = (color24 >> 16) & 0xFF;
    return (uint16_t)((r >> 3) | ((g >> 3) << 5) | ((b >> 3) << 10));
}

/* i_stat extern declared earlier in this file (above gpu_read_gpustat). */

/* Netplay: present/finish_frame deferred from mid-psx_cyc_step to the next
 * psx_check_interrupts BB edge. MotK menu wait-loop (0x8006CDA0) was digesting
 * peers at different instr points (post-lw v0 vs post-slt v0=1) → cpu+ram fork
 * on idle sealed resim. Guest VBlank raise / LCF stay immediate. */
static int s_present_pending;
static int s_flushing_present;

void gpu_vblank_clear_deferred_present(void) {
    s_present_pending = 0;
    /* longjmp from flush_resume abandons the flush_present stack frame —
     * must drop the reentrancy guard or every later flush no-ops forever. */
    s_flushing_present = 0;
}

void gpu_vblank_arm_deferred_present(void) {
    /* Coalesce: at most one deferred present. Stacking (≥2) drained in one
     * flush as double finish_frame at the same guest cycle (MotK soak:
     * fin@N and fin@N+1 share dig/cyc → episode skew + clk/tim ±9). */
    if (s_present_pending < 1)
        s_present_pending = 1;
}

int gpu_vblank_present_pending(void) {
    return s_present_pending > 0;
}

void gpu_vblank_release_present_flush_guard(void) {
    s_flushing_present = 0;
}

void gpu_vblank_flush_present(void) {
    if (s_flushing_present || s_present_pending <= 0)
        return;
    /* Belt-and-suspenders with interrupts.c: never finish_frame inside the
     * exception handler (IEc-clear BB edges used to drain present_pending). */
    {
        extern int psx_get_in_exception(void);
        if (psx_get_in_exception())
            return;
    }
    /* Hold finish_frame while native memcard SIO is in flight. MotK needs
     * BB-edge commit for menu-wait determinism, but draining mid card
     * busy-wait wedges save/load on Ape Escape (empty starfield) and the
     * same class of titles. Keep s_present_pending; retry after card idle
     * (sio_hold_present_for_card has a stale escape). */
    {
        extern int psx_netplay_active(void);
        if (psx_netplay_active() && sio_hold_present_for_card())
            return;
    }
    /* MotK menu wait (0x8006CD54↔0x8006CDA0): present ONLY at an explicit
     * CDA0 edge. Never present on a CD54 edge (sticky CDA0 must not allow
     * that — soak ep3 non-det fin@946). Non-wait edges (FMV / cutover) must
     * present even if sticky still names the wait loop — treating sticky as
     * in_wait blocked deferred present for the whole FMV1→FMV2 gap. */
    {
        extern int psx_netplay_active(void);
        extern uint32_t psx_compiled_irq_resume_pc(void);
        extern uint32_t psx_last_irq_check_pc(void);
        extern uint32_t psx_netplay_rb_sticky_bb_pc(void);
        if (psx_netplay_active()) {
            const uint32_t wait_a = 0x8006CD54u;
            const uint32_t wait_b = 0x8006CDA0u;
            uint32_t pc = psx_compiled_irq_resume_pc();
            uint32_t last = psx_last_irq_check_pc();
            uint32_t sticky = psx_netplay_rb_sticky_bb_pc();
            uint32_t edge = pc ? pc : last;
            if (edge == wait_a)
                return;
            if (edge == wait_b || edge != 0u) {
                /* CDA0, or non-wait (FMV/cutover) — present; ignore sticky */
            } else if (sticky == wait_a) {
                return; /* latch cleared, sticky CD54 — defer */
            }
            /* sticky CDA0 or unrelated/0 — present */
        }
    }
    s_flushing_present = 1;
    while (s_present_pending > 0) {
        s_present_pending--;
        if (vblank_callback)
            vblank_callback();
    }
    s_flushing_present = 0;
}

void gpu_vblank_tick(void) {
    lcf ^= 1;
    /* GPUSTAT.13 (interlace FIELD): on real hardware this alternates per
     * field while GP1(08h) vertical interlace is on, in antiphase with the
     * even/odd-lines bit 31 during active display. Modeled here at vblank
     * granularity: field = !LCF while interlaced, pinned to the legacy 0 in
     * progressive (GP1(08h) clears it) so titles see identical GPUSTAT.
     * First consumer
     * is OpenBIOS's shell waitVSync, which polls for the alternating
     * (bit31,bit13) = (1,0)/(0,1) pattern on real hardware — under
     * PCSX-Redux it never runs this path (pcsx_present() short-circuits to
     * the vblank-IRQ wait, and Redux holds bit13 constant at 1), so this
     * poll first became reachable in this runtime. */
    if (vertical_interlace)
        interlace_field = (lcf ^ 1) & 1;
    /* snapshot per-frame draw-offset-Y range for the strobe instrumentation */
    if (g_doff_cnt_this) {
        g_doff_min_last = g_doff_min_this;
        g_doff_max_last = g_doff_max_this;
        g_doff_cnt_last = g_doff_cnt_this;
    }
    g_doff_min_this = 0x7fffffff; g_doff_max_this = -0x7fffffff; g_doff_cnt_this = 0;
    gpustat_poll_count = 0;
    /* Trusted package-selected plugins run on guest VBlank, independent of
     * host presentation, pacing, turbo, or skipped frames. */
    mod_runtime_on_vblank();
    /* Ape LOAD: RAM-only libcard waiter + idle-skip can starve sio_tick /
     * interrupt-check pumps; VBlank always runs. */
    {
        extern void sio_ape_card_unstick_pump(void);
        sio_ape_card_unstick_pump();
    }
    psx_irq_raise(0, 0); /* IRQ_VBLANK (gpu_vblank_tick) */
    if (!vblank_callback)
        return;
    {
        extern int psx_netplay_active(void);
        /* Offline selfcheck keeps immediate present: BB-edge defer +
         * post-IRQ flush reintroduces clk/tim/csv phase skew between warm
         * resim peers (selfcheck soak: many FAILs with d_cyc≠0). Netplay
         * defers — both peers share the same present contract from boot. */
        if (psx_netplay_active()) {
            /* Coalesce to one deferred present (see arm_deferred_present). */
            if (s_present_pending < 1)
                s_present_pending = 1;
        } else {
            vblank_callback();
        }
    }
}

const uint16_t* gpu_get_vram(void) {
    return vram;
}

static uint8_t gpu_vram_byte(uint32_t byte_x, uint32_t y) {
    uint16_t hw = vram[((y & 511u) * 1024u) + ((byte_x >> 1) & 1023u)];
    return (byte_x & 1u) ? (uint8_t)(hw >> 8) : (uint8_t)hw;
}

/* Depth24: note/query/reset the CPU→VRAM upload span tracked above. Used to
 * hide trailing RGB columns when a movie blit doesn't fill the full CRTC
 * width — MotK's Star Wars crawl leaves ~8px of stale VRAM on the right.
 * Only FB-class A0s (w >= 256 halfwords) grow the span; texture uploads must
 * not collapse it. During present-hold, ignore updates entirely. */
static void depth24_note_upload(uint32_t x, uint32_t w) {
    if (!(display_depth & 1u) || w < 256u) return;
    if (s_d24_present_hold > 0) return;
    uint32_t x1 = x + w;
    if (x1 > 1024u) x1 = 1024u;
    if (x1 > s_d24_upload_x1) s_d24_upload_x1 = x1;
}

uint32_t gpu_depth24_rgb_limit(uint32_t display_x, uint32_t crtc_w) {
    if (!(display_depth & 1u) || crtc_w == 0u)
        return crtc_w;
    /* No uploads yet → treat as uncovered (present blanks until first blit). */
    if (s_d24_upload_x1 == 0u)
        return 0u;
    uint32_t dx = display_x & 1023u;
    if (s_d24_upload_x1 <= dx) return 0u;
    uint32_t hw = s_d24_upload_x1 - dx;
    uint32_t rgb = (hw * 2u) / 3u;
    if (rgb == 0u) return 0u;
    if (rgb >= crtc_w) return crtc_w;
    return rgb;
}

void gpu_depth24_upload_span_reset(void) {
    s_d24_upload_x1 = 0;
}

int gpu_depth24_present_hold_tick(void) {
    if (s_d24_present_hold <= 0) return 0;
    s_d24_present_hold--;
    return 1;
}

void gpu_depth24_on_savestate_loaded(void) {
    /* Hold skips Swap — after restore we want the restored VRAM visible now.
     * Upload span / prev_h were restored from the GPU snap. */
    s_d24_present_hold = 0;
}

/* ---- Present-time screen-colour LUT (verified-enhancement, opt-in) -------
 *
 * PRESENT-TIME ONLY. This sits on the 15-bit-scanout -> RGB888 conversion that
 * feeds the SDL/GL present path. It never touches VRAM and never runs on the
 * depth24 (FMV) scanout (see gpu_display_pixel_rgb). It defaults to SCREEN_RAW
 * (the original exact 5->3-replicated expansion below), so with the feature off
 * the conversion — and therefore every hashed/oracle-diffed frame — is
 * byte-identical to upstream. Opt in via PSX_SCREEN={crt,composite,trinitron};
 * any other value (or unset) keeps the raw path.
 *
 * Built lazily on first use because env is read once and the GPU has no
 * settings plumb yet. The raw fast-path below is preserved verbatim so the
 * default never even consults the LUT. */
static ColorLut* s_screen_lut = NULL;
static int       s_screen_lut_init = 0;
static int       s_screen_kind_cfg = SCREEN_RAW;  /* config/launcher-set; env overrides */

void gpu_set_screen_kind(int kind) {
    if (kind < SCREEN_RAW || kind > SCREEN_TRINITRON) kind = SCREEN_RAW;
    if (kind == s_screen_kind_cfg) return;
    s_screen_kind_cfg = kind;
    s_screen_lut_init = 0;  /* rebuild on next scanout */
}

/* The effective screen model (PSX_SCREEN env first, then the config value),
 * read by the OpenGL present pass that draws the CRT scanlines and mask. */
int gpu_get_screen_kind(void) {
    static int env_read = 0, env_kind = -1;
    if (!env_read) {
        const char* name = getenv("PSX_SCREEN");
        ScreenKind k;
        if (name && screen_kind_from_name(name, &k)) env_kind = (int)k;
        env_read = 1;
    }
    return env_kind >= 0 ? env_kind : s_screen_kind_cfg;
}

static void screen_lut_ensure(void) {
    if (s_screen_lut_init) return;
    s_screen_lut_init = 1;
    if (s_screen_lut) { color_lut_destroy(s_screen_lut); s_screen_lut = NULL; }
    /* Precedence: PSX_SCREEN env (debug override) wins if set+valid; otherwise
     * the config/launcher value. Default (no env, raw config) = passthrough. */
    ScreenKind kind = (ScreenKind)s_screen_kind_cfg;
    const char* name = getenv("PSX_SCREEN");
    ScreenKind envk;
    if (name && screen_kind_from_name(name, &envk)) kind = envk;
    if (kind == SCREEN_RAW) {
        s_screen_lut = NULL;  /* raw fast-path; passthrough */
        return;
    }
    ColorSettings s;
    s.screen = kind;
    s.darken = -1.0;          /* per-screen default */
    s.target = DISPLAY_SRGB;
    s_screen_lut = color_lut_create(&s);
    if (s_screen_lut && color_lut_is_passthrough(s_screen_lut)) {
        color_lut_destroy(s_screen_lut);
        s_screen_lut = NULL;
    }
}

static void gpu_rgb555_to_rgb888(uint16_t c, uint8_t* r, uint8_t* g, uint8_t* b) {
    screen_lut_ensure();
    if (s_screen_lut) {
        color_lut_map555(s_screen_lut, c, r, g, b);
        return;
    }
    /* Default raw path — byte-identical to upstream. */
    *r = (uint8_t)((c & 0x1Fu) << 3);
    *g = (uint8_t)(((c >> 5) & 0x1Fu) << 3);
    *b = (uint8_t)(((c >> 10) & 0x1Fu) << 3);
}

void gpu_display_pixel_rgb(const GpuDisplayInfo* di, uint32_t x, uint32_t y,
                           uint8_t* r, uint8_t* g, uint8_t* b) {
    if (di->depth24) {
        uint32_t byte_x = ((di->display_x & 1023u) * 2u) + x * 3u;
        uint32_t vy = (di->display_y + y) & 511u;
        /* No horizontal wrap for 24-bit DAC scanout: bytes past the 2048-byte
         * VRAM row are blank on hardware / accurate emulators, not sheared
         * from X=0. Wrapping here produced a flickering right-edge strip. */
        if (byte_x + 2u >= 2048u) {
            *r = *g = *b = 0;
            return;
        }
        *r = gpu_vram_byte(byte_x + 0u, vy);
        *g = gpu_vram_byte(byte_x + 1u, vy);
        *b = gpu_vram_byte(byte_x + 2u, vy);
        return;
    }

    uint32_t vx = (di->display_x + x) & 1023u;
    uint32_t vy = (di->display_y + y) & 511u;
    gpu_rgb555_to_rgb888(vram[vy * 1024u + vx], r, g, b);
}

uint32_t gpu_display_pixel_argb(const GpuDisplayInfo* di, uint32_t x, uint32_t y) {
    uint8_t r, g, b;
    gpu_display_pixel_rgb(di, x, y, &r, &g, &b);
    return 0xFF000000u | ((uint32_t)r << 16) | ((uint32_t)g << 8) | (uint32_t)b;
}

/* Batch depth24 (FMV) scanline → ARGB. Same semantics as calling
 * gpu_display_pixel_argb(di, x, y) for x in [0, count) (byte-identical
 * output, including the black-fill past the 2048-byte VRAM row), but hoists
 * the per-row invariants (vy, base_byte_x, the "how many pixels are past the
 * row edge" test) out of the per-pixel path instead of recomputing them
 * `count` times and paying three gpu_vram_byte() calls per pixel. The
 * per-pixel path was the dominant present-side cost of FMV frames (3x the
 * VRAM touches of the 16-bit path, done as a function-call chain instead of
 * a straight-line loop). Still scalar C — no host-endianness assumptions,
 * same byte-order shifts as gpu_vram_byte. */
void gpu_depth24_present_row(const GpuDisplayInfo* di, uint32_t y, uint32_t* out,
                             uint32_t count) {
    uint32_t vy = (di->display_y + y) & 511u;
    uint32_t base_byte_x = (di->display_x & 1023u) * 2u;
    const uint16_t* row = vram + (size_t)vy * 1024u;
    uint32_t valid = 0u;
    uint32_t x;

    if (base_byte_x <= 2045u)
        valid = (2045u - base_byte_x) / 3u + 1u;
    if (valid > count)
        valid = count;

    for (x = 0; x < valid; x++) {
        uint32_t byte_x = base_byte_x + x * 3u;
        uint32_t bx1 = byte_x + 1u;
        uint32_t bx2 = byte_x + 2u;
        uint32_t hw0 = row[byte_x >> 1];
        uint32_t hw1 = row[bx1 >> 1];
        uint32_t hw2 = row[bx2 >> 1];
        uint8_t r = (byte_x & 1u) ? (uint8_t)(hw0 >> 8) : (uint8_t)hw0;
        uint8_t g = (bx1 & 1u) ? (uint8_t)(hw1 >> 8) : (uint8_t)hw1;
        uint8_t b = (bx2 & 1u) ? (uint8_t)(hw2 >> 8) : (uint8_t)hw2;
        out[x] = 0xFF000000u | ((uint32_t)r << 16) | ((uint32_t)g << 8) | (uint32_t)b;
    }
    for (; x < count; x++)
        out[x] = 0xFF000000u;
}

int gpu_display_is_depth24(void) {
    return (int)(display_depth & 1u);
}

void gpu_get_display_info(GpuDisplayInfo* out) {
    out->display_x = display_area_x;
    out->display_y = display_area_y;
    out->depth24   = (int)(display_depth & 1u);
    out->disabled  = (int)display_disabled;

    /* Dot-clock divider from GP1(08h) hres (psx-spx / DuckStation). */
    uint32_t cycles;
    uint32_t mode_w;
    if (hres2) {
        cycles = 7;
        mode_w = 368;
    } else {
        static const uint32_t cyc_lut[4] = { 10, 8, 5, 4 };
        static const uint32_t hres_lut[4] = { 256, 320, 512, 640 };
        cycles = cyc_lut[hres1 & 3];
        mode_w = hres_lut[hres1 & 3];
    }

    /* Visible pixel width from GP1(06h): (((X2-X1)/cycles)+2) & ~3 (psx-spx).
     * Fall back to the mode width when the range is unset/degenerate. */
    uint32_t dots = (h_display_x2 > h_display_x1) ? (h_display_x2 - h_display_x1) : 0;
    uint32_t w = mode_w;
    if (dots > 0u && cycles > 0u) {
        w = ((dots / cycles) + 2u) & ~3u;
        if (w == 0u) w = 4u;
    }

    /* DuckStation GetFullDisplayResolution: clamp Y1/Y2 to the broadcast
     * active region before taking the difference. Unclamped Y2 past the
     * active end (common overscan programming) includes a flickering junk
     * line at the bottom of present that DuckStation crops away. */
    const int ymin = video_mode ? 20 : 16;  /* PAL : NTSC */
    const int ymax = video_mode ? 308 : 256;
    int y1 = (int)v_display_y1;
    int y2 = (int)v_display_y2;
    if (y1 < ymin) y1 = ymin;
    if (y1 > ymax) y1 = ymax;
    if (y2 < ymin) y2 = ymin;
    if (y2 > ymax) y2 = ymax;
    uint32_t h = (y2 > y1) ? (uint32_t)(y2 - y1) : 240u;
    if (vres) h *= 2; /* 480i */

    /* 24-bit scanout uses the same CRTC pixel width as 15-bit (DuckStation /
     * Beetle: coordinates stay 16-bit-based; W RGB occupies W*3/2 halfwords).
     * MotK FMV: GP1(06h) yields 512; the logo is centered in that RGB line.
     * A blanket (W*2)/3 (512→341) left-shifts the frame and clips the right
     * of the video — do not reintroduce it. Right-edge junk is a separate
     * present/filter issue, not a reason to shrink CRTC width. */

    /* Clamp to sane maximums */
    if (w > 640) w = 640;
    if (h > 512) h = 512;

    out->width  = w;
    out->height = h;
}

/* Debug accessors for GP1 display-range / mode (TCP gpu_state). */
void gpu_get_crtc_debug(uint32_t *x1, uint32_t *x2, uint32_t *y1, uint32_t *y2,
                        uint32_t *hres1_out, uint32_t *hres2_out) {
    if (x1) *x1 = h_display_x1;
    if (x2) *x2 = h_display_x2;
    if (y1) *y1 = v_display_y1;
    if (y2) *y2 = v_display_y2;
    if (hres1_out) *hres1_out = hres1;
    if (hres2_out) *hres2_out = hres2;
}

void gpu_set_vblank_callback(gpu_vblank_cb cb) {
    vblank_callback = cb;
}

/* Sign-extend an N-bit value to int32_t */
static int32_t sign_extend(uint32_t val, int bits) {
    uint32_t sign_bit = 1u << (bits - 1);
    return (int32_t)((val ^ sign_bit) - sign_bit);
}

/* ---- Polygon rasterizer ---- */

/* Parse a vertex position word: signed 11-bit X and Y */
static void parse_vertex(uint32_t word, int32_t* x, int32_t* y) {
    *x = sign_extend(word & 0x7FFu, 11);
    *y = sign_extend((word >> 16) & 0x7FFu, 11);
}

extern int gte_geometry_correction_lookup(uint32_t packed,
                                          int32_t *x16, int32_t *y16);
extern int gte_geometry_correction_enabled(void);
extern int gte_geometry_position_fallback_enabled(void);
static int s_texture_correction_enabled = 0;
extern void gte_precision_tracking_set(int enabled);

void gpu_texture_correction_set(int enabled) {
    s_texture_correction_enabled = enabled ? 1 : 0;
    gte_precision_tracking_set(enabled);
}

int gpu_texture_correction_enabled(void) {
    return s_texture_correction_enabled;
}

uint32_t gpu_texture_correction_hits(void) {
    return sw_perspective_triangle_count();
}

/* Renderer-independent census of the enhancement seam (ENHANCEMENTS.md
 * G1.10). gpu_texture_correction_hits above counts in the software backend
 * only, so it reads 0 under OpenGL / Vulkan; these count in GP0 parsing. */
static uint32_t s_precision_diag[GPU_PRECISION_DIAG_COUNT];

void gpu_precision_diag_stats(uint32_t out[GPU_PRECISION_DIAG_COUNT]) {
    memcpy(out, s_precision_diag, sizeof(s_precision_diag));
}

/* Geometry triangles with exact words, by the store PC of the first one (the
 * packet builder), so a census can tell one renderer from another (G1.12).
 * Saturates at 32 sites; later ones are not counted. */
#define PRECISE_SITE_MAX 32
static struct { uint32_t pc, exact, partial; } s_precise_sites[PRECISE_SITE_MAX];
static int s_precise_site_count = 0;

static void precise_site_note(uint32_t pc, int full) {
    int i;
    for (i = 0; i < s_precise_site_count; i++)
        if (s_precise_sites[i].pc == pc) break;
    if (i == s_precise_site_count) {
        if (i == PRECISE_SITE_MAX) return;
        s_precise_sites[i].pc = pc;
        s_precise_sites[i].exact = s_precise_sites[i].partial = 0;
        s_precise_site_count++;
    }
    if (full) s_precise_sites[i].exact++;
    else s_precise_sites[i].partial++;
}

/* Seam census (G1.12). On the console a mesh is watertight because two
 * triangles that share an edge carry the same two integer vertices. Every
 * geometry triangle's edges go into a per-frame table keyed by those integer
 * endpoints; an edge seen again whose sub-pixel endpoints differ is a seam
 * the correction opened (or a corrected triangle meeting an uncorrected
 * one). Counted each frame, with the last frame's first samples kept so the
 * vertices involved can be traced (writer PC, derived). */
#define SEAM_TABLE 16384u
#define SEAM_TOLERANCE 1024      /* 1/64 pixel in 16.16 */
typedef struct {
    uint32_t frame;
    uint64_t key;
    int32_t px[2], py[2];        /* sub-pixel endpoints, key order */
    uint32_t pc[2];              /* store PC of each endpoint, 0 = none */
    uint8_t derived[2];
} SeamEdge;
static SeamEdge *s_seam_edges = NULL;
static int s_seam_census = 0;     /* bench only: off, the census costs per edge */

void gpu_geometry_seam_census_set(int enabled) { s_seam_census = enabled ? 1 : 0; }
int gpu_geometry_seam_census_enabled(void) { return s_seam_census; }
#define SEAM_SAMPLE_MAX 16
static GpuSeamSample s_seam_samples[SEAM_SAMPLE_MAX];
static int s_seam_sample_count = 0;
static uint32_t s_seam_sample_frame = 0;

static void seam_note_edge(const int32_t vx[2], const int32_t vy[2],
                           const int32_t fx[2], const int32_t fy[2],
                           const uint32_t pc[2], const uint8_t derived[2]) {
    const uint32_t frame = (uint32_t)s_frame_count;
    int a = 0, b = 1;
    if (vx[1] < vx[0] || (vx[1] == vx[0] && vy[1] < vy[0])) { a = 1; b = 0; }
    if (vx[a] == vx[b] && vy[a] == vy[b]) return;
    const uint64_t key = ((uint64_t)(uint16_t)vx[a] << 48) | ((uint64_t)(uint16_t)vy[a] << 32) |
                         ((uint64_t)(uint16_t)vx[b] << 16) | (uint64_t)(uint16_t)vy[b];
    uint32_t h = (uint32_t)((key * 0x9E3779B97F4A7C15ull) >> 50) & (SEAM_TABLE - 1u);
    for (int probe = 0; probe < 8; probe++, h = (h + 1u) & (SEAM_TABLE - 1u)) {
        SeamEdge *e = &s_seam_edges[h];
        if (e->frame != frame) {
            e->frame = frame; e->key = key;
            e->px[0] = fx[a]; e->py[0] = fy[a]; e->px[1] = fx[b]; e->py[1] = fy[b];
            e->pc[0] = pc[a]; e->pc[1] = pc[b];
            e->derived[0] = derived[a]; e->derived[1] = derived[b];
            return;
        }
        if (e->key != key) continue;
        const int32_t d = abs(e->px[0] - fx[a]) + abs(e->py[0] - fy[a]) +
                          abs(e->px[1] - fx[b]) + abs(e->py[1] - fy[b]);
        if (d <= SEAM_TOLERANCE) return;
        s_precision_diag[GPU_DIAG_SEAM_EDGES]++;
        if (s_seam_sample_frame != frame) { s_seam_sample_frame = frame; s_seam_sample_count = 0; }
        if (s_seam_sample_count < SEAM_SAMPLE_MAX) {
            GpuSeamSample *o = &s_seam_samples[s_seam_sample_count++];
            o->frame = frame;
            for (int k = 0; k < 2; k++) {
                const int src = k ? b : a;
                o->x[k] = (int16_t)vx[src]; o->y[k] = (int16_t)vy[src];
                o->first_fx[k] = e->px[k]; o->first_fy[k] = e->py[k];
                o->first_pc[k] = e->pc[k]; o->first_derived[k] = e->derived[k];
                o->second_fx[k] = fx[src]; o->second_fy[k] = fy[src];
                o->second_pc[k] = pc[src]; o->second_derived[k] = derived[src];
            }
        }
        return;
    }
}

static void seam_note_triangle(const int32_t vx[3], const int32_t vy[3],
                               const int32_t fx[3], const int32_t fy[3],
                               const uint32_t pc[3], const uint8_t derived[3]) {
    if (!s_seam_edges) {
        s_seam_edges = (SeamEdge *)calloc(SEAM_TABLE, sizeof(SeamEdge));
        if (!s_seam_edges) return;
    }
    for (int i = 0; i < 3; i++) {
        const int j = (i + 1) % 3;
        const int32_t ex[2] = { vx[i], vx[j] }, ey[2] = { vy[i], vy[j] };
        const int32_t px[2] = { fx[i], fx[j] }, py[2] = { fy[i], fy[j] };
        const uint32_t epc[2] = { pc[i], pc[j] };
        const uint8_t ed[2] = { derived[i], derived[j] };
        seam_note_edge(ex, ey, px, py, epc, ed);
    }
}

/* Pixel-cell merge (G1.12). Models often carry distinct vertices a fraction
 * of a pixel apart where two parts meet (unwelded joints); the console's
 * integer positions put them on the same pixel and the mesh is watertight.
 * At sub-pixel precision they come apart and the gap shows (Tekken 3: thin
 * lines between body parts, more of them as a fighter gets small on screen).
 * So within a frame, every corrected vertex whose packet word lands on an
 * integer pixel already used by a corrected vertex takes that vertex's
 * sub-pixel position: wherever the console joins two vertices, they stay
 * joined; a vertex alone on its pixel keeps its own position. Keyed by the
 * drawn integer position (offsets included), reset every frame. */
#define CELL_TABLE 16384u
typedef struct { uint32_t frame; int32_t x, y; int32_t fx, fy; } PreciseCell;
static PreciseCell *s_precise_cells = NULL;
static int s_cell_merge = 1;

void gpu_geometry_cell_merge_set(int enabled) { s_cell_merge = enabled ? 1 : 0; }
int gpu_geometry_cell_merge_enabled(void) { return s_cell_merge; }

static void precise_cell_merge(const int32_t vx[3], const int32_t vy[3],
                               int32_t fx[3], int32_t fy[3]) {
    if (!s_precise_cells) {
        s_precise_cells = (PreciseCell *)calloc(CELL_TABLE, sizeof(PreciseCell));
        if (!s_precise_cells) return;
    }
    const uint32_t frame = (uint32_t)s_frame_count + 1u;   /* 0 = empty */
    for (int i = 0; i < 3; i++) {
        uint32_t h = ((uint32_t)vx[i] * 0x9E3779B1u ^ (uint32_t)vy[i] * 0x85EBCA77u) >> 18;
        for (int probe = 0; probe < 8; probe++, h = (h + 1u) & (CELL_TABLE - 1u)) {
            PreciseCell *c = &s_precise_cells[h];
            if (c->frame != frame) {
                c->frame = frame; c->x = vx[i]; c->y = vy[i];
                c->fx = fx[i]; c->fy = fy[i];
                break;
            }
            if (c->x != vx[i] || c->y != vy[i]) continue;
            if (c->fx != fx[i] || c->fy != fy[i]) {
                fx[i] = c->fx; fy[i] = c->fy;
                s_precision_diag[GPU_DIAG_PRECISE_VERTICES_MERGED]++;
            }
            break;
        }
    }
}

/* Triangle record (bench, G1.12): the geometry triangles drawn during each
 * of the last two guest VBlank periods, with drawn integer and sub-pixel
 * positions, store PC and derived flag per vertex. capture_plan arms it and
 * dumps it beside a capture taken at the same VBlank, so a defect seen in
 * one frame can be traced to the triangles that drew it. Off: one flag. */
typedef struct {
    int32_t vx[3], vy[3], fx[3], fy[3];
    int32_t ix[3], iy[3];        /* ideal 16.16 position, INT32_MIN unknown */
    uint32_t pc[3], addr[3], src, cmd;
    uint8_t derived[3], exact;
    /* Reference comparison (pgxp-vertex-log): packet word index, raw
     * position word and tracked depth (0 = none) per vertex. */
    uint32_t word[3];
    uint8_t idx[3];
    uint16_t z[3];
} GpuTriRecord;
#define TRI_RECORD_MAX 8192
static GpuTriRecord *s_tri_rec[3];
static int s_tri_rec_n[3];
static int s_tri_rec_cur = 0;
int g_gpu_tri_record = 0;

void gpu_tri_record_vblank(void) {
    s_tri_rec_cur = (s_tri_rec_cur + 1) % 3;
    s_tri_rec_n[s_tri_rec_cur] = 0;
}

extern int gte_precision_word_ideal(uint32_t addr, uint32_t packed,
                                    int32_t *ix16, int32_t *iy16);

/* Address of word `index` of the current command for the precision store:
 * RAM folded to 2 MiB as the DMA does, but a word in the mods' GPU-DMA
 * aperture kept whole (mod_memory.h; the DMA reaches it with 24-bit tags),
 * so that it is not taken for a RAM word (G1.13). */
static uint32_t packet_word_addr(int index) {
    const uint32_t a = (gp0_cmd_source_addr + (uint32_t)index * 4u) & 0x00FFFFFCu;
    return a >= PSX_MOD_GPU_DMA_APERTURE_BASE ? a : (a & 0x1FFFFCu);
}

/* Packet word address of vertex i of the current command, 0 if unknown. */
static uint32_t tri_word_addr(int index) {
    if (gp0_cmd_source_addr == 0xFFFFFFFFu) return 0;
    return packet_word_addr(index);
}

static void tri_record(const int indices[3], const int32_t vx[3], const int32_t vy[3],
                       const int32_t fx[3], const int32_t fy[3], const uint32_t pc[3],
                       const uint8_t derived[3], int exact, const uint16_t z[3]) {
    if (!s_tri_rec[s_tri_rec_cur]) {
        s_tri_rec[s_tri_rec_cur] = (GpuTriRecord *)calloc(TRI_RECORD_MAX, sizeof(GpuTriRecord));
        if (!s_tri_rec[s_tri_rec_cur]) return;
    }
    if (s_tri_rec_n[s_tri_rec_cur] >= TRI_RECORD_MAX) return;
    GpuTriRecord *r = &s_tri_rec[s_tri_rec_cur][s_tri_rec_n[s_tri_rec_cur]++];
    for (int i = 0; i < 3; i++) {
        r->vx[i] = vx[i]; r->vy[i] = vy[i]; r->fx[i] = fx[i]; r->fy[i] = fy[i];
        r->pc[i] = pc[i]; r->derived[i] = derived[i];
        r->addr[i] = tri_word_addr(indices[i]);
        r->ix[i] = r->iy[i] = INT32_MIN;
        int32_t ix, iy, raw_x, raw_y;
        const uint32_t word = gp0_cmd_buf[indices[i]];
        if (r->addr[i] && gte_precision_word_ideal(r->addr[i], word, &ix, &iy)) {
            parse_vertex(word, &raw_x, &raw_y);
            r->ix[i] = (int32_t)((int64_t)ix + (int64_t)(vx[i] - raw_x) * 65536);
            r->iy[i] = (int32_t)((int64_t)iy + (int64_t)(vy[i] - raw_y) * 65536);
        }
        r->idx[i] = (uint8_t)indices[i]; r->word[i] = gp0_cmd_buf[indices[i]]; r->z[i] = z[i];
    }
    r->exact = (uint8_t)exact;
    r->src = gp0_cmd_source_addr;
    r->cmd = gp0_cmd_buf[0];
}

/* Text, one triangle a line: period (-1 = previous VBlank period, 0 = the
 * one that just ended), exact words, source address, then per vertex the
 * drawn integer x y, drawn x y (sub-pixel when corrected), store PC,
 * derived, packet word address, ideal x y ("-" when unknown); then the
 * packet's command word (opcode and colour: tells one surface from another
 * in a census), and for tools/pgxp_ref_capture.py the three packet word
 * indices, the three raw position words and the three tracked depths
 * (0 = none). */
const char *gpu_tri_record_dump(const char *path) {
    FILE *f = fopen(path, "w");
    if (!f) return "cannot open triangle dump";
    for (int k = 1; k >= 0; k--) {
        const int b = (s_tri_rec_cur + 3 - 1 - k) % 3;
        for (int t = 0; t < s_tri_rec_n[b] && s_tri_rec[b]; t++) {
            const GpuTriRecord *r = &s_tri_rec[b][t];
            fprintf(f, "%d %d %08X", -k, r->exact, r->src);
            for (int i = 0; i < 3; i++) {
                fprintf(f, " %d %d %.4f %.4f %08X %d %06X", r->vx[i], r->vy[i],
                        r->fx[i] / 65536.0, r->fy[i] / 65536.0, r->pc[i], r->derived[i],
                        r->addr[i]);
                if (r->ix[i] == INT32_MIN) fprintf(f, " - -");
                else fprintf(f, " %.4f %.4f", r->ix[i] / 65536.0, r->iy[i] / 65536.0);
            }
            fprintf(f, " %08X %d %d %d %08X %08X %08X %u %u %u\n", r->cmd, r->idx[0], r->idx[1],
                    r->idx[2], r->word[0], r->word[1], r->word[2], r->z[0], r->z[1], r->z[2]);
        }
    }
    fclose(f);
    return NULL;
}

int gpu_precision_diag_seams(GpuSeamSample *out, int max) {
    int n = s_seam_sample_count < max ? s_seam_sample_count : max;
    memcpy(out, s_seam_samples, (size_t)n * sizeof(*out));
    return n;
}

int gpu_precision_diag_triangle_sites(uint32_t *pc, uint32_t *exact,
                                      uint32_t *partial, int max) {
    int n = s_precise_site_count < max ? s_precise_site_count : max;
    for (int i = 0; i < n; i++) {
        pc[i] = s_precise_sites[i].pc;
        exact[i] = s_precise_sites[i].exact;
        partial[i] = s_precise_sites[i].partial;
    }
    return n;
}

/* A tracked projection is usable for a packet word only if its integer part
 * is the word itself: a saturated (off-screen) projection keeps its true
 * 16.16 position, which no longer matches the clamped SXY. A vertex the CPU
 * computed from packed words (G1.12, `derived`) is allowed one pixel per
 * half-word: the game rounds each term before adding, the shadow does not.
 * Every packet sharing that vertex reads the same shadow, so they agree.
 * The word is read as the GPU reads it, 11 bits per coordinate: packed
 * arithmetic on a negative X carries garbage into bits 11-15 (Tekken 3's
 * joint welds give 0x7FFF for -1), which the console never sees. The
 * comparison itself is plain, so a position that would wrap is refused. */
static int precise_matches_word(uint32_t word, int32_t x16, int32_t y16,
                                int derived) {
    int32_t raw_x, raw_y;
    parse_vertex(word, &raw_x, &raw_y);
    const int32_t dx = (x16 >> 16) - raw_x;
    const int32_t dy = (y16 >> 16) - raw_y;
    const int32_t tol = derived ? 1 : 0;
    return dx >= -tol && dx <= tol && dy >= -tol && dy <= tol;
}

/* Sub-pixel positions for one GP0 triangle (geometry_correction).
 *
 * Exact path first (ENHANCEMENTS.md G1.11): a position word whose packet
 * address holds a tracked SWC2 projection store of that same value gets that
 * projection's 16.16 position, the primary path of both reference PGXP
 * implementations (G1.2). It is per vertex: a word without provenance keeps
 * its integer position, and since a word's answer depends only on its own
 * store, two packets that carry the same projected vertex agree on it. No
 * screen-position guess is involved, so nothing on this path can be ambiguous.
 *
 * The position-keyed cache (G1.4) is only a fallback, off unless
 * gte_geometry_position_fallback_set(1), used all three or nothing for a
 * triangle with no exact word at all: requiring a full match keeps HUD and
 * sprites that share one coordinate with a projection uncorrected. The
 * integer delta folds in draw offsets and any widescreen adjustment. */
static void prepare_precise_triangle(int i0, int i1, int i2,
                                     const int32_t vx[3], const int32_t vy[3]) {
    const int indices[3] = { i0, i1, i2 };
    int32_t fx[3], fy[3];
    const int geometry_enabled = gte_geometry_correction_enabled();
    gr_set_perspective_triangle(0, 0.0f, 0.0f, 0.0f);
    s_precision_diag[GPU_DIAG_PRECISE_TRIANGLES]++;
    if (!geometry_enabled) {
        gr_set_precise_triangle(0, 0,0, 0,0, 0,0);
        if (g_gpu_tri_record) {
            /* Record the console's own positions too: the baseline the
             * geometry gates are calibrated against (G1.12). */
            const uint32_t no_pc[3] = { 0, 0, 0 };
            const uint8_t no_derived[3] = { 0, 0, 0 };
            const uint16_t no_z[3] = { 0, 0, 0 };
            int32_t ix[3], iy[3];
            for (int i = 0; i < 3; i++) {
                ix[i] = (int32_t)((int64_t)vx[i] * 65536);
                iy[i] = (int32_t)((int64_t)vy[i] * 65536);
            }
            tri_record(indices, vx, vy, ix, iy, no_pc, no_derived, 0, no_z);
        }
        return;
    }
    int exact = 0;
    uint32_t first_exact_addr = 0;
    uint32_t seam_pc[3] = { 0, 0, 0 };
    uint8_t seam_derived[3] = { 0, 0, 0 };
    uint16_t rec_z[3] = { 0, 0, 0 };
    for (int i = 0; i < 3; i++) {
        fx[i] = (int32_t)((int64_t)vx[i] * 65536);
        fy[i] = (int32_t)((int64_t)vy[i] * 65536);
    }
    if (gp0_cmd_source_addr != 0xFFFFFFFFu) {
        for (int i = 0; i < 3; i++) {
            const uint32_t word = gp0_cmd_buf[indices[i]];
            const uint32_t addr = packet_word_addr(indices[i]);
            int32_t raw_x, raw_y, x16, y16;
            uint8_t derived = 0;
            parse_vertex(word, &raw_x, &raw_y);
            uint16_t z16 = 0;
            const int tracked = gte_precision_load_word(addr, word, &x16, &y16, &z16, &derived);
            if (tracked && precise_matches_word(word, x16, y16, derived)) {
                rec_z[i] = z16;
                fx[i] = (int32_t)((int64_t)x16 + (int64_t)(vx[i] - raw_x) * 65536);
                fy[i] = (int32_t)((int64_t)y16 + (int64_t)(vy[i] - raw_y) * 65536);
                if (!exact) first_exact_addr = addr;
                exact++;
                seam_pc[i] = gte_precision_word_writer_pc(addr);
                seam_derived[i] = derived;
                if (derived) s_precision_diag[GPU_DIAG_PRECISE_WORDS_DERIVED]++;
            } else {
                if (tracked) s_precision_diag[GPU_DIAG_PRECISE_WORDS_REFUSED]++;
                fx[i] = (int32_t)((int64_t)vx[i] * 65536);
                fy[i] = (int32_t)((int64_t)vy[i] * 65536);
            }
        }
    }
    if (exact > 0 && s_cell_merge) precise_cell_merge(vx, vy, fx, fy);
    if (s_seam_census) seam_note_triangle(vx, vy, fx, fy, seam_pc, seam_derived);
    if (g_gpu_tri_record) tri_record(indices, vx, vy, fx, fy, seam_pc, seam_derived, exact, rec_z);
    if (exact > 0) {
        s_precision_diag[GPU_DIAG_PRECISE_WORDS_EXACT] += (uint32_t)exact;
        s_precision_diag[exact == 3 ? GPU_DIAG_PRECISE_TRIANGLES_EXACT
                                    : GPU_DIAG_PRECISE_TRIANGLES_PARTIAL]++;
        precise_site_note(gte_precision_word_writer_pc(first_exact_addr), exact == 3);
        gr_set_precise_triangle(1, fx[0],fy[0], fx[1],fy[1], fx[2],fy[2]);
        return;
    }
    if (!gte_geometry_position_fallback_enabled()) {
        gr_set_precise_triangle(0, 0,0, 0,0, 0,0);
        return;
    }
    for (int i = 0; i < 3; i++) {
        const uint32_t word = gp0_cmd_buf[indices[i]];
        int32_t raw_x, raw_y;
        parse_vertex(word, &raw_x, &raw_y);
        if (!gte_geometry_correction_lookup(word, &fx[i], &fy[i])) {
            gr_set_precise_triangle(0, 0,0, 0,0, 0,0);
            return;
        }
        fx[i] = (int32_t)((int64_t)fx[i] +
                          (int64_t)(vx[i] - raw_x) * 65536);
        fy[i] = (int32_t)((int64_t)fy[i] +
                          (int64_t)(vy[i] - raw_y) * 65536);
    }
    s_precision_diag[GPU_DIAG_PRECISE_TRIANGLES_POSITION]++;
    gr_set_precise_triangle(1, fx[0],fy[0], fx[1],fy[1], fx[2],fy[2]);
}

/* Axis-aligned quads under geometry correction (G1.14). The textured-quad
 * path and the semi-transparent mono-quad path draw a quad whose integer
 * corners form a screen-aligned rectangle as a single rect, which has no
 * sub-pixel corners. A world quad that faces the camera rounds to such a
 * rectangle: drawn as a rect it stays on the integer grid while its
 * corrected neighbours move by their fraction, and a crack up to a pixel
 * wide opens along the shared edge (Tekken 3's arcade stages: the sky
 * through a courtyard door). With geometry on, a quad with an exact
 * position word is drawn as its two triangles instead; with geometry off,
 * or without an exact word (2D, UI), the rect path is unchanged.
 * video_enhancements geometry_rect_quads (on by default) switches it. */
static int s_rect_quads_precise = 1;

void gpu_geometry_rect_quads_set(int enabled) { s_rect_quads_precise = enabled ? 1 : 0; }
int gpu_geometry_rect_quads_enabled(void) { return s_rect_quads_precise; }

/* idx: the quad's four position word indices, in packet order. */
static int precise_rect_quad(const int idx[4]) {
    if (!s_rect_quads_precise || !gte_geometry_correction_enabled() ||
        gp0_cmd_source_addr == 0xFFFFFFFFu)
        return 0;
    for (int i = 0; i < 4; i++) {
        const uint32_t word = gp0_cmd_buf[idx[i]];
        int32_t x16, y16;
        uint8_t derived = 0;
        if (gte_precision_load_word(packet_word_addr(idx[i]), word, &x16, &y16, NULL, &derived) &&
            precise_matches_word(word, x16, y16, derived)) {
            s_precision_diag[GPU_DIAG_PRECISE_RECT_QUADS]++;
            return 1;
        }
    }
    return 0;
}

/* A quad the rect path keeps, in the triangle record: its two triangles
 * (0 1 2, 2 1 3) at the integer corners it is drawn at, uncorrected, with
 * the store PC of each tracked word so that the gates put it in its mesh.
 * Without it the record has a hole wherever a rect was drawn and the gates
 * cannot see a crack along its edge. vx, vy: drawn positions. */
static void tri_record_rect_quad(const int idx[4], const int32_t vx[4], const int32_t vy[4]) {
    static const int tri[2][3] = { { 0, 1, 2 }, { 2, 1, 3 } };
    if (!g_gpu_tri_record) return;
    for (int t = 0; t < 2; t++) {
        int ind[3];
        int32_t x[3], y[3], fx[3], fy[3];
        uint32_t pc[3] = { 0, 0, 0 };
        const uint8_t no_derived[3] = { 0, 0, 0 };
        const uint16_t no_z[3] = { 0, 0, 0 };
        for (int k = 0; k < 3; k++) {
            const int i = tri[t][k];
            ind[k] = idx[i];
            x[k] = vx[i];
            y[k] = vy[i];
            fx[k] = (int32_t)((int64_t)vx[i] * 65536);
            fy[k] = (int32_t)((int64_t)vy[i] * 65536);
            if (gp0_cmd_source_addr != 0xFFFFFFFFu) {
                const uint32_t addr = packet_word_addr(idx[i]);
                if (gte_precision_load_word(addr, gp0_cmd_buf[idx[i]], NULL, NULL, NULL, NULL))
                    pc[k] = gte_precision_word_writer_pc(addr);
            }
        }
        tri_record(ind, x, y, fx, fy, pc, no_derived, 0, no_z);
    }
}

/* Enable perspective UVs only when every position word came from an exact
 * SWC2 projection store at that same DMA packet address. This preserves the
 * association through ordering-table reordering and rejects CPU-built UI. */
static void prepare_texture_triangle(int i0, int i1, int i2) {
    gr_set_perspective_triangle(0, 0.0f, 0.0f, 0.0f);
    if (!s_texture_correction_enabled || gp0_cmd_source_addr == 0xFFFFFFFFu)
        return;
    int indices[3] = { i0, i1, i2 };
    uint16_t z[3];
    int exact = 0;
    s_precision_diag[GPU_DIAG_TEXTURE_TRIANGLES]++;
    for (int i = 0; i < 3; i++) {
        uint32_t addr = packet_word_addr(indices[i]);
        if (gte_precision_load_word(addr, gp0_cmd_buf[indices[i]], NULL, NULL, &z[i], NULL) &&
            z[i] != 0)
            exact++;
    }
    s_precision_diag[GPU_DIAG_TEXTURE_WORDS_EXACT] += (uint32_t)exact;
    if (exact != 3) return;
    s_precision_diag[GPU_DIAG_TEXTURE_TRIANGLES_EXACT]++;
    float q[3] = { 1.0f / (float)z[0], 1.0f / (float)z[1], 1.0f / (float)z[2] };
    float qmax = q[0];
    if (q[1] > qmax) qmax = q[1];
    if (q[2] > qmax) qmax = q[2];
    if (qmax <= 0.0f) return;
    gr_set_perspective_triangle(1, q[0] / qmax, q[1] / qmax, q[2] / qmax);
}

/* Write a single pixel to VRAM with draw area clipping and mask bit handling */
static void raster_pixel(int32_t x, int32_t y, uint16_t color) {
    if (x < (int32_t)draw_area_left || x > (int32_t)draw_area_right) return;
    if (y < (int32_t)draw_area_top  || y > (int32_t)draw_area_bottom) return;
    uint32_t vx = (uint32_t)x & 1023u;
    uint32_t vy = (uint32_t)y & 511u;
    uint32_t idx = vy * 1024 + vx;
    if (check_mask_bit && (vram[idx] & 0x8000u)) return;
    vram[idx] = color | (set_mask_bit ? 0x8000u : 0u);
    gpu_vram_dirty_mark_row(vy);
}

/* Inclusive draw-area reject (same predicate as raster_pixel / hardware clip).
 *
 * MotK inter-movie / title / char-select OT drains often set GP0(E3/E4) to
 * (0,0)-(0,0) then submit thousands of 1x1 dots and shaded quads. Real GPU
 * clips those for free; our GL path was building two triangles per clipped
 * prim (gpu_share ~0.9, host FPS ~5–10). Skip the host rasterizer when the
 * post-offset bbox cannot touch the draw area. Side effects that must still
 * run (texpage latch, oversize reject) happen before these checks.
 *
 * Native-wide is intentionally different in X: the mirror renderer translates
 * canonical framebuffer coordinates by the live reveal offset and scissors to
 * the FULL wide surface, not GP0(E3/E4)'s 4:3 X range. Commit 31015ce originally
 * compared every primitive only with the guest draw area here, rejecting the
 * margin geometry before the mirror renderer could see it. Match the mirror's
 * exact X extent while its framebuffer target is active; Y remains the guest
 * draw area because native-wide does not extend vertically. At 4:3, in FMV/
 * menus, in squash mode, and for offscreen texture targets, margin is zero and
 * this remains the original fast reject byte-for-byte.
 *
 * OpokXeno independently identified the same host-side regression on Xenogears
 * and contributed the original generalized fix in psxrecomp PR #73:
 * https://github.com/mstan/psxrecomp/pull/73
 * Keep that credit with this guarded framebuffer-target variant. */
static inline int32_t draw_area_wide_x_margin(void) {
    if (!ws_native_wide_active() || !ws_is_fb_base(draw_area_left)) return 0;
    return (int32_t)ws_nw_offset();
}

static inline void draw_area_host_x_bounds(int32_t *left, int32_t *right) {
    int32_t margin = draw_area_wide_x_margin();
    *left  = (int32_t)draw_area_left;
    *right = (int32_t)draw_area_right;
    if (margin > 0) {
        /* Use the union of the guest draw area and the widescreen mirror.
         * Wider staging areas may share the framebuffer X origin; clamping them
         * to the mirror width would drop valid canonical VRAM writes. */
        int32_t wide_left  = (int32_t)draw_area_left - margin;
        int32_t wide_right = (int32_t)draw_area_left + (int32_t)ws_disp_w() + margin - 1;
        if (wide_left  < *left)  *left  = wide_left;
        if (wide_right > *right) *right = wide_right;
    }
}

static inline int draw_area_out_point(int32_t x, int32_t y) {
    int32_t left, right;
    draw_area_host_x_bounds(&left, &right);
    return x < left || x > right
        || y < (int32_t)draw_area_top  || y > (int32_t)draw_area_bottom;
}

static inline int draw_area_out_bbox(const int32_t *vx, const int32_t *vy, int n) {
    int32_t minx = vx[0], maxx = vx[0], miny = vy[0], maxy = vy[0];
    for (int i = 1; i < n; i++) {
        if (vx[i] < minx) minx = vx[i];
        if (vx[i] > maxx) maxx = vx[i];
        if (vy[i] < miny) miny = vy[i];
        if (vy[i] > maxy) maxy = vy[i];
    }
    int32_t left, right;
    draw_area_host_x_bounds(&left, &right);
    return maxx < left || minx > right
        || maxy < (int32_t)draw_area_top  || miny > (int32_t)draw_area_bottom;
}

static inline int draw_area_out_rect(int32_t x, int32_t y, int w, int h) {
    if (w <= 0 || h <= 0) return 1;
    int32_t left, right;
    draw_area_host_x_bounds(&left, &right);
    return (x + w - 1) < left
        || x > right
        || (y + h - 1) < (int32_t)draw_area_top
        || y > (int32_t)draw_area_bottom;
}

/* Rasterize a flat-shaded triangle using DDA scanline fill.
 * Vertices are in screen coordinates (draw offset already applied). */
static void raster_triangle(int32_t x0, int32_t y0,
                            int32_t x1, int32_t y1,
                            int32_t x2, int32_t y2,
                            uint16_t color)
{
    /* Sort vertices by Y (ascending). */
    int32_t tx, ty;
    if (y0 > y1) { tx=x0; ty=y0; x0=x1; y0=y1; x1=tx; y1=ty; }
    if (y1 > y2) { tx=x1; ty=y1; x1=x2; y1=y2; x2=tx; y2=ty; }
    if (y0 > y1) { tx=x0; ty=y0; x0=x1; y0=y1; x1=tx; y1=ty; }

    /* Reject degenerate (zero-height) or oversized triangles. */
    if (y0 == y2) return;
    if ((x2 - x0) > 1023 || (x0 - x2) > 1023) return;
    if ((y2 - y0) > 511) return;

    /* 64-bit fixed-point DDA (32.32) matching PS1 hardware behavior.
     * Reference: DuckStation gpu_sw_rasterizer.inl makefp_xy / makestep_xy */
    #define FP_ONE  (1LL << 32)
    #define MAKE_FP(v) (((int64_t)(v) << 32) + (FP_ONE - (1 << 11)))
    #define MAKE_STEP(dx, dy) \
        ((((int64_t)(dx) << 32) + ((dx) < 0 ? -((dy)-1) : (((dx) > 0) ? ((dy)-1) : 0))) / (dy))
    #define UNFP(fp) ((int32_t)((uint64_t)(fp) >> 32))

    /* Upper half: y0 to y1 */
    if (y1 > y0) {
        int32_t dy_long  = y2 - y0;
        int32_t dy_short = y1 - y0;
        int64_t base   = MAKE_FP(x0);
        int64_t step_long  = MAKE_STEP(x2 - x0, dy_long);
        int64_t step_short = MAKE_STEP(x1 - x0, dy_short);
        /* Determine which edge is left vs right */
        int64_t lx, rx, ls, rs;
        if (step_long < step_short) {
            lx = base; ls = step_long; rx = base; rs = step_short;
        } else {
            lx = base; ls = step_short; rx = base; rs = step_long;
        }
        for (int32_t y = y0; y < y1; y++) {
            int32_t xl = UNFP(lx);
            int32_t xr = UNFP(rx);
            for (int32_t x = xl; x < xr; x++)
                raster_pixel(x, y, color);
            lx += ls; rx += rs;
        }
    }

    /* Lower half: y1 to y2 */
    if (y2 > y1) {
        int32_t dy_long  = y2 - y0;
        int32_t dy_short = y2 - y1;
        /* Long edge continues from y0 to y2 */
        int64_t step_long  = MAKE_STEP(x2 - x0, dy_long);
        int64_t long_at_y1 = MAKE_FP(x0) + step_long * (y1 - y0);
        int64_t short_start = MAKE_FP(x1);
        int64_t step_short = MAKE_STEP(x2 - x1, dy_short);
        /* Determine left/right from the upper half's orientation */
        int64_t lx, rx, ls, rs;
        int64_t full_step_short_upper = (y1 > y0) ? MAKE_STEP(x1 - x0, y1 - y0) : 0;
        if (step_long < full_step_short_upper ||
            (y1 == y0 && long_at_y1 <= short_start)) {
            lx = long_at_y1; ls = step_long; rx = short_start; rs = step_short;
        } else {
            lx = short_start; ls = step_short; rx = long_at_y1; rs = step_long;
        }
        for (int32_t y = y1; y < y2; y++) {
            int32_t xl = UNFP(lx);
            int32_t xr = UNFP(rx);
            for (int32_t x = xl; x < xr; x++)
                raster_pixel(x, y, color);
            lx += ls; rx += rs;
        }
    }

    #undef FP_ONE
    #undef MAKE_FP
    #undef MAKE_STEP
    #undef UNFP
}

/* Execute mono triangle (GP0 0x20-0x23) */
static void gp0_exec_mono_tri(void) {
    int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
    uint16_t color = rgb888_to_rgb555(gp0_cmd_buf[0] & 0xFFFFFFu);
    int32_t vx[3], vy[3];
    for (int i = 0; i < 3; i++) {
        parse_vertex(gp0_cmd_buf[1 + i], &vx[i], &vy[i]);
    }
    if (psx_gpu_triangle_oversize(vx, vy, 0, 1, 2)) return;
    ws_nw_hud_shift_vertices(vx, 3);
    for (int i = 0; i < 3; i++) {
        vx[i] += draw_offset_x;
        vy[i] += draw_offset_y;
    }
    if (draw_area_out_bbox(vx, vy, 3)) return;
    gr_set_semi_transparency(semi_trans, (int)semi_transparency);
    prepare_precise_triangle(1, 2, 3,
                             vx, vy);
    gr_draw_flat_triangle(vx[0], vy[0], vx[1], vy[1], vx[2], vy[2], color);
}

/* Execute mono quad (GP0 0x28-0x2B) — two triangles: (0,1,2) and (2,1,3) */
static void gp0_exec_mono_quad(void) {
    int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
    uint16_t color = rgb888_to_rgb555(gp0_cmd_buf[0] & 0xFFFFFFu);
    int32_t vx[4], vy[4];
    for (int i = 0; i < 4; i++)
        parse_vertex(gp0_cmd_buf[1 + i], &vx[i], &vy[i]);
    int rej_a = psx_gpu_triangle_oversize(vx, vy, 0, 1, 2);
    int rej_b = psx_gpu_triangle_oversize(vx, vy, 2, 1, 3);
    if (rej_a && rej_b) return;

    /* Full-screen filters are commonly encoded as an axis-aligned quad. Drawing
     * a semi-transparent quad as two independent triangles blends their shared
     * diagonal twice; render the equivalent rectangle once to avoid that seam.
     * The full-screen helper also grows the native 320-wide filter across the
     * sidecar surface in native-wide mode. Ordinary world quads are unchanged. */
    if (vx[0] == vx[2] && vx[1] == vx[3] &&
        vy[0] == vy[1] && vy[2] == vy[3] &&
        vx[1] > vx[0] && vy[2] > vy[0] &&
        vx[0] <= 0 && vx[1] >= ws_disp_w() &&
        vy[0] <= 0 && vy[2] >= ws_disp_h()) {
        int32_t x = vx[0];
        int32_t y = vy[0];
        int w = (int)(vx[1] - vx[0]);
        int h = (int)(vy[2] - vy[0]);
        ws_expand_fullscreen_rect(&x, y, &w, h);
        x += draw_offset_x;
        y += draw_offset_y;
        gr_set_semi_transparency(semi_trans, (int)semi_transparency);
        gr_draw_flat_rect(x, y, w, h, color);
        return;
    }
    ws_nw_hud_shift_vertices(vx, 4);
    for (int i = 0; i < 4; i++) {
        vx[i] += draw_offset_x;
        vy[i] += draw_offset_y;
    }
    if (draw_area_out_bbox(vx, vy, 4)) return;
    gr_set_semi_transparency(semi_trans, (int)semi_transparency);
    /* Semi axis-aligned mono quads (UI boxes/borders): one rect, not two tris.
     * Thin semi borders (e.g. CTR name-entry OT-1144 teal 3×H) otherwise double-
     * blend their shared diagonal — nearly the whole strip — and overpaint 3D. */
    static const int mono_idx[4] = { 1, 2, 3, 4 };
    if (semi_trans && ws_axis_aligned_quad(vx, vy) && !precise_rect_quad(mono_idx)) {
        int32_t min_x = vx[0], max_x = vx[0], min_y = vy[0], max_y = vy[0];
        for (int i = 1; i < 4; i++) {
            if (vx[i] < min_x) min_x = vx[i];
            if (vx[i] > max_x) max_x = vx[i];
            if (vy[i] < min_y) min_y = vy[i];
            if (vy[i] > max_y) max_y = vy[i];
        }
        int w = (int)(max_x - min_x);
        int h = (int)(max_y - min_y);
        if (w > 0 && h > 0) {
            tri_record_rect_quad(mono_idx, vx, vy);
            gr_draw_flat_rect(min_x, min_y, w, h, color);
            return;
        }
    }
    if (!rej_a) {
        int32_t tx[3] = { vx[0], vx[1], vx[2] };
        int32_t ty[3] = { vy[0], vy[1], vy[2] };
        prepare_precise_triangle(1, 2, 3, tx, ty);
        gr_draw_flat_triangle(vx[0], vy[0], vx[1], vy[1], vx[2], vy[2], color);
    }
    if (!rej_b) {
        int32_t tx[3] = { vx[2], vx[1], vx[3] };
        int32_t ty[3] = { vy[2], vy[1], vy[3] };
        prepare_precise_triangle(3, 2, 4, tx, ty);
        gr_draw_flat_triangle(vx[2], vy[2], vx[1], vy[1], vx[3], vy[3], color);
    }
}

/* Execute shaded triangle (GP0 0x30-0x33) — Gouraud shaded */
static void gp0_exec_shaded_tri(void) {
    int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
    int32_t vx[3], vy[3];
    uint16_t c[3];
    /* Layout: C0, V0, C1, V1, C2, V2 */
    for (int i = 0; i < 3; i++) {
        c[i] = rgb888_to_rgb555(gp0_cmd_buf[i * 2] & 0xFFFFFFu);
        parse_vertex(gp0_cmd_buf[1 + i * 2], &vx[i], &vy[i]);
    }
    if (psx_gpu_triangle_oversize(vx, vy, 0, 1, 2)) return;
    ws_nw_hud_shift_vertices(vx, 3);
    for (int i = 0; i < 3; i++) {
        vx[i] += draw_offset_x;
        vy[i] += draw_offset_y;
    }
    if (draw_area_out_bbox(vx, vy, 3)) return;
    gr_set_semi_transparency(semi_trans, (int)semi_transparency);
    prepare_precise_triangle(1, 3, 5,
                             vx, vy);
    gr_draw_gouraud_triangle(vx[0], vy[0], c[0],
                             vx[1], vy[1], c[1],
                             vx[2], vy[2], c[2]);
}

void gpu_arm_shaded_quad_capture(void) { sq_cap_armed = 1; sq_cap_count = 0; }
int  gpu_get_shaded_quad_capture(const GpuSqCapEntry** out) {
    sq_cap_armed = 0; /* disarm on read */
    *out = sq_cap_buf;
    return sq_cap_count;
}

/* Execute shaded quad (GP0 0x38-0x3B) */
static void gp0_exec_shaded_quad(void) {
    int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
    int32_t vx[4], vy[4];
    uint16_t c[4];
    /* Layout: C0, V0, C1, V1, C2, V2, C3, V3 */
    for (int i = 0; i < 4; i++) {
        c[i] = rgb888_to_rgb555(gp0_cmd_buf[i * 2] & 0xFFFFFFu);
        parse_vertex(gp0_cmd_buf[1 + i * 2], &vx[i], &vy[i]);
    }
    int rej_a = psx_gpu_triangle_oversize(vx, vy, 0, 1, 2);
    int rej_b = psx_gpu_triangle_oversize(vx, vy, 2, 1, 3);
    if (rej_a && rej_b) return;
    ws_nw_hud_shift_vertices(vx, 4);
    for (int i = 0; i < 4; i++) {
        vx[i] += draw_offset_x;
        vy[i] += draw_offset_y;
    }
    /* The selector retains its red roster gradient below the upper-panel
     * clip (y<=305 unlocked). Its native-wide copy must be reconstructed even
     * when canonical VRAM keeps the old pixels, like the roster SPRTs. The
     * backend still clips the canonical draw to the guest area. */
    if (draw_area_out_bbox(vx, vy, 4) && !t3_selector_sidecar_unclipped) return;
    /* Capture vertex data when armed. */
    if (sq_cap_armed && sq_cap_count < SQ_CAP_MAX) {
        GpuSqCapEntry* e = &sq_cap_buf[sq_cap_count++];
        for (int i = 0; i < 4; i++) {
            e->vx[i] = vx[i]; e->vy[i] = vy[i];
            e->color[i] = gp0_cmd_buf[i * 2] & 0xFFFFFFu;
        }
    }
    gr_set_semi_transparency(semi_trans, (int)semi_transparency);
    if (!rej_a) {
        int32_t tx[3] = { vx[0], vx[1], vx[2] };
        int32_t ty[3] = { vy[0], vy[1], vy[2] };
        prepare_precise_triangle(1, 3, 5, tx, ty);
        gr_draw_gouraud_triangle(vx[0], vy[0], c[0],
                                 vx[1], vy[1], c[1],
                                 vx[2], vy[2], c[2]);
    }
    if (!rej_b) {
        int32_t tx[3] = { vx[2], vx[1], vx[3] };
        int32_t ty[3] = { vy[2], vy[1], vy[3] };
        prepare_precise_triangle(5, 3, 7, tx, ty);
        gr_draw_gouraud_triangle(vx[2], vy[2], c[2],
                                 vx[1], vy[1], c[1],
                                 vx[3], vy[3], c[3]);
    }
}

/* Helper: build texpage word from GPU state for SW renderer.
 * Format: bits 0-3 = X base, bit 4 = Y base, bits 5-6 = semi-trans, bits 7-8 = color depth */
static uint16_t current_texpage(void) {
    return (uint16_t)(texpage_x | (texpage_y << 4) |
                      (semi_transparency << 5) | (texpage_colors << 7));
}

/* Hardware: the texpage attribute word carried inside every textured polygon
 * (GP0 0x24-0x3F with the texture bit) is copied into the GPU draw-mode state
 * (GPUSTAT bits 0-8) exactly like GP0(E1) bits 0-8 — the poly's own word, not
 * the last E1, decides its semi-transparency mode, and later rectangle/sprite
 * prims (which carry no texpage word) consume the state the poly left behind.
 * Beetle: SetTPage(CB[4 + ((cc>>4)&1)] >> 16) on every textured poly.
 * Bits 9-10 (dither / draw-to-display) exist only in E1; bit 11 (texture
 * disable) only latches when GP1(09h) allowed it, which polys can't grant. */
static void set_tpage_from_poly(uint16_t tpage_word) {
    texpage_x         = tpage_word & 0xF;
    texpage_y         = (tpage_word >> 4) & 1;
    semi_transparency = (tpage_word >> 5) & 3;
    texpage_colors    = (tpage_word >> 7) & 3;
}

/* Helper: set up SW renderer state before a textured draw.
 * semi_trans: whether the primitive has semi-transparency enabled (from opcode bit)
 * raw_texture: 1 if this is a raw-texture opcode (bit 0 of GP0 opcode set) */
static void setup_textured_draw(uint32_t color24, int semi_trans, int raw_texture) {
    uint32_t r = (color24 >> 0) & 0xFF;
    uint32_t g = (color24 >> 8) & 0xFF;
    uint32_t b = (color24 >> 16) & 0xFF;
    gr_set_color_modulation((int)r, (int)g, (int)b, raw_texture);
    gr_set_semi_transparency(semi_trans, (int)semi_transparency);
}

/* Palettes whose textured polygons are drawn semi-transparent whatever their
 * command: a game mod sets them for a model the game itself only draws opaque
 * (Tekken 3 Expanded: strands of a Dark Resurrection character, .semi file).
 * Only texels with the STP bit blend, in the mode of the polygon's texpage.
 * Empty by default: nothing changes for anything else. */
enum { FORCED_SEMI_SLOTS = 8 };
static uint16_t forced_semi_clut[FORCED_SEMI_SLOTS];
void gpu_force_semi_clut(unsigned slot, uint16_t clut) {
    if (slot < FORCED_SEMI_SLOTS) forced_semi_clut[slot] = clut;
}
static int gpu_clut_forced_semi(uint16_t clut) {
    for (unsigned i = 0; i < FORCED_SEMI_SLOTS; i++)
        if (forced_semi_clut[i] && forced_semi_clut[i] == clut) return 1;
    return 0;
}

/* Execute textured triangle (GP0 0x24-0x27) */
static void gp0_exec_textured_tri(void) {
    uint32_t color24 = gp0_cmd_buf[0] & 0xFFFFFFu;
    int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
    int raw_texture = (gp0_cmd_buf[0] >> 24) & 1;
    int32_t vx[3], vy[3];
    int u[3], v[3];
    /* Layout: color+v0, texcoord0+clut, v1, texcoord1+tpage, v2, texcoord2 */
    parse_vertex(gp0_cmd_buf[1], &vx[0], &vy[0]);
    parse_vertex(gp0_cmd_buf[3], &vx[1], &vy[1]);
    parse_vertex(gp0_cmd_buf[5], &vx[2], &vy[2]);
    u[0] = gp0_cmd_buf[2] & 0xFF;        v[0] = (gp0_cmd_buf[2] >> 8) & 0xFF;
    u[1] = gp0_cmd_buf[4] & 0xFF;        v[1] = (gp0_cmd_buf[4] >> 8) & 0xFF;
    u[2] = gp0_cmd_buf[6] & 0xFF;        v[2] = (gp0_cmd_buf[6] >> 8) & 0xFF;
    uint16_t clut = (uint16_t)(gp0_cmd_buf[2] >> 16);
    semi_trans |= gpu_clut_forced_semi(clut);
    uint16_t clut_x = (clut & 0x3F) * 16;
    uint16_t clut_y = (clut >> 6) & 0x1FF;
    /* Texpage from word 4 bits 16-31 */
    uint16_t tpage_word = (uint16_t)(gp0_cmd_buf[4] >> 16);
    uint16_t tpage = tpage_word & 0x1FF;
    set_tpage_from_poly(tpage_word);   /* latches even for size-rejected polys */
    if (psx_gpu_triangle_oversize(vx, vy, 0, 1, 2)) return;

    ws_nw_hud_shift_vertices(vx, 3);
    for (int i = 0; i < 3; i++) {
        vx[i] += draw_offset_x;
        vy[i] += draw_offset_y;
    }
    if (draw_area_out_bbox(vx, vy, 3)) return;

    setup_textured_draw(color24, semi_trans, raw_texture);
    prepare_precise_triangle(1, 3, 5,
                             vx, vy);
    prepare_texture_triangle(1, 3, 5);
    gr_draw_textured_triangle(vx[0], vy[0], u[0], v[0],
                              vx[1], vy[1], u[1], v[1],
                              vx[2], vy[2], u[2], v[2],
                              clut_x, clut_y, tpage);
}

/* Execute textured quad (GP0 0x2C-0x2F) */
static void gp0_exec_textured_quad(void) {
    uint32_t color24 = gp0_cmd_buf[0] & 0xFFFFFFu;
    int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
    int raw_texture = (gp0_cmd_buf[0] >> 24) & 1;
    int32_t vx[4], vy[4];
    int u[4], v[4];
    /* Layout: color+v0, tc0+clut, v1, tc1+tpage, v2, tc2, v3, tc3 */
    parse_vertex(gp0_cmd_buf[1], &vx[0], &vy[0]);
    parse_vertex(gp0_cmd_buf[3], &vx[1], &vy[1]);
    parse_vertex(gp0_cmd_buf[5], &vx[2], &vy[2]);
    parse_vertex(gp0_cmd_buf[7], &vx[3], &vy[3]);
    u[0] = gp0_cmd_buf[2] & 0xFF;  v[0] = (gp0_cmd_buf[2] >> 8) & 0xFF;
    u[1] = gp0_cmd_buf[4] & 0xFF;  v[1] = (gp0_cmd_buf[4] >> 8) & 0xFF;
    u[2] = gp0_cmd_buf[6] & 0xFF;  v[2] = (gp0_cmd_buf[6] >> 8) & 0xFF;
    u[3] = gp0_cmd_buf[8] & 0xFF;  v[3] = (gp0_cmd_buf[8] >> 8) & 0xFF;
    uint16_t clut = (uint16_t)(gp0_cmd_buf[2] >> 16);
    semi_trans |= gpu_clut_forced_semi(clut);
    uint16_t clut_x = (clut & 0x3F) * 16;
    uint16_t clut_y = (clut >> 6) & 0x1FF;
    uint16_t tpage_word = (uint16_t)(gp0_cmd_buf[4] >> 16);
    uint16_t tpage = tpage_word & 0x1FF;
    set_tpage_from_poly(tpage_word);   /* latches even for size-rejected polys */
    int rej_a = psx_gpu_triangle_oversize(vx, vy, 0, 1, 2);
    int rej_b = psx_gpu_triangle_oversize(vx, vy, 2, 1, 3);
    if (rej_a && rej_b) return;

    /* Widescreen: tagged billboard quads carry CPU-computed pixel offsets the
     * GTE squash never saw — re-squash every X around the prim's anchor. */
    {
        int32_t ws_ax;
        if (ws_tagged_anchor(&ws_ax))
            for (int i = 0; i < 4; i++) vx[i] = ws_scale_about(vx[i], ws_ax);
    }
    ws_auto_ui_transform_quad(vx, vy);
    ws_nw_hud_shift_vertices(vx, 4);

    for (int i = 0; i < 4; i++) {
        vx[i] += draw_offset_x;
        vy[i] += draw_offset_y;
    }
    if (draw_area_out_bbox(vx, vy, 4)) return;

    setup_textured_draw(color24, semi_trans, raw_texture);

    static const int tex_idx[4] = { 1, 3, 5, 7 };
    if (vy[0] == vy[1] && vy[2] == vy[3] &&
        vx[0] == vx[2] && vx[1] == vx[3] &&
        u[0] == u[2] && u[1] == u[3] &&
        v[0] == v[1] && v[2] == v[3] && !precise_rect_quad(tex_idx)) {
        int x = vx[0] < vx[1] ? vx[0] : vx[1];
        int y = vy[0] < vy[2] ? vy[0] : vy[2];
        int w = vx[0] < vx[1] ? vx[1] - vx[0] : vx[0] - vx[1];
        int h = vy[0] < vy[2] ? vy[2] - vy[0] : vy[0] - vy[2];
        int left_u  = vx[0] < vx[1] ? u[0] : u[1];
        int right_u = vx[0] < vx[1] ? u[1] : u[0];
        int top_v   = vy[0] < vy[2] ? v[0] : v[2];
        int bot_v   = vy[0] < vy[2] ? v[2] : v[0];
        if (w > 0 && h > 0) {
            tri_record_rect_quad(tex_idx, vx, vy);
            if (right_u - left_u == w && bot_v - top_v == h) {
                gr_draw_textured_rect(x, y, w, h, left_u, top_v,
                                      clut_x, clut_y, tpage);
                return;
            }
            gr_draw_textured_rect_scaled(x, y, w, h, left_u, top_v,
                                         right_u, bot_v,
                                         clut_x, clut_y, tpage);
            return;
        }
    }

    if (!rej_a) {
        int32_t tx[3] = { vx[0], vx[1], vx[2] };
        int32_t ty[3] = { vy[0], vy[1], vy[2] };
        prepare_precise_triangle(1, 3, 5, tx, ty);
        prepare_texture_triangle(1, 3, 5);
        gr_draw_textured_triangle(vx[0], vy[0], u[0], v[0],
                                  vx[1], vy[1], u[1], v[1],
                                  vx[2], vy[2], u[2], v[2],
                                  clut_x, clut_y, tpage);
    }
    if (!rej_b) {
        int32_t tx[3] = { vx[2], vx[1], vx[3] };
        int32_t ty[3] = { vy[2], vy[1], vy[3] };
        prepare_precise_triangle(5, 3, 7, tx, ty);
        prepare_texture_triangle(5, 3, 7);
        gr_draw_textured_triangle(vx[2], vy[2], u[2], v[2],
                                  vx[1], vy[1], u[1], v[1],
                                  vx[3], vy[3], u[3], v[3],
                                  clut_x, clut_y, tpage);
    }
}

/* Execute shaded textured triangle (GP0 0x34-0x37) */
static void gp0_exec_shaded_textured_tri(void) {
    int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
    int raw_texture = (gp0_cmd_buf[0] >> 24) & 1;
    int32_t vx[3], vy[3];
    int u[3], v[3];
    uint32_t c[3];
    /* Layout: C0, V0, TC0+clut, C1, V1, TC1+tpage, C2, V2, TC2 */
    c[0] = gp0_cmd_buf[0] & 0xFFFFFFu;
    c[1] = gp0_cmd_buf[3] & 0xFFFFFFu;
    c[2] = gp0_cmd_buf[6] & 0xFFFFFFu;
    parse_vertex(gp0_cmd_buf[1], &vx[0], &vy[0]);
    parse_vertex(gp0_cmd_buf[4], &vx[1], &vy[1]);
    parse_vertex(gp0_cmd_buf[7], &vx[2], &vy[2]);
    u[0] = gp0_cmd_buf[2] & 0xFF;  v[0] = (gp0_cmd_buf[2] >> 8) & 0xFF;
    u[1] = gp0_cmd_buf[5] & 0xFF;  v[1] = (gp0_cmd_buf[5] >> 8) & 0xFF;
    u[2] = gp0_cmd_buf[8] & 0xFF;  v[2] = (gp0_cmd_buf[8] >> 8) & 0xFF;
    uint16_t clut = (uint16_t)(gp0_cmd_buf[2] >> 16);
    semi_trans |= gpu_clut_forced_semi(clut);
    uint16_t clut_x = (clut & 0x3F) * 16;
    uint16_t clut_y = (clut >> 6) & 0x1FF;
    uint16_t tpage_word = (uint16_t)(gp0_cmd_buf[5] >> 16);
    uint16_t tpage = tpage_word & 0x1FF;
    set_tpage_from_poly(tpage_word);   /* latches even for size-rejected polys */
    if (psx_gpu_triangle_oversize(vx, vy, 0, 1, 2)) return;

    ws_nw_hud_shift_vertices(vx, 3);
    for (int i = 0; i < 3; i++) {
        vx[i] += draw_offset_x;
        vy[i] += draw_offset_y;
    }
    if (draw_area_out_bbox(vx, vy, 3)) return;

    gr_set_semi_transparency(semi_trans, (int)semi_transparency);
    prepare_precise_triangle(1, 4, 7,
                             vx, vy);
    prepare_texture_triangle(1, 4, 7);
    gr_draw_shaded_textured_triangle(vx[0], vy[0], u[0], v[0], c[0],
                                     vx[1], vy[1], u[1], v[1], c[1],
                                     vx[2], vy[2], u[2], v[2], c[2],
                                     clut_x, clut_y, tpage, raw_texture);
}

/* Execute shaded textured quad (GP0 0x3C-0x3F) */
static void gp0_exec_shaded_textured_quad(void) {
    int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
    int raw_texture = (gp0_cmd_buf[0] >> 24) & 1;
    int32_t vx[4], vy[4];
    int u[4], v[4];
    uint32_t c[4];
    /* Layout: C0, V0, TC0+clut, C1, V1, TC1+tpage, C2, V2, TC2, C3, V3, TC3 */
    c[0] = gp0_cmd_buf[0] & 0xFFFFFFu;
    c[1] = gp0_cmd_buf[3] & 0xFFFFFFu;
    c[2] = gp0_cmd_buf[6] & 0xFFFFFFu;
    c[3] = gp0_cmd_buf[9] & 0xFFFFFFu;
    parse_vertex(gp0_cmd_buf[1], &vx[0], &vy[0]);
    parse_vertex(gp0_cmd_buf[4], &vx[1], &vy[1]);
    parse_vertex(gp0_cmd_buf[7], &vx[2], &vy[2]);
    parse_vertex(gp0_cmd_buf[10], &vx[3], &vy[3]);
    u[0] = gp0_cmd_buf[2] & 0xFF;   v[0] = (gp0_cmd_buf[2] >> 8) & 0xFF;
    u[1] = gp0_cmd_buf[5] & 0xFF;   v[1] = (gp0_cmd_buf[5] >> 8) & 0xFF;
    u[2] = gp0_cmd_buf[8] & 0xFF;   v[2] = (gp0_cmd_buf[8] >> 8) & 0xFF;
    u[3] = gp0_cmd_buf[11] & 0xFF;  v[3] = (gp0_cmd_buf[11] >> 8) & 0xFF;
    uint16_t clut = (uint16_t)(gp0_cmd_buf[2] >> 16);
    semi_trans |= gpu_clut_forced_semi(clut);
    uint16_t clut_x = (clut & 0x3F) * 16;
    uint16_t clut_y = (clut >> 6) & 0x1FF;
    uint16_t tpage_word = (uint16_t)(gp0_cmd_buf[5] >> 16);
    uint16_t tpage = tpage_word & 0x1FF;
    set_tpage_from_poly(tpage_word);   /* latches even for size-rejected polys */
    int rej_a = psx_gpu_triangle_oversize(vx, vy, 0, 1, 2);
    int rej_b = psx_gpu_triangle_oversize(vx, vy, 2, 1, 3);
    if (rej_a && rej_b) return;

    ws_auto_ui_transform_quad(vx, vy);
    ws_nw_hud_shift_vertices(vx, 4);
    for (int i = 0; i < 4; i++) {
        vx[i] += draw_offset_x;
        vy[i] += draw_offset_y;
    }
    if (draw_area_out_bbox(vx, vy, 4)) return;

    gr_set_semi_transparency(semi_trans, (int)semi_transparency);
    if (!rej_a) {
        int32_t tx[3] = { vx[0], vx[1], vx[2] };
        int32_t ty[3] = { vy[0], vy[1], vy[2] };
        prepare_precise_triangle(1, 4, 7, tx, ty);
        prepare_texture_triangle(1, 4, 7);
        gr_draw_shaded_textured_triangle(vx[0], vy[0], u[0], v[0], c[0],
                                         vx[1], vy[1], u[1], v[1], c[1],
                                         vx[2], vy[2], u[2], v[2], c[2],
                                         clut_x, clut_y, tpage, raw_texture);
    }
    if (!rej_b) {
        int32_t tx[3] = { vx[2], vx[1], vx[3] };
        int32_t ty[3] = { vy[2], vy[1], vy[3] };
        prepare_precise_triangle(7, 4, 10, tx, ty);
        prepare_texture_triangle(7, 4, 10);
        gr_draw_shaded_textured_triangle(vx[2], vy[2], u[2], v[2], c[2],
                                         vx[1], vy[1], u[1], v[1], c[1],
                                         vx[3], vy[3], u[3], v[3], c[3],
                                         clut_x, clut_y, tpage, raw_texture);
    }
}

/* Execute mono line (GP0 0x40-0x47) — Bresenham */
static void gp0_exec_mono_line(void) {
    int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
    uint16_t color = rgb888_to_rgb555(gp0_cmd_buf[0] & 0xFFFFFFu);
    int32_t x0, y0, x1, y1;
    parse_vertex(gp0_cmd_buf[1], &x0, &y0);
    parse_vertex(gp0_cmd_buf[2], &x1, &y1);
    if (psx_gpu_line_oversize(x0, y0, x1, y1)) return;
    int32_t vx[2] = { x0, x1 };
    ws_nw_hud_shift_vertices(vx, 2);
    x0 = vx[0]; x1 = vx[1];
    x0 += draw_offset_x; y0 += draw_offset_y;
    x1 += draw_offset_x; y1 += draw_offset_y;
    {
        int32_t lx[2] = { x0, x1 }, ly[2] = { y0, y1 };
        if (draw_area_out_bbox(lx, ly, 2)) return;
    }
    gr_set_semi_transparency(semi_trans, (int)semi_transparency);
    gr_draw_line(x0, y0, x1, y1, color);
}

/* Execute shaded line (GP0 0x50-0x57) */
static void gp0_exec_shaded_line(void) {
    int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
    uint16_t c0 = rgb888_to_rgb555(gp0_cmd_buf[0] & 0xFFFFFFu);
    uint16_t c1 = rgb888_to_rgb555(gp0_cmd_buf[2] & 0xFFFFFFu);
    int32_t x0, y0, x1, y1;
    parse_vertex(gp0_cmd_buf[1], &x0, &y0);
    parse_vertex(gp0_cmd_buf[3], &x1, &y1);
    if (psx_gpu_line_oversize(x0, y0, x1, y1)) return;
    int32_t vx[2] = { x0, x1 };
    ws_nw_hud_shift_vertices(vx, 2);
    x0 = vx[0]; x1 = vx[1];
    x0 += draw_offset_x; y0 += draw_offset_y;
    x1 += draw_offset_x; y1 += draw_offset_y;
    {
        int32_t lx[2] = { x0, x1 }, ly[2] = { y0, y1 };
        if (draw_area_out_bbox(lx, ly, 2)) return;
    }
    gr_set_semi_transparency(semi_trans, (int)semi_transparency);
    gr_draw_shaded_line(x0, y0, c0, x1, y1, c1);
}

/* Execute mono rectangle (GP0 0x60-0x63) */
static void gp0_exec_mono_rect(void) {
    int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
    uint16_t color = rgb888_to_rgb555(gp0_cmd_buf[0] & 0xFFFFFFu);
    int32_t x0, y0;
    parse_vertex(gp0_cmd_buf[1], &x0, &y0);
    int w = gp0_cmd_buf[2] & 0xFFFFu;
    int h = (gp0_cmd_buf[2] >> 16) & 0xFFFFu;
    if (w > 1023) w = 1023;
    if (h > 511)  h = 511;
    /* Tekken Ball's sky is this flat rectangle from the top of its drawing
     * area (packet 800B6644 of the fight overlay, 368 wide from y = 20); its
     * clouds and the beach panorama start lower. Under letterbox fill it
     * starts at the top of the screen, so the filled band is sky. */
    if (letterbox_fill_on && x0 == 0 && y0 == (int32_t)letterbox_top && w == 368 &&
        (gp0_cmd_source_addr & 0x1fffffu) == 0xB6644u &&
        psx_read_word(0x800B5A48u) == 0x27bdff48u) {
        h += (int)letterbox_top; y0 = 0;
    }
    ws_expand_fullscreen_rect(&x0, y0, &w, h);
    x0 += ws_nw_hud_shift(x0, w);   /* native-wide HUD corner re-anchor (no-op else) */
    x0 += draw_offset_x; y0 += draw_offset_y;
    if (draw_area_out_rect(x0, y0, w, h)) return;
    gr_set_semi_transparency(semi_trans, (int)semi_transparency);
    gr_draw_flat_rect(x0, y0, w, h, color);
    /* Force's underlay at its two packet slots fills above the sprite plane.
     * A partial one that meets a screen edge (272 px from x = 0 on the last
     * stage) continues into that 16:9 margin, in the sidecar only. */
    uint32_t src = gp0_cmd_source_addr & 0x1fffffu;
    int margin = ws_nw_offset(), sx = x0 - draw_offset_x;
    if (t3_force_background_active && margin > 0 && w < 368 &&
        (src == 0xB6B18u || src == 0xB6B28u)) {
        if (sx == 0) gr_draw_flat_rect(x0 - margin, y0, margin, h, color);
        if (sx + w == 368) gr_draw_flat_rect(x0 + w, y0, margin, h, color);
    }
}

/* Additional Force cells lie wholly outside the original framebuffer. The
 * ordinary renderer clip keeps canonical VRAM exact, while the native-wide
 * mirror receives the correctly indexed map tiles at the original draw depth. */
static void t3_force_draw_reveal(uint32_t source, uint32_t color24, int semi, int raw) {
    for (size_t i = 0; i < t3_force_reveal_count; i++) {
        const Tekken3ForceReveal *r = &t3_force_reveals[i];
        if (r->edge_source != (source & 0x1fffffu)) continue;
        setup_textured_draw(color24, semi, raw);
        gr_draw_textured_rect(r->x + draw_offset_x, r->y + draw_offset_y, 64, 64,
            (r->cell.tile & 3)*64, ((r->cell.tile >> 2)&3)*64,
            (r->cell.clut & 63)*16, (r->cell.clut >> 6)&511,
            (current_texpage() & ~31u) | ((r->cell.tile >> 8)&31));
        if (r->filler && psx_read_word(0x800B6BB0u) == 3) {
            gr_set_semi_transparency(0, (int)semi_transparency);
            gr_draw_flat_rect(r->x + draw_offset_x, r->y + 64 + draw_offset_y, 64, 32,
                rgb888_to_rgb555(psx_read_word(0x800B6B38u) & 0xFFFFFFu));
        }
    }
}

/* SLUS-00402 Tekken Ball overlay: 800B5A48 draws the beach panorama as rows
 * of fifteen 32px sprites from x = -(scroll mod 32), so nothing reaches the
 * left 16:9 margin. Its two 120-slot sprite buffers are full. When a row's
 * first sprite executes, find the row in the original tile/palette maps and
 * draw the missing cells in the sidecar only, without guest writes. */
static void t3_ball_draw_reveal(uint32_t source, uint32_t color24, int semi, int raw) {
    int margin = ws_nw_offset();
    if (margin <= 0 || !ws_engaged() || ws_mode != 2 || !ws_nw_full_mirror ||
        !ws_game_mode() || ws_disp_w() != 368 || ws_disp_h() != 480 ||
        psx_read_word(0x800B5A48u) != 0x27bdff48u ||
        psx_read_word(0x800B5D50u) != 0x244212c0u ||
        psx_read_word(0x800B5E74u) != 0x30820007u ||
        psx_read_word(0x800B5F0Cu) != 0x2a82000fu) return;
    uint32_t base = psx_read_word(0x800ADD58u);
    uint32_t tiles = psx_read_word(0x800B6668u), palettes = psx_read_word(0x800B666Cu);
    int columns = (int)psx_read_word(0x800B6660u), rows = (int)psx_read_word(0x800B6664u);
    if (columns < 1 || columns > T3_BALL_MAX_COLUMNS || rows < 1 ||
        rows > T3_BALL_MAX_ROWS ||
        (base & 0xffe00003u) != 0x80000000u ||
        (tiles & 0xffe00001u) != 0x80000000u ||
        (palettes & 0xffe00001u) != 0x80000000u ||
        (base & 0x1fffffu) + 6720u > 0x200000u ||
        (tiles & 0x1fffffu) + (unsigned)(columns*rows*2) > 0x200000u ||
        (palettes & 0x1fffffu) + (unsigned)(columns*rows*2) > 0x200000u) return;
    /* Buffer b: sprites at base + 2400b, texture pages at base + 4800 + 960b.
     * The command word follows each packet's 4-byte link. */
    uint32_t start = (source & 0x1fffffu) - 4u;
    uint32_t offset = start - (base & 0x1fffffu);
    if (offset >= 4800u || offset % 20u) return;
    unsigned buffer = offset / 2400u, first = (offset % 2400u) / 20u;
    if (first % T3_BALL_ROW_CELLS) return;
    Tekken3BallCell row[T3_BALL_ROW_CELLS];
    int32_t x0 = 0, y0 = 0;
    for (int k = 0; k < T3_BALL_ROW_CELLS; k++) {
        uint32_t packet = start + (uint32_t)k*20u;
        uint32_t xy = psx_read_word(packet + 8u), uv = psx_read_word(packet + 12u);
        uint32_t page = psx_read_word((base & 0x1fffffu) + 4800u + buffer*960u +
                                      (first + (unsigned)k)*8u + 4u);
        int32_t x, y;
        parse_vertex(xy, &x, &y);
        if (!k) { x0 = x; y0 = y; }
        if ((psx_read_word(packet + 4u) >> 24) != 0x64u ||
            psx_read_word(packet + 16u) != 0x00200020u ||
            x != x0 + k*32 || y != y0 || (uv & 0x1f1fu) ||
            (page & 0xffffffe0u) != 0xe1000200u) return;
        row[k] = (Tekken3BallCell){(uint16_t)(((uv & 255u) >> 5) |
            (((uv >> 8) & 255u) >> 5) << 3 | (page & 31u) << 8), (uint16_t)(uv >> 16)};
    }
    Tekken3BallCell map[T3_BALL_MAX_COLUMNS*T3_BALL_MAX_ROWS];
    for (int i = 0; i < columns*rows; i++) {
        map[i].tile = psx_read_half(tiles + (uint32_t)i*2);
        map[i].clut = psx_read_half(palettes + (uint32_t)i*2);
    }
    Tekken3BallReveal reveals[16];
    size_t n = tekken3_ball_reveal(map, columns, rows, row, x0, y0, margin, reveals, 16);
    for (size_t i = 0; i < n; i++) {
        const Tekken3BallCell *c = &reveals[i].cell;
        setup_textured_draw(color24, semi, raw);
        gr_draw_textured_rect(reveals[i].x + draw_offset_x, reveals[i].y + draw_offset_y,
            32, 32, (c->tile & 7)*32, ((c->tile >> 3) & 7)*32,
            (c->clut & 63)*16, (c->clut >> 6) & 511,
            (current_texpage() & ~31u) | ((c->tile >> 8) & 31));
    }
}

static int sprite_hd_draw(int x, int y, int dw, int h, int w, uint32_t uv);

/* Execute textured rectangle (GP0 0x64-0x67) */
static void gp0_exec_textured_rect(void) {
    uint32_t color24 = gp0_cmd_buf[0] & 0xFFFFFFu;
    int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
    int raw_texture = (gp0_cmd_buf[0] >> 24) & 1;
    int32_t x0, y0;
    parse_vertex(gp0_cmd_buf[1], &x0, &y0);
    int u0 = gp0_cmd_buf[2] & 0xFF;
    int v0 = (gp0_cmd_buf[2] >> 8) & 0xFF;
    uint16_t clut = (uint16_t)(gp0_cmd_buf[2] >> 16);
    uint16_t clut_x = (clut & 0x3F) * 16;
    uint16_t clut_y = (clut >> 6) & 0x1FF;
    int w = gp0_cmd_buf[3] & 0x3FF;
    int h = (gp0_cmd_buf[3] >> 16) & 0x1FF;
    if (w > 1023) w = 1023;
    if (h > 511)  h = 511;
    if (t3_force_reveal_count && w == 64 && h == 64)
        t3_force_draw_reveal(gp0_cmd_source_addr, color24, semi_trans, raw_texture);
    if (w == 32 && h == 32 && gp0_cmd_source_addr != 0xFFFFFFFFu)
        t3_ball_draw_reveal(gp0_cmd_source_addr, color24, semi_trans, raw_texture);

    /* Widescreen: tagged sprite parts squash around their projected anchor;
     * untagged SPRTs are screen-space 2D (HUD/menus) and squash around the
     * display centre. Texels keep full coverage via the scaled-rect path. */
    int ws_w = 0;
    if (ws_active() && w > 0) {
        int32_t ws_ax;
        if (ws_tagged_anchor(&ws_ax)) {
            x0 = ws_scale_about(x0, ws_ax);
            ws_w = (int)ws_scale_len(w);
        } else {
            int corrected_w = w;
            if (ws_auto_ui_transform_rect(&x0, y0, &corrected_w, h))
                ws_w = corrected_w;
            else if (ws_hud_sprt) {
                x0 = ws_scale_about(x0, ws_hud_pivot(x0, w));
                ws_w = (int)ws_scale_len(w);
            }
        }
    }
    x0 += ws_nw_hud_shift(x0, w);   /* native-wide HUD corner re-anchor (no-op else) */

    x0 += draw_offset_x; y0 += draw_offset_y;
    {
        int dw = (ws_w && ws_w != w) ? ws_w : w;
        if (draw_area_out_rect(x0, y0, dw, h) &&
            !t3_selector_sidecar_unclipped)
            return;
    }
    setup_textured_draw(color24, semi_trans, raw_texture);
    if (sprite_hd_draw(x0, y0, (ws_w && ws_w != w) ? ws_w : w, h, w, gp0_cmd_buf[2]))
        return;
    if (ws_w && ws_w != w)
        gr_draw_textured_rect_scaled(x0, y0, ws_w, h, u0, v0, u0 + w, v0 + h,
                                     clut_x, clut_y, current_texpage());
    else
        gr_draw_textured_rect(x0, y0, w, h, u0, v0, clut_x, clut_y, current_texpage());
}

/* Execute 1x1 dot (GP0 0x68-0x6B) */
static void gp0_exec_mono_dot(void) {
    int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
    uint16_t color = rgb888_to_rgb555(gp0_cmd_buf[0] & 0xFFFFFFu);
    int32_t x, y;
    parse_vertex(gp0_cmd_buf[1], &x, &y);
    x += ws_nw_hud_shift(x, 1);
    x += draw_offset_x; y += draw_offset_y;
    if (draw_area_out_point(x, y)) return;
    gr_set_semi_transparency(semi_trans, (int)semi_transparency);
    gr_draw_flat_rect(x, y, 1, 1, color);
}

/* Execute 8x8 textured sprite (GP0 0x74-0x77) */
static void gp0_exec_textured_8x8(void) {
    uint32_t color24 = gp0_cmd_buf[0] & 0xFFFFFFu;
    int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
    int raw_texture = (gp0_cmd_buf[0] >> 24) & 1;
    int32_t x0, y0;
    parse_vertex(gp0_cmd_buf[1], &x0, &y0);
    int ws_w = ws_sprt_fixed_transform(&x0, y0, 8);
    x0 += ws_nw_hud_shift(x0, 8);   /* native-wide HUD corner re-anchor (no-op else) */
    x0 += draw_offset_x; y0 += draw_offset_y;
    {
        int dw = (ws_w && ws_w != 8) ? ws_w : 8;
        if (draw_area_out_rect(x0, y0, dw, 8)) return;
    }
    int u0 = gp0_cmd_buf[2] & 0xFF;
    int v0 = (gp0_cmd_buf[2] >> 8) & 0xFF;
    uint16_t clut = (uint16_t)(gp0_cmd_buf[2] >> 16);
    uint16_t clut_x = (clut & 0x3F) * 16;
    uint16_t clut_y = (clut >> 6) & 0x1FF;

    setup_textured_draw(color24, semi_trans, raw_texture);
    if (ws_w && ws_w != 8)
        gr_draw_textured_rect_scaled(x0, y0, ws_w, 8, u0, v0, u0 + 8, v0 + 8,
                                     clut_x, clut_y, current_texpage());
    else
        gr_draw_textured_rect(x0, y0, 8, 8, u0, v0, clut_x, clut_y, current_texpage());
}

/* Execute 8x8 sprite (GP0 0x70-0x73) */
static void gp0_exec_mono_8x8(void) {
    int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
    uint16_t color = rgb888_to_rgb555(gp0_cmd_buf[0] & 0xFFFFFFu);
    int32_t x0, y0;
    parse_vertex(gp0_cmd_buf[1], &x0, &y0);
    x0 += ws_nw_hud_shift(x0, 8);
    x0 += draw_offset_x; y0 += draw_offset_y;
    if (draw_area_out_rect(x0, y0, 8, 8)) return;
    gr_set_semi_transparency(semi_trans, (int)semi_transparency);
    gr_draw_flat_rect(x0, y0, 8, 8, color);
}

/* Execute 16x16 textured sprite (GP0 0x7C-0x7F) */
static void gp0_exec_textured_16x16(void) {
    uint32_t color24 = gp0_cmd_buf[0] & 0xFFFFFFu;
    int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
    int raw_texture = (gp0_cmd_buf[0] >> 24) & 1;
    int32_t x0, y0;
    parse_vertex(gp0_cmd_buf[1], &x0, &y0);
    /* Never suppress MMX6 BG packets at a guessed finite-map boundary. The
     * classifier cannot distinguish an authored layer entering the reveal from
     * a stale ring slot; suppressing here caused the stage-start black flicker. */
    int ws_w = ws_sprt_fixed_transform(&x0, y0, 16);
    x0 += ws_nw_hud_shift(x0, 16);   /* native-wide HUD corner re-anchor (no-op else) */
    x0 += draw_offset_x; y0 += draw_offset_y;
    int u0 = gp0_cmd_buf[2] & 0xFF;
    int v0 = (gp0_cmd_buf[2] >> 8) & 0xFF;
    uint16_t clut = (uint16_t)(gp0_cmd_buf[2] >> 16);
    uint16_t clut_x = (clut & 0x3F) * 16;
    uint16_t clut_y = (clut >> 6) & 0x1FF;

    {
        int dw = (ws_w && ws_w != 16) ? ws_w : 16;
        if (draw_area_out_rect(x0, y0, dw, 16)) return;
    }
    setup_textured_draw(color24, semi_trans, raw_texture);
    if (ws_w && ws_w != 16)
        gr_draw_textured_rect_scaled(x0, y0, ws_w, 16, u0, v0, u0 + 16, v0 + 16,
                                     clut_x, clut_y, current_texpage());
    else
        gr_draw_textured_rect(x0, y0, 16, 16, u0, v0, clut_x, clut_y, current_texpage());
}

/* ---- GP0 command execution ---- */

static void gp0_exec_nop(void) {
    /* 0x00 / 0x01 — nothing to do */
}

static void gp0_exec_fill_rect(void) {
    /* 0x02 — Fill Rectangle in VRAM
     * Word 0: 0x02BBGGRR (color)
     * Word 1: YstartXstart (X bits 0-9 aligned to 16, Y bits 16-24)
     * Word 2: YsizXsiz (W bits 0-9 rounded up to 16, H bits 16-24) */
    uint32_t color24 = gp0_cmd_buf[0] & 0x00FFFFFF;
    uint16_t color16 = rgb888_to_rgb555(color24);

    uint32_t dst_x = gp0_cmd_buf[1] & 0x3F0u;          /* X masked to 16-pixel alignment */
    uint32_t dst_y = (gp0_cmd_buf[1] >> 16) & 0x1FFu;
    uint32_t width = ((gp0_cmd_buf[2] & 0x3FFu) + 0xFu) & ~0xFu;  /* round up to 16 */
    uint32_t height = (gp0_cmd_buf[2] >> 16) & 0x1FFu;

    /* Fill ignores draw area, mask bits, and draw offset — writes directly to
     * VRAM. Routed through the renderer so it also fills the hi-res
     * supersampling mirror (no-op cost when supersampling is off). */
    gr_fill_rect((int)dst_x, (int)dst_y, (int)width, (int)height, color16);

    /* Native-wide: when the game clears a display buffer, clear the full width
     * of that buffer's wide surface over the same rows — refreshing the centred
     * content region and keeping the revealed margins clean. */
    if (ws_native_wide_active() && ws_is_fb_base(dst_x)) {
        gr_wide_clear((int)dst_x, (int)dst_y, (int)height, color16);
    } else t3_note_framebuffer_write(dst_x, dst_y, width, height);
}

/* Black rows [y, y + h) over columns [x, x + w): VRAM, its hi-res mirror and,
 * for a display buffer under native-wide, the full width of its wide surface.
 * Host pixels only (the letterbox's own rows): no guest write is noted. */
static void letterbox_clear_rows(uint32_t x, uint32_t w, uint32_t y, uint32_t h) {
    gr_fill_rect((int)x, (int)y, (int)w, (int)h, 0);
    if (ws_native_wide_active() && ws_is_fb_base(x)) gr_wide_clear((int)x, (int)y, (int)h, 0);
}

/* Letterbox fill stopped: the rows above and below [top, bottom] that the
 * widened drawing areas exposed go back to black (see gpu_set_letterbox_fill). */
static void letterbox_release(void) {
    const uint32_t x0 = letterbox_x0, x1 = letterbox_x1;
    letterbox_x0 = UINT32_MAX; letterbox_x1 = 0;
    letterbox_release_pending = 0;
    if (x0 > x1 || x1 >= 1024u) return;
    const uint32_t w = x1 - x0 + 1u;
    if (letterbox_top > 0u) letterbox_clear_rows(x0, w, 0u, letterbox_top);
    if (letterbox_full_bottom > letterbox_bottom)
        letterbox_clear_rows(x0, w, letterbox_bottom + 1u, letterbox_full_bottom - letterbox_bottom);
}

static void gp0_exec_draw_mode(void) {
    /* 0xE1 — Draw Mode / Texpage
     * Bits 0-3: texpage X base
     * Bit 4: texpage Y base
     * Bits 5-6: semi-transparency mode
     * Bits 7-8: texture color mode
     * Bit 9: dither
     * Bit 10: draw to display area
     * Bit 11: texture disable (when allowed by GP1) */
    uint32_t param = gp0_cmd_buf[0] & 0x00FFFFFFu;
    texpage_x         = param & 0xF;
    texpage_y         = (param >> 4) & 1;
    semi_transparency = (param >> 5) & 3;
    texpage_colors    = (param >> 7) & 3;
    dither_enabled    = (param >> 9) & 1;
    draw_to_display   = (param >> 10) & 1;
    texture_disable   = (param >> 11) & 1;
    /* Sync semi-transparency to SW renderer — actual blending is per-primitive */
}

static void gp0_exec_texture_window(void) {
    /* 0xE2 — Texture Window
     * Bits 0-4: mask X (in 8-pixel steps)
     * Bits 5-9: mask Y
     * Bits 10-14: offset X
     * Bits 15-19: offset Y */
    texture_window_value = gp0_cmd_buf[0] & 0x000FFFFFu;
    gr_set_texture_window(texture_window_value);
}

/* A drawing area was widened by the letterbox fill: its columns get their
 * band rows cleared when the fill stops. */
static void letterbox_note_columns(void) {
    if (draw_area_right < draw_area_left) return;
    if (draw_area_left < letterbox_x0) letterbox_x0 = draw_area_left;
    if (draw_area_right > letterbox_x1) letterbox_x1 = draw_area_right;
}

static void gp0_exec_draw_area_tl(void) {
    /* 0xE3 — Set Drawing Area Top-Left
     * Bits 0-9: X
     * Bits 10-19: Y */
    uint32_t param = gp0_cmd_buf[0] & 0x00FFFFFFu;
    draw_area_left = param & 0x3FF;
    draw_area_top  = (param >> 10) & 0x3FF;
    if (letterbox_fill_on && draw_area_top == letterbox_top) {
        draw_area_top = 0;
        letterbox_note_columns();
    }
    gr_set_draw_area((int)draw_area_left, (int)draw_area_top,
                     (int)draw_area_right, (int)draw_area_bottom);
    ws_nw_sync_target();  /* back buffer (draw_area_left) → wide mirror surface */
    /* E3 can switch framebuffer after linked-list begin. The per-base/frame
     * stamp makes this free when begin already selected the same target, while
     * guaranteeing the new target is clean before the first following draw. */
    if (!ws_nw_full_mirror) ws_refresh_current_reveal_margins();
}

static void gp0_exec_draw_area_br(void) {
    /* 0xE4 — Set Drawing Area Bottom-Right
     * Bits 0-9: X
     * Bits 10-19: Y */
    uint32_t param = gp0_cmd_buf[0] & 0x00FFFFFFu;
    draw_area_right  = param & 0x3FF;
    draw_area_bottom = (param >> 10) & 0x3FF;
    if (letterbox_fill_on && draw_area_bottom == letterbox_bottom) {
        draw_area_bottom = letterbox_full_bottom;
        letterbox_note_columns();
    }
    gr_set_draw_area((int)draw_area_left, (int)draw_area_top,
                     (int)draw_area_right, (int)draw_area_bottom);
    ws_nw_sync_target();  /* back buffer (draw_area_left) → wide mirror surface */
    if (!ws_nw_full_mirror) ws_refresh_current_reveal_margins();
}

static void gp0_exec_draw_offset(void) {
    /* 0xE5 — Set Drawing Offset
     * Bits 0-10: X (signed 11-bit)
     * Bits 11-21: Y (signed 11-bit) */
    uint32_t param = gp0_cmd_buf[0] & 0x00FFFFFFu;
    draw_offset_x = sign_extend(param & 0x7FFu, 11);
    draw_offset_y = sign_extend((param >> 11) & 0x7FFu, 11);
    if (draw_offset_y < g_doff_min_this) g_doff_min_this = draw_offset_y;
    if (draw_offset_y > g_doff_max_this) g_doff_max_this = draw_offset_y;
    g_doff_cnt_this++;
    /* Native-wide mirrors framebuffer draws into a separate wide surface (canonical
     * VRAM stays faithful); the renderer needs the live draw offset to translate
     * into surface-local coords, so keep gr_set_draw_offset current. */
    gr_set_draw_offset(draw_offset_x, draw_offset_y);
}

static void gp0_exec_mask_bit(void) {
    /* 0xE6 — Mask Bit Setting
     * Bit 0: set mask bit when drawing (force bit 15 of pixels)
     * Bit 1: check mask bit (don't draw to pixels with bit 15 set) */
    uint32_t param = gp0_cmd_buf[0] & 0x00FFFFFFu;
    set_mask_bit   = param & 1;
    check_mask_bit = (param >> 1) & 1;
    gr_set_mask_bits((int)set_mask_bit, (int)check_mask_bit);
}

/* A0 upload history for debug inspection */
#define A0_HISTORY_CAP 128
typedef struct {
    uint16_t x, y, w, h;
    uint32_t first_words[4];
    int word_count;
    uint32_t func_addr;
    uint32_t sp_val;       /* CPU $sp at time of A0 header */
    uint32_t ra_val;       /* CPU $ra register at time of A0 header */
    uint32_t s1_val;       /* CPU $s1 = LoadImage RECT ptr (x/y/w/h) in FUN_80069dfc */
    uint32_t s2_val;       /* CPU $s2 = TRUE source pixel ptr (`move s2,a1` at entry) */
    uint32_t a0_val;       /* CPU $a0 at capture (RECT arg; may be clobbered) */
    uint32_t a1_val;       /* CPU $a1 at capture (source arg; may be clobbered) */
    uint32_t frame_stamp;  /* s_frame_count at the upload — for load-vs-upload ordering */
    uint32_t stack[10];    /* first 10 words from sp (sp+32=saved $s1, sp+36=saved $ra) */
} A0HistEntry;
static A0HistEntry a0_history[A0_HISTORY_CAP];
static int a0_history_count = 0;
static int a0_capture_slot = -1;  /* currently capturing data words for this slot */

extern uint32_t psx_read_word(uint32_t addr);

int gpu_get_a0_history(int index, int *x, int *y, int *w, int *h,
                       uint32_t *fw0, uint32_t *fw1, int *wcount) {
    if (index < 0 || index >= a0_history_count) return 0;
    *x = a0_history[index].x; *y = a0_history[index].y;
    *w = a0_history[index].w; *h = a0_history[index].h;
    *fw0 = a0_history[index].first_words[0];
    *fw1 = a0_history[index].first_words[1];
    *wcount = a0_history[index].word_count;
    return 1;
}
int gpu_get_a0_count(void) { return a0_history_count; }
int gpu_get_a0_extra(int index, uint32_t *func, uint32_t *sp, uint32_t *ra,
                     uint32_t *s1, uint32_t *stack10) {
    if (index < 0 || index >= a0_history_count) return 0;
    *func = a0_history[index].func_addr;
    *sp = a0_history[index].sp_val;
    *ra = a0_history[index].ra_val;
    *s1 = a0_history[index].s1_val;
    memcpy(stack10, a0_history[index].stack, 10 * sizeof(uint32_t));
    return 1;
}
/* True source pointer + arg regs + frame for the LoadImage upload (s2 = source). */
int gpu_get_a0_src(int index, uint32_t *s2, uint32_t *a0, uint32_t *a1, uint32_t *frame) {
    if (index < 0 || index >= a0_history_count) return 0;
    *s2 = a0_history[index].s2_val;
    *a0 = a0_history[index].a0_val;
    *a1 = a0_history[index].a1_val;
    *frame = a0_history[index].frame_stamp;
    return 1;
}

static void gp0_exec_cpu_to_vram(void) {
    /* 0xA0 — CPU→VRAM Copy (header: 3 words)
     * Word 0: command
     * Word 1: destination coords (X bits 0-9, Y bits 16-24)
     * Word 2: dimensions (W bits 0-9, H bits 16-24)
     * Followed by pixel data words */
    vram_write_x = gp0_cmd_buf[1] & 0x3FFu;
    vram_write_y = (gp0_cmd_buf[1] >> 16) & 0x1FFu;

    uint32_t w = gp0_cmd_buf[2] & 0x3FFu;
    uint32_t h = (gp0_cmd_buf[2] >> 16) & 0x1FFu;
    /* 0 means max dimension */
    vram_write_w = (w == 0) ? 0x400 : (uint16_t)w;
    vram_write_h = (h == 0) ? 0x200 : (uint16_t)h;
    t3_note_framebuffer_write(vram_write_x, vram_write_y,
                             vram_write_w, vram_write_h);

    /* Record for debug */
    if (a0_history_count < A0_HISTORY_CAP) {
        int slot = a0_history_count++;
        a0_history[slot].x = vram_write_x;
        a0_history[slot].y = vram_write_y;
        a0_history[slot].w = vram_write_w;
        a0_history[slot].h = vram_write_h;
        a0_history[slot].word_count = 0;
        a0_history[slot].func_addr = g_debug_current_func_addr;
        memset(a0_history[slot].first_words, 0, sizeof(a0_history[slot].first_words));
        /* Capture CPU context for caller tracing.
         * func_1FC38524 (shell LoadImage) uses $s1 as source data pointer. */
        a0_history[slot].sp_val = 0;
        a0_history[slot].ra_val = 0;
        a0_history[slot].s1_val = 0;
        a0_history[slot].s2_val = 0;
        a0_history[slot].a0_val = 0;
        a0_history[slot].a1_val = 0;
        a0_history[slot].frame_stamp = (uint32_t)s_frame_count;
        memset(a0_history[slot].stack, 0, sizeof(a0_history[slot].stack));
        if (debug_cpu_ptr) {
            uint32_t sp = debug_cpu_ptr->gpr[29];
            a0_history[slot].sp_val = sp;
            a0_history[slot].ra_val = debug_cpu_ptr->gpr[31];
            a0_history[slot].s1_val = debug_cpu_ptr->gpr[17]; /* $s1 */
            a0_history[slot].s2_val = debug_cpu_ptr->gpr[18]; /* $s2 = source ptr */
            a0_history[slot].a0_val = debug_cpu_ptr->gpr[4];  /* $a0 */
            a0_history[slot].a1_val = debug_cpu_ptr->gpr[5];  /* $a1 */
            uint32_t sp_phys = sp & 0x1FFFFFu;
            for (int si = 0; si < 10 && sp_phys + (si + 1) * 4 <= 0x200000u; si++)
                a0_history[slot].stack[si] = psx_read_word(sp + si * 4);
        }
        a0_capture_slot = slot;
    }

    vram_write_col = 0;
    vram_write_row = 0;

    uint32_t num_pixels = (uint32_t)vram_write_w * (uint32_t)vram_write_h;
    vram_write_remaining = (num_pixels + 1) / 2;

    if (vram_write_remaining > 0)
        gp0_state = GP0_VRAM_WRITE;
}

/* C0 (VRAM→CPU) history — uses c0_history_fwd declared at top of file */
#define C0_HISTORY_CAP C0_HISTORY_CAP_FWD
#define c0_history c0_history_fwd
#define c0_history_count c0_history_count_fwd
#define c0_capture_slot c0_capture_slot_fwd

int gpu_get_c0_count(void) { return c0_history_count; }
int gpu_get_c0_history(int index, int *x, int *y, int *w, int *h,
                       uint32_t *func, uint32_t *sp, uint32_t *s1,
                       uint32_t *fw0, uint32_t *fw1, int *rcount) {
    if (index < 0 || index >= c0_history_count) return 0;
    *x = c0_history[index].x; *y = c0_history[index].y;
    *w = c0_history[index].w; *h = c0_history[index].h;
    *func = c0_history[index].func_addr;
    *sp = c0_history[index].sp_val;
    *s1 = c0_history[index].s1_val;
    *fw0 = c0_history[index].first_words[0];
    *fw1 = c0_history[index].first_words[1];
    *rcount = c0_history[index].read_count;
    return 1;
}

static void gp0_exec_vram_to_cpu(void) {
    /* 0xC0 — VRAM→CPU Copy (3 words)
     * Word 1: source coords
     * Word 2: dimensions
     * After this, data is read via GPUREAD */
    vram_read_x = gp0_cmd_buf[1] & 0x3FFu;
    vram_read_y = (gp0_cmd_buf[1] >> 16) & 0x1FFu;

    uint32_t w = gp0_cmd_buf[2] & 0x3FFu;
    uint32_t h = (gp0_cmd_buf[2] >> 16) & 0x1FFu;
    vram_read_w = (w == 0) ? 0x400 : (uint16_t)w;
    vram_read_h = (h == 0) ? 0x200 : (uint16_t)h;

    /* Record for debug */
    if (c0_history_count < C0_HISTORY_CAP) {
        int slot = c0_history_count++;
        c0_history[slot].x = vram_read_x;
        c0_history[slot].y = vram_read_y;
        c0_history[slot].w = vram_read_w;
        c0_history[slot].h = vram_read_h;
        c0_history[slot].func_addr = g_debug_current_func_addr;
        c0_history[slot].sp_val = debug_cpu_ptr ? debug_cpu_ptr->gpr[29] : 0;
        c0_history[slot].s1_val = debug_cpu_ptr ? debug_cpu_ptr->gpr[17] : 0;
        memset(c0_history[slot].first_words, 0, sizeof(c0_history[slot].first_words));
        c0_history[slot].read_count = 0;
        c0_capture_slot = slot;
    }

    vram_read_col = 0;
    vram_read_row = 0;
    vram_read_active = 1;
}

/* Determine how many words a GP0 command requires (header only, not counting
 * variable-length data for 0xA0). Returns -1 for polylines (terminated by
 * sentinel). Returns 0 for unknown commands (will be fatal). */
static int gp0_command_word_count(uint8_t opcode) {
    switch (opcode) {
        /* NOP / control */
        case 0x00: return 1;
        case 0x01: return 1;  /* clear cache */
        case 0x02: return 3;  /* fill rect */
        case 0x1F: return 1;  /* IRQ request */

        /* Drawing commands — polygons */
        case 0x20: case 0x21: case 0x22: case 0x23: return 4;  /* mono tri */
        case 0x24: case 0x25: case 0x26: case 0x27: return 7;  /* textured tri */
        case 0x28: case 0x29: case 0x2A: case 0x2B: return 5;  /* mono quad */
        case 0x2C: case 0x2D: case 0x2E: case 0x2F: return 9;  /* textured quad */
        case 0x30: case 0x31: case 0x32: case 0x33: return 6;  /* shaded tri */
        case 0x34: case 0x35: case 0x36: case 0x37: return 9;  /* shaded textured tri */
        case 0x38: case 0x39: case 0x3A: case 0x3B: return 8;  /* shaded quad */
        case 0x3C: case 0x3D: case 0x3E: case 0x3F: return 12; /* shaded textured quad */

        /* Lines */
        case 0x40: case 0x41: case 0x42: case 0x43:
        case 0x44: case 0x45: case 0x46: case 0x47: return 3;  /* mono line */
        case 0x48: case 0x49: case 0x4A: case 0x4B:
        case 0x4C: case 0x4D: case 0x4E: case 0x4F: return -1; /* mono polyline */
        case 0x50: case 0x51: case 0x52: case 0x53:
        case 0x54: case 0x55: case 0x56: case 0x57: return 4;  /* shaded line */
        case 0x58: case 0x59: case 0x5A: case 0x5B:
        case 0x5C: case 0x5D: case 0x5E: case 0x5F: return -1; /* shaded polyline */

        /* Rectangles */
        case 0x60: case 0x61: case 0x62: case 0x63: return 3;  /* variable rect */
        case 0x64: case 0x65: case 0x66: case 0x67: return 4;  /* variable textured rect */
        case 0x68: case 0x69: case 0x6A: case 0x6B: return 2;  /* 1x1 dot */
        case 0x6C: case 0x6D: case 0x6E: case 0x6F: return 3;  /* 1x1 textured */
        case 0x70: case 0x71: case 0x72: case 0x73: return 2;  /* 8x8 rect */
        case 0x74: case 0x75: case 0x76: case 0x77: return 3;  /* 8x8 textured */
        case 0x78: case 0x79: case 0x7A: case 0x7B: return 2;  /* 16x16 rect */
        case 0x7C: case 0x7D: case 0x7E: case 0x7F: return 3;  /* 16x16 textured */

        /* VRAM copy / transfer */
        case 0x80: case 0x81: case 0x82: case 0x83:
        case 0x84: case 0x85: case 0x86: case 0x87:
        case 0x88: case 0x89: case 0x8A: case 0x8B:
        case 0x8C: case 0x8D: case 0x8E: case 0x8F:
        case 0x90: case 0x91: case 0x92: case 0x93:
        case 0x94: case 0x95: case 0x96: case 0x97:
        case 0x98: case 0x99: case 0x9A: case 0x9B:
        case 0x9C: case 0x9D: case 0x9E: case 0x9F: return 4;  /* VRAM→VRAM */

        case 0xA0: case 0xA1: case 0xA2: case 0xA3:
        case 0xA4: case 0xA5: case 0xA6: case 0xA7:
        case 0xA8: case 0xA9: case 0xAA: case 0xAB:
        case 0xAC: case 0xAD: case 0xAE: case 0xAF:
        case 0xB0: case 0xB1: case 0xB2: case 0xB3:
        case 0xB4: case 0xB5: case 0xB6: case 0xB7:
        case 0xB8: case 0xB9: case 0xBA: case 0xBB:
        case 0xBC: case 0xBD: case 0xBE: case 0xBF: return 3;  /* CPU→VRAM (header) */

        case 0xC0: case 0xC1: case 0xC2: case 0xC3:
        case 0xC4: case 0xC5: case 0xC6: case 0xC7:
        case 0xC8: case 0xC9: case 0xCA: case 0xCB:
        case 0xCC: case 0xCD: case 0xCE: case 0xCF:
        case 0xD0: case 0xD1: case 0xD2: case 0xD3:
        case 0xD4: case 0xD5: case 0xD6: case 0xD7:
        case 0xD8: case 0xD9: case 0xDA: case 0xDB:
        case 0xDC: case 0xDD: case 0xDE: case 0xDF: return 3;  /* VRAM→CPU (header) */

        /* Environment */
        case 0xE0: return 1;  /* NOP */
        case 0xE1: return 1;  /* draw mode */
        case 0xE2: return 1;  /* texture window */
        case 0xE3: return 1;  /* draw area TL */
        case 0xE4: return 1;  /* draw area BR */
        case 0xE5: return 1;  /* draw offset */
        case 0xE6: return 1;  /* mask bits */

        default:
            /* 0x03-0x1E, 0xE7-0xEF, 0xFF: NOP (1 word) per DuckStation */
            if ((opcode >= 0x03 && opcode <= 0x1E) ||
                (opcode >= 0xE7 && opcode <= 0xEF) ||
                opcode == 0xFF) {
                return 1;
            }
            return 0;  /* unknown */
    }
}

static int ws_prepass_packet_bounds(const uint32_t *words,
                                    Tekken3SelectorPacket *out) {
    uint32_t op = words[0] >> 24;
    int32_t min_x, max_x, min_y, max_y;

    if (op >= 0x20u && op <= 0x3Fu && (op & 0x08u)) {
        int indices[4];
        if (op & 0x10u) {
            if (op & 0x04u) {
                indices[0] = 1; indices[1] = 4;
                indices[2] = 7; indices[3] = 10;
            } else {
                indices[0] = 1; indices[1] = 3;
                indices[2] = 5; indices[3] = 7;
            }
        } else if (op & 0x04u) {
            indices[0] = 1; indices[1] = 3;
            indices[2] = 5; indices[3] = 7;
        } else {
            indices[0] = 1; indices[1] = 2;
            indices[2] = 3; indices[3] = 4;
        }
        int32_t vx[4], vy[4];
        for (int i = 0; i < 4; i++)
            parse_vertex(words[indices[i]], &vx[i], &vy[i]);
        min_x = max_x = vx[0]; min_y = max_y = vy[0];
        for (int i = 1; i < 4; i++) {
            if (vx[i] < min_x) min_x = vx[i];
            if (vx[i] > max_x) max_x = vx[i];
            if (vy[i] < min_y) min_y = vy[i];
            if (vy[i] > max_y) max_y = vy[i];
        }
    } else if (op == 0x40u || op == 0x42u) {
        /* Team roster bevels are independent inclusive flat lines. Include
         * one-pixel horizontal/vertical lines in the authored UI prepass. */
        int32_t x0, y0, x1, y1;
        parse_vertex(words[1], &x0, &y0);
        parse_vertex(words[2], &x1, &y1);
        min_x = x0 < x1 ? x0 : x1;
        min_y = y0 < y1 ? y0 : y1;
        max_x = (x0 > x1 ? x0 : x1) + 1;
        max_y = (y0 > y1 ? y0 : y1) + 1;
    } else if ((op >= 0x60u && op <= 0x67u)) {
        parse_vertex(words[1], &min_x, &min_y);
        int32_t width = (int32_t)(words[op >= 0x64u ? 3 : 2] & 0xFFFFu);
        int32_t height = (int32_t)((words[op >= 0x64u ? 3 : 2] >> 16) & 0xFFFFu);
        if (width <= 0 || height <= 0) return 0;
        max_x = min_x + width;
        max_y = min_y + height;
    } else {
        return 0;
    }
    if (max_x <= min_x || max_y <= min_y) return 0;
    out->opcode = (uint8_t)op;
    out->x = min_x;
    out->y = min_y;
    out->width = max_x - min_x;
    out->height = max_y - min_y;
    return 1;
}

static void t3_selector_prepass_add(const uint32_t *words,
                                    uint32_t source_addr) {
    if (t3_selector_prepass_count >= T3_SELECTOR_PREPASS_MAX) return;
    Tekken3SelectorPacket packet;
    if (!ws_prepass_packet_bounds(words, &packet)) return;
    packet.source_addr = source_addr & 0x1FFFFCu;
    t3_selector_prepass[t3_selector_prepass_count++].packet = packet;
}

static void ws_ui_prepass_add(const uint32_t *words, uint32_t source_addr,
                              uint16_t rank) {
    if (ws_ui_prepass_count >= WS_UI_PREPASS_MAX || rank == 0xFFFFu)
        return;
    uint32_t op = words[0] >> 24;
    int32_t min_x, max_x, min_y, max_y;

    if (op >= 0x20u && op <= 0x3Fu && (op & 0x04u) &&
        (op & 0x08u)) {
        int indices[4];
        if (op & 0x10u) {
            indices[0] = 1; indices[1] = 4;
            indices[2] = 7; indices[3] = 10;
        } else {
            indices[0] = 1; indices[1] = 3;
            indices[2] = 5; indices[3] = 7;
        }
        int32_t vx[4], vy[4];
        for (int i = 0; i < 4; i++)
            parse_vertex(words[indices[i]], &vx[i], &vy[i]);
        if (!ws_axis_aligned_quad(vx, vy)) return;
        min_x = max_x = vx[0]; min_y = max_y = vy[0];
        for (int i = 1; i < 4; i++) {
            if (vx[i] < min_x) min_x = vx[i];
            if (vx[i] > max_x) max_x = vx[i];
            if (vy[i] < min_y) min_y = vy[i];
            if (vy[i] > max_y) max_y = vy[i];
        }
    } else if ((op >= 0x64u && op <= 0x67u) ||
               (op >= 0x74u && op <= 0x77u) ||
               (op >= 0x7Cu && op <= 0x7Fu)) {
        parse_vertex(words[1], &min_x, &min_y);
        int32_t width, height;
        if (op >= 0x64u && op <= 0x67u) {
            width = (int32_t)(words[3] & 0x3FFu);
            height = (int32_t)((words[3] >> 16) & 0x1FFu);
        } else {
            width = height = op >= 0x7Cu ? 16 : 8;
        }
        if (width <= 0 || height <= 0) return;
        max_x = min_x + width;
        max_y = min_y + height;
    } else {
        return;
    }

    int32_t width = max_x - min_x, height = max_y - min_y;
    int32_t W = ws_disp_w(), H = ws_disp_h();
    if ((min_x <= 0 && max_x >= W && min_y <= 0 && max_y >= H) ||
        (width > W / 2 && height > H / 4))
        return;

    WsUiPrepassItem *item = &ws_ui_prepass[ws_ui_prepass_count++];
    item->group.key =
        ws_auto_ui_group_key_words(words, op, min_y, height);
    item->group.x = min_x;
    item->group.width = width;
    item->group.anchor = 0;
    item->src_addr = source_addr & 0x1FFFFCu;
    item->ot_rank = rank;
}

/* SLUS-00402 Force overlay: 800B4914 draws seven 64px columns per row.
 * Its 42-slot A/B sprite buffers cannot be enlarged safely. Read the verified
 * tile/palette maps and emit only missing sidecar cells, without guest writes. */
static void t3_force_prepare_reveal(void) {
    t3_force_reveal_count = 0;
    t3_force_background_active = 0;
    if (!t3_selector_prepass_count || !ws_engaged() || ws_mode != 2 ||
        !ws_nw_full_mirror || !ws_game_mode() ||
        ws_disp_w() != 368 || ws_disp_h() != 480 ||
        psx_read_word(0x800B4914u) != 0x27bdff50u ||
        psx_read_word(0x800B4CB0u) != 0xa622000eu ||
        psx_read_word(0x800B4E98u) != 0x2ae20007u) return;
    t3_force_background_active = 1;
    unsigned angle = psx_read_word(0x800B6BACu) & 0xfffu;
    int cosine = (int16_t)psx_read_half(0x8001F0C4u+angle*2u);
    int sine = (int16_t)psx_read_half(0x8001E8C4u+angle*2u);
    if (!cosine) return;
    int64_t slope = (int64_t)(0xc0000/cosine)*sine;
    /* The last stage's bridge tilts 66 px per three columns. */
    if (slope < -128*4096 || slope > 128*4096) return;
    int columns = (int)psx_read_word(0x800B6B94u);
    int rows = (int)psx_read_word(0x800B6B98u);
    int divisor = (int)psx_read_word(0x800B6BA4u);
    uint32_t tiles = psx_read_word(0x800B6B9Cu), palettes = psx_read_word(0x800B6BA0u);
    uint32_t base = psx_read_word(0x800ADD58u);
    if (columns < 1 || columns > T3_FORCE_MAX_COLUMNS || rows < 1 ||
        rows > T3_FORCE_MAX_ROWS || divisor <= 0 ||
        (tiles & 0xffe00001u) != 0x80000000u ||
        (palettes & 0xffe00001u) != 0x80000000u ||
        (base & 0xffe00003u) != 0x80000000u ||
        (tiles & 0x1fffffu) + (unsigned)(columns*rows*2) > 0x200000u ||
        (palettes & 0x1fffffu) + (unsigned)(columns*rows*2) > 0x200000u ||
        (base & 0x1fffffu) + 2352u > 0x200000u) return;
    Tekken3ForceCell map[T3_FORCE_MAX_COLUMNS*T3_FORCE_MAX_ROWS];
    for (int i = 0; i < columns*rows; i++) {
        map[i].tile = psx_read_half(tiles + (uint32_t)i*2);
        map[i].clut = psx_read_half(palettes + (uint32_t)i*2);
    }
    for (unsigned buffer = 0; buffer < 2; buffer++) {
        Tekken3ForceSprite sprites[42];
        size_t count = 0;
        uint32_t first = (base & 0x1fffffu) + buffer*840u + 4u;
        for (size_t i = 0; i < t3_selector_prepass_count && count < 42; i++) {
            const Tekken3SelectorPacket *p = &t3_selector_prepass[i].packet;
            uint32_t src = p->source_addr & 0x1fffffu;
            if (p->opcode != 0x64 || p->width != 64 || p->height != 64 ||
                src < first || src >= first+840u || (src-first)%20u) continue;
            unsigned index = (src-first)/20u;
            uint32_t uv = psx_read_word(src+8u);
            uint32_t page = psx_read_word(base+1680u+buffer*336u+index*8u+4u);
            if ((uv & 0x3f3fu) || (page & 0xffffffe0u) != 0xe1000200u) continue;
            sprites[count++] = (Tekken3ForceSprite){src, p->x, p->y,
                {(uint16_t)(((uv & 255u)/64u) | (((uv >> 8)&255u)/64u)<<2 |
                    ((page & 31u)<<8)), (uint16_t)(uv >> 16)}};
        }
        int scroll = (int32_t)psx_read_word(0x800B6C0Cu) / divisor;
        t3_force_reveal_count += tekken3_force_reveal(map, columns, rows, scroll, (int)slope,
            ws_nw_offset(), sprites, count, t3_force_reveals+t3_force_reveal_count,
            36-t3_force_reveal_count);
    }
    memcpy(t3_force_shown, t3_force_reveals, t3_force_reveal_count*sizeof(*t3_force_reveals));
    t3_force_shown_count = t3_force_reveal_count;
}

void gpu_ws_prepass_linked_list(uint32_t start_addr) {
    int t3_selector_started = 0;
    int t3_loading_started = 0;
    t3_force_reveal_count = 0;
    t3_force_background_active = 0;
    int t3_loading_foreign_draw = 0;
    int has_draw = 0;
    int polys_clipped = 0;
    uint32_t pa_left = draw_area_left, pa_top = draw_area_top;
    uint32_t pa_right = draw_area_right, pa_bottom = draw_area_bottom;
    ws_ui_prepass_count = 0;
    ws_ui_prepass_rank = 0xFFFFu;
    ws_auto_ui_dense = 0;
    t3_selector_prepass_count = 0;
    memset(&t3_selector_frame, 0, sizeof(t3_selector_frame));
    if (!ws_engaged() && !tekken3_outfits_available()) {
        t3_selector_forget_frame();
        memset(&t3_loading_frame, 0, sizeof(t3_loading_frame));
        t3_force_reveal_count = 0;
        t3_force_background_active = 0;
        return;
    }

    uint32_t addr = psx_mod_gpu_dma_resolve_address(start_addr);
    uint32_t safety = 0;
    uint16_t rank = 0xFFFFu;
    const uint32_t max_nodes = 0x40000u;

    for (;;) {
        if (safety++ > max_nodes) {
            ws_ui_prepass_count = 0;
            return;
        }
        uint32_t header = psx_read_word(addr);
        uint32_t num_words = (header >> 24) & 0xFFu;
        if (num_words == 0) {
            rank = rank == 0xFFFFu ? 0u : (uint16_t)(rank + 1u);
        } else if (rank != 0xFFFFu) {
            uint32_t word_addr =
                psx_mod_gpu_dma_resolve_address(addr + 4u);
            uint32_t offset = 0;
            while (offset < num_words) {
                uint32_t first = psx_read_word(
                    psx_mod_gpu_dma_resolve_address(
                        word_addr + offset * 4u));
                uint8_t op = (uint8_t)(first >> 24);
                if (op >= 0x20u && op < 0x80u) has_draw = 1;
                if (op == 0xE3u) {
                    pa_left = first & 0x3FFu; pa_top = (first >> 10) & 0x3FFu;
                } else if (op == 0xE4u) {
                    pa_right = first & 0x3FFu; pa_bottom = (first >> 10) & 0x3FFu;
                } else if (op >= 0x20u && op < 0x60u &&
                           (pa_right < pa_left || pa_bottom < pa_top)) {
                    polys_clipped = 1;
                }
                int count = gp0_command_word_count(op);
                if (count <= 0 || offset + (uint32_t)count > num_words)
                    break;
                /* CPU->VRAM data follows its 3-word header and is not a command
                 * stream. Such transfers are not UI draws; stop this node. */
                if (op >= 0xA0u && op <= 0xBFu) break;
                uint32_t words[12] = {0};
                for (int i = 0; i < count && i < 12; i++) {
                    words[i] = psx_read_word(
                        psx_mod_gpu_dma_resolve_address(
                            word_addr + (offset + (uint32_t)i) * 4u));
                }
                uint32_t command_source = psx_mod_gpu_dma_resolve_address(
                    word_addr + offset * 4u);
                if (t3_loading_frame.active && op >= 0x20u && op < 0x80u &&
                    ((command_source & 0x1FFFFFu) < t3_loading_frame.arena_lo ||
                     (command_source & 0x1FFFFFu) >= t3_loading_frame.arena_hi))
                    t3_loading_foreign_draw = 1;
                t3_selector_prepass_add(words, command_source);
                if (ws_auto_ui_squash && ws_active())
                    ws_ui_prepass_add(words, command_source, rank);
                offset += (uint32_t)count;
            }
        }

        uint32_t next = header & 0xFFFFFFu;
        if (next == 0xFFFFFFu) break;
        addr = psx_mod_gpu_dma_resolve_address(next);
    }
    ws_prepass_retains = polys_clipped;
    ws_prepass_frame = (uint32_t)s_frame_count;
    {
        /* State flags change before the CD wait ends. A no-draw list still
         * displays the completed stage, regardless of time or game_mode.
         * Any newly drawn non-game scene releases it before execution. */
        t3_retained_gameplay = tekken3_gameplay_retain(t3_retained_gameplay,
            ws_mode == 2 && ws_nw_full_mirror && ws_clear_reveal,
            has_draw, ws_game_mode() && !ws_2d_only_scene(), 0,
            (int32_t)ws_disp_w(), (int32_t)ws_disp_h(),
            display_depth || mdec_recently_active(WS_FMV_HYSTERESIS));
        Tekken3SelectorPacket packets[T3_SELECTOR_PREPASS_MAX];
        for (uint32_t i = 0; i < t3_selector_prepass_count; i++) {
            packets[i] = t3_selector_prepass[i].packet;
        }
        t3_force_prepare_reveal();
        Tekken3LoadingFrame loading;
        if (tekken3_loading_analyze_frame(packets, t3_selector_prepass_count,
                ws_disp_w(), ws_disp_h(), &loading)) {
            t3_loading_started = !t3_loading_frame.active ||
                t3_loading_frame.layout_kind != loading.layout_kind;
            t3_loading_frame = loading;
            t3_selector_forget_frame();
        } else if (t3_loading_foreign_draw || ws_disp_w() != 368) {
            /* CD/texture uploads can last hundreds of frames without a draw.
             * Keep the completed versus image until another scene draws. */
            memset(&t3_loading_frame, 0, sizeof(t3_loading_frame));
        }
        (void)tekken3_selector_analyze_frame(
            packets, t3_selector_prepass_count,
            ws_disp_w(), ws_disp_h(), &t3_selector_frame);
        if (t3_selector_frame.active) {
            /* The lower cabinet and roster are intentionally retained in the
             * framebuffer.  A selector frame can clamp its draw area to y=339
             * after the initial full-height pass, so later frames redraw the
             * upper composition and cursor without resubmitting those static
             * lower sprites.  Remember whether this is the first complete
             * selector frame before updating the retained composition. */
            t3_selector_started = !t3_selector_session_frame.active ||
                t3_selector_session_frame.layout_kind != t3_selector_frame.layout_kind;
            t3_selector_session_frame = t3_selector_frame;
            memset(&t3_loading_frame, 0, sizeof(t3_loading_frame));
        } else if (tekken3_selector_can_retain_frame(&t3_selector_session_frame,
                       packets, t3_selector_prepass_count,
                       ws_disp_w(), ws_disp_h())) {
            /* Confirming a character leaves the completed menu on screen
             * during a no-draw/CD wait. Time passing cannot revoke ownership:
             * it would expose the original 4:3 framebuffer for those frames.
             * Same-arena cursor updates retain it too; new scene draws end it. */
            t3_selector_frame = t3_selector_session_frame;
        } else {
            t3_selector_forget_frame();
        }
    }
    /* The exact selector fingerprint proves this 2D frame is completely
     * represented in the sidecar. Disable GL's centre-only batch elision now,
     * before any packets from the list are submitted. */
    if (ws_engaged()) {
        int selector_complete =
            t3_loading_frame.active || t3_selector_session_frame.active ||
            t3_retained_gameplay_active();
        /* The list began on the generic 4:3 menu path.  Once its complete
         * selector fingerprint is known, arm the wide target before the first
         * packet is executed rather than waiting one frame. */
        if (selector_complete) ws_nw_sync_target();
        /* Allocating a new target resets backend authority. Set the contract
         * after sync, including lists that only update a retained UI frame. */
        gr_wide_set_sidecar_complete(selector_complete);
        gr_wide_set_mirror_authoritative(selector_complete);
        /* Selector presentation is complete-sidecar and must never inherit a
         * strip of the gameplay backdrop that occupied this back buffer on the
         * preceding scene. Clear once on selector entry. Do not clear every
         * selector frame: the guest retains its static lower cabinet/portrait
         * pixels while later y<=339 passes redraw only the upper composition. */
        if (selector_complete && (t3_selector_started || t3_loading_started))
            gr_wide_clear((int)draw_area_left, 0, 512, 0);
    }
    if (!ws_engaged() || ws_ui_prepass_count == 0) {
        ws_ui_prepass_count = 0;
        return;
    }

    /* Empty ordering-table buckets can trail the actual frontmost layer.
     * Selecting the last empty bucket made the memory-card glyph layer (rank
     * 4095 followed by an empty rank 4096) disappear from the correction
     * pass. Pick the highest rank that contains an eligible UI primitive. */
    uint16_t max_rank = ws_ui_prepass[0].ot_rank;
    for (uint32_t i = 1; i < ws_ui_prepass_count; i++) {
        if (ws_ui_prepass[i].ot_rank > max_rank)
            max_rank = ws_ui_prepass[i].ot_rank;
    }
    ws_ui_prepass_rank = max_rank;

    uint32_t out = 0;
    for (uint32_t i = 0; i < ws_ui_prepass_count; i++) {
        if (ws_ui_prepass[i].ot_rank == max_rank)
            ws_ui_prepass[out++] = ws_ui_prepass[i];
    }
    ws_ui_prepass_count = out;
    ws_auto_ui_dense = ws_ui_prepass_count >= 32u;
    if (ws_ui_prepass_count == 0) return;

    WsUiGroupItem groups[WS_UI_PREPASS_MAX];
    for (uint32_t i = 0; i < ws_ui_prepass_count; i++)
        groups[i] = ws_ui_prepass[i].group;
    ws_ui_group_assign(groups, ws_ui_prepass_count, ws_disp_w(),
                       ws_auto_ui_dense);
    for (uint32_t i = 0; i < ws_ui_prepass_count; i++)
        ws_ui_prepass[i].group.anchor = groups[i].anchor;
}

/* Per-opcode execution counters (exposed via gpu_get_opcode_stats) */
static uint32_t gp0_opcode_count[256];

uint32_t gpu_get_opcode_count(uint8_t op) { return gp0_opcode_count[op]; }

/* ---- Per-frame GP0 command ring (always-on, queried via debug server) ---- */
/* We record every GP0 command (header + up to 6 payload words) with the
 * frame number it was issued in. Per CLAUDE.md ring-buffer rule: capture
 * is continuous and observers query a window of interest later, not arm-
 * then-record. ~34 MB at 1M entries. Polyline / long commands get the
 * first 6 payload words; that's enough for the header + first vertex pair
 * + first uv/color word for diagnosing per-primitive state. */

extern uint64_t s_frame_count;  /* defined in debug_server.c */
extern uint32_t g_debug_last_store_pc;  /* defined in debug_server.c */
extern uint32_t g_debug_current_func_addr;  /* defined in debug_server.c */
uint32_t debug_guest_ra(void);  /* accessor in debug_server.c (guest $ra) */
uint32_t debug_guest_sp(void);  /* accessor in debug_server.c (guest $sp) */
extern uint8_t *memory_get_ram_ptr(void); /* raw 2MB main-RAM base (no lockstep) */

/* Bounded guest-stack unwind for VRAM-copy builder attribution. Scans the live
 * stack for words that are valid return addresses (main-RAM code range, and the
 * instruction at ret-8 is a jal/jalr), innermost first. A consumer skips the
 * libgpu funnel band to name the game-level routine that issued the copy. Pure
 * reads against the raw RAM array — no lockstep/observer pollution. */
uint32_t g_gp0_last_copy_sp = 0;   /* diag: raw guest $sp at last op-0x80 copy */
static void gp0_capture_builder_chain(uint32_t out[6]) {
    for (int i = 0; i < 6; i++) out[i] = 0;
    uint8_t *ram = memory_get_ram_ptr();
    if (!ram) return;
    const uint32_t RMASK = 0x001FFFFFu;             /* 2 MB, mirror-folded */
    uint32_t rawsp = debug_guest_sp();
    g_gp0_last_copy_sp = rawsp;
    if ((rawsp & 0x1FFFFFFFu) >= 0x00800000u) return; /* not in RAM/mirror */
    uint32_t sp = rawsp & RMASK & ~3u;              /* fold to 2MB, word-align */
    /* Two-pass: prefer words that are genuine return addresses (call at ret-8),
     * but if guest code validation yields none, fall back to any code-range
     * stack word so the chain is never silently empty. */
    int found = 0;
    for (int pass = 0; pass < 2 && found == 0; pass++) {
        for (uint32_t off = 0; off + 4 <= 0x400u && found < 6; off += 4) {
            uint32_t w; memcpy(&w, ram + ((sp + off) & RMASK), 4);
            if ((w & 3u) || w < 0x80010000u || w >= 0x80120000u) continue;
            if (pass == 0) {
                uint32_t ins; memcpy(&ins, ram + ((w - 8u) & RMASK), 4);
                uint32_t op = ins >> 26;
                int is_call = (op == 3u) || (op == 0u && (ins & 0x3Fu) == 9u);
                if (!is_call) continue;
            }
            out[found++] = w;
        }
    }
}

#define GP0_RING_CAP        (1u << 20)  /* 1 048 576 entries */
/* GpuGp0RingEntry + GPU_GP0_RING_MAX_WORDS are public types in gpu.h. */

static GpuGp0RingEntry *gp0_ring = NULL;  /* lazy-alloc on first record */
static uint64_t gp0_ring_seq    = 0;      /* total commands recorded */
static uint32_t gp0_ring_head   = 0;      /* next write slot */

static void gp0_ring_record(const uint32_t *words, int n) {
    if (!gp0_ring) {
        gp0_ring = (GpuGp0RingEntry *)calloc(GP0_RING_CAP, sizeof(*gp0_ring));
        if (!gp0_ring) return;  /* OOM — capture disabled, no other effect */
    }
    GpuGp0RingEntry *e = &gp0_ring[gp0_ring_head];
    e->frame   = (uint32_t)s_frame_count;
    e->seq     = (uint32_t)gp0_ring_seq;
    e->src_addr = gp0_cmd_source_addr;
    e->pc      = g_debug_last_store_pc;
    e->func    = g_debug_current_func_addr;
    e->ra      = debug_guest_ra();
    e->opcode  = (uint8_t)((words[0] >> 24) & 0xFF);
    e->n_words = (uint8_t)(n > 255 ? 255 : (n < 0 ? 1 : n));
    e->ot_rank = gp0_ot_rank;
    int copy_n = e->n_words > GPU_GP0_RING_MAX_WORDS ? GPU_GP0_RING_MAX_WORDS : e->n_words;
    for (int i = 0; i < copy_n; i++) e->cmd[i] = words[i];
    for (int i = copy_n; i < GPU_GP0_RING_MAX_WORDS; i++) e->cmd[i] = 0;
    if (e->opcode == 0x80) { gp0_capture_builder_chain(e->bld); e->csp = g_gp0_last_copy_sp; }
    else { for (int i = 0; i < 6; i++) e->bld[i] = 0; e->csp = 0; }
    gp0_ring_head = (gp0_ring_head + 1) % GP0_RING_CAP;
    gp0_ring_seq++;
}

/* Public accessors for debug_server.c */
uint64_t gpu_gp0_ring_total(void)    { return gp0_ring_seq; }
uint32_t gpu_gp0_ring_capacity(void) { return GP0_RING_CAP; }
uint32_t gpu_gp0_ring_max_words(void){ return GPU_GP0_RING_MAX_WORDS; }

void gpu_set_gp0_source(uint32_t addr) {
    gp0_next_source_addr = addr;
}

/* Fill `out[0..max_out-1]` with entries from the requested frame; returns
 * count. Walks from oldest in-buffer to newest so iteration order matches
 * draw order within a frame. */
int gpu_gp0_ring_dump_frame(uint32_t frame, GpuGp0RingEntry *out, int max_out) {
    if (!gp0_ring || max_out <= 0) return 0;
    uint32_t avail = (gp0_ring_seq < GP0_RING_CAP)
                   ? (uint32_t)gp0_ring_seq : GP0_RING_CAP;
    uint32_t start = (gp0_ring_seq < GP0_RING_CAP) ? 0 : gp0_ring_head;
    int n_out = 0;
    for (uint32_t i = 0; i < avail && n_out < max_out; i++) {
        uint32_t idx = (start + i) % GP0_RING_CAP;
        if (gp0_ring[idx].frame == frame) {
            out[n_out++] = gp0_ring[idx];
        }
    }
    return n_out;
}

/* Report the frame range currently held in the ring (oldest..newest). */
void gpu_gp0_ring_frame_span(uint32_t *out_oldest, uint32_t *out_newest) {
    if (out_oldest) *out_oldest = 0;
    if (out_newest) *out_newest = 0;
    if (!gp0_ring || gp0_ring_seq == 0) return;
    uint32_t avail = (gp0_ring_seq < GP0_RING_CAP)
                   ? (uint32_t)gp0_ring_seq : GP0_RING_CAP;
    uint32_t start = (gp0_ring_seq < GP0_RING_CAP) ? 0 : gp0_ring_head;
    uint32_t newest_idx = (start + avail - 1) % GP0_RING_CAP;
    if (out_oldest) *out_oldest = gp0_ring[start].frame;
    if (out_newest) *out_newest = gp0_ring[newest_idx].frame;
}

/* ---- Draw census ring (ALWAYS-ON) -----------------------------------------
 * Every drawn primitive (GP0 opcode 0x20-0x7F) records: frame, the prim's DMA
 * source address, the live camera (scratchpad camX/camY), and the prim's first
 * vertex in DRAWING space (pre draw_offset). Purpose: see object spawn/despawn
 * and edge-cull in DATA, not screenshots. When a background object despawns,
 * its prim simply stops appearing in the census at a specific camX while its
 * last recorded screen-x shows how far on-screen it still was — i.e. the
 * effective (4:3-sized) despawn margin, which the 16:9 view exceeds. A prim
 * present in the census but absent on screen would instead indict the renderer
 * gate. Query via TCP `ws_census` → CSV file (large dumps mustn't ride TCP). */
#define WS_CENSUS_CAP (1u << 21)            /* 2,097,152 entries * 24B = 48 MiB */
typedef struct {
    uint32_t frame;
    uint32_t src_addr;
    int16_t  cam_x, cam_y;
    int16_t  x, y;        /* first vertex (screen / pre-draw_offset) */
    int16_t  xmin, xmax;  /* screen-X extent across the prim's position verts */
    int16_t  base_x;      /* back-buffer origin (draw_area_left) at draw time */
    uint8_t  opcode;
    uint8_t  tagged;      /* psx_ws_prim_is_tagged() at draw time */
} WsCensusEntry;
static WsCensusEntry *ws_census = NULL;
static uint64_t       ws_census_seq = 0;
static int            ws_census_on  = 1;     /* always-on; toggle via ws_census */
extern uint16_t       psx_read_half(uint32_t addr);

/* Screen-X extent (raw vertex coords = SX, pre-draw_offset) across a prim's
 * position vertices. Polygons (0x20-0x3F) decoded exactly via the packet stride
 * (pos word = 1 + i*(1 + gouraud + textured)); rects/sprites/lines fall back to
 * the first vertex. Lets the census show how far right each path reaches and
 * whether anything is drawn past the 4:3 edge (native-wide margin diagnosis). */
static void prim_sx_extent(uint8_t op, int32_t *xmin, int32_t *xmax) {
    int32_t lo = 0x7FFF, hi = -0x8000;
    if (op >= 0x20 && op <= 0x3F) {
        int nv     = (op & 0x08) ? 4 : 3;
        int stride = 1 + ((op & 0x10) ? 1 : 0) + ((op & 0x04) ? 1 : 0);
        for (int i = 0; i < nv; i++) {
            int32_t vx, vy;
            parse_vertex(gp0_cmd_buf[1 + i * stride], &vx, &vy);
            if (vx < lo) lo = vx;
            if (vx > hi) hi = vx;
        }
    } else {
        int32_t vx, vy;
        parse_vertex(gp0_cmd_buf[1], &vx, &vy);
        lo = hi = vx;
    }
    *xmin = lo; *xmax = hi;
}

/* Natural-overhang noter (see the ws_ovh_* block up top for the rationale).
 * Called for every draw prim; counts POLYGONS whose raw SX extent crosses
 * outside [0, disp_w] by more than the jitter margin, and stamps the frame
 * (with the 2-consecutive-frames sustained rule) when enough do. */
static void ws_note_overhang(uint8_t op) {
    if (op < 0x20 || op > 0x3F) return;      /* polygons only — the world's prims */
    /* Sprite-funnel (tagged) prims slide in from off-screen routinely —
     * title-card letter tiles are tagged poly quads entering from the edges
     * and stamped a sustained overhang inside the hut (observed at frame
     * 20245). The WORLD funnel (Cluster-A RTPT terrain) never tags, so
     * untagged overhang is the uncorrupted "revealable content" signal.
     * Untagged-only also leaves non-tag titles unchanged (is_tagged == 0). */
    if (psx_ws_prim_is_tagged()) return;
    int32_t xmn, xmx;
    prim_sx_extent(op, &xmn, &xmx);
    int32_t W = ws_disp_w();
    if (xmn >= -WS_OVERHANG_DEEP_PX && xmx <= W + WS_OVERHANG_DEEP_PX) return;
    uint32_t f = (uint32_t)s_frame_count;
    if (f != ws_ovh_frame) {
        ws_ovh_prev  = (f == ws_ovh_frame + 1u) ? ws_ovh_count : 0;
        ws_ovh_frame = f; ws_ovh_count = 0;
    }
    ws_ovh_count++;
    if (ws_ovh_count >= WS_OVERHANG_MIN_PRIMS && ws_last_ovh_stamp != f) {
        if (f == ws_last_ovh_stamp + 1u) ws_sust_ovh_stamp = f;
        ws_last_ovh_stamp = f;
    }
}

static void ws_census_record(uint8_t opcode, int32_t x, int32_t y) {
    if (!ws_census_on) return;
    if (!ws_census) {
        ws_census = (WsCensusEntry *)calloc(WS_CENSUS_CAP, sizeof(WsCensusEntry));
        if (!ws_census) { ws_census_on = 0; return; }
    }
    int32_t xmn, xmx;
    prim_sx_extent(opcode, &xmn, &xmx);
    WsCensusEntry *e = &ws_census[ws_census_seq & (WS_CENSUS_CAP - 1)];
    e->frame    = (uint32_t)s_frame_count;
    e->src_addr = gp0_cmd_source_addr;
    e->cam_x    = (int16_t)psx_read_half(0x1F800176);
    e->cam_y    = (int16_t)psx_read_half(0x1F800186);
    e->x        = (int16_t)x;
    e->y        = (int16_t)y;
    e->xmin     = (int16_t)xmn;
    e->xmax     = (int16_t)xmx;
    e->base_x   = (int16_t)draw_area_left;
    e->opcode   = opcode;
    e->tagged   = (uint8_t)psx_ws_prim_is_tagged();
    ws_census_seq++;
}

/* Dump census rows for frames [f0,f1] to a CSV file. Returns row count. */
int gpu_ws_census_dump(uint32_t f0, uint32_t f1, const char *path) {
    if (!ws_census) return 0;
    FILE *fp = fopen(path, "w");
    if (!fp) return -1;
    fprintf(fp, "frame,src_addr,cam_x,cam_y,x,y,xmin,xmax,base_x,opcode,tagged\n");
    uint64_t total = ws_census_seq;
    uint64_t avail = total < WS_CENSUS_CAP ? total : WS_CENSUS_CAP;
    uint64_t start = total - avail;
    int n = 0;
    for (uint64_t s = start; s < total; s++) {
        WsCensusEntry *e = &ws_census[s & (WS_CENSUS_CAP - 1)];
        if (e->frame < f0 || e->frame > f1) continue;
        fprintf(fp, "%u,0x%08X,%d,%d,%d,%d,%d,%d,%d,0x%02X,%u\n",
                e->frame, e->src_addr, e->cam_x, e->cam_y, e->x, e->y,
                e->xmin, e->xmax, e->base_x, e->opcode, e->tagged);
        n++;
    }
    fclose(fp);
    return n;
}

void gpu_ws_census_set(int on) { ws_census_on = on ? 1 : 0; }
uint64_t gpu_ws_census_seq(void) { return ws_census_seq; }

/* Texture alias (psx_mod_gpu_texture_alias): see mod_plugins.h. */
static struct {
    int on;
    unsigned page, u0, v0, u1, v1, cx0, cy0, cx1, cy1, dst_page;
    int dv;
} tex_alias;

void psx_mod_gpu_texture_alias(int on, unsigned page, unsigned u0, unsigned v0,
                               unsigned u1, unsigned v1, unsigned clut_x0,
                               unsigned clut_y0, unsigned clut_x1,
                               unsigned clut_y1, unsigned dst_page, int dv) {
    tex_alias.on = on;
    tex_alias.page = page & 0x1Fu; tex_alias.dst_page = dst_page & 0x1Fu;
    tex_alias.u0 = u0; tex_alias.v0 = v0; tex_alias.u1 = u1; tex_alias.v1 = v1;
    tex_alias.cx0 = clut_x0; tex_alias.cy0 = clut_y0;
    tex_alias.cx1 = clut_x1; tex_alias.cy1 = clut_y1;
    tex_alias.dv = dv;
}

static int tex_alias_clut(uint32_t word) {
    unsigned clut = word >> 16, x = (clut & 63u) * 16u, y = (clut >> 6) & 511u;
    return x >= tex_alias.cx0 && x <= tex_alias.cx1 &&
           y >= tex_alias.cy0 && y <= tex_alias.cy1;
}

static int tex_alias_uv(unsigned u, unsigned v) {
    return u >= tex_alias.u0 && u <= tex_alias.u1 &&
           v >= tex_alias.v0 && v <= tex_alias.v1;
}

static void gp0_execute_command_now(void);

/* ---- Opt-in upper VRAM half --------------------------------------------
 * Namco System 12's GPU has 1024 x 1024 VRAM; the PS1's has 512 lines and
 * wraps y at 512. A mod can add the upper half, y 512..1023 (see
 * mod_plugins.h): nothing is allocated and nothing changes until
 * psx_mod_gpu_high_vram_enable(). Then only the primitives of the guest
 * packet memory named by psx_mod_gpu_high_vram_source() may read it, with
 * the System 12 bits: texpage bit 11 = texture page y + 512 (polygons, and
 * sprites after such an E1 or polygon), CLUT bit 15 = CLUT y + 512. Every
 * other primitive, the game's included, keeps the PS1's 512-line VRAM.
 * Primitives never draw into the upper half. */
#define HIVRAM_SOURCES 8
static uint16_t *s_hivram;
static struct { uint32_t lo, hi; } s_hivram_src[HIVRAM_SOURCES];
static int s_hivram_nsrc;
static unsigned s_hivram_sprite_page;   /* texpage bit 11 last set by a trusted packet */
static uint64_t s_hivram_prims;

int psx_mod_gpu_high_vram_enable(void) {
    if (!s_hivram) s_hivram = (uint16_t *)calloc(1024u * 512u, sizeof *s_hivram);
    return s_hivram != NULL;
}

int psx_mod_gpu_high_vram_ready(void) {
    if (!s_hivram) return 0;
    int ok = gr_set_high_vram(s_hivram, 1, 1);
    gr_set_high_vram(s_hivram, 0, 0);
    return ok;
}

const uint16_t *gpu_high_vram_pixels(void) { return s_hivram; }
uint64_t gpu_high_vram_primitives(void) { return s_hivram_prims; }

int psx_mod_gpu_high_vram_upload(int x, int y, int w, int h, const uint16_t *pixels) {
    if (!s_hivram || !pixels || w <= 0 || h <= 0 || x < 0 || y < 512 ||
        x + w > 1024 || y + h > 1024)
        return 0;
    for (int row = 0; row < h; row++)
        memcpy(s_hivram + (size_t)(y - 512 + row) * 1024u + (unsigned)x,
               pixels + (size_t)row * (unsigned)w, (size_t)w * sizeof *pixels);
    gr_high_vram_written(x, y - 512, w, h);
    return 1;
}

/* Savestates: the whole half, while it exists. */
int gpu_high_vram_restore(const uint16_t *pixels) {
    if (!s_hivram) return 0;
    memcpy(s_hivram, pixels, 1024u * 512u * sizeof *s_hivram);
    gr_high_vram_written(0, 0, 1024, 512);
    return 1;
}

int psx_mod_gpu_high_vram_source(uint32_t address, uint32_t size) {
    uint32_t lo = address & 0x00FFFFFFu;
    if (!s_hivram || !size || s_hivram_nsrc >= HIVRAM_SOURCES ||
        lo < PSX_MOD_GPU_DMA_APERTURE_BASE ||
        size > PSX_MOD_GPU_DMA_APERTURE_BASE + PSX_MOD_GPU_DMA_APERTURE_SIZE - lo)
        return 0;
    s_hivram_src[s_hivram_nsrc].lo = lo;
    s_hivram_src[s_hivram_nsrc].hi = lo + size;
    s_hivram_nsrc++;
    return 1;
}

/* A mod's save states (psx_mod_state_register): the sources as lo, hi pairs,
 * read and given back. Block addresses follow the state, so do the sources. */
int psx_mod_gpu_high_vram_sources(uint32_t *pairs, int room) {
    int n = s_hivram_nsrc < room ? s_hivram_nsrc : room;
    for (int i = 0; i < n; i++) { pairs[2 * i] = s_hivram_src[i].lo; pairs[2 * i + 1] = s_hivram_src[i].hi; }
    return n;
}
void psx_mod_gpu_high_vram_set_sources(const uint32_t *pairs, int count) {
    if (count < 0) count = 0;
    if (count > HIVRAM_SOURCES) count = HIVRAM_SOURCES;
    for (int i = 0; i < count; i++) { s_hivram_src[i].lo = pairs[2 * i]; s_hivram_src[i].hi = pairs[2 * i + 1]; }
    s_hivram_nsrc = count;
}

static int hivram_trusted(void) {
    uint32_t a = gp0_cmd_source_addr & 0x00FFFFFFu;
    for (int i = 0; i < s_hivram_nsrc; i++)
        if (a >= s_hivram_src[i].lo && a < s_hivram_src[i].hi) return 1;
    return 0;
}

static void hivram_execute_command(uint8_t opcode) {
    unsigned tex = 0, clut = 0;
    if (opcode == 0xE1u) {
        s_hivram_sprite_page = (gp0_cmd_buf[0] >> 11) & 1u;
        gp0_cmd_buf[0] &= ~(1u << 11);      /* not the PS1's texture-disable bit */
        gp0_execute_command_now();
        return;
    }
    if (opcode >= 0x20u && opcode < 0x40u && (opcode & 4u)) {
        unsigned step = (opcode & 0x10u) ? 3u : 2u;
        clut = (gp0_cmd_buf[2] >> 31) & 1u;
        tex = s_hivram_sprite_page = (gp0_cmd_buf[2u + step] >> 27) & 1u;
    } else if (opcode >= 0x60u && opcode < 0x80u && (opcode & 4u)) {
        clut = (gp0_cmd_buf[2] >> 31) & 1u;
        tex = s_hivram_sprite_page;
    }
    if (!tex && !clut) {
        gp0_execute_command_now();
        return;
    }
    /* A backend that cannot sample the half skips the primitive. */
    if (gr_set_high_vram(s_hivram, (int)tex, (int)clut)) {
        s_hivram_prims++;
        gp0_execute_command_now();
    }
    gr_set_high_vram(s_hivram, 0, 0);
}

/* Sprite HD substitutes (mod_plugins.h, psx_mod_gpu_sprite_hd_set): the
 * game's sprite keeps its packet, place and blending; above native
 * resolution its texels come from a finer copy in the upper half. */
#define SPRITE_HD_SLOTS 512
typedef struct {
    uint32_t uv;
    uint16_t page, w, h, hx, hy, hw, hh;
    uint8_t on, indexed;        /* indexed: 4- or 8-bit copy (the page's depth), drawn with the sprite's own CLUT */
} SpriteHd;
static SpriteHd s_sprite_hd[SPRITE_HD_SLOTS];
static unsigned s_sprite_hd_on;
/* Debug command sprite_hd: 0 draws every sprite and polygon as the game has it
 * (the sprite and texture substitutes off), to compare. */
int g_gpu_sprite_hd_off;

int psx_mod_gpu_sprite_hd_set(unsigned slot, unsigned page, uint32_t uv,
                              unsigned w, unsigned h, unsigned hx, unsigned hy,
                              unsigned hw, unsigned hh) {
    /* The copy lies inside one 15-bit texture page of the upper half (256 x
     * 256 texels from a 64-halfword column). */
    if (!s_hivram || slot >= SPRITE_HD_SLOTS || !h || !hw || !hh ||
        hy < 512 || hx % 64u + hw > 256u || (hy - 512u) % 256u + hh > 256u ||
        hx + hw > 1024u || hy + hh > 1024u)
        return 0;
    if (!s_sprite_hd[slot].on) s_sprite_hd_on++;
    s_sprite_hd[slot].uv = uv;
    s_sprite_hd[slot].page = (uint16_t)(page & 0x19Fu);
    s_sprite_hd[slot].w = (uint16_t)w;  s_sprite_hd[slot].h = (uint16_t)h;
    s_sprite_hd[slot].hx = (uint16_t)hx; s_sprite_hd[slot].hy = (uint16_t)hy;
    s_sprite_hd[slot].hw = (uint16_t)hw; s_sprite_hd[slot].hh = (uint16_t)hh;
    s_sprite_hd[slot].on = 1;
    s_sprite_hd[slot].indexed = 0;
    return 1;
}

int psx_mod_gpu_sprite_hd_set_indexed(unsigned slot, unsigned page, uint32_t uv,
                                      unsigned w, unsigned h, unsigned hx, unsigned hy,
                                      unsigned hw, unsigned hh) {
    /* hw 4- or 8-bit texels (the depth of `page`) from halfword column hx,
     * inside one texture page of the upper half (256 texels x 256 lines). */
    unsigned per_hw = (page >> 7 & 3) == 1 ? 2u : 4u;
    if (!s_hivram || slot >= SPRITE_HD_SLOTS || !h || !hw || !hh || (page >> 7 & 3) > 1 ||
        hy < 512 || (hx % 64u) * per_hw + hw > 256u || (hy - 512u) % 256u + hh > 256u ||
        hy + hh > 1024u || hx >= 1024u)
        return 0;
    if (!psx_mod_gpu_sprite_hd_set(slot, page, uv & 0xFFFFu, w, h, hx, hy, hw, hh))
        return 0;
    s_sprite_hd[slot].indexed = 1;
    return 1;
}

void psx_mod_gpu_sprite_hd_clear(unsigned slot) {
    if (slot >= SPRITE_HD_SLOTS || !s_sprite_hd[slot].on) return;
    s_sprite_hd[slot].on = 0;
    s_sprite_hd_on--;
}

/* Sprite region substitutes (mod_plugins.h, psx_mod_gpu_sprite_hd_region_set):
 * a sprite or textured polygon of the page whose texels all lie inside a
 * registered w x h region is drawn from the matching part of the region's
 * finer copy, scaled; for sprites that show windows of an image (a scrolling
 * background's tiles) and for polygons that scale a font's glyph. */
#define SPRITE_REGION_SLOTS 256
typedef struct {
    uint16_t page, u0, v0, w, h, hx, hy, hw, hh;
    uint8_t on, indexed;
} SpriteRegion;
static SpriteRegion s_sprite_region[SPRITE_REGION_SLOTS];
static unsigned s_sprite_region_on;
static uint32_t s_sprite_region_pages;   /* bit (page & 31): some region on that page */

static void sprite_region_pages_update(void) {
    s_sprite_region_pages = 0;
    for (unsigned i = 0; i < SPRITE_REGION_SLOTS; i++)
        if (s_sprite_region[i].on) s_sprite_region_pages |= 1u << (s_sprite_region[i].page & 31u);
}

int psx_mod_gpu_sprite_hd_region_set(unsigned slot, unsigned page, unsigned u0, unsigned v0,
                                     unsigned w, unsigned h, unsigned hx, unsigned hy,
                                     unsigned hw, unsigned hh, int indexed) {
    unsigned depth = page >> 7 & 3u, per_hw = indexed ? (depth == 1 ? 2u : 4u) : 1u;
    if (!s_hivram || slot >= SPRITE_REGION_SLOTS || !w || !h || !hw || !hh ||
        u0 + w > 256u || v0 + h > 256u || (indexed && depth > 1) ||
        hy < 512 || (hx % 64u) * per_hw + hw > 256u || (hy - 512u) % 256u + hh > 256u ||
        hy + hh > 1024u || hx >= 1024u || (!indexed && hx + hw > 1024u))
        return 0;
    SpriteRegion *r = &s_sprite_region[slot];
    if (!r->on) s_sprite_region_on++;
    *r = (SpriteRegion){ (uint16_t)(page & 0x19Fu), (uint16_t)u0, (uint16_t)v0, (uint16_t)w, (uint16_t)h,
                         (uint16_t)hx, (uint16_t)hy, (uint16_t)hw, (uint16_t)hh, 1, (uint8_t)(indexed != 0) };
    s_sprite_region_pages |= 1u << (page & 31u);
    return 1;
}

void psx_mod_gpu_sprite_hd_region_clear(unsigned slot) {
    if (slot >= SPRITE_REGION_SLOTS || !s_sprite_region[slot].on) return;
    s_sprite_region[slot].on = 0;
    s_sprite_region_on--;
    sprite_region_pages_update();
}

/* The region holding the sprite (page, texels u, v, w x h), drawn dw x h at
 * x, y from its copy: 1, or 0 (none). */
static int sprite_region_draw(unsigned page, int x, int y, int dw, int h, int w, uint32_t uv) {
    unsigned u = uv & 255u, v = (uv >> 8) & 255u;
    if (!(s_sprite_region_pages >> (page & 31u) & 1u)) return 0;
    for (unsigned i = 0; i < SPRITE_REGION_SLOTS; i++) {
        const SpriteRegion *r = &s_sprite_region[i];
        if (!r->on || r->page != page || u < r->u0 || v < r->v0 ||
            u + (unsigned)w > r->u0 + r->w || v + (unsigned)h > r->v0 + r->h)
            continue;
        /* the window, in the copy's texels (rounded to the nearest) */
        int a0 = (int)(((u - r->u0) * r->hw * 2u + r->w) / (2u * r->w));
        int a1 = (int)(((u + (unsigned)w - r->u0) * r->hw * 2u + r->w) / (2u * r->w));
        int b0 = (int)(((v - r->v0) * r->hh * 2u + r->h) / (2u * r->h));
        int b1 = (int)(((v + (unsigned)h - r->v0) * r->hh * 2u + r->h) / (2u * r->h));
        unsigned row = r->hy - 512u;
        int ok = gr_set_high_vram(s_hivram, 1, 0);
        if (ok) {
            if (r->indexed) {
                /* texels from the half, colours from the game's CLUT in the lower half */
                unsigned depth = r->page >> 7 & 3;
                uint16_t tp = (uint16_t)(r->hx / 64u | (row >= 256u) << 4 | semi_transparency << 5 | depth << 7);
                int bu = (int)(r->hx % 64u) * (depth ? 2 : 4), bv = (int)(row % 256u);
                uint16_t clut = (uint16_t)(uv >> 16);
                gr_draw_textured_rect_scaled(x, y, dw, h, bu + a0, bv + b0, bu + a1, bv + b1,
                                             (clut & 0x3F) * 16, (clut >> 6) & 0x1FF, tp);
            } else {
                uint16_t tp = (uint16_t)(r->hx / 64u | (row >= 256u) << 4 | semi_transparency << 5 | 2u << 7);
                int bu = (int)(r->hx % 64u), bv = (int)(row % 256u);
                gr_draw_textured_rect_scaled(x, y, dw, h, bu + a0, bv + b0, bu + a1, bv + b1, 0, 0, tp);
            }
            s_hivram_prims++;
        }
        gr_set_high_vram(s_hivram, 0, 0);
        return ok;
    }
    return 0;
}

/* Draws the sprite (dw x h at x, y; w texels wide, word 2 = uv) from its
 * substitute and returns 1, or returns 0 to draw it as it is. */
static int sprite_hd_draw(int x, int y, int dw, int h, int w, uint32_t uv) {
    if ((!s_sprite_hd_on && !s_sprite_region_on) || !s_hivram || gr_scale() <= 1 || g_gpu_sprite_hd_off) return 0;
    unsigned page = texpage_x | texpage_y << 4 | texpage_colors << 7;
    for (unsigned i = 0; i < SPRITE_HD_SLOTS; i++) {
        const SpriteHd *s = &s_sprite_hd[i];
        if (!s->on || s->uv != (s->indexed ? uv & 0xFFFFu : uv) || s->page != page ||
            (s->w && s->w != (unsigned)w) || s->h != (unsigned)h)
            continue;
        unsigned row = s->hy - 512u;
        if (s->indexed) {
            /* texels from the half, colours from the game's CLUT in the lower half */
            unsigned depth = s->page >> 7 & 3;
            uint16_t tp4 = (uint16_t)(s->hx / 64u | (row >= 256u) << 4 | semi_transparency << 5 | depth << 7);
            int u4 = (int)(s->hx % 64u) * (depth ? 2 : 4), v4 = (int)(row % 256u);
            uint16_t clut = (uint16_t)(uv >> 16);
            int ok = gr_set_high_vram(s_hivram, 1, 0);
            if (ok) {
                gr_draw_textured_rect_scaled(x, y, dw, h, u4, v4, u4 + s->hw, v4 + s->hh,
                                             (clut & 0x3F) * 16, (clut >> 6) & 0x1FF, tp4);
                s_hivram_prims++;
            }
            gr_set_high_vram(s_hivram, 0, 0);
            return ok;
        }
        uint16_t tpage = (uint16_t)(s->hx / 64u | (row >= 256u) << 4 |
                                    semi_transparency << 5 | 2u << 7);
        int u0 = s->hx % 64u, v0 = (int)(row % 256u);
        if (gr_set_high_vram(s_hivram, 1, 0)) {
            gr_draw_textured_rect_scaled(x, y, dw, h, u0, v0, u0 + s->hw, v0 + s->hh, 0, 0, tpage);
            s_hivram_prims++;
            gr_set_high_vram(s_hivram, 0, 0);
            return 1;
        }
        gr_set_high_vram(s_hivram, 0, 0);
        return 0;
    }
    return s_sprite_region_on ? sprite_region_draw(page, x, y, dw, h, w, uv) : 0;
}

/* Texture HD substitutes (mod_plugins.h, psx_mod_gpu_texture_hd_set): a
 * textured polygon reading a registered region (page, CLUT row and columns,
 * every UV inside it) is drawn from the region's finer 15-bit copy in the
 * upper half, its UVs scaled; colours, shading and blending stay the
 * game's. Above native resolution only, as the sprite substitutes. */
#define TEXTURE_HD_SLOTS 8
typedef struct {
    uint16_t page, clut_y, clut_x0, clut_x1, u0, v0, w, h, hx, hy, hw, hh;
    uint8_t on;
} TextureHd;
static TextureHd s_texture_hd[TEXTURE_HD_SLOTS];
static unsigned s_texture_hd_on;

int psx_mod_gpu_texture_hd_set(unsigned slot, unsigned page, unsigned clut_y,
                               unsigned clut_x0, unsigned clut_x1,
                               unsigned u0, unsigned v0, unsigned w, unsigned h,
                               unsigned hx, unsigned hy, unsigned hw, unsigned hh) {
    if (!s_hivram || slot >= TEXTURE_HD_SLOTS || !w || !h || !hw || !hh ||
        u0 + w > 256u || v0 + h > 256u || clut_x0 >= clut_x1 ||
        hy < 512 || hx % 64u + hw > 256u || (hy - 512u) % 256u + hh > 256u ||
        hx + hw > 1024u || hy + hh > 1024u)
        return 0;
    TextureHd *t = &s_texture_hd[slot];
    if (!t->on) s_texture_hd_on++;
    *t = (TextureHd){ (uint16_t)(page & 0x19Fu), (uint16_t)clut_y, (uint16_t)clut_x0, (uint16_t)clut_x1,
                      (uint16_t)u0, (uint16_t)v0, (uint16_t)w, (uint16_t)h,
                      (uint16_t)hx, (uint16_t)hy, (uint16_t)hw, (uint16_t)hh, 1 };
    return 1;
}

void psx_mod_gpu_texture_hd_clear(unsigned slot) {
    if (slot >= TEXTURE_HD_SLOTS || !s_texture_hd[slot].on) return;
    s_texture_hd[slot].on = 0;
    s_texture_hd_on--;
}

/* The textured polygon in gp0_cmd_buf, all its UVs inside a sprite region of
 * its page (a font's glyph scaled, say): drawn from the region's copy, its
 * UVs scaled to it (an indexed copy through the polygon's own CLUT); 1, or 0
 * to draw it as it is. Its colours, shading and blending stay the game's. */
static int region_poly(uint8_t opcode) {
    if (!s_hivram || gr_scale() <= 1 || g_gpu_sprite_hd_off) return 0;
    unsigned n = (opcode & 8u) ? 4u : 3u, step = (opcode & 0x10u) ? 3u : 2u;
    uint16_t tpage_word = (uint16_t)(gp0_cmd_buf[2u + step] >> 16);
    unsigned page = tpage_word & 0x19Fu;
    if (!(s_sprite_region_pages >> (page & 31u) & 1u)) return 0;
    unsigned umin = 255, umax = 0, vmin = 255, vmax = 0;
    for (unsigned k = 0; k < n; k++) {
        uint32_t uv = gp0_cmd_buf[2u + step * k];
        unsigned u = uv & 255u, v = (uv >> 8) & 255u;
        if (u < umin) umin = u;
        if (u > umax) umax = u;
        if (v < vmin) vmin = v;
        if (v > vmax) vmax = v;
    }
    for (unsigned i = 0; i < SPRITE_REGION_SLOTS; i++) {
        const SpriteRegion *r = &s_sprite_region[i];
        if (!r->on || r->page != page || umin < r->u0 || vmin < r->v0 ||
            umax > r->u0 + r->w || vmax > r->v0 + r->h)
            continue;
        uint32_t saved[12];
        memcpy(saved, gp0_cmd_buf, sizeof saved);
        unsigned row = r->hy - 512u, depth = r->indexed ? (r->page >> 7 & 3u) : 2u;
        unsigned bu = r->indexed ? (r->hx % 64u) * (depth ? 2u : 4u) : r->hx % 64u, bv = row % 256u;
        for (unsigned k = 0; k < n; k++) {
            uint32_t *uv = &gp0_cmd_buf[2u + step * k];
            unsigned u = *uv & 255u, v = (*uv >> 8) & 255u;
            unsigned hu = bu + ((u - r->u0) * r->hw * 2u + r->w) / (2u * r->w);
            unsigned hv = bv + ((v - r->v0) * r->hh * 2u + r->h) / (2u * r->h);
            if (hu > 255u) hu = 255u;
            if (hv > 255u) hv = 255u;
            *uv = (*uv & 0xFFFF0000u) | hv << 8 | hu;
        }
        uint16_t hd_page = (uint16_t)(r->hx / 64u | (row >= 256u) << 4 | (tpage_word & 0x60u) | depth << 7);
        gp0_cmd_buf[2u + step] = (gp0_cmd_buf[2u + step] & 0xFFFFu) | (uint32_t)hd_page << 16;
        int drawn = gr_set_high_vram(s_hivram, 1, 0);
        if (drawn) {
            gp0_execute_command_now();
            s_hivram_prims++;
        }
        gr_set_high_vram(s_hivram, 0, 0);
        memcpy(gp0_cmd_buf, saved, sizeof saved);
        set_tpage_from_poly(tpage_word);   /* later sprites read the game's page */
        return drawn;
    }
    return 0;
}

/* Draws the textured polygon in gp0_cmd_buf from its substitute and returns
 * 1, or returns 0 to draw it as it is. */
static int texture_hd_poly(uint8_t opcode) {
    if (!s_hivram || gr_scale() <= 1 || g_gpu_sprite_hd_off) return 0;
    unsigned n = (opcode & 8u) ? 4u : 3u, step = (opcode & 0x10u) ? 3u : 2u;
    uint16_t tpage_word = (uint16_t)(gp0_cmd_buf[2u + step] >> 16), clut = (uint16_t)(gp0_cmd_buf[2] >> 16);
    unsigned clut_y = (clut >> 6) & 0x1FFu, clut_x = (clut & 0x3Fu) * 16u;
    for (unsigned i = 0; i < TEXTURE_HD_SLOTS; i++) {
        const TextureHd *t = &s_texture_hd[i];
        if (!t->on || (tpage_word & 0x19Fu) != t->page || clut_y != t->clut_y ||
            clut_x < t->clut_x0 || clut_x >= t->clut_x1)
            continue;
        int inside = 1;
        for (unsigned k = 0; k < n && inside; k++) {
            uint32_t uv = gp0_cmd_buf[2u + step * k];
            unsigned u = uv & 255u, v = (uv >> 8) & 255u;
            inside = u >= t->u0 && u <= t->u0 + t->w && v >= t->v0 && v <= t->v0 + t->h;
        }
        if (!inside) continue;
        uint32_t saved[12];
        memcpy(saved, gp0_cmd_buf, sizeof saved);
        unsigned row = t->hy - 512u, bu = t->hx % 64u, bv = row % 256u;
        for (unsigned k = 0; k < n; k++) {
            uint32_t *uv = &gp0_cmd_buf[2u + step * k];
            unsigned u = *uv & 255u, v = (*uv >> 8) & 255u;
            unsigned hu = bu + ((u - t->u0) * t->hw + t->w / 2u) / t->w;
            unsigned hv = bv + ((v - t->v0) * t->hh + t->h / 2u) / t->h;
            if (hu > 255u) hu = 255u;
            if (hv > 255u) hv = 255u;
            *uv = (*uv & 0xFFFF0000u) | hv << 8 | hu;
        }
        uint16_t hd_page = (uint16_t)(t->hx / 64u | (row >= 256u) << 4 | (tpage_word & 0x60u) | 2u << 7);
        gp0_cmd_buf[2u + step] = (gp0_cmd_buf[2u + step] & 0xFFFFu) | (uint32_t)hd_page << 16;
        int drawn = gr_set_high_vram(s_hivram, 1, 0);
        if (drawn) {
            gp0_execute_command_now();
            s_hivram_prims++;
        }
        gr_set_high_vram(s_hivram, 0, 0);
        memcpy(gp0_cmd_buf, saved, sizeof saved);
        set_tpage_from_poly(tpage_word);   /* later sprites read the game's page */
        return drawn;
    }
    return 0;
}

/* Execute a fully-collected GP0 command */
static void gp0_execute_command(void) {
    uint8_t opcode = (gp0_cmd_buf[0] >> 24) & 0xFF;
    if (s_hivram_nsrc && s_hivram_in_list && hivram_trusted()) {
        hivram_execute_command(opcode);
        return;
    }
    if (s_texture_hd_on && opcode >= 0x20u && opcode < 0x40u && (opcode & 4u) &&
        texture_hd_poly(opcode))
        return;
    if (s_sprite_region_on && opcode >= 0x20u && opcode < 0x40u && (opcode & 4u) &&
        region_poly(opcode))
        return;
    if (!tex_alias.on || opcode < 0x20u || opcode >= 0x80u || !(opcode & 4u)) {
        gp0_execute_command_now();
        return;
    }
    uint32_t saved[12];
    memcpy(saved, gp0_cmd_buf, sizeof saved);
    const uint32_t tx = texpage_x, ty = texpage_y;
    if (opcode < 0x40u) {
        /* Polygon: its own texpage word, carried by the second vertex's UV. */
        unsigned n = (opcode & 8u) ? 4u : 3u, step = (opcode & 0x10u) ? 3u : 2u;
        uint32_t tpage = gp0_cmd_buf[2u + step] >> 16;
        int hit = (tpage & 0x1Fu) == tex_alias.page && !((tpage >> 7) & 3u) &&
                  tex_alias_clut(gp0_cmd_buf[2]);
        for (unsigned i = 0; hit && i < n; i++) {
            uint32_t uv = gp0_cmd_buf[2u + step * i];
            hit = tex_alias_uv(uv & 255u, (uv >> 8) & 255u);
        }
        if (!hit) { gp0_execute_command_now(); return; }
        for (unsigned i = 0; i < n; i++) {
            uint32_t *w = &gp0_cmd_buf[2u + step * i];
            unsigned v = (unsigned)((int)((*w >> 8) & 255u) + tex_alias.dv) & 255u;
            *w = (*w & 0xFFFF00FFu) | (v << 8);
        }
        gp0_cmd_buf[2u + step] = (gp0_cmd_buf[2u + step] & ~(0x1Fu << 16)) |
                                 (tex_alias.dst_page << 16);
        gp0_execute_command_now();
        memcpy(gp0_cmd_buf, saved, sizeof saved);
        /* Later sprites read the page this polygon names, not the alias. */
        texpage_x = tpage & 0xFu; texpage_y = (tpage >> 4) & 1u;
        return;
    }
    /* Sprite: the current texpage state. */
    static const unsigned side[4] = {0, 1, 8, 16};
    uint32_t uv = gp0_cmd_buf[2];
    unsigned u = uv & 255u, v = (uv >> 8) & 255u;
    unsigned w = side[(opcode >> 3) & 3u], h = w;
    if (!w) { w = gp0_cmd_buf[3] & 0x3FFu; h = (gp0_cmd_buf[3] >> 16) & 0x1FFu; }
    if (!w || !h || (texpage_x | (texpage_y << 4)) != tex_alias.page ||
        texpage_colors != 0 || !tex_alias_clut(uv) ||
        !tex_alias_uv(u, v) || !tex_alias_uv(u + w - 1u, v + h - 1u)) {
        gp0_execute_command_now();
        return;
    }
    v = (unsigned)((int)v + tex_alias.dv) & 255u;
    gp0_cmd_buf[2] = (uv & 0xFFFF00FFu) | (v << 8);
    texpage_x = tex_alias.dst_page & 0xFu; texpage_y = (tex_alias.dst_page >> 4) & 1u;
    gp0_execute_command_now();
    memcpy(gp0_cmd_buf, saved, sizeof saved);
    texpage_x = tx; texpage_y = ty;
}

static void gp0_execute_command_now(void) {
    uint8_t opcode = (gp0_cmd_buf[0] >> 24) & 0xFF;
    /* The letterbox's rows go back to black before the guest's first VRAM
     * write after the fill stopped (see gpu_set_letterbox_fill). */
    if (letterbox_release_pending && (opcode == 0x02u || (opcode >= 0x20u && opcode < 0xC0u)))
        letterbox_release();
    if (ws_nw_full_mirror && opcode >= 0x20u && opcode < 0x80u)
        ws_refresh_current_reveal_margins();
    t3_selector_sidecar_unclipped = 0;
    /* Do this after the complete GP0 packet has been collected, but before it
     * reaches either the canonical renderer or the native-wide sidecar. */
    if (opcode >= 0x20u && opcode <= 0x3Fu &&
        ws_background_packet_projection_overflow(opcode)) {
        return;
    }
    /* Tekken's VS / Team / Ball grid draws its cursor frame on the first
     * frame before the frame has a cell: at (0..35, 0..63), under a draw area
     * narrowed to that spot. The game draws in y = 20..467, so nothing ever
     * repaints rows 0..19 and the red frame stayed at the top left (overscan
     * on a PS1 screen). The grid's cells start at y = 67. */
    if (opcode >= 0x20u && opcode < 0x80u && t3_selector_frame.active &&
        t3_selector_frame.layout_kind == 2 && draw_area_top < 20u &&
        draw_area_right - draw_area_left + 1u < (uint32_t)ws_disp_w())
        return;
    if (opcode >= 0x20u && opcode <= 0x7Fu) {
        /* Default identity for every DRAW. Environment commands and NOPs emit
         * no geometry, so they intentionally retain the pending delta until
         * the next draw selects its own value. This keeps each rigid selector
         * strip group batchable instead of flushing on every interleaved NOP. */
        int sidecar_dx = 0;
        int suppress_sidecar = 0;
        int unclipped_sidecar = 0;
        int expand_sidecar = 0;
        int split_lo = 0, split_hi = 0;
        if ((t3_selector_frame.active || t3_loading_frame.active) &&
            gp0_cmd_source_addr != 0xFFFFFFFFu) {
            Tekken3SelectorPacket packet;
            if (ws_prepass_packet_bounds(gp0_cmd_buf, &packet)) {
                packet.source_addr = gp0_cmd_source_addr & 0x1FFFFCu;
                Tekken3SelectorPlacement placement = t3_loading_frame.active
                    ? tekken3_loading_place(&t3_loading_frame, &packet, ws_nw_offset())
                    : tekken3_selector_place(&t3_selector_frame, &packet, ws_nw_offset());
                sidecar_dx = placement.sidecar_dx;
                suppress_sidecar = placement.suppress_sidecar;
                unclipped_sidecar = placement.unclipped_sidecar;
                expand_sidecar = placement.expand_backdrop;
                split_lo = placement.split_lo;
                split_hi = placement.split_hi;

            }
        }
        /* The Force overlay also emits a solid sky/underlay at these two
         * fixed packet slots. Extend its authored full-width rectangle. */
        if (t3_force_background_active && opcode == 0x60 &&
            ((gp0_cmd_source_addr & 0x1fffffu) == 0xB6B18u ||
             (gp0_cmd_source_addr & 0x1fffffu) == 0xB6B28u) &&
            (gp0_cmd_buf[1] & 0xffffu) == 0 &&
            (gp0_cmd_buf[2] & 0xffffu) == 368)
            expand_sidecar = ws_nw_offset() > 0;
        gr_wide_set_primitive_x_delta(sidecar_dx);
        gr_wide_set_primitive_suppressed(suppress_sidecar);
        gr_wide_set_primitive_unclipped(unclipped_sidecar);
        gr_wide_set_primitive_expanded(expand_sidecar);
        gr_wide_set_primitive_split(split_lo, split_hi);
        t3_selector_sidecar_unclipped = unclipped_sidecar;
    }
    gp0_opcode_count[opcode]++;
    gp0_ring_record(gp0_cmd_buf, gp0_words_needed);
    extern void ws_bg_phase_note(uint32_t op);
    ws_bg_phase_note(opcode);   /* native-wide 2D-backdrop stretch: background-phase latch */

    /* Draw-census: capture every drawing primitive's first vertex + camera. */
    if (opcode >= 0x20 && opcode <= 0x7F) {
        int32_t cvx, cvy;
        parse_vertex(gp0_cmd_buf[1], &cvx, &cvy);
        ws_census_record(opcode, cvx, cvy);
        ws_note_overhang(opcode);   /* 2D-only-scene classifier world signal */
    }

    /* Categorize for diagnostics */
    if (opcode <= 0x01) gp0_nop_count++;
    else if (opcode == 0x02) gp0_fill_count++;
    else if (opcode >= 0x20 && opcode <= 0x7F) gp0_draw_count++;
    else if (opcode >= 0x80 && opcode <= 0xDF) gp0_copy_count++;
    else if (opcode >= 0xE1 && opcode <= 0xE6) gp0_env_count++;

    switch (opcode) {
        case 0x00:
        case 0x01:
            gp0_exec_nop();
            break;

        case 0x02:
            gp0_exec_fill_rect();
            break;

        case 0xE1:
            gp0_exec_draw_mode();
            break;

        case 0xE2:
            gp0_exec_texture_window();
            break;

        case 0xE3:
            gp0_exec_draw_area_tl();
            break;

        case 0xE4:
            gp0_exec_draw_area_br();
            break;

        case 0xE5:
            gp0_exec_draw_offset();
            break;

        case 0xE6:
            gp0_exec_mask_bit();
            break;

        /* Drawing commands — polygons */
        case 0x20: case 0x21: case 0x22: case 0x23:
            gp0_exec_mono_tri();
            break;
        case 0x24: case 0x25: case 0x26: case 0x27:
            gp0_exec_textured_tri();
            break;
        case 0x28: case 0x29: case 0x2A: case 0x2B:
            gp0_exec_mono_quad();
            break;
        case 0x2C: case 0x2D: case 0x2E: case 0x2F:
            gp0_exec_textured_quad();
            break;
        case 0x30: case 0x31: case 0x32: case 0x33:
            gp0_exec_shaded_tri();
            break;
        case 0x34: case 0x35: case 0x36: case 0x37:
            gp0_exec_shaded_textured_tri();
            break;
        case 0x38: case 0x39: case 0x3A: case 0x3B:
            gp0_exec_shaded_quad();
            break;
        case 0x3C: case 0x3D: case 0x3E: case 0x3F:
            gp0_exec_shaded_textured_quad();
            break;

        /* Lines */
        case 0x40: case 0x41: case 0x42: case 0x43:
        case 0x44: case 0x45: case 0x46: case 0x47:
            gp0_exec_mono_line();
            break;
        case 0x50: case 0x51: case 0x52: case 0x53:
        case 0x54: case 0x55: case 0x56: case 0x57:
            gp0_exec_shaded_line();
            break;

        /* Rectangles */
        case 0x60: case 0x61: case 0x62: case 0x63:
            gp0_exec_mono_rect();
            break;
        case 0x64: case 0x65: case 0x66: case 0x67:
            gp0_exec_textured_rect();
            break;
        case 0x68: case 0x69: case 0x6A: case 0x6B:
            gp0_exec_mono_dot();
            break;
        case 0x6C: case 0x6D: case 0x6E: case 0x6F: {
            /* 1x1 textured dot: cmd, vertex, texcoord+clut (no size word) */
            uint32_t color24 = gp0_cmd_buf[0] & 0xFFFFFFu;
            int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
            int raw_texture = (gp0_cmd_buf[0] >> 24) & 1;
            int32_t x0, y0;
            parse_vertex(gp0_cmd_buf[1], &x0, &y0);
            (void)ws_sprt_fixed_transform(&x0, y0, 1);  /* position only; 1px stays 1px */
            x0 += draw_offset_x; y0 += draw_offset_y;
            int u0 = gp0_cmd_buf[2] & 0xFF;
            int v0 = (gp0_cmd_buf[2] >> 8) & 0xFF;
            uint16_t clut = (uint16_t)(gp0_cmd_buf[2] >> 16);
            uint16_t clut_x = (clut & 0x3F) * 16;
            uint16_t clut_y = (clut >> 6) & 0x1FF;
            setup_textured_draw(color24, semi_trans, raw_texture);
            gr_draw_textured_rect(x0, y0, 1, 1, u0, v0, clut_x, clut_y, current_texpage());
            break;
        }
        case 0x70: case 0x71: case 0x72: case 0x73:
            gp0_exec_mono_8x8();
            break;
        case 0x74: case 0x75: case 0x76: case 0x77:
            gp0_exec_textured_8x8();
            break;
        case 0x78: case 0x79: case 0x7A: case 0x7B: {
            /* 16x16 mono sprite */
            int semi_trans = (gp0_cmd_buf[0] >> 25) & 1;
            uint16_t color = rgb888_to_rgb555(gp0_cmd_buf[0] & 0xFFFFFFu);
            int32_t x0, y0;
            parse_vertex(gp0_cmd_buf[1], &x0, &y0);
            x0 += draw_offset_x; y0 += draw_offset_y;
            gr_set_semi_transparency(semi_trans, (int)semi_transparency);
            gr_draw_flat_rect(x0, y0, 16, 16, color);
            break;
        }
        case 0x7C: case 0x7D: case 0x7E: case 0x7F:
            gp0_exec_textured_16x16();
            break;

        /* VRAM→VRAM copy */
        case 0x80: case 0x81: case 0x82: case 0x83:
        case 0x84: case 0x85: case 0x86: case 0x87:
        case 0x88: case 0x89: case 0x8A: case 0x8B:
        case 0x8C: case 0x8D: case 0x8E: case 0x8F:
        case 0x90: case 0x91: case 0x92: case 0x93:
        case 0x94: case 0x95: case 0x96: case 0x97:
        case 0x98: case 0x99: case 0x9A: case 0x9B:
        case 0x9C: case 0x9D: case 0x9E: case 0x9F: {
            /* Word 1: source coords, Word 2: dest coords, Word 3: dimensions */
            int src_x = gp0_cmd_buf[1] & 0x3FF;
            int src_y = (gp0_cmd_buf[1] >> 16) & 0x1FF;
            int dst_x = gp0_cmd_buf[2] & 0x3FF;
            int dst_y = (gp0_cmd_buf[2] >> 16) & 0x1FF;
            int w = gp0_cmd_buf[3] & 0x3FF;
            int h = (gp0_cmd_buf[3] >> 16) & 0x1FF;
            if (w == 0) w = 0x400;
            if (h == 0) h = 0x200;
            if (src_x != dst_x || src_y != dst_y)
                t3_note_framebuffer_write((uint32_t)dst_x, (uint32_t)dst_y,
                                         (uint32_t)w, (uint32_t)h);
            gr_copy_rect(src_x, src_y, dst_x, dst_y, w, h);
            break;
        }

        case 0xA0: case 0xA1: case 0xA2: case 0xA3:
        case 0xA4: case 0xA5: case 0xA6: case 0xA7:
        case 0xA8: case 0xA9: case 0xAA: case 0xAB:
        case 0xAC: case 0xAD: case 0xAE: case 0xAF:
        case 0xB0: case 0xB1: case 0xB2: case 0xB3:
        case 0xB4: case 0xB5: case 0xB6: case 0xB7:
        case 0xB8: case 0xB9: case 0xBA: case 0xBB:
        case 0xBC: case 0xBD: case 0xBE: case 0xBF:
            gp0_exec_cpu_to_vram();
            break;

        case 0xC0: case 0xC1: case 0xC2: case 0xC3:
        case 0xC4: case 0xC5: case 0xC6: case 0xC7:
        case 0xC8: case 0xC9: case 0xCA: case 0xCB:
        case 0xCC: case 0xCD: case 0xCE: case 0xCF:
        case 0xD0: case 0xD1: case 0xD2: case 0xD3:
        case 0xD4: case 0xD5: case 0xD6: case 0xD7:
        case 0xD8: case 0xD9: case 0xDA: case 0xDB:
        case 0xDC: case 0xDD: case 0xDE: case 0xDF:
            gp0_exec_vram_to_cpu();
            break;

        default:
            /* NOP range: 0x03-0x1E, 0xE0, 0xE7-0xEF, 0xFF */
            if ((opcode >= 0x03 && opcode <= 0x1E) ||
                opcode == 0xE0 ||
                (opcode >= 0xE7 && opcode <= 0xEF) ||
                opcode == 0xFF) {
                break;  /* NOP — silently consume */
            }

            /* Any other command (drawing, VRAM-to-VRAM, etc.) is not yet
             * implemented. Fatal halt so we know exactly what's needed next,
             * with all rings queryable post-mortem. */
            {
                static char reason[96];
                snprintf(reason, sizeof(reason),
                         "GPU GP0 unimplemented command 0x%02X (word 0x%08X)",
                         opcode, gp0_cmd_buf[0]);
                psx_fatal_halt(reason);
            }
    }
}

/* ---- GP0 write (0x1F801810 write) — command state machine ---- */

uint64_t gpu_get_gp0_count(void) { return gp0_write_count; }

void gpu_get_gp0_stats(uint64_t* nop, uint64_t* fill, uint64_t* draw, uint64_t* env, uint64_t* copy) {
    *nop = gp0_nop_count; *fill = gp0_fill_count;
    *draw = gp0_draw_count; *env = gp0_env_count; *copy = gp0_copy_count;
}

void gpu_get_draw_area(GpuDrawArea* out) {
    out->left = draw_area_left;
    out->top = draw_area_top;
    out->right = draw_area_right;
    out->bottom = draw_area_bottom;
    out->offset_x = draw_offset_x;
    out->offset_y = draw_offset_y;
}

uint16_t gpu_vram_peek(int x, int y) {
    if (x < 0 || x >= 1024 || y < 0 || y >= 512) return 0;
    /* Through the facade so the GL backend syncs its FBO down first. */
    return gr_vram_read(x, y);
}

static void gpu_write_gp0_body(uint32_t val) {
    gp0_write_count++;

    /* State: consuming pixel data for CPU→VRAM transfer */
    if (gp0_state == GP0_VRAM_WRITE) {
        /* Capture first few data words for debug */
        if (a0_capture_slot >= 0 && a0_capture_slot < A0_HISTORY_CAP) {
            int wc = a0_history[a0_capture_slot].word_count++;
            if (wc < 4)
                a0_history[a0_capture_slot].first_words[wc] = val;
        }
        /* Each word contains two 16-bit pixels (low halfword first) */
        for (int i = 0; i < 2; i++) {
            uint16_t pixel = (uint16_t)(val >> (i * 16));
            uint16_t wx = (vram_write_x + vram_write_col) % 1024;
            uint16_t wy = (vram_write_y + vram_write_row) % 512;

            /* Respect mask bit settings. The check reads through the facade:
             * under the GL backend GPU-drawn mask bits live in the FBO, not
             * the CPU array (one sync per burst; free when check is off). */
            if (check_mask_bit && (gr_vram_read((int)wx, (int)wy) & 0x8000)) {
                goto next_pixel;
            }

            if (set_mask_bit)
                pixel |= 0x8000;

            /* CPU VRAM remains immediately authoritative, preserving mid-DMA
             * reads/savestates. The renderer mirror is committed in bulk when
             * the GP0 payload completes. */
            vram[(uint32_t)wy * 1024u + wx] = pixel;
            gpu_vram_dirty_mark_row((uint32_t)wy);

        next_pixel:
            if (++vram_write_col == vram_write_w) {
                vram_write_col = 0;
                if (++vram_write_row == vram_write_h) {
                    /* Transfer complete */
                    gp0_commit_cpu_to_vram();
                    return;
                }
            }
        }

        if (--vram_write_remaining == 0) {
            gp0_commit_cpu_to_vram();
        }

        return;
    }

    /* State: mono polyline — each word is a vertex (or terminator) */
    if (gp0_state == GP0_POLYLINE_MONO) {
        if ((val & 0xF000F000u) == 0x50005000u) {
            /* Terminator: hardware ends a polyline ONLY when the masked word
             * matches 0x50005000 (the 0x55555555 terminator) — Beetle
             * gpu.cpp:1030, psx-spx. The old `(val & 0xF000F000) != 0` test
             * also fired on any NEGATIVE vertex coordinate (Y=0xFFxx) and, at
             * shaded color positions, on any color component >= 0x10 in the
             * G byte — ending the polyline early and re-parsing its remaining
             * words as new GP0 commands. That de-phased the whole command
             * stream: garbage prims all over the Tomba2 attract (texture
             * garble) and eventually a legit texcoord word 0xFE65FE58 parsed
             * in IDLE state -> "GP0 unknown command 0xFE" fatal (village). */
            gp0_state = GP0_IDLE;
            return;
        }
        int32_t x, y;
        parse_vertex(val, &x, &y);
        x += draw_offset_x; y += draw_offset_y;
        if (polyline_has_prev &&
            !psx_gpu_line_oversize(polyline_prev_x, polyline_prev_y, x, y)) {
            gr_draw_line(polyline_prev_x, polyline_prev_y, x, y, polyline_color);
        }
        polyline_prev_x = x; polyline_prev_y = y;
        polyline_has_prev = 1;
        return;
    }

    /* State: shaded polyline — alternating color, vertex words */
    if (gp0_state == GP0_POLYLINE_SHADED) {
        /* The terminator can arrive in either the color or vertex position.
         * Check it before interpreting the alternating shaded-polyline stream;
         * otherwise a vertex-position terminator is consumed as coordinates and
         * de-phases all following GP0 commands. */
        if ((val & 0xF000F000u) == 0x50005000u) {
            gp0_state = GP0_IDLE;
            return;
        }
        /* Even words (after cmd) are colors, odd words are vertices.
         * Sequence: [cmd+C0] [V0] [C1] [V1] [C2] [V2] ...
         * polyline_has_prev tracks: 0=need V0, 1=need C_next, 2=need V_next */
        if (!polyline_has_prev) {
            /* First vertex */
            int32_t x, y;
            parse_vertex(val, &x, &y);
            x += draw_offset_x; y += draw_offset_y;
            polyline_prev_x = x; polyline_prev_y = y;
            polyline_prev_c = polyline_color;
            polyline_has_prev = 1;
            return;
        }
        if (polyline_has_prev == 1) {
            /* Expecting color word. */
            polyline_color = rgb888_to_rgb555(val & 0xFFFFFFu);
            polyline_has_prev = 2;
            return;
        }
        /* polyline_has_prev == 2: vertex word */
        {
            int32_t x, y;
            parse_vertex(val, &x, &y);
            x += draw_offset_x; y += draw_offset_y;
            if (!psx_gpu_line_oversize(polyline_prev_x, polyline_prev_y, x, y))
                gr_draw_shaded_line(polyline_prev_x, polyline_prev_y,
                                    polyline_prev_c, x, y, polyline_color);
            polyline_prev_x = x; polyline_prev_y = y;
            polyline_prev_c = polyline_color;
            polyline_has_prev = 1;
        }
        return;
    }

    /* State: collecting words for a multi-word command */
    if (gp0_state == GP0_COLLECTING) {
        gp0_cmd_buf[gp0_words_collected++] = val;
        if (gp0_words_collected >= gp0_words_needed) {
            gp0_state = GP0_IDLE;
            gp0_execute_command();
        }
        return;
    }

    /* State: IDLE — this is the first word of a new command */
    uint8_t opcode = (val >> 24) & 0xFF;
    int word_count = gp0_command_word_count(opcode);

    if (word_count == 0) {
        /* Unknown command — fatal halt with rings queryable post-mortem */
        static char reason[96];
        snprintf(reason, sizeof(reason),
                 "GPU GP0 unknown command 0x%02X (word 0x%08X)", opcode, val);
        psx_fatal_halt(reason);
    }

    if (word_count < 0) {
        /* Variable-length polyline command.
         * Mono  (0x48-0x4F): [cmd+color] [v0] [v1] ... [terminator]
         * Shaded(0x58-0x5F): [cmd+C0] [v0] [C1] [v1] ... [terminator]
         * Terminator: (word & 0xF000F000) == 0x50005000 (0x55555555). */
        int shaded = (opcode & 0x10) != 0;  /* 0x58+ = shaded, 0x48+ = mono */
        polyline_semi_trans = (val >> 25) & 1;
        polyline_color = rgb888_to_rgb555(val & 0xFFFFFFu);
        polyline_prev_c = polyline_color;
        polyline_has_prev = 0;
        gr_set_semi_transparency(polyline_semi_trans, (int)semi_transparency);
        gp0_state = shaded ? GP0_POLYLINE_SHADED : GP0_POLYLINE_MONO;
        gp0_draw_count++;
        /* Record polyline header (variable-length body not captured;
         * just enough so per-frame stream shows the polyline existed). */
        gp0_opcode_count[opcode]++;
        uint32_t hdr_only[1] = { val };
        gp0_ring_record(hdr_only, 1);
        return;
    }

    gp0_cmd_buf[0] = val;
    gp0_cmd_source_addr = gp0_next_source_addr;

    if (word_count == 1) {
        gp0_words_collected = 1;
        gp0_words_needed = 1;
        gp0_execute_command();
    } else {
        gp0_state = GP0_COLLECTING;
        gp0_words_collected = 1;
        gp0_words_needed = word_count;
    }
}

/* Wall-time sampler bracket (phase_profile): tag GP0 command processing —
 * rasterization / batching / VRAM transfer work on the emu thread — as its
 * own phase so it is separable from the guest code that issued the write.
 * Covers both the MMIO store chokepoint and DMA channel-2 feeds. */
void gpu_write_gp0(uint32_t val) {
    extern int g_exec_phase;
    int prev_phase = g_exec_phase;
    g_exec_phase = 4;
    gpu_write_gp0_body(val);
    g_exec_phase = prev_phase;
}

/* ---- GP1 write (0x1F801814 write) ---- */

static void gp1_reset(void) {
    /* GP1(00h): Reset GPU — clears FIFO/control state and disables display.
     * VRAM contents survive a GPU reset on real hardware; only power-on init
     * clears our backing store. */
    gpu_reset_state(0);
}

static void gp1_reset_command_buffer(void) {
    /* GP1(01h): Reset command buffer — clears FIFO, aborts current command */
    gp0_state = GP0_IDLE;
    gp0_words_collected = 0;
    gp0_words_needed = 0;
    vram_write_remaining = 0;
}

static void gp1_ack_irq1(void) {
    /* GP1(02h): Acknowledge IRQ1 */
    irq1_flag = 0;
}

static void gp1_display_enable(uint32_t val) {
    /* GP1(03h): Display enable — bit 0: 0=on, 1=off */
    uint32_t next_disabled = val & 1;
    /* Native-wide reveal pixels have no guest-VRAM backing, so they cannot be
     * reconstructed from the canonical framebuffer after a scene change. Treat
     * the guest's ON->OFF transition as invalidation of those synthetic strips.
     * This is deliberately transition-scoped: MMX6 retains valid background
     * pixels across ordinary frames, so per-frame clearing pillarboxes gameplay. */
    if (next_disabled && !display_disabled && ws_mode == 2) {
        ws_clear_all_reveal_margins();
    }
    display_disabled = next_disabled;
}

static void gp1_dma_direction(uint32_t val) {
    /* GP1(04h): DMA direction — bits 0-1 */
    dma_direction = val & 3;
}

static void gp1_display_area_start(uint32_t val) {
    /* GP1(05h): Start of display area in VRAM
     * bits 0-9: X (in halfwords, 0-1023)
     * bits 10-18: Y (0-511) */
    display_area_x = val & 0x3FF;
    display_area_y = (val >> 10) & 0x1FF;
    ws_note_display_base(display_area_x);  /* learn the display buffer set (native-wide) */
}

static void gp1_h_display_range(uint32_t val) {
    /* GP1(06h): Horizontal display range
     * bits 0-11: X1
     * bits 12-23: X2 */
    h_display_x1 = val & 0xFFF;
    h_display_x2 = (val >> 12) & 0xFFF;
    /* The range participates in gpu_get_display_info()'s live width. Keep the
     * native-wide sidecar/FBO geometry in lockstep even when a title changes
     * menu/game resolution without immediately reissuing GP0(E3/E4). */
    ws_nw_sync_target();
}

static void gp1_v_display_range(uint32_t val) {
    /* GP1(07h): Vertical display range
     * bits 0-9: Y1
     * bits 10-19: Y2 */
    uint32_t y1 = val & 0x3FF;
    uint32_t y2 = (val >> 10) & 0x3FF;
    uint32_t h = (y2 > y1) ? (y2 - y1) : 0u;
    /* MotK intro→crawl retargets the band while staying in depth24. Stale
     * trailing RGB from the prior movie would flash for a frame or two —
     * reset the upload span and hold present (skip Swap) for 3 vblanks. */
    if ((display_depth & 1u) && s_d24_prev_disp_h != 0u && h != s_d24_prev_disp_h) {
        s_d24_upload_x1 = 0;
        s_d24_present_hold = 3;
    }
    v_display_y1 = y1;
    v_display_y2 = y2;
    if (h != 0u) s_d24_prev_disp_h = h;
}

static void gp1_display_mode(uint32_t val) {
    /* GP1(08h): Display mode
     * bit 0-1: horizontal resolution 1 (0=256, 1=320, 2=512, 3=640)
     * bit 2: vertical resolution (0=240, 1=480)
     * bit 3: video mode (0=NTSC, 1=PAL)
     * bit 4: display area color depth (0=15bit, 1=24bit)
     * bit 5: vertical interlace (0=off, 1=on)
     * bit 6: horizontal resolution 2 (0=normal, 1=368)
     * bit 7: "reverseflag" */
    uint32_t new_depth = (val >> 4) & 1;
    hres1 = val & 3;
    vres = (val >> 2) & 1;
    video_mode = (val >> 3) & 1;
    if (new_depth != display_depth)
        s_d24_upload_x1 = 0; /* rising/falling: drop stale coverage */
    display_depth = new_depth;
    vertical_interlace = (val >> 5) & 1;
    /* GPUSTAT.13 holds the legacy constant 0 in progressive (see the vblank
     * field flip); clear it on the switch so a title that toggles interlace
     * on and back off doesn't leave the field bit latched at 1. */
    if (!vertical_interlace)
        interlace_field = 0;
    hres2 = (val >> 6) & 1;
    reverse_flag = (val >> 7) & 1;
    if (display_depth || ws_disp_w() != 368 ||
        (t3_selector_session_frame.active &&
         ws_disp_h() != t3_selector_session_frame.display_height)) {
        t3_selector_forget_frame();
        memset(&t3_loading_frame, 0, sizeof(t3_loading_frame));
        t3_force_reveal_count = 0;
        t3_force_background_active = 0;
    }
    /* hres1/hres2 select 256/320/368/512/640 scanout widths. Resynchronise
     * after both fields are committed so wide geometry is never calculated
     * from a half-updated CRTC mode. In 4:3, ws_nw_sync_target() only disables
     * the synthetic target and therefore preserves exact canonical output. */
    ws_nw_sync_target();
}

int gpu_ws_selector_sidecar_authoritative(void) {
    return ws_native_wide_active() &&
        (t3_loading_frame.active || t3_selector_session_frame.active);
}

int gpu_ws_retained_gameplay_authoritative(void) {
    return t3_retained_gameplay_active() && ws_native_wide_active();
}

static void gp1_get_info(uint32_t val) {
    /* GP1(10h): Get GPU info — writes result to GPUREAD latch.
     * Mednafen-psx masks the subcommand to 4 bits (val & 0x0F) and
     * services cases 2..5, 7, 8. Tomba's ResetGraph() uses param 7 to
     * read the GPU version (must be 2) to pick its video-mode path —
     * the wrong value here lands the game on a no-draw branch. */
    uint32_t which = val & 0x0F;
    switch (which) {
        case 2: /* texture window */
            gpuread_latch = texture_window_value;
            break;
        case 3: /* draw area top-left */
            gpuread_latch = draw_area_left | (draw_area_top << 10);
            break;
        case 4: /* draw area bottom-right */
            gpuread_latch = draw_area_right | (draw_area_bottom << 10);
            break;
        case 5: /* draw offset */
            gpuread_latch = ((uint32_t)draw_offset_x & 0x7FFu) |
                            (((uint32_t)draw_offset_y & 0x7FFu) << 11);
            break;
        case 7: /* GPU version (real-hw + mednafen return 2) */
            gpuread_latch = 2;
            break;
        case 8: /* unknown info index, real hw / mednafen return 0 */
            gpuread_latch = 0;
            break;
        default:
            /* N=0,1,6,9..15: leave latch unchanged */
            break;
    }
}

void gpu_write_gp1(uint32_t val) {
    uint32_t cmd = (val >> 24) & 0x3F;

    switch (cmd) {
        case 0x00: gp1_reset(); break;
        case 0x01: gp1_reset_command_buffer(); break;
        case 0x02: gp1_ack_irq1(); break;
        case 0x03: gp1_display_enable(val); break;
        case 0x04: gp1_dma_direction(val); break;
        case 0x05: gp1_display_area_start(val); break;
        case 0x06: gp1_h_display_range(val); break;
        case 0x07: gp1_v_display_range(val); break;
        case 0x08: gp1_display_mode(val); break;
        case 0x10: case 0x11: case 0x12: case 0x13:
        case 0x14: case 0x15: case 0x16: case 0x17:
        case 0x18: case 0x19: case 0x1A: case 0x1B:
        case 0x1C: case 0x1D: case 0x1E: case 0x1F:
            gp1_get_info(val); break;
        default: {
            static char reason[96];
            snprintf(reason, sizeof(reason),
                     "GPU GP1 unknown command 0x%02X (word 0x%08X)", cmd, val);
            psx_fatal_halt(reason);
        }
    }
}

/* ---- boot snapshot: complete GPU register state (see boot_state.h) ---- */
#define GPU_SNAP_FIELDS(X) \
    X(texpage_x) X(texpage_y) X(semi_transparency) X(texpage_colors) \
    X(dither_enabled) X(draw_to_display) X(texture_disable) X(texture_window_value) \
    X(set_mask_bit) X(check_mask_bit) \
    X(interlace_field) X(reverse_flag) \
    X(draw_area_left) X(draw_area_top) X(draw_area_right) X(draw_area_bottom) \
    X(draw_offset_x) X(draw_offset_y) \
    X(hres1) X(hres2) X(vres) X(video_mode) X(display_depth) X(vertical_interlace) \
    X(display_disabled) X(irq1_flag) X(dma_direction) X(lcf) \
    X(display_area_x) X(display_area_y) \
    X(h_display_x1) X(h_display_x2) X(v_display_y1) X(v_display_y2) \
    X(gpuread_latch) \
    X(gp0_state) \
    X(gp0_cmd_buf) X(gp0_words_collected) X(gp0_words_needed) \
    X(gp0_next_source_addr) X(gp0_cmd_source_addr) \
    X(polyline_color) X(polyline_prev_x) X(polyline_prev_y) X(polyline_prev_c) \
    X(polyline_semi_trans) X(polyline_has_prev) \
    X(vram_write_x) X(vram_write_y) X(vram_write_w) X(vram_write_h) \
    X(vram_write_col) X(vram_write_row) X(vram_write_remaining) \
    X(vram_read_active) X(vram_read_x) X(vram_read_y) X(vram_read_w) X(vram_read_h) \
    X(vram_read_col) X(vram_read_row)
#define GPU_COSIM_SNAP_FIELDS(X) \
    X(texpage_x) X(texpage_y) X(semi_transparency) X(texpage_colors) \
    X(dither_enabled) X(draw_to_display) X(texture_disable) X(texture_window_value) \
    X(set_mask_bit) X(check_mask_bit) \
    X(interlace_field) X(reverse_flag) \
    X(draw_area_left) X(draw_area_top) X(draw_area_right) X(draw_area_bottom) \
    X(draw_offset_x) X(draw_offset_y) \
    X(hres1) X(hres2) X(vres) X(video_mode) X(display_depth) X(vertical_interlace) \
    X(display_disabled) X(irq1_flag) X(dma_direction) X(lcf) \
    X(display_area_x) X(display_area_y) \
    X(h_display_x1) X(h_display_x2) X(v_display_y1) X(v_display_y2) \
    X(gpuread_latch) \
    X(gp0_state) \
    X(gp0_cmd_buf) X(gp0_words_collected) X(gp0_words_needed) \
    X(polyline_color) X(polyline_prev_x) X(polyline_prev_y) X(polyline_prev_c) \
    X(polyline_semi_trans) X(polyline_has_prev) \
    X(vram_write_x) X(vram_write_y) X(vram_write_w) X(vram_write_h) \
    X(vram_write_col) X(vram_write_row) X(vram_write_remaining) \
    X(vram_read_active) X(vram_read_x) X(vram_read_y) X(vram_read_w) X(vram_read_h) \
    X(vram_read_col) X(vram_read_row)
#include "pst_wire.h"

/* GPU snap fields are scalars / u32 arrays — emit as LE u32/i32 (no struct pad). */
static int gpu_snap_emit(PstW *w) {
#define WU(f) do { if (!pst_w_u32(w, (uint32_t)(f))) return 0; } while (0)
#define WI(f) do { if (!pst_w_i32(w, (int32_t)(f))) return 0; } while (0)
#define WH(f) do { if (!pst_w_u16(w, (uint16_t)(f))) return 0; } while (0)
    WU(texpage_x); WU(texpage_y); WU(semi_transparency); WU(texpage_colors);
    WU(dither_enabled); WU(draw_to_display); WU(texture_disable); WU(texture_window_value);
    WU(set_mask_bit); WU(check_mask_bit);
    WU(interlace_field); WU(reverse_flag);
    WU(draw_area_left); WU(draw_area_top); WU(draw_area_right); WU(draw_area_bottom);
    WI(draw_offset_x); WI(draw_offset_y);
    WU(hres1); WU(hres2); WU(vres); WU(video_mode); WU(display_depth); WU(vertical_interlace);
    WU(display_disabled); WU(irq1_flag); WU(dma_direction); WU(lcf);
    WU(display_area_x); WU(display_area_y);
    WU(h_display_x1); WU(h_display_x2); WU(v_display_y1); WU(v_display_y2);
    WU(gpuread_latch);
    WU((uint32_t)gp0_state);
    for (int i = 0; i < 16; i++) WU(gp0_cmd_buf[i]);
    WI(gp0_words_collected); WI(gp0_words_needed);
    WU(gp0_next_source_addr); WU(gp0_cmd_source_addr);
    WH(polyline_color); WI(polyline_prev_x); WI(polyline_prev_y); WH(polyline_prev_c);
    WI(polyline_semi_trans); WI(polyline_has_prev);
    WH(vram_write_x); WH(vram_write_y); WH(vram_write_w); WH(vram_write_h);
    WH(vram_write_col); WH(vram_write_row); WU(vram_write_remaining);
    WI(vram_read_active); WH(vram_read_x); WH(vram_read_y); WH(vram_read_w); WH(vram_read_h);
    WH(vram_read_col); WH(vram_read_row);
    /* Depth24 present helpers (MotK FMV) — must resume with upload span. */
    WU(s_d24_upload_x1); WI(s_d24_present_hold); WU(s_d24_prev_disp_h);
#undef WU
#undef WI
#undef WH
    return 1;
}
static int gpu_snap_parse(PstR *r) {
    uint32_t u; int32_t i; uint16_t h;
    uint32_t st; int32_t got, need;
#define RU(f) do { if (!pst_r_u32(r, &u)) return 0; (f) = u; } while (0)
#define RI(f) do { if (!pst_r_i32(r, &i)) return 0; (f) = i; } while (0)
#define RH(f) do { if (!pst_r_u16(r, &h)) return 0; (f) = h; } while (0)
/* Register fields the live setters mask (GP0 E1/E3/E4, GP1 05h): refuse
 * anything wider before it lands, VRAM/page coordinates feed host offsets. */
#define RUM(f, m) do { if (!pst_r_u32(r, &u) || (u & ~(uint32_t)(m))) return 0; (f) = u; } while (0)
    RUM(texpage_x, 0xF); RUM(texpage_y, 1); RUM(semi_transparency, 3); RUM(texpage_colors, 3);
    RU(dither_enabled); RU(draw_to_display); RU(texture_disable); RU(texture_window_value);
    RU(set_mask_bit); RU(check_mask_bit);
    RU(interlace_field); RU(reverse_flag);
    RUM(draw_area_left, 0x3FF); RUM(draw_area_top, 0x3FF);
    RUM(draw_area_right, 0x3FF); RUM(draw_area_bottom, 0x3FF);
    RI(draw_offset_x); RI(draw_offset_y);
    RU(hres1); RU(hres2); RU(vres); RU(video_mode); RU(display_depth); RU(vertical_interlace);
    RU(display_disabled); RU(irq1_flag); RU(dma_direction); RU(lcf);
    RUM(display_area_x, 0x3FF); RUM(display_area_y, 0x1FF);
    RU(h_display_x1); RU(h_display_x2); RU(v_display_y1); RU(v_display_y2);
    RU(gpuread_latch);
    if (!pst_r_u32(r, &st)) return 0;
    for (int k = 0; k < 16; k++) RU(gp0_cmd_buf[k]);
    if (!pst_r_i32(r, &got) || !pst_r_i32(r, &need)) return 0;
    /* GP0 collection cursor indexes gp0_cmd_buf[16]: live it is
     * 0 <= collected <= needed <= 16, strictly below needed while COLLECTING. */
    if (need < 0 || need > 16 || got < 0 || got > need ||
        (st == GP0_COLLECTING && got >= need))
        return 0;
    gp0_state = (Gp0State)st;
    gp0_words_collected = got; gp0_words_needed = need;
    RU(gp0_next_source_addr); RU(gp0_cmd_source_addr);
    RH(polyline_color); RI(polyline_prev_x); RI(polyline_prev_y); RH(polyline_prev_c);
    RI(polyline_semi_trans); RI(polyline_has_prev);
    RH(vram_write_x); RH(vram_write_y); RH(vram_write_w); RH(vram_write_h);
    RH(vram_write_col); RH(vram_write_row); RU(vram_write_remaining);
    RI(vram_read_active); RH(vram_read_x); RH(vram_read_y); RH(vram_read_w); RH(vram_read_h);
    RH(vram_read_col); RH(vram_read_row);
    RU(s_d24_upload_x1); RI(s_d24_present_hold); RU(s_d24_prev_disp_h);
#undef RU
#undef RI
#undef RH
#undef RUM
    return 1;
}

uint32_t gpu_snapshot_bytes(void) {
    PstW w; pst_w_init(&w, NULL, 0);
    (void)gpu_snap_emit(&w);
    return (uint32_t)w.written;
}
void gpu_snapshot_write(uint8_t *p) {
    PstW w; uint32_t n = gpu_snapshot_bytes();
    pst_w_init(&w, p, n);
    (void)gpu_snap_emit(&w);
}
uint32_t gpu_cosim_snapshot_bytes(void) { return gpu_snapshot_bytes(); }
void gpu_cosim_snapshot_write(uint8_t *p) { gpu_snapshot_write(p); }
void gpu_cosim_dump(char *out, int cap) {
    if (!out || cap <= 0) return;
    char *p = out;
    size_t rem = (size_t)cap;
#define APPEND(fmt, ...) do { \
        if (rem <= 1) break; \
        int w = snprintf(p, rem, fmt, __VA_ARGS__); \
        if (w < 0) { out[0] = 0; return; } \
        if ((size_t)w >= rem) { p += rem - 1; rem = 1; } \
        else { p += (size_t)w; rem -= (size_t)w; } \
    } while (0)
#define X(f) APPEND(" %s %llx", #f, (unsigned long long)(uint32_t)(f));
    X(texpage_x) X(texpage_y) X(semi_transparency) X(texpage_colors)
    X(dither_enabled) X(draw_to_display) X(texture_disable) X(texture_window_value)
    X(set_mask_bit) X(check_mask_bit)
    X(interlace_field) X(reverse_flag)
    X(draw_area_left) X(draw_area_top) X(draw_area_right) X(draw_area_bottom)
    X(draw_offset_x) X(draw_offset_y)
    X(hres1) X(hres2) X(vres) X(video_mode) X(display_depth) X(vertical_interlace)
    X(display_disabled) X(irq1_flag) X(dma_direction) X(lcf)
    X(display_area_x) X(display_area_y)
    X(h_display_x1) X(h_display_x2) X(v_display_y1) X(v_display_y2)
    X(gpuread_latch)
    X(gp0_state)
    for (int i = 0; i < 16; i++) {
        APPEND(" gp0_cmd_buf%d %08x", i, gp0_cmd_buf[i]);
    }
    X(gp0_words_collected) X(gp0_words_needed)
    X(gp0_next_source_addr) X(gp0_cmd_source_addr)
    X(polyline_color) X(polyline_prev_x) X(polyline_prev_y) X(polyline_prev_c)
    X(polyline_semi_trans) X(polyline_has_prev)
    X(vram_write_x) X(vram_write_y) X(vram_write_w) X(vram_write_h)
    X(vram_write_col) X(vram_write_row) X(vram_write_remaining)
    X(vram_read_active) X(vram_read_x) X(vram_read_y) X(vram_read_w) X(vram_read_h)
    X(vram_read_col) X(vram_read_row)
#undef X
    APPEND("%s", "\n");
#undef APPEND
}
int gpu_snapshot_read(const uint8_t *p, uint32_t len) {
    PstR r;
    if (len != gpu_snapshot_bytes()) return 0;
    pst_r_init(&r, p, len);
    if (!gpu_snap_parse(&r)) return 0;
    /* UI sidecars are host state, never restored from canonical VRAM. Require
     * a fresh scene fingerprint after loading a guest snapshot. */
    t3_retained_gameplay = 0;
    memset(&t3_loading_frame, 0, sizeof(t3_loading_frame));
    t3_force_reveal_count = 0;
    t3_force_background_active = 0;
    t3_selector_forget_frame();
    /* Sync renderer clip/scissor to restored GP0(E3/E4); vars alone leave GL
     * on a stale draw area after savestate load. */
    gr_set_draw_area((int)draw_area_left, (int)draw_area_top,
                     (int)draw_area_right, (int)draw_area_bottom);
    /* Host-owned reveal pixels are not in a guest savestate. Discard the
     * previous scene, including retained rows outside the restored draw area. */
    ws_note_display_base(display_area_x);
    ws_nw_sync_target();
    ws_clear_all_reveal_margins();
    for (int i = 0; i < ws_fb_n; i++)
        ws_fb_margin_frame[i] = UINT32_MAX;
    return 1;
}
uint16_t* gpu_get_vram_ptr(void){ return vram; }
uint32_t  gpu_get_vram_bytes(void){ return (uint32_t)sizeof(vram); }
