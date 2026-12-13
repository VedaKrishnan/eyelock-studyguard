import base64
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from app.core.config import Settings
from app.services.email_service import (
    _attempt_smtp_send,
    _scrub_secrets,
    get_smtp_configuration_status,
)
from test_smtp_connectivity import check_smtp_connectivity


def _email_log(body_html: str = "<p>Study report</p>") -> SimpleNamespace:
    return SimpleNamespace(
        recipient_email="parent@example.com",
        subject_line="Study report",
        body_html=body_html,
        body_text="Study report",
    )


def test_resend_configuration_does_not_require_smtp_credentials():
    settings = Settings(
        _env_file=None,
        RESEND_API_KEY="re_test_secret",
        RESEND_FROM_EMAIL="onboarding@resend.dev",
    )

    assert settings.smtp_missing_fields == []
    assert settings.smtp_configured
    with patch("app.services.email_service.get_settings", return_value=settings):
        status = get_smtp_configuration_status()
    assert status["configured"]
    assert status["missing_fields"] == []
    assert status["masked_from_email"] == "on***@resend.dev"


def test_resend_send_encodes_pdf_and_inline_chart_without_smtp():
    settings = Settings(
        _env_file=None,
        RESEND_API_KEY="re_test_secret",
        RESEND_FROM_EMAIL="onboarding@resend.dev",
    )
    chart = base64.b64encode(b"chart-png").decode("ascii")
    log = _email_log(f'<p>Study report</p><img src="data:image/png;base64,{chart}">')
    response = httpx.Response(200, json={"id": "email_123"})

    with (
        patch("app.services.email_service.get_settings", return_value=settings),
        patch("app.services.email_service.httpx.post", return_value=response) as post,
        patch("app.services.email_service.smtplib.SMTP") as smtp,
    ):
        ok, error = _attempt_smtp_send(log, pdf_bytes=b"report-pdf")

    assert (ok, error) == (True, None)
    smtp.assert_not_called()
    args, kwargs = post.call_args
    assert args == ("https://api.resend.com/emails",)
    assert kwargs["headers"]["Authorization"] == "Bearer re_test_secret"
    assert kwargs["timeout"] == 10.0
    payload = kwargs["json"]
    assert payload["from"] == "onboarding@resend.dev"
    assert payload["to"] == ["parent@example.com"]
    assert payload["subject"] == "Study report"
    assert payload["text"] == "Study report"
    assert 'src="cid:studyguard_chart"' in payload["html"]
    assert payload["attachments"] == [
        {
            "filename": "progress_chart.png",
            "content": chart,
            "content_id": "studyguard_chart",
        },
        {
            "filename": "EyeLock_Study_Report.pdf",
            "content": base64.b64encode(b"report-pdf").decode("ascii"),
        },
    ]


def test_resend_api_errors_are_reported_without_exposing_api_key():
    secret = "re_test_secret"
    settings = Settings(
        _env_file=None,
        RESEND_API_KEY=secret,
        RESEND_FROM_EMAIL="onboarding@resend.dev",
    )
    response = httpx.Response(401, json={"message": f"Invalid key {secret}"})

    with (
        patch("app.services.email_service.get_settings", return_value=settings),
        patch("app.services.email_service.httpx.post", return_value=response),
    ):
        ok, error = _attempt_smtp_send(_email_log())

    assert not ok
    assert error is not None
    assert "HTTP 401" in error
    assert secret not in error
    assert "[REDACTED]" in error
    assert secret not in _scrub_secrets(f"failure {secret}", settings)


def test_smtp_diagnostic_skips_smtp_when_resend_is_configured(monkeypatch, capsys):
    monkeypatch.setenv("RESEND_API_KEY", "re_test_secret")
    monkeypatch.setenv("RESEND_FROM_EMAIL", "onboarding@resend.dev")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        with patch("app.services.email_service.smtplib.SMTP") as smtp:
            assert check_smtp_connectivity() == 0
        smtp.assert_not_called()
        assert "SMTP connectivity check skipped" in capsys.readouterr().out
    finally:
        get_settings.cache_clear()
