# M1-S2-T1 · 로컬 서버와 원격 접속 경로

**설계 검토 중** · 사용자는 로컬에서 먼저 실행하고 이후 `100.0.X.X` 대역으로 배포하며 OpenAI API(프로그램 연동 규격)를 사용한다고 지정했습니다. 아래는 [구현 계획](../implementation-plan.md)의 접근 경로 설계입니다. 실제 배포, 네트워크 변경, OpenAI 호출은 수행하지 않았습니다.

## 환경과 공개 범위

| 구분 | 근거와 제안 |
|---|---|
| 로컬 실행 | 현재 작업 컴퓨터는 macOS 26.5.2, Apple Silicon 계열입니다. 이 컴퓨터 한 대에서 우선 실행하는 안입니다. 이후 배포 장비가 동일하다고 가정하지 않습니다. |
| iPhone 수집 | iPhone 17에서 토스 알림을 선택했습니다. 컴퓨터와 같은 무선망 또는 두 기기를 연결하는 별도 네트워크에서 컴퓨터의 수집 전용 주소를 사용합니다. |
| 관리 | 초기에는 컴퓨터 자체의 브라우저에서만 로그인하도록 제안합니다. 원격 수집을 허용해도 관리 화면과 저장소는 함께 공개하지 않습니다. 관리자 한 명은 여전히 제안입니다. |
| 인공지능 조회 | OpenAI Responses API에서 허용된 도구만 호출하도록 합니다. 도구를 발견하고 호출하는 표준 규약(MCP)을 사용합니다. 조회 연결 방식은 아래 두 안 중 결정합니다. |
| 이후 배포 | 사용자가 표기한 `100.0.X.X`가 실제 주소 대역인지 가린 예시인지 확인한 뒤 수집 주소와 허용 경로를 정합니다. 주소를 추정하여 요청하지 않습니다. |

### iPhone에서 사용할 주소

