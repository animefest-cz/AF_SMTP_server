FROM python:3.12-slim AS build

ENV PIP_NO_CACHE_DIR=1
COPY requirements.txt .
RUN pip install --prefix=/install -r requirements.txt \
    && find /install -type d -name tests -prune -exec rm -rf {} +


FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MALLOC_ARENA_MAX=2 \
    MALLOC_MMAP_THRESHOLD_=131072 \
    MALLOC_TRIM_THRESHOLD_=131072

# Runtime only: the dependencies and the application. Templates are mounted at /app/email_templates.
COPY --from=build /install /usr/local
RUN python -m pip uninstall -y pip \
    && useradd --system --uid 10001 --no-create-home afmail \
    && mkdir -p /app/email_templates

WORKDIR /app
COPY src/afmail_service ./afmail_service

USER afmail

ENV SMTP_HOST=0.0.0.0 \
    SMTP_PORT=2525 \
    TEMPLATE_DIR=/app/email_templates

EXPOSE 2525

HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD ["python", "-m", "afmail_service", "--healthcheck"]

STOPSIGNAL SIGTERM
ENTRYPOINT ["python", "-m", "afmail_service"]
