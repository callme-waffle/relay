# M1-S2-T2 · 기술 비교와 한 대에서의 설치 절차

**기술 선정 완료 · 사용자 승인** · Python과 FastAPI, Jinja2 서버 화면, SQLite와 저장형 작업 대기열, RE2, Docker Compose를 채택했습니다. [배치 설계](M1-S2-T1-deployment-architecture.md)에 따라 Mac에서 시작해 별도 `100.0.X.X` 내부망에 배포합니다. [구현 계획](../implementation-plan.md)에 따른 한 대 기준 시험 절차를 아래에 정리했습니다. 배포 장비의 운영체제와 성능은 아직 확인하지 않았습니다.

## 승인된 구성과 대안

| 영역 | 선정 기술과 이유 | 대안과 선택을 재검토할 조건 |
|---|---|---|
| 서버 | Python과 [FastAPI](https://fastapi.tiangolo.com/tutorial/body/)로 입력 검증과 웹 화면을 한 프로그램에서 관리합니다. [공식 Python 도구 개발 라이브러리](https://modelcontextprotocol.io/docs/sdk)를 이용해 인공지능 조회 규약(MCP)을 연동할 수 있습니다. | [Kotlin과 Spring Boot](https://docs.spring.io/spring-boot/reference/features/kotlin.html)는 컴파일 단계에서 타입을 검사하고 Spring 생태계를 활용할 수 있으나 별도 빌드 환경이 필요합니다. TypeScript와 [Node.js](https://nodejs.org/en/learn/asynchronous-work/dont-block-the-event-loop)는 화면과 언어를 통일하기 좋으나 연산이 긴 작업은 요청 처리를 막지 않도록 분리해야 합니다. |
| 관리 화면 | [Jinja2](https://fastapi.tiangolo.com/advanced/templates/)로 서버에서 화면을 생성합니다. 기기 등록, 검색, 설정 폼을 같은 서버에서 제공해 별도 화면 빌드를 줄입니다. | [React](https://react.dev/learn/creating-a-react-app)는 규칙 편집 중 복잡한 상태를 관리하기 좋습니다. 화면 전용 빌드·의존성이 늘어나므로 실시간 편집 요구가 커질 때 재검토합니다. |
| 저장소 | [SQLite](https://www.sqlite.org/whentouse.html)를 서버의 로컬 영구 저장 공간에 둡니다. 별도의 데이터베이스 서버가 필요 없습니다. [동시 쓰기는 한 번에 하나](https://www.sqlite.org/lang_transaction.html)로 제한됩니다. | [PostgreSQL](https://www.postgresql.org/docs/current/mvcc-intro.html)은 동시 수정이 많을 때 유리하지만 서버 운영과 백업 관리가 추가됩니다. 수집과 재처리가 반복해서 서로 지연되거나 서버 여러 대가 필요하면 재검토합니다. |
| 후속 작업 | SQLite에 처리 대기 내역을 기록하고 작업 처리기가 가져갑니다. 원본 저장과 작업 등록을 한 번에 확정하면 재시작 후 대기 내역을 찾을 수 있습니다. 완료 처리 전 중단과 재시도 기준은 따로 정해야 합니다. | [서버 메모리의 후속 작업](https://fastapi.tiangolo.com/tutorial/background-tasks/)은 간단하지만 종료 시 대기 내역을 잃을 수 있습니다. 별도 대기열 서비스는 처리기를 늘리기 좋으나 설치 구성 요소와 장애 지점이 늘어납니다. |
| 정규식 | [RE2](https://github.com/google/re2)를 [google-re2](https://pypi.org/project/google-re2/)로 호출합니다. 고정된 식에 대해 입력 길이에 비례해 검색하며 [이름을 붙인 추출 그룹](https://github.com/google/re2/blob/main/doc/syntax.txt)을 지원합니다. 역참조와 전후방 탐색은 지원하지 않습니다. | [Python 기본 re](https://docs.python.org/3/library/re.html)는 더 다양한 문법을 지원하지만 일부 식에서 계산이 길어질 수 있어 별도 실행 차단 수단이 필요합니다. RE2에서 지원하지 않는 문법이 필수일 때 재검토합니다. |
| 설치 | [Docker Compose](https://docs.docker.com/compose/intro/compose-application-model/)로 실행 환경과 영구 저장 공간을 함께 정의합니다. 로컬과 내부망에서 같은 절차를 쓸 수 있습니다. | Python 가상 환경에 직접 설치하면 컨테이너 실행 도구가 필요 없지만 장비마다 Python 버전, RE2 설치와 자동 시작 설정을 따로 관리해야 합니다. |

역참조는 앞에서 찾은 문구를 식 안에서 다시 대조하는 기능입니다. 전후방 탐색은 앞뒤에 특정 문구가 있는지만 검사하는 기능입니다. RE2를 선택해도 식 길이, 입력 크기, 실행 시간과 메모리 제한을 별도로 두고 잘못된 문법과 자원 한도 초과를 구분해야 합니다. 지원하지 않는 식을 다른 실행기로 자동 전환하지 않는 안입니다.

## 설치와 검증 절차

아래는 M2 이후 실행 파일과 배포 설정이 준비됐을 때의 절차입니다. 현재 저장소에는 실행할 서버나 Compose 설정이 없습니다. 명령은 구성 파일이 있는 디렉터리에서 실행하는 것으로 가정합니다.

1. **기반 확인** · 대상 장비에서 `docker --version`, `docker compose version`, `docker info`로 도구와 실행 서비스 상태를 확인합니다. 해당 장비에서 사용할 Python과 RE2의 호환성을 확인한 뒤 의존성 버전을 고정합니다.
2. **설정 준비** · 관리자 초기 인증 정보를 저장소 밖에서 준비하고 관리 경로와 수집 경로를 분리합니다. 관리 화면은 서버 자체와 지정된 별도 내부망에서 접근하도록 설정합니다. 허용할 네트워크 범위는 실제 배포 환경에서 확인합니다. 수집과 관리 모두 각 기기에서 신뢰할 수 있는 인증서를 사용합니다. SQLite 파일과 관련 기록은 같은 장비의 영구 저장 공간에 둡니다. 로컬 수집 시험에는 OpenAI 인증 키가 필요하지 않습니다.
3. **구성 검사와 실행** · `docker compose config --quiet`로 구성을 검사한 뒤 `docker compose up --build --detach`로 시작합니다. `docker compose ps`에서 실행 상태를 확인합니다. [Compose 시작 안내](https://docs.docker.com/compose/gettingstarted/)
4. **접근과 보존 시험** · 서버 자체에서 관리자 로그인을 확인합니다. 등록한 시험 기기의 가상 알림 한 건과 관리자 설정을 확인한 뒤 `docker compose restart`를 실행합니다. 같은 설정과 원본 한 건이 남고 폐기한 기기의 요청은 저장되지 않아야 합니다.
5. **내부망 배포 확인** · 배포 장비에서 위 절차를 반복합니다. 별도 내부망의 다른 기기에서 관리자 로그인 후 조회·설정이 가능해야 합니다. 로그인 전이나 수집용 기기 인증 정보만 제시한 경우에는 관리 기능을 사용할 수 없어야 합니다. 내부망 밖에서는 관리 화면 접속 자체가 차단돼야 합니다. iPhone으로 가상 자료를 전송해 수집 경로를 확인하고 망을 벗어나면 외부로 잘못 전달되지 않는지 확인합니다. 실제 토스 데이터와 인공지능 서비스 연결은 별도 검증합니다.
6. **시험 종료** · `docker compose stop`으로 실행을 멈춥니다. 영구 저장 공간은 삭제하지 않습니다.

## M1에서 실제로 확인한 범위

| 점검 | 결과 | 판정 한계 |
|---|---|---|
| 로컬 명령 | Docker 29.9.2, Docker Compose 5.6.1, Python 3.9.6, SQLite 3.51.0. Compose 도움말에서 구성 검사·시작·재시작 명령을 확인했습니다. | 실행 서비스와 배포 서버의 동작은 미검증입니다. 로컬 버전은 제품 버전 지정이 아닙니다. |
| SQLite 메모리 시험 | 임시 표에 두 건을 묶어 쓴 뒤 전체 취소하면 0건, 다시 두 건을 확정하면 2건이 남았습니다. | 저장 단위의 기본 동작만 확인했습니다. 실제 수집, 중복 판정, 장애 복구나 디스크 보존 시험은 아닙니다. |
| Python 라이브러리 | 현재 기본 Python 환경에서 fastapi, jinja2, re2, mcp 모듈을 찾지 못했습니다. | 새 패키지를 설치하지 않았습니다. 실제 실행과 호환성 검사는 후속 구현 단계에 남습니다. |

## 남은 결정과 선행 조건

- 사용자는 관리 화면을 서버 자체와 별도 내부망에서 사용하도록 지정했습니다. OpenAI의 비공개 도구 연결 방식은 아직 미확정입니다.
- 원본과 작업을 함께 저장한 뒤 수신 성공을 응답하는 시점 등 계획서의 제안은 별도 결정 사항입니다. 이 문서는 보관·실패·재처리 정책을 확정하지 않습니다.
- M1-S2-T2의 기술 선정과 시험 절차 작성은 끝났습니다. M1-S3-T1은 M1-S1-T2의 실기기 검증이 끝난 뒤 시작합니다.
