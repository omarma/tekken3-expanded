#pragma once

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef void (*PSXModVBlankCallback)(void);
typedef void (*PSXModActivationCallback)(void);
struct CPUState;
typedef void (*PSXModFunctionEntryCallback)(struct CPUState* cpu,
                                            uint32_t address);

/*
 * Register a trusted, statically linked plugin implementation. Package
 * manifests select implementations by this stable id; archives never provide
 * native code or symbol names.
 */
int psx_mod_register_activation_plugin(const char* id,
                                       PSXModActivationCallback callback);
int psx_mod_register_vblank_plugin(const char* id,
                                   PSXModVBlankCallback callback);
int psx_mod_register_function_entry_plugin(
    const char* id, uint32_t address, PSXModFunctionEntryCallback callback);
/* Called only from generated functions explicitly listed by the game config. */
void psx_mod_function_entry(struct CPUState* cpu, uint32_t address);

/* Narrow guest services available to trusted plugin callbacks. */
int psx_mod_game_started(void);
uint8_t psx_mod_read_byte(uint32_t address);
void psx_mod_write_byte(uint32_t address, uint8_t value);
uint16_t psx_mod_read_half(uint32_t address);
void psx_mod_write_half(uint32_t address, uint16_t value);
uint32_t psx_mod_read_word(uint32_t address);
void psx_mod_write_word(uint32_t address, uint32_t value);
/*
 * Replace one guest instruction and route that address through the runtime's
 * executable-RAM path. Use this instead of psx_mod_write_word for code so a
 * restored save state cannot leave the compiled instruction stale.
 */
void psx_mod_write_code_word(uint32_t address, uint32_t value);

/*
 * Allocate opt-in enhancement memory from Expansion 1. Until the first
 * allocation, the region remains hardware-faithful open bus. The returned
 * KSEG0 address is accessible through normal generated guest loads.
 */
uint32_t psx_mod_alloc_guest_memory(uint32_t size, uint32_t alignment);

/*
 * Allocate guest memory that is also addressable by 24-bit GPU linked-list
 * tags. This is intended for opt-in enhanced primitive/ordering-table arenas;
 * without an allocation the aperture remains unmapped and DMA stays faithful.
 */
uint32_t psx_mod_alloc_gpu_dma_memory(uint32_t size, uint32_t alignment);

/*
 * Texture alias: 4bpp textured polygons and sprites that read texels
 * u0..u1 x v0..v1 of texture page `page` (GP0 texpage bits 0-4) through a CLUT
 * in x clut_x0..clut_x1, y clut_y0..clut_y1 (VRAM coordinates) read them from
 * page `dst_page` instead, v moved by dv. Lets a mod move a sheet the game
 * keeps where other data must go. on = 0 turns it off.
 */
void psx_mod_gpu_texture_alias(int on, unsigned page, unsigned u0, unsigned v0,
                               unsigned u1, unsigned v1, unsigned clut_x0,
                               unsigned clut_y0, unsigned clut_x1,
                               unsigned clut_y1, unsigned dst_page, int dv);

/*
 * Upper VRAM half, y 512..1023, as on Namco System 12 (1024 x 1024 VRAM).
 * Absent unless a plugin asks: call enable from its activation callback (it
 * allocates the CPU copy; the renderer makes its own on first use). Returns
 * 1 on success. Without it the GPU is the PS1's, 1024 x 512, y wrapping at
 * 512, with no memory and no savestate bytes added.
 *
 * upload: copy w x h halfwords (rows of w) to VRAM (x, y), y in 512..1023,
 * the rectangle wholly inside the half. Returns 0 if refused.
 *
 * source: the guest packet memory [address, address + size), allocated with
 * psx_mod_alloc_gpu_dma_memory, whose primitives may read the half when the
 * GPU walks them in a linked list (ordering table): texpage bit 11 adds 512
 * to the texture page y (polygons; sprites after such a GP0(E1h) or
 * polygon from that memory), CLUT bit 15 adds 512 to the CLUT y. These are
 * the System 12 GPU's bits; every other packet, the game's included, keeps
 * the PS1 meaning. Up to 8 ranges. Primitives never draw into the half.
 *
 * ready: 1 when enabled and the active renderer samples the half (software
 * and OpenGL do; Vulkan does not, and skips such primitives).
 */
