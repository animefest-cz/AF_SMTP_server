# Afmail SMTP Service

A standalone, Dockerized SMTP server. Applications connect with any SMTP
client and send either an ordinary email or just **data** (a template name plus
variables). The server does the processing (template rendering, validation,
retries) and delivers through the [Ecomail](https://docs.ecomail.cz/) transactional
API, so applications never hold the Ecomail API key.

```
application ──SMTP──▶ afmail SMTP server ──HTTPS──▶ Ecomail API
 (data/email)          (render, validate, retry)
```

## Deploy

```sh
cp env.example .env           # set ECOMAIL_API_KEY, EMAIL_FROM, SMTP_AUTH_*
docker compose up -d --build
```

Or without Compose:

```sh
docker build -t afmail-smtp .
docker run -d --env-file .env -p 2525:2525 \
  -v "$PWD/email_templates:/app/email_templates:ro" afmail-smtp
```

Without Docker (Python 3.11+):
`pip install -r requirements.txt && PYTHONPATH=src python -m afmail_service`.

Templates live in `email_templates/` and are all validated at startup (the
mount above, and the Compose file, provide the templates; the image itself
contains only the server and its dependencies).
New and edited templates are picked up on the next message, with no restart
or redeploy: add a file to the mounted directory and send. Restart only to
re-validate every template at once.

The container runs as a non-root user, handles `SIGTERM` (finishing in-flight
messages for up to `SMTP_SHUTDOWN_TIMEOUT` seconds), and has a `HEALTHCHECK`.

## Sending from an application

Point your application's SMTP settings at the server (host, port, username,
password). From the application's point of view this is a normal SMTP relay;
see `examples/send_via_smtp.py` for a complete client.

| Mode | How to send |
| --- | --- |
| **Local template** | Header `X-Template: <name>`. The body is a JSON object of variables. The server renders `email_templates/<name>.json`, including its subject. |
| **Ecomail-hosted template** | Header `X-Ecomail-Template-Id: <id>`, a `Subject` header, and a JSON object of merge variables as the body. Attachments are not supported and are rejected with `554`. |
| **Plain email** | No template header: `Subject`, text and/or HTML, and attachments are relayed as written. |

```python
import json, smtplib
from email.message import EmailMessage

mail = EmailMessage()
mail["From"] = "Registration <registration@example.com>"
mail["Reply-To"] = "support@example.com"
mail["To"] = "recipient@example.com"
mail["X-Template"] = "test_email"
mail.set_content(json.dumps({"name": "Eva", "test_id": 123, "test_date": "2026-11-20"}))

with smtplib.SMTP("smtp.internal", 2525) as client:
    client.login("relay", "<SMTP_AUTH_PASSWORD>")
    client.send_message(mail)
```

### Template files

A local template is a JSON file in `email_templates/`:

```json
{
  "version": 1,
  "id": "test_email",
  "variables": {
    "name": {"type": "string", "max_length": 100},
    "test_date": {"type": "date", "format": "%d.%m.%Y"}
  },
  "subject": "Hello ${name}",
  "body": {"text": "On ${test_date}", "html": "<p>On ${test_date}</p>"}
}
```

- Required fields: `version` (always `1`), `id`, `variables`, `subject`, and
  `body` (`text` and/or `html`). `description` is optional. Unknown fields are
  rejected.
- Variable types: `string`, `integer`, `number`, `boolean`, `date`, `datetime`.
  Options: `required` (default `true`), `allow_empty`, `default`, `format`
  (strftime, for dates), `max_length`. An optional variable needs a `default`
  or `allow_empty`.
- Every `${variable}` used must be declared, and every declared variable must
  be used. HTML values are escaped.
- Dates are sent as ISO strings (`YYYY-MM-DD`; `YYYY-MM-DD HH:MM:SS` for
  datetimes). `email_templates/test_email.json` is a complete example.

Behavior:

- Envelope recipients (`RCPT TO`) are the delivery recipients, so Bcc works and
  is never exposed. The message's `From` address and display name and its
  `Reply-To` override the configured defaults in all three modes. If `From`
  is absent, `EMAIL_FROM` and `EMAIL_FROM_NAME` are used; a `From` without a
  display name uses an empty name. If `Reply-To` is absent, `EMAIL_REPLY_TO`
  is used. The SMTP envelope sender does not set the outgoing `From`.
