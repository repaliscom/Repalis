import hashlib
import hmac
from collections.abc import Mapping
from typing import Any

import httpx
import structlog

from repalis.config import settings
from repalis.exceptions import RepalisError
from repalis.logfire import instrument_httpx
from repalis.logging import Logger

log: Logger = structlog.get_logger()

RAZORPAY_API_BASE_URL = "https://api.razorpay.com/v1"


class RazorpayError(RepalisError):
    def __init__(
        self,
        message: str,
        *,
        status_code: int = 502,
        code: str | None = None,
    ) -> None:
        self.code = code
        super().__init__(message, status_code=status_code)


class RazorpayService:
    @staticmethod
    def _resolve_auth(
        credentials: Mapping[str, str] | None = None,
    ) -> tuple[str, str]:
        key_id = (
            credentials.get("key_id", "").strip() if credentials is not None else ""
        ) or settings.RAZORPAY_KEY_ID.strip()
        key_secret = (
            credentials.get("key_secret", "").strip() if credentials is not None else ""
        ) or settings.RAZORPAY_KEY_SECRET.strip()
        return key_id, key_secret

    def _build_client(
        self, credentials: Mapping[str, str] | None = None
    ) -> httpx.AsyncClient:
        key_id, key_secret = self._resolve_auth(credentials)
        if not key_id or not key_secret:
            raise RazorpayError(
                "Razorpay credentials are not configured.", status_code=500
            )
        client = httpx.AsyncClient(
            base_url=RAZORPAY_API_BASE_URL,
            auth=(key_id, key_secret),
            timeout=20.0,
        )
        instrument_httpx(client)
        return client

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        credentials: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        async with self._build_client(credentials) as client:
            response = await client.request(method, path, json=json)

        try:
            payload = response.json()
        except ValueError:
            payload = {}

        if response.status_code >= 400:
            err = payload.get("error", {}) if isinstance(payload, dict) else {}
            description = (
                err.get("description")
                or f"Razorpay API request failed with status {response.status_code}"
            )
            code = err.get("code")
            log.warning(
                "razorpay.api.error",
                path=path,
                status_code=response.status_code,
                code=code,
                description=description,
            )
            raise RazorpayError(
                str(description), status_code=400, code=str(code) if code else None
            )

        if not isinstance(payload, dict):
            raise RazorpayError("Unexpected non-object response from Razorpay API.")

        return payload

    async def create_order(
        self,
        *,
        amount: int,
        currency: str,
        receipt: str,
        notes: dict[str, str] | None = None,
        credentials: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "amount": amount,
            "currency": currency.upper(),
            "receipt": receipt[:40],
            "payment_capture": 1,
        }
        if notes:
            body["notes"] = notes
        return await self._request(
            "POST", "/orders", json=body, credentials=credentials
        )

    async def get_order(
        self, order_id: str, *, credentials: Mapping[str, str] | None = None
    ) -> dict[str, Any]:
        return await self._request(
            "GET", f"/orders/{order_id}", credentials=credentials
        )

    async def get_payment(
        self, payment_id: str, *, credentials: Mapping[str, str] | None = None
    ) -> dict[str, Any]:
        return await self._request(
            "GET", f"/payments/{payment_id}", credentials=credentials
        )

    async def create_refund(
        self,
        payment_id: str,
        *,
        amount: int,
        notes: dict[str, str] | None = None,
        credentials: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"amount": amount}
        if notes:
            body["notes"] = notes
        return await self._request(
            "POST",
            f"/payments/{payment_id}/refund",
            json=body,
            credentials=credentials,
        )

    def verify_payment_signature(
        self,
        *,
        razorpay_order_id: str,
        razorpay_payment_id: str,
        razorpay_signature: str,
        credentials: Mapping[str, str] | None = None,
    ) -> bool:
        _, key_secret = self._resolve_auth(credentials)
        if not key_secret or not razorpay_signature:
            return False
        message = f"{razorpay_order_id}|{razorpay_payment_id}".encode()
        expected = hmac.new(key_secret.encode(), message, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, razorpay_signature.strip())

    def verify_webhook_signature(
        self,
        payload: bytes,
        signature: str,
        *,
        credentials: Mapping[str, str] | None = None,
    ) -> bool:
        webhook_secret = (
            credentials.get("webhook_secret", "").strip()
            if credentials is not None
            else ""
        ) or settings.RAZORPAY_WEBHOOK_SECRET.strip()
        if not webhook_secret or not signature:
            return False
        expected = hmac.new(
            webhook_secret.encode(), payload, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, signature.strip())


razorpay = RazorpayService()
