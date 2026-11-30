# Direct Linux boot results / 직접 부팅 검증 결과

On 2026-11-30, the same AArch64 kernel and serial-only initramfs reached PID 1 on two separate QEMU 6.2.0 TCG boots. Both runs reported `aarch64` and `6.18.65-0-virt`, returned the expected SHA-256 of a fresh 128-bit challenge, powered down and exited QEMU with status zero. Offline replay accepted both local UART captures and rejected both swapped challenges. The public receipt records the fixture, inputs, machine, two challenges, guest responses and log digests. [Measured receipt](direct.json) · [Fixture source](https://github.com/Romanof123/JNOX/commit/96021d78d39abfe55170eca5ca4891d9213ee318) · [PR #502](https://github.com/Romanof123/JNOX/pull/502)

To reproduce, follow the package instructions, then run from the repository root with two fresh output directories. Each `direct` invocation creates a local `serial.log` and a `result.json`. The `pair` command independently calculates the expected response for each new challenge and tests the swapped values. The kernel and initramfs hashes should match the public receipt. Full UART hashes identify a particular capture and vary across boots because the transcript includes kernel timestamps and the fresh challenge. [Package instructions](../README.md)

```sh
tool=verification/linux-guest/baseline.py
python3 "$tool" direct --package linux-package --out linux-first
python3 "$tool" direct --package linux-package --out linux-second
python3 "$tool" pair --package linux-package --first linux-first --second linux-second
```

동일한 Alpine AArch64 커널과 initramfs로 QEMU를 두 번 직접 부팅했다. 두 번 모두 PID 1이 `aarch64`와 `6.18.65-0-virt`를 보고하고 해당 챌린지의 SHA-256을 정확히 계산한 뒤 정상 종료했다. 두 로컬 로그를 재검사하고 챌린지를 서로 바꾸자 두 응답이 모두 거부됐다. 공개 요약에는 입력 해시, 실행 환경, 챌린지, 응답 및 원본 로그의 식별 해시가 들어 있다. [측정 기록](direct.json)

재현 시 위 명령으로 새 부팅 두 건의 UART 로그와 결과를 로컬에 생성한다. `pair`가 각 부팅에 사용한 챌린지의 SHA-256을 계산해 해당 게스트 응답과 비교한다. 커널과 initramfs 해시는 공개 기록과 동일해야 한다. UART 전체 해시는 커널 타임스탬프와 무작위 챌린지를 포함해 실행마다 달라진다. #501의 다음 단계는 이 Linux 게스트를 JNOX EL2 호스트에서 직접 실행하는 시험이다. [호스팅 이슈 #501](https://github.com/Romanof123/JNOX/issues/501)
