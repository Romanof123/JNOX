# Secure storage transport virtual acceptance / 보안 저장 전송 가상 시험

Frozen before inspecting candidate code or starting a build, 2026-12-01 16:50 KST.

1. Build from three explicit source checkouts. Record Git revisions, feature selections, tool versions, ELF/ROM hashes and the first outcome of each boot. The ordinary VERSION profiles use the existing secure monitor and payload without the new storage selections.
2. One fresh QEMU guest per run, one Cortex-A72, 62,500,000 Hz. Boot a VERSION-only ordinary kernel and verify its existing result and READY. Boot the storage profiles with the new voluntary features enabled in all three crates. Preserve original serial bytes and distinguish a guest service timeout from the host watchdog.
3. For a real storage BEGIN (0xc3004a10), COMPLETE (0xc3004a11) or POLL (0xc3004a12), externally observe the actual NS-EL1 SMC, EL3 dispatch and secure entry, secure return, EL3 return and resumed kernel PC equal to caller PC+4. Record function, ticket/data, returned words, PC, EL and SCR security selection. At least one complete transaction must be established independently of UART. Compare emitted status and data with a host oracle.
4. Require a successfully completed request for fixture word 0x43464732 using its live ticket. Exercise documented rejected or faulty completions, with the previously committed fixture word 0x43464731 preserved wherever the contract requires it. Observe a real deadline path against the 20 ms virtual deadline (1,250,000 counter ticks), including clock readings around the late request. Confirm behavior on polling or subsequent recovery as specified by the contract.
5. A missing crossing, inconsistent tuple, premature acceptance or expired completion, unexpected fault, bad caller PC, unexpected UART, wall watchdog or lost image provenance fails the affected check. Record each unresolved scope explicitly. This is evidence for the exercised virtual transport.

세 저장 기능 플래그, 실제 SMC와 원래 커널 복귀 주소, 정상 설정값, 거부·시간 초과 시의 이전 값 및 최종 UART를 독립 검사한다. 가상 카운터의 기한과 호스트 감시 시간은 별도로 기록한다.
