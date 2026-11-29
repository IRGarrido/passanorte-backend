"""S5 acceptance through HTTPS/Kong, using real PostgreSQL locks and Auth links."""
import argparse
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import httpx
from smoke_s4 import synthetic_cpf


def synthetic_cnpj() -> str:
    value = f"{int(uuid4().hex, 16) % 100000000:08d}0001"
    for weights in ((5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2), (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)):
        mod = sum(int(digit) * weight for digit, weight in zip(value, weights, strict=True)) % 11
        value += str(0 if mod < 2 else 11 - mod)
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="https://localhost:8443")
    parser.add_argument("--ca", type=Path, default=Path("secrets/edge.crt"))
    parser.add_argument("--email", default="admin@example.com")
    parser.add_argument("--password-file", type=Path, default=Path("secrets/admin-password"))
    args = parser.parse_args()
    with httpx.Client(base_url=args.url, verify=ssl.create_default_context(cafile=str(args.ca)), timeout=30) as client:
        def request(method, path, **kwargs):
            for _ in range(70):
                result = client.request(method, "/api/v1" + path, **kwargs)
                if result.status_code != 429:
                    return result
                time.sleep(1)
            raise RuntimeError("Kong rate limit did not recover")

        def login(email, password):
            token = request("POST", "/session", json={"email": email, "password": password})
            return {"Authorization": "Bearer " + token.raise_for_status().json()["access_token"]}

        admin = login(args.email, args.password_file.read_text().strip())
        marker = uuid4().hex
        category = request("GET", "/categories").raise_for_status().json()["items"][0]["id"]
        point = request("POST", "/tourist-spots", headers=admin, json={
            "name": "S5 " + marker, "description": "Ensaio fictício", "address": "Manaus",
            "latitude": -3.1, "longitude": -60.0, "category_ids": [category],
        }).raise_for_status().json()["id"]
        partners = [request("POST", "/partners", headers=admin, json={
            "name": "S5 " + uuid4().hex, "cnpj": synthetic_cnpj(), "contact": "Ensaio",
        }).raise_for_status().json()["id"] for _ in range(2)]
        supplier_email, supplier_password = f"s5-{marker}@example.com", uuid4().hex
        supplier_id = request("POST", "/panel/users", headers=admin, json={
            "name": "S5", "surname": "Fornecedor", "email": supplier_email, "password": supplier_password,
            "role": "supplier", "partner_id": partners[0],
        }).raise_for_status().json()["id"]
        supplier = login(supplier_email, supplier_password)
        tourists = []
        for _ in range(20):
            identity = uuid4().hex
            email, password = f"s5-{identity}@example.com", uuid4().hex
            request("POST", "/tourists", json={
                "name": "Ensaio", "surname": "S5", "email": email, "password": password,
                "phone": "92900000000", "country_of_origin": "Brasil", "cpf": synthetic_cpf(identity),
                "consent_version": "1", "accept_terms": True, "accept_privacy": True,
            }).raise_for_status()
            tourist = login(email, password)
            visit = request("POST", "/visits", headers=tourist, json={
                "tourist_spot_id": point, "latitude": -3.1, "longitude": -60.0, "accuracy_m": 5,
            }).raise_for_status().json()
            assert visit["reward_status"] == "confirmed" and visit["balance"] >= 1
            tourists.append(tourist)

        def coupon(cost=1, partner=partners[0]):
            return request("POST", "/coupons", headers=admin, json={
                "partner_id": partner, "title": "S5 " + marker, "benefit": "Benefício",
                "conditions": "Condição original", "cost": cost, "availability": 1,
            }).raise_for_status().json()["id"]

        target = coupon()

        def redeem(index):
            return request("POST", f"/coupons/{target}/redemptions",
                           headers={**tourists[index], "Idempotency-Key": f"s5-{marker}-{index}"})

        with ThreadPoolExecutor(max_workers=20) as pool:
            results = list(pool.map(redeem, range(20)))
        assert sorted(r.status_code for r in results) == [201] + [409] * 19, [r.text for r in results]
        winner = next(index for index, result in enumerate(results) if result.status_code == 201)
        issued = results[winner].json()
        assert redeem(winner).status_code == 200 and redeem(winner).json() == issued
        assert request("POST", f"/coupons/{target}/redemptions", headers={
            **tourists[winner], "Idempotency-Key": "different",
        }).status_code == 409
        for index, tourist in enumerate(tourists):
            assert request("GET", "/me/balance", headers=tourist).json()["balance"] == (0 if index == winner else 1)
        assert request("GET", f"/coupons/{target}", headers=admin).json()["availability"] == 0
        print("S5.AC1/AC2: 20 tourists, one issue/debit, nonnegative balances, retry recovered.", flush=True)

        code = {"code": issued["code"]}
        # Rebind the supplier while reusing the old JWT: validation must read current Auth state.
        request("PATCH", f"/panel/users/{supplier_id}", headers=admin,
                json={"partner_id": partners[1]}).raise_for_status()
        assert request("POST", "/coupon-validations", headers=supplier, json=code).status_code == 403
        request("PATCH", f"/panel/users/{supplier_id}", headers=admin,
                json={"partner_id": partners[0]}).raise_for_status()
        request("DELETE", f"/coupons/{target}", headers=admin).raise_for_status()
        with ThreadPoolExecutor(max_workers=2) as pool:
            validations = list(pool.map(lambda _: request("POST", "/coupon-validations", headers=supplier,
                                                          json=code), range(2)))
        assert sorted(r.status_code for r in validations) == [200, 409]
        mine = request("GET", "/me/coupons", headers=tourists[winner]).json()["items"][0]
        assert mine["status"] == "used" and mine["used_at"] and mine["validated_by"] == supplier_id
        loser = (winner + 1) % 20
        second = coupon()
        second_issue = request("POST", f"/coupons/{second}/redemptions", headers={
            **tourists[loser], "Idempotency-Key": "second",
        }).raise_for_status().json()
        request("DELETE", f"/partners/{partners[0]}", headers=admin).raise_for_status()
        assert request("POST", "/coupon-validations", headers=supplier,
                       json={"code": second_issue["code"]}).status_code == 403
        request("POST", "/coupon-validations", headers=admin,
                json={"code": second_issue["code"]}).raise_for_status()
        assert request("GET", "/prizes", headers=admin).status_code == 404
        print("S5.AC3/AC4: current partner binding, concurrent use, D04 and check-in/credit/redeem/use passed.")
        print(f"Audit references: coupon={target}, redemption={issued['id']}, second={second_issue['id']}")


if __name__ == "__main__":
    main()
