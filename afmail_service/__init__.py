import logging

from .config import MailConfig
from .exceptions import (
    MailConfigurationError,
    MailConnectionError,
    MailDeliveryError,
    MailError,
    MailRateLimitError,
    MailServiceClosedError,
)
from .message import MailAttachment, MailMessage
from .provider_template import EcomailTemplateMessage
from .service import MailService
from .transport import DeliveryResult, EcomailTransport
from .templates import (
    EmailTemplate,
    TemplateBody,
    TemplateDirectoryValidator,
    TemplateError,
    TemplateLoader,
    TemplateNotFoundError,
    TemplateRenderer,
    TemplateRenderError,
    TemplateService,
    TemplateValidationError,
    TemplateVariableDefinition,
    TemplateVariableError,
    TemplateVariableProcessor,
    TemplateVariableType,
)

logging.getLogger(__name__).addHandler(logging.NullHandler())

__all__ = [
    "DeliveryResult", "EcomailTemplateMessage", "EcomailTransport", "EmailTemplate",
    "MailAttachment", "MailConfig", "MailConfigurationError", "MailConnectionError",
    "MailDeliveryError", "MailError", "MailMessage", "MailRateLimitError", "MailService",
    "MailServiceClosedError", "TemplateBody", "TemplateDirectoryValidator", "TemplateError",
    "TemplateLoader", "TemplateNotFoundError", "TemplateRenderer", "TemplateRenderError",
    "TemplateService", "TemplateValidationError", "TemplateVariableDefinition",
    "TemplateVariableError", "TemplateVariableProcessor", "TemplateVariableType",
]
