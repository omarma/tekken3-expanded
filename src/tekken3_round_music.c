/* The fight's music follows the rounds, as on Tekken 3's arcade board (F42, GH#248).
 *
 * The board asks for a stage's piece once per match. When a later round asks
 * for the same piece, 0x8019EED4 does not start it again: it raises a counter
 * (0x8021F0DC: 1 at round 2, 2 at round 3, 3 at round 4, then 2, 3, 2...) and
 * writes it to the sound driver's register 0xE0 (0x1F0803C0). The driver
 * (measured on the C352 in MAME) goes on to that level's part of the piece at
 * the next step of its grid, from the part's first step: level 1 is a denser
 * part, level 2 the deciding rounds' arrangement, level 3 level 1's part
 * again, and 2 again starts level 2's part over: from the fourth round of the
 * piece on, its second and third parts take turns (measured on the C352 notes
 * of the twelve pieces, 2026-12-11: GH#281). Each part loops on a whole number of
 * steps; the step is a bar of the piece. A part's first step is an entry,
 * played once, unlike the loop that follows (0x1C's level 1: a stop-time
 * break; most parts: a bar where some of the old part's tracks play on, each
 * switching at its own next marker, a bar or two later). Measured on the
 * C352 and the board's sound (2026-11-21): no fade, no wait for a phrase;
 * the old notes ring out under the new part.
 *
 * The PS1 plays each piece from one XA track, start to end, whatever the
 * round. Its ARCADE tracks (BGM SELECT) are the board's piece recorded
 * through its levels: level 0 from the start, level 1's part from a step of
 * level 0, level 2's from a step of level 1. pieces[] gives, per XA track,
 * that grid in samples of the track (37800 Hz, 2016 per stream sector, the
 * stream's sectors 8 disc sectors apart): where step 0 begins, the step's
 * length (the XA tracks run about 0.5 % slower than the board), the first
 * step of levels 1 and 2, and each level's loop (first step, steps), the
 * board's loops found again in the track; where the track's part ends before
 * the loop does, a jump back to the step whose notes on the board best match
 * the ones that would follow. Level 3 is level 1's part: the fourth, sixth
 * and eighth rounds of the piece go back to it, from its first step (the
 * track's entry into it, recorded from level 0), and the fifth, seventh and
 * ninth to level 2's, as on the board. The board's grid is the score's
 * own markers: on two pieces (0x1B's opening, a few steps of 0x1D's level 0)
 * some of them fall off the steps; the steps are used there.
 *
 * The XA tracks hold that entry: a part's first step is the board's own
 * change of level, recorded (its sound matches the board's, the break's
 * rests included), so a change of level lands there and the old part fades
 * out under it in 40 ms, the closest to the board (longer fades measured
 * further from it).
 *
 * The REMIXED tracks (BGM SELECT's console version) are the same to this
 * code: pieces[] gives them a grid of bars, measured on the track's beats,
 * and three parts cut at the track's own section changes (the board has no
 * such parts for them: a 2026-11-20 design choice), so a later round goes on
 * at the next bar with a louder section of the same piece. A section's
 * downbeat has no entry of its own: a change of level lands `lead` bars
 * before it, on the bar the track leads into the section with, as the
 * board's change lands on its part's entry step (2026-11-21); the part's
 * loop goes back to the section itself. Off since 2026-11-21 unless
 * TEKKEN3_REMIXED_ROUND_MUSIC=1 (judged in game: not good enough yet; a
 * REMIXED track plays start to end, as on the PS1): only the ARCADE tracks
 * follow the rounds.
 *
 * Every frame, from the read head of the XA stream (0x800A05D8 +0x38: the
 * track's first sector) and the round (round_no, 0x80095484, raised by
 * round_start, counted from the round music_play started the piece at), it
 * arms the CD drive's next splice (cdrom_xa_splice_set): at the next step, to
 * the start of the wanted level's part (less its lead) when it differs from
 * the part playing,
 * otherwise at the end of the part's loop, to its start. The drive jumps there
 * sample-exact, without the seek of a new read (the PS1's gap), the old
 * part's sound fading out under the new one for 40 ms. The game itself never
 * sees it: the stream's start and end stay the track's.
 *
 * TEKKEN3_ROUND_MUSIC=0: the game's music as before (benches).
 * TEKKEN3_REMIXED_ROUND_MUSIC=1: the REMIXED tracks follow the rounds too. */
