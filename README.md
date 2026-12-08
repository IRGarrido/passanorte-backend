# PassaNorte Backend

Backend distribuído de turismo gamificado em Manaus. Turistas exploram pontos, eventos e rotas, registram visitas, acumulam **guaranás** e resgatam cupons de parceiros. Administradores mantêm o catálogo e consultam indicadores; fornecedores validam cupons. Este repositório contém as APIs e a infraestrutura local, não os clientes Web e Android.

## Visão de sistema distribuído

```mermaid
flowchart LR
  Cliente[Web / Android] -->|HTTPS :8443| Kong
  Kong --> Auth & Catalog & Gamification & Benefits & Insights & Notifications
  Auth & Catalog & Gamification & Benefits & Insights & Notifications --> DB[(PostgreSQL: schemas por domínio)]
  Auth & Catalog & Gamification & Benefits & Insights & Notifications <--> MQ[(RabbitMQ)]
  Notifications -. push opcional .-> FCM
```

O sistema usa Python 3.11, FastAPI, SQLAlchemy, Alembic, PostgreSQL 16 com pgvector, RabbitMQ e Kong. As APIs são processos separados. No Compose, há **uma instância PostgreSQL** com schemas, owners e credenciais de migração/execução separados por domínio; não há bancos físicos independentes. A validação de visitas integra Gamification. Chatbot é um serviço opcional do perfil Compose `chatbot`.

| Serviço | Porta interna | Responsabilidade |
| --- | ---: | --- |
| `auth` | 8001 | Identidade, sessões, perfis, interesses e contas do painel |
| `catalog` | 8002 | Categorias, pontos, horários, eventos e rotas |
| `gamification` | 8004 | Check-in, progresso e coordenação de recompensas |
| `insights` | 8005 | Projeções e indicadores administrativos |
| `notifications` | 8006 | Inbox, preferências, dispositivos e push |
| `benefits` | 8008 | Parceiros, ledger, cupons e validação |
| `chatbot` | 8007 | Conversas e índice RAG; opcional |

### Comunicação, consistência e falhas

- **Borda:** apenas Kong publica a porta local 8443. Ele termina HTTPS, roteia APIs, verifica JWT em rotas protegidas e aplica CORS, limite por IP e `X-Request-Id`. Cada serviço aplica autorização por papel. Chamadas HTTP internas são autenticadas; `/internal/*` não é exposto pelo gateway.
- **Eventos:** produtores gravam a outbox na transação de negócio. Um relay publica no exchange topic durável do RabbitMQ e remove o evento depois da confirmação. Consumidores transacionais registram o ID na inbox com seus efeitos, deduplicando reentregas. Falhas podem gerar retry e fila de mensagens mortas. Projeções e notificações podem ficar temporariamente atrasadas.
- **Economia:** Benefits mantém ledger, saldo e resgates transacionais. Resgates exigem `Idempotency-Key`. A recompensa entre visita e crédito usa operação recuperável, sem transação distribuída global.
- **Disponibilidade:** `/health` indica vida do processo; `/ready` verifica dependências. PostgreSQL e RabbitMQ têm volumes persistentes. A topologia local tem instância única de banco, broker e gateway, portanto não oferece alta disponibilidade.
- **Segurança:** JWT RS256, sessões de refresh, credencial interna, papéis, cifragem/HMAC de dados sensíveis e logs correlacionados. O check-in não persiste o GPS do turista.

## Tutorial local do zero

