from __future__ import annotations

import logging
import smtplib
import threading
from datetime import datetime, timezone
from email.mime.text import MIMEText

from app.config import SmtpConfig

logger = logging.getLogger(__name__)

SMTP_TIMEOUT_SECONDS = 10

_smtp_config: SmtpConfig | None = None


def configure(smtp_config: SmtpConfig) -> None:
    global _smtp_config
    _smtp_config = smtp_config


def send_lockout_email(kind: str, source_ip: str, minutes: int | None = None) -> None:
    """Fire-and-forget: dispatched on a background thread so a slow/broken SMTP
    connection can never delay the login response or the lockout itself, which is
    already written to disk synchronously before this is called."""
    if _smtp_config is None or not _smtp_config.enabled:
        logger.debug("Lockout email skipped: SMTP not configured/enabled")
        return

    if kind == "soft":
        subject = "jamulus-recorder-dashboard: temporarily locked"
        body = (
            f"Login temporarily locked for {minutes} minutes after 5 failed attempts.\n"
            f"Source IP: {source_ip}\nTime: {datetime.now(timezone.utc).isoformat()}"
        )
    else:
        subject = "jamulus-recorder-dashboard: PERMANENTLY locked"
        body = (
            "Login permanently locked after repeated failed-attempt bursts.\n"
            "Run `python -m app.admin reset-password` over SSH to restore access.\n"
            f"Source IP: {source_ip}\nTime: {datetime.now(timezone.utc).isoformat()}"
        )

    thread = threading.Thread(target=_send_sync, args=(subject, body), daemon=True)
    thread.start()


def _send_sync(subject: str, body: str) -> None:
    config = _smtp_config
    assert config is not None
    try:
        message = MIMEText(body)
        message["Subject"] = subject
        message["From"] = config.from_address
        message["To"] = config.to_address

        with smtplib.SMTP(config.host, config.port, timeout=SMTP_TIMEOUT_SECONDS) as server:
            server.starttls()
            if config.username:
                server.login(config.username, config.password)
            server.sendmail(config.from_address, [config.to_address], message.as_string())
        logger.info("Lockout email sent: %s", subject)
    except Exception:
        logger.exception("Failed to send lockout email (lockout itself is unaffected)")
