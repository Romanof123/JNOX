# Fixed-profile user images. Branches stay within the copied image; absolute
# data operands below name slots in the user virtual address layout.
.section .rodata.user_tasks,"a",@progbits
.code64

# RSI already holds the observed value. Keep R12/R13 live across checkpoints.
.macro user_checkpoint event
    mov edi, \event
    mov eax, 0x101
    int 0x32
.endm

.macro user_start initial
    xor esi, esi
    mov si, cs
    and esi, 3
    user_checkpoint 1
    mov ebx, 0x401000
    mov qword ptr [rbx], \initial
    mov rsi, [rbx]
    user_checkpoint 2
.endm

.macro user_done status
    mov edi, \status
    xor esi, esi
    mov eax, 0x100
    int 0x32
    ud2
.endm

.globl user_client_begin, user_client_end
user_client_begin:
    user_start 0xc100
    mov edi, 1
    mov esi, 0x541
    mov eax, 21
    int 0x32
    mov r12, rax
    mov r13, rdi
    mov rsi, r12
    user_checkpoint 5
.if {fault_case}
    cmp r12, -32
    jne .Lclient_bad
.else
    test r12, r12
    jne .Lclient_bad
    mov rsi, r13
    user_checkpoint 6
    cmp r13, 0xfca
    jne .Lclient_bad
.endif
    inc qword ptr [rbx]
    mov rsi, [rbx]
    user_checkpoint 7
    cmp qword ptr [rbx], 0xc101
    jne .Lclient_bad
    user_done 0
.Lclient_bad:
    user_done 1
user_client_end:

.globl user_server_begin, user_server_end
user_server_begin:
    user_start 0x5100
.if !{fault_case}
    # The profile grants client -> server only.
    xor edi, edi
    mov esi, 0x541
    mov eax, 21
    int 0x32
    mov r12, rax
    mov rsi, r12
    user_checkpoint 3
    cmp r12, -13
    jne .Lserver_bad
.endif
    xor edi, edi
    xor esi, esi
    mov eax, 22
    int 0x32
    test rax, rax
    jne .Lserver_bad
    mov r12, rdi
    mov r13, rsi
    user_checkpoint 4
    cmp r13, 0x541
    jne .Lserver_bad
.if {fault_case}
    # A single read at the documented supervisor boundary must be contained.
    mov edi, 0x100000
.globl user_protected_read
user_protected_read:
    mov rax, [rdi]
    jmp .Lserver_bad
.else
    mov rdi, r12
    lea rsi, [r13 + 2*r13 + 7]
    mov eax, 23
    int 0x32
    test rax, rax
    jne .Lserver_bad
    inc qword ptr [rbx]
    mov rsi, [rbx]
    user_checkpoint 7
    cmp qword ptr [rbx], 0x5101
    jne .Lserver_bad
    user_done 0
.endif
.Lserver_bad:
    user_done 1
user_server_end:
