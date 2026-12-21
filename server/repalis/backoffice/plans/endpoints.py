import re
from collections.abc import Mapping
from typing import Any

from fastapi import Depends, HTTPException, Query, Request
from pydantic import UUID4, ValidationError
from tagflow import tag, text

from repalis.backoffice.parsers import parse_hundredths
from repalis.backoffice.routing import BackofficeRouter
from repalis.models import PlatformPlan
from repalis.platform_plan.schemas import PlatformPlanCreate, PlatformPlanUpdate
from repalis.platform_plan.service import PlatformPlanValidationError
from repalis.platform_plan.service import platform_plan as platform_plan_service
from repalis.postgres import AsyncSession, get_db_session

from ..components import button, card, input, modal
from ..layout import layout
from ..responses import HXRedirectResponse
from ..toast import add_toast

router = BackofficeRouter()


def _parse_features(raw: object) -> list[str]:
    text_value = str(raw if raw is not None else "")
    parts = re.split(r"[\n,]+", text_value)
    return [part.strip() for part in parts if part.strip()]


def _parse_display_order(raw: object) -> int:
    value_str = str(raw if raw is not None else "0").strip() or "0"
    try:
        order = int(value_str)
    except ValueError as e:
        raise ValueError("Display Order must be an integer") from e
    if order < 0 or order > 10_000:
        raise ValueError("Display Order must be between 0 and 10000")
    return order


def _parse_plan_form(
    form_data: Any, *, is_edit: bool
) -> PlatformPlanCreate | PlatformPlanUpdate:
    name = str(form_data.get("name", "")).strip()
    if not name:
        raise ValueError("Plan Name is required")

    tier = str(form_data.get("tier", "")).strip() or name
    description = str(form_data.get("description", "")).strip() or None
    interval_raw = str(form_data.get("recurring_interval", "")).strip()
    recurring_interval = interval_raw if interval_raw in ("month", "year") else None

    price_cents = parse_hundredths(
        form_data.get("price_amount", "0"),
        label="Plan Price (USD)",
        min_value=0,
        max_value=100_000_00,
    )
    fee_bps = parse_hundredths(
        form_data.get("fee_percent"),
        label="Platform Fee (%)",
        min_value=0,
        max_value=5000,
    )
    fee_fixed_cents = parse_hundredths(
        form_data.get("fee_fixed"),
        label="Fixed Fee ($)",
        min_value=0,
        max_value=10000,
    )
    subscription_fee_bps = parse_hundredths(
        form_data.get("subscription_fee_percent", "0"),
        label="Subscription Fee (%)",
        min_value=0,
        max_value=5000,
    )
    display_order = _parse_display_order(form_data.get("display_order", "0"))
    features = _parse_features(form_data.get("features"))

    payload: dict[str, Any] = {
        "name": name,
        "tier": tier,
        "description": description,
        "recurring_interval": recurring_interval,
        "price_amount": price_cents,
        "price_currency": "usd",
        "fee_percent": fee_bps,
        "fee_fixed": fee_fixed_cents,
        "subscription_fee_percent": subscription_fee_bps,
        "features": features,
        "highlight": "highlight" in form_data,
        "is_active": "is_active" in form_data,
        "is_default": "is_default" in form_data,
        "is_custom": "is_custom" in form_data,
        "display_order": display_order,
    }
    if is_edit:
        payload["sync_existing_fees"] = "sync_existing_fees" in form_data
        return PlatformPlanUpdate(**payload)
    return PlatformPlanCreate(**payload)


def _format_plan_price(plan: PlatformPlan) -> str:
    if plan.price_amount == 0:
        return "Free"
    interval = f" / {plan.recurring_interval}" if plan.recurring_interval else ""
    return f"${plan.price_amount / 100:,.2f}{interval}"


def _form_str(
    form_values: Mapping[str, Any] | None,
    key: str,
    fallback: str,
) -> str:
    if form_values is not None and key in form_values:
        return str(form_values[key])
    return fallback


