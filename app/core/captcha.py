"""Server-side CAPTCHA verification abstraction (Cloudflare Turnstile default, fail-closed)."""

from typing import Optional, Protocol

import httpx

from app.core.config import settings
from app.core.exceptions import (
    BadRequestException,
    ServiceUnavailableException,
    ValidationException,
)
from app.core.logging import get_logger

logger = get_logger(__name__)


class CaptchaVerifier(Protocol):
    """Protocol for server-side CAPTCHA verification providers."""

    async def verify(
        self,
        token: Optional[str],
        *,
        remote_ip: Optional[str] = None,
    ) -> None:
        """Verify CAPTCHA token server-side; raise domain exception on failure."""


class TurnstileCaptchaVerifier:
    """Cloudflare Turnstile server-side CAPTCHA verifier with fail-closed semantics."""

    def __init__(
        self,
        *,
        verify_url: Optional[str] = None,
        secret_key: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self._explicit_verify_url = verify_url
        self._explicit_secret_key = secret_key
        self._explicit_timeout = timeout_seconds
        self._transport = transport

    def _resolve_secret(self) -> str:
        raw = self._explicit_secret_key if self._explicit_secret_key is not None else settings.CAPTCHA_SECRET_KEY
        return (raw or "").strip()

    def _resolve_url(self) -> str:
        return (self._explicit_verify_url or settings.CAPTCHA_VERIFY_URL).strip()

    def _resolve_timeout(self) -> float:
        return float(
            self._explicit_timeout
            if self._explicit_timeout is not None
            else settings.CAPTCHA_TIMEOUT_SECONDS
        )

    async def verify(
        self,
        token: Optional[str],
        *,
        remote_ip: Optional[str] = None,
    ) -> None:
        """Validate Turnstile token against Cloudflare siteverify; never log token or secret."""
        if not settings.CAPTCHA_ENABLED:
            return

        cleaned_token = (token or "").strip()
        if not cleaned_token:
            raise BadRequestException(
                message="Verifikasi CAPTCHA wajib diisi sebelum mengirim aspirasi.",
                code="CAPTCHA_REQUIRED",
            )

        secret = self._resolve_secret()
        if not secret:
            logger.error("CAPTCHA verification unavailable: CAPTCHA_SECRET_KEY is not configured")
            raise ServiceUnavailableException(
                message="Layanan verifikasi keamanan (CAPTCHA) sementara tidak tersedia.",
                code="CAPTCHA_UNAVAILABLE",
            )

        payload = {
            "secret": secret,
            "response": cleaned_token,
        }
        if remote_ip and remote_ip.strip():
            payload["remoteip"] = remote_ip.strip()

        try:
            async with httpx.AsyncClient(
                timeout=self._resolve_timeout(),
                transport=self._transport,
            ) as client:
                response = await client.post(self._resolve_url(), data=payload)
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            logger.error(
                "CAPTCHA upstream request failed (provider=%s, exc_type=%s)",
                settings.CAPTCHA_PROVIDER,
                type(exc).__name__,
            )
            raise ServiceUnavailableException(
                message="Layanan verifikasi keamanan (CAPTCHA) sementara tidak dapat dihubungi.",
                code="CAPTCHA_UNAVAILABLE",
            ) from exc

        if response.status_code >= 500:
            logger.error(
                "CAPTCHA upstream returned server error (provider=%s, status=%d)",
                settings.CAPTCHA_PROVIDER,
                response.status_code,
            )
            raise ServiceUnavailableException(
                message="Layanan verifikasi keamanan (CAPTCHA) sementara tidak tersedia.",
                code="CAPTCHA_UNAVAILABLE",
            )

        try:
            body = response.json()
        except ValueError as exc:
            logger.error(
                "CAPTCHA upstream returned malformed JSON (provider=%s)",
                settings.CAPTCHA_PROVIDER,
            )
            raise ServiceUnavailableException(
                message="Layanan verifikasi keamanan (CAPTCHA) memberikan respons tidak valid.",
                code="CAPTCHA_UNAVAILABLE",
            ) from exc

        if not isinstance(body, dict) or not bool(body.get("success")):
            raw_codes = body.get("error-codes") if isinstance(body, dict) else None
            is_expired_or_dup = (
                isinstance(raw_codes, list)
                and "timeout-or-duplicate" in {str(code).strip().lower() for code in raw_codes}
            )
            logger.warning(
                "CAPTCHA verification rejected (provider=%s, reason=%s)",
                settings.CAPTCHA_PROVIDER,
                "timeout_or_duplicate" if is_expired_or_dup else "rejected",
            )
            raise ValidationException(
                message=(
                    "Token verifikasi CAPTCHA telah kedaluwarsa atau sudah digunakan. Silakan ulangi."
                    if is_expired_or_dup
                    else "Verifikasi CAPTCHA tidak valid atau telah kedaluwarsa. Silakan ulangi."
                ),
                code="CAPTCHA_INVALID",
            )


default_captcha_verifier: CaptchaVerifier = TurnstileCaptchaVerifier()


def get_captcha_verifier() -> CaptchaVerifier:
    """FastAPI dependency returning active server-side CAPTCHA verifier."""
    return default_captcha_verifier
