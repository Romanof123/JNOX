# Deploy a named IPC policy / 이름 기반 IPC 정책 배포

The native three-process profile lets the package owner set the maximum permitted IPC routes and the trusted Ed25519 public key. After the package is built, the policy signer can change which of those routes are active by deploying a signed 128-byte file. The signer needs the package's `policy-identities.json`, which binds each name and slot to its executable SHA-256 and records the permitted routes.

## Build and deploy

1. Create an Ed25519 signing key in a private directory. Use OpenSSL 3 and Python 3. The example creates a new directory and keeps its private key outside the checkout. Protect the key with the signing environment's usual access controls.

   ```sh
   signing_dir=$(mktemp -d)
   openssl genpkey -algorithm ED25519 -out "$signing_dir/issuer.pem"
   python3 tools/service_policy.py export-public --private-key "$signing_dir/issuer.pem" --out "$signing_dir/issuer.raw"
   ```

2. For the A/B example, package the three executables in slot order `alpha`, `beta`, `echo`. Add `--policy-app-name alpha --policy-app-name beta --policy-app-name echo`, `--ipc-route 0:2 --ipc-route 1:2`, `--policy-pubkey "$signing_dir/issuer.raw"` and `--policy-generation-floor 1` to the native package build. Use the resulting `policy-identities.json` for both policy files.

3. Sign and inspect the two example policies. `pkg` is the output directory from that build.

   ```sh
   pkg=/path/to/package-output
   python3 tools/service_policy.py compile examples/deploy-policy/policy-a.txt --manifest "$pkg/policy-identities.json" --private-key "$signing_dir/issuer.pem" --out policy-a.bin
   python3 tools/service_policy.py compile examples/deploy-policy/policy-b.txt --manifest "$pkg/policy-identities.json" --private-key "$signing_dir/issuer.pem" --out policy-b.bin
   python3 tools/service_policy.py inspect policy-a.bin --manifest "$pkg/policy-identities.json" --public-key "$signing_dir/issuer.raw"
   python3 tools/service_policy.py diff policy-a.bin policy-b.bin --manifest "$pkg/policy-identities.json" --public-key "$signing_dir/issuer.raw"
   ```

   Expected difference

   ```text
   generation 1 -> 2
   - allow alpha echo call
   + allow beta echo call
   ```

4. Start the packaged AArch64 kernel with QEMU's `-fw_cfg name=opt/org.jnox/ipc-policy,file=policy-a.bin`. To deploy B, boot the same kernel with `file=policy-b.bin`. The kernel checks its embedded key, identity digest, route ceiling and minimum generation before enabling signed IPC routes. The generation floor is fixed in the package. Both A and B satisfy a floor of 1, including a subsequent boot with A.

## Text and permissions

Each file starts with `version 1` and `generation N`, where `N` is a positive decimal 64-bit integer. Subsequent lines use `allow APP SERVICE call`. Blank lines and `#` comments are accepted. Names are case-sensitive. A declaration gives that application permission to call that service through synchronous IPC. Individual message values and service-specific methods remain the responsibility of the service. Omitted routes are denied. A header with no declarations grants zero calls. The compiler rejects repeated declarations, unknown names, other operations and routes outside the package ceiling.

`inspect` and `diff` take the trusted public key and manifest as inputs. They authenticate the signature and check the package binding before printing permissions. ELF rebuilds that change an identity or changes to the route ceiling require compiling and signing against the resulting manifest.

## 한국어

패키지를 만들 때 앱 이름·슬롯·실행 파일 해시, 허용 가능한 최대 IPC 경로, 신뢰할 공개 키와 최소 세대를 정한다. 빌드 결과의 `policy-identities.json`을 사용해 운영자가 텍스트 정책을 서명한다. 서명용 개인 키는 빌드 결과와 배포 파일에서 제외한다.

각 파일의 첫 두 줄은 `version 1`과 `generation N`이다. 이후에는 한 줄마다 `allow 앱이름 서비스이름 call`을 선언한다. 위의 A는 `alpha`만, B는 `beta`만 `echo`를 호출하도록 허용한다. 생략한 경로는 거부된다. 호출 허용은 해당 서비스에 대한 동기 IPC 단위이며, 메시지별 권한은 서비스에서 확인한다.

`compile`로 서명된 정책을 만들고, `inspect`로 서명과 패키지 연결을 확인한 뒤 적용할 권한을 읽는다. `diff`는 두 정책을 모두 검증하고 제거·추가된 경로를 표시한다. 같은 커널을 재부팅할 때 QEMU의 `opt/org.jnox/ipc-policy`에 B 파일을 넣으면 정책을 교체할 수 있다. 패키지의 최소 세대가 1이면 A와 B가 모두 허용된다.
