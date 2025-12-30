"""Tests for ops/notify/send_email.py (mocked, no real emails sent)."""

from unittest.mock import Mock, patch, MagicMock

from ops.notify.send_email import (
    transform,
    _resolve_smtp_config,
    _validate_config,
    _markdown_to_plain_text,
    _build_message,
)


# =============================================================================
# Sample data
# =============================================================================

SAMPLE_MARKDOWN = """# Research Literature Report

**Generated:** 2024-01-15

## heart failure telemedicine
*2 papers in this topic*

### PMID: [12345678](https://pubmed.ncbi.nlm.nih.gov/12345678/)

- **Study Design:** randomized controlled trial
- **Population:** 500 adult patients

> We conducted a randomized controlled trial

---

*This report was generated automatically.*
"""


# =============================================================================
# Test Markdown to plain text conversion
# =============================================================================

def test_markdown_to_plain_text_headings():
    """Headings should be converted to uppercase with underlines."""
    md = "# Main Title\n\n## Section\n\n### Subsection"
    text = _markdown_to_plain_text(md)

    assert "MAIN TITLE" in text
    assert "SECTION" in text
    assert "Subsection" in text


def test_markdown_to_plain_text_links():
    """Links should show URL in parentheses."""
    md = "See [PubMed](https://pubmed.ncbi.nlm.nih.gov/123/)"
    text = _markdown_to_plain_text(md)

    assert "PubMed (https://pubmed.ncbi.nlm.nih.gov/123/)" in text


def test_markdown_to_plain_text_bold():
    """Bold text should have asterisks removed."""
    md = "This is **important** text"
    text = _markdown_to_plain_text(md)

    assert "important" in text
    assert "**" not in text


def test_markdown_to_plain_text_blockquotes():
    """Blockquotes should be indented with quotes."""
    md = "> This is a quote"
    text = _markdown_to_plain_text(md)

    assert '"This is a quote"' in text


def test_markdown_to_plain_text_full_report():
    """Full report should convert cleanly."""
    text = _markdown_to_plain_text(SAMPLE_MARKDOWN)

    # Should have converted headings
    assert "RESEARCH LITERATURE REPORT" in text

    # Should have readable content
    assert "randomized controlled trial" in text
    assert "500 adult patients" in text

    # Should have no Markdown artifacts
    assert "**" not in text
    assert "###" not in text


# =============================================================================
# Test configuration resolution
# =============================================================================

def test_resolve_smtp_config_from_params():
    """Parameters should override environment variables."""
    with patch.dict("os.environ", {"SMTP_HOST": "env-host"}):
        config = _resolve_smtp_config(
            smtp_host="param-host",
            smtp_port=587,
            smtp_user="user",
            smtp_password="pass",
            smtp_sender="sender@test.com",
        )

    assert config["host"] == "param-host"


def test_resolve_smtp_config_from_env():
    """Should fall back to environment variables."""
    env = {
        "SMTP_HOST": "smtp.example.com",
        "SMTP_PORT": "587",
        "SMTP_USER": "user@example.com",
        "SMTP_PASSWORD": "secret",
        "SMTP_SENDER": "noreply@example.com",
    }

    with patch.dict("os.environ", env, clear=True):
        config = _resolve_smtp_config(
            smtp_host=None,
            smtp_port=None,
            smtp_user=None,
            smtp_password=None,
            smtp_sender=None,
        )

    assert config["host"] == "smtp.example.com"
    assert config["port"] == 587
    assert config["user"] == "user@example.com"


# =============================================================================
# Test configuration validation
# =============================================================================

def test_validate_config_missing_host():
    """Missing host should fail validation."""
    config = {"host": None, "user": "u", "password": "p", "sender": "s@t.com"}
    error = _validate_config(config, ["r@t.com"])
    assert "SMTP_HOST" in error


def test_validate_config_missing_recipients():
    """Empty recipients should fail validation."""
    config = {"host": "h", "user": "u", "password": "p", "sender": "s@t.com"}
    error = _validate_config(config, [])
    assert "No recipients" in error


def test_validate_config_invalid_email():
    """Invalid email format should fail validation."""
    config = {"host": "h", "user": "u", "password": "p", "sender": "s@t.com"}
    error = _validate_config(config, ["not-an-email"])
    assert "Invalid email" in error


