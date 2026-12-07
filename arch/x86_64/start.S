.section .multiboot,"a"
.balign 4
.long 0x1badb002, 0, -0x1badb002

.section .text.boot,"ax"
.code32
.globl _start
_start:
    cli
    cld
    cmp eax, 0x2badb002
    jne halt32
    .if {native}
    mov esi, ebx
    .endif
    lea edi, [__bss_start]
    lea ecx, [__bss_end]
    sub ecx, edi
    xor eax, eax
    rep stosb
    mov eax, 0x80000000
    cpuid
    cmp eax, 0x80000001
    jb halt32
    mov eax, 0x80000001
    cpuid
    bt edx, 29
    jnc halt32
    lea eax, [pdpt]
    or eax, 3
    mov dword ptr [pml4], eax
    lea eax, [directory]
    or eax, 3
    mov dword ptr [pdpt], eax
    mov dword ptr [directory], 0x83
    .if {supervision}
    # Supervisor-only 4 KiB uncached HPET mapping at virtual 1 GiB.
    lea eax, [hpet_directory]
    or eax, 3
    mov dword ptr [pdpt + 8], eax
    lea eax, [hpet_table]
    or eax, 3
    mov dword ptr [hpet_directory], eax
    mov dword ptr [hpet_table], 0xfed0001b
    .endif
    .if {native}
    # The boot manager reads two Multiboot modules in the 64 MiB PC profile.
    # User address spaces install their own supervisor identity map.
    mov ecx, 1
.Lboot_ram:
    mov eax, ecx
    shl eax, 21
    or eax, 0x83
    mov dword ptr [directory + ecx * 8], eax
    inc ecx
    cmp ecx, 32
    jb .Lboot_ram
    .endif
    mov eax, cr4
    or eax, 0x20
    mov cr4, eax
    lea eax, [pml4]
    mov cr3, eax
    mov ecx, 0xc0000080
    rdmsr
    or eax, 0x100
    wrmsr
    lgdt [gdt_ptr]
    mov eax, cr0
    or eax, 0x80000001
    mov cr0, eax
    .byte 0xea
    .long long_entry
    .short 8
halt32:
    hlt
    jmp halt32

.code64
long_entry:
    mov ax, 16
    mov ds, ax
    mov es, ax
    mov ss, ax
    lea rsp, [rip + stack_top]
    xor ebp, ebp
    .if {native}
    mov edi, esi
    .endif
    call x86_kernel_main
.globl x86_trap
x86_trap:
    cli
    hlt
    jmp x86_trap

.globl x86_irq0
x86_irq0:
    push rax
    inc qword ptr [rip + x86_ticks]
    mov al, 0x20
    out 0x20, al
    pop rax
    iretq

.section .rodata,"a"
.balign 8
gdt:
    .quad 0, 0x00af9a000000ffff, 0x00cf92000000ffff
gdt_ptr:
    .short gdt_ptr - gdt - 1
    .long gdt

.section .bss,"aw",@nobits
.balign 4096
pml4: .skip 4096
pdpt: .skip 4096
directory: .skip 4096
    .if {supervision}
.globl hpet_directory
hpet_directory: .skip 4096
hpet_table: .skip 4096
    .endif
.balign 16
    .skip 32768
stack_top:
