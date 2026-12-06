"""T053 [US6] Testes de contrato das notificações (contracts/notifications.md, RF37, D-06).

O dispatch chega agora pelo barramento AMQP: o contrato do disparo é exercido
diretamente em `dispatcher.apply_dispatch` (o handler do consumer).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from services.notifications.app.core import deps as notif_deps  # noqa: E402
from services.notifications.app.core import dispatcher  # noqa: E402
from services.notifications.app.core.preferences import sync_profile
from services.notifications.app.main import create_test_app as notifications_factory  # noqa: E402
from shared.errors import ApiError  # noqa: E402
from shared.security import create_access_token  # noqa: E402


def headers_for(user_id: str) -> dict:
    token, _ = create_access_token(user_id, "tourist")
    return {"Authorization": f"Bearer {token}"}


pytestmark = pytest.mark.usefixtures("notification_audience")

@pytest.fixture
def client(db_session):
    app = notifications_factory()
    app.dependency_overrides[notif_deps.get_db] = lambda: db_session
    return TestClient(app)


def test_subscription_lists_synced_interests(client, db_session):
    headers = headers_for("user-1")

    resp = client.put("/api/v1/subscriptions", json={"category_ids": ["cat-cultura", "cat-natureza"]}, headers=headers)
    assert resp.status_code == 405, resp.text
    sync_profile(db_session, {"user_id": "user-1", "version": 0, "category_ids": ["cat-cultura", "cat-natureza"]})
    assert client.get("/api/v1/subscriptions", headers=headers).json()["category_ids"] == [
        "cat-cultura",
        "cat-natureza",
    ]

    # substitui inscrições (PUT, RF37)
    sync_profile(db_session, {"user_id": "user-1", "version": 1, "category_ids": ["cat-gastronomia"]})
    assert client.get("/api/v1/subscriptions", headers=headers).json()["category_ids"] == ["cat-gastronomia"]


def test_dispatch_notifies_only_subscribers(client, db_session):
    sync_profile(db_session, {"user_id": "user-1", "version": 0, "category_ids": ["cat-cultura"]})
    sync_profile(db_session, {"user_id": "user-2", "version": 0, "category_ids": ["cat-natureza"]})

    result = dispatcher.apply_dispatch(
        db_session,
        {
            "kind": "new_event",
            "source_id": "evt-1",
            "category_id": "cat-cultura",
            "title": "Festival de Verão",
            "body": "Novo evento no Teatro Amazonas",
            "payload": {"event_id": "evt-1"},
        },
    )
    assert result == {"notified": 1}  # SC-008: só o inscrito recebe

    inbox = client.get("/api/v1/notifications", headers=headers_for("user-1")).json()["items"]
    assert len(inbox) == 1
    assert inbox[0]["title"] == "Festival de Verão"
    assert inbox[0]["kind"] == "new_event"
    assert client.get("/api/v1/notifications", headers=headers_for("user-2")).json()["items"] == []


def test_dispatch_without_subscribers_is_noop(db_session):
    result = dispatcher.apply_dispatch(
        db_session,
        {"kind": "new_spot", "source_id": "s1", "category_id": "cat-x", "title": "T", "body": "B"},
    )
    assert result == {"notified": 0}


def test_dispatch_invalid_kind_is_rejected(db_session):
    with pytest.raises(ApiError) as exc_info:
        dispatcher.apply_dispatch(
            db_session,
            {"kind": "kind_fake", "source_id": "s-1", "category_id": "cat-x", "title": "T"},
        )
    assert exc_info.value.status_code == 422


def test_dispatch_retry_is_idempotent(client, db_session):
    sync_profile(db_session, {"user_id": "user-1", "version": 0, "category_ids": ["cat-cultura"]})

    dispatch = {"kind": "new_event", "source_id": "evt-9", "category_id": "cat-cultura", "title": "T", "body": "B"}
    first = dispatcher.apply_dispatch(db_session, dispatch)
    second = dispatcher.apply_dispatch(db_session, dispatch)  # redelivery do broker
    assert first == {"notified": 1}
    assert second == {"notified": 0}  # idempotente por (kind, source_id) (D-05)


def test_dispatch_direct_user_notification(client, db_session):
    """user_ids diretos: conclusão de rota no gamification (RF35) sem categoria."""
    result = dispatcher.apply_dispatch(
        db_session,
        {
            "kind": "route_completed",
            "source_id": "r-1",
            "user_ids": ["user-9"],
            "title": "Rota concluída",
            "body": "Rota concluída",
        },
    )
    assert result == {"notified": 1}
    inbox = client.get("/api/v1/notifications", headers=headers_for("user-9")).json()["items"]
    assert len(inbox) == 1


def test_mark_notification_read(client, db_session):
    sync_profile(db_session, {"user_id": "user-1", "version": 0, "category_ids": ["cat-cultura"]})
    dispatcher.apply_dispatch(
        db_session,
        {"kind": "new_route", "source_id": "r-1", "category_id": "cat-cultura", "title": "Nova rota", "body": "B"},
    )
    notif_id = client.get("/api/v1/notifications", headers=headers_for("user-1")).json()["items"][0]["id"]

    resp = client.patch(f"/api/v1/notifications/{notif_id}/read", headers=headers_for("user-1"))
    assert resp.status_code == 200
    assert resp.json()["read_at"] is not None

    # outro usuário não pode marcar a notificação alheia (D-06)
    resp = client.patch(f"/api/v1/notifications/{notif_id}/read", headers=headers_for("intruder"))
    assert resp.status_code == 404
