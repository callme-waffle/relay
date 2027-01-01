"""Release gates shared by the tag workflow and offline tests (Python 3.12)."""

import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NUMBER = r"(0|[1-9][0-9]*)"
VERSION = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}(?:-rc\.([1-9][0-9]*))?")


def validate_version(tag, project, locked):
    version = tag.removeprefix("v")
    if tag != "v" + version or not VERSION.fullmatch(version):
        raise ValueError("Expected vMAJOR.MINOR.PATCH or vMAJOR.MINOR.PATCH-rc.N")
    # uv normalizes Python pre-release versions, e.g. 1.0.0-rc.1 -> 1.0.0rc1.
    if version != project or version.replace("-rc.", "rc") != locked:
        raise ValueError("Tag, pyproject.toml and uv.lock do not agree")
    return version


def validate_target(tag, root=ROOT):
    with (root / "pyproject.toml").open("rb") as f:
        project = tomllib.load(f)["project"]
    with (root / "uv.lock").open("rb") as f:
        packages = tomllib.load(f)["package"]
    locked = [p["version"] for p in packages if p["name"] == project["name"]]
    if len(locked) != 1:
        raise ValueError("Expected a single locked project version")
    version = validate_version(tag, project["version"], locked[0])

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root, text=True).strip()

    commit = git("rev-parse", "HEAD")
    if commit != git("rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}"):
        raise ValueError("Checked-out commit differs from release tag")
    git("merge-base", "--is-ancestor", commit, "refs/remotes/origin/main")
    return version, commit


def promote_latest(version, revision, tags):
    """Reject duplicate immutable tags and compare numeric versions, never tag dates."""
    if version in tags or f"sha-{revision}" in tags:
        raise ValueError("Version or commit already published")
    if "-rc." in version:
        return False

    def numbers(value):
        return tuple(map(int, value.split(".")))

    stable = [t for t in tags if VERSION.fullmatch(t) and "-rc." not in t]
    if "latest" in tags and not stable:
        raise ValueError("Cannot determine the current latest version")
    return all(numbers(version) > numbers(t) for t in stable)


if __name__ == "__main__":
    print(validate_target(sys.argv[1])[0])
