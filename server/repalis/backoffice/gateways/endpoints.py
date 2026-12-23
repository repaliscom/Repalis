from collections.abc import Mapping
from typing import Any
from urllib.parse import urlencode

from fastapi import Depends, HTTPException, Query, Request
from pydantic import UUID4
from tagflow import tag, text

from repalis.backoffice.dependencies import get_admin
from repalis.backoffice.routing import BackofficeRouter
from repalis.models import PaymentGateway
from repalis.models.backoffice_user_session import BackofficeUserSession
from repalis.payment_gateway.service import (
    GATEWAY_CREDENTIAL_FIELDS,
    PaymentGatewayValidationError,
    mask_credential,
)
from repalis.payment_gateway.service import (
    payment_gateway as payment_gateway_service,
)
from repalis.postgres import AsyncSession, get_db_session

from ..components import button, modal
from ..layout import layout
from ..responses import HXRedirectResponse
from ..toast import add_toast

_NOTICE_MESSAGES: dict[str, tuple[str, str]] = {
    "keys_saved": ("success", "Gateway API keys encrypted and saved."),
    "keys_removed": ("success", "Removed stored Backoffice API keys."),
    "toggled": ("success", "Payment gateway status updated."),
    "default_updated": ("success", "Default payment gateway updated."),
    "missing_keys": (
        "error",
        "Add valid API keys for this gateway before enabling it.",
    ),
    "last_gateway": (
        "error",
        "At least one payment gateway must remain active.",
    ),
    "last_gateway_keys": (
        "error",
        "Cannot remove Backoffice keys while this is the only active gateway without server/.env keys. Enable another gateway first.",
    ),
}


def _redirect_with_notice(request: Request, code: str) -> HXRedirectResponse:
    base_url = str(request.url_for("gateways:list"))
    return HXRedirectResponse(request, f"{base_url}?{urlencode({'notice': code})}", 303)


router = BackofficeRouter()


def _actor_label(admin_session: BackofficeUserSession) -> str:
    user = getattr(admin_session, "user", None)
    if user is not None and getattr(user, "email", None):
        return str(user.email)
    return "backoffice-admin"


def _render_credentials_modal(
    *,
    gateway: PaymentGateway,
    action_url: str,
    db_creds: Mapping[str, str],
    env_creds: Mapping[str, str],
    error_message: str | None = None,
    submitted_values: Mapping[str, Any] | None = None,
) -> None:
    fields = GATEWAY_CREDENTIAL_FIELDS[gateway.processor]
    has_db_creds = bool(db_creds)
    with modal(
        f"Configure {gateway.display_name} API Keys",
        open=True,
        box_classes="max-w-xl",
    ):
        with tag.form(
            id="gateway-credentials-form",
            hx_post=action_url,
            hx_target="#modal",
            hx_swap="innerHTML",
            classes="space-y-4",
        ):
            with tag.p(classes="text-xs text-base-content/60"):
                text(
                    "Keys saved here are encrypted at rest with Repalis Secrets Encryption and immediately override server/.env without restarting services."
                )

            if error_message:
                with tag.div(classes="alert alert-error text-sm py-2.5"):
                    text(error_message)

            for field in fields:
                existing_db_val = db_creds.get(field.key, "")
                existing_env_val = env_creds.get(field.key, "")
                effective_val = existing_db_val or existing_env_val
                masked = mask_credential(effective_val, is_secret=field.is_secret)
                posted_val = (
                    str(submitted_values.get(field.key, ""))
                    if submitted_values is not None
                    else ""
                )
                is_input_required = field.required and not bool(existing_db_val)

                with tag.div():
                    with tag.div(classes="flex items-center justify-between mb-1.5"):
                        with tag.label(
                            classes="block text-xs font-medium text-base-content/80"
                        ):
                            text(field.label + (" *" if is_input_required else ""))
                        with tag.span(
                            classes="font-mono text-[11px] text-base-content/50"
                        ):
                            if existing_db_val:
                                text(f"Saved: {masked}")
                            elif existing_env_val:
                                text(f".env: {masked}")
                            else:
                                text("Not configured")

                    input_attrs: dict[str, Any] = {
                        "type": "password" if field.is_secret else "text",
                        "name": field.key,
                        "placeholder": (
                            f"Leave blank to keep ({masked})"
                            if existing_db_val
                            else field.placeholder
                        ),
                        "autocomplete": "off",
                        "classes": "input input-bordered w-full font-mono text-xs",
                    }
                    if posted_val:
                        input_attrs["value"] = posted_val
                    if is_input_required:
                        input_attrs["required"] = True

                    with tag.input(**input_attrs):
                        pass

            if has_db_creds:
                with tag.div(classes="text-[11px] text-base-content/50"):
                    text(
                        "Tip: Leave any existing Backoffice key field blank to keep its current encrypted value."
                    )

        with tag.div(classes="modal-action"):
            with tag.form(method="dialog"):
                with button(ghost=True):
                    text("Cancel")
            with button(
                variant="primary",
                type="submit",
                form="gateway-credentials-form",
            ):
                text("Save API Keys")