- Submitted sender addresses must be verified with Ecomail. Clients sharing
  relay credentials can choose any sender accepted by Ecomail.
- Python callers of `MailMessage.create`, `TemplateService.create_message`, or
  `EcomailTemplateMessage.create` can pass `sender`, `sender_name`, and
  `reply_to`; omitted values use the corresponding configured defaults.
- Attachments are forwarded (plain and local-template mail). Plain-text-only
  mail is also sent with an HTML rendering. Custom headers are not forwarded.
- Replies: `250` accepted (with the Ecomail message ID); `451` temporary
  failure (Ecomail unreachable, timed out, rate-limited, refusing the server's
  API key or sender, or the server is busy or shutting down, so clients should
  retry); `554` permanent rejection (invalid template/variables, or rejected by
  Ecomail).
- At most `SMTP_MAX_CONCURRENT_SENDS` messages are processed at once; extra
  ones get `451`. After 5 failed logins within 60 seconds, a client address is
  refused further logins until the failures age out.
- The server **refuses to start without credentials** unless
  `SMTP_ALLOW_ANONYMOUS=true`, to avoid running an open relay. AUTH
  `PLAIN`/`LOGIN` is supported. Plain-text AUTH is only safe on a trusted
  network or with STARTTLS; when a certificate is configured, AUTH requires TLS
  by default.

## Configuration

All settings are environment variables (the server does not read `.env`
files itself; Compose passes `.env` via `env_file`). `env.example` lists them.

### Server

