"""All workshop endpoints, under /workshop."""

from fastapi import APIRouter

from app.workshop.routers import (
    attendance,
    campaigns,
    chemicals,
    deviations,
    economy,
    integration,
    locations,
    lots,
    parts,
    purchasing,
    reconciliations,
    refill,
    registry,
    reports,
    service_templates,
    setup_import,
    staff_messages,
    stock,
    stock_counts,
    work_orders,
)


router = APIRouter(prefix="/workshop", tags=["Workshop"])

for module in (
    work_orders, parts, lots, stock, locations, reconciliations, stock_counts, registry, reports, integration,
    purchasing, refill, setup_import, campaigns, attendance,
    staff_messages, deviations, service_templates, economy, chemicals,
):
    router.include_router(module.router)
