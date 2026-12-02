# Disk wait and secure ticket expiry / 디스크 대기와 보안 기한 만료

The single-core JNOX boot diagnostic distinguishes a local storage timeout from an expired secure ticket. In both cases it checks the ticket's status and reads back the last accepted word before reporting the outcome. [Requirement STO-R1/V1 and acceptance](https://github.com/Romanof123/JNOX/issues/529) · [Kernel diagnostic](../../kernel/src/tee_media_bench.rs)

QEMU 6.2 ran each kernel with two read-only disk configurations at each instruction-count setting. The ordinary disk supplied the expected word. QEMU's `null-co` device had a one-hour host-clock read latency. The guest submitted one LBA 1 read to that device and reached READY with zero bytes returned. QMP reported a running VM and zero completed reads. Both disk configurations enabled the same submission, write and completion traces. The ordinary control showed the completion events. The harness stopped the VM after collecting the READY observations. [QEMU 6.2 null block driver](https://github.com/qemu/qemu/blob/v6.2.0/block/null.c)

| Candidate boot | Driver return | TEE return | Final POLL | BEGIN to terminal call, guest ticks |
| --- | ---: | ---: | --- | ---: |
| Ordinary disk, shift 0 | 0 | 0 | `0x43464732` | 415–497 |
| Outstanding read, shift 0 | −110 | −5 | `0x43464731` | 57,363–57,444 |
| Ordinary disk, shift 5 | 0 | 0 | `0x43464732` | 11,014–13,638 |
| Outstanding read, shift 5 | −110 | −110 | `0x43464731` | 1,250,564–1,253,190 |

The secure deadline is 1,250,000 ticks on this 62.5 MHz virtual timer. UART records kernel counter samples on either side of each call. The lower bound uses terminal entry minus BEGIN return, and the upper bound uses terminal return minus BEGIN entry. At shift 0 the entire interval precedes expiry. At shift 5 even the lower bound exceeds the deadline. The non-secure read itself occupied 57,349 and 1,250,130 ticks respectively. Changing `-icount` varies simulated instruction speed. These bounds describe these boots.

드라이버는 응답이 없는 두 시험에서 모두 `−110`으로 대기를 끝냈다. 첫 시험에서는 TEE가 아직 유효한 티켓의 실패를 접수해 `−5`를 반환했다. 두 번째 시험에서는 TEE의 20 ms 기한도 지나 `−110`을 반환했다. 두 경우 모두 최종 POLL 값은 기존 설정이었다. 일반 디스크 대조군은 두 실행 속도에서 모두 새 값을 적용했다.

The original #527 kernel printed `FAIL case=driver` and `FAIL case=deadline` for the observed outcomes. The candidate prints `PASS outcome=transport-timeout` and `PASS outcome=secure-timeout` after checking the expected registers, ticket result and final word. Overlapping timing bounds still fail the diagnostic. Both firmware images retained the original hashes. Eight previous media and VERSION/storage regression boots and 16 firmware unit tests passed. The first slow-device attempt stalled during host device setup before guest UART output. The repeat used explicit disk geometry to avoid the startup probe. A first regression run encountered a host file-read error while capturing UART on a Windows mount. The complete repeat wrote the eight captures on a Linux filesystem.

원본과 수정 커널의 UART를 모두 보관했다. 늦게 도착한 DMA 완료와 그 이후의 버퍼 상태, 실행 중인 별도 안전 태스크의 마감 및 실보드 시간은 이 시험의 관측 범위 밖에 있다. [Original and candidate evidence / 시험 원본](stall-evidence.zip) · [Open system verification / 후속 검증](https://github.com/Romanof123/JNOX/issues/529)

## Reproduce / 재현

To check the published results offline, extract `stall-evidence.zip` to a fresh directory and run `python3 -B replay_packet.py` there. The replay checks 129 file hashes and the observations from 16 boots. The archive SHA-256 is `24e3fb1ffede60711e6d5495ff737b058aa6bd5d0cd2e565fb32772b42461297`.

Use the three-checkout build from the [media guide](README.md#cold-boots--빌드와-실제-부팅). Build once with kernel `eff663e787f894dcf4027c9c15fa87f318e1d555` and once with `3d6622ec4f17d7a9f4514736697d6ee019743453`, keeping the firmware revisions and media build profile fixed. Use separate empty output paths for the two runs.

```sh
python3 -B verification/tee-media/check_stall.py --frozen --images ../original-images --out ../original-captures
python3 -B verification/tee-media/check_stall.py --images ../candidate-images --out ../candidate-captures
python3 -B verification/tee-media/check_stall.py --replay ../candidate-captures
```
