/* The mod's own variables in save states (tekken3_state.h).
 *
 * One section of the state file (BS_SEC_MOD_STATE), written after the mod's
 * memory: a header, then each kept variable as its name, its size and its
 * bytes. Bytes are the host's own (the state files are not exchanged between
 * byte orders: their mod memory holds host-order words already).
 */
#include "tekken3_state.h"
#include "mod_memory.h"
#include "mod_plugins.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define LOG_MODULE "Save states"
#include "tekken3_log.h"

enum { MAGIC = 0x54533354u /* "T3ST" */, VERSION = 1, MAX_KEPT = 2048, MAX_AFTER = 64, MAX_STALE = 64, SOURCES = 8,
       HEADER = 36 + SOURCES * 8 };

typedef enum { PLAIN, BLOCK, HEAP, FROM_FILE } Kind;
typedef struct {
    const char *name;
    void *data;
    unsigned char *first;   /* its bytes when it registered */
    unsigned bytes;
    unsigned char kind, seen;
    uint32_t before;        /* a block's address before the load */
    void *heap_before;      /* a host buffer's pointer before the load */
    const uint32_t *count;  /* a host buffer: how many elements, of `each` bytes */
    unsigned each;
    Tekken3StateFile file;  /* FROM_FILE: the file the buffer was read from */
    const void *context;
} Kept;
static Kept kept[MAX_KEPT];
static unsigned kept_count;
/* The last load's variables that no module had registered yet (a function's own variable
 * registers when the function first runs): given when they register. */
static struct { char *name; unsigned char *bytes; unsigned length; } *later;
static unsigned later_count;
static void (*after_load[MAX_AFTER])(Tekken3StateLoad);
static unsigned after_count;
static unsigned *stale[MAX_STALE];
static unsigned stale_count;
static unsigned loads;
static uint64_t launch;

static uint64_t this_launch(void) {
    if (!launch) {
        /* Told apart from another launch's, not secret: the clock and an address. */
        launch = (uint64_t)time(NULL) * 0x9E3779B97F4A7C15ull ^ (uint64_t)clock() << 32 ^ (uintptr_t)&launch;
        if (!launch) launch = 1;
    }
    return launch;
}

/* The section being written, built whole before its length is asked for. */
typedef struct { uint8_t *bytes; size_t length, room; int failed; } Out;
static Out built;

static void put(Out *o, const void *bytes, size_t length) {
    if (o->failed) return;
    if (o->length + length > o->room) {
        size_t room = (o->length + length) * 2 + 4096;
        uint8_t *grown = (uint8_t *)realloc(o->bytes, room);
        if (!grown) { o->failed = 1; return; }
        o->bytes = grown; o->room = room;
    }
    if (length) memcpy(o->bytes + o->length, bytes, length);
    o->length += length;
}
static void put32(Out *o, uint32_t v) { put(o, &v, 4); }

/* A file's bytes (NULL: not there, or not `length` long) and a sum that tells another file apart. */
static uint8_t *file_bytes(const Kept *k, uint32_t length, uint32_t *sum) {
    char path[4096];
    uint8_t *bytes;
    FILE *f;
    uint32_t mix = 0x9E3779B9u;
    if (!k->file || !k->file(k->context, path, sizeof path) || !(f = fopen(path, "rb"))) return NULL;
    bytes = (uint8_t *)malloc(length ? length : 1);
    if (!bytes || fread(bytes, 1, length, f) != length || fgetc(f) != EOF) { free(bytes); bytes = NULL; }
    fclose(f);
    if (!bytes) return NULL;
    for (uint32_t i = 0; i + 4 <= length; i += 4) {
        uint32_t w;
        memcpy(&w, bytes + i, 4);
        mix = (mix << 5 | mix >> 27) ^ w;
    }
    *sum = mix;
    return bytes;
}

/* A host buffer read from a file and changed in places: 1, the length, the file's sum, then the runs
 * that differ (offset, length, bytes; an offset of 0xFFFFFFFF ends them). Without its file: 0, then
 * the buffer whole. */
