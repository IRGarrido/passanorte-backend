from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from services.insights.app.core import projections
from services.insights.app.core.deps import get_db as insights_db
from services.insights.app.main import create_test_app as insights_app
from services.notifications.app.core import dispatcher
from services.notifications.app.core.deps import get_db
from services.notifications.app.core.preferences import sync_profile
from services.notifications.app.core.provider import FCM, PushResult
from services.notifications.app.core.push_worker import deliver_one
from services.notifications.app.main import create_test_app
from services.notifications.app.models.notification import Notification
from services.notifications.app.models.push import Device, PushDelivery
from shared.security import create_access_token


def headers(user="u", role="tourist"):
    token, _ = create_access_token(user, role)
    return {"Authorization": "Bearer " + token}


@pytest.fixture
def push(db_session, notification_audience):
    app = create_test_app()
    app.dependency_overrides[get_db] = lambda: db_session
    client = TestClient(app)
    sync_profile(db_session, {"user_id": "u", "version": 1, "category_ids": ["a", "b"]})
    registered = client.post("/api/v1/devices", headers=headers(), json={"token": "secret-device-token"})
    assert registered.status_code == 201
    yield client


def dispatch(db, source="s"):
    return dispatcher.apply_dispatch(db, {"kind": "new_spot", "source_id": source, "title": "New point",
                                          "category_ids": ["a", "b"]})


def test_push_dedup_token_privacy_and_success(push, db_session):
    assert dispatch(db_session) == {"notified": 1}
    assert dispatch(db_session) == {"notified": 0}
    assert db_session.scalar(select(func.count()).select_from(PushDelivery)) == 1
    device = db_session.scalar(select(Device))
    assert "secret-device-token" not in device.token_encrypted
    assert "token" not in push.get("/api/v1/devices", headers=headers()).text
    calls = []

    def send(token, notification):
        calls.append((token, notification.id))
        return PushResult("sent", message_id="projects/test/messages/message")

    assert deliver_one(db_session, SimpleNamespace(send=send))
    db_session.flush()
    assert not deliver_one(db_session, SimpleNamespace(send=send))
    assert len(calls) == 1 and calls[0][0] == "secret-device-token"
    assert db_session.scalar(select(PushDelivery)).status == "sent"


@pytest.mark.parametrize("reason", ["opt_out", "interests", "token_expired", "device_removed"])
def test_pending_delivery_rechecks_eligibility(push, db_session, reason):
    dispatch(db_session)
    if reason == "opt_out":
        push.put("/api/v1/notification-preferences", headers=headers(), json={"enabled": False}).raise_for_status()
    elif reason == "interests":
        sync_profile(db_session, {"user_id": "u", "version": 2, "category_ids": []})
    else:
        device = db_session.scalar(select(Device))
        if reason == "token_expired":
            device.updated_at = datetime.now(UTC) - timedelta(days=91)
        else:
            push.delete(f"/api/v1/devices/{device.id}", headers=headers()).raise_for_status()
    provider = SimpleNamespace(send=lambda *_: pytest.fail("Ineligible user received push"))
    deliver_one(db_session, provider)
    assert db_session.scalar(select(PushDelivery)).status == "skipped"


def test_push_retry_backoff_dead_letter_and_audited_replay(push, db_session):
    dispatch(db_session)
    provider = SimpleNamespace(send=lambda *_: PushResult("retry", "timeout", retry_after=900))
    for attempt in range(5):
        assert deliver_one(db_session, provider)
        delivery = db_session.scalar(select(PushDelivery))
        assert delivery.attempts == attempt + 1
        if attempt < 4:
            assert delivery.status == "retry"
            assert delivery.available_at > datetime.now(UTC) + timedelta(seconds=899)
            delivery.available_at = datetime.now(UTC) - timedelta(seconds=1)
            db_session.flush()
    assert delivery.status == "dead"
    assert push.get("/api/v1/admin/push/dead-letters", headers=headers()).status_code == 403
    response = push.post(f"/api/v1/admin/push/dead-letters/{delivery.id}/retry", headers=headers("admin", "admin"))
    assert response.status_code == 200
    assert deliver_one(db_session, SimpleNamespace(send=lambda *_: PushResult("sent", message_id="ok")))


