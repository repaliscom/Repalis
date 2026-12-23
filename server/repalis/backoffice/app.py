from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, Request
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload
from tagflow import tag, text

from repalis.exceptions import RepalisError
from repalis.models import Order, Organization, Payout, User
from repalis.models.organization import OrganizationStatus
from repalis.observability.http_metrics import exclude_app_from_metrics
from repalis.postgres import AsyncSession, get_db_session

from . import formatters
from .auth.endpoints import router as auth_router
from .benefits.endpoints import router as benefits_router
from .components import status_badge
from .customers.endpoints import router as customers_router
from .dependencies import get_admin
from .earnings.endpoints import router as earnings_router
from .email_logs.endpoints import router as email_logs_router
from .exception_handlers import backoffice_repalis_exception_handler
from .external_events.endpoints import router as external_events_router
from .feedbacks.endpoints import router as feedbacks_router
from .files.endpoints import router as files_router
from .gateways.endpoints import router as gateways_router
from .impersonation.endpoints import router as impersonation_router
from .layout import layout
from .merchant_migrations.endpoints import router as merchant_migrations_router
from .middlewares import SecurityHeadersMiddleware, TagflowMiddleware
from .orders.endpoints import router as orders_router
from .organizations_v2.endpoints import router as organizations_v2_router
from .payout_accounts.endpoints import router as payout_accounts_router
from .payouts.endpoints import router as payouts_router
from .plans.endpoints import router as plans_router
from .products.endpoints import router as products_router
from .responses import TagResponse
from .subscriptions.endpoints import router as subscriptions_router
from .support_cases.endpoints import router as support_cases_router
from .tasks.endpoints import router as tasks_router
from .users.endpoints import router as users_router
from .versioned_static import VersionedStaticFiles
from .webhooks.endpoints import router as webhooks_router

