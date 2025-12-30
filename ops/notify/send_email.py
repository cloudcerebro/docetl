"""Email delivery for research reports.

This module sends generated Markdown reports via SMTP email.
It converts Markdown to readable plain text and supports multiple recipients.

SMTP configuration is read from environment variables:
- SMTP_HOST: SMTP server hostname
- SMTP_PORT: SMTP server port (usually 587 for TLS, 465 for SSL)
- SMTP_USER: SMTP authentication username
- SMTP_PASSWORD: SMTP authentication password
- SMTP_SENDER: Email address to send from
"""

import os
import re
import smtplib
import ssl
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any


# Default subject template
DEFAULT_SUBJECT_TEMPLATE = "Research Literature Report - {date}"


def transform(
    report_markdown: str,
    *,
    recipients: list[str],
    subject: str | None = None,
    smtp_host: str | None = None,
    smtp_port: int | None = None,
    smtp_user: str | None = None,
    smtp_password: str | None = None,
    smtp_sender: str | None = None,
    use_tls: bool = True,
) -> dict[str, Any]:
    """
    Send a Markdown report via email.

    Args:
        report_markdown: The Markdown report string to send.
        recipients: List of email addresses to send to.
        subject: Email subject line. If None, uses default with current date.
        smtp_host: SMTP server. Falls back to SMTP_HOST env var.
        smtp_port: SMTP port. Falls back to SMTP_PORT env var (default 587).
        smtp_user: SMTP username. Falls back to SMTP_USER env var.
        smtp_password: SMTP password. Falls back to SMTP_PASSWORD env var.
        smtp_sender: Sender email. Falls back to SMTP_SENDER env var.
        use_tls: Whether to use TLS (default True for port 587).

    Returns:
        Dict with:
            - success: bool
            - recipients: list[str] (who was emailed)
            - subject: str
            - error: str | None (if failed)
    """
    # Resolve SMTP configuration from params or environment
    config = _resolve_smtp_config(
        smtp_host=smtp_host,
        smtp_port=smtp_port,
        smtp_user=smtp_user,
        smtp_password=smtp_password,
        smtp_sender=smtp_sender,
    )

    # Validate configuration
    validation_error = _validate_config(config, recipients)
    if validation_error:
        return {
            "success": False,
            "recipients": recipients,
            "subject": subject or "",
            "error": validation_error,
        }

    # Build subject line
    if subject is None:
        date_str = datetime.now().strftime("%Y-%m-%d")
        subject = DEFAULT_SUBJECT_TEMPLATE.format(date=date_str)

    # Convert Markdown to plain text for email body
    plain_text = _markdown_to_plain_text(report_markdown)

    # Build email message
    msg = _build_message(
        sender=config["sender"],
        recipients=recipients,
        subject=subject,
        body_text=plain_text,
        body_markdown=report_markdown,
    )

    # Send email
    try:
        _send_smtp(
            msg=msg,
            host=config["host"],
            port=config["port"],
            user=config["user"],
            password=config["password"],
            use_tls=use_tls,
        )

        return {
            "success": True,
            "recipients": recipients,
            "subject": subject,
            "error": None,
        }

    except Exception as e:
        return {
            "success": False,
            "recipients": recipients,
            "subject": subject,
            "error": str(e),
        }


def _resolve_smtp_config(
    *,
    smtp_host: str | None,
    smtp_port: int | None,
    smtp_user: str | None,
    smtp_password: str | None,
    smtp_sender: str | None,
) -> dict[str, Any]:
    """Resolve SMTP config from parameters or environment variables."""
    port_env = os.environ.get("SMTP_PORT")

    return {
        "host": smtp_host or os.environ.get("SMTP_HOST"),
        "port": smtp_port or (int(port_env) if port_env else 587),
        "user": smtp_user or os.environ.get("SMTP_USER"),
        "password": smtp_password or os.environ.get("SMTP_PASSWORD"),
        "sender": smtp_sender or os.environ.get("SMTP_SENDER"),
    }


def _validate_config(config: dict[str, Any], recipients: list[str]) -> str | None:
    """
    Validate SMTP configuration and recipients.

    Returns error message if invalid, None if valid.
    """
    if not config["host"]:
        return "SMTP_HOST not configured"

    if not config["user"]:
        return "SMTP_USER not configured"

    if not config["password"]:
        return "SMTP_PASSWORD not configured"

    if not config["sender"]:
        return "SMTP_SENDER not configured"

    if not recipients:
        return "No recipients specified"

    # Basic email format validation
    email_pattern = re.compile(r"^[^@]+@[^@]+\.[^@]+$")
    for recipient in recipients:
        if not email_pattern.match(recipient):
            return f"Invalid email format: {recipient}"

    if not email_pattern.match(config["sender"]):
        return f"Invalid sender email format: {config['sender']}"

    return None


def _markdown_to_plain_text(markdown: str) -> str:
    """
    Convert Markdown to readable plain text for email.

    Preserves structure while removing Markdown syntax:
    - Headings become uppercase with underlines
    - Links show URL in parentheses
    - Blockquotes become indented text
    - Lists remain readable
    """
    text = markdown

    # Convert headings (# Title -> TITLE with underline)
    text = re.sub(r"^### (.+)$", lambda m: f"\n{m.group(1)}\n" + "-" * len(m.group(1)), text, flags=re.MULTILINE)
    text = re.sub(r"^## (.+)$", lambda m: f"\n{m.group(1).upper()}\n" + "=" * len(m.group(1)), text, flags=re.MULTILINE)
    text = re.sub(r"^# (.+)$", lambda m: f"{m.group(1).upper()}\n" + "=" * len(m.group(1)), text, flags=re.MULTILINE)

    # Convert links [text](url) -> text (url)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", text)

    # Convert bold **text** -> TEXT or *text* -> text
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"\*([^*]+)\*", r"\1", text)

    # Convert blockquotes > text -> "  text"
    text = re.sub(r"^> (.+)$", r'  "\1"', text, flags=re.MULTILINE)

    # Remove horizontal rules
    text = re.sub(r"^---+$", "\n" + "-" * 60 + "\n", text, flags=re.MULTILINE)

    # Clean up excessive newlines
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()


def _build_message(
    *,
    sender: str,
    recipients: list[str],
    subject: str,
    body_text: str,
    body_markdown: str,
) -> MIMEMultipart:
    """
    Build a multipart email message with plain text and Markdown versions.

    Most email clients will show the plain text version.
    The Markdown is included as an alternative for clients that support it.
    """
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)

    # Plain text version (primary)
    text_part = MIMEText(body_text, "plain", "utf-8")
    msg.attach(text_part)

    # Markdown as text/plain attachment alternative
    # (Some clients may render it better)
    markdown_part = MIMEText(body_markdown, "plain", "utf-8")
    markdown_part.add_header("Content-Disposition", "attachment", filename="report.md")
    msg.attach(markdown_part)

    return msg


def _send_smtp(
    *,
    msg: MIMEMultipart,
    host: str,
    port: int,
    user: str,
    password: str,
    use_tls: bool,
) -> None:
    """
    Send email via SMTP with TLS.

    Raises exception on failure (caught by caller).
    """
    # Create secure SSL context
    context = ssl.create_default_context()

    if port == 465:
        # SSL connection (older style)
        with smtplib.SMTP_SSL(host, port, context=context) as server:
            server.login(user, password)
            server.send_message(msg)
    else:
        # TLS connection (modern style, port 587)
        with smtplib.SMTP(host, port) as server:
            if use_tls:
                server.starttls(context=context)
            server.login(user, password)
            server.send_message(msg)
