**English** · [한국어](usage.ko.md)　|　[Relay overview and installation](../../README.md)

# Relay guide

[Local setup](#local-setup) · [Connect an iPhone](#connect-an-iphone) · [Rules](#test-a-rule) · [MCP tools](#read-only-mcp-tools) · [Webhooks](#webhooks) · [Troubleshooting](#troubleshooting)

## Local setup

Follow the [quick start](../../README.md#quick-start) from the project root. The current console is in Korean. Before the first public release, follow [Build from source](#build-from-source) after initial setup. These labels will help you find your way around.

| Console label | What you can do |
|---|---|
| 기기 관리 → 인증 정보 발급 | Register a device and issue its key. Copy the key before leaving this page. |
| 기기 관리 → 수신 로그 | View the last 30 days of authenticated requests for one device. Filter errors or open a saved notification. |
| ⚙ → 원본 검색 | Search by exact app name, date range, or case-sensitive keyword. Dates include both endpoints and use the server storage time in UTC (Coordinated Universal Time). |
| 처리 흐름 → 새 규칙 | Create a rule, preview it on a saved notification, and review the effects before saving. |
| MCP 도구 | Choose which fields a client can read and issue a separate read-only key. |
| ⚙ → 전송 연결 | Configure an outbound destination and preview a request with sample values. |
| 실행 기록 | Inspect delivery attempts and review failures before retrying. |
| ⚙ → 보관 정책 | Set an age limit, a size limit, or both. Preview deletions before applying. |

### Password, certificates, and data

- Run `sh scripts/prepare-local.sh` once per fresh installation. It refuses to overwrite an existing password or certificate directory. Changing the password file after initialization does not reset the account.
- Check the local login page with `curl -fsS --cacert private/tls/cert.pem https://127.0.0.1:8443/login`. The generated certificate covers localhost and 127.0.0.1 for 30 days. Browsers may warn about its issuer.
- The two services share a SQLite database in the Compose `storage` volume. Use `docker compose stop` and `docker compose start` to pause and resume them. Keep that volume. Deleting it removes notifications, rules, and account settings.
- Leave both retention limits blank to keep notifications indefinitely. If both are set, the first limit reached triggers cleanup. Size includes stored notifications and extracted results. Removing a notification also removes its linked results and deliveries. Deletions cannot be undone.

## Image versions and source builds

The three roles use the same image, `ghcr.io/callme-waffle/relay`. The default tag is `latest`, starting with the first general build (0.3.0). Release candidates such as `1.0.0-rc.1` require an explicit tag. Check [published releases](https://github.com/callme-waffle/relay/releases) and package visibility before installing. To pin an available version, set `RELAY_VERSION=0.3.0` in the project’s .env file. Omit the Git tag’s initial `v`. The query container reuses the local image, so install admin and ingest first.

### Build from source

Before the first public image is available, or to test a checkout, run the setup script once as described above, then use these commands in place of the default startup command. Admin builds the shared local image.

```sh
export COMPOSE_FILE=compose.yaml:compose.build.yaml
docker compose build admin
docker compose up --no-build --detach
docker compose ps
```

Keep the same COMPOSE_FILE setting in every shell that manages this installation. To switch to published images, back up first, then unset COMPOSE_FILE and follow the upgrade steps. With outbound credentials, append `:compose.delivery.yaml` to the file list. When passing explicit `-f` options, include all files in order.

### Upgrade or roll back

Record the current version and image digest. Before changing versions, [stop and back up](#back-up-and-restore) with the current configuration. Keep the same project name and volume. Select the new version in .env and use the matching release’s configuration files. With published images, run the following commands and check login, receipt history and a test lookup.

```sh
docker compose config --quiet
docker compose pull admin ingest
docker compose up --no-build --pull never --detach
docker compose ps
```

Startup may upgrade the database. Keep different versions off the same volume. To roll back, stop the new installation and restore a pre-upgrade backup with the previous pinned version in a separate empty volume. Check for deliveries since the snapshot before resuming. For Kubernetes, set the same image tag or digest on both containers and keep the database on one host.

## Back up and restore

Run these commands from the project root with the same Compose project and settings used at startup. Finish outstanding deliveries, stop clients and close all query processes first. This creates a private **unencrypted** database snapshot with notifications, credentials used for verification, sessions, permissions and pending work. Protect it like the running server. Allow room for a temporary database copy in the query container.

```sh
umask 077
backup_dir=$(mktemp -d "$HOME/relay-backup.XXXXXXXX") &&
docker compose stop &&
docker compose run --rm --no-deps -T -v "$PWD/scripts/storage.py:/storage.py:ro" \
  --entrypoint python query /storage.py backup > "$backup_dir/relay.sqlite3" &&
printf '%s\n' "$backup_dir"
```

Only use the file if the command succeeded and printed its directory. Store a protected copy of your deployment settings, including any .env file, certificates, password file and destination secrets, separately. These files and the original device and query keys are outside the database backup. Keep the corresponding Relay version. For backup only, resume with `docker compose start`.

To restore, keep the original stopped. Use a trusted backup, the same version and image, and a new project name with an empty volume. Set `backup_dir` to the printed directory if you changed shells. Prepare the protected files and verify the network, ports and certificate before startup.

Source builds use a project-specific image name. From the matching source version, run `docker compose -p relay-restore build admin` before restoring.

```sh
docker compose -p relay-restore run --rm --no-deps -T \
  -v "$PWD/scripts/storage.py:/storage.py:ro" \
  --entrypoint python query /storage.py restore < "$backup_dir/relay.sqlite3"
```

A failed restore must be investigated **before starting** the services. The importer checks database integrity and references and refuses a nonempty volume. For a drill, block outgoing traffic and use synthetic data. A snapshot may contain pending deliveries, older permissions and records that have since expired or been deleted. Keep the original and restored senders from running together. After checking the destination and permissions, start with `docker compose -p relay-restore up --no-build --pull never -d`. Sign in with the account at backup time and verify records, rule versions, access, pending work and duplicate handling. A restored server cannot determine what a receiver accepted after the backup.

## Connect an iPhone

The local quick start binds both services to the computer's loopback address. On the iPhone, `localhost` points to the phone itself.

1. Start with [the environment template](../../.env.example). Create a `.env` file in the project root and set `INGEST_BIND` to the server's private network address. Keep the admin console on localhost unless other devices need access.
2. Set `CERT_DIR` to a dedicated folder containing `cert.pem` and `key.pem` for a server name or address the phone can reach and trusts. The local test certificate does not cover a LAN (local network) address. Container user 10001 must be able to read these files and the initial admin password.
3. Run `docker compose config --quiet` and `docker compose up --detach`. Restrict access to the intended network in your firewall. The default ingestion port is 8444.
4. Open the console and register a separate device key for the iPhone. In Shortcuts, add **Get Contents of URL**. Try the sample below with a manual shortcut first. Replace the host name and key.

| Setting | Value |
|---|---|
| URL | `https://your-server:8444/notifications` |
| Method | `POST` |
| Header | `Authorization` with value `Bearer YOUR_DEVICE_KEY` |
| Request body | JSON (a set of named fields), with `app` set to `Parcel` and `body` set to `Order 4821` |

Look for `accepted` in the response and open **기기 관리 → 수신 로그**. This test saves a real record. If a destination is active, a matching notification can trigger an outbound request.

If your device supports notification automations, choose the source apps and map the notification properties you need. Relay only receives the fields the shortcut sends.

| Notification property | Field |
|---|---|
| App name | `app` |
| Title and subtitle | `title`, `subtitle` |
| Body | `body` |
| Sender | `sender` |
| Date | `received_at` for a timestamp with an explicit time zone, or `date_text` for the original display text |

For remote administration, set both `ADMIN_BIND` and `ADMIN_NETWORKS` to the intended interface and allowed source addresses or network ranges. Verify both allowed and denied connections. If a gateway masks the source address, address the network configuration before granting access. The default admin port is 8443.

### Retries and receipt history

If you omit `delivery_id`, Relay assigns a fresh UUID (a unique identifier) and returns it with the saved notification number. Each submission without an ID creates a separate record and can trigger deliveries. To prevent duplicates after a lost response, generate a stable ID on the device before the first attempt and reuse the same ID and payload on retries. Empty strings, whitespace, and null are invalid IDs.

The receipt log stores the device, time, response code, and a link to the original when available. It does not copy the notification body or key. Deleting an original removes the link. Older installations can recover the last 30 days of stored originals, but earlier failures and retries cannot be reconstructed.

## Test a rule

Use the sample notification from the English quick start. Open **처리 흐름 → 새 규칙** and give the rule a name.

| Field | Value |
|---|---|
| App (앱 이름) | `Parcel` |
| Sender (발송지) | Leave blank |
| Field to check (검사 항목) | Body (본문) |
| Match pattern (조건 정규식) | `^Order` |
| Field to extract from (추출할 위치) | Body (본문) |
| Extraction pattern (추출 정규식) | `Order (?P<order_id>[0-9]+)` |
| Required field (필수 항목 이름) | `order_id` |

Select your saved notification and click **시험 실행**. The preview should show `order_id = 4821`. Previews do not save results or send requests. To enable the rule, check **저장 후 이 규칙을 활성화합니다**, then choose **변경 검토 → 적용 확정**.

Choose **아니요, 새 알림만** (new notifications only). Send the [sample notification](../../README.md#4-send-a-sample-notification) again. Open **기기 관리 → 수신 로그** and follow the newest entry to its details. Refresh until processing finishes and check for `order_id = 4821`. The preview of the first entry did not create a query result.

Every active rule runs independently against new notifications. Changes create new versions. Before saving, check for tools or destinations that would lose required fields. Relay pauses affected connections if a referenced field disappears.

### Reprocess saved notifications

Choose **기존 알림 적용**, select a date range or individual records, and inspect **결과 비교** before confirming. Successful results replace the current selection for queries. Nonmatches drop out of queries and errors keep the previous result. Reprocessing never replays outbound deliveries. Review progress and retry failed items under **최근 재처리**.

## Read-only MCP tools

MCP (Model Context Protocol) lets a compatible client discover and call tools. Create a key under **MCP 도구**, then define a tool such as `lookup` for your order rule. Expose only `order_id`, grant the key access, and activate the tool. You can restrict results by an exact field value, age, and row limit. The defaults are 30 days and 50 rows.

The local client process uses standard input and output with networking disabled. Run it in Bash on a trusted machine. Anyone who controls Docker may be able to inspect its environment.

```bash
(
  read -rs -p 'Read-only key: ' COLLECTOR_QUERY_KEY
  printf '\n'
  export COLLECTOR_QUERY_KEY
  docker compose run --rm --no-deps -T -e COLLECTOR_QUERY_KEY query
)
```

Enter each message on a separate line. Press Ctrl+D to finish.

```jsonl
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"local","version":"1"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/list"}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"lookup","arguments":{"days":7,"limit":10}}}
```

Check **최근 조회** for query history. Revoking a key or disabling a tool blocks later calls. Local verification does not establish compatibility with a hosted provider.

## Webhooks

Under **⚙ → 전송 연결**, select a rule, choose extracted fields, and enter the HTTPS address of a public receiver. Relay supports POST and PUT with JSON bodies. URLs containing credentials or query strings, private destinations, and redirects are blocked. The preview uses synthetic values.

If the receiver requires a token, put only its value in a separate file under `private/targets/`. The file name must start with a lowercase letter and may contain lowercase letters, digits, underscores, and hyphens. Enter the file name in the console. Container user 10001 needs read access. Keep admin and device credentials out of this folder.

```sh
docker compose -f compose.yaml -f compose.delivery.yaml up --detach
```

The ingestion service reads the file and sends the token as a Bearer credential. Original fields are sent on extraction failure only if the rule requests forwarding and the destination explicitly permits those fields.

Only new receipts trigger delivery. If the connection changes, queued work using the old settings is skipped. Check the receiver before retrying an uncertain response. A retry may send a duplicate. Query and delivery history expires after 30 days.

## Troubleshooting

| Symptom | Next check |
|---|---|
| Connection refused | Run `docker compose ps` and `docker compose logs --tail 30 admin ingest`. Confirm the host, port, and firewall settings. |
| Certificate warning | Check the certificate name, expiry, and device trust settings. |
| 401 or no receipt log entry | Check the device key and the space after `Bearer`. Failed authentication cannot be attributed to a device. |
| 409 or 410 | A 409 indicates a reused ID with different data. A 410 blocks a retry of a deleted notification. |
| 415 or 422 | Use a JSON body and include nonempty text in at least one of `app`, `title`, `subtitle`, `body`, or `sender`. |

## Development

Use Python 3.12, uv (the Python environment manager), and OpenSSL. Integration tests use temporary data and local network ports.

```sh
uv sync --frozen
uv run --frozen python -m pytest -q
uv run --frozen ruff check src tests
uv run --frozen ruff format --check src tests
```
