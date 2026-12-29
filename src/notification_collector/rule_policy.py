"""Decide what a failure means. Only new receipts can forward originals."""

from .rule_engine import execute

ACTIONS = {"record": "오류 기록", "ignore": "무시", "forward": "원본 전달"}
STATUS = {
    "success": "성공",
    "extraction_failed": "추출 실패",
    "unmatched": "조건 불일치",
    "error": "실행 오류",
}
ERRORS = {
    "invalid_rule": "검사 필드와 정규식을 모두 지정해 주세요.",
    "invalid_pattern": "정규식 문법에 오류가 있거나 RE2가 지원하지 않는 표현입니다.",
    "invalid_names": "추출식에 이름 있는 그룹을 만들고 필수 항목이 그 이름과 일치하는지 확인해 주세요.",
    "duplicate_name": "같은 정규식에서 추출 이름을 중복해 사용할 수 없습니다.",
    "pattern_limit": "정규식이 4,096바이트를 넘었습니다.",
    "field_limit": "대상 항목이 65,536바이트를 넘었습니다.",
    "time_limit": "실행 시간이 1초를 넘었습니다.",
    "memory_limit": "정규식 메모리 한도를 초과했습니다.",
    "engine_error": "규칙 실행기를 사용할 수 없습니다.",
    "required_missing": "필수 추출 항목이 비어 있거나 없습니다.",
    "no_values": "추출된 값이 없습니다.",
    "interrupted": "작업이 반복해서 중단되었습니다.",
}


def process(rule, payload, *, source, connections=()):
    if source not in ("new", "test", "reprocess"):
        raise ValueError("알 수 없는 실행 출처")
    result = execute(rule, payload)
    if result["status"] != "extraction_failed":
        return result
    action = rule["on_failure"]
    result["action"] = action
    if action == "ignore" and source != "test":
        result.pop("error")
    if action == "forward":
        result["eligible"] = [
            c["id"]
            for c in connections
            if source == "new"
            and c.get("active") is True
            and c.get("allow_original") is True
            and c.get("rule") == rule["id"]
        ]
    return result
