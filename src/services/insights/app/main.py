"""App FastAPI do serviço insights (T011)."""

from fastapi import FastAPI

from services.insights.app.api import dashboard, panel_dashboard
from services.insights.app.core import projections
from shared.app import create_app
from shared.messaging import ConsumerSpec


def create_test_app() -> FastAPI:
    """App completo para testes de contrato (dependências sobrescritáveis)."""
    return create_app(
        "insights",
        routers=[dashboard.router, panel_dashboard.router],
        consumers=[
            ConsumerSpec(
                service="insights", routing_key="visit.validated",
                handler=projections.visit, transactional=True,
            ),
            ConsumerSpec(
                service="insights", routing_key="tourist.login",
                handler=projections.login, transactional=True,
            ),
            ConsumerSpec(
                service="insights", routing_key="access.registered",
                handler=projections.access, transactional=True,
            ),
            ConsumerSpec("insights", "tourist.profile.changed", projections.profile, transactional=True),
            ConsumerSpec("insights", "guarana.credited", projections.credit, transactional=True),
            ConsumerSpec("insights", "guarana.debited", projections.debit, transactional=True),
            ConsumerSpec("insights", "coupon.redeemed", projections.coupon_redeemed, transactional=True),
            ConsumerSpec("insights", "coupon.validated", projections.coupon_validated, transactional=True),
        ],
    )


app = create_test_app()
