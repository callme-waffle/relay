# M3 종료 보고 · 사용자 정의 규칙으로 알림 처리

## 목표와 달성 결과

**승인한 로컬 범위에서 완료했습니다.** 관리자가 보관 원본으로 작성 중인 규칙을 시험하고, 새 알림의 수신 당시 활성 버전별 결과를 독립적으로 조회할 수 있습니다. [사용 방법](../../README.md)과 [계획서](../implementation-plan.md)를 참고하세요. M2 종료 커밋 `c0382cb`에서 `feat/m3-notification-rules`를 분기했습니다.

## 계획 대비 결과

| 작업 번호 | 계획 | 실제 수행 내용 | 검증 결과 | 커밋 번호 | 상태 |
|---|---|---|---|---|---|
| [M3-S1-T1](M3-S1-T1-rule-engine.md) | 조건 검사와 추출 | RE2 실행 분리, 이름 있는 추출과 한도 | 문법·한도·누락 구분 통과 | 992f5da, ff4023e, a6633da | 완료 |
| [M3-S1-T2](M3-S1-T2-failure-policy.md) | 실패 동작 | 무시·기록·전달 대상 판정 | 불일치·미허용 차단 통과 | 8456819, dd5c132 | 완료 |
| [M3-S2-T1](M3-S2-T1-rule-management.md) | 규칙 관리 | 편집·불변 버전·활성 전환 | 변경 충돌과 이력 보존 통과 | 76d3483, 04b06d0, ab3486f, baa95c2, 5b627ed | 완료 |
| [M3-S2-T2](M3-S2-T2-rule-preview.md) | 규칙 시험 | 최근 원본 선택 및 번호 입력, 미리보기 | 정식 변경·발송 없음, 삭제 경합 통과 | 0840cfa, f820cc2, c1dc0e4, ff9a893, 38ea8ab, e9f4d8b | 완료 |
| [M3-S3-T1](M3-S3-T1-processing.md) | 수신과 독립 실행 | 버전 고정·작업 복구·보관량 합산·연계 삭제 | 가상 사례 8건, 이전·복구·동시 초기화 통과 | ae940dc, 51cbb1b, 227ac18, dae304c, e3f888a | 완료 |
| [M3-S3-T2](M3-S3-T2-results.md) | 통합 조회 | 상세 화면에 수신 당시 버전과 처리 결과 표시 | 성공·실패·불일치 동시 확인 | 05e607c, 877c66c, d990eeb | 완료 |

작업별 문서 취합 커밋은 `da08713`입니다.

## 산출물

- 새 서버 파일은 [서버 폴더](../../src/notification_collector)의 rule_engine.py, rule_policy.py, rules.py, processing.py입니다. database.py, main.py, ingestion.py, retention.py, notifications.py를 수정했습니다.
- [화면 폴더](../../src/notification_collector/templates)에 rules.html, rule_form.html, rule_versions.html, rule_preview.html을 추가하고 base.html, home.html, detail.html, retention.html과 static/style.css를 수정했습니다.
- [시험 폴더](../../tests)에 test_rule_engine.py, test_rule_policy.py, test_rules.py, test_rule_preview.py, test_processing.py, test_m2_compatibility.py, test_rule_results.py를 추가했습니다. M1 자료와 M2 시험을 유지했습니다.
- pyproject.toml, uv.lock, README.md를 갱신하고 docs/m3에 작업별 문서와 이 보고서를 추가했습니다. Dockerfile과 compose.yaml은 유지했습니다.

## 검증 및 이월

Python 3.12 자동 시험 51건(기존 26건, 신규 25건), 코드와 형식 검사, Compose 설정 검사, 변경 공백 검사에 통과했습니다. 별도 저장 공간과 가상 기기로 Docker 및 Chromium에서 1,220픽셀과 390픽셀 화면을 확인했습니다. 브라우저는 로컬 시험용 자체 서명 인증서 신뢰 오류를 무시했고, 수집 요청은 해당 인증서를 지정해 검증했습니다. 시험 프로젝트들은 중지하고 저장 공간은 유지했습니다. 사용자 운영 데이터에 적용하지 않았습니다.

실제 iPhone 수신과 별도 내부망, 연속 알림, 미리보기 제한, 통신 복구는 미검증입니다. 실제 외부 발송, 인공지능 조회 도구와 과거 재처리는 M4 범위입니다. 신규 규칙이나 변경 버전을 적용한 **뒤에** 팝업으로 과거 적용 여부를 묻기로 승인했습니다. 기존 계획서의 적용 전 선택 흐름보다 이 결정을 우선합니다. 과거 적용을 거절해도 신규 적용은 유지합니다. 연결 변경 영향, 기존 결과 교체와 재처리 오류 처리, 비공개 연결 방식은 M4에서 구체화합니다.