static void put_from_file(Out *o, const Kept *k, const uint8_t *now, uint32_t length) {
    uint32_t sum = 0;
    uint8_t *file = file_bytes(k, length, &sum);
    if (!file) { put32(o, 0); put(o, now, length); return; }
    put32(o, 1); put32(o, length); put32(o, sum);
    for (uint32_t i = 0; i < length;) {
        uint32_t end, same = 0;
        if (file[i] == now[i]) { i++; continue; }
        for (end = i + 1; end < length && same < 16; end++) same = file[end] == now[end] ? same + 1 : 0;
        end -= same;
        put32(o, i); put32(o, end - i); put(o, now + i, end - i);
        i = end;
    }
    put32(o, 0xFFFFFFFFu);
    free(file);
}

/* The buffer of a FROM_FILE entry, from what put_from_file wrote; NULL when its file is no longer
 * the one the state was saved with. */
static uint8_t *take_from_file(const Kept *k, const uint8_t *in, uint32_t bytes) {
    uint32_t mode, length, sum, now = 0;
    uint8_t *buffer;
    const uint8_t *p = in + 12, *end = in + bytes;
    if (bytes < 4) return NULL;
    memcpy(&mode, in, 4);
    if (!mode) {
        if (bytes == 4 || !(buffer = (uint8_t *)malloc(bytes - 4))) return NULL;
        memcpy(buffer, in + 4, bytes - 4);
        return buffer;
    }
    if (bytes < 16) return NULL;
    memcpy(&length, in + 4, 4); memcpy(&sum, in + 8, 4);
    buffer = file_bytes(k, length, &now);
    if (!buffer || now != sum) {
        LOG_WARNING("%s cannot come back, its file is not the one the state was saved with", k->name);
        free(buffer);
        return NULL;
    }
    for (;;) {
        uint32_t at, run;
        if (end - p < 4) break;
        memcpy(&at, p, 4); p += 4;
        if (at == 0xFFFFFFFFu) return buffer;
        if (end - p < 4) break;
        memcpy(&run, p, 4); p += 4;
        if (at > length || run > length - at || (uint32_t)(end - p) < run) break;
        memcpy(buffer + at, p, run); p += run;
    }
    free(buffer);
    return NULL;
}

/* Header: magic, version, the launch (8 bytes), the count, the allocated
 * lengths of the mod's memory and of its GPU aperture, a spare word, then the
 * packet memory allowed to read the upper VRAM half (a count, SOURCES pairs).
 * Then each entry: its name's length (2 bytes), its name, its length, its bytes
 * (a host buffer: its bytes, none when null). */
static void build(Out *o) {
    uint64_t id = this_launch();
    uint32_t used[2] = {0, 0}, pairs[2 * SOURCES] = {0};
    o->length = 0; o->failed = 0;
    psx_mod_memory_region(0, &used[0]); psx_mod_memory_region(1, &used[1]);
    put32(o, MAGIC); put32(o, VERSION);
    put(o, &id, 8);
    put32(o, kept_count); put32(o, used[0]); put32(o, used[1]); put32(o, 0);
    put32(o, (uint32_t)psx_mod_gpu_high_vram_sources(pairs, SOURCES));
    put(o, pairs, sizeof pairs);
    for (unsigned i = 0; i < kept_count; i++) {
        const Kept *k = &kept[i];
        uint16_t length = (uint16_t)strlen(k->name);
        const void *bytes = k->data;
        uint32_t count = k->bytes;
        size_t at;
        if (k->kind == HEAP || k->kind == FROM_FILE) {
            bytes = *(void **)k->data;
            count = bytes && k->count ? *k->count * k->each : 0;
        }
        put(o, &length, 2); put(o, k->name, length);
        at = o->length;
        put32(o, count);
        if (k->kind == FROM_FILE && count) {
            uint32_t written;
            put_from_file(o, k, (const uint8_t *)bytes, count);
            written = (uint32_t)(o->length - at - 4);
            if (!o->failed) memcpy(o->bytes + at, &written, 4);
        } else {
            put(o, bytes, count);
        }
    }
}

/* The runtime asks for the length, then for the bytes: built at the first, given at the second. */
static uint32_t state_bytes(void) {
    build(&built);
    return built.failed ? 0 : (uint32_t)built.length;
}

