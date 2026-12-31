#!/bin/sh
# Exercise the exact image being published. No host ports or operator secrets.
set -eu
image=${1:?image}
version=${2:?version}
revision=${3:?revision}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/scripts"
cp scripts/prepare-local.sh "$work/scripts/"
sh "$work/scripts/prepare-local.sh" 2>/dev/null
for arch in amd64 arm64; do
    platform=linux/$arch
    labels=$(docker image inspect --platform "$platform" --format '{{json .Config.Labels}}' "$image")
    printf '%s' "$labels" | jq -e --arg v "$version" --arg r "$revision" '
      .["org.opencontainers.image.version"] == $v and
      .["org.opencontainers.image.revision"] == $r and
      .["org.opencontainers.image.source"] == "https://github.com/callme-waffle/relay"' >/dev/null
    docker run -i --rm --pull=never --platform "$platform" --network none --read-only \
      --tmpfs /data:uid=10001 --tmpfs /tmp \
      -v "$work/private/tls:/tls:ro" -v "$work/private/admin_password:/run/secrets/admin_password:ro" \
      --entrypoint python "$image" - "$version" "$arch" < scripts/smoke_image.py
done
