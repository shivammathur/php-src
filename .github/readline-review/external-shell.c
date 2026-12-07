#include "php.h"
#include "sapi/cli/cli.h"

static int custom_shell(void)
{
    puts("HOST_SHELL");
    return 71;
}

static size_t custom_writer(const char *s, size_t len)
{
    fputs("HOST_WRITE:", stdout);
    fwrite(s, 1, len, stdout);
    return len;
}

#ifdef SHELL_IN_DLL
__declspec(dllexport) int run_custom_cli(int argc, char **argv)
#else
int main(int argc, char **argv)
#endif
{
    cli_shell_callbacks_t *cb = php_cli_get_shell_callbacks();
    cb->cli_shell_run = custom_shell;
    cb->cli_shell_ub_write = custom_writer;
    int status = do_php_cli(argc, argv);
    fprintf(stderr, "HOST_CALLBACKS_RETAINED=%d\n",
        cb->cli_shell_run == custom_shell && cb->cli_shell_ub_write == custom_writer);
    return status;
}
