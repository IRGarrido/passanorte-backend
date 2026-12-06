"""Check the Android 1 tourist session and gateway routes on a development stack."""

import argparse
import ssl
from pathlib import Path
from uuid import uuid4

import httpx
from smoke_s4 import synthetic_cpf


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="https://localhost:8443")
    parser.add_argument("--ca", type=Path, default=Path("secrets/edge.crt"))
    args = parser.parse_args()
    if httpx.URL(args.url).scheme != "https":
        parser.error("--url must use HTTPS")

    marker = uuid4().hex
    email, password = f"android1-{marker}@example.com", uuid4().hex
    tls = ssl.create_default_context(cafile=str(args.ca))
    with httpx.Client(base_url=args.url, verify=tls, trust_env=False, timeout=20) as client:
        required_routes = {
            "auth": ("/tourists", "/session", "/session/refresh", "/me"),
            "catalog": ("/categories",),
            "gamification": ("/enrollments",),
            "benefits": ("/me/balance", "/me/coupons", "/admin/coupons"),
            "notifications": ("/notifications",),
        }
        for domain, routes in required_routes.items():
            paths = client.get(f"/openapi/{domain}.json").raise_for_status().json()["paths"]
            missing = sorted({f"/api/v1{route}" for route in routes}.difference(paths))
            if missing:
                parser.exit(1, f"Android 1: {domain} OpenAPI missing {', '.join(missing)}. "
                               "Rebuild the Compose services from the current checkout.\n")

        def request(method: str, path: str, **kwargs) -> httpx.Response:
            return client.request(method, "/api/v1" + path, **kwargs)

        profile = request("POST", "/tourists", json={
            "name": "Ensaio", "surname": "Android", "email": email, "password": password,
            "phone": "92900000000", "country_of_origin": "Brasil", "cpf": synthetic_cpf(marker),
            "consent_version": "1", "accept_terms": True, "accept_privacy": True,
        }).raise_for_status().json()
        invalid = request("POST", "/session", json={"email": email, "password": "wrong-password-01"})
        assert invalid.status_code == 401 and invalid.json()["error"]["code"]
        invalid = request("GET", "/me", headers={"Authorization": "Bearer invalid"})
        assert invalid.status_code == 401 and invalid.json()["message"]
        tokens = request("POST", "/session", json={
            "email": email, "password": password,
        }).raise_for_status().json()

        def headers(token: str) -> dict[str, str]:
            return {"Authorization": f"Bearer {token}"}

        auth = headers(tokens["access_token"])
        me = request("GET", "/me", headers=auth).raise_for_status().json()
        assert me["id"] == profile["id"] and me["role"] == "tourist"
        for path in ("/categories", "/enrollments", "/notifications", "/me/coupons"):
            assert isinstance(request("GET", path, headers=auth).raise_for_status().json()["items"], list)
        assert isinstance(request("GET", "/me/balance", headers=auth).raise_for_status().json()["balance"], int)
        forbidden = request("GET", "/admin/coupons", headers=auth)
        assert forbidden.status_code == 403 and forbidden.json()["error"]["code"] == "forbidden"
        renewed = request("POST", "/session/refresh", json={
            "refresh_token": tokens["refresh_token"],
        }).raise_for_status().json()
        assert renewed["refresh_token"] != tokens["refresh_token"]
        renewed_profile = request("GET", "/me", headers=headers(renewed["access_token"])).raise_for_status().json()
        assert renewed_profile["id"] == me["id"]
        payload = {"refresh_token": renewed["refresh_token"]}
        logout = request("DELETE", "/session", json=payload)
        assert logout.status_code == 204 and not logout.content
        denied = request("POST", "/session/refresh", json=payload)
        assert denied.status_code == 401 and denied.json()["error"]["code"]
    print("Android 1 gateway TLS, tourist session, routes and RBAC checks passed.")


if __name__ == "__main__":
    main()