#include "cdrom.h"
#include "cpu_state.h"
#include "mod_plugins.h"
#include "tekken3_game.h"
#include "tekken3_round_music.h"
#include "tekken3_state.h"
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "Round music"
#include "tekken3_log.h"

enum { TRACKS = 0x80024d78u };
enum { CUR_FILE = 0x20, START = 0x38, END = 0x3c, TRACK = 0x48,   /* in TEKKEN3_MUSIC_STREAM */
       RESUME_POS = 0x54, RESUME_TRACK = 0x58,   /* the sector and the piece music_stop(1) kept to go on from */
       TRACK_SIZE = 12,
       SECTOR_FRAMES = 2016, STREAM_STRIDE = 8,
       REMIXED_FIRST = 21,           /* XA tracks from here on are BGM SELECT's REMIXED ones */
       LEAD = 3 * SECTOR_FRAMES };   /* a splice is armed at least 3 stream sectors ahead of the head */

typedef struct { uint16_t first, steps; } Loop;
typedef struct {
    uint8_t xa;
    double x0, step;      /* step m begins at sample x0 + m * step of the track */
    uint16_t part[3];     /* first step of levels 0, 1, 2 */
    Loop loop[3];
    uint8_t lead;         /* steps before a part's first that a change of level lands on */
} Piece;

static const Piece pieces[] = {
#include "tekken3_round_music_data.inc"
};

/* The XA track playing, from the stream's start and end in its file: tracks on other
 * channels of the same file can start at the same sector (eight REMIXED ones at 0), never
 * with the same end. */
static const Piece *find(uint32_t track_start, uint32_t track_end) {
    static int remixed = -1;
    if (remixed < 0) { const char *e = getenv("TEKKEN3_REMIXED_ROUND_MUSIC"); remixed = e && !strcmp(e, "1"); }
    for (size_t i = 0; i < sizeof pieces / sizeof *pieces; i++)
        if ((remixed || pieces[i].xa < REMIXED_FIRST) &&
            psx_mod_read_word(TRACKS + pieces[i].xa * TRACK_SIZE) == track_start &&
            psx_mod_read_word(TRACKS + pieces[i].xa * TRACK_SIZE + 4) == track_end)
            return &pieces[i];
    return NULL;
}

static int enabled(void) {
    static int on = -1;
    if (on < 0) { const char *e = getenv("TEKKEN3_ROUND_MUSIC"); on = !(e && !strcmp(e, "0")); }
    return on;
}

static int trace(void) {
    static int on = -1;
    if (on < 0) on = tekken3_trace_on(TEKKEN3_TRACE_ROUND_MUSIC);
    return on;
}

static int bcd(uint8_t v) { return (v >> 4) * 10 + (v & 15); }

/* DsPosToInt of the file being played (the stream's +0x20, minute, second, sector in BCD). */
static int32_t file_base(void) {
    return (bcd(psx_mod_read_byte(TEKKEN3_MUSIC_STREAM + CUR_FILE)) * 60 + bcd(psx_mod_read_byte(TEKKEN3_MUSIC_STREAM + CUR_FILE + 1))) * 75 +
           bcd(psx_mod_read_byte(TEKKEN3_MUSIC_STREAM + CUR_FILE + 2)) - 150;
}

static int32_t first_round = 1;   /* the round the game started the piece at */

/* music_play (0x8006AE14, tekken3_bgm_select.c's wrapper, every entry of its slices: the first
 * is the call): a piece started, not asked for again while it plays, counts its rounds from
 * there, as the board's counter does from the piece's first request. A piece the game stopped
 * to load a fighter's moves between two rounds (round_start, Mokujin's draw: music_stop(1)) is
 * not started: music_play goes on from the sector it stopped at, on its own test, read here
 * before it runs, and the piece keeps its count (the board loads nothing and goes on counting). */
