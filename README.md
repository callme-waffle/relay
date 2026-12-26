# iPhone 알림 보관함

개인이 선택한 앱의 알림을 수집하고 검색합니다. 원본과 최초 처리 작업은 SQLite 파일에 함께 저장합니다. 현재 M2에서는 규칙을 실행하거나 외부로 데이터를 보내지 않습니다. [작업 결과](docs/m2/M2-completion-report.md)와 [입력 규격](docs/m1/M1-S3-T1-data-contract.md)을 참고하세요.

## 한 대에서 로컬 시험하기

Docker Compose와 OpenSSL(인증서 생성 도구)이 필요합니다. 프로젝트 최상위에서 처음 한 번만 실행하세요.

```sh
sh scripts/prepare-local.sh
docker compose config --quiet
docker compose up --build --detach
docker compose ps
```

- 관리 화면은 [https://127.0.0.1:8443](https://127.0.0.1:8443)입니다. 최초 관리자 암호는 본인만 볼 수 있는 환경에서 `private/admin_password` 파일로 확인하세요. 저장소가 초기화되면 파일을 바꿔도 기존 암호가 바뀌지 않습니다.
- 로컬 시험용 인증서는 30일간 유효하며 기기에서 자동 신뢰되지 않습니다. 인증서 확인에는 아래 명령을 사용하세요. 운영과 실기기 연결에는 서버 이름에 맞는 신뢰할 수 있는 인증서를 준비하세요.
- `private/`는 Git에서 제외합니다. 스크립트는 기존 암호와 인증서를 덮어쓰지 않습니다. 인증서를 교체할 때는 전용 폴더의 cert.pem과 key.pem만 읽기 전용으로 연결하세요. 컨테이너 사용자 번호 10001이 두 파일과 초기 암호 파일을 읽을 수 있어야 합니다.
- 두 서비스의 저장 공간은 Compose의 storage 볼륨입니다. `docker compose restart`로 재시작하고 `docker compose stop`으로 중지합니다. 볼륨을 삭제하면 관리자 설정과 원본도 사라집니다.

```sh
curl -fsS --cacert private/tls/cert.pem https://127.0.0.1:8443/login
```

### 첫 수신 시험

1. 로그인 후 **기기 → 인증 정보 발급**을 선택하세요. 기기마다 다른 키를 사용하고 한 번만 표시되는 값을 보관하세요.
2. 아래 예시는 로컬의 가상 전송입니다. Bash에서 기기 키만 입력하세요. 키와 실제 알림을 채팅이나 Git에 복사하지 마세요.

```bash
read -rs -p '기기 키 (Bearer 제외) ' key
printf '\n'
printf 'Authorization: Bearer %s\n' "$key" | curl -sS \
  --cacert private/tls/cert.pem -H @- -H 'Content-Type: application/json' \
  --data '{"delivery_id":"local-001","app":"시험 앱","body":"첫 알림"}' \
  https://127.0.0.1:8444/notifications
unset key
```

3. **기기 → 수신 결과 새로고침**과 **원본**에서 확인하세요. 동일 요청을 반복하면 기존 번호가 반환됩니다. 번호만 바꾸면 별도 원본이 생성됩니다. 원본 검색은 앱 이름 완전 일치와 대소문자를 구분하는 키워드 부분 일치입니다. 기간은 협정 세계시 기준 서버 저장일 양끝을 포함합니다. 검색어가 브라우저 방문 기록에 남을 수 있습니다.
4. **보관 정책**의 두 칸을 비우면 영구 보관합니다. 기간 또는 용량을 입력하고 예상 삭제량을 확인한 뒤 적용하세요. 삭제는 되돌릴 수 없습니다. 자동 정리 검증에는 별도의 시험용 저장 공간만 사용하세요.

### 실기기와 내부망 연결

기본 설정은 두 입구 모두 서버 자체에만 열립니다. 별도 설치에서는 [.env.example](.env.example)을 참고해 Git에서 제외되는 .env에 실제 설정을 넣으세요.

- INGEST_BIND에 서버의 수집용 내부 주소를 지정합니다. 단축어는 iPhone이 접근할 수 있는 암호화된 서버 주소와 수집 포트를 사용합니다. iPhone의 localhost는 iPhone 자신입니다. 기기 화면의 안내에 따라 가상 입력부터 시험하세요.
- 관리자 접속에는 ADMIN_BIND와 ADMIN_NETWORKS(쉼표로 구분한 허용 주소 또는 네트워크 범위)를 지정합니다. 실제 망 크기를 확인하기 전에는 100.0.X.X 전체를 허용하지 마세요. 기본 로컬 연결에만 Docker가 전달하는 게이트웨이 주소를 자동 추가합니다. 내부망에서 출발지 주소가 변환되면 게이트웨이 전체를 허용하지 말고 실제 출발지를 식별할 수 있는 배치와 방화벽을 먼저 확인하세요. 서버 자체와 지정망의 로그인, 망 밖의 차단을 각각 재시험하세요.
- 설정 변경 후 `docker compose up --detach`를 실행하세요. 인증서 폴더는 CERT_DIR, 초기 암호 파일은 ADMIN_PASSWORD_FILE로 지정합니다. 기본 포트 번호는 ADMIN_PORT=8443, INGEST_PORT=8444입니다.

## 개발 검증

Python 3.12와 uv(Python 환경 관리 도구)를 사용합니다.

```sh
uv sync --frozen
uv run --frozen python -m pytest -q
uv run --frozen ruff check src tests
uv run --frozen ruff format --check src tests
```

시험마다 임시 저장소를 생성합니다. M1 자료에서는 수신·원본·등록 작업만 대조합니다. 실제 iPhone과 별도 내부망 시험은 로컬 결과와 구분합니다.