static void state_write(uint8_t *out) {
    if (!built.failed) memcpy(out, built.bytes, built.length);
    free(built.bytes);
    built.bytes = NULL; built.length = built.room = 0;
}

static void forget_later(void) {
    for (unsigned i = 0; i < later_count; i++) { free(later[i].name); free(later[i].bytes); }
    free(later); later = NULL; later_count = 0;
}

static void keep_for_later(const uint8_t *name, unsigned length, const uint8_t *bytes, uint32_t count) {
    void *grown = realloc(later, (later_count + 1) * sizeof *later);
    if (!grown) return;
    later = grown;
    later[later_count].name = (char *)malloc(length + 1);
    later[later_count].bytes = (unsigned char *)malloc(count ? count : 1);
    if (!later[later_count].name || !later[later_count].bytes) {
        free(later[later_count].name); free(later[later_count].bytes); return;
    }
    memcpy(later[later_count].name, name, length); later[later_count].name[length] = 0;
    memcpy(later[later_count].bytes, bytes, count); later[later_count].length = count;
    later_count++;
}

static int find(const uint8_t *name, unsigned length) {
    for (unsigned i = 0; i < kept_count; i++)
        if (strlen(kept[i].name) == length && !memcmp(kept[i].name, name, length)) return (int)i;
    return -1;
}

/* A block this launch allocated beyond what the state restored: still its own. */
static int beyond(uint32_t address, const uint32_t used[2]) {
    uint32_t a = address & 0x1FFFFFFFu;
    if (a >= (PSX_MOD_GUEST_MEMORY_BASE & 0x1FFFFFFFu) &&
        a < (PSX_MOD_GUEST_MEMORY_BASE & 0x1FFFFFFFu) + PSX_MOD_GUEST_MEMORY_SIZE)
        return a - (PSX_MOD_GUEST_MEMORY_BASE & 0x1FFFFFFFu) >= used[0];
    if (a >= PSX_MOD_GPU_DMA_APERTURE_BASE && a < PSX_MOD_GPU_DMA_APERTURE_BASE + PSX_MOD_GPU_DMA_APERTURE_SIZE)
        return a - PSX_MOD_GPU_DMA_APERTURE_BASE >= used[1];
    return 0;
}

/* The upper half's sources follow the blocks: the state's, then this launch's that name
 * memory allocated beyond what the state restored. */
static void sources_back(const uint8_t *in, const uint32_t used[2]) {
    uint32_t saved, pairs[2 * SOURCES], now[2 * SOURCES], out[2 * SOURCES];
    int count = 0, mine = psx_mod_gpu_high_vram_sources(now, SOURCES);
    memcpy(&saved, in + 32, 4); memcpy(pairs, in + 36, sizeof pairs);
    if (saved > SOURCES) saved = SOURCES;
    for (uint32_t i = 0; i < saved; i++) { out[2 * count] = pairs[2 * i]; out[2 * count + 1] = pairs[2 * i + 1]; count++; }
    for (int i = 0; i < mine && count < SOURCES; i++) {
        int known = 0;
        for (int k = 0; k < count; k++) known |= out[2 * k] == now[2 * i] && out[2 * k + 1] == now[2 * i + 1];
        if (known || now[2 * i] - PSX_MOD_GPU_DMA_APERTURE_BASE < used[1]) continue;
        out[2 * count] = now[2 * i]; out[2 * count + 1] = now[2 * i + 1]; count++;
    }
    psx_mod_gpu_high_vram_set_sources(out, count);
}

