# Standalone Mail

A dependency-free Python 3.11+ library for Ecomail transactional email. It
supports two independent delivery paths:

- **Local JSON templates:** render variables locally, then send through
  `/transactional/send-message`.
- **Ecomail-hosted templates:** send a template ID and merge variables to
  `/transactional/send-template`.

## Installation

The source package is `afmail_service`. For development, run from a clone's
repository root so Python can import it:

```sh
python -c "import afmail_service"
```

## Configuration

`MailService()` loads settings from the process environment. The library does
not load `.env` files; `env.example` lists the available variables.

| Variable | Default | Description |
| --- | --- | --- |
| `ECOMAIL_API_KEY` | Required | Ecomail API key. |
| `EMAIL_FROM` | Required | Sender address, verified with Ecomail. |
| `EMAIL_FROM_NAME` | Empty | Sender display name. |
| `EMAIL_REPLY_TO` | None | Default reply-to address. |
| `EMAIL_TIMEOUT_SECONDS` | `10` | Request timeout; minimum `0.1`. |
| `EMAIL_RETRY_ATTEMPTS` | `3` | Total attempts, including the first; between `1` and `20`. |
| `EMAIL_RETRY_DELAY_SECONDS` | `2` | Initial retry delay; minimum `0`. |
| `EMAIL_CLICK_TRACKING` | `false` | Enable click tracking. |
| `EMAIL_OPEN_TRACKING` | `false` | Enable open tracking. |

Boolean settings accept `true`/`false`, `yes`/`no`, `on`/`off`, or `1`/`0`,
case-insensitively. Alternatively, construct a `MailConfig` and pass it to
`MailService(config)`.

## Sending email

### Local JSON template

The included `email_templates/test_email.json` declares the required variables
`name`, `test_id`, and `test_date`. Template variables are type-checked and
HTML values are escaped.

```python
from datetime import date
from afmail_service import MailService
from afmail_service.templates import TemplateService

message = TemplateService("./email_templates").create_message(
    "test_email",
    to="recipient@example.com",
    variables={
        "name": "Example",
        "test_id": 123,
        "test_date": date(2026, 11, 20),
    },
)

with MailService() as mail:
    result = mail.send_detailed(message)
    print(result.accepted_recipients, result.rejected_recipients)
```

`TemplateDirectoryValidator("./email_templates").validate_all()` validates
the templates and returns their names.

### Ecomail-hosted template

```python
from afmail_service import EcomailTemplateMessage, MailService

message = EcomailTemplateMessage.create(
    template_id=123,
    to="recipient@example.com",
    subject="Registration confirmation",
    variables={"first_name": "Example"},
)

with MailService() as mail:
    result = mail.send_provider_template_detailed(message)
```

Use an existing Ecomail template ID and its required merge variables. Examples
for both paths are also available in `examples/`.

### Results, retries, and errors

`send()` and `send_provider_template()` return `True` on acceptance and
`False` on delivery or connection failure. Pass `raise_on_failure=True`, or
use the corresponding `*_detailed` method to receive exceptions and a
`DeliveryResult` containing `message_id`, `accepted_recipients`, and
`rejected_recipients`. Async variants include `send_async()`,
`send_detailed_async()`, and `send_provider_template_async()`.

Connection and server errors are retried up to the configured attempt count
with exponential backoff and jitter; HTTP 429 uses `Retry-After` when provided.
Delivery errors are not retried. A successful response means Ecomail accepted at
least one recipient, not that the email reached an inbox.

| Exception | Meaning | Useful attributes |
| --- | --- | --- |
| `MailConfigurationError` | Missing or invalid settings. | |
| `MailDeliveryError` | Rejected request or invalid provider response. | `status_code`, `detail`, `retryable` |
| `MailConnectionError` | Connection failure or server error. | `status_code`, `attempts`, `retryable` |
| `MailRateLimitError` | HTTP 429; a `MailConnectionError`. | `retry_after`, `retryable` |
| `MailServiceClosedError` | Service used after `close()`. | |

Mail exceptions derive from `MailError`. Template loading and validation can
raise `TemplateNotFoundError` or `TemplateValidationError`; rendering and
variable processing can raise `TemplateRenderError` or
`TemplateVariableError`.

The `afmail_service` loggers use Python's standard `logging` module and are
silent unless the host application configures logging. Do not expose API keys,
recipient addresses, or provider error details in public logs.

## Testing

### Credential-free unit tests

From the repository root, run the unit modules explicitly:

```sh
PYTHONPATH=tests python -m unittest -v test_config test_message test_service test_templates test_transport
```

These tests exercise configuration, message validation, template rendering,
request payloads and provider responses, retries, and service behavior. They
use fake HTTP responses: no API key or network access is required, and no
email is sent. They do **not** prove that the real Ecomail API accepts the
requests or that mail reaches an inbox.

Shared fixtures live in `tests/_support.py`. They use reserved `example.test`
addresses by default. To change the addresses used by the shared fixtures, set
any of `TEST_EMAIL_SENDER`, `TEST_EMAIL_RECIPIENT`, `TEST_EMAIL_CC`,
`TEST_EMAIL_BCC`, and `TEST_EMAIL_REPLY_TO` before starting the tests. These
are unit-test inputs, not live API settings; configuration-specific test cases
use their own isolated environment.

**Important:** general discovery with `-p 'test_*.py'` also includes
`test_live_ecomail.py`. It fails without live settings and can send real email
if those settings are present.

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
python -m unittest discover -s tests -p 'test_live_ecomail.py' -v
```