def test_invalid_token_and_out_of_order_profile(push, db_session):
    sync_profile(db_session, {"user_id": "u", "version": 0, "category_ids": []})
    assert dispatch(db_session) == {"notified": 1}
    deliver_one(db_session, SimpleNamespace(send=lambda *_: PushResult("invalid_token", "UNREGISTERED")))
    assert not db_session.scalar(select(Device)).active
    assert db_session.scalar(select(Device)).token_encrypted == ""
    assert db_session.scalar(select(PushDelivery)).status == "dead"
    assert db_session.scalar(select(func.count()).select_from(Notification)) == 1


@pytest.mark.parametrize("code,body,status", [
    (200, {"name": "projects/p/messages/m"}, "sent"),
    (404, {"error": {"details": [{"errorCode": "UNREGISTERED"}]}}, "invalid_token"),
    (429, {"error": {}}, "retry"), (503, {"error": {}}, "retry"),
    (400, {"error": {"status": "INVALID_ARGUMENT"}}, "dead"),
])
def test_fcm_http_v1_contract(code, body, status):
    import time

    def handle(request):
        import json
        payload = json.loads(request.content)
        assert request.url.path == "/v1/projects/p/messages:send"
        assert payload["message"]["data"]["notification_id"] == "n"
        assert payload["message"]["token"] == "token"
        return httpx.Response(code, json=body, headers={"retry-after": "120"})

    provider = FCM({"project_id": "p", "client_email": "test@example.com", "private_key": "test"},
                   httpx.Client(transport=httpx.MockTransport(handle)))
    provider.access_token, provider.expires_at = "access", time.time() + 3000
    result = provider.send("token", SimpleNamespace(id="n", kind="new_spot", source_id="s", title="T", body="B"))
    assert result.status == status
    if status == "retry":
        assert result.retry_after == 120


def test_analytics_distinct_people_replay_original_period_and_rbac(db_session):
    now = datetime.now(UTC)
    for user, country, interests in (("u", "BR", ["a", "b"]), ("v", "PT", ["a"])):
        projections.profile(db_session, {"user_id": user, "country_of_origin": country, "category_ids": interests,
                                         "version": 1, "registered_at": now.isoformat()})
    for i, user in enumerate(("u", "u", "v")):
        payload = {"user_id": user, "visit_id": f"v{i}", "tourist_spot_id": f"s{i}", "occurred_at": now.isoformat(),
                   "latitude": -3.1, "longitude": -60}
        projections.visit(db_session, payload)
        projections.visit(db_session, payload)
    for _ in range(2):
        projections.login(db_session, {"user_id": "u", "occurred_at": now.isoformat()})
        projections.credit(db_session, {"ledger_id": "credit", "user_id": "u", "amount": 4,
                                         "occurred_at": now.isoformat()})
        projections.debit(db_session, {"redemption_id": "r", "user_id": "u", "amount": 3,
                                        "occurred_at": (now - timedelta(days=40)).isoformat()})
    app = insights_app()
    app.dependency_overrides[insights_db] = lambda: db_session
    client, admin = TestClient(app), headers("admin", "admin")
    totals = client.get("/api/v1/dashboard/summary?period=day", headers=admin).json()
    assert [totals[k] for k in ("registered_tourists", "tourist_logins", "validated_visits",
                                "guarana_credited", "guarana_spent")] == [2, 1, 3, 4, 0]
    assert client.get("/api/v1/dashboard/summary?period=all", headers=admin).json()["guarana_spent"] == 3
    countries = client.get("/api/v1/distributions/country-of-origin", headers=admin).json()
    assert countries["tourists"] == 2 and sum(row["share"] for row in countries["items"]) == 1
    interests = client.get("/api/v1/distributions/interests", headers=admin).json()
    assert sum(row["share"] for row in interests["items"]) == 1.5
    rank = client.get("/api/v1/rankings/tourist-spots", headers=admin).json()["items"]
    assert [row["tourist_spot_id"] for row in rank] == ["s0", "s1", "s2"]
    assert client.get("/api/v1/dashboard/summary", headers=headers()).status_code == 403
    assert client.get("/api/v1/heatmap?period=custom&from=bad&to=bad", headers=admin).status_code == 422
    assert client.get("/api/v1/heatmap?period=custom&from=2026-02-01&to=2026-01-01", headers=admin).status_code == 422
