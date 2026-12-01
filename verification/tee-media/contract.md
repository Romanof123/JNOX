# Read a configuration word from disk / 디스크 설정값 읽기

STO-R1 / STO-V1. The non-secure kernel can read a 512-byte sector from a read-only virtio block device. The secure payload decides whether the returned word can replace its current value. The monitor and payload use the same binaries as the ticketed storage fixture. [System issue #509](https://github.com/Romanof123/JNOX/issues/509) · [Media test #527](https://github.com/Romanof123/JNOX/issues/527)

The caller polls the initial value and prepares the device before BEGIN. Preparation issues no disk read. During the live transaction the caller requests sector 1 once. A successful device read supplies the first four bytes as a little-endian unsigned integer in COMPLETE. A device error supplies the live ticket to FAIL. The caller polls again to observe the decision. Only the normal world exposes a transfer buffer to the virtio device. Queue setup and completion polling must return on a bounded path. Any outstanding DMA storage must survive return from the driver. [Earlier JNOX virtio block implementation](https://github.com/Romanof123/JNOX/blob/35bf1b3eca4fd0ed59d147d456cb13f183cca8f4/kernel/src/native_virtio_blk.rs)

일반 세계 커널은 BEGIN 전에 장치를 초기화한다. 초기화 중에는 디스크를 읽지 않는다. 티켓을 발급받으면 1번 섹터를 한 번 읽고, 장치가 반환한 첫 4바이트를 리틀엔디언 정수로 해석해 완료를 보고한다. 장치 오류가 나면 같은 티켓의 실패를 보고한다. 최종값은 보안 세계를 다시 호출해 확인한다. 장치에는 일반 세계 버퍼만 제공한다. 드라이버가 대기를 끝낸 뒤에도 미완료 DMA의 버퍼 수명은 유지해야 한다.

| Cold boot / 콜드 부팅 | Block observation / 장치 관측 | Secure callback / 보안 응답 | Final POLL / 확정값 |
| --- | --- | --- | --- |
| Accepted word / 정상값 | One read of sector 1 returns bytes `32 47 46 43` | COMPLETE returns 0 | `0x43464732` |
| Different word / 다른 값 | One read of sector 1 returns a different word | COMPLETE returns −74 | `0x43464731` |
| Device read error / 읽기 실패 | The attached device receives the read and reports I/O error | FAIL returns −5 | `0x43464731` |
| No device / 장치 없음 | No block read | FAIL returns −5 | `0x43464731` |

Use one kernel and ROM for all four boots. Give sector 0 a distinguishable value to catch an incorrect address. Compare the raw UART with independent QEMU device events and secure-call observations. Hash the entire disk before and after every attached-device boot. The secure bench checks its fixed ROM reference and uses the existing 1,250,000-tick deadline (20 ms in this virtual machine). A cold boot resets the secure setting.

네 번 모두 같은 커널과 ROM을 쓰고, 0번 섹터에는 다른 값을 넣는다. UART·QEMU 장치 이벤트·보안 호출 관측값을 대조하고 디스크 전체의 전후 해시를 검사한다. 20 ms는 이 가상 시험의 기한이다. 실제 RPMB 인증과 롤백 방지, 전원 차단 복구, 제품의 시간 예산에는 별도 시험이 필요하다.
