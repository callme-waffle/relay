# M5-S1-T1 · 공개본 신규 설치

**로컬 신규 설치 통과.** 실제 iPhone과 외부 서비스 연결은 별도 검증 대상입니다.

## 출처와 재현

2026-12-30 GitHub 기본 브랜치 main과 복제본 HEAD가 모두 `4e935350f69f68525e83413b989cf02d04f15398`이었습니다. macOS 26.5.2, Docker 29.9.2, Compose 5.6.1, Linux arm64 컨테이너에서 확인했습니다. 다른 운영체제의 호스트는 확인하지 않았습니다.

```sh
git ls-remote --symref https://github.com/callme-waffle/relay.git HEAD refs/heads/main
git clone --depth 1 --branch main https://github.com/callme-waffle/relay.git relay
git -C relay rev-parse HEAD
(cd relay && docker build --pull --no-cache -t relay-m5-a57i:clean .)
```

공개 Dockerfile로 Python 3.12.16, uv 0.12.6, google-re2 1.1.20261208을 설치했습니다. 생성 이미지 목록 식별값은 `sha256:cf4d7fd2631af9605a804965cedbfbd8d3831a91b04509e7e3f7d01b67315707`입니다. 기존 앱 이미지, 개발 환경, 소스 연결을 사용하지 않았습니다. 기본 이미지와 설치 파일의 내려받기는 필요합니다.

기존 서비스 및 이미지 이름과 충돌하지 않도록 빌드와 실행을 분리했습니다. 언어별로 빈 폴더에 복제본을 펼치고 다음 추가 구성을 상위 폴더의 `override.yaml`에 두었습니다.

```yaml
services:
  admin:
    image: relay-m5-a57i:clean
  ingest:
    image: relay-m5-a57i:clean
  query:
    image: relay-m5-a57i:clean
```

```sh
for lang in en ko; do
  mkdir "$lang" && git -C relay archive HEAD | tar -x -C "$lang"
  (cd "$lang" && sh scripts/prepare-local.sh)
done
# 영어 설치 예시입니다. 한국어는 ko, m5a57iko, 28453, 28454를 사용합니다.
cd en
export ADMIN_PORT=28443 INGEST_PORT=28444
export COMPOSE_PROJECT_NAME=m5a57ien COMPOSE_FILE=compose.yaml:../override.yaml
docker compose config --quiet
docker compose up --no-build --detach
docker compose ps
```

## 기대값과 관찰 결과

| 검사 | 기대값 | 관찰 결과 |
|---|---|---|
| 초기화 | 암호·30일 인증서 생성, 재실행 시 보존 | 양쪽 재실행 거부, 인증서 검증 및 로그인 성공 |
| 두 언어의 빠른 설치 예제 | 기기 등록 후 첫 알림 수신, 번호 자동 발급 | 각 안내서 Bash 예제에서 포트만 교체. 양쪽 신규 저장, 고유 번호와 로그·상세 확인 |
| 규칙 시험 및 활성화 | 영어 order_id 4821, 한국어 종류 알림 | 두 미리보기 일치. 변경 검토·확정 후 새 알림 전송 |
| 로컬 도구 | 한 규칙에서 번호와 상태를 분리 | 배송 예문을 별도 규칙으로 등록. 네트워크 없는 query에서 목록 2개, 결과 4821과 배송 시작만 각각 반환. 같은 번호 재요청은 중복 |
| 전송 | 신규 1건에 수신처별 1건, 중복 추가 0건 | 양쪽 가상 요청 미리보기 확인. 각 설치의 시험 복사본에서 암호화 수신처 두 곳에 기대값만 각각 1건 도착 |

마지막 전송 검사는 [기존 통합 시험](../../tests/test_m4_integration.py)과 같이 접속 경로만 시험 서버로 고정했습니다. 새 이미지의 네트워크 없는 일회성 query 컨테이너에서 SQLite 복사본에 시험 대상 두 곳을 활성화하고 수신 저장·규칙 실행·전송을 호출했습니다. 최초 시험에서 인증서 연결 누락으로 중단되어 시험 인증서 폴더를 읽기 전용으로 연결한 뒤 재검증했습니다. 일반 설치의 사설 주소 차단은 유지했습니다. 외부 주소나 실서비스로 전송하지 않았습니다.

## 별도 회귀 검사

공개 복제본에서 별도 Python 3.12.14 환경을 만들었습니다. `uv sync --frozen` 후 `.venv/bin/python -m pytest -q` 결과 92건 통과(36.57초), M1 가상 8개 사례를 포함합니다. 로컬에 설치된 Playwright 모듈 경로를 NODE_PATH에 지정하고 `node tests/browser/relay.cjs`를 실행했습니다. 375·390·430·768·1280·1440픽셀에서 지정 영역 차이 0건, 빈 화면·인증·키보드·대화상자 검사 통과입니다. 신규 설치의 근거와 별도로 집계합니다.
