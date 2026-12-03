import json
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx
import jwt
from cryptography.fernet import Fernet

from shared.settings import secret


def cipher() -> Fernet:
    return Fernet(secret("NOTIFICATION_TOKEN_KEY").encode())


@dataclass
class PushResult:
    status: str  # sent, retry, invalid_token, dead
    error: str | None = None
    message_id: str | None = None
    retry_after: int = 0


class FCM:
    def __init__(self, credential: dict, client: httpx.Client | None = None):
        self.credential = credential
        self.client = client or httpx.Client(timeout=10)
        self.access_token = ""
        self.expires_at = 0.0
        for key in ("project_id", "client_email", "private_key"):
            if not credential.get(key):
                raise ValueError("Incomplete FCM credential")

    def send(self, token: str, notification) -> PushResult:
        try:
            now = time.time()
            if self.expires_at <= now + 60:
                assertion = jwt.encode({"iss": self.credential["client_email"],
                    "scope": "https://www.googleapis.com/auth/firebase.messaging",
                    "aud": "https://oauth2.googleapis.com/token", "iat": int(now), "exp": int(now) + 3600},
                    self.credential["private_key"], algorithm="RS256")
                auth = self.client.post("https://oauth2.googleapis.com/token", data={
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion})
                if not auth.is_success:
                    return PushResult("retry", "provider_auth")
                credentials = auth.json()
                self.access_token = credentials["access_token"]
                self.expires_at = now + int(credentials.get("expires_in", 3600))
            response = self.client.post(
                f"https://fcm.googleapis.com/v1/projects/{self.credential['project_id']}/messages:send",
                headers={"Authorization": f"Bearer {self.access_token}"}, json={"message": {
                    "token": token, "data": {"notification_id": notification.id, "kind": notification.kind,
                        "source_id": notification.source_id, "title": notification.title,
                        "body": notification.body or ""},
                    "android": {"priority": "normal", "ttl": "86400s"},
                }})
            if response.is_success:
                return PushResult("sent", message_id=response.json()["name"])
            error = response.json().get("error", {})
            codes = {item.get("errorCode") for item in error.get("details", [])}
            if "UNREGISTERED" in codes:
                return PushResult("invalid_token", "UNREGISTERED")
            if response.status_code in (401, 429) or response.status_code >= 500:
                if response.status_code == 401:
                    self.expires_at = 0
                header = response.headers.get("retry-after", "60")
                try:
                    delay = int(header)
                except ValueError:
                    delay = int((parsedate_to_datetime(header) - datetime.now(UTC)).total_seconds())
                return PushResult("retry", f"http_{response.status_code}", retry_after=max(60, delay))
            return PushResult("dead", f"http_{response.status_code}")
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return PushResult("retry", "provider_unavailable")


def configured_provider() -> FCM | None:
    provider = os.environ.get("PUSH_PROVIDER", "disabled")
    cipher()  # Fail startup if token encryption is not configured.
    if provider == "disabled":
        return None
    if provider != "fcm":
        raise ValueError("PUSH_PROVIDER must be disabled or fcm")
    try:
        return FCM(json.loads(Path(os.environ["FCM_CREDENTIALS_FILE"]).read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError):
        raise ValueError("FCM credential file unavailable or invalid") from None
