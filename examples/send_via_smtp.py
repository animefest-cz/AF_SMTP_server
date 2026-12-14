"""Example SMTP client: how an application talks to the deployed server.

Usage: python examples/send_via_smtp.py [host] [port]
Credentials come from SMTP_AUTH_USERNAME / SMTP_AUTH_PASSWORD.
For a containerized server, publish port 2525 to the host (e.g. 2525:2525),
or pass the server's reachable host and published port as arguments.
"""

import json
import os
import smtplib
import sys
from email.message import EmailMessage

HOST = sys.argv[1] if len(sys.argv) > 1 else "localhost"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 2525
USER = os.environ.get("SMTP_AUTH_USERNAME")
PASSWORD = os.environ.get("SMTP_AUTH_PASSWORD")


def send(message: EmailMessage, recipients: list[str]) -> None:
    try:
        client = smtplib.SMTP(HOST, PORT, timeout=30)
    except ConnectionRefusedError:
        raise SystemExit(
            f"Connection refused by {HOST}:{PORT}. Check that the SMTP server is "
            "running and its port is published to the host (e.g. 2525:2525), "
            "or provide the correct host and port."
        ) from None
    with client:
        if client.has_extn("starttls"):
            client.starttls()
        if USER and PASSWORD:
            client.login(USER, PASSWORD)
        client.send_message(message, from_addr="app@example.com", to_addrs=recipients)


# Each application chooses its own sender and reply address with From and
# Reply-To. The From domain must be allowed by the server (EMAIL_FROM's domain
# or EMAIL_ALLOWED_FROM_DOMAINS); omit them to use the server's defaults.
FROM = "Registration Service <registration@example.com>"
REPLY_TO = "support@example.com"

# 1. Local JSON template: send only the data; the server renders it.
template_mail = EmailMessage()
template_mail["From"], template_mail["Reply-To"] = FROM, REPLY_TO
template_mail["To"] = "mtomasek.2010@gmail.com"
template_mail["X-Template"] = "test_email"
template_mail.set_content(json.dumps({"name": "Example", "test_id": 123, "test_date": "2026-11-20"}))
send(template_mail, ["mtomasek.2010@gmail.com"])

## 2. Ecomail-hosted template: subject from the header, merge variables in the body.
#hosted_mail = EmailMessage()
#hosted_mail["From"], hosted_mail["Reply-To"] = FROM, REPLY_TO
#hosted_mail["To"] = "mtomasek.2010@gmail.com"
#hosted_mail["Subject"] = "Registration confirmation"
#hosted_mail["X-Ecomail-Template-Id"] = "123"
#hosted_mail.set_content(json.dumps({"first_name": "Example"}))
#send(hosted_mail, ["mtomasek.2010@gmail.com"])

# 3. Ordinary email: relayed as written.
plain_mail = EmailMessage()
plain_mail["From"], plain_mail["Reply-To"] = FROM, REPLY_TO
plain_mail["To"] = "mtomasek.2010@gmail.com"
plain_mail["Subject"] = "Hello"
plain_mail.set_content("Plain message")
send(plain_mail, ["mtomasek.2010@gmail.com"])
