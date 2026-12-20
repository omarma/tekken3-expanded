/* Tekken 3 Expanded.exe: the program players start on Windows. The release ZIP
 * ships it (tools/release/export.py builds it with Python in runtime\python);
 * in a source build the setup builds it (CMake target tekken3-play) and finds
 * the setup's Python in .setup\venv. It shows no console window.
 *
 * - No option, or only --setup and --settings: launcher/easy_launcher.py with
 *   pythonw, which starts the game, or the setup window when the game needs
 *   it (--setup: the setup window always; --settings: the game's launcher).
 *   It returns at once.
 * - Any other option: launcher/headless.py, the command line without a window
 *   (--disc ..., --prepare, --play: README, "Command line"). Its lines go to
 *   this program's output, the console it was started from or the pipe of the
 *   launcher that started it; it waits and returns its exit code. A Job ends
 *   everything it started (the build, the game) when this program is ended.
 *   In a console, Ctrl+C is left to the command line (it says "Setup
 *   cancelled" and exits with 130). */
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <shellapi.h>
#include <wchar.h>

#define LONG_PATH 32768
static wchar_t root[LONG_PATH], python[LONG_PATH], command[LONG_PATH];

static int exists(const wchar_t *path) {
    return GetFileAttributesW(path) != INVALID_FILE_ATTRIBUTES;
}

/* python: name (python.exe or pythonw.exe) in runtime\python, else in .setup\venv\Scripts. */
static int find_python(const wchar_t *name) {
    swprintf(python, LONG_PATH, L"%ls\\runtime\\python\\%ls", root, name);
    if (exists(python)) return 1;
    swprintf(python, LONG_PATH, L"%ls\\.setup\\venv\\Scripts\\%ls", root, name);
    return exists(python);
}

/* The options as typed, after the program's own name. */
static const wchar_t *options(void) {
    const wchar_t *line = GetCommandLineW();
    if (*line == L'"') {
        for (line++; *line && *line != L'"'; line++) {}
        if (*line) line++;
    } else {
        while (*line && *line != L' ' && *line != L'\t') line++;
    }
    while (*line == L' ' || *line == L'\t') line++;
    return line;
}

/* No option, or only those the setup window takes. */
static int window_mode(void) {
    int count = 0;
    wchar_t **args = CommandLineToArgvW(GetCommandLineW(), &count);
    if (!args) return 1;
    int window = 1;
    for (int i = 1; i < count; i++)
        if (wcscmp(args[i], L"--setup") != 0 && wcscmp(args[i], L"--settings") != 0) window = 0;
    LocalFree(args);
    return window;
}

static HANDLE out_handle, err_handle, in_handle;
static int in_console;   /* attached to the console of the terminal this program was started from */

/* The handles the command line writes to: those this program was given (a
 * launcher's pipes, a file), else the console of the terminal it was started
 * from (a GUI program gets no handle from a console: it attaches to it). */
