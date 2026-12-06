__declspec(dllimport) int do_php_cli(int argc, char **argv);

int main(int argc, char **argv)
{
    return do_php_cli(argc, argv);
}
