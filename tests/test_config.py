import os
import unittest
from unittest.mock import patch

from afmail_service.config import MailConfig
from afmail_service.exceptions import MailConfigurationError


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.environment = {
            "ECOMAIL_API_KEY": "unit-test-api-key",
            "EMAIL_FROM": "sender@example.test",
        }

    def load_config(self, environment):
        with patch.dict(os.environ, environment, clear=True):
            return MailConfig.from_env()

    def test_from_env_reads_and_normalizes_supported_settings(self):
        environment = {
            **self.environment,
            "EMAIL_FROM": " sender@example.test ",
            "EMAIL_FROM_NAME": " Unit Test Sender ",
            "EMAIL_REPLY_TO": " reply@example.test ",
            "EMAIL_TIMEOUT_SECONDS": "4.5",
            "EMAIL_RETRY_ATTEMPTS": "4",
            "EMAIL_RETRY_DELAY_SECONDS": "0.25",
            "EMAIL_CLICK_TRACKING": "true",
            "EMAIL_OPEN_TRACKING": "yes",
            "EMAIL_ALLOWED_FROM_DOMAINS": " Apps.Example.test, other.test ,",
        }
        config = self.load_config(environment)

        self.assertEqual(config.api_key, "unit-test-api-key")
        self.assertEqual(config.sender, "sender@example.test")
        self.assertEqual(config.sender_name, "Unit Test Sender")
        self.assertEqual(config.reply_to, "reply@example.test")
        self.assertEqual(config.timeout_seconds, 4.5)
        self.assertEqual(config.retry_attempts, 4)
        self.assertEqual(config.retry_delay_seconds, 0.25)
        self.assertTrue(config.click_tracking)
        self.assertTrue(config.open_tracking)
        self.assertEqual(config.allowed_sender_domains, ("apps.example.test", "other.test"))
        self.assertTrue(config.allows_sender("a@APPS.example.test"))
        self.assertTrue(config.allows_sender("a@example.test"))
        self.assertFalse(config.allows_sender("a@elsewhere.test"))

    def test_optional_settings_use_documented_defaults(self):
        config = self.load_config(self.environment)

        self.assertEqual(config.sender_name, "")
        self.assertIsNone(config.reply_to)
        self.assertEqual(config.timeout_seconds, 10.0)
        self.assertEqual(config.retry_attempts, 3)
        self.assertEqual(config.retry_delay_seconds, 2.0)
        self.assertFalse(config.click_tracking)
        self.assertFalse(config.open_tracking)

    def test_all_missing_required_variables_are_reported(self):
        with self.assertRaises(MailConfigurationError) as context:
            self.load_config({})

        self.assertIn("ECOMAIL_API_KEY", str(context.exception))
        self.assertIn("EMAIL_FROM", str(context.exception))

    def test_missing_api_key_fails(self):
        with self.assertRaisesRegex(MailConfigurationError, "ECOMAIL_API_KEY"):
            self.load_config({"EMAIL_FROM": "sender@example.test"})

    def test_invalid_sender_and_reply_to_fail(self):
        cases = (
            ({**self.environment, "EMAIL_FROM": "not-an-address"}, "EMAIL_FROM"),
            ({**self.environment, "EMAIL_REPLY_TO": "not-an-address"}, "EMAIL_REPLY_TO"),
        )
        for environment, invalid_setting in cases:
            with self.subTest(setting=invalid_setting):
                with self.assertRaisesRegex(MailConfigurationError, invalid_setting):
                    self.load_config(environment)

    def test_invalid_numeric_and_boolean_settings_fail(self):
        cases = (
            ("EMAIL_TIMEOUT_SECONDS", "not-a-number"),
            ("EMAIL_RETRY_ATTEMPTS", "many"),
            ("EMAIL_CLICK_TRACKING", "perhaps"),
        )
        for setting, value in cases:
            with self.subTest(setting=setting):
                with self.assertRaisesRegex(MailConfigurationError, setting):
                    self.load_config({**self.environment, setting: value})


if __name__ == "__main__":
    unittest.main()