@router.get("/", name="gateways:list")
async def list_gateways(
    request: Request,
    notice: str | None = Query(None),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    gateways = await payment_gateway_service.ensure_seeded(session)
    enabled_count = sum(1 for g in gateways if g.is_enabled)
    notice_banner = _NOTICE_MESSAGES.get(notice) if notice else None

    with layout(
        request,
        [("Payment Gateways", str(request.url_for("gateways:list")))],
        "gateways:list",
    ):
        with tag.div(classes="flex flex-col gap-8"):
            if notice_banner is not None:
                banner_kind, banner_text = notice_banner
                banner_cls = (
                    "alert alert-success text-sm"
                    if banner_kind == "success"
                    else "alert alert-error text-sm"
                )
                with tag.div(classes=banner_cls):
                    text(banner_text)
            with tag.div(classes="flex flex-wrap items-center justify-between gap-4"):
                with tag.div(classes="flex flex-col gap-1"):
                    with tag.h1(classes="text-2xl font-medium tracking-tight"):
                        text("Active Payment Gateways")
                    with tag.p(classes="text-sm text-base-content/60"):
                        text(
                            "Add or update gateway API keys, enable/disable payment methods, and manage checkout routing."
                        )
                with tag.a(
                    href=str(request.url_for("earnings:index")),
                    classes="btn btn-sm btn-secondary",
                ):
                    with tag.span(classes="icon-trending-up text-[14px]"):
                        pass
                    text("View Commission Earnings")

            with tag.div(classes="grid grid-cols-1 gap-4 lg:grid-cols-2"):
                for gw in gateways:
                    (
                        effective_creds,
                        db_creds,
                    ) = await payment_gateway_service.resolve_gateway_credentials(gw)
                    mode_label = (
                        payment_gateway_service.credential_mode_label_with_creds(
                            gw.processor, effective_creds
                        )
                    )
                    configured = payment_gateway_service.is_configured_with_creds(
                        gw.processor, effective_creds
                    )
                    has_db_creds = bool(db_creds)
                    is_last_enabled = gw.is_enabled and enabled_count <= 1
                    fields = GATEWAY_CREDENTIAL_FIELDS[gw.processor]

                    with tag.div(
                        classes="card rounded-2xl border border-base-200 bg-base-100 p-6 flex flex-col justify-between gap-5"
                    ):
                        with tag.div(classes="flex flex-col gap-4"):
                            with tag.div(
                                classes="flex items-start justify-between gap-3"
                            ):
                                with tag.div(classes="flex flex-col gap-1"):
                                    with tag.div(classes="flex items-center gap-2"):
                                        with tag.span(classes="text-lg font-medium"):
                                            text(gw.display_name)
                                        if gw.is_default:
                                            with tag.span(
                                                classes="badge badge-accent badge-sm"
                                            ):
                                                text("Default")
                                        with tag.span(
                                            classes=(
                                                "badge badge-success badge-sm"
                                                if gw.is_enabled
                                                else "badge badge-neutral badge-sm"
                                            )
                                        ):
                                            text(
                                                "Active"
                                                if gw.is_enabled
                                                else "Disabled"
                                            )
                                    with tag.p(classes="text-xs text-base-content/60"):
                                        text(gw.description or "")

                                with tag.div(
                                    classes="flex items-center gap-1.5 shrink-0"
                                ):
                                    if has_db_creds:
                                        with tag.span(
                                            classes="badge badge-info badge-sm"
                                        ):
                                            text("Backoffice Keys")
                                    with tag.span(
                                        classes=(
                                            "badge badge-ghost badge-sm"
                                            if configured
                                            else "badge badge-warning badge-sm"
                                        )
                                    ):
                                        text(mode_label)

                            # API Credentials summary rows
                            with tag.div(
                                classes="rounded-xl border border-base-200 bg-base-200/40 p-3.5 flex flex-col gap-2"
                            ):
                                with tag.div(
                                    classes="flex items-center justify-between"
                                ):
                                    with tag.span(
                                        classes="text-xs font-medium text-base-content/70"
                                    ):
                                        text("API Keys")
                                    with tag.div(classes="flex items-center gap-1.5"):
                                        with button(
                                            variant="secondary",
                                            size="xs",
                                            hx_get=str(
                                                request.url_for(
                                                    "gateways:credentials_edit",
                                                    gateway_id=gw.id,
                                                )
                                            ),
                                            hx_target="#modal",
                                        ):
                                            with tag.span(
                                                classes="icon-key text-[12px]"
                                            ):
                                                pass
                                            text(
                                                "Edit API Keys"
                                                if has_db_creds
                                                else "Add API Keys"
                                            )
                                        if has_db_creds:
                                            with button(
                                                variant="error",
                                                size="xs",
                                                ghost=True,
                                                hx_post=str(
                                                    request.url_for(
                                                        "gateways:credentials_remove",
                                                        gateway_id=gw.id,
                                                    )
                                                ),
                                                hx_confirm=f"Remove stored Backoffice API keys for {gw.display_name}?",
                                            ):
                                                text("Remove")

                                with tag.div(
                                    classes="flex flex-col gap-1 border-t border-base-200 pt-2"
                                ):
                                    for field in fields:
                                        raw_val = effective_creds.get(field.key)
                                        with tag.div(
                                            classes="flex items-center justify-between text-xs"
                                        ):
                                            with tag.span(
                                                classes="text-base-content/50"
                                            ):
                                                text(field.label)
                                            with tag.span(
                                                classes=(
                                                    "font-mono text-base-content/90"
                                                    if raw_val
                                                    else "text-base-content/40"
                                                )
                                            ):
                                                text(
                                                    mask_credential(
                                                        raw_val,
                                                        is_secret=field.is_secret,
                                                    )
                                                )

                            # Supported Currencies
                            with tag.div(
                                classes="border-t border-base-200 pt-3 flex flex-col gap-2"
                            ):
                                with tag.span(
                                    classes="text-xs font-medium text-base-content/50"
                                ):
                                    text("Supported Currencies")
                                with tag.div(classes="flex flex-wrap gap-1.5"):
                                    for curr in gw.supported_currencies:
                                        with tag.span(
                                            classes="badge badge-ghost badge-xs font-mono uppercase"
                                        ):
                                            text(str(curr))

                            if not configured:
                                with tag.div(
                                    classes="rounded-xl border border-warning/30 bg-warning/10 p-3 text-xs text-warning"
                                ):
                                    text(
                                        payment_gateway_service.missing_credentials_hint(
                                            gw.processor
                                        )
                                    )

                            last_actor = (gw.settings_metadata or {}).get(
                                "last_toggled_by"
                            )
                            last_at = (gw.settings_metadata or {}).get(
                                "last_toggled_at"
                            )
                            if last_actor or last_at:
                                with tag.div(
                                    classes="text-[11px] text-base-content/40"
                                ):
                                    text(
                                        f"Last updated by {last_actor or 'admin'}"
                                        + (f" at {last_at[:19]} UTC" if last_at else "")
                                    )

                        # Actions footer (HTMX-driven)
                        with tag.div(
                            classes="border-t border-base-200 pt-4 flex flex-wrap items-center justify-between gap-2"
                        ):
                            toggle_url = str(
                                request.url_for("gateways:toggle", gateway_id=gw.id)
                            )
                            target_enabled = "false" if gw.is_enabled else "true"
                            is_btn_disabled = is_last_enabled or (
                                not gw.is_enabled and not configured
                            )
                            btn_attrs: dict[str, Any] = {
                                "hx_post": toggle_url,
                                "hx_vals": f'{{"enabled": "{target_enabled}"}}',
                            }
                            if is_last_enabled:
                                btn_attrs["disabled"] = True
                                btn_attrs["title"] = (
                                    "At least one payment gateway must stay enabled."
                                )
                            elif not gw.is_enabled and not configured:
                                btn_attrs["disabled"] = True
                                btn_attrs["title"] = (
                                    payment_gateway_service.missing_credentials_hint(
                                        gw.processor
                                    )
                                )
                            btn_base = (
                                "btn btn-sm btn-error btn-outline"
                                if gw.is_enabled
                                else "btn btn-sm btn-neutral border border-base-300 text-base-content/40"
                                if is_btn_disabled
                                else "btn btn-sm btn-primary"
                            )
                            if is_btn_disabled:
                                btn_base += " btn-disabled cursor-not-allowed"
                            with tag.button(
                                type="button",
                                classes=btn_base,
                                **btn_attrs,
                            ):
                                text(
                                    f"Disable {gw.display_name}"
                                    if gw.is_enabled
                                    else f"Enable {gw.display_name}"
                                )

                            if gw.is_enabled and not gw.is_default:
                                with tag.button(
                                    type="button",
                                    classes="btn btn-sm btn-secondary",
                                    hx_post=str(
                                        request.url_for(
                                            "gateways:set_default", gateway_id=gw.id
                                        )
                                    ),
                                ):
                                    text("Set as Default")

            # Routing note card
            with tag.div(
                classes="rounded-2xl border border-base-200 bg-base-100 p-5 text-xs text-base-content/60 flex flex-col gap-1.5"
            ):
                with tag.span(classes="font-medium text-base-content/80"):
                    text("How Checkout Gateway Routing Works")
                with tag.p():
                    text(
                        "• API keys added in Backoffice are encrypted at rest and immediately take priority over server/.env without restarting containers."
                    )
                with tag.p():
                    text(
                        "• New one-time checkouts automatically use Razorpay for INR if Razorpay is active, or fall back to the Default active gateway for international currencies."
                    )
                with tag.p():
                    text(
                        "• Disabling a gateway hides it from new checkouts only — existing recurring subscriptions and historical orders continue unaffected."
                    )


@router.get("/{gateway_id}/credentials", name="gateways:credentials_edit")
async def credentials_edit_modal(
    request: Request,
    gateway_id: UUID4,
    session: AsyncSession = Depends(get_db_session),
) -> None:
    gateway = await payment_gateway_service.get(session, gateway_id)
    if gateway is None:
        raise HTTPException(status_code=404, detail="Payment gateway not found.")

    _, db_creds = await payment_gateway_service.resolve_gateway_credentials(gateway)
    env_creds = payment_gateway_service.get_env_credentials(gateway.processor)
    _render_credentials_modal(
        gateway=gateway,
        action_url=str(
            request.url_for("gateways:credentials_save", gateway_id=gateway.id)
        ),
        db_creds=db_creds,
        env_creds=env_creds,
    )


@router.post("/{gateway_id}/credentials", name="gateways:credentials_save")
async def credentials_save(
    request: Request,
    gateway_id: UUID4,
    session: AsyncSession = Depends(get_db_session),
    admin_session: BackofficeUserSession = Depends(get_admin),
) -> Any:
    gateway = await payment_gateway_service.get(session, gateway_id)
    if gateway is None:
        raise HTTPException(status_code=404, detail="Payment gateway not found.")

    form = await request.form()
    submitted = {str(k): str(v) for k, v in form.items()}

    try:
        await payment_gateway_service.save_credentials(
            session,
            gateway,
            submitted=submitted,
            actor=_actor_label(admin_session),
        )
    except PaymentGatewayValidationError as exc:
        _, db_creds = await payment_gateway_service.resolve_gateway_credentials(gateway)
        env_creds = payment_gateway_service.get_env_credentials(gateway.processor)
        _render_credentials_modal(
            gateway=gateway,
            action_url=str(
                request.url_for("gateways:credentials_save", gateway_id=gateway.id)
            ),
            db_creds=db_creds,
            env_creds=env_creds,
            error_message=exc.message,
            submitted_values=submitted,
        )
        return None

    await add_toast(
        request,
        f"{gateway.display_name} API keys encrypted and saved.",
        variant="success",
    )
    return _redirect_with_notice(request, "keys_saved")


@router.post("/{gateway_id}/credentials/remove", name="gateways:credentials_remove")
async def credentials_remove(
    request: Request,
    gateway_id: UUID4,
    session: AsyncSession = Depends(get_db_session),
    admin_session: BackofficeUserSession = Depends(get_admin),
) -> HXRedirectResponse:
    gateway = await payment_gateway_service.get(session, gateway_id)
    if gateway is None:
        raise HTTPException(status_code=404, detail="Payment gateway not found.")

    try:
        await payment_gateway_service.remove_credentials(
            session,
            gateway,
            actor=_actor_label(admin_session),
        )
    except PaymentGatewayValidationError as exc:
        await add_toast(request, exc.message, variant="error")
        return _redirect_with_notice(request, "last_gateway_keys")

    await add_toast(
        request,
        f"Removed Backoffice API keys for {gateway.display_name}.",
        variant="success",
    )
    return _redirect_with_notice(request, "keys_removed")


@router.post("/{gateway_id}/toggle", name="gateways:toggle")
async def toggle_gateway(
    request: Request,
    gateway_id: UUID4,
    session: AsyncSession = Depends(get_db_session),
    admin_session: BackofficeUserSession = Depends(get_admin),
) -> HXRedirectResponse:
    gateway = await payment_gateway_service.get(session, gateway_id)
    if gateway is None:
        raise HTTPException(status_code=404, detail="Payment gateway not found.")

    form = await request.form()
    enabled_raw = str(form.get("enabled", "")).strip().lower()
    enabled = enabled_raw in ("true", "1", "on", "yes")

    try:
        updated = await payment_gateway_service.toggle(
            session,
            gateway,
            enabled=enabled,
            actor=_actor_label(admin_session),
        )
    except PaymentGatewayValidationError as exc:
        await add_toast(request, exc.message, variant="error")
        return _redirect_with_notice(
            request, "missing_keys" if enabled else "last_gateway"
        )

    state_word = "enabled" if updated.is_enabled else "disabled"
    await add_toast(
        request,
        f"{updated.display_name} {state_word}.",
        variant="success",
    )
    return _redirect_with_notice(request, "toggled")


@router.post("/{gateway_id}/default", name="gateways:set_default")
async def set_default_gateway(
    request: Request,
    gateway_id: UUID4,
    session: AsyncSession = Depends(get_db_session),
    admin_session: BackofficeUserSession = Depends(get_admin),
) -> HXRedirectResponse:
    gateway = await payment_gateway_service.get(session, gateway_id)
    if gateway is None:
        raise HTTPException(status_code=404, detail="Payment gateway not found.")

    try:
        updated = await payment_gateway_service.set_default(
            session,
            gateway,
            actor=_actor_label(admin_session),
        )
    except PaymentGatewayValidationError as exc:
        await add_toast(request, exc.message, variant="error")
        return _redirect_with_notice(request, "missing_keys")

    await add_toast(
        request,
        f"{updated.display_name} is now the default payment gateway.",
        variant="success",
    )
    return _redirect_with_notice(request, "default_updated")
