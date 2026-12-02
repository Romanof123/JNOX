/* Read-only observer for the pinned QEMU 6.2 system emulator, plugin ABI v1.
 * The two additional private exports below are specific to the recorded host.
 * Physical reads are restricted to the original kernel's identity-mapped RAM. */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdatomic.h>
#include <string.h>

typedef uint64_t U;
typedef uint32_t Info;
typedef struct Tb Tb;
typedef struct Insn Insn;
typedef struct Addr Addr;
typedef void Exec(unsigned, void *);
typedef void Mem(unsigned, Info, U, void *);
extern size_t qemu_plugin_tb_n_insns(const Tb *);
extern Insn *qemu_plugin_tb_get_insn(const Tb *, size_t);
extern U qemu_plugin_insn_vaddr(const Insn *);
extern size_t qemu_plugin_insn_size(const Insn *);
extern const void *qemu_plugin_insn_data(const Insn *);
extern void qemu_plugin_register_vcpu_tb_trans_cb(U, void (*)(U, Tb *));
extern void qemu_plugin_register_vcpu_insn_exec_cb(Insn *, Exec *, int, void *);
extern void qemu_plugin_register_vcpu_mem_cb(Insn *, Mem *, int, int, void *);
extern void qemu_plugin_register_atexit_cb(U, void (*)(U,void *), void *);
extern bool qemu_plugin_mem_is_store(Info);
extern unsigned qemu_plugin_mem_size_shift(Info);
extern Addr *qemu_plugin_get_hwaddr(Info, U);
extern U qemu_plugin_hwaddr_phys_addr(const Addr *);
extern bool qemu_plugin_hwaddr_is_io(const Addr *);
extern int64_t qemu_clock_get_ns(int);
extern void cpu_physical_memory_rw(U, void *, U, bool);

enum { CHANNEL=0x4022eac0, FRAME=0x4026f000, MAX_STORE=8, MAX_CHECK=192 };
struct Store {
    U cpu, pc, lo, hi, va, pa, bytes, write, io, head, old, new_tail, cell, slot[4];
    unsigned char frame[44];
};
struct Check { U cpu, pc, lo, hi; };
static struct Store stores[MAX_STORE];
static struct Check checks[MAX_CHECK];
/* The attached CPUs have disjoint writers. They publish finished rows before
 * system shutdown. No per-event stream writes or guest stoppage are needed. */
static unsigned started_store,started_check;
static _Atomic unsigned done_store,done_check,bad;
static U store_pc,check_pc;
static FILE *output;
int qemu_plugin_version=1;

static U now(void) { return (U)qemu_clock_get_ns(1); }
static void error(void) { atomic_fetch_add(&bad,1); }
static void read_ram(U address, void *dst, size_t bytes)
{
    cpu_physical_memory_rw(address,dst,bytes,false);
}

static void store_before(unsigned cpu, void *arg)
{
    (void)arg;
    if (cpu!=1 || started_store>=MAX_STORE || started_store!=atomic_load(&done_store)) { error(); return; }
    struct Store *s=&stores[started_store++];
    U words[19];
    read_ram(CHANNEL,words,sizeof(words));
    s->cpu=cpu; s->pc=store_pc; s->head=words[17]; s->old=words[18];
    s->cell=words[15+(s->old&1)];
    memcpy(s->slot,words,sizeof(s->slot));
    read_ram(FRAME,s->frame,sizeof(s->frame));
    s->lo=now();
}

static void store_after(unsigned cpu, Info info, U va, void *arg)
{
    /* Drain this host thread's prior store before sampling the upper bound.
     * The fence adds to the measured bracket. No guest state is written. */
    atomic_thread_fence(memory_order_seq_cst);
    U hi=now();
    (void)arg;
    unsigned n=atomic_load(&done_store);
    if (cpu!=1 || n>=MAX_STORE || n+1!=started_store) { error(); return; }
    struct Store *s=&stores[n];
    Addr *addr=qemu_plugin_get_hwaddr(info,va);
    s->hi=hi; s->va=va; s->write=qemu_plugin_mem_is_store(info);
    s->bytes=(U)1<<qemu_plugin_mem_size_shift(info);
    s->pa=addr?qemu_plugin_hwaddr_phys_addr(addr):0;
    s->io=addr?qemu_plugin_hwaddr_is_io(addr):1;
    read_ram(CHANNEL+144,&s->new_tail,8);
    atomic_store(&done_store,n+1);
}

