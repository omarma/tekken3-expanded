/* The mod's log: see tekken3_log.h for the line's form and the trace topics. */
#include "tekken3_log.h"

#include <ctype.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* The topics' names in TEKKEN3_TRACE, in the enum's order. */
static const char *const topic_names[TEKKEN3_TRACE_TOPICS] = {
    "accessories",
    "arcade-stages",
    "arcade-stages-order",
    "arcade-stages-perf",
    "bent-quads",
    "cine",
    "cine-floor",
    "cine-gte",
    "cine-near",
    "dr-camera",
    "dr-hands",
    "dr-reaction-end",
    "faces",
    "guest-load",
    "guest-why",
    "hand-probe",
    "hitspark",
    "juggle",
    "native",
    "round-music",
    "sound",
    "state",
    "stick",
    "tail",
    "throws",
    "wolf",
};

const char *tekken3_trace_name(enum tekken3_trace_topic topic)
{
    return (unsigned)topic < TEKKEN3_TRACE_TOPICS ? topic_names[topic] : NULL;
}

/* A topic's former variable, as each module read it before: set means on,
 * except TEKKEN3_ROUND_MUSIC_TRACE, where 0 means off. The names are written
 * out so that tools/env_inventory.py finds each read. */
static int alias_on(enum tekken3_trace_topic topic)
{
    const char *e;
    switch (topic) {
    case TEKKEN3_TRACE_ACCESSORIES:         return getenv("TEKKEN3_GUEST_ACC") != NULL;
    case TEKKEN3_TRACE_ARCADE_STAGES:       return getenv("TEKKEN3_ARCADE_STAGES_LOG") != NULL;
    case TEKKEN3_TRACE_ARCADE_STAGES_ORDER: return getenv("TEKKEN3_ARCADE_STAGES_ORDER") != NULL;
    case TEKKEN3_TRACE_ARCADE_STAGES_PERF:  return getenv("TEKKEN3_ARCADE_STAGES_PERF") != NULL;
    case TEKKEN3_TRACE_BENT_QUADS:          return 0;   /* no former variable */
    case TEKKEN3_TRACE_CINE:                return getenv("TEKKEN3_CINE_TRACE") != NULL;
    case TEKKEN3_TRACE_CINE_FLOOR:          return getenv("TEKKEN3_CINE_FLOOR_LOG") != NULL;
    case TEKKEN3_TRACE_CINE_GTE:            return getenv("TEKKEN3_CINE_GTE") != NULL;
    case TEKKEN3_TRACE_CINE_NEAR:           return getenv("TEKKEN3_CINE_NEAR_LOG") != NULL;
    case TEKKEN3_TRACE_DR_CAMERA:           return getenv("TEKKEN3_DR_CAMERA_TRACE") != NULL;
    case TEKKEN3_TRACE_DR_HANDS:            return getenv("TEKKEN3_DR_HAND_TRACE") != NULL;
    case TEKKEN3_TRACE_DR_REACTION_END:     return getenv("TEKKEN3_DR_REACTION_END_LOG") != NULL;
    case TEKKEN3_TRACE_FACES:               return getenv("TEKKEN3_FACE_TRACE") != NULL;
    case TEKKEN3_TRACE_GUEST_LOAD:          return getenv("TEKKEN3_GUEST_TRACE") != NULL;
    case TEKKEN3_TRACE_GUEST_WHY:           return getenv("TEKKEN3_GUEST_WHY") != NULL;
    case TEKKEN3_TRACE_HAND_PROBE:          return getenv("TEKKEN3_F32_HAND_PROBE") != NULL;
    case TEKKEN3_TRACE_HITSPARK:            return getenv("TEKKEN3_HIT_EFFECT_TRACE") != NULL;
    case TEKKEN3_TRACE_JUGGLE:              return getenv("TEKKEN3_TTT1_JUGGLE_LOG") != NULL;
    case TEKKEN3_TRACE_NATIVE:              return getenv("TEKKEN3_GUEST_NATIVE_LOG") != NULL;
    case TEKKEN3_TRACE_ROUND_MUSIC:
        e = getenv("TEKKEN3_ROUND_MUSIC_TRACE");
        return e && strcmp(e, "0") != 0;
    case TEKKEN3_TRACE_SOUND:               return getenv("TEKKEN3_TTT1_SOUND_LOG") != NULL;
    case TEKKEN3_TRACE_STATE:               return 0;   /* no former variable */
    case TEKKEN3_TRACE_STICK:               return getenv("TEKKEN3_STICK_LOG") != NULL;
    case TEKKEN3_TRACE_TAIL:                return getenv("TEKKEN3_TAIL_LOG") != NULL;
    case TEKKEN3_TRACE_THROWS:              return 0;   /* no former variable */
    case TEKKEN3_TRACE_WOLF:                return getenv("TEKKEN3_WOLF_TRACE") != NULL;
    case TEKKEN3_TRACE_TOPICS:              break;
    }
    return 0;
}

