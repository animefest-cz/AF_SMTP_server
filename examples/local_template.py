from datetime import date
import sys
from pathlib import Path
import logging
ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG)
ch = logging.StreamHandler()
ch.setLevel(logging.DEBUG)
formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
ch.setFormatter(formatter)
logger.addHandler(ch)

# NullHandler does not output logs; attach a handler to the package logger.
mail_logger = logging.getLogger("standalone_mail")
mail_logger.setLevel(logging.DEBUG)
mail_logger.addHandler(ch)
mail_logger.propagate = False

from afmail_service import MailService
from afmail_service.templates import TemplateDirectoryValidator, TemplateService

TEMPLATES = ROOT / "email_templates"
logger.info(f"Validating templates in {TEMPLATES}")
TemplateDirectoryValidator(TEMPLATES).validate_all()
message = TemplateService(TEMPLATES).create_message(
    "test_email",
    to="tomas.minovky@gmail.com",
    variables={"name": "Tomas", "test_id": 123, "test_date": date.today()},
)

logger.info("Sending email message")
# Requires real Ecomail environment variables.
with MailService() as mail:
    result = mail.send_detailed(message)
    logger.info(f"Email send result: {result}")