int psx_mod_gpu_high_vram_enable(void);
int psx_mod_gpu_high_vram_upload(int x, int y, int w, int h,
                                 const uint16_t* pixels);
int psx_mod_gpu_high_vram_source(uint32_t address, uint32_t size);
int psx_mod_gpu_high_vram_ready(void);
/* For a mod's save states: the sources named so far as lo, hi pairs (at most
 * `room` pairs written; the count is returned), and a saved list given back. */
int psx_mod_gpu_high_vram_sources(uint32_t *pairs, int room);
void psx_mod_gpu_high_vram_set_sources(const uint32_t *pairs, int count);

/*
 * Finer copies of a sprite's texture, in the upper half. A variable-size
 * textured sprite (GP0 0x64-0x67) whose texture page (x, y, colour depth),
 * UV-and-CLUT word and size match a slot is drawn over the same screen
 * rectangle from the slot's hw x hh rectangle of 15-bit texels at (hx, hy),
 * hy in 512..1023, uploaded beforehand. Only while the renderer draws above
 * native resolution (gr_scale() > 1) and samples the half: at x1, or with
 * Vulkan, the game's sprite is drawn as it is.
 *
 * set: slot 0..511; page = texture page x | y << 4 | colour depth << 7 (the
 * texpage bits 0-4 and 7-8); uv = the sprite's word 2 (u | v << 8 | CLUT
 * << 16); w = 0 matches any width. Returns 0 if refused. clear: the slot matches nothing again.
 */
int  psx_mod_gpu_sprite_hd_set(unsigned slot, unsigned page, uint32_t uv,
                               unsigned w, unsigned h, unsigned hx, unsigned hy,
                               unsigned hw, unsigned hh);
void psx_mod_gpu_sprite_hd_clear(unsigned slot);
/* The same with a 4- or 8-bit copy (the depth of `page`): hw x hh texels
 * from halfword column hx (inside one texture page of the half), drawn with
 * the sprite's own CLUT; a slot matches the sprite whatever its CLUT (uv
 * bits 16-31 ignored). */
int  psx_mod_gpu_sprite_hd_set_indexed(unsigned slot, unsigned page, uint32_t uv,
                                       unsigned w, unsigned h, unsigned hx, unsigned hy,
                                       unsigned hw, unsigned hh);

/*
 * The same for textured polygons, by region: a textured polygon (GP0
 * 0x24-0x3F) whose texture page (x, y, colour depth) matches `page`, whose
 * CLUT is on row clut_y at a column in [clut_x0, clut_x1), and whose UVs all
 * lie in [u0, u0 + w] x [v0, v0 + h], is drawn from the hw x hh 15-bit texels
 * at (hx, hy), hy in 512..1023, its UVs scaled to them; its colours, shading
 * and blending stay the game's. The same conditions as the sprite slots
 * (above native resolution, a renderer that samples the half). Slots 0..7;
 * set returns 0 if refused.
 */
int  psx_mod_gpu_texture_hd_set(unsigned slot, unsigned page, unsigned clut_y,
                                unsigned clut_x0, unsigned clut_x1,
                                unsigned u0, unsigned v0, unsigned w, unsigned h,
                                unsigned hx, unsigned hy, unsigned hw, unsigned hh);
void psx_mod_gpu_texture_hd_clear(unsigned slot);

/*
 * The same for sprites and textured polygons, by region: a textured sprite
 * (GP0 0x64-0x7F) or polygon (0x24-0x3F) of texture page `page` (x, y,
 * colour depth) whose texels all lie in the w x h region at (u0, v0) is
 * drawn from the matching part of the region's hw x hh copy at (hx, hy), hy
 * in 512..1023, scaled: for sprites showing windows of an image, such as a
 * scrolling background's tiles, and polygons scaling a font's glyphs.
 * indexed: the copy is 4- or 8-bit (the page's depth) and drawn through the
 * primitive's own CLUT; else 15-bit. Sprites try the exact sprite slots
 * first. Slots 0..255; set returns 0 if refused.
 */
int  psx_mod_gpu_sprite_hd_region_set(unsigned slot, unsigned page, unsigned u0, unsigned v0,
                                      unsigned w, unsigned h, unsigned hx, unsigned hy,
                                      unsigned hw, unsigned hh, int indexed);
void psx_mod_gpu_sprite_hd_region_clear(unsigned slot);

