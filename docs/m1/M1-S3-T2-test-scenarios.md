# M1-S3-T2 · 공통 시험 자료와 기대 결과

[공통 데이터 규격](M1-S3-T1-data-contract.md)에 맞춘 가상 사례 8건입니다. 각 사례는 독립된 빈 저장소, 인증된 시험 기기, 활성 규칙과 연결을 전제로 합니다. 실제 단축어의 [개인정보 대체 예시](../../tests/fixtures/m1/device-sanitized.json)는 별도로 보관합니다.

## 자료 읽는 법

- 각 파일의 맨 바깥 목록에서 한 항목이 한 사례입니다. `requests`는 순서대로 보낼 요청 목록입니다. `device`는 인증된 기기를 나타내는 시험 조건이며 실제 전송 본문은 `input`입니다.
- `rules`는 사용자가 등록했다고 가정한 규칙입니다. `when`으로 대상 앱·발송지와 정규식 조건을 확인한 뒤 `extract`의 이름 있는 항목을 추출합니다. `record`는 실패를 기록하고 원문을 발송하지 않는 설정입니다.
- `tools`와 `targets`는 각각 조회 도구와 가상 수신처입니다. 각 연결은 규칙 번호와 허용 항목을 참조합니다. 첫 배송 사례의 두 도구는 같은 결과에서 서로 다른 항목을 반환합니다. 실제 주소나 인증 정보는 넣지 않았습니다.
- `expected`의 `receipts`는 요청별 신규 접수 또는 중복 판정, `stored`는 남은 원본 수, `jobs`는 등록된 최초 작업 누계입니다. `runs`는 버전별 실행 상태와 저장할 추출 결과, `queries`는 각 도구의 반환 목록, `send_counts`는 대상별 예상 호출 횟수입니다. 작업 완료 후 대기열 길이와 작업 등록 누계를 구분합니다.
- 각 사례의 원본은 신규 접수된 입력 그대로입니다. 이력에 저장할 실패 원인은 `required_missing`(필수 항목 누락)입니다. 규칙 실행의 배열 순서는 비교용이며 실제 실행 순서를 강제하지 않습니다.

## 사례별 합격 기준

| 파일과 사례 | 입력 차이 | 원본 / 작업 | 추출과 조회 | 대상별 호출 |
|---|---|---|---|---|
| [성공](../../tests/fixtures/m1/success.json) · shipping | 계획서의 가상 배송 문구 | 1 / 1 | 주문번호 도구는 문자열 4821, 상태 도구는 배송 시작 | 두 곳 각 1회 |
| [성공](../../tests/fixtures/m1/success.json) · classroom | 다른 앱, 제목 없음, 발송지와 본문 조건 | 1 / 1 | 강의실 도구에 B07만 반환 | 한 곳 1회 |
| [불일치](../../tests/fixtures/m1/unmatched.json) · title-mismatch | 제목 조건만 다름 | 1 / 1 | 추출·실패 처리 없음, 두 도구 모두 빈 목록 | 각 0회 |
| [불일치](../../tests/fixtures/m1/unmatched.json) · other-source | 내용은 같고 출처 앱만 다름 | 1 / 1 | 해당 앱으로 제한한 규칙은 불일치, 원본 유지 | 각 0회 |
| [추출 실패](../../tests/fixtures/m1/extraction-failure.json) · missing-required | 제목 일치, 필수 주문번호 없음 | 1 / 1 | 추출 실패 기록, 두 도구 모두 빈 목록 | 각 0회 |
| [동일 전송](../../tests/fixtures/m1/duplicate-delivery.json) · retry | 같은 요청 두 번 | 1 / 1 | 두 번째는 중복, 각 도구 한 건 | 각 1회 |
| [동일 문구](../../tests/fixtures/m1/identical-notifications.json) · same-content | 기기와 내용이 같고 전송 번호만 다름 | 2 / 2 | 각 도구 두 건 | 각 2회 |
| [독립 실행](../../tests/fixtures/m1/independent-rules.json) · independent | 운송장 추출 실패, 주문번호 성공, 반품 불일치 | 1 / 1 | 성공한 규칙만 두 도구에 결과 제공, 나머지 두 도구는 빈 목록 | 성공 대상 두 곳 각 1회, 나머지 각 0회 |

## 재검사

저장소 최상위에서 아래 명령을 실행합니다. 제공한 가상 자료의 간단한 정규식만 Python 기본 기능으로 대조합니다. 사용자 입력을 실행하는 서버 코드로 사용하지 않습니다. 실제 RE2 실행, 저장소 동시성, 기기 인증, 네트워크 연결, 외부 발송은 검사하지 않습니다.

```sh
python3 - <<'PY'
import json, re
from pathlib import Path

base = Path('tests/fixtures/m1')
names = ['success', 'unmatched', 'extraction-failure', 'duplicate-delivery',
         'identical-notifications', 'independent-rules']
cases = {}
for name in names:
    for case in json.loads((base / (name + '.json')).read_text()):
        assert case['id'] not in cases
        cases[case['id']] = case
assert len(cases) == 8
for name, case in cases.items():
    e = case['expected']
    seen, receipts, runs = {}, [], []
    rules = {r['id']: r for r in case['rules']}
    assert len(rules) == len(case['rules'])
    for req in case['requests']:
        x = req['input']
        key = req['device'], x['delivery_id']
        assert all(key) and set(x) <= {'delivery_id','app','title','subtitle','body','sender','received_at','date_text'}
        if key in seen:
            assert seen[key] == x
            receipts.append('duplicate')
            continue
        seen[key] = x
        receipts.append('accepted')
        for rid, r in rules.items():
            w, p = r['when'], r['extract']
            item = dict(rule=rid, version=r['version'], status='unmatched')
            runs.append(item)
            if any(k in w and x.get(k) != w[k] for k in ('app','sender')):
                continue
            if not re.search(w['pattern'], x.get(w['field'], '')):
                continue
            m = re.search(p['pattern'], x.get(p['field'], ''))
            if m and all(m[k] for k in p['required']):
                item.update(status='success', values=m.groupdict())
            else:
                assert r['on_failure'] == 'record'
                item.update(status='extraction_failed', error='required_missing')
    assert len(seen) == e['stored'] == e['jobs']
    assert receipts == e['receipts'] and runs == e['runs'], name
    for group, field in [('tools','queries'), ('targets','send_counts')]:
        got = {}
        for link in case[group]:
            ref = link['rule']
            assert link['id'] not in got
            pattern = rules[ref]['extract']['pattern']
            assert set(link['fields']) <= set(re.compile(pattern).groupindex)
            rows = [{k: item['values'][k] for k in link['fields']}
                    for item in runs if item['rule'] == ref and item['status'] == 'success']
            got[link['id']] = rows if group == 'tools' else len(rows)
        assert got == e[field], name
    print(name, 'OK')
a, b = cases['same-content']['requests']
assert a['device'] == b['device']
assert a['input']['delivery_id'] != b['input']['delivery_id']
assert dict(a['input'], delivery_id='') == dict(b['input'], delivery_id='')
assert cases['retry']['requests'] == [a, a]
assert cases['shipping']['expected']['queries']['lookup'] == [{'order_no':'4821'}]
assert cases['classroom']['expected']['queries'] == {'room-search':[{'room':'B07'}]}
PY
```

M1 검사 결과는 8건 모두 기대값과 일치했습니다. 후속 구현에서는 이 자료의 입력을 실제 수신 경로에 보내 저장·조회·수신처의 관찰값을 별도로 대조해야 합니다.
