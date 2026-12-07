__declspec(dllimport) int run_custom_cli(int argc, char **argv);

int main(int argc, char **argv)
{
    return run_custom_cli(argc, argv);
}
