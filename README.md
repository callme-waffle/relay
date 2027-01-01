**English** · [한국어](docs/guide/README.ko.md)　|　[User guide](docs/guide/usage.md) · [한국어 사용 가이드](docs/guide/usage.ko.md)

![Relay — Self-hosted iPhone notifications](docs/assets/relay-intro.svg)

**Relay turns the iPhone notifications you choose into a searchable archive on your own server.** Send an alert through Apple Shortcuts, extract the fields you care about, and share them with your tools. For example, Relay can pull an order number from a shipping alert so you can look it up long after you dismiss the notification.

**[Download ZIP](https://github.com/callme-waffle/relay/archive/refs/heads/main.zip)** · [Quick start](#quick-start) · [Connect your iPhone](docs/guide/usage.md#connect-an-iphone) · [Troubleshooting](docs/guide/usage.md#troubleshooting)

## Why Relay?

- **Choose what you collect.** Select apps and fields in Shortcuts. Give each device its own revocable key and check its receipt history.
- **Test rules on saved alerts.** Preview the values a rule extracts. Reprocess older notifications without sending them to external services again.
- **Reuse a rule across tools.** Expose selected fields through read-only MCP (Model Context Protocol) tools or send them to an HTTPS webhook.
- **Control retention.** Keep originals and extracted data in SQLite on your server. Set an age limit, a size limit, or both.

[Desktop dashboard](docs/m4/design/screenshots/dashboard-1440.png) · [Mobile dashboard](docs/m4/design/screenshots/dashboard-390.png) · [Rule editor](docs/m4/design/screenshots/editor-1440.png) — screenshots use sample data.

## Quick start

You'll need **Docker with Docker Compose** and **OpenSSL** on macOS or Linux. Start Docker first. You can try Relay without an iPhone or an external service account.

### 1. Get the project

[Download the ZIP](https://github.com/callme-waffle/relay/archive/refs/heads/main.zip), extract it, and open a terminal in the `relay-main` directory. If you use Git, run these commands instead.

```sh
git clone --branch main https://github.com/callme-waffle/relay.git
cd relay
```

### 2. Start Relay

```sh
sh scripts/prepare-local.sh
docker compose up --detach
docker compose ps
```

Run the first command only once. It creates an initial admin password and a 30-day local test certificate under `private/`. Compose downloads `ghcr.io/callme-waffle/relay:latest`. For a pinned version or before the first public image is available, see [Image versions and source builds](docs/guide/usage.md#image-versions-and-source-builds).

### 3. Register a device

Once `admin` and `ingest` are running, open the [admin console](https://127.0.0.1:8443/login). Your browser may warn about the locally generated certificate. Sign in with the password in `private/admin_password`.

The console is currently in Korean. Go to **기기 관리** (Devices), enter a device name, and select **인증 정보 발급** (Issue credentials). Copy the key now. Relay displays it only once.

### 4. Send a sample notification

Run this in **Bash** from the project directory. When prompted, paste only the device key, without the `Bearer` prefix. Your input stays hidden.

```bash
(
  read -rs -p 'Device key: ' key
  printf '\n'
  printf 'Authorization: Bearer %s\n' "$key" | curl -sS \
    --cacert private/tls/cert.pem -H @- -H 'Content-Type: application/json' \
    --data '{"app":"Parcel","body":"Order 4821"}' \
    https://127.0.0.1:8444/notifications
)
```

Look for `"status":"accepted"` in the response. Open **기기 관리 → 수신 로그** (Devices → Receipt log) to see the new entry and its original content. Each request without a `delivery_id` creates a new notification. For retries, [reuse a stable ID](docs/guide/usage.md#retries-and-receipt-history).

> The default installation accepts connections only from this computer. Follow the [iPhone guide](docs/guide/usage.md#connect-an-iphone) to configure a reachable address and a trusted certificate. Once you enable a webhook, matching new notifications can send real data to that destination.

## Next steps

| Goal | Guide |
|---|---|
| Extract `4821` from the sample alert | [Test your first rule](docs/guide/usage.md#test-a-rule) |
| Query saved values from an AI client | [Configure read-only MCP tools](docs/guide/usage.md#read-only-mcp-tools) |
| Forward selected fields to another service | [Set up a webhook](docs/guide/usage.md#webhooks) |
| Check a failed request | [Troubleshooting](docs/guide/usage.md#troubleshooting) |
| Run tests locally | [Development](docs/guide/usage.md#development) |

Use `docker compose stop` to pause Relay and `docker compose start` to resume it. Your data stays in the `storage` volume. Deleting the volume removes notifications and account settings.
