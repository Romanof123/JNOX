# Scope of the same-tick requirement / 같은 틱 요건의 적용 범위

For the eight distinct kernel images in the instruction-clock series, the sender's publication and the receiver's protected opening CHECK occur in separate serialized operations on a single virtual Cortex-A72. The local review of the linked code and QEMU 6.2.0 clock model found a minimum separation of 51 virtual ns, corresponding to at least three ticks of the measured 62.5 MHz counter. This is a lower bound for these binaries and this virtual clock. It is distinct from the measured output-fall interval. [Image identities, clock and boot records](../../docs/evidence/native-permit-exact-opening.json)

Let P denote actual publication, C the counter operand read by the protected CHECK, and D the expiry of the accepted grant. Eight cold boots observed C = D, with P strictly before or strictly after D. The stronger P = C = D required by #401 item 5 is unrepresentable for these eight instruction-clock binaries under the stated model. The release criterion remains open. A host-time clock, a multicore implementation and a physical device would each require their own ordering and timing evidence. The lower bound does not provide a worst-case response-time guarantee. [Measured results](../../docs/evidence/native-permit-exact-opening.en-ko.md) · [Issue #401](https://github.com/Romanof123/JNOX/issues/401)

고정 명령어 시계에서 사용한 커널 이미지 8개에서는 단일 가상 CPU가 송신자의 게시와 수신자의 보호 CHECK를 따로 처리한다. 해당 바이너리와 QEMU 시계 모델을 분석한 하한은 가상 시간 51 ns, 즉 62.5 MHz 카운터에서 최소 3틱이다. 이는 출력 하강 지연과 다른 값이다.

만료 시각 D에 CHECK가 읽은 C = D는 8회 실측했다. 게시 P까지 동시에 일어나는 P = C = D는 이 8개 이미지와 가정 아래에서 표현할 수 없다. #401의 원래 릴리스 요건은 미완료로 유지한다. 일반 시계·다중 CPU·실기기의 순서와 최악 응답 시간은 대상별 검증이 필요하다.

The original analysis was recorded locally at `abfe97c8b31471b39daf7237374b98f03c22becc`. This document carries its bounded conclusion for the evidence release.