/*
 * A mod's own audio player in save states (BS_SEC_MOD_AUDIO). bytes: the
 * size of its state now, 0 while it plays nothing (then no section is
 * written and the state file is the stock one); write fills that many bytes;
 * read restores them and returns 0 to reject the load. A state without the
 * section never calls read: the mod resets its player when the SPU's state
 * is read (spu_snapshot_read, applied before this section). One player.
 */
void psx_mod_audio_state_register(uint32_t (*bytes)(void),
                                  void (*write)(uint8_t* out),
                                  int (*read)(const uint8_t* in, uint32_t len));

/*
 * A mod's own variables in save states (BS_SEC_MOD_STATE): what its host
 * code holds about the game in progress, which the game's memory and the
 * mod's memory do not say. bytes: their size now, 0 for no section; write
 * fills that many bytes; read restores them, after every other section, and
 * returns 0 to reject the load. A state without the section calls read with
 * NULL and 0 once its other sections are applied. One mod.
 */
void psx_mod_state_register(uint32_t (*bytes)(void),
                            void (*write)(uint8_t* out),
                            int (*read)(const uint8_t* in, uint32_t len));

/* Current per-side widescreen reveal in native game pixels (zero at 4:3). */
int32_t psx_mod_widescreen_x_margin(void);

/*
 * Sub-pixel precision for packets a mod builds itself ([video]
 * geometry_correction / perspective_texturing, ENHANCEMENTS.md G1.13). A mod
 * that projects its own vertices (its own RTPS) calls psx_mod_precise_word
 * right after writing a vertex position word: `address` and `value` are the
 * word just written, x16 / y16 the screen position in 16.16 before rounding
 * (integer part equal to the word's 11-bit X and Y, or the word is left
 * uncorrected), z the depth (the GTE's SZ). The GPU uses it only while the
 * word still holds `value`. psx_mod_precision_wanted() is 0 when both options
 * are off: skip the work then. RAM and psx_mod_alloc_gpu_dma_memory only.
 */
int psx_mod_precision_wanted(void);
/* 1 when geometry correction is on, so sub-pixel positions are drawn. With
 * perspective texturing alone only depth is used: work that only adjusts
 * positions (snapping a vertex onto a neighbour's edge, say) can be skipped. */
int psx_mod_geometry_wanted(void);
void psx_mod_precise_word(uint32_t address, uint32_t value, int32_t x16,
                          int32_t y16, uint32_t z);

/*
 * Read the committed value of one of this package's declared options, as the
 * player left it in the launcher (or the manifest default when untouched).
 * Writes a NUL-terminated string into `out` and returns 1; returns 0 with
 * out[0] = '\0' when the plan is not committed, the ids do not resolve, or the
 * value does not fit — the caller then applies its own default rather than
 * treating an empty string as a selection.
 *
 * Why this exists: the manifest schema already carries typed, validated,
 * launcher-rendered, persisted options ([[option]] boolean/choice/integer), but
 * an activation callback takes no arguments and had no way to read them, so a
 * trusted plugin could only ever be an on/off switch. A parameterised feature
 * then had to be modelled as one feature per value — and `constraint` only
 * expresses ordered_integer WITHIN a feature, so those pseudo-features could
 * not even be made mutually exclusive. This closes that gap: one feature, one
 * option, the plugin reads what was chosen.
 *
 * Ids are passed explicitly because registration is by plugin id alone and the
 * callback carries no package/feature context.
 */
int psx_mod_option_value(const char* package_id, const char* feature_id,
                         const char* option_id, char* out, uint32_t out_size);

/*
 * Request a fixed host display aspect before renderer/window initialization.
 * Intended for activation callbacks that move a game's widescreen enhancement
 * out of generic Settings and into its mod catalog.
 */
int psx_mod_set_fixed_display_aspect(uint32_t numerator,
                                     uint32_t denominator);
/*
 * Request resize-driven widescreen, capped at the supplied maximum aspect.
 * The current fixed aspect continues to shape the initial game window, so a
 * plugin may select that first with psx_mod_set_fixed_display_aspect().
 */
int psx_mod_set_adaptive_display_aspect(uint32_t max_numerator,
                                        uint32_t max_denominator);
/*
 * Set the wall-clock cadence of simulated guest VBlanks. A value of zero
 * removes frontend pacing; 60 and higher request that many native guest
 * update opportunities per host second. This intentionally changes whole-
 * machine realtime speed and is for experimental game-owned frame-rate mods.
 */
