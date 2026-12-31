"""FastAPI application factory."""

# Release 1 (Commercial & Capacity Control Plane). CD deploy (OIDC immutable-ID sub fix).
from fastapi import FastAPI

from neocloud.core.config import get_settings
from neocloud.core.logging import configure_logging, get_logger
from neocloud.core.middleware import CorrelationIdMiddleware

logger = get_logger(__name__)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="NeoCloud GPU Control Platform - Release 1 (Commercial & Capacity Control Plane)",
    )

    app.add_middleware(CorrelationIdMiddleware)

    if settings.email_sync_enabled:
        import asyncio
        from contextlib import asynccontextmanager

        from neocloud.domains.emailsync.service import run_forever

        @asynccontextmanager
        async def lifespan(_app: FastAPI):
            task = asyncio.create_task(run_forever(settings))
            try:
                yield
            finally:
                task.cancel()

        app.router.lifespan_context = lifespan

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "env": settings.app_env}

    _register_routers(app, settings.api_v1_prefix)

    logger.info("app_initialized", env=settings.app_env)
    return app


def _register_routers(app: FastAPI, prefix: str) -> None:
    """Register domain routers. Imported lazily to avoid heavy import at module load."""
    from neocloud.domains.admin.router import router as admin_router
    from neocloud.domains.capacity.availability import router as capacity_availability_router
    from neocloud.domains.capacity.orders import router as capacity_orders_router
    from neocloud.domains.capacity.router import router as capacity_router
    from neocloud.domains.catalog.ratecard import router as ratecard_router
    from neocloud.domains.catalog.router import router as catalog_router
    from neocloud.domains.contracts.router import router as contracts_router
    from neocloud.domains.customers.router import router as customers_router
    from neocloud.domains.deployments.router import router as deployments_router
    from neocloud.domains.dashboards.router import router as dashboards_router
    from neocloud.domains.directory.router import router as directory_router
    from neocloud.domains.documents.router import router as documents_router
    from neocloud.domains.drive.router import router as drive_router
    from neocloud.domains.economics.router import router as economics_router
    from neocloud.domains.emailsync.router import router as emailsync_router
    from neocloud.domains.esign.router import public_router as esign_public_router
    from neocloud.domains.esign.router import router as esign_router
    from neocloud.domains.intake.router import public_router as intake_public_router
    from neocloud.domains.intake.router import router as intake_router
    from neocloud.domains.inventory.router import router as inventory_router
    from neocloud.domains.leads.referral_public import public_router as referral_public_router
    from neocloud.domains.leads.router import router as leads_router
    from neocloud.domains.reservations.router import router as reservations_router
    from neocloud.domains.sales.router import router as sales_router
    from neocloud.domains.suppliers.router import router as suppliers_router

    for r in (
        customers_router,
        catalog_router,
        ratecard_router,
        inventory_router,
        capacity_router,
        capacity_availability_router,
        capacity_orders_router,
        deployments_router,
        suppliers_router,
        sales_router,
        contracts_router,
        reservations_router,
        documents_router,
        dashboards_router,
        directory_router,
        economics_router,
        leads_router,
        emailsync_router,
        esign_router,
        esign_public_router,
        drive_router,
        intake_router,
        intake_public_router,
        referral_public_router,
        admin_router,
    ):
        app.include_router(r, prefix=prefix)


app = create_app()