/* Same word, without case, '_' read as '-'. */
static int same_topic(const char *word, size_t length, const char *name)
{
    size_t i;
    for (i = 0; i < length; ++i) {
        char c = word[i] == '_' ? '-' : (char)tolower((unsigned char)word[i]);
        if (name[i] == '\0' || c != name[i]) return 0;
    }
    return name[length] == '\0';
}

static signed char topic_state[TEKKEN3_TRACE_TOPICS];
static int topics_read;

static void read_topics(void)
{
    const char *list = getenv("TEKKEN3_TRACE");
    int t;
    for (t = 0; t < TEKKEN3_TRACE_TOPICS; ++t)
        topic_state[t] = (signed char)alias_on((enum tekken3_trace_topic)t);
    while (list && *list) {
        size_t length;
        list += strspn(list, ", ;\t");
        length = strcspn(list, ", ;\t");
        if (length == 0) break;
        if (same_topic(list, length, "all")) {
            for (t = 0; t < TEKKEN3_TRACE_TOPICS; ++t) topic_state[t] = 1;
        } else {
            for (t = 0; t < TEKKEN3_TRACE_TOPICS; ++t)
                if (same_topic(list, length, topic_names[t])) topic_state[t] = 1;
        }
        list += length;
    }
    topics_read = 1;
}

int tekken3_trace_on(enum tekken3_trace_topic topic)
{
    if (!topics_read) read_topics();
    return (unsigned)topic < TEKKEN3_TRACE_TOPICS && topic_state[topic];
}

void tekken3_trace_reload(void)
{
    topics_read = 0;
}

void tekken3_log(enum tekken3_log_level level, const char *module, const char *format, ...)
{
    char small[1024];
    char *line = small;
    size_t size = sizeof small;
    const char *word = level == TEKKEN3_LOG_ERROR ? "ERROR: " : level == TEKKEN3_LOG_WARNING ? "WARNING: " : "";
    const char *colon = module && *module ? ": " : "";
    int head, body;
    va_list args;

    head = snprintf(line, size, "%s%s%s", word, module ? module : "", colon);
    if (head < 0) return;
    va_start(args, format);
    body = vsnprintf(line + head, size - (size_t)head, format, args);
    va_end(args);
    if (body < 0) return;
    if ((size_t)head + (size_t)body + 2 > size) {      /* a long line: the whole of it, from the heap */
        size = (size_t)head + (size_t)body + 2;
        line = malloc(size);
        if (!line) return;
        memcpy(line, small, (size_t)head);
        va_start(args, format);
        vsnprintf(line + head, size - (size_t)head, format, args);
        va_end(args);
    }
    while (body > 0 && line[head + body - 1] == '\n') --body;   /* one end of line, the log's */
    line[head + body] = '\n';
    line[head + body + 1] = '\0';
    fputs(line, stderr);
    fflush(stderr);
    if (line != small) free(line);
}
