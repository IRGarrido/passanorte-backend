"""Camada abstrata de provider de LLM (D-08) — T061.

Providers: `stub` (default, determinístico), `gemini` (Google Gemini free tier)
e `ollama` (local). Indisponibilidade levanta `ProviderUnavailable`, mapeada
para `assistant_unavailable` (503) — nunca roteiro inventado (RF38).
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from shared.settings import Settings, secret


class ProviderUnavailable(Exception):
    """LLM indisponível (timeout, cota, rede) — responde 503 ao turista (D-08)."""


class LLMProvider(ABC):
    """Contrato de geração: prompt restrito ao contexto recuperado (RF38)."""

    name: str

    @abstractmethod
    def generate(self, *, question: str, context: list[dict]) -> str:
        """Responde restringido ao `context` (conteúdo recuperado do catálogo)."""


class StubProvider(LLMProvider):
    """Default (D-08): monta o roteiro determinístico a partir do contexto — não alucina."""

    name = "stub"

    def generate(self, *, question: str, context: list[dict]) -> str:
        if not context:
            return (
                "Não encontrei pontos turísticos indexados para o seu pedido. "
                "Tente pedir por outro tema (ex.: museus, teatros, natureza)."
            )
        lines = ["Sugestão de roteiro com base no catálogo oficial:"]
        total = 0.0
        for item in context:
            entry = f"- {item['title']}"
            if item.get("ticket_price"):
                total += item["ticket_price"]
                entry += f" (ingresso R$ {item['ticket_price']:.2f})"
            if item.get("schedule_text"):
                entry += f" — horário: {item['schedule_text']}"
            elif item.get("occurs_at"):
                entry += f" — ocorre em {item['occurs_at']}"
            if item.get("status") != "open":
                entry += f" — ATENÇÃO: {item['status'].replace('_', ' ')}"
            lines.append(entry)
        lines.append(f"Custo total estimado dos ingressos: R$ {total:.2f}")
        return "\n".join(lines)


class GeminiProvider(LLMProvider):
    """Google Gemini free tier via REST (D-08); exige LLM_GEMINI_API_KEY."""

    name = "gemini"

    def generate(self, *, question: str, context: list[dict]) -> str:
        import json as _json

        import httpx

        api_key = secret("LLM_GEMINI_API_KEY", required=False)
        if not api_key:
            raise ProviderUnavailable("LLM_GEMINI_API_KEY não configurada")
        prompt = (
            "Você é o assistente de turismo PassaNorte. Responda em português, "
            "usando SOMENTE os itens do contexto a seguir (nunca invente pontos).\n"
            f"Contexto: {_json.dumps(context, ensure_ascii=False)}\n"
            f"Pedido do turista: {question}"
        )
        try:
            resp = httpx.post(
                "https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent",
                params={"key": api_key},
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=15.0,
            )
            resp.raise_for_status()
            return resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        except (httpx.HTTPError, KeyError, IndexError) as exc:
            raise ProviderUnavailable(str(exc)) from None


class OllamaProvider(LLMProvider):
    """Ollama local ou gateway compatível (D-08); modelo via LLM_OLLAMA_MODEL.

    `LLM_OLLAMA_API_KEY` (ou `LLM_OLLAMA_API_KEY_FILE`) é opcional: para Ollama
    local fica vazia; gateways que exigem autenticação recebem o header
    `Authorization: Bearer <chave>`.
    """

    name = "ollama"

    def generate(self, *, question: str, context: list[dict]) -> str:
        import json as _json

        import httpx

        base_url = str(Settings.load().llm_ollama_url).rstrip("/")
        model = Settings.load().llm_ollama_model
        api_key = secret("LLM_OLLAMA_API_KEY", required=False).strip()
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        prompt = (
            "Você é o assistente de turismo PassaNorte. Responda em português, "
            "usando SOMENTE os itens do contexto a seguir (nunca invente pontos).\n"
            f"Contexto: {_json.dumps(context, ensure_ascii=False)}\n"
            f"Pedido do turista: {question}"
        )
        try:
            resp = httpx.post(
                f"{base_url}/api/generate",
                json={"model": model, "prompt": prompt, "stream": False},
                headers=headers,
                timeout=60.0,
            )
            resp.raise_for_status()
            return resp.json()["response"]
        except (httpx.HTTPError, KeyError) as exc:
            raise ProviderUnavailable(str(exc)) from None


_PROVIDERS: dict[str, type[LLMProvider]] = {
    "stub": StubProvider,
    "gemini": GeminiProvider,
    "ollama": OllamaProvider,
}


def get_provider() -> LLMProvider:
    """Provider ativo pela variável LLM_PROVIDER (default `stub`, D-08)."""
    name = Settings.load().llm_provider
    return _PROVIDERS[name]()
