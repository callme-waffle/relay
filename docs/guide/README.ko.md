[English](../../README.md) · **한국어**　|　[사용 가이드](usage.ko.md)

![Relay — Self-hosted iPhone notifications](../assets/relay-intro.svg)

**Relay는 iPhone 단축어로 보낸 알림을 내 서버에 모아 검색하고 활용하는 도구입니다.** 예를 들어 배송 알림에서 주문번호만 추출해 두면, 나중에 알림을 지운 뒤에도 주문번호를 찾거나 다른 서비스에 전달할 수 있습니다.

**[프로젝트 내려받기](https://github.com/callme-waffle/relay/archive/refs/heads/main.zip)** · [빠른 설치](#빠른-설치) · [iPhone 연결](usage.ko.md#iphone-연결) · [사용 가이드](usage.ko.md)

## Relay로 할 수 있는 일

- **원하는 알림만 수집합니다.** 단축어에서 앱과 전송 항목을 선택합니다. 기기마다 인증키를 따로 발급하고 수신 결과를 확인할 수 있습니다.
- **필요한 값을 추출합니다.** 보관한 알림으로 규칙을 먼저 시험하세요. 과거 알림에 다시 적용해도 외부로 재전송되지 않습니다.
- **한 규칙을 여러 곳에서 사용합니다.** 추출한 항목을 골라 인공지능 도구에 읽기 권한을 주거나 지정한 웹 서버로 전송할 수 있습니다.
- **보관 범위를 정합니다.** 원본과 추출 결과를 내 서버에 저장하고 기간 또는 용량으로 보관 한도를 설정합니다.

[대시보드](../m4/design/screenshots/dashboard-1440.png) · [모바일 화면](../m4/design/screenshots/dashboard-390.png) · [규칙 편집기](../m4/design/screenshots/editor-1440.png) — 모두 가상 데이터로 촬영했습니다.

## 빠른 설치

macOS 또는 Linux에서 Docker Compose(여러 서비스를 함께 실행하는 도구)와 OpenSSL(인증서 생성 도구)을 준비하세요. Docker가 실행 중이면 iPhone 없이도 첫 알림을 시험할 수 있습니다.

### 1. 프로젝트 내려받기

[압축 파일](https://github.com/callme-waffle/relay/archive/refs/heads/main.zip)을 풀고 터미널에서 `relay-main` 폴더를 여세요. Git을 사용하신다면 다음 명령으로 내려받으세요.

```sh
git clone --branch main https://github.com/callme-waffle/relay.git
cd relay
```

### 2. 서버 시작하기

```sh
sh scripts/prepare-local.sh
docker compose up --detach
docker compose ps
```

첫 번째 명령은 최초 설치 때 한 번만 실행합니다. 관리자 암호와 30일간 유효한 로컬 시험용 인증서가 `private/` 폴더에 생성됩니다. Compose가 `ghcr.io/callme-waffle/relay:latest` 이미지를 내려받습니다. 특정 버전을 고정하거나 첫 공개 이미지 발행 전에 설치하려면 [이미지 버전과 로컬 빌드](usage.ko.md#이미지-버전과-로컬-빌드)를 참고하세요.

### 3. 관리 화면 열기

`admin`(관리)과 `ingest`(수집)가 실행 중이면 [관리 화면](https://127.0.0.1:8443/login)을 열고 `private/admin_password` 파일의 암호로 로그인하세요. 로컬 인증서는 브라우저에서 신뢰 경고가 표시될 수 있습니다.

**기기 관리 → 인증 정보 발급**에서 기기를 등록하세요. 인증키는 한 번만 표시됩니다.

### 4. 첫 알림 보내기

Bash 터미널에서 아래 명령을 실행하세요. 입력을 요청하면 `Bearer`를 제외한 기기 키만 붙여 넣으세요. 입력한 키는 화면에 보이지 않습니다.

```bash
(
  read -rs -p 'Device key: ' key
  printf '\n'
  printf 'Authorization: Bearer %s\n' "$key" | curl -sS \
    --cacert private/tls/cert.pem -H @- -H 'Content-Type: application/json' \
    --data '{"app":"시험 앱","body":"첫 알림"}' \
    https://127.0.0.1:8444/notifications
)
```

응답에 `"status":"accepted"`가 보이면 **기기 관리 → 수신 로그**에서 저장 결과와 원본을 확인하세요. 전송 번호(`delivery_id`)를 생략하면 같은 내용도 매번 새 알림으로 저장됩니다.

> 기본 설치에서는 같은 컴퓨터에서만 접속할 수 있습니다. [iPhone 연결 가이드](usage.ko.md#iphone-연결)에서 내부망 주소와 인증서 설정을 확인하세요. 외부 전송을 켜면 이후 도착하는 알림이 실제 수신처에 전달될 수 있습니다.

## 다음 단계

| 원하는 작업 | 안내 |
|---|---|
| 알림에서 값 추출하기 | [규칙 만들기와 시험](usage.ko.md#규칙을-시험하고-적용하기) |
| 인공지능 도구로 조회하기 | [MCP(도구 연결 규약) 설정](usage.ko.md#로컬-조회-도구-사용) |
| 다른 서버로 결과 보내기 | [수신처별 전송 설정](usage.ko.md#수신처별-전송-설정) |
| 설치 및 연결 오류 확인하기 | [문제 해결](usage.ko.md#연결-문제-확인) |
| 개발 환경에서 시험하기 | [개발 검증](usage.ko.md#개발-검증) |

서버를 멈출 때는 `docker compose stop`, 다시 시작할 때는 `docker compose start`를 사용하세요. 데이터는 Docker의 `storage` 볼륨에 남습니다. 이 볼륨을 삭제하면 관리자 설정과 알림도 삭제됩니다.
