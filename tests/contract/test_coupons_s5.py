from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from services.benefits.app.api.coupons import get_panel_lookup
from services.benefits.app.api.partners import get_db
from services.benefits.app.main import app
from services.benefits.app.models import Coupon, LedgerEntry, Partner, PartnerAuditLog, Redemption
from shared.security import create_access_token


def headers(role="tourist", user="tourist", key=None):
    token, _ = create_access_token(user, role)
    return {"Authorization": f"Bearer {token}", **({"Idempotency-Key": key} if key else {})}


@pytest.fixture
def client(db_session):
    db_session.add(Partner(id="partner", name="Partner", cnpj="11222333000181", contact="contato"))
    db_session.add(LedgerEntry(id=str(uuid4()), tourist_id="tourist", amount=10, source_type="visit",
                               source_id="visit", occurred_at=datetime.now(UTC)))
    db_session.commit()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_panel_lookup] = lambda: lambda user: {
        "id": user, "role": "admin" if user == "admin" else "supplier", "partner_id": "partner", "is_active": True,
    }
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.clear()


def create(client, **kwargs):
    result = client.post("/api/v1/coupons", headers=headers("admin", "admin"), json={
        "partner_id": "partner", "title": "Cupom", "benefit": "Benefício", "conditions": "Original",
        "cost": 3, "availability": 1, **kwargs,
    })
    assert result.status_code == 201, result.text
    return result.json()["id"]


def redeem(client, coupon, key="operation", user="tourist"):
    return client.post(f"/api/v1/coupons/{coupon}/redemptions", headers=headers(user=user, key=key))


def test_atomic_redemption_snapshot_and_retry(client, db_session, events):
    coupon = create(client)
    issued = redeem(client, coupon)
    assert issued.status_code == 201, issued.text
    body = issued.json()
    assert body["cost"] == 3 and body["balance_after"] == 7 and "<svg" in body["qr_svg"]
    assert len(body["code"]) == 32 and body["code"].isalnum()
    client.patch(f"/api/v1/coupons/{coupon}", headers=headers("admin"), json={
        "cost": 9, "conditions": "Editado", "is_active": False,
    }).raise_for_status()
    retry = redeem(client, coupon)
    assert retry.status_code == 200 and retry.json() == body
    assert redeem(client, coupon, "another").status_code == 409
    another = create(client)
    assert redeem(client, another).status_code == 409
    assert client.get("/api/v1/me/balance", headers=headers()).json()["balance"] == 7
    assert client.get("/api/v1/me/coupons", headers=headers()).json()["items"] == [body]
    assert client.get("/api/v1/me/coupons", headers=headers(user="other")).json()["items"] == []
    assert body["snapshot"]["conditions"] == "Original"
    assert db_session.scalar(select(func.count()).select_from(Redemption)) == 1
    assert db_session.get(Coupon, coupon).availability == 0
    assert [e["type"] for e in events] == ["guarana.debited", "coupon.redeemed"]


@pytest.mark.parametrize("fields", [{"cost": 0}, {"cost": True}, {"cost": 1.5}, {"availability": 0},
                                    {"conditions": " "}, {"title": ""}, {"partner_id": "missing"}])
def test_invalid_catalog_input(client, fields):
    response = client.post("/api/v1/coupons", headers=headers("admin"), json={
        "partner_id": "partner", "title": "Cupom", "benefit": "Benefício", "conditions": "Original",
        "cost": 3, "availability": 1, **fields,
    })
    assert response.status_code in (404, 422)


def test_rejections_do_not_debit(client, db_session):
    expensive = create(client, cost=11)
    assert redeem(client, expensive).status_code == 409
    inactive = create(client)
    client.delete(f"/api/v1/coupons/{inactive}", headers=headers("admin")).raise_for_status()
    assert redeem(client, inactive).status_code == 409
    sold = create(client)
    assert redeem(client, sold).status_code == 201
    assert redeem(client, sold, user="other").status_code == 409
    assert client.get("/api/v1/me/balance", headers=headers()).json()["balance"] == 7
    items = client.get("/api/v1/coupons", headers=headers()).json()["items"]
    assert inactive not in [item["id"] for item in items]
    exhausted = next(item for item in items if item["id"] == sold)
    assert exhausted["already_redeemed"] and not exhausted["redeemable"]
    assert db_session.scalar(select(func.count()).select_from(Redemption)) == 1


