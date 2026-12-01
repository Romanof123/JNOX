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