static int state_read(const uint8_t *in, uint32_t len) {
    Tekken3StateLoad load = TEKKEN3_STATE_NO_VARIABLES;
    unsigned back = 0, unknown = 0, reshaped = 0, first = 0, held = 0;
    uint32_t used[2] = {0, 0};
    int trace = tekken3_trace_on(TEKKEN3_TRACE_STATE);
    for (unsigned i = 0; i < kept_count; i++) {
        kept[i].seen = 0;
        if (kept[i].kind == BLOCK) memcpy(&kept[i].before, kept[i].data, 4);
        if (kept[i].kind == HEAP || kept[i].kind == FROM_FILE) kept[i].heap_before = *(void **)kept[i].data;
    }
    forget_later();
    if (in && len >= HEADER) {
        uint32_t magic, version, count;
        uint64_t id;
        const uint8_t *p = in + HEADER, *end = in + len;
        memcpy(&magic, in, 4); memcpy(&version, in + 4, 4); memcpy(&id, in + 8, 8); memcpy(&count, in + 16, 4);
        memcpy(&used[0], in + 20, 4); memcpy(&used[1], in + 24, 4);
        if (magic == MAGIC && version == VERSION) {
            load = id == this_launch() ? TEKKEN3_STATE_SAME_LAUNCH : TEKKEN3_STATE_OTHER_LAUNCH;
            for (uint32_t i = 0; i < count; i++) {
                uint16_t length;
                uint32_t bytes;
                int k;
                if (end - p < 2) break;
                memcpy(&length, p, 2); p += 2;
                if ((uint32_t)(end - p) < (uint32_t)length + 4) break;
                k = find(p, length);
                memcpy(&bytes, p + length, 4);
                if ((uint32_t)(end - p - length - 4) < bytes) break;
                if (k < 0) keep_for_later(p, length, p + length + 4, bytes);
                p += length + 4;
                if (k < 0) {
                    unknown++;
                } else if (kept[k].kind == HEAP || kept[k].kind == FROM_FILE) {
                    kept[k].seen = 1; back++;     /* its bytes are taken once the plain ones are back */
                    kept[k].before = (uint32_t)(p - in);
                } else if (kept[k].bytes != bytes) {
                    reshaped++;
                    if (trace) LOG_TRACE(TEKKEN3_TRACE_STATE, "%s is %u bytes here, %u in the state",
                                         kept[k].name, kept[k].bytes, (unsigned)bytes);
                } else {
                    if (trace && memcmp(kept[k].data, p, bytes))
                        LOG_TRACE(TEKKEN3_TRACE_STATE, "%s changes (%u bytes)", kept[k].name, (unsigned)bytes);
                    memcpy(kept[k].data, p, bytes); kept[k].seen = 1; back++;
                }
                p += bytes;
            }
        }
    }
    loads++;
    if (load == TEKKEN3_STATE_NO_VARIABLES) {
        LOG_WARNING("loaded without the mod's variables (a state of an older build)");
    } else {
        uint32_t now[2] = {0, 0};
        /* Not in the state: registered since (its first bytes), or unknown to the state's build. */
        for (unsigned i = 0; i < kept_count; i++)
            if (!kept[i].seen && kept[i].first && kept[i].kind != HEAP && kept[i].kind != FROM_FILE) {
                if (trace && memcmp(kept[i].data, kept[i].first, kept[i].bytes))
                    LOG_TRACE(TEKKEN3_TRACE_STATE, "%s back to its first bytes", kept[i].name);
                memcpy(kept[i].data, kept[i].first, kept[i].bytes); first++;
            }
        /* Blocks and host buffers after everything else: their variable may also lie in a larger one,
         * which then came back with the pointer of the state's launch. */
        for (unsigned i = 0; i < kept_count; i++) {
            uint32_t address;
            if (kept[i].kind == HEAP || kept[i].kind == FROM_FILE) {
                void *buffer = NULL;
                uint32_t bytes = 0;
                if (kept[i].seen) memcpy(&bytes, in + kept[i].before - 4, 4);
                if (kept[i].kind == FROM_FILE) buffer = take_from_file(&kept[i], in + kept[i].before, bytes);
                else if (bytes && (buffer = malloc(bytes)) != NULL) memcpy(buffer, in + kept[i].before, bytes);
                free(kept[i].heap_before);
                memcpy(kept[i].data, &buffer, sizeof buffer);
                continue;
            }
            if (kept[i].kind != BLOCK) continue;
            memcpy(&address, kept[i].data, 4);
            if (!address && kept[i].before && beyond(kept[i].before, used)) {
                memcpy(kept[i].data, &kept[i].before, 4); held++;
            }
        }
        sources_back(in, used);
        psx_mod_memory_region(0, &now[0]); psx_mod_memory_region(1, &now[1]);
        LOG_INFO("%u of the mod's variables back, from %s launch (%u not registered yet, %u of another shape, "
                 "%u not in the state); %u blocks held; mod memory %u / %u bytes, aperture %u / %u",
                 back, load == TEKKEN3_STATE_SAME_LAUNCH ? "this" : "another", unknown, reshaped, first, held,
                 (unsigned)used[0], (unsigned)now[0], (unsigned)used[1], (unsigned)now[1]);
    }
    /* What was read from files for a fighter is read again: the loaded game's generations count
     * from the state's, and may name another fighter with a number met before. */
    for (unsigned i = 0; i < stale_count; i++) *stale[i] = TEKKEN3_STATE_STALE;
    for (unsigned i = 0; i < after_count; i++) after_load[i](load);
    return 1;
}

