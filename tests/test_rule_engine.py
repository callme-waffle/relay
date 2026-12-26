import pytest

from notification_collector import rule_engine as engine


@pytest.fixture
def rule():
    return {
        "when": {"sender": "발신", "field": "title", "pattern": "안내"},
        "extract": {
            "field": "body",
            "pattern": r"(?P<번호>\d+)(?P<label>[a-z]+)?",
            "required": ["번호"],
        },
    }


def test_extract(rule):
    payload = {"sender": "발신", "title": "첫 안내", "body": "007 9abc"}
    assert engine.execute(rule, payload) == {"status": "success", "values": {"번호": "007"}}
    for missing in [None, "", "  ", "다른 발신자"]:
        assert engine.execute(rule, dict(payload, sender=missing)) == {"status": "unmatched"}
    assert engine.execute(rule, dict(payload, body=" "))["error"] == "required_missing"
    rule["extract"]["required"] = []
    assert engine.execute(rule, dict(payload, body=" "))["error"] == "no_values"


@pytest.mark.parametrize(
    "pattern, error",
    [
        ("(", "invalid_pattern"),
        ("(?=x)", "invalid_pattern"),
        ("가" * 1366, "pattern_limit"),
        ("(?P<a>x)(?P<a>y)", "duplicate_name"),
    ],
)
def test_validation(rule, pattern, error):
    rule["when"]["pattern"] = pattern
    assert engine.execute(rule) == {"status": "error", "error": error}


def test_limits(rule, monkeypatch):
    sample = {"sender": "발신", "title": "안내", "body": "x" * 65535 + "1"}
    assert engine.execute(rule, sample)["status"] == "success"
    sample["body"] += "2"
    assert engine.execute(rule, sample)["error"] == "field_limit"
    assert engine.execute(rule, dict(sample, title=None))["status"] == "unmatched"
    monkeypatch.setattr(engine, "TIMEOUT", 0.000001)
    assert engine.execute(rule)["error"] == "time_limit"
    monkeypatch.setattr(engine, "MAX_MEMORY", 128)
    with pytest.raises(engine.RuleError, match="memory_limit"):
        engine.compile_part({"field": "body", "pattern": "x" * 500})
