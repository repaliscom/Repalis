from collections.abc import AsyncIterator
from types import SimpleNamespace

import httpx2
import pytest
from fastapi import FastAPI
from pytest_mock import MockerFixture
from webauthn.helpers import bytes_to_base64url
from webauthn.helpers.structs import CredentialDeviceType

from repalis.auth.models import AuthSubject
from repalis.auth.passkey.service import parse_device_name
from repalis.config import settings
from repalis.models import Passkey, TOTPEnrollment
from repalis.models.organization import Organization
from repalis.models.user import User
from repalis.postgres import AsyncSession
from repalis.redis import Redis, get_redis
from tests.auth.oauth2.test_router import create_sso_domain
from tests.fixtures.auth import make_session_stale
from tests.fixtures.base import IsolatedSessionTestClient
from tests.fixtures.database import SaveFixture


@pytest.fixture
async def passkey_redis_override(app: FastAPI, redis: Redis) -> AsyncIterator[None]:
    app.dependency_overrides[get_redis] = lambda: redis
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_redis, None)


@pytest.fixture
async def passkey_login_client(
    app: FastAPI,
    session: AsyncSession,
    passkey_redis_override: None,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[httpx2.AsyncClient]:
    monkeypatch.setattr(settings, "AUTHENTICATION_SESSION_COOKIE_DOMAIN", None)
    monkeypatch.setattr(settings, "USER_SESSION_COOKIE_DOMAIN", None)
    async with IsolatedSessionTestClient(
        session=session,
        auto_expunge=False,
        transport=httpx2.ASGITransport(app=app),
        base_url="http://127.0.0.1",
    ) as client:
        yield client


class TestParseDeviceName:
    @pytest.mark.parametrize(
        ("ua", "expected"),
        [
            (
                "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1",
                "iPhone · Safari",
            ),
            (
                "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
                "Android · Chrome",
            ),
            (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0",
                "Windows · Edge",
            ),
            (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                "macOS · Chrome",
            ),
            (None, "Passkey Device"),
        ],
    )
    def test_device_parsing(self, ua: str | None, expected: str) -> None:
        assert parse_device_name(ua) == expected

    @pytest.mark.parametrize(
        ("ua", "aaguid", "attachment", "transports", "expected"),
        [
            (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                "fbfc3007-154e-4ecc-8c0b-6e020557d7bd",
                "cross-platform",
                ["hybrid", "internal"],
                "iPhone / iPad · iCloud Keychain",
            ),
            (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                "fbfc3007-154e-4ecc-8c0b-6e020557d7bd",
                "cross-platform",
                ["hybrid", "internal"],
                "iPhone / iPad · iCloud Keychain",
            ),
            (
                "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1",
                "fbfc3007-154e-4ecc-8c0b-6e020557d7bd",
                "platform",
                ["internal", "hybrid"],
                "iPhone · iCloud Keychain",
            ),
            (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                "ea9b8d66-4d01-1d21-3ce4-b6b48cb575d4",
                "cross-platform",
                ["hybrid", "internal"],
                "Phone · Google Password Manager",
            ),
            (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                "ea9b8d66-4d01-1d21-3ce4-b6b48cb575d4",
                "platform",
                ["hybrid", "internal"],
                "Windows · Google Password Manager",
            ),
            (
                "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
                "ea9b8d66-4d01-1d21-3ce4-b6b48cb575d4",
                "platform",
                ["hybrid", "internal"],
                "Android · Google Password Manager",
            ),
            (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                "08987058-cadc-4b81-b6e1-30de50dcbe96",
                "platform",
                ["internal"],
                "Windows · Windows Hello",
            ),
            (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                "cb69481e-8ff7-4039-93ec-0a2729a154a8",
                "cross-platform",
                ["usb", "nfc"],
                "YubiKey 5 Series",
            ),
            (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                "bada5566-a7aa-401f-bd96-45619a55120d",
                "platform",
                ["internal"],
                "1Password · Windows",
            ),
            (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                "00000000-0000-0000-0000-000000000000",
                "cross-platform",
                ["hybrid"],
                "Phone / Tablet · Passkey",
            ),
        ],
    )
    def test_aaguid_and_attachment_device_parsing(
        self,
        ua: str,
        aaguid: str,
        attachment: str,
        transports: list[str],
        expected: str,
    ) -> None:
        assert (
            parse_device_name(
                ua,
                aaguid=aaguid,
                authenticator_attachment=attachment,
                transports=transports,
            )
            == expected
        )


@pytest.mark.anyio
class TestPasskeyManagementEndpoints:
    @pytest.mark.auth
    async def test_register_list_rename_delete_flow(
        self,
        client: httpx2.AsyncClient,
        passkey_redis_override: None,
        mocker: MockerFixture,
    ) -> None:
        opts_resp = await client.post(
            "/v1/auth/passkey/register/options",
            headers={"origin": "http://localhost:3000"},
        )
        assert opts_resp.status_code == 200
        opts_body = opts_resp.json()
        assert opts_body["options"]["rp"]["name"] == "Repalis"
        assert opts_body["options"]["rp"]["id"] == "localhost"
        assert (
            opts_body["options"]["authenticatorSelection"]["residentKey"] == "required"
        )
        assert (
            opts_body["options"]["authenticatorSelection"]["userVerification"]
            == "required"
        )
        assert (
            opts_body["options"]["authenticatorSelection"].get(
                "authenticatorAttachment"
            )
            is None
        )

        cred_id = b"test-cred-id-123"
        mocker.patch(
            "repalis.auth.passkey.service.verify_registration_response",
            return_value=SimpleNamespace(
                credential_id=cred_id,
                credential_public_key=b"test-pub-key",
                sign_count=0,
                aaguid="00000000-0000-0000-0000-000000000000",
                credential_device_type=CredentialDeviceType.MULTI_DEVICE,
                credential_backed_up=True,
            ),
        )

        verify_resp = await client.post(
            "/v1/auth/passkey/register/verify",
            headers={
                "user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Version/18.0 Mobile/15E148 Safari/604.1"
            },
            json={
                "challenge_token": opts_body["challenge_token"],
                "credential": {
                    "id": bytes_to_base64url(cred_id),
                    "rawId": bytes_to_base64url(cred_id),
                    "type": "public-key",
                    "response": {"transports": ["internal", "hybrid"]},
                },
            },
        )
        assert verify_resp.status_code == 201
        created = verify_resp.json()
        assert created["device_name"] == "iPhone · Safari"
        assert created["backed_up"] is True
        assert created["transports"] == ["internal", "hybrid"]

        # Replay of same challenge token must fail
        replay_resp = await client.post(
            "/v1/auth/passkey/register/verify",
            json={
                "challenge_token": opts_body["challenge_token"],
                "credential": {"id": bytes_to_base64url(cred_id), "response": {}},
            },
        )
        assert replay_resp.status_code == 403

        list_resp = await client.get("/v1/auth/passkey")
        assert list_resp.status_code == 200
        assert len(list_resp.json()["items"]) == 1

        rename_resp = await client.patch(
            f"/v1/auth/passkey/{created['id']}",
            json={"device_name": "Rahul's iPhone 16"},
        )
        assert rename_resp.status_code == 200
        assert rename_resp.json()["device_name"] == "Rahul's iPhone 16"

        delete_resp = await client.delete(f"/v1/auth/passkey/{created['id']}")
        assert delete_resp.status_code == 204

        list_after = await client.get("/v1/auth/passkey")
        assert list_after.status_code == 200
        assert list_after.json()["items"] == []

    @pytest.mark.auth
    async def test_stale_session_rejected_and_cross_user_isolated(
        self,
        client: httpx2.AsyncClient,
        auth_subject: AuthSubject[User],
        passkey_redis_override: None,
        save_fixture: SaveFixture,
    ) -> None:
        other_user = User(email="other-passkey-owner@example.com")
        await save_fixture(other_user)
        other_pk = Passkey(
            user_id=other_user.id,
            credential_id=b"other-user-cred",
            public_key=b"other-pub-key",
            sign_count=0,
            device_name="Android · Chrome",
            transports=["internal"],
        )
        await save_fixture(other_pk)

        # Fresh session still cannot modify another user's passkey
        cross_delete = await client.delete(f"/v1/auth/passkey/{other_pk.id}")
        assert cross_delete.status_code == 404

        make_session_stale(auth_subject)
        stale_opts = await client.post("/v1/auth/passkey/register/options")
        assert stale_opts.status_code == 403
        assert stale_opts.json()["error"] == "SessionNotFreshError"

    @pytest.mark.auth
    async def test_cross_device_iphone_qr_registration_names_device_iphone(
        self,
        client: httpx2.AsyncClient,
        passkey_redis_override: None,
        mocker: MockerFixture,
    ) -> None:
        opts_resp = await client.post(
            "/v1/auth/passkey/register/options",
            headers={"origin": "http://localhost:3000"},
        )
        assert opts_resp.status_code == 200
        opts_body = opts_resp.json()

        cred_id = b"iphone-qr-cred-id"
        mocker.patch(
            "repalis.auth.passkey.service.verify_registration_response",
            return_value=SimpleNamespace(
                credential_id=cred_id,
                credential_public_key=b"iphone-pub-key",
                sign_count=0,
                aaguid="fbfc3007-154e-4ecc-8c0b-6e020557d7bd",
                credential_device_type=CredentialDeviceType.MULTI_DEVICE,
                credential_backed_up=True,
            ),
        )

        verify_resp = await client.post(
            "/v1/auth/passkey/register/verify",
            headers={
                "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            },
            json={
                "challenge_token": opts_body["challenge_token"],
                "credential": {
                    "id": bytes_to_base64url(cred_id),
                    "rawId": bytes_to_base64url(cred_id),
                    "type": "public-key",
                    "authenticatorAttachment": "cross-platform",
                    "response": {"transports": ["hybrid", "internal"]},
                },
            },
        )
        assert verify_resp.status_code == 201
        created = verify_resp.json()
        assert created["device_name"] == "iPhone / iPad · iCloud Keychain"
        assert created["transports"] == ["hybrid", "internal"]


@pytest.mark.anyio
class TestPasskeyLoginFlow:
    async def test_discoverable_login_bypasses_totp_and_sets_last_used(
        self,
        passkey_login_client: httpx2.AsyncClient,
        save_fixture: SaveFixture,
        user: User,
        mocker: MockerFixture,
    ) -> None:
        cred_id = b"login-cred-bytes-1"
        pk = Passkey(
            user_id=user.id,
            credential_id=cred_id,
            public_key=b"pub-key-bytes",
            sign_count=1,
            device_name="iPhone · Safari",
            transports=["internal", "hybrid"],
        )
        await save_fixture(pk)

        # Enable TOTP on the account to verify passkey satisfies MFA (advance_by=2)
        totp = TOTPEnrollment(
            enabled=True,
            secret="JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
            algorithm="sha1",
            code_length=6,
            time_step=30,
            identity_id=user.id,
        )
        await save_fixture(totp)

        start = await passkey_login_client.post(
            "/v1/auth/start",
            json={"return_to": "/dashboard", "sso_discovery": True},
        )
        assert start.status_code == 201

        opts = await passkey_login_client.post(
            "/v1/auth/passkey/login/options",
            headers={"origin": "http://localhost:3000"},
            json={},
        )
        assert opts.status_code == 200
        opts_json = opts.json()
        assert opts_json["options"].get("allowCredentials", []) == []

        mocker.patch(
            "repalis.auth.passkey.service.verify_authentication_response",
            return_value=SimpleNamespace(
                credential_id=cred_id,
                new_sign_count=2,
                credential_device_type=CredentialDeviceType.MULTI_DEVICE,
                credential_backed_up=True,
                user_verified=True,
            ),
        )

        verify = await passkey_login_client.post(
            "/v1/auth/passkey/login/verify",
            json={
                "challenge_token": opts_json["challenge_token"],
                "credential": {
                    "id": bytes_to_base64url(cred_id),
                    "rawId": bytes_to_base64url(cred_id),
                    "type": "public-key",
                    "response": {},
                },
            },
        )
        assert verify.status_code == 200
        # No TOTP step remaining because Passkey advances step 0 -> 2
        assert verify.json()["available_factors"] == []

        complete = await passkey_login_client.get("/v1/auth/complete")
        assert complete.status_code == 303
        assert settings.USER_SESSION_COOKIE_KEY in complete.cookies
        assert complete.cookies.get("repalis_last_login_method") == "passkey"

    async def test_email_anti_enumeration_and_sso_enforced(
        self,
        passkey_login_client: httpx2.AsyncClient,
        save_fixture: SaveFixture,
        organization: Organization,
    ) -> None:
        start = await passkey_login_client.post(
            "/v1/auth/start",
            json={"return_to": "/dashboard", "sso_discovery": True},
        )
        assert start.status_code == 201

        # Non-existent email still returns 200 with a dummy allowCredentials entry
        unknown_opts = await passkey_login_client.post(
            "/v1/auth/passkey/login/options",
            json={"email": "nobody-registered@example.com"},
        )
        assert unknown_opts.status_code == 200
        assert len(unknown_opts.json()["options"]["allowCredentials"]) == 1

        # SSO-enforced domain triggers 409 SSORequired
        await create_sso_domain(save_fixture, organization)
        sso_opts = await passkey_login_client.post(
            "/v1/auth/passkey/login/options",
            json={"email": "alice@acme.com"},
        )
        assert sso_opts.status_code == 409
        assert sso_opts.json()["error"] == "SSORequired"