| Variable | Default | Description |
| --- | --- | --- |
| `SMTP_HOST` | `0.0.0.0` | Bind address. |
| `SMTP_PORT` | `2525` | Listen port (unprivileged; map to 25/587 on the host). |
| `SMTP_AUTH_USERNAME` / `SMTP_AUTH_PASSWORD` | None | Credentials clients must use; set together. |
| `SMTP_ALLOW_ANONYMOUS` | `false` | Allow unauthenticated clients (trusted networks only). |
| `SMTP_MAX_MESSAGE_SIZE` | `10485760` | Maximum message size in bytes. |
| `SMTP_MAX_CONCURRENT_SENDS` | `10` | Messages processed at once; extra ones get `451`. |
| `SMTP_SHUTDOWN_TIMEOUT` | `25` | Seconds to wait for in-flight messages on shutdown. |
| `SMTP_TLS_CERT_FILE` / `SMTP_TLS_KEY_FILE` | None | Enable STARTTLS; mount the files into the container. |
| `SMTP_AUTH_REQUIRE_TLS` | `true` if TLS configured, else `false` | Refuse AUTH before STARTTLS. |
| `SMTP_HOSTNAME` | System hostname | Name used in the SMTP banner. |
| `TEMPLATE_DIR` | `email_templates` (`/app/email_templates` in Docker) | Local template directory. |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`. |
| `LOG_FORMAT` | `text` | `text`, or `json` (one object per line, for log collectors). |

### Ecomail

| Variable | Default | Description |
| --- | --- | --- |
| `ECOMAIL_API_KEY` | Required | Ecomail API key. |
| `EMAIL_FROM` | Required | Default sender address, verified with Ecomail. |
| `EMAIL_FROM_NAME` | Empty | Default sender display name. |
| `EMAIL_REPLY_TO` | None | Default reply-to address. |
| `EMAIL_TIMEOUT_SECONDS` | `10` | Request timeout; minimum `0.1`. |
| `EMAIL_RETRY_ATTEMPTS` | `3` | Total attempts, including the first; between `1` and `20`. |
| `EMAIL_RETRY_DELAY_SECONDS` | `2` | Initial retry delay; minimum `0`. |
| `EMAIL_CLICK_TRACKING` | `false` | Enable click tracking. |
| `EMAIL_OPEN_TRACKING` | `false` | Enable open tracking. |

Boolean settings accept `true`/`false`, `yes`/`no`, `on`/`off`, or `1`/`0`,
case-insensitively.

Connection and server errors are retried up to `EMAIL_RETRY_ATTEMPTS` with
exponential backoff and jitter; HTTP 429 uses `Retry-After` when provided.
Rejections are not retried, and neither are request timeouts: Ecomail may
already have sent the message, so the client gets `451` and a client retry can
produce a duplicate. HTTP 401/403 from Ecomail also give `451`, since they
indicate a server setup problem rather than a bad message. A `250` means
Ecomail accepted at least one recipient, not that the email reached an inbox.
Do not expose API keys, recipient addresses, or provider error details in
public logs.

## Memory

The server idles at about 25 MB. A message is held in memory while it is
parsed and sent, so peak memory scales with `SMTP_MAX_CONCURRENT_SENDS` times
`SMTP_MAX_MESSAGE_SIZE`: ten concurrent near-limit (10 MB) messages with
attachments peaked at roughly 390 MB and settled back to about 100 MB. Parsing
is limited to two messages at once, and the image tunes glibc's allocator so
freed buffers are returned to the OS. The Compose file caps the container at
768 MB; lower the two settings above, or raise the cap, to suit your traffic.

## Logging

Logs go to stderr (`docker compose logs -f`). Every message gets a short
reference that appears on all of its log lines, and one summary line records
the client address, recipient count, size, reply and duration. Recipient
addresses, message content and credentials are never logged. Set
`LOG_FORMAT=json` for structured output and `LOG_LEVEL=DEBUG` for request-level
detail.

```
12:01:03,114 INFO afmail_service.templates.service [3f9a1c2e]: Rendering local template 'test_email'
12:01:03,402 INFO afmail_service.smtp_server [3f9a1c2e]: Message from 10.0.0.5: 1 recipient(s), 812 bytes -> 250 OK queued as 7 (288 ms)
```

## Repository layout

```
src/afmail_service/   the server (the only code that ships in the image)
email_templates/      local templates (mounted into the container)
tests/                unit tests and the opt-in live test (not in the image)
examples/             example SMTP client (not in the image)
Dockerfile, docker-compose.yml, requirements.txt, env.example
```

## Testing

### Credential-free unit tests

From the repository root, run the unit modules explicitly:

```sh
PYTHONPATH=src:tests python -m unittest -v test_config test_message test_service test_templates test_transport test_smtp_server test_logging
```

`test_smtp_server` is skipped unless `aiosmtpd` is installed
(`pip install -r requirements.txt`). These tests exercise configuration, SMTP
server behavior, message validation, template rendering, request payloads and
provider responses, retries, and service behavior. They use fake HTTP
responses: no API key or network access is required, and no email is sent. They
do **not** prove that the real Ecomail API accepts the requests or that mail
reaches an inbox.

Shared fixtures in `tests/_support.py` use reserved `example.test` addresses by
default. To change them, set `TEST_EMAIL_SENDER`, `TEST_EMAIL_RECIPIENT` or
`TEST_EMAIL_REPLY_TO` before starting the tests. These are unit-test inputs, not
live API settings.

**Important:** do not use general discovery (`-p 'test_*.py'`): it also
includes `test_live_ecomail.py`, which fails without live settings and can send
real email if they are present. The **Email unit tests** GitHub Actions
workflow lists the unit modules explicitly, runs on Python 3.11, 3.12, and
3.13, and publishes output in the run summary.

### Live Ecomail API tests

Live tests send a real email using the local template, plus another using an
Ecomail-hosted template if its ID is configured. They may incur usage charges.
Use an address you control, a verified sender, and, for the hosted test, an
existing Ecomail template. Acceptance by Ecomail does not guarantee inbox
delivery.

Set these environment variables for a local run:

| Variable | Required | Value |
| --- | --- | --- |
| `ECOMAIL_API_KEY` | Yes | API key for the test account. |
| `EMAIL_FROM` | Yes | Sender verified with Ecomail. |
| `TEST_EMAIL_RECIPIENT` | Yes | Recipient address you control; there is no default. |
| `TEST_ECOMAIL_TEMPLATE_ID` | No | Positive numeric ID of an existing hosted template; the hosted test is skipped if absent. |
| `EMAIL_FROM_NAME` | No | Sender display name. |
| `TEST_ECOMAIL_TEMPLATE_VARIABLES` | No | JSON object of merge variables, e.g. `{"first_name":"Example"}`. |

With those variables set, run from the repository root:

```sh
PYTHONPATH=src:tests python -m unittest discover -s tests -p 'test_live_ecomail.py' -v
```