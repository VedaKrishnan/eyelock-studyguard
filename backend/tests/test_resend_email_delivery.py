import base64
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from app.core.config import Settings
from app.services.email_service import (
    _attempt_smtp_send,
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


def _smtp_settings(**overrides) -> Settings:
    values = {
        "SMTP_HOST": "smtp.gmail.com",
        "SMTP_PORT": 587,
        "SMTP_USERNAME": "sender@gmail.com",
        "SMTP_PASSWORD": "test_gmail_app_password",
        "SMTP_FROM_EMAIL": "sender@gmail.com",
        "SMTP_USE_TLS": True,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def _resend_settings(**overrides) -> Settings:
    values = {
        "RESEND_API_KEY": "re_test_secret",
        "RESEND_FROM_EMAIL": "onboarding@resend.dev",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def _smtp_resend_settings(**overrides) -> Settings:
    values = {
        "SMTP_HOST": "smtp.gmail.com",
        "SMTP_PORT": 587,
        "SMTP_USERNAME": "sender@gmail.com",
        "SMTP_PASSWORD": "test_gmail_app_password",
        "SMTP_FROM_EMAIL": "sender@gmail.com",
        "SMTP_USE_TLS": True,
        "RESEND_API_KEY": "re_test_secret",
        "RESEND_FROM_EMAIL": "onboarding@resend.dev",
    }
    values.update(overrides)
    return _smtp_settings(**values)


def test_resend_configuration_is_sufficient_without_smtp_or_fallback_flags():
    settings = Settings(
        _env_file=None,
        RESEND_API_KEY="re_test_secret",
        RESEND_FROM_EMAIL="onboarding@resend.dev",
    )

    assert not settings.smtp_configured
    assert "SMTP_USERNAME" in settings.smtp_missing_fields
    assert settings.resend_configured
    assert not settings.resend_fallback_configured
    assert settings.email_delivery_configured
    with patch("app.services.email_service.get_settings", return_value=settings):
        status = get_smtp_configuration_status()
    assert not status["configured"]
    assert status["email_delivery_configured"]
    assert status["resend_configured"]
    assert status["missing_fields"]


def test_health_reports_resend_as_available_without_legacy_fallback_flags():
    settings = Settings(
        _env_file=None,
        RESEND_API_KEY="re_test_secret",
        RESEND_FROM_EMAIL="onboarding@resend.dev",
        ENABLE_BACKGROUND_SCHEDULER=False,
    )

    with (
        patch("app.main.get_settings", return_value=settings),
        patch("app.services.email_service.get_settings", return_value=settings),
    ):
        from app.main import create_app

        app = create_app()
        health_check = next(
            route.endpoint
            for route in app.routes
            if getattr(route, "path", None) == "/health"
        )
        health = health_check()

    assert health["smtp_configured"] is False
    assert health["email_delivery_configured"] is True
    assert health["resend_configured"] is True
    assert health["resend_fallback_configured"] is False


def test_smtp_is_used_when_resend_is_not_configured():
    settings = _smtp_settings()
    chart = base64.b64encode(b"chart-png").decode("ascii")
    log = _email_log(f'<p>Study report</p><img src="data:image/png;base64,{chart}">')

    with (
        patch("app.services.email_service.get_settings", return_value=settings),
        patch("app.services.email_service.smtplib.SMTP") as smtp,
        patch("app.services.email_service.httpx.post") as resend_post,
    ):
        ok, error = _attempt_smtp_send(log, pdf_bytes=b"report-pdf")

    assert (ok, error) == (True, None)
    smtp.assert_called_once_with("smtp.gmail.com", 587, timeout=10)
    server = smtp.return_value.__enter__.return_value
    server.starttls.assert_called_once_with()
    server.login.assert_called_once_with("sender@gmail.com", "test_gmail_app_password")
    sent_message = server.send_message.call_args.args[0]
    assert sent_message["To"] == "parent@example.com"
    resend_post.assert_not_called()


def test_smtp_failure_without_resend_returns_clear_failure():
    settings = _smtp_settings()

    with (
        patch("app.services.email_service.get_settings", return_value=settings),
        patch(
            "app.services.email_service.smtplib.SMTP",
            side_effect=OSError("connection refused"),
        ),
        patch("app.services.email_service.httpx.post") as resend_post,
    ):
        ok, error = _attempt_smtp_send(_email_log())

    assert not ok
    assert "connection refused" in error
    resend_post.assert_not_called()


def test_resend_is_primary_and_does_not_require_a_recipient_allowlist():
    settings = _smtp_resend_settings(
        RESEND_FALLBACK_ENABLED=False,
        RESEND_FALLBACK_RECIPIENTS="",
    )
    response = httpx.Response(201, json={"id": "email_123"})
    chart = base64.b64encode(b"chart-png").decode("ascii")
    log = _email_log(f'<p>Study report</p><img src="data:image/png;base64,{chart}">')

    with (
        patch("app.services.email_service.get_settings", return_value=settings),
        patch("app.services.email_service.smtplib.SMTP", side_effect=OSError("blocked")) as smtp,
        patch("app.services.email_service.httpx.post", return_value=response) as post,
    ):
        ok, error = _attempt_smtp_send(log, pdf_bytes=b"report-pdf")

    assert (ok, error) == (True, None)
    assert not settings.resend_fallback_configured
    post.assert_called_once()
    kwargs = post.call_args.kwargs
    assert kwargs["timeout"] == 5
    assert kwargs["json"]["to"] == ["parent@example.com"]
    assert kwargs["json"]["from"] == "onboarding@resend.dev"
    assert [attachment["filename"] for attachment in kwargs["json"]["attachments"]] == [
        "progress_chart.png",
        "EyeLock_Study_Report.pdf",
    ]
    smtp.assert_not_called()


def test_resend_failure_falls_back_to_smtp_and_does_not_log_private_response(caplog):
    settings = _smtp_resend_settings()
    private_response = "private message text and recipient@example.com"
    response = httpx.Response(503, json={"message": private_response})

    with (
        patch("app.services.email_service.get_settings", return_value=settings),
        patch(
            "app.services.email_service.smtplib.SMTP",
            side_effect=OSError("Network is unreachable"),
        ),
        patch("app.services.email_service.httpx.post", return_value=response),
    ):
        ok, error = _attempt_smtp_send(_email_log())

    assert not ok
    assert "HTTP 503" in error
    assert "Network is unreachable" in error
    assert private_response not in error
    assert private_response not in caplog.text


def test_invalid_resend_api_key_returns_provider_error_without_exposing_key(caplog):
    secret = "re_invalid_secret"
    settings = _resend_settings(RESEND_API_KEY=secret)
    response = httpx.Response(401, json={"message": f"Invalid API key {secret}"})

    with (
        patch("app.services.email_service.get_settings", return_value=settings),
        patch("app.services.email_service.httpx.post", return_value=response) as post,
    ):
        ok, error = _attempt_smtp_send(_email_log())

    assert not ok
    assert "HTTP 401" in error
    assert secret not in error
    assert secret not in caplog.text
    assert post.call_args.kwargs["headers"]["Authorization"] == f"Bearer {secret}"


def test_smtp_diagnostic_checks_smtp_even_when_resend_is_configured(monkeypatch, capsys):
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USERNAME", "sender@gmail.com")
    monkeypatch.setenv("SMTP_PASSWORD", "test_gmail_app_password")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "sender@gmail.com")
    monkeypatch.setenv("SMTP_USE_TLS", "true")
    monkeypatch.setenv("RESEND_API_KEY", "re_test_secret")
    monkeypatch.setenv("RESEND_FROM_EMAIL", "onboarding@resend.dev")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        with patch("app.services.email_service.smtplib.SMTP") as smtp:
            smtp.return_value.__enter__.return_value.noop.return_value = (250, b"OK")
            assert check_smtp_connectivity() == 0
        server = smtp.return_value.__enter__.return_value
        server.starttls.assert_called_once_with()
        server.login.assert_called_once()
        output = capsys.readouterr().out
        assert "SMTP connectivity check skipped" not in output
        assert "SMTP authentication  : SUCCESS" in output
    finally:
        get_settings.cache_clear()
