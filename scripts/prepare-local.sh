#!/bin/sh
# Local loopback smoke tests only. Never replace existing credentials.
set -eu
umask 077
cd "$(dirname "$0")/.."
mkdir -p private
if [ -e private/admin_password ] || [ -e private/tls ]; then
    echo "기존 인증 파일을 유지합니다. private 디렉터리를 확인해 주세요." >&2
    exit 1
fi
chmod 700 private
mkdir private/tls
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj /CN=localhost \
    -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1' \
    -keyout private/tls/key.pem -out private/tls/cert.pem
openssl rand -hex 32 > private/admin_password
# Only the owner may traverse private. Container processes read the individual mounts.
chmod 755 private/tls
chmod 444 private/admin_password private/tls/key.pem private/tls/cert.pem
echo "로컬 시험용 파일을 준비했습니다. 초기 암호는 private/admin_password에 있습니다."
