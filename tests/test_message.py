import unittest

from _support import (
    TEST_RECIPIENT,
    make_message,
)

from afmail_service.message import MailAttachment


class MessageTests(unittest.TestCase):
    def test_create_normalizes_and_deduplicates_addresses(self):
        message = make_message(to=[f" {TEST_RECIPIENT} ", TEST_RECIPIENT])

        self.assertEqual(message.to, (TEST_RECIPIENT,))

    def test_create_rejects_empty_or_invalid_messages(self):
        invalid_cases = (
            ("no recipients", {"to": []}),
            ("blank subject", {"subject": "  "}),
            ("newline in subject", {"subject": "first\nsecond"}),
            ("empty bodies", {"text_body": "", "html_body": ""}),
            ("invalid reply-to", {"reply_to": "not-an-address"}),
            ("invalid sender", {"sender": "not-an-address"}),
            ("newline in sender name", {"sender_name": "first\nsecond"}),
        )
        for description, overrides in invalid_cases:
            with self.subTest(case=description):
                with self.assertRaises(ValueError):
                    make_message(**overrides)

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
