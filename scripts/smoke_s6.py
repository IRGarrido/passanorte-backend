"""S6 HTTPS/Kong journey and optional 50-client load probe; no real FCM claims."""
import argparse
import asyncio
import json
import math
import ssl
import statistics
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
from smoke_s4 import synthetic_cpf
from smoke_s5 import synthetic_cnpj


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--load", action="store_true")
    parser.add_argument("--http2", action="store_true", help="Require HTTP/2 for the load probe")
    parser.add_argument("--exercise-outage", action="store_true")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.http2 and not args.load:
        parser.error("--http2 requires --load")
    if args.http2:
        try:
            import h2  # noqa: F401
        except ImportError:
            parser.error('--http2 requires the optional dependency httpx[http2]')
    tls = ssl.create_default_context(cafile="secrets/edge.crt")
    with httpx.Client(base_url="https://localhost:8443", verify=tls, timeout=30, trust_env=False,
                      limits=httpx.Limits(max_connections=60, max_keepalive_connections=60)) as client:
        def req(method, path, **kw):
            for _ in range(70):
                result = client.request(method, "/api/v1" + path, **kw)
                if result.status_code != 429:
                    return result
                time.sleep(1)
            raise RuntimeError("Rate limit did not recover")

        def login(email, password):
            response = req("POST", "/session", json={"email": email, "password": password}).raise_for_status()
            return {"Authorization": "Bearer " + response.json()["access_token"]}

        admin = login("admin@example.com", Path("secrets/admin-password").read_text().strip())
        if args.load:
            # Independent concurrent requests, one administrative identity. Rate limiting stays enabled.
            req("GET", "/dashboard/summary", headers=admin).raise_for_status()
            print("Waiting for a fresh Kong rate-limit window before the 50-client burst.", flush=True)
            time.sleep(61)
            async def burst():
                async with httpx.AsyncClient(base_url="https://localhost:8443", verify=tls, timeout=30,
                        http2=args.http2, trust_env=False,
                        limits=httpx.Limits(max_connections=50, max_keepalive_connections=50,
                                           keepalive_expiry=120)) as load_client:
                    async def query():
                        start = time.perf_counter()
                        response = await load_client.get("/api/v1/dashboard/summary?period=all", headers=admin)
                        return (response.status_code, (time.perf_counter() - start) * 1000,
                                response.headers.get("x-kong-upstream-latency"),
                                response.headers.get("x-kong-proxy-latency"), response.http_version)
                    cold = await asyncio.gather(*(query() for _ in range(50)))
                    warm = await asyncio.gather(*(query() for _ in range(50)))
                    return cold, warm

            cold, samples = asyncio.run(burst())
            protocols = sorted({sample[4] for sample in cold + samples})
            values = sorted(sample[1] for sample in samples)

            def header_p95(index):
                measured = sorted(int(sample[index]) for sample in samples if sample[index] is not None)
                return measured[math.ceil(len(measured) * .95) - 1] if measured else None

            report = {"timestamp": datetime.now(UTC).isoformat(), "clients": 50, "authenticated_identities": 1,
                      "endpoint": "/api/v1/dashboard/summary?period=all", "samples": 50,
                      "generator": "httpx.AsyncClient / asyncio.gather", "connections": "reused HTTPS connections",
                      "http_versions": protocols,
                      "cold_p95_ms": sorted(s[1] for s in cold)[47],
                      "cold_successes": sum(s[0] == 200 for s in cold),
                      "upstream_p95_ms": header_p95(2), "kong_proxy_p95_ms": header_p95(3),
                      "p50_ms": statistics.median(values), "p95_ms": values[math.ceil(len(values) * .95) - 1],
                      "max_ms": max(values), "successes": sum(s[0] == 200 for s in samples),
                      "dataset": req("GET", "/dashboard/summary?period=all", headers=admin).json()}
            if args.report:
                args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
            print(json.dumps(report), flush=True)
            if args.http2 and protocols != ["HTTP/2"]:
                raise SystemExit(f"Expected HTTP/2 on HTTPS/Kong, negotiated {', '.join(protocols)}")
            if report["successes"] != 50 or report["p95_ms"] > 500:
                raise SystemExit(f"Load target failed: {report['successes']}/50 successful, "
                                 f"p95 {report['p95_ms']:.2f} ms (target: 500 ms)")
            return

        marker = uuid4().hex
        categories = req("GET", "/categories").json()["items"]
        category = categories[0]["id"]
        users = []
        before = req("GET", "/dashboard/summary?period=all", headers=admin).raise_for_status().json()
        for index in range(2):
            identity, password = uuid4().hex, uuid4().hex
            email = f"s6-{identity}@example.com"
            req("POST", "/tourists", json={"name": "S6", "surname": "Test", "email": email,
                "password": password, "phone": "+5592999999999", "country_of_origin": "Brasil",
                "cpf": synthetic_cpf(identity), "consent_version": "1", "accept_terms": True,
                "accept_privacy": True, "category_ids": [category]}).raise_for_status()
            user = login(email, password)
            req("POST", "/devices", headers=user, json={"token": "synthetic-s6-" + identity}).raise_for_status()
            if index:
                req("PUT", "/notification-preferences", headers=user, json={"enabled": False}).raise_for_status()
            users.append(user)
        compose = ["docker", "compose", "--env-file", ".env.example"]
        try:
            if args.exercise_outage:
                subprocess.run([*compose, "stop", "rabbitmq"], check=True)
            points = []
            for i in range(2):
                points.append(req("POST", "/tourist-spots", headers=admin, json={
                    "name": "S6 " + marker + str(i), "description": "Synthetic", "address": "Manaus",
                    "latitude": -3.1, "longitude": -60, "category_ids": [category],
                }).raise_for_status().json()["id"])
            route = req("POST", "/routes", headers=admin, json={"name": "S6 " + marker,
                "points": points, "category_ids": [category], "reward_amount": 1}).raise_for_status().json()["id"]
            event = req("POST", "/events", headers=admin, json={"tourist_spot_id": points[0], "title": "S6 event",
                "description": "Synthetic", "starts_at": "2036-01-01T12:00:00-04:00", "ticket_price": 0,
            }).raise_for_status().json()["id"]
        finally:
            if args.exercise_outage:
                subprocess.run([*compose, "start", "rabbitmq"], check=True)
        for _ in range(60):
            inbox = req("GET", "/notifications", headers=users[0]).json()["items"]
            if {row["source_id"] for row in inbox} >= {*points, route, event}:
                break
            time.sleep(1)
        else:
            raise AssertionError("Notification intents did not converge")
        assert req("GET", "/notifications", headers=users[1]).json()["items"] == []
        req("POST", "/visits", headers=users[0], json={"tourist_spot_id": points[0],
            "latitude": -3.1, "longitude": -60, "accuracy_m": 5}).raise_for_status()
        partner = req("POST", "/partners", headers=admin, json={"name": "S6 " + marker,
            "cnpj": synthetic_cnpj(), "contact": "Synthetic"}).raise_for_status().json()["id"]
        coupon = req("POST", "/coupons", headers=admin, json={"partner_id": partner, "title": "S6",
            "benefit": "Test", "conditions": "Test", "cost": 1, "availability": 1}).raise_for_status().json()["id"]
        issued = req("POST", f"/coupons/{coupon}/redemptions", headers={**users[0],
            "Idempotency-Key": marker}).raise_for_status().json()
        req("POST", "/coupon-validations", headers=admin, json={"code": issued["code"]}).raise_for_status()
        expected = {"registered_tourists": 2, "tourist_logins": 2, "validated_visits": 1,
                    "guarana_credited": 1, "guarana_spent": 1}
        for _ in range(60):
            after = req("GET", "/dashboard/summary?period=all", headers=admin).json()
            if all(after[key] - before[key] == value for key, value in expected.items()):
                break
            time.sleep(1)
        else:
            raise AssertionError({"before": before, "after": after, "expected_delta": expected})
        # Reading the catalog must not create a login/access fact.
        req("GET", "/tourist-spots", headers=users[0]).raise_for_status()
        assert req("GET", "/dashboard/summary?period=all", headers=users[0]).status_code == 403
        assert req("GET", "/admin/push/status", headers=admin).json()["provider"] == "disabled"
        print("S6 Kong: interested inbox for new point/route/event, opt-out, ledger and analytics deltas passed.")
        print("FCM is disabled: actual provider submission and Android receipt remain pending.")


if __name__ == "__main__":
    main()
