import json
from pathlib import Path

from notification_collector.rule_policy import process


def test_failure_actions():
    case = json.loads((Path(__file__).parent / "fixtures/m1/extraction-failure.json").read_text())[
        0
    ]
    rule = case["rules"][0]
    payload = case["requests"][0]["input"]
    assert process(rule, payload, source="new") == {
        "status": "extraction_failed",
        "error": "required_missing",
        "action": "record",
    }
    rule["on_failure"] = "ignore"
    assert process(rule, payload, source="new") == {
        "status": "extraction_failed",
        "action": "ignore",
    }
    assert process(rule, payload, source="test")["error"] == "required_missing"
    rule["on_failure"] = "forward"
    allowed = {"id": "a", "rule": rule["id"], "active": True, "allow_original": True}
    connections = [
        allowed,
        dict(allowed, active=False),
        dict(allowed, rule="other"),
        dict(allowed, allow_original=False),
        {"id": "b", "rule": rule["id"], "active": True},
    ]
    assert process(rule, payload, source="new", connections=connections)["eligible"] == ["a"]
    assert process(rule, payload, source="new")["eligible"] == []
    for source in ("test", "reprocess"):
        assert process(rule, payload, source=source, connections=connections)["eligible"] == []
    assert process(rule, {}, source="new", connections=connections) == {"status": "unmatched"}
    rule["when"]["pattern"] = "("
    assert process(rule, payload, source="new", connections=connections) == {
        "status": "error",
        "error": "invalid_pattern",
    }
