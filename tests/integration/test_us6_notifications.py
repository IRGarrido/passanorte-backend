"""T057 [US6] Integração: gatilhos de dispatch (quickstart S6).

Catalog cria ponto/evento → inscritos na categoria recebem notificação;
gamification conclui rota → turista recebe código por notificação.
O barramento AMQP é simulado: `events` captura as publicações e `replay`
entrega-as ao handler do notifications ("fast-forward do broker").
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from services.auth.app.core import deps as auth_deps  # noqa: E402
from services.auth.app.main import create_test_app as auth_factory  # noqa: E402
from services.catalog.app.core import deps as catalog_deps  # noqa: E402
from services.catalog.app.main import create_test_app as catalog_factory  # noqa: E402
from services.catalog.app.models.spot import Category
from services.notifications.app.core import deps as notif_deps  # noqa: E402
from services.notifications.app.main import create_test_app as notif_factory  # noqa: E402
from shared.security import create_access_token  # noqa: E402

pytestmark = pytest.mark.usefixtures("notification_audience")

@pytest.fixture
def services(db_session, replay):
    apps = {}
    for name, factory, deps_mod in [
        ("auth", auth_factory, auth_deps),
        ("catalog", catalog_factory, catalog_deps),
        ("notifications", notif_factory, notif_deps),
    ]:
        app = factory()
        app.dependency_overrides[deps_mod.get_db] = lambda: db_session
        apps[name] = TestClient(app)

    def auth_headers(user_id, role="tourist"):
        token, _ = create_access_token(user_id, role)
        return {"Authorization": f"Bearer {token}"}

    return apps, auth_headers


def test_us6_notification_flow(services, replay, db_session):
    apps, auth_headers = services
    catalog, notif = apps["catalog"], apps["notifications"]
    admin = auth_headers("admin-1", "admin")
    db_session.add(Category(id="cat-cultura", name="Cultura"))
    db_session.commit()

    from services.notifications.app.core.preferences import sync_profile

    # 1. turistas se inscrevem em interesses (RF37)
    sync_profile(db_session, {"user_id": "user-1", "version": 0, "category_ids": ["cat-cultura"]})
    sync_profile(db_session, {"user_id": "user-2", "version": 0, "category_ids": ["cat-natureza"]})

    # 2. catalog cadastra ponto na categoria → inscrito recebe, não-inscrito não (SC-008)
    resp = catalog.post(
        "/api/v1/tourist-spots",
        headers=admin,
        json={"name": "Teatro Amazonas", "description": "Teatro histórico", "latitude": -3.4704,
              "longitude": -60.0238, "address": "Manaus", "category_ids": ["cat-cultura"]},
    )
    assert resp.status_code == 201, resp.text
    spot_id = resp.json()["id"]

    # evento `notification.dispatch` (new_spot) publicado e consumido
    replay("notifications", db_session)
    inbox_1 = notif.get("/api/v1/notifications", headers=auth_headers("user-1")).json()["items"]
    assert len(inbox_1) == 1
    assert inbox_1[0]["kind"] == "new_spot"
    assert notif.get("/api/v1/notifications", headers=auth_headers("user-2")).json()["items"] == []

    # 3. catalog cadastra evento no ponto → nova notificação (RF37)
    resp = catalog.post(
        "/api/v1/events",
        headers=admin,
        json={"tourist_spot_id": spot_id, "title": "Festival", "description": "d",
              "starts_at": "2036-10-01T20:00:00",
              "ends_at": "2036-10-01T22:00:00", "ticket_price": 25.0},
    )
    assert resp.status_code == 201, resp.text
    replay("notifications", db_session)
    inbox_1 = notif.get("/api/v1/notifications", headers=auth_headers("user-1")).json()["items"]
    assert len(inbox_1) == 2
    assert inbox_1[0]["kind"] == "new_event"  # ordenado por created_at desc

    # 4. marca como lida (D-06)
    resp = notif.patch(f"/api/v1/notifications/{inbox_1[0]['id']}/read", headers=auth_headers("user-1"))
    assert resp.status_code == 200
    assert resp.json()["read_at"] is not None


def test_gamification_completion_notifies_tourist(db_session, replay):
    from services.gamification.app.core.rewards import complete_if_ready
    from services.gamification.app.models.enrollment import RouteEnrollment
    from shared.internal_client import RouteSnapshot

    notif_app = notif_factory()
    notif_app.dependency_overrides[notif_deps.get_db] = lambda: db_session
    notif = TestClient(notif_app)
    enrollment = RouteEnrollment(user_id="user-1", route_id="r-1")
    db_session.add(enrollment)
    db_session.flush()
    route = RouteSnapshot(id="r-1", name="Rota", is_active=True, reward_amount=4, points=["a", "b"])
    complete_if_ready(db_session, enrollment, route, {"a", "b"})
    db_session.commit()

    replay("notifications", db_session)

    token, _ = create_access_token("user-1", "tourist")
    inbox = notif.get(
        "/api/v1/notifications", headers={"Authorization": f"Bearer {token}"}
    ).json()["items"]
    assert len(inbox) == 1
    assert inbox[0]["kind"] == "route_completed"
    assert "r-1" in inbox[0]["payload"]
    assert "redeem_code" not in inbox[0]["payload"]