[단축어 화면](M1-S1-T1-shortcuts-capabilities.md)에 표시된 `http://localhost:3174`에서 [localhost는 현재 기기 자신](https://www.rfc-editor.org/rfc/rfc6761#section-6.3)입니다. iPhone에서 이 주소를 사용하면 iPhone 내부로 연결됩니다. 포트 번호 3174는 화면에서 본 값이며 서버의 확정 설정이 아닙니다.

1. 컴퓨터 내부 시험에서는 컴퓨터의 브라우저나 시험 도구가 컴퓨터의 로컬 주소를 사용합니다.
2. iPhone으로 시험할 때는 iPhone에서 도달할 수 있는 컴퓨터의 이름과 인증서가 일치하는 암호화된 웹 주소(HTTPS)를 사용합니다. 수집 경로만 해당 네트워크에서 허용합니다. 서버와 실제 경로는 M2에서 구현합니다.
3. [Apple의 단축어 요청 작성 안내](https://support.apple.com/en-lamr/guide/shortcuts/apd58d46713f/ios)에 따라 요청 방식과 본문을 설정할 수 있습니다. 사진에서는 두 설정이 접혀 있어 실제 전송 내용을 판단할 수 없습니다. M1에서는 알림 변수 목록만 확인하며 금융 원문을 보내지 않습니다.

[인터넷 주소 관리 기관의 특수 주소 목록](https://www.iana.org/assignments/iana-ipv4-special-registry/iana-ipv4-special-registry.xhtml)에 따르면 `100.0.X.X`는 표기 그대로라면 표준 사설 대역에 포함되지 않습니다. [Tailscale의 기본 공유 주소 범위](https://tailscale.com/docs/reference/reserved-ip-addresses)는 `100.64.0.0`부터 `100.127.255.255`까지입니다. 이 컴퓨터에 Tailscale 명령이 있어도 두 기기의 연결 여부나 주소 소유권을 알 수 없습니다. 실제로 100.0으로 시작한다면 해당 내부망의 경로 또는 공인 주소의 운영 주체를 확인해야 합니다.

## 배치도 · 비공개 조회 연결 제안

```mermaid
flowchart LR
    phone["iPhone · 토스 단축어"]
    admin["컴퓨터의 브라우저"]
    openai["OpenAI Responses API"]
    target["지정 외부 수신처"]
    subgraph host["로컬 컴퓨터"]
        ingest["수집 전용 입구"]
        console["관리 화면"]
        caller["조회 요청 프로그램"]
        tunnel["OpenAI 터널 연결 프로그램"]
        query["MCP 조회 도구"]
        process["규칙 처리 및 발송"]
        data[("비공개 저장소")]
        ingest --> data
        console --> data
        query --> data
        process <--> data
        tunnel -->|"허용된 도구 호출"| query
    end
    phone -->|"기기 인증 · 수집만"| ingest
    admin -->|"로컬 접속 · 관리자 인증"| console
    caller -->|"조회 요청"| openai
    tunnel -->|"외부로 연결 시작 · 호출 수신과 결과 반환"| openai
    process -->|"신규 수신에 따른 전송"| target
```

화살표는 연결을 시작하는 방향입니다. 터널 프로그램은 로컬에서 OpenAI로 연결한 뒤 같은 통신 경로를 통해 호출을 받아 로컬 도구에 전달합니다. OpenAI가 iPhone 수집 주소에 직접 접속할 필요가 없습니다. 외부 수신처로의 발송은 인공지능 조회와 별개입니다.

### OpenAI 연동 선택지

| 방식 | 이점 | 제약 |
|---|---|---|
| [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) · 권장 | 로컬에서 외부로 연결해 비공개 MCP 도구를 Responses API에 연결합니다. 외부에서 들어오는 조회용 포트를 열지 않아도 됩니다. | 조직의 터널 사용 권한, 연결 프로그램, 외부 통신, 도구 인증 설정이 필요합니다. 현재 계정의 권한은 확인하지 않았습니다. |
| [함수 호출](https://developers.openai.com/api/docs/guides/function-calling)과 로컬 MCP 호출을 중계 | 로컬 프로그램이 모델의 요청을 검사한 뒤 허용된 MCP 도구를 호출할 수 있습니다. | 도구 목록과 권한을 반영하고 응답을 돌려주는 중계 코드를 관리해야 합니다. 함수만 제공하면 계획서의 MCP 연동 시험을 충족하지 못합니다. |

[공개 원격 MCP 방식](https://developers.openai.com/api/docs/guides/tools-connectors-mcp)은 인터넷에서 접근할 수 있는 서버가 필요합니다. 사용자가 인터넷 공개를 지정하지 않아 기본안에서 제외합니다. 터널 사용 시에도 조회 결과가 OpenAI로 전달되므로 도구별로 반환할 항목을 제한하고 실제 전송 전 허용 범위를 확인합니다.

## 권한표와 검증 기준

| 주체 | 허용 범위 | 후속 실환경 검증 |
|---|---|---|
| 등록된 iPhone | 인증된 알림 제출만 허용 | 기기에서 수집 경로만 도달하는지, 권한 폐기 후 저장이 거부되는지 확인 |
| 관리자 | 로컬 로그인 후 웹 화면에서 조회·설정 | 컴퓨터에서 로그인하고 iPhone과 외부에서는 관리 화면 연결이 차단되는지 확인 |
| 조회 도구 사용자 | 권한이 있는 도구와 지정된 항목만 허용 | 두 도구의 반환값과 권한 회수 전후 결과를 비교하고 미지정 원문이 없는지 확인 |
| 외부 수신처 | 사용자가 선택한 전송 항목만 수신 | 알림 본문이 목적지를 바꾸지 못하는지, 시험·재처리로 발송되지 않는지 확인 |
| 서버 내부 구성 요소 | 기능별 저장소 접근 | 관리 화면, 저장소, 조회 도구가 수집 경로에 함께 노출되지 않는지 확인 |

[웹 서비스 보안 지침](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html)과 [MCP 웹 전송 규격](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http)에 따라 경로마다 권한을 검사하고, 조회 연결은 요청 출처를 검증합니다. 기기 인증 정보와 관리자 계정, 조회 권한, OpenAI 인증 키를 분리합니다. OpenAI 인증 키는 단축어에 넣지 않습니다.

현재 확인 범위는 배치도와 권한표의 설계 대조입니다. 배포망의 의미와 제안한 접근 범위가 확정되면 M1-S2-T2에서 기술 구성과 설치 방식을 비교합니다.
