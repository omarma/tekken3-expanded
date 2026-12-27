/* The launcher's "Window size" choices: up to 3840 for a 4K screen, each one
 * reachable from the button and kept when the launcher opens again. */
#include "launcher_model.h"
#include "launcher_binds.h"
#include "consoles/psx/psx_profile.h"

#include <stdio.h>
#include <string.h>

/* The model's one call into the key bindings, which would bring SDL in. */
void launcher_binds_set_zapper(int mouse_enabled, int crosshair) { (void)mouse_enabled; (void)crosshair; }

static int g_failures;

static void expect_int(const char* what, int got, int want) {
    if (got == want) return;
    fprintf(stderr, "FAIL %s: got %d, want %d\n", what, got, want);
    ++g_failures;
}

static void expect_text(const char* what, const char* got, const char* want) {
    if (strcmp(got, want) == 0) return;
    fprintf(stderr, "FAIL %s: got %s, want %s\n", what, got, want);
    ++g_failures;
}

/* The model as the launcher builds it from a saved width. */
static LauncherModel* open_with(int width) {
    static LauncherModel model;
    static RecompLauncherCSettings settings;
    static RecompLauncherCGameInfo game;
    memset(&settings, 0, sizeof(settings));
    memset(&game, 0, sizeof(game));
    launcher_profile_apply_psx(&game);
    settings.window_width = width;
    launcher_model_init(&model, &settings, &game, NULL);
    return &model;
}

int main(void) {
    static const int widths[] = { 960, 1280, 1600, 1920, 2560, 3840 };
    static const char* const labels[] = {
        "960 \xC3\x97 720",   "1280 \xC3\x97 960",  "1600 \xC3\x97 1200",
        "1920 \xC3\x97 1440", "2560 \xC3\x97 1920", "3840 \xC3\x97 2880"
    };
    const int count = (int)(sizeof(widths) / sizeof(widths[0]));

    LauncherModel* m = open_with(widths[0]);
    for (int i = 0; i < count; ++i) {
        expect_int("width in the cycle", m->s.window_width, widths[i]);
        expect_text("label", launcher_model_window_size_label(m), labels[i]);
        launcher_model_cycle_window_size(m);
    }
    expect_int("wrap after the last width", m->s.window_width, widths[0]);

    for (int i = 0; i < count; ++i)
        expect_int("saved width kept", open_with(widths[i])->s.window_width, widths[i]);
    expect_int("width outside the list", open_with(1000)->s.window_width, widths[0]);

    if (g_failures == 0) printf("window size: %d widths, up to %d\n", count, widths[count - 1]);
    return g_failures != 0;
}
