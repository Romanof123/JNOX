static volatile unsigned cookie = 0xcafe7654;
static volatile unsigned scratch[8];

__attribute__((noreturn)) static void exit_app(unsigned long status) {
    __asm__ volatile("int $0x32\n\tud2" : : "a"(0x100UL), "D"(status) : "memory");
    __builtin_unreachable();
}

__attribute__((noreturn)) void _start(unsigned long argc, const char *const *argv) {
    if (argc != 2 || !argv || argv[2] || !argv[0] || !argv[1])
        exit_app(0xf1);
    const char *name = argv[0];
    const char *arg = argv[1];
    unsigned char round = arg[0];
    if (name[0] != 'c' || name[1] || (round != '1' && round != '2') || arg[1])
        exit_app(0xf1);
    if (cookie != 0xcafe7654)
        exit_app(0xf2);
    cookie = round;
    for (unsigned index = 0; index < 8; ++index) {
        if (scratch[index])
            exit_app(0xf2);
        scratch[index] = round + index;
    }
    exit_app(round + 0x10);
}
