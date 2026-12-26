"""Evaluate a single rule in a short-lived child. No database or network access."""

import json
import subprocess
import sys
from pathlib import Path

import re2

FIELDS = ("app", "title", "subtitle", "body", "sender", "date_text", "received_at")
MAX_PATTERN = 4096
MAX_FIELD = 65536
TIMEOUT = 1
MAX_MEMORY = 8 * 1024 * 1024


class RuleError(ValueError):
    pass


def compile_part(part):
    if part["field"] not in FIELDS or not part["pattern"]:
        raise RuleError("invalid_rule")
    if len(part["pattern"].encode()) > MAX_PATTERN:
        raise RuleError("pattern_limit")
    options = re2.Options()
    options.max_mem = MAX_MEMORY
    options.log_errors = False
    options.never_capture = True  # Only named captures are output fields.
    try:
        regex = re2.compile(part["pattern"], options)
    except re2.error as exc:
        if "pattern too large" in str(exc):
            raise RuleError("memory_limit") from None
        raise RuleError("invalid_pattern") from None
    if len(regex.groupindex) != regex.groups:
        raise RuleError("duplicate_name")
    return regex


def field(payload, key):
    value = payload.get(key)
    if value is None:
        return None
    if len(value.encode()) > MAX_FIELD:
        raise RuleError("field_limit")
    return value if value.strip() else None


def evaluate(rule, payload):
    when, extract = rule["when"], rule["extract"]
    condition = compile_part(when)
    parser = compile_part(extract)
    names = list(parser.groupindex)
    required = set(extract["required"])
    if not names or not required.issubset(names):
        raise RuleError("invalid_names")
    if payload is None:
        return {"status": "valid", "names": names}
    for key in ("app", "sender"):
        if key in when and field(payload, key) != when[key]:
            return {"status": "unmatched"}
    text = field(payload, when["field"])
    if not text or not condition.search(text):
        return {"status": "unmatched"}
    text = field(payload, extract["field"])
    match = parser.search(text) if text else None
    values = {k: v for k, v in match.groupdict().items() if v and v.strip()} if match else {}
    if not required.issubset(values):
        return {"status": "extraction_failed", "error": "required_missing"}
    if not values:
        return {"status": "extraction_failed", "error": "no_values"}
    return {"status": "success", "values": values}


def execute(rule, payload=None):
    """Without a payload, validate the rule without trying to match it."""
    if payload is not None:
        keys = {rule["when"]["field"], rule["extract"]["field"], "app", "sender"}
        # Never pipe a whole oversized notification to the child. Keep a sentinel
        # for oversized fields so a mismatching condition can still short circuit.
        payload = {k: (payload.get(k) or "")[: MAX_FIELD + 1] for k in keys}
    try:
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve())],
            input=json.dumps([rule, payload], ensure_ascii=False).encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=TIMEOUT,
            check=True,
        )
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        return {"status": "error", "error": "time_limit"}
    except (OSError, subprocess.CalledProcessError, ValueError):
        return {"status": "error", "error": "engine_error"}


if __name__ == "__main__":
    try:
        output = evaluate(*json.load(sys.stdin.buffer))
    except RuleError as exc:
        output = {"status": "error", "error": str(exc)}
    print(json.dumps(output))