def _form_checked(
    form_values: Mapping[str, Any] | None,
    key: str,
    fallback: bool,
) -> bool:
    if form_values is not None:
        return key in form_values
    return fallback


def _render_plan_modal(
    *,
    title: str,
    action_url: str,
    plan: PlatformPlan | None = None,
    error_message: str | None = None,
    form_values: Mapping[str, Any] | None = None,
) -> None:
    is_edit = plan is not None
    with modal(
        title,
        open=True,
        box_classes="max-w-2xl max-h-[90vh] overflow-y-auto",
    ):
        with tag.form(
            id="platform-plan-form",
            hx_post=action_url,
            hx_target="#modal",
            hx_swap="innerHTML",
            classes="space-y-4",
        ):
            if error_message:
                with tag.div(classes="alert alert-error text-sm py-2.5"):
                    text(error_message)

            with tag.div(classes="grid grid-cols-1 sm:grid-cols-2 gap-3"):
                with tag.div():
                    with tag.label(classes="block text-xs font-medium text-base-content/70 mb-1.5"):
                        text("Plan Name *")
                    with tag.input(
                        type="text",
                        name="name",
                        value=_form_str(form_values, "name", plan.name if plan else ""),
                        placeholder="e.g. Starter, Pro, Scale",
                        classes="input input-bordered w-full",
                        required=True,
                        maxlength=120,
                    ):
                        pass

                with tag.div():
                    with tag.label(classes="block text-xs font-medium text-base-content/70 mb-1.5"):
                        text("Tier Group")
                    with tag.input(
                        type="text",
                        name="tier",
                        value=_form_str(form_values, "tier", plan.tier if plan else ""),
                        placeholder="Groups monthly/yearly (defaults to Name)",
                        classes="input input-bordered w-full",
                        maxlength=120,
                    ):
                        pass

            with tag.div():
                with tag.label(classes="block text-xs font-medium text-base-content/70 mb-1.5"):
                    text("Description")
                with tag.input(
                    type="text",
                    name="description",
                    value=_form_str(
                        form_values,
                        "description",
                        (plan.description or "") if plan else "",
                    ),
                    placeholder="Short subtitle shown on seller billing cards",
                    classes="input input-bordered w-full",
                    maxlength=1000,
                ):
                    pass

            with tag.div(classes="grid grid-cols-1 sm:grid-cols-3 gap-3"):
                with tag.div():
                    with tag.label(classes="block text-xs font-medium text-base-content/70 mb-1.5"):
                        text("Billing Cycle")
                    current_interval = _form_str(
                        form_values,
                        "recurring_interval",
                        (plan.recurring_interval or "") if plan else "",
                    )
                    with tag.select(
                        name="recurring_interval",
                        classes="select select-bordered w-full",
                    ):
                        for label, val in [
                            ("Free ($0)", ""),
                            ("Monthly", "month"),
                            ("Annual (Yearly)", "year"),
                        ]:
                            attrs: dict[str, Any] = {"value": val}
                            if current_interval == val:
                                attrs["selected"] = True
                            with tag.option(**attrs):
                                text(label)

                with tag.div():
                    with tag.label(classes="block text-xs font-medium text-base-content/70 mb-1.5"):
                        text("Price (USD)")
                    with tag.input(
                        type="number",
                        name="price_amount",
                        step="0.01",
                        min="0",
                        max="100000",
                        value=_form_str(
                            form_values,
                            "price_amount",
                            f"{(plan.price_amount if plan else 0) / 100:.2f}",
                        ),
                        classes="input input-bordered w-full",
                        required=True,
                    ):
                        pass

                with tag.div():
                    with tag.label(classes="block text-xs font-medium text-base-content/70 mb-1.5"):
                        text("Display Order")
                    with tag.input(
                        type="number",
                        name="display_order",
                        step="1",
                        min="0",
                        max="10000",
                        value=_form_str(
                            form_values,
                            "display_order",
                            str(plan.display_order if plan else 10),
                        ),
                        classes="input input-bordered w-full",
                        required=True,
                    ):
                        pass

            with tag.div(classes="grid grid-cols-1 sm:grid-cols-3 gap-3"):
                with tag.div():
                    with tag.label(classes="block text-xs font-medium text-base-content/70 mb-1.5"):
                        text("Platform Fee (%)")
                    with tag.input(
                        type="number",
                        name="fee_percent",
                        step="0.01",
                        min="0",
                        max="50",
                        value=_form_str(
                            form_values,
                            "fee_percent",
                            f"{(plan.fee_percent if plan else 500) / 100:.2f}",
                        ),
                        classes="input input-bordered w-full",
                        required=True,
                    ):
                        pass

                with tag.div():
                    with tag.label(classes="block text-xs font-medium text-base-content/70 mb-1.5"):
                        text("Fixed Fee (USD)")
                    with tag.input(
                        type="number",
                        name="fee_fixed",
                        step="0.01",
                        min="0",
                        max="100",
                        value=_form_str(
                            form_values,
                            "fee_fixed",
                            f"{(plan.fee_fixed if plan else 50) / 100:.2f}",
                        ),
                        classes="input input-bordered w-full",
                        required=True,
                    ):
                        pass

                with tag.div():
                    with tag.label(classes="block text-xs font-medium text-base-content/70 mb-1.5"):
                        text("Subscription Fee (%)")
                    with tag.input(
                        type="number",
                        name="subscription_fee_percent",
                        step="0.01",
                        min="0",
                        max="50",
                        value=_form_str(
                            form_values,
                            "subscription_fee_percent",
                            f"{(plan.subscription_fee_percent if plan else 0) / 100:.2f}",
                        ),
                        classes="input input-bordered w-full",
                        required=True,
                    ):
                        pass

            with tag.div():
                with tag.label(classes="block text-xs font-medium text-base-content/70 mb-1.5"):
                    text("Features (one per line)")
                default_features = (
                    "\n".join(plan.features) if plan and plan.features else ""
                )
                with tag.textarea(
                    name="features",
                    rows="3",
                    placeholder="All features to sell\nPriority Support\nLower transaction fees",
                    classes="textarea textarea-bordered w-full",
                ):
                    text(_form_str(form_values, "features", default_features))

            with tag.div(classes="space-y-2 pt-1"):
                checkboxes: list[tuple[str, str, str, bool]] = [
                    (
                        "is_active",
                        "Active (Visible to Sellers)",
                        "Show this plan in Seller Settings → Billing for all sellers.",
                        _form_checked(
                            form_values, "is_active", plan.is_active if plan else True
                        ),
                    ),
                    (
                        "highlight",
                        'Highlight as "Popular"',
                        "Show a Popular badge on the pricing card.",
                        _form_checked(
                            form_values, "highlight", plan.highlight if plan else False
                        ),
                    ),
                    (
                        "is_default",
                        "Default Free Base Plan",
                        "Fallback $0 plan assigned to new & unsubscribed sellers.",
                        _form_checked(
                            form_values,
                            "is_default",
                            plan.is_default if plan else False,
                        ),
                    ),
                    (
                        "is_custom",
                        "Hidden / Invite-only Plan",
                        "Leave unchecked to show publicly. Check ONLY if you want to assign manually from Backoffice.",
                        _form_checked(
                            form_values, "is_custom", plan.is_custom if plan else False
                        ),
                    ),
                ]
                if is_edit:
                    checkboxes.append(
                        (
                            "sync_existing_fees",
                            "Apply updated fees to all existing & new sellers on this plan",
                            "Immediately updates commission rates for sellers on this plan (skips manual Edit Fees & Early Member overrides).",
                            _form_checked(form_values, "sync_existing_fees", True),
                        )
                    )
                for field_name, title_text, helper_text, checked in checkboxes:
                    with tag.label(
                        classes="flex items-start gap-3 rounded-xl border border-base-300 bg-base-200/40 px-3.5 py-2.5 cursor-pointer hover:border-base-content/20 transition-colors"
                    ):
                        cb_attrs: dict[str, Any] = {
                            "type": "checkbox",
                            "name": field_name,
                            "classes": "checkbox checkbox-sm mt-0.5 shrink-0",
                        }
                        if checked:
                            cb_attrs["checked"] = True
                        with tag.input(**cb_attrs):
                            pass
                        with tag.div(classes="flex flex-col gap-0.5 min-w-0"):
                            with tag.span(classes="text-sm font-medium text-base-content"):
                                text(title_text)
                            with tag.span(classes="text-xs text-base-content/60 leading-snug"):
                                text(helper_text)

        with tag.div(classes="modal-action"):
            with tag.form(method="dialog"):
                with button(ghost=True):
                    text("Cancel")
            with button(
                variant="primary",
                type="submit",
                form="platform-plan-form",
            ):
                text("Save Plan" if is_edit else "Create Plan")


