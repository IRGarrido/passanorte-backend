import pytest

from shared import security
from shared.settings import ConfigurationError


def test_verification_cache_reload_and_fail_closed(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("JWT_PUBLIC_KEYS_DIR", "test-only-path")
    monkeypatch.setattr(security, "_verification_cache", ("", 0.0, {}))
    clock, calls = [10.0], []
    monkeypatch.setattr(security.time, "monotonic", lambda: clock[0])

    def load():
        calls.append(True)
        return {"key": b"first" if len(calls) == 1 else b"rotated"}

    monkeypatch.setattr(security, "verification_keys", load)
    assert security.request_verification_keys() == {"key": b"first"}
    assert security.request_verification_keys() == {"key": b"first"}
    assert len(calls) == 1
    clock[0] += 1.1
    assert security.request_verification_keys() == {"key": b"rotated"}

    def fail():
        raise ConfigurationError("Keys unavailable")

    monkeypatch.setattr(security, "verification_keys", fail)
    clock[0] += 1.1
    with pytest.raises(ConfigurationError):
        security.request_verification_keys()
