class MailError(Exception):
    """Base exception for the mail package.

    ``retryable`` tells callers whether repeating the same request may succeed.
    """

    retryable = False


class MailConfigurationError(MailError):
    """Raised when mail configuration is invalid."""


class MailConnectionError(MailError):
    """Raised when the mail provider cannot be reached or fails temporarily.

    ``status_code`` is the HTTP status when the provider answered (e.g. 5xx),
    ``attempts`` is the number of tries made once the service gave up.
    """

    retryable = True

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        attempts: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.attempts = attempts


class MailTimeoutError(MailConnectionError):
    """Raised when the provider did not answer in time.

    Not retried: the message may already have been accepted, so repeating it
    could deliver it twice.
    """

    retryable = False


class MailRateLimitError(MailConnectionError):
    """Raised when the provider rate limit is reached (HTTP 429)."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message, status_code=429)
        self.retry_after = retry_after


class MailDeliveryError(MailError):
    """Raised when the provider permanently rejects an email; retrying will not help.

    ``status_code`` is the HTTP status (if any) and ``detail`` the provider's
    explanation (truncated), when available.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        detail: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.detail = detail
