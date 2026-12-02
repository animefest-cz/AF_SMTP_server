"""Shared, credential-free values and factories for unit tests."""

import os

from afmail_service import MailConfig, MailMessage


TEST_API_KEY = "unit-test-api-key"
TEST_SENDER = os.getenv("TEST_EMAIL_SENDER", "sender@example.test")
TEST_RECIPIENT = os.getenv("TEST_EMAIL_RECIPIENT", "recipient@example.test")
TEST_CC = os.getenv("TEST_EMAIL_CC", "cc@example.test")
TEST_BCC = os.getenv("TEST_EMAIL_BCC", "bcc@example.test")
TEST_REPLY_TO = os.getenv("TEST_EMAIL_REPLY_TO", "reply@example.test")
TEST_RECIPIENT_NAME = "Test Recipient"


def make_config(**overrides):
    values = {
        "api_key": TEST_API_KEY,
        "sender": TEST_SENDER,
        "sender_name": "Unit Test Sender",
        "reply_to": TEST_REPLY_TO,
    }
    values.update(overrides)
    return MailConfig(**values)


def make_message(**overrides):
    values = {
        "to": TEST_RECIPIENT,
        "subject": "Unit test message",
        "text_body": "Plain-text body",
        "html_body": "<p>HTML body</p>",
    }
    values.update(overrides)
    return MailMessage.create(**values)
