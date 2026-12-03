"""Contrato dos adaptadores do painel web (SPE-01..07 — integração painel).

Cobertura: sessão do painel (auth/login, auth/refresh, auth/logout,
auth/me), gestão de funcionários (/employees), catálogo de interesses,
pontos/eventos/rotas no formato do painel (camelCase + ids numéricos) e
validação/concessão de brindes (/gamification/redemptions*).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from services.auth.app.core import deps as auth_deps  # noqa: E402
from services.auth.app.main import create_test_app as auth_factory  # noqa: E402
from services.auth.app.models.user import User, UserRole  # noqa: E402
from services.catalog.app.core import deps as catalog_deps  # noqa: E402
from services.catalog.app.main import create_test_app as catalog_factory  # noqa: E402
from services.catalog.app.models.spot import Category  # noqa: E402
from services.gamification.app.core import deps as gamif_deps  # noqa: E402
from services.gamification.app.main import create_test_app as gamif_factory  # noqa: E402
from services.gamification.app.models.enrollment import (  # noqa: E402
    CodeStatus,
    EnrollmentStatus,
    RedeemCode,
    RouteEnrollment,
)
from services.gamification.app.models.route import Prize  # noqa: E402
from services.insights.app.core import deps as insights_deps  # noqa: E402
from services.insights.app.main import create_test_app as insights_factory  # noqa: E402
from services.insights.app.models.facts import AccessLog, VisitFact  # noqa: E402
from shared.internal_client import RouteSnapshot  # noqa: E402
from shared.panel_contracts import numeric_id as PANEL_ID  # noqa: E402
from shared.security import hash_password  # noqa: E402


@pytest.fixture
def auth_app(db_session):
    app = auth_factory()
    app.dependency_overrides[auth_deps.get_db] = lambda: db_session
    return app


@pytest.fixture
def auth_client(auth_app, db_session, connect_partner_services):
    def seed(email: str, role: str, username: str | None = None):
        db_session.add(
            User(role=UserRole(role), name="Ana", surname="Souza", email=email, username=username,
                 password_hash=hash_password("s3cr3t!x"), country_of_origin="Brasil")
        )
        db_session.commit()

    client = TestClient(auth_app)
    connect_partner_services(auth_app, db_session)
    client.seed = seed  # type: ignore[attr-defined]
    return client


def login(client: TestClient, payload: dict) -> dict:
    return client.post("/api/v1/auth/login", json=payload)


# --- sessão do painel -----------------------------------------------------------

def test_panel_login_admin_and_employee(auth_client, db_session):
    auth_client.seed("admin@example.com", "admin")
    db_session.add(User(role=UserRole.employee, name="Ana", surname="", username="ana",
                        email="ana@panel.passanorte", password_hash=hash_password("s3cr3t!x"),
                        country_of_origin="Brasil"))
    db_session.commit()
    admin = login(auth_client, {"username": "admin@example.com", "password": "s3cr3t!x"})
    assert admin.status_code == 200
    assert admin.json()["role"] == "admin"
    assert {"accessToken", "refreshToken", "expiresIn", "tokenType"} <= set(admin.json())
    employee = login(auth_client, {"username": "ana", "password": "s3cr3t!x"})
    assert employee.status_code == 200
    assert employee.json()["role"] == "employee"
    wrong = login(auth_client, {"username": "ana", "password": "errado"})
    assert wrong.status_code == 401


def test_panel_refresh_rotation_and_logout(auth_client):
    auth_client.seed("admin@example.com", "admin")
    login_body = login(auth_client, {"username": "admin@example.com", "password": "s3cr3t!x"}).json()
    first = auth_client.post("/api/v1/auth/refresh", json={"refreshToken": login_body["refreshToken"]})
    assert first.status_code == 200
    new_pair = first.json()
    assert new_pair["role"] == "admin"
    # uso único: repetir o refresh consumido revoga a família
    replay = auth_client.post("/api/v1/auth/refresh", json={"refreshToken": login_body["refreshToken"]})
    assert replay.status_code == 401
    # logout encerra TODAS as famílias do operador
    out = auth_client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {new_pair['accessToken']}"})
    assert out.status_code == 204
    later = auth_client.post("/api/v1/auth/refresh", json={"refreshToken": new_pair["refreshToken"]})
    assert later.status_code == 401


def test_panel_me(auth_client):
    auth_client.seed("admin@example.com", "admin")
    body = login(auth_client, {"username": "admin@example.com", "password": "s3cr3t!x"}).json()
    me = auth_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {body['accessToken']}"})
    assert me.status_code == 200
    assert me.json() == {"username": "admin@example.com", "role": "admin"}


def test_panel_interest_categories(auth_app):
    def listing():
        return {"categories": [{"key": "cultura", "label": "Cultura"}]}

    from services.auth.app.api.panel_session import get_category_listing  # noqa: PLC0415

    auth_app.dependency_overrides[get_category_listing] = lambda: listing
    token, _ = __import__("shared.security", fromlist=["create_access_token"]) \
        .create_access_token("op", "admin")
    resp = auth_app.test_client if False else TestClient(auth_app).get(
        "/api/v1/tourists/interest-categories", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert resp.json() == {"categories": [{"key": "cultura", "label": "Cultura"}]}


# --- funcionários ----------------------------------------------------------------

def test_employee_lifecycle(auth_client):
    auth_client.seed("admin@example.com", "admin")
    admin = login(auth_client, {"username": "admin@example.com", "password": "s3cr3t!x"}).json()
    headers = {"Authorization": f"Bearer {admin['accessToken']}"}
    created = auth_client.post("/api/v1/employees", headers=headers, json={"name": "Bruna", "username": "bruna"})
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["initialPassword"] and body["status"] == "active" and body["username"] == "bruna"
    employee_id = body["id"]
    listed = auth_client.get("/api/v1/employees", headers=headers).json()
    assert listed["total"] == 1 and listed["items"][0]["id"] == employee_id
    assert "initialPassword" not in listed["items"][0]
    # login pelo username e papel
    employee_login = login(auth_client, {"username": "bruna", "password": body["initialPassword"]})
    assert employee_login.status_code == 200 and employee_login.json()["role"] == "employee"
    # username duplicado → 409 com corpo unificado do painel
    duplicate = auth_client.post("/api/v1/employees", headers=headers, json={"name": "Outra", "username": "BRUNA"})
    assert duplicate.status_code == 409
    assert duplicate.json()["errorCode"] == "conflict"
    # edição parcial
    edited = auth_client.patch(f"/api/v1/employees/{employee_id}", headers=headers, json={"name": "Bruna Lopes"})
    assert edited.status_code == 200 and edited.json()["name"] == "Bruna Lopes"
    # revogação idempotente + reativação
    auth_client.post(f"/api/v1/employees/{employee_id}/revoke", headers=headers)
    revoked = auth_client.post(f"/api/v1/employees/{employee_id}/revoke", headers=headers)
    assert revoked.status_code == 204
    after = auth_client.get("/api/v1/employees", headers=headers).json()["items"][0]
    assert after["status"] == "revoked"
    reactivated = auth_client.patch(f"/api/v1/employees/{employee_id}", headers=headers, json={"status": "active"})
    assert reactivated.status_code == 200 and reactivated.json()["status"] == "active"
    # revogado não autentica mais
    auth_client.post(f"/api/v1/employees/{employee_id}/revoke", headers=headers)
    denied = login(auth_client, {"username": "bruna", "password": body["initialPassword"]})
    assert denied.status_code == 401


# --- catálogo no formato do painel -------------------------------------------------

@pytest.fixture
def panel_catalog(db_session):
    db_session.add(Category(id="c1", name="Cultura"))
    db_session.commit()
    app = catalog_factory()
    app.dependency_overrides[catalog_deps.get_db] = lambda: db_session
    return TestClient(app)


def admin_bearer() -> dict:
    from shared.security import create_access_token  # noqa: PLC0415

    token, _ = create_access_token(str(uuid.uuid4()), "admin")
    return {"Authorization": f"Bearer {token}"}


def test_panel_spot_lifecycle(panel_catalog):
    headers = admin_bearer()
    created = panel_catalog.post("/api/v1/tourist-spots", headers=headers, json={
        "name": "Teatro", "description": "Teatro histórico", "latitude": -3.47, "longitude": -60.02,
        "status": "open", "categories": ["Cultura"],
        "schedule": [{"weekday": "monday", "opensAt": "09:00", "closesAt": "17:00"}],
    })
    assert created.status_code == 201, created.text
    spot = created.json()
    assert isinstance(spot["id"], int) and spot["id"] > 0
    assert spot["status"] == "open" and spot["categories"] == ["cultura"]
    assert spot["schedule"][0]["weekday"] == "monday" and spot["createdAt"] and spot["updatedAt"]
    # listagem do painel com paginação e filtro camelCase
    listing = panel_catalog.get("/api/v1/tourist-spots", headers=headers,
                                params={"page": 1, "pageSize": 20, "status": "open"}).json()
    assert {"items", "total", "page", "pageSize"} <= set(listing)
    assert listing["items"][0]["id"] == spot["id"]
    assert panel_catalog.get("/api/v1/tourist-spots", headers=headers,
                             params={"status": "temporarilyClosed"}).json()["items"] == []
    # PATCH parcial (limpeza do raio + status camelCase) e DELETE numérico
    patch = panel_catalog.patch(f"/api/v1/tourist-spots/{spot['id']}", headers=headers,
                                json={"status": "temporarilyClosed", "toleranceRadiusM": None})
    assert patch.status_code == 200
    assert patch.json()["status"] == "temporarilyClosed" and patch.json()["toleranceRadiusM"] is None
    removed = panel_catalog.delete(f"/api/v1/tourist-spots/{spot['id']}", headers=headers)
    assert removed.status_code == 204
    assert panel_catalog.patch(f"/api/v1/tourist-spots/{spot['id']}", headers=headers,
                               json={"name": "X"}).status_code == 404


def test_panel_event_lifecycle(panel_catalog, db_session):
    from services.catalog.app.models.spot import SpotCategory, TouristSpot  # noqa: PLC0415

    spot = TouristSpot(name="Base", description="d", latitude=-3.0, longitude=-60.0,
                       status=__import__("services.catalog.app.models.spot", fromlist=["SpotStatus"]).SpotStatus.open)
    db_session.add(spot)
    db_session.flush()
    db_session.add(SpotCategory(spot_id=spot.id, category_id="c1"))
    db_session.commit()
    headers = admin_bearer()
    created = panel_catalog.post("/api/v1/events", headers=headers, json={
        "spotId": PANEL_ID(spot.id), "occurrenceDate": "2036-10-01",
        "description": "Festival do bairro", "ticketPrice": 19.99,
    })
    assert created.status_code == 201, created.text
    event = created.json()
    assert event["spotId"] == PANEL_ID(spot.id) and event["occurrenceDate"] == "2036-10-01"
    assert event["ticketPrice"] == 19.99 and isinstance(event["id"], int)
    listing = panel_catalog.get("/api/v1/events", headers=headers).json()["items"]
    assert listing and listing[0]["id"] == event["id"]  # passado incluído na visão do painel
    patched = panel_catalog.patch(f"/api/v1/events/{event['id']}", headers=headers,
                                  json={"description": "Novo nome", "ticketPrice": 25.0})
    assert patched.status_code == 200 and patched.json()["description"] == "Novo nome"
    removed = panel_catalog.delete(f"/api/v1/events/{event['id']}", headers=headers)
    assert removed.status_code == 204
    assert panel_catalog.get("/api/v1/events", headers=headers).json()["items"] == []


def test_panel_route_reads_require_prize_snapshot(panel_catalog, db_session):
    """Listagem/detalhe consultam o brinde no serviço gamification."""
    from services.catalog.app.api.panel_adapter import get_prize_caller  # noqa: PLC0415
    from services.catalog.app.models.route import Route, RoutePoint  # noqa: PLC0415
    from services.catalog.app.models.spot import SpotStatus, TouristSpot  # noqa: PLC0415

    spot_one = TouristSpot(name="Ponto 1", description="d", latitude=-3.0, longitude=-60.0, status=SpotStatus.open)
    spot_two = TouristSpot(name="Ponto 2", description="d", latitude=-3.1, longitude=-60.1, status=SpotStatus.open)
    db_session.add_all([spot_one, spot_two])
    db_session.flush()
    prize = Prize(name="Camiseta", stock_quantity=5)
    db_session.add(prize)
    db_session.flush()
    route = Route(name="Circuito", description="Rota do centro", prize_id=prize.id,
                  category_ids=[], reward_amount=0,
                  points=[RoutePoint(tourist_spot_id=spot_one.id, position=0),
                          RoutePoint(tourist_spot_id=spot_two.id, position=1)])
    db_session.add(route)
    db_session.commit()

    prize_body = {"id": prize.id, "name": "Camiseta", "stock_quantity": 5}
    app = panel_catalog.app
    app.dependency_overrides[get_prize_caller] = lambda: lambda method, path, missing_ok=False, body=None: prize_body
    headers = admin_bearer()
    listing = panel_catalog.get("/api/v1/gamification/routes", headers=headers).json()
    assert listing["items"][0]["spotCount"] == 2
    assert listing["items"][0]["prize"] == {"id": PANEL_ID(prize.id), "name": "Camiseta", "stockQuantity": 5}
    detail = panel_catalog.get(f"/api/v1/gamification/routes/{PANEL_ID(route.id)}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["spots"] == [
        {"spotId": PANEL_ID(spot_one.id), "displayOrder": 1},
        {"spotId": PANEL_ID(spot_two.id), "displayOrder": 2},
    ]
    app.dependency_overrides.pop(get_prize_caller)


# --- concessão de brindes -----------------------------------------------------------

@pytest.fixture
def redemptions(db_session):
    """App gamification com lookup de rota e de ponto simulados in-process."""
    app = gamif_factory()
    app.dependency_overrides[gamif_deps.get_db] = lambda: db_session

    route_snapshot = RouteSnapshot(
        id="route-1", name="Circuito", is_active=True, is_removed=False,
        reward_amount=0, points=["spot-a"],
    )
    app.dependency_overrides[gamif_deps.get_route_lookup] = lambda: lambda route_id: route_snapshot
    spot_snapshot = {"id": "spot-real", "numericId": 12345, "name": "Retirada", "status": "open"}
    from services.gamification.app.api.rewards_panel import get_numeric_spot_lookup  # noqa: PLC0415

    app.dependency_overrides[get_numeric_spot_lookup] = lambda: lambda spot_n: {
        **spot_snapshot, "numericId": spot_n,
    }
    return TestClient(app)


def _bearer(role: str, sub: str = "op-1") -> dict:
    from shared.security import create_access_token  # noqa: PLC0415

    token, _ = create_access_token(sub, role)
    return {"Authorization": f"Bearer {token}"}


def operator_headers() -> dict:
    return _bearer("employee")


def _seed_redemption(db, *, code: str, status: CodeStatus = CodeStatus.issued, enrollment: str | None):
    prize = db.query(Prize).first()
    if prize is None:
        prize = Prize(name="Caneca", stock_quantity=2)
        db.add(prize)
        db.flush()
    db.add(RedeemCode(code=code, user_id="tourist-1", route_id="route-1", prize_id=prize.id, status=status))
    if enrollment in ("completed", "in_progress"):
        db.add(RouteEnrollment(user_id="tourist-1", route_id="route-1",
                               status=EnrollmentStatus(enrollment)))
    db.commit()
    return prize


def test_redemption_validation_preview(redemptions, db_session):
    _seed_redemption(db_session, code="COD-1", enrollment="completed")
    headers = operator_headers()
    preview = redemptions.post("/api/v1/gamification/redemptions/validate", headers=headers,
                               json={"code": "COD-1", "spotId": 12345})
    assert preview.status_code == 200
    body = preview.json()
    assert body["codeStatus"] == "valid" and body["code"] == "COD-1"
    assert body["enrollmentStatus"] == "completed"
    assert body["prize"]["available"] is True and body["prize"]["stockQuantity"] == 2
    assert redemptions.post("/api/v1/gamification/redemptions/validate", headers=headers,
                            json={"code": "COD-1", "spotId": 12345}).status_code == 200
    assert redemptions.post("/api/v1/gamification/redemptions/validate", headers=headers,
                            json={"code": "DESCONHECIDO", "spotId": 12345}).status_code == 404


def test_redemption_concession_outcomes(redemptions, db_session):
    prize = _seed_redemption(db_session, code="COD-2", enrollment="in_progress")
    headers = operator_headers()
    # rota incompleta → 409 "not completed"; código NÃO é consumido
    incomplete = redemptions.post("/api/v1/gamification/redemptions", headers=headers,
                                  json={"code": "COD-2", "spotId": 12345})
    assert incomplete.status_code == 409
    assert "not completed" in incomplete.json()["message"]
    # valida → preview inconsumível (desfecho "incomplete" do painel)
    preview = redemptions.post("/api/v1/gamification/redemptions/validate", headers=headers,
                               json={"code": "COD-2", "spotId": 12345})
    assert preview.json()["enrollmentStatus"] == "in_progress"
    # concluída → concessão dá baixa no estoque
    enrollment = db_session.query(RouteEnrollment).first()
    enrollment.status = EnrollmentStatus.completed
    db_session.commit()
    conceded = redemptions.post("/api/v1/gamification/redemptions", headers=headers,
                                json={"code": "COD-2", "spotId": 12345})
    assert conceded.status_code == 201
    body = conceded.json()
    assert body["prize"]["stockQuantity"] == 1 and body["pickupSpotId"] == 12345
    assert body["concededBy"] == "op-1" and body["usedAt"]
    # código consumido → 409 já utilizado (validação e concessão)
    assert redemptions.post("/api/v1/gamification/redemptions/validate", headers=headers,
                            json={"code": "COD-2", "spotId": 12345}).status_code == 409
    # sem estoque → 409 com assinatura "insufficient"
    db_session.add(RedeemCode(code="COD-3", user_id="tourist-1", route_id="route-1",
                              prize_id=prize.id, status=CodeStatus.issued))
    db_session.commit()
    prize.stock_quantity = 0
    db_session.commit()
    no_stock = redemptions.post("/api/v1/gamification/redemptions", headers=headers,
                                json={"code": "COD-3", "spotId": 12345})
    assert no_stock.status_code == 409 and "insufficient" in no_stock.json()["message"]


def test_prize_stock_update(redemptions, db_session):
    prize = _seed_redemption(db_session, code="COD-4", enrollment="completed")
    db_session.query(RedeemCode).delete()
    db_session.commit()
    # RF20: ajuste de estoque é admin (o funcionário recebe 403)
    assert redemptions.patch(f"/api/v1/gamification/prizes/{PANEL_ID(prize.id)}",
                            headers=operator_headers(), json={"stockQuantity": 1}).status_code == 403
    headers = _bearer("admin")
    updated = redemptions.patch(f"/api/v1/gamification/prizes/{PANEL_ID(prize.id)}",
                                headers=headers, json={"stockQuantity": 7})
    assert updated.status_code == 200
    assert updated.json() == {"id": PANEL_ID(prize.id), "name": "Caneca", "stockQuantity": 7}
    negative = redemptions.patch(f"/api/v1/gamification/prizes/{PANEL_ID(prize.id)}",
                                 headers=headers, json={"stockQuantity": -1})
    assert negative.status_code == 422 and negative.json()["errorCode"] == "request_error"
    unknown = redemptions.patch("/api/v1/gamification/prizes/999999", headers=headers,
                                json={"stockQuantity": 1})
    assert unknown.status_code == 404 and unknown.json()["errorCode"] == "resource_not_found"


# --- dashboard do painel ------------------------------------------------------------

def test_panel_dashboard_shapes(db_session):
    now = datetime.now(UTC)
    db_session.add(VisitFact(user_id="t1", tourist_spot_id=str(uuid.uuid4()),
                             spot_name="Teatro", spot_latitude=-3.47, spot_longitude=-60.02,
                             region_hint="Centro", country_of_origin="Brasil", interests="cultura,arte",
                             occurred_at=now))
    db_session.add(VisitFact(user_id="t2", tourist_spot_id=str(uuid.uuid4()),
                             spot_name="Mercado", spot_latitude=-3.48, spot_longitude=-60.03,
                             region_hint="Centro", country_of_origin="Brasil", interests="cultura",
                             occurred_at=now))
    db_session.add(AccessLog(user_id="t1", occurred_at=now))
    db_session.add(AccessLog(user_id="t1", occurred_at=now))
    db_session.commit()
    app = insights_factory()
    app.dependency_overrides[insights_deps.get_db] = lambda: db_session
    client = TestClient(app)
    headers = admin_bearer()
    today = now.strftime("%Y-%m-%d")
    window = {"startDate": today, "endDate": today}

    heatmap = client.get("/api/v1/dashboard/heatmap", headers=headers,
                         params={"groupBy": "spot", **window}).json()
    assert heatmap["markers"][0]["weight"] == 1 and isinstance(heatmap["markers"][0]["spotId"], int)
    region = client.get("/api/v1/dashboard/heatmap", headers=headers,
                        params={"groupBy": "region", **window}).json()
    region_marker = region["markers"][0]
    assert region_marker["spotId"] is None and region_marker["name"] == "Centro"
    assert region_marker["weight"] == 2
    assert region_marker["latitude"] == pytest.approx(-3.475)
    assert region_marker["longitude"] == pytest.approx(-60.025)

    counts = client.get("/api/v1/dashboard/access-counts", headers=headers,
                        params={"period": "today"}).json()
    assert counts["uniqueTouristDays"] == 1 and counts["totalAccessEvents"] == 2
    assert counts["daily"][0]["uniqueTourists"] == 1

    ranking = client.get("/api/v1/dashboard/spot-ranking", headers=headers,
                         params={"granularity": "day", "referenceDate": today, "limit": 10}).json()
    assert ranking["items"][0]["position"] == 1 and ranking["items"][0]["visits"] == 1

    countries = client.get("/api/v1/dashboard/visitor-countries", headers=headers, params=window).json()
    assert countries == {"totalVisitors": 2, "items": [{"country": "Brasil", "tourists": 2, "share": 100.0}]}

    interests = client.get("/api/v1/dashboard/visitor-interests", headers=headers, params=window).json()
    assert interests["totalSelections"] == 3 and interests["items"][0]["interestKey"] == "cultura"
    assert interests["items"][0]["share"] == round(200 / 3, 2)
