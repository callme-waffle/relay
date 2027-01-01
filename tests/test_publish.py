"""Registry and GitHub commands are replaced with local observations only."""

import json
import subprocess

import pytest

from scripts import publish

AUTH = (200, {"token": "test-only"}, None)
EMPTY = (404, {"errors": [{"code": "NAME_UNKNOWN"}]}, None)
NEXT = f'<{publish.TAGS}?last=0.3.0>; rel="next"'


def registry(monkeypatch, *responses):
    calls = []
    sequence = iter(responses)

    def get(path, authorization):
        calls.append((path, authorization.split()[0]))
        return next(sequence)

    monkeypatch.setattr(publish, "get", get)
    return calls


def test_first_publication_and_paginated_registry(monkeypatch):
    registry(monkeypatch, AUTH, EMPTY)
    assert publish.existing_tags("test", "secret") == set()
    page = {"name": publish.REPOSITORY, "tags": ["0.3.0"]}
    calls = registry(monkeypatch, AUTH, (200, page, NEXT), (200, dict(page, tags=["0.4.0"]), None))
    assert publish.existing_tags("test", "secret") == {"0.3.0", "0.4.0"}
    assert calls[-1] == (publish.TAGS + "?last=0.3.0", "Bearer")


@pytest.mark.parametrize(
    "responses",
    [
        [(403, {}, None)],
        [AUTH, (404, {}, None)],
        [AUTH, (500, {}, None)],
        [AUTH, (200, {"name": publish.REPOSITORY, "tags": []}, "unexpected")],
        [AUTH, (200, {"name": publish.REPOSITORY, "tags": []}, NEXT), EMPTY],
    ],
)
def test_registry_failures_block_publication(monkeypatch, responses):
    registry(monkeypatch, *responses)
    with pytest.raises(RuntimeError):
        publish.existing_tags("test", "secret")


def record(monkeypatch):
    commands = []

    def run(args, check):
        assert check
        commands.append(args)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(publish, "index_digest", lambda ref: "sha256:" + "a" * 64)
    return commands


@pytest.mark.parametrize(
    ("version", "existing", "latest", "candidate"),
    [
        ("0.3.0", set(), True, False),
        ("0.3.1", {"0.4.0", "latest"}, False, False),
        ("1.0.0-rc.1", {"0.4.0", "latest"}, False, True),
    ],
)
def test_publish_order(monkeypatch, version, existing, latest, candidate):
    commands = record(monkeypatch)
    publish.publish(version, "abc", existing)
    expected = [version, "sha-abc"] + (["latest"] if latest else [])
    assert [c[2] for c in commands if c[:2] == ["docker", "push"]] == [
        f"{publish.IMAGE}:{tag}" for tag in expected
    ]
    assert commands[-1][:4] == ["gh", "release", "create", "v" + version]
    assert ("--prerelease" in commands[-1]) == candidate
    assert ("--latest" if latest else "--latest=false") in commands[-1]


def test_no_writes_on_duplicate_and_no_release_after_mismatch(monkeypatch):
    commands = record(monkeypatch)
    with pytest.raises(ValueError):
        publish.publish("0.3.0", "abc", {"0.3.0"})
    assert not commands
    monkeypatch.setattr(publish, "index_digest", lambda ref: ref)
    with pytest.raises(RuntimeError, match="differs"):
        publish.publish("0.3.0", "abc", set())
    assert all(c[0] == "docker" and not c[-1].endswith(":latest") for c in commands)


def test_index_requires_both_platforms(monkeypatch):
    index = {"digest": "sha256:" + "0" * 64, "manifests": []}
    monkeypatch.setattr(subprocess, "check_output", lambda args: json.dumps(index))
    index["manifests"].append({"platform": {"os": "linux", "architecture": "amd64"}})
    with pytest.raises(RuntimeError, match="missing"):
        publish.index_digest("test")
    index["manifests"].append({"platform": {"os": "linux", "architecture": "arm64"}})
    assert publish.index_digest("test") == index["digest"]
