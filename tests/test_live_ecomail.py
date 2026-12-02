"""Opt-in integration tests that send real email through Ecomail."""

import json
import os
import sys
import unittest
from datetime import date
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _path in (_ROOT, _ROOT / "src"):
    if _path.is_dir() and str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from afmail_service import EcomailTemplateMessage, MailConfig, MailService
from afmail_service.templates import TemplateService


class LiveEcomailTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = MailConfig.from_env()
        recipient = os.environ.get("TEST_EMAIL_RECIPIENT", "").strip()
        if not recipient:
            raise ValueError("TEST_EMAIL_RECIPIENT is required for live tests")

        cls.recipient = recipient
        cls.local_message = TemplateService(
            Path(__file__).resolve().parents[1] / "email_templates"
        ).create_message(
            "test_email",
            to=recipient,
            variables={"name": "Ecomail test", "test_id": 1, "test_date": date.today()},
        )

    def test_local_template(self):
        with MailService(self.config) as mail:
            result = mail.send_detailed(self.local_message)
        self.assertEqual(result.accepted_recipients, 1)
        self.assertEqual(result.rejected_recipients, 0)

    def test_ecomail_template(self):
        raw_template_id = os.environ.get("TEST_ECOMAIL_TEMPLATE_ID", "").strip()
        if not raw_template_id:
            self.skipTest("TEST_ECOMAIL_TEMPLATE_ID is not configured")
        try:
            template_id = int(raw_template_id)
            if template_id <= 0:
                raise ValueError
        except ValueError as exc:
            raise ValueError("TEST_ECOMAIL_TEMPLATE_ID must be a positive integer") from exc

        raw_variables = os.environ.get("TEST_ECOMAIL_TEMPLATE_VARIABLES", "").strip()
        variables = json.loads(raw_variables) if raw_variables else {}
        if not isinstance(variables, dict):
            raise ValueError("TEST_ECOMAIL_TEMPLATE_VARIABLES must be a JSON object")

        provider_message = EcomailTemplateMessage.create(
            template_id=template_id,
            to=self.recipient,
            subject="Standalone Mail live test - Ecomail template",
            variables=variables,
        )
        with MailService(self.config) as mail:
            result = mail.send_provider_template_detailed(provider_message)
        self.assertEqual(result.accepted_recipients, 1)
        self.assertEqual(result.rejected_recipients, 0)
