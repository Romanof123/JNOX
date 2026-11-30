#include <stdint.h>

enum { SAMPLES = 64, COOKIE = 0x504349 };
extern void secondary_entry(void);

struct cpu_info { uint64_t mpidr, freq, el, entry_sp, active_sp, sctlr; };
struct sample { uint64_t a, b, c, d; };
static struct sample samples[SAMPLES];
static struct cpu_info cpu1;
static uint64_t context_id;
static uint64_t request, ack, returned, done;

static inline uint64_t counter(void)
{
    uint64_t v;
    // Complete the preceding acquire and order all following instructions
    // after this genuine physical counter read, including the release store.
    __asm__ volatile("dsb sy\n isb\n mrs %0, cntpct_el0\n isb" : "=r"(v) :: "memory");
    return v;
}

static inline void publish(uint64_t *word, uint64_t gen)
{
    __asm__ volatile("stlr %1, [%0]\n dsb sy\n sev" :: "r"(word), "r"(gen) : "memory");
}

static inline void wait_for(uint64_t *word, uint64_t gen)
{
    for (;;) {
        uint64_t seen;
        __asm__ volatile("ldar %0, [%1]" : "=r"(seen) : "r"(word) : "memory");
        if (seen == gen)
            return;
        __asm__ volatile("wfe" ::: "memory");
    }
}

static struct cpu_info identify(uint64_t sp)
{
    struct cpu_info cpu;
    __asm__ volatile("mrs %0, mpidr_el1" : "=r"(cpu.mpidr));
    __asm__ volatile("mrs %0, cntfrq_el0" : "=r"(cpu.freq));
    __asm__ volatile("mrs %0, CurrentEL" : "=r"(cpu.el));
    __asm__ volatile("mrs %0, sctlr_el1" : "=r"(cpu.sctlr));
    __asm__ volatile("mov %0, sp" : "=r"(cpu.active_sp));
    cpu.el >>= 2;
    cpu.entry_sp = sp;
    return cpu;
}

static uint64_t psci(uint64_t id, uint64_t target, uint64_t entry, uint64_t context)
{
    register uint64_t x0 __asm__("x0") = id;
    register uint64_t x1 __asm__("x1") = target;
    register uint64_t x2 __asm__("x2") = entry;
    register uint64_t x3 __asm__("x3") = context;
    __asm__ volatile("hvc #0" : "+r"(x0), "+r"(x1), "+r"(x2), "+r"(x3) ::
                     "x4", "x5", "x6", "x7", "x8", "x9", "x10", "x11", "x12", "x13",
                     "x14", "x15", "x16", "x17", "cc", "memory");
    return x0;
}

static void putc_uart(char c)
{
    volatile uint32_t *uart = (volatile uint32_t *)0x09000000;
    while (uart[0x18 / 4] & (1u << 5)) { }
    uart[0] = (unsigned char)c;
}

static void text(const char *s) { while (*s) putc_uart(*s++); }

static void field(uint64_t v)
{
    char digits[20];
    unsigned n = 0;
    do {
        digits[n++] = (char)('0' + v % 10);
        v /= 10;
    } while (v);
    putc_uart(' ');
    while (n) putc_uart(digits[--n]);
}

static void cpu_row(unsigned id, struct cpu_info cpu)
{
    text("CPU"); field(id); field(cpu.mpidr); field(cpu.freq); field(cpu.el); field(cpu.entry_sp);
    field(cpu.active_sp); field(cpu.sctlr);
    putc_uart('\n');
}

static __attribute__((noreturn)) void park(void)
{
    for (;;) __asm__ volatile("wfe");
}

void secondary(uint64_t cookie, uint64_t entry_sp)
{
    cpu1 = identify(entry_sp);
    context_id = cookie;
    for (unsigned i = 0; i < SAMPLES; ++i) {
        uint64_t gen = i + 1;
        wait_for(&request, gen);
        samples[i].b = counter();
        publish(&ack, gen);
        wait_for(&returned, gen);
        samples[i].d = counter();
        publish(&done, gen);
    }
    park();
}

void primary(uint64_t entry_sp)
{
    volatile uint32_t *uart = (volatile uint32_t *)0x09000000;
    uart[0x30 / 4] = 0;
    uart[0x24 / 4] = 13;
    uart[0x28 / 4] = 1;
    uart[0x2c / 4] = 3u << 5;
    uart[0x30 / 4] = (1u << 8) | 1;
    cpu_row(0, identify(entry_sp));
    uint64_t status = psci(0xc4000003, 1, (uintptr_t)secondary_entry, COOKIE);
    text("PSCI_HVC_CPU_ON"); field(status); putc_uart('\n');
    if (status == 0) {
        for (unsigned i = 0; i < SAMPLES; ++i) {
            uint64_t gen = i + 1;
            samples[i].a = counter();
            publish(&request, gen);
            wait_for(&ack, gen);
            samples[i].c = counter();
            publish(&returned, gen);
            wait_for(&done, gen);
        }
        cpu_row(1, cpu1);
        text("CONTEXT"); field(context_id); putc_uart('\n');
        for (unsigned i = 0; i < SAMPLES; ++i) {
            struct sample s = samples[i];
            text("S"); field(i + 1); field(s.a); field(s.b); field(s.c); field(s.d); putc_uart('\n');
        }
        text("DONE"); field(SAMPLES); putc_uart('\n');
    }
    psci(0x84000008, 0, 0, 0); // SYSTEM_OFF on QEMU virt's native PSCI conduit
    park();
}
