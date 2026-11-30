# First hosted JNOX guest, developer result / 첫 JNOX 게스트 개발 검증

**PASS.** One independently bootable JNOX kernel ran the ordinary Rust sensor once directly and twice inside the JNOX EL2 host. Both hosted executions returned status `43`. In each execution, an EL2 physical timer regained control from the parked EL1 kernel. The second guest boot occurred within the same emulator and host instance. [Measured source](https://github.com/Romanof123/JNOX/commit/c53d4e885dc9e2ad6921af2f329b1584f642319f) · [Hashes, control registers and counters](receipt.json)

**통과.** 동일한 JNOX 커널을 직접 한 번, JNOX EL2 호스트 안에서 두 번 부팅해 기존 Rust 센서 앱을 실행했다. 호스트로 실행한 두 앱 모두 `43`을 반환했다. 각 실행에서 EL2 물리 타이머가 종료 대기 중인 EL1 게스트로부터 제어권을 회수했다. 두 번째 부팅에서는 같은 에뮬레이터와 호스트 안에서 게스트를 다시 시작했다.

| Observation / 관측 | Measured / 측정 결과 |
| --- | --- |
| Guest app / 게스트 앱 | The direct boot and final hosted run each contained five arguments, 16 samples, four successful yields and a sum of 3960 in the app's writable memory. All three executions emitted the matching app hash and exit status. / 직접 부팅과 마지막 호스트 부팅 모두 앱 메모리에 인자 5개, 샘플 16개, 완료한 실행권 양보 4회, 합계 3960이 기록됐다. 세 번 모두 앱 해시와 종료값이 일치했다. |
| Host re-entry / 호스트 복귀 | Both timer records had INTID 26, EL1h and PC `0x40201fac`. The separately observed direct-boot CPU stopped at the same address within its two-instruction terminal wait loop. The hosted VM finally stopped in EL2h. / 두 타이머 관측에서 인터럽트 26번, EL1h, PC `0x40201fac`를 확인했다. 직접 부팅한 CPU를 독립적으로 정지했을 때도 같은 종료 대기 루프 주소였다. 최종 호스트 정지 상태는 EL2h였다. |
| Stage 2 / 2단계 주소 변환 | QMP read the installed tables from stopped-VM physical memory. All 32 relocated 2 MiB guest RAM blocks and both private GIC pages matched. Additional mapped leaves counted zero. / QMP로 정지된 VM의 실제 변환표를 읽었다. 재배치된 2 MiB RAM 블록 32개와 전용 GIC 페이지 두 개를 확인했고 추가 매핑은 0개였다. |
| Inputs / 입력 | Three fresh boots rejected an absent guest, a 19-byte input and a full-size guest ELF with the x86-64 machine identifier. Every run stopped in EL2 before guest entry. / 별도 부팅 세 번에서 누락 이미지, 19바이트 입력, x86-64로 지정된 정상 길이 ELF를 각각 거부했다. 모두 게스트 진입 전에 EL2에서 정지했다. |

The [first candidate](https://github.com/Romanof123/JNOX/commit/5f3b3a85bb9c6929507a444df7da01af78caffc6) reached guest app exit `43`, then timed out after 30 seconds waiting for the EL1 `WFE` instruction to trap. A stopped-CPU sample and the guest ELF showed EL1h executing the `WFE`/back-edge loop. The passing candidate uses a host-owned timer to sample the terminal loop and regain control. The 30 seconds was the test harness timeout. Guest application response times and control-task deadlines have separate acceptance criteria.

초기 후보는 게스트 앱 종료값 `43`까지 도달했다. 이후 EL1 `WFE`의 트랩을 기다리던 시험이 30초 후 시간 초과로 끝났다. 정지된 CPU와 게스트 ELF를 대조해 실제 대기 루프를 확인했다. 통과한 후보에서는 호스트 소유 타이머 인터럽트로 이 루프를 관측하고 제어권을 회수했다. 30초는 시험 도구의 시간 제한이었다. 앱 응답시간과 제어 태스크 마감시간은 별도 평가 항목이다.

To repeat the trial, check out the linked source and run the [serial gate](../../gate.en-ko.md). The private measured checkout and linked public commit have the same Git tree listed in the receipt. Hashes identify the exact measured ELF files. Rebuilds in other directories may embed different paths. Compare direct and hosted boots using the exact same guest and app files within each repeat, and retain that run's hashes. The gate covers one emulated CPU and one reloaded JNOX guest. Real-board timing, concurrent safety-control execution, device/DMA isolation, Linux, AAOS and ASIL qualification remain open in [#497](https://github.com/Romanof123/JNOX/issues/497).

재현할 때는 링크된 소스에서 직렬 검증 절차를 실행한다. 공개 커밋과 실제 측정한 체크아웃의 Git 트리 해시는 같다. 기록한 ELF 해시는 해당 측정에 사용한 파일을 식별한다. 다른 경로에서도 빌드할 수 있으며 경로 정보가 포함되면 해시가 달라질 수 있다. 반복 시험마다 같은 게스트·앱 파일을 직접 부팅과 호스트 부팅에 사용하고 해당 파일의 해시를 보관한다. 범위는 에뮬레이터 CPU 한 개와 재시작 가능한 JNOX 게스트 한 개다. 실보드 타이밍, 안전 제어 태스크 동시 실행, 장치·DMA 격리, Linux·AAOS 및 ASIL 적격성은 남은 과제다.