def test_validate_config_valid():
    """Valid config should pass."""
    config = {"host": "h", "user": "u", "password": "p", "sender": "s@t.com"}
    error = _validate_config(config, ["valid@email.com"])
    assert error is None


# =============================================================================
# Test message building
# =============================================================================

def test_build_message_structure():
    """Message should have correct structure."""
    msg = _build_message(
        sender="from@test.com",
        recipients=["to@test.com"],
        subject="Test Subject",
        body_text="Plain text body",
        body_markdown="# Markdown body",
    )

    assert msg["Subject"] == "Test Subject"
    assert msg["From"] == "from@test.com"
    assert msg["To"] == "to@test.com"


def test_build_message_multiple_recipients():
    """Multiple recipients should be comma-separated."""
    msg = _build_message(
        sender="from@test.com",
        recipients=["a@test.com", "b@test.com"],
        subject="Test",
        body_text="text",
        body_markdown="md",
    )

    assert "a@test.com, b@test.com" in msg["To"]


# =============================================================================
# Test transform with mocked SMTP
# =============================================================================

def test_transform_success():
    """Successful send should return success result."""
    env = {
        "SMTP_HOST": "smtp.test.com",
        "SMTP_PORT": "587",
        "SMTP_USER": "user",
        "SMTP_PASSWORD": "pass",
        "SMTP_SENDER": "sender@test.com",
    }

    with patch.dict("os.environ", env, clear=True):
        with patch("ops.notify.send_email._send_smtp") as mock_send:
            result = transform(
                SAMPLE_MARKDOWN,
                recipients=["recipient@test.com"],
            )

    assert result["success"] is True
    assert result["recipients"] == ["recipient@test.com"]
    assert "Research Literature Report" in result["subject"]
    assert result["error"] is None
    mock_send.assert_called_once()


def test_transform_custom_subject():
    """Custom subject should be used."""
    env = {
        "SMTP_HOST": "smtp.test.com",
        "SMTP_PORT": "587",
        "SMTP_USER": "user",
        "SMTP_PASSWORD": "pass",
        "SMTP_SENDER": "sender@test.com",
    }

    with patch.dict("os.environ", env, clear=True):
        with patch("ops.notify.send_email._send_smtp"):
            result = transform(
                SAMPLE_MARKDOWN,
                recipients=["r@test.com"],
                subject="Custom Subject Line",
            )

    assert result["subject"] == "Custom Subject Line"


def test_transform_validation_failure():
    """Validation failure should return error without sending."""
    with patch.dict("os.environ", {}, clear=True):
        with patch("ops.notify.send_email._send_smtp") as mock_send:
            result = transform(
                SAMPLE_MARKDOWN,
                recipients=["r@test.com"],
            )

    assert result["success"] is False
    assert "not configured" in result["error"]
    mock_send.assert_not_called()


def test_transform_smtp_failure():
    """SMTP failure should return error result."""
    env = {
        "SMTP_HOST": "smtp.test.com",
        "SMTP_PORT": "587",
        "SMTP_USER": "user",
        "SMTP_PASSWORD": "pass",
        "SMTP_SENDER": "sender@test.com",
    }

    with patch.dict("os.environ", env, clear=True):
        with patch("ops.notify.send_email._send_smtp", side_effect=Exception("Connection refused")):
            result = transform(
                SAMPLE_MARKDOWN,
                recipients=["r@test.com"],
            )

    assert result["success"] is False
    assert "Connection refused" in result["error"]


if __name__ == "__main__":
    test_markdown_to_plain_text_headings()
    test_markdown_to_plain_text_links()
    test_markdown_to_plain_text_bold()
    test_markdown_to_plain_text_blockquotes()
    test_markdown_to_plain_text_full_report()
    test_resolve_smtp_config_from_params()
    test_resolve_smtp_config_from_env()
    test_validate_config_missing_host()
    test_validate_config_missing_recipients()
    test_validate_config_invalid_email()
    test_validate_config_valid()
    test_build_message_structure()
    test_build_message_multiple_recipients()
    test_transform_success()
    test_transform_custom_subject()
    test_transform_validation_failure()
    test_transform_smtp_failure()
    print("All tests passed!")
