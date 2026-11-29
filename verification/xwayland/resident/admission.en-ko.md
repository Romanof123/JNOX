# Admit a dormant sixth process / 여섯 번째 휴면 프로세스 기동

CHG-340 · REQ-015/024 · DES-009/013 · VER-015/024. This implements the native fixed-FIFO admission prerequisite for rotating Xwayland. The selected package requires display owner 0, primary 1, Tiles role 2, broker 3, Mosaic role 4 and dormant successor 5. The dedicated broker uses feature `xwayland-standby` and receives the five routed clients on mask 55. [Issue #475](https://github.com/Romanof123/JNOX/issues/475) · [Preceding measured cleanup](../tmpfs/handoff.en-ko.md)

The fifth peer declaration must identify an ELF with the same SHA-256 as the primary. The kernel embeds that file once and installs it into two distinct address spaces. The sixth slot inherits the primary's argv and environment. Slots 0–5 have public PIDs 6, 1, 2, 3, 4, 5 and ASIDs 1–6. Each role has 4 MiB of private image backing, a 64 KiB private stack and five private translation tables. The packager checks the final linked kernel RX/RW segments against virt RAM and its 96 MiB EL1 identity span, and checks each role's load ranges and backing against the actual linked RW segment. The manifest records all six layouts. The guest loader validates each ABI note and all six startup stacks before populating any process.

Slot 4 requests one rotation by calling SVC 204 with x0 = 4, x1 = 1, x2 = 5 while the primary lives. A primary death before arming, or loss of the broker before admission, dismisses the spare and retires its broker subscription. After arming, only the broker's matching cleanup acknowledgement grants the writer and marks the original slot-5 frame runnable. Replaying the acknowledgement cannot re-enter a launched or exited successor. Shared FD access remains denied to slot 4. SVC 199 selects the server resource for slot 5 only after the kernel commits the matching broker acknowledgement. Slot 4 keeps its client resource. Slots 0, 2 and 3 have no credential access.

## Serial guest verification / 직렬 게스트 검증

To package the real resident workload with six mapped roles, add `--xwayland-standby` to the existing `package.py` command. This keeps Mosaic in baseline `unix` mode. The separate `--xwayland-reconnect` switch selects the six-role package and passes `unix-reconnect` to Mosaic. Use a checkout containing the corresponding Mosaic client implementation. [Resident packager](package.py)

Both diagnostic selections passed in separate AArch64 QEMU boots from source `3e4fb1249d26357b9eec373e7c55a705ff9b00a6`. The native C roles exercised the broker and the firmware resource-selection path with distinct public markers. The PM serial lane retained the two receipts under `/home/ywcho/jnox406-lab/475-admission-controls-01`.

| Selection / 예약 | Kernel SHA-256 | Exit status by slot / 슬롯별 종료값 (0, 1, 2, 3, 4, 5) | Broker grants / 승인 | Successor entries / 진입 | Receipt |
| --- | --- | --- | ---: | ---: | --- |
| Armed / 예약 | `ab5bc6ed2099de6405880b147f1fded248cbe66ee1d89dbac5ec02149531d8e2` | 90, 91, 92, 0, 94, 95 | 1 | 1 | `armed/result.json` |
| Unarmed / 미예약 | `f02b0eb3ab80555406dfe3439ef52fe2daaf8101e0ccb4635f15508e672bdeb8` | 90, 91, 92, 0, 94, dismissed | 0 | 0 | `unarmed/result.json` |

To reproduce the two boots, run each selection from the repository root under the shared build/guest lock with a fresh absolute output directory.

```sh
python3 verification/xwayland/resident/admission.py "$armed_output" armed
python3 verification/xwayland/resident/admission.py "$unarmed_output" unarmed
```

| Selection | Required evidence |
| --- | --- |
| Armed | Original roles 0, 2, 3 and 4 entered before primary retirement and survived it. Primary exits 91, broker admits slot 5 once, successor enters once, observes private zero state and retired primary PID, rebinds the old X11 path and exits 95. Roles 0, 2, 3 and 4 exit 90, 92, 0 and 94. |
| Unarmed | Same five active roles complete. Slot 5 has an EL1 dismissal, zero entries and zero admissions. Its PID is absent before and after primary retirement. |

The gate retains launch arguments, guest UART, QEMU stderr, the package manifest and a JSON result containing the kernel hash and observed entry TTBR0 values. Each entered role must match its linked root and ASID. The diagnostic listeners and short typed messages exercise broker ownership and process lifetime. Two distinct public test marker files are supplied through the actual server and client firmware slots. Both server instances must read the server marker, Mosaic must read the client marker and the two unrelated application roles must receive EACCES with untouched output. A real X11 client session and graphical reconnection require the full resident gate.

인계 승인 이후에만 슬롯 5가 SVC 199로 주 서버와 같은 서버용 리소스를 읽는다. 슬롯 4는 클라이언트용 리소스를 읽는다. 검증 게스트는 서로 다른 시험 표식으로 리소스 선택을 검사한다. 실서버에서 Mosaic 재연결을 시험할 때는 패키지 옵션 `--xwayland-reconnect`를 사용한다.

두 AArch64 게스트에서 원래 다섯 역할의 종료값은 슬롯 순서로 90, 91, 92, 0, 94였다. 교체를 예약한 게스트에서는 주 역할이 종료한 뒤 브로커가 한 번 승인했고, 슬롯 5가 한 번 진입해 서버용 시험 표식을 읽고 95로 종료했다. 미예약 게스트에서는 승인과 진입이 모두 0회였고 슬롯 5는 휴면 상태에서 해제됐다. 두 게스트 모두 진입한 역할의 TTBR0가 패키지에 기록된 주소 및 ASID와 일치했다. 실제 Xwayland 교체와 Mosaic의 재인증·화면 복구는 별도 상주 게스트에서 확인할 항목이다.

## Exhausting the one replacement / 1회 교체 소진

Run the additional `exhausted` selection in the serial guest lane with a fresh output directory.

```sh
python3 verification/xwayland/resident/admission.py "$exhausted_output" exhausted
```

The original diagnostic client (slot 4) arms the transfer, observes primary retirement and receives `R` from the admitted successor. It verifies the declared successor PID is live with a signal-zero probe (`EPERM`) and sends `X` on that same connection. The successor returns application status 96 with its sockets open. The client must receive EOF and then observe `ESRCH` for that PID before retrying the same arm request. SVC 204 must return `-116` (`ESTALE`). Only then does the client send `S` through the broker to the original compositor and Tiles listeners. Each listener must receive its message and complete. Client status 97 records completion of these checks.

The gate requires slot exits 90, 91, 92, 0, 97, 96. The UART must show exactly one slot-5 admission and entry. Slot 5 must retire once after entering and before slots 0, 2, 3 and 4 retire. This selection exercises native role lifetimes and broker-mediated progress with the public test credentials. Actual X11 authentication and rendered frames are covered by the separate resident workload. The measured table above covers the earlier armed and unarmed runs.

`exhausted` 게스트에서 기존 클라이언트(슬롯 4)는 교체 서버의 `R`을 받고 신호 0 조회로 그 PID의 생존(`EPERM`)을 확인한다. 클라이언트가 같은 연결로 `X`를 보내면 교체 서버는 소켓을 열어 둔 채 애플리케이션 상태 96으로 종료한다. 클라이언트는 EOF를 받은 뒤 같은 PID가 `ESRCH`인지 확인하고 재예약한다. 이미 1회 교체를 소진했으므로 SVC 204는 `-116`(`ESTALE`)을 반환해야 한다. 이후 브로커를 통해 기존 컴포지터와 Tiles가 각자 `S`를 받아야 검증이 완료된다. 클라이언트 종료값 97과 UART의 승인·진입·종료 순서를 함께 검사한다. 실제 X11 재인증과 화면 복구 결과는 별도 상주 워크로드에서 확인한다.

### Measured results / 실측 결과

The three Rust handoff tests passed. Three separate AArch64 QEMU boots then passed at fixture revision `e0f0c5e4df4f022275284a506ad7d0cd72392ac1`. Each entered address space matched its package manifest. The order below is the boot order. The original compositor and Tiles **fixture roles** each received a new broker message after replacement exhaustion. [Issue #475](https://github.com/Romanof123/JNOX/issues/475)

| Selection / 조건 | Kernel SHA-256 | Exits by slot 0–5 / 슬롯별 종료값 | Grants / 승인 | Entries into slot 5 / 슬롯 5 진입 |
| --- | --- | --- | ---: | ---: |
| exhausted | `dbf9981096468a345a06f9e778db380b4874df443203f2b3442480d24756596a` | 90, 91, 92, 0, 97, 96 | 1 | 1 |
| armed | `e0c5629c51903ad97e8f03f4bbb651f1afb18b7c0ca0b80383ffa7ae0fe246d1` | 90, 91, 92, 0, 94, 95 | 1 | 1 |
| unarmed | `25becbb634adc8ac05dd5f7861506dc5d63eac444faf6d39ec869d8515344b2b` | 90, 91, 92, 0, 94, — | 0 | 0 |

Rust 상태 전이 시험 3건과 AArch64 QEMU 부팅 시험 3건이 통과했다. `exhausted`에서는 슬롯 5가 한 번 기동하고 한 번 종료했다. 슬롯 4가 EOF, PID 소멸, 재예약 거부를 차례로 확인한 뒤에도 기존 화면 서비스와 Tiles를 대역하는 두 프로세스가 메시지를 받았다. 원본 JSON은 로컬 시험 디렉터리 `475-admission-exhausted-01/{exhausted,armed,unarmed}/result.json`에 있다. 실제 화면을 다시 그리는 시험은 [상주 서버 교체 기록](rotation.en-ko.md)에서 추적한다.
