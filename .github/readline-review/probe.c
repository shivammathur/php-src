#include "php.h"
#include "SAPI.h"
#include "win32/console.h"

static int (*original_activate)(void);

static bool mode(const char *expected)
{
    const char *value = getenv("READLINE_HOOK");
    return value && strcmp(value, expected) == 0;
}

static FILE *trace(void)
{
    return fopen(getenv("READLINE_TRACE"), "a");
}

static int wrapped_activate(void)
{
    return original_activate();
}

static void observe_owner(const char *stage)
{
    HMODULE owner = NULL;
    DWORD flags = GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT;
    char path[MAX_PATH] = "";
    if (GetModuleHandleExA(flags, (LPCSTR)sapi_module.activate, &owner)) {
        GetModuleFileNameA(owner, path, sizeof(path));
    }
    const char *base = strrchr(path, '\\');
    FILE *fp = trace();
    fprintf(fp, "%s_owner=%s\n", stage, base ? base + 1 : path);
    fprintf(fp, "%s_owner_exports_getter=%d\n", stage,
        owner && GetProcAddress(owner, "php_cli_get_shell_callbacks") != NULL);
    fclose(fp);
}

static void install_hook(void)
{
    observe_owner("before_hook");
    original_activate = sapi_module.activate;
    sapi_module.activate = wrapped_activate;
    observe_owner("after_hook");
}

static PHP_MINIT_FUNCTION(review_probe)
{
    if (mode("late") || mode("retained")) {
        install_hook();
    }
    if (getenv("READLINE_FRESH")) {
        FILE *ready = fopen(getenv("READLINE_READY"), "w");
        fclose(ready);
        DWORD pids[2];
        for (int i = 0; i < 500 && GetConsoleProcessList(pids, 2) != 1; ++i) {
            Sleep(20);
        }
    }
    HANDLE out = GetStdHandle(STD_OUTPUT_HANDLE);
    CONSOLE_SCREEN_BUFFER_INFO info = {0};
    BOOL console = GetConsoleScreenBufferInfo(out, &info);
    DWORD pids[2];
    FILE *fp = trace();
    fprintf(fp, "stdin_pipe=%d\n", GetFileType(GetStdHandle(STD_INPUT_HANDLE)) == FILE_TYPE_PIPE);
    fprintf(fp, "stdout_console=%d\n", !!console);
    fprintf(fp, "cursor=%d,%d\n", info.dwCursorPosition.X, info.dwCursorPosition.Y);
    fprintf(fp, "console_processes=%lu\n", GetConsoleProcessList(pids, 2));
    fprintf(fp, "own_console=%d\n", !!php_win32_console_is_own());
    fclose(fp);
    return SUCCESS;
}

static PHP_MSHUTDOWN_FUNCTION(review_probe)
{
    if (getenv("READLINE_FRESH")) {
        char screen[8193] = {0};
        COORD origin = {0, 0};
        DWORD chars = 0;
        BOOL ok = ReadConsoleOutputCharacterA(GetStdHandle(STD_OUTPUT_HANDLE),
            screen, sizeof(screen)-1, origin, &chars);
        FILE *fp = trace();
        fprintf(fp, "screen_read=%d\n", ok && chars != 0);
        fprintf(fp, "banner=%d\n", strstr(screen, "Interactive shell") != NULL);
        fprintf(fp, "direct_output=%d\n", strstr(screen, "DIRECT_OK") != NULL);
        fclose(fp);
    }
    if (original_activate && !mode("retained")) {
        sapi_module.activate = original_activate;
    }
    return SUCCESS;
}

static zend_module_entry review_probe_module = {
    STANDARD_MODULE_HEADER,
    "review_probe", NULL,
    PHP_MINIT(review_probe), PHP_MSHUTDOWN(review_probe),
    NULL, NULL, NULL, "1.0", STANDARD_MODULE_PROPERTIES
};

ZEND_DLEXPORT zend_module_entry *get_module(void)
{
    if (mode("early")) {
        install_hook();
    }
    return &review_probe_module;
}
