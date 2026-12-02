"""Adaptador de contrato do painel web (SPE-01..07).

O painel Next.js consome uma API com convenções próprias, confirmadas por
probe (2026-11, specs do frontend) e que divergem da API pública dos
serviços em quatro pontos:

1. Corpo de erro unificado ``{"errorCode", "message", "details"}`` no
   nível raiz (a API pública usa ``{"error": {...}}``);
2. Identificadores numéricos inteiros na superfície HTTP (os
   identificadores internos são UUID string);
3. ``camelCase`` nos payloads (a API pública usa ``snake_case``);
4. Papéis canônicos ``admin`` e ``employee`` no painel.

Este módulo centraliza os itens 1 e 2 para todos os adaptadores de painel
(Princípio IV). Cada adaptador converte explicitamente os payload de
negócio; nenhuma conversão automática é aplicada à API pública.
"""

from __future__ import annotations

from datetime import datetime
from hashlib import blake2b

from fastapi import status

from shared.errors import ApiError


class PanelApiError(ApiError):
    """Erro de domínio do painel: mesmo transporte do :class:`ApiError`
    (handler global, X-Request-Id), porém com o corpo unificado
    ``{"errorCode", "message", "details"}`` esperado pelos parsers do
    painel (src/shared/lib/api-error.ts)."""

    def to_body(self) -> dict:
        return {
            "errorCode": self.code,
            "message": self.message,
            "details": self.details if isinstance(self.details, list) else [self.details],
        }


def panel_not_found(message: str = "Recurso não encontrado.", details: list | None = None) -> PanelApiError:
    return PanelApiError("resource_not_found", message, status.HTTP_404_NOT_FOUND, details or [])


def panel_conflict(message: str, details: list | None = None) -> PanelApiError:
    return PanelApiError("conflict", message, status.HTTP_409_CONFLICT, details or [])


def panel_request_error(message: str, details: list | None = None) -> PanelApiError:
    return PanelApiError("request_error", message, 422, details or [])


def iso_or_none(value: object) -> str | None:
    """Serializa colunas datetime declaradas como ``object`` (padrão do
    projeto) sem falsos ``None`` do tipador."""
    return value.isoformat() if isinstance(value, datetime) else None


# --- identificadores numéricos -------------------------------------------------

# Inteiro de 48 bits (seguro em JS, Number.MAX_SAFE_INTEGER = 2^53) derivado
# por blake2b do id interno. Determinístico e estável entre serviços: a mesma
# entidade (por exemplo um ponto turístico) recebe o MESMO id numérico em
# catálogo, gamification, insights e painel de identidade. Com o volume
# esperado do MVP (≤ 10^4 entidades por domínio) a probabilidade de colisão
# por par é ~1e-9 (paradoxo do aniversário em 2^48); a resolução é por
# varredura da tabela-alvo, então uma colisão é detectável e improvável.


def numeric_id(raw_id: str) -> int:
    """Id numérico estável para a superfície do painel a partir do id interno."""
    return int.from_bytes(blake2b(raw_id.encode(), digest_size=6).digest(), "big")