Os comandos abaixo usam **PowerShell no Windows**. Instale Git, [Docker Desktop](https://docs.docker.com/desktop/) com contêineres Linux e Compose v2, e [uv](https://docs.astral.sh/uv/getting-started/installation/). No Linux/macOS, use `cp` em vez de `Copy-Item` e o shell correspondente. Verifique:

```powershell
git --version
docker --version
docker compose version
uv --version
docker info
```

1. Clone e entre no projeto:

   ```powershell
   git clone <URL_DO_REPOSITORIO>
   Set-Location passanorte-backend
   ```

2. Crie a configuração local e ajuste `ADMIN_EMAIL`, `EDGE_CORS_ORIGIN` e cidade/fuso, se necessário, **antes** da primeira execução:

   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```

   O padrão é `APP_ENV=development`, `ADMIN_EMAIL=admin@example.com`, `EDGE_PUBLIC_URL=https://localhost:8443`, `SECRETS_DIR=./secrets` e push desativado. O `.env` alimenta a interpolação do Compose; só variáveis declaradas em `compose.yaml` chegam aos contêineres. Preserve um `.env` existente.

3. Instale as dependências do lockfile e inicialize a infraestrutura:

   ```powershell
   uv sync --frozen
   uv run --frozen python scripts/bootstrap.py
   ```

   Na primeira execução, o bootstrap gera `secrets/`, valida os arquivos, constrói imagens, inicia banco/broker, provisiona schemas e papéis, aplica migrations, cria o administrador e verifica a API pelo Kong. Aguarde código de saída zero.

4. Verifique e abra o Swagger do Auth:

   ```powershell
   docker compose ps -a
   Start-Process 'https://localhost:8443/docs/auth'
   ```

   O certificado TLS de desenvolvimento é autoassinado; confie nele para o acesso local. Ele é gerado para `localhost` e `127.0.0.1` com validade de 90 dias. Os demais contratos estão em `/docs/catalog`, `/docs/gamification`, `/docs/benefits`, `/docs/insights` e `/docs/notifications`; JSON em `/openapi/{serviço}.json`. Swagger é habilitado em desenvolvimento.

5. Chame `POST /api/v1/session` com o email de `ADMIN_EMAIL` e a senha em `secrets/admin-password`; use o `access_token` em **Authorize**. Para uma jornada de turista, crie a conta em `POST /api/v1/tourists` e autentique essa conta.

### Gestão dos secrets

`scripts/generate_secrets.py` cria o conjunto inicial quando `secrets/` não existe: senhas do administrador, PostgreSQL e RabbitMQ; URLs de banco por domínio; chaves JWT, PII/HMAC, assinatura de recompensas e tokens de dispositivo; token interno; certificado e chave TLS. O Compose monta arquivos somente leitura apenas nos serviços pertinentes. `.env` e `secrets/` estão ignorados pelo Git. Confira antes de commitar:

```powershell
git status --short
uv run --frozen python scripts/check_secrets.py
```

**Preserve `secrets/` junto ao backup dos volumes.** Não regenere apenas parte do conjunto com dados existentes: senhas deixam de corresponder ao banco/broker, e chaves podem invalidar sessões ou impedir a leitura de dados cifrados. O bootstrap reutiliza o diretório e falha se faltar um arquivo; restaure o conjunto completo. Restrinja acesso ao diretório com as ACLs do host. Para outro local, configure `SECRETS_DIR` em `.env` antes do primeiro bootstrap.

O job `seed` é idempotente: mudar `ADMIN_EMAIL` posteriormente não altera o administrador existente nem redefine sua senha. Para instalação anterior à S6, siga o [procedimento de upgrade](docs/implementation/S6_BACKEND.md).

### Parar, reiniciar e diagnosticar

```powershell
docker compose ps -a
docker compose logs --tail 100 auth catalog gamification benefits insights notifications
docker compose logs provision migrate seed
docker compose down
uv run --frozen python scripts/bootstrap.py
```

`docker compose down` preserva os volumes. Para **apagar os dados locais** e recriar banco/broker com os mesmos secrets, execute `uv run --frozen python scripts/bootstrap.py --reset-data`. Esse comando remove os volumes do projeto Compose. Se a porta 8443 estiver ocupada, libere-a antes de iniciar.

### Push FCM opcional

O ambiente básico usa `PUSH_PROVIDER=disabled`. Para envio real, obtenha uma credencial JSON de **conta de serviço do backend** no Firebase, guarde-a fora do Git e defina o caminho absoluto:

```powershell
$env:FCM_CREDENTIALS_PATH = 'C:/credenciais/firebase-service-account.json'
docker compose -f compose.yaml -f compose.fcm.yaml up -d --build --wait notifications
```

O override monta o JSON como secret e define `PUSH_PROVIDER=fcm`. Um dispositivo Android com token FCM válido é necessário para verificar a entrega. `google-services.json` é configuração do cliente Android, não a credencial do servidor. Veja [S6](docs/implementation/S6_BACKEND.md) para verificação e reprocessamento.

## API, testes e estado da entrega

Base: `https://localhost:8443/api/v1`. Rotas protegidas usam `Authorization: Bearer <access_token>`. Os OpenAPI detalham payloads e permissões. O [contrato Web](docs/planning/FRONTEND_WEB_INTEGRATION_CONTRACT.md) descreve a integração do painel.

```powershell
uv run --frozen ruff check src tests scripts
uv run --frozen mypy src
uv run --frozen pytest -q
uv run --frozen python scripts/smoke_s2.py --email admin@example.com --s3
```

Smokes e testes de integração podem criar dados fictícios: use desenvolvimento ou homologação. O núcleo S1–S6 está implementado sem depender do Chatbot. Envio FCM real, integração dos clientes e desempenho ainda exigem homologação. O [relatório S6](docs/implementation/S6_BACKEND.md) registra p95 local de 1.177 ms com 50 clientes, acima da meta de 500 ms. O Compose é referência local, não uma implantação de produção.

## Documentação complementar

- [Limites dos serviços e persistência](docs/architecture/ADR-002-S2-service-boundaries.md) e [segurança](docs/architecture/ADR-001-S1-security.md)
- [Plano de implementação](docs/planning/PASSANORTE_IMPLEMENTATION_PLAN.md)
- [S3](docs/implementation/S3_BACKEND.md), [S4](docs/implementation/S4_BACKEND.md), [S5](docs/implementation/S5_BACKEND.md) e [S6](docs/implementation/S6_BACKEND.md)
