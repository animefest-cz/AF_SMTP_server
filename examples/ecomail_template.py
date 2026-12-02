from afmail_service import EcomailTemplateMessage, MailService

message = EcomailTemplateMessage.create(
    template_id=123,
    to="recipient@example.com",
    subject="Registration confirmation",
    variables={"first_name": "Tomas", "registration_id": "REG-123"},
)

# Requires real Ecomail environment variables and a valid Ecomail template ID.
with MailService() as mail:
    print(mail.send_provider_template_detailed(message))
