# PassaNorte Backend

Backend de turismo gamificado de Manaus. Turistas exploram pontos e rotas, registram visitas, acumulam **guaranás** e resgatam cupons em estabelecimentos parceiros. Administradores gerenciam o catálogo e indicadores; fornecedores validam cupons do próprio parceiro.

O núcleo funcional das **sprints S1–S6 está implementado**, sem depender do chatbot. A homologação ainda inclui envio real FCM, integração dos clientes React/Android e desempenho: o p95 local com 50 clientes foi de 1.177 ms, acima da meta de 500 ms. Consulte as [evidências da S6](docs/implementation/S6_BACKEND.md). Os clientes não fazem parte deste repositório.

## Funcionalidades

- Cadastro com consentimento, perfil, interesses e autenticação JWT com papéis de turista, administrador e fornecedor.
- Catálogo de categorias, pontos, horários, eventos e rotas; cidade e fuso configuráveis.
- Check-in por proximidade e horário, progresso de rotas e crédito idempotente de guaranás, sem persistir o GPS do turista.
- Saldo, resgate transacional com estoque, código/QR e validação única de cupons por parceiro.
- Inbox, notificações por interesse, opt-out e push FCM com retry e reprocessamento auditado.
- Indicadores por período, ranking, heatmap e distribuições de turistas distintos por país e interesses.

[S6 — notificações, push FCM e analytics: operação, testes e pendências de aceite](docs/implementation/S6_BACKEND.md)

## Primeiro uso local

Pré-requisitos: **Git, uv e Docker com Compose v2**. No Windows, inicie o Docker Desktop com contêineres Linux. Após clonar o repositório, execute na raiz:

```powershell
Copy-Item .env.example .env
uv sync --frozen
uv run --frozen python scripts/bootstrap.py
```

Em Linux/macOS, use `cp .env.example .env`. Preserve um `.env` existente. O bootstrap gera segredos, constrói as imagens, provisiona banco e permissões, aplica migrations, cria o administrador e verifica a API via Kong. Firebase e Supabase são opcionais para o uso local.

