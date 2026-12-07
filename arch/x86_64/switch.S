.section .text,"ax"
.code64
.if {user}
.globl x86_page_fault_gate
x86_page_fault_gate:
    # The CPU pushed the page fault error where our normal gates push a reason.
    bts qword ptr [rsp], 63
    jmp save_context
.endif
.globl x86_idle
x86_idle:
    sti
    hlt
.globl x86_idle_woke
x86_idle_woke:
    cli
    jmp x86_idle

.globl x86_timer_gate
x86_timer_gate:
    push 0
    jmp save_context
.globl x86_yield_gate
x86_yield_gate:
    push 1
    jmp save_context
.if {ipc}
.globl x86_ipc_gate
x86_ipc_gate:
    push 3
    jmp save_context
.endif
.globl x86_exit_gate
x86_exit_gate:
    push 2
save_context:
    push rax
    push rbx
    push rcx
    push rdx
    push rbp
    push rsi
    push rdi
    push r8
    push r9
    push r10
    push r11
    push r12
    push r13
    push r14
    push r15
    mov rdi, rsp
    cld
    and rsp, -16
    call x86_dispatch
    mov rdi, rax
.globl x86_enter
x86_enter:
    mov rsp, rdi
    pop r15
    pop r14
    pop r13
    pop r12
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdi
    pop rsi
    pop rbp
    pop rdx
    pop rcx
    pop rbx
    pop rax
    add rsp, 8
    iretq

# Spin as a runnable task until this task's IRQ count advances. Keep two
# caller-saved registers live across asynchronous preemption and resumption.
.globl x86_wait_tick
x86_wait_tick:
    mov r8, rsi
    mov r9, rsi
    not r9
    mov rax, [rdi]
    sti
.Lspin:
    pause
    cmp [rdi], rax
    je .Lspin
    cli
    xor eax, eax
    cmp r8, rsi
    jne .Ldone
    not r9
    cmp r9, rsi
    sete al
.Ldone:
    ret