static void check_before(unsigned cpu, void *arg)
{
    (void)arg;
    if (cpu!=0 || started_check>=MAX_CHECK || started_check!=atomic_load(&done_check)) { error(); return; }
    struct Check *c=&checks[started_check++];
    c->cpu=cpu; c->pc=check_pc; c->lo=now();
}

static void check_after(unsigned cpu, void *arg)
{
    U hi=now();
    (void)arg;
    unsigned n=atomic_load(&done_check);
    if (cpu!=0 || n>=MAX_CHECK || n+1!=started_check) { error(); return; }
    checks[n].hi=hi;
    atomic_store(&done_check,n+1);
}

static void translate(U id, Tb *tb)
{
    (void)id;
    for (size_t i=0;i<qemu_plugin_tb_n_insns(tb);i++) {
        Insn *ins=qemu_plugin_tb_get_insn(tb,i);
        U pc=qemu_plugin_insn_vaddr(ins);
        if (pc!=store_pc && pc!=check_pc && pc!=check_pc+4) continue;
        uint32_t word=0;
        if (qemu_plugin_insn_size(ins)==4) memcpy(&word,qemu_plugin_insn_data(ins),4);
        uint32_t expected=pc==store_pc?0xc89ffd48:pc==check_pc?0xd53be037:0xaa1703e0;
        if (word!=expected) { error(); continue; }
        if (pc==store_pc) {
            qemu_plugin_register_vcpu_insn_exec_cb(ins,store_before,0,NULL);
            qemu_plugin_register_vcpu_mem_cb(ins,store_after,0,2,NULL);
        } else {
            qemu_plugin_register_vcpu_insn_exec_cb(ins,pc==check_pc?check_before:check_after,0,NULL);
        }
    }
}

static void number(U v) { fprintf(output," %llu",(unsigned long long)v); }
static void finish(U id, void *arg)
{
    (void)id; (void)arg;
    unsigned ns=atomic_load(&done_store),nc=atomic_load(&done_check);
    fprintf(output,"COUNTS %u %u %u %u %u\n",started_store,ns,started_check,nc,atomic_load(&bad));
    for (unsigned i=0;i<ns;i++) {
        struct Store *s=&stores[i];
        U fields[]={s->cpu,s->pc,s->lo,s->hi,s->va,s->pa,s->bytes,s->write,s->io,
                    s->head,s->old,s->new_tail,s->cell,s->slot[0],s->slot[1],s->slot[2],s->slot[3]};
        fprintf(output,"STORE %u",i);
        for (size_t j=0;j<sizeof(fields)/sizeof(*fields);j++) number(fields[j]);
        fputc(' ',output);
        for (size_t j=0;j<sizeof(s->frame);j++) fprintf(output,"%02x",s->frame[j]);
        fputc('\n',output);
    }
    for (unsigned i=0;i<nc;i++) {
        struct Check *c=&checks[i];
        fprintf(output,"CHECK %u",i); number(c->cpu); number(c->pc); number(c->lo); number(c->hi);
        fputc('\n',output);
    }
    fclose(output);
}

int qemu_plugin_install(U id, const void *info, int argc, char **argv)
{
    (void)info;
    if (argc!=2 || (strcmp(argv[0],"policy=fifo") && strcmp(argv[0],"policy=rr"))
        || strncmp(argv[1],"out=",4)) return -1;
    U shift=strcmp(argv[0],"policy=rr")==0?4:0;
    store_pc=0x402061b8+shift;
    check_pc=0x40205174+shift;
    output=fopen(argv[1]+4,"wx");
    if (!output) return -1;
    qemu_plugin_register_vcpu_tb_trans_cb(id,translate);
    qemu_plugin_register_atexit_cb(id,finish,NULL);
    return 0;
}
