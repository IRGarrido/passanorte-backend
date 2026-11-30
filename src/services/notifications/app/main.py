"""App FastAPI do serviço notifications (T011)."""

from fastapi import FastAPI

from services.notifications.app.api import notifications, push
from services.notifications.app.core import dispatcher
from services.notifications.app.core.preferences import sync_profile
from services.notifications.app.core.push_worker import worker_factory
from shared.app import create_app
from shared.messaging import ConsumerSpec


def create_test_app() -> FastAPI:
    """App completo para testes de contrato (dependências sobrescritáveis)."""
    return create_app(
        "notifications",
        routers=[notifications.router, push.router], workers=[worker_factory],
        consumers=[
            ConsumerSpec("notifications", "tourist.profile.changed", sync_profile, transactional=True),
            ConsumerSpec(
                service="notifications", routing_key="notification.dispatch",
                handler=dispatcher.apply_dispatch, transactional=True,
            ),
        ],
    )


app = create_test_app()
