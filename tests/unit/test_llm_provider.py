"""Testes unitários do provider LLM do chatbot.

`OllamaProvider` envia `Authorization: Bearer` apenas quando
`LLM_OLLAMA_API_KEY` está configurada; sem chave, nenhum header é enviado.
"""

from __future__ import annotations

import httpx
import pytest

from services.chatbot.app.core.provider import OllamaProvider  # noqa: E402

CONTEXT = [{"title": "Teatro Amazonas", "status": "open"}]


def _capture(monkeypatch, response_json: dict) -> dict:
    captured: dict = {}

    def fake_post(url: str, *, json: dict, headers: dict | None, timeout: float):
        captured["url"] = url
        captured["json"] = json
        captured["headers"] = headers
        return httpx.Response(200, json=response_json, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    return captured


@pytest.fixture(autouse=True)
def _fixed_settings(monkeypatch):
    from pydantic import SecretStr

    from shared.settings import Settings

    settings = Settings(
        database_url=SecretStr("postgresql+psycopg://user:pass@localhost/db"),
        rabbitmq_url=SecretStr("amqp://user:pass@localhost/"),
        llm_provider="ollama",
        llm_ollama_url="http://ollama:11434",
        llm_ollama_model="llama3.1",
    )
    monkeypatch.setattr(Settings, "load", lambda: settings)


def test_ollama_without_key_sends_no_auth_header(monkeypatch):
    monkeypatch.setenv("LLM_OLLAMA_API_KEY", "")
    captured = _capture(monkeypatch, {"response": "ok"})

    assert OllamaProvider().generate(question="roteiro?", context=CONTEXT) == "ok"
    assert captured["headers"] == {}


def test_ollama_with_key_sends_bearer_header(monkeypatch):
    monkeypatch.setenv("LLM_OLLAMA_API_KEY", "sk-test-123")
    captured = _capture(monkeypatch, {"response": "ok"})

    assert OllamaProvider().generate(question="roteiro?", context=CONTEXT) == "ok"
    assert captured["headers"] == {"Authorization": "Bearer sk-test-123"}


def test_ollama_key_file_is_read(monkeypatch, tmp_path):
    key_file = tmp_path / "ollama-key"
    key_file.write_text("sk-from-file\n")
    monkeypatch.setenv("LLM_OLLAMA_API_KEY", "")
    monkeypatch.setenv("LLM_OLLAMA_API_KEY_FILE", str(key_file))
    captured = _capture(monkeypatch, {"response": "ok"})

    assert OllamaProvider().generate(question="roteiro?", context=CONTEXT) == "ok"
    assert captured["headers"] == {"Authorization": "Bearer sk-from-file"}


def test_ollama_conflicting_key_sources_raise(monkeypatch, tmp_path):
    key_file = tmp_path / "ollama-key"
    key_file.write_text("sk-from-file\n")
    monkeypatch.setenv("LLM_OLLAMA_API_KEY", "sk-test-123")
    monkeypatch.setenv("LLM_OLLAMA_API_KEY_FILE", str(key_file))

    from shared.settings import ConfigurationError

    with pytest.raises(ConfigurationError):
        OllamaProvider().generate(question="roteiro?", context=CONTEXT)
