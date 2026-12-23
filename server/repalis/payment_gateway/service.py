from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from repalis.config import settings
from repalis.enums import PaymentProcessor
from repalis.exceptions import BadRequest, ResourceNotFound
from repalis.kit.utils import utc_now
from repalis.models import PaymentGateway
from repalis.postgres import AsyncReadSession, AsyncSession

from .repository import PaymentGatewayRepository


class PaymentGatewayNotFound(ResourceNotFound):
    def __init__(self, gateway_id: UUID | str) -> None:
        super().__init__(f"Payment gateway {gateway_id} not found.")


class PaymentGatewayValidationError(BadRequest):
    pass


@dataclass(frozen=True)
class GatewayCredentialField:
    key: str
    label: str
    placeholder: str
    is_secret: bool
    required: bool


GATEWAY_CREDENTIAL_FIELDS: dict[
    PaymentProcessor, tuple[GatewayCredentialField, ...]
] = {
    PaymentProcessor.stripe: (
        GatewayCredentialField(
            key="secret_key",
            label="Secret Key",
            placeholder="sk_test_... or sk_live_...",
            is_secret=True,
            required=True,
        ),
        GatewayCredentialField(
            key="publishable_key",
            label="Publishable Key",
            placeholder="pk_test_... or pk_live_...",
            is_secret=False,
            required=True,
        ),
        GatewayCredentialField(
            key="webhook_secret",
            label="Webhook Signing Secret (Optional)",
            placeholder="whsec_...",
            is_secret=True,
            required=False,
        ),
    ),
    PaymentProcessor.razorpay: (
        GatewayCredentialField(
            key="key_id",
            label="Key ID",
            placeholder="rzp_test_... or rzp_live_...",
            is_secret=False,
            required=True,
        ),
        GatewayCredentialField(
            key="key_secret",
            label="Key Secret",
            placeholder="Razorpay Key Secret",
            is_secret=True,
            required=True,
        ),
        GatewayCredentialField(
            key="webhook_secret",
            label="Webhook Secret (Optional)",
            placeholder="Razorpay Webhook Signing Secret",
            is_secret=True,
            required=False,
        ),
    ),
}


@dataclass(frozen=True)
class _GatewaySeed:
    processor: PaymentProcessor
    display_name: str
    description: str
    is_enabled: bool
    is_default: bool
    supported_currencies: tuple[str, ...]
    display_order: int


DEFAULT_GATEWAY_SEEDS: tuple[_GatewaySeed, ...] = (
    _GatewaySeed(
        processor=PaymentProcessor.stripe,
        display_name="Stripe",
        description="Global cards, Apple Pay, Google Pay, SEPA, and Express Connect seller payouts.",
        is_enabled=True,
        is_default=True,
        supported_currencies=(
            "usd",
            "eur",
            "gbp",
            "cad",
            "aud",
            "sgd",
            "inr",
            "jpy",
            "chf",
            "sek",
            "dkk",
            "nok",
            "pln",
            "brl",
            "mxn",
            "krw",
        ),
        display_order=10,
    ),
    _GatewaySeed(
        processor=PaymentProcessor.razorpay,
        display_name="Razorpay",
        description="UPI, NetBanking, Wallets, EMI, and Indian/International cards routed via Repalis.",
        is_enabled=False,
        is_default=False,
        supported_currencies=("inr", "usd", "eur", "gbp", "sgd", "aed"),
        display_order=20,
    ),
)


def mask_credential(value: str | None, *, is_secret: bool = True) -> str:
    if not value:
        return "Not set"
    cleaned = value.strip()
    if not cleaned or "REPLACE" in cleaned.upper():
        return "Not set"
    if not is_secret and len(cleaned) > 14:
        return f"{cleaned[:9]}••••{cleaned[-4:]}"
    if len(cleaned) >= 6:
        return f"••••••••{cleaned[-4:]}"
    return "••••••"


