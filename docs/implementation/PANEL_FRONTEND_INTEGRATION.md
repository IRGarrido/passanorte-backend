# Integração do painel web (passanorte-frontend-2) com os serviços — 2026-11-30

Este documento registra a adaptação do **backend** para o contrato que o
painel Next.js já consome (o frontend não foi alterado; a fonte de verdade
dos payloads são os `contract.ts` do frontend, confirmados por probe em
2026-11). Nada da API pública dos sete serviços mudou: os endpoints novos
ou ramificados estão atrás do guard-chuva "superfície do painel".

## Divergências de contrato resolvidas no backend

| Divergência | Painel | API pública (mantida) | Solução |
| --- | --- | --- | --- |
| Corpo de erro | `{"errorCode","message","details"}` | `{"error":{...}}` | `shared.panel_contracts.PanelApiError` + handler global |
| Identificadores | inteiros positivos | UUID string | `shared.panel_contracts.numeric_id` (blake2b 48 bits, estável entre serviços) |
| Papéis no painel | `admin` \| `employee` | `admin` \| `supplier` \| `tourist` | valor `employee` re-introduzido (migração auth 20261130_auth_panel) |
| Nomes de campo | camelCase | snake_case | conversão explícita em cada adaptador |
| Semana | `monday..sunday` | `day_of_week` 0=dom | `panel_adapter._WEEKDAY_TO_DAY` |
| Status de spot | `temporarilyClosed` | `temporarily_closed` | `panel_adapter._STATUS_BY_CAMEL/_STATUS_TO_CAMEL` |

`numeric_id` é determinístico e idêntico em todos os serviços — um ponto
turístico tem o MESMO id numérico no catálogo, gamification, insights e
painel de identidade. Resolução por varredura da tabela-alvo (volume de
MVP). Códigos de erro do painel: `resource_not_found` (404), `conflict`
(409 — sub-casos de concessão distinguem-se pela mensagem assinada:
"already used", "insufficient prize stock", "not completed"),
`request_error` (422 de regra de negócio).

## Endpoints novos por serviço

### auth (`panel_session.py`, `panel_frontend.py`)

- `POST /api/v1/auth/login` `{username, password}` — resolve e-mail (admin)
  ou username (funcionário); resposta camelCase com `role` na raiz; 403
  para perfis que não acessam o painel.
- `POST /api/v1/auth/refresh` `{refreshToken}` — mesma rotação de uso único
  (família) de `/session/refresh`.
- `POST /api/v1/auth/logout` (Bearer) — encerra TODAS as famílias do
  operador (o painel não envia o refresh token no corpo).
- `GET /api/v1/auth/me` — `{username, role}`.
- `GET /api/v1/tourists/interest-categories` — proxy do catálogo interno
  `GET /internal/categories` (catálogo): `{key = casefold(name), label}`.
- `GET/POST /api/v1/employees`, `PATCH /v1/employees/{id}`,
  `POST /v1/employees/{id}/revoke` (204 idempotente) — EmployeesView com
  `createdAt/updatedAt` (colunas novas em `users`). Criação gera
  `initialPassword` (exibido uma única vez), papel `employee` e email
  sintético `username@panel.passanorte` (não é e-mail funcional).

### catalog (`panel_adapter.py` + ramificações em `spots*`/`events`)

- `GET /tourist-spots` — chamador admin/employee recebe a visão do painel
  (`{items,total,page,pageSize}`, status camelCase, inclui permanentemente
  fechados); público (anônimo/turista/supplier) mantém RF26.
- `POST/PATCH /tourist-spots` — aceita `categories` (chaves), `schedule`
  (`weekday/opensAt/closesAt`) e `status` do painel; PATCH/DELETE aceitam id
  numérico; resposta do PATCH é sempre a SpotView do painel.
- `GET /events` com admin → lista do painel (todos os eventos, incluindo
  passados, `spotId/occurrenceDate/ticketPrice`); `POST events` com
  `{spotId, occurrenceDate, description, ticketPrice}` (título derivado da
  descrição, 00:00 no fuso de implantação); `PATCH` responde EventView do
  painel; `DELETE` aceita id numérico.
- `GET/POST/PATCH/DELETE /gamification/routes[/{id}]` — CRUD do painel
  (SPE-05): `spots` ordenados (`displayOrder` 1..n), brinde `prize` embutido
  via HTTP interno em gamification, `status` `active`/`archived`,
  `includeArchived=true` na listagem; DELETE arquivou (is_removed), PATCH de
  rota arquivada ⇒ 404.
