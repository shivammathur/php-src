#include "php.h"
#include "sapi/cli/cli.h"

int main(int argc, char **argv)
{
    /* This host keeps its forwarding DLL resident for its full lifetime. */
    if (getenv("READLINE_KEEP_WRAPPER") && !LoadLibraryA(getenv("READLINE_PROBE"))) {
        return 110;
    }
    int status = do_php_cli(argc, argv);
    FILE *fp = fopen(getenv("READLINE_TRACE"), "a");
    cli_shell_callbacks_t *table = php_cli_get_shell_callbacks();
    fprintf(fp, "after_shutdown_shell_registered=%d\n", table->cli_shell_run != NULL);
    fclose(fp);
    return status;
}