void tekken3_round_music_call(CPUState *cpu) {
    if (cpu->pc != 0 && cpu->pc != 0x8006ae14) return;
    const int32_t n = (int32_t)cpu->gpr[4];
    const int resumed = n > 0 && (int32_t)psx_mod_read_word(TEKKEN3_MUSIC_STREAM + RESUME_TRACK) == n &&
                        (int32_t)psx_mod_read_word(TEKKEN3_MUSIC_STREAM + RESUME_POS) > 0;
    if (cpu->gpr[5] == 0 && !resumed && psx_mod_read_half(TEKKEN3_MUSIC_STREAM + TRACK) != (cpu->gpr[4] & 0xffff))
        first_round = (int32_t)psx_mod_read_word(TEKKEN3_ROUND_NO);
}

/* The board's counter at this round (0x8021F0DC): the rounds since the piece's first, up to
 * 3, then 2, 3, 2... (0x8019EED4: past 3 it goes back to 2). -1 out of a fight. */
static int board_level(int32_t round) {
    if (psx_mod_read_half(TEKKEN3_SCREEN) != TEKKEN3_SCREEN_FIGHT) return -1;
    if (round < first_round || first_round < 1) first_round = 1;   /* a save state of an earlier fight */
    const int32_t n = round - first_round;
    return n <= 0 ? 0 : n <= 2 ? (int)n : (n & 1) ? 3 : 2;
}

/* The part the board plays at that level: level 3 is level 1's part. */
static int part_of(int board) { return board == 3 ? 1 : board; }

/* For the TTT stages' pieces (tekken3_ttt_music.c, which mutes T3's XA and plays its own):
 * the level at this round, 0 to 2 (the board's level 3 is given as 2: those pieces' parts
 * are a design choice of their own, and go on with level 2's past the third round), -1 out
 * of a fight or with TEKKEN3_ROUND_MUSIC=0, and in *rounds the round counted from the one
 * the piece started at (0, 1, 2...). */
int tekken3_round_music_level(int32_t *rounds) {
    if (!enabled()) return -1;
    const int32_t round = (int32_t)psx_mod_read_word(TEKKEN3_ROUND_NO);
    const int level = board_level(round);
    if (rounds) *rounds = round - first_round;
    return level == 3 ? 2 : level;
}

static struct { int on, at_lba, at_frame, delta, to_frame, at, to, from_level, to_level, restart; unsigned fired;
                const Piece *piece; } armed;
static int32_t last_round = -1;
static int restart;     /* level 2's part to start over: the board's counter back from 3 to 2 with
                           the head still in level 2's part (level 1's was never reached) */
static int entering = -1; /* the level whose lead-in the head is in (a change landed there), -1: none */

static void disarm(void) {
    if (armed.on) cdrom_xa_splice_clear();
    armed.on = 0;
}