class PaymentGatewayService:
    @staticmethod
    def _is_usable(value: str | None) -> bool:
        if not value:
            return False
        cleaned = value.strip()
        return bool(cleaned) and "REPLACE" not in cleaned.upper()

    def get_env_credentials(self, processor: PaymentProcessor) -> dict[str, str]:
        if processor == PaymentProcessor.stripe:
            out: dict[str, str] = {}
            if self._is_usable(settings.STRIPE_SECRET_KEY):
                out["secret_key"] = settings.STRIPE_SECRET_KEY.strip()
            if self._is_usable(settings.STRIPE_PUBLISHABLE_KEY):
                out["publishable_key"] = settings.STRIPE_PUBLISHABLE_KEY.strip()
            if self._is_usable(settings.STRIPE_WEBHOOK_SECRET):
                out["webhook_secret"] = settings.STRIPE_WEBHOOK_SECRET.strip()
            return out
        if processor == PaymentProcessor.razorpay:
            out = {}
            if self._is_usable(settings.RAZORPAY_KEY_ID):
                out["key_id"] = settings.RAZORPAY_KEY_ID.strip()
            if self._is_usable(settings.RAZORPAY_KEY_SECRET):
                out["key_secret"] = settings.RAZORPAY_KEY_SECRET.strip()
            if self._is_usable(settings.RAZORPAY_WEBHOOK_SECRET):
                out["webhook_secret"] = settings.RAZORPAY_WEBHOOK_SECRET.strip()
            return out
        return {}

    async def resolve_gateway_credentials(
        self,
        gateway: PaymentGateway,
    ) -> tuple[dict[str, str], dict[str, str]]:
        """Return (effective_credentials, db_credentials)."""
        db_creds = await gateway.get_credentials()
        env_creds = self.get_env_credentials(gateway.processor)
        effective = {**env_creds, **db_creds}
        return effective, db_creds

    async def get_effective_credentials(
        self, session: AsyncReadSession, processor: PaymentProcessor
    ) -> dict[str, str]:
        gateway = await self.get_by_processor(session, processor)
        if gateway is None:
            return self.get_env_credentials(processor)
        effective, _ = await self.resolve_gateway_credentials(gateway)
        return effective

    def is_configured_with_creds(
        self, processor: PaymentProcessor, creds: dict[str, str]
    ) -> bool:
        if processor == PaymentProcessor.stripe:
            return self._is_usable(creds.get("secret_key"))
        if processor == PaymentProcessor.razorpay:
            return self._is_usable(creds.get("key_id")) and self._is_usable(
                creds.get("key_secret")
            )
        return False

    def is_configured(self, processor: PaymentProcessor) -> bool:
        return self.is_configured_with_creds(
            processor, self.get_env_credentials(processor)
        )

    def missing_credentials_hint(self, processor: PaymentProcessor) -> str:
        if processor == PaymentProcessor.stripe:
            return "Add your Stripe Secret Key and Publishable Key using 'Add / Edit API Keys' (or set them in server/.env) before enabling Stripe."
        if processor == PaymentProcessor.razorpay:
            return "Add your Razorpay Key ID and Key Secret using 'Add / Edit API Keys' (or set them in server/.env) before enabling Razorpay."
        return "Gateway credentials are missing."

    def credential_mode_label_with_creds(
        self, processor: PaymentProcessor, creds: dict[str, str]
    ) -> str:
        if processor == PaymentProcessor.stripe:
            key = creds.get("secret_key", "")
            if not self._is_usable(key):
                return "Missing Keys"
            if key.startswith("sk_test_"):
                return "Test Mode"
            if key.startswith("sk_live_"):
                return "Live Mode"
            return "Configured"
        if processor == PaymentProcessor.razorpay:
            key_id = creds.get("key_id", "")
            key_secret = creds.get("key_secret", "")
            if not (self._is_usable(key_id) and self._is_usable(key_secret)):
                return "Missing Keys"
            if key_id.startswith("rzp_test_"):
                return "Test Mode"
            if key_id.startswith("rzp_live_"):
                return "Live Mode"
            return "Configured"
        return "Unknown"

    def credential_mode_label(self, processor: PaymentProcessor) -> str:
        return self.credential_mode_label_with_creds(
            processor, self.get_env_credentials(processor)
        )

    async def ensure_seeded(self, session: AsyncSession) -> list[PaymentGateway]:
        repository = PaymentGatewayRepository.from_session(session)
        existing = list(await repository.list_gateways())
        by_processor = {g.processor: g for g in existing}
        created: list[PaymentGateway] = []

        for seed in DEFAULT_GATEWAY_SEEDS:
            proc = seed.processor
            if proc in by_processor:
                continue
            is_enabled = seed.is_enabled
            if proc == PaymentProcessor.razorpay:
                is_enabled = self.is_configured(PaymentProcessor.razorpay)
            has_default = any(g.is_default for g in existing + created)
            gateway = PaymentGateway(
                processor=proc,
                display_name=seed.display_name,
                description=seed.description,
                is_enabled=is_enabled,
                is_default=seed.is_default and not has_default,
                supported_currencies=list(seed.supported_currencies),
                display_order=seed.display_order,
                settings_metadata={},
            )
            session.add(gateway)
            created.append(gateway)

        if created:
            await session.flush()

        return list(await repository.list_gateways())

    async def list_gateways(
        self, session: AsyncReadSession, *, enabled_only: bool = False
    ) -> Sequence[PaymentGateway]:
        repository = PaymentGatewayRepository.from_session(session)
        return await repository.list_gateways(enabled_only=enabled_only)

    async def get(
        self, session: AsyncReadSession, gateway_id: UUID
    ) -> PaymentGateway | None:
        repository = PaymentGatewayRepository.from_session(session)
        return await repository.get_by_id(gateway_id)

    async def get_by_processor(
        self, session: AsyncReadSession, processor: PaymentProcessor
    ) -> PaymentGateway | None:
        repository = PaymentGatewayRepository.from_session(session)
        return await repository.get_by_processor(processor)

    def _validate_submitted_credentials(
        self, processor: PaymentProcessor, creds: dict[str, str]
    ) -> None:
        if processor == PaymentProcessor.stripe:
            sk = creds.get("secret_key", "")
            pk = creds.get("publishable_key", "")
            whsec = creds.get("webhook_secret", "")
            if not sk or not pk:
                raise PaymentGatewayValidationError(
                    "Stripe Secret Key and Publishable Key are required."
                )
            if not sk.startswith(("sk_test_", "sk_live_", "rk_test_", "rk_live_")):
                raise PaymentGatewayValidationError(
                    "Stripe Secret Key must start with 'sk_test_', 'sk_live_', or 'rk_'."
                )
            if not pk.startswith(("pk_test_", "pk_live_")):
                raise PaymentGatewayValidationError(
                    "Stripe Publishable Key must start with 'pk_test_' or 'pk_live_'."
                )
            if whsec and not whsec.startswith("whsec_"):
                raise PaymentGatewayValidationError(
                    "Stripe Webhook Signing Secret must start with 'whsec_'."
                )
        elif processor == PaymentProcessor.razorpay:
            key_id = creds.get("key_id", "")
            key_secret = creds.get("key_secret", "")
            if not key_id or not key_secret:
                raise PaymentGatewayValidationError(
                    "Razorpay Key ID and Key Secret are required."
                )
            if not key_id.startswith(("rzp_test_", "rzp_live_")):
                raise PaymentGatewayValidationError(
                    "Razorpay Key ID must start with 'rzp_test_' or 'rzp_live_'."
                )

    async def save_credentials(
        self,
        session: AsyncSession,
        gateway: PaymentGateway,
        *,
        submitted: dict[str, str],
        actor: str | None = None,
    ) -> PaymentGateway:
        existing_db = await gateway.get_credentials()
        merged: dict[str, str] = {}

        for field in GATEWAY_CREDENTIAL_FIELDS[gateway.processor]:
            raw_val = submitted.get(field.key, "").strip()
            if raw_val:
                merged[field.key] = raw_val
            elif field.key in existing_db:
                merged[field.key] = existing_db[field.key]

        self._validate_submitted_credentials(gateway.processor, merged)
        await gateway.set_credentials(merged)

        metadata = {
            **(gateway.settings_metadata or {}),
            "credentials_updated_at": utc_now().isoformat(),
        }
        if actor:
            metadata["credentials_updated_by"] = actor
        gateway.settings_metadata = metadata
        session.add(gateway)
        await session.flush()
        return gateway

    async def remove_credentials(
        self,
        session: AsyncSession,
        gateway: PaymentGateway,
        *,
        actor: str | None = None,
    ) -> PaymentGateway:
        repository = PaymentGatewayRepository.from_session(session)
        all_gateways = list(await repository.list_gateways())
        env_fallback_ok = self.is_configured_with_creds(
            gateway.processor, self.get_env_credentials(gateway.processor)
        )

        if gateway.is_enabled and not env_fallback_ok:
            other_enabled = [
                g for g in all_gateways if g.is_enabled and g.id != gateway.id
            ]
            if not other_enabled:
                raise PaymentGatewayValidationError(
                    f"Cannot remove Backoffice keys for {gateway.display_name} while it is the only active gateway without .env fallback keys. Enable another gateway first."
                )
            if gateway.is_default:
                await repository.clear_default()
                await session.flush()
                other_enabled[0].is_default = True
                session.add(other_enabled[0])
            gateway.is_enabled = False
            gateway.is_default = False

        await gateway.set_credentials(None)
        metadata = {
            **(gateway.settings_metadata or {}),
            "credentials_removed_at": utc_now().isoformat(),
        }
        if actor:
            metadata["credentials_removed_by"] = actor
        gateway.settings_metadata = metadata
        session.add(gateway)
        await session.flush()
        return gateway

    async def toggle(
        self,
        session: AsyncSession,
        gateway: PaymentGateway,
        *,
        enabled: bool,
        actor: str | None = None,
    ) -> PaymentGateway:
        repository = PaymentGatewayRepository.from_session(session)
        all_gateways = list(await repository.list_gateways())

        if enabled:
            effective, _ = await self.resolve_gateway_credentials(gateway)
            if not self.is_configured_with_creds(gateway.processor, effective):
                raise PaymentGatewayValidationError(
                    self.missing_credentials_hint(gateway.processor)
                )
        else:
            other_enabled = [
                g for g in all_gateways if g.is_enabled and g.id != gateway.id
            ]
            if not other_enabled:
                raise PaymentGatewayValidationError(
                    "At least one payment gateway must remain enabled so buyers can complete checkout."
                )

        new_is_default = gateway.is_default
        if not enabled and gateway.is_default:
            fallback = next(
                (g for g in all_gateways if g.is_enabled and g.id != gateway.id), None
            )
            await repository.clear_default()
            await session.flush()
            new_is_default = False
            if fallback is not None:
                fallback.is_default = True
                session.add(fallback)
                await session.flush()
        elif enabled and not any(g.is_default for g in all_gateways):
            new_is_default = True

        metadata = {
            **(gateway.settings_metadata or {}),
            "last_toggled_at": utc_now().isoformat(),
        }
        if actor:
            metadata["last_toggled_by"] = actor

        gateway.is_enabled = enabled
        gateway.is_default = new_is_default
        gateway.settings_metadata = metadata
        session.add(gateway)
        await session.flush()
        return gateway

    async def set_default(
        self,
        session: AsyncSession,
        gateway: PaymentGateway,
        *,
        actor: str | None = None,
    ) -> PaymentGateway:
        if not gateway.is_enabled:
            raise PaymentGatewayValidationError(
                f"Enable {gateway.display_name} before setting it as the default gateway."
            )

        repository = PaymentGatewayRepository.from_session(session)
        await repository.clear_default(exclude_id=gateway.id)
        await session.flush()

        metadata = {
            **(gateway.settings_metadata or {}),
            "last_default_changed_at": utc_now().isoformat(),
        }
        if actor:
            metadata["last_default_changed_by"] = actor

        gateway.is_default = True
        gateway.settings_metadata = metadata
        session.add(gateway)
        await session.flush()
        return gateway

    async def select_gateway_for_checkout(
        self,
        session: AsyncSession,
        *,
        currency: str,
        requested_processor: PaymentProcessor | None = None,
        has_recurring: bool = False,
    ) -> PaymentProcessor:
        repository = PaymentGatewayRepository.from_session(session)
        enabled_gateways = list(await repository.list_gateways(enabled_only=True))
        if not enabled_gateways:
            seeded = await self.ensure_seeded(session)
            enabled_gateways = [g for g in seeded if g.is_enabled]

        if not enabled_gateways:
            return PaymentProcessor.stripe

        by_proc = {g.processor: g for g in enabled_gateways}
        normalized_currency = currency.lower()

        if requested_processor is not None:
            if requested_processor not in by_proc:
                raise PaymentGatewayValidationError(
                    f"Payment gateway '{requested_processor.value}' is currently disabled."
                )
            return requested_processor

        if (
            normalized_currency == "inr"
            and PaymentProcessor.razorpay in by_proc
            and not has_recurring
        ):
            return PaymentProcessor.razorpay

        default_gw = next((g for g in enabled_gateways if g.is_default), None)
        if default_gw is not None:
            return default_gw.processor
        return enabled_gateways[0].processor

    async def is_processor_enabled(
        self, session: AsyncReadSession, processor: PaymentProcessor
    ) -> bool:
        repository = PaymentGatewayRepository.from_session(session)
        if not await repository.has_any():
            return processor == PaymentProcessor.stripe
        gateway = await repository.get_by_processor(processor)
        return bool(gateway is not None and gateway.is_enabled)


payment_gateway = PaymentGatewayService()
