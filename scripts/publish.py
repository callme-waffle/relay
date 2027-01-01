"""Publish the tested multi-platform index. Called only from the protected tag job."""

import base64
import http.client
import json
import os
import re
import subprocess
from urllib.parse import urlsplit

from scripts.release import promote_latest, validate_target

REPOSITORY = "callme-waffle/relay"
IMAGE = f"ghcr.io/{REPOSITORY}"
TAGS = f"/v2/{REPOSITORY}/tags/list"


def get(path, authorization):
    conn = http.client.HTTPSConnection("ghcr.io", timeout=30)
    try:
        conn.request("GET", path, headers={"Authorization": authorization})
        response = conn.getresponse()
        return response.status, json.loads(response.read()), response.getheader("Link")
    finally:
        conn.close()


def existing_tags(actor, token):
    # Only an explicit unknown repository on the first page means first publication.
    basic = base64.b64encode(f"{actor}:{token}".encode()).decode()
    status, body, _ = get(
        f"/token?service=ghcr.io&scope=repository:{REPOSITORY}:pull,push", f"Basic {basic}"
    )
    if status != 200 or not body.get("token"):
        raise RuntimeError(f"Registry authorization failed ({status})")
    path = TAGS + "?n=100"
    tags, seen = set(), set()
    while path not in seen:
        seen.add(path)
        status, page, link = get(path, "Bearer " + body["token"])
        if (
            status == 404
            and len(seen) == 1
            and any(error.get("code") == "NAME_UNKNOWN" for error in page.get("errors", []))
        ):
            return set()
        if (
            status != 200
            or page.get("name") != REPOSITORY
            or not isinstance(page.get("tags"), list)
        ):
            raise RuntimeError(f"Cannot verify registry tags ({status})")
        tags.update(page["tags"])
        if not link:
            return tags
        match = re.fullmatch(r'<([^>]+)>;\s*rel="next"', link)
        next_url = urlsplit(match[1] if match else "")
        if next_url.path != TAGS or not next_url.query:
            raise RuntimeError("Unexpected registry pagination")
        path = TAGS + "?" + next_url.query
    raise RuntimeError("Repeated registry page")


def index_digest(ref):
    raw = subprocess.check_output(
        ["docker", "buildx", "imagetools", "inspect", "--format", "{{json .Manifest}}", ref]
    )
    index = json.loads(raw)
    platforms = {(m["platform"]["os"], m["platform"]["architecture"]) for m in index["manifests"]}
    if not {("linux", "amd64"), ("linux", "arm64")} <= platforms:
        raise RuntimeError("Published index is missing a platform")
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", index["digest"]):
        raise RuntimeError("Invalid image digest")
    return index["digest"]


def publish(version, revision, tags):
    latest = promote_latest(version, revision, tags)
    source = f"{IMAGE}:{version}"
    subprocess.run(["docker", "push", source], check=True)
    digest = index_digest(source)
    aliases = [f"sha-{revision}"]
    if latest:
        aliases.append("latest")
    for alias in aliases:
        ref = f"{IMAGE}:{alias}"
        subprocess.run(["docker", "tag", source, ref], check=True)
        subprocess.run(["docker", "push", ref], check=True)
        if index_digest(ref) != digest:
            raise RuntimeError(f"Published index differs for {alias}")
    args = [
        "gh",
        "release",
        "create",
        f"v{version}",
        "--repo",
        REPOSITORY,
        "--verify-tag",
        "--generate-notes",
        "--title",
        f"Relay v{version}",
        "--notes",
        f"Linux AMD64 / ARM64: `{IMAGE}@{digest}`",
        "--latest" if latest else "--latest=false",
    ]
    if "-rc." in version:
        args.append("--prerelease")
    subprocess.run(args, check=True)


if __name__ == "__main__":
    version, revision = validate_target(os.environ["GITHUB_REF_NAME"])
    if revision != os.environ["GITHUB_SHA"] or version != os.environ["VERSION"]:
        raise SystemExit("Release target changed")
    tags = existing_tags(os.environ["GITHUB_ACTOR"], os.environ["GH_TOKEN"])
    publish(version, revision, tags)