- Internos: `GET /internal/categories`,
  `GET /internal/tourist-spots/numeric/{n}`.

### gamification (`rewards_panel.py`)

- `PATCH /gamification/prizes/{id}` (admin) — estoque inteiro ≥ 0.
- `POST /gamification/redemptions/validate` (admin/employee) — preview SEM
  consumir (contrato §2; 200 mesmo inconsumível — a rede de desfecho decide
  no painel); 404 código desconhecido; 409 já consumido.
- `POST /gamification/redemptions` (admin/employee) — concessão atômica:
  baixa de estoque + consumo do código; recusas 409 com mensagem assinada e
  código não consumido; responde `RedemptionView` com `stockQuantity`
  pós-baixa.
- `GET /gamification/pickup-spots` (admin/employee) — pontos de retirada do
  catálogo em formato numérico.
- Internos: `POST/GET/PATCH /internal/prizes[/{id}]`.

### insights (`panel_dashboard.py`)

`GET /dashboard/heatmap` (groupBy spot|region), `/dashboard/access-counts`
(period today|week|month|custom + startDate/endDate), `/dashboard/spot-ranking`
(granularity day|month|year + referenceDate + limit), `/dashboard/visitor-countries`
e `/dashboard/visitor-interests` — agregações sobre os mesmos fatos, no
formato do painel (weights inteiros, percentuais 0–100, dias com eventos).

## Kong (kong/kong.yml)

Rotas acrescentadas: `auth/(login|refresh)` sem JWT; `auth/(logout|me)` e
`employees(/.*)?` com JWT (auth); `gamification/routes` (catalog) e
`gamification/(prizes|redemptions|pickup-spots)` (gamification) com JWT;
`dashboard(/.*)?` (insights, JWT). `interest-categories` já casa com a
rota `tourists` existente.

## Migrations

- auth `20261130_auth_panel`: `ALTER TYPE user_role ADD VALUE 'employee'`,
  colunas `username` (única), `created_at`, `updated_at`.
- catalog `20261130_catalog_panel`: `created_at/updated_at` em
  `tourist_spots` (contrato SpotView).

## Segurança e limitações conhecidas

- O papel `employee` voltou a ser aceito na verificação de claims
  (`shared.security.decode_token`). Utilizadores legados da S1 continuam
  desativados (migração S3); o teste `test_legacy_employee_token_is_rejected`
  agora assegura 403 por RBAC em endpoint admin.
- Criação de rota (painel) gera o brinde no gamification por HTTP interno:
  falha do passo seguinte pode deixar brinde órfão (sem rota). Aceito no
  escopo do MVP; reconciliação futura via internal/prizes.
- `RedeemCode` ainda não tem emissor no app do turista — os endpoints de
  concessão são os primeiros consumidores do modelo; testes semeiam códigos.
- A feature de concessão do painel mantém gate `REDEMPTIONS_ENDPOINTS_LIVE
  = false` (mock) no **frontend** — os endpoints reais já estão no runtime;
  ao virar a flag no painel o fluxo passa a consumir a API.

## Verificação

```bash
uv run --frozen ruff check src tests scripts   # limpo
uv run --frozen mypy src                       # limpo
uv run --frozen pytest -q                      # 149 aprovados (12 novos em
                                               # tests/contract/test_panel_frontend.py)
```

## Executando o painel dev (`passanorte-frontend-2`) contra esta stack

- Gateway Kong: `https://localhost:8443` (TLS; `/health` e `/docs`/`/openapi.json`
  globais NÃO são roteados — docs por serviço: `/openapi/auth.json`,
  `/openapi/catalog.json`, `/openapi/gamification.json`, `/openapi/insights.json`).
- O cert do gateway é autoassinado (`secrets/edge.crt`) e o Node rejeita
  certificados não confiáveis por padrão, então o dev server precisa do cert
  no trust via shell (o `.env.local` cobre apenas `API_BASE_URL`):

  ```bash
  API_BASE_URL=https://localhost:8443 \
    NODE_EXTRA_CA_CERTS=/caminho/para/passanorte-backend/secrets/edge.crt \
    pnpm dev
  ```

- As portas `:8000`/`:8080` do host NÃO são desta stack (projeto `back-*`
  de outro sistema): os serviços do PassaNorte ficam só na rede interna do
  compose; a única porta publicada é a 8443 do Kong.
