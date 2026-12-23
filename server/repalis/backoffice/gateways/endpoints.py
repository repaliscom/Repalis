from collections.abc import Mapping
from typing import Any
from urllib.parse import urlencode

from fastapi import Depends, HTTPException, Query, Request
from pydantic import UUID4
from tagflow import tag, text

from repalis.backoffice.dependencies import get_admin
from repalis.backoffice.routing import BackofficeRouter
from repalis.enums import PaymentProcessor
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
    "keys_saved": ("success", "API keys encrypted and saved."),
    "keys_removed": ("success", "Stored Backoffice API keys removed."),
    "toggled": ("success", "Gateway status updated."),
    "default_updated": ("success", "Default gateway updated."),
    "missing_keys": ("error", "Add valid API keys before enabling this gateway."),
    "last_gateway": ("error", "At least one gateway must remain active."),
    "last_gateway_keys": (
        "error",
        "Cannot remove keys from the only active gateway without .env fallback.",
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


def _gateway_icon(processor: PaymentProcessor) -> str:
    if processor == PaymentProcessor.razorpay:
        return "icon-landmark"
    return "icon-credit-card"


def _currency_summary(currencies: list[Any]) -> str:
    codes = [str(c).upper() for c in currencies]
    if len(codes) <= 4:
        return " · ".join(codes)
    return f"{' · '.join(codes[:3])} +{len(codes) - 3}"


def _status_dot(color_class: str, label: str) -> None:
    with tag.span(
        classes="inline-flex items-center gap-1.5 text-xs font-medium text-base-content/70"
    ):
        with tag.span(classes=f"h-1.5 w-1.5 rounded-full {color_class}"):
            pass
        text(label)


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
    with modal(
        f"{gateway.display_name} API Keys",
        open=True,
        box_classes="max-w-lg rounded-2xl border border-base-200 bg-base-100 p-6",
    ):
        with tag.form(
            id="gateway-credentials-form",
            hx_post=action_url,
            hx_target="#modal",
            hx_swap="innerHTML",
            classes="space-y-4",
        ):
            with tag.p(classes="text-xs text-base-content/50"):
                text("Encrypted at rest and applied immediately without restarts.")

            if error_message:
                with tag.div(
                    classes="rounded-xl border border-error/30 bg-error/10 px-3.5 py-2.5 text-xs text-error"
                ):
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
                    input_id = f"gateway-field-{field.key}"
                    with tag.div(classes="mb-1.5 flex items-center justify-between"):
                        with tag.label(
                            classes="text-xs font-medium text-base-content/80",
                            **{"for": input_id},
                        ):
                            text(field.label + (" *" if is_input_required else ""))
                        with tag.span(
                            classes="font-mono text-[11px] text-base-content/40"
                        ):
                            if existing_db_val:
                                text(masked)
                            elif existing_env_val:
                                text(f"env · {masked}")
                            else:
                                text("Not set")

                    input_attrs: dict[str, Any] = {
                        "id": input_id,
                        "type": "password" if field.is_secret else "text",
                        "name": field.key,
                        "placeholder": (
                            "Blank to keep current"
                            if existing_db_val
                            else field.placeholder
                        ),
                        "autocomplete": "new-password" if field.is_secret else "off",
                        "data_1p_ignore": "true",
                        "data_lpignore": "true",
                        "classes": "input input-bordered input-sm h-10 w-full rounded-xl bg-base-100 font-mono text-xs",
                    }
                    if posted_val:
                        input_attrs["value"] = posted_val
                    if is_input_required:
                        input_attrs["required"] = True

                    with tag.input(**input_attrs):
                        pass

        with tag.div(classes="modal-action mt-6 flex items-center justify-end gap-2"):
            with tag.form(method="dialog"):
                with button(ghost=True, size="sm"):
                    text("Cancel")
            with button(
                variant="primary",
                size="sm",
                type="submit",
                form="gateway-credentials-form",
            ):
                text("Save Keys")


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
        with tag.div(classes="flex flex-col gap-6"):
            # Header
            with tag.div(classes="flex flex-wrap items-end justify-between gap-4"):
                with tag.div(classes="flex flex-col gap-1"):
                    with tag.h1(classes="text-2xl font-medium tracking-tight"):
                        text("Payment Gateways")
                    with tag.p(classes="text-sm text-base-content/50"):
                        text("Manage active processors and encrypted API keys.")
                with tag.a(
                    href=str(request.url_for("earnings:index")),
                    classes="btn btn-sm btn-ghost border border-base-200 bg-base-100 font-normal hover:bg-base-200/60",
                ):
                    text("Earnings")
                    with tag.span(classes="icon-arrow-right text-[14px] opacity-60"):
                        pass

            if notice_banner is not None:
                banner_kind, banner_text = notice_banner
                banner_cls = (
                    "rounded-xl border border-success/25 bg-success/10 px-4 py-2.5 text-xs text-success"
                    if banner_kind == "success"
                    else "rounded-xl border border-error/25 bg-error/10 px-4 py-2.5 text-xs text-error"
                )
                with tag.div(classes=banner_cls):
                    text(banner_text)

            # Gateway Cards Grid
            with tag.div(classes="grid grid-cols-1 gap-5 lg:grid-cols-2"):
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

                    dot_color = (
                        "bg-success"
                        if gw.is_enabled and configured
                        else "bg-warning"
                        if configured
                        else "bg-base-content/30"
                    )
                    status_text = (
                        f"Active · {mode_label}"
                        if gw.is_enabled
                        else f"Off · {mode_label}"
                    )

                    with tag.div(
                        classes="flex flex-col justify-between rounded-2xl border border-base-200 bg-base-100"
                    ):
                        # Card Header
                        with tag.div(classes="p-6 pb-5"):
                            with tag.div(
                                classes="flex items-start justify-between gap-4"
                            ):
                                with tag.div(classes="flex items-center gap-3.5"):
                                    with tag.div(
                                        classes="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-base-200 bg-base-200/40"
                                    ):
                                        with tag.span(
                                            classes=f"{_gateway_icon(gw.processor)} text-[18px] text-base-content/80"
                                        ):
                                            pass
                                    with tag.div(classes="flex flex-col gap-0.5"):
                                        with tag.div(classes="flex items-center gap-2"):
                                            with tag.span(
                                                classes="text-base font-medium tracking-tight"
                                            ):
                                                text(gw.display_name)
                                            if gw.is_default:
                                                with tag.span(
                                                    classes="rounded-md bg-base-200 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider text-base-content/70"
                                                ):
                                                    text("Default")
                                        with tag.span(
                                            classes="text-xs text-base-content/50"
                                        ):
                                            text(
                                                _currency_summary(
                                                    list(gw.supported_currencies or [])
                                                )
                                            )
                                _status_dot(dot_color, status_text)

                        # Clean Hairline Credential Rows
                        with tag.div(classes="border-t border-base-200 px-6"):
                            with tag.div(classes="divide-y divide-base-200/70"):
                                for field in fields:
                                    raw_val = effective_creds.get(field.key)
                                    with tag.div(
                                        classes="flex items-center justify-between py-3 text-xs"
                                    ):
                                        with tag.span(classes="text-base-content/50"):
                                            text(field.label)
                                        with tag.span(
                                            classes=(
                                                "font-mono text-base-content/85"
                                                if raw_val
                                                else "text-base-content/35"
                                            )
                                        ):
                                            text(
                                                mask_credential(
                                                    raw_val,
                                                    is_secret=field.is_secret,
                                                )
                                                if raw_val
                                                else "—"
                                            )

                        # Actions Footer
                        with tag.div(
                            classes="flex flex-wrap items-center justify-between gap-2 border-t border-base-200 px-6 py-4"
                        ):
                            with tag.div(classes="flex items-center gap-2"):
                                with button(
                                    variant="secondary",
                                    size="sm",
                                    hx_get=str(
                                        request.url_for(
                                            "gateways:credentials_edit",
                                            gateway_id=gw.id,
                                        )
                                    ),
                                    hx_target="#modal",
                                ):
                                    text("Edit Keys" if has_db_creds else "Add Keys")

                                if has_db_creds:
                                    with button(
                                        variant="error",
                                        size="sm",
                                        ghost=True,
                                        hx_post=str(
                                            request.url_for(
                                                "gateways:credentials_remove",
                                                gateway_id=gw.id,
                                            )
                                        ),
                                        hx_confirm=f"Remove stored API keys for {gw.display_name}?",
                                    ):
                                        text("Remove")

                            with tag.div(classes="flex items-center gap-2"):
                                if gw.is_enabled and not gw.is_default:
                                    with tag.button(
                                        type="button",
                                        classes="btn btn-sm btn-ghost text-xs font-normal text-base-content/70",
                                        hx_post=str(
                                            request.url_for(
                                                "gateways:set_default", gateway_id=gw.id
                                            )
                                        ),
                                    ):
                                        text("Set Default")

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
                                        "At least one gateway must stay active."
                                    )
                                elif not gw.is_enabled and not configured:
                                    btn_attrs["disabled"] = True
                                    btn_attrs["title"] = "Add valid API keys first."

                                btn_cls = (
                                    "btn btn-sm border border-base-200 bg-base-100 text-error hover:border-error/30 hover:bg-error/10"
                                    if gw.is_enabled
                                    else "btn btn-sm btn-primary"
                                )
                                if is_btn_disabled:
                                    btn_cls = "btn btn-sm btn-disabled cursor-not-allowed border border-base-200 bg-base-200/30 text-base-content/50"

                                with tag.button(
                                    type="button",
                                    classes=btn_cls,
                                    **btn_attrs,
                                ):
                                    text("Disable" if gw.is_enabled else "Enable")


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