@router.get("/", name="plans:list")
async def list_plans(
    request: Request,
    query: str | None = Query(None),
    status: str = Query("all"),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    await platform_plan_service.ensure_starter_plan_seeded(session)

    all_plans = await platform_plan_service.list_admin_plans(session)
    org_counts = await platform_plan_service.get_organization_counts(session)

    plans = list(all_plans)
    if status == "active":
        plans = [p for p in plans if p.is_active]
    elif status == "inactive":
        plans = [p for p in plans if not p.is_active]
    if query and query.strip():
        q = query.strip().lower()
        plans = [
            p
            for p in plans
            if q in p.name.lower()
            or q in p.tier.lower()
            or (p.description and q in p.description.lower())
        ]

    active_count = sum(1 for p in all_plans if p.is_active)
    assigned_orgs_total = sum(org_counts.values())

    with layout(
        request,
        [("Plans", str(request.url_for("plans:list")))],
        "plans:list",
    ):
        with tag.div(classes="flex flex-col gap-6"):
            with tag.div(classes="flex flex-wrap items-center justify-between gap-4"):
                with tag.div():
                    with tag.h1(classes="text-4xl font-semibold"):
                        text("Platform Plans")
                    with tag.p(classes="text-sm text-base-content/60 mt-1"):
                        text(
                            "Create and manage Repalis billing plans shown in Seller Settings → Billing."
                        )
                with button(
                    variant="primary",
                    hx_get=str(request.url_for("plans:create")),
                    hx_target="#modal",
                ):
                    with tag.span(classes="icon-plus text-sm"):
                        pass
                    text("Create Plan")

            with tag.div(classes="grid grid-cols-1 sm:grid-cols-3 gap-4"):
                for metric_label, metric_val in [
                    ("Total Plans", str(len(all_plans))),
                    ("Active Plans", str(active_count)),
                    ("Assigned Sellers", str(assigned_orgs_total)),
                ]:
                    with card(bordered=True):
                        with tag.div(classes="text-xs uppercase tracking-wider text-base-content/50"):
                            text(metric_label)
                        with tag.div(classes="text-2xl font-semibold mt-1 tabular-nums"):
                            text(metric_val)

            with tag.form(method="GET", classes="w-full flex flex-wrap gap-2"):
                with input.search("query", query, placeholder="Search plans by name or tier"):
                    pass
                with input.select(
                    [
                        ("All Statuses", "all"),
                        ("Active Only", "active"),
                        ("Inactive Only", "inactive"),
                    ],
                    status,
                    name="status",
                ):
                    pass
                with button(type="submit"):
                    text("Filter")

            if not plans:
                with card(bordered=True):
                    with tag.div(classes="py-8 text-center text-base-content/60"):
                        text("No platform plans match your filters.")
            else:
                with card(bordered=True):
                    with tag.div(classes="overflow-x-auto"):
                        with tag.table(classes="table w-full"):
                            with tag.thead():
                                with tag.tr():
                                    for header_label in [
                                        "Plan",
                                        "Price",
                                        "Transaction Fee",
                                        "Features",
                                        "Sellers",
                                        "Order",
                                        "Actions",
                                    ]:
                                        with tag.th():
                                            text(header_label)
                            with tag.tbody():
                                for plan in plans:
                                    seller_count = org_counts.get(plan.id, 0)
                                    with tag.tr():
                                        with tag.td():
                                            with tag.div(classes="flex flex-col gap-1"):
                                                with tag.div(
                                                    classes="flex flex-wrap items-center gap-1.5 font-medium"
                                                ):
                                                    text(plan.name)
                                                    if plan.is_default:
                                                        with tag.span(
                                                            classes="badge badge-info badge-sm"
                                                        ):
                                                            text("Default")
                                                    if plan.highlight:
                                                        with tag.span(
                                                            classes="badge badge-primary badge-sm"
                                                        ):
                                                            text("Popular")
                                                    if plan.is_custom:
                                                        with tag.span(
                                                            classes="badge badge-warning badge-sm"
                                                        ):
                                                            text("Hidden (Invite-only)")
                                                    if not plan.is_active:
                                                        with tag.span(
                                                            classes="badge badge-neutral badge-sm"
                                                        ):
                                                            text("Inactive")
                                                with tag.div(
                                                    classes="text-xs text-base-content/50"
                                                ):
                                                    subtitle = f"Tier: {plan.tier}"
                                                    if plan.description:
                                                        subtitle += f" · {plan.description}"
                                                    text(subtitle)

                                        with tag.td(classes="whitespace-nowrap font-medium"):
                                            text(_format_plan_price(plan))

                                        with tag.td(classes="whitespace-nowrap text-sm"):
                                            fee_str = (
                                                f"{plan.fee_percent / 100:.2f}% + "
                                                f"${plan.fee_fixed / 100:.2f}"
                                            )
                                            text(fee_str)
                                            if plan.subscription_fee_percent > 0:
                                                with tag.div(
                                                    classes="text-xs text-base-content/50"
                                                ):
                                                    text(
                                                        f"Sub: {plan.subscription_fee_percent / 100:.2f}%"
                                                    )

                                        with tag.td(classes="max-w-xs text-xs text-base-content/70"):
                                            if plan.features:
                                                text(", ".join(plan.features[:3]))
                                                if len(plan.features) > 3:
                                                    text(f" +{len(plan.features) - 3} more")
                                            else:
                                                text("—")

                                        with tag.td(classes="tabular-nums"):
                                            text(str(seller_count))

                                        with tag.td(classes="tabular-nums text-base-content/60"):
                                            text(str(plan.display_order))

                                        with tag.td():
                                            with tag.div(classes="flex items-center gap-1.5"):
                                                with button(
                                                    variant="secondary",
                                                    size="xs",
                                                    hx_get=str(
                                                        request.url_for(
                                                            "plans:edit", plan_id=plan.id
                                                        )
                                                    ),
                                                    hx_target="#modal",
                                                ):
                                                    text("Edit")

                                                toggle_attrs: dict[str, Any] = {
                                                    "hx_post": str(
                                                        request.url_for(
                                                            "plans:toggle_active",
                                                            plan_id=plan.id,
                                                        )
                                                    ),
                                                    "variant": "neutral",
                                                    "size": "xs",
                                                    "ghost": True,
                                                }
                                                if plan.is_default and plan.is_active:
                                                    toggle_attrs["disabled"] = True
                                                with button(**toggle_attrs):
                                                    text(
                                                        "Deactivate"
                                                        if plan.is_active
                                                        else "Activate"
                                                    )

                                                if not plan.is_default and seller_count == 0:
                                                    with button(
                                                        variant="error",
                                                        size="xs",
                                                        ghost=True,
                                                        hx_post=str(
                                                            request.url_for(
                                                                "plans:delete",
                                                                plan_id=plan.id,
                                                            )
                                                        ),
                                                        hx_confirm=f'Delete plan "{plan.name}"?',
                                                    ):
                                                        text("Delete")


@router.api_route(
    "/new",
    name="plans:create",
    methods=["GET", "POST"],
    response_model=None,
)
async def create_plan(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> HXRedirectResponse | None:
    action_url = str(request.url_for("plans:create"))
    if request.method == "POST":
        form_data = await request.form()
        try:
            schema = _parse_plan_form(form_data, is_edit=False)
            assert isinstance(schema, PlatformPlanCreate)
            plan = await platform_plan_service.create(session, schema)
        except (ValueError, ValidationError, PlatformPlanValidationError) as e:
            message = str(e)
            if isinstance(e, ValidationError) and e.errors():
                message = str(e.errors()[0].get("msg", message))
            await add_toast(request, message, "error")
            _render_plan_modal(
                title="Create Platform Plan",
                action_url=action_url,
                error_message=message,
                form_values=form_data,
            )
            return None

        await add_toast(request, f'Created plan "{plan.name}"', "success")
        return HXRedirectResponse(request, str(request.url_for("plans:list")))

    _render_plan_modal(
        title="Create Platform Plan",
        action_url=action_url,
    )
    return None


@router.api_route(
    "/{plan_id}/edit",
    name="plans:edit",
    methods=["GET", "POST"],
    response_model=None,
)
async def edit_plan(
    request: Request,
    plan_id: UUID4,
    session: AsyncSession = Depends(get_db_session),
) -> HXRedirectResponse | None:
    plan = await platform_plan_service.get(session, plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found")

    action_url = str(request.url_for("plans:edit", plan_id=plan.id))
    if request.method == "POST":
        form_data = await request.form()
        try:
            schema = _parse_plan_form(form_data, is_edit=True)
            assert isinstance(schema, PlatformPlanUpdate)
            plan, synced_count = await platform_plan_service.update(
                session, plan, schema
            )
        except (ValueError, ValidationError, PlatformPlanValidationError) as e:
            message = str(e)
            if isinstance(e, ValidationError) and e.errors():
                message = str(e.errors()[0].get("msg", message))
            await add_toast(request, message, "error")
            _render_plan_modal(
                title=f"Edit Plan: {plan.name}",
                action_url=action_url,
                plan=plan,
                error_message=message,
                form_values=form_data,
            )
            return None

        toast_msg = f'Updated plan "{plan.name}"'
        if synced_count > 0:
            toast_msg += f" and synced fees for {synced_count} seller(s)"
        await add_toast(request, toast_msg, "success")
        return HXRedirectResponse(request, str(request.url_for("plans:list")))

    _render_plan_modal(
        title=f"Edit Plan: {plan.name}",
        action_url=action_url,
        plan=plan,
    )
    return None


@router.post(
    "/{plan_id}/toggle-active",
    name="plans:toggle_active",
    response_model=None,
)
async def toggle_plan_active(
    request: Request,
    plan_id: UUID4,
    session: AsyncSession = Depends(get_db_session),
) -> HXRedirectResponse | None:
    plan = await platform_plan_service.get(session, plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found")

    try:
        updated = await platform_plan_service.toggle_active(session, plan)
    except PlatformPlanValidationError as e:
        await add_toast(request, str(e), "error")
        return None

    state_label = "activated" if updated.is_active else "deactivated"
    await add_toast(request, f'Plan "{updated.name}" {state_label}', "success")
    return HXRedirectResponse(request, str(request.url_for("plans:list")))


@router.post(
    "/{plan_id}/delete",
    name="plans:delete",
    response_model=None,
)
async def delete_plan(
    request: Request,
    plan_id: UUID4,
    session: AsyncSession = Depends(get_db_session),
) -> HXRedirectResponse | None:
    plan = await platform_plan_service.get(session, plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found")

    try:
        await platform_plan_service.delete(session, plan)
    except PlatformPlanValidationError as e:
        await add_toast(request, str(e), "error")
        return None

    await add_toast(request, f'Deleted plan "{plan.name}"', "success")
    return HXRedirectResponse(request, str(request.url_for("plans:list")))