def test_rbac_and_required_idempotency(client):
    coupon = create(client)
    for role in ("admin", "supplier"):
        assert client.post(f"/api/v1/coupons/{coupon}/redemptions",
                           headers=headers(role, key="x")).status_code == 403
        assert client.get("/api/v1/me/coupons", headers=headers(role)).status_code == 403
    assert client.get("/api/v1/coupons", headers=headers("supplier")).status_code == 403
    assert client.get("/api/v1/admin/coupons", headers=headers()).status_code == 403
    assert client.delete(f"/api/v1/coupons/{coupon}", headers=headers()).status_code == 403
    assert client.post(f"/api/v1/coupons/{coupon}/redemptions", headers=headers()).status_code == 422


def test_outbox_failure_rolls_back_entire_transaction(client, db_session, monkeypatch):
    coupon = create(client)

    def fail(*args):
        raise RuntimeError("outbox unavailable")

    monkeypatch.setattr("services.benefits.app.use_cases.coupons.enqueue", fail)
    assert redeem(client, coupon).status_code == 500
    db_session.rollback()  # Request-scoped production Session closes/rolls back automatically.
    assert db_session.get(Coupon, coupon).availability == 1
    assert db_session.scalar(select(func.count()).select_from(Redemption)) == 0
    assert db_session.scalar(select(func.sum(LedgerEntry.amount))) == 10
    assert db_session.scalar(select(func.count()).select_from(PartnerAuditLog)
                             .where(PartnerAuditLog.action == "redeem_coupon")) == 0


def test_openapi_contract(client):
    schema = app.openapi()
    assert "/api/v1/coupons/{coupon_id}/redemptions" in schema["paths"]
    assert not any("internal" in path or "prizes" in path for path in schema["paths"])
    assert "qr_svg" in schema["components"]["schemas"]["RedemptionView"]["properties"]


def test_validation_current_link_and_d04(client, db_session, events):
    coupon = create(client)
    issued = redeem(client, coupon).json()
    url, body = "/api/v1/coupon-validations", {"code": issued["code"].lower()}
    assert client.post(url, headers=headers(), json=body).status_code == 403
    assert client.post(url, headers=headers("supplier", "supplier"),
                       json={**body, "partner_id": "partner"}).status_code == 422
    for changes in ({"partner_id": "other"}, {"is_active": False}, {"role": "tourist"}):
        app.dependency_overrides[get_panel_lookup] = lambda changes=changes: lambda user: {
            "id": user, "role": "supplier", "partner_id": "partner", "is_active": True, **changes,
        }
        assert client.post(url, headers=headers("supplier", "supplier"), json=body).status_code == 403
    app.dependency_overrides[get_panel_lookup] = lambda: lambda user: {
        "id": user, "role": "admin" if user == "admin" else "supplier",
        "partner_id": "partner", "is_active": True,
    }
    client.delete(f"/api/v1/coupons/{coupon}", headers=headers("admin")).raise_for_status()
    client.delete("/api/v1/partners/partner", headers=headers("admin")).raise_for_status()
    assert client.post(url, headers=headers("supplier", "supplier"), json=body).status_code == 403
    result = client.post(url, headers=headers("admin", "admin"), json=body)
    assert result.status_code == 200, result.text
    assert result.json()["validated_by"] == "admin"
    assert client.post(url, headers=headers("admin", "admin"), json=body).status_code == 409
    mine = client.get("/api/v1/me/coupons", headers=headers()).json()["items"][0]
    assert mine["status"] == "used" and mine["used_at"]
    assert [e["type"] for e in events].count("coupon.validated") == 1
    assert db_session.scalar(select(func.count()).select_from(PartnerAuditLog)
                             .where(PartnerAuditLog.action == "validate_coupon")) == 1


def test_supplier_can_use_disabled_coupon_and_auth_failure_is_closed(client):
    from shared.errors import ApiError

    coupon = create(client)
    code = redeem(client, coupon).json()["code"]
    client.delete(f"/api/v1/coupons/{coupon}", headers=headers("admin")).raise_for_status()

    def unavailable(user):
        raise ApiError("dependency_unavailable", "Auth indisponível", 503)

    app.dependency_overrides[get_panel_lookup] = lambda: unavailable
    assert client.post("/api/v1/coupon-validations", headers=headers("supplier", "supplier"),
                       json={"code": code}).status_code == 503
    app.dependency_overrides[get_panel_lookup] = lambda: lambda user: {
        "id": user, "role": "supplier", "partner_id": "partner", "is_active": True,
    }
    assert client.post("/api/v1/coupon-validations", headers=headers("supplier", "supplier"),
                       json={"code": "invalid"}).status_code == 404
    assert client.post("/api/v1/coupon-validations", headers=headers("supplier", "supplier"),
                       json={"code": code}).status_code == 200