static void attach_output(void) {
    out_handle = GetStdHandle(STD_OUTPUT_HANDLE);
    err_handle = GetStdHandle(STD_ERROR_HANDLE);
    in_handle = GetStdHandle(STD_INPUT_HANDLE);
    if ((!out_handle || out_handle == INVALID_HANDLE_VALUE) && AttachConsole(ATTACH_PARENT_PROCESS)) {
        in_console = 1;
        out_handle = CreateFileW(L"CONOUT$", GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
        err_handle = out_handle;
    }
    if (!in_handle || in_handle == INVALID_HANDLE_VALUE)
        in_handle = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
    HANDLE all[3] = {out_handle, err_handle, in_handle};
    for (int i = 0; i < 3; i++)
        if (all[i] && all[i] != INVALID_HANDLE_VALUE) SetHandleInformation(all[i], HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT);
}

static void say(const char *text) {
    DWORD written;
    if (out_handle && out_handle != INVALID_HANDLE_VALUE) WriteFile(out_handle, text, (DWORD)strlen(text), &written, NULL);
}

/* Ctrl+C and Ctrl+Break in the console: this program waits for Python, which
 * gets them too and stops the setup itself. Closing the console ends it. */
static BOOL WINAPI keep_running(DWORD event) {
    return event == CTRL_C_EVENT || event == CTRL_BREAK_EVENT;
}

static int command_line(void) {
    attach_output();
    if (in_console) SetConsoleCtrlHandler(keep_running, TRUE);
    if (!find_python(L"python.exe")) {
        say("Tekken 3 Expanded: its Python is missing from this folder (runtime\\python). "
            "Extract the whole release ZIP again.\r\n");
        return 1;
    }
    swprintf(command, LONG_PATH, L"\"%ls\" -I -u \"%ls\\launcher\\headless.py\" %ls", python, root, options());
    STARTUPINFOW startup = {0};
    PROCESS_INFORMATION process = {0};
    startup.cb = sizeof(startup);
    startup.dwFlags = STARTF_USESTDHANDLES;
    startup.hStdOutput = out_handle;
    startup.hStdError = err_handle;
    startup.hStdInput = in_handle;
    HANDLE job = CreateJobObjectW(NULL, NULL);
    if (job) {
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits = {0};
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        SetInformationJobObject(job, JobObjectExtendedLimitInformation, &limits, sizeof(limits));
    }
    /* In a console, Python shares it: a CONOUT$ handle is worth nothing in
     * another console, and CREATE_NO_WINDOW would give it one of its own (B237).
     * Otherwise Python gets no console window. */
    DWORD flags = CREATE_SUSPENDED | (in_console ? 0 : CREATE_NO_WINDOW);
    if (!CreateProcessW(python, command, NULL, NULL, TRUE, flags, NULL, root, &startup, &process)) {
        say("Tekken 3 Expanded: its Python could not start.\r\n");
        return 1;
    }
    if (job) AssignProcessToJobObject(job, process.hProcess);   /* inside a launcher's own Job: nested */
    ResumeThread(process.hThread);
    CloseHandle(process.hThread);
    WaitForSingleObject(process.hProcess, INFINITE);
    DWORD code = 1;
    GetExitCodeProcess(process.hProcess, &code);
    CloseHandle(process.hProcess);
    return (int)code;
}

static int window(void) {
    if (!find_python(L"pythonw.exe")) {
        MessageBoxW(NULL, L"The setup's Python is missing from this folder. Extract the whole release ZIP again "
                          L"(or, in a source build, run Setup Tekken 3.cmd once).",
                    L"Tekken 3 Expanded", MB_OK | MB_ICONINFORMATION);
        return 1;
    }
    swprintf(command, LONG_PATH, L"\"%ls\" \"%ls\\launcher\\easy_launcher.py\" %ls", python, root, options());
    STARTUPINFOW startup = {0};
    PROCESS_INFORMATION process = {0};
    startup.cb = sizeof(startup);
    if (!CreateProcessW(python, command, NULL, NULL, FALSE, 0, NULL, root, &startup, &process)) {
        MessageBoxW(NULL, L"Tekken 3 Expanded could not start. Run Setup Tekken 3.cmd instead.",
                    L"Tekken 3 Expanded", MB_OK | MB_ICONERROR);
        return 1;
    }
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    return 0;
}

/* WinMain rather than wWinMain: MinGW needs -municode for the latter. */
int WINAPI WinMain(HINSTANCE instance, HINSTANCE previous, LPSTR arguments, int show) {
    (void)instance; (void)previous; (void)arguments; (void)show;
    if (!GetModuleFileNameW(NULL, root, LONG_PATH)) return 1;
    wchar_t *slash = wcsrchr(root, L'\\');
    if (!slash) return 1;
    *slash = 0;
    if (wcslen(root) + wcslen(options()) > 15000) return 1;
    return window_mode() ? window() : command_line();
}
