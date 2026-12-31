import subprocess
import tomllib
from pathlib import Path

import pytest

from notification_collector.version import VERSION
from scripts import release


def test_repository_versions():
    root = Path(__file__).resolve().parents[1]
    locked = tomllib.loads((root / "uv.lock").read_text())["package"]
    (version,) = [p["version"] for p in locked if p["name"] == "notification-collector"]
    assert release.validate_version("v" + VERSION, VERSION, version) == VERSION


@pytest.mark.parametrize(
    "tag", ["0.3.0", "v0.3", "v0.03.0", "v0.3.0-rc.0", "v0.3.0/extra", "v0.3.0\n"]
)
def test_reject_malformed_tag(tag):
    with pytest.raises(ValueError, match="Expected"):
        release.validate_version(tag, tag[1:], tag[1:])


@pytest.mark.parametrize(("project", "locked"), [("0.3.1", "0.3.0"), ("0.3.0", "0.2.0")])
def test_reject_version_drift(project, locked):
    with pytest.raises(ValueError, match="do not agree"):
        release.validate_version("v0.3.0", project, locked)


def test_tag_commit_must_belong_to_main(tmp_path):
    def git(*args):
        return subprocess.check_output(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "tag.gpgSign=false",
                *args,
            ],
            cwd=tmp_path,
            text=True,
        ).strip()

    git("init", "-q", "-b", "main")
    metadata = 'name="relay"\nversion="0.3.0"\n'
    (tmp_path / "pyproject.toml").write_text("[project]\n" + metadata)
    (tmp_path / "uv.lock").write_text("[[package]]\n" + metadata)
    git("add", "pyproject.toml", "uv.lock")
    git("commit", "-qm", "first")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("tag", "-a", "v0.3.0", "-m", "test")
    assert release.validate_target("v0.3.0", tmp_path) == ("0.3.0", git("rev-parse", "HEAD"))
    git("commit", "--allow-empty", "-qm", "unmerged")
    with pytest.raises(ValueError, match="differs"):
        release.validate_target("v0.3.0", tmp_path)
    git("tag", "-f", "v0.3.0")
    with pytest.raises(subprocess.CalledProcessError):
        release.validate_target("v0.3.0", tmp_path)


def test_promotion_rules():
    assert release.promote_latest("0.3.0", "new", [])
    assert release.promote_latest("0.10.0", "new", ["latest", "0.9.9", "1.0.0-rc.2"])
    assert not release.promote_latest("0.9.1", "new", ["latest", "0.10.0"])
    rc = release.validate_version("v1.0.0-rc.1", "1.0.0-rc.1", "1.0.0rc1")
    assert not release.promote_latest(rc, "new", [])
    for tags in (["0.3.0"], ["sha-new"], ["latest"]):
        with pytest.raises(ValueError):
            release.promote_latest("0.3.0", "new", tags)
