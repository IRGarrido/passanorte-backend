from fastapi.testclient import TestClient

from services.benefits.app.api import rewards as benefits_rewards
from services.catalog.app.models.spot import Category, TouristSpot
from services.gamification.app.core import rewards
from services.gamification.app.core.deps import get_db, get_route_lookup
from services.gamification.app.main import create_test_app
from services.gamification.app.models.enrollment import RouteCompletion
from services.validation.app.core.deps import get_catalog_snapshot
from services.validation.app.core.deps import get_db as get_visits_db
from services.validation.app.models.visit import Visit
from shared.app import create_app
from shared.errors import ApiError
from shared.security import create_access_token


def headers(role, user):
    token, _ = create_access_token(user, role)
    return {"Authorization": f"Bearer {token}"}


def test_checkin_reconciles_two_routes_and_never_repeats_credit(
    db_session, connect_route_services, monkeypatch, events, capsys,
):
    db_session.add_all([
        Category(id="theme", name="Cultura"),
        *(TouristSpot(id=key, name=key, description=key, latitude=0, longitude=0) for key in ("a", "b", "c", "d")),
    ])
    db_session.commit()
    app = create_test_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_visits_db] = lambda: db_session
    spot = {"latitude": 0, "longitude": 0, "status": "open", "tolerance_radius_m": 100}
    app.dependency_overrides[get_catalog_snapshot] = lambda: lambda _: spot
    catalog, game = connect_route_services(app)
    benefits_app = create_app("benefits", routers=[benefits_rewards.router])
    benefits_app.dependency_overrides[benefits_rewards.get_db] = lambda: db_session
    benefits = TestClient(benefits_app)
    admin, tourist = headers("admin", "admin"), headers("tourist", "tourist")

    def visit(point):
        return game.post("/api/v1/visits", headers=tourist, json={
            "tourist_spot_id": point, "latitude": 0.000123456, "longitude": -0.000234567, "accuracy_m": 4,
        })

    def route(name, points, amount):
        response = catalog.post("/api/v1/routes", headers=admin, json={
            "name": name, "points": points, "category_ids": ["theme"], "reward_amount": amount,
        })
        assert response.status_code == 201, response.text
        return response.json()["id"]

    def balance():
        return benefits.get("/api/v1/me/balance", headers=tourist).json()["balance"]

    try:
        invalid_gps = game.post("/api/v1/visits", headers=tourist, json={"tourist_spot_id": "a"})
        assert invalid_gps.status_code == 422 and invalid_gps.json()["error"]["code"] == "gps_unavailable"
        spot["status"] = "temporarily_closed"
        closed = visit("a")
        assert closed.status_code == 422 and closed.json()["error"]["code"] == "spot_closed"
        spot["status"] = "open"
        outside = game.post("/api/v1/visits", headers=tourist, json={
            "tourist_spot_id": "a", "latitude": -3.14, "longitude": -60.03, "accuracy_m": 4,
        })
        assert outside.status_code == 422 and outside.json()["status"] == "rejected"
        assert outside.json()["distance_m"] > outside.json()["tolerance_m"]
        assert game.get("/api/v1/visits", headers=tourist).json()["items"] == []
        assert balance() == 0
        assert not {"latitude", "longitude"} & set(Visit.__table__.columns.keys())
        assert visit("a").json()["balance"] == 1
        assert visit("c").json()["balance"] == 2
        routes = [route("A", ["a", "b"], 3), route("C", ["c", "b"], 5)]
        for route_id in routes:
            response = game.post(f"/api/v1/routes/{route_id}/enrollments", headers=tourist)
            assert response.status_code == 201 and response.json()["percent"] == 50
        result = visit("b")
        assert result.status_code == 201, result.text
        assert result.json()["balance"] == 11
        assert len(db_session.query(RouteCompletion).all()) == 2
        repeat = visit("b")
        assert repeat.status_code == 200 and repeat.json()["already_visited"] is True
        assert repeat.json()["operation_id"] == result.json()["operation_id"]
        assert repeat.json()["balance"] == 11
        for route_id in routes:
            assert game.get(f"/api/v1/enrollments/{route_id}", headers=tourist).json()["status"] == "completed"
            assert game.delete(f"/api/v1/enrollments/{route_id}", headers=tourist).status_code == 204
            again = game.post(f"/api/v1/routes/{route_id}/enrollments", headers=tourist)
            assert again.json()["status"] == "completed"
        assert balance() == 11
        assert catalog.delete(f"/api/v1/routes/{routes[0]}", headers=admin).status_code == 204
        lookup = app.dependency_overrides[get_route_lookup]
        monkeypatch.setattr(rewards, "get_route_lookup", lookup)
        rewards.reconcile_route(db_session, {"route_id": routes[0]})
        db_session.commit()
        assert game.get(f"/api/v1/enrollments/{routes[0]}", headers=tourist).status_code == 404
        assert balance() == 11

        changed = route("Mudança", ["a", "c", "d"], 7)
        game.post(f"/api/v1/routes/{changed}/enrollments", headers=tourist).raise_for_status()
        catalog.patch("/api/v1/tourist-spots/d/status", headers=admin,
                      json={"status": "permanently_closed"}).raise_for_status()
        progress = game.get(f"/api/v1/enrollments/{changed}", headers=tourist).json()
        assert progress["percent"] == 100 and progress["status"] == "in_progress"
        from services.benefits.app.api.rewards import apply_rewards

        for _ in range(2):
            rewards.reconcile_route(db_session, {"route_id": changed})
            db_session.commit()
        pending_commands = [event["data"] for event in events if event["type"] == "rewards.requested"
                            and event["data"]["rewards"]["credits"][0]["amount"] == 7]
        assert len(pending_commands) == 1
        apply_rewards(db_session, pending_commands[0])
        db_session.commit()
        assert balance() == 18

        # A confirmed visit outlives loss of the synchronous Benefits connection.
        gateway = app.dependency_overrides[rewards.get_reward_gateway]
        app.dependency_overrides[rewards.get_reward_gateway] = lambda: lambda *_: unavailable()
        other = headers("tourist", "other")
        pending = game.post("/api/v1/visits", headers=other, json={
            "tourist_spot_id": "a", "latitude": 0, "longitude": 0, "accuracy_m": 4,
        })
        assert pending.status_code == 202 and pending.json()["reward_status"] == "pending"
        operation = pending.json()["operation_id"]
        endpoint = f"/api/v1/reward-operations/{operation}"
        assert game.get(endpoint, headers=tourist).status_code == 404
        assert game.post(f"{endpoint}/retry", headers=tourist).status_code == 404
        assert game.get(endpoint, headers=other).json()["reward_status"] == "pending"
        assert game.post(f"{endpoint}/retry", headers=other).json()["reward_status"] == "pending"
        app.dependency_overrides[rewards.get_reward_gateway] = gateway
        command = next(event["data"] for event in events if event["type"] == "rewards.requested"
                       and event["data"]["rewards"]["user_id"] == "other")
        for _ in range(2):
            retried = game.post(f"{endpoint}/retry", headers=other).raise_for_status().json()
            assert retried["reward_status"] == "confirmed" and retried["balance"] == 1
        # The asynchronous copy can arrive after a direct retry without adding another credit.
        apply_rewards(db_session, command)
        db_session.commit()
        status = game.get(endpoint, headers=other).raise_for_status().json()
        assert status["reward_status"] == "confirmed" and status["balance"] == 1
        assert benefits.get("/api/v1/me/balance", headers=other).raise_for_status().json()["balance"] == 1

        previous_visits = route("Já visitada", ["a", "b"], 4)
        app.dependency_overrides[rewards.get_reward_gateway] = lambda: lambda *_: unavailable()
        enrollment = game.post(f"/api/v1/routes/{previous_visits}/enrollments", headers=tourist)
        assert enrollment.status_code == 201
        enrolled = enrollment.json()
        assert enrolled["route_id"] == previous_visits
        assert enrolled["id"] != previous_visits
        assert enrolled["status"] == "completed" and enrolled["reward_status"] == "pending"
        assert game.get(f"/api/v1/enrollments/{enrolled['id']}", headers=tourist).status_code == 404
        app.dependency_overrides[rewards.get_reward_gateway] = gateway
        retry = f"/api/v1/reward-operations/{enrolled['operation_id']}/retry"
        assert game.post(retry, headers=tourist).raise_for_status().json()["balance"] == 22
        assert balance() == 22

        logs = capsys.readouterr().out
        assert "POST http://testserver/api/v1/visits" in logs
        for coordinate in ("0.000123456", "-0.000234567", "-3.14", "-60.03"):
            assert coordinate not in logs
    finally:
        benefits_app.dependency_overrides.clear()


def unavailable():
    raise ApiError("dependency_unavailable", "Beneficios indisponivel.", 503)
