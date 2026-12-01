# Native user processes on two virtual CPUs / 두 가상 코어의 네이티브 앱 실행

The opt-in `--cross-core-loan` package for AArch64 QEMU virt runs slot 0, an ordinary native producer, on CPU1. Slots 1 and 2 run on CPU0. CPU0 owns the FIFO/RR scheduler for its two slots. CPU1 uses a private exception stack and idle stack, its own address-space context, and its own timer interrupt to resume its producer. Both cores use the same directed page-loan route from slot 0 to slot 1. [Package and boot commands](../../examples/native-loan/README.md) · [Acceptance criteria](https://github.com/Romanof123/JNOX/issues/520)

The C producer obtains a writable page, writes its payload and publishes a handle. The Rust reader receives the page in its own address space with read-only access, verifies the data and zeroed tail, and returns the handle. A single transaction orders loan metadata and user mappings. Writer revocation and the broadcast TLB invalidation finish before publication. Only the owning CPU returns through its live user exception frame. [Loan implementation](../../kernel/src/native_loan_ipc.rs) · [Page transitions](../../kernel/src/native_loan_mmu.rs)

`--secondary-startup` selects the earlier parked-secondary behavior. The ordinary one-CPU profile can also run the three apps. The [host checks](host-selectors.json) exercise the package CLI and kernel build selectors for these profiles and the new cross-core profile. The [host checker](check_selectors.py) takes a checkout, the application ELF directory, the already-built native host selector executable and an output file.

CPU1은 송신 앱을 전용 주소 공간과 스택에서 실행하고 CPU0은 버퍼를 읽는 앱과 체크섬 앱을 실행한다. 송신자의 쓰기 매핑을 회수하고 TLB 무효화를 완료한 뒤 핸들을 게시한다. 이 경로의 독립 판정은 실제 사용자 명령, 시스템 호출, 복귀 위치와 각 코어의 주소 공간을 함께 관측한다. 허가 만료에 따른 출력 차단은 원래 안전 앱 세 개로 시험한다. [안전 IPC 통합 목표](https://github.com/Romanof123/JNOX/issues/518)

## Development results / 개발 시험 결과

On the frozen product tree `5a79c8734927fd29a81959ca636135ca5bcefb17`, four two-CPU boots each completed eight loans. FIFO and RR both ran once with an instruction-counting clock and once with the default multi-thread TCG clock. Each boot recorded four CPU1 timer interrupts, 35 protected-service records and 106 scheduler records, with zero records dropped. The C producer, Rust reader and C checksum process exited with 73, 74 and 17. Both ordinary one-CPU controls completed. Both two-CPU packages started on a one-CPU machine stopped before the first application. The initial development run and the ordinary one-CPU controls retain their scheduler trace overflows in the packet.

개발팀은 두 코어에서 FIFO·RR과 두 시계 조합을 시험했다. 네 번 모두 페이지 여덟 개의 내용과 핸들이 일치했고 추적 기록을 전부 보존했다. 한 코어 장비에서는 기본 구성이 완주했고 두 코어 전용 구성은 앱 시작 전에 멈췄다. 초기 개발 시험과 한 코어 대조군에서 발생한 기록 손실 수치는 보고서에 남겼다.

[Development report / 개발 보고서](evidence/development.en-ko.md) · [Raw UART, manifests, register captures and reproduction scripts / 원본 및 재현 도구](evidence/development.zip)

Development ZIP SHA-256 `33f8900b8ff7360b2132f452babb8d7956c00a683af68a9bc7b47dcf5a77a8dd`. Internal checksums cover 116 files. The private RAM and executable image hashes are in the packet.

## Independent verification / 독립 검증

A separate team rebuilt the kernels and selected nine passing cold boots. For both FIFO and RR, the debugger stopped both cores together in EL0 at the same virtual entry address and observed a different physical code page and ASID on each core. Each core entered its kernel vector, saved its own caller frame, returned to the original app and executed the next instruction. In a separate first-loan trial for each policy, CPU1 stored byte 17 and CPU0 read it from the same physical page after writer revocation. The remaining 4,088 bytes of the page were zero. The observer recorded the targeted broadcast invalidations and their completion barriers. The one-CPU and startup-failure controls passed. The report retains the first observer attempts, including an RR run that missed simultaneous EL0 residency.

별도 팀이 새로 빌드한 커널에서 FIFO·RR 모두 두 앱의 동시 EL0 진입, 각자의 시스템 호출과 원래 앱 명령 복귀를 확인했다. 첫 대여 페이지에서 송신자가 쓴 값 17을 수신자가 읽었고, 쓰기 권한 회수·읽기 전용 매핑·반납을 실제 페이지 테이블과 명령으로 확인했다. 독립 빌드의 Rust 수신기 ELF에는 경로에 따른 링크 주소 차이가 있어 각각의 해시를 기록했다. 이 판정의 범위는 일반 페이지 대여가 동작하는 두 코어 QEMU 구성이다.

[Independent report / 독립 판정](evidence/independent.en-ko.md) · [Capture packet and offline replay / 원본·오프라인 재검증](evidence/independent.zip) · [Frozen product source / 시험 소스](https://github.com/Romanof123/JNOX/tree/7e43bf08e00ecf218770ce5a1b2d1ee7b8e44632)

Independent ZIP SHA-256 `a0d26fdfa54592c4ebab0bfa396173a5925621d7e18c431e50995d66f5bc4e4b`. Extract the archive and run `python3 -B replay.py` inside it to recheck all nine selected runs against the recorded images without QEMU.
