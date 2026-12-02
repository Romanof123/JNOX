# Accidental bit errors in an IPC-010 permit / 안전 IPC의 우발 비트 오류

The released Rust receiver rejected all 62,128 one- and two-bit changes to the 44-byte successor frame used here. Each rejection returned `Error::Crc` and preserved every field of the receiver's public snapshot. In the remaining input slot of the same activation, the genuine sequence 3 frame withdrew permission and disabled the output just as it did in the clean control. [Receiver source](https://github.com/Romanof123/JNOX/blob/2e3727aae3fa417148dd12a43e902969cb3c3462/sdk/native-safety-channel/src/lib.rs) · [Issue #531](https://github.com/Romanof123/JNOX/issues/531)

| Changed bits | Data only (bytes 0–39) | Data and CRC | CRC only (bytes 40–43) |
| --- | ---: | ---: | ---: |
| One | 320 | 0 | 32 |
| Two distinct | 51,040 | 10,240 | 496 |

Each case began with sequence 2 accepted and the output enabled. The control receiver used 1,000 ticks per second. Generation 1, sequence 3 was issued at tick 20 and cleared the permit. An independent Python serialization and CRC sweep reproduced the counts with zero undetected changes. The published sequence 1 golden frame and the test successor had CRCs `0xe3566e70` and `0xb0c7b703` respectively. [Frozen wire contract](https://github.com/Romanof123/JNOX/blob/0ded0d84ba9be549030a69ece48629beca04942b/docs/native-safety-channel.en-ko.md) · [Host result](result.json)

동일한 활성 수신기 상태에서 매번 새 프레임 복사본의 비트 한 개 또는 서로 다른 두 개를 뒤집었다. 실제 Rust 수신기가 모든 변형을 CRC 오류로 거절하면서 이전 공개 상태를 유지했다. 같은 활성화의 남은 입력 슬롯에서 정상 후속 프레임을 수락해 출력을 차단했다. 독립 Python 검사도 모든 변형을 검출했다. 이 호스트 시험의 범위는 해당 고정 길이와 오류 조합이다. 전체 채널의 잔여 위험 확률, 실물 승인, 게시·판정의 동일 틱 검증은 각각 별도의 근거가 필요하다. [System safety / 제품 안전 검토](https://github.com/Romanof123/JNOX/issues/11) · [Timing / 시간 검증](https://github.com/Romanof123/JNOX/issues/401)

## Reproduce / 재현

Use Python 3 and Rust 1.95.0. Run these commands from the JNOX repository root. The script verifies the historical SDK Git blob, compiles that source into a host library, and exercises its public receiver API.

```sh
git fetch --depth=1 origin 2e3727aae3fa417148dd12a43e902969cb3c3462
git show 2e3727aae3fa417148dd12a43e902969cb3c3462:sdk/native-safety-channel/src/lib.rs > /tmp/jnox-permit-sdk.rs
RUSTUP_TOOLCHAIN=1.95.0 python3 verification/native-cross-core-permit/integrity/check.py /tmp/jnox-permit-sdk.rs
```

To repeat the independent CRC calculation without compiling the SDK, run these commands from this directory. 두 번째 검사는 Python 표준 라이브러리로 프레임을 구성해 동일한 오류 조합을 검사한다.

```sh
python3 -B permit_crc_oracle.py > /tmp/jnox-permit-oracle.json
diff -u permit_crc_oracle.expected.json /tmp/jnox-permit-oracle.json
```
