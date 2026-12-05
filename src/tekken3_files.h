/* Files of the host: the folder of the optional packs (mods/, beside the
 * executable) and the reading of a whole file, which the mod's files each
 * had a copy of.
 *
 * Every function is static inline and does what its copies did, call for
 * call, so a file that adopts one keeps its code. A copy that behaves another
 * way (no path at all without the executable's folder, the contents checked
 * before the file is closed, another message when the file is missing) is
 * not the same function and keeps its own. */
#ifndef TEKKEN3_FILES_H
#define TEKKEN3_FILES_H
#include <stdio.h>
#include <stdlib.h>
#include "psx_sdl.h"

/* SDL_GetBasePath's answer is the caller's to release with SDL2 and SDL's own
 * with SDL3. */
static inline void tekken3_base_path_free(const char *base) {
#if !defined(PSX_SDL3)
    SDL_free((void *)base);
#else
    (void)base;
#endif
}

/* The format of a path under mods/, for tekken3_mods_dir and for snprintf
 * with the executable's folder as its one argument. */
#define TEKKEN3_MODS(path) "%smods/" path

/* A pack's folder: the environment variable when it is set, else the folder
 * `format` names (TEKKEN3_MODS("ttt-music")) beside the executable, or under
 * the current folder when SDL does not know the executable's. */
static inline void tekken3_mods_dir(char *out, size_t size, const char *variable, const char *format) {
    const char *e = getenv(variable);
    if (e && *e) snprintf(out, size, "%s", e);
    else {
        const char *base = SDL_GetBasePath();
        snprintf(out, size, format, base ? base : "");
        tekken3_base_path_free(base);
    }
}

/* A whole file in a buffer the caller frees: NULL when it does not open, is
 * empty, is `limit` bytes or more, or cannot be read. `size` gets the file's
 * length as soon as it opens, read or not. */
static inline unsigned char *tekken3_read_file(const char *path, long limit, long *size) {
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    unsigned char *b = n > 0 && n < limit ? malloc((size_t)n) : NULL;
    if (b && fread(b, 1, (size_t)n, f) != (size_t)n) { free(b); b = NULL; }
    fclose(f);
    *size = n;
    return b;
}
#endif
