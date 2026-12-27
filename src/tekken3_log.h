/* The mod's log (src/tekken3_log.c): one line per event on stderr, beside
 * the runtime's own lines.
 *
 *     <Module>: <message>                 an information, or a trace line
 *     WARNING: <Module>: <message>        a fallback: something optional is
 *                                         missing, the game's own version runs
 *     ERROR: <Module>: <message>          a feature broken: a package refused
 *                                         or damaged, memory, a write that failed
 *
 * The module is the feature a player or the docs know ("Cine props", "TTT1
 * models"); a fighter's name goes in the message, after it. No time stamp:
 * the tests and benches read the lines from their start.
 *
 * Information, warnings and errors are always written. A trace line is
 * written only when its topic is on: TEKKEN3_TRACE names the topics, with
 * commas or spaces between them, or says "all"; each topic's former variable
 * (TEKKEN3_WOLF_TRACE, TEKKEN3_TTT1_SOUND_LOG...) still turns it on. The
 * variables are read once: a topic that is off costs one load per call site.
 *
 * In each file, once, before the calls:
 *
 *     #define LOG_MODULE "Cine props"
 *     #include "tekken3_log.h"
 *
 *     LOG_INFO("%u props for %s", n, name);
 *     LOG_TRACE(TEKKEN3_TRACE_CINE, "step %d", step);
 *
 * The message has no module and no final newline: the log adds both, and
 * flushes stderr after each line, so a crash loses nothing. */
#ifndef TEKKEN3_LOG_H
#define TEKKEN3_LOG_H

enum tekken3_log_level {
    TEKKEN3_LOG_ERROR,
    TEKKEN3_LOG_WARNING,
    TEKKEN3_LOG_INFO,
    TEKKEN3_LOG_TRACE,
};

/* The trace topics. Their names in TEKKEN3_TRACE and their former variables
 * are in tekken3_log.c (tekken3_trace_name, alias_on). */
enum tekken3_trace_topic {
    TEKKEN3_TRACE_ACCESSORIES,          /* accessory bones redirected, each frame */
    TEKKEN3_TRACE_ARCADE_STAGES,        /* the arcade stages' counts every 120 frames, lightning, light */
    TEKKEN3_TRACE_ARCADE_STAGES_ORDER,  /* the game's packets drawn over an arcade stage */
    TEKKEN3_TRACE_ARCADE_STAGES_PERF,   /* the arcade stages' time per frame */
    TEKKEN3_TRACE_BENT_QUADS,           /* each half of a dropped quad put back in a fighter */
    TEKKEN3_TRACE_CINE,                 /* the cinematic engine's script steps */
    TEKKEN3_TRACE_CINE_FLOOR,           /* a cinematic's floor */
    TEKKEN3_TRACE_CINE_GTE,             /* a cinematic's projection every 60 frames */
    TEKKEN3_TRACE_CINE_NEAR,            /* a cinematic's near plane */
    TEKKEN3_TRACE_DR_CAMERA,            /* the steps of a DR throw's camera */
    TEKKEN3_TRACE_DR_HANDS,             /* the DR hands, one line per hand and frame */
    TEKKEN3_TRACE_DR_REACTION_END,      /* the turn at the end of a DR reaction */
    TEKKEN3_TRACE_FACES,                /* a TTT1 model's face picture changing */
    TEKKEN3_TRACE_GUEST_LOAD,           /* the "TRACE|" lines of a guest's load, compared by a tool */
    TEKKEN3_TRACE_GUEST_WHY,            /* why a guest's tables do not load */
    TEKKEN3_TRACE_HAND_PROBE,           /* a native's hands, poses and faces on its TTT1 model */
    TEKKEN3_TRACE_HITSPARK,             /* each frame of a strong hit's effect */
    TEKKEN3_TRACE_JUGGLE,               /* the juggle reaction picked for a TTT1 move */
    TEKKEN3_TRACE_NATIVE,               /* the TTT1 renderer's native draws */
    TEKKEN3_TRACE_ROUND_MUSIC,          /* the round music's arming and splices */
    TEKKEN3_TRACE_SOUND,                /* each TTT1 sound and cry asked for */
    TEKKEN3_TRACE_STATE,                /* the variables of the mod a loaded save state changes */
    TEKKEN3_TRACE_STICK,                /* Tetsujin's weapon */
    TEKKEN3_TRACE_TAIL,                 /* Tetsujin's tail every N frames */
    TEKKEN3_TRACE_THROWS,               /* a TTT1 throw's damage parts and the frame it KOs on */
    TEKKEN3_TRACE_WOLF,                 /* Unknown's wolf every 120 frames */
    TEKKEN3_TRACE_TOPICS
};

void tekken3_log(enum tekken3_log_level level, const char *module, const char *format, ...)
#if defined(__GNUC__) || defined(__clang__)
    __attribute__((format(printf, 3, 4)))
#endif
    ;

/* 1 when the topic is on, else 0. */
int tekken3_trace_on(enum tekken3_trace_topic topic);

/* A topic's name in TEKKEN3_TRACE ("wolf", "cine-floor"), NULL past the last. */
const char *tekken3_trace_name(enum tekken3_trace_topic topic);

/* Reads the variables again (the unit test changes them between its cases). */
void tekken3_trace_reload(void);

#define LOG_ERROR(...)   tekken3_log(TEKKEN3_LOG_ERROR, LOG_MODULE, __VA_ARGS__)
#define LOG_WARNING(...) tekken3_log(TEKKEN3_LOG_WARNING, LOG_MODULE, __VA_ARGS__)
#define LOG_INFO(...)    tekken3_log(TEKKEN3_LOG_INFO, LOG_MODULE, __VA_ARGS__)
#define LOG_TRACE(topic, ...) \
    do { if (tekken3_trace_on(topic)) tekken3_log(TEKKEN3_LOG_TRACE, LOG_MODULE, __VA_ARGS__); } while (0)

/* A line of another module, in a file that writes for several:
 * LOG_AS(WARNING, "DR characters", "...", ...), LOG_TRACE_AS(TEKKEN3_TRACE_SOUND, "TTT1 sounds", "...", ...). */
#define LOG_AS(level, module, ...) tekken3_log(TEKKEN3_LOG_##level, module, __VA_ARGS__)
#define LOG_TRACE_AS(topic, module, ...) \
    do { if (tekken3_trace_on(topic)) tekken3_log(TEKKEN3_LOG_TRACE, module, __VA_ARGS__); } while (0)

#endif
