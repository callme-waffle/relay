# M5-S5-T2 · 첫 공개 배포판 검증 절차

**현재는 발행 전입니다.** 아래 절차는 자동화 변경의 main 병합 후 첫 발행 승인을 받았을 때 사용합니다. 이미지 배포와 실기기 출시 판단(M5-S6)을 분리합니다.

## 1. 버전과 권한

- [프로젝트 설정](../../pyproject.toml)의 version을 기준으로 정합니다. 일반 버전 예시는 `0.3.0`, 후보 예시는 `1.0.0-rc.1`입니다. 다음 버전부터는 설정을 변경하고 `uv lock`으로 잠금 파일을 갱신한 뒤 함께 검토합니다. 후보의 잠금 표기는 `1.0.0rc1`입니다.
- `main`에 반영된 대상 커밋과 [자동 검사](../../.github/workflows/ci.yaml) 성공 여부를 확인합니다. 버전 태그를 등록할 수 있는 작업자를 제한하고, 등록 후 이동·삭제를 막도록 GitHub 저장소 규칙을 점검하세요. 자동화의 중복 검사는 이 경로를 통하지 않는 직접 쓰기까지 통제하지 않습니다.
- [발행 작업](../../.github/workflows/release.yaml)은 이 저장소의 새 `v*` 태그에만 반응합니다. 이미지 작업에 저장소 내용과 패키지 쓰기 권한이 필요합니다. 게시 단계에서 GitHub가 발급한 단기 인증 정보를 사용합니다. 기존에 같은 이름의 이미지가 있으면 연결된 저장소와 접근 권한을 확인하세요.

## 2. 승인 후 발행

```sh
git fetch origin main --tags
git show -s --format='%H %s' origin/main
git show origin/main:pyproject.toml
git ls-remote origin refs/tags/v0.3.0
```

태그가 없는지, 병합한 배포 대상과 프로젝트 버전이 맞는지 확인합니다. 아래 마지막 명령이 실제 발행을 시작합니다. 검토한 전체 커밋 번호를 `REVIEWED_COMMIT` 변수에 지정하세요.

```sh
git tag -a v0.3.0 "${REVIEWED_COMMIT:?Set REVIEWED_COMMIT first}" -m "Relay v0.3.0"
git push origin refs/tags/v0.3.0
```

1. 태그·잠금 파일·프로젝트 설정과 main 이력 검사, 전체 테스트, Linux AMD64와 ARM64 빌드, 양쪽의 가상 알림 검사가 차례로 통과하는지 확인합니다.
2. 발행 작업은 저장소 태그 목록을 조회해 버전과 커밋 중복을 검사합니다. 두 플랫폼을 포함한 이미지의 고유 식별값을 태그별로 대조한 후 GitHub Release에 발행 기록을 생성합니다. 첫 일반 버전부터 `latest`를 부여하고, 과거 버전과 출시 후보는 이 태그를 변경하지 않습니다.
3. [GitHub 패키지 안내](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)에 따라 초기 비공개 상태를 확인합니다. 게시물에 비밀 자료나 사용자 원본이 없는지 검토한 후 대상 패키지 `callme-waffle/relay`의 공개 범위를 Public으로 전환합니다.
4. 여러 태그와 출시 기록 작성은 각각 별도 요청입니다. 중간에 실패하면 이미 게시된 태그가 남을 수 있습니다. 저장소의 실제 태그, 이미지 식별값, 소스 커밋과 출시 기록을 대조하세요. 같은 버전 덮어쓰기나 태그 강제 이동은 피하고, 부분 발행 복구 범위를 먼저 확정하세요.

## 3. 인증 없는 새 설치

기존 인증 설정과 이미지 캐시가 없는 별도 장비 또는 가상 머신을 사용합니다. 두 플랫폼에서 각각 다음을 확인합니다.

```sh
git clone --branch v0.3.0 --depth 1 https://github.com/callme-waffle/relay.git relay-check
cd relay-check
sh scripts/prepare-local.sh
printf 'RELAY_VERSION=0.3.0\n' > .env
docker compose config --quiet
docker compose pull admin ingest
docker compose up --no-build --pull never -d
docker compose ps
docker buildx imagetools inspect ghcr.io/callme-waffle/relay:0.3.0
docker buildx imagetools inspect ghcr.io/callme-waffle/relay:latest
```

- 이미지 목록의 식별값이 버전·커밋·최신 태그와 출시 기록에서 일치하는지 확인합니다. 이후 일반 버전이 발행됐다면 최신 태그는 가장 높은 일반 버전과 비교합니다.
- [한국어 안내](../guide/usage.ko.md)에 따라 로그인, 기기 발급, 가상 요청, 규칙 등록, 신규 수신, 원본 조회 및 조회 도구 호출을 순서대로 검사합니다.
- `docker compose restart` 후 같은 번호·내용으로 재요청하고 중복 판정, 원본 수, 조회 결과 보존을 확인합니다. 시험에는 가상 자료와 전용 저장 공간을 사용합니다.
- 두 종류의 실제 장비와 에뮬레이션 결과를 구분합니다. 실행 번호, 커밋, 이미지 식별값, 테스트 결과와 실패 지점을 기록합니다. 공개 다운로드와 신규 설치 검증 후에만 M5-S5-T2를 완료 처리합니다.