int psx_mod_set_native_vblank_rate(uint32_t frames_per_second);

/*
 * Enable presentation-only frame interpolation while leaving guest VBlank,
 * game logic, timers, and audio at their stock cadence. The OpenGL presenter
 * blends between completed guest frames at the requested output rate.
 * A value of zero follows the measured host-display refresh rate.
 */
int psx_mod_set_frame_interpolation(uint32_t frames_per_second);
/*
 * Choose how the OpenGL presenter combines completed frames. Linear is the
 * legacy full-frame crossfade. Motion-adaptive retains interpolation for
 * small temporal changes but switches large changes cleanly to reduce the
 * double-image trails produced by moving objects.
 */
enum {
    PSX_MOD_FRAME_INTERPOLATION_LINEAR = 0,
    PSX_MOD_FRAME_INTERPOLATION_MOTION_ADAPTIVE = 1
};
int psx_mod_set_frame_interpolation_blend(uint32_t blend_mode);
int psx_mod_set_auto_skip_fmv(int enabled);

/*
 * Upper bounds for the two loading-speed knobs below. Both are generous on
 * purpose: games surface them to players as free-form integers, and neither
 * can corrupt guest state (see the notes on each setter). They exist to reject
 * nonsense, not to curate a list of "blessed" speeds.
 */
#define PSX_MOD_LOAD_ACCEL_MAX  1024u
#define PSX_MOD_DISC_SPEED_MAX  1024u

/*
 * Accelerate only the wall-clock pacing of sustained non-XA data loads while
 * preserving every guest VBlank, CD deadline, interrupt, and callback.
 * wall_clock_multiplier accepts 1..PSX_MOD_LOAD_ACCEL_MAX, or zero for
 * uncapped host speed (1 is a no-op, i.e. authentic pacing).
 * release_frames controls how many guest frames acceleration may remain active
 * after the load predicate clears; zero is the precise/speedrun-safe policy.
 */
int psx_mod_set_load_acceleration(uint32_t wall_clock_multiplier,
                                  uint32_t release_frames);

/*
 * Select guest-visible CD timing for a game-owned loading feature. divisor
 * divides the emulated sector delay, so it IS the speed multiplier: 1 is
 * authentic timing, higher is faster, up to PSX_MOD_DISC_SPEED_MAX. Zero
 * selects the bounded "instant" scheduler, and instant_max_per_frame (1..256)
 * applies only in that case. cdrom.c floors the divided delay at
 * CDROM_MIN_DELAY and leaves XA streaming at authentic timing, so no value
 * here can produce a zero-delay storm or speed up FMV audio. Unlike host load
 * acceleration this changes WHEN the guest receives CD interrupts and can
 * expose game timing bugs, which is why it is a separate, opt-in knob.
 */
int psx_mod_set_disc_speed(uint32_t divisor,
                           uint32_t instant_max_per_frame);

/*
 * Override one player's resolved controller presentation mode for this launch.
 * This is intentionally a trusted-plugin API, not a generic launcher setting:
 * games may hide Hybrid from their normal selector while offering it as an
 * explicit game-owned mod.
 */
enum {
    PSX_MOD_CONTROLLER_HYBRID = 0,
    PSX_MOD_CONTROLLER_ANALOG = 1,
    PSX_MOD_CONTROLLER_DIGITAL = 2
};
int psx_mod_set_controller_mode_override(uint32_t player,
                                         uint32_t controller_mode);

/*
 * Register a C plugin before main() on the compilers supported by the runtime.
 * The registry itself uses function-local initialization, so constructor order
 * between game sources and the framework is safe.
 */
#if defined(_MSC_VER)
#pragma section(".CRT$XCU", read)
#define PSX_MOD_CONSTRUCTOR(name)                                           \
    static void __cdecl name(void);                                        \
    __declspec(allocate(".CRT$XCU"))                                       \
    static void (__cdecl* name##_constructor)(void) = name;                \
    static void __cdecl name(void)
#elif defined(__GNUC__) || defined(__clang__)
#define PSX_MOD_CONSTRUCTOR(name)                                           \
    static void name(void) __attribute__((constructor));                    \
    static void name(void)
#else
#error "PSX mod plugin registration needs a supported constructor mechanism"
#endif

#ifdef __cplusplus
}
#endif