static void register_once(void) {
    static int done;
    if (done) return;
    done = 1;
    psx_mod_state_register(state_bytes, state_write, state_read);
}

static Kept *keep(const char *name, void *data, unsigned bytes) {
    register_once();
    for (unsigned i = 0; i < kept_count; i++)
        if (!strcmp(kept[i].name, name)) {
            if (kept[i].data != data) LOG_ERROR("two variables are named %s", name);
            return &kept[i];
        }
    if (kept_count == MAX_KEPT) {
        LOG_ERROR("no room to keep %s", name);
        return NULL;
    }
    kept[kept_count].name = name; kept[kept_count].data = data; kept[kept_count].bytes = bytes;
    kept[kept_count].first = (unsigned char *)malloc(bytes ? bytes : 1);
    if (kept[kept_count].first) memcpy(kept[kept_count].first, data, bytes);
    /* Registered after a load that had it: its bytes of that load. */
    for (unsigned i = 0; i < later_count; i++)
        if (!strcmp(later[i].name, name) && later[i].length == bytes) memcpy(data, later[i].bytes, bytes);
    return &kept[kept_count++];
}

void tekken3_state_keep(const char *name, void *data, unsigned bytes) { keep(name, data, bytes); }

void tekken3_state_keep_block(const char *name, uint32_t *address) {
    Kept *k = keep(name, address, 4);
    if (k) k->kind = BLOCK;
}

void tekken3_state_keep_blocks(const char *name, uint32_t *addresses, unsigned count) {
    for (unsigned i = 0; i < count; i++) {
        size_t room = strlen(name) + 16;
        char *own = (char *)malloc(room);       /* lives as long as the registry */
        if (!own) return;
        snprintf(own, room, "%s[%u]", name, i);
        tekken3_state_keep_block(own, &addresses[i]);
    }
}

void tekken3_state_keep_buffer(const char *name, void *pointer, const uint32_t *count, unsigned each) {
    Kept *k = keep(name, pointer, 0);
    if (!k) return;
    k->kind = HEAP; k->count = count; k->each = each;
    free(k->first); k->first = NULL;
}

void tekken3_state_keep_file_buffer(const char *name, void *pointer, const uint32_t *count, Tekken3StateFile file,
                                    const void *context) {
    Kept *k = keep(name, pointer, 0);
    if (!k) return;
    k->kind = FROM_FILE; k->count = count; k->each = 1; k->file = file; k->context = context;
    free(k->first); k->first = NULL;
}

void tekken3_state_stale(unsigned *key) {
    register_once();
    if (stale_count < MAX_STALE) stale[stale_count++] = key;
    else LOG_ERROR("no room for another key");
}

void tekken3_state_after(void (*after)(Tekken3StateLoad load)) {
    register_once();
    if (after_count < MAX_AFTER) after_load[after_count++] = after;
    else LOG_ERROR("no room for another module's load function");
}

unsigned tekken3_state_loads(void) { return loads; }

/* A load asked for before the mod's start-up waits for it: what start-up builds (tables, patches,
 * catalogues) is not in a state, and building it over a loaded game would undo the load. */
extern int psx_savestate_hold;
void tekken3_state_startup(int done) {
    static int held;
    if (!done && !held) { held = 1; psx_savestate_hold++; }
    if (done && held == 1) { held = 2; if (psx_savestate_hold > 0) psx_savestate_hold--; }
    if (done && !held) held = 2;
}
