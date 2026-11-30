# Independent architectural witness / 독립 실행 검증

Measured source tree `0d8e8fb2d4f69bf4abfe71b1218e372d2835ec51` corresponds to public commit `c53d4e885dc9e2ad6921af2f329b1584f642319f`. Build in a fresh checkout of that revision using the native toolchain in the gate guide. Supply this observer from the accompanying evidence revision. It uses QEMU's local Unix-domain GDB remote interface, hardware breakpoints and architected register reads. Raw serial output and images stay local. Run both commands serially with Python assertions enabled.

검증 대상은 위 커밋의 소스 트리다. 해당 버전을 새 경로에 체크아웃하고 게이트 문서의 네이티브 도구를 준비한다. 관측 스크립트는 증빙 버전에서 가져와 절대 경로로 호출한다. Python 기본 모드에서 아래 두 명령을 순서대로 실행한다. QEMU의 로컬 디버거 소켓으로 레지스터와 메모리를 읽으며 원시 직렬 출력과 이미지는 공개하지 않는다.

```sh
export PATH="$HOME/.cargo/bin:$PATH"
python3 verification/native-hypervisor/verify.py /tmp/jnox-499-independent
python3 /absolute/path/to/observe.py /tmp/jnox-499-independent
```

| Observation / 관측 | Epoch 1 / 1차 | Epoch 2 / 2차 |
| --- | --- | --- |
| EL2 return targets guest entry, saved mode / EL2 복귀 대상과 저장 모드 | guest _start, EL1h | guest _start, EL1h |
| Real native app entry / 실제 앱 진입 | EL0t, globals zero | EL0t, globals zero |
| argc / count / yields / sum at exit SVC / 종료 호출 때 앱 메모리 | 5 / 16 / 4 / 3960 | 5 / 16 / 4 / 3960 |
| Exit SVC at 0x400024 / 종료 SVC | #0x4a01, X8=1, X0=43 | #0x4a01, X8=1, X0=43 |
| Lower-A64 sync at guest EL1h / 게스트 EL1h 동기 예외 | ESR EC=0x15, immediate=0x4a01, ELR=0x400028, saved EL0t | same / 동일 |
| Lower IRQ at host EL2h / 호스트 EL2h IRQ | CNTHP_CTL_EL2=5, ELR=0x40201fac, saved EL1h | same / 동일 |
| Private RAM marker, PA 0x4bfff000 / 전용 RAM 표식 | zero before entry, eight bytes persisted to IRQ | cleared before guest entry |
| Host continuation / 호스트 복귀 | hv_return_to_host | hv_return_to_host |

The observer recognizes the ordinary kernel's two-instruction WFE/back-branch loop at the interrupted PC. The companion gate recorded PPI 26, 32 relocated 2 MiB blocks, two GIC shadow pages and zero other valid leaves. All three rejected images ended at EL2. This measurement covers a timer interrupt at a parked guest, excludes timing measurements during debugger stops and supplies no concurrent control-task deadline result.

타이머 인터럽트의 저장 PC에서 일반 게스트 커널의 WFE·후방 분기 루프를 확인했다. 게이트 검사는 PPI 26, 재배치된 2 MiB 블록 32개, GIC 섀도 페이지 2개와 기타 유효 매핑 0개를 기록했다. 부적합 이미지 세 종류는 EL2에서 종료되었다. 이 관측 범위는 대기 중인 게스트에 대한 타이머 복귀까지다. 동시 제어 태스크의 마감시간이나 실물 지연은 측정하지 않았다.

| Fresh rebuild SHA-256 / 독립 빌드 | Digest |
| --- | --- |
| host ELF | eafff9fb1696c6cf8b95858abf0e71c2db7997aeaa7458c143f485fee3f38511 |
| guest kernel ELF | 1b834f19f139f284c0ec3858b786d55c2574f58247ef18dccc5abc8657d99456 |
| guest app ELF | 220c30f385a65ba18c326dba4699e580b5b3b777663ca65bba734addccd97869 |
| app, llvm-objcopy -O binary | cc4552f50c1da71e004a5999b13303d8a5d61ad6be8d5557e68c78433a7d2d9f |

Direct and hosted boots used the same freshly built guest ELF. The development and independent builds produced different full guest and app ELF hashes, with identical flattened app binaries and host ELFs. The flattened guest kernel also differed between build directories. Cross-directory bit-for-bit kernel reproducibility remains open.

직접 부팅과 호스트 부팅에는 같은 독립 빌드 게스트 ELF를 사용했다. 개발 빌드와 독립 빌드의 앱 바이너리와 호스트 ELF는 일치했으며 전체 앱 ELF 및 게스트 ELF의 해시는 달랐다. 게스트 커널은 평탄화한 바이너리도 달랐다. 서로 다른 빌드 경로에서 커널 전체가 동일하게 재현되는지는 확인되지 않았다.

[Machine-readable debugger receipt / 디버거 측정 결과 JSON](evidence/independent/receipt.json)