/* Every frame (tekken3_bgm_select_tick). */
void tekken3_round_music_tick(void) {
    if (!enabled()) return;
    if (armed.on && cdrom_xa_splice_count() != armed.fired) {
        LOG_INFO("spliced at step %d to step %d (level %d to %d)", armed.at, armed.to,
                armed.from_level, armed.to_level);
        if (armed.restart) restart = 0;
        if (armed.from_level != armed.to_level || armed.restart) entering = armed.to_level;
        armed.on = 0;
    }
    const int32_t round = (int32_t)psx_mod_read_word(TEKKEN3_ROUND_NO);
    if (round != last_round) {
        if (psx_mod_read_half(TEKKEN3_SCREEN) == TEKKEN3_SCREEN_FIGHT && round == last_round + 1 && round - first_round >= 4 &&
            !((round - first_round) & 1))
            restart = 1;
        last_round = round;
    }
    int head = cdrom_xa_read_lba();
    unsigned piece = psx_mod_read_half(TEKKEN3_MUSIC_STREAM + TRACK);
    if (head < 0 || piece >= 64) { disarm(); restart = 0; entering = -1; return; }
    int32_t start = (int32_t)psx_mod_read_word(TEKKEN3_MUSIC_STREAM + START), end = (int32_t)psx_mod_read_word(TEKKEN3_MUSIC_STREAM + END);
    const Piece *p = find((uint32_t)(start - file_base()), (uint32_t)(end - file_base()));
    if (!p || head < start || head >= end) { disarm(); restart = 0; entering = -1; return; }
    /* the track's sample the stream has been decoded up to (the head reads the stream's sector
     * after it, within 8 disc sectors), and the step it is in */
    const double now = (double)((head - start + STREAM_STRIDE - 1) / STREAM_STRIDE) * SECTOR_FRAMES;
    const double m_head = (now - p->x0) / p->step, m_now = (now + LEAD - p->x0) / p->step;
    int level = m_head < p->part[1] ? 0 : m_head < p->part[2] ? 1 : 2;
    /* a level's loop, armed and not spliced yet, keeps the head in that level: where the loop
     * ends on the next part's first step, the head is read past that step's sector a frame
     * before the drive splices there, and the loop would be given up for a change of level */
    if (armed.on && armed.piece == p && cdrom_xa_splice_armed() && armed.from_level == armed.to_level &&
        !armed.restart && level > armed.from_level)
        level = armed.from_level;
    /* in the lead-in a change landed on, the level is the one it leads into */
    if (entering > level && m_head >= p->part[entering] - p->lead) level = entering;
    else if (entering != level) entering = -1;
    const int board = board_level(round);
    int want = part_of(board);
    /* out of a fight, and under the level playing (a save state loaded, its rounds counted from
     * another fight's): the part playing goes on. A piece goes back a part only from level 2's
     * to level 1's, at the board's level 3. */
    if (want < level && !(board == 3 && level == 2)) want = level;
    /* the board's 2 after 3 starts level 2's part over when the head is in it; from level 1's
     * part it is a change of level */
    if (level != 2) restart = 0;
    const Loop *l = &p->loop[level];
    const int again = restart && level == 2 && want == 2;
    const int change = want != level || again;
    const int to = change ? p->part[want] - p->lead : l->first;
    /* the splice armed, not reached yet, is kept (chosen again from the head, the next step
     * would move on as the head nears it) */
    if (armed.on && cdrom_xa_splice_armed() && armed.to == to && armed.from_level == level &&
        armed.to_level == want && armed.restart == again)
        return;
    int at;
    if (change) {
        at = (int)ceil(m_now);
    } else {
        /* the loop's next end after the head (past its end, the recorded part repeats the loop) */
        int k = (int)ceil((m_now - l->first) / l->steps);
        if (k < 1) k = 1;
        at = l->first + k * l->steps;
    }
    /* never to a sample before the track's first (a step 0 measured just under 0, a lead before it) */
    const long s_at = lround(p->x0 + at * p->step), s_to = lround(fmax(p->x0 + to * p->step, 0.0));
    const int at_lba = start + (int)(s_at / SECTOR_FRAMES) * STREAM_STRIDE, at_frame = (int)(s_at % SECTOR_FRAMES);
    const int delta = (int)(s_to / SECTOR_FRAMES - s_at / SECTOR_FRAMES) * STREAM_STRIDE, to_frame = (int)(s_to % SECTOR_FRAMES);
    if (change && !(armed.on && armed.to_level == want && armed.restart == again))
        LOG_INFO("XA track %u, round %d: level %d to %d at step %d", p->xa, (int)round, level, want, at);
    if (trace())
        LOG_TRACE(TEKKEN3_TRACE_ROUND_MUSIC, "head %d start %d level %d want %d: splice at step %d (lba %d frame %d) to step %d (delta %d frame %d)",
                head, (int)start, level, want, at, at_lba, at_frame, to, delta, to_frame);
    cdrom_xa_splice_set(at_lba, at_frame, delta, to_frame);
    armed.on = 1; armed.at_lba = at_lba; armed.at_frame = at_frame; armed.delta = delta; armed.to_frame = to_frame;
    armed.at = at; armed.to = to; armed.from_level = level; armed.to_level = want; armed.restart = again;
    armed.fired = cdrom_xa_splice_count(); armed.piece = p;
}
/* The splice armed is the drive's for the fight this launch was in: none after a load, the next
 * frame arms the loaded fight's. */
static void after_state_load(Tekken3StateLoad load) { (void)load; disarm(); }
/* What this module keeps in save states (tekken3_state.h). */
PSX_MOD_CONSTRUCTOR(keep_in_states) {
    tekken3_state_after(after_state_load);
    TEKKEN3_KEEP(round_music,first_round); TEKKEN3_KEEP(round_music,last_round);
    TEKKEN3_KEEP(round_music,restart); TEKKEN3_KEEP(round_music,entering);
}
