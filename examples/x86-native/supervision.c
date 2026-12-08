enum { RECEIVE = 22, REPLY = 23, WAIT = 0x110, COMPLETE = 0x111,
       START = 0x112, WORD = 0x113, SPIN = 0x115, BLOCK = 0x116 };

static volatile unsigned long last_job;

struct result {
    unsigned long status, token, word;
};

static struct result syscall(unsigned long op, unsigned long token, unsigned long word) {
    __asm__ volatile("int $0x32" : "+a"(op), "+D"(token), "+S"(word) : : "memory", "cc");
    return (struct result){op, token, word};
}

__attribute__((noreturn)) static void exit_app(unsigned long status) {
    __asm__ volatile("int $0x32\n\tud2" : : "a"(0x100UL), "D"(status) : "memory");
    __builtin_unreachable();
}

__attribute__((noreturn)) void _start(unsigned long argc, const char *const *argv) {
    if (argc != 2 || !argv || argv[2] || !argv[0] || !argv[1])
        exit_app(0xf1);
    const char *name = argv[0], *mode = argv[1];
    if (name[0] != 'c' || name[1] || mode[0] < '1' || mode[0] > '4' || mode[1])
        exit_app(0xf1);
    const int omit = mode[0] == '2';

    for (unsigned long expected_job = 1; expected_job <= 4; ++expected_job) {
        unsigned long job = syscall(WAIT, 0, 0).status;
        if (syscall(START, job, 0).status || job != expected_job)
            exit_app(0xf2);
        if (last_job != job - 1)
            exit_app(0xf3);
        last_job = job;
        struct result request = syscall(RECEIVE, 0, 0);
        unsigned long fast_job = job * 2 - 1;
        if (request.status || request.word != 0xa000 + fast_job)
            exit_app(0xf4);
        if (syscall(WORD, job, request.word).status)
            exit_app(0xf5);
        if (job == 2 && mode[0] == '3') {
            if (syscall(SPIN, job, 0).status)
                exit_app(0xf8);
            for (;;)
                __asm__ volatile("pause");
        }
        if (job == 2 && mode[0] == '4') {
            if (syscall(BLOCK, job, 0).status)
                exit_app(0xf8);
            syscall(RECEIVE, 0, 0);
            exit_app(0xf9); // The only peer is still awaiting the first reply.
        }
        if (syscall(REPLY, request.token, request.word + 0x1000).status)
            exit_app(0xf6);
        if (!(omit && job == 2) && syscall(COMPLETE, job, 0).status)
            exit_app(0xf7);
    }
    exit_app(0);
}
