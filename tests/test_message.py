import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
for _path in (_ROOT, _ROOT / "src", Path(__file__).resolve().parent):
    if _path.is_dir() and str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from afmail_service import MailAttachment

from _support import (
    TEST_BCC,
    TEST_CC,
    TEST_RECIPIENT,
    TEST_REPLY_TO,
    TEST_SENDER,
    make_message,
)


class MessageTests(unittest.TestCase):
    def test_create_normalizes_and_deduplicates_addresses(self):
        message = make_message(
            to=[f" {TEST_RECIPIENT} ", TEST_RECIPIENT],
            cc=[TEST_CC, TEST_CC],
        )

        self.assertEqual(message.to, (TEST_RECIPIENT,))
        self.assertEqual(message.cc, (TEST_CC,))

    def test_as_email_message_builds_multipart_message(self):
        message = make_message(
            cc=TEST_CC,
            bcc=TEST_BCC,
            reply_to=TEST_REPLY_TO,
            headers={"X-Test-Id": "unit-1"},
        )

        email = message.as_email_message(TEST_SENDER)

        self.assertEqual(email["From"], TEST_SENDER)
        self.assertEqual(email["To"], TEST_RECIPIENT)
        self.assertEqual(email["Cc"], TEST_CC)
        self.assertEqual(email["Bcc"], TEST_BCC)
        self.assertEqual(email["Reply-To"], TEST_REPLY_TO)
        self.assertEqual(email["X-Test-Id"], "unit-1")
        self.assertEqual(email["Subject"], message.subject)
        self.assertEqual(email.get_body(preferencelist=("plain",)).get_content().strip(), message.text_body)
        self.assertEqual(email.get_body(preferencelist=("html",)).get_content().strip(), message.html_body)

    def test_create_rejects_empty_or_invalid_messages(self):
        invalid_cases = (
            ("no recipients", {"to": []}),
            ("blank subject", {"subject": "  "}),
            ("newline in subject", {"subject": "first\nsecond"}),
            ("empty bodies", {"text_body": "", "html_body": ""}),
            ("invalid reply-to", {"reply_to": "not-an-address"}),
        )
        for description, overrides in invalid_cases:
            with self.subTest(case=description):
                with self.assertRaises(ValueError):
                    make_message(**overrides)

    def test_create_rejects_unknown_recipient_names_and_unsafe_headers(self):
        with self.assertRaises(ValueError):
            make_message(recipient_names={"unknown@example.test": "Unknown"})

        for headers in (
            {"Subject": "Override"},
            {"X-Test": "first\nsecond"},
            {"Bad:Name": "value"},
        ):
            with self.subTest(headers=headers):
                with self.assertRaises(ValueError):
                    make_message(headers=headers)

    def test_attachment_encodes_bytes_and_validates_metadata(self):
        attachment = MailAttachment.from_bytes(
            name=" report.txt ",
            mime_type=" text/plain ",
            content=b"sample",
        )

        self.assertEqual(attachment.name, "report.txt")
        self.assertEqual(attachment.mime_type, "text/plain")
        self.assertEqual(attachment.content_base64, "c2FtcGxl")

        with self.assertRaises(ValueError):
            MailAttachment.from_bytes(name=" ", mime_type="text/plain", content=b"x")
        with self.assertRaises(ValueError):
            MailAttachment.from_bytes(name="file", mime_type="plain", content=b"x")


if __name__ == "__main__":
    unittest.main()
