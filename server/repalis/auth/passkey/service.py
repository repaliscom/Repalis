import json
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

import structlog
from sqlalchemy.exc import IntegrityError
from webauthn import (
    base64url_to_bytes,
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AttestationConveyancePreference,
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from repalis.auth.exceptions import RepalisAuthError
from repalis.config import settings
from repalis.exceptions import ResourceNotFound
from repalis.kit.utils import utc_now
from repalis.logging import Logger
from repalis.models import Passkey, User
from repalis.postgres import AsyncReadSession, AsyncSession
from repalis.redis import Redis
from repalis.user.repository import UserRepository

from .repository import PasskeyRepository

log: Logger = structlog.get_logger()

CHALLENGE_KEY_PREFIX = "passkey:challenge:"
VALID_TRANSPORTS = {t.value: t for t in AuthenticatorTransport}

KNOWN_PASSKEY_PROVIDERS: dict[str, tuple[str, str]] = {
    "fbfc3007-154e-4ecc-8c0b-6e020557d7bd": ("iCloud Keychain", "apple"),
    "dd4ec289-e01d-41c9-bb89-70fa845d4bf2": ("iCloud Keychain", "apple"),
    "adce0002-35bc-c60a-648b-0b25f1f05503": ("Chrome Touch ID", "apple_chrome"),
    "ea9b8d66-4d01-1d21-3ce4-b6b48cb575d4": ("Google Password Manager", "google"),
    "53414d53-554e-4750-4153-530000000000": ("Samsung Pass", "samsung"),
    "08987058-cadc-4b81-b6e1-30de50dcbe96": ("Windows Hello", "windows"),
    "9ddd1817-af5a-4672-a2b9-3e3dd95000a9": ("Windows Hello", "windows"),
    "6028b017-b1d4-4c02-b4b3-afcdafc96bb2": ("Windows Hello", "windows"),
    "66a0ccb3-bd6a-191f-ee06-e375c50b9846": ("Windows Hello", "windows"),
    "bada5566-a7aa-401f-bd96-45619a55120d": ("1Password", "manager"),
    "d548826e-79b4-db40-a3d8-11116f7e8349": ("Bitwarden", "manager"),
    "531126d6-e717-415c-9320-3d9aa6981239": ("Dashlane", "manager"),
    "de1e552d-db1d-4423-a619-566b6c52d26d": ("Proton Pass", "manager"),
    "0ea242b4-43c4-4a1b-8b17-dd6d0b6baec6": ("Keeper", "manager"),
    "cb69481e-8ff7-4039-93ec-0a2729a154a8": ("YubiKey 5 Series", "hardware"),
    "2fc0579f-8113-47ea-b116-bb5a8db9202a": ("YubiKey 5 Series", "hardware"),
    "ee882879-721c-4913-9775-3dfcce97072a": ("YubiKey 5 Series", "hardware"),
    "73bb0cd4-e502-49b8-9c6f-b59445bf720b": ("YubiKey 5 Series", "hardware"),
    "f8a011f3-8c0a-4d15-8006-17111f9edc7d": ("YubiKey Bio", "hardware"),
    "42b4fb4a-2866-43b2-9bf7-6c6669c2e5d3": ("Google Titan Security Key", "hardware"),
}


@dataclass
class _ChallengeRecord:
    challenge: bytes
    purpose: str
    rp_id: str
    origin: str
    user_id: str | None = None
    authentication_session_id: str | None = None


def parse_device_name(
    user_agent: str | None,
    *,
    aaguid: str | None = None,
    authenticator_attachment: str | None = None,
    transports: Sequence[str] = (),
) -> str:
    """Derive a human-readable device and provider label from WebAuthn metadata and User-Agent."""
    ua = user_agent or ""
    if "iPhone" in ua:
        device = "iPhone"
    elif "iPad" in ua:
        device = "iPad"
    elif "Android" in ua:
        device = "Android"
    elif "Macintosh" in ua or "Mac OS X" in ua:
        device = "macOS"
    elif "Windows" in ua:
        device = "Windows"
    elif "CrOS" in ua:
        device = "ChromeOS"
    elif "Linux" in ua:
        device = "Linux"
    else:
        device = ""

    if "Edg/" in ua or "EdgiOS/" in ua or "EdgA/" in ua:
        browser = "Edge"
    elif "OPR/" in ua or "Opera" in ua:
        browser = "Opera"
    elif "CriOS/" in ua or ("Chrome/" in ua and "Chromium/" not in ua):
        browser = "Chrome"
    elif "FxiOS/" in ua or "Firefox/" in ua:
        browser = "Firefox"
    elif "Safari/" in ua and "Chrome/" not in ua and "CriOS/" not in ua:
        browser = "Safari"
    else:
        browser = ""

    is_cross_platform = authenticator_attachment == "cross-platform"
    provider_info = KNOWN_PASSKEY_PROVIDERS.get((aaguid or "").strip().lower())
    if provider_info is not None:
        provider_name, category = provider_info
        if category == "hardware":
            return provider_name
        if category == "manager":
            if is_cross_platform or not device:
                return provider_name
            return f"{provider_name} · {device}"
        if category == "apple":
            if device in {"iPhone", "iPad"}:
                return f"{device} · {provider_name}"
            if device == "macOS" and not is_cross_platform:
                return f"macOS · {provider_name}"
            return f"iPhone / iPad · {provider_name}"
        if category == "apple_chrome":
            return f"macOS · {provider_name}"
        if category == "samsung":
            return f"Samsung Galaxy · {provider_name}"
        if category == "google":
            if is_cross_platform:
                return f"Phone · {provider_name}"
            return f"{device} · {provider_name}" if device else provider_name
        if category == "windows":
            return f"Windows · {provider_name}"

    if is_cross_platform:
        if "hybrid" in transports:
            return "Phone / Tablet · Passkey"
        if any(t in transports for t in ("usb", "nfc", "ble")):
            return "Security Key"
        return "External Passkey Device"

    if device and browser:
        return f"{device} · {browser}"
    if device:
        return device
    if browser:
        return browser
    return "Passkey Device"


def _allowed_origins() -> set[str]:
    origins = {settings.FRONTEND_BASE_URL.rstrip("/")}
    origins.update(o.rstrip("/") for o in settings.WEBAUTHN_ALLOWED_ORIGINS if o)
    for host in settings.ALLOWED_HOSTS:
        clean_host = host.strip().rstrip("/")
        if not clean_host:
            continue
        origins.add(f"https://{clean_host}")
        if settings.is_development() or settings.is_test():
            origins.add(f"http://{clean_host}")
    return origins


def _resolve_rp(origin_header: str | None) -> tuple[str, str]:
    allowed = _allowed_origins()
    if origin_header:
        normalized = origin_header.strip().rstrip("/")
        if normalized not in allowed:
            raise RepalisAuthError("Origin is not allowed for passkeys.", 400)
        origin = normalized
    else:
        origin = settings.FRONTEND_BASE_URL.rstrip("/")

    rp_id = settings.WEBAUTHN_RP_ID or (
        urlparse(origin).hostname or settings.frontend_hostname
    )
    return rp_id, origin


def _parse_transports(raw: object) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [t for t in raw if isinstance(t, str) and t in VALID_TRANSPORTS]


def _to_descriptors(passkeys: Sequence[Passkey]) -> list[PublicKeyCredentialDescriptor]:
    descriptors: list[PublicKeyCredentialDescriptor] = []
    for pk in passkeys:
        transports = [
            VALID_TRANSPORTS[t] for t in (pk.transports or []) if t in VALID_TRANSPORTS
        ]
        descriptors.append(
            PublicKeyCredentialDescriptor(
                id=pk.credential_id,
                transports=transports or None,
            )
        )
    return descriptors


class PasskeyService:
    async def list_for_user(
        self, session: AsyncReadSession, user_id: UUID
    ) -> Sequence[Passkey]:
        repository = PasskeyRepository.from_session(session)
        return await repository.list_by_user(user_id)

    async def rename_for_user(
        self,
        session: AsyncSession,
        user_id: UUID,
        passkey_id: UUID,
        *,
        device_name: str,
    ) -> Passkey:
        repository = PasskeyRepository.from_session(session)
        passkey_obj = await repository.get_by_id_and_user(passkey_id, user_id)
        if passkey_obj is None:
            raise ResourceNotFound()
        clean_name = device_name.strip()
        if not clean_name:
            raise RepalisAuthError("Device name cannot be empty.", 422)
        return await repository.update(
            passkey_obj, update_dict={"device_name": clean_name[:120]}, flush=True
        )

    async def delete_for_user(
        self,
        session: AsyncSession,
        user_id: UUID,
        passkey_id: UUID,
    ) -> None:
        repository = PasskeyRepository.from_session(session)
        passkey_obj = await repository.get_by_id_and_user(passkey_id, user_id)
        if passkey_obj is None:
            raise ResourceNotFound()
        await repository.soft_delete(passkey_obj)

    async def _store_challenge(
        self,
        redis: Redis,
        *,
        challenge: bytes,
        purpose: str,
        rp_id: str,
        origin: str,
        user_id: UUID | None = None,
        authentication_session_id: UUID | None = None,
    ) -> str:
        challenge_token = secrets.token_urlsafe(32)
        payload = json.dumps(
            {
                "challenge_hex": challenge.hex(),
                "purpose": purpose,
                "rp_id": rp_id,
                "origin": origin,
                "user_id": str(user_id) if user_id is not None else None,
                "authentication_session_id": (
                    str(authentication_session_id)
                    if authentication_session_id is not None
                    else None
                ),
            }
        )
        await redis.set(
            f"{CHALLENGE_KEY_PREFIX}{challenge_token}",
            payload,
            ex=settings.WEBAUTHN_CHALLENGE_TTL_SECONDS,
        )
        return challenge_token

    async def _consume_challenge(
        self,
        redis: Redis,
        challenge_token: str,
        *,
        expected_purpose: str,
        expected_user_id: UUID | None = None,
        expected_auth_session_id: UUID | None = None,
    ) -> _ChallengeRecord:
        if not challenge_token:
            raise RepalisAuthError("Invalid or expired passkey challenge.", 403)
        raw = await redis.getdel(f"{CHALLENGE_KEY_PREFIX}{challenge_token}")
        if not raw:
            raise RepalisAuthError("Invalid or expired passkey challenge.", 403)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as e:
            raise RepalisAuthError("Invalid passkey challenge state.", 403) from e

        if data.get("purpose") != expected_purpose:
            raise RepalisAuthError("Invalid passkey challenge purpose.", 403)
        if expected_user_id is not None and data.get("user_id") != str(
            expected_user_id
        ):
            raise RepalisAuthError("Passkey challenge does not match user.", 403)
        if expected_auth_session_id is not None and data.get(
            "authentication_session_id"
        ) != str(expected_auth_session_id):
            raise RepalisAuthError(
                "Passkey challenge does not match authentication session.", 403
            )

        return _ChallengeRecord(
            challenge=bytes.fromhex(data["challenge_hex"]),
            purpose=data["purpose"],
            rp_id=data["rp_id"],
            origin=data["origin"],
            user_id=data.get("user_id"),
            authentication_session_id=data.get("authentication_session_id"),
        )

    async def create_registration_options(
        self,
        session: AsyncReadSession,
        redis: Redis,
        user: User,
        *,
        origin_header: str | None,
    ) -> tuple[str, dict[str, Any]]:
        rp_id, origin = _resolve_rp(origin_header)
        existing = await PasskeyRepository.from_session(session).list_by_user(user.id)

        options = generate_registration_options(
            rp_id=rp_id,
            rp_name=settings.WEBAUTHN_RP_NAME,
            user_id=user.id.bytes,
            user_name=user.email,
            user_display_name=user.full_name or user.email,
            attestation=AttestationConveyancePreference.NONE,
            authenticator_selection=AuthenticatorSelectionCriteria(
                authenticator_attachment=None,
                resident_key=ResidentKeyRequirement.REQUIRED,
                user_verification=UserVerificationRequirement.REQUIRED,
            ),
            exclude_credentials=_to_descriptors(existing) or None,
        )

        challenge_token = await self._store_challenge(
            redis,
            challenge=options.challenge,
            purpose="register",
            rp_id=rp_id,
            origin=origin,
            user_id=user.id,
        )
        return challenge_token, json.loads(options_to_json(options))

    async def verify_registration(
        self,
        session: AsyncSession,
        redis: Redis,
        user: User,
        *,
        challenge_token: str,
        credential: dict[str, Any],
        device_name: str | None,
        user_agent: str | None,
    ) -> Passkey:
        record = await self._consume_challenge(
            redis,
            challenge_token,
            expected_purpose="register",
            expected_user_id=user.id,
        )

        try:
            verified = verify_registration_response(
                credential=credential,
                expected_challenge=record.challenge,
                expected_rp_id=record.rp_id,
                expected_origin=record.origin,
                require_user_presence=True,
                require_user_verification=True,
            )
        except (WebAuthnException, ValueError, KeyError, TypeError) as e:
            log.warning("Passkey registration verification failed", error=str(e))
            raise RepalisAuthError("Could not verify passkey registration.", 403) from e

        repository = PasskeyRepository.from_session(session)
        existing = await repository.get_by_credential_id(verified.credential_id)
        if existing is not None:
            raise RepalisAuthError("This passkey is already registered.", 409)

        response_obj = credential.get("response")
        transports = (
            _parse_transports(response_obj.get("transports"))
            if isinstance(response_obj, dict)
            else []
        )
        raw_attachment = credential.get("authenticatorAttachment")
        authenticator_attachment = (
            raw_attachment if isinstance(raw_attachment, str) else None
        )
        resolved_name = (
            device_name.strip()[:120]
            if device_name and device_name.strip()
            else parse_device_name(
                user_agent,
                aaguid=verified.aaguid,
                authenticator_attachment=authenticator_attachment,
                transports=transports,
            )
        )

        passkey_orm = Passkey(
            user_id=user.id,
            credential_id=verified.credential_id,
            public_key=verified.credential_public_key,
            sign_count=verified.sign_count,
            aaguid=verified.aaguid,
            transports=transports,
            device_name=resolved_name,
            device_type=verified.credential_device_type.value,
            backed_up=verified.credential_backed_up,
        )
        try:
            return await repository.create(passkey_orm, flush=True)
        except IntegrityError as e:
            raise RepalisAuthError("This passkey is already registered.", 409) from e

    async def create_login_options(
        self,
        session: AsyncReadSession,
        redis: Redis,
        *,
        authentication_session_id: UUID,
        email: str | None,
        origin_header: str | None,
    ) -> tuple[str, dict[str, Any]]:
        rp_id, origin = _resolve_rp(origin_header)

        allow_credentials: list[PublicKeyCredentialDescriptor] | None = None
        if email:
            user = await UserRepository.from_session(session).get_by_email(email)
            if user is not None:
                user_passkeys = await PasskeyRepository.from_session(
                    session
                ).list_by_user(user.id)
                descriptors = _to_descriptors(user_passkeys)
            else:
                descriptors = []
            # When an explicit email is provided with no matching passkeys, pass a
            # non-existent dummy descriptor instead of leaking email existence or
            # offering another account's discoverable passkey on this device.
            allow_credentials = descriptors or [
                PublicKeyCredentialDescriptor(id=secrets.token_bytes(32))
            ]

        options = generate_authentication_options(
            rp_id=rp_id,
            allow_credentials=allow_credentials,
            user_verification=UserVerificationRequirement.REQUIRED,
        )
        challenge_token = await self._store_challenge(
            redis,
            challenge=options.challenge,
            purpose="login",
            rp_id=rp_id,
            origin=origin,
            authentication_session_id=authentication_session_id,
        )
        return challenge_token, json.loads(options_to_json(options))

    async def verify_login(
        self,
        session: AsyncSession,
        redis: Redis,
        *,
        authentication_session_id: UUID,
        challenge_token: str,
        credential: dict[str, Any],
    ) -> User:
        record = await self._consume_challenge(
            redis,
            challenge_token,
            expected_purpose="login",
            expected_auth_session_id=authentication_session_id,
        )

        raw_id = credential.get("rawId") or credential.get("id")
        if not isinstance(raw_id, str) or not raw_id:
            raise RepalisAuthError("Invalid passkey credential.", 403)
        try:
            credential_id_bytes = base64url_to_bytes(raw_id)
        except Exception as e:
            raise RepalisAuthError("Invalid passkey credential.", 403) from e

        repository = PasskeyRepository.from_session(session)
        passkey_obj = await repository.get_by_credential_id(credential_id_bytes)
        if passkey_obj is None:
            raise RepalisAuthError("Passkey not recognized.", 403)

        try:
            verified = verify_authentication_response(
                credential=credential,
                expected_challenge=record.challenge,
                expected_rp_id=record.rp_id,
                expected_origin=record.origin,
                credential_public_key=passkey_obj.public_key,
                credential_current_sign_count=passkey_obj.sign_count,
                require_user_verification=True,
            )
        except (WebAuthnException, ValueError, KeyError, TypeError) as e:
            log.warning(
                "Passkey authentication verification failed",
                passkey_id=str(passkey_obj.id),
                error=str(e),
            )
            raise RepalisAuthError("Passkey verification failed.", 403) from e

        user = passkey_obj.user
        if not user.can_authenticate:
            raise RepalisAuthError("This account cannot sign in.", 403)

        await repository.update(
            passkey_obj,
            update_dict={
                "sign_count": verified.new_sign_count,
                "backed_up": verified.credential_backed_up,
                "last_used_at": utc_now(),
            },
            flush=True,
        )
        return user


passkey = PasskeyService()