app = FastAPI(
    default_response_class=TagResponse,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

# Exclude backoffice from HTTP metrics (not sent to Grafana Cloud)
exclude_app_from_metrics(app)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(TagflowMiddleware)

app.add_exception_handler(RepalisError, backoffice_repalis_exception_handler)


app.mount(
    "/static",
    VersionedStaticFiles(directory=Path(__file__).parent / "static"),
    name="static",
)
app.include_router(auth_router)
protected_router = APIRouter(dependencies=[Depends(get_admin)])
protected_router.include_router(users_router, prefix="/users")
protected_router.include_router(
    organizations_v2_router
)  # Primary organizations interface
protected_router.include_router(plans_router, prefix="/plans")
protected_router.include_router(customers_router, prefix="/customers")
protected_router.include_router(benefits_router, prefix="/benefits")
protected_router.include_router(products_router, prefix="/products")
protected_router.include_router(files_router, prefix="/files")
protected_router.include_router(
    merchant_migrations_router, prefix="/merchant-migrations"
)
protected_router.include_router(email_logs_router, prefix="/email-logs")
protected_router.include_router(external_events_router, prefix="/external-events")
protected_router.include_router(tasks_router, prefix="/tasks")
protected_router.include_router(subscriptions_router, prefix="/subscriptions")
protected_router.include_router(orders_router, prefix="/orders")
protected_router.include_router(earnings_router, prefix="/earnings")
protected_router.include_router(gateways_router, prefix="/gateways")
protected_router.include_router(payouts_router, prefix="/payouts")
protected_router.include_router(payout_accounts_router, prefix="/payout-accounts")
protected_router.include_router(impersonation_router, prefix="/impersonation")
protected_router.include_router(webhooks_router, prefix="/webhooks")
protected_router.include_router(feedbacks_router, prefix="/feedbacks")
protected_router.include_router(support_cases_router, prefix="/support-cases")


def _overview_card_header(title: str, href: str) -> None:
    with tag.div(classes="flex items-center justify-between"):
        with tag.span(classes="text-sm font-medium text-base-content/60"):
            text(title)
        with tag.a(
            href=href,
            classes="inline-flex items-center gap-1 text-xs font-medium text-base-content/50 hover:text-base-content transition-colors",
        ):
            text("View all")
            with tag.span(classes="icon-arrow-right text-[11px]"):
                pass


@protected_router.get("/", name="index")
async def index(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> None:
    org_count = (
        await session.scalar(
            select(func.count())
            .select_from(Organization)
            .where(Organization.deleted_at.is_(None))
        )
        or 0
    )
    review_count = (
        await session.scalar(
            select(func.count())
            .select_from(Organization)
            .where(
                Organization.deleted_at.is_(None),
                Organization.status == OrganizationStatus.REVIEW,
            )
        )
        or 0
    )
    user_count = (
        await session.scalar(
            select(func.count()).select_from(User).where(User.deleted_at.is_(None))
        )
        or 0
    )
    order_count = (
        await session.scalar(
            select(func.count()).select_from(Order).where(Order.deleted_at.is_(None))
        )
        or 0
    )
    payout_count = (
        await session.scalar(
            select(func.count()).select_from(Payout).where(Payout.deleted_at.is_(None))
        )
        or 0
    )

    recent_orgs = (
        await session.scalars(
            select(Organization)
            .where(Organization.deleted_at.is_(None))
            .order_by(Organization.created_at.desc())
            .limit(5)
        )
    ).all()
    recent_orders = (
        await session.scalars(
            select(Order)
            .options(joinedload(Order.customer), joinedload(Order.organization))
            .where(Order.deleted_at.is_(None))
            .order_by(Order.created_at.desc())
            .limit(5)
        )
    ).all()

    with layout(request, [], "index"):
        with tag.div(classes="flex flex-col gap-8"):
            with tag.div(classes="flex items-center justify-between"):
                with tag.h1(classes="text-2xl font-medium tracking-tight"):
                    text("Backoffice Dashboard")

            # Top 3-column Seller-Dashboard style Overview grid
            with tag.div(classes="grid grid-cols-1 gap-4 md:grid-cols-3"):
                # Card 1: Organizations
                with tag.div(
                    classes="rounded-2xl border border-base-200 bg-base-100 p-5 flex flex-col gap-4"
                ):
                    _overview_card_header(
                        "Organizations", str(request.url_for("organizations:list"))
                    )
                    with tag.div(classes="flex items-baseline gap-2.5"):
                        with tag.span(
                            classes="text-3xl font-normal tracking-tight tabular-nums"
                        ):
                            text(str(org_count))
                        with tag.span(classes="text-xs text-base-content/50"):
                            text(f"{review_count} in review")
                    with tag.div(classes="flex flex-col divide-y divide-base-200"):
                        if not recent_orgs:
                            with tag.span(classes="py-2 text-xs text-base-content/50"):
                                text("No organizations yet")
                        for org in recent_orgs:
                            with tag.a(
                                href=str(
                                    request.url_for(
                                        "organizations:detail", organization_id=org.id
                                    )
                                ),
                                classes="flex items-center justify-between py-2 text-xs hover:text-base-content text-base-content/80 transition-colors",
                            ):
                                with tag.span(
                                    classes="font-medium truncate max-w-[160px]"
                                ):
                                    text(org.name)
                                with status_badge(org.status):
                                    pass

                # Card 2: Recent Orders
                with tag.div(
                    classes="rounded-2xl border border-base-200 bg-base-100 p-5 flex flex-col gap-4"
                ):
                    _overview_card_header("Orders", str(request.url_for("orders:list")))
                    with tag.div(classes="flex items-baseline gap-2.5"):
                        with tag.span(
                            classes="text-3xl font-normal tracking-tight tabular-nums"
                        ):
                            text(str(order_count))
                        with tag.span(classes="text-xs text-base-content/50"):
                            text("total orders")
                    with tag.div(classes="flex flex-col divide-y divide-base-200"):
                        if not recent_orders:
                            with tag.span(classes="py-2 text-xs text-base-content/50"):
                                text("No orders yet")
                        for order in recent_orders:
                            with tag.a(
                                href=str(request.url_for("orders:get", id=order.id)),
                                classes="flex items-center justify-between py-2 text-xs hover:text-base-content text-base-content/80 transition-colors",
                            ):
                                with tag.span(classes="truncate max-w-[160px]"):
                                    text(
                                        (
                                            order.customer.email
                                            if order.customer
                                            else None
                                        )
                                        or str(order.id)
                                    )
                                with tag.span(classes="font-mono text-base-content/60"):
                                    text(
                                        formatters.currency(
                                            order.net_amount, order.currency
                                        )
                                    )

                # Card 3: Users & Payouts Summary
                with tag.div(
                    classes="rounded-2xl border border-base-200 bg-base-100 p-5 flex flex-col justify-between gap-4"
                ):
                    with tag.div(classes="flex flex-col gap-4"):
                        _overview_card_header(
                            "Users", str(request.url_for("users:list"))
                        )
                        with tag.div(classes="flex items-baseline gap-2.5"):
                            with tag.span(
                                classes="text-3xl font-normal tracking-tight tabular-nums"
                            ):
                                text(str(user_count))
                            with tag.span(classes="text-xs text-base-content/50"):
                                text("registered accounts")
                    with tag.div(
                        classes="border-t border-base-200 pt-4 flex items-center justify-between"
                    ):
                        with tag.div(classes="flex flex-col gap-0.5"):
                            with tag.span(classes="text-xs text-base-content/50"):
                                text("Payouts")
                            with tag.span(classes="text-lg font-normal tabular-nums"):
                                text(str(payout_count))
                        with tag.a(
                            href=str(request.url_for("payouts:list")),
                            classes="btn btn-secondary btn-sm",
                        ):
                            text("Manage Payouts")


app.include_router(protected_router)

__all__ = ["app"]