1. Abra [Swagger do Auth](https://localhost:8443/docs/auth) e confie no certificado local de desenvolvimento.
2. Execute `POST /api/v1/session` com `admin@example.com` e a senha do arquivo `secrets/admin-password`.
3. Use o `access_token` em **Authorize**. Para testar saldo, visitas e resgates, cadastre um turista em `POST /api/v1/tourists` e entre com essa conta.
4. Acesse os demais contratos em `/docs/{serviço}` e `/openapi/{serviço}.json`, usando os nomes da tabela de serviços abaixo. Swagger fica disponível somente em desenvolvimento.

### Configuração e operação

O `.env` controla a interpolação do Compose; as variáveis repassadas aos contêineres estão declaradas em [compose.yaml](compose.yaml).

| Variável | Padrão / finalidade |
| --- | --- |
| `APP_ENV` | `development` no ambiente local |
| `ADMIN_EMAIL` | `admin@example.com`; definir antes da primeira inicialização |
| `SECRETS_DIR` | `./secrets`; credenciais, certificados e chaves |
| `EDGE_PUBLIC_URL`, `EDGE_CORS_ORIGIN` | `https://localhost:8443` e `http://localhost:3000`, respectivamente; URL da API e origem permitida |
| `DEPLOYMENT_CITY`, `DEPLOYMENT_TIMEZONE` | `Manaus`, `America/Manaus` |
| `ACCESS_TOKEN_MINUTES`, `REFRESH_TOKEN_DAYS` | Sessões de 15 minutos / 7 dias |
| `PUSH_PROVIDER` | `disabled`; ativação FCM descrita abaixo |

Segredos são montados por serviço e não devem ser versionados. Preserve as chaves de cifragem junto dos backups. O bootstrap reutiliza um diretório de segredos existente e exige que esteja completo; instalações anteriores à S6 devem seguir o [procedimento de upgrade](docs/implementation/S6_BACKEND.md).

```powershell
docker compose ps -a
docker compose logs --tail 100 auth catalog gamification benefits insights notifications
docker compose logs provision migrate seed
docker compose down
```

`down` preserva os dados PostgreSQL/RabbitMQ. Para iniciar novamente, execute o bootstrap. Para **apagar os dados locais**, use `uv run --frozen python scripts/bootstrap.py --reset-data`; as chaves são preservadas.

## Arquitetura e serviços

**Python 3.11 · FastAPI · SQLAlchemy · Alembic · PostgreSQL 16/pgvector · RabbitMQ · Kong.** Um banco PostgreSQL, com schemas e credenciais separados por domínio. HTTP interno autenticado e eventos com outbox/inbox persistentes permitem recuperação e deduplicação. Kong concentra HTTPS, JWT, CORS e rate limit; apenas a porta local **8443** é publicada.

```mermaid
flowchart LR
    Clientes[Android / Painel web] --> Kong
    Kong --> APIs[Seis APIs FastAPI]
    APIs --> DB[(PostgreSQL por domínio)]
    APIs <--> Broker[RabbitMQ]
    APIs --> FCM[FCM opcional]
```

| Serviço | Porta interna | Responsabilidade |
| --- | --- | --- |
| `auth` | 8001 | Identidade, sessões, perfis, interesses e usuários do painel |
| `catalog` | 8002 | Categorias, pontos, horários, eventos e rotas |
| `gamification` | 8004 | Check-ins, inscrições, progresso e coordenação de recompensas |
| `insights` | 8005 | Projeções e indicadores administrativos |
| `notifications` | 8006 | Inbox, preferências, dispositivos e worker push |
| `benefits` | 8008 | Parceiros, saldo, lançamentos, cupons e validação |

`validation` integra o processo de Gamification. O serviço legado `chatbot` (8007) é opcional, sob o perfil Compose `chatbot`; RAG/Ollama das S7/S8 permanece fora do núcleo entregue. Consumers e workers rodam dentro dos processos das APIs. `/health` e `/ready` são verificações internas de saúde e dependências.

## Endpoints

Base local: `https://localhost:8443/api/v1`. Rotas protegidas usam `Authorization: Bearer <access_token>`. A tabela agrupa as operações públicas; o Swagger detalha corpos, filtros e permissões. `{id}` representa o identificador correspondente.

| Serviço | Métodos e rotas |
| --- | --- |
| Auth | `POST /tourists`; `POST /session`; `POST /session/refresh`; `DELETE /session` |
| Auth | `GET/PATCH /me`; `GET/PUT /me/interests`; `GET/POST /panel/users`; `PATCH/DELETE /panel/users/{id}` |
| Catalog | `GET /categories`; `GET/POST /tourist-spots`; `GET/PATCH/DELETE /tourist-spots/{id}` |
| Catalog | `GET /tourist-spots/{id}/external-links`; `PUT /tourist-spots/{id}/schedule`; `PATCH /tourist-spots/{id}/status`; `GET /admin/tourist-spots[/{id}]` |
| Catalog | `GET/POST /events`; `PATCH/DELETE /events/{id}`; `GET /admin/events` |
| Catalog | `GET/POST /routes`; `GET/PATCH/DELETE /routes/{id}`; `GET /admin/routes` |
| Gamification | `GET/POST /visits`; `GET /visits/{spot_id}`; `POST/DELETE /routes/{id}/enrollments`; `GET /enrollments`; `GET/DELETE /enrollments/{id}` |
| Gamification | `GET /reward-operations/{id}`; `POST /reward-operations/{id}/retry` |
| Benefits | `GET/POST /partners`; `GET/PATCH/DELETE /partners/{id}`; `GET /me/balance` |
| Benefits | `GET/POST /coupons`; `GET/PATCH/DELETE /coupons/{id}`; `GET /admin/coupons`; `POST /coupons/{id}/redemptions`; `GET /me/coupons`; `POST /coupon-validations` |
| Insights | `GET /dashboard/summary`; `GET /accesses`; `GET /heatmap`; `GET /rankings/tourist-spots`; `GET /distributions/country-of-origin`; `GET /distributions/interests` |
| Notifications | `GET /notifications`; `PATCH /notifications/{id}/read`; `GET /subscriptions`; `GET/PUT /notification-preferences`; `GET/POST /devices`; `DELETE /devices/{id}` |
| Notifications | `GET /admin/push/status`; `GET /admin/push/dead-letters`; `POST /admin/push/dead-letters/{id}/retry` |

As consultas administrativas de Insights aceitam `period=day|week|month|year|custom|all`; `custom` exige `from` e `to`. Resgates exigem `Idempotency-Key`. Interesses são alterados em `PUT /me/interests`; o serviço de notificações oferece apenas `GET /subscriptions`. Rotas `/internal/*` não são expostas pelo gateway.

## Qualidade e testes

```powershell
uv run --frozen ruff check src tests scripts
uv run --frozen mypy src
uv run --frozen pytest -q
uv run --frozen python scripts/smoke_s2.py --email admin@example.com --s3
```

A [CI](.github/workflows/ci.yml) também verifica lock, segredos, build, migração até S6, jornadas integradas, recuperação, concorrência, reconciliação e backup/restore. Os smokes criam dados fictícios; use desenvolvimento ou homologação. Aceite de push real e desempenho é separado.

## Próximos passos: Render, Firebase e Supabase

A hospedagem **ainda não está configurada**. Topologia proposta: **Render para Kong e APIs, PostgreSQL gerenciado, RabbitMQ persistente e Firebase para push**. O Compose atual é a referência local, não uma configuração pronta de deploy no Render.

1. **Serviços:** criar Kong como Web Service e as seis APIs como Private Services na mesma região. Usar Docker e os comandos Uvicorn do Compose; adaptar DNS interno, listener público à variável `PORT` e terminação TLS. O script `kong/entrypoint-render.sh` renderiza configuração do Kong; seu nome não indica integração com a plataforma Render. [Web Services](https://render.com/docs/web-services), [Private Services](https://render.com/docs/private-services).
2. **Dados:** usar Render Postgres com pgvector e RabbitMQ gerenciado ou privado com disco persistente. Dimensionar conexões e recursos; discos persistentes exigem serviço pago. [Extensões PostgreSQL](https://render.com/docs/postgresql-extensions), [discos](https://render.com/docs/disks).
3. **Provisionamento:** adaptar `scripts/provision_database.py`, que fixa host `db`, banco e usuário `passanorte`, e validar permissões do banco gerenciado. Executar provisionamento, migrations e criação do administrador em sequência controlada antes do tráfego.
4. **Produção:** configurar `APP_ENV=production`, domínio/CORS, URLs privadas, TLS das conexões e arquivos secretos da plataforma. Manter separação runtime/migrator, chaves estáveis, backups, monitoramento e verificação de `/ready`.
5. **Homologação:** testar jornadas, restauração e carga no ambiente hospedado; comprovar envio FCM e recepção no Android.

### Firebase: push Android

O adaptador **FCM HTTP v1 já está implementado**. Crie o projeto, habilite a API, cadastre o app Android e gere uma credencial de conta de serviço para o backend. O Android registra/renova seu token em `/devices`, trata mensagens de dados e deduplica por `notification_id`. A autenticação de usuários permanece no Auth do PassaNorte. [Documentação FCM](https://firebase.google.com/docs/cloud-messaging/server-environment).

Para ativar localmente com credencial e dispositivo de teste válidos:

```powershell
$env:FCM_CREDENTIALS_PATH = 'C:/credenciais/firebase-service-account.json'
docker compose -f compose.yaml -f compose.fcm.yaml up -d --build --wait notifications
```

No Render, use `PUSH_PROVIDER=fcm` e `FCM_CREDENTIALS_FILE` apontando para o arquivo secreto montado. A chave do servidor nunca vai para o app ou Git; `google-services.json` é a configuração do Android, não a credencial do backend.

### Supabase: alternativa de PostgreSQL

Supabase pode ser combinado com Render e Firebase, mas requer adaptação: **o schema `auth` do Supabase conflita com o Auth do PassaNorte**. Renomeie/isole o schema da aplicação e ajuste migrations e privilégios antes de executar o provisionador. [Arquitetura Auth](https://supabase.com/docs/guides/auth/architecture).

Revise TLS, limites de conexões e conectividade IPv4/IPv6; prefira conexão direta para migrations/backup e avalie pooler em modo sessão para processos persistentes. Supabase não substitui RabbitMQ; Firebase continua responsável pelo push. [Conexões PostgreSQL](https://supabase.com/docs/guides/database/connecting-to-postgres).

## Documentação

- [Plano e contrato de integração Web e painel administrativo](docs/planning/FRONTEND_WEB_INTEGRATION_CONTRACT.md)
- [Planejamento e requisitos](docs/planning/PASSANORTE_IMPLEMENTATION_PLAN.md)
- [Arquitetura e limites dos serviços](docs/architecture/ADR-002-S2-service-boundaries.md) · [Segurança](docs/architecture/ADR-001-S1-security.md)
- [S3: identidade e catálogo](docs/implementation/S3_BACKEND.md) · [S4: visitas e recompensas](docs/implementation/S4_BACKEND.md) · [S5: cupons](docs/implementation/S5_BACKEND.md) · [S6: notificações e analytics](docs/implementation/S6_BACKEND.md)
