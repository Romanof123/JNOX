# Native producer on CPU1, consumer on CPU0

The frozen FIFO and RR kernels completed the same eight page loans in four cold boots on QEMU 6.2.0 virt, Cortex-A72, GICv2, 128 MiB and a 62,500,000 Hz architectural counter. PID0 entered EL0 on CPU1 with ASID 1. Its lower-EL trap frame recorded SVC33 acquire, SVC34 publish, clock and sleep returns, and exit 73. CPU0's PID1 used ASID 2 for SVC35 receive and SVC36 release, then exited 74. PID2 used ASID 3 and exited 17.

| Frozen configuration | CPU1 physical timer IRQs | Protected service records, dropped | Fixed scheduler records, dropped | Outcome |
|---|---:|---:|---:|---|
| FIFO, two CPUs, counted clock | 4 | 35, 0 | 106, 0 | 73 / 74 / 17 |
| FIFO, two CPUs, default clock | 4 | 35, 0 | 106, 0 | 73 / 74 / 17 |
| RR, two CPUs, counted clock | 4 | 35, 0 | 106, 0 | 73 / 74 / 17 |
| RR, two CPUs, default clock | 4 | 35, 0 | 106, 0 | 73 / 74 / 17 |
| FIFO, opt-in ELF, one CPU, counted clock | — | — | — | PSCI −2 before any EL0 launch |
| RR, opt-in ELF, one CPU, counted clock | — | — | — | PSCI −2 before any EL0 launch |
| FIFO, ordinary ELF, one CPU, counted clock | — | — | 128, 37,552 | 73 / 74 / 17 |
| RR, ordinary ELF, one CPU, counted clock | — | — | 128, 33,033 | 73 / 74 / 17 |

The counted clock used single-thread TCG and `-icount shift=0,align=off,sleep=off`. The default clock used multi-thread TCG with instruction counting disabled. RR's quantum was 625,000 ticks, or 10 ms. The four two-CPU traces each contain eight successful publish/receive pairs, 34 page-table transitions, and an empty ring after both endpoints closed. The operational SVC rows include executing PE, PID, handle and the index range of the corresponding PTE transitions. QMP stopped both CPUs at terminal UART. The recorded CPU1 PC resolves to the kernel's WFE loop and its SP is inside the reserved 16 KiB EL1 stack.

For all four positive runs, the captured stage-1 tables translated each role's private ELF symbols to captured physical RAM. The producer stored its post-sleep marker and eight issued handles. The consumer's eight handles matched. Received lengths were 8, 11, 14, 17, 20, 23, 26 and 29 bytes, with sums 220, 539, 987, 1564, 2270, 3105, 4069 and 5162. Stale release returned −116 and the terminal empty receive returned −32. The third application's private checksum was 522,240.

**First development boot.** The first counted FIFO build already transferred all pages, returned 73/74/17, delivered one CPU1 timer interrupt and logged 35 protected records with zero loss. The unchanged reader's empty-ring polls overflowed the fixed scheduler journal by 317,658 rows. In the frozen exercise, the explicit `concurrent` argument makes the reader sleep until a real 2 ms deadline after an empty receive. Its no-argument behavior accounts for the ordinary control losses above. The first build predates the frozen commit. Its ELF and package hashes are retained, while the exact uncommitted first source snapshot was not separately captured.

**Earlier #519 reference.** Four archived FIFO/RR runs of the previous startup-only guard are included under `prior-519`. With two CPUs the secondary acknowledged and parked while all three applications ran on CPU0. With one CPU the native guard saw PSCI −2 before EL0 entry. Those records predate the new dispatch backend and use the earlier package identities.

**Scope.** These boots demonstrate the main native loan workload and its role-local frames. The historical 44-byte permit and protected device belong to a separate source cohort. A production safety decision, physical-board behavior and a same-tick permit collision require separate evidence.

## Evidence and reproduction

`source.json` identifies the frozen 14-file product change, commit `794c222fc39bbfd86b8c64009130770c6c4b270e`, its parent tree and each changed blob's byte digest. `source.patch` carries the change. The frozen packages were built from these files before the local source commit. Their original manifests therefore record the parent revision and working-tree changes. Each package directory retains the actual manifest and build log. Each run carries its full raw UART, exact launched argv, QEMU and ELF hashes, symbol table, stopped CPU registers, stderr and original capture receipt. `observations.json` joins those inputs. `translated-results.json` holds the separate private-RAM checks.

The developer retains each complete kernel and role ELF in `.lab/out/<package>/` and each physical image in `.lab/runs/<run>/ram.bin` in the integration checkout. Package manifests record the ELF digests. Run receipts record RAM digests. The archive omits these large binaries. Verify the packet itself with `sha256sum -c SHA256SUMS`.

Use a Linux host with the repository's Rust toolchain, both AArch64 bare-metal targets, clang, lld, AArch64 binutils and QEMU 6.2. A new output directory is required on each invocation. Set `source` to the frozen checkout, `artifacts` to the destination, and `packet` to this extracted directory.

```sh
python3 "$packet/reproduce.py" package --source "$source" --out "$artifacts/build-fifo" --policy fifo --mode cross
python3 "$packet/reproduce.py" capture --package "$artifacts/build-fifo/package" \
  --out "$artifacts/run-fifo" --clock count0 --cpus 2
```

Choose `--clock default` for the MTTCG cohort, `--policy rr` for RR, and `--cpus 1` with the same cross ELF for its missing-CPU control. A separate `--mode default` package selects the ordinary single-CPU workload. `--mode guard` selects the startup-only profile. The wrapper uses a Linux-local temporary directory for UART and QMP. To repeat the private-memory checks on retained development data, use the explicit-path helper below.

```sh
python3 "$packet/verify_ram.py" --packages "$artifacts/out" --runs "$artifacts/runs" --out "$artifacts/checked.json"
```

## 한국어

62.5 MHz QEMU virt 두 코어에서 FIFO와 RR을 각각 명령어 계수 시계와 기본 MTTCG 시계로 부팅했다. 네 번 모두 CPU1의 PID0이 실제 EL0 시스템 호출로 페이지를 획득하고 게시했다. CPU0의 PID1이 같은 핸들을 수신해 반납했고 PID2의 체크섬은 522,240이었다. CPU별 ASID와 EL1 트랩 스택, CPU1의 물리 타이머 인터럽트 네 번, 절전 복귀 뒤 EL0에서 기록한 값 1을 확인했다. 종료 코드는 순서대로 73, 74, 17이었다. 각 부팅에서 보호 기록 35개와 스케줄러 기록 106개가 손실 없이 남았다.

동일한 선택형 ELF를 한 코어로 실행하면 PSCI −2에서 앱 시작 전에 멈췄다. 일반 한 코어 대조군은 완주했다. 초기 개발 FIFO의 반복 빈 큐 조회로 스케줄러 기록 317,658개가 유실되어 원본 UART와 실행 영수증을 보관했다. 최종 두 코어 예제에서는 독자가 빈 큐 응답을 받으면 실제 2 ms 절대 시각까지 잠든다. 기존 #519의 대기 전용 보조 코어 기록은 별도 디렉터리에 담았다. 44바이트 허가 장치와 같은 틱 충돌은 별도 시험 대상이다.
