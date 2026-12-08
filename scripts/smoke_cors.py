"""Verify the local Web/mobile CORS contract against the running gateway."""

from __future__ import annotations

import argparse
import ssl

import httpx


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="https://localhost:8443")
    parser.add_argument("--ca", default="secrets/edge.crt")
    args = parser.parse_args()
    headers = {"authorization", "content-type", "x-request-id", "idempotency-key"}
    cases = (
        ("/api/v1/session", "POST"),
        ("/api/v1/session", "DELETE"),
        ("/api/v1/tourists", "POST"),
        ("/api/v1/me", "PATCH"),
        ("/api/v1/tourist-spots", "GET"),
        ("/api/v1/admin/tourist-spots/1", "PUT"),
        ("/api/v1/me/coupons", "POST"),
        ("/api/v1/visits", "POST"),
        ("/api/v1/dashboard", "GET"),
        ("/api/v1/devices", "POST"),
        ("/api/v1/conversations", "POST"),
    )
    with httpx.Client(
        base_url=args.url, verify=ssl.create_default_context(cafile=args.ca),
        timeout=15, trust_env=False,
    ) as client:
        for origin in ("http://localhost:3000", "https://localhost:8443"):
            for path, method in cases:
                response = client.options(path, headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": method,
                    "Access-Control-Request-Headers": ",".join(sorted(headers)),
                })
                assert response.status_code == 200, (origin, path, response.status_code)
                assert response.headers.get("access-control-allow-origin") == origin
                assert method in response.headers["access-control-allow-methods"].split(",")
                allowed = response.headers["access-control-allow-headers"].lower().split(",")
                assert headers <= {header.strip() for header in allowed}
                assert "access-control-allow-credentials" not in response.headers
            for path, status in (("/api/v1/categories", 200), ("/api/v1/me", 401)):
                response = client.get(path, headers={"Origin": origin})
                assert response.status_code == status, (path, response.status_code)
                assert response.headers.get("access-control-allow-origin") == origin
                assert "x-request-id" in response.headers
                assert "x-request-id" in response.headers["access-control-expose-headers"].lower()
            print(f"OK: {origin} — preflight, public read and protected response")
        response = client.options("/api/v1/me", headers={
            "Origin": "https://untrusted.example", "Access-Control-Request-Method": "GET",
        })
        assert "access-control-allow-origin" not in response.headers
        response = client.get("/api/v1/me")
        assert response.status_code == 401
        print("OK: unlisted origin denied; native requests retain JWT protection")


if __name__ == "__main__":
    main()
