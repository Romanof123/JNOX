# Independent existing-file write verification / 기존 파일 쓰기 독립 검증

All 15 AArch64 QEMU boots passed on fresh images. The three formats each ran a writer, a cold reader, a missing-FLUSH control, an injected FLUSH-error control and a separate file-permission probe. The service and SDK came from a clean checkout of `1b47d889bd028244a11ae9460a82687c21779a55`. The public source has the same Git tree, `267de722230caa36b98f35f09bffabf163f42fe3`. The host repeated 19 core tests and three host-oracle tests. The initial PowerShell-to-WSL launch failed in shell quoting before creating a checkout or launching QEMU. A script file started the measured run. Every guest case completed on its first attempt. [Public source](https://github.com/Romanof123/JNOX/commit/5dd5290e8b7980ba2b99ec78289dcfba07a971bf) · [Observed hashes and QMP counters](observations.json)

| Live guest observation | FAT32 | exFAT | ext4 |
| --- | --- | --- | --- |
| Physical sectors containing the patch | 2052–2053 | 4136–4137 | 8272–8273 |
| File bytes changed / other disk bytes changed | 43 / 0 | 43 / 0 | 43 / 0 |
| Successful writes / written bytes / successful FLUSH | 2 / 1024 / 1 | 2 / 1024 / 1 | 2 / 1024 / 1 |
| Read-only file control | DOS R | DOS R | mode 0444 |
| Host integrity check, exit | fsck.fat -n, 0 | fsck.exfat -n, 0 | e2fsck -fn, 0 |

The app received 43 after updating bytes 509 through 551 of `/media/DOCS/HELLO.BIN`. Each cold boot opened the same modified disk in a fresh read-only VM and returned the entire 11,917-byte file, the 311-byte root file and the zero-length file. Host extraction used mcopy, FATtools or debugfs. Host listings matched before and after, including ext4’s empty formatter-created `lost+found`. Independently scanning each 64 MiB preimage and postimage found precisely 43 differences. Two unique 64-byte anchors from offsets 128 and 640 of the input identified the destination sectors independently of the gate’s computed image. The changed bytes equaled the supplied patch. Both surrounding sectors and all directory and allocation bytes matched the baseline outside the 43 positions.

The package denied the client raw access (-13). A missing path (-2) and a request crossing EOF (-27) preceded each valid write. The cold read-only package denied writes (-30). Absence of negotiated FLUSH returned -95 with zero writes and unchanged disk. An injected FLUSH error returned -5 after two 512-byte writes and one failed FLUSH. Subsequent read and write both returned -5. This backend retained the changed bytes after the failed FLUSH. On separate writable device copies, the host set `mattrib +r`, FATtools `attrib(..., ('+R',))` or ext4 inode mode 0100444. A separately compiled caller read 43 bytes, requested an in-range 43-byte overwrite with 0x8d and received -13, then reread the original bytes. All three permission boots recorded zero write/FLUSH operations and identical disk hashes across the boot.

## Reproduction / 재현

Start in the repository containing this evidence. The commands create a second worktree at the measured public source, run the 12 acceptance boots there, run three permission boots with the distinct caller and audit all three disk images offline. Use a Linux host with the tools listed in the observations and the project's AArch64 build toolchain. The formula supplies the original nested file, root file and patch independently of the gate. Formatter-generated UUIDs and timestamps can vary between runs.

```sh
replay="$(pwd)/verification/native-media/evidence/write-independent"
git worktree add --detach ../iv487-source 5dd5290e8b7980ba2b99ec78289dcfba07a971bf
cd ../iv487-source
test "$(git rev-parse 'HEAD^{tree}')" = 267de722230caa36b98f35f09bffabf163f42fe3
python3 - <<'PY'
from hashlib import shake_256
from pathlib import Path
for tag, size in (("nested", 11917), ("root", 311), ("patch", 43)):
    Path(tag).write_bytes(shake_256(("IV487/orchid/"+tag).encode()).digest(size))
PY
python3 verification/native-media/verify_writes.py iv-output --seed 6f72636869642d343837 --payload nested --root-payload root --patch patch
python3 "$replay/verify_permissions.py" iv-output iv-permissions
python3 "$replay/audit_postimages.py" iv-output
```

The permission runner packages the published [caller source](attribute_probe.rs) against the pinned SDK and reuses the service ELF built by the first gate. Each successful permission boot prints `IV ATTR EACCES READBACK PASS` and its live block counters. The offline audit prints each format’s changed-byte count, physical sectors and sorted namespace. [Three permission boots](verify_permissions.py) · [Whole-image and namespace audit](audit_postimages.py)

위 명령은 검증 자료가 있는 저장소에서 시작한다. 같은 소스 트리를 별도 작업 디렉터리에 고정한 뒤 기본 인수 12회, 독립 호출 앱의 권한 검사 3회를 실행한다. 마지막 명령은 VM을 부팅하지 않고 세 디스크의 변경 바이트·경로 목록·호스트 파일과 콜드 리더 해시를 대조한다.

The qualified operation is an in-place overwrite of an existing allocated regular file. FAT32 used ASCII 8.3 names and one sector per cluster. exFAT used a clean single-FAT volume with 4 KiB clusters and initialized file data. ext4 used 4 KiB blocks, 256-byte inodes and `extent,filetype` only. The guest destinations in these fixtures consisted of adjacent sectors. Nonadjacent-sector preflight has core-test coverage. Growth, creation, deletion, rename, truncation, physical-media power loss, journaled ext4 and general crash recovery require separate qualification.

독립 검증자는 새 FAT32·exFAT·ext4 이미지에서 형식별로 5회씩 총 15회 부팅했다. 실제 앱이 기존 파일의 509~551번째 바이트를 바꾸고 장치 플러시 뒤 43을 반환받았다. 새 읽기 전용 VM과 외부 호스트 도구로 모든 파일을 확인했다. 세 이미지 모두 전체 64 MiB 중 지정한 43바이트만 바뀌었다. 디렉터리 목록을 대조했고 세 파일시스템 검사기는 모두 종료 코드 0을 반환했다.

세 형식 모두 FLUSH 미지원 시 쓰기 0회와 오류 -95를 관찰했다. FLUSH 실패를 주입하면 두 섹터를 쓴 뒤 -5가 반환됐고 이후 같은 세션의 읽기와 쓰기도 -5였다. 이 백엔드는 실패 뒤에도 변경된 데이터를 보존했다. 호스트에서 FAT32·exFAT의 읽기 전용 속성과 ext4의 0444 모드를 설정하자 별도 앱의 쓰기는 -13을 반환했다. 읽기는 계속 가능했고 장치 쓰기·플러시 횟수는 0이었다. 검증 범위는 명시한 기능 조합에서 기존 파일에 할당된 범위의 덮어쓰기다. 파일 생성·확장·축소·삭제·이름 변경, 일반 저널 ext4, 실물 매체 정전과 충돌 복구는 별도 검증 대상이다.